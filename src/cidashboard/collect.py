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

import jsonschema

from . import reports
from .github import GitHub, GitHubError, NotFound, RateLimited, TooLarge
from .projects import Job, Planned, Project
from .runs import BRANCH, all_items, repo_problem, runs_since
from .text import clean

FORMAT = 1
# When the runs of each project were read the last time: {project: time}.
COLLECTED = "collected.json"
MAX_FAILURES = 5  # in a row, then the collector stops for this project
# A run that still cannot be stored after this time is an error, not a warning.
LATE = datetime.timedelta(days=1)
# An artifact belongs to the job and attempt in whose time it was made.
SLACK = datetime.timedelta(seconds=5)  # the clocks of GitHub are not exactly equal


@dataclass
class Result:
    stored: dict[str, int] = field(default_factory=dict)  # new files of each project
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    converted: dict[str, int] = field(default_factory=dict)  # stored runs that got tests
    pulls: dict[str, int] = field(default_factory=dict)  # new files of pull requests
    limited: bool = False  # the request limit of GitHub is used up


class _NotFinished(Exception):
    """A job of the run has no result yet, or the run has no job."""

    def __init__(self, jobs: int) -> None:
        super().__init__()
        self.jobs = jobs


def collect(projects: list[Project], github: GitHub, data: Path, since: datetime.date) -> Result:
    result = Result()
    for project in projects:
        result.stored[project.name] = 0
        start = datetime.datetime.now(datetime.UTC)
        try:
            if _collect_project(project, github, data, since, result):
                _collected(data, project.name, start)
        except RateLimited as error:
            result.errors.append(f"{project.name}: {clean(error, 300)}. The next start continues")
            result.limited = True
            break  # the other projects would fail too
        except GitHubError as error:
            result.errors.append(f"{project.name}: {clean(error, 300)}")
        except Exception as error:  # a fault in one project must not stop the others
            result.errors.append(f"{project.name}: {fault(error)}")
    return result


def _collected(data: Path, project: str, time: datetime.datetime) -> None:
    path = data / COLLECTED
    times = json.loads(path.read_text("utf-8")) if path.exists() else {}
    write(data, path, times | {project: time_text(time)})


def fault(error: Exception) -> str:
    if isinstance(error, GitHubError | OSError):
        return clean(error, 300)
    if isinstance(error, jsonschema.ValidationError):
        return "the values do not fit the schema"
    if isinstance(error, KeyError):
        return f"GitHub sent an answer without the field {clean(error)}"
    return "GitHub sent an answer of an unexpected form"


def _collect_project(
    project: Project, github: GitHub, data: Path, since: datetime.date, result: Result
) -> bool:
    """Store the new runs. Return true if all lists of runs were read."""
    problem = repo_problem(github, project.repo)
    if problem:
        result.errors.append(f"{project.name}: {problem}")
        return False
    _convert_again(project, github, data, result)

    found: list[tuple[str, dict[str, Any]]] = []
    complete = True
    for workflow in dict.fromkeys([project.night.workflow, *(j.workflow for j in project.jobs)]):
        try:
            runs, cut = runs_since(github, project.repo, workflow, since)
        except NotFound:
            result.errors.append(f"{project.name}: no workflow '{workflow}'")
            complete = False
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
                record = _record(project, github, workflow, run, attempt, name, result)
                write(data, path, record)
            except _NotFinished as state:
                late = state.jobs and is_late(run)
                messages = result.errors if late else result.warnings
                messages.append(f"{name}: not finished, the next start takes it")
            except RateLimited:
                raise
            except Exception as error:
                messages = result.errors if is_late(run) else result.warnings
                messages.append(f"{name}: {fault(error)}")
                failures += 1
                if failures == MAX_FAILURES:
                    result.errors.append(
                        f"{project.name}: {MAX_FAILURES} failures in a row, stopped"
                    )
                    return False
            else:
                failures = 0
                result.stored[project.name] += 1
    return complete


def is_late(run: dict[str, Any]) -> bool:
    """Did the last attempt of the run start more than a day ago?"""
    try:
        started = utc(run.get("run_started_at") or run["created_at"])
    except (KeyError, TypeError, ValueError):
        return True
    return datetime.datetime.now(datetime.UTC) - started > LATE


def run_file(data: Path, project: str, run: dict[str, Any], attempt: int) -> Path:
    """The month is that of the first attempt."""
    month = utc(run["created_at"]).strftime("%Y-%m")
    return data / "runs" / project / month / f"{int(run['id'])}-{int(attempt)}.json"


def _record(
    project: Project,
    github: GitHub,
    workflow: str,
    run: dict[str, Any],
    attempt: int,
    name: str,
    result: Result,
) -> dict[str, Any]:
    base = f"/repos/{project.repo}/actions/runs/{int(run['id'])}"
    if int(run["run_attempt"]) > 1:
        # The list has the values of the last attempt.
        run = github.get(f"{base}/attempts/{attempt}")
    jobs = all_items(github, f"{base}/attempts/{attempt}/jobs", "jobs")
    # A stored file is never changed. So wait until all results are there.
    if not jobs or any(j["status"] != "completed" or not j["conclusion"] for j in jobs):
        raise _NotFinished(len(jobs))

    created = utc(run["created_at"])
    ends = [utc(job["completed_at"]) for job in jobs if job.get("completed_at")]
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
            record["planned"] = time_text(planned)
    record["created"] = time_text(created)
    if ended:
        record["ended"] = time_text(ended)
    logs_until = (ended or created) + datetime.timedelta(days=project.logs_days)
    record["logs_until"] = logs_until.date().isoformat()

    wanted = {job.job: job for job in project.jobs if job.workflow == workflow}
    # A re-run of failed jobs lists the other jobs again, with their old times.
    again = utc(run["run_started_at"]) if attempt > 1 else None
    record["jobs"] = []
    artifacts = None
    for job in jobs:
        entry = wanted.get(job["name"])
        if not entry:
            continue
        values = _job(entry, job, again)
        if entry.report and job.get("runner_id"):
            if artifacts is None:
                artifacts = all_items(github, f"{base}/artifacts", "artifacts")
            where = f"{name}, job '{entry.name}'"
            values |= _tests(project, github, entry, job, artifacts, where, result)
        record["jobs"].append(values)
    reports.run_schema().validate(record)
    return record


def _tests(
    project: Project,
    github: GitHub,
    entry: Job,
    job: dict[str, Any],
    artifacts: list[dict[str, Any]],
    where: str,
    result: Result,
) -> dict[str, Any]:
    """The tests from the report of the job, or nothing if there is no report.

    A failed download raises GitHubError: then the run is not stored, and the
    next start tries again. A report that cannot be converted gives the field
    `report_error`, and one with tests that cannot be read gives `bad_tests`.
    The run is stored, and `_convert_again` tries such a report later.
    """
    artifact = _artifact(entry, job, artifacts)
    if not artifact:
        return {}
    label = f"{where}: report '{clean(artifact['name'])}'"
    try:
        if artifact["size_in_bytes"] > reports.MAX_ZIP:
            values = {"report_error": "the archive is too large"}
        else:
            digest = artifact.get("digest")
            values = _convert(github, project.repo, int(artifact["id"]), digest, label, result)
    except NotFound:
        return {}  # GitHub deleted it
    if fault := _incomplete(values):
        values["report_id"] = int(artifact["id"])
        result.errors.append(f"{label}: {fault}. Stored so; the next starts try again")
    return {"report": clean(artifact["name"])} | values


def _convert(
    github: GitHub, repo: str, artifact: int, digest: str | None, label: str, result: Result
) -> dict[str, Any]:
    """Download a report and convert it: `tests`, or `report_error`."""
    try:
        path = f"/repos/{repo}/actions/artifacts/{artifact}/zip"
        values, unknown = reports.convert(github.download(path, reports.MAX_ZIP, digest))
    except (reports.ReportError, TooLarge) as error:
        return {"report_error": clean(error)}
    if unknown:
        result.warnings.append(f"{label}: {unknown} tests with an unknown state")
    return values


def _incomplete(values: dict[str, Any]) -> str:
    """Why the tests of a report are not all there, or an empty text."""
    if "report_error" in values:
        return values["report_error"]
    if "bad_tests" in values:
        return f"{values['bad_tests']} tests cannot be read and are left out"
    return ""


def _convert_again(project: Project, github: GitHub, data: Path, result: Result) -> None:
    """Try the stored runs again whose report did not give all its tests.

    This is the one case in which a stored file changes. It ends when the report
    can be converted completely, or when GitHub does not have it any more.
    """
    for path in sorted((data / "runs" / project.name).glob("*/*.json")):
        text = path.read_text("utf-8")
        if '"report_id"' not in text:
            continue
        record = json.loads(text)
        changed = False
        for job in record["jobs"]:
            if "report_id" not in job:
                continue
            label = f"{project.name}: run {record['run']}, job '{job['job']}'"
            try:
                values = _convert(github, project.repo, job["report_id"], None, label, result)
            except NotFound:
                del job["report_id"]
                changed = True
                result.warnings.append(f"{label}: GitHub deleted the report. It stays so")
                continue
            except RateLimited:
                if changed:
                    write(data, path, record)
                raise
            except GitHubError as error:
                result.warnings.append(f"{label}: {clean(error, 300)}")
                continue
            if fault := _incomplete(values):
                result.warnings.append(f"{label}: still: {fault}")
            # Take the new result only if it has more than the stored one.
            if "report_error" in values or (
                "tests" in job
                and values.get("bad_tests", 0) >= job.get("bad_tests", 0)
                and "bad_tests" in values
            ):
                continue
            for key in ("report_error", "bad_tests", "tests", "skipped"):
                job.pop(key, None)
            if "bad_tests" not in values:
                del job["report_id"]
            job |= values
            changed = True
            result.converted[project.name] = result.converted.get(project.name, 0) + 1
        if changed:
            reports.run_schema().validate(record)
            write(data, path, record)


def _artifact(
    entry: Job, job: dict[str, Any], artifacts: list[dict[str, Any]]
) -> dict[str, Any] | None:
    """The first name of the entry that the job uploaded."""
    if not job.get("started_at") or not job.get("completed_at"):
        return None
    start = utc(job["started_at"]) - SLACK
    end = utc(job["completed_at"]) + SLACK
    for name in entry.report:
        found = [
            artifact
            for artifact in artifacts
            if artifact["name"] == name
            and not artifact["expired"]
            and start <= utc(artifact["created_at"]) <= end
        ]
        if found:
            return max(found, key=lambda artifact: artifact["created_at"])
    return None


def _job(entry: Job, job: dict[str, Any], again: datetime.datetime | None) -> dict[str, Any]:
    """The times and results of one job of projects.yaml.

    `again` is the start of a repeated attempt.
    """
    record: dict[str, Any] = {
        "job": entry.name,
        "depth": entry.depth,  # projects.yaml can change later
        "conclusion": clean(job["conclusion"]),
    }
    # GitHub gives no steps for old runs. Then nothing is known about them.
    steps = job.get("steps")
    if steps:
        failed = next((s["name"] for s in steps if s.get("conclusion") == "failure"), None)
        record["failed_step"] = None if failed is None else clean(failed)
        test_step = next((s for s in steps if s["name"] == entry.step), None)
        if test_step and test_step.get("conclusion"):
            record["test_step"] = clean(test_step["conclusion"])

    copied = bool(again and job.get("completed_at") and utc(job["completed_at"]) < again)
    if copied:
        record["copied"] = True

    # A job without a runner never started. GitHub gives it a start time anyway.
    if job.get("runner_id") and job.get("started_at"):
        if not copied:
            seconds(record, "wait_s", job.get("created_at"), utc(job["started_at"]))
        if job.get("completed_at"):
            seconds(record, "ci_s", job["started_at"], utc(job["completed_at"]))
    if found := steps_of(job):
        record["steps"] = found
    return record


def steps_of(job: dict[str, Any]) -> list[dict[str, Any]]:
    """The steps that ended. Their start counts from the start of the job."""
    found = []
    for step in job.get("steps") or []:
        if not step.get("conclusion"):
            continue
        values = {"name": clean(step["name"]), "conclusion": clean(step["conclusion"])}
        if step["conclusion"] != "skipped" and step.get("started_at"):
            start = utc(step["started_at"])
            seconds(values, "start_s", job.get("started_at"), start)
            if step.get("completed_at"):
                seconds(values, "duration_s", step["started_at"], utc(step["completed_at"]))
        found.append(values)
    return found


def seconds(record: dict, key: str, start: str | None, end: datetime.datetime) -> None:
    if start:
        seconds = int((end - utc(start)).total_seconds())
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


def utc(text: str) -> datetime.datetime:
    return datetime.datetime.fromisoformat(text).astimezone(datetime.UTC)


def time_text(time: datetime.datetime) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ")


def write(data: Path, path: Path, record: dict[str, Any]) -> None:
    """Write the whole file or nothing."""
    path.parent.mkdir(parents=True, exist_ok=True)
    # Outside of runs/: a file that a stop leaves here is never committed.
    with tempfile.NamedTemporaryFile("w", dir=data, suffix=".tmp", delete=False) as file:
        json.dump(record, file, separators=(",", ":"))
        file.write("\n")
    os.replace(file.name, path)
