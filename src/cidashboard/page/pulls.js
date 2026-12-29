// SPDX-FileCopyrightText: 2026 TiaC Systems
// SPDX-License-Identifier: Apache-2.0
// The pull requests: two charts on the summary, and one pull request on the details.
"use strict";

(function (root) {
  const { h, computed } = Vue;
  const { alert, external, go, link, part, table } = ui;
  const { Plot, axis, drawTimeline, drawSums, keys } = plot;
  const { duration } = calc;

  const address = (project) => calc.file(project.project, "prs.json");
  const load = (project) => (project.prs ? ui.file(address(project), "prs") : {});
  const to = (project, pr, at = "pr") => ({ ...ui.route.value, project: project.project, view: "details", pr: pr.pr, at });

  // Is the data there, or is it clear that it does not come?
  function ready(project) {
    const { data, error } = load(project);
    return Boolean(!project.prs || data || error);
  }

  // The pull requests of a project, once for each file.
  function list(props) {
    return computed(() => {
      const { data } = load(props.project);
      return data ? prs.read(data) : null;
    });
  }

  function messages(project, found) {
    const { error } = load(project);
    return [
      error ? alert(`The pull requests do not load. ${error}`, { role: "alert" }) : null,
      found?.broken ? alert(`${calc.several(found.broken, "pull request")} cannot be shown: the data is broken.`, { role: "alert" }) : null,
    ];
  }

  function drawHistogram({ found, project, longer }, color) {
    return {
      data: { datasets: [
        { type: "scatter", label: "last", data: found.dots, backgroundColor: color(longer ? "series-1" : "series-0"), borderColor: color("card"), borderWidth: 1.5, radius: 5, hoverRadius: 7 },
        { type: "bar", label: "before", data: found.bars, backgroundColor: color("wait"), barPercentage: 1, categoryPercentage: 0.96 },
      ] },
      options: {
        interaction: { mode: "nearest", intersect: true },
        onClick: (event, items) => {
          const pr = items[0] && !items[0].datasetIndex && found.dots[items[0].index].pr;
          if (pr) go(to(project, pr));
        },
        plugins: { tooltip: { displayColors: false, callbacks: {
          title: () => "",
          label: ({ datasetIndex, dataIndex }) => {
            if (datasetIndex) return prs.barText(found, dataIndex);
            const { pr } = found.dots[dataIndex];
            return [prs.name(pr), duration(pr.total_s)];
          },
        } } },
        scales: {
          x: { type: "linear", min: 0, max: found.max, offset: false, grid: { display: false },
            title: { display: true, text: found.unit }, ticks: { maxRotation: 0 } },
          y: { beginAtZero: true, title: { display: true, text: "number of PRs" }, ticks: { precision: 0, maxTicksLimit: 6 } },
        },
      },
    };
  }

  const PARTS = [{ name: "waiting", key: "wait_s", color: "wait" }, { name: "running", key: "run_s", color: "series-0" }];

  function drawParts({ last, project }, color, visible) {
    const shown = PARTS.filter(({ name }) => visible(name));
    const scale = calc.timeAxis(last.map((pr) => shown.reduce((sum, { key }) => sum + pr[key], 0)));
    return {
      type: "bar",
      data: {
        labels: last.map((pr) => `#${pr.pr}`),
        datasets: PARTS.map(({ name, key, color: own }) => (
          { label: name, data: last.map((pr) => pr[key] / scale.size), backgroundColor: color(own) })),
      },
      options: {
        indexAxis: "y",
        interaction: { axis: "y" },
        onClick: (event, items) => { if (items[0]) go(to(project, last[items[0].index])); },
        plugins: { tooltip: { callbacks: {
          title: ([item]) => item && prs.name(last[item.dataIndex]),
          label: (item) => ` ${item.dataset.label}: ${duration(last[item.dataIndex][PARTS[item.datasetIndex].key])}`,
          footer: ([item]) => {
            const pr = item && last[item.dataIndex];
            return pr && `Total: ${duration(pr.total_s)}. Last: ${pr.last?.workflow ?? "not known"}`;
          },
        } } },
        scales: { x: { stacked: true, ...axis(scale) }, y: { stacked: true, grid: { display: false }, ticks: { autoSkip: false } } },
      },
    };
  }

  // Without a pull request to show: say why. A project without this file has no such part.
  function empty(notes, found) {
    if (!found && !notes.some(Boolean)) return h("div");
    return h("section", {}, [
      h("h2", {}, "Pull requests"), ...notes,
      found && !found.broken ? h("p", { role: "status" }, "There is no pull request in the data yet.") : null,
    ]);
  }

  const Summary = {
    props: ["project"],
    setup(props) {
      const found = list(props);
      const compared = computed(() => prs.compare(found.value));
      const bins = computed(() => (
        { found: prs.histogram(found.value), project: props.project, longer: compared.value.result === "longer" }));
      const parts = computed(() => ({ last: found.value.last, project: props.project }));
      return () => part(() => {
        const { project } = props;
        const { last, before } = found.value || { last: [] };
        const notes = messages(project, found.value);
        if (!last.length) return empty(notes, found.value);
        const { rest, unit } = bins.value.found;
        return h("section", {}, [
          h("h2", {}, "Pull requests"),
          ...notes,
          h("div", { class: "grid" }, [
            h(Plot, {
              title: "Time until all checks are done",
              note: prs.compareText(found.value, compared.value) + (rest === null ? "" : `. The last bar: ${rest} ${unit} or longer`),
              data: bins.value, draw: drawHistogram, clickable: true,
            }),
            h(Plot, {
              title: `Where the time went, last ${last.length} PRs`,
              note: "The job that ended last: waiting for a runner, then running",
              data: parts.value, draw: drawParts, series: PARTS, clickable: true,
            }),
          ]),
          h("details", { class: "numbers" }, [
            h("summary", {}, "The pull requests as a table"),
            table("Pull requests", ["Pull request", "Date", "Total", "Waiting", "Running", "Last to end"], [...last, ...before].map((pr) => [
              link(to(project, pr), {}, prs.name(pr)), calc.day(pr.date), duration(pr.total_s), duration(pr.wait_s), duration(pr.run_s),
              pr.last ? `${pr.last.workflow}: ${pr.last.job}` : "–",
            ])),
          ]),
        ]);
      });
    },
  };

  function checksTable(project, pr) {
    return table(`Checks of #${pr.pr}`, ["Check", "Workflow", "Start", "Waiting", "Running", "End", "Result", "Run"], prs.checks(pr).map((job) => {
      const url = calc.runUrl({ repo: project.repo, night: job.run });
      return [
        job.job, job.workflow, duration(job.start_s), job.copied ? "–" : duration(job.wait_s), duration(job.run_s), duration(job.end_s),
        job.conclusion + (job.copied ? ", from an earlier attempt" : job.attempt > 1 ? `, attempt ${job.attempt}` : ""),
        url ? external(url, ["Run", ui.of(job.job)]) : "–",
      ];
    }), "Times since the first check started");
  }

  function onePart(project, pr, line) {
    const last = prs.checks(pr)[0];
    const title = `${duration(pr.total_s)} until all checks were done`;
    if (!last) return h("section", { class: "panel" }, [h("h3", {}, title), h("p", {}, "There is no data of its checks.")]);
    return h("div", {}, [
      h(Plot, {
        title, data: line, draw: drawTimeline, height: 70 + 26 * line.bars.length,
        note: `The last to end: ${last.workflow}. It waited ${duration(pr.wait_s)} for a runner and ran `
          + `${duration(pr.run_s)}. Grey: waiting. Colour: running`,
      }),
      h("details", { class: "numbers" }, [h("summary", {}, "The checks as a table"), checksTable(project, pr)]),
    ]);
  }

  const SUMS = [
    ["run_s", "Run time, by workflow", "The sum of all jobs. They run side by side, so this is more than the time per PR"],
    ["wait_s", "Waiting time, by workflow", "The job of a workflow that waited longest. The waits overlap, so their sum is more than the real wait"],
  ];

  function lastOnes(project, last, sums) {
    return h("section", {}, [
      h("h2", {}, `The last ${last.length} pull requests`),
      h("div", { class: "grid" }, SUMS.map(([key, title, note]) => h(Plot, {
        key, title, note, data: sums[key], draw: drawSums, series: keys(sums[key].sets), height: 300, clickable: true,
      }))),
      h("details", { class: "numbers" }, [
        h("summary", {}, "The workflows as a table"),
        table("Times of the workflows", ["Pull request", ...sums.names.flatMap((name) => [`${name}: running`, `${name}: waiting`])],
          last.map((pr, i) => [link(to(project, pr), {}, prs.name(pr)), ...sums.names.flatMap((name) => (
            SUMS.map(([key]) => duration(sums[key].sets.find((set) => set.name === name)?.values[i] ?? NaN))))])),
      ]),
    ]);
  }

  // One pull request: the one of the address, or the newest.
  const Details = {
    props: ["project"],
    setup(props) {
      const found = list(props);
      const workflows = computed(() => prs.workflows(found.value.list));
      const chosenOne = computed(() => {
        const { pr: wanted } = ui.route.value;
        const all = found.value?.list || [];
        return (wanted === null ? all[0] : all.find((pr) => String(pr.pr) === wanted)) || null;
      });
      // Of the chosen pull request only: another part of the address does not draw again.
      const line = computed(() => ({ bars: prs.timeline(chosenOne.value, workflows.value), since: "the first check started" }));
      const sums = computed(() => {
        const { last } = found.value;
        const base = {
          labels: last.map((pr) => `#${pr.pr}`), titles: last.map(prs.name), horizontal: true,
          pick: (i) => go(to(props.project, last[i])),
        };
        const both = Object.fromEntries(SUMS.map(([key]) => [key, { ...base, sets: prs.byWorkflow(last, workflows.value, key) }]));
        return { ...both, names: both.run_s.sets.map((set) => set.name) };
      });
      return () => part(() => {
        const { project } = props;
        const all = found.value?.list || [];
        const { pr: wanted } = ui.route.value;
        const notes = messages(project, found.value);
        const chosen = chosenOne.value;
        const missing = wanted !== null && ready(project) && !chosen;
        if (missing) notes.push(alert(`There is no data for the pull request “${wanted}” of this address.`, { role: "alert" }));
        if (!all.length) return empty(notes, found.value);
        const url = chosen && calc.pullUrl(project.repo, chosen.pr);
        return h("section", {}, [
          h("h2", { id: "pr", tabindex: "-1" }, "One pull request"),
          ...notes,
          h("p", { class: "muted" }, "The newest checks whose test run passed. Newer ones that failed are not here. "
            + "If a person repeated a run, the time counts from there."),
          h("p", { class: "pick" }, [
            h("select", {
              "aria-label": "Pull request", value: chosen ? String(chosen.pr) : "",
              onChange: (event) => go(to(project, { pr: event.target.value }), true),
            }, [
              chosen ? null : h("option", { value: "", disabled: true }, "Choose a pull request"),
              ...all.map((pr) => h("option", { value: String(pr.pr) }, `#${pr.pr} ${pr.title.slice(0, 70)}: ${duration(pr.total_s)}`)),
            ]),
            url ? external(url, ["Open on GitHub", ui.hidden(`: #${chosen.pr}`)]) : null,
          ]),
          chosen ? part(() => onePart(project, chosen, line.value)) : null,
          sums.value.names.length ? part(() => lastOnes(project, found.value.last, sums.value)) : null,
        ]);
      });
    },
  };

  root.pulls = { Summary, Details, ready };
})(globalThis);
