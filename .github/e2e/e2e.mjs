// node e2e.mjs <app url> <outdir> <project>...: the lgs app in headless Chromium with every non-local request blocked.
// Per project: open it, wait for the map, visit every menu, the bell, the chat; for the first one also import and
// play a trace from a file. Writes <outdir>/summary.json and one PNG per step; exits 1 on any page error.
import { chromium } from "playwright";
import fs from "node:fs";
import path from "node:path";
import net from "node:net";
const [URL_, out, ...projects] = process.argv.slice(2);
fs.mkdirSync(out, { recursive: true });
const post = (p, b) => fetch(URL_ + p, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(b) }).then((r) => r.json());
const get = (p) => fetch(URL_ + p).then((r) => r.json());
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const summary = { os: process.platform, steps: [], external: [], errors: [] };
const step = (name, ok, info = "") => { summary.steps.push({ name, ok, info: String(info).slice(0, 300) }); console.log(ok ? "PASS" : "FAIL", name, info ? `· ${String(info).slice(0, 160)}` : ""); };
const b = await chromium.launch(process.env.LGS_E2E_CHROME ? { executablePath: process.env.LGS_E2E_CHROME } : {});
const ctx = await b.newContext({ viewport: { width: 1440, height: 900 } });
await ctx.route("**/*", (r) => { const u = r.request().url(); if (/^(data:|blob:|http:\/\/(127\.0\.0\.1|localhost))/.test(u)) return r.continue(); summary.external.push(u); return r.abort(); });
const p = await ctx.newPage();
p.on("pageerror", (e) => summary.errors.push(String(e)));
p.on("console", (m) => { if (m.type() === "error" && !/Failed to load resource/.test(m.text())) summary.errors.push("console: " + m.text().slice(0, 200)); });
const shot = (n) => p.screenshot({ path: path.join(out, `${n}.png`) });
const frame = () => p.frames().find((f) => f.url().includes("/map"));

let t0 = Date.now();
await p.goto(URL_); await sleep(1500); if (!(await p.locator("#drop").count())) { await p.click("#home-btn").catch(() => {}); await sleep(1000); } await shot("00-home");
step("home", await p.locator("#drop, .drop").count() > 0, `${Date.now() - t0} ms`);
// a page load plus a poll opens 15+ connections at once; Windows refuses what the accept queue cannot hold
{
  const port = +new URL(URL_).port, refused = {}; let n = 0;
  for (let k = 0; k < 20; k++) await Promise.all(Array.from({ length: 40 }, () => new Promise((done) => {
    n++; const c = net.connect(port, "127.0.0.1", () => c.end(`GET /api/ping HTTP/1.1\r\nHost: 127.0.0.1:${port}\r\n\r\n`));
    c.resume(); c.on("close", done); c.on("error", (e) => { refused[e.code] = (refused[e.code] || 0) + 1; }); })));
  step("40 connections at once", !Object.keys(refused).length, `${n} opened, failed ${JSON.stringify(refused)}`);
}
for (const [i, proj] of projects.entries()) {
  const name = path.basename(proj);
  t0 = Date.now();
  const o = await post("api/open", { path: proj });
  let st = {};
  for (let k = 0; k < 600; k++) { await sleep(500); st = await get("api/state"); if (st.current?.path && !(st.job && st.job.running) && (st.current.last_build || k > 20)) break; }
  step(`${name}: open`, !!o.ok && !st.current?.error, `${Date.now() - t0} ms ${JSON.stringify(st.current?.last_build || o).slice(0, 200)}`);
  await p.goto(URL_); let ready = false;
  for (let k = 0; k < 60 && !ready; k++) { await sleep(500); ready = !!(frame() && await frame().locator("#diagram svg .node").count().catch(() => 0)); }
  await shot(`${i + 1}-${name}-map`); step(`${name}: map drawn`, ready);
  if (!ready) continue;
  for (const tab of ["state", "parts", "entry", "refactor", "infra", "versions", "code"]) {
    const has = await frame().evaluate((t) => !!document.querySelector(`[data-nav="${t}"]`) || ["state", "parts", "entry"].includes(t), tab);
    if (!has) { step(`${name}: ${tab}`, true, "menu not shown for this map"); continue; }
    await frame().evaluate((t) => go({ tab: t }), tab); await sleep(tab === "versions" ? 3000 : 1000);
    const txt = await frame().evaluate((t) => (document.getElementById(`v-${t}`)?.innerText || "").length, tab);
    await shot(`${i + 1}-${name}-${tab}`); step(`${name}: ${tab}`, txt > 20, `${txt} chars`);
    if (tab === "versions" && await frame().locator("[data-cper]").count()) {  // the filter's git-only path (no remote, no network)
      await frame().selectOption("[data-cper]", "all");
      let sum = ""; for (let k = 0; k < 40 && !/건/.test(sum); k++) { await sleep(500); sum = await frame().locator("#cSum").innerText(); }
      await shot(`${i + 1}-${name}-versions-filter`); step(`${name}: versions filter (전체 기간)`, /전체 기간/.test(sum) && /\d+건/.test(sum), sum.replace(/\s+/g, " "));
      await frame().click("[data-cclear]").catch(() => {}); await sleep(800);
      await frame().click('[data-cc="1"]'); sum = "";
      for (let k = 0; k < 40 && !/모든 커밋.*\d+개/.test(sum); k++) { await sleep(500); sum = await frame().locator("#cSum").innerText(); }
      step(`${name}: versions 모든 커밋`, /모든 커밋/.test(sum), sum.replace(/\s+/g, " "));
      await frame().click('[data-cc=""]'); await sleep(800);
      // the old Changes link lands here
      const legacy = await frame().evaluate(() => { go({ tab: "map" }); go({ tab: "changes" }); return S.tab; });
      step(`${name}: #tab=changes → versions`, legacy === "versions", legacy);
    }
  }
  if (await frame().evaluate(() => !!window.lgsCode)) {  // Code: open the first node's file at its line
    const want = await frame().evaluate(() => { const n = M.graphs.flatMap((g) => g.nodes).find((x) => x.func?.file && x.func.project !== false); if (n) lgsCode.open(n.func.file, n.func.line); return n ? n.func : null; });
    let hl = false; for (let k = 0; k < 20 && want && !hl; k++) { await sleep(300); hl = await frame().evaluate((l) => !!document.querySelector(`#cdL${l}.hl`), want.line); }
    await shot(`${i + 1}-${name}-code-file`); step(`${name}: code file:line`, !want || hl, want ? `${want.file}:${want.line}` : "no project node");
  }
  await frame().evaluate(() => go({ tab: "map" })); await sleep(800);
  if (await frame().evaluate(() => !!window.lgsCode)) {  // node panel: a row opens its own line beside the panel
    const node = await frame().evaluate(() => { const n = G[S.graph].nodes.find((x) => Object.keys(x.read_sites || {}).length && Object.keys(x.write_sites || {}).length); if (n) lgsClick(mid(n.name)); return n?.name; });
    let bad = [], n = 0;
    if (node) { await sleep(500); const rows = frame().locator("#detail .erow.fld.jump"); n = await rows.count();
      for (let k = 0; k < n; k++) { await rows.nth(k).locator(".enm").click(); await sleep(k ? 300 : 1500);
        const r = await rows.nth(k).evaluate((x) => [x.querySelector(".ef").textContent.replace(/"/g, ""), document.querySelector("#cdDock #cdRows .hl .x")?.textContent || ""]); if (!r[1].includes(r[0])) bad.push(r.join(" @ ")); } }
    await shot(`${i + 1}-${name}-row-code`); step(`${name}: node panel rows → code`, !node || (n > 1 && !bad.length), node ? `${node} ${n} rows ${bad.join("; ")}` : "no node with positions");
    if (node) {  // right-click a row › AI에게 질문하기: a chip in the chat, nothing sent; the same row's menu still comments
      await frame().locator("#detail .erow.fld").first().click({ button: "right" }); await sleep(300);
      const m = await frame().evaluate(() => [...document.querySelectorAll("#cmMenu.on button")].map((x) => x.dataset.cm).join()); await p.keyboard.press("a"); await sleep(600);
      const c = await p.evaluate(() => [document.querySelector("#catt b")?.textContent, lgsChat.busy()]); await shot(`${i + 1}-${name}-ask-menu`);
      step(`${name}: right-click → ask`, m.startsWith("m-comment,m-ask") && !!c[0]?.startsWith(node) && !c[1], `${m} ${c}`);
      await p.evaluate(() => { document.querySelector("#catt .cchip")?.click(); lgsChat.toggle(); }); await sleep(300); await frame().locator("#detailHead").click(); }
    await p.keyboard.press("Escape"); await sleep(300);
  }
  {  // value tags: resting on one in State opens its card, Escape closes the card and nothing else
    await frame().evaluate(() => go({ tab: "state" })); await sleep(500);
    const t = frame().locator("#v-state [data-term]").first(), has = await t.count();
    if (has) { await t.hover(); await sleep(600); }
    const c = has ? await frame().evaluate(() => [document.querySelector("#vexp.on .vtag")?.textContent, document.querySelector("#vexp p")?.textContent]) : [];
    await shot(`${i + 1}-${name}-value-tags`); await p.keyboard.press("Escape"); await sleep(200);
    step(`${name}: a tag explains itself`, !has || (!!c[0] && !!c[1] && await frame().evaluate(() => !document.querySelector("#vexp.on") && S.tab === "state")), has ? c.join(": ") : "no tags in this map");
    await p.mouse.move(3, 3); await frame().evaluate(() => go({ tab: "map" })); await sleep(500);
  }
  {  // the field finder: every code button of the first state field with a write and a declaration opens a line that holds its name
    const it = await frame().evaluate(() => { const x = finder().fields.find((i) => i.kind === "state" && i.defs[0].at && i.sites.some((s) => s.role === "w" && s.at)); return x ? { id: x.id, name: x.name } : null; });
    let bad = [], n = 0;
    if (it) { await frame().fill("#q", it.name); await frame().press("#q", "Enter"); await sleep(800);
      const bs = frame().locator(".fp .fcode:visible"); n = await bs.count();
      for (let k = 0; k < n; k++) { await bs.nth(k).click(); await sleep(k ? 400 : 1500);
        const x = await frame().evaluate(() => document.querySelector("#cdDock #cdRows .hl .x")?.textContent || ""); if (!x.includes(it.name)) bad.push(x.trim()); } }
    await shot(`${i + 1}-${name}-field`); step(`${name}: field finder → code`, !it || (n > 1 && !bad.length), it ? `${it.name} ${n} buttons ${bad.join("; ")}` : "no state field with positions");
    await p.keyboard.press("Escape"); await p.keyboard.press("Escape"); await sleep(300);
  }
  // the notification center: always in the top bar; sections only when they have entries
  await p.click("#nBell"); await sleep(800); await shot(`${i + 1}-${name}-bell`);
  const nc = await p.evaluate(() => ({ on: !!document.querySelector("#nPop.on"), secs: [...document.querySelectorAll("#nPop .nsec")].map((s) => s.dataset.sec), n: lgsNotify.items().length }));
  step(`${name}: bell`, nc.on, JSON.stringify(nc)); await p.keyboard.press("Escape");
  const banner = await frame().evaluate(() => !!document.querySelector("#staticBanner:not([hidden])"));
  step(`${name}: no static banner in the app`, !banner);
  const chat = await p.evaluate(() => { if (!window.lgsChat) return null; lgsChat.toggle(); return true; });
  if (chat) { await sleep(1500); await shot(`${i + 1}-${name}-chat`); const t = await p.evaluate(() => document.querySelector("#chat")?.innerText || ""); step(`${name}: chat opens`, t.length > 10, t.replace(/\s+/g, " ").slice(0, 120)); await p.evaluate(() => lgsChat.toggle()); }
  if (i === 0) {  // the run screen: off by default, says what it does before it is switched on, and starts nothing
    await p.click("#b-run"); let fr = null;
    for (let k = 0; k < 60 && !fr; k++) { await sleep(500); fr = p.frames().find((f) => /\/map\?.*run=1/.test(f.url())); }
    const on = fr && await fr.waitForSelector("#rxOn", { timeout: 20000 }).catch(() => null); await sleep(800); await shot("run-off");
    const t = on ? await fr.locator("#detail").innerText() : ""; step("run screen: off until switched on", /비용/.test(t) && /데이터가 바뀔/.test(t) && await fr.locator("#rxGo").isDisabled(), t.slice(0, 80));
    if (on) { await fr.click("[data-rx=close]"); await sleep(2500); }
  }
  if (i === 0) {  // trace replay from a file
    const tf = path.resolve(process.env.LGS_E2E_TRACE || "examples/traces/refund-two-bookings.json");
    const r = await post("api/trace/import", { path: proj, file: tf });
    step("trace import (file)", !!r.ok, JSON.stringify(r).slice(0, 160));
    if (r.ok) {
      await p.click("#b-trace"); await sleep(800); await p.click(`.tr-row[data-sel="${r.trace.id}"]`); await sleep(300); await p.click("[data-tr=play]");
      let fr = null; for (let k = 0; k < 120 && !fr; k++) { await sleep(500); fr = p.frames().find((f) => /\/map\?.*trace=/.test(f.url())); }
      await sleep(2500);
      if (fr) { await fr.click("#topTitle").catch(() => {}); for (let k = 0; k < 3; k++) { await p.keyboard.press("ArrowRight"); await sleep(400); } }
      await shot("trace-replay"); step("trace replay", !!fr);
    }
  }
}
summary.external = [...new Set(summary.external)];
step("no external request", summary.external.length === 0, summary.external.slice(0, 5).join(" "));
step("no page error", summary.errors.length === 0, summary.errors.slice(0, 3).join(" | "));
fs.writeFileSync(path.join(out, "summary.json"), JSON.stringify(summary, null, 1));
await b.close();
process.exit(summary.steps.every((s) => s.ok) ? 0 : 1);
