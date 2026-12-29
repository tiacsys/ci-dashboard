# SPDX-FileCopyrightText: 2026 TiaC Systems
# SPDX-License-Identifier: Apache-2.0
import dataclasses

import pytest

from cidashboard import projects
from cidashboard.check import check
from cidashboard.github import GitHubError, NotFound

from .conftest import ROOT, archive

BRIDLE, AFFIRMATRIX = projects.load(ROOT / "projects.yaml")


def with_job(project, name, **changes):
    jobs = tuple(
        dataclasses.replace(job, **changes) if job.name == name else job for job in project.jobs
    )
    return dataclasses.replace(project, jobs=jobs)


def test_both_projects_pass(github):
    result = check([BRIDLE, AFFIRMATRIX], github)
    assert result.errors == []
    # affirmatrix does not upload its report yet.
    assert result.warnings == [
        "affirmatrix.jobs.tests: no report 'test-report-3.14' "
        "in the last runs of 'checks.yml' (1 checked)"
    ]


def test_runs_of_main_only(github):
    check([BRIDLE], github)
    runs = [params for path, params in github.calls if path.endswith("/runs")]
    [pull] = [params for params in runs if params["event"] == "pull_request"]
    assert pull["per_page"] == 1
    runs.remove(pull)
    assert runs and all(params["branch"] == "main" for params in runs)
    assert runs[0]["event"] == "schedule"


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        (
            {"workflow": "qa-integratoin.yml"},
            "bridle.jobs.samples: no workflow 'qa-integratoin.yml'. Workflows: ",
        ),
        (
            {"job": "Run tests for samples"},
            "bridle.jobs.samples: no job 'Run tests for samples' in the last runs of "
            "'qa-integration.yml' (2 checked). Jobs: 'Run integration tests for samples', ",
        ),
        (
            {"step": "Build the samples"},
            "bridle.jobs.samples: no step 'Build the samples' in job "
            "'Run integration tests for samples' in the last runs of 'qa-integration.yml' "
            "(2 checked). "
            "Steps: ",
        ),
    ],
)
def test_wrong_name(github, changes, message):
    result = check([with_job(BRIDLE, "samples", **changes)], github)
    [error] = result.errors
    assert error.startswith(message)


def test_report_in_an_older_run_counts(github):
    """The newest samples run failed before the upload. An older run has the report."""
    assert check([BRIDLE], github).warnings == []


def test_wrong_night_workflow(github):
    night = dataclasses.replace(BRIDLE.night, workflow="night.yml")
    [error] = check([dataclasses.replace(BRIDLE, night=night)], github).errors
    assert error.startswith("bridle.night: no workflow 'night.yml'. Workflows: ")


def test_night_without_runs(github):
    path = "/repos/tiacsys/bridle/actions/workflows/qa-acceptance.yml/runs"
    github.answers[path] = {"workflow_runs": []}
    errors = check([BRIDLE], github).errors
    assert errors[0] == (
        "bridle.night: 'qa-acceptance.yml' has no finished run on main with event 'schedule'"
    )


@pytest.mark.parametrize(
    "change",
    [
        {"private": True},
        {"private": None},
        {"visibility": "private"},
        {"visibility": "internal"},
        {"visibility": None},
    ],
)
def test_repo_that_is_not_public(github, change):
    github.answers["/repos/tiacsys/bridle"].update(change)
    result = check([BRIDLE], github)
    assert result.errors == ["bridle.repo: 'tiacsys/bridle' is not public"]
    assert [path for path, _ in github.calls] == ["/repos/tiacsys/bridle"]


def test_repo_that_the_token_cannot_see(github):
    result = check([dataclasses.replace(BRIDLE, repo="tiacsys/secret")], github)
    assert result.errors == ["bridle.repo: 'tiacsys/secret' does not exist, or it is not public"]


def test_renamed_repo(github):
    github.answers["/repos/tiacsys/bridle"]["full_name"] = "tiacsys/bridle2"
    [error] = check([BRIDLE], github).errors
    assert "now has the name 'tiacsys/bridle2'" in error


def test_failed_request_does_not_stop_the_other_projects(github):
    answer = github.get

    def get(path, **params):
        if path == "/repos/tiacsys/bridle":
            raise GitHubError(f"{path}: HTTP 500")
        return answer(path, **params)

    github.get = get
    result = check([BRIDLE, AFFIRMATRIX], github)
    assert result.errors == ["bridle: /repos/tiacsys/bridle: HTTP 500"]
    assert len(result.warnings) == 1


def test_names_from_github_cannot_break_the_log(github):
    for path, answer in github.answers.items():
        for job in answer.get("jobs", []) if path.endswith("/jobs") else []:
            job["name"] = "x\n::error::made up ##[add-mask]"
    for error in check([BRIDLE], github).errors:
        assert "\n" not in error and "##[" not in error


def test_step_that_only_an_older_run_has(github):
    """For example, the job of the newest run was skipped. Then it has no steps."""
    newest = "/repos/tiacsys/bridle/actions/runs/52490517267/jobs"
    for job in github.answers[newest]["jobs"]:
        job["steps"] = []
    assert check([BRIDLE], github).errors == []


def test_job_without_report(github):
    result = check([with_job(AFFIRMATRIX, "tests", report=())], github)
    assert result.errors == result.warnings == []
    assert not [path for path, _ in github.calls if path.endswith("/artifacts")]


def test_more_than_100_jobs(github):
    path = "/repos/tiacsys/affirmatrix/actions/runs/52257837643/jobs"
    wanted = github.answers[path]["jobs"]
    other = [{"name": f"other {i}", "steps": []} for i in range(100)]
    answer = github.get

    def get(asked, **params):
        if asked == path:
            return {"jobs": other if params["page"] == 1 else wanted}
        return answer(asked, **params)

    github.get = get
    assert check([AFFIRMATRIX], github).errors == []


@pytest.mark.parametrize("answer", [[], {"private": False, "visibility": "public"}, None])
def test_answer_of_an_unexpected_form(github, answer):
    github.answers["/repos/tiacsys/bridle"] = answer
    result = check([BRIDLE, AFFIRMATRIX], github)
    [error] = result.errors
    assert error.startswith("bridle: GitHub sent an answer ")
    assert "Error" not in error
    assert len(result.warnings) == 1  # affirmatrix was checked


def downloads(github) -> list[str]:
    return [path for path, _ in github.calls if path.endswith("/zip")]


def test_one_report_of_each_job_is_converted(github):
    assert check([BRIDLE], github).errors == []
    assert len(downloads(github)) == len(BRIDLE.jobs)


@pytest.mark.parametrize(
    ("fault", "message"),
    [
        (b"not a zip file", "cannot convert the report"),
        (archive({"a.xml": '<testsuite><testcase/><testcase name="a"/></testsuite>'}), "1 tests"),
        (GitHubError("x: HTTP 403"), "cannot download the report"),
    ],
)
def test_report_that_does_not_fit(github, fault, message):
    def download(*args):
        if isinstance(fault, Exception):
            raise fault
        return fault

    github.download = download
    result = check([BRIDLE], github)
    assert len(result.errors) == len(BRIDLE.jobs)
    assert result.errors[0].startswith("bridle.jobs.acceptance: ") and message in result.errors[0]


def test_deleted_report_is_a_warning(github):
    def download(path, *args):
        raise NotFound(path)

    github.download = download
    result = check([BRIDLE], github)
    assert result.errors == [] and len(result.warnings) == len(BRIDLE.jobs)


def with_pulls(**changes):
    pulls = dataclasses.replace(BRIDLE.pull_requests, **changes)
    return dataclasses.replace(BRIDLE, pull_requests=pulls)


@pytest.mark.parametrize("changes", [{"workflow": "no.yml"}, {"ignore": ("no.yml",)}])
def test_unknown_workflow_of_pull_requests(github, changes):
    [error] = check([with_pulls(**changes)], github).errors
    assert error.startswith(
        "bridle.pull_requests: no workflow 'no.yml'. Workflows: 'doc-build.yml'"
    )


def test_workflow_that_did_not_pass_in_a_pull_request(github):
    # The stored answers have no run of a pull request for this workflow.
    result = check([with_pulls(workflow="qa-integration-hil.yml")], github)
    assert result.errors == []
    assert result.warnings == [
        "bridle.pull_requests: 'qa-integration-hil.yml' has not passed in a pull request yet"
    ]


def test_project_without_pull_requests(github):
    result = check([dataclasses.replace(BRIDLE, pull_requests=None)], github)
    assert result.errors == result.warnings == []
    assert "pull_request" not in {params.get("event") for _, params in github.calls}
