// Every tooltip of every screen: rest the mouse on it, leave, and nothing may be left on the screen.
// node tooltips.mjs <app url> <project path> [picture dir]: the project is opened when it is not; one page per screen, side by side
// (a screen with many places is split over several pages, as many at a time as there are cores; PER places of each look).
// Each place is tried twice: a fast leave over the edge of the map frame, and one of wheel, press, Esc, redraw, slow leave in turn.
import { chromium } from "playwright";
import { mkdirSync } from "node:fs";
import { availableParallelism } from "node:os";

const [url, path, shots] = process.argv.slice(2), PER = +process.env.PER || 1, MAX = 12, sleep = (ms) => new Promise((r) => setTimeout(r, ms));
if (shots) mkdirSync(shots, { recursive: true });
const post = (route, body) => fetch(url + route, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).then((r) => r.json());
const browser = await chromium.launch(process.env.CHROME ? { executablePath: process.env.CHROME } : {});
await post("api/changelog", {}); await post("api/open", { path });  // What's new does not lie over the page
const slow = { ms: 0, what: "" }, total = { places: 0, tried: 0, left: 0, native: 0, silent: 0, missed: 0 }, bad = [], errors = [], ways = {};
const frameOf = (page) => page.frames().find((f) => f.url().includes("/map?"));

async function load(home) {
  const page = await browser.newPage({ viewport: { width: 1360, height: 850 } });
  page.on("pageerror", (e) => errors.push(String(e))); page.setDefaultTimeout(30000);
  await page.goto(url); if (home) { await sleep(1200); return page; }
  for (let i = 0; i < 300 && !(await frameOf(page)?.evaluate(() => !!window.lgsSse && !!document.querySelector("#diagram svg .node")).catch(() => false)); i++) await sleep(100);
  await sleep(400); return page;
}
// the places of a document: up to PER of each look (kind, tag, class, section)
const collect = ([per, within]) => {
  const seen = {}, out = [], anchors = "[title]:not([title='']):not(iframe):not(link), [data-tip], [data-term], .erow, #v-map svg .node, .nrow2:not(.open) > .nfh";
  const all = [...document.querySelectorAll(anchors), ...[...document.querySelectorAll("svg title")].map((t) => t.parentElement)];
  for (const e of all) {
    if (e.closest("#ntip, .vexp, .dtip, [inert]") || (within && !e.closest(within))) continue;
    const kind = e.matches("[data-term]") ? "value tag" : e.matches("[data-tip]") ? "data-tip" : e.matches(".erow") ? "cut row" : e.matches(".node") ? "map node" : e.matches(".nfh") ? "folded row" : e.querySelector(":scope > title") ? "svg title" : "title";
    if (kind === "cut row" && !(typeof cutTip === "function" && cutTip(e))) continue;
    if (kind === "map node" && !FLOW.nodes[e.dataset.nid]?.name) continue;
    e.scrollIntoViewIfNeeded?.(false);
    const r = e.getBoundingClientRect(), at = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
    if (r.width < 4 || r.height < 4 || !e.contains(at)) continue;
    let own = at; while (own !== e && !own.matches(anchors) && !own.querySelector(":scope > title")) own = own.parentElement;
    if (own !== e) continue;  // something inside it speaks there
    const key = [kind, e.tagName, (e.getAttribute("class") || "").split(/\s+/).slice(0, 2).join("."), e.closest("section[id], [id]:not(svg [id])")?.id].join(" ");
    if ((seen[key] = (seen[key] || 0) + 1) <= per) out.push({ e, kind, key });
  }
  if (!window.__ev) { window.__ev = []; for (const t of ["wheel", "scroll", "pointerdown", "pointerover", "keydown"]) addEventListener(t, (e) => __ev.push(`${t}@${Math.round(performance.now())}`), true); }
  window.__pl = out; return out.map((o) => [o.kind, o.key]);
};
const shown = (page) => Promise.all(page.frames().map((f) => f.evaluate(() => [...document.querySelectorAll(".dtip, #ntip, .vexp, .nrow2:not(.open) > .nbody")].filter((e) => { const s = getComputedStyle(e); return s.display !== "none" && s.visibility !== "hidden" && e.getClientRects().length; }).map((e) => e.className)).catch(() => []))).then((a) => a.flat());
const WAYS = {
  async wheel(page) { await page.mouse.wheel(0, 40); },
  async press(page) { await page.mouse.down(); },
  async Esc(page, f) { await f.locator("body").evaluate((b) => b.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }))); },
  async redraw(page, f, i) { await f.evaluate((k) => { const o = __pl[k], i = o.e.closest(".nrow2") || o.e, c = i.cloneNode(true); c.classList.remove("peek"); i.replaceWith(c); o.e = c.matches(".nrow2") ? c.firstElementChild : c; }, i); },
  async "slow leave"(page, f, i, p, q) { await page.mouse.move(p.x, p.y > 425 ? p.y - 60 : p.y + 60, { steps: 12 }); await page.mouse.move(q.x, q.y, { steps: 12 }); },
};
async function run(name, page, f, shell, part, within) {
  const list = await f.evaluate(collect, [PER, within]), mapbox = shell ? null : await page.locator("#map").boundingBox();
  // a quiet spot in the other document: nothing there has a tooltip
  const quiet = shell && frameOf(page) ? { x: 500, y: 845 } : await page.evaluate(() => { for (let y = 20; y < 850; y += 60) for (let x = 200; x < 1300; x += 12) { let n = document.elementFromPoint(x, y), ok = n && n.localName !== "iframe"; for (let m = n; m; m = m.parentElement) if (m.hasAttribute("title") || m.querySelector(":scope > title")) ok = false; if (ok) return { x, y }; } return { x: 1, y: 1 }; });
  const parts = Math.ceil(list.length / MAX);
  for (let i = part; i < list.length; i += parts) {
    const [kind, key] = list[i], turn = Object.keys(WAYS)[i % 5]; let first = true; total.places++;
    for (const way of ["fast leave", turn]) {
      await page.mouse.move(quiet.x, quiet.y); await sleep(260);
      const r = await f.evaluate((k) => { const e = __pl[k].e; if (!e.isConnected) return null; e.scrollIntoViewIfNeeded?.(false); const r = e.getBoundingClientRect(), x = r.x + r.width / 2, y = r.y + r.height / 2; return e.contains(document.elementFromPoint(x, y)) ? { x, y } : null; }, i);
      if (!r) continue;
      const p = { x: r.x + (mapbox?.x || 0), y: r.y + (mapbox?.y || 0) };
      await sleep(60); await page.mouse.move(p.x + 1, p.y + 1); await page.mouse.move(p.x, p.y);
      let on = []; for (let k = 0; k < 60 && !on.length; k++) { await sleep(50); on = await shown(page); }
      const native = await f.evaluate((k) => { if (!__pl[k].e.matches(":hover")) return null; for (let n = __pl[k].e; n?.getAttribute; n = n.parentElement) if (n.getAttribute("title") || n.querySelector(":scope > title")?.textContent) return true; return false; }, i);
      if (native === null && !on.length) { if (first) { total.missed++; console.log(`${name}: ${key}: the page moved it away, not tried`); } first = false; continue; }
      if (native && first) { total.native++; bad.push(`${name}: ${key}: the browser's own tooltip, no page can close it`); }
      if (!on.length) { if (!native && first) { total.silent++; bad.push(`${name}: ${key}: says nothing`); } first = false; continue; }
      if (on.length > 1) bad.push(`${name}: ${key}: ${on.length} at once (${on})`);
      if (shots && first && i < 2) await page.screenshot({ path: `${shots}/${name.replace(/\W+/g, "-")}-${i}.png` });
      first = false; total.tried++; const w = ways[way] ??= [0, 0]; w[0]++;
      if (way === "fast leave") await page.mouse.move(quiet.x, quiet.y); else await WAYS[way](page, f, i, p, quiet);
      const t = Date.now(); await sleep(260); let rest = await shown(page);  // 220 ms: the longest grace of a pop-up people move into
      while (rest.length && Date.now() - t < 2500) { await sleep(60); rest = await shown(page); }  // a loaded machine delivers an event late; what is stuck stays
      if (rest.length) { total.left++; w[1]++; bad.push(`${name}: ${key}: left after ${way} (${rest}); events seen: ${await f.evaluate(() => __ev.slice(-4).join(" "))}`); } else if (Date.now() - t > slow.ms) Object.assign(slow, { ms: Date.now() - t, what: `${name}: ${key} after ${way}` });
      if (way === "press") { await page.mouse.move(quiet.x, quiet.y); await page.mouse.up(); }
    }
  }
  return list.length;
}
const NODE = () => { const g = M.graphs[0], n = g.nodes.find((x) => x.events?.length) || g.nodes[0]; go({ tab: "map", graph: g.id, node: n.name }); };
const first = await load(), tabs = await frameOf(first).evaluate(() => [...document.querySelectorAll("[data-nav]")].map((e) => e.dataset.nav).filter((t) => t !== "settings" && t !== "ask"));
const SCREENS = [["app bar", null, true], ["chat", null, true], ["node panel", NODE, false, null, "#rp"], ...tabs.map((t) => [t, (x) => go({ tab: x }), false, t, t === "map" ? "" : `#v-${t}`]), ["SSE response", () => { const k = [...lgsSse.BY.keys()][0]; if (k) lgsSse.open(k); }, false, null, ".sx"]];
await first.close();
const t0 = Date.now(), more = [], line = []; let free = Math.max(3, availableParallelism());  // pages at a time
const turn = async () => { while (!free) await new Promise((r) => line.push(r)); free--; };
const visit = async (screen, part) => {
  const [name, set, shell, arg, within] = screen; await turn();
  let page;
  try {
    page = await load(name === "home");
    if (name === "home") { await page.click("#home-btn"); await sleep(900); } if (name === "chat") { await page.evaluate(() => lgsChat.toggle()); await sleep(600); }
    if (set) { await frameOf(page).evaluate(set, arg); await sleep(name === "versions" ? 2500 : 900); }
    const f = shell ? page.mainFrame() : frameOf(page), n = part ? 0 : await f.evaluate(collect, [PER, within]).then((l) => l.length);
    if (n) console.log(`${name}: ${n} places`);
    for (let k = 1; k < Math.ceil(n / MAX); k++) more.push(visit(screen, k));
    await run(name, page, f, shell, part, within);
  } catch (e) { errors.push(`${name}: ${e}`); }
  await page?.close(); free++; line.shift()?.();
};
await Promise.all(SCREENS.map((s) => visit(s, 0))); await Promise.all(more);
await visit(["home", null, true], 0);  // the start page closes the project in every window: last
await browser.close();
for (const b of bad) console.log("  ", b);
console.log(`the slowest to go: ${slow.ms} ms, ${slow.what}`);
console.log(`${Object.entries(ways).map(([w, [n, l]]) => `${w} ${n}, left ${l}`).join("; ")}`);
console.log(`places ${total.places}, tries ${total.tried}, left on screen ${total.left}, native ${total.native}, silent ${total.silent}, not tried ${total.missed}, script errors ${errors.length} ${errors.slice(0, 5).join(" | ")} · ${Math.round((Date.now() - t0) / 1000)} s`);
const ok = total.places > 40 && total.missed < total.places / 20 && !bad.length && !errors.length; console.log(ok ? "PASS tooltips" : "FAIL tooltips"); process.exit(ok ? 0 : 1);
