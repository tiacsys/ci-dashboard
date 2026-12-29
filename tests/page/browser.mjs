// SPDX-FileCopyrightText: 2026 TiaC Systems
// SPDX-License-Identifier: Apache-2.0
// Open a page in Chromium through its debug protocol, and print what it shows.
// No packages: node has WebSocket. Use:
//   node browser.mjs <chromium> <address> <width> <light|dark> [screenshot.png] [nojs|<blocked>]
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
  if (without === "nojs") await send("Emulation.setScriptExecutionDisabled", { value: true });
  else if (without) await send("Network.setBlockedURLs", { urls: [`*${without}`] });
  await send("Page.navigate", { url: address });
  for (let i = 0; i < 100; i++) {
    await sleep(100);
    if (await run("!!document.querySelector('.card, [role=alert], footer')")) break;
  }
  await sleep(500);
  const shown = await run(`({
    text: document.body.innerText,
    // Also what is behind a closed part.
    all: document.querySelector("main").textContent,
    cards: [...document.querySelectorAll(".card")].map((c) => c.dataset.project),
    badges: [...document.querySelectorAll(".badge")].map((b) => b.className),
    // For each card: its badges and problems, the text of its boxes and rows.
    shown: [...document.querySelectorAll(".card")].map((c) => ({
      badges: [...c.querySelectorAll(".badge")].map((b) => ({
        text: b.textContent, color: getComputedStyle(b).color, background: getComputedStyle(b).backgroundColor,
      })),
      problems: [...c.querySelectorAll(".problems li")].map((l) => l.textContent),
      days: [...c.querySelectorAll(".strip li")].map((b) => ({ class: b.className, text: b.title })),
      rows: [...c.querySelectorAll("tbody tr")].map((r) => [...r.children].map((cell) => cell.textContent)),
      links: [...c.querySelectorAll("a")].map((a) => ({ text: a.textContent, rel: a.rel, href: a.getAttribute("href") })),
    })),
    boxes: [...document.querySelectorAll(".card .box")].map((b) => b.className),
    rows: [...document.querySelectorAll(".strip")].map(
      (s) => new Set([...s.children].map((b) => b.offsetTop)).size),
    canvases: [...document.querySelectorAll("canvas")].filter((c) => c.width > 0).length,
    // How far a day of a curve is from its box, in pixels.
    apart: [...document.querySelectorAll(".card")].filter((c) => c.querySelector("canvas")).map((c) => {
      const canvas = c.querySelector("canvas");
      const scale = window.Chart.getChart(canvas).scales.x;
      const left = canvas.getBoundingClientRect().left;
      return Math.max(...[...c.querySelectorAll(".box")].map((box, i) => {
        const at = box.getBoundingClientRect();
        return Math.abs(left + scale.getPixelForValue(i) - (at.left + at.right) / 2);
      }));
    }),
    injected: document.querySelectorAll("img, main script, main iframe").length,
    overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
    links: [...document.querySelectorAll("a[href]")].map((a) => a.getAttribute("href")),
  })`);
  // Press Tab and note what gets the focus.
  shown.focus = [];
  for (let i = 0; i < 12; i++) {
    for (const type of ["keyDown", "keyUp"]) {
      await send("Input.dispatchKeyEvent", { type, key: "Tab", code: "Tab", windowsVirtualKeyCode: 9 });
    }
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
  console.log(JSON.stringify({ ...shown, errors, requests }));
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
