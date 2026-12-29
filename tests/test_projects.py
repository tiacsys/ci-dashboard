# SPDX-FileCopyrightText: 2026 TiaC Systems
# SPDX-License-Identifier: Apache-2.0
import datetime

import pytest

from cidashboard import projects

from .conftest import ROOT

GOOD = """
demo:
  repo: tiacsys/demo
  night:
    workflow: night.yml
    event: schedule
    planned:
      - {from: 2026-01-01, at: "02:00 Europe/Berlin"}
      - {from: 2026-12-30, at: "20:17 Europe/Berlin"}
  jobs:
    tests: {workflow: night.yml, job: "Tests", step: "Run", report: [a.xml], depth: run}
"""


def problems(text: str) -> str:
    with pytest.raises(projects.ProjectsError) as raised:
        projects.parse(text)
    return "\n".join(raised.value.problems)


def test_the_list_of_this_repo_is_correct():
    found = {project.name: project for project in projects.load(ROOT / "projects.yaml")}
    assert list(found) == ["bridle", "affirmatrix"]
    assert found["bridle"].logs_days == 30
    assert found["affirmatrix"].logs_days == 90
    assert [job.depth for job in found["bridle"].jobs][0] == "configure"


def test_planned_times():
    [demo] = projects.parse(GOOD)
    assert [line.from_date for line in demo.night.planned] == [
        datetime.date(2026, 1, 1),
        datetime.date(2026, 12, 30),
    ]
    assert demo.night.planned[1].time == datetime.time(20, 17)


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("tiacsys/demo", "other/demo", "demo.repo"),
        ("tiacsys/demo", "tiacsys/..", "demo.repo"),
        ("workflow: night.yml\n", "workflow: ../night.yml\n", "demo.night.workflow"),
        ("event: schedule", "event: daily", "demo.night.event"),
        ("event: schedule", "event: push", "only for 'event: schedule'"),
        ("Europe/Berlin", "Europe/Nowhere", "'Europe/Nowhere' is not a time zone"),
        ("02:00 Europe", "2 Europe", "is not a time and a time zone such as"),
        ("2026-12-30", "30.12.2026", "'30.12.2026' is not a date such as"),
        ("2026-12-30", "2026-02-30", "'2026-02-30' is not a date"),
        ("2026-12-30", "2025-01-01", "dates must go up"),
        ("Europe/Berlin", "Factory", "'Factory' is not a time zone"),
        ("Europe/Berlin", "posixrules", "'posixrules' is not a time zone"),
        ("  repo:", "  logs_days: 30.0\n  repo:", "30.0 is not a whole number"),
        ("depth: run", "depth: all", "demo.jobs.tests.depth"),
        ('step: "Run", ', "", "'step' is a required property"),
        ("report: [a.xml]", "report: []", "demo.jobs.tests.report"),
        ("depth: run", "depth: run, color: red", "'color' was unexpected"),
        ("  repo:", "  logs_days: 0\n  repo:", "demo.logs_days"),
        ("demo:\n  repo", "../demo:\n  repo", "is not a short name"),
        ("demo:\n  repo", '"demo\\n":\n  repo', "is not a short name"),
        ("tiacsys/demo", '"tiacsys/demo\\n"', "demo.repo"),
    ],
)
def test_wrong_entry(old, new, message):
    assert old in GOOD
    assert message in problems(GOOD.replace(old, new, 1))


def test_schedule_needs_planned_times():
    text = GOOD[: GOOD.index("    planned:")] + GOOD[GOOD.index("  jobs:") :]
    assert "'planned' is a required property" in problems(text)


def test_a_project_cannot_be_there_twice():
    assert "occurs twice" in problems(GOOD + GOOD)


def test_two_entries_for_one_job():
    extra = "    again: {workflow: night.yml, job: Tests, step: Run, report: [a], depth: run}\n"
    assert "same workflow and job as 'tests'" in problems(GOOD + extra)


@pytest.mark.parametrize("text", ["", "- a list", "demo: [", "{}"])
def test_not_a_list_of_projects(text):
    assert problems(text)


def test_report_is_optional():
    [demo] = projects.parse(GOOD.replace("report: [a.xml], ", ""))
    assert demo.jobs[0].report == ()


def test_pull_requests():
    lines = "  pull_requests: {workflow: t.yml, ignore: [close.yml]}\n"
    [demo] = projects.parse(GOOD + lines)
    assert demo.pull_requests == projects.PullRequests("t.yml", ("close.yml",))
    assert projects.parse(GOOD)[0].pull_requests is None
    assert "'t.yml' has the tests" in problems(GOOD + lines.replace("close.yml", "t.yml"))
    assert "demo.pull_requests.workflow" in problems(GOOD + lines.replace("t.yml", "../t.yml"))


def test_merge_keys():
    text = GOOD.replace("tests: {", "tests: &tests {") + (
        "    more: &more {<<: *tests, job: More}\n    last: {<<: *more, job: Last}\n"
    )
    [demo] = projects.parse(text)
    assert [(job.job, job.step) for job in demo.jobs][1:] == [("More", "Run"), ("Last", "Run")]


@pytest.mark.parametrize(
    "text",
    [
        "demo: !!python/name:os.system",
        "demo: !!int abc",
        "demo: !!bool abc",
        "demo: !!timestamp abc",
        "demo: !!float ''",
        "demo: " + "1" * 5000,
        "demo: " + "[" * 5000,
        GOOD.replace("tiacsys/demo", "1" * 4000),
        "1: {}",
        "? [a]\n: b",
    ],
)
def test_no_traceback(text):
    assert "Error" not in problems(text)
