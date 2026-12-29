// SPDX-FileCopyrightText: 2026 TiaC Systems
// SPDX-License-Identifier: Apache-2.0
"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const calc = require("../../src/cidashboard/page/calc.js");
const nights = require("../../src/cidashboard/page/nights.js");

const night = (day, jobs, more) => ({ night: day, date: `2026-12-${String(day).padStart(2, "0")}`, state: "passed", jobs, ...more });
const days = (found) => found.list.map((point) => [point.date.slice(8), point.night]);

test("the nights of a range, with a gap for each date without one", () => {
  const data = {
    generated: "2026-12-05T10:00:00Z",
    nights: [night(1, {}), night(3, {}), null, night(5, {}), { date: "x", jobs: {} }, night(4, { hil: null })],
    missing_dates: ["2026-12-02", "2026-12-04"],
  };
  const all = nights.points(data, "all");
  assert.deepEqual(days(all), [["01", 1], ["02", null], ["03", 3], ["04", null], ["05", 5]]);
  assert.equal(all.broken, 3);
  assert.deepEqual(nights.points(null, "30"), { list: [], broken: 0 });
});

test("a range is calendar days, not nights", () => {
  const data = {
    generated: "2026-12-31T10:00:00Z", nights: [night(1, {}), night(2, {}), night(31, {})],
    missing_dates: ["2026-12-01", "2026-12-03"],
  };
  assert.equal(nights.firstDay("30", "2026-12-31"), "2026-12-02");
  assert.deepEqual(days(nights.points(data, "30")), [["02", 2], ["03", null], ["31", 31]]);
  assert.equal(nights.points({ ...data, generated: "2027-03-01" }, "30").list.length, 0);
  assert.equal(nights.lastDay({ ...data, generated: undefined }), "2026-12-31");
  // 30 pushes in two days do not reach back 30 days: the file with all nights is necessary.
  const pushes = Array.from({ length: 30 }, (_, i) => night(20 + (i % 2), {}));
  assert.equal(nights.tooShort({ nights: pushes }), true);
  assert.equal(nights.tooShort(data), false);
  assert.equal(nights.tooShort({ nights: [{ ...night(1, {}), date: "2026-11-01" }, ...pushes] }), false);
});

test("a night by its number or its date, and never another one", () => {
  const data = { nights: [night(1, {}), night(3, {}), { ...night(3, {}), night: 4 }, night(5, {}, { state: "running" })] };
  const found = (wanted) => nights.find(data, wanted)?.night ?? null;
  assert.deepEqual(["1", "2026-12-03", "2026-12-02", "2", "", "x"].map(found), [1, 4, null, null, null, null]);
  assert.equal(nights.newest(data).night, 4);
  assert.equal(nights.newest({}), null);
});

test("no value is left out: a job that stopped early has its own sign", () => {
  const list = [
    night(1, { hil: { state: "passed", depth: "run", passed: 3, ci_s: 100, wait_s: 5 } }),
    night(2, { hil: { state: "no-test-ran", depth: "run", ci_s: 4 }, apps: { state: "failed", ci_s: 7, wait_s: 9 } }),
    { date: "2026-12-03", night: null, jobs: {} },
    night(4, { hil: { state: "no-report", depth: "run", ci_s: 101, wait_s: 1 }, apps: { state: "failed", ci_s: 8, wait_s: 2 } },
      { stopped_early: ["apps"], start_delay_s: 0 }),
  ];
  const { tests, times, delay, wait } = nights.curves(list);
  assert.deepEqual(tests.map((c) => [c.name, c.values]), [["ran", [3, 0, null, null]]]);
  assert.deepEqual(times, [
    { name: "hil", color: 0, values: [100, 4, null, 101], stopped: [false, true, false, false] },
    { name: "apps", color: 1, values: [null, 7, null, 8], stopped: [false, false, false, true] },
  ]);
  assert.deepEqual(delay[0].values, [null, null, null, 0]);
  assert.deepEqual(wait[0].values, [5, 9, null, 2]);
  assert.deepEqual(nights.waits(list[3]), [["apps", 2], ["hil", 1]]);
  assert.equal(nights.withoutTests(list, "night"), "1 of 3 nights have no report with tests");
  assert.deepEqual(nights.row(list[3]), {
    passed: [null, null, null], failed: null, skipped: null, ci_s: 109, wait_s: 2, delay_s: 0, stopped: ["apps"],
  });
});

test("it says from when on it is known if a job stopped early", () => {
  const known = { stopped_early: [] };
  const list = [night(1, {}), night(2, {}), { date: "2026-12-03", night: null, jobs: {} }, night(4, {}, known), night(5, {}, { state: "running" })];
  assert.equal(nights.unknownStops(list), "Before 4 Dec 2026 it is not known if a job stopped early");
  assert.equal(nights.unknownStops(list.slice(0, 2)), "It is not known if a job stopped early");
  assert.equal(nights.unknownStops(list.slice(2)), "");
});

test("a curve without data is not there", () => {
  const only = [night(1, { a: { state: "passed", depth: "configure", passed: 2 } })];
  const found = nights.curves(only);
  assert.deepEqual([found.tests.map((c) => c.name), found.times, found.delay, found.wait], [["only configured"], [], [], []]);
  const both = nights.curves([night(1, { a: { depth: "configure", passed: 2 }, b: { depth: "build", passed: 1 } })]);
  assert.deepEqual(both.tests.map((c) => c.name), ["built"]);
});

test("a job keeps its place, and so its colour, in a longer range", () => {
  const list = [night(1, { gone: {}, a: {} }), night(2, { b: {}, a: {} })];
  assert.deepEqual(nights.jobNames(list.slice(1)), ["b", "a"]);
  assert.deepEqual(nights.jobNames(list), ["b", "a", "gone"]);
  // Also if the job before it has no time.
  const { times } = nights.curves([night(1, { a: {}, b: { ci_s: 5 } })]);
  assert.deepEqual(times.map((curve) => [curve.name, curve.color]), [["b", 1]]);
});

test("the axis of a number has whole round steps", () => {
  assert.deepEqual(calc.countAxis([0, 769, null]), { step: 200, max: 800 });
  assert.deepEqual(calc.countAxis([3]), { step: 1, max: 3 });
  assert.deepEqual(calc.countAxis([]), { step: 1, max: 1 });
});

test("the night and the range are in the address", () => {
  const to = { project: "a", view: "details", night: 5, range: "90", at: "night" };
  assert.equal(calc.address(to), "./?project=a&view=details&night=5&range=90#night");
  assert.equal(calc.address({ project: "a", range: "30" }), "./?project=a");
  assert.equal(calc.route("?night=2026-12-20").night, "2026-12-20");
});

test("the time line of a night, and the jobs without a start", () => {
  const one = night(1, {
    late: { state: "passed", start_s: 60, wait_s: 30, ci_s: 10 }, first: { state: "no-test-ran", start_s: 0, wait_s: 5, ci_s: 50 },
    copied: { state: "passed", ci_s: 7, copied: true },
  });
  const { bars, unknown } = nights.timeline(one, ["late", "first"]);
  assert.deepEqual(bars.map((bar) => [bar.label, bar.end_s, bar.color, bar.state]), [
    ["first", 55, 1, "No test ran, stopped early"], ["late", 100, 0, "Passed"],
  ]);
  assert.deepEqual(unknown, ["copied"]);
  assert.deepEqual(nights.byJob([one, { night: null, jobs: {} }], "wait_s").map((set) => [set.name, set.values]), [
    ["late", [30, null]], ["first", [5, null]],
  ]);
});

test("the unusual values and the failed tests of a night", () => {
  const mark = { metric: "ci_s", value: 9, median: 1 };
  const one = night(1, { hil: { marks: [mark, null] }, apps: { marks: null } }, { marks: [{ ...mark, metric: "start_delay_s" }] });
  assert.deepEqual(nights.marks(one).map((found) => [found.metric, found.job]), [["start_delay_s", undefined], ["ci_s", "hil"]]);
  const row = { name: "a", platform: "b", state: "failed" };
  const run = { jobs: [{ job: "hil", tests: [row, row, { name: "c", state: "passed" }, null] }] };
  assert.deepEqual(nights.failedTests(run, "hil"), [row]);
  assert.deepEqual(nights.failedTests(run, "samples"), []);
  assert.deepEqual(nights.failedTests({}, "hil"), []);
});

test("the search, and the axis of a size", () => {
  const tests = [{ name: "drivers.entropy", platform: "magpie" }, { name: "net" }, null];
  assert.deepEqual(calc.search(tests, " MAGPIE").map((found) => found.name), ["drivers.entropy"]);
  assert.equal(calc.search(null, "").length, 0);
  // 1 % more is visible.
  assert.deepEqual(calc.sizeAxis([80000, null, 80800]), { step: 200, min: 80000, max: 80800 });
  assert.deepEqual(calc.sizeAxis([5]), { step: 1, min: 5, max: 6 });
});

test("an axis near the values", () => {
  assert.deepEqual(calc.nearAxis([32, null, 33], 1, true), { step: 1, min: 31, max: 34 });
  assert.deepEqual(calc.nearAxis([7200, 7920], 3600), { step: 0.05, min: 1.95, max: 2.25 });
  // From 0 on, if the values fill that, or if there is none.
  assert.equal(calc.nearAxis([10, 33], 1, true), null);
  assert.equal(calc.nearAxis([1, 1], 1, true), null);
  assert.equal(calc.nearAxis([null], 1, true), null);
});

test("nights of one day have the time of their start", () => {
  const list = [night(1, {}), night(2, {}, { started: "2026-12-02T08:34:46Z" }), night(2, {}, { commit: "abc" }), night(2, {})];
  assert.deepEqual(nights.times(list), ["", ", 08:34 UTC", ", commit abc", ", commit unknown"]);
});
