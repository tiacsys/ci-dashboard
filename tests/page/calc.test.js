// SPDX-FileCopyrightText: 2026 TiaC Systems
// SPDX-License-Identifier: Apache-2.0
"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const calc = require("../../src/cidashboard/page/calc.js");

const NOW = Date.parse("2026-12-29T18:00:00Z");
const project = (name, more) => ({
  project: name, state: "passed", collected: "2026-12-29T15:00:00Z", recent: [], ...more,
});

test("the worst state comes first, then the name", () => {
  const list = [
    project("fresh"), project("a-report", { state: "no-report" }),
    project("z-notest", { state: "no-test-ran" }), project("y-failed", { state: "failed" }),
    project("x-fit", { state: "entry-does-not-fit" }), project("old", { collected: null }),
    project("none", { state: null }), project("b-failed", { state: "failed" }),
  ];
  assert.deepEqual(calc.order(list, NOW).map((p) => p.project), [
    "b-failed", "y-failed", "z-notest", "x-fit", "a-report", "none", "old", "fresh",
  ]);
  assert.ok(calc.rank(project("a", { incomplete: true }), NOW) < calc.rank(project("a"), NOW));
});

test("a state that the page does not know is with the problems", () => {
  const list = [
    project("a-fresh"), project("b-old", { collected: null }), project("c-none", { state: null }),
    project("z-new", { state: "new-state" }), project("y-report", { state: "no-report" }),
  ];
  assert.deepEqual(calc.order(list, NOW).map((p) => p.project), [
    "y-report", "z-new", "c-none", "b-old", "a-fresh",
  ]);
});

test("an old result is old", () => {
  assert.equal(calc.freshness(project("a"), NOW).old, false);
  assert.equal(calc.freshness(project("a"), NOW + 24 * 3600000).old, true);
  assert.equal(calc.freshness(project("a", { collected: null }), NOW).old, true);
  assert.equal(calc.freshness(project("a", { collected: "soon" }), NOW).old, true);
});

test("one box for each of the last 30 days", () => {
  const days = calc.days(project("a", {
    recent: [
      { night: 1, date: "2026-11-30", state: "passed", passed: { run: 1 } },
      { night: 2, date: "2026-12-28", state: "failed", passed: {} },
    ],
    missing_dates: ["2026-11-01", "2026-12-01"],
  }), "2026-12-29T10:00:00Z");
  assert.equal(days.length, 30);
  assert.deepEqual([days[0].date, days[0].state], ["2026-11-30", "passed"]);
  assert.deepEqual([days[1].date, days[1].state], ["2026-12-01", "missing"]);
  assert.deepEqual([days[29].date, days[29].state], ["2026-12-29", "quiet"]);
  assert.equal(days[28].state, "failed");
});

test("a day with some pushes has the worst state, and says if a later one passed", () => {
  const push = project("a", {
    event: "push",
    recent: [
      { night: 1, date: "2026-12-29", state: "failed", passed_by_depth: { run: 1 } },
      { night: 2, date: "2026-12-29", state: "passed", passed_by_depth: { run: 2 } },
      { night: 3, date: "2026-12-29", state: "running", passed_by_depth: {} },
    ],
  });
  const list = calc.days(push, "2026-12-29T10:00:00Z");
  const box = list[29];
  assert.deepEqual([box.night, box.count, box.state, box.later], [2, 3, "failed", true]);
  assert.deepEqual(box.passed_by_depth, { run: 2 });
  assert.equal(calc.dayText(push, box), "29 Dec: Failed, the worst of 3 pushes; a later push passed");

  push.recent[1].state = "no-report";
  const worse = calc.days(push, "2026-12-29T10:00:00Z")[29];
  assert.deepEqual([worse.state, worse.later], ["failed", false]);
  assert.equal(calc.dayText(push, worse), "29 Dec: Failed, the worst of 3 pushes; the newest: no report");

  push.recent = push.recent.slice(1, 2);
  push.recent.unshift({ night: 0, date: "2026-12-29", state: "new-state" });
  push.recent[1].state = "passed";
  assert.equal(calc.days(push, "2026-12-29T10:00:00Z")[29].state, "new-state");
});

test("nights that stop are a problem, but today alone is not", () => {
  const night = { night: 1, date: "2026-12-17", state: "passed", passed_by_depth: { run: 1 } };
  const stopped = project("z-stopped", {
    date: "2026-12-17", recent: [night], missing_dates: ["2026-12-18", "2026-12-28"],
  });
  assert.equal(calc.stoppedSince(stopped), "2026-12-17");
  const old = project("a-old", { collected: "2026-12-01T00:00:00Z" });
  const list = [project("a-fresh"), old, stopped, project("b", { state: "no-report" })];
  assert.deepEqual(calc.order(list, NOW).map((p) => p.project), ["b", "z-stopped", "a-old", "a-fresh"]);
  // The first night after the stop still runs: it is not over.
  const running = { night: 2, date: "2026-12-29", state: "running" };
  assert.equal(calc.stoppedSince({ ...stopped, running: true, recent: [night, running] }), "2026-12-17");
  // Nothing is missing yet, a gap is over, or the project counts pushes.
  const fine = (more) => assert.equal(calc.stoppedSince({ ...stopped, ...more }), null);
  fine({ missing_dates: [] });
  fine({ missing_dates: ["2026-12-16"] });
  fine({ event: "push" });
  fine({ recent: [night, { ...running, state: "passed" }] });
  // What the collector did not read is not missing.
  fine({ collected: "2026-12-18T01:00:00Z" });
});

test("a pass says how deep it went", () => {
  const word = (passed_by_depth, state = "passed") => calc.stateWord(project("a", { state, passed_by_depth }));
  assert.equal(word({ configure: 2, build: 2, run: 1 }), "Passed");
  assert.equal(word({ configure: 2, build: 2, run: 0 }), "Passed (only built)");
  assert.equal(word({ configure: 2 }), "Passed (only configured)");
  assert.equal(word({}), "Passed");
  assert.equal(word({ configure: 2 }, "failed"), "Failed");
});

test("the numbers are not one sum, and a fall is said in words", () => {
  const parts = calc.passedParts(project("a", {
    passed_by_depth: { configure: 257, build: 11, run: 33 },
    last_good_passed_by_depth: { configure: 257, build: 769, run: 33 },
    last_good_date: "2026-12-17",
  }));
  assert.deepEqual(parts.map((p) => [p.text, p.fewer]), [
    ["33 ran", false], ["11 built (758 fewer than on 17 Dec)", true], ["257 only configured", false],
  ]);
  const none = project("a", { passed_by_depth: {}, last_good_passed_by_depth: { run: 2 }, last_good_date: "2026-12-17" });
  assert.equal(calc.passedParts(none)[0].text, "0 ran (2 fewer than on 17 Dec)");
  assert.deepEqual(calc.passedParts(project("a")), []);
});

test("a problem in words", () => {
  const problem = {
    state: "no-test-ran", depth: "build", failed_step: "Fetch", nights_in_state: 12,
    since_date: "2026-12-18",
  };
  assert.equal(
    calc.problemText(project("a"), "samples", problem),
    "samples: no test ran. The step “Fetch” stopped the job. 12 nights, since 18 Dec.",
  );
  const push = project("a", { event: "push" });
  assert.match(calc.problemText(push, "tests", problem), /12 pushes, since 18 Dec\./);
  const failed = { state: "failed", depth: "run", failed: 1, failed_step: "Post", nights_in_state: 1 };
  assert.equal(
    calc.problemText(push, "hil", { ...failed, since_date: "2026-12-18" }),
    "hil: failed. 1 test failed. The step “Post” failed. 1 push, since 18 Dec.",
  );
});

test("only a link to a run on GitHub", () => {
  assert.equal(
    calc.runUrl({ repo: "tiacsys/bridle", night: 5 }),
    "https://github.com/tiacsys/bridle/actions/runs/5",
  );
  for (const repo of ["a/b/c", "../x", "a/..", "javascript:1//", undefined]) {
    assert.equal(calc.runUrl({ repo, night: 5 }), null);
  }
  assert.equal(calc.runUrl({ repo: "a/b", night: "5" }), null);
});

test("an unknown state is shown, not hidden", () => {
  assert.equal(calc.state("new-state").word, "new-state");
  // Never "undefined" or "[object Object]".
  assert.deepEqual([undefined, null, {}, "", "constructor"].map((name) => calc.state(name).word),
    ["unknown", "unknown", "unknown", "unknown", "constructor"]);
  assert.equal(calc.state("no-test-ran").word, "No test ran");
  assert.notEqual(calc.state("no-test-ran").symbol, calc.state("failed").symbol);
});

const changes = (more) => ({
  base: { night: 1, date: "2026-12-17", commit: "aaaaaaa", good: true },
  tests: Object.fromEntries(["new", "missing", "newly_failed", "repaired"].map((k) => [k, { count: 0, list: [] }])),
  jobs: { hil: { compared: true }, samples: { compared: false } },
  removed_jobs: [],
  marks: { count: 0, list: [] },
  judged: 3,
  not_judged: 0,
  same_commit: null,
  same_commit_jobs: [],
  ...more,
});

test("changed tests in words", () => {
  const gone = changes();
  gone.tests.missing = { count: 7, list: [{ job: "hil", name: "x", platform: "b", last_date: "2026-12-16" }] };
  const passed = project("a", { changes: gone });
  assert.equal(calc.changesTitle(passed), "Since the good night before, 17 Dec");
  assert.deepEqual(calc.testLines(passed), ["7 tests missing: hil: x (b), last on 16 Dec, and 6 more."]);
  assert.deepEqual(calc.comparedLines(passed), ["Tests not compared, a report is missing or not complete: samples."]);
  // With a good night, "repaired" is not possible.
  const same = project("a", { changes: changes() });
  assert.deepEqual(calc.testLines(same), []);
  assert.equal(calc.comparedLines(same)[1], "In the other jobs, no test is new, missing or newly failed.");
  const all = project("a", { changes: changes({ jobs: { hil: { compared: true } } }) });
  assert.deepEqual(calc.comparedLines(all), ["No test is new, missing or newly failed."]);
  const unknown = project("a", { changes: changes({ jobs: { hil: { compared: true, missing_unknown: true } } }) });
  assert.match(calc.comparedLines(unknown)[0], /^Missing tests not compared.*: hil\.$/);
  // Nothing was compared: do not say that nothing changed.
  const none = project("a", { changes: changes({ jobs: { hil: { compared: false } } }) });
  assert.deepEqual(calc.comparedLines(none), ["Tests not compared, a report is missing or not complete: hil."]);
  const before = project("a", { event: "push", changes: changes({ base: { date: "2026-12-17", good: false } }) });
  assert.equal(calc.changesTitle(before), "Since the push before, 17 Dec");
  assert.match(calc.comparedLines(before)[1], /newly failed or repaired\.$/);
  const lost = project("a", { changes: changes({
    removed_jobs: ["apps"], jobs: { hil: { compared: true, was_depth: "run", depth: "build" } },
  }) });
  assert.deepEqual(calc.testLines(lost), [
    "No longer in projects.yaml: apps.", "hil: the depth in projects.yaml went from run to build.",
  ]);
});

test("the commit is named as the cause only for the jobs that had it", () => {
  const cause = (same_commit, same_commit_jobs) =>
    calc.causeText(project("a", { changes: changes({ same_commit, same_commit_jobs }) }));
  assert.equal(cause(null, []), null);
  assert.equal(cause(false, []), null);
  assert.match(cause(true, ["samples"]), /^The problem started without a new commit in this repo\./);
  assert.match(cause(false, ["samples"]), /^In samples, the problem started without/);
  assert.match(cause(false, ["apps", "hil", "samples"]), /^In apps, hil and samples, the/);
});

test("unusual values in words, and that some are not judged", () => {
  const mark = (more) => ({ value: 7200, median: 3600, low: 0, high: 4000, ...more });
  const marked = project("a", { changes: changes({ marks: { count: 5, list: [
    mark({ metric: "start_delay_s" }),
    mark({ metric: "ci_s", job: "samples" }),
    mark({ metric: "run_s", job: "hil", name: "uart", platform: "b", value: 15.55, median: 7.2 }),
    mark({ metric: "flash_b", job: "hil", name: "uart", value: 81000, median: 80000 }),
  ] } }) });
  assert.deepEqual(calc.markLines(marked), [
    "Start delay 2 h 0 min, usually about 1 h 0 min.",
    "samples: CI time 2 h 0 min, usually about 1 h 0 min.",
    "hil: uart (b), run time 15.6 s, usually about 7.2 s.",
    "hil: uart, flash 81,000 bytes, usually about 80,000 bytes.",
    "1 more unusual value.",
  ]);
  const judged = (judged, not_judged, all) =>
    calc.judgedText(project("a", { changes: changes({ judged, not_judged }) }), all);
  assert.equal(judged(5, 0, true), null);
  assert.match(judged(0, 4), /cannot be marked yet/);
  assert.equal(judged(5, 4), null);
  assert.match(judged(5, 4, true), /^4 of 9 times and sizes are not judged/);
});

test("times, logs and links", () => {
  assert.deepEqual([undefined, 45, 720, 10983].map(calc.duration), ["–", "45 s", "12 min", "3 h 3 min"]);
  assert.equal(calc.logsText("2027-01-17", NOW), "GitHub keeps the logs until 17 Jan.");
  assert.equal(calc.logsText("2026-12-28", NOW), "The logs expired after 28 Dec.");
  assert.equal(calc.logsText(undefined, NOW), "");
  const run = "https://github.com/a/b/actions/runs/5";
  const compare = "https://github.com/a/b/compare/aaaaaaa...bbbbbbb";
  assert.equal(calc.githubUrl("a/b", run), run);
  assert.equal(calc.githubUrl("a/b", compare), compare);
  for (const bad of ["javascript:alert(1)", "https://example.org/a/b/actions/runs/5", `${run}?x`, undefined]) {
    assert.equal(calc.githubUrl("a/b", bad), null);
  }
  assert.equal(calc.githubUrl("c/d", run), null);
});

test("the problem in one line", () => {
  const stopped = { state: "no-test-ran", failed_step: "Fetch" };
  const line = (more) => calc.problemLine(project("a", more));
  assert.equal(line({}), "");
  assert.equal(line({ problems: { samples: stopped, hil: { state: "failed", failed: 2, failed_step: "Post" } } }),
    "hil: failed, 2 tests, failed in “Post” · samples: no test ran, stopped in “Fetch”");
  // All jobs passed, but a test is gone.
  const gone = changes();
  gone.tests.missing.count = 1;
  assert.equal(line({ changes: gone }), "1 test missing");
  assert.equal(line({ changes: { tests: null } }), "");
});

test("a note says that the data is old, stopped or not complete", () => {
  assert.deepEqual(calc.notes(project("a"), NOW), []);
  const night = { night: 1, date: "2026-12-17", state: "passed" };
  const all = calc.notes(project("a", {
    collected: "2026-12-26T00:00:00Z", incomplete: true, date: "2026-12-17", recent: [night], missing_dates: ["2026-12-18"],
  }), NOW);
  assert.equal(all[0], "No night since 17 Dec.");
  assert.match(all[1], /^Data collected 3 days ago\. This is old/);
  assert.match(all[2], /^The newest runs are left out/);
});

test("a key number has its usual value, and is not there without data", () => {
  assert.deepEqual(calc.tiles(project("a")), []);
  const part = (more) => ({ now_s: 10140, usual_s: 1920, longer: true, count: 10, before: 67, ...more });
  const tiles = calc.tiles(project("a", {
    times: { pr_total: part({ count: 4 }), pr_wait: null, night: part({ longer: false, stopped_early: ["samples", "upstream"] }) },
    passed_by_depth: { configure: 257, build: 11, run: 33 },
    last_good_passed_by_depth: { configure: 257, build: 769, run: 33 }, last_good_date: "2026-12-17",
  }));
  assert.deepEqual(tiles.map((t) => [t.label, t.sign, t.text, t.notes]), [
    ["Time per PR, last 4", "▲", "2 h 49 min", ["usually 32 min"]],
    ["Duration of the last night, from the planned start", "", "2 h 49 min",
      ["usually 32 min", "shorter: samples and upstream stopped early"]],
    ["Tests that passed", "▼", "33 ran, 11 built", ["last good night, 17 Dec: 33 ran, 769 built"]],
  ]);
  const push = calc.tiles(project("a", { event: "push", times: { night: { now_s: 5 } }, passed_by_depth: { configure: 3 } }));
  assert.deepEqual(push.map((t) => [t.label, t.text, t.notes]), [
    ["Duration of the last push", "5 s", ["no usual value yet"]], ["Tests that passed", "3 only configured", []],
  ]);
  assert.equal(calc.compared({ now_s: null }), null);
});

test("an address opens the same view", () => {
  const none = { project: null, view: "summary", unknown: null, pr: null, night: null, range: null, at: "" };
  assert.deepEqual(calc.route("?project=a%2Fb&view=details"), { ...none, project: "a/b", view: "details" });
  assert.deepEqual(calc.route("?view=x"), { ...none, unknown: "x" });
  assert.deepEqual(calc.route("?pr=5"), { ...none, view: "details", pr: "5" });
  assert.deepEqual(calc.route("?night=5"), { ...none, view: "details", night: "5" });
  assert.equal(calc.address({}), "./");
  assert.equal(calc.address({ project: "a b" }), "./?project=a+b");
  for (const to of [{ project: "a&b", view: "details" }, { project: "c", view: "summary" }]) {
    assert.deepEqual(calc.route(calc.address(to).slice(2)), { ...none, ...to });
  }
});
