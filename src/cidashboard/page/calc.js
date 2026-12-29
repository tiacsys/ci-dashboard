// SPDX-FileCopyrightText: 2026 TiaC Systems
// SPDX-License-Identifier: Apache-2.0
// The calculations and texts of all views, from index.json. No DOM here, so node can test them.
"use strict";

(function (root) {
  const STATES = {
    "passed": { word: "Passed", symbol: "✓" },
    "failed": { word: "Failed", symbol: "✕" },
    "no-test-ran": { word: "No test ran", symbol: "∅" },
    "entry-does-not-fit": { word: "Setup does not fit", symbol: "?" },
    "no-report": { word: "No report", symbol: "–" },
    "running": { word: "Running", symbol: "…" },
    "missing": { word: "No night", symbol: "" },
    "quiet": { word: "No data", symbol: "" },
    "none": { word: "No data yet", symbol: "–" },
  };
  // What a passed test says, the deepest first.
  const DEPTHS = [["run", "ran"], ["build", "built"], ["configure", "only configured"]];
  const MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(" ");
  // The collector starts every three hours, and GitHub often starts it late.
  const OLD_AFTER_H = 24;

  // A text of the data, also if it is missing or not a text.
  function text(value) {
    return typeof value === "string" && value ? value : "unknown";
  }

  function state(name) {
    return Object.hasOwn(STATES, name) ? STATES[name] : { word: text(name), symbol: "?" };
  }

  // "2026-12-29" as "29 Dec".
  function day(date) {
    const found = /^(\d{4})-(\d{2})-(\d{2})/.exec(date || "");
    return found ? `${Number(found[3])} ${MONTHS[found[2] - 1]}` : "an unknown date";
  }

  function hours(from, now) {
    return (now - Date.parse(from)) / 3600000;
  }

  function age(from, now) {
    const h = hours(from, now);
    if (!Number.isFinite(h)) return "at an unknown time";
    if (h < 1) return "less than 1 hour ago";
    if (h < 48) return plural(Math.floor(h), "hour") + " ago";
    return plural(Math.floor(h / 24), "day") + " ago";
  }

  function plural(count, word) {
    return `${count} ${word}${count === 1 ? "" : "s"}`;
  }

  // Is the result of a project old? Then "passed" is not news.
  function freshness(project, now) {
    if (!project.collected) {
      return { old: true, text: "It is not known when data was last collected." };
    }
    const collected = `Data collected ${age(project.collected, now)}.`;
    if (!(hours(project.collected, now) < OLD_AFTER_H)) {
      return { old: true, text: `${collected} This is old: newer nights can be missing.` };
    }
    return { old: false, text: collected };
  }

  // The order of docs/states.md, the worst first.
  const SEVERITY = ["failed", "no-test-ran", "entry-does-not-fit", "no-report"];

  // A state that the page does not know is a problem: after the known ones, before "passed".
  function severity(name) {
    const found = SEVERITY.indexOf(name);
    if (found >= 0) return found;
    return !name || name === "passed" ? SEVERITY.length : SEVERITY.length - 0.5;
  }

  // The day of the newest night if a planned night after it is missing, else null.
  // Only what was missing before the day of the last collection counts. A night that
  // still runs does not end this.
  function stoppedSince(project) {
    if (project.event === "push" || !project.date) return null;
    const complete = (project.recent || []).filter((night) => night.state !== "running");
    const seen = [project.date, ...complete.map((night) => night.date)].sort().at(-1);
    const read = String(project.collected || "").slice(0, 10);
    return (project.missing_dates || []).some((date) => date > seen && date < read) ? seen : null;
  }

  function rank(project, now) {
    if (project.state !== "passed") return severity(project.state);
    if (stoppedSince(project)) return SEVERITY.length;
    const old = project.incomplete || freshness(project, now).old;
    return SEVERITY.length + (old ? 1 : 2);
  }

  // The worst state first, then by name.
  function order(projects, now) {
    return [...projects].sort(
      (a, b) => rank(a, now) - rank(b, now) || a.project.localeCompare(b.project),
    );
  }

  // A pass says how deep it went: "Passed" alone means that tests ran.
  function stateWord(project) {
    const counts = project.passed_by_depth || {};
    if (project.state === "passed" && !counts.run) {
      if (counts.build) return "Passed (only built)";
      if (counts.configure) return "Passed (only configured)";
    }
    return state(project.state || "none").word;
  }

  // "push" for a project without planned runs: there a night is a push to main.
  function unit(project) {
    return project.event === "push" ? "push" : "night";
  }

  function several(count, word) {
    return `${count} ${word}${count === 1 ? "" : word.endsWith("sh") ? "es" : "s"}`;
  }

  // One entry for each of the last 30 calendar days, the oldest first. A day with
  // some pushes has the worst state of them. The numbers are of the newest complete one.
  function days(project, generated) {
    const nights = project.recent || [];
    let end = String(generated).slice(0, 10);
    if (nights.length && nights[nights.length - 1].date > end) end = nights[nights.length - 1].date;
    const last = Date.parse(`${end}T00:00:00Z`);
    const empty = !nights.length && !(project.missing_dates || []).length;
    if (empty || !Number.isFinite(last)) return [];
    const missing = new Set(project.missing_dates || []);
    return Array.from({ length: 30 }, (_, i) => {
      const date = new Date(last - (29 - i) * 86400000).toISOString().slice(0, 10);
      const found = nights.filter((night) => night.date === date);
      const complete = found.filter((night) => night.state !== "running");
      const shown = complete.at(-1) || found.at(-1);
      if (!shown) {
        return { date, state: missing.has(date) ? "missing" : "quiet", count: 0, passed_by_depth: {} };
      }
      const worst = complete.map((night) => night.state).sort((a, b) => severity(a) - severity(b))[0];
      const state = worst || shown.state;
      return {
        ...shown, state, latest: shown.state, count: found.length,
        later: shown.state === "passed" && state !== "passed",
      };
    });
  }

  function dayText(project, box) {
    let word = state(box.state).word;
    if (box.state === "missing") word = `No ${unit(project)}`;
    if (box.state === "quiet") word = project.event === "push" ? "No push" : "No data";
    if (box.count > 1) {
      const all = several(box.count, unit(project));
      if (box.state === box.latest) word += `, the newest of ${all}`;
      else if (box.later) word += `, the worst of ${all}; a later ${unit(project)} passed`;
      else word += `, the worst of ${all}; the newest: ${state(box.latest).word.toLowerCase()}`;
    }
    return `${day(box.date)}: ${word}`;
  }

  // The numbers of the newest complete night, never as one sum. A number that fell
  // since the last good night says by how much.
  function passedParts(project) {
    const now = project.passed_by_depth || {};
    const good = project.last_good_passed_by_depth || {};
    return DEPTHS.filter(([depth]) => depth in now || depth in good).map(([depth, word]) => {
      const count = now[depth] || 0;
      const fewer = (good[depth] || 0) - count;
      const note = fewer > 0 ? ` (${fewer} fewer than on ${day(project.last_good_date)})` : "";
      return { text: `${count} ${word}${note}`, fewer: fewer > 0 };
    });
  }

  function problemText(project, job, problem) {
    let text = `${job}: ${state(problem.state).word.toLowerCase()}.`;
    if (problem.state === "failed" && problem.failed > 0) {
      text += ` ${several(problem.failed, "test")} failed.`;
    }
    if (problem.failed_step) {
      const stopped = problem.state === "no-test-ran" ? "stopped the job" : "failed";
      text += ` The step “${problem.failed_step}” ${stopped}.`;
    }
    if (problem.nights_in_state) {
      text += ` ${several(problem.nights_in_state, unit(project))}, since ${day(problem.since_date)}.`;
    }
    return text;
  }

  function problems(project) {
    return Object.entries(project.problems || {}).sort(
      ([a, x], [b, y]) => severity(x.state) - severity(y.state) || a.localeCompare(b),
    );
  }

  // The order of the kinds of changed tests, with their words.
  const KINDS = [["newly_failed", "newly failed"], ["missing", "missing"], ["new", "new"], ["repaired", "repaired"]];

  function changesTitle(project) {
    const { base } = project.changes;
    if (!base.good) return `Since the ${unit(project)} before, ${day(base.date)}`;
    const which = project.state === "passed" ? `good ${unit(project)} before` : `last good ${unit(project)}`;
    return `Since the ${which}, ${day(base.date)}`;
  }

  function testName(test) {
    const platform = test.platform ? ` (${test.platform})` : "";
    const last = test.last_date ? `, last on ${day(test.last_date)}` : "";
    return `${test.job}: ${test.name}${platform}${last}`;
  }

  function names(jobs) {
    return jobs.length < 2 ? jobs.join() : `${jobs.slice(0, -1).join(", ")} and ${jobs.at(-1)}`;
  }

  // One line for each kind of changed tests, and what projects.yaml no longer asks for.
  function testLines(project) {
    const { tests } = project.changes;
    const lines = KINDS.filter(([kind]) => tests[kind].count > 0).map(([kind, word]) => {
      const { count, list } = tests[kind];
      const more = count > list.length ? `, and ${count - list.length} more` : "";
      return `${several(count, "test")} ${word}: ${list.map(testName).join("; ")}${more}.`;
    });
    return [...lines, ...lostLines(project)];
  }

  const METRICS = {
    start_delay_s: "start delay", wait_s: "waiting time", ci_s: "CI time", build_s: "build time",
    run_s: "run time", flash_b: "flash", ram_b: "RAM",
  };

  function amount(metric, value) {
    if (metric.endsWith("_b")) return `${Math.round(value).toLocaleString("en-US")} bytes`;
    return value < 60 ? `${Math.round(value * 10) / 10} s` : duration(value);
  }

  // Times and sizes of the newest night that are outside the usual range.
  function markLines({ count, list }) {
    const lines = list.map((mark) => {
      const what = METRICS[mark.metric] || mark.metric;
      const where = mark.name ? `${testName(mark)}, ${what}` : mark.job ? `${mark.job}: ${what}` : what;
      const start = where[0].toUpperCase() === where[0] || mark.job ? where : where[0].toUpperCase() + where.slice(1);
      return `${start} ${amount(mark.metric, mark.value)}, usually about ${amount(mark.metric, mark.median)}.`;
    });
    if (count > list.length) lines.push(`${several(count - list.length, "more unusual value")}.`);
    return lines;
  }

  // As long as nothing can be judged, "no mark" says nothing: say so.
  function judgedText(project, all) {
    const { judged: values, not_judged: not } = project.changes;
    if (!not) return null;
    if (!values) return "Unusual times and sizes cannot be marked yet: that needs 10 earlier nights.";
    if (!all) return null;
    return `${not} of ${values + not} times and sizes are not judged: fewer than 10 earlier nights have them, `
      + "or fewer tests ran than usual.";
  }

  // What could not be compared, and that the rest has no change. Say first what was
  // not compared: "no test is missing" holds only for the rest.
  function comparedLines(project) {
    const { base, jobs, tests } = project.changes;
    const all = Object.keys(jobs).sort();
    const not = all.filter((name) => !jobs[name].compared);
    const unknown = all.filter((name) => jobs[name].missing_unknown);
    const lines = [];
    if (not.length) lines.push(`Tests not compared, a report is missing or not complete: ${not.join(", ")}.`);
    if (unknown.length) {
      lines.push(`Missing tests not compared, the job may have stopped early: ${unknown.join(", ")}.`);
    }
    if (!testLines(project).length && not.length < all.length) {
      // A good night has no failed test, so nothing can be repaired since then.
      const kinds = base.good ? "new, missing or newly failed" : "new, missing, newly failed or repaired";
      lines.push(`${lines.length ? "In the other jobs, no" : "No"} test is ${kinds}.`);
    }
    return lines;
  }

  // What projects.yaml no longer asks for.
  function lostLines(project) {
    const { removed_jobs: removed, jobs } = project.changes;
    const lines = removed.length ? [`No longer in projects.yaml: ${removed.join(", ")}.`] : [];
    for (const name of Object.keys(jobs).sort()) {
      const { was_depth: was, depth: now } = jobs[name];
      if (was) lines.push(`${name}: the depth in projects.yaml went from ${was} to ${now}.`);
    }
    return lines;
  }

  // The sentence about the commit, or null. A new commit can also be the cause.
  function causeText(project) {
    const { same_commit: all, same_commit_jobs: jobs } = project.changes;
    if (!jobs.length) return null;
    const start = all ? "The" : `In ${names(jobs)}, the`;
    return `${start} problem started without a new commit in this repo. The cause is probably `
      + "outside, for example a runner, a server, or a dependency that follows a branch.";
  }

  // 10983 seconds as "3 h 3 min".
  function duration(seconds) {
    if (!Number.isFinite(seconds)) return "–";
    if (seconds < 60) return `${Math.round(seconds)} s`;
    const minutes = Math.round(seconds / 60);
    if (minutes < 60) return `${minutes} min`;
    return `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
  }

  function logsText(until, now) {
    const end = Date.parse(`${until}T23:59:59Z`);
    if (!Number.isFinite(end)) return "";
    return end < now ? `The logs expired after ${day(until)}.` : `GitHub keeps the logs until ${day(until)}.`;
  }

  // A link to GitHub from the data, or null.
  function githubUrl(repo, url) {
    const found = /^https:\/\/github\.com\/([^/]+\/[^/]+)\/(actions\/runs\/\d+|compare\/[0-9a-f]+\.\.\.[0-9a-f]+)$/.exec(url || "");
    return found && found[1] === repo && !String(repo).includes("..") ? url : null;
  }

  // An address on GitHub, or null if the values are not as expected.
  function onGithub(repo, part, number) {
    if (!/^[A-Za-z0-9_-][A-Za-z0-9_.-]*\/[A-Za-z0-9_-][A-Za-z0-9_.-]*$/.test(String(repo))) return null;
    return Number.isSafeInteger(number) ? `https://github.com/${repo}/${part}/${number}` : null;
  }

  const runUrl = (project) => onGithub(project.repo, "actions/runs", project.night);
  const pullUrl = (repo, number) => onGithub(repo, "pull", number);

  // "samples: no test ran, stopped in “Fetch” · 2 tests missing": why to look at the details.
  function problemLine(project) {
    const parts = problems(project).map(([job, problem]) => {
      let text = `${job}: ${state(problem.state).word.toLowerCase()}`;
      if (problem.failed > 0) text += `, ${several(problem.failed, "test")}`;
      if (problem.failed_step) {
        text += `, ${problem.state === "no-test-ran" ? "stopped" : "failed"} in “${problem.failed_step}”`;
      }
      return text;
    });
    const tests = project.changes?.tests || {};
    for (const [kind, word] of KINDS.slice(0, 2)) {
      if (tests[kind]?.count > 0) parts.push(`${several(tests[kind].count, "test")} ${word}`);
    }
    return parts.join(" · ");
  }

  // What to know about the data of a project, for each view.
  function notes(project, now) {
    const list = [];
    const since = stoppedSince(project);
    if (since) list.push(`No night since ${day(since)}.`);
    if (freshness(project, now).old) list.push(freshness(project, now).text);
    if (project.incomplete) list.push("The newest runs are left out, because they could not be processed.");
    return list;
  }

  // Under the state on the overview: the last good night.
  function goodText(project) {
    if (!project.state || project.state === "passed") return "";
    const good = project.last_good_date;
    return good ? `last good: ${day(good)}` : `no good ${unit(project)} yet`;
  }

  // A time with its usual value, or null: a number without data is not there.
  function compared(part) {
    if (!part || !Number.isFinite(part.now_s)) return null;
    const early = Array.isArray(part.stopped_early) ? part.stopped_early : [];
    return {
      text: duration(part.now_s),
      worse: part.longer === true,
      usual: Number.isFinite(part.usual_s) ? `usually ${duration(part.usual_s)}` : "no usual value yet",
      // Such a night is shorter: it must not look fast.
      early: early.length ? `shorter: ${names(early)} stopped early` : null,
    };
  }

  // "33 ran, 11 built". "Only configured" stands there only if it is all there is.
  function depthText(counts) {
    const found = DEPTHS.filter(([depth]) => Number.isFinite((counts || {})[depth]));
    const deep = found.filter(([depth]) => depth !== "configure");
    return (deep.length ? deep : found).map(([depth, word]) => `${counts[depth]} ${word}`).join(", ");
  }

  // The key numbers of a project, at most four.
  function tiles(project) {
    const times = project.times || {};
    const push = project.event === "push";
    const list = [
      ["pr_total", `Time per PR, last ${times.pr_total?.count || 10}`],
      ["pr_wait", "of that, waiting for a runner"],
      ["night", push ? "Duration of the last push" : "Duration of the last night, from the planned start"],
    ].flatMap(([key, label]) => {
      const part = compared(times[key]);
      return part ? [{ label, text: part.text, sign: part.worse ? "▲" : "", worse: part.worse,
        meaning: "longer than usual", notes: [part.usual, part.early].filter(Boolean) }] : [];
    });
    const text = depthText(project.passed_by_depth);
    if (text) {
      const good = depthText(project.last_good_passed_by_depth);
      const fewer = passedParts(project).some((part) => part.fewer);
      list.push({ label: "Tests that passed", text, sign: fewer ? "▼" : "", worse: fewer,
        meaning: `fewer than in the last good ${unit(project)}`,
        notes: good && project.last_good_date ? [`last good ${unit(project)}, ${day(project.last_good_date)}: ${good}`] : [] });
    }
    return list;
  }

  // The address of a view. It can be shared: everybody sees the same. What it asks for
  // stays as it is: the view says if it does not exist. `at` is the part to scroll to.
  const VIEWS = ["summary", "details"];

  function route(query, hash) {
    const params = new URLSearchParams(query);
    const view = params.get("view");
    return {
      project: params.get("project"), view: VIEWS.includes(view) ? view : params.has("pr") || params.has("night") ? "details" : "summary",
      unknown: VIEWS.includes(view) ? null : view, // a view that does not exist
      pr: params.get("pr"), night: params.get("night"), range: params.get("range"), at: String(hash || "").slice(1),
    };
  }

  function address(to) {
    const params = new URLSearchParams();
    if (to.project) params.set("project", to.project);
    if (to.project && to.view === "details") {
      params.set("view", "details");
      if (to.pr != null) params.set("pr", to.pr);
      if (to.night != null) params.set("night", to.night);
    }
    if (to.project && to.range != null && to.range !== "30") params.set("range", to.range);
    const text = params.toString();
    return (text ? `./?${text}` : "./") + (to.at ? `#${to.at}` : "");
  }

  // The address of a data file of a project, or null if the name is not as expected.
  function file(project, name) {
    const found = /^(?:(runs|tests)\/)?([^/\\]+\.json)$/.exec(typeof name === "string" ? name : "");
    if (!found || found[2].startsWith(".")) return null;
    const folder = found[1] ? `${found[1]}/` : "";
    return `api/v1/${encodeURIComponent(project)}/${folder}${encodeURIComponent(found[2])}`;
  }

  // The first round step (1, 2 or 5 and zeros) from `wanted` on.
  function roundStep(wanted) {
    const ten = 10 ** Math.floor(Math.log10(wanted));
    // The small part is for the last digit of 0.1 + 0.2.
    return ten * [1, 2, 5, 10].find((size) => size * ten >= wanted * (1 - 1e-9));
  }

  // The unit that fits to a time, with its seconds.
  function timeUnit(seconds, hoursFrom = 7200) {
    return seconds > hoursFrom ? ["hours", 3600] : seconds > 180 ? ["minutes", 60] : ["seconds", 1];
  }

  // Without "...": a call cannot have the values of many years.
  function largest(values) {
    return values.reduce((most, value) => (Number.isFinite(value) && value > most ? value : most), 0);
  }

  // An axis that starts near the lowest value, or null if the values fill one from 0 on.
  // Then a small change is visible. `whole`: only whole steps.
  function nearAxis(values, size, whole) {
    const known = values.filter(Number.isFinite).map((value) => value / size);
    if (!known.length) return null;
    const [low, high] = known.reduce(([a, b], value) => [Math.min(a, value), Math.max(b, value)], [known[0], known[0]]);
    if (low < high / 2) return null;
    const step = roundStep(Math.max(high - low, high * 0.02, whole ? 4 : 0.001) / 4);
    const round = (count) => Number((count * step).toPrecision(12));
    const min = round(Math.ceil(low / step - 1e-9) - 1);
    return min > 0 ? { step, min, max: round(Math.floor(high / step + 1e-9) + 1) } : null;
  }

  // The axis of a chart of numbers: from 0 on, in whole round steps.
  function countAxis(values, parts = 6) {
    const most = largest(values);
    const step = Math.max(1, roundStep(Math.max(most, 1) / parts));
    return { step, max: Math.max(Math.ceil(most / step), 1) * step };
  }

  // The axis of sizes. It does not start at 0, so that a small rise is visible.
  function sizeAxis(values) {
    const known = values.filter(Number.isFinite);
    const [low, high] = [Math.min(...known), Math.max(...known)];
    const step = Math.max(1, roundStep(Math.max(high - low, 1) / 4));
    const min = Math.floor(low / step) * step;
    return { step, min, max: Math.max(Math.ceil(high / step) * step, min + step) };
  }

  function search(tests, text) {
    const wanted = text.trim().toLowerCase();
    return (Array.isArray(tests) ? tests : []).filter((test) => (
      test && typeof test.name === "string" && `${test.name} ${test.platform || ""}`.toLowerCase().includes(wanted)
    ));
  }

  // The axis of a chart of times: a unit that fits, from 0 on, with at most `parts` round steps.
  function timeAxis(values, parts = 8) {
    const most = largest(values);
    const [unit, size] = timeUnit(most);
    const step = roundStep(Math.max(most / size, 1) / parts);
    return { unit, size, step, max: Math.max(Math.ceil(most / size / step - 1e-9), 1) * step };
  }

  const calc = {
    text, state, stateWord, stoppedSince, day, age, freshness, rank, order, unit, several,
    days, dayText, passedParts, problemLine, notes, goodText, compared, tiles, route, address, file, roundStep, timeUnit, timeAxis, countAxis, nearAxis, sizeAxis, search, problemText, changesTitle, testLines, comparedLines, causeText, markLines, judgedText,
    duration, logsText, githubUrl, problems, runUrl, pullUrl, OLD_AFTER_H, hours,
  };
  if (typeof module === "object" && module.exports) module.exports = calc;
  else root.calc = calc;
})(globalThis);
