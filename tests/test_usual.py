# SPDX-FileCopyrightText: 2026 TiaC Systems
# SPDX-License-Identifier: Apache-2.0
"""The usual range of times and sizes."""

import pytest

from cidashboard import nights, usual

from .test_nights import BRIDLE, NOW, fixture, later

STEADY = [100, 101, 99, 100, 102, 98, 100, 101, 99, 100]


ANY_TIME = usual.Limit(usual.TIME)  # without a least difference


def marked(values, limit=ANY_TIME):
    """The indexes of the values that are marked, each judged by those before it."""
    return [
        i
        for i, value in enumerate(values)
        if usual.judge(value, values[max(0, i - usual.WINDOW) : i], limit)
    ]


def test_one_outlier():
    assert marked([*STEADY, 140, 100]) == [10]
    assert usual.judge(140, STEADY, usual.Limit(usual.TIME)) == {
        "value": 140,
        "median": 100,
        "low": 97,
        "high": 103,
    }
    assert marked([*STEADY, 60]) == [10]


def test_a_lasting_shift_is_marked_until_it_is_usual():
    marks = marked([*STEADY, *[140] * 30])
    assert marks[0] == 10 and marks == list(range(10, 10 + len(marks)))
    assert len(marks) < 25


def test_constant_values_and_small_differences():
    assert marked([100] * 40) == []
    # Outside the range, but less than the least difference.
    assert marked([*[100] * 10, 109]) == [] and marked([*[100] * 10, 110]) == [10]
    assert marked([*[100] * 10, 101], usual.Limit(usual.SIZE)) == [10]
    assert marked([*[1000] * 10, 1009], usual.Limit(usual.SIZE)) == []


def test_nothing_is_marked_with_fewer_than_10_earlier_values():
    assert marked([*[100] * 9, 500]) == []
    assert marked([*[100] * 10, 500]) == [10]


def test_the_nights_and_values_that_count():
    base = fixture("after-gap")
    runs = []
    for days in range(12):
        night = later(base, days)
        hil = next(job for run in night for job in run["jobs"] if job["job"] == "hil")
        hil["ci_s"], hil["tests"][0]["run_s"] = 1000, 10.0
        hil["tests"][1]["flash_b"] = 5000
        if days in (3, 4):
            del hil["ci_s"]  # a missing value is not 0
        if days == 11:
            hil |= {"ci_s": 2000}
            hil["tests"][0]["run_s"] = 30.0
            hil["tests"][1]["flash_b"] = 5100
        if days == 10:
            hil |= {"ci_s": 1, "conclusion": "failure", "test_step": "skipped"}
        runs += night
    found = nights.nights(BRIDLE, runs, NOW)
    last = {run["run"]: run for run in runs}
    result = usual.judge_nights(found, last)
    marks, judged, not_judged = result[found[-1].night]["hil"]
    of_hil = {m["metric"]: m["value"] for m in marks}
    # 11 earlier nights, 2 without a CI time and 1 that stopped: 8 values are too few.
    assert of_hil == {"run_s": 30.0, "flash_b": 5100}
    assert judged and not_judged
    # The stopped job is not "faster", and nothing is judged in the first 10 nights.
    assert all(m["metric"] != "ci_s" for m in result[found[-2].night]["hil"][0])
    assert all(of[:2] == ([], 0) for night in found[:10] for of in result[night.night].values())


def judged(count, change):
    """The judgment of `hil` in the last of some nights. `change` sets the values of each."""
    base = fixture("after-gap")
    runs = []
    for days in range(count):
        night = later(base, days)
        change(days, next(job for run in night for job in run["jobs"] if job["job"] == "hil"))
        runs += night
    found = nights.nights(BRIDLE, runs, NOW)
    result = usual.judge_nights(found, {run["run"]: run for run in runs})
    marks, *counts = result[found[-1].night]["hil"]
    return {mark["metric"]: mark["value"] for mark in marks}, counts


def test_only_the_30_nights_before_count():
    def change(days, hil):
        hil["ci_s"] = 5000 if days < 15 else 1200 if days == 45 else 1000

    assert judged(46, change)[0]["ci_s"] == 1200


def test_failed_tests_do_not_count_in_the_range():
    def change(days, hil):
        test = hil["tests"][0]
        test["run_s"] = 10.0
        if days % 2 and days < 24:
            test |= {"state": "failed", "run_s": 100.0}
        if days == 24:
            test["run_s"] = 30.0

    assert judged(25, change)[0] == {"run_s": 30.0}


def test_a_job_with_fewer_tests_is_not_faster():
    def change(days, hil):
        hil["ci_s"] = 1000
        if days == 12:
            hil["ci_s"] = 500
            del hil["tests"][1]

    marks, (count, not_judged) = judged(13, change)
    assert "ci_s" not in marks and not_judged >= 1 and count

    def full(days, hil):
        hil["ci_s"] = 500 if days == 12 else 1000

    assert judged(13, full)[0]["ci_s"] == 500


def test_a_failed_test_does_not_hide_the_other_tests():
    def change(days, hil):
        hil["ci_s"] = 1000
        hil["tests"][1]["run_s"] = 10.0
        if days == 12:
            hil |= {"ci_s": 2000, "conclusion": "failure", "test_step": "failure"}
            hil["tests"][0]["state"] = "failed"
            hil["tests"][1]["run_s"] = 30.0

    assert judged(13, change)[0] == {"run_s": 30.0}


@pytest.mark.parametrize(
    "metric, least",
    [("start_delay_s", 1800), ("wait_s", 60), ("ci_s", 180), ("build_s", 5), ("run_s", 5)],
)
def test_the_least_difference_of_each_time(metric, least):
    limit = usual.LIMITS[metric]
    # So small a median, that 10 % of it is always less than the least difference.
    earlier = [10] * 10
    for value, is_marked in [(10 + least - 0.01, False), (10 + least, True)]:
        assert bool(usual.judge(value, earlier, limit)) is is_marked, value
    # A large value needs 10 % too.
    large = [100 * least] * 10
    assert usual.judge(100 * least + 2 * least, large, limit) is None


def test_memory_has_no_least_difference():
    for metric in ("flash_b", "ram_b"):
        assert usual.judge(101, [100] * 10, usual.LIMITS[metric])
        assert usual.judge(100.9, [100] * 10, usual.LIMITS[metric]) is None
