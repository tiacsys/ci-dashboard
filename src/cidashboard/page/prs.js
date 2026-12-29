// SPDX-FileCopyrightText: 2026 TiaC Systems
// SPDX-License-Identifier: Apache-2.0
// The calculations of the pull requests, from prs.json. No DOM here, so node can test them.
"use strict";

(function (root) {
  const calc = root.calc || require("./calc.js");
  const LAST = 10; // PRs that are compared with the ones before
  const ENOUGH = 5; // earlier PRs for a comparison
  const BINS = 16;
  // The rule of times.py, see docs/states.md: by a share and by seconds, or many times as long.
  const [SHARE, LEAST, TIMES, MUCH] = [1.1, 60, 3, 300];

  const isTime = (value) => Number.isFinite(value) && value >= 0;

  // The PRs that the page can use, the newest first as in the file, and how many it cannot use.
  function read(data) {
    const all = Array.isArray(data?.prs) ? data.prs : [];
    const list = all.filter((pr) => pr && Number.isSafeInteger(pr.pr) && isTime(pr.total_s)).map((pr) => ({
      ...pr,
      title: typeof pr.title === "string" ? pr.title : "",
      last: pr.last ? { workflow: calc.text(pr.last.workflow), job: calc.text(pr.last.job) } : null,
      jobs: (Array.isArray(pr.jobs) ? pr.jobs : []).filter((job) => (
        job && [job.start_s, job.wait_s, job.run_s].every(isTime))).map((job) => ({
        ...job, workflow: calc.text(job.workflow), job: calc.text(job.job), conclusion: calc.text(job.conclusion),
      })),
    }));
    return { list, last: list.slice(0, LAST), before: list.slice(LAST), broken: all.length - list.length };
  }

  // Between two values the quantile is on the line between them, as in usual.py.
  function quantile(values, part) {
    const sorted = [...values].sort((a, b) => a - b);
    const at = (sorted.length - 1) * part;
    const low = sorted[Math.floor(at)];
    return low + (sorted[Math.ceil(at)] - low) * (at - Math.floor(at));
  }

  // The last PRs against the ones before. "Longer" has the same rule as in index.json.
  function compare({ last, before }) {
    const now = quantile(last.map((pr) => pr.total_s), 0.5);
    if (before.length < ENOUGH) return { now, usual: null, result: null };
    const old = before.map((pr) => pr.total_s);
    const usual = quantile(old, 0.5);
    const longer = (now > quantile(old, 0.75) && now >= SHARE * usual && now - usual >= LEAST)
      || (now > TIMES * usual && now - usual >= MUCH);
    const shorter = now < quantile(old, 0.25) && now * SHARE <= usual && usual - now >= LEAST;
    return { now, usual, result: longer ? "longer" : shorter ? "shorter" : "same" };
  }

  const RESULTS = { longer: "▲ longer", shorter: "▼ shorter", same: "no clear change" };

  function compareText(found, compared) {
    const { now, usual, result } = compared;
    const dots = `Dots: the last ${found.last.length}, their height has no meaning`;
    const grey = `Grey: ${calc.several(found.before.length, "earlier PR")}. ${dots}`;
    if (result) return `Median ${calc.duration(now)}, before ${calc.duration(usual)}: ${RESULTS[result]}. ${grey}`;
    return `Median ${calc.duration(now)}. Fewer than ${ENOUGH} earlier PRs: no comparison. ${found.before.length ? grey : dots}`;
  }

  // Bars for the PRs before, dots for the last ones. Some very long PRs would press all
  // others into one bar: then the last bar has all from `rest` on.
  function histogram({ last, before }) {
    const all = [...last, ...before].map((pr) => pr.total_s);
    const most = Math.max(...all);
    const top = most > 3 * quantile(all, 0.9) ? quantile(all, 0.9) : most;
    const [unit, size] = calc.timeUnit(top, 10800);
    const step = calc.roundStep(Math.max(top / size, 1) / BINS);
    const regular = Math.floor(top / size / step + 1e-9) + 1;
    const cut = most / size >= regular * step;
    const bin = (pr) => Math.min(Math.floor(pr.total_s / size / step + 1e-9), regular);
    const bars = Array(regular + (cut ? 1 : 0)).fill(0);
    for (const pr of before) bars[bin(pr)] += 1;
    // Twelve dots are as high as the highest bar. Without bars, a dot is one PR.
    const high = Math.max(...bars) / 12 || 1;
    const stacked = {};
    const dots = last.map((pr) => {
      const at = bin(pr);
      stacked[at] = (stacked[at] || 0) + 1;
      return { x: (at + 0.5) * step, y: stacked[at] * high, pr };
    });
    return {
      unit, size, step, dots, max: bars.length * step, rest: cut ? regular * step : null,
      bars: bars.map((y, i) => ({ x: (i + 0.5) * step, y })),
    };
  }

  // "3 earlier PRs: 2 to 3 hours"
  function barText(found, i) {
    const from = Number((i * found.step).toPrecision(6));
    const to = Number(((i + 1) * found.step).toPrecision(6));
    const range = from === found.rest ? `${from} ${found.unit} or longer` : `${from} to ${to} ${found.unit}`;
    return `${calc.several(found.bars[i].y, "earlier PR")}: ${range}`;
  }

  // The checks of a PR, the last to end first.
  function checks(pr) {
    return pr.jobs.map((job) => ({ ...job, end_s: job.start_s + job.wait_s + job.run_s }))
      .sort((a, b) => b.end_s - a.end_s);
  }

  // The workflows, the one with the longest run time of all PRs first. So each keeps its colour.
  function workflows(list) {
    const times = new Map();
    for (const job of list.flatMap((pr) => pr.jobs)) times.set(job.workflow, (times.get(job.workflow) || 0) + job.run_s);
    return [...times.keys()].sort((a, b) => times.get(b) - times.get(a));
  }

  // For each workflow a value of each PR, or null: the sum of its run times, or its longest wait.
  function byWorkflow(list, names, key) {
    return names.map((name, color) => ({
      name, color,
      values: list.map((pr) => {
        const times = pr.jobs.filter((job) => job.workflow === name).map((job) => job[key]);
        if (!times.length) return null;
        return key === "run_s" ? times.reduce((a, b) => a + b, 0) : Math.max(...times);
      }),
    })).filter((set) => set.values.some((value) => value !== null));
  }

  // The bars of the time line of a PR. The name of the workflow is enough if it has one job.
  function timeline(pr, names) {
    const list = checks(pr);
    const single = (job) => list.filter((other) => other.workflow === job.workflow).length === 1;
    const more = new Set(list.map((job) => job.workflow)).size > 1;
    return list.map((job) => ({
      label: more && single(job) ? job.workflow : job.job, title: `${job.workflow}: ${job.job}`,
      start_s: job.start_s, wait_s: job.wait_s, run_s: job.run_s, end_s: job.end_s,
      color: names.indexOf(job.workflow), state: job.conclusion + (job.copied ? ", from an earlier attempt. Its waiting time is not known" : ""),
    }));
  }

  function name(pr) {
    return `#${pr.pr} ${pr.title}`;
  }

  const prs = { read, compare, compareText, histogram, barText, checks, workflows, byWorkflow, timeline, name };
  if (typeof module === "object" && module.exports) module.exports = prs;
  else root.prs = prs;
})(globalThis);
