# SPDX-FileCopyrightText: 2026 TiaC Systems
# SPDX-License-Identifier: Apache-2.0
import dataclasses
import json

import pytest

from cidashboard import nights, times
from cidashboard.projects import PullRequests

from .test_nights import AFFIRMATRIX, BRIDLE, NOW, fixture, later

ENTRY = PullRequests("test.yml", ("close.yml",))


def job(name: str, wait: int, ci: int, **more) -> dict:
    return {"job": name, "conclusion": "success", "wait_s": wait, "ci_s": ci} | more


def run(number: int, started: str, *jobs: dict, workflow="test.yml", attempt=1) -> dict:
    return {
        "workflow": workflow,
        "name": workflow.removesuffix(".yml").title(),
        "run": number,
        "attempt": attempt,
        "conclusion": "success",
        "created": f"2026-12-29T{started}Z",
        "started": f"2026-12-29T{started}Z",
        "jobs": list(jobs),
    }


def checks(number: int, *runs: dict) -> dict:
    return {"pr": number, "title": "T", "commit": "0" * 8, "branch": "b", "runs": list(runs)}


def rows(*sets: dict, hidden=()) -> list[dict]:
    return times.pull_rows(list(sets), ENTRY, frozenset(hidden))


def test_waiting_and_running_of_the_last_job_are_the_total_time():
    [row] = rows(
        checks(
            1,
            run(1, "10:00:30", job("Long wait", 100, 50), job("Long run", 10, 60)),
            run(2, "10:00:00", job("Docs", 5, 90), workflow="docs.yml"),
        )
    )
    assert row["last"] == {"workflow": "Test", "job": "Long wait"}
    assert (row["total_s"], row["wait_s"], row["run_s"]) == (180, 130, 50)
    assert row["started"] == "2026-12-29T10:00:00Z"
    assert [job["start_s"] for job in row["jobs"]] == [30, 30, 0]


def test_a_repeated_run_starts_at_0():
    [row] = rows(
        checks(
            1,
            run(1, "15:00:00", job("Test", 10, 20), attempt=2),
            run(2, "10:00:00", job("Docs", 5, 15), workflow="docs.yml"),
        )
    )
    assert (row["total_s"], row["started"]) == (30, "2026-12-29T10:00:00Z")
    [row] = rows(checks(1, run(1, "15:00:00", job("Test", 10, 20), attempt=2)))
    assert (row["total_s"], row["started"]) == (30, "2026-12-29T15:00:00Z")


def test_job_that_was_not_repeated_counts_with_its_run_time():
    old = {"job": "Old", "conclusion": "success", "ci_s": 100, "copied": True}
    [row] = rows(checks(1, run(1, "15:00:00", job("Test", 10, 20), old, attempt=2)))
    assert (row["total_s"], row["wait_s"], row["run_s"]) == (100, 0, 100)
    assert row["jobs"][1]["copied"] and "copied" not in row["jobs"][0]


def test_each_pull_request_once_with_its_newest_checks():
    found = rows(
        checks(1, run(1, "12:00:00", job("Test", 0, 1))),
        checks(2, run(2, "11:00:00", job("Test", 0, 2))),
        checks(1, run(3, "10:00:00", job("Test", 0, 3))),
    )
    assert [(row["pr"], row["total_s"]) for row in found] == [(1, 1), (2, 2)]
    hidden = rows(
        checks(1, run(1, "12:00:00", job("Test", 0, 1))),
        checks(1, run(3, "10:00:00", job("Test", 0, 3))),
        hidden=[1],
    )
    assert [row["total_s"] for row in hidden] == [3]


def test_ignored_workflow_in_an_old_file():
    close = run(2, "09:00:00", job("Close", 0, 9999), workflow="close.yml")
    assert rows(checks(1, close)) == []
    [row] = rows(checks(1, close, run(1, "10:00:00", job("Test", 1, 2))))
    assert row["total_s"] == 3


def test_at_most_110():
    sets = [
        checks(n, run(n, f"{n // 60:02}:{n % 60:02}:00", job("T", 0, 1))) for n in range(1, 121)
    ]
    found = rows(*sets)
    assert [found[0]["pr"], found[-1]["pr"], len(found)] == [120, 11, 110]


@pytest.mark.parametrize(
    ("now", "before", "width", "longer"),
    [
        (1000, [500, 600, 700, 800, 900], 0, True),  # above the middle half
        (790, [500, 600, 700, 800, 900], 0, False),  # in it
        (2100, [1980, 1990, 2000, 2001, 2002], 0, False),  # less than 10 % more
        (4, [3, 3, 3, 3, 3], 0, False),  # one second is not worth a mark
        (1000, [500, 600, 700, 800, 900], 1.5, False),  # in the usual range of a night
        (1300, [500, 600, 700, 800, 900], 1.5, True),
        (900, [3, 3, 3, 9000, 9000], 0, True),  # many times the usual value, in a wide range
        (300, [3, 3, 3, 9000, 9000], 0, False),  # less than 5 minutes more
    ],
)
def test_longer_than_usual(now, before, width, longer):
    result = times.compare(now, 10, before, width)
    assert result["longer"] == longer
    assert result["usual_s"] == sorted(before)[2] and result["before"] == 5


def test_too_few_earlier_values():
    result = times.compare(9999, 10, [1, 1, 1, 1], 0)
    assert result == {"now_s": 9999, "longer": False, "count": 10, "before": 4}


def test_median_of_the_last_10_against_those_before():
    sets = [
        checks(n, run(n, f"10:{n:02}:00", job("T", n, 100 if n > 10 else 10))) for n in range(1, 21)
    ]
    result = times.summary(rows(*sets), [])
    assert list(result) == ["pr_total", "pr_wait"]
    assert (result["pr_total"]["now_s"], result["pr_total"]["usual_s"]) == (116, 16)
    assert (result["pr_wait"]["now_s"], result["pr_wait"]["usual_s"]) == (16, 6)
    assert (result["pr_wait"]["count"], result["pr_wait"]["before"]) == (10, 10)


def night(duration: int | None, early: tuple[str, ...] | None = ()) -> nights.Night:
    [good] = nights.nights(BRIDLE, fixture("good"), NOW)
    return dataclasses.replace(good, duration_s=duration, stopped_early=early)


def test_night_against_the_full_nights_before():
    short = [night(10, ("hil",))] * 6
    full = [night(100)] * 5
    result = times.summary([], [*short, *full, night(120), night(None)])["night"]
    assert (result["now_s"], result["usual_s"], result["before"]) == (120, 100, 5)
    # With too few full nights, all count.
    result = times.summary([], [*short, *full[:4], night(120, ("hil",))])["night"]
    assert (result["usual_s"], result["before"]) == (10, 10)
    assert result["stopped_early"] == ["hil"]
    assert times.summary([], [night(100)] * 40)["night"]["before"] == 30
    assert times.summary([], []) == {}


def test_duration_from_the_planned_start():
    runs = fixture("good")
    [found] = nights.nights(BRIDLE, runs, NOW)
    lead = next(run for run in runs if "planned" in run)
    end = max(nights._time(run["ended"]) for run in runs)
    expected = int((end - nights._time(lead["planned"])).total_seconds())
    assert found.duration_s == expected == 36141
    late = nights._time(lead["created"]) - nights._time(lead.pop("planned"))
    [found] = nights.nights(BRIDLE, runs, NOW)
    assert found.duration_s == expected - late.total_seconds()


def test_repeated_lead_run_keeps_the_planned_start():
    runs = fixture("good")
    lead = next(run for run in runs if "planned" in run)
    again = json.loads(json.dumps(lead)) | {"attempt": 2}
    del again["planned"]
    [found] = nights.nights(BRIDLE, [*runs, again], NOW)
    assert found.duration_s == 36141


def test_night_that_runs_has_no_duration():
    lead = next(run for run in fixture("good") if "planned" in run)
    now = nights._time(lead["ended"])
    [found] = nights.nights(BRIDLE, [lead], now)
    assert found.running and found.duration_s is None


def test_failed_step_with_an_old_report():
    runs = fixture("good")
    samples = next(job for run in runs for job in run["jobs"] if job["job"] == "samples")
    samples |= {"conclusion": "failure", "failed_step": "Fetch", "test_step": "skipped"}
    [found] = nights.nights(BRIDLE, runs, NOW)
    assert found.jobs["samples"]["state"] == "failed" and found.stopped_early == ("samples",)


def test_job_that_was_cancelled_in_its_tests_stopped_early():
    runs = fixture("good")
    samples = next(job for run in runs for job in run["jobs"] if job["job"] == "samples")
    for key in ("report", "tests", "skipped"):
        samples.pop(key, None)
    samples |= {"conclusion": "cancelled", "test_step": "cancelled", "ci_s": 679}
    [found] = nights.nights(BRIDLE, runs, NOW)
    assert found.jobs["samples"]["state"] == "no-report" and found.stopped_early == ("samples",)


def test_old_night_does_not_say_if_a_job_stopped_early():
    runs = fixture("good")
    upstream = next(job for run in runs for job in run["jobs"] if job["job"] == "upstream")
    for key in ("failed_step", "test_step", "report", "tests", "skipped"):
        upstream.pop(key, None)
    upstream |= {"conclusion": "failure", "ci_s": 312}
    [found] = nights.nights(BRIDLE, runs, NOW)
    assert found.duration_s and found.stopped_early is None
    # Also if another job of the night did stop early.
    samples = next(job for run in runs for job in run["jobs"] if job["job"] == "samples")
    samples |= {"failed_step": "Fetch", "test_step": "skipped"}
    [found] = nights.nights(BRIDLE, runs, NOW)
    assert found.stopped_early is None


def test_job_that_never_started_stopped_early():
    runs = fixture("good")
    upstream = next(job for run in runs for job in run["jobs"] if job["job"] == "upstream")
    upstream.clear()
    upstream |= {"job": "upstream", "depth": "build", "conclusion": "cancelled"}
    [found] = nights.nights(BRIDLE, runs, NOW)
    assert found.stopped_early == ("upstream",)


def test_unknown_night_is_not_a_full_night():
    unknown = [night(10, None)] * 6
    result = times.summary([], [*unknown, *[night(100)] * 5, night(120, None)])["night"]
    assert (result["usual_s"], result["before"]) == (100, 5)
    assert "stopped_early" not in result


def test_push_counts_from_its_start():
    push = {
        "project": "affirmatrix",
        "workflow": "checks.yml",
        "run": 1,
        "attempt": 1,
        "event": "push",
        "commit": "0" * 8,
        "created": "2026-12-28T10:00:00Z",
        "ended": "2026-12-28T10:03:30Z",
        "jobs": [],
    }
    [found] = nights.nights(AFFIRMATRIX, [push], NOW)
    assert found.duration_s == 210


def test_failed_step_before_the_tests_stops_a_job_early():
    good, red = nights.nights(BRIDLE, [*fixture("good"), *later(fixture("no-test"), 1)], NOW)
    assert good.stopped_early == () and red.stopped_early == ("samples", "upstream")
