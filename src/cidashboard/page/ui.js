// SPDX-FileCopyrightText: 2026 TiaC Systems
// SPDX-License-Identifier: Apache-2.0
// What all views share: addresses, links, signs and messages. All texts from the data
// become text nodes: never HTML, never a template.
"use strict";

(function (root) {
  const { h, shallowRef } = Vue;

  // The view of the address. The page changes it without a new load.
  const route = shallowRef(calc.route(location.search));
  addEventListener("popstate", () => { route.value = calc.route(location.search); });

  function go(to) {
    history.pushState(null, "", calc.address(to));
    route.value = calc.route(location.search);
    scrollTo(0, 0);
    // A screen reader and the keyboard start at the new view.
    setTimeout(() => document.querySelector("h1")?.focus(), 0);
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

  async function get(file) {
    const answer = await fetch(file, { cache: "no-cache" });
    if (!answer.ok) throw new Error(`HTTP ${answer.status}`);
    const data = await answer.json();
    if (!data || data.format !== 1) throw new Error("unknown format");
    return data;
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

  root.ui = { route, go, link, hidden, of, sign, badge, external, alert, part, get, table };
})(globalThis);
