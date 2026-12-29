# SPDX-FileCopyrightText: 2026 TiaC Systems
# SPDX-License-Identifier: Apache-2.0
"""What is different from the last good night. The rules: docs/states.md."""

import datetime
import re
from typing import Any

from . import nights

KINDS = ("new", "missing", "newly_failed", "repaired")
COMMITS = 20
GOOD_NIGHTS = 7  # so long a test that is gone stays in `missing`
GOOD_DAYS = 7  # and, for pushes, at least so many days: 7 pushes can be a few hours
COMMIT = re.compile(r"[0-9a-f]{7,40}")
DEPTH_ORDER = ("configure", "build", "run")

Runs = dict[int, nights.Run]  # the last attempt of each run


def changes(
    repo: str,
    found: list[nights.Night],
    newest: nights.Night,
    runs: Runs,
    push: bool = False,
) -> dict[str, Any] | None:
    """Compare `newest` with the last good night before it, else with the night before.

    Missing tests, jobs and depth are compared with the last good nights, not only one.
    Return None if there is no night before. `tests` has for each kind all tests.
    """
    complete = [night for night in found if not night.running]
    end = next(i for i, night in enumerate(complete) if night.night == newest.night)
    before = complete[:end]
    if not before:
        return None
    goods = [night for night in before if night.state == nights.PASSED]
    recent = GOOD_NIGHTS
    if push:
        first = newest.started - datetime.timedelta(days=GOOD_DAYS)
        recent = max(recent, sum(night.started >= first for night in goods))
    goods = goods[-recent:]
    base = goods[-1] if goods else before[-1]
    since = complete[complete.index(base) + 1 : end + 1]

    first_bad, same_commit, same = None, None, []
    failing = [name for name, job in newest.jobs.items() if job["state"] != nights.PASSED]
    if goods and failing:
        first_bad = next(night for night in since if night.state != nights.PASSED)
        for name in failing:
            first, _ = nights.row_of_state(complete[: end + 1], name)
            # A test that broke later can have another cause.
            later = _failed(name, newest, runs) - _failed(name, first, runs)
            if first.commit == base.commit and not later:
                same.append(name)
        same_commit = len(same) == len(failing)

    tests: dict[str, list[dict[str, str]]] = {kind: [] for kind in KINDS}
    jobs = {}
    for name, job in newest.jobs.items():
        was = base.jobs.get(name)
        now_stored = nights.stored(name, job, runs)
        was_stored = nights.stored(name, was, runs) if was else None
        # A job that the entry did not have yet: all its tests are new.
        compared = _complete(now_stored) and (was is None or _complete(was_stored))
        values: dict[str, Any] = {key: job[key] for key in ("state", "depth")} | {
            "compared": compared
        }
        values |= _numbers(job, now_stored)
        if was:
            values["was_state"] = was["state"]
            values |= {f"was_{key}": value for key, value in _numbers(was, was_stored).items()}
        deepest = max(
            (night.jobs[name]["depth"] for night in goods if name in night.jobs),
            key=DEPTH_ORDER.index,
            default=job["depth"],
        )
        if DEPTH_ORDER.index(deepest) > DEPTH_ORDER.index(job["depth"]):
            values["was_depth"] = deepest
        jobs[name] = values

        if compared:
            for kind, found_tests in _compare(was_stored or {}, now_stored).items():
                # With a part of the tests before, no test is known to be new.
                if not (kind == "new" and was_stored and _partial(was_stored)):
                    tests[kind] += [{"job": name} | test for test in found_tests]
        if _complete(now_stored):
            earlier = []
            for night in goods or [base]:
                if name in night.jobs:
                    stored = nights.stored(name, night.jobs[name], runs)
                    if _complete(stored):
                        earlier.append((_head(night)["date"], stored))
            gone = _missing(earlier, now_stored)
            # The job can have stopped early. Then the report cannot tell what is gone.
            if gone and _partial(now_stored):
                values["missing_unknown"] = True
            else:
                tests["missing"] += [{"job": name} | test for test in gone]

    night_commits: list[dict[str, Any]] = []
    for night in [base, *since]:
        if not night_commits or night_commits[-1]["commit"] != night.commit:
            night_commits.append(_head(night))
    url = None
    if base.commit != newest.commit and all(map(COMMIT.fullmatch, (base.commit, newest.commit))):
        url = f"https://github.com/{repo}/compare/{base.commit}...{newest.commit}"
    return {
        "base": _mark(repo, base, runs) | {"good": bool(goods)},
        "first_bad": _mark(repo, first_bad, runs) if first_bad else None,
        "same_commit": same_commit,
        "same_commit_jobs": sorted(same),
        "night_commits": night_commits[-COMMITS:],
        "compare_url": url,
        "removed_jobs": sorted({job for night in goods for job in night.others}),
        "tests": tests,
        "jobs": jobs,
    }


def shorten(found: dict[str, Any] | None, most: int) -> dict[str, Any] | None:
    """With the number of tests of each kind, and only the first `most` of them."""
    if found is None:
        return None
    short = found | {
        "tests": {
            kind: {"count": len(listed), "list": listed[:most]}
            for kind, listed in found["tests"].items()
        }
    }
    if "marks" in found:
        short["marks"] = {"count": len(found["marks"]), "list": found["marks"][:most]}
    return short


def _head(night: nights.Night) -> dict[str, Any]:
    date = str(night.date or night.started.date())
    return {"night": night.night, "date": date, "commit": night.commit}


def _mark(repo: str, night: nights.Night, runs: Runs) -> dict[str, Any]:
    """A night, with the run of its worst job, else its lead run."""
    bad = [job for job in night.jobs.values() if job["state"] != nights.PASSED and "run" in job]
    worst = min(bad, key=lambda job: nights.STATES.index(job["state"]), default=None)
    number = worst["run"] if worst else night.night
    return _head(night) | {
        "run_url": f"https://github.com/{repo}/actions/runs/{number}",
        "logs_until": runs[number]["logs_until"],
    }


def _failed(name: str, night: nights.Night, runs: Runs) -> set[tuple[str, str]]:
    """The failed tests of a job in a night."""
    job = nights.stored(name, night.jobs[name], runs) or {}
    return {key for key, row in nights.rows_of(job).items() if row["state"] in nights.BAD}


def _partial(job: nights.Run) -> bool:
    """Can a job with a report have stopped before its last test?"""
    return "success" not in (job["conclusion"], job.get("test_step"))


def _complete(job: nights.Run | None) -> bool:
    """Has the report all tests, so that one can say that a test is missing?

    A job that stopped before the end has only a part of them.
    """
    if job is None or "tests" not in job or {"report_error", "bad_tests"} & job.keys():
        return False
    if not _partial(job):
        return True
    # Red because of its tests.
    failed = any(row["state"] in nights.BAD for row in job["tests"])
    return failed and job["conclusion"] == "failure"


def _numbers(job: dict[str, Any], stored: nights.Run | None) -> dict[str, Any]:
    """The passed tests of a job and its times. A value that is not known has no field."""
    values = {"passed": job["passed"]} if "passed" in job else {}
    if not stored:
        return values
    if "ci_s" in stored:
        values["ci_s"] = stored["ci_s"]
    times = [
        row[key]
        for row in nights.rows_of(stored).values()
        for key in ("build_s", "run_s")
        if key in row
    ]
    if times:
        values["build_run_s"] = round(sum(times), 2)
    return values


def _there(job: nights.Run) -> dict[tuple[str, str], nights.Run]:
    """The tests of a job. A skipped test is not there."""
    return {k: row for k, row in nights.rows_of(job).items() if row["state"] != "skipped"}


def _done(job: nights.Run, row: nights.Run) -> bool:
    return nights.reached(row, job["depth"], job.get("report", ""))


def _bad(rows: dict[tuple[str, str], nights.Run], key: tuple[str, str]) -> bool:
    return key in rows and rows[key]["state"] in nights.BAD


def _level(row: nights.Run) -> int:
    """How deep a test went: ran, built, or less."""
    return 2 if "run_s" in row else 1 if "build_s" in row else 0


def _test(key: tuple[str, str], **more: str) -> dict[str, str]:
    name, platform = key
    return {"name": name} | ({"platform": platform} if platform else {}) | more


def _state(job: nights.Run, row: nights.Run) -> str:
    """As published: `passed` only if it reached the depth of its job."""
    return "not run" if row["state"] == "passed" and not _done(job, row) else row["state"]


def _compare(was: nights.Run, now: nights.Run) -> dict[str, list[dict[str, str]]]:
    """The tests of one job that are new, failed or repaired."""
    old, new = _there(was), _there(now)

    def repaired(key):
        if not (_bad(old, key) and _done(now, new[key])):
            return False
        # A test that failed while it ran is not repaired by a build alone.
        return (2 if now["depth"] == "run" else _level(new[key])) >= _level(old[key])

    return {
        "new": [_test(key, state=_state(now, new[key])) for key in sorted(new) if key not in old],
        "newly_failed": [
            _test(key, state=new[key]["state"])
            for key in sorted(new)
            if _bad(new, key) and not _bad(old, key)
        ],
        "repaired": [_test(key) for key in sorted(new) if repaired(key)],
    }


def _missing(earlier: list[tuple[str, nights.Run]], now: nights.Run) -> list[dict[str, str]]:
    """Tests of the earlier jobs (the oldest first) that are gone, with the last date."""
    there: dict[tuple[str, str], str] = {}
    done: dict[tuple[str, str], str] = {}
    for date, job in earlier:
        for key, row in _there(job).items():
            there[key] = date
            if _done(job, row):
                done[key] = date
    new = _there(now)
    skipped = {
        (name, platform): reason
        for reason, by_platform in now.get("skipped", {}).items()
        for platform, names in by_platform.items()
        for name in names
    }
    missing = []
    for key in sorted(there):
        if key not in new:
            more = {"state": "skipped", "reason": skipped[key]} if key in skipped else {}
            missing.append(_test(key, last_date=there[key], **more))
        # It is still there, but does not reach the depth of the job any more.
        elif key in done and not _done(now, new[key]) and not _bad(new, key):
            missing.append(_test(key, last_date=done[key], state=_state(now, new[key])))
    return missing
