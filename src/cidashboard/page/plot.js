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

  root.plot = { Plot, axis, COLORS, DASHES };
})(globalThis);
