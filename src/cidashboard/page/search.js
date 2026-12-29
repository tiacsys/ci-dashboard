// SPDX-FileCopyrightText: 2026 TiaC Systems
// SPDX-License-Identifier: Apache-2.0
// The search for a test, and the history of the chosen one.
"use strict";

(function (root) {
  const { h, computed, nextTick, ref, shallowRef } = Vue;
  const { alert, part, table } = ui;
  const { Plot, axis } = plot;
  const SHOWN = 50; // tests of the list at once
  const VALUES = [["build_s", "Build time"], ["run_s", "Run time"], ["flash_b", "Flash"], ["ram_b", "RAM"]];

  const nameOf = (test) => `${test.name}${test.platform ? ` (${test.platform})` : ""}`;

  function shown(key, value) {
    if (!Number.isFinite(value)) return "–";
    if (key.endsWith("_b")) return `${value.toLocaleString("en-US")} bytes`;
    return value < 60 ? `${Math.round(value * 10) / 10} s` : calc.duration(value);
  }

  function drawValue({ rows, key, scale, size }, color) {
    const values = rows.map((row) => (Number.isFinite(row[key]) ? row[key] : null));
    const alone = (i) => values[i] !== null && values[i - 1] == null && values[i + 1] == null;
    return {
      type: "line",
      data: { labels: rows.map((row) => calc.day(row.date)), datasets: [{
        label: key, data: values.map((value) => (value === null ? null : value / size)), borderColor: color("series-0"), backgroundColor: color("series-0"),
        borderWidth: 2, pointRadius: values.map((_, i) => (alone(i) ? 2 : 0)), pointHoverRadius: 5, clip: false,
      }] },
      options: {
        plugins: { tooltip: { displayColors: false, callbacks: { label: ({ dataIndex }) => shown(key, values[dataIndex]) } } },
        scales: {
          x: { grid: { display: false }, ticks: { maxTicksLimit: 8, maxRotation: 0, autoSkipPadding: 14 } },
          y: axis(scale, scale.unit || "bytes"),
        },
      },
    };
  }

  // The values of one test in each night.
  const History = {
    props: ["project", "test"],
    setup(props) {
      const file = () => ui.file(calc.file(props.project.project, props.test.file), "nights");
      const charts = computed(() => {
        const nights = file().data?.nights;
        const rows = (Array.isArray(nights) ? nights : []).filter((row) => row && typeof row.date === "string");
        const values = VALUES.filter(([key]) => rows.some((row) => Number.isFinite(row[key]))).map(([key, title]) => {
          const list = rows.map((row) => row[key]);
          const scale = key.endsWith("_b") ? calc.sizeAxis(list) : calc.timeAxis(list, 6);
          return { key, title, data: { rows, key, scale, size: scale.size || 1 } };
        });
        return { rows, values };
      });
      return () => part(() => {
        const { data, error } = file();
        const name = nameOf(props.test);
        const { rows, values } = charts.value;
        return h("section", {}, [
          h("h2", { id: "history", tabindex: "-1" }, `History of ${name}`),
          error ? alert(error, { role: "alert" }) : null,
          data || error ? null : h("p", { role: "status" }, "Loading…"),
          rows.length > 1 ? h("div", { class: "grid" }, values.map(({ key, title, data: drawn }) => h(Plot, {
            key, title, data: drawn, draw: drawValue,
            note: drawn.scale.min > 0 ? `The scale starts at ${shown(key, drawn.scale.min)}, not at 0` : "",
          }))) : null,
          rows.length ? h("div", { class: "panel" }, [
            table(`History of ${name}`, ["Date", "Job", "State", "Reason", ...values.map(({ title }) => title), "Commit"],
              [...rows].reverse().map((row) => [
                calc.day(row.date), calc.text(row.job), calc.text(row.state), row.reason || "", ...values.map(({ key }) => shown(key, row[key])), calc.text(row.commit),
              ])),
          ]) : null,
        ]);
      });
    },
  };

  const Tests = {
    props: ["project", "newest", "error"],
    setup(props) {
      const wanted = ref(false); // the list of all tests is large: load it on request
      const text = ref("");
      const chosen = shallowRef(null);
      async function choose(test) {
        chosen.value = test;
        await nextTick();
        document.getElementById("history")?.focus();
      }
      const button = (test, more) => h("li", {}, [
        h("button", { type: "button", onClick: () => choose(test) }, nameOf(test)), h("span", { class: "muted" }, ` ${more}`),
      ]);
      const group = (title, tests) => (tests.length ? [h("h3", {}, title), h("ul", { class: "tests" }, tests)] : []);

      function known() {
        const failed = Object.entries(props.newest.jobs || {}).flatMap(([job, values]) => (
          (values.failures || []).map((test) => button(test, `${job}: ${test.state}${test.reason ? `, ${test.reason}` : ""}`))));
        const missing = (props.newest.changes?.tests.missing.list || []).map((test) => (
          button(test, `${test.job}: last on ${calc.day(test.last_date)}`)));
        const unit = calc.unit(props.project);
        return h("div", {}, failed.length || missing.length
          ? [...group(`Failed in the newest ${unit}`, failed), ...group(`Missing in the newest ${unit}`, missing)]
          : h("p", {}, `No failed and no missing test is listed for the newest ${unit}.`));
      }

      function all() {
        const { data, error } = ui.file(calc.file(props.project.project, "tests.json"), "tests");
        if (error) return alert(`The list of the tests does not load. ${error}`, { role: "alert" });
        if (!data) return h("p", { role: "status" }, "Loading the tests…");
        const found = calc.search(data.tests, text.value);
        return h("div", {}, [
          h("label", {}, ["Search a test or a board ", h("input", {
            type: "search", value: text.value, onInput: (event) => { text.value = event.target.value; },
          })]),
          h("p", { role: "status" }, found.length > SHOWN
            ? `${found.length} tests, the first ${SHOWN} are shown.` : `${calc.several(found.length, "test")}.`),
          h("ul", { class: "tests" }, found.slice(0, SHOWN).map((test) => button(test, `${calc.text(test.last_state)}, ${calc.day(test.last_date)}`))),
        ]);
      }

      return () => h("section", {}, [
        h("h2", {}, "Tests"),
        h("div", { class: "panel" }, [
          props.error ? alert(`The newest results do not load. ${props.error}`, { role: "alert" }) : null,
          props.newest ? part(known) : null,
          wanted.value ? part(all) : h("p", {}, h("button", {
            type: "button", class: "all-tests", onClick: () => { wanted.value = true; },
          }, "Search in all tests")),
        ]),
        chosen.value ? h(History, { key: chosen.value.file, project: props.project, test: chosen.value }) : null,
      ]);
    },
  };

  root.search = { Tests };
})(globalThis);
