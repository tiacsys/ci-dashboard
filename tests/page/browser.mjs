// SPDX-FileCopyrightText: 2026 TiaC Systems
// SPDX-License-Identifier: Apache-2.0
// Open a page in Chromium through its debug protocol, and print what it shows.
// No packages: node has WebSocket. Use:
//   node browser.mjs <chromium> <address> <width> <light|dark> [screenshot.png] [nojs|<blocked>]
// STEPS: a JSON list, done one after the other after the page is shown. A text is an
// expression, and its value goes to `steps` of the output. {"move": <expression>} moves the
// mouse to the [x, y] of the expression, {"click": <expression>} also clicks there, and
// {"key": "Enter"} presses a key.
// NOW: the time at which the page opens, for the page. Without it, the time of the computer.
import { spawn } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";

const [browser, address, width, scheme, picture, without] = process.argv.slice(2);
const profile = mkdtempSync(join(tmpdir(), "cidashboard-"));
const flags = ["--headless=new", "--remote-debugging-port=0", `--user-data-dir=${profile}`,
  "--no-first-run", "--disable-gpu", "--disable-background-networking", "--hide-scrollbars"];
if (process.env.CI) flags.push("--no-sandbox");
// A group of its own, so that all processes of Chromium can be stopped.
const chromium = spawn(browser, [...flags, "about:blank"], { stdio: "ignore", detached: true });

async function main() {
  let port;
  for (let i = 0; i < 200 && !port; i++) {
    await sleep(100);
    try {
      port = readFileSync(join(profile, "DevToolsActivePort"), "utf8").split("\n")[0];
    } catch { /* not there yet */ }
  }
  const targets = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
  const socket = new WebSocket(targets.find((t) => t.type === "page").webSocketDebuggerUrl);
  await new Promise((done, fail) => { socket.onopen = done; socket.onerror = fail; });
  let id = 0;
  const waiting = new Map();
  const errors = [];
  const requests = [];
  socket.onmessage = (event) => {
    const message = JSON.parse(event.data);
    if (message.id) waiting.get(message.id)(message);
    const p = message.params;
    if (message.method === "Runtime.exceptionThrown") errors.push(p.exceptionDetails.text);
    if (message.method === "Runtime.consoleAPICalled" && ["error", "warning"].includes(p.type)) {
      errors.push(p.args.map((a) => a.value ?? a.description).join(" "));
    }
    // Also what the Content-Security-Policy refuses, and files that are not there.
    if (message.method === "Log.entryAdded" && ["error", "warning"].includes(p.entry.level)) {
      errors.push(`${p.entry.text} ${p.entry.url ?? ""}`);
    }
    if (message.method === "Network.requestWillBeSent") requests.push(p.request.url);
  };
  const send = (method, params = {}) => new Promise((done, fail) => {
    waiting.set(++id, (m) => (m.error ? fail(new Error(m.error.message)) : done(m.result)));
    socket.send(JSON.stringify({ id, method, params }));
  });
  const run = async (expression) =>
    (await send("Runtime.evaluate", { expression, returnByValue: true })).result.value;

  for (const domain of ["Page", "Runtime", "Log", "Network"]) await send(`${domain}.enable`);
  const size = { width: Number(width), height: 900, deviceScaleFactor: 1, mobile: Number(width) < 600 };
  await send("Emulation.setDeviceMetricsOverride", size);
  await send("Emulation.setEmulatedMedia", { features: [{ name: "prefers-color-scheme", value: scheme }] });
  if (process.env.NOW) {
    const ahead = Date.parse(process.env.NOW) - Date.now();
    await send("Page.addScriptToEvaluateOnNewDocument", {
      source: `{ const real = Date.now; Date.now = () => real() + ${ahead}; }`,
    });
  }
  if (without === "nojs") await send("Emulation.setScriptExecutionDisabled", { value: true });
  else if (without) await send("Network.setBlockedURLs", { urls: [`*${without}`] });
  await send("Page.navigate", { url: address });
  for (let i = 0; i < 100; i++) {
    await sleep(100);
    if (await run("!!document.querySelector('main[data-ready]')")) break;
  }
  await sleep(500);
  const press = async (key, code) => {
    const text = key === "Enter" ? "\r" : undefined;
    for (const type of ["keyDown", "keyUp"]) {
      await send("Input.dispatchKeyEvent", { type, key, code: key, windowsVirtualKeyCode: code, text });
    }
  };
  const steps = [];
  for (const step of JSON.parse(process.env.STEPS || "[]")) {
    if (step.key) await press(step.key, { Tab: 9, Enter: 13, " ": 32 }[step.key]);
    const expression = step.move ?? step.click ?? (typeof step === "string" ? step : "null");
    const done = await send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
    if (done.exceptionDetails) errors.push(`step: ${done.exceptionDetails.exception?.description}`);
    const value = done.result.value ?? null;
    if (step.move || step.click) {
      const mouse = { x: value[0], y: value[1], button: "left", clickCount: 1 };
      await send("Input.dispatchMouseEvent", { ...mouse, button: "none", type: "mouseMoved" });
      if (step.click) for (const type of ["mousePressed", "mouseReleased"]) await send("Input.dispatchMouseEvent", { ...mouse, type });
    }
    steps.push(value);
    await sleep(300);
  }
  const shown = await run(`({
    title: document.title,
    text: document.body.innerText,
    // Also what is behind a closed part.
    all: document.querySelector("main").textContent,
    alerts: [...document.querySelectorAll(".alert")].map((a) => a.textContent),
    menu: [...document.querySelectorAll(".menu a")].map((a) => ({
      text: a.textContent, href: a.getAttribute("href"), current: a.getAttribute("aria-current"),
    })),
    // The overview: for each project the text of its cells and its boxes.
    projects: [...document.querySelectorAll("tr[data-project]")].map((r) => ({
      name: r.dataset.project,
      cells: [...r.children].map((cell) => cell.textContent),
      days: [...r.querySelectorAll(".strip li")].map((b) => ({ class: b.className, text: b.title })),
    })),
    rows: [...document.querySelectorAll(".strip")].map(
      (s) => new Set([...s.children].map((b) => b.offsetTop)).size),
    badges: [...document.querySelectorAll(".badge")].map((b) => ({
      class: b.className, text: b.textContent, color: getComputedStyle(b).color, background: getComputedStyle(b).backgroundColor,
    })),
    tiles: [...document.querySelectorAll(".tile")].map((t) => [...t.children].map((c) => c.textContent)),
    canvases: [...document.querySelectorAll("canvas")].filter((c) => c.width > 0).length,
    injected: document.querySelectorAll("img, main script, main iframe").length,
    overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
    links: [...document.querySelectorAll("a[href]")].map((a) => a.getAttribute("href")),
    rels: [...document.querySelectorAll('a[href^="http"]')].map((a) => a.rel),
  })`);
  // Press Tab and note what gets the focus.
  shown.focus = [];
  for (let i = 0; i < 12; i++) {
    await press("Tab", 9);
    shown.focus.push(await run(
      "document.activeElement.tagName + ' ' + getComputedStyle(document.activeElement).outlineStyle"));
  }
  if (picture) {
    await run("document.activeElement.blur(); window.scrollTo(0, 0)");
    const height = await run("document.documentElement.scrollHeight");
    await send("Emulation.setDeviceMetricsOverride", { ...size, height });
    await sleep(500);
    const shot = await send("Page.captureScreenshot", { format: "png" });
    writeFileSync(picture, Buffer.from(shot.data, "base64"));
  }
  socket.close();
  console.log(JSON.stringify({ ...shown, steps, errors, requests }));
}

try {
  await main();
} finally {
  const gone = new Promise((done) => chromium.once("exit", done));
  process.kill(-chromium.pid, "SIGKILL");
  await gone;
  try {
    rmSync(profile, { recursive: true, force: true, maxRetries: 10, retryDelay: 100 });
  } catch (fault) {
    console.error(`the profile ${profile} stays: ${fault.code}`);
  }
}
