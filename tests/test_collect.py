# SPDX-FileCopyrightText: 2026 TiaC Systems
# SPDX-License-Identifier: Apache-2.0
import datetime
import json
import zoneinfo

import pytest

from cidashboard import projects
from cidashboard.collect import collect, planned_start
from cidashboard.github import GitHubError

from .conftest import ROOT, Recorded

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
        if path.is_file()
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
                "job": "acceptance",
                "conclusion": "success",
                "failed_step": None,
                "test_step": "success",
                "wait_s": 3907,
                "ci_s": 1438,
            }
        ],
    }


def test_failed_run(github, tmp_path):
    collect([BRIDLE], github, tmp_path, SINCE)
    record = stored(tmp_path)["runs/bridle/2026-12/52490517267-1.json"]
    assert "planned" not in record
    assert job(record, "samples") == {
        "job": "samples",
        "conclusion": "failure",
        "failed_step": "Fetch binary blobs",
        "test_step": "skipped",
        "wait_s": 1087,
        "ci_s": 447,
    }


def test_cancelled_run_and_job_that_never_started(github, tmp_path):
    collect([BRIDLE], github, tmp_path, SINCE)
    record = stored(tmp_path)["runs/bridle/2026-12/46705769210-1.json"]
    assert record["conclusion"] == "cancelled"
    assert job(record, "samples")["ci_s"] == 679
    assert job(record, "upstream") == {
        "job": "upstream",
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
    bad = {"jobs": [good["jobs"][0] | change] if change else []}
    github.answers[path] = bad
    result = collect([BRIDLE], github, tmp_path, SINCE)
    assert result.stored == {"bridle": 7} and result.errors == []
    [warning] = result.warnings
    assert "not finished" in warning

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
    before = {path: path.stat().st_mtime_ns for path in tmp_path.rglob("*.json")}
    github.calls.clear()
    result = collect([BRIDLE], github, tmp_path, SINCE)
    assert result.stored == {"bridle": 0}
    assert {path: path.stat().st_mtime_ns for path in tmp_path.rglob("*.json")} == before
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


def test_broken_run_is_a_warning(github, tmp_path):
    del github.answers[f"{BASE}/runs/46705769405/attempts/1/jobs"]
    result = collect([BRIDLE], github, tmp_path, SINCE)
    assert result.stored == {"bridle": 7} and result.errors == []
    [warning] = result.warnings
    assert warning.startswith("bridle: run 46705769405, attempt 1: ")


def test_stops_after_failures_in_a_row(github, tmp_path):
    answer = github.get

    def get(path, **params):
        if path.endswith("/jobs"):
            raise GitHubError(f"{path}: HTTP 403")
        return answer(path, **params)

    github.get = get
    result = collect([BRIDLE], github, tmp_path, SINCE)
    assert result.errors == ["bridle: 5 failures in a row, stopped"]
    assert len(result.warnings) == 5


def test_failures_that_are_not_in_a_row_do_not_stop(github, tmp_path, monkeypatch):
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
