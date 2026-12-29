# SPDX-FileCopyrightText: 2026 TiaC Systems
# SPDX-License-Identifier: Apache-2.0
"""Combine the stored runs into nights with a state. The rules: docs/states.md.

This reads only the stored files. So a change of a rule also changes old nights.
"""

import datetime
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .collect import planned_start
from .projects import Job, Planned, Project

FAILED = "failed"
NO_TEST = "no-test-ran"
NO_FIT = "entry-does-not-fit"
NO_REPORT = "no-report"
PASSED = "passed"
# The worst state first. A night has the worst state of its jobs.
STATES = (FAILED, NO_TEST, NO_FIT, NO_REPORT, PASSED)

FOLLOW = datetime.timedelta(seconds=60)  # a following run is created so soon after the lead run
FOLLOW_EVENTS = ("workflow_run", "workflow_dispatch")
WAIT = datetime.timedelta(hours=24)  # then a job that did not start counts
BAD = ("failed", "error", "blocked")  # twister counts blocked tests as failed

Run = dict[str, Any]


@dataclass(frozen=True)
class Night:
    night: int  # the id of the lead run
    started: datetime.datetime
    commit: str
    state: str | None  # None while the night runs
    jobs: dict[str, dict[str, Any]]  # without the jobs that still run
    date: datetime.date | None = None  # of the planned start
    others: tuple[str, ...] = ()  # stored jobs that the entry does not have
    duration_s: int | None = None  # from the planned start to the last end. None while it runs
    # Jobs that ended before their tests. None if the stored files do not say it for each job.
    stopped_early: tuple[str, ...] | None = None

    @property
    def running(self) -> bool:
        return self.state is None


def load(data: Path, project: str) -> list[Run]:
    """Return the stored runs of a project."""
    return [
        json.loads(path.read_text("utf-8"))
        for path in sorted((data / "runs" / project).glob("*/*.json"))
    ]


def nights(
    project: Project, runs: list[Run], now: datetime.datetime, hidden: frozenset[int] = frozenset()
) -> list[Night]:
    """Return the nights of a project, the oldest first. `hidden` has run ids.

    A night has the date of the last planned start before its lead run. If two
    lead runs have the same date, the newest wins.
    """
    attempts: dict[int, list[Run]] = {}
    for run in sorted(runs, key=lambda run: run["attempt"]):
        if run["run"] not in hidden:
            attempts.setdefault(run["run"], []).append(run)
    last = [found[-1] for found in attempts.values()]  # the last attempt counts

    night = project.night
    leads = sorted(
        (r for r in last if r["workflow"] == night.workflow and r["event"] == night.event),
        key=lambda run: (_created(attempts[run["run"]]), run["run"]),
    )
    # When the stored runs have each job and each workflow for the first time.
    first_job: dict[str, datetime.datetime] = {}
    first_workflow: dict[str, datetime.datetime] = {}
    for run in last:
        created = _created(attempts[run["run"]])
        workflow = run["workflow"]
        first_workflow[workflow] = min(created, first_workflow.get(workflow, created))
        for job in run["jobs"]:
            first_job[job["job"]] = min(created, first_job.get(job["job"], created))
    by_date: dict[object, tuple[datetime.date | None, Run]] = {}
    for lead in leads:  # the newest is the last
        date = _date(project, _created(attempts[lead["run"]]))
        by_date.pop(date, None)
        by_date[date or lead["run"]] = (date, lead)
    dates = [date for date, _ in by_date.values()]
    leads = [lead for _, lead in by_date.values()]
    starts = [_created(attempts[lead["run"]]) for lead in leads]

    result = []
    for lead, date, started, later in zip(leads, dates, starts, [*starts[1:], None], strict=False):
        ends = [_time(run["ended"]) for run in attempts[lead["run"]] if "ended" in run]
        followers = _followers(project, lead, ends, last, attempts)
        waits = now - (max(ends, default=started)) < WAIT
        jobs: dict[str, dict[str, Any]] = {}
        early: dict[str, bool | None] = {}
        running = False
        for entry in project.jobs:
            run = lead if entry.workflow == night.workflow else followers.get(entry.workflow)
            found = next((j for j in run["jobs"] if j["job"] == entry.name), None) if run else None
            since = first_job.get(entry.name) if run else first_workflow.get(entry.workflow)
            if found:
                jobs[entry.name] = job_result(entry, found) | {"run": run["run"]}
                early[entry.name] = _stopped_early(found, jobs[entry.name]["state"])
            elif later and since and since >= later:
                continue  # the entry got this job after this night
            elif run is None and waits:
                running = True
            elif run is None and entry.workflow in first_workflow:
                jobs[entry.name] = {"state": NO_TEST, "depth": entry.depth}
                early[entry.name] = True
            else:
                jobs[entry.name] = {"state": NO_FIT, "depth": entry.depth}
                early[entry.name] = None
        state = None if running else _worst(job["state"] for job in jobs.values())
        names = {entry.name for entry in project.jobs}
        stored_jobs = (job["job"] for run in [lead, *followers.values()] for job in run["jobs"])
        others = tuple(sorted(set(stored_jobs) - names))
        stopped = None
        if None not in early.values():
            stopped = tuple(name for name, value in early.items() if value)
        duration = None
        if not running:
            duration = _duration(attempts[lead["run"]][0], [lead, *followers.values()])
        result.append(
            Night(
                lead["run"],
                started,
                lead["commit"],
                state,
                jobs,
                date,
                others,
                duration,
                stopped,
            )
        )
    return result


def _stopped_early(job: Run, state: str) -> bool | None:
    """Did a job end before or in its tests? None if nothing says it: its time is no evidence."""
    if state == NO_TEST or (job.get("failed_step") and job.get("test_step") == "skipped"):
        return True
    if job.get("test_step") == "cancelled":  # by a person, or at the time limit
        return True
    return False if "tests" in job or "test_step" in job else None


def _duration(first: Run, runs: list[Run]) -> int | None:
    """Seconds from the planned start of the first attempt, or from its start, to the last end."""
    ends = [_time(run["ended"]) for run in runs if "ended" in run]
    if not ends:
        return None
    start = _time(first.get("planned", first["created"]))
    return int((max(ends) - start).total_seconds())


def latest(found: list[Night]) -> Night | None:
    """The newest night that is complete."""
    return next((night for night in reversed(found) if not night.running), None)


def last_good(found: list[Night]) -> Night | None:
    return next((night for night in reversed(found) if night.state == PASSED), None)


def row_of_state(found: list[Night], name: str) -> tuple[Night, int]:
    """The first of the last nights with the state that the job has now, and their number."""
    state = found[-1].jobs[name]["state"]
    count = 0
    for night in reversed(found):
        if night.jobs.get(name, {}).get("state") != state:
            break
        first, count = night, count + 1
    return first, count


def stored(name: str, job: dict[str, Any], runs: dict[int, Run]) -> Run | None:
    """The stored job of a job of a night. `runs` has the last attempt of each run."""
    jobs = runs[job["run"]]["jobs"] if "run" in job else []
    return next((found for found in jobs if found["job"] == name), None)


def missing(project: Project, found: list[Night], now: datetime.datetime) -> list[datetime.date]:
    """Return the dates without a night: the next planned start has passed.

    It counts from the first night. A project without planned starts has none.
    """
    planned = project.night.planned
    have = {night.date for night in found if night.date}
    if not planned or not have:
        return []
    day = datetime.timedelta(days=1)
    date, result = min(have) + day, []
    while _slot(planned, date + day) <= now:
        if date not in have:
            result.append(date)
        date += day
    return result


def _slot(planned: tuple[Planned, ...], date: datetime.date) -> datetime.datetime:
    """The planned start of a date."""
    line = [line for line in planned if line.from_date <= date][-1]
    return datetime.datetime.combine(date, line.time, line.zone).astimezone(datetime.UTC)


def _date(project: Project, started: datetime.datetime) -> datetime.date | None:
    """The date of the last planned start before `started`, in the zone of the project."""
    planned = project.night.planned
    slot = planned_start(planned, started)
    return slot.astimezone(planned[-1].zone).date() if slot else None


def job_result(entry: Job, job: Run) -> dict[str, Any]:
    """The state of a stored job, its numbers of tests, and the failed step of a red job.

    A job can be `failed` with 0 failed tests. Then the step says why.
    """
    depth = job["depth"]  # of the time of the run
    rows = rows_of(job)
    bad = sum(row["state"] in BAD for row in rows.values())
    done = {key for key, row in rows.items() if reached(row, depth, job.get("report", ""))}
    good = len(done)
    skipped = {
        (name, platform)
        for by_platform in job.get("skipped", {}).values()
        for platform, names in by_platform.items()
        for name in names
    } | {key for key, row in rows.items() if row["state"] == "skipped"}
    skipped -= {key for key, row in rows.items() if row["state"] != "skipped"}

    not_run = sum(
        key not in done and row["state"] not in (*BAD, "skipped") for key, row in rows.items()
    )
    result: dict[str, Any] = {"state": _job_state(job, bad, good), "depth": depth}
    if "tests" in job:
        result |= {"passed": good, "failed": bad, "skipped": len(skipped), "not_run": not_run}
    if job.get("failed_step"):
        result["failed_step"] = job["failed_step"]
    return result


def _job_state(job: Run, bad: int, good: int) -> str:
    """The first rule that matches."""
    green = job["conclusion"] == "success"
    if bad or (good and not green):
        return FAILED
    # GitHub gives no steps for old runs.
    steps = "failed_step" in job
    started = "ci_s" in job and job.get("test_step") != "skipped"
    # The step of the entry is not in the job: it has another name now.
    if steps and started and "test_step" not in job and "tests" not in job:
        return NO_FIT
    if not started and "tests" not in job:
        return NO_TEST
    if "report_error" in job or "bad_tests" in job or "tests" not in job:
        return NO_REPORT
    return PASSED if good else NO_TEST


def rows_of(job: Run) -> dict[tuple[str, str], Run]:
    """One row for each test and platform: failed wins, then the greatest depth."""

    def rank(row: Run) -> tuple[bool, bool, bool, bool]:
        return (
            row["state"] in BAD,
            "run_s" in row,
            "build_s" in row,
            row["state"] == "passed",
        )

    rows: dict[tuple[str, str], Run] = {}
    for row in job.get("tests", []):
        key = (row["name"], row.get("platform", ""))
        if key not in rows or rank(row) > rank(rows[key]):
            rows[key] = row
    return rows


def reached(row: Run, depth: str, report: str) -> bool:
    """Did the test pass at the depth that the job must reach?"""
    if depth == "run":
        # Another tool than twister has no platforms, and gives no time for a fast test.
        other = "platform" not in row and not report.startswith("twister")
        return row["state"] == "passed" and ("run_s" in row or other)
    if row["state"] not in ("passed", "not run"):
        return False
    # A JUnit report cannot tell "built" from "configured": the depth says it.
    if depth == "build" and report.endswith(".json"):
        return "build_s" in row or "run_s" in row
    return True


def _followers(
    project: Project,
    lead: Run,
    ends: list[datetime.datetime],
    last: list[Run],
    attempts: dict[int, list[Run]],
) -> dict[str, Run]:
    """The runs of this night that are not the lead run, by workflow."""
    found: dict[str, Run] = {}
    for run in sorted(last, key=lambda run: _created(attempts[run["run"]])):
        if run["run"] == lead["run"] or run["workflow"] == project.night.workflow:
            continue
        created = _created(attempts[run["run"]])
        if project.night.event == "push" and run["event"] == "push":
            belongs = run["commit"] == lead["commit"]
        else:
            belongs = run["event"] in FOLLOW_EVENTS and any(
                datetime.timedelta() <= created - end <= FOLLOW for end in ends
            )
        if belongs:
            found[run["workflow"]] = run
    return found


def _worst(states) -> str:
    return min(states, key=STATES.index, default=NO_FIT)


def _created(attempts: list[Run]) -> datetime.datetime:
    return _time(attempts[0]["created"])


def _time(text: str) -> datetime.datetime:
    return datetime.datetime.fromisoformat(text)
