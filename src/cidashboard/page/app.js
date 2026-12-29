// SPDX-FileCopyrightText: 2026 TiaC Systems
// SPDX-License-Identifier: Apache-2.0
// The frame of the page: the menu, the overview and the summary of a project.
"use strict";

(function () {
  const { h, createApp, ref, shallowRef, computed, watch, watchEffect, onMounted } = Vue;
  const { route, link, hidden, sign, badge, alert, part } = ui;

  // The state in the menu and on the overview. A pass is no news if the nights stopped after it.
  function shownState(project) {
    return project.state === "passed" && calc.stoppedSince(project) ? "missing" : project.state || "none";
  }

  function menu(projects, now) {
    const { project: chosen } = route.value;
    const current = (yes) => (yes ? "page" : null);
    return h("nav", { "aria-label": "Projects" }, h("div", { class: "menu" }, [
      h("p", { class: "name" }, "CI dashboard"),
      link({}, { "aria-current": current(chosen === null) }, "Overview"),
      projects.length ? h("p", { class: "group" }, "Projects") : null,
      ...projects.map((project) => {
        const word = calc.stateWord(project);
        const old = calc.notes(project, now).length ? ", with a note about its data" : "";
        return link({ project: project.project }, { "aria-current": current(chosen === project.project), title: word }, [
          sign(shownState(project)), h("span", { class: "project" }, project.project), hidden(`: ${word}${old}`),
        ]);
      }),
    ]));
  }

  function strip(project, generated) {
    const list = calc.days(project, generated);
    if (!list.length) return "–";
    return h("ol", { class: "strip", "aria-label": `The last 30 days of ${project.project}, the oldest first` }, list.map((box) => {
      const text = calc.dayText(project, box);
      return h("li", { class: ["box", `s-${box.state}`, box.later ? "later" : null], title: text }, [
        h("span", { "aria-hidden": "true" }, calc.state(box.state).symbol), hidden(text),
      ]);
    }));
  }

  function worse(yes, symbol, meaning) {
    return yes ? [h("span", { "aria-hidden": "true" }, `${symbol} `), hidden(`${meaning}: `)] : [];
  }

  function time(found) {
    const part = calc.compared(found);
    if (!part) return "–";
    return [
      h("b", { class: part.worse ? "worse" : null }, [...worse(part.worse, "▲", "longer than usual"), part.text]),
      h("small", {}, part.usual),
      part.early ? h("small", {}, part.early) : null,
    ];
  }

  function row(project, generated, now) {
    const times = project.times || {};
    const old = calc.freshness(project, now).old && project.state;
    const cells = [
      ["State", [
        sign(shownState(project)), ` ${calc.stateWord(project)}`,
        old ? h("strong", {}, " (old result)") : null,
        h("small", {}, calc.goodText(project)),
        ...calc.notes(project, now).map((note) => h("small", { class: "warn" }, note)),
      ]],
      ["Last 30 days", strip(project, generated)],
      ["Time per PR", time(times.pr_total)],
      ["of that, waiting", time(times.pr_wait)],
      ["Last night or push", time(times.night)],
    ];
    return h("tr", { role: "row", "data-project": project.project }, [
      h("th", { scope: "row", role: "rowheader" }, link({ project: project.project }, {}, project.project)),
      ...cells.map(([label, cell]) => h("td", { role: "cell", "data-label": label }, cell)),
    ]);
  }

  const SIGNS = ["passed", "failed", "no-test-ran", "entry-does-not-fit", "no-report", "running", "missing", "quiet"];

  function overview(projects, broken, data, now) {
    const heads = ["Project", "State", "Last 30 days", "Time per PR", "of that, waiting", "Last night or push"];
    const key = (name, text, extra) => h("li", {}, [
      h("span", { class: ["box", `s-${name}`, extra], "aria-hidden": "true" }, calc.state(name).symbol), text,
    ]);
    return [
      h("header", {}, h("h1", { tabindex: "-1" }, "Overview")),
      h("p", { class: "muted" }, "Newest night, or newest push to main"),
      calc.hours(data.generated, now) < calc.OLD_AFTER_H
        ? null
        : alert(`This page was made ${calc.age(data.generated, now)}. It is old.`),
      broken ? alert(`${calc.several(broken, "project")} cannot be shown: the data is broken.`, { role: "alert" }) : null,
      data.projects.length ? null : alert("The data has no project yet."),
      // The roles stay also if the phone shows each row as a card.
      projects.length ? h("table", { class: "overview", role: "table", "aria-label": "Projects" }, [
        h("thead", { role: "rowgroup" }, h("tr", { role: "row" }, heads.map((head) => (
          h("th", { scope: "col", role: "columnheader" }, head))))),
        h("tbody", { role: "rowgroup" }, projects.map((project) => row(project, data.generated, now))),
      ]) : null,
      h("footer", {}, [
        h("details", {}, [
          h("summary", {}, "What the signs say"),
          h("ul", { class: "legend" }, [
            ...SIGNS.map((name) => key(name, name === "quiet" ? "No push, or nothing yet" : calc.state(name).word)),
            key("failed", "A later push of the day passed", "later"),
          ]),
        ]),
        h("p", { class: "muted" }, h("a", { href: "api/v1/index.json" }, "All data as JSON")),
      ]),
    ];
  }

  // The problem in one line. The summary has a link to the details.
  function problem(project) {
    const line = calc.problemLine(project);
    if (!line) return null;
    const to = { project: project.project, view: "details", range: route.value.range, at: "night" };
    return alert([
      line,
      ...(route.value.view === "details" ? [] : [" ", link(to, {}, ["Details", hidden(" of the problem")])]),
    ], { "data-problem": "" });
  }

  function heading(project, now) {
    const { view } = route.value;
    const unit = calc.unit(project);
    const fresh = calc.freshness(project, now);
    const state = shownState(project);
    const tab = (name, text) => link(
      { project: project.project, view: name, range: route.value.range }, { "aria-current": view === name ? "page" : null }, text);
    return [
      h("header", {}, [
        h("h1", { tabindex: "-1" }, project.project),
        state === "missing"
          ? badge("missing", `No night since ${calc.day(calc.stoppedSince(project))}`)
          : badge(state, calc.stateWord(project), fresh.old && project.state ? "old" : null),
        fresh.old && project.state ? h("strong", {}, "old result") : null,
        h("span", { class: "muted" }, [
          project.date ? `Newest ${unit}: ${calc.day(project.date)}. ` : `There is no complete ${unit} yet. `,
          project.running ? `A newer ${unit} is still running. ` : "",
          fresh.old ? "" : fresh.text,
        ]),
      ]),
      h("nav", { class: "tabs", "aria-label": `Views of ${project.project}` }, [tab("summary", "Summary"), tab("details", "Details")]),
      route.value.unknown === null ? null
        : alert(`There is no view “${route.value.unknown}”. This shows the ${view}.`, { role: "alert" }),
      ...calc.notes(project, now).map((note) => alert(note)),
      part(() => problem(project)),
    ];
  }

  function summary(project) {
    const tiles = calc.tiles(project);
    return [
      tiles.length ? h("ul", { class: "tiles", "aria-label": "Key numbers" }, tiles.map((tile) => h("li", { class: "tile" }, [
        h("span", {}, tile.label),
        h("b", { class: tile.worse ? "worse" : null }, [...worse(tile.worse, tile.sign, tile.meaning), tile.text]),
        ...tile.notes.map((note) => h("em", {}, note)),
      ]))) : null,
      h(pulls.Summary, { key: `prs of ${project.project}`, project }),
      h(nightviews.Summary, { key: `nights of ${project.project}`, project }),
    ];
  }

  function projectView(project, now) {
    return [
      ...heading(project, now),
      route.value.view === "details"
        ? h(details.Details, { key: project.project, project, now })
        : part(() => h("div", {}, summary(project))),
      h("p", { class: "muted" }, h("a", { href: `api/v1/${encodeURIComponent(project.project)}/latest.json` },
        ["Data of this project (JSON)", ui.of(project.project)])),
    ];
  }

  // The projects in order. An entry that is broken must not take the others with it.
  function usable(data, now) {
    const good = data.projects.filter((project) => {
      try {
        if (typeof project.project !== "string" || !project.project) return false;
        calc.rank(project, now);
        row(project, data.generated, now);
        calc.stateWord(project);
        return true;
      } catch {
        return false;
      }
    });
    return calc.order(good, now);
  }

  const App = {
    setup() {
      const index = shallowRef(null);
      const error = ref("");
      const now = ref(Date.now());
      const projects = computed(() => (index.value ? usable(index.value, now.value) : []));
      onMounted(async () => {
        setInterval(() => { now.value = Date.now(); }, 600000);
        try {
          const data = await ui.get("api/v1/index.json");
          if (!Array.isArray(data.projects)) throw new Error("unknown format");
          index.value = data;
        } catch (fault) {
          error.value = `The data does not load. Try again later. (${fault.message})`;
        }
      });
      // On a phone, the menu can be wider than the screen.
      watch([route, projects], () => document.querySelector(".menu [aria-current]")
        ?.scrollIntoView({ block: "nearest", inline: "nearest" }), { flush: "post" });
      watchEffect(() => {
        const { project, view } = route.value;
        document.title = ["CI dashboard", project, view === "details" ? "Details" : null].filter(Boolean).reverse().join(" – ");
      });
      function content() {
        const { project: name } = route.value;
        const title = (text) => h("header", {}, h("h1", { tabindex: "-1" }, text));
        if (error.value) return [title("CI dashboard"), alert(error.value, { role: "alert" })];
        if (!index.value) return [title("CI dashboard"), h("p", {}, "Loading the results…")];
        const broken = index.value.projects.length - projects.value.length;
        if (name === null) return overview(projects.value, broken, index.value, now.value);
        const project = projects.value.find((found) => found.project === name);
        if (project) return projectView(project, now.value);
        const known = index.value.projects.some((found) => found?.project === name);
        return [title(name || "Unknown project"), alert(known
          ? "This project cannot be shown: the data is broken."
          : "There is no project with this name.", { role: "alert" })];
      }
      return () => [
        menu(projects.value, now.value),
        h("main", { "data-ready": index.value || error.value ? "" : null }, [part(() => h("div", {}, content()))]),
      ];
    },
  };

  createApp(App).mount("#app");
})();
