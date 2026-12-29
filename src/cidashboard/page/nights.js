// SPDX-FileCopyrightText: 2026 TiaC Systems
// SPDX-License-Identifier: Apache-2.0
// The calculations of the nights, from nights.json. No DOM here, so node can test them.
"use strict";

(function (root) {
  const calc = root.calc || require("./calc.js");
  const RANGES = ["30", "90", "365", "all"];
  const DEPTHS = [["run", "ran"], ["build", "built"], ["configure", "only configured"]];

  const isDate = (text) => typeof text === "string" && /^\d{4}-\d{2}-\d{2}$/.test(text);
  const listOf = (value) => (Array.isArray(value) ? value : []);

  // A night that the page can use.
  function usable(night) {
    return Boolean(night) && isDate(night.date) && Number.isSafeInteger(night.night)
      && Boolean(night.jobs) && typeof night.jobs === "object"
      && Object.values(night.jobs).every((job) => job && typeof job === "object");
  }

  const all = (data) => listOf(data?.nights).filter(usable);

  // The first of the last `range` calendar days up to `end`, as on the overview.
  function firstDay(range, end) {
    if (range === "all" || !isDate(end)) return "";
    return new Date(Date.parse(`${end}T00:00:00Z`) - (Number(range) - 1) * 86400000).toISOString().slice(0, 10);
  }

  // The day of the newest data: when the files were made, or a newer night.
  function lastDay(data) {
    return [String(data?.generated).slice(0, 10), ...all(data).map((night) => night.date)].filter(isDate).sort().at(-1) || "";
  }

  // nights-30.json has 30 nights. With many pushes a day, they do not reach back 30 days.
  function tooShort(data) {
    const nights = all(data);
    return listOf(data?.nights).length >= 30 && nights.length > 0 && nights[0].date >= firstDay("30", lastDay(data));
  }

  // The nights of the last `range` days, the oldest first, with a gap for each date without one.
  function points(data, range) {
    const nights = all(data);
    const from = firstDay(range, lastDay(data));
    const shown = nights.filter((night) => night.date >= from);
    const first = shown.length ? shown[0].date : "9999-99-99";
    const gaps = listOf(data?.missing_dates).filter((date) => isDate(date) && date > first)
      .map((date) => ({ date, night: null, jobs: {}, state: "missing" }));
    return {
      list: [...shown, ...gaps].sort((a, b) => a.date.localeCompare(b.date)),
      broken: listOf(data?.nights).length - nights.length,
    };
  }

  // The night of an address: its number, or its date. Null if there is none: never another one.
  function find(data, wanted) {
    return all(data).findLast((night) => String(night.night) === wanted || night.date === wanted) || null;
  }

  // What tells the nights of one day apart: the time of the start, or the commit. Else "".
  function times(list) {
    const count = new Map();
    for (const { date } of list) count.set(date, (count.get(date) || 0) + 1);
    return list.map((point) => {
      if (point.night === null || count.get(point.date) < 2) return "";
      const start = /T(\d{2}:\d{2})/.exec(point.started);
      return start ? `, ${start[1]} UTC` : `, commit ${calc.text(point.commit)}`;
    });
  }

  // The newest night that is complete.
  function newest(data) {
    return all(data).findLast((night) => night.state !== "running") || null;
  }

  // The jobs, those of the newest night first. So a job keeps its colour in each range.
  function jobNames(list) {
    return [...new Set([...list].reverse().flatMap((point) => Object.keys(point.jobs)))];
  }

  // Did the job stop before its tests, or early? Then its time does not say that it was fast.
  function stopped(point, name) {
    return point.jobs[name]?.state === "no-test-ran" || listOf(point.stopped_early).includes(name);
  }

  // The sum over the jobs that have the number, or null if none has it: a gap is not 0.
  function sum(point, pick) {
    const values = Object.values(point.jobs).map(pick).filter(Number.isFinite);
    return values.length ? values.reduce((a, b) => a + b, 0) : null;
  }

  // A job in which no test ran counts 0 passed. A job without a report is not known.
  function passedOf(point, depth) {
    return sum(point, (job) => (job.depth === depth ? job.passed ?? (job.state === "no-test-ran" ? 0 : null) : null));
  }

  const number = (value) => (Number.isFinite(value) ? value : null);

  // The curves of the four charts. A curve without a value is not there.
  function curves(list) {
    const some = (found) => found.filter((curve) => curve.values.some((value) => value !== null));
    const tests = some(DEPTHS.map(([depth, name]) => ({ depth, name, values: list.map((point) => passedOf(point, depth)) })));
    const deep = tests.filter((curve) => curve.depth !== "configure");
    return {
      // "Only configured" is a curve only if it is all there is, as in the key numbers.
      tests: deep.length ? deep : tests,
      // The number of its colour is that of the job, also if another job has no time.
      times: some(jobNames(list).map((name, color) => ({
        name, color, values: list.map((point) => number(point.jobs[name]?.ci_s)), stopped: list.map((point) => stopped(point, name)),
      }))),
      delay: some([{ name: "delay", values: list.map((point) => number(point.start_delay_s)) }]),
      wait: some([{ name: "longest wait", values: list.map((point) => waits(point)[0]?.[1] ?? null) }]),
    };
  }

  // The waiting time of each job of a night, the longest first.
  function waits(point) {
    return Object.entries(point.jobs).filter(([, job]) => Number.isFinite(job.wait_s))
      .map(([name, job]) => [name, job.wait_s]).sort((a, b) => b[1] - a[1]);
  }

  // The bars of the time line of a night, in the order in which the jobs ran, and the jobs
  // whose start is not known.
  function timeline(night, names) {
    const known = ([, job]) => [job.start_s, job.ci_s].every(Number.isFinite);
    const jobs = Object.entries(night.jobs);
    const bars = jobs.filter(known).map(([name, job]) => {
      const wait_s = Number.isFinite(job.wait_s) ? job.wait_s : 0;
      return {
        label: name, title: name, start_s: job.start_s, wait_s, run_s: job.ci_s, end_s: job.start_s + wait_s + job.ci_s,
        color: names.indexOf(name), state: calc.state(job.state).word + (stopped(night, name) ? ", stopped early" : ""),
      };
    });
    bars.sort((a, b) => a.start_s + a.wait_s - b.start_s - b.wait_s);
    return { bars, unknown: jobs.filter((entry) => !known(entry)).map(([name]) => name) };
  }

  // For each job its value of each night, or null.
  function byJob(list, key) {
    return jobNames(list).map((name, color) => ({
      name, color, values: list.map((point) => number(point.jobs[name]?.[key])),
    })).filter((set) => set.values.some((value) => value !== null));
  }

  // The unusual values of a night and its jobs, as calc.markLines needs them.
  function marks(night) {
    return [["", night], ...Object.entries(night.jobs)].flatMap(([job, holder]) => (
      listOf(holder.marks).filter((mark) => mark && typeof mark.metric === "string")
        .map((mark) => (job ? { ...mark, job } : mark))));
  }

  const BAD = ["failed", "error", "blocked"];

  // The failed tests of a job, from the file of its run. One row for each test.
  function failedTests(run, name) {
    const job = listOf(run?.jobs).find((found) => found?.job === name);
    const found = new Map();
    for (const row of listOf(job?.tests)) {
      if (row && BAD.includes(row.state)) found.set(`${row.name}\n${row.platform || ""}`, row);
    }
    return [...found.values()];
  }

  // How many nights have no number of tests, or "".
  function withoutTests(list, unit) {
    const nights = list.filter((point) => point.night !== null);
    const empty = nights.filter((point) => DEPTHS.every(([depth]) => passedOf(point, depth) === null)).length;
    return empty ? `${empty} of ${calc.several(nights.length, unit)} have no report with tests` : "";
  }

  // Old runs do not say if a job stopped early. One sentence for it, or "": such a night can look complete.
  function unknownStops(list) {
    const complete = list.filter((point) => point.night !== null && point.state !== "running");
    const last = complete.findLastIndex((point) => !Array.isArray(point.stopped_early));
    if (last < 0) return "";
    const known = complete[last + 1];
    const from = known ? `Before ${calc.day(known.date)} ${known.date.slice(0, 4)} it` : "It";
    return `${from} is not known if a job stopped early`;
  }

  // One row of the table.
  function row(point) {
    return {
      passed: DEPTHS.map(([depth]) => passedOf(point, depth)),
      failed: sum(point, (job) => job.failed),
      skipped: sum(point, (job) => job.skipped),
      ci_s: sum(point, (job) => job.ci_s),
      wait_s: waits(point)[0]?.[1] ?? null,
      delay_s: number(point.start_delay_s),
      stopped: jobNames([point]).filter((name) => stopped(point, name)),
    };
  }

  const nights = {
    RANGES, all, firstDay, lastDay, tooShort, points, find, times, newest, jobNames, stopped, curves, waits, withoutTests, unknownStops, row,
    timeline, byJob, marks, failedTests,
  };
  if (typeof module === "object" && module.exports) module.exports = nights;
  else root.nights = nights;
})(globalThis);
