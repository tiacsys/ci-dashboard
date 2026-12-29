# SPDX-FileCopyrightText: 2026 TiaC Systems
# SPDX-License-Identifier: Apache-2.0
"""How long pull requests and nights take, and if this is longer than usual.

The rules: docs/states.md. This reads only the stored files, so a change of a rule also
changes old values.
"""

import datetime
import statistics
from typing import Any

from . import nights
from .projects import PullRequests
from .usual import WIDTH, WINDOW

LISTED = 110  # pull requests in prs.json
NEWEST = 10  # pull requests whose median is the value of now
NEEDED = 5  # earlier values, for a usual value
# Longer than usual: outside of the range, and more than the median by a share and by seconds.
SHARE, LEAST = 1.1, 60
# Or many times the median. This also finds a change that a wide range hides.
TIMES, MUCH = 3, 5 * 60

Row = dict[str, Any]


def pull_rows(sets: list[dict[str, Any]], entry: PullRequests, hidden: frozenset[int]) -> list[Row]:
    """The newest pull requests, each once with its newest checks. The newest is the first.

    `sets` are stored files. The checks with a run of `hidden` do not count.
    """
    rows = [
        _row(checks, entry)
        for checks in sets
        if not hidden.intersection(run["run"] for run in checks["runs"])
    ]
    newest: dict[int, Row] = {}
    for row in sorted((row for row in rows if row), key=lambda row: (row["started"], row["pr"])):
        newest.pop(row["pr"], None)
        newest[row["pr"]] = row
    return list(reversed(newest.values()))[:LISTED]


def _row(checks: dict[str, Any], entry: PullRequests) -> Row | None:
    """The time of one set of checks. None if no workflow of it counts any more."""
    runs = [run for run in checks["runs"] if run["workflow"] not in entry.ignore]
    if not runs:
        return None
    first = min(run["started"] for run in runs)
    jobs = []
    for run in runs:
        # The time until a person repeats a run is not time of the CI. So its bar starts at 0.
        start = _between(first, run["started"]) if run["attempt"] == 1 else 0
        jobs += [
            {
                "workflow": run["name"],
                "job": job["job"],
                "run": run["run"],
                "attempt": run["attempt"],
                "start_s": start,
                "wait_s": job.get("wait_s", 0),
                "run_s": job["ci_s"],
                "conclusion": job["conclusion"],
            }
            | ({"copied": True} if "copied" in job else {})
            for job in run["jobs"]
        ]
    last = max(jobs, key=_end)
    return {
        "pr": checks["pr"],
        "title": checks["title"],
        "commit": checks["commit"],
        "date": first[:10],
        "started": first,
        "total_s": _end(last),
        "wait_s": last["start_s"] + last["wait_s"],
        "run_s": last["run_s"],
        "last": {"workflow": last["workflow"], "job": last["job"]},
        "jobs": jobs,
    }


def _end(job: Row) -> int:
    return job["start_s"] + job["wait_s"] + job["run_s"]


def _between(start: str, end: str) -> int:
    times = [datetime.datetime.fromisoformat(text) for text in (start, end)]
    return int((times[1] - times[0]).total_seconds())


def summary(rows: list[Row], found: list[nights.Night]) -> dict[str, Any]:
    """The value of now and the usual one, for index.json. Each part only if there is data."""
    result: dict[str, Any] = {}
    if rows:
        for name, key in (("pr_total", "total_s"), ("pr_wait", "wait_s")):
            values = [row[key] for row in rows]
            now, before = values[:NEWEST], values[NEWEST:]
            # The value is a median. So a value above the middle half is already unusual.
            result[name] = compare(statistics.median(now), len(now), before, width=0)
    complete = [night for night in found if night.duration_s is not None]
    if complete:
        *before, newest = complete
        before = before[-WINDOW:]
        # A night in which a job stopped early is shorter, not faster. Old nights do not say it.
        full = [night for night in before if night.stopped_early == ()]
        if len(full) >= NEEDED:
            before = full
        durations = [night.duration_s for night in before]
        result["night"] = compare(newest.duration_s, 1, durations, width=WIDTH)
        if newest.stopped_early is not None:
            result["night"]["stopped_early"] = list(newest.stopped_early)
    return result


def compare(now: float, count: int, before: list[int], width: float) -> dict[str, Any]:
    """Compare a value with the earlier ones. `width` widens the range, as in usual.py."""
    result = {"now_s": round(now), "longer": False, "count": count, "before": len(before)}
    if len(before) < NEEDED:
        return result
    first, median, third = statistics.quantiles(before, n=4, method="inclusive")
    outside = now > third + width * (third - first)
    more = now >= SHARE * median and now - median >= LEAST
    much = now > TIMES * median and now - median >= MUCH
    return result | {"usual_s": round(median), "longer": (outside and more) or much}
