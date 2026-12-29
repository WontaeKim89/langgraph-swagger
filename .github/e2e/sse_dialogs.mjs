// Every dialog of the SSE response screen, in the real app: its title, text and buttons are inside what is visible.
// Run by `sse_ai.py screen` (it starts the app with the stand-in CLIs): node sse_dialogs.mjs <app url> <project path> <picture dir>
import { chromium } from "playwright";
import { mkdirSync } from "node:fs";

const [url, path, shots] = process.argv.slice(2);
mkdirSync(shots, { recursive: true });
let failed = 0;
const step = (name, ok, info = "") => { console.log(ok ? "PASS" : "FAIL", name, ok ? "" : JSON.stringify(info).slice(0, 900)); if (!ok) failed++; };
const post = (route, body) => fetch(url + route, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ path, ...body }) }).then((r) => r.json());

// what of `sel` is cut off: by the dialog, by a box that clips or scrolls, by the window, or by something on top
const cut = (sel) => {
  const box = document.querySelector(".sx-dlg"), out = [], want = [...document.querySelectorAll(sel)];
  if (!box) return ["no dialog"];
  if (!want.length) return [`nothing matches ${sel}`];
  for (const el of want) {
    const r = el.getBoundingClientRect(), name = `${el.tagName} ${el.textContent.trim().slice(0, 30)}`;
    if (r.width < 8 || r.height < 8) { out.push(`${name}: ${Math.round(r.width)}x${Math.round(r.height)}`); continue; }
    for (let p = el.parentElement; p; p = p.parentElement) {
      const b = p.getBoundingClientRect(), clips = p === box || getComputedStyle(p).overflow !== "visible";
      if (clips && p !== document.documentElement && p !== document.body && (r.top < b.top - 1 || r.bottom > b.bottom + 1 || r.left < b.left - 1 || r.right > b.right + 1)) { out.push(`${name}: outside ${p.className || p.tagName} (${Math.round(b.width)}x${Math.round(b.height)})`); break; }
    }
    if (r.top < 0 || r.left < 0 || r.bottom > innerHeight + 1 || r.right > innerWidth + 1) out.push(`${name}: outside the window`);
    const top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    if (!el.contains(top) && !top?.contains(el)) out.push(`${name}: covered by ${top?.className || top?.tagName}`);
  }
  return out;
};

const browser = await chromium.launch(process.env.CHROME ? { executablePath: process.env.CHROME } : {});
await post("api/changelog", {});  // What's new does not lie over the page
await post("api/prefs", { theme: "light" });
const page = await browser.newPage({ viewport: { width: 1360, height: 850 } });
page.setDefaultTimeout(15000);
await page.goto(url);
const map = () => page.frames().find((f) => f.url().includes("/map?"));
for (let i = 0; i < 150 && !(await map()?.evaluate(() => !!window.lgsSse).catch(() => false)); i++) await page.waitForTimeout(100);
await page.waitForTimeout(500);
const f = map(), ALL = ".sx-dlg h2, .sx-dlg .sx-p p, .sx-dlg .sx-p label, .sx-dlg button";
// the first-use one is asked once per repo: each dialog stays open while the theme and the size change
async function look(name, title, sel = ALL) {
  await f.waitForSelector(".sx-dlg");
  for (const [theme, width, height] of [["light", 1360, 850], ["dark", 1360, 850], ["dark", 390, 844], ["light", 390, 844]]) {
    await page.setViewportSize({ width, height });
    for (const x of [page, f]) await x.evaluate((t) => { document.documentElement.dataset.theme = t; }, theme);
    await page.waitForTimeout(400);
    await page.screenshot({ path: `${shots}/${name}-${theme}-${width}.png` });
    const said = await f.evaluate(() => document.querySelector(".sx-dlg h2")?.textContent), bad = await f.evaluate(cut, sel);
    step(`${name}, ${theme}, ${width}px: title, text and buttons can be read`, said === title && !bad.length, [said, bad]);
  }
  await page.setViewportSize({ width: 1360, height: 850 });
}
// clicks go by the DOM: a squashed dialog must fail the check above, not stop the run
const click = (sel) => f.evaluate((s) => document.querySelector(s).click(), sel);
await f.evaluate(() => lgsSse.open([...lgsSse.BY.keys()][0]));
await f.waitForSelector('[data-ai="start"]');
await click('[data-ai="start"]');
await look("first-use", "AI 에 보낼 내용을 확인해 주세요");
await click('.sx-dlg [value="on"]');
await click('[data-ai="askok"]');
await f.waitForSelector('.sx-aib [data-ai="again"]');
await click('[data-ai="again"]');
await look("again", "AI 예시를 다시 만들까요?");
await click('[data-ai="nope"]');
await click('[data-ai="del"]');
await look("delete", "AI 예시를 삭제할까요?");
await click('[data-ai="nope"]');
await click('[data-sx="opts"]');
await look("copy", "복사 옵션", ".sx-dlg h2, .sx-dlg .op .l, .sx-dlg [data-title], .sx-dlg .op button, .sx-dlg header button, .sx-dlg footer button");
await browser.close();
console.log(failed ? `${failed} failed` : "all passed");
process.exit(failed ? 1 : 0);
