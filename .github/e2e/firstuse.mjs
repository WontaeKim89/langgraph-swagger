// node firstuse.mjs <app url> <shot.png>: what the open project looks like. Prints one JSON line:
// { nodes: boxes on the map, text: the screen's words, errors: page errors }
import { chromium } from "playwright";
const [url, shot] = process.argv.slice(2);
const b = await chromium.launch();
const p = await b.newPage({ viewport: { width: 1440, height: 900 } });
const errors = [];
p.on("pageerror", (e) => errors.push(String(e)));
await fetch(url + "api/changelog", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
await p.goto(url);
const frame = () => p.frames().find((f) => f.url().includes("/map"));
let nodes = 0, text = "";
for (let k = 0; k < 40 && !nodes; k++) {
  await p.waitForTimeout(500);
  nodes = frame() ? await frame().locator("#diagram svg .node").count().catch(() => 0) : 0;
  text = await p.evaluate(() => document.body.innerText).catch(() => "");
  if (k > 8 && !frame() && text.length > 80) break;
}
if (nodes) for (const tab of ["state", "parts", "entry", "refactor", "infra", "versions", "code", "map"]) {
  await frame().evaluate((t) => go({ tab: t }), tab); await p.waitForTimeout(500);
  const n = await frame().evaluate((t) => (document.getElementById(`v-${t}`)?.innerText || "").length, tab);
  if (n < 10 && tab !== "map") errors.push(`${tab} is blank`);
}
await p.waitForTimeout(500);
await p.screenshot({ path: shot });
console.log(JSON.stringify({ nodes, text: text.replace(/\s+/g, " ").slice(0, 1500), errors }));
await b.close();
process.exit(0);
