# SPDX-FileCopyrightText: 2026 TiaC Systems
# SPDX-License-Identifier: Apache-2.0
import datetime
import json
import zoneinfo
from unittest.mock import ANY

import pytest

from cidashboard import projects, reports
from cidashboard.collect import collect, planned_start
from cidashboard.github import GitHubError, NotFound, RateLimited

from .conftest import ROOT, Recorded, archive

BRIDLE = projects.load(ROOT / "projects.yaml")[0]
SINCE = datetime.date(2026, 9, 1)
BASE = "/repos/tiacsys/bridle/actions"


@pytest.fixture
def github() -> Recorded:
    return Recorded("runs.json")


def stored(data) -> dict[str, dict]:
    return {
        str(path.relative_to(data)): json.loads(path.read_text("utf-8"))
        for path in data.rglob("*")
        if path.is_file() and path.name != "collected.json"
    }


def job(record: dict, name: str) -> dict:
    [found] = [entry for entry in record["jobs"] if entry["job"] == name]
    return found


def test_one_file_per_run_and_attempt(github, tmp_path):
    result = collect([BRIDLE], github, tmp_path, SINCE)
    assert result.errors == []
    assert result.stored == {"bridle": 8}
    assert sorted(stored(tmp_path)) == [
        "runs/bridle/2026-09/33951566578-1.json",
        "runs/bridle/2026-09/33951566578-2.json",
        "runs/bridle/2026-09/36524341228-1.json",
        "runs/bridle/2026-09/36524341228-2.json",
        "runs/bridle/2026-12/46705769210-1.json",
        "runs/bridle/2026-12/46705769405-1.json",
        "runs/bridle/2026-12/52476760109-1.json",
        "runs/bridle/2026-12/52490517267-1.json",
    ]


def test_successful_night_run(github, tmp_path):
    collect([BRIDLE], github, tmp_path, SINCE)
    assert stored(tmp_path)["runs/bridle/2026-12/52476760109-1.json"] == {
        "format": 1,
        "project": "bridle",
        "workflow": "qa-acceptance.yml",
        "run": 52476760109,
        "attempt": 1,
        "event": "schedule",
        "branch": "main",
        "commit": "ed520d54",
        "conclusion": "success",
        "planned": "2026-12-29T01:00:00Z",
        "created": "2026-12-29T07:54:34Z",
        "ended": "2026-12-29T09:23:39Z",
        "logs_until": "2027-01-28",
        "jobs": [
            {
                "report": "twister-acceptance.xml",
                "tests": ANY,
                "skipped": ANY,
                "job": "acceptance",
                "depth": "configure",
                "conclusion": "success",
                "failed_step": None,
                "test_step": "success",
                "wait_s": 3907,
                "ci_s": 1438,
                "steps": ANY,
            }
        ],
    }


def test_steps_with_their_times(github, tmp_path):
    collect([BRIDLE], github, tmp_path, SINCE)
    files = stored(tmp_path)
    steps = files["runs/bridle/2026-12/52476760109-1.json"]["jobs"][0]["steps"]
    assert steps[:2] == [
        {"name": "Set up job", "conclusion": "success", "start_s": 2, "duration_s": 3},
        {"name": "Initialize containers", "conclusion": "success", "start_s": 5, "duration_s": 7},
    ]
    # A step that did not run has no times.
    failed = job(files["runs/bridle/2026-12/52490517267-1.json"], "samples")["steps"]
    assert {"name": "Build samples", "conclusion": "skipped"} in failed
    # GitHub gives no steps for an old run.
    assert "steps" not in files["runs/bridle/2026-09/36524341228-1.json"]["jobs"][0]


def test_name_of_a_step_is_cleaned(github, tmp_path):
    jobs = github.answers[f"{BASE}/runs/52476760109/attempts/1/jobs"]["jobs"]
    jobs[0]["steps"][0]["name"] = "a\n::error::b"
    collect([BRIDLE], github, tmp_path, SINCE)
    record = stored(tmp_path)["runs/bridle/2026-12/52476760109-1.json"]
    assert record["jobs"][0]["steps"][0]["name"] == "a ::error::b"


def test_failed_run(github, tmp_path):
    collect([BRIDLE], github, tmp_path, SINCE)
    record = stored(tmp_path)["runs/bridle/2026-12/52490517267-1.json"]
    assert "planned" not in record
    assert job(record, "samples") == {
        "job": "samples",
        "depth": "build",
        "conclusion": "failure",
        "failed_step": "Fetch binary blobs",
        "test_step": "skipped",
        "wait_s": 1087,
        "ci_s": 447,
        "steps": ANY,
    }


def test_cancelled_run_and_job_that_never_started(github, tmp_path):
    collect([BRIDLE], github, tmp_path, SINCE)
    record = stored(tmp_path)["runs/bridle/2026-12/46705769210-1.json"]
    assert record["conclusion"] == "cancelled"
    assert job(record, "samples")["ci_s"] == 679
    assert job(record, "upstream") == {
        "job": "upstream",
        "depth": "build",
        "conclusion": "cancelled",
    }


def test_old_run_without_steps(github, tmp_path):
    collect([BRIDLE], github, tmp_path, SINCE)
    old = stored(tmp_path)["runs/bridle/2026-09/33951566578-1.json"]
    assert "failed_step" not in job(old, "hil") and "test_step" not in job(old, "hil")


def test_copied_job(github, tmp_path):
    """Only the failed job "upstream" ran again."""
    collect([BRIDLE], github, tmp_path, SINCE)
    files = stored(tmp_path)
    second = files["runs/bridle/2026-09/36524341228-2.json"]
    assert job(second, "samples") == {
        "job": "samples",
        "depth": "build",
        "conclusion": "success",
        "copied": True,
        "ci_s": 9775,
    }
    assert "copied" not in job(second, "upstream")
    assert job(second, "upstream")["wait_s"] == 2
    assert "copied" not in job(files["runs/bridle/2026-09/36524341228-1.json"], "samples")


def test_negative_time_is_left_out(github, tmp_path):
    [found] = github.answers[f"{BASE}/runs/52476760109/attempts/1/jobs"]["jobs"]
    found["created_at"] = "2026-12-29T23:00:00Z"
    collect([BRIDLE], github, tmp_path, SINCE)
    record = stored(tmp_path)["runs/bridle/2026-12/52476760109-1.json"]
    assert "wait_s" not in record["jobs"][0]
    assert record["jobs"][0]["ci_s"] == 1438


def test_no_planned_start_for_a_repeated_night_run(github, tmp_path):
    [run] = github.answers[f"{BASE}/workflows/qa-acceptance.yml/runs"]["workflow_runs"]
    run["run_attempt"] = 2
    jobs = github.answers[f"{BASE}/runs/52476760109/attempts/1/jobs"]
    for number in (1, 2):
        github.answers[f"{BASE}/runs/52476760109/attempts/{number}"] = run
        github.answers[f"{BASE}/runs/52476760109/attempts/{number}/jobs"] = jobs
    collect([BRIDLE], github, tmp_path, SINCE)
    files = stored(tmp_path)
    assert "planned" in files["runs/bridle/2026-12/52476760109-1.json"]
    assert "planned" not in files["runs/bridle/2026-12/52476760109-2.json"]


@pytest.mark.parametrize(
    "change",
    [{"conclusion": None}, {"status": "in_progress"}, None],
    ids=["no conclusion", "not completed", "no jobs"],
)
def test_run_that_is_not_finished_waits(github, tmp_path, change):
    path = f"{BASE}/runs/52476760109/attempts/1/jobs"
    good = github.answers[path]
    [run] = github.answers[f"{BASE}/workflows/qa-acceptance.yml/runs"]["workflow_runs"]
    run["run_started_at"] = "2026-01-01T00:00:00Z"  # more than a day ago
    bad = {"jobs": [good["jobs"][0] | change] if change else []}
    github.answers[path] = bad
    result = collect([BRIDLE], github, tmp_path, SINCE)
    assert result.stored == {"bridle": 7}
    # The run is old. A run without jobs stays so, and does not make each start fail.
    [message] = result.errors if change else result.warnings
    assert "not finished" in message

    github.answers[path] = good
    assert collect([BRIDLE], github, tmp_path, SINCE).stored == {"bridle": 1}


def test_second_attempt(github, tmp_path):
    collect([BRIDLE], github, tmp_path, SINCE)
    files = stored(tmp_path)
    first = files["runs/bridle/2026-09/33951566578-1.json"]
    second = files["runs/bridle/2026-09/33951566578-2.json"]
    assert (first["attempt"], first["conclusion"]) == (1, "failure")
    assert (second["attempt"], second["conclusion"]) == (2, "success")
    assert second["created"] == "2026-09-05T11:21:57Z"
    assert job(second, "hil")["wait_s"] == 2


def test_second_start_stores_nothing_new(github, tmp_path):
    collect([BRIDLE], github, tmp_path, SINCE)
    before = {path: path.stat().st_mtime_ns for path in tmp_path.glob("runs/**/*.json")}
    github.calls.clear()
    result = collect([BRIDLE], github, tmp_path, SINCE)
    assert result.stored == {"bridle": 0}
    assert {path: path.stat().st_mtime_ns for path in tmp_path.glob("runs/**/*.json")} == before
    assert not [path for path, _ in github.calls if "/actions/runs/" in path]


def test_stop_in_the_middle(github, tmp_path):
    answer = github.get

    def stop(path, **params):
        if path == f"{BASE}/runs/46705769210/attempts/1/jobs":
            raise KeyboardInterrupt
        return answer(path, **params)

    github.get = stop
    with pytest.raises(KeyboardInterrupt):
        collect([BRIDLE], github, tmp_path, SINCE)
    before = len(stored(tmp_path))
    assert 0 < before < 8

    github.get = answer
    assert collect([BRIDLE], github, tmp_path, SINCE).stored == {"bridle": 8 - before}
    assert len(stored(tmp_path)) == 8


@pytest.fixture
def new_runs(github):
    """All runs started just now: a failure is a warning."""
    now = datetime.datetime.now(datetime.UTC).isoformat()
    for answer in github.answers.values():
        for run in answer.get("workflow_runs", []) if isinstance(answer, dict) else []:
            run["run_started_at"] = now


def test_broken_new_run_is_a_warning(github, tmp_path, new_runs):
    del github.answers[f"{BASE}/runs/46705769405/attempts/1/jobs"]
    result = collect([BRIDLE], github, tmp_path, SINCE)
    assert result.stored == {"bridle": 7} and result.errors == []
    [warning] = result.warnings
    assert warning.startswith("bridle: run 46705769405, attempt 1: ")


def test_broken_old_run_is_an_error_after_all_others(github, tmp_path):
    del github.answers[f"{BASE}/runs/46705769405/attempts/1/jobs"]
    result = collect([BRIDLE], github, tmp_path, SINCE)
    assert result.stored == {"bridle": 7} and result.warnings == []
    [error] = result.errors
    assert error.startswith("bridle: run 46705769405, attempt 1: ")


def test_stops_after_failures_in_a_row(github, tmp_path, new_runs):
    answer = github.get

    def get(path, **params):
        if path.endswith("/jobs"):
            raise GitHubError(f"{path}: HTTP 403")
        return answer(path, **params)

    github.get = get
    result = collect([BRIDLE], github, tmp_path, SINCE)
    assert result.errors == ["bridle: 5 failures in a row, stopped"]
    assert len(result.warnings) == 5


def test_failures_that_are_not_in_a_row_do_not_stop(github, tmp_path, monkeypatch, new_runs):
    monkeypatch.setattr("cidashboard.collect.MAX_FAILURES", 2)
    answer = github.get
    asked = []

    def every_second(path, **params):
        if path.endswith("/jobs"):
            asked.append(path)
            if len(asked) % 2:
                raise GitHubError(f"{path}: HTTP 500")
        return answer(path, **params)

    github.get = every_second
    result = collect([BRIDLE], github, tmp_path, SINCE)
    assert result.errors == []
    assert result.stored == {"bridle": 4}
    assert len(result.warnings) == 4


def test_newest_first(github, tmp_path):
    collect([BRIDLE], github, tmp_path, SINCE)
    asked = [path.split("/")[-4] for path, _ in github.calls if path.endswith("/jobs")]
    assert asked[0] == "52490517267" and asked[-1] == "33951566578"


def test_warning_if_the_list_of_github_is_full(github, tmp_path):
    path = f"{BASE}/workflows/qa-acceptance.yml/runs"
    [run] = github.answers[path]["workflow_runs"]
    github.answers[path] = {"workflow_runs": [run] * 100}
    result = collect([BRIDLE], github, tmp_path, SINCE)
    assert any("cuts the list" in warning for warning in result.warnings)


@pytest.mark.parametrize("change", [{"private": True}, {"visibility": "private"}])
def test_repo_that_is_not_public(github, tmp_path, change):
    github.answers["/repos/tiacsys/bridle"].update(change)
    result = collect([BRIDLE], github, tmp_path, SINCE)
    assert result.errors == ["bridle: 'tiacsys/bridle' is not public"]
    assert result.stored == {"bridle": 0}
    assert stored(tmp_path) == {}
    assert [path for path, _ in github.calls] == ["/repos/tiacsys/bridle"]


def test_only_runs_of_main_of_the_repo(github, tmp_path):
    runs = github.answers[f"{BASE}/workflows/qa-acceptance.yml/runs"]["workflow_runs"]
    runs[0]["head_repository"]["full_name"] = "someone/bridle"
    assert collect([BRIDLE], github, tmp_path, SINCE).stored == {"bridle": 7}
    asked = [params for path, params in github.calls if path.endswith("/runs")]
    assert all(params["created"] == ">=2026-09-01" for params in asked)
    assert all(params["status"] == "completed" for params in asked)


def test_run_by_hand_is_stored_with_its_event(github, tmp_path):
    runs = github.answers[f"{BASE}/workflows/qa-acceptance.yml/runs"]["workflow_runs"]
    runs[0]["event"] = "workflow_dispatch"
    collect([BRIDLE], github, tmp_path, SINCE)
    record = stored(tmp_path)["runs/bridle/2026-12/52476760109-1.json"]
    assert record["event"] == "workflow_dispatch"
    assert "planned" not in record


def utc(text: str) -> datetime.datetime:
    return datetime.datetime.fromisoformat(text + "+00:00")


BERLIN = zoneinfo.ZoneInfo("Europe/Berlin")
PLANNED = (
    projects.Planned(datetime.date(2026, 1, 1), datetime.time(2, 0), BERLIN),
    projects.Planned(datetime.date(2026, 12, 30), datetime.time(20, 17), BERLIN),
)


@pytest.mark.parametrize(
    ("created", "planned"),
    [
        ("2026-12-29T07:54:34", "2026-12-29T01:00:00"),
        ("2026-12-29T00:30:00", "2026-12-28T01:00:00"),  # more than 23 hours late
        ("2026-07-10T03:00:00", "2026-07-10T00:00:00"),  # summer time
        ("2026-12-30T12:00:00", "2026-12-30T01:00:00"),  # the new time is in the evening
        ("2026-12-30T20:00:00", "2026-12-30T19:17:00"),
        ("2026-01-01T00:30:00", None),  # before the first planned time
    ],
)
def test_planned_start(created, planned):
    assert planned_start(PLANNED, utc(created)) == (utc(planned) if planned else None)


ACCEPTANCE = f"{BASE}/runs/52476760109"


def acceptance(tmp_path) -> dict:
    record = stored(tmp_path)["runs/bridle/2026-12/52476760109-1.json"]
    return record["jobs"][0]


def test_tests_of_the_report(github, tmp_path):
    collect([BRIDLE], github, tmp_path, SINCE)
    found = acceptance(tmp_path)
    assert found["report"] == "twister-acceptance.xml"
    assert found["tests"][0]["state"] == "passed"
    assert found["skipped"]
    assert ("/repos/tiacsys/bridle/actions/artifacts/18132245400/zip", {}) in github.calls


def test_first_report_of_the_entry_counts(github, tmp_path):
    artifacts = github.answers[f"{ACCEPTANCE}/artifacts"]["artifacts"]
    [xml] = [a for a in artifacts if a["name"] == "twister-acceptance.xml"]
    artifacts.append(xml | {"id": 1, "name": "twister-acceptance.json"})
    collect([BRIDLE], github, tmp_path, SINCE)
    assert acceptance(tmp_path)["report"] == "twister-acceptance.json"


@pytest.mark.parametrize(
    "change", [{"expired": True}, {"created_at": "2026-12-29T12:00:00Z"}], ids=["expired", "other"]
)
def test_artifact_that_does_not_count(github, tmp_path, change):
    """For example, the artifact of a later attempt."""
    for artifact in github.answers[f"{ACCEPTANCE}/artifacts"]["artifacts"]:
        artifact.update(change)
    result = collect([BRIDLE], github, tmp_path, SINCE)
    assert result.errors == []
    assert "report" not in acceptance(tmp_path) and "tests" not in acceptance(tmp_path)


ACCEPTANCE_FILE = "runs/bridle/2026-12/52476760109-1.json"


def test_damaged_report_is_stored_with_an_error(github, tmp_path):
    good, github.download = github.download, lambda *args: b"not a zip file"
    result = collect([BRIDLE], github, tmp_path, SINCE)
    found = acceptance(tmp_path)
    assert found["report"] == "twister-acceptance.xml"
    assert found["report_error"].startswith("damaged report")
    assert found["report_id"] == 18132245400
    assert "tests" not in found
    assert any("damaged report" in error for error in result.errors)

    # The next start: still the same fault. Only a warning, the run ends green.
    result = collect([BRIDLE], github, tmp_path, SINCE)
    assert result.errors == [] and result.converted == {}
    assert any("still: damaged report" in warning for warning in result.warnings)
    assert acceptance(tmp_path) == found

    # With a converter that can read it, the run gets its tests.
    github.download = good
    before = stored(tmp_path)[ACCEPTANCE_FILE]
    result = collect([BRIDLE], github, tmp_path, SINCE)
    assert result.converted["bridle"] >= 1 and result.errors == []
    after = acceptance(tmp_path)
    assert after["tests"] and "report_error" not in after and "report_id" not in after
    assert stored(tmp_path)[ACCEPTANCE_FILE] | {"jobs": []} == before | {"jobs": []}

    github.calls.clear()
    collect([BRIDLE], github, tmp_path, SINCE)
    assert not [path for path, _ in github.calls if "/artifacts" in path]


def test_report_that_github_deletes_stays_without_tests(github, tmp_path):
    github.download = lambda *args: b"not a zip file"
    collect([BRIDLE], github, tmp_path, SINCE)

    def gone(path, *args):
        raise NotFound(path)

    github.download = gone
    collect([BRIDLE], github, tmp_path, SINCE)
    found = acceptance(tmp_path)
    assert found["report_error"] and "report_id" not in found and "tests" not in found


def test_converted_tests_must_fit_the_schema(github, tmp_path, monkeypatch):
    """A fault of the converter is not final either."""
    wrong = reports.Report(tests=[{"name": "a", "state": "excellent"}])
    monkeypatch.setattr(reports, "read", lambda archive: wrong)
    collect([BRIDLE], github, tmp_path, SINCE)
    assert acceptance(tmp_path)["report_error"] == "the converted tests do not fit the schema"


def test_run_must_fit_the_schema(github, tmp_path, monkeypatch):
    monkeypatch.setattr("cidashboard.collect.FORMAT", 2)
    result = collect([BRIDLE], github, tmp_path, SINCE)
    assert result.stored == {"bridle": 0} and stored(tmp_path) == {}
    assert "do not fit the schema" in (result.errors + result.warnings)[0]


def test_too_large_report_is_not_downloaded(github, tmp_path):
    for artifact in github.answers[f"{ACCEPTANCE}/artifacts"]["artifacts"]:
        artifact["size_in_bytes"] = 20_000_001
    result = collect([BRIDLE], github, tmp_path, SINCE)
    assert acceptance(tmp_path)["report_error"] == "the archive is too large"
    assert any("too large" in error for error in result.errors)
    assert not [path for path, _ in github.calls if "18132245400" in path]


@pytest.mark.parametrize(
    ("created", "counts"),
    [
        ("2026-12-29T09:23:43Z", True),
        ("2026-12-29T09:23:45Z", False),
        ("2026-12-29T08:59:36Z", True),
        ("2026-12-29T08:59:35Z", False),
    ],
)
def test_time_of_an_artifact(github, tmp_path, created, counts):
    """The job ran from 08:59:41 to 09:23:39."""
    for artifact in github.answers[f"{ACCEPTANCE}/artifacts"]["artifacts"]:
        artifact["created_at"] = created
    collect([BRIDLE], github, tmp_path, SINCE)
    assert ("tests" in acceptance(tmp_path)) == counts


def test_project_without_a_report_is_normal(tmp_path):
    """affirmatrix does not upload a report on main yet."""
    affirmatrix = projects.load(ROOT / "projects.yaml")[1]
    run = {
        "id": 1,
        "event": "push",
        "head_branch": "main",
        "head_sha": "0123456789abcdef",
        "conclusion": "success",
        "run_attempt": 1,
        "created_at": "2026-12-28T08:00:00Z",
        "run_started_at": "2026-12-28T08:00:00Z",
        "head_repository": {"full_name": "tiacsys/affirmatrix"},
    }
    job = {
        "name": "Tests (Python 3.14)",
        "status": "completed",
        "conclusion": "success",
        "created_at": "2026-12-28T08:00:00Z",
        "started_at": "2026-12-28T08:00:05Z",
        "completed_at": "2026-12-28T08:02:00Z",
        "runner_id": 1,
        "steps": [],
    }
    base = "/repos/tiacsys/affirmatrix"
    github = Recorded("runs.json")
    github.answers = {
        base: {"full_name": "tiacsys/affirmatrix", "private": False, "visibility": "public"},
        f"{base}/actions/workflows/checks.yml/runs": {"workflow_runs": [run]},
        f"{base}/actions/runs/1/attempts/1/jobs": {"jobs": [job]},
        f"{base}/actions/runs/1/artifacts": {"artifacts": []},
    }
    result = collect([affirmatrix], github, tmp_path, SINCE)
    assert result.errors == result.warnings == []
    [record] = stored(tmp_path).values()
    assert "report" not in record["jobs"][0]


def test_deleted_report(github, tmp_path):
    def gone(path, *args):
        raise NotFound(path)

    github.download = gone
    result = collect([BRIDLE], github, tmp_path, SINCE)
    assert result.errors == result.warnings == []
    assert "tests" not in acceptance(tmp_path)


def test_failed_download_is_tried_again(github, tmp_path):
    download = github.download

    def fail(path, *args):
        raise GitHubError(f"{path}: HTTP 500")

    github.download = fail
    collect([BRIDLE], github, tmp_path, SINCE)
    assert "runs/bridle/2026-12/52476760109-1.json" not in stored(tmp_path)

    github.download = download
    collect([BRIDLE], github, tmp_path, SINCE)
    assert acceptance(tmp_path)["tests"]


def junit(*cases: str):
    return lambda *args: archive({"a.xml": f"<testsuite>{''.join(cases)}</testsuite>"})


def test_bad_tests_are_tried_again(github, tmp_path):
    good = '<testcase name="a"/>'
    github.download = junit(good, "<testcase/>", "<testcase/>")
    result = collect([BRIDLE], github, tmp_path, SINCE)
    found = acceptance(tmp_path)
    assert (found["bad_tests"], found["report_id"], len(found["tests"])) == (2, 18132245400, 1)
    assert any("2 tests cannot be read" in error for error in result.errors)

    result = collect([BRIDLE], github, tmp_path, SINCE)
    assert result.errors == [] and result.converted == {}
    assert acceptance(tmp_path) == found

    github.download = junit(good, '<testcase name="b"/>', "<testcase/>")
    collect([BRIDLE], github, tmp_path, SINCE)
    found = acceptance(tmp_path)
    assert (found["bad_tests"], len(found["tests"])) == (1, 2) and "report_id" in found

    github.download = junit(good, '<testcase name="b"/>', '<testcase name="c"/>')
    collect([BRIDLE], github, tmp_path, SINCE)
    found = acceptance(tmp_path)
    assert len(found["tests"]) == 3
    assert "bad_tests" not in found and "report_id" not in found


def test_report_error_can_become_bad_tests(github, tmp_path):
    github.download = lambda *args: b"no"
    collect([BRIDLE], github, tmp_path, SINCE)
    github.download = junit('<testcase name="a"/>', "<testcase/>")
    collect([BRIDLE], github, tmp_path, SINCE)
    found = acceptance(tmp_path)
    assert "report_error" not in found and found["bad_tests"] == 1 and "report_id" in found


def test_request_limit_stops_and_the_next_start_continues(tmp_path):
    github = Recorded("runs.json")
    answer, asked = github.get, []

    def limited(path, **params):
        if path.endswith("/jobs"):
            asked.append(path)
            if len(asked) == 3:
                raise RateLimited(f"{path}: HTTP 403 (the request limit is used up)")
        return answer(path, **params)

    github.get = limited
    result = collect([BRIDLE, BRIDLE], github, tmp_path, SINCE)
    [error] = result.errors
    assert error.endswith("The next start continues") and result.warnings == []
    assert len(asked) == 3 and result.stored == {"bridle": 2}

    github.get = answer
    assert collect([BRIDLE], github, tmp_path, SINCE).stored == {"bridle": 6}


def test_time_of_the_last_collection(github, tmp_path):
    collect([BRIDLE], github, tmp_path, SINCE)
    path = tmp_path / "collected.json"
    first = json.loads(path.read_text())
    assert list(first) == ["bridle"]

    # A project whose runs cannot be read keeps its old time.
    path.write_text(json.dumps({"bridle": "2026-01-01T00:00:00Z", "other": "x"}))
    github.answers["/repos/tiacsys/bridle"]["private"] = True
    collect([BRIDLE], github, tmp_path, SINCE)
    assert json.loads(path.read_text())["bridle"] == "2026-01-01T00:00:00Z"

    github.answers["/repos/tiacsys/bridle"]["private"] = False
    collect([BRIDLE], github, tmp_path, SINCE)
    times = json.loads(path.read_text())
    assert times["bridle"] >= first["bridle"] and times["other"] == "x"
