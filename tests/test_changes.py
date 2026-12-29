# SPDX-FileCopyrightText: 2026 TiaC Systems
# SPDX-License-Identifier: Apache-2.0
"""What changed since the last good night. The fixtures are real nights of bridle."""

import dataclasses
import datetime
import json

from cidashboard import changes, nights, site

from .test_nights import BRIDLE, fixture
from .test_site import read, store

NOW = datetime.datetime(2027, 1, 10, tzinfo=datetime.UTC)
NONE = {kind: [] for kind in changes.KINDS}


def compare(runs):
    """The changes of the newest night of the runs."""
    found = nights.nights(BRIDLE, runs, NOW)
    last = {run["run"]: run for run in runs}
    return changes.changes(BRIDLE.repo, found, nights.latest(found), last)


def job(runs, name, after):
    """The stored job of the night that was created after `after`."""
    return next(j for r in runs if r["created"] > after for j in r["jobs"] if j["job"] == name)


def names(found, kind):
    return [(test["job"], test["name"]) for test in found["tests"][kind]]


def test_the_same_commit_and_a_job_without_a_report():
    found = compare(fixture("good", "no-test"))
    assert found["base"] == {
        "night": 49995986839,
        "date": "2026-12-17",
        "commit": "4fb3b94c",
        "good": True,
        "run_url": "https://github.com/tiacsys/bridle/actions/runs/49995986839",
        "logs_until": "2027-01-16",
    }
    # The run of the failing job, not the lead run.
    assert found["first_bad"]["run_url"].endswith("/51003128682")
    assert found["same_commit_jobs"] == ["samples", "upstream"]
    assert found["same_commit"] is True and found["compare_url"] is None
    assert [commit["commit"] for commit in found["night_commits"]] == ["4fb3b94c"]
    # Its tests are not "missing". (The fixtures of the two nights have other tests
    # of the other jobs, so those show up.)
    assert not [name for job, name in names(found, "missing") if job in ("samples", "upstream")]
    assert found["jobs"]["samples"] == {
        "state": "no-test-ran",
        "depth": "build",
        "compared": False,
        "was_state": "passed",
        "was_passed": 2,
        "ci_s": found["jobs"]["samples"]["ci_s"],
        "was_ci_s": found["jobs"]["samples"]["was_ci_s"],
    }
    assert found["jobs"]["hil"]["compared"]


def test_a_new_commit_and_the_step_of_a_real_failure():
    runs = fixture("after-gap", "red-cleanup")
    found = compare(runs)
    assert found["base"]["date"] == "2026-11-30" and found["base"]["good"]
    assert found["first_bad"]["date"] == "2026-12-06" and found["same_commit"] is False
    assert found["compare_url"] == "https://github.com/tiacsys/bridle/compare/9f6ac848...29a5a05a"
    assert found["jobs"]["samples"]["state"] == "failed"
    assert found["tests"] == NONE
    night = nights.latest(nights.nights(BRIDLE, runs, NOW))
    assert str(night.date) == "2026-12-06"
    assert night.jobs["samples"]["failed_step"] == "Post Clean working directory"


def test_without_a_good_night_the_night_before_counts():
    found = compare(fixture("before-gap", "after-gap"))
    assert found["base"]["date"] == "2026-10-30" and found["base"]["good"] is False
    assert found["first_bad"] is None and found["same_commit"] is None
    assert found["tests"] == NONE  # no report before the gap
    assert not any(job["compared"] for job in found["jobs"].values())
    assert compare(fixture("good")) is None


def test_new_missing_newly_failed_and_repaired_tests():
    runs = fixture("after-gap", "red-cleanup")
    before = job(runs, "hil", "2026-11-30")["tests"]
    after = job(runs, "hil", "2026-12-06")["tests"]
    gone, broken = before[0]["name"], before[1]["name"]
    after[0]["name"] = "new.test"
    after[1]["state"] = "failed"
    found = compare(runs)
    assert names(found, "new") == [("hil", "new.test")]
    assert names(found, "missing") == [("hil", gone)]
    assert names(found, "newly_failed") == [("hil", broken)]
    assert names(found, "repaired") == []

    before[1]["state"] = "failed"
    after[1]["state"] = "passed"
    found = compare(runs)
    assert names(found, "repaired") == [("hil", broken)]
    assert names(found, "newly_failed") == []


def test_a_test_that_is_skipped_or_only_built_is_missing():
    runs = fixture("after-gap", "red-cleanup")
    now = job(runs, "hil", "2026-12-06")
    first, second = now["tests"]
    del second["run_s"]
    second["state"] = "not run"
    now["tests"] = [second]
    now["skipped"] = {"Quarantine": {first["platform"]: [first["name"]]}}
    missing = compare(runs)["tests"]["missing"]
    assert sorted((test["state"], test.get("reason")) for test in missing) == [
        ("not run", None),
        ("skipped", "Quarantine"),
    ]


def test_a_report_with_bad_rows_is_not_compared():
    runs = fixture("after-gap", "red-cleanup")
    now = job(runs, "hil", "2026-12-06")
    now["tests"].pop()
    now["bad_tests"] = 1
    found = compare(runs)
    assert found["tests"] == NONE and not found["jobs"]["hil"]["compared"]


def test_the_files_have_the_changes(tmp_path):
    runs = fixture("after-gap", "red-cleanup")
    hil = job(runs, "hil", "2026-12-06")
    row = hil["tests"][0]
    hil["tests"] += [row | {"name": f"new.test{n}"} for n in range(60)]
    store(tmp_path / "data", runs)
    site.build([BRIDLE], tmp_path / "data", tmp_path / "site", NOW, {})
    root = tmp_path / "site" / "api" / "v1"
    entry = read(root / "index.json")["projects"][0]
    latest = read(root / "bridle" / "latest.json")
    for found, most in ((entry["changes"], 5), (latest["changes"], 50)):
        assert found["tests"]["new"]["count"] == 60 and len(found["tests"]["new"]["list"]) == most
        assert (root / "bridle" / found["tests"]["new"]["list"][0]["file"]).is_file()
    problem = entry["problems"]["samples"]
    assert problem["run_url"].startswith("https://github.com/tiacsys/bridle/actions/runs/")
    assert problem["logs_until"] >= "2027-01-01"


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


GOOD = fixture("after-gap")  # 30 November, commit 9f6ac848
DAY = "2026-11-30"


def rows(runs, name):
    return job(runs, name, "2026-01-01")["tests"]


def red(runs, name, step="Fetch binary blobs"):
    """A job that stopped before its tests."""
    stopped = job(runs, name, "2026-01-01")
    stopped |= {"conclusion": "failure", "failed_step": step, "test_step": "skipped"}
    del stopped["tests"]


def test_the_same_commit_only_for_jobs_that_stopped_with_it():
    broken = later(GOOD, 1)
    red(broken, "samples")  # a server, on the commit of the good night
    both = later(GOOD, 2, commit="bbbbbbb")
    red(both, "samples")
    rows(both, "hil")[0]["state"] = "failed"  # and the new commit breaks a test
    found = compare(GOOD + broken + both)
    assert found["same_commit"] is False and found["same_commit_jobs"] == ["samples"]
    # `base` is the last good night, not the night before. `first_bad` is not the newest.
    assert found["base"]["date"] == DAY and found["first_bad"]["date"] == "2026-12-01"
    assert names(found, "newly_failed") == [("hil", rows(both, "hil")[0]["name"])]


def test_a_failed_test_is_not_repaired_by_less():
    bad = later(GOOD, 1)
    rows(bad, "hil")[0]["state"] = "failed"  # it ran and failed
    built_only = later(GOOD, 2)
    row = rows(built_only, "hil")[0]
    row["state"] = "not run"
    del row["run_s"]
    ran = later(GOOD, 2)
    # Without a good night, the night before counts.
    for runs in (bad, built_only, ran):
        red(runs, "samples")
    assert compare(bad + built_only)["tests"]["repaired"] == []
    assert names(compare(bad + ran), "repaired") == [("hil", row["name"])]
    # Neither is a test that is now skipped, or did not run.
    for state in ("skipped", "not run"):
        row["state"] = state
        assert compare(bad + built_only)["tests"]["repaired"] == []


def test_a_new_failing_test_is_newly_failed():
    now = later(GOOD, 1)
    rows(now, "hil").append(rows(now, "hil")[0] | {"name": "new.bad", "state": "failed"})
    found = compare(GOOD + now)
    assert found["tests"]["new"] == [
        {
            "job": "hil",
            "name": "new.bad",
            "platform": rows(now, "hil")[0]["platform"],
            "state": "failed",
        }
    ]
    assert names(found, "newly_failed") == [("hil", "new.bad")]


def test_a_test_whose_row_says_skipped_is_missing():
    now = later(GOOD, 1)
    rows(now, "hil")[0]["state"] = "skipped"
    assert [test["name"] for test in compare(GOOD + now)["tests"]["missing"]] == [
        rows(GOOD, "hil")[0]["name"]
    ]


def test_a_missing_test_is_listed_for_7_good_nights():
    name = rows(GOOD, "hil")[0]["name"]
    without = []
    for days in range(1, 10):
        night = later(GOOD, days)
        del rows(night, "hil")[0]
        without.append(night)
    for count in range(1, 10):
        found = compare(GOOD + [run for night in without[:count] for run in night])
        listed = [(t["name"], t["last_date"]) for t in found["tests"]["missing"]]
        assert listed == ([(name, DAY)] if count <= 7 else []), count


def test_a_job_that_stopped_has_no_complete_report():
    for conclusion, step, state, compared, missing, unknown in [
        ("failure", "failure", "passed", False, False, False),  # stopped in the middle
        ("cancelled", "cancelled", "failed", False, False, False),
        ("failure", "failure", "failed", True, False, True),  # red, but it may have stopped
        ("failure", "success", "passed", True, True, False),  # a later step, as the clean-up
        ("failure", "success", "failed", True, True, False),
    ]:
        now = later(GOOD, 1)
        hil = job(now, "hil", "2026-01-01")
        hil |= {"conclusion": conclusion, "test_step": step}
        del hil["tests"][1]
        hil["tests"][0]["state"] = state
        found = compare(GOOD + now)
        case = (conclusion, step, state)
        assert found["jobs"]["hil"]["compared"] is compared, case
        assert bool(found["tests"]["missing"]) is missing, case
        assert found["jobs"]["hil"].get("missing_unknown", False) is unknown, case
        # A failed test is news also then.
        assert bool(found["tests"]["newly_failed"]) is (compared and state == "failed"), case


def test_a_test_that_broke_later_has_another_cause():
    one = later(GOOD, 1)
    rows(one, "hil")[0]["state"] = "failed"  # on the commit of the good night
    two = later(GOOD, 2, commit="bbbbbbb")
    for row in rows(two, "hil"):
        row["state"] = "failed"  # the new commit breaks a second test
    found = compare(GOOD + one + two)
    assert found["jobs"]["hil"]["state"] == "failed"
    assert found["same_commit"] is False and found["same_commit_jobs"] == []
    same = later(one, 1, commit="bbbbbbb")
    assert compare(GOOD + one + same)["same_commit_jobs"] == ["hil"]


def test_a_skipped_row_is_not_there():
    skipped = later(GOOD, 1)
    rows(skipped, "hil")[0]["state"] = "skipped"
    gone = later(GOOD, 2)
    del rows(gone, "hil")[0]
    # A good night in which it was only skipped does not count, and it is not new.
    assert compare(skipped + gone)["tests"]["missing"] == []
    assert compare(GOOD + later(skipped, 1))["tests"]["new"] == []


def test_pushes_look_back_7_days_and_at_least_7_good_ones():
    name = rows(GOOD, "hil")[0]["name"]
    runs = list(GOOD)
    for days in range(1, 9):
        night = later(GOOD, days)
        del rows(night, "hil")[0]
        runs += night
    found = nights.nights(BRIDLE, runs, NOW)
    last = {run["run"]: run for run in runs}
    close = [
        dataclasses.replace(night, started=found[0].started + datetime.timedelta(hours=n))
        for n, night in enumerate(found)
    ]

    def missing(nights_, push):
        result = changes.changes(BRIDLE.repo, nights_, nights_[-1], last, push)
        return [test["name"] for test in result["tests"]["missing"]]

    # 8 pushes without it, in a few hours: it is still there.
    assert missing(close, True) == [name] and missing(close, False) == []
    assert missing(found, True) == []  # they are 8 days apart


def test_a_removed_job_and_a_lower_depth_are_named():
    fewer = dataclasses.replace(
        BRIDLE,
        jobs=tuple(
            dataclasses.replace(j, depth="build") if j.name == "hil" else j
            for j in BRIDLE.jobs
            if j.name != "apps"
        ),
    )
    now = later(GOOD, 1)
    job(now, "hil", "2026-01-01")["depth"] = "build"
    runs = GOOD + now + later(GOOD, 2)
    job(runs[-len(GOOD) :], "hil", "2026-01-01")["depth"] = "build"
    found = nights.nights(fewer, runs, NOW)
    last = {run["run"]: run for run in runs}
    result = changes.changes(BRIDLE.repo, found, found[-1], last)
    assert result["removed_jobs"] == ["apps"]
    # The night before has the new depth too: the older good night counts.
    assert result["jobs"]["hil"]["was_depth"] == "run"
    assert "was_depth" not in result["jobs"]["samples"]
