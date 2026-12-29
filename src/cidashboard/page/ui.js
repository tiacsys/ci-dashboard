// SPDX-FileCopyrightText: 2026 TiaC Systems
// SPDX-License-Identifier: Apache-2.0
// What all views share: addresses, links, signs and messages. All texts from the data
// become text nodes: never HTML, never a template.
"use strict";

(function (root) {
  const { h, shallowRef } = Vue;

  // The view of the address. The page changes it without a new load.
  const here = () => calc.route(location.search, location.hash);
  const route = shallowRef(here());
  addEventListener("popstate", () => { route.value = here(); });
  // The part to scroll to, as soon as the data above it is there.
  let target = route.value.at;

  // `stay`: only a part of the view changes. Else the new view starts at its top, or at `at`.
  function go(to, stay) {
    history.pushState(null, "", calc.address(to));
    route.value = here();
    target = stay ? "" : route.value.at;
    if (stay || target) return;
    scrollTo(0, 0);
    // A screen reader and the keyboard start at the new view.
    setTimeout(() => document.querySelector("h1")?.focus(), 0);
  }

  function reveal() {
    const found = target && document.getElementById(target);
    target = "";
    if (!found) return;
    found.scrollIntoView();
    found.focus({ preventScroll: true });
  }

  // A link to a view: also for a new tab, and for sharing.
  function link(to, attributes, children) {
    return h("a", {
      ...attributes,
      href: calc.address(to),
      onClick: (event) => {
        if (event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        go(to);
      },
    }, children);
  }

  // Text only for a screen reader.
  function hidden(text) {
    return h("span", { class: "hidden" }, text);
  }

  // Links with the same text need the name of the project for a screen reader.
  function of(name) {
    return hidden(` of ${name}`);
  }

  // The sign of a state: a colour and a symbol. The word stands beside it, or is hidden.
  function sign(name) {
    return h("span", { class: ["sign", `s-${name}`], "aria-hidden": "true" }, calc.state(name).symbol);
  }

  function badge(name, text, extra) {
    return h("span", { class: ["badge", `s-${name}`, extra] }, text || calc.state(name).word);
  }

  function external(url, children) {
    return h("a", { href: url, rel: "noreferrer" }, children);
  }

  function alert(children, attributes) {
    return h("p", { class: "alert", ...attributes }, children);
  }

  // A part with broken data must not empty the page.
  function part(make) {
    try {
      return make();
    } catch {
      return alert("This part cannot be shown: the data is broken.", { role: "alert" });
    }
  }

  // `list` is the name of the list that the file must have.
  async function get(file, list) {
    const answer = await fetch(file, { cache: "no-cache" });
    if (!answer.ok) throw new Error(`HTTP ${answer.status}`);
    const data = await answer.json();
    if (!data || data.format !== 1 || (list && !Array.isArray(data[list]))) throw new Error("unknown format");
    return data;
  }

  // A data file: `data` or `error` is set when it is there. Each file loads once.
  const files = new Map();

  function file(address, list) {
    if (!files.has(address)) {
      const state = shallowRef({});
      files.set(address, state);
      if (!address) state.value = { error: "The address of the file is not as expected." };
      else get(address, list).then(
        (data) => { state.value = { data }; },
        (fault) => { state.value = { error: `The data does not load. (${fault.message})` }; },
      );
    }
    return files.get(address).value;
  }

  // A table that scrolls in its own box, also with the keyboard.
  function table(label, heads, rows, caption) {
    return h("div", { class: "scroll", tabindex: "0", role: "region", "aria-label": label }, [
      h("table", {}, [
        caption ? h("caption", {}, caption) : null,
        h("thead", {}, h("tr", {}, heads.map((head) => h("th", { scope: "col" }, head)))),
        h("tbody", {}, rows.map(([first, ...cells]) => h("tr", {}, [
          h("th", { scope: "row" }, first), ...cells.map((cell) => h("td", {}, cell)),
        ]))),
      ]),
    ]);
  }

  root.ui = { route, go, reveal, link, hidden, of, sign, badge, external, alert, part, get, file, table };
})(globalThis);
