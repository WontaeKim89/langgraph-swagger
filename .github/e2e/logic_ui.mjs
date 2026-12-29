// The order of decisions of a node, its code, the Code view and the before/after comparison, pressed for real.
// Run by logic_ui.py: node logic_ui.mjs <app url> <project path> <picture dir>
import { chromium } from "playwright";
import { mkdirSync } from "node:fs";

const [url, path, shots] = process.argv.slice(2);
mkdirSync(shots, { recursive: true });
let failed = 0;
const step = (name, ok, info = "") => { console.log(ok ? "PASS" : "FAIL", name, ok ? "" : JSON.stringify(info).slice(0, 900)); if (!ok) failed++; };
const post = (route, body) => fetch(url + route, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ path, ...body }) }).then((r) => r.json());
const browser = await chromium.launch(process.env.CHROME ? { executablePath: process.env.CHROME } : {});
await post("api/changelog", {});  // What's new does not lie over the page
await post("api/prefs", { theme: "light" });
const page = await browser.newPage({ viewport: { width: 1360, height: 850 } }), errors = [];
page.setDefaultTimeout(20000);
page.on("pageerror", (e) => errors.push(String(e)));
await page.goto(url);
const map = () => page.frames().find((x) => x.url().includes("/map?") && !x.url().includes("ver="));
for (let i = 0; i < 200 && !(await map()?.evaluate(() => !!window.lgsLogic && !!document.querySelector(".diagram svg .node")).catch(() => false)); i++) await page.waitForTimeout(100);
await page.waitForTimeout(500);
const f = map(), text = (s) => f.evaluate((q) => document.querySelector(q)?.textContent.replace(/\s+/g, " ").trim() ?? null, s);
// nothing of the pane is cut off sideways, in both themes and widths
async function look(name, sel) {
  for (const [theme, width, height] of [["light", 1360, 850], ["dark", 1360, 850], ["dark", 390, 844], ["light", 390, 844]]) {
    await page.setViewportSize({ width, height });
    for (const x of [page, f]) await x.evaluate((t) => { document.documentElement.dataset.theme = t; }, theme);
    await page.waitForTimeout(350);
    await page.screenshot({ path: `${shots}/${name}-${theme}-${width}.png` });
    const bad = await f.evaluate((s) => { const d = document.querySelector(s), b = d?.getBoundingClientRect(); return !d ? ["missing"] : b.width < 200 || b.height < 150 ? [`${b.width}x${b.height}`] : [...d.querySelectorAll(".say, .lv-tag, .kc, .lv-o .v, .lv-loc")].filter((e) => { const r = e.getBoundingClientRect(); return r.width < 4 || r.height < 8 || r.right > b.right + 1; }).map((e) => e.textContent.slice(0, 30)); }, sel);
    step(`${name}, ${theme}, ${width}px: readable`, !bad.length, bad);
  }
  await page.setViewportSize({ width: 1360, height: 850 });
}
await f.evaluate(() => go({ tab: "map", graph: S.graph, node: "check_question" }));
await f.click("#detailHead .lv-btn, #detail .lv-btn");
await f.waitForSelector("#lvDock .lv-r");
const rows = await f.evaluate(() => [...document.querySelectorAll("#lvDock .lv-r")].map((r) => `${r.querySelector(".no").textContent} ${r.querySelector(".kc").textContent} ${r.querySelector(".lv-o").textContent.replace(/\s+/g, " ").trim()}`));
step("the first two decisions, in order, with their results", rows[0]?.startsWith("1 조건 예blocked True아니요→ 2") && rows[1]?.startsWith("2 정규식 일치blocked True불일치blocked blocked") && rows.length === 2, rows);
step("the threshold with its name", /300 LIMIT/.test(await text("#lvDock .lv-r .say")), await text("#lvDock .lv-r .say"));
step("the pattern in pieces", (await f.evaluate(() => [...document.querySelectorAll(".lv-px span")].map((x) => x.textContent).join(""))) === "(주식|코인).{0,5}추천");
await f.click('.lv-res[data-lvwant="True"]');
step("a result that may also come from a value set at run time says so", /1, 2번에서 나옵니다. 2번에서 끝날 때는 값이 실행 중에 정해져서 이 결과가 나오는지 코드로 확인 못함/.test(await text("#lvDock .lv-path")), await text("#lvDock .lv-path"));
await f.click('.lv-res[data-lvwant="True"]');
await look("order", "#lvDock .lv-body");
const line = await f.evaluate(() => { const b = document.querySelector('.lv-r[data-no="2"] .lv-loc'), l = b.textContent.split(":").pop(); b.click(); return l; });
await f.waitForSelector("#cdDock .hl");
step("a line number opens that line in the same place", (await text("#cdRows .hl .n")) === line && !(await f.$("#lvDock")), [await text("#cdRows .hl .n"), line]);
await f.click('#cdDock [data-lvsw="logic"]');
await f.waitForSelector("#lvDock .lv-r");
await page.keyboard.press("Escape");
step("Esc closes it", !(await f.$("#lvDock")) && (await f.evaluate(() => S.tab)) === "map");
await f.evaluate(() => go({ tab: "map", graph: S.graph, node: "ask_date" }));
await page.waitForTimeout(800);
step("no button on a function without decisions", !(await f.$("#detailHead .lv-btn, #detail .lv-btn")));
await f.evaluate(() => go({ tab: "versions" }));
await f.waitForFunction(() => [...document.querySelectorAll(".cl")].some((x) => /check_question 판단 변경/.test(x.textContent)), null, { timeout: 120000 });
const said = await f.evaluate(() => [...document.querySelectorAll(".cl")].find((x) => /check_question 판단 변경/.test(x.textContent)).textContent);
step("the list says what changed", /정규식 추가 1/.test(said) && /기준 500 → 300/.test(said), said);
await f.evaluate(() => [...document.querySelectorAll(".cl")].find((x) => /check_question 판단 변경/.test(x.textContent)).click());
await f.waitForSelector(".lv-cmp .lv-ct");
const tags = await f.evaluate(() => [...document.querySelectorAll(".lv-ct .k")].map((x) => x.textContent.replace(/\s+/g, " ").trim()));
step("before and after: one changed, one added", tags.some((t) => /^변경조건기준/.test(t)) && tags.some((t) => /^추가정규식/.test(t)), tags);
await look("compare", ".lv-cmp");
await f.click(".lv-cmp [data-lvdiff]");
await f.waitForSelector("#cDiffs tr.hit");
step("a line of it opens the diff there", true);
step("no page error", !errors.length, errors);
await browser.close();
process.exit(failed ? 1 : 0);
