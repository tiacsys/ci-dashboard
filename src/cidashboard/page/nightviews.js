// SPDX-FileCopyrightText: 2026 TiaC Systems
// SPDX-License-Identifier: Apache-2.0
// The nights: the charts on the summary, and one night on the details.
"use strict";

(function (root) {
  const { h, computed, ref } = Vue;
  const { alert, external, go, link, part, table } = ui;
  const { Plot, axis, COLORS, DASHES } = plot;
  const { duration } = calc;

  const to = (project, night, at = "night") => ({
    ...ui.route.value, project: project.project, view: "details", night, at,
  });

  // The word of the time range in the address, or 30 days.
  const range = () => (nights.RANGES.includes(ui.route.value.range) ? ui.route.value.range : "30");

  // The nights of a project: the small file, and the file with all nights if it is necessary.
  function source(project, all) {
    const short = ui.file(calc.file(project.project, "nights-30.json"), "nights");
    if (!short.data && !short.error) return {};
    if (!all && !short.error && !nights.tooShort(short.data)) return short;
    const long = ui.file(calc.file(project.project, "nights.json"), "nights");
    if (long.data) return long;
    return { data: short.data, error: long.error, waits: !long.error };
  }

  // Of the charts: `data`, its `points`, and `error` or `waits` if not all nights are there.
  function chosen(props) {
    return computed(() => {
      const found = source(props.project, range() !== "30");
      return { ...found, points: found.data ? nights.points(found.data, range()) : null };
    });
  }

  // The night of the address, or the newest. It does not depend on the range of the charts.
  function oneNight(project) {
    const wanted = ui.route.value.night;
    const near = source(project, range() !== "30");
    if (!near.data) return near;
    if (wanted === null) return { ...near, night: nights.newest(near.data) };
    const found = nights.find(near.data, wanted);
    // The small file can have only a part of its oldest day.
    const cut = found && wanted === found.date && nights.all(near.data)[0].date === wanted;
    if (found && !cut) return { ...near, night: found };
    const far = source(project, true);
    return { ...far, night: far.data && nights.find(far.data, wanted) };
  }

  function ready(project) {
    const { data, waits, error } = oneNight(project);
    return Boolean((data || error) && !waits);
  }

  const plural = (project) => (calc.unit(project) === "push" ? "pushes" : "nights");

  function messages(project, found) {
    const list = [];
    const { range: wanted } = ui.route.value;
    if (wanted !== null && wanted !== range()) list.push(alert(`There is no time range “${wanted}”. This shows 30 days.`, { role: "alert" }));
    if (found.waits) list.push(h("p", { role: "status" }, `Loading all ${plural(project)}…`));
    if (found.error) {
      const rest = found.data ? ` This shows only the last ${found.data.nights?.length ?? 0} ${plural(project)}.` : "";
      list.push(alert(`Not all ${plural(project)} load. ${found.error}${rest}`, { role: "alert" }));
    }
    const { broken } = found.points || {};
    if (broken) list.push(alert(`${calc.several(broken, calc.unit(project))} cannot be shown: the data is broken.`, { role: "alert" }));
    return list;
  }

  // Are there no nights in the range? If all are broken, that is not known.
  function nothing(project, { data, points, waits }) {
    if (waits || (points.broken && !nights.all(data).length)) return null;
    return h("p", { role: "status" }, `There is no ${calc.unit(project)} in this time range.`);
  }

  function rangeSwitch() {
    return h("fieldset", { class: "range" }, [
      h("legend", { class: "hidden" }, "Time range"),
      ...nights.RANGES.map((value) => h("label", {}, [
        h("input", {
          type: "radio", name: "range", value, checked: range() === value,
          onChange: () => go({ ...ui.route.value, range: value, at: "" }, true),
        }),
        h("span", {}, value === "all" ? "All" : `${value} days`),
      ])),
    ]);
  }

  // The options that all charts over the nights share.
  function overNights({ list, labels, project }, y) {
    const more = nights.times(list);
    return {
      onClick: (event, items, chart) => {
        const night = list[chart.scales.x.getValueForPixel(event.x)]?.night;
        if (night) go(to(project, night));
      },
      scales: {
        x: { grid: { display: false }, ticks: { maxTicksLimit: 8, maxRotation: 0, autoSkipPadding: 14 } },
        y,
      },
      plugins: { tooltip: { callbacks: {
        title: ([item]) => item && `${labels[item.dataIndex]}${more[item.dataIndex]}: ${calc.state(list[item.dataIndex].state).word}`,
      } } },
    };
  }

  // Lines over the nights. `sets` have values in seconds, or numbers if `time` is false.
  function drawLines(data, color, visible) {
    const { list, labels, sets, time } = data;
    const shownSets = sets.filter((set) => visible(set.name));
    const values = shownSets.flatMap((set) => set.values);
    const full = time ? calc.timeAxis(values, 6) : { size: 1, ...calc.countAxis(values) };
    // Who switches a curve off wants to see the others better.
    const near = shownSets.length < sets.length ? calc.nearAxis(values, full.size, !time) : null;
    const scale = { ...full, ...near };
    const options = overNights(data, axis(scale, time ? scale.unit : "number of tests"));
    options.plugins.tooltip.callbacks.label = ({ datasetIndex, dataIndex }) => {
      const set = sets[datasetIndex];
      const value = set.values[dataIndex];
      return ` ${set.name}: ${time ? duration(value) : value}${set.stopped?.[dataIndex] ? ", stopped early" : ""}`;
    };
    return {
      start: near ? `The scale starts at ${time ? duration(near.min * scale.size) : near.min}, not at 0` : "",
      type: "line",
      data: {
        labels,
        datasets: sets.map((set, n) => [set, set.color ?? n]).map(([set, i]) => ({
          label: set.name,
          data: set.values.map((value) => (value === null ? null : value / scale.size)),
          borderColor: color(`series-${i % COLORS}`), backgroundColor: color(`series-${i % COLORS}`),
          borderDash: DASHES[i % DASHES.length], borderWidth: 2, pointBorderWidth: 2, pointHoverRadius: 5, spanGaps: false,
          pointStyle: list.map((_, n) => (set.stopped?.[n] ? "crossRot" : "circle")),
          // A night between two gaps needs a point.
          pointRadius: list.map((_, n) => {
            if (set.stopped?.[n]) return 4;
            return set.values[n] !== null && set.values[n - 1] == null && set.values[n + 1] == null ? 2 : 0;
          }),
          clip: false,
        })),
      },
      options,
    };
  }

  function drawWait(data, color) {
    const { list, labels, sets: [{ name, values }] } = data;
    const scale = calc.timeAxis(values, 6);
    const options = overNights(data, axis(scale));
    options.plugins.tooltip.displayColors = false;
    options.plugins.tooltip.callbacks.label = ({ dataIndex }) => (
      nights.waits(list[dataIndex]).map(([job, wait]) => `${job}: ${duration(wait)}`));
    return {
      type: "bar",
      data: { labels, datasets: [{
        label: name, backgroundColor: color("series-0"), data: values.map((value) => (value === null ? null : value / scale.size)),
      }] },
      options,
    };
  }

  const shown = (value, time) => (value === null || value === undefined ? "–" : time ? duration(value) : value);

  function nightsTable(list, labels, project) {
    const heads = ["Date", "State", "Ran", "Built", "Only configured", "Failed", "Skipped", "Run time of all jobs",
      "Stopped early", "Longest wait", "Start delay"];
    const more = nights.times(list);
    return table(`Table of the ${plural(project)}`, heads, list.map((point, i) => {
      const row = nights.row(point);
      if (point.night === null) return [labels[i], `No ${calc.unit(project)}`, ...heads.slice(2).map(() => "–")];
      return [
        link(to(project, point.night), {}, labels[i] + more[i]), calc.state(point.state).word, ...row.passed.map((value) => shown(value)),
        shown(row.failed), shown(row.skipped), shown(row.ci_s, true), row.stopped.join(", ") || (point.stopped_early ? "–" : "not known"), shown(row.wait_s, true), shown(row.delay_s, true),
      ];
    }).reverse());
  }

  // The charts of the summary.
  const Summary = {
    props: ["project"],
    setup(props) {
      const found = chosen(props);
      const open = ref(false);
      const charts = computed(() => {
        const list = found.value.points.list;
        const labels = list.map(({ date }) => calc.day(date) + (Number(range()) <= 90 ? "" : ` ${date.slice(0, 4)}`));
        const curves = nights.curves(list);
        const base = { list, labels, project: props.project };
        return {
          ...base,
          tests: { ...base, sets: curves.tests },
          times: { ...base, sets: curves.times, time: true },
          delay: { ...base, sets: curves.delay, time: true },
          wait: { ...base, sets: curves.wait },
        };
      });
      const keys = (sets) => sets.map(({ name, color }, n) => {
        const i = color ?? n;
        return { name, color: `series-${i % COLORS}`, dash: i % DASHES.length };
      });

      return () => part(() => {
        const { project } = props;
        const unit = calc.unit(project);
        const head = [
          h("div", { class: "section" }, [h("h2", {}, unit === "push" ? "Pushes to main" : "Nights"), rangeSwitch()]),
          ...messages(project, found.value),
        ];
        if (!found.value.points) return h("section", {}, head);
        const { list, labels, tests, times, delay, wait } = charts.value;
        if (!list.some((point) => point.night !== null)) {
          head.push(nothing(project, found.value));
          return h("section", {}, head);
        }
        const plots = [
          [tests, drawLines, "Tests that passed", nights.withoutTests(list, unit)],
          [times, drawLines, "Run time of each job",
            [times.sets.some((set) => set.stopped.includes(true)) ? "A cross: the job stopped before its tests, or early" : "",
              nights.unknownStops(list)].filter(Boolean).join(". ")],
          [delay, drawLines, "Start delay", "From the planned time to the real start"],
          [wait, drawWait, "Longest wait for a runner", `One bar for each ${unit}. The pop-up lists all jobs`],
        ].filter(([data]) => data.sets.length);
        return h("section", {}, [
          ...head,
          h("div", { class: "grid" }, plots.map(([data, draw, title, note]) => h(Plot, {
            key: title, title, note, data, draw, series: keys(data.sets), clickable: true,
          }))),
          h("details", { class: "numbers", onToggle: (event) => { open.value = event.target.open; } }, [
            h("summary", {}, `The ${plural(project)} as a table`),
            open.value ? part(() => nightsTable(list, labels, project)) : null,
          ]),
        ]);
      });
    },
  };

  function jobsTable(project, night) {
    const heads = ["Job", "State", "Passed", "Failed", "Skipped", "Waiting", "Running", "Run"];
    return table(`Jobs of this ${calc.unit(project)}`, heads, Object.entries(night.jobs).map(([name, job]) => {
      const url = calc.runUrl({ repo: project.repo, night: job.run });
      return [
        name, calc.state(job.state).word + (typeof job.failed_step === "string" ? `, step “${job.failed_step}”` : ""),
        shown(job.passed), shown(job.failed), shown(job.skipped), shown(job.wait_s, true), shown(job.ci_s, true),
        url ? external(url, ["Run", ui.of(name)]) : "–",
      ];
    }));
  }

  // One night: the one of the address, or the newest.
  const Details = {
    props: ["project"],
    setup(props) {
      return () => part(() => {
        const { project } = props;
        const { night: wanted } = ui.route.value;
        const unit = calc.unit(project);
        const found = oneNight(project);
        const points = found.data ? nights.points(found.data, range()) : { list: [] };
        const notes = messages(project, { ...found, points });
        const { night } = found;
        const every = nights.all(found.data);
        const sameDay = night ? every.filter((point) => point.date === night.date) : [];
        const more = new Map(nights.times(every).map((text, i) => [every[i].night, text]));
        if (night && wanted === night.date && sameDay.length > 1) {
          notes.push(h("p", { role: "status" }, `There are ${calc.several(sameDay.length, unit)} on ${calc.day(wanted)}. `
            + `This is the newest${more.get(night.night)}. The others are in the list.`));
        }
        if (wanted !== null && !night && ready(project)) {
          const what = /^\d{4}-\d{2}-\d{2}$/.test(wanted) ? `There is no ${unit} on ${wanted}.` : `There is no ${unit} “${wanted}” in the data.`;
          notes.push(alert(what, { role: "alert" }));
        }
        const options = points.list.filter((point) => point.night !== null);
        if (night && !options.some((point) => point.night === night.night)) options.unshift(...sameDay);
        const url = night && calc.runUrl({ repo: project.repo, night: night.night });
        const name = unit === "push" ? "Push" : "Night";
        return h("section", {}, [
          h("h2", { id: "night", tabindex: "-1" }, `One ${unit}`),
          ...notes,
          options.length ? h("p", { class: "pick" }, [
            h("select", {
              "aria-label": name, value: night ? String(night.night) : "",
              onChange: (event) => go(to(project, event.target.value), true),
            }, [
              night ? null : h("option", { value: "", disabled: true }, `Choose a ${unit}`),
              ...options.reverse().map((point) => h("option", { value: String(point.night) },
                `${calc.day(point.date)} ${point.date.slice(0, 4)}${more.get(point.night)}: ${calc.state(point.state).word}`)),
            ]),
            url ? external(url, ["Open on GitHub", ui.hidden(`: ${unit} of ${calc.day(night.date)}`)]) : null,
          ]) : null,
          night ? h("section", { class: "panel" }, [
            h("h3", {}, `${name} of ${calc.day(night.date)}${more.get(night.night)}: ${calc.state(night.state).word}`),
            h("p", {}, `Commit ${calc.text(night.commit)}.${nights.unknownStops([night]) ? ` ${nights.unknownStops([night])}.` : ""}${Number.isFinite(night.start_delay_s) ? ` Start delay: ${duration(night.start_delay_s)}.` : ""}`),
            jobsTable(project, night),
          ]) : null,
        ]);
      });
    },
  };

  root.nightviews = { Summary, Details, ready };
})(globalThis);
