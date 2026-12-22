// S2-25..S2-30 own check: drives the dashboard in headless Chrome over the DevTools protocol.
//
//   node checks/dashboard_probe.mjs --base http://127.0.0.1:8080 --chrome "<path to chrome>" --out <dir>
//
// Node 22+ only (global fetch and WebSocket), no packages. RESETS the service.
// Seeds a mixed-ecosystem fleet (more than 50 open exposures; nothing in crane),
// then in the browser:
//   S2-25  GET /dashboard is 200 text/html with no token; every request the page
//          makes (network log) goes to the service origin.
//   S2-26  every data-testid, its element type, the select's five option values.
//   S2-29  before open no summary-*/exposure-* element is visible; team, feed,
//          unknown and empty tokens show dashboard-error with a message and no
//          fleet; the ops token then hides the error and shows the fleet.
//   S2-27/28  summary and rows equal GET /summary and GET /exposures?limit=50
//          [&ecosystem=] cell by cell, for every filter; after writes, refresh
//          shows the new values and keeps the token and the filter.
//   S2-30  screenshots at 1280 and 390 px: before-open, loading, error, loaded, empty.
import { spawn } from "node:child_process";
import { mkdirSync, mkdtempSync, writeFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const arg = (k, d) => { const i = process.argv.indexOf(k); return i > 0 ? process.argv[i + 1] : d; };
const BASE = arg("--base", "http://127.0.0.1:8080");
const CHROME = arg("--chrome", "C:/Program Files/Google/Chrome/Application/chrome.exe");
const OUT = arg("--out", "dashboard-shots");
const PORT = Number(arg("--cdp-port", "9333"));
const ORIGIN = new URL(BASE).origin;
const fails = [];
let passes = 0;
const check = (name, ok, detail = "") => {
  if (ok) { passes++; console.log("ok   " + name); }
  else { fails.push(name); console.log("FAIL " + name + "  " + String(typeof detail === "string" ? detail : JSON.stringify(detail)).slice(0, 400)); }
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const OPS = "tok-ops", FEED = "tok-feed", SCAN = "tok-scan", TEAM = "tok-t1";
async function api(method, path, body, token, key) {
  const h = {};
  if (token) h.Authorization = "Bearer " + token;
  if (key) h["Idempotency-Key"] = key;
  const r = await fetch(BASE + path, { method, headers: h, body: body === undefined ? undefined : JSON.stringify(body) });
  const t = await r.text();
  return { status: r.status, type: r.headers.get("content-type"), text: t, json: (() => { try { return JSON.parse(t); } catch { return null; } })() };
}
let nk = 0;
const post = (path, body, token) => api("POST", path, body, token, "dp-" + (++nk));

async function seed() {
  const deps = [];
  for (let i = 0; i < 14; i++) deps.push({ deployment_id: `dep-${String(i).padStart(2, "0")}`, team_id: i % 2 ? "t2" : "t1",
    criticality: (i % 5) + 1, windows: [i % 7, (i + 3) % 7] });
  let r = await api("POST", "/_test/reset", { teams: [{ team_id: "t1", token: TEAM }, { team_id: "t2", token: "tok-t2" }],
    deployments: deps, feed_token: FEED, scanner_token: SCAN, ops_token: OPS });
  if (r.status !== 204) throw new Error("reset " + r.status + r.text);
  const pk = [["plain", "libz", ["1.0.0", "1.1.0", "2.0.0"]], ["wren", "left-pad", ["1.0.0-rc.1", "1.0.0", "1.2.0"]],
    ["heron", "libz", ["1.0", "1.1.post1", "2.0"]], ["crane", "openssl", ["1.0-1", "1.0-2", "1.1"]]];
  for (const [e, p, vs] of pk) for (const v of vs) {
    r = await post("/releases", { ecosystem: e, package: p, version: v, day: 0 }, FEED);
    if (r.status !== 201) throw new Error("release " + r.text);
  }
  const advs = [["A-plain", "plain", "libz", "2.0.0", 90], ["A-wren", "wren", "left-pad", "1.2.0", 40], ["A-heron", "heron", "libz", "2.0", 70]];
  for (const [id, e, p, fixed, sev] of advs) {
    r = await post("/advisories", { advisory_id: id, ecosystem: e, package: p, ranges: [{ introduced: null, fixed }],
      severity: sev, likelihood: 10, day: 1 }, FEED);
    if (r.status !== 201) throw new Error("adv " + r.text);
  }
  for (let i = 0; i < 20; i++) {   // advisories enough for > 50 open exposures
    r = await post("/advisories", { advisory_id: `B${String(i).padStart(2, "0")}`, ecosystem: "plain", package: "libz",
      ranges: [{ introduced: "1.0.0", fixed: "1.1.0" }], severity: 5 + i, likelihood: 1, day: 1 }, FEED);
  }
  for (const d of deps) {
    r = await post(`/deployments/${d.deployment_id}/scans`, { day: 1, packages: [
      { package: "libz", version: "1.0.0" }, { ecosystem: "wren", package: "left-pad", version: "1.0.0-rc.1" },
      { ecosystem: "heron", package: "libz", version: "1.0" }, { ecosystem: "crane", package: "openssl", version: "1.0-1" }] }, SCAN);
    if (r.status !== 200) throw new Error("scan " + r.text);
  }
  await post("/advisories/A-wren/exploited", { day: 2 }, FEED);
  await post("/releases", { package: "libz", version: "2.1.0", day: 40 }, FEED);   // moves the day on: overdue rows
}

// ---- minimal CDP client ----
class CDP {
  constructor(ws) { this.ws = ws; this.id = 0; this.wait = new Map(); this.handlers = []; this.events = [];
    ws.onmessage = (m) => { const o = JSON.parse(m.data);
      if (o.id && this.wait.has(o.id)) { const [res, rej] = this.wait.get(o.id); this.wait.delete(o.id); o.error ? rej(new Error(JSON.stringify(o.error))) : res(o.result); }
      else if (o.method) { this.events.push(o); for (const h of this.handlers) h(o); } }; }
  send(method, params = {}) { const id = ++this.id; this.ws.send(JSON.stringify({ id, method, params }));
    return new Promise((res, rej) => this.wait.set(id, [res, rej])); }
  on(fn) { this.handlers.push(fn); }
  async eval(expr) { const r = await this.send("Runtime.evaluate", { expression: expr, awaitPromise: true, returnByValue: true });
    if (r.exceptionDetails) throw new Error(JSON.stringify(r.exceptionDetails).slice(0, 300)); return r.result.value; }
}

async function launch() {
  const prof = mkdtempSync(join(tmpdir(), "exp-b-chrome-"));
  const proc = spawn(CHROME, ["--headless=new", `--remote-debugging-port=${PORT}`, `--user-data-dir=${prof}`, "--no-first-run",
    "--no-default-browser-check", "--disable-extensions", "--hide-scrollbars", "--force-device-scale-factor=1", "about:blank"], { stdio: "ignore" });
  let tgt;
  for (let i = 0; i < 100 && !tgt; i++) {
    try { const l = await (await fetch(`http://127.0.0.1:${PORT}/json/list`)).json(); tgt = l.find((t) => t.type === "page"); } catch { await sleep(100); }
  }
  if (!tgt) throw new Error("chrome did not start");
  const ws = new WebSocket(tgt.webSocketDebuggerUrl);
  await new Promise((r, j) => { ws.onopen = r; ws.onerror = j; });
  return { cdp: new CDP(ws), proc, prof, ws };
}

const VIS = `(el) => { if (!el) return false; if (el.closest('[hidden]')) return false;
  for (let e = el; e; e = e.parentElement) { const s = getComputedStyle(e); if (s.display === 'none' || s.visibility === 'hidden') return false; }
  return el.getClientRects().length > 0; }`;

async function main() {
  mkdirSync(OUT, { recursive: true });
  await seed();
  const dash = await api("GET", "/dashboard");
  check("S2-25 GET /dashboard 200 text/html without a token", dash.status === 200 && /^text\/html/.test(dash.type || ""), dash.status + " " + dash.type);
  check("S2-25 page names no other host", !/\b(?:https?|wss?|ftp):\/\/|["'(=]\s*\/\/[a-z0-9]/i.test(dash.text) && !/\bsrc\s*=|<link\b|@import/i.test(dash.text));

  const { cdp, proc, prof, ws } = await launch();
  const requests = [];
  cdp.on((e) => { if (e.method === "Network.requestWillBeSent") requests.push(e.params.request.url); });
  await cdp.send("Page.enable"); await cdp.send("Runtime.enable"); await cdp.send("Network.enable");
  await cdp.send("Network.setCacheDisabled", { cacheDisabled: true });

  const loadPage = async (w) => {
    await cdp.send("Emulation.setDeviceMetricsOverride", { width: w, height: w < 600 ? 844 : 900, deviceScaleFactor: 1, mobile: w < 600 });
    const loaded = new Promise((r) => { const f = (e) => { if (e.method === "Page.loadEventFired") r(); }; cdp.on(f); });
    await cdp.send("Page.navigate", { url: BASE + "/dashboard" });
    await loaded; await sleep(150);
  };
  const state = () => cdp.eval("document.body.getAttribute('data-state')");
  const waitState = async (want, ms = 5000) => { const t = Date.now(); let s;
    while (Date.now() - t < ms) { s = await state(); if (want.includes(s)) return s; await sleep(30); } return s; };
  const setToken = (t) => cdp.eval(`(() => { const e = document.querySelector('[data-testid="dashboard-token"]'); e.value = ${JSON.stringify(t)}; e.dispatchEvent(new Event('input', {bubbles:true})); })()`);
  const click = (id) => cdp.eval(`document.querySelector('[data-testid="${id}"]').click()`);
  const choose = (v) => cdp.eval(`(() => { const e = document.querySelector('[data-testid="exposures-ecosystem"]'); e.value = ${JSON.stringify(v)}; e.dispatchEvent(new Event('change', {bubbles:true})); })()`);
  const shot = async (name) => {
    const m = await cdp.send("Page.getLayoutMetrics");
    const h = Math.ceil(Math.max(m.cssContentSize.height, m.cssLayoutViewport.clientHeight));
    const w = m.cssLayoutViewport.clientWidth;
    const r = await cdp.send("Page.captureScreenshot", { format: "png", captureBeyondViewport: true, clip: { x: 0, y: 0, width: w, height: h, scale: 1 } });
    writeFileSync(join(OUT, name + ".png"), Buffer.from(r.data, "base64"));
    console.log("shot " + join(OUT, name + ".png") + ` ${w}x${h}`);
  };
  const anyFleetVisible = () => cdp.eval(`(() => { const vis = ${VIS};
    return [...document.querySelectorAll('[data-testid^="summary-"],[data-testid^="exposure-"]')].some(vis); })()`);
  const view = () => cdp.eval(`(() => { const q = (s) => document.querySelector('[data-testid="' + s + '"]');
    const sum = {}; for (const k of ['day','open-exposures','overdue','exploited-open','risk']) sum[k] = q('summary-' + k).textContent;
    const rows = [...q('exposures').querySelectorAll('tr[data-testid^="exposure-"]')].map((tr) => { const id = tr.getAttribute('data-testid');
      const c = (s) => { const e = tr.querySelector('[data-testid="' + id + s + '"]'); return e ? e.textContent : null; };
      return { id, pkg: c('-package'), ver: c('-version'), due: c('-due'), st: c('-state') }; });
    return { sum, rows, eco: q('exposures-ecosystem').value, token: q('dashboard-token').value }; })()`);
  const expectView = async (eco, label) => {
    const s = (await api("GET", "/summary", undefined, OPS)).json;
    const x = (await api("GET", "/exposures?limit=50" + (eco ? "&ecosystem=" + eco : ""), undefined, OPS)).json;
    const v = await view();
    const sumOk = String(s.day) === v.sum.day && String(s.open_exposures) === v.sum["open-exposures"] && String(s.overdue) === v.sum.overdue
      && String(s.exploited_open) === v.sum["exploited-open"] && String(s.risk) === v.sum.risk && Object.values(v.sum).every((t) => /^(0|[1-9][0-9]*)$/.test(t));
    check(`S2-28 ${label}: summary = GET /summary, plain decimals`, sumOk, { api: s, page: v.sum });
    const want = x.exposures.slice(0, 50).map((e) => ({ id: `exposure-${e.deployment_id}/${e.advisory_id}`, pkg: `${e.ecosystem} ${e.package}`,
      ver: e.version, due: String(e.fix_by), st: e.exploited ? "exploited" : e.overdue ? "overdue" : "open" }));
    check(`S2-28 ${label}: ${want.length} rows = GET /exposures?limit=50${eco ? "&ecosystem=" + eco : ""}, in order, cell by cell`,
      JSON.stringify(want) === JSON.stringify(v.rows), { want: want.slice(0, 2), got: v.rows.slice(0, 2), n: [want.length, v.rows.length] });
    return { x, v };
  };

  for (const w of [1280, 390]) {
    await loadPage(w);
    check(`[${w}] before-open state`, (await state()) === "before-open");
    if (w === 1280) {
      const ids = await cdp.eval(`(() => { const g = (s) => { const e = document.querySelector('[data-testid="' + s + '"]'); return e ? e.tagName + (e.type ? ':' + e.type : '') : null; };
        return { token: g('dashboard-token'), eco: g('exposures-ecosystem'), open: g('dashboard-open'), refresh: g('dashboard-refresh'),
          error: g('dashboard-error'), exposures: g('exposures'), opts: [...document.querySelectorAll('[data-testid="exposures-ecosystem"] option')].map((o) => o.value),
          sums: ['day','open-exposures','overdue','exploited-open','risk'].map((k) => g('summary-' + k)) }; })()`);
      check("S2-26 control element types", ids.token === "INPUT:password" && ids.eco === "SELECT:select-one" && ids.open === "BUTTON:button"
        && ids.refresh === "BUTTON:button" && ids.error && ids.exposures === "TBODY", ids);
      check("S2-26 select has exactly the five option values", JSON.stringify(ids.opts) === JSON.stringify(["", "plain", "wren", "heron", "crane"]), ids.opts);
      check("S2-26 five summary elements", ids.sums.every(Boolean), ids.sums);
      check("S2-29 before open: no summary-*/exposure-* visible", !(await anyFleetVisible()));
      check("S2-29 before open: error hidden", !(await cdp.eval(`(${VIS})(document.querySelector('[data-testid="dashboard-error"]'))`)));
    }
    await shot(`${w}-before-open`);

    for (const [tok, label] of (w === 1280 ? [[TEAM, "team"], [FEED, "feed"], ["nope-not-a-token", "unknown"], ["", "empty"]] : [["nope-not-a-token", "unknown"]])) {
      await setToken(tok); await click("dashboard-open");
      const s = await waitState(["error"]);
      const err = await cdp.eval(`(() => { const e = document.querySelector('[data-testid="dashboard-error"]'); return { vis: (${VIS})(e), text: e.textContent.trim() }; })()`);
      check(`S2-29 [${w}] ${label} token: error visible with a message, no fleet`, s === "error" && err.vis && err.text.length > 0 && !(await anyFleetVisible()), { s, err });
    }
    await shot(`${w}-error`);

    // loading: hold the /summary request in the browser while the screenshot is taken
    await cdp.send("Fetch.enable", { patterns: [{ urlPattern: "*/summary*", requestStage: "Request" }] });
    const paused = new Promise((r) => cdp.on((e) => { if (e.method === "Fetch.requestPaused") r(e.params.requestId); }));
    await setToken(OPS); await click("dashboard-open");
    const rid = await paused;
    check(`S2-30 [${w}] loading state while the read is in flight`, (await waitState(["loading"])) === "loading");
    await shot(`${w}-loading`);
    await cdp.send("Fetch.continueRequest", { requestId: rid });
    await cdp.send("Fetch.disable");
    check(`[${w}] ops token -> loaded`, (await waitState(["loaded"])) === "loaded");
    check(`S2-29 [${w}] ops token: error hidden, fleet visible`, !(await cdp.eval(`(${VIS})(document.querySelector('[data-testid="dashboard-error"]'))`))
      && await cdp.eval(`(${VIS})(document.querySelector('[data-testid="summary-risk"]'))`));
    await expectView("", `[${w}] all`);
    await shot(`${w}-loaded`);

    if (w === 1280) {
      for (const eco of ["plain", "wren", "heron"]) {
        await choose(eco); await sleep(50);
        await waitState(["loaded", "empty"]);
        await expectView(eco, `[${w}] filter ${eco}`);
      }
      // refresh after writes keeps the token and the filter
      await choose("heron"); await waitState(["loaded"]);
      await post("/deployments/dep-03/scans", { day: 41, packages: [{ ecosystem: "heron", package: "libz", version: "2.0" }] }, SCAN);
      await post("/advisories/A-heron/exploited", { day: 41 }, FEED);
      await click("dashboard-refresh");
      await sleep(30);
      await waitState(["loaded", "empty"]);
      const { v } = await expectView("heron", `[${w}] refresh after writes`);
      check("S2-27 refresh keeps the token and the filter", v.eco === "heron" && v.token === OPS, { eco: v.eco });
      check("S2-27 refresh shows the new values (exploited heron rows, dep-03 gone)",
        v.rows.length > 0 && v.rows.every((r) => r.st === "exploited") && !v.rows.some((r) => r.id.startsWith("exposure-dep-03/")), v.rows.slice(0, 3));
    }
    await choose("crane");
    const es = await waitState(["empty"]);
    check(`S2-30 [${w}] empty list state (crane)`, es === "empty" && (await cdp.eval(`document.querySelectorAll('[data-testid="exposures"] tr').length`)) === 0);
    await shot(`${w}-empty`);
  }
  const foreign = requests.filter((u) => !u.startsWith(ORIGIN + "/") && !u.startsWith("data:") && u !== "about:blank");
  check(`S2-25 browser network log: ${requests.length} requests, all to ${ORIGIN}`, foreign.length === 0, foreign);
  writeFileSync(join(OUT, "network-log.txt"), requests.join("\n") + "\n");
  ws.close(); proc.kill(); await sleep(500);
  try { rmSync(prof, { recursive: true, force: true }); } catch {}
  console.log(fails.length ? `FAIL ${fails.length} (${passes} ok)` : `PASS ${passes} checks`);
  process.exit(fails.length ? 1 : 0);
}
main().catch((e) => { console.error(e); process.exit(2); });
