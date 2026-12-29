// SPDX-FileCopyrightText: 2026 TiaC Systems
// SPDX-License-Identifier: Apache-2.0
"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const calc = require("../../src/cidashboard/page/calc.js");
const prs = require("../../src/cidashboard/page/prs.js");
const example = require("../fixtures/page/prs.json");

const pr = (number, total_s, more) => ({ pr: number, title: `t${number}`, total_s, wait_s: 1, run_s: total_s - 1, jobs: [], ...more });
const many = (times) => prs.read({ prs: times.map((time, i) => pr(1000 - i, time)) });

test("the last ten and the ones before, without what cannot be shown", () => {
  const found = prs.read({ prs: [null, { pr: "x", total_s: 5 }, pr(1, null), pr(2, -5), pr(3, 5, { title: null, jobs: [null, { start_s: 0 }] })] });
  assert.deepEqual([found.list.length, found.broken, found.list[0].title, found.list[0].jobs], [1, 4, "", []]);
  assert.deepEqual(prs.read(null), { list: [], last: [], before: [], broken: 0 });
  const all = prs.read(example);
  assert.deepEqual([all.last.length, all.before.length, all.broken], [10, 14, 0]);
  assert.equal(all.last[0].pr, example.prs[0].pr);
});

test("the last PRs are compared with the ones before", () => {
  const usual = Array(8).fill(600);
  const result = (now) => prs.compare(many([...Array(10).fill(now), ...usual])).result;
  assert.deepEqual([700, 650, 400, 600].map((now) => result(now)), ["longer", "same", "shorter", "same"]);
  // Some seconds more are never "longer".
  assert.equal(prs.compare(many([...Array(10).fill(62), ...Array(8).fill(3)])).result, "same");
  assert.equal(prs.compare(many([...Array(10).fill(63), ...Array(8).fill(3)])).result, "longer");
  // Above the usual range, or three times the usual value and five minutes more.
  const wide = [...Array(6).fill(100), ...Array(4).fill(9000)];
  assert.equal(prs.compare(many([...Array(10).fill(399), ...wide])).result, "same");
  assert.equal(prs.compare(many([...Array(10).fill(401), ...wide])).result, "longer");
  const few = prs.compare(many([...Array(10).fill(700), 1, 1, 1, 1]));
  assert.deepEqual(few, { now: 700, usual: null, result: null });
});

test("the result in words", () => {
  const text = (times) => { const found = many(times); return prs.compareText(found, prs.compare(found)); };
  assert.equal(text([...Array(10).fill(7200), ...Array(5).fill(600)]),
    "Median 2 h 0 min, before 10 min: ▲ longer. Grey: 5 earlier PRs. Dots: the last 10, their height has no meaning");
  assert.equal(text([60, 60]), "Median 1 min. Fewer than 5 earlier PRs: no comparison. Dots: the last 2, their height has no meaning");
});

test("bars and dots fit the data file", () => {
  const found = prs.read(example);
  const chart = prs.histogram(found);
  assert.deepEqual([chart.unit, chart.step, chart.rest], ["hours", 0.5, null]);
  const inBar = (list, i) => list.filter((one) => one.total_s >= i * 1800 && one.total_s < (i + 1) * 1800);
  chart.bars.forEach((bar, i) => assert.equal(bar.y, inBar(found.before, i).length, `bar ${i}`));
  assert.equal(chart.bars.reduce((sum, bar) => sum + bar.y, 0), 14);
  assert.equal(chart.dots.length, 10);
  for (const dot of chart.dots) assert.equal(Math.floor(dot.x * 2), Math.floor(dot.pr.total_s / 1800));
  assert.equal(new Set(chart.dots.map((dot) => `${dot.x} ${dot.y}`)).size, 10);
});

test("the chart is readable for seconds and for many hours", () => {
  const chart = (times) => prs.histogram(many(times));
  const short = chart([3, 4, 5, 50]);
  assert.deepEqual([short.unit, short.step, short.bars.length], ["seconds", 5, 11]);
  assert.equal(chart([100, 9000]).unit, "minutes");
  assert.deepEqual([chart([0]).bars.length, chart([0]).max], [1, 0.1 * 1]);
  // One PR of 152 hours does not press the others into one bar.
  const long = chart([...Array(11).fill(1800), ...Array(8).fill(3600), 547200]);
  assert.equal(long.unit, "minutes");
  assert.equal(long.rest, 65);
  assert.deepEqual(long.bars.map((bar) => bar.y).filter(Boolean), [1, 8, 1]);
  assert.equal(prs.barText(long, long.bars.length - 1), "1 earlier PR: 65 minutes or longer");
  assert.equal(prs.barText(chart([...Array(11).fill(9000), 20000]), 5), "1 earlier PR: 2.5 to 3 hours");
});

test("the checks of a PR, the last to end first", () => {
  const job = (name, start_s, wait_s, run_s) => ({ job: name, start_s, wait_s, run_s });
  const [one] = prs.read({ prs: [pr(1, 60, { jobs: [job("a", 0, 5, 5), job("b", 20, 1, 39), job("c", 0, 1, 50)] })] }).list;
  assert.deepEqual(prs.checks(one).map((check) => [check.job, check.end_s]), [["b", 60], ["c", 51], ["a", 10]]);
});

test("where the time of a PR went", () => {
  const job = (workflow, name, start_s, wait_s, run_s) => ({ workflow, job: name, start_s, wait_s, run_s, conclusion: "success" });
  const { list } = prs.read({ prs: [
    pr(2, 60, { jobs: [job("Docs", "build", 0, 5, 50), job("Checks", "a", 0, 1, 20), job("Checks", "b", 10, 3, 40)] }),
    pr(1, 9, { jobs: [job("Checks", "a", 0, 1, 8)] }),
  ] });
  // The workflow with the longest run time has the first colour.
  const names = prs.workflows(list);
  assert.deepEqual(names, ["Checks", "Docs"]);
  assert.deepEqual(prs.byWorkflow(list, names, "run_s").map((set) => [set.name, set.values]), [["Checks", [60, 8]], ["Docs", [50, null]]]);
  assert.deepEqual(prs.byWorkflow(list, names, "wait_s").map((set) => set.values), [[3, 1], [5, null]]);
  // A workflow with one job has its own name, one with some jobs the names of the jobs.
  assert.deepEqual(prs.timeline(list[0], names).map((bar) => [bar.label, bar.title, bar.color, bar.end_s]), [
    ["Docs", "Docs: build", 1, 55], ["b", "Checks: b", 0, 53], ["a", "Checks: a", 0, 21],
  ]);
  assert.equal(prs.timeline(list[1], names)[0].label, "a");
  list[1].jobs[0].copied = true;
  assert.match(prs.timeline(list[1], names)[0].state, /^success, from an earlier attempt/);
});

test("the axis of a time has round steps and a unit", () => {
  const axis = (...values) => { const a = calc.timeAxis(values); return [a.unit, Number(a.step.toPrecision(3)), Number(a.max.toPrecision(3))]; };
  assert.deepEqual(axis(3), ["seconds", 0.5, 3]);
  assert.deepEqual(axis(859), ["minutes", 2, 16]);
  assert.deepEqual(axis(25300), ["hours", 1, 8]);
  assert.deepEqual(axis(7200), ["minutes", 20, 120]);
  assert.deepEqual(axis(547200), ["hours", 20, 160]);
  assert.deepEqual(axis(0, null, undefined), ["seconds", 0.2, 0.2]);
});

test("addresses of data files and of a PR", () => {
  assert.equal(calc.file("a b", "tests/x@y~z.json"), "api/v1/a%20b/tests/x%40y~z.json");
  assert.equal(calc.file("bridle", "prs.json"), "api/v1/bridle/prs.json");
  for (const bad of ["../index.json", "tests/../x.json", "https://x/y.json", "tests/.json", "runs/1", undefined]) {
    assert.equal(calc.file("bridle", bad), null, bad);
  }
  assert.equal(calc.pullUrl("a/b", 5), "https://github.com/a/b/pull/5");
  assert.equal(calc.pullUrl("a/b/c", 5), null);
  assert.equal(calc.address({ project: "a", view: "details", pr: 5, at: "pr" }), "./?project=a&view=details&pr=5#pr");
  assert.equal(calc.route("?project=a&view=details&pr=x", "#pr").pr, "x");
});

test("a missing or broken name is said, never undefined", () => {
  const job = { start_s: 0, wait_s: 0, run_s: 5, workflow: {} };
  const [found] = prs.read({ prs: [{ pr: 1, total_s: 5, title: {}, last: {}, jobs: [job] }] }).list;
  assert.equal(found.title, "");
  assert.deepEqual(found.last, { workflow: "unknown", job: "unknown" });
  assert.deepEqual([found.jobs[0].workflow, found.jobs[0].job, found.jobs[0].conclusion], ["unknown", "unknown", "unknown"]);
});
