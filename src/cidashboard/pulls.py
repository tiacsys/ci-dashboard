# SPDX-FileCopyrightText: 2026 TiaC Systems
# SPDX-License-Identifier: Apache-2.0
"""Store the times of the checks of each pull request.

One file for each pull request and commit: `pulls/<project>/<number>-<commit>.json`.
A stored file is never changed. The rules: docs/collector.md.
"""

import datetime
import functools
import json
import re
from importlib import resources
from pathlib import Path
from typing import Any

import jsonschema

from .collect import Result, fault, is_late, seconds, steps_of, time_text, utc, write
from .github import GitHub, GitHubError, NotFound, RateLimited
from .projects import Project
from .runs import PAGES, PULL, all_items, passed_pull_runs, repo_problem
from .text import clean

FORMAT = 1
# The commits whose checks could not be stored, with the reason and the number of tries.
LEFT_OUT = "left-out.json"
# Checks belong together if GitHub created them so close to the test run.
TOGETHER = datetime.timedelta(minutes=10)
# A pull request can be created shortly after the run of its commit.
SLACK = datetime.timedelta(minutes=5)
TRIES = 3  # with such an answer. Then nobody asks GitHub for the commit again
PAUSE = datetime.timedelta(days=1)  # between two tries of an old commit
GIVE_UP = datetime.timedelta(days=7)  # then a check that still runs is not waited for
MAX_FAILURES = 5  # in a row, then the collector stops for this project
ENDED = ("success", "failure", "timed_out")  # not skipped, not replaced by a newer run

Run = dict[str, Any]
Key = tuple[str, str, int | None]  # the commit, the branch and the id of the fork


class _NotFinished(Exception):
    """A check still runs, or can still start."""


class _NoUse(Exception):
    """GitHub answered, and the answer says that the checks cannot be stored."""


def collect_pulls(
    projects: list[Project], github: GitHub, data: Path, since: datetime.date, result: Result
) -> None:
    """Add the new files and the problems to `result`."""
    for project in projects:
        if not project.pull_requests:
            continue
        result.pulls[project.name] = 0
        try:
            # `collect` has reported a repo that is not public.
            if not repo_problem(github, project.repo):
                _Collector(project, github, data, result).collect(since)
        except RateLimited as error:
            result.errors.append(f"{project.name}: {clean(error, 300)}. The next start continues")
            break  # the other projects would fail too
        except Exception as error:  # a fault in one project must not stop the others
            result.errors.append(f"{project.name}: pull requests: {fault(error)}")


@functools.cache
def pull_schema() -> jsonschema.Draft202012Validator:
    """The schema of a stored file."""
    schema = resources.files(__package__) / "pull.schema.json"
    return jsonschema.Draft202012Validator(json.loads(schema.read_text("utf-8")))


def pull_files(data: Path, project: str) -> list[Path]:
    """The stored files of the pull requests of a project."""
    files = (data / "pulls" / project).glob("*.json")
    return sorted(file for file in files if file.name != LEFT_OUT)


class _Collector:
    def __init__(self, project: Project, github: GitHub, data: Path, result: Result) -> None:
        self.project = project
        self.github = github
        self.data = data
        self.result = result
        self.base = f"/repos/{project.repo}"
        self.folder = data / "pulls" / project.name
        self.now = datetime.datetime.now(datetime.UTC)
        self.lists: dict[tuple[str, int], list[dict[str, Any]]] = {}

    def collect(self, since: datetime.date) -> None:
        name = self.project.name
        workflow = self.project.pull_requests.workflow
        tests, cut = passed_pull_runs(
            self.github, self.project.repo, workflow, since, self.now.date()
        )
        if cut:
            self.result.warnings.append(
                f"{name}: GitHub cuts the list of runs of '{workflow}' in pull requests. "
                "Some are missing"
            )
        left_out = self.left_out()
        known = {key for key, entry in left_out.items() if self.waits(entry)}
        known |= {
            _stored_key(json.loads(file.read_text("utf-8"))) for file in pull_files(self.data, name)
        }
        failures = 0  # in a row
        # Newest first. If a commit has more than one test run, the newest counts.
        for test in sorted(tests, key=_age, reverse=True):
            key = self.key(test)
            if key in known:
                continue
            known.add(key)
            where = f"{name}: checks of run {int(test['id'])}"
            reason = None
            try:
                record = self.record(test)
                write(self.data, self.folder / f"{record['pr']}-{record['commit']}.json", record)
                self.result.pulls[name] += 1
                failures = 0
                if left_out.pop(key, None):
                    self.write_left_out(left_out)
            except _NotFinished:
                if self.now - utc(test["run_started_at"]) > GIVE_UP:
                    reason = "a check did not end"
            except _NoUse as error:
                reason = str(error) if is_late(test) else None
            except RateLimited:
                raise
            except Exception as error:
                failures += 1
                self.result.warnings.append(f"{where}: {fault(error)}")
                # A failed request says nothing about this commit, also not "not found".
                if not isinstance(error, GitHubError | OSError) and is_late(test):
                    reason = fault(error)
            if reason:
                tries = left_out.get(key, {"tries": 0})["tries"] + 1
                left_out[key] = _names(key) | {
                    "reason": clean(reason),
                    "tries": tries,
                    "last": time_text(self.now),
                }
                self.write_left_out(left_out)
                state = "left out for good" if tries >= TRIES else f"not stored, try {tries}"
                self.result.warnings.append(f"{where}: {state}: {clean(reason)}")
            if failures == MAX_FAILURES:
                self.result.errors.append(
                    f"{name}: {MAX_FAILURES} failures in a row in pull requests, stopped"
                )
                return

    def left_out(self) -> dict[Key, dict[str, Any]]:
        path = self.folder / LEFT_OUT
        entries = json.loads(path.read_text("utf-8"))["commits"] if path.exists() else []
        return {_stored_key(entry): entry for entry in entries}

    def write_left_out(self, entries: dict[Key, dict[str, Any]]) -> None:
        content = {"format": FORMAT, "commits": list(entries.values())}
        write(self.data, self.folder / LEFT_OUT, content)

    def waits(self, entry: dict[str, Any]) -> bool:
        """Is it too early for the next try, or is there none?"""
        return entry["tries"] >= TRIES or self.now - utc(entry["last"]) < PAUSE

    def record(self, test: Run) -> dict[str, Any]:
        """All checks that belong to a test run."""
        if self.now - utc(test["created_at"]) < TOGETHER:
            raise _NotFinished
        pull = self.pull(test)
        closed = utc(pull["closed_at"]) if pull.get("closed_at") else None
        found = all_items(
            self.github,
            f"{self.base}/actions/runs",
            "workflow_runs",
            head_sha=test["head_sha"],
            event=PULL,
        )
        newest: dict[str, Run] = {}  # of each workflow
        for run in sorted(found, key=_age):
            file = _file(run)
            if file in self.project.pull_requests.ignore or not self.belongs(run, test, closed):
                continue
            if run["status"] != "completed":
                raise _NotFinished
            if run["conclusion"] in ENDED:
                newest[file] = run
        tested = next((run for run in found if run["id"] == test["id"]), None)
        if not tested or tested["conclusion"] != "success":
            raise _NotFinished  # it started again after GitHub made the list
        newest[_file(tested)] = tested

        runs = [values for run in newest.values() if (values := self.run(run))["jobs"]]
        if not runs:
            raise _NoUse("no job had a runner")
        record = {
            "format": FORMAT,
            "project": self.project.name,
            "pr": int(pull["number"]),
            "title": clean(pull["title"]),
            **_names(self.key(test)),
            "runs": runs,
        }
        pull_schema().validate(record)
        return record

    def key(self, test: Run) -> Key:
        """Two forks can have the same commit and branch. The name of a fork is not stored."""
        commit = test["head_sha"][:8]
        if not re.fullmatch("[0-9a-f]{8}", commit):
            raise ValueError("not a commit")
        head = test.get("head_repository") or {"full_name": "", "id": 0}  # it was deleted
        own = head["full_name"].lower() == self.project.repo.lower()
        return commit, clean(test["head_branch"]), None if own else int(head["id"])

    def belongs(self, run: Run, test: Run, closed: datetime.datetime | None) -> bool:
        if run["id"] == test["id"]:
            return True
        created = utc(run["created_at"])
        return (
            _source(run) == _source(test)
            and abs(created - utc(test["created_at"])) < TOGETHER
            # A run that starts when the pull request is closed is not a check of it.
            and not (closed and created >= closed > utc(test["created_at"]))
        )

    def run(self, run: Run) -> dict[str, Any]:
        attempt = int(run["run_attempt"])
        path = f"{self.base}/actions/runs/{int(run['id'])}/attempts/{attempt}/jobs"
        started = utc(run["run_started_at"])
        try:
            listed = all_items(self.github, path, "jobs")
        except NotFound:
            raise _NoUse(f"GitHub does not have the jobs of run {int(run['id'])}") from None
        jobs = []
        for job in listed:
            # Actions can add a report to a run as a job. It has no runner, and can come
            # days later. A job that was skipped or never started has none too.
            if not job.get("runner_id") or not job.get("started_at"):
                continue
            if not job.get("completed_at") or not job.get("conclusion"):
                raise _NotFinished
            values = {"job": clean(job["name"]), "conclusion": clean(job["conclusion"])}
            begin, end = utc(job["started_at"]), utc(job["completed_at"])
            # A repeated run lists the jobs that were not repeated with their old times.
            if attempt > 1 and end < started:
                values["copied"] = True
            else:
                seconds(values, "wait_s", run["run_started_at"], max(begin, started))
            # The clocks of GitHub are not exactly equal: a job can end before it starts.
            seconds(values, "ci_s", job["started_at"], max(begin, end))
            if steps := steps_of(job):
                values["steps"] = steps
            jobs.append(values)
        return {
            "workflow": _file(run),
            "name": clean(run["name"]),
            "run": int(run["id"]),
            "attempt": attempt,
            "conclusion": clean(run["conclusion"]),
            "created": time_text(utc(run["created_at"])),
            "started": time_text(started),
            "jobs": jobs,
        }

    def pull(self, test: Run) -> dict[str, Any]:
        """The pull request of a run. A run of a fork, or of a closed one, does not name it."""
        repo, branch, _ = _source(test)
        if not repo:
            raise _NoUse("the repo of the branch does not exist any more")
        start = utc(test["created_at"])
        before, after = [], []  # pull requests that existed at the start, and newer ones
        for page in range(1, PAGES + 1):
            pulls = self.pulls_of(repo, branch, page)
            # GitHub ignores a filter that it does not understand.
            found = [pull for pull in pulls if pull["head"]["ref"] == branch]
            before += [pull for pull in found if utc(pull["created_at"]) <= start]
            after += [pull for pull in found if start < utc(pull["created_at"]) <= start + SLACK]
            # A branch can have more than one pull request, one after the other.
            is_open = [
                pull for pull in before if not pull["closed_at"] or utc(pull["closed_at"]) >= start
            ]
            if is_open or len(pulls) < 100:
                break
        if best := is_open or before or after:
            return max(best, key=lambda pull: pull["number"])
        raise _NoUse("no pull request has this commit")

    def pulls_of(self, repo: str, branch: str, page: int) -> list[dict[str, Any]]:
        """One page of the pull requests of a branch, the newest first."""
        head = f"{repo.split('/')[0]}:{branch}"
        if (head, page) not in self.lists:
            self.lists[head, page] = self.github.get(
                f"{self.base}/pulls",
                state="all",
                head=head,
                sort="created",
                direction="desc",
                per_page=100,
                page=page,
            )
        return self.lists[head, page]


def _age(run: Run) -> tuple[str, int]:
    return run["created_at"], int(run["id"])


def _source(run: Run) -> tuple[str, str, str]:
    """The repo, branch and commit of a run. The repo is empty if it was deleted."""
    repo = (run.get("head_repository") or {}).get("full_name") or ""
    return repo, run["head_branch"], run["head_sha"]


def _names(key: Key) -> dict[str, Any]:
    """The fields of a key in a file."""
    commit, branch, fork = key
    return {"commit": commit, "branch": branch} | ({} if fork is None else {"fork": fork})


def _stored_key(entry: dict[str, Any]) -> Key:
    return entry["commit"], entry["branch"], entry.get("fork")


def _file(run: Run) -> str:
    """The file name of the workflow of a run."""
    return clean(run["path"].rsplit("/", 1)[-1].split("@")[0])
