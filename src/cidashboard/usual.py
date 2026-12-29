# SPDX-FileCopyrightText: 2026 TiaC Systems
# SPDX-License-Identifier: Apache-2.0
"""Mark the times and sizes that are outside the usual range. The rules: docs/states.md.

A mark is information. It never changes a state.
"""

import datetime
import statistics
from collections.abc import Iterator
from typing import Any, NamedTuple

from . import nights

WINDOW = 30  # nights before the night that is judged
NEEDED = 10  # of them must have the value
WIDTH = 1.5  # of the middle half, added on both sides
# A green job with less than this share of its usual tests is not judged by its CI time.
ENOUGH_TESTS = 0.9


class Limit(NamedTuple):
    """What a value outside the range must also differ by from the median, to get a mark."""

    share: float  # of the median
    least: float = 0  # in the unit of the value


TIME, SIZE = 0.10, 0.01
# All limits, for each value.
LIMITS = {
    "start_delay_s": Limit(TIME, 30 * 60),
    "wait_s": Limit(TIME, 60),
    "ci_s": Limit(TIME, 3 * 60),
    "build_s": Limit(TIME, 5),
    "run_s": Limit(TIME, 5),
    "flash_b": Limit(SIZE),
    "ram_b": Limit(SIZE),
}
TEST_VALUES = ("build_s", "run_s", "flash_b", "ram_b")

Key = tuple[str, ...]  # metric, then job, name of the test, platform as far as they apply
Mark = dict[str, Any]


def judge(value: float, earlier: list[float], limit: Limit) -> Mark | None:
    """A mark, if the value is unusual. None also with too few earlier values."""
    if len(earlier) < NEEDED:
        return None
    first, median, third = statistics.quantiles(earlier, n=4, method="inclusive")
    width = WIDTH * (third - first)
    low, high = first - width, third + width
    difference = abs(value - median)
    small = difference < limit.share * median or difference < limit.least
    if low <= value <= high or not difference or small:
        return None
    numbers = {"value": value, "median": median, "low": max(low, 0), "high": high}
    return {key: round(number, 2) for key, number in numbers.items()}


def judge_nights(
    found: list[nights.Night], runs: dict[int, nights.Run]
) -> dict[int, dict[str, tuple[list[Mark], int, int]]]:
    """For each complete night, and each of its jobs: the marks, the number of values that
    were judged and the number that could not be. The job "" is the night itself.
    """
    complete = [night for night in found if not night.running]
    series: dict[Key, dict[int, float]] = {}
    result = {}
    for index, night in enumerate(complete):

        def earlier(key, index=index):
            history = series.get(key, {})
            return [history[i] for i in range(max(0, index - WINDOW), index) if i in history]

        jobs = {}
        for name in ["", *night.jobs]:
            marks, judged, not_judged = [], 0, 0
            for key, value in _values(night, name, runs):
                before = earlier(key)
                if key[0] == "ci_s" and _fewer_tests(night, name, runs, earlier):
                    not_judged += 1
                    continue
                if key[0] != "tests":
                    if len(before) >= NEEDED:
                        judged += 1
                    else:
                        not_judged += 1
                    if mark := judge(value, before, LIMITS[key[0]]):
                        names = dict(zip(("name", "platform"), key[2:], strict=False))
                        names = {k: v for k, v in names.items() if v}
                        marks.append({"metric": key[0]} | names | mark)
                series.setdefault(key, {})[index] = value
            jobs[name] = (sorted(marks, key=_order), judged, not_judged)
        result[night.night] = jobs
    return result


def newest_marks(jobs: dict[str, tuple[list[Mark], int, int]]) -> dict[str, Any]:
    """The marks and counts of one night together, as `changes` has them."""
    marks = [({"job": name} if name else {}) | mark for name, of in jobs.items() for mark in of[0]]
    return {
        "marks": sorted(marks, key=_order),
        "judged": sum(judged for _, judged, _ in jobs.values()),
        "not_judged": sum(not_judged for *_, not_judged in jobs.values()),
    }


def _order(mark: Mark) -> tuple[bool, float]:
    """Nights and jobs before tests, then the largest difference first."""
    share = abs(mark["value"] - mark["median"]) / max(mark["median"], 1)
    return "name" in mark, -share


def _tests_of(night: nights.Night, name: str, runs: dict[int, nights.Run]) -> int | None:
    """How many tests of a job ran: they reached its depth, or failed. None without a report."""
    stored = nights.stored(name, night.jobs[name], runs)
    if not stored or "tests" not in stored:
        return None
    return sum(
        row["state"] in nights.BAD or nights.reached(row, stored["depth"], stored.get("report", ""))
        for row in nights.rows_of(stored).values()
    )


def _fewer_tests(night, name, runs, earlier) -> bool:
    """Did clearly fewer tests run than usual? Then a short job is not fast."""
    count, before = _tests_of(night, name, runs), earlier(("tests", name))
    return count is not None and bool(before) and count < ENOUGH_TESTS * statistics.median(before)


def _values(
    night: nights.Night, name: str, runs: dict[int, nights.Run]
) -> Iterator[tuple[Key, float]]:
    """The values of a job of a night, or with `name` "" those of the night itself."""
    if not name:
        lead = runs[night.night]
        if "planned" in lead:
            delay = night.started - datetime.datetime.fromisoformat(lead["planned"])
            yield ("start_delay_s",), delay.total_seconds()
        return
    stored = nights.stored(name, night.jobs[name], runs)
    # A copied job is from an earlier attempt: its values were counted there.
    if not stored or stored.get("copied"):
        return
    if "wait_s" in stored:
        yield ("wait_s", name), stored["wait_s"]
    rows = nights.rows_of(stored)
    green = "success" in (stored["conclusion"], stored.get("test_step"))
    failed = any(row["state"] in nights.BAD for row in rows.values())
    # A job that stopped early is shorter, not faster.
    if green and "ci_s" in stored:
        yield ("ci_s", name), stored["ci_s"]
    # Not a value to mark: how many tests a green job usually has.
    if green and (count := _tests_of(night, name, runs)) is not None:
        yield ("tests", name), count
    # In a job that is red because of tests, the other tests have their values.
    if not (green or (failed and stored["conclusion"] == "failure")):
        return
    for (test, platform), row in rows.items():
        if row["state"] not in ("passed", "not run"):
            continue
        for metric in TEST_VALUES:
            if metric in row:
                yield (metric, name, test, platform), row[metric]
