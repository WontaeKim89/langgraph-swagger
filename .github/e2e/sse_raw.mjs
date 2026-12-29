// 원문 of the SSE response screen: what is drawn, what a drag selects and what is copied are one text, and it is the text the
// example API really sends. Run by `sse_ai.py screen`: node sse_raw.mjs <app url> <project path> <picture dir> <wire.json>
import { chromium } from "playwright";
import { mkdirSync, readFileSync } from "node:fs";

const [url, path, shots, wire] = process.argv.slice(2), sent = JSON.parse(readFileSync(wire, "utf8"));
mkdirSync(shots, { recursive: true });
let failed = 0;
const step = (name, ok, info = "") => { console.log(ok ? "PASS" : "FAIL", name, ok ? "" : JSON.stringify(info).slice(0, 900)); if (!ok) failed++; };
const post = (route, body) => fetch(url + route, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ path, ...body }) }).then((r) => r.json());

const browser = await chromium.launch(process.env.CHROME ? { executablePath: process.env.CHROME } : {});
await post("api/changelog", {});
const context = await browser.newContext({ viewport: { width: 1360, height: 850 } }), page = await context.newPage(), errors = [];
page.on("pageerror", (e) => errors.push(String(e)));
page.setDefaultTimeout(15000);
await page.goto(url);
const map = () => page.frames().find((f) => f.url().includes("/map?"));
for (let i = 0; i < 150 && !(await map()?.evaluate(() => !!window.lgsSse).catch(() => false)); i++) await page.waitForTimeout(100);
await page.waitForTimeout(500);
const f = map();
await f.evaluate(() => {  // the text that "이 이벤트 복사" hands to the clipboard, and the whole situation's
  window.COPIED = []; Object.defineProperty(navigator, "clipboard", { value: { writeText: async (t) => { COPIED.push(t); } } });
  lgsSse.open([...lgsSse.BY.keys()][0]);
});

// every event of the situation on screen: [number, drawn, selected, copied, expected], and the text with holes for made-up values
const read = () => f.evaluate(async () => {
  document.querySelector("[data-cut][aria-expanded=false]")?.click();
  const out = [], c = [...lgsSse.BY.values()][0].response.cases.find((x) => x.id === lgsSse.sit());
  for (const row of document.querySelectorAll("[data-evr]")) {
    const i = +row.dataset.evr, el = document.querySelector(`[data-evr="${i}"] .sx-raw`), drawn = [...el.children].map((l) => l.textContent).join("\n");
    getSelection().selectAllChildren(el); const selected = String(getSelection()).trimEnd(); getSelection().removeAllRanges();
    document.querySelector(`[data-evr="${i}"] [data-ev]`).click(); document.querySelector(`[data-cp="${i}"]`).click(); await 0;
    out.push({ i, drawn, selected, copied: COPIED.at(-1), want: lgsSse.raw(i), holes: lgsSse.raw(i, "\u0001"), sure: !c.fr[i].opt && !c.fr[i].cut });
  }
  document.querySelector('[data-sx="copy"]').click(); await 0;
  return { n: c.fr.length, rows: out, whole: COPIED.at(-1) };
});
const same = (rows) => rows.filter((r) => !(r.drawn === r.want && r.selected === r.want && r.copied === r.want));
const like = (r) => new RegExp(`^${r.holes.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/\u0001/g, "[\\s\\S]*?")}$`);

for (const { id, name } of await f.evaluate(() => [...lgsSse.BY.values()][0].response.cases.map((c) => ({ id: c.id, name: c.name })))) {
  for (const [theme, width] of [["light", 1360], ["dark", 390]]) {
    await page.setViewportSize({ width, height: 850 });
    await f.evaluate(([id, theme]) => { document.documentElement.dataset.theme = theme; lgsSse.open([...lgsSse.BY.keys()][0], id); }, [id, theme]);
    const { n, rows, whole } = await read(), bad = same(rows);
    step(`${name}, ${width}px: ${n} events, drawn = selected = copied`, rows.length === n && !bad.length, bad);
    if (width !== 1360) continue;
    // a map drawn without importing the project names some endings after the last node: those are held against everything it sent
    const real = sent[name] || Object.values(sent).flat(), off = rows.filter((r) => r.sure && !real.some((s) => like(r).test(s)));
    step(`${name}: every event that always goes out is, byte for byte, one the API sent`, real.length && rows.some((r) => r.sure) && !off.length, off);
    const lost = rows.filter((r) => r.sure && !whole.includes(`${r.want}\n`));
    step(`${name}: the copied situation has the same texts`, !lost.length, lost);
    await page.screenshot({ path: `${shots}/raw-${id}.png` });
  }
}
// a server that leaves ensure_ascii on sends \uXXXX: that is what is shown, 요약 shows it readable
await page.setViewportSize({ width: 1360, height: 850 });
await f.evaluate(() => {
  const r = [...lgsSse.BY.values()][0].response, c = r.cases.find((x) => x.group === "end"), ev = r.events[c.fr[0].e];
  ev.f = [["event", { c: "start" }], ["data", { j: { o: [["type", { c: "start" }], ["text", { c: "안녕 \"제주\"\n둘째 줄" }], ["n", { c: 1 }], ["on", { c: true }], ["x", { x: "예시 😀", t: "str" }]] }, a: true }], ["id", { c: "7" }]];
  lgsSse.open([...lgsSse.BY.keys()][0], c.id);
});
const [first] = (await read()).rows, want = 'event: start\ndata: {"type": "start", "text": "\\uc548\\ub155 \\"\\uc81c\\uc8fc\\"\\n\\ub458\\uc9f8 \\uc904", "n": 1, "on": true, "x": "\\uc608\\uc2dc \\ud83d\\ude00"}\nid: 7';
step("ensure_ascii: the escaped text, one row per line of the event", first.drawn === want && !same([first]).length, first);
step("no error in the page", !errors.length, errors);
await browser.close();
console.log(failed ? `${failed} failed` : "all passed");
process.exit(failed ? 1 : 0);
