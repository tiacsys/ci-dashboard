# SPDX-FileCopyrightText: 2026 TiaC Systems
# SPDX-License-Identifier: Apache-2.0
"""Check that each entry of projects.yaml fits the last runs of its repo."""

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from . import reports
from .github import GitHub, GitHubError, NotFound, TooLarge
from .projects import Job, Project
from .runs import BRANCH, EVENTS, all_items, main_runs, passed_pull_run, repo_problem
from .text import clean

RUNS = 20  # how far back the check looks, in runs of one workflow


@dataclass
class Result:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def check(projects: list[Project], github: GitHub) -> Result:
    result = Result()
    for project in projects:
        try:
            _Repo(project, github, result).check()
        except GitHubError as error:
            result.errors.append(f"{project.name}: {clean(error, 300)}")
        except Exception as error:  # a fault in one project must not stop the others
            fault = "of an unexpected form"
            if isinstance(error, KeyError):
                fault = f"without the field {clean(error)}"
            result.errors.append(f"{project.name}: GitHub sent an answer {fault}")
    return result


def _names(names: Iterable[str]) -> str:
    return ", ".join(f"'{clean(name)}'" for name in sorted(set(names))) or "none"


class _Repo:
    def __init__(self, project: Project, github: GitHub, result: Result) -> None:
        self.project = project
        self.github = github
        self.result = result
        self.base = f"/repos/{project.repo}"
        self._cache: dict[str, list[dict[str, Any]]] = {}

    def error(self, where: str, message: str) -> None:
        self.result.errors.append(f"{self.project.name}.{where}: {message}")

    def warning(self, where: str, message: str) -> None:
        self.result.warnings.append(f"{self.project.name}.{where}: {message}")

    def check(self) -> None:
        if not self.is_public():
            return
        night = self.project.night
        runs = self.runs(night.workflow, "night", (night.event,))
        if runs is not None and not runs:
            self.error(
                "night",
                f"'{night.workflow}' has no finished run on {BRANCH} with event '{night.event}'",
            )
        for job in self.project.jobs:
            self.check_job(job)
        self.check_pull_requests()

    def is_public(self) -> bool:
        # Nothing else is read from a repo that is not public.
        problem = repo_problem(self.github, self.project.repo)
        if problem:
            self.error("repo", problem)
        return not problem

    def runs(
        self, workflow: str, where: str, events: tuple[str, ...] = EVENTS
    ) -> list[dict[str, Any]] | None:
        """Return the last runs that count, or None if the workflow does not exist."""
        try:
            return main_runs(self.github, self.project.repo, workflow, RUNS, events)
        except NotFound:
            self.no_workflow(where, workflow, self.workflows())
            return None

    def workflows(self) -> list[str]:
        """The file names of all workflows of the repo."""
        found = all_items(self.github, f"{self.base}/actions/workflows", "workflows")
        return [item["path"].rsplit("/", 1)[-1] for item in found]

    def no_workflow(self, where: str, workflow: str, files: list[str]) -> None:
        self.error(where, f"no workflow '{workflow}'. Workflows: {_names(files)}")

    def check_pull_requests(self) -> None:
        pulls = self.project.pull_requests
        if not pulls:
            return
        files = self.workflows()
        for workflow in (pulls.workflow, *pulls.ignore):
            if workflow not in files:
                self.no_workflow("pull_requests", workflow, files)
        if pulls.workflow in files and not passed_pull_run(
            self.github, self.project.repo, pulls.workflow
        ):
            self.warning(
                "pull_requests", f"'{pulls.workflow}' has not passed in a pull request yet"
            )

    def of_run(self, run: int, what: str) -> list[dict[str, Any]]:
        """Return all jobs or artifacts of one run."""
        path = f"{self.base}/actions/runs/{int(run)}/{what}"
        if path not in self._cache:
            self._cache[path] = all_items(self.github, path, what)
        return self._cache[path]

    def check_job(self, job: Job) -> None:
        where = f"jobs.{job.name}"
        runs = self.runs(job.workflow, where)
        if runs is None:
            return
        if not runs:
            self.error(where, f"'{job.workflow}' has no finished run on {BRANCH}")
            return

        jobs_seen: set[str] = set()
        steps_seen: set[str] = set()
        job_found = False
        for run in runs:
            for found in self.of_run(run["id"], "jobs"):
                jobs_seen.add(found["name"])
                if found["name"] == job.job:
                    job_found = True
                    steps_seen.update(step["name"] for step in found.get("steps", []))
            if job.step in steps_seen:
                break

        last = f"the last runs of '{job.workflow}' ({len(runs)} checked)"
        if not job_found:
            self.error(where, f"no job '{clean(job.job)}' in {last}. Jobs: {_names(jobs_seen)}")
            return
        if job.step not in steps_seen:
            self.error(
                where,
                f"no step '{clean(job.step)}' in job '{clean(job.job)}' in {last}. "
                f"Steps: {_names(steps_seen)}",
            )
            return

        if job.report:
            self.check_report(job, runs, last)

    def check_report(self, job: Job, runs: list[dict[str, Any]], last: str) -> None:
        """Download the newest report of the job and convert it."""
        where = f"jobs.{job.name}"
        for run in runs:
            artifacts = self.of_run(run["id"], "artifacts")
            for name in job.report:
                found = [a for a in artifacts if a["name"] == name and not a["expired"]]
                if found:
                    newest = max(found, key=lambda a: a["created_at"])
                    self.convert(where, name, newest)
                    return
        self.warning(where, f"no report {_names(job.report)} in {last}")

    def convert(self, where: str, name: str, artifact: dict[str, Any]) -> None:
        """This also shows if the token may download the reports of the repo."""
        label = f"report '{clean(name)}'"
        try:
            if artifact["size_in_bytes"] > reports.MAX_ZIP:
                raise reports.ReportError("the archive is too large")
            path = f"{self.base}/actions/artifacts/{int(artifact['id'])}/zip"
            archive = self.github.download(path, reports.MAX_ZIP, artifact.get("digest"))
            values, unknown = reports.convert(archive)
        except NotFound:
            self.warning(where, f"GitHub deleted the {label}")
        except (reports.ReportError, TooLarge) as error:
            self.error(where, f"cannot convert the {label}: {clean(error)}")
        except GitHubError as error:
            self.error(where, f"cannot download the {label}: {clean(error, 300)}")
        else:
            if bad := values.get("bad_tests"):
                self.error(where, f"{label}: {bad} tests cannot be read")
            if unknown:
                self.warning(where, f"{label}: {unknown} tests with an unknown state")
