# SPDX-FileCopyrightText: 2026 TiaC Systems
# SPDX-License-Identifier: Apache-2.0
"""Nights and states. The fixtures are real stored runs of bridle, with few tests."""

import dataclasses
import datetime
import json
import zoneinfo

import pytest

from cidashboard import cli, nights, projects, reports
from cidashboard.projects import Job

from .conftest import FIXTURES, ROOT

BRIDLE, AFFIRMATRIX = projects.load(ROOT / "projects.yaml")
JOBS = ["acceptance", "samples", "upstream", "apps", "hil"]


def fixture(*names: str) -> list[dict]:
    return [
        run
        for name in names
        for run in json.loads((FIXTURES.parent / "nights" / f"{name}.json").read_text("utf-8"))
    ]


def at(text: str) -> datetime.datetime:
    return datetime.datetime.fromisoformat(text)


def later(runs, days, commit=None):
    """A copy of the stored runs of a night, some days later."""
    copy = json.loads(json.dumps(runs))
    move = datetime.timedelta(days=days)
    for run in copy:
        run["run"] += days * 10**9
        run["commit"] = commit or run["commit"]
        for key in ("created", "ended", "planned"):
            if key in run:
                time = datetime.datetime.fromisoformat(run[key]) + move
                run[key] = time.strftime("%Y-%m-%dT%H:%M:%SZ")
    return copy


def states(night: nights.Night) -> dict[str, str]:
    return {name: job["state"] for name, job in night.jobs.items()}


NOW = at("2027-01-10T00:00:00Z")


def test_fixtures_are_stored_runs():
    for run in fixture("good", "no-test", "before-gap", "after-gap", "after-midnight"):
        reports.run_schema().validate(run)


def test_good_night():
    [night] = nights.nights(BRIDLE, fixture("good"), NOW)
    assert (night.night, night.state) == (49995986839, "passed")
    assert states(night) == dict.fromkeys(JOBS, "passed")
    assert night.jobs["hil"]["passed"] == 2 and night.jobs["acceptance"]["skipped"] == 2
    assert nights.last_good([night]) == nights.latest([night]) == night


def test_night_without_a_test():
    found = nights.nights(BRIDLE, fixture("good", "no-test"), NOW)
    night = nights.latest(found)
    assert night.state == "no-test-ran"
    assert night.jobs["samples"] == {
        "state": "no-test-ran",
        "depth": "build",
        "failed_step": "Fetch binary blobs",
        "run": 51003128682,
    }
    assert states(night)["hil"] == "passed"
    assert nights.last_good(found).night == 49995986839


def test_missing_night():
    found = nights.nights(BRIDLE, fixture("before-gap", "after-gap"), NOW)
    assert [night.date for night in found] == [day(10, 30), day(11, 30)]
    # The slot of 1 December begins at 01:00 UTC. Until then, 30 November counts.
    dates = nights.missing(BRIDLE, found, at("2026-12-01T00:59:59Z"))
    assert dates == [day(10, 30) + datetime.timedelta(days=n) for n in range(1, 31)]
    assert dates[-1] == day(11, 29)
    later = nights.missing(BRIDLE, found, at("2026-12-02T01:00:00Z"))
    assert later[-1] == day(12, 1)
    assert nights.missing(AFFIRMATRIX, found, NOW) == []


def day(month: int, number: int) -> datetime.date:
    return datetime.date(2026, month, number)


def leads(*created: str, project=BRIDLE) -> list[nights.Night]:
    """The nights of lead runs at these times."""
    lead = fixture("good")[0]
    runs = [
        lead | {"run": number, "created": text, "ended": text}
        for number, text in enumerate(created, 1)
    ]
    return nights.nights(project, runs, NOW)


def planned(*lines: tuple[str, str]):
    zone = zoneinfo.ZoneInfo("Europe/Berlin")
    night = dataclasses.replace(
        BRIDLE.night,
        planned=tuple(
            projects.Planned(datetime.date.fromisoformat(a), datetime.time.fromisoformat(b), zone)
            for a, b in lines
        ),
    )
    return dataclasses.replace(BRIDLE, night=night)


def test_a_late_run_keeps_the_date_of_its_slot():
    project = planned(("2026-01-01", "20:17"))
    # 21 hours late, then on time: 2 December has no night, after only 27 hours.
    found = leads("2026-12-02T16:20:00Z", "2026-12-03T19:20:00Z", project=project)
    assert [night.date for night in found] == [day(12, 1), day(12, 3)]
    assert nights.missing(project, found, at("2026-12-04T19:00:00Z")) == [day(12, 2)]


@pytest.mark.parametrize(
    "starts, dates",
    [
        # 29 March 2026: 02:00 does not exist. The slot is at 01:00 UTC.
        (
            ["2026-03-28T01:00:00Z", "2026-03-29T01:00:00Z", "2026-03-30T00:00:00Z"],
            [day(3, 28), day(3, 29), day(3, 30)],
        ),
        # 25 October 2026: 02:00 occurs twice. The first one is the slot.
        (
            ["2026-10-24T00:00:00Z", "2026-10-25T00:00:00Z", "2026-10-26T01:00:00Z"],
            [day(10, 24), day(10, 25), day(10, 26)],
        ),
    ],
)
def test_change_of_summer_time(starts, dates):
    found = leads(*starts)
    assert [night.date for night in found] == dates
    assert nights.missing(BRIDLE, found, at(starts[-1])) == []


def test_change_of_the_start_time():
    project = planned(("2026-01-01", "02:00"), ("2026-12-10", "20:17"))
    found = leads("2026-12-09T09:00:00Z", "2026-12-10T19:30:00Z", project=project)
    assert [night.date for night in found] == [day(12, 9), day(12, 10)]
    assert nights.missing(project, found, at("2026-12-11T19:00:00Z")) == []

    # The old time still ran on the day of the change: one date, the newest run.
    found = leads(
        "2026-12-09T09:00:00Z",
        "2026-12-10T09:00:00Z",
        "2026-12-10T19:30:00Z",
        project=project,
    )
    assert [(night.date, night.night) for night in found] == [(day(12, 9), 1), (day(12, 10), 3)]


def test_two_lead_runs_of_one_slot():
    [night] = leads("2026-12-09T03:00:00Z", "2026-12-09T05:00:00Z")
    assert (night.night, night.date) == (2, day(12, 9))


def test_push_run_does_not_follow_a_planned_run():
    runs = fixture("good")
    for run in runs[1:]:
        run["event"] = "push"
    [night] = nights.nights(BRIDLE, runs, NOW)
    assert states(night)["hil"] == "no-test-ran" and night.state != "passed"


def test_newest_following_run_wins():
    runs = fixture("good")
    hil = next(run for run in runs if run["workflow"] == "qa-integration-hil.yml")
    second = json.loads(json.dumps(hil)) | {"run": 1}
    second["created"] = (at(hil["created"]) + datetime.timedelta(seconds=20)).isoformat()
    second["jobs"][0]["tests"][0]["state"] = "failed"
    [night] = nights.nights(BRIDLE, [second, *runs], NOW)
    assert night.jobs["hil"]["run"] == 1 and night.jobs["hil"]["state"] == "failed"


def test_red_job_with_only_passed_tests_names_the_step():
    step = "Post Clean working directory"
    result = nights.job_result(ENTRY, job("failure", tests=[RAN], failed_step=step))
    assert (result["state"], result["failed"], result["failed_step"]) == ("failed", 0, step)


def test_tests_that_did_not_run_are_counted():
    tests = [RAN] + [row("not run") | {"name": str(n)} for n in range(500)]
    result = nights.job_result(ENTRY, job(tests=tests))
    assert (result["state"], result["passed"], result["not_run"]) == ("passed", 1, 500)
    tests = [RAN, row("unknown") | {"name": "b"}, row() | {"name": "c"}]
    assert nights.job_result(ENTRY, job(tests=tests))["not_run"] == 2


def shifted(runs: list[dict], delta: datetime.timedelta) -> list[dict]:
    for run in runs:
        for key in ("created", "ended"):
            run[key] = (at(run[key]) + delta).strftime("%Y-%m-%dT%H:%M:%SZ")
    return runs


@pytest.mark.parametrize(
    "end", [None, "2026-12-03T23:59:58Z"], ids=["real", "followers on the next day"]
)
def test_night_that_starts_after_midnight(end):
    runs = fixture("after-midnight")
    if end:
        shifted(runs, at(end) - at(runs[0]["ended"]))
    [night] = nights.nights(BRIDLE, runs, NOW)
    assert night.state == "passed" and states(night) == dict.fromkeys(JOBS, "passed")


@pytest.mark.parametrize("seconds, belongs", [(-1, False), (0, True), (60, True), (61, False)])
def test_following_run_in_60_seconds(seconds, belongs):
    lead, *others = fixture("good")
    for run in others:
        run["created"] = (at(lead["ended"]) + datetime.timedelta(seconds=seconds)).isoformat()
    [night] = nights.nights(BRIDLE, [lead, *others], NOW)
    assert (states(night)["hil"] == "passed") is belongs


def test_night_that_still_runs():
    runs = fixture("good", "no-test")
    runs = [run for run in runs if run["run"] != 51003128682]  # samples and upstream
    ended = at("2026-12-22T07:44:11Z")
    found = nights.nights(BRIDLE, runs, ended + datetime.timedelta(hours=23))
    assert found[-1].running and found[-1].state is None
    assert "samples" not in found[-1].jobs and found[-1].jobs["hil"]["state"] == "passed"
    assert nights.latest(found).night == 49995986839

    found = nights.nights(BRIDLE, runs, ended + datetime.timedelta(hours=24))
    assert states(found[-1])["samples"] == "no-test-ran" and found[-1].state == "no-test-ran"


def test_no_run_of_the_workflow_at_all_does_not_fit():
    runs = [r for r in fixture("good") if r["workflow"] != "qa-integration-hil.yml"]
    [night] = nights.nights(BRIDLE, runs, NOW)
    assert night.state == "entry-does-not-fit" and states(night)["hil"] == "entry-does-not-fit"


def test_job_that_is_not_in_the_run():
    wrong = dataclasses.replace(BRIDLE.jobs[0], name="other")
    project = dataclasses.replace(BRIDLE, jobs=(*BRIDLE.jobs, wrong))
    [night] = nights.nights(project, fixture("good"), NOW)
    assert states(night)["other"] == "entry-does-not-fit"


def test_job_added_to_the_entry_later():
    runs = fixture("good", "no-test")
    for run in runs:
        if run["created"] < "2026-12-20":
            run["jobs"] = [job for job in run["jobs"] if job["job"] != "samples"]
    old, new = nights.nights(BRIDLE, runs, NOW)
    assert "samples" not in old.jobs and old.state == "passed"
    assert "samples" in new.jobs


def test_last_attempt_counts_and_hidden_runs():
    runs = fixture("good")
    lead = runs[0]
    second = json.loads(json.dumps(lead)) | {"attempt": 2, "ended": "2026-12-18T09:00:00Z"}
    second["jobs"][0]["tests"][0]["state"] = "failed"
    [night] = nights.nights(BRIDLE, [second, *runs], NOW)
    # The following runs started after the first attempt.
    assert states(night) == dict.fromkeys(JOBS, "passed") | {"acceptance": "failed"}
    assert nights.nights(BRIDLE, runs, NOW, frozenset({lead["run"]})) == []


def test_only_the_planned_run_starts_a_night():
    runs = fixture("good")
    runs[0]["event"] = "workflow_dispatch"
    assert nights.nights(BRIDLE, runs, NOW) == []


def test_each_push_is_a_night():
    def run(number, created, commit):
        job = {"job": "tests", "depth": "run", "conclusion": "success", "failed_step": None}
        return {
            "run": number,
            "attempt": 1,
            "workflow": "checks.yml",
            "event": "push",
            "commit": commit,
            "created": created,
            "jobs": [job | {"test_step": "success", "ci_s": 5}],
        }

    runs = [run(1, "2026-12-01T10:00:00Z", "a"), run(2, "2026-12-01T10:05:00Z", "b")]
    found = nights.nights(AFFIRMATRIX, runs, NOW)
    assert [(n.night, n.state) for n in found] == [(1, "no-report"), (2, "no-report")]


def job(conclusion="success", depth="run", tests=None, report="twister-x.xml", **more):
    record = {"job": "x", "depth": depth, "conclusion": conclusion, "failed_step": None}
    record |= {"test_step": "success", "ci_s": 10}
    if tests is not None:
        record |= {"report": report, "tests": tests}
    record |= more
    return {
        key: value for key, value in record.items() if value is not None or key == "failed_step"
    }


def row(state="passed", **more):
    return {"name": "a", "platform": "p", "state": state} | more


RAN = row(run_s=1.0)
ENTRY = Job("x", "x.yml", "x", "x", (), "run")


@pytest.mark.parametrize(
    "record, state",
    [
        (job(tests=[RAN]), "passed"),
        (job(tests=[row("failed")]), "failed"),
        (job(tests=[row("error")]), "failed"),
        (job(tests=[RAN, row("blocked") | {"name": "b"}]), "failed"),
        # Another tool than twister: a fast test has no time.
        (job(tests=[{"name": "a", "state": "passed"}], report="test-report-3.14"), "passed"),
        (job(tests=[{"name": "a", "state": "passed"}]), "no-test-ran"),
        # A red job in which all tests passed.
        (job("failure", tests=[RAN], failed_step="Upload"), "failed"),
        (job("cancelled", tests=[RAN]), "failed"),
        (job("failure", test_step="skipped", failed_step="Fetch"), "no-test-ran"),
        (job("skipped", test_step=None, ci_s=None, failed_step=None), "no-test-ran"),
        (job(tests=[]), "no-test-ran"),
        (job(tests=[row("skipped")]), "no-test-ran"),
        # Built only, but the job must run its tests.
        (job(tests=[row(build_s=2.0)], report="twister-x.json"), "no-test-ran"),
        (job(tests=[row("not run")], depth="run"), "no-test-ran"),
        (job(tests=[row("blocked", build_s=2.0)], depth="build"), "failed"),
        (job(tests=[row("not run", build_s=2.0)], depth="build", report="a.json"), "passed"),
        (job(tests=[row("not run")], depth="build", report="a.json"), "no-test-ran"),
        (job(tests=[row()], depth="build"), "passed"),
        (job(tests=[row("not run")], depth="configure", report="a.json"), "passed"),
        (job("failure"), "no-report"),
        (job(), "no-report"),
        (job("failure", report="a.xml", report_error="damaged"), "no-report"),
        (job(tests=[RAN], bad_tests=1), "no-report"),
        (job(tests=[row("failed")], bad_tests=1), "failed"),
        # The step of the entry is not there.
        (job(test_step=None), "entry-does-not-fit"),
        # Old runs: GitHub gives no steps.
        ({"job": "x", "depth": "run", "conclusion": "failure", "ci_s": 3}, "no-report"),
        ({"job": "x", "depth": "run", "conclusion": "success", "ci_s": 3}, "no-report"),
        ({"job": "x", "depth": "run", "conclusion": "cancelled"}, "no-test-ran"),
    ],
)
def test_state_of_a_job(record, state):
    assert nights.job_result(ENTRY, record)["state"] == state


def test_one_row_for_each_test_and_platform():
    tests = [row(run_s=1.0), row("failed"), row(build_s=1.0), row() | {"platform": "q"}]
    skipped = {"why": {"p": ["a", "b"]}}
    result = nights.job_result(ENTRY, job(tests=tests, skipped=skipped))
    assert (result["passed"], result["failed"], result["skipped"]) == (0, 1, 1)


def test_worst_job_gives_the_state():
    assert nights.STATES == (
        "failed",
        "no-test-ran",
        "entry-does-not-fit",
        "no-report",
        "passed",
    )


def test_command(tmp_path, capsys):
    folder = tmp_path / "runs" / "bridle" / "2026-12"
    folder.mkdir(parents=True)
    for run in fixture("good", "no-test"):
        (folder / f"{run['run']}-1.json").write_text(json.dumps(run))
    args = ["nights", "--projects", str(ROOT / "projects.yaml"), "--data", str(tmp_path)]
    assert cli.main(args) == 0
    out = capsys.readouterr().out
    assert "bridle: 2 nights" in out and "affirmatrix: 0 nights" in out
    assert "2026-12-22 07:20 50999048427 no-test-ran" in out
    assert "last good night: 2026-12-17 49995986839" in out
    assert "2026-12-18 to 2026-12-21" in out and "step 'Fetch binary blobs'" in out
