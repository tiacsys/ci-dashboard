// SPDX-FileCopyrightText: 2026 TiaC Systems
// SPDX-License-Identifier: Apache-2.0
// A chart in a panel, with its title, a legend that switches curves, and colours for
// the light and the dark scheme.
"use strict";

(function (root) {
  const { h, ref, watch, onMounted, onBeforeUnmount } = Vue;

  const COLORS = 8; // --series-0 and so on
  // Two curves differ also without their colour.
  const DASHES = [[], [6, 3], [3, 3], [10, 3, 3, 3], [14, 4]];

  Chart.defaults.animation = false;
  Chart.defaults.font.size = 12;
  Chart.defaults.maintainAspectRatio = false;
  Chart.defaults.interaction.mode = "index";
  Chart.defaults.interaction.intersect = false;
  Chart.defaults.plugins.legend.display = false;

  // `draw` makes the configuration of Chart.js from `data`, a function for the colours and one
  // that says if a curve is visible: the axis fits only these. `start` in it is a text for the note.
  // It is called again for new data, and if a curve is switched. `series` are the names and colours of the legend.
  const Plot = {
    props: ["title", "note", "data", "draw", "series", "height", "clickable"],
    setup(props) {
      const canvas = ref(null);
      const off = ref(new Set()); // names of the curves that are switched off
      const scheme = matchMedia("(prefers-color-scheme: dark)");
      const start = ref("");
      const visible = (name) => !off.value.has(name);
      let chart = null;

      function draw() {
        if (chart) chart.destroy();
        const style = getComputedStyle(document.documentElement);
        const color = (name) => style.getPropertyValue(`--${name}`).trim();
        Chart.defaults.color = color("muted");
        Chart.defaults.borderColor = color("line");
        const { start: text, ...config } = props.draw(props.data, color, visible);
        start.value = text || "";
        chart = new Chart(canvas.value, config);
        chart.data.datasets.forEach((set, i) => chart.setDatasetVisibility(i, visible(set.label)));
        chart.update();
        // For the test of the time to open.
        document.documentElement.dataset.drawn = Math.round(performance.now());
      }

      function toggle(name) {
        const next = new Set(off.value);
        if (!next.delete(name)) next.add(name);
        off.value = next;
        draw();
      }

      onMounted(() => {
        draw();
        scheme.addEventListener("change", draw);
      });
      onBeforeUnmount(() => {
        scheme.removeEventListener("change", draw);
        if (chart) chart.destroy();
      });
      watch(() => props.data, draw, { flush: "post" });

      return () => h("section", { class: "panel" }, [
        h("h3", {}, props.title),
        props.note || start.value ? h("p", {}, [props.note, start.value].filter(Boolean).join(". ")) : null,
        h("div", { class: ["plot", props.clickable ? "clickable" : null], style: { height: `${props.height || 210}px` } }, [
          h("canvas", { ref: canvas, role: "img", "aria-label": `${props.title}. The numbers are in the table below.` }),
        ]),
        props.series?.length > 1 ? h("ul", { class: "keys", "aria-label": `Curves of ${props.title}` }, props.series.map((series) => (
          h("li", {}, h("button", {
            type: "button", "aria-pressed": String(visible(series.name)), onClick: () => toggle(series.name),
          }, [
            h("span", { class: ["swatch", `c-${series.color}`, series.dash === undefined ? null : `line dash-${series.dash}`], "aria-hidden": "true" }), series.name,
          ]))))) : null,
      ]);
    },
  };

  // An axis with its unit as the description, from calc.timeAxis.
  function axis(found, title) {
    return {
      min: found.min || 0, max: found.max, title: { display: true, text: title || found.unit },
      ticks: { stepSize: found.step, maxRotation: 0 },
    };
  }

  // Each bar is a job: it waits from its start, and then it runs. In seconds.
  function drawTimeline({ bars, since }, color) {
    const scale = calc.timeAxis(bars.map((bar) => bar.end_s));
    const run = (bar) => bar.start_s + bar.wait_s;
    const span = (from, to) => [from / scale.size, to / scale.size];
    return {
      type: "bar",
      data: {
        labels: bars.map((bar) => short(bar.label)),
        datasets: [
          { label: "waiting", data: bars.map((bar) => span(bar.start_s, run(bar))), backgroundColor: color("wait"), grouped: false },
          { label: "running", data: bars.map((bar) => span(run(bar), bar.end_s)), grouped: false,
            backgroundColor: bars.map((bar) => color(`series-${bar.color % COLORS}`)) },
        ],
      },
      options: {
        indexAxis: "y",
        interaction: { axis: "y" },
        plugins: { tooltip: { displayColors: false, callbacks: {
          title: ([item]) => item && bars[item.dataIndex].title,
          label: ({ dataset, datasetIndex, dataIndex }) => (
            `${dataset.label}: ${calc.duration(bars[dataIndex][datasetIndex ? "run_s" : "wait_s"])}`),
          footer: ([item]) => item && bars[item.dataIndex].state,
        } } },
        scales: { x: axis(scale, `${scale.unit} since ${since}`), y: { grid: { display: false }, ticks: { autoSkip: false } } },
      },
    };
  }

  // On a phone, a long name would leave no place for the bars.
  function short(text) {
    const most = innerWidth < 600 ? 16 : 40;
    return text.length > most ? `${text.slice(0, most - 1)}…` : text;
  }

  // Bars that add the times of `sets`. `titles` are for the pop-up, `pick` gets a clicked bar.
  function drawSums({ labels, titles, sets, pick, horizontal }, color, visible) {
    const shown = sets.filter((set) => visible(set.name));
    const sums = labels.map((_, i) => shown.reduce((sum, set) => sum + (set.values[i] || 0), 0));
    const scale = calc.timeAxis(sums, horizontal ? 8 : 6);
    const [names, values] = horizontal ? ["y", "x"] : ["x", "y"];
    return {
      type: "bar",
      data: { labels, datasets: sets.map((set) => ({
        label: set.name, backgroundColor: color(`series-${set.color % COLORS}`),
        data: set.values.map((value) => (value === null ? null : value / scale.size)),
      })) },
      options: {
        indexAxis: names,
        interaction: { axis: names },
        onClick: (event, items, chart) => {
          const at = chart.scales[names].getValueForPixel(event[names]);
          if (at >= 0 && at < labels.length) pick(at);
        },
        plugins: { tooltip: {
          filter: (item) => item.raw !== null,
          callbacks: {
            title: ([item]) => item && titles[item.dataIndex],
            label: ({ dataset, datasetIndex, dataIndex }) => ` ${dataset.label}: ${calc.duration(sets[datasetIndex].values[dataIndex])}`,
            footer: (items) => `Total: ${calc.duration(items.reduce((sum, item) => sum + sets[item.datasetIndex].values[item.dataIndex], 0))}`,
          },
        } },
        scales: {
          [names]: { stacked: true, grid: { display: false }, ticks: { autoSkip: !horizontal, maxTicksLimit: 10, maxRotation: 0, autoSkipPadding: 14 } },
          [values]: { stacked: true, ...axis(scale) },
        },
      },
    };
  }

  const keys = (sets) => sets.map(({ name, color }) => ({ name, color: `series-${color % COLORS}` }));

  root.plot = { Plot, axis, drawTimeline, drawSums, keys, COLORS, DASHES };
})(globalThis);
