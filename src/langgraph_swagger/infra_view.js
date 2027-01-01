/* ---------- Infra view: what the agent runs on (model.infra, read from the repo's own files) ----------
   Deployment (nodes -> data / LLM -> ops), Environment, the relations of the tables; a drawer for the selected item. Values
   are never in the model: names, kinds, where things are defined and read, and which node uses what. Storage, Models, APIs,
   By node and Disconnected are drawn by data_view.js. */
const IXD = M.infra || null;
// Brand marks: Simple Icons 16.41.0 (CC0 path data; each icon checked: no separate licence), drawn unmodified
// in their published colour on a white tile, only to name the technology. Trademarks belong to their owners.
// Azure services have no mark here (Microsoft's icon set is not bundled): our own line icons instead.
const SI = /*__SI__*/{};
const IX = { sub: "db", sel: null, node: null, base: null, conf: { confirmed: true, inferred: true, unknown: true }, envf: "all", menu: false, files: false };
(() => {  // line icons (Lucide-style strokes) for kinds without a brand mark
  const P = {
    cloud: '<path d="M7 18.5h10.5a4 4 0 0 0 .6-7.95A6 6 0 0 0 6.6 9.2 4.7 4.7 0 0 0 7 18.5Z"/>',
    db: '<ellipse cx="12" cy="5.5" rx="7.5" ry="2.8"/><path d="M4.5 5.5v13c0 1.5 3.4 2.8 7.5 2.8s7.5-1.3 7.5-2.8v-13"/><path d="M4.5 12c0 1.5 3.4 2.8 7.5 2.8s7.5-1.3 7.5-2.8"/>',
    box: '<path d="m12 3 8 4.5v9L12 21l-8-4.5v-9L12 3Z"/><path d="m4 7.5 8 4.5 8-4.5M12 12v9"/>',
    layers: '<path d="m12 3 9 5-9 5-9-5 9-5Z"/><path d="m3 13 9 5 9-5"/>',
    spark: '<path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5 18 18M6 18l2.5-2.5M15.5 8.5 18 6"/>',
    gw: '<rect x="3" y="9" width="5" height="6" rx="1.5"/><rect x="16" y="4" width="5" height="5" rx="1.5"/><rect x="16" y="15" width="5" height="5" rx="1.5"/><path d="M8 12h4m0 0V6.5h4M12 12v5.5h4"/>',
    archive: '<rect x="3" y="4" width="18" height="5" rx="1.5"/><path d="M5 9v9.5A1.5 1.5 0 0 0 6.5 20h11a1.5 1.5 0 0 0 1.5-1.5V9M10 13h4"/>',
    inbox: '<path d="M3 13h5l1.5 3h5L16 13h5"/><path d="M5.5 5h13L21 13v5.5a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 18.5V13L5.5 5Z"/>',
    key: '<circle cx="8" cy="15" r="4"/><path d="m11 12 8.5-8.5M16.5 6.5l2.5 2.5M14 9l2 2"/>',
    chart: '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>',
    pkg: '<path d="M3.5 7.5 12 3l8.5 4.5v9L12 21l-8.5-4.5v-9Z"/><path d="m3.5 7.5 8.5 4.5 8.5-4.5M7.8 5.3l8.5 4.5"/>',
    folder: '<path d="M3 6.5A1.5 1.5 0 0 1 4.5 5H10l2 2.5h7.5A1.5 1.5 0 0 1 21 9v9.5a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 18.5v-12Z"/>',
    net: '<circle cx="12" cy="5" r="2.2"/><circle cx="5" cy="19" r="2.2"/><circle cx="19" cy="19" r="2.2"/><path d="M12 7.2v4.3m0 0L6.4 17.2M12 11.5l5.6 5.7"/>',
    rocket: '<path d="M5 15c-1.5 1.3-2 5-2 5s3.7-.5 5-2c.7-.9.7-2.1-.1-2.9-.8-.8-2-.8-2.9-.1Z"/><path d="M12 15 9 12a17 17 0 0 1 2-4 11 11 0 0 1 9.5-5c0 2.7-.8 7.5-5 9.5a17 17 0 0 1-3.5 2.5Z"/><path d="M9 12H5s.5-3 2-4c1.6-1.1 5 0 5 0M12 15v4s3-.5 4-2c1.1-1.6 0-5 0-5"/>',
    pulse: '<path d="M3 12h4l2.5-6 5 12 2.5-6h4"/>',
    globe: '<circle cx="12" cy="12" r="8.5"/><path d="M3.5 12h17M12 3.5c2.5 2.6 3.6 5.4 3.6 8.5s-1.1 5.9-3.6 8.5c-2.5-2.6-3.6-5.4-3.6-8.5S9.5 6.1 12 3.5Z"/>',
    link: '<path d="M10 14a4 4 0 0 0 5.66 0l3-3a4 4 0 0 0-5.66-5.66l-1 1"/><path d="M14 10a4 4 0 0 0-5.66 0l-3 3a4 4 0 0 0 5.66 5.66l1-1"/>',
    planet: '<circle cx="12" cy="12" r="5.5"/><path d="M4.2 15.8C2 18 1.3 19.7 2 20.4c1.4 1.4 7.5-2.2 13.6-8.3S23.4 4.4 22 3c-.7-.7-2.4 0-4.6 2.2"/>',
    cube: '<path d="m12 3 8 4.5v9L12 21l-8-4.5v-9L12 3Z"/>',
  };
  const sp = document.querySelector("svg symbol")?.parentNode;
  if (sp) sp.insertAdjacentHTML("beforeend", Object.entries(P).map(([k, v]) => `<symbol id="i-${k}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${v}</symbol>`).join(""));
})();

const IXK = {  // kind -> [line icon, colour class, Korean noun]
  container: ["box", "", "실행"], platform: ["layers", "ops", "플랫폼"], llm: ["spark", "llm", "모델"], openai: ["spark", "llm", "Azure OpenAI"],
  ai: ["spark", "llm", "AI"], gateway: ["gw", "llm", "게이트웨이"], postgres: ["db", "data", "DB"], mysql: ["db", "data", "DB"],
  cosmos: ["planet", "data", "Cosmos DB"], redis: ["db", "data", "캐시"], search: ["search", "data", "검색"], vector: ["db", "data", "벡터 DB"],
  mongo: ["db", "data", "DB"], storage: ["archive", "data", "스토리지"], queue: ["inbox", "data", "큐"], database: ["db", "data", "DB"],
  secret: ["key", "ops", "시크릿"], keyvault: ["key", "ops", "Key Vault"], monitoring: ["chart", "ops", "모니터링"], observability: ["pulse", "ops", "트레이싱"],
  registry: ["pkg", "ops", "레지스트리"], rg: ["folder", "ops", "리소스 그룹"], network: ["net", "ops", "네트워크"], deploy: ["rocket", "ops", "배포"],
  module: ["layers", "ops", "모듈"], config: ["gear", "ops", "설정"], k8s: ["cube", "ops", "k8s"], other: ["cube", "ops", "기타"], ext: ["globe", "ext", "외부"], code: ["code", "ops", "코드"],
};
const brand = (slug, s = 22) => SI[slug] ? `<span class="bi" style="width:${s}px;height:${s}px" title="${esc(slug)}"><svg viewBox="0 0 24 24" width="${Math.round(s * .66)}" height="${Math.round(s * .66)}" aria-hidden="true"><path fill="#${SI[slug][0]}" d="${SI[slug][1]}"/></svg></span>` : "";
const lineIc = (kind, s = 22) => { const [ic, cls] = IXK[kind] || IXK.other; return `<span class="li ${cls}" style="width:${s}px;height:${s}px" aria-hidden="true"><svg class="i"><use href="#i-${ic}"/></svg></span>`; };
function brandOf(r) {
  const t = `${r.label} ${r.attrs?.image || ""} ${r.id}`.toLowerCase();
  if (r.kind === "deploy") return "githubactions";
  if (r.kind === "postgres" || r.kind === "database" && /postgres/.test(t)) return "postgresql";
  if (r.kind === "redis") return "redis";
  if (r.kind === "mysql") return "mysql";
  if (r.kind === "mongo") return "mongodb";
  if (r.kind === "vector" && /qdrant/.test(t)) return "qdrant";
  if (r.kind === "search" && /opensearch/.test(t)) return "opensearch";
  if (r.kind === "search" && /elastic/.test(t)) return "elasticsearch";
  if (r.kind === "queue" && /rabbit/.test(t)) return "rabbitmq";
  if (r.kind === "storage" && /minio/.test(t)) return "minio";
  if (r.source === "docker") return "docker";
  if (r.kind === "container" && r.source === "compose") return "docker";
  if (r.kind === "container" && r.source === "k8s") return "kubernetes";
  return null;
}
const rIcon = (r, s = 22) => { const b = r && brandOf(r); return b ? brand(b, s) : lineIc(r ? r.kind : "other", s); };
const IXSRC = { terraform: ["Terraform", "terraform"], compose: ["compose", "docker"], k8s: ["k8s", "kubernetes"], docker: ["Dockerfile", "docker"], ci: ["GitHub Actions", "githubactions"], litellm: ["LiteLLM", null], template: [".env 템플릿", null] };
const CONF_KO = { confirmed: "확인됨", inferred: "추정", unknown: "미확인" };
const cfChip = (c) => `<span class="cf ${esc(c)}">${CONF_KO[c] || esc(c)}</span>`;
const RW_KO = { read: ["읽기", "read"], write: ["쓰기", "write"], "read+write": ["읽기·쓰기", "both"], use: ["사용", "use"], llm: ["LLM", "llm"] };
const rwChip = (rw) => { const [l, c] = RW_KO[rw] || [rw, "use"]; return `<span class="rw ${c}">${l}</span>`; };
const gLabel = (gid) => G[gid] && G[gid].kind !== "main" ? displayName(G[gid]) : "";
const nodePath = (l) => [gLabel(l.graph), l.node].filter(Boolean);
const rName = (r, v = IX.base?.v || "default") => r ? (r.names?.[v] || r.names?.default || "") : "";
const rTitle = (r) => r.kind === "postgres" && r.attrs?.version ? `PostgreSQL ${r.attrs.version}` : r.source === "litellm" ? (r.names?.default || r.label) : r.label;

/* ---------- data ---------- */
function ixBases() {
  if (!IXD) return [];
  const has = (s) => IXD.resources.some(r => r.source === s);
  const out = [];
  if (has("terraform")) for (const v of IXD.variants || ["default"]) out.push({ s: "terraform", v, label: `Terraform · ${v === "default" ? "기본값" : v}`, hint: v === "default" ? "variable default" : `${v}.tfvars` });
  if (has("compose")) out.push({ s: "compose", v: "default", label: "compose", hint: "로컬 실행" });
  if (has("k8s")) out.push({ s: "k8s", v: "default", label: "k8s", hint: "매니페스트" });
  return out;
}
const ALWAYS = new Set(["litellm", "docker", "ci"]);
function ixVisible() {
  const b = IX.base;
  return IXD.resources.filter(r => !b || r.source === b.s || ALWAYS.has(r.source));
}
const linksTo = (id) => (IXD?.links || []).filter(l => l.to === id);
const tableLinks = (name) => { const l = linksTo("table." + String(name).toLowerCase()); return l.concat(DV.nodesOf(name).filter(x => !l.some(y => y.graph === x.graph && y.node === x.node))); };
function dbCard(vis) { return vis.find(r => ["postgres", "mysql", "cosmos", "mongo"].includes(r.kind) && r.category === "data"); }
function httpHosts() {
  const out = {};
  for (const g of M.graphs) for (const n of g.nodes) for (const e of n.events || []) {
    if (e.kind !== "http") continue;
    const u = String(e.extra?.url || e.label.split(" ").pop() || "");
    const m = u.match(/^\w+:\/\/([^/:?#]+)/);
    const host = m ? m[1] : u.startsWith("{") ? u.split("/")[0] : null;
    if (!host) continue;
    (out[host] ||= { host, uses: [] }).uses.push({ graph: g.id, node: n.name, file: e.file, line: e.line, label: e.label });
  }
  return Object.values(out);
}
function ixArch() {
  const vis = ixVisible(), R = Object.fromEntries(vis.map(r => [r.id, r]));
  const agents = vis.filter(r => r.category === "agent" && (r.source === IX.base?.s || !IX.base));
  const app = agents.find(r => /agent/i.test(r.id + rName(r))) || agents[0] || null;
  const db = dbCard(vis);
  const data = vis.filter(r => r.category === "data" && r.kind !== "database");
  const aliases = vis.filter(r => r.source === "litellm");
  const gw = vis.find(r => r.kind === "gateway" && r.source !== "litellm");
  const llm = vis.filter(r => r.category === "llm" && r.source !== "litellm" && !(r.kind === "llm" && r.source === "terraform" && vis.some(x => x.kind === "openai")));
  if (!gw) llm.push(...aliases.slice(0, 3));
  const codeOnly = [...new Set((IXD.links || []).filter(l => l.to.startsWith("code.")).map(l => l.to))].map(id => ({ id, kind: "code", category: "data", label: id.slice(5), names: {}, attrs: {}, refs: [], conf: "unknown", source: "code" }));
  data.push(...codeOnly);
  const envLinked = new Set((IXD.links || []).filter(l => l.via === "env").map(l => l.graph + "|" + l.node));
  const hosts = httpHosts().filter(h => !h.host.startsWith("{") || !h.uses.every(u => envLinked.has(u.graph + "|" + u.node))).slice(0, 3).map(h => ({ id: "ext." + h.host, kind: "ext", category: "llm", label: h.host.startsWith("{") ? h.host.slice(1, -1) : h.host, names: {}, attrs: {}, refs: [], conf: "inferred", source: "code", uses: h.uses }));
  const ops = vis.filter(r => (r.category === "ops" && !["rg", "secret", "config", "k8s", "module", "database"].includes(r.kind) && !(r.source === "k8s" && r.kind === "network")) || (r.category === "agent" && r !== app));
  // node rows: one per node that uses a visible resource; LLM and HTTP calls fold into one row each
  const vids = new Set([...data, ...llm, ...hosts, ...(gw ? [gw] : []), ...aliases].map(r => r.id));
  const rows = {}, wires = [];
  for (const l of IXD.links || []) {
    let to = l.to;
    if (to.startsWith("table.")) { if (!db) continue; to = db.id; }
    if (to.startsWith("litellm.") && gw) to = gw.id;
    if (!vids.has(to)) continue;
    if (l.via === "llm") { wires.push(["np-llm", to, l.conf]); continue; }
    const k = l.graph + "|" + l.node;
    const row = rows[k] ||= { id: "np-" + Object.keys(rows).length, graph: l.graph, node: l.node, rw: l.rw, kind: (G[l.graph]?.nodes.find(n => n.name === l.node)?.kind === "tools" || l.node === "call_tool") ? "tool" : "", to: new Set() };
    row.rw = row.rw === l.rw ? row.rw : "read+write";
    if (l.rw === "use" && row.rw === "read+write" && !row.to.size) row.rw = "use";
    row.to.add(to);
    wires.push([row.id, to, l.conf]);
  }
  for (const h of hosts) wires.push(["np-http", h.id, "inferred"]);
  if (gw) for (const t of llm.filter(r => r.kind === "openai" || r.kind === "llm")) wires.push(["v:" + gw.id, t.id, "inferred"]);
  const llmCalls = M.graphs.reduce((a, g) => a + count(g, "llm"), 0), httpCalls = M.graphs.reduce((a, g) => a + count(g, "http"), 0);
  return { app, data, llm: gw ? [gw, ...llm.filter(r => r !== gw)] : llm, hosts, ops, rows: Object.values(rows), wires, aliases, llmCalls, httpCalls, db, R };
}
function ixCounts() {
  const c = { confirmed: 0, inferred: 0, unknown: 0 };
  for (const l of IXD.links || []) c[l.conf] = (c[l.conf] || 0) + 1;
  return c;
}
function envWarn(e) {
  if (e.flags.includes("missing_in_deploy")) return "배포 설정에 없음";
  if (e.flags.includes("dynamic")) return "이름 미상";
  if (e.flags.includes("unused")) return "읽는 코드 없음";
  if (e.read_by.length && !e.defined_in.length && e.required !== true && e.read_by.some(r => r.default)) return "정의 없음 · 코드 기본값";
  return "";
}
function envRes(e) {
  const order = [IX.base?.s, "terraform", "k8s", "compose", "litellm"];
  const refs = e.defined_in.filter(d => d.ref).map(d => IXD.resources.find(r => r.id === d.ref)).filter(Boolean)
    .concat((IXD.links || []).filter(l => (l.env || []).includes(e.name)).map(l => IXD.resources.find(r => r.id === l.to)).filter(Boolean))
    .filter(r => !["secret", "config", "network"].includes(r.kind));
  refs.sort((a, b) => (order.indexOf(a.source) + 9) % 9 - (order.indexOf(b.source) + 9) % 9);
  const r = refs[0];
  return r ? `${r.source === "compose" ? rName(r) + " (로컬)" : rTitle(r)}` : "";
}

/* ---------- render ---------- */
// the place in this view, S.ix: "<tab>/…". Names an older version or a hand-written link may use come here too.
const IXTABS = ["db", "md", "ap", "nd", "di", "env", "arch"];
const IXOLD = { data: "db", schema: "db", storage: "db", list: "db", er: "db/~rel", relations: "db/~rel", models: "md", llm: "md", apis: "ap", api: "ap", bynode: "nd", node: "nd", nodes: "nd", usage: "nd", disconnected: "di", environment: "env", deployment: "arch", map: "arch" };
function ixPlace(v) {
  const p = String(v || "db"), i = p.indexOf("/"), h = i < 0 ? p : p.slice(0, i), t = IXTABS.includes(h) ? h : IXOLD[h.toLowerCase()];
  return !t ? "db" : t + (i < 0 || t.includes("/") ? "" : p.slice(i));
}
function renderInfra() {
  const v = $("#v-infra");
  S.ix = ixPlace(S.ix);
  const [sub, arg] = S.ix.split("/"); IX.sub = sub;
  if (sub === "env") IX.sel = arg ? "env." + decodeURIComponent(arg) : null;
  else if (sub === "db" ? arg !== "~rel" : sub !== "arch") IX.sel = IX.node = null;
  if (!IXD) { v.innerHTML = `<div class="head"><div><h1>Infra</h1><p>이 지도에는 Infra 정보가 없습니다. 앱이나 <span class="mono">lgs build</span> 로 다시 만들면 생깁니다.</p></div></div>`; return; }
  const bases = ixBases();
  if (!IX.base || !bases.some(b => b.s === IX.base.s && b.v === IX.base.v)) IX.base = bases[0] || null;
  const cov = IXD.coverage;
  const head = `<div class="head mhead"><div class="gsw-wrap"><h1 class="gtitle">Infra</h1></div>
    <div class="head-actions" style="position:relative">${askBtn("lgs://infra/all")}<button class="btn" data-ix-files aria-expanded="${IX.files}">${icon("file")}파일 ${cov.files}</button>${IX.files ? filePop() : ""}</div></div>`;
  const empty = !IXD.resources.length && !IXD.tables.length;
  if (empty && !DV.on) { v.innerHTML = head + emptyView(); bindInfra(); return; }
  const A = ixArch();
  const notes = NOTIFY || !["env", "arch"].includes(sub) ? "" : [IXD.static ? `<div class="ix-note">${icon("info")}<span><b>정적 분석 모드</b>라 노드 연결은 없습니다. 파일에서 읽은 정의만 보입니다.</span></div>` : ""].join("");
  const grp = (l, items, body) => `<span class="grp"><span class="l">${l}</span>${items}${body}</span>`;
  const runTop = A.app ? grp("실행", rIcon(A.app, 18), esc(A.app.label)) : "";
  const dataTop = A.data.filter(r => r.kind !== "code").length ? grp("데이터", A.data.filter(r => r.kind !== "code").slice(0, 3).map(r => rIcon(r, 18)).join(""), esc([...new Set(A.data.filter(r => r.kind !== "code").map(rTitle))].slice(0, 3).join(" · "))) : "";
  const llmTop = A.llm.length ? grp("LLM", rIcon(A.llm[0], 18), esc(rTitle(A.llm[0])) + (A.llm[1] ? `<span class="ar">→</span>${rIcon(A.llm[1], 18)}${esc(rTitle(A.llm[1]))}` : "")) : "";
  const extTop = A.hosts.length ? grp("외부", lineIc("ext", 18), esc(A.hosts.map(h => h.label).slice(0, 2).join(" · "))) : "";
  const top = `<div class="ix-top">${runTop}${dataTop}${llmTop}${extTop}</div>`;
  const N = DV.count, tabs = [["db", "Storage", N.db], ["md", "Models", N.md], ["ap", "APIs", N.ap], ["nd", "By node", ""], ["di", "Disconnected", N.di]], side = [["env", "Environment", IXD.env.length], ["arch", "Deployment", IXD.resources.length]];
  let left, right, act = "";
  if (sub === "db" && arg === "~rel") {
    left = DV.crumb(["Storage", "db"], ["Relations"]) + dbView(); right = IX.sel?.startsWith("table.") ? tableDrawer(IX.sel.slice(6)) : "";
  }
  else if (!["env", "arch"].includes(sub)) { left = DV.html(); right = ""; }
  else if (IX.sub === "env") {
    const warnN = IXD.env.filter(envWarn).length, secN = IXD.env.filter(e => e.kind === "secret").length;
    act = `<div class="act" style="margin-left:auto"><span class="ix-seg" role="group" aria-label="환경 변수 필터">${[["all", `전체 ${IXD.env.length}`], ["warn", `확인 필요 ${warnN}`], ["secret", `시크릿 ${secN}`]].map(([k, l]) => `<button data-ix-envf="${k}" aria-pressed="${IX.envf === k}">${l}</button>`).join("")}</span></div>`;
    left = envView(); right = IX.sel?.startsWith("env.") ? envDrawer(IX.sel.slice(4)) : "";
  } else if (empty) { left = emptyView(); right = ""; }
  else {
    if (!IX.sel && !IX.node) IX.sel = (A.data.find(r => linksTo(r.id).length || (r === A.db && IXD.links.some(l => l.to.startsWith("table.")))) || A.data[0] || A.llm[0] || {}).id || null;
    act = bases.length > 1 || IX.base ? `<div class="act" style="margin-left:auto"><button class="srcsel" data-ix-menu aria-haspopup="menu" aria-expanded="${IX.menu}" title="같은 리소스를 어느 정의로 볼지">${IX.base ? brand(IXSRC[IX.base.s][1], 16) : ""}${esc(IX.base ? IX.base.label : "전체")}${icon("chev")}</button></div>` : "";
    left = archView(A); right = IX.node ? nodeDrawer(IX.node) : IX.sel ? resDrawer(IX.sel, A) : "";
  }
  const menu = IX.menu && IX.sub === "arch" ? `<div class="srcmenu" role="menu">${bases.map(b => `<button role="menuitemradio" aria-checked="${IX.base && b.s === IX.base.s && b.v === IX.base.v}" data-ix-base="${b.s}|${b.v}">${brand(IXSRC[b.s][1], 16)}${esc(b.label)}<small>${esc(b.hint)}</small></button>`).join("")}</div>` : "";
  const tab = ([id, l, n]) => `<button role="tab" aria-selected="${sub === id}" data-ix="${id}">${l}${n === "" ? "" : `<span class="n num">${n}</span>`}</button>`;
  v.innerHTML = head + (sub === "arch" ? top : "") + notes + `<div class="ix-work${right ? "" : " nodrawer"}"><div class="panel" style="position:relative"><div class="panel-h ix-bar">
    <div class="ix-tabs" role="tablist" aria-label="Infra">${tabs.map(tab).join("")}</div>
    <div class="ix-tabs ix-side" role="tablist" aria-label="Infra 설정">${side.map(tab).join("")}</div></div>${act ? `<div class="rs-bar">${act}</div>` : ""}${menu}${["env", "arch"].includes(sub) || arg === "~rel" ? DV.stopped() : ""}${left}</div>${right ? `<div class="panel">${right}</div>` : ""}</div>`;
  bindInfra();
  const bar = $(".ix-bar", v), cur = $('[aria-selected="true"]', bar); if (bar.scrollWidth > bar.clientWidth) bar.scrollLeft = cur.offsetLeft - bar.offsetLeft - 40;  // a narrow window: the chosen tab stays in sight
  requestAnimationFrame(() => sub === "arch" ? !empty && wire(A) : sub === "db" && arg === "~rel" ? erWire() : sub !== "env" && DV.after()); DV.begin();
}
function filePop() {
  const c = IXD.coverage, KO = { terraform: "Terraform", tfvars: "tfvars", docker: "Dockerfile", compose: "compose", k8s: "k8s", ci: "CI", litellm: "LiteLLM", envtpl: ".env 템플릿", python: "Python" };
  const files = [...new Set([...IXD.resources.map(r => r.file), ...IXD.tables.flatMap(t => t.sources.map(s => s.file)), ...IXD.env.flatMap(e => e.defined_in.map(d => d.file))].filter(Boolean))].sort();
  const why = { size: "1MB 초과", parse: "읽기 실패", time: "시간 초과", limit: "여기부터 읽지 못함 (프로젝트가 너무 큼)" };
  return `<div class="filepop" role="dialog" aria-label="읽은 파일"><h4>종류별</h4><div class="chips">${Object.entries(c.by_kind).map(([k, n]) => `<span class="chip">${esc(KO[k] || k)} ${n}</span>`).join("")}</div>
    <h4>정의가 나온 파일 ${files.length}</h4>${files.map(f => `<div class="fl">${icon("file")}${loc(f, null, true)}</div>`).join("")}
    ${(c.skipped || []).length ? `<h4>건너뛴 파일 ${c.skipped.length}</h4>${c.skipped.map(s => `<div class="fl">${icon("warn")}${esc(s.file)}<span class="w">${esc(why[s.reason] || s.reason)}</span></div>`).join("")}` : ""}
    <h4>값은 읽지 않습니다</h4><div class="muted">이름·종류·정의 위치만 담습니다.</div></div>`;
}
function ixCard(r, A) {
  const sel = IX.sel === r.id, rel = relSet(A);
  const dim = rel && !rel.has(r.id) && !sel;
  const meta = r === A.db ? (IXD.tables.length ? `테이블 ${IXD.tables.length}` : "") : r.kind === "gateway" && A.aliases.length ? `별칭 ${A.aliases.length}` : r.kind === "ext" ? "외부" : r.kind === "code" ? "코드만" : "";
  const used = IXD.static || linksTo(r.id).length || (r === A.db && IXD.links.some(l => l.to.startsWith("table."))) || A.wires.some(w => w[1] === r.id);
  const ls = IXD.links.filter(l => l.to === r.id || (r === A.db && l.to.startsWith("table.")));
  const conf = r.kind === "code" || !used || IXD.static ? "unknown" : ls.some(l => l.conf === "confirmed") ? "confirmed" : ls.length ? "inferred" : r.conf;
  const sub = r.kind === "ext" ? (r.uses?.[0]?.file || "") : r.kind === "code" ? "인프라 파일에 정의 없음" : rName(r) || r.id;
  return `<button class="rc2${sel ? " sel" : ""}${dim ? " dim" : ""}${!used && r.kind !== "ext" ? " unused" : ""}" data-r="${esc(r.id)}" aria-pressed="${sel}">${r.kind === "ext" ? lineIc("ext", 24) : rIcon(r, 24)}<span class="tx"><div class="nm">${esc(rTitle(r))}</div><div class="id">${esc(sub)}</div></span>${meta ? `<span class="m">${esc(meta)}</span>` : !used ? `<span class="m">사용처 없음</span>` : ""}<span class="dot ${conf}" title="${CONF_KO[conf]}"></span></button>`;
}
function relSet(A) {
  if (IX.node) { const s = new Set(A.wires.filter(w => w[0] === (A.rows.find(r => r.graph + "|" + r.node === IX.node) || {}).id).map(w => w[1])); return s; }
  if (!IX.sel) return null;
  return new Set([IX.sel, ...A.wires.filter(w => w[1] === IX.sel).map(w => w[0]), ...A.wires.filter(w => w[0] === "v:" + IX.sel).map(w => w[1])]);
}
function archView(A) {
  const rel = relSet(A);
  const on = (id) => !rel ? "" : rel.has(id) ? " on" : " dim";
  const rows = A.rows.map(r => `<button class="np ${r.kind}${on(r.id)}${IX.node === r.graph + "|" + r.node ? " on" : ""}" id="${r.id}" data-ix-node="${esc(r.graph + "|" + r.node)}" title="${esc(nodePath(r).join(" › "))}"><i></i><span class="nn">${nodePath(r).map(esc).join(" › ")}</span><span class="to">${(RW_KO[r.rw] || [r.rw])[0]}</span></button>`).join("");
  const stat = (id, cls, txt, ag) => `<div class="np stat ${cls}${on(id)}" id="${id}"><i></i>${txt}${ag ? `<span class="ag">· ${esc(ag)}</span>` : ""}</div>`;
  const httpFn = A.hosts[0]?.uses?.[0]?.label ? "" : "";
  const app = A.app;
  const box = `<div class="app-box${rel ? " sel-rel" : ""}" id="appbox">${app ? `<div class="hd" data-r="${esc(app.id)}" role="button" tabindex="0">${rIcon(app, 24)}<div style="min-width:0"><b>${esc(rName(app) || app.label)}</b><small>${esc([app.label, app.attrs?.port ? ":" + app.attrs.port : "", app.attrs?.replicas ? `×${app.attrs.replicas}` : ""].filter(Boolean).join(" · "))}</small></div></div>`
      : `<div class="hd">${lineIc("container", 24)}<div><b>${esc(PROJECT)}</b><small>실행 정의 없음</small></div></div>`}
    ${rows || (IXD.static ? "" : `<div class="zempty">리소스를 쓰는 노드가 없습니다</div>`)}
    ${A.llmCalls ? stat("np-llm", "llm", `LLM Call ${A.llmCalls}곳`) : ""}${A.httpCalls ? stat("np-http", "http", `HTTP ${A.httpCalls}곳`, httpFn) : ""}</div>`;
  const zone = (ic, label, items, emptyTxt) => `<div class="ix-zone"><div class="zh">${icon(ic)}${label}<span class="zs num">${items.length}</span></div>${items.map(r => ixCard(r, A)).join("") || `<div class="zempty">${emptyTxt}</div>`}</div>`;
  const bundle = {};
  A.ops.forEach(r => { const k = r.kind === "deploy" ? "deploy" : r.id; (bundle[k] ||= []).push(r); });
  const opsHtml = Object.values(bundle).map(list => {
    const r = list[0], hot = IX.sel === r.id || list.some(x => x.refs?.includes(IX.sel));
    const lab = r.kind === "deploy" ? `GitHub Actions 배포${list.length > 1 ? ` ${list.length}` : ""}` : rTitle(r);
    const src = r.source !== IX.base?.s && r.kind !== "deploy" ? `<small>${esc(IXSRC[r.source]?.[0] || r.source)}</small>` : "";
    return `<button class="o${hot ? " hot" : ""}" data-r="${esc(r.id)}">${rIcon(r, 16)}${esc(lab)}${src}<span class="dot ${r.conf}"></span></button>`;
  }).join("");
  const c = ixCounts();
  const leg = (k, svg) => `<button data-ix-conf="${k}" aria-pressed="${IX.conf[k]}">${svg}${CONF_KO[k]} <b>${c[k] || 0}</b></button>`;
  return `<div class="ix-canvas flexcol"><div class="ix-grid2" id="ixg">
      <div class="ix-zone"><div class="zh">${icon("graph")}에이전트 노드<span class="zs num">${A.rows.length}</span></div>${box}</div>
      ${zone("db", "데이터", A.data, "데이터 저장소 정의가 없습니다")}
      ${zone("llm", "LLM · 외부", [...A.llm, ...A.hosts], "정의가 없습니다")}
      ${opsHtml ? `<div class="ops2"><span class="l">${icon("lock")}운영 · 배포</span>${opsHtml}</div>` : ""}
      <svg class="ix-wires" id="ixw" aria-hidden="true"></svg></div>
    <div class="cvleg filt" role="group" aria-label="신뢰도 필터">${leg("confirmed", `<svg><path d="M1 4h21" stroke="var(--accent)" stroke-width="2.2"/></svg>`)}${leg("inferred", `<svg><path d="M1 4h21" stroke="var(--edge)" stroke-width="1.4"/></svg>`)}${leg("unknown", `<svg><path d="M1 4h21" stroke="var(--line-2)" stroke-width="1.4" stroke-dasharray="2 4"/></svg>`)}<span class="hint muted">선 = 노드가 리소스를 쓰는 곳</span></div></div>`;
}
function wire(A) {
  const g = $("#ixg"), svg = $("#ixw"); if (!g || !svg) return;
  const gr = g.getBoundingClientRect(); let h = "";
  const R = (el) => { const r = el.getBoundingClientRect(); return { l: r.left - gr.left, r: r.right - gr.left, y: (r.top + r.bottom) / 2 - gr.top, t: r.top - gr.top, b: r.bottom - gr.top, cx: (r.left + r.right) / 2 - gr.left }; };
  const el = (id) => id.startsWith("np-") ? document.getElementById(id) : g.querySelector(`[data-r="${CSS.escape(id.replace(/^v:/, ""))}"]`);
  const rel = relSet(A);
  for (const [a, b, c] of A.wires) {
    const ea = el(a), eb = el(b); if (!ea || !eb || !IX.conf[c]) continue;
    const v = a.startsWith("v:"), A1 = R(ea), B = R(eb);
    const x1 = v ? A1.cx : A1.r, y1 = v ? A1.b : A1.y, x2 = v ? B.cx : B.l, y2 = v ? B.t : B.y;
    const hot = rel && rel.has(b) && (rel.has(a) || rel.has(a.replace(/^v:/, ""))) && (IX.sel === b || IX.sel === a.replace(/^v:/, "") || IX.node);
    const d = v ? `M${x1} ${y1} L${x2} ${y2}` : `M${x1} ${y1} C${x1 + 60} ${y1},${x2 - 60} ${y2},${x2} ${y2}`;
    h += `<path class="${c === "unknown" ? "unknown" : hot ? "hot" : ""}" d="${d}"/>` + (hot ? `<path class="flow" d="${d}"/>` : "");
  }
  svg.setAttribute("width", g.scrollWidth); svg.setAttribute("height", g.scrollHeight); svg.innerHTML = h;
}
const useRows = (list) => list.map(l => `<div class="use">${rwChip(l.rw)}<span class="p">${[...nodePath(l), ...(l.extra ? [l.extra] : [])].map((p, i, a) => (i ? `<span class="ar">›</span>` : "") + (i === a.length - 1 && l.extra ? `<b>${esc(p)}</b>` : esc(p))).join("")}</span><span></span><span class="lk">${loc(l.file, l.line, true)}${l.conf ? " " + cfChip(l.conf) : ""}</span></div>`).join("");
const drawerHead = (ic, title, chip, ref) => `<div class="ix-dh">${ic}<h2 title="${esc(title)}">${esc(title)}</h2>${chip || ""}<div class="act">${ref ? askBtn(ref, true) : ""}<button class="icon-btn" data-ix-close aria-label="닫기">${icon("x")}</button></div></div>`;
function resDrawer(id, A) {
  if (id.startsWith("ext.")) {
    const h = A.hosts.find(x => x.id === id); if (!h) return "";
    return drawerHead(lineIc("ext", 22), h.label, cfChip("inferred")) + `<div class="ix-d"><div class="dsec"><h3>${icon("graph")}Call 하는 노드 <span class="n num">${h.uses.length}</span></h3>${useRows(h.uses.map(u => ({ ...u, rw: "use", extra: u.label })))}</div>
      <div class="dsec"><div class="muted" style="font-size:12px">코드의 HTTP 주소입니다. 인프라 파일에는 정의가 없습니다.</div></div></div>`;
  }
  if (id.startsWith("code.")) {
    const ls = linksTo(id);
    return drawerHead(lineIc("code", 22), id.slice(5), cfChip("unknown")) + `<div class="ix-d"><div class="dsec"><h3>${icon("graph")}사용 노드 <span class="n num">${ls.length}</span></h3>${useRows(ls)}</div><div class="dsec"><div class="muted" style="font-size:12px">코드에서 이 라이브러리를 쓰지만 Terraform·compose·k8s 에 같은 종류의 리소스가 없습니다.</div></div></div>`;
  }
  const r = IXD.resources.find(x => x.id === id); if (!r) return "";
  let uses = linksTo(id).map(l => ({ ...l }));
  if (A && r === A.db) {  // a DB: the table each node touches says more than "uses the server"
    const tl = (IXD.links || []).filter(l => l.to.startsWith("table.")).map(l => ({ ...l, extra: l.to.slice(6) }));
    const has = new Set(tl.map(l => l.graph + "|" + l.node));
    uses = tl.concat(uses.filter(l => !has.has(l.graph + "|" + l.node)));
  }
  if (r.kind === "gateway") uses = uses.concat(A.aliases.flatMap(a => linksTo(a.id).map(l => ({ ...l, rw: "llm", extra: a.names.default }))));
  const env = IXD.env.filter(e => e.defined_in.some(d => d.ref === id));
  const tables = A && r === A.db ? IXD.tables : [];
  const others = IXD.resources.filter(x => x !== r && x.kind === r.kind && x.source !== r.source && ["terraform", "compose", "k8s"].includes(x.source));
  const attrsKO = { sku: "사양", version: "버전", replicas: "복제", port: "포트", image: "이미지", model: "모델", kind: "종류", schedule: "일정", profiles: "profile", extends: "extends", env_file: "env_file", source: "source", keys: "키", job: "job" };
  const nameRows = Object.entries(r.names || {}).map(([v, n]) => `<span>${v === "default" ? "기본값" : esc(v)}</span><span><span class="mono">${esc(n)}</span>${v !== "default" ? ` <span class="muted" style="font-size:11px">${esc(v)}.tfvars</span>` : r.conf !== "confirmed" ? " " + cfChip(r.conf) : ""}</span>`).join("");
  const attrRows = Object.entries(r.attrs || {}).filter(([k]) => attrsKO[k]).map(([k, v]) => `<span>${attrsKO[k]}</span><span class="mono">${esc(Array.isArray(v) ? v.join(", ") : v)}</span>`).join("");
  const files = [...new Set([r.file, ...env.flatMap(e => e.defined_in.filter(d => d.ref === id).map(d => d.file))].filter(Boolean))];
  const first = uses[0];
  return drawerHead(rIcon(r, 22), rTitle(r), cfChip(r.conf), `lgs://infra/${r.id}`) + `<div class="ix-d">
    <div class="dsec"><h3>${icon("graph")}사용 노드 <span class="n num">${uses.length}</span>${first ? `<span class="r"><button class="btn sm" data-goto='${esc(JSON.stringify({ tab: "map", graph: first.graph, node: first.node }))}'>지도에서 보기</button></span>` : ""}</h3>${useRows(uses) || `<div class="muted" style="font-size:12px">${IXD.static ? "정적 분석 모드라 노드 연결이 없습니다." : "이 리소스를 쓰는 노드를 찾지 못했습니다."}</div>`}</div>
    ${env.length ? `<div class="dsec"><h3>${icon("link")}연결</h3><div class="kv">${env.slice(0, 6).map(e => { const d = e.defined_in.find(d => d.ref === id); return `<span>환경 변수</span><span><span class="mono" style="font-weight:700">${esc(e.name)}</span>${e.kind === "secret" ? ` <span class="tg">${icon("lock")}시크릿</span>` : ""}${d?.secret ? ` <span class="tg">시크릿 참조</span>` : ""}</span>${e.read_by[0] ? `<span>읽는 코드</span><span>${loc(e.read_by[0].file, e.read_by[0].line, true)}</span>` : ""}`; }).join("")}</div></div>` : ""}
    <div class="dsec"><h3>${icon("layers")}정의 <span class="r">${brand(IXSRC[r.source]?.[1], 16)}</span></h3><div class="kv">${nameRows}${attrRows}${r.multi ? `<span>여러 개</span><span class="mono">${esc(r.multi)}</span>` : ""}<span>파일</span><span>${loc(r.file, r.line, true)}</span>
      ${others.map(o => `<span>${esc(IXSRC[o.source]?.[0] || o.source)}</span><span><span class="mono">${esc(rName(o, "default"))}</span> ${cfChip(o.conf)}</span>`).join("")}</div></div>
    ${tables.length ? `<div class="dsec"><details><summary>${icon("db")}테이블 <span class="n num">${tables.length}</span><span class="chev">${icon("chev")}</span></summary><div class="chips">${tables.map(t => `<button class="chip" data-ix-table="${esc(t.name)}">${esc(t.name)}</button>`).join("")}</div></details></div>` : ""}
    <div class="dsec"><details><summary>${icon("file")}출처 파일 <span class="n num">${files.length}</span><span class="chev">${icon("chev")}</span></summary><div class="srcl">${files.map(f => `<div>${loc(f, null, true)}</div>`).join("")}</div></details></div></div>`;
}
function nodeDrawer(key) {
  const [gid, name] = key.split("|");
  const ls = (IXD.links || []).filter(l => l.graph === gid && l.node === name);
  const n = G[gid]?.nodes.find(x => x.name === name);
  return drawerHead(lineIc("container", 22), [gLabel(gid), name].filter(Boolean).join(" › "), "", `lgs://node/${displayName(G[gid] || { id: gid })}#${name}`) + `<div class="ix-d">
    <div class="dsec"><h3>${icon("cloud")}사용 리소스 <span class="n num">${ls.length}</span><span class="r"><button class="btn sm" data-goto='${esc(JSON.stringify({ tab: "map", graph: gid, node: name }))}'>지도에서 보기</button></span></h3>${ixNodeRows(ls)}</div>
    ${n?.env?.length ? `<div class="dsec"><h3>${icon("link")}읽는 환경 변수 <span class="n num">${n.env.length}</span></h3><div class="chips">${n.env.map(e => `<button class="chip" data-ix-env="${esc(e.name)}">${esc(e.name)}</button>`).join("")}</div></div>` : ""}</div>`;
}
function ixNodeRows(ls) {
  // the same kind of store defined by several sources (Terraform and compose) is one row
  const grp = {};
  for (const l of ls) {
    const r = IXD.resources.find(x => x.id === l.to);
    const k = (r ? r.kind + "|" + rTitle(r) : l.to) + "|" + l.rw;
    const g = grp[k] ||= { ...l, srcs: [] };
    if (r) g.srcs.push(r.source);
    if (l.conf === "confirmed") g.conf = "confirmed";
  }
  return Object.values(grp).map(l => {
    const r = IXD.resources.find(x => x.id === l.to);
    const name = l.to.startsWith("table.") ? l.to.slice(6) : r ? rTitle(r) : l.to.replace(/^code\./, "");
    const ic = l.to.startsWith("table.") ? lineIc("database", 20) : r ? rIcon(r, 20) : lineIc("code", 20);
    return `<div class="row">${ic}<b>${esc(name)}</b>${rwChip(l.via === "llm" ? "llm" : l.rw)}${cfChip(l.conf)}<span class="s">${esc([...(l.chain || []).map(c => c.split(" (")[0]), l.file ? `${l.file}:${l.line}` : ""].filter(Boolean).join(" · "))}${l.srcs.length ? " · " + esc([...new Set(l.srcs)].map(x => IXSRC[x]?.[0] || x).join(", ")) : ""}</span></div>`;
  }).join("");
}

/* DB schema */
function dbView() {
  if (!IXD.tables.length) return `<div class="ix-canvas"><div class="ix-empty" style="display:block;padding:40px"><p class="muted">Alembic 마이그레이션, SQLAlchemy·SQLModel 모델, SQL 문자열에서 테이블을 찾지 못했습니다.</p></div></div>`;
  const head = (IXD.coverage.alembic_heads || [])[0];
  const kinds = { alembic: "Alembic", orm: "ORM", table: "Table()", sql: "SQL 문자열", sqlfile: ".sql" };
  const tcard = (t) => {
    const src = [...new Set(t.sources.map(s => kinds[s.kind] || s.kind))];
    const lk = tableLinks(t.name);
    const shown = t.columns.slice(0, 14);
    return `<div class="tb${IX.sel === "table." + t.name ? " sel" : ""}${t.conf !== "confirmed" ? " inferred" : ""}" id="tb-${esc(t.name)}" data-ix-table="${esc(t.name)}" role="button" tabindex="0">
      <div class="th">${icon("db")}<b title="${esc((t.schema ? t.schema + "." : "") + t.name)}">${esc((t.schema ? t.schema + "." : "") + t.name)}</b><span class="r"><span class="tg">${esc(src[0] === "Alembic" && src.includes("ORM") ? "ORM" : src[0])}</span><span class="tg num">${t.columns.length}열</span></span></div>
      ${shown.map(c => `<div class="c${head && c.added_in === head ? " new" : ""}" data-col="${esc(t.name + "." + c.name)}"><span class="k${c.fk ? " fk" : ""}">${c.pk ? "PK" : c.fk ? "FK" : ""}</span><span class="n">${esc(c.name)}</span><span class="t">${esc(c.type || "")}</span></div>`).join("") || `<div class="more">열 정보 없음 (SQL 문자열에서만 봤습니다)</div>`}
      ${t.columns.length > shown.length ? `<div class="more">+${t.columns.length - shown.length}열</div>` : ""}
      <div class="ft">${lk.length ? lk.map(l => `<span class="tg">${rwChip(l.rw)} ${esc(nodePath(l).join(" › "))}</span>`).join("") : `<span class="tg">노드 없음</span>`}</div></div>`;
  };
  const revs = new Set(IXD.tables.flatMap(t => t.sources.filter(s => s.kind === "alembic").map(s => s.rev))).size;
  const orms = IXD.tables.filter(t => t.sources.some(s => s.kind === "orm")).length;
  return `<div class="ix-canvas flexcol"><div class="er" id="er">${IXD.tables.map(tcard).join("")}<svg class="ix-wires" id="erw" aria-hidden="true"></svg></div>
    <div class="cvleg filt"><span><span style="width:10px;height:10px;box-shadow:inset 3px 0 0 var(--ok)"></span>마지막 마이그레이션에서 추가</span><span id="erOwn" data-private style="display:none"><span style="width:22px;border-top:2px dashed var(--muted)"></span>DB에만 있는 FK</span><span>마이그레이션 ${revs} · ORM 모델 ${orms}</span></div></div>`;
}
function erWire() {
  const g = $("#er"), svg = $("#erw"); if (!g || !svg) return;
  const gr = g.getBoundingClientRect(); let h = "";
  const R = (el) => { const r = el.getBoundingClientRect(); return { l: r.left - gr.left, r: r.right - gr.left, y: (r.top + r.bottom) / 2 - gr.top }; };
  for (const t of IXD.tables) for (const c of t.columns) {
    if (!c.fk) continue;
    const [tt, tc] = (() => { const p = c.fk.split("."); return [p.at(-2), p.at(-1)]; })();
    const a = g.querySelector(`[data-col="${CSS.escape(t.name + "." + c.name)}"]`), b = g.querySelector(`[data-col="${CSS.escape(tt + "." + tc)}"]`);
    if (!a || !b) continue;
    const A = R(a), B = R(b), hot = IX.sel === "table." + t.name || IX.sel === "table." + tt;
    const left = Math.abs(A.l - B.l) < 40;
    const d = left ? `M${A.l} ${A.y} C${A.l - 46} ${A.y},${B.l - 46} ${B.y},${B.l} ${B.y}` : A.l > B.l ? `M${A.l} ${A.y} C${A.l - 40} ${A.y},${B.r + 40} ${B.y},${B.r} ${B.y}` : `M${A.r} ${A.y} C${A.r + 40} ${A.y},${B.l - 40} ${B.y},${B.l} ${B.y}`;
    h += `<path class="${hot ? "hot" : ""}" d="${d}"/><circle cx="${left || A.l <= B.l ? B.l : B.r}" cy="${B.y}" r="3.5" fill="var(--${hot ? "accent" : "edge"})"/>`;
  }
  let own = 0;  // foreign keys only a connected database has, between columns that are drawn here
  const box = (x, y) => [...g.querySelectorAll("[data-col]")].find(e => e.dataset.col.toLowerCase() === `${x}.${y}`.toLowerCase());
  for (const [t, c, tt, tc] of DBV.pairs()) {
    const a = box(t, c), b = box(tt, tc), at = a && IXD.tables.find(x => x.name.toLowerCase() === t.toLowerCase()); if (!a || !b || a === b || at?.columns.find(x => x.name.toLowerCase() === c.toLowerCase())?.fk) continue;
    const A = R(a), B = R(b), left = Math.abs(A.l - B.l) < 40, x1 = left || A.l > B.l ? A.l : A.r, x2 = left || A.l <= B.l ? B.l : B.r, k = left || A.l > B.l ? -42 : 42;
    own++; h += `<path class="own" d="M${x1} ${A.y} C${x1 + k} ${A.y},${x2 + (left ? k : -k)} ${B.y},${x2} ${B.y}"/><circle cx="${x2}" cy="${B.y}" r="3.5" fill="var(--edge)"/>`;
  }
  const lg = $("#erOwn"); if (lg) lg.style.display = own ? "" : "none";
  svg.setAttribute("width", g.scrollWidth); svg.setAttribute("height", g.scrollHeight); svg.innerHTML = h;
}
function tableDrawer(name) {
  const t = IXD.tables.find(x => x.name === name); if (!t) return "";
  const lk = tableLinks(name);
  const alem = t.sources.filter(s => s.kind === "alembic");
  const added = t.columns.filter(c => c.added_in);
  const pk = t.columns.filter(c => c.pk).length, fk = t.columns.filter(c => c.fk).length;
  return drawerHead(lineIc("database", 22), (t.schema ? t.schema + "." : "") + t.name, cfChip(t.conf), `lgs://infra/table.${t.name}`) + `<div class="ix-d">
    <div class="dsec"><h3>${icon("graph")}사용 노드 <span class="n num">${lk.length}</span></h3>${useRows(lk) || `<div class="muted" style="font-size:12px">${IXD.static ? "정적 분석 모드라 노드 연결이 없습니다." : "이 테이블을 쓰는 노드를 찾지 못했습니다."}</div>`}</div>
    <div class="dsec"><h3>${icon("layers")}열 <span class="n num">${t.columns.length}</span><span class="r muted" style="font-size:11.5px">PK ${pk} · FK ${fk}</span></h3>
      <table class="ctab"><thead><tr><th>이름</th><th>타입</th><th>키</th><th>NULL</th></tr></thead><tbody>${t.columns.map(c => `<tr><td class="m" style="font-weight:600">${esc(c.name)}</td><td class="m muted">${esc(c.type || "")}</td><td>${c.pk ? `<span class="pk">PK</span>` : c.fk ? `<span class="fk">FK → ${esc(c.fk)}</span>` : ""}</td><td class="muted">${c.pk ? "" : c.null === false ? "아니요" : "예"}</td></tr>`).join("")}</tbody></table></div>
    ${alem.length || added.length ? `<div class="dsec"><h3>${icon("clock")}변경 이력 <span class="n num">${alem.length + added.length}</span></h3>${alem.map(s => `<div class="use"><span class="tg mono">${esc(s.rev || "")}</span><span class="p">생성</span><span></span><span class="lk">${loc(s.file, s.line, true)}</span></div>`).join("")}${added.map(c => `<div class="use"><span class="tg mono">${esc(c.added_in)}</span><span class="p">+ ${esc(c.name)}</span></div>`).join("")}</div>` : ""}
    <div class="dsec"><details><summary>${icon("file")}출처 <span class="n num">${t.sources.length}</span><span class="chev">${icon("chev")}</span></summary><div class="srcl">${t.sources.map(s => `<div><span class="tg">${esc({ alembic: "Alembic", orm: "ORM", table: "Table()", sql: "SQL", sqlfile: ".sql" }[s.kind] || s.kind)}</span>${esc(s.class || "")}${loc(s.file, s.line, true)}</div>`).join("")}</div></details></div></div>`;
}

/* env */
const EK = { secret: ["lock", "시크릿"], address: ["globe", "주소"], config: ["gear", "설정"] };
const ekChip = (k) => `<span class="ek ${k}">${icon(EK[k][0])}${EK[k][1]}</span>`;
const defTags = (e) => [...new Set(e.defined_in.map(d => d.source))].map(s => s === "template" ? `<span class="tg">${esc(e.defined_in.find(d => d.source === s).file.split("/").pop())}</span>` : `<span class="tg">${brand(IXSRC[s]?.[1], 12)}${esc(IXSRC[s]?.[0] || s)}</span>`).join("");
// does it have to be set: from how the code reads it (an older map, or a name only an SDK reads, does not say)
const envTags = (e) => "required" in e ? needTags(e, "env") : "";
function envView() {
  const list = IXD.env.filter(e => IX.envf === "all" || (IX.envf === "warn" ? envWarn(e) : e.kind === "secret"));
  const rank = (e) => (envWarn(e) ? 0 : 1) * 2 + (e.read_by.length ? 0 : 1);
  return `<div class="ix-canvas" style="background:var(--surface)"><table class="et" data-terms><thead><tr><th>이름</th><th></th><th>종류</th><th>읽는 코드</th><th>정의된 곳</th><th>연결 리소스</th></tr></thead><tbody>
    ${one(list.slice().sort((a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name)).map(e => { const w = envWarn(e); return `<tr class="${IX.sel === "env." + e.name ? "sel" : ""}${w && !e.flags.includes("sdk") ? " warn" : ""}" data-ix-env="${esc(e.name)}" tabindex="0"><td class="nm">${w ? icon("warn") + " " : ""}${esc(e.name)}${defOf(e, 40)}</td><td>${envTags(e)}</td><td>${ekChip(e.kind)}</td>
      <td>${e.read_by[0] ? loc(e.read_by[0].file, e.read_by[0].line, true) + (e.read_by.length > 1 ? ` <span class="muted">+${e.read_by.length - 1}</span>` : "") : e.flags.includes("sdk") ? `<span class="tg">SDK 가 읽음</span>` : `<span class="muted">—</span>`}</td>
      <td><div class="def">${defTags(e)}${w ? `<span class="why">${w}</span>` : ""}</div></td><td class="res">${esc(envRes(e))}</td></tr>`; }).join("")) || `<tr><td colspan="6" class="muted">해당하는 환경 변수가 없습니다.</td></tr>`}
    </tbody></table></div>`;
}
function envDrawer(name) {
  const e = IXD.env.find(x => x.name === name); if (!e) return "";
  const w = envWarn(e);
  const lead = e.flags.includes("missing_in_deploy") ? "코드는 읽지만 Terraform·compose·k8s 에 없습니다." : e.flags.includes("unused") ? "정의는 있지만 읽는 코드가 없습니다." : e.flags.includes("dynamic") ? "코드가 변수로 이름을 만들어 읽습니다. 이름을 다 알 수는 없습니다." : e.flags.includes("sdk") ? "SDK 가 직접 읽는 이름입니다." : "";
  const nodes = []; M.graphs.forEach(g => g.nodes.forEach(n => (n.env || []).forEach(x => { if (x.name === name) nodes.push({ graph: g.id, node: n.name, file: x.file, line: x.line, rw: "read" }); })));
  const seen = new Set(nodes.map(x => x.graph + "|" + x.node));
  (IXD.links || []).filter(l => (l.env || []).includes(name) && !seen.has(l.graph + "|" + l.node + "|" + l.to)).forEach(l => { seen.add(l.graph + "|" + l.node + "|" + l.to); const r = IXD.resources.find(r => r.id === l.to); if (!r || ixVisible().includes(r)) nodes.push({ ...l, extra: r ? rTitle(r) : l.to }); });
  return drawerHead(`<span class="li ops" style="width:22px;height:22px">${icon(EK[e.kind][0])}</span>`, e.name, w ? `<span class="chip warn">${icon("warn")}확인 필요</span>` : ekChip(e.kind), `lgs://infra/${e.name}`) + `<div class="ix-d">
    ${lead ? `<div class="dsec"><div class="lead">${lead}</div></div>` : ""}
    ${"required" in e ? `<div class="dsec"><div class="vfill" data-terms>${one(envTags(e))}${defOf(e)}</div>${e.differ ? `<p class="qhelp">읽는 곳마다 다릅니다. 위에는 가장 엄격한 쪽을 적었습니다.</p>` : ""}${e.set_at ? `<span class="vchk">프로그램이 직접 값을 넣는 곳이 있습니다 ${srcBtn(e.set_at)}</span>` : ""}</div>` : ""}
    <div class="dsec"><h3>${icon("graph")}영향 받는 노드 <span class="n num">${nodes.length}</span></h3>${useRows(nodes) || `<div class="muted" style="font-size:12px">호출 경로에서 읽는 노드를 찾지 못했습니다.</div>`}</div>
    <div class="dsec"><h3>${icon("code")}읽는 코드 <span class="n num">${e.read_by.length}</span></h3>${e.read_by.map(r => `<div class="use"><span class="tg">${r.via ? esc(r.via) : "env"}</span><span class="p">${loc(r.file, r.line, true)}${"required" in r ? ` ${defOf(r, 60)} ${envTags(r)}` : r.default ? ` <span class="muted" style="font-family:var(--body)">기본값 있음</span>` : ""}${r.side ? ` <span class="tg">테스트 · 제외한 폴더</span>` : r.off ? ` <span class="tg">실행이 쓰지 않는 파일</span>` : ""}</span></div>${r.named ? `<span class="vchk">이름이 적힌 곳 ${srcBtn(r.named)}</span>` : ""}${r.check ? `<span class="vchk">비어 있으면 멈추는 코드 ${srcBtn([r.file, r.check])}</span>` : ""}`).join("") || `<div class="muted" style="font-size:12px">없음</div>`}</div>
    <div class="dsec"><h3>${icon("layers")}정의된 곳 <span class="n num">${e.defined_in.length}</span></h3><div class="kv">${e.defined_in.map(d => `<span>${esc(IXSRC[d.source]?.[0] || d.source)}</span><span>${loc(d.file, d.line, true)}${d.ref ? ` → ${esc(rTitle(IXD.resources.find(r => r.id === d.ref) || { label: d.ref }))}` : ""}${d.secret ? ` <span class="tg">시크릿 참조</span>` : ""} ${d.conf !== "confirmed" ? cfChip(d.conf) : ""}</span>`).join("") || `<span>없음</span><span></span>`}</div></div>
    <div class="dsec"><div class="muted" style="font-size:12px">값은 읽지도 저장하지도 않습니다.</div></div></div>`;
}

/* empty: no infra file in the repo */
function emptyView() {
  const read = IXD.env.filter(e => e.read_by.length);
  const data = (IXD.links || []).filter(l => !l.to.startsWith("litellm.") && l.via !== "llm");
  const hosts = httpHosts();
  const look = [["terraform", "Terraform", "*.tf · *.tf.json"], ["docker", "Docker", "Dockerfile · compose"], ["kubernetes", "Kubernetes", "매니페스트 · Kustomize"], ["githubactions", "CI", ".github/workflows"], [null, "데이터", "Alembic · ORM · SQL", "db"], [null, "환경 변수", ".env.example", "lock"]];
  return `<div class="ix-empty"><div class="panel hero"><span class="bigic">${icon("cloud")}</span><h2>인프라 파일이 없습니다</h2><p>아래 파일을 찾지 못했습니다. 코드에서 찾은 연결은 오른쪽에 있습니다.</p>
      <div class="look">${look.map(([b, l, s, ic]) => `<div>${b ? brand(b, 20) : `<span class="li ops" style="width:20px;height:20px">${icon(ic)}</span>`}<span>${l}<small>${s}</small></span></div>`).join("")}</div></div>
    <div class="panel"><div class="panel-h">${icon("code")}<h2>코드에서 찾은 연결</h2>${cfChip("inferred")}</div><div class="ix-d">
      <div class="dsec"><h3>${icon("link")}환경 변수 <span class="n num">${read.length}</span></h3>${read.some(e => "required" in e) ? `<div data-terms>${one(folded(read.map(e => `<div class="use envr"><span class="p">${esc(e.name)}${defOf(e, 40)}</span>${envTags(e)}</div>`), 8, "개"))}</div>` : moreChips(read.map(e => e.name), 6, (x) => `<span class="chip field">${esc(x)}</span>`)}</div>
      <div class="dsec"><h3>${icon("db")}데이터 저장소 <span class="n num">${data.length}</span></h3>${useRows(data.map(l => ({ ...l, extra: l.to.replace(/^(table|code)\./, "") }))) || `<div class="muted" style="font-size:12px">${IXD.static ? "정적 분석 모드라 찾지 않았습니다." : "없습니다"}</div>`}</div>
      <div class="dsec"><h3>${icon("http")}외부 주소 <span class="n num">${hosts.length}</span></h3><div class="srcl">${hosts.map(h => `<div>${icon("globe")}<span class="mono">${esc(h.host)}</span><span class="w">${esc(h.uses[0].file || "")}:${h.uses[0].line ?? ""}</span></div>`).join("") || `<span class="muted">없습니다</span>`}</div></div></div></div></div>`;
}

function bindInfra() {
  const v = $("#v-infra");
  v.onclick = (e) => {
    const t = e.target;
    const q = (s) => t.closest(s);
    if (q("[data-ix]")) { IX.sel = null; IX.node = null; IX.menu = false; go({ tab: "infra", ix: q("[data-ix]").dataset.ix }); return; }
    if (q("[data-ix-files]")) { IX.files = !IX.files; renderInfra(); return; }
    if (IX.files && !q(".filepop")) { IX.files = false; renderInfra(); }
    if (q("[data-ix-menu]")) { IX.menu = !IX.menu; renderInfra(); return; }
    if (q("[data-ix-base]")) { const [s, vv] = q("[data-ix-base]").dataset.ixBase.split("|"); IX.base = ixBases().find(b => b.s === s && b.v === vv); IX.menu = false; IX.sel = null; renderInfra(); return; }
    if (IX.menu && !q(".srcmenu")) { IX.menu = false; renderInfra(); return; }
    if (q("[data-ix-conf]")) { const k = q("[data-ix-conf]").dataset.ixConf; IX.conf[k] = !IX.conf[k]; renderInfra(); return; }
    if (q("[data-ix-envf]")) { IX.envf = q("[data-ix-envf]").dataset.ixEnvf; renderInfra(); return; }
    if (q("[data-ix-close]")) { IX.sel = null; IX.node = null; if (IX.sub === "env") go({ tab: "infra", ix: "env" }); else renderInfra(); return; }
    if (q("[data-ix-table]") && IX.sub !== "db" && DV.open(q("[data-ix-table]").dataset.ixTable)) return;  // a table chip of Deployment
    if (q("[data-ix-table]") && !q(".loc, .code-btn")) { IX.sel = "table." + q("[data-ix-table]").dataset.ixTable; if (IX.sub === "db") renderInfra(); else go({ tab: "infra", ix: "db/~rel" }); return; }
    if (q("[data-ix-env]") && !q(".loc, .code-btn")) { go({ tab: "infra", ix: "env/" + encodeURIComponent(q("[data-ix-env]").dataset.ixEnv) }); return; }
    if (q("[data-ix-node]")) { const k = q("[data-ix-node]").dataset.ixNode; IX.node = IX.node === k ? null : k; IX.sel = null; renderInfra(); return; }
    if (q("[data-r]") && !q(".loc, .code-btn")) { const id = q("[data-r]").dataset.r; IX.sel = IX.sel === id ? null : id; IX.node = null; renderInfra(); }
  };
  v.onkeydown = (e) => { if ((e.key === "Enter" || e.key === " ") && e.target.matches("[data-ix-table], [data-ix-env], .hd[data-r]")) { e.preventDefault(); e.target.click(); } };
}
let ixResizeT = 0;
addEventListener("resize", () => { clearTimeout(ixResizeT); ixResizeT = setTimeout(() => { if (S.tab === "infra" && (IX.sub === "arch" || S.ix === "db/~rel")) renderInfra(); }, 120); });  // only the two that draw wires

/* ---------- the map side: node panel section, legend chip ---------- */
const IXN = new Map();  // node object -> number of infra links (legend filter "n:infra")
if (IXD) M.graphs.forEach(g => g.nodes.forEach(n => { const c = (IXD.links || []).filter(l => l.graph === g.id && l.node === n.name).length; if (c) IXN.set(n, c); }));
function infraNodeSec(g, n) {
  if (!IXD) return "";
  const ls = (IXD.links || []).filter(l => l.graph === g.id && l.node === n.name);
  const tabs = DV.ofNode(g, n);
  if (!ls.length && !(n.env || []).length && !tabs) return "";
  return `<div class="sec isec2"><h3>${icon("cloud")}Infra <span class="n num">${ls.length}</span><button class="go" data-ix-open="${esc(DV.nodePos(g.id, n.name))}">Infra에서 보기</button></h3>${ixNodeRows(ls)}${tabs}
    ${(n.env || []).length ? `<div class="envl">env ${n.env.map(e => `<span class="mono">${esc(e.name)}</span>`).join(", ")}</div>` : ""}</div>`;
}
document.addEventListener("click", (e) => { const b = e.target.closest("[data-ix-open]"); if (b) go({ tab: "infra", ix: b.dataset.ixOpen }); });
