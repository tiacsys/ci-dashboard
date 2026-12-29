# SPDX-FileCopyrightText: 2026 TiaC Systems
# SPDX-License-Identifier: Apache-2.0
"""Store each finished run of `main` that is not stored yet.

One file for each run and attempt: `runs/<project>/<month>/<run>-<attempt>.json`.
A stored file is never changed.
"""

import datetime
import json
import os
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .github import GitHub, GitHubError, NotFound
from .projects import Job, Planned, Project
from .runs import BRANCH, all_items, repo_problem, runs_since
from .text import clean

FORMAT = 1
MAX_FAILURES = 5  # in a row, then the collector stops for this project


@dataclass
class Result:
    stored: dict[str, int] = field(default_factory=dict)  # new files of each project
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


class _NotFinished(Exception):
    """A job of the run has no result yet."""


def collect(projects: list[Project], github: GitHub, data: Path, since: datetime.date) -> Result:
    result = Result()
    for project in projects:
        result.stored[project.name] = 0
        try:
            _collect_project(project, github, data, since, result)
        except GitHubError as error:
            result.errors.append(f"{project.name}: {clean(error, 300)}")
        except Exception as error:  # a fault in one project must not stop the others
            result.errors.append(f"{project.name}: {_fault(error)}")
    return result


def _fault(error: Exception) -> str:
    if isinstance(error, GitHubError | OSError):
        return clean(error, 300)
    if isinstance(error, KeyError):
        return f"GitHub sent an answer without the field {clean(error)}"
    return "GitHub sent an answer of an unexpected form"


def _collect_project(
    project: Project, github: GitHub, data: Path, since: datetime.date, result: Result
) -> None:
    problem = repo_problem(github, project.repo)
    if problem:
        result.errors.append(f"{project.name}: {problem}")
        return

    found: list[tuple[str, dict[str, Any]]] = []
    for workflow in dict.fromkeys([project.night.workflow, *(j.workflow for j in project.jobs)]):
        try:
            runs, cut = runs_since(github, project.repo, workflow, since)
        except NotFound:
            result.errors.append(f"{project.name}: no workflow '{workflow}'")
            continue
        if cut:
            result.warnings.append(
                f"{project.name}: GitHub cuts the list of runs of '{workflow}'. "
                "Some runs are missing: use a smaller --days"
            )
        found += [(workflow, run) for run in runs]

    failures = 0  # in a row
    # Newest first: then broken old runs cannot keep the new ones out.
    for workflow, run in sorted(found, key=lambda item: item[1]["created_at"], reverse=True):
        for attempt in range(1, int(run["run_attempt"]) + 1):
            path = run_file(data, project.name, run, attempt)
            if path.exists():
                continue
            name = f"{project.name}: run {int(run['id'])}, attempt {attempt}"
            try:
                _write(data, path, _record(project, github, workflow, run, attempt))
            except _NotFinished:
                result.warnings.append(f"{name}: not finished, the next start takes it")
            except Exception as error:
                result.warnings.append(f"{name}: {_fault(error)}")
                failures += 1
                if failures == MAX_FAILURES:
                    result.errors.append(
                        f"{project.name}: {MAX_FAILURES} failures in a row, stopped"
                    )
                    return
            else:
                failures = 0
                result.stored[project.name] += 1


def run_file(data: Path, project: str, run: dict[str, Any], attempt: int) -> Path:
    """The month is that of the first attempt."""
    month = _time(run["created_at"]).strftime("%Y-%m")
    return data / "runs" / project / month / f"{int(run['id'])}-{int(attempt)}.json"


def _record(
    project: Project,
    github: GitHub,
    workflow: str,
    run: dict[str, Any],
    attempt: int,
) -> dict[str, Any]:
    base = f"/repos/{project.repo}/actions/runs/{int(run['id'])}"
    if int(run["run_attempt"]) > 1:
        # The list has the values of the last attempt.
        run = github.get(f"{base}/attempts/{attempt}")
    jobs = all_items(github, f"{base}/attempts/{attempt}/jobs", "jobs")
    # A stored file is never changed. So wait until all results are there.
    if not jobs or any(j["status"] != "completed" or not j["conclusion"] for j in jobs):
        raise _NotFinished

    created = _time(run["created_at"])
    ends = [_time(job["completed_at"]) for job in jobs if job.get("completed_at")]
    ended = max(ends, default=None)
    commit = run["head_sha"][:8]
    if not re.fullmatch("[0-9a-f]{8}", commit):
        raise ValueError("not a commit")

    record: dict[str, Any] = {
        "format": FORMAT,
        "project": project.name,
        "workflow": workflow,
        "run": int(run["id"]),
        "attempt": attempt,
        "event": clean(run["event"]),
        "branch": BRANCH,
        "commit": commit,
        "conclusion": clean(run["conclusion"]),
    }
    night = project.night
    if attempt == 1 and workflow == night.workflow and run["event"] == "schedule":
        planned = planned_start(night.planned, created)
        if planned:
            record["planned"] = _text(planned)
    record["created"] = _text(created)
    if ended:
        record["ended"] = _text(ended)
    logs_until = (ended or created) + datetime.timedelta(days=project.logs_days)
    record["logs_until"] = logs_until.date().isoformat()

    wanted = {job.job: job for job in project.jobs if job.workflow == workflow}
    # A re-run of failed jobs lists the other jobs again, with their old times.
    again = _time(run["run_started_at"]) if attempt > 1 else None
    record["jobs"] = [_job(wanted[j["name"]], j, again) for j in jobs if j["name"] in wanted]
    return record


def _job(entry: Job, job: dict[str, Any], again: datetime.datetime | None) -> dict[str, Any]:
    """The values of one job of projects.yaml. The tests of the job belong here.

    `again` is the start of a repeated attempt.
    """
    record: dict[str, Any] = {"job": entry.name, "conclusion": clean(job["conclusion"])}
    # GitHub gives no steps for old runs. Then nothing is known about them.
    steps = job.get("steps")
    if steps:
        failed = next((s["name"] for s in steps if s.get("conclusion") == "failure"), None)
        record["failed_step"] = None if failed is None else clean(failed)
        test_step = next((s for s in steps if s["name"] == entry.step), None)
        if test_step and test_step.get("conclusion"):
            record["test_step"] = clean(test_step["conclusion"])

    copied = bool(again and job.get("completed_at") and _time(job["completed_at"]) < again)
    if copied:
        record["copied"] = True

    # A job without a runner never started. GitHub gives it a start time anyway.
    if job.get("runner_id") and job.get("started_at"):
        if not copied:
            _seconds(record, "wait_s", job.get("created_at"), _time(job["started_at"]))
        if job.get("completed_at"):
            _seconds(record, "ci_s", job["started_at"], _time(job["completed_at"]))
    return record


def _seconds(record: dict, key: str, start: str | None, end: datetime.datetime) -> None:
    if start:
        seconds = int((end - _time(start)).total_seconds())
        if seconds >= 0:
            record[key] = seconds


def planned_start(
    planned: tuple[Planned, ...], created: datetime.datetime
) -> datetime.datetime | None:
    """Return the last planned time at or before `created`."""
    for line in reversed(planned):
        day = created.astimezone(line.zone).date()
        for date in (day, day - datetime.timedelta(days=1)):
            start = datetime.datetime.combine(date, line.time, line.zone)
            if date >= line.from_date and start <= created:
                return start.astimezone(datetime.UTC)
    return None


def _time(text: str) -> datetime.datetime:
    return datetime.datetime.fromisoformat(text).astimezone(datetime.UTC)


def _text(time: datetime.datetime) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ")


def _write(data: Path, path: Path, record: dict[str, Any]) -> None:
    """Write the whole file or nothing."""
    path.parent.mkdir(parents=True, exist_ok=True)
    # Outside of runs/: a file that a stop leaves here is never committed.
    with tempfile.NamedTemporaryFile("w", dir=data, suffix=".tmp", delete=False) as file:
        json.dump(record, file, separators=(",", ":"))
        file.write("\n")
    os.replace(file.name, path)
