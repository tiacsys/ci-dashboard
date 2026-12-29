// SPDX-FileCopyrightText: 2026 TiaC Systems
// SPDX-License-Identifier: Apache-2.0
// The start page. All texts from the data become text nodes: never HTML, never a template.
"use strict";

(function () {
  const { h, createApp, ref, onMounted, onBeforeUnmount } = Vue;
  const AXIS = 44; // pixels, as the margin of .strip
  const DASHES = { run: [], build: [6, 3], configure: [2, 3] };

  function badge(name, extra, text) {
    const { word, symbol } = calc.state(name);
    return h("span", { class: ["badge", `s-${name}`, extra] }, [
      h("span", { "aria-hidden": "true" }, symbol ? `${symbol} ` : ""),
      text || word,
    ]);
  }

  const Curve = {
    props: ["boxes", "curves", "label"],
    setup(props) {
      const canvas = ref(null);
      const scheme = matchMedia("(prefers-color-scheme: dark)");
      let chart = null;
      function draw() {
        if (chart) chart.destroy();
        const colors = getComputedStyle(document.documentElement);
        const color = (name) => colors.getPropertyValue(name).trim();
        chart = new Chart(canvas.value, {
          type: "line",
          data: {
            labels: props.boxes.map((box) => calc.day(box.date)),
            datasets: props.curves.map((curve) => ({
              label: curve.word,
              data: curve.values,
              borderColor: color(`--${curve.depth}`),
              backgroundColor: color(`--${curve.depth}`),
              borderDash: DASHES[curve.depth],
              borderWidth: 2,
              // A night between two gaps would be invisible without a point.
              pointRadius: curve.values.map((value, i) =>
                value !== null && curve.values[i - 1] == null && curve.values[i + 1] == null ? 2 : 0),
              spanGaps: false,
            })),
          },
          options: {
            animation: false,
            maintainAspectRatio: false,
            layout: { padding: 0, autoPadding: false },
            interaction: { mode: "index", intersect: false },
            plugins: { legend: { display: false } },
            scales: {
              x: { offset: true, grid: { display: false }, ticks: { color: color("--muted"), maxTicksLimit: 4, maxRotation: 0 } },
              y: {
                afterFit: (axis) => { axis.width = AXIS; },
                beginAtZero: true,
                grid: { color: color("--line") },
                ticks: { color: color("--muted"), maxTicksLimit: 3, precision: 0 },
              },
            },
          },
        });
      }
      onMounted(() => {
        draw();
        scheme.addEventListener("change", draw);
      });
      onBeforeUnmount(() => {
        scheme.removeEventListener("change", draw);
        if (chart) chart.destroy();
      });
      return () => h("div", { class: "curve" }, [h("canvas", { ref: canvas, role: "img", "aria-label": props.label })]);
    },
  };

  function strip(project, list) {
    return h(
      "ol",
      { class: "strip", "aria-label": "The last 30 days, the oldest first" },
      list.map((box) => {
        const { symbol } = calc.state(box.state);
        const text = calc.dayText(project, box);
        return h("li", { class: ["box", `s-${box.state}`, box.later ? "later" : null], title: text }, [
          h("span", { "aria-hidden": "true" }, symbol),
          h("span", { class: "hidden" }, text),
        ]);
      }),
    );
  }

  // Links with the same text need the name of the project for a screen reader.
  function of(name) {
    return h("span", { class: "hidden" }, ` of ${name}`);
  }

  function table(project, list) {
    const depths = calc.curves(list);
    const rows = calc.rows(project, list);
    return h("details", {}, [
      h("summary", {}, [project.event === "push" ? "Pushes as a table" : "Nights as a table", of(project.project)]),
      h("div", { class: "scroll", tabindex: "0", role: "region", "aria-label": `Table of the days of ${project.project}` }, [
        h("table", {}, [
          h("thead", {}, h("tr", {}, [
            h("th", { scope: "col" }, "Date"),
            h("th", { scope: "col" }, "State"),
            ...depths.map((curve) => h("th", { scope: "col" }, `Passed, ${curve.word}`)),
          ])),
          h("tbody", {}, rows.map((row) => h("tr", {}, [
            h("th", { scope: "row" }, calc.day(row.date)),
            h("td", {}, row.state === "missing" ? `No ${calc.unit(project)}` : calc.state(row.state).word),
            ...depths.map((curve) => h("td", {}, (row.passed_by_depth || {})[curve.depth] ?? "–")),
          ]))),
        ]),
      ]),
    ]);
  }

  function commitLines(project) {
    const changes = project.changes;
    const unit = calc.unit(project);
    const lines = [];
    const url = calc.githubUrl(project.repo, changes.compare_url);
    if (changes.night_commits.length > 1) {
      const list = changes.night_commits.map((commit) => `${commit.commit} (${calc.day(commit.date)})`).join(", ");
      lines.push(h("li", {}, [
        `Commits of the ${unit === "push" ? "pushes" : "nights"}: ${list}. `,
        url ? h("a", { href: url, rel: "noreferrer" }, ["All commits between them on GitHub", of(project.project)]) : null,
      ]));
    } else {
      lines.push(h("li", {}, `No new commit: ${changes.night_commits[0].commit}.`));
    }
    return lines;
  }

  function times(project) {
    const { base, jobs } = project.changes;
    const then = calc.day(base.date);
    const heads = [`CI time, ${then}`, "CI time now", `Build and run time, ${then}`, "Build and run time now"];
    return h("div", { class: "scroll", tabindex: "0", role: "region", "aria-label": `Times of the jobs of ${project.project}` }, [
      h("table", { class: "times" }, [
        h("caption", {}, "Times of the jobs"),
        h("thead", {}, h("tr", {}, ["Job", ...heads].map((head) => h("th", { scope: "col" }, head)))),
        h("tbody", {}, Object.keys(jobs).sort().map((name) => h("tr", {}, [
          h("th", { scope: "row" }, name),
          ...["was_ci_s", "ci_s", "was_build_run_s", "build_run_s"].map((key) => h("td", {}, calc.duration(jobs[name][key]))),
        ]))),
      ]),
    ]);
  }

  // A link to the run of the night that is compared with, or of the first bad one.
  function runLine(project, mark, what, now) {
    const url = mark && calc.githubUrl(project.repo, mark.run_url);
    if (!url) return null;
    const logs = calc.logsText(mark.logs_until, now);
    return h("li", {}, [
      h("a", { href: url, rel: "noreferrer" }, [`Run of the ${what}, ${calc.day(mark.date)}`, of(project.project)]),
      h("span", { class: "muted" }, ` ${logs}`),
    ]);
  }

  // Only what is not empty is always there. The rest opens on request.
  function changesPart(project, now) {
    const changed = calc.testLines(project);
    const marks = calc.markLines(project);
    const judged = calc.judgedText(project, true);
    const cause = calc.causeText(project);
    const { base, first_bad: bad } = project.changes;
    const unit = calc.unit(project);
    return h("section", { class: "changes" }, [
      changed.length ? h("ul", {}, changed.map((line) => h("li", {}, line))) : null,
      cause ? h("p", {}, h("strong", {}, cause)) : null,
      marks.length ? h("p", {}, `Unusual in this ${unit}:`) : null,
      marks.length ? h("ul", {}, marks.map((line) => h("li", {}, line))) : null,
      h("details", {}, [
        h("summary", {}, [calc.changesTitle(project), of(project.project)]),
        base.good
          ? null
          : h("p", { class: "muted" }, `There is no good ${unit} in the data, so this compares with the one before.`),
        h("ul", {}, [
          ...calc.comparedLines(project).map((line) => h("li", {}, line)),
          ...commitLines(project),
          runLine(project, base, base.good ? `last good ${unit}` : `${unit} before`, now),
          runLine(project, bad, `first ${unit} that was not good`, now),
          judged ? h("li", {}, judged) : null,
        ]),
        times(project),
      ]),
    ]);
  }

  function problemItem(project, job, problem, now) {
    const url = calc.githubUrl(project.repo, problem.run_url);
    const logs = calc.logsText(problem.logs_until, now);
    return h("li", {}, [
      calc.problemText(project, job, problem),
      url ? " " : null,
      url ? h("a", { href: url, rel: "noreferrer" }, [`Run of ${job}`, of(project.project)]) : null,
      url && logs ? h("span", { class: "muted" }, ` ${logs}`) : null,
    ]);
  }

  function card(project, generated, now) {
    const fresh = calc.freshness(project, now);
    const list = calc.days(project, generated);
    const curves = calc.curves(list);
    const url = calc.runUrl(project);
    const name = String(project.project);
    const push = project.event === "push";
    const unit = calc.unit(project);
    const problems = calc.problems(project);
    const parts = calc.passedParts(project);
    const notes = [];
    if (project.incomplete) {
      notes.push("The newest runs are left out, because they could not be processed.");
    }
    if (project.running) notes.push(`A newer ${unit} is still running.`);
    const since = calc.stoppedSince(project);
    const stopped = since ? `No night since ${calc.day(since)}` : null;
    // A pass is no news if the nights stopped after it.
    const passedThenStopped = stopped && project.state === "passed";
    const old = fresh.old ? "old" : null;
    const newest = push ? "Newest push to main" : "Newest night";

    return h("article", { class: ["card", calc.hasProblem(project, now) ? "problem" : "fine"], "data-project": name }, [
      h("div", { class: "head" }, [
        h("h2", {}, name),
        // An old result must not look like a new one.
        passedThenStopped
          ? badge("missing", old, stopped)
          : badge(project.state || "none", old, calc.stateWord(project)),
        stopped && !passedThenStopped ? badge("missing", old, stopped) : null,
        fresh.old && project.state ? h("strong", { class: "oldmark" }, "old result") : null,
      ]),
      h("p", { class: "when" }, [
        project.date ? `${newest}: ${calc.day(project.date)}. ` : `There is no complete ${unit} yet. `,
        fresh.text,
      ]),
      ...notes.map((note) => h("p", { class: "note" }, note)),
      problems.length
        ? h("ul", { class: "problems" }, problems.map(([job, problem]) => problemItem(project, job, problem, now)))
        : null,
      project.state
        ? h("p", { class: "passed" }, parts.length
          ? ["Tests that passed: ", ...parts.flatMap((part, i) => [
            i ? " · " : "",
            h(part.fewer ? "strong" : "span", {}, part.text),
          ])]
          : `No test results in this ${unit}.`)
        : null,
      calc.showChanges(project) ? changesPart(project, now) : null,
      project.changes && !calc.showChanges(project) && calc.judgedText(project)
        ? h("p", { class: "muted" }, calc.judgedText(project))
        : null,
      // The changes say it themselves.
      // With a good night, the title of the changes names it.
      project.state && project.state !== "passed" && !(calc.showChanges(project) && project.changes.base.good)
        ? h("p", { class: "muted" }, project.last_good_date
          ? `Last ${unit} in which all jobs passed: ${calc.day(project.last_good_date)}.`
          : `There is no ${unit} yet in which all jobs passed.`)
        : null,
      list.length
        ? h("p", { class: "muted" }, `${push ? "Pushes to main" : "Nights"}, ${calc.day(list[0].date)} to ${calc.day(list[list.length - 1].date)}:`)
        : null,
      list.length ? strip(project, list) : null,
      curves.length
        ? h("figure", {}, [
          h(Curve, {
            boxes: list,
            curves,
            label: `Curve of the number of passed tests of ${name}. The numbers are in the table below.`,
          }),
          h("figcaption", {}, [
            "Tests that passed ",
            ...curves.map((curve) => h("span", { class: "key" }, [
              h("span", { class: `swatch ${curve.depth}`, "aria-hidden": "true" }),
              curve.word,
            ])),
          ]),
        ])
        : null,
      list.length ? table(project, list) : null,
      h("p", { class: "links" }, [
        url ? h("a", { href: url, rel: "noreferrer" }, [`Newest ${unit} on GitHub`, of(name)]) : null,
        h("a", { href: `api/v1/${encodeURIComponent(name)}/latest.json` }, [`Data of this ${unit} (JSON)`, of(name)]),
      ]),
    ]);
  }

  // The cards in order. An entry that is broken must not take the others with it.
  function cards(entries, generated, now) {
    const made = new Map();
    let broken = 0;
    for (const project of entries) {
      try {
        if (typeof project.project !== "string" || !project.project) throw new Error("no name");
        calc.rank(project, now);
        made.set(project, card(project, generated, now));
      } catch {
        broken += 1;
      }
    }
    const shown = calc.order([...made.keys()], now).map((project) => made.get(project));
    if (!broken) return shown;
    const text = `${calc.several(broken, "project")} cannot be shown: the data is broken.`;
    return [h("p", { class: "note", role: "alert" }, text), ...shown];
  }

  const App = {
    setup() {
      const index = ref(null);
      const error = ref("");
      const now = ref(Date.now());
      async function load() {
        try {
          const answer = await fetch("api/v1/index.json", { cache: "no-cache" });
          if (!answer.ok) throw new Error(`HTTP ${answer.status}`);
          const data = await answer.json();
          if (data.format !== 1 || !Array.isArray(data.projects)) throw new Error("unknown format");
          index.value = data;
        } catch (fault) {
          error.value = `The data does not load. Try again later. (${fault.message})`;
        }
      }
      onMounted(() => {
        load();
        setInterval(() => { now.value = Date.now(); }, 600000);
      });
      return () => {
        const data = index.value;
        const head = [h("h1", {}, "CI results of the projects")];
        if (error.value) return [...head, h("p", { class: "note", role: "alert" }, error.value)];
        if (!data) return [...head, h("p", {}, "Loading the results…")];
        return [
          ...head,
          // Each project says how old its data is. The page says it only if it is old itself.
          calc.hours(data.generated, now.value) < calc.OLD_AFTER_H
            ? null
            : h("p", { class: "note" }, `This page was made ${calc.age(data.generated, now.value)}. It is old.`),
          data.projects.length ? null : h("p", { class: "note" }, "The data has no project yet."),
          ...cards(data.projects, data.generated, now.value),
          h("footer", { class: "muted" }, [
            h("ul", { class: "legend", "aria-label": "The boxes of the nights" },
              ["passed", "failed", "no-test-ran", "entry-does-not-fit", "no-report", "running", "missing", "quiet"].map(
                (name) => h("li", {}, [
                  h("span", { class: `box s-${name}`, "aria-hidden": "true" }, calc.state(name).symbol),
                  name === "quiet" ? "No push, or nothing yet" : calc.state(name).word,
                ]),
              ).concat(data.projects.some((p) => p && p.event === "push") ? [h("li", {}, [
                h("span", { class: "box s-failed later", "aria-hidden": "true" }, calc.state("failed").symbol),
                "A later push of the day passed",
              ])] : [])),
            h("p", {}, "A time or size is unusual if it is outside the usual range of the 30 nights before, and differs from "
              + "their middle value by at least 10 % (times) or 1 % (flash, RAM). A time must also differ by 1 minute (waiting), 3 minutes (CI), 5 seconds (a test) or 30 minutes (start). With fewer than 10 nights, nothing is marked. A slow change over many nights is not marked. Look at the curve."),
            h("p", {}, "“Ran”: the test ran. “Built”: it was built, maybe not run. “Only configured”: it was not built."),
            h("p", {}, h("a", { href: "api/v1/index.json" }, "All data as JSON")),
          ]),
        ];
      };
    },
  };

  createApp(App).mount("#app");
})();
