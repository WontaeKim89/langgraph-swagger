/* ---------- Infra › Storage, Models, APIs, By node, Disconnected (model.data: dbmap.py, resources.py) ----------
   Storage: a list by type, then one storage: its tables on the left, the chosen one on the right (Schema, State fields, Used in and,
   once connected, Data) under a bar that stays (db_view.js: the connection, the structure of the database, the Query screen, the change that waits).
   The tables LangGraph keeps the State in also list the State fields and why one may grow, each reason with its place in the code.
   Real sizes only ever come from a query result the user pastes: read here, kept in this page (or on this computer when the user
   asks), never sent anywhere. The place on the screen is one string, S.ix ("db/<storage>/<table>", "md/<n>", "nd/<node>"). */
const DV = (() => {
  const OLD = !M.data || !(M.data.v >= 2);  // a map an older version made: no models, APIs, purposes
  const TYPES = { mongo: "Document", cosmos: "Document", redis: "Key-value", blob: "Object", qdrant: "Vector", chroma: "Vector", pinecone: "Vector", milvus: "Vector", elastic: "Vector", search: "Vector", weaviate: "Vector", mem0: "Vector" };
  const D = M.data ? { models: [], apis: [], off: [], ...M.data, stores: M.data.stores.map(s => ({ kind: s.id, type: TYPES[s.id] || "Relational", ...s })), tables: M.data.tables.map(t => ({ s: t.db, ...t })) } : null;
  // the checkpointer keeps a field by its name: the same name in two State classes is one row
  const CK = (() => {
    const m = new Map(), add = (a, b, k) => { b.forEach(x => { if (!a.some(y => k(y) === k(x))) a.push(x); }); return a; };
    for (const c of D?.ck?.fields || []) { const o = m.get(c.n); if (!o) { m.set(c.n, { ...c, w: [...c.w], r: [...c.r], again: [...c.again], why: [...c.why], sites: [c.site] }); continue; } for (const k of ["w", "r", "again"]) add(o[k], c[k], x => x.who); add(o.why, c.why, x => x.k); add(o.sites, [c.site], String); o.lv = Math.max(o.lv, c.lv); o.api ||= c.api; o.red ||= c.red; }
    return [...m.values()].sort((a, b) => b.lv - a.lv);
  })();
  const ic = (d, w = 15) => `<svg viewBox="0 0 24 24" width="${w}" height="${w}" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${d}</svg>`;
  const I = { find: '<circle cx="11" cy="11" r="6.5"/><path d="m16 16 4.5 4.5"/>', warn: '<path d="M12 4 2.8 20h18.4zM12 10v4.5M12 17.4v.1"/>', x: '<path d="m6 6 12 12M18 6 6 18"/>', chev: '<path d="m9 6 6 6-6 6"/>', rul: '<path d="M4 19V9M10 19V5M16 19v-7M21 19H3"/>', copy: '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V4H4v12h4"/>', tb: '<path d="M4 5h16v14H4zM4 10h16M10 10v9"/>', key: '<circle cx="8" cy="15" r="4"/><path d="m11 12 8-8M16 7l3 3"/>', ln: '<path d="M9 15 15 9M8 11l-2 2a3.5 3.5 0 0 0 5 5l2-2M16 13l2-2a3.5 3.5 0 0 0-5-5l-2 2"/>', w: '<path d="M4 20h4L19 9l-4-4L4 16z"/>', r: '<path d="M3 12s3.5-6 9-6 9 6 9 6-3.5 6-9 6-9-6-9-6z"/><circle cx="12" cy="12" r="2.5"/>', trash: '<path d="M4 7h16M9 7V4h6v3M6.5 7l1 13h9l1-13"/>' };
  const MARK = { postgres: "postgresql", mysql: "mysql", sqlite: "sqlite", mongo: "mongodb", redis: "redis", qdrant: "qdrant", elastic: "elasticsearch" };
  const LINE = { blob: "storage", search: "search", storage: "storage", observability: "observability" };
  const mark = (id, w = 30) => MARK[id] ? brand(MARK[id], w) : lineIc(IXK[LINE[id]] ? LINE[id] : "database", w);
  const KIND = { node: "Node", tool: "Tool", api: "API", start: "Start", lib: "Auto", fn: "Function" };
  const base = (f) => String(f || "").split("/").pop();
  const X = { q: "", qs: "", f: "", b: "schema", ty: "All", more: false, dlg: "", big: false, paste: "", err: "", sizes: null, grow: null, saved: "", made: 0 };

  /* ---- the model as this screen needs it ---- */
  const savers = (D?.savers || []).filter(s => s.how !== "store"), live = savers.filter(s => s.how !== "memory"), pg = live.some(s => s.kind === "postgres");
  const whole = live.length && live.every(s => s.how === "whole");
  const isCk = (t) => !!t.lib && t.lib !== "store" && !/migrations$|^vectors$/.test(t.lib);
  const STATE = { n: "State", lib: "none", cols: [], acc: [], s: "ck", db: "ck" };  // no database keeps the State: its fields still have a page
  const split = (t) => ["postgres", "mysql"].includes(t.db);
  const state = (t) => t === STATE || isCk(t) && (t.lib !== "checkpoints" || !split(t));  // which tables list State fields
  const ST = (D?.stores || []).map(s => ({ ...s, t: D.tables.filter(t => t.s === s.id) })).filter(s => s.t.length || s.conn.length);
  const saved = D?.tables.find(t => isCk(t) && state(t));  // where the State fields are listed
  const TOTAL = (D?.tables || []).length;

  // one node function drawn in several graphs is one row (its graphs in `gs`), the main graph's name first
  const FID = new Map();
  const nodeId = (full) => { if (!FID.has(full)) { const [g, n] = full.split(" › "), f = G[g]?.nodes.find(x => x.name === n)?.func; FID.set(full, f?.file ? `node|${n}|${f.file}:${f.line}` : `node|${full}`); } return FID.get(full); };
  // one row of who: "main › book" drawn in three graphs is one name
  const label = (k, n) => k === "node" ? (() => { const [g, x] = n.split(" › "); return [gLabel(g), x].filter(Boolean).join(" › ") || n; })() : n;
  const WC = new Map();
  function people(a) {  // who does this access: [{ k, n, gs }]
    if (WC.has(a)) return WC.get(a);
    const m = new Map();
    for (const [k, n] of a.who) { const id = k === "node" ? nodeId(n) : `${k}|${n}`, u = m.get(id); if (!u) m.set(id, { k, n, gs: [n] }); else if (!u.gs.includes(n)) { u.gs.push(n); if (G[n.split(" › ")[0]]?.kind === "main") u.n = n; } }
    const l = m.size ? [...m.values()] : [{ k: "fn", n: a.fn || base(a.at[0]), gs: [] }];
    WC.set(a, l); return l;
  }
  const rwOf = (a) => a.rw === "both" ? ["write", "read"] : [a.rw];
  const uniq = (l, key = (x) => x) => { const m = new Map(); for (const x of l) if (!m.has(key(x))) m.set(key(x), x); return [...m.values()]; };
  const who = (acc) => uniq(acc.flatMap(people), u => u.k === "node" ? nodeId(u.n) : `${u.k}|${u.n}`);
  // which accesses touch a column: a write by what it sets, a read by what it gets back or filters on
  const hits = (a, rw, c) => rw === "write" ? rwOf(a).includes("write") && (a.cols.includes(c) || a.cols.includes("*")) : rwOf(a).includes("read") && (a.cols.includes(c) || a.cols.includes("*")) || !!a.cond?.includes(c);
  const unsure = (a) => a.some || !a.cols.length && !a.drop && !a.op;

  /* ---- why a State field is worth a look: what the code shows, with the place. Never a size. ---- */
  const WHY = {
    double: (w) => w.loop ? "반복하는 구간에서 State를 통째로 반환해, 돌 때마다 이 목록이 2배" : `State를 통째로 반환하는 노드를 한 번에 ${w.n}개까지 지나며, 그때마다 이 목록이 2배`,
    append: (w) => `이어 붙이는 필드인데 State를 통째로 반환하는 노드가 ${w.n}개`,
    messages: () => "대화 메시지가 계속 쌓이는 필드", docs: () => "검색한 문서 본문이 들어가는 타입", table: () => "표 전체가 들어가는 타입", bytes: () => "파일 바이트가 들어가는 타입", api: () => "API 응답 전체를 넣는 코드" };
  const why = (w) => (WHY[w.k] || (() => w.k))(w);
  const lk = (at) => at?.[0] ? epLink(at) : "";
  const LONG = (at) => !at?.[0] ? "" : IN_APP ? `<button class="ep-src" data-sites="${esc(JSON.stringify([at]))}" aria-label="코드 보기 ${esc(at.join(":"))}">${esc(`${at[0]}${at[1] ? ":" + at[1] : ""}`)}</button>` : `<span class="ep-src">${esc(`${at[0]}${at[1] ? ":" + at[1] : ""}`)}</span>`;
  const at0 = (at) => at?.[0] ? `${base(at[0])}${at[1] ? ":" + at[1] : ""}` : "";

  /* ---- sizes from a pasted result ---- */
  const LIM = 1 << 20, ROWS = 5000;
  const size = (n) => n >= 1073741824 ? `${(n / 1073741824).toFixed(1)} GB` : n >= 1048576 ? `${Math.round(n / 1048576)} MB` : n >= 1024 ? `${Math.round(n / 1024)} KB` : `${n} B`;
  const splitCsv = (l) => { const o = []; let c = "", q = false; for (let i = 0; i < l.length; i++) { const ch = l[i]; if (q) { if (ch === '"') { if (l[i + 1] === '"') { c += '"'; i++; } else q = false; } else c += ch; } else if (ch === '"' && !c) q = true; else if (ch === ",") { o.push(c); c = ""; } else c += ch; } return [...o, c]; };
  // the tables of a paste, found by the names in their heading: psql's "a | b", tabs (DBeaver, pgAdmin), CSV
  function readTables(v, heads) {
    const out = []; let cur = null;
    for (const raw of v.split(/\r?\n/)) {
      const l = raw.trim(); if (!l) { cur = null; continue; }
      if (/^[-+\s|=]+$/.test(l) && l.includes("-")) continue;
      const cut = (sep) => (sep === "," ? splitCsv(l) : (sep === "|" && /^\|.*\|$/.test(l) ? l.slice(1, -1) : l).split(sep)).map(x => x.trim().replace(/^"(.*)"$/, "$1"));
      const sep = ["|", "\t", ","].find(s => { const c = cut(s).map(x => x.toLowerCase()); return heads.some(h => h.every(n => c.includes(n))); });
      if (sep) { cur = { sep, head: cut(sep).map(x => x.toLowerCase()), rows: [] }; out.push(cur); continue; }
      if (!cur) continue;
      const c = cut(cur.sep); if (c.length === cur.head.length) cur.rows.push(Object.fromEntries(cur.head.map((h, i) => [h, c[i]]))); else if (!/^\(\d+ (rows?|행)\)$/.test(l)) cur.bad = (cur.bad || 0) + 1;
    }
    return out;
  }
  class Bad extends Error {}
  const num = (v, col) => {
    if (/^\d{1,16}$/.test(v)) return +v;
    if (/^\d{1,3}(,\d{3})+$/.test(v)) return +v.replace(/,/g, "");
    if (v === "" || /^(null|\(null\))$/i.test(v)) return 0;
    if (/^[\d.,]+\s*(b|bytes|[kmgt]i?b)$/i.test(v)) throw new Bad(`${col} 열에 단위가 붙어 있습니다 (${v.slice(0, 20)}). 어떤 단위로 계산한 값인지 알 수 없어 넣지 않았습니다. 복사한 쿼리의 결과를 바이트 숫자 그대로 붙여넣으세요.`);
    throw new Bad(`${col} 열에 바이트 숫자가 아닌 값이 있습니다 (${v.slice(0, 20)}).`);
  };
  const H1 = ["channel", "stored_bytes", "max_bytes"], H2 = ["channel", "step", "bytes"], H0 = ["table", "heap_bytes", "toast_bytes"], HW = ["week", "sample_rows"];
  const CKT = { checkpoint_blobs: 1, checkpoint_writes: 1, checkpoints: 1 };
  const missing = (v, need) => { const low = v.toLowerCase(), no = need.filter(n => !new RegExp(`(^|[^a-z_])${n}([^a-z_]|$)`, "m").test(low)); return no.length && no.length < need.length ? `결과에 ${no.join(", ")} 열이 없습니다. 쿼리를 고치지 말고 그대로 실행한 결과를 붙여넣으세요.` : `${need.join(", ")} 열이 있는 표를 찾지 못했습니다. 열 이름이 있는 첫 줄까지 함께 붙여넣으세요.`; };
  function check(v) {
    if (!v.trim()) throw new Bad("붙여넣은 내용이 없습니다.");
    if (v.length > LIM) throw new Bad(`붙여넣은 내용이 너무 큽니다 (${size(v.length)}). 1 MB 까지 읽습니다. 쿼리 결과만 붙여넣으세요.`);
    if (v.split("\n", ROWS + 2).length > ROWS) throw new Bad(`줄이 너무 많습니다. ${ROWS.toLocaleString()}줄까지 읽습니다. 쿼리 결과만 붙여넣으세요.`);
  }
  function readSizes(v) {
    check(v);
    const T = readTables(v, [H1, H0, HW]), f = T.filter(t => H1.every(h => t.head.includes(h)));
    if (!f.length) throw new Bad(missing(v, H1));
    const out = { tables: {}, total: {}, first: "", bad: T.reduce((a, t) => a + (t.bad || 0), 0) };
    for (const t of f) for (const r of t.rows) {
      const n = t.head.includes("table") ? r.table.replace(/^.*\./, "") : "checkpoint_blobs"; if (!CKT[n]) continue;
      const m = out.tables[n] ||= Object.create(null), c = m[r.channel] ||= { b: 0, max: 0 };  // one field can have a row per sub-graph
      c.b += num(r.stored_bytes, "stored_bytes"); c.max = Math.max(c.max, num(r.max_bytes, "max_bytes"));
    }
    for (const t of T.filter(t => H0.every(h => t.head.includes(h)))) for (const r of t.rows) if (CKT[r.table]) out.total[r.table] = num(r.heap_bytes, "heap_bytes") + num(r.toast_bytes, "toast_bytes");
    for (const t of T.filter(t => HW.every(h => t.head.includes(h)))) out.first = t.rows.map(r => r.week).filter(w => /^\d{4}-\d\d-\d\d/.test(w)).map(w => w.slice(0, 10)).sort()[0] || out.first;
    const sum = Object.values(out.tables).flatMap(Object.values).reduce((a, c) => a + c.b, 0);
    if (!sum) throw new Bad("표는 있지만 크기가 모두 0이거나 행이 없습니다. 체크포인트 테이블이 비어 있는지 확인하세요.");
    return out;
  }
  function readGrow(v) {
    check(v);
    const T = readTables(v, [H2]), t = T.filter(t => !t.head.includes("table") && t.rows.length).at(-1) || T.find(t => t.rows.length);
    if (!t) throw new Bad(missing(v, H2));
    const ch = t.rows[0].channel, rows = t.rows.filter(r => r.channel === ch).map(r => [num(r.step, "step"), num(r.bytes, "bytes")]).sort((a, b) => a[0] - b[0]);
    return { f: ch, b: rows.slice(-6).map(r => r[1]) };
  }
  const known = new Set(CK.map(c => c.n));
  const sizesOf = (t) => { const m = X.sizes?.tables[t.n]; if (!m) return null; const sum = Object.values(m).reduce((a, c) => a + c.b, 0) || 1; return { m, sum, other: Object.entries(m).filter(([k]) => !known.has(k)) }; };

  /* ---- what LangGraph's own tables and columns are for: fixed text, the same in every project ---- */
  const LG = "LangGraph 기본 설명";
  const LGT = {
    checkpoints: "단계마다 남기는 저장 기록. 중단된 실행을 이 시점부터 다시 시작", blobs: "State 필드의 실제 값. 필드가 바뀔 때마다 새 행이 쌓임",
    writes: "각 노드가 돌려준 값. 중단됐을 때 끝난 노드를 다시 실행하지 않게 함", migrations: "테이블 구조의 버전 번호. 대화 내용은 없음",
    store: "대화가 바뀌어도 유지할 기억", store_migrations: "테이블 구조의 버전 번호", vectors: "store의 기억을 의미로 찾기 위한 임베딩", vector_migrations: "임베딩 테이블 구조의 버전 번호" };
  const LGC = {
    thread_id: "대화를 구분하는 값", checkpoint_ns: "서브 그래프 구분", checkpoint_id: "저장 시점", parent_checkpoint_id: "바로 앞 저장 시점", type: "값을 저장한 형식",
    checkpoint: (t) => split(t) ? "작은 값과 필드별 버전 번호" : "State 전체", metadata: "몇 번째 단계인지 등", channel: "State 필드 이름", version: "필드가 바뀔 때마다 증가",
    blob: (t) => t.lib === "writes" ? "노드가 돌려준 값" : "State 필드의 값", task_id: "노드 실행 1건", task_path: "노드 실행의 위치", idx: "저장 순서", v: "버전 번호",
    prefix: "기억의 구분 (namespace)", key: "기억 이름", value: (t) => t.lib === "store" ? "기억 내용" : "노드가 돌려준 값", field_name: "임베딩한 필드", embedding: "임베딩", created_at: "만든 시각", updated_at: "고친 시각", expires_at: "지울 시각", ttl_minutes: "유지 시간 (분)" };
  const lgCol = (t, c) => { const x = LGC[c]; return typeof x === "function" ? x(t) : x || ""; };
  const AUTO = { checkpoints: () => whole ? "LangGraph가 단계마다 State 전체를 저장" : "LangGraph가 단계마다 저장", blobs: () => "LangGraph가 바뀐 필드만 저장", writes: () => "LangGraph가 노드마다 저장" };

  /* ---- small pieces ---- */
  const none = '<span class="rs-mu">—</span>';
  const chip = (cls, t, title = "") => `<span class="rs-chip ${cls}"${title ? ` title="${esc(title)}"` : ""}>${t}</span>`;
  const RW = { read: () => chip("r", "Read"), write: () => chip("w", "Write"), call: () => chip("c", "Call") };
  const why1 = (w) => w?.t ? esc(w.t) : chip("u", "설명 없음", "코드에서 용도를 적은 글을 찾지 못했습니다");
  const from = (w) => w?.t ? `<span class="rs-src">출처: ${w.at ? LONG(w.at) : LG}</span>` : "";
  const cap = (l, f, n = 4) => l.length ? `<span class="rs-ns" ${l.length > n ? `title="${esc(l.map(u => label(u.k, u.n)).join("\n"))}"` : ""}>${l.slice(0, n).map(f).join("")}${l.length > n ? `<span class="rs-mu">외 ${l.length - n}</span>` : ""}</span>` : none;
  const nm = (u) => `<span class="mono">${esc(label(u.k, u.n))}</span>`;
  const go1 = '<span class="rs-go" aria-hidden="true">' + ic(I.chev, 14) + "</span>";
  const pos = (...p) => p.map(encodeURIComponent).join("/");
  const at = () => String(S.ix || "db").split("/").map(x => { try { return decodeURIComponent(x); } catch { return x; } });
  const seg = (l) => { const t = uniq(l.map(x => x.type)); if (X.ty !== "All" && !t.includes(X.ty)) X.ty = "All"; return `<span class="ix-seg rs-seg" role="group" aria-label="종류">${["All", ...t].map(k => `<button data-rs-ty="${esc(k)}" aria-pressed="${X.ty === k}">${esc(k)} <span class="num">${k === "All" ? l.length : l.filter(x => x.type === k).length}</span></button>`).join("")}</span>`; };
  const ORDER = ["Relational", "Document", "Key-value", "Vector", "Object", "LLM", "Decision", "Embedding", "External API", "Observability"];
  const SUB = { Relational: "SQL", Document: "NoSQL", "Key-value": "NoSQL", Vector: "Search", Object: "Files" };
  const groups = (l, row) => uniq(l.map(x => x.type)).sort((a, b) => ORDER.indexOf(a) - ORDER.indexOf(b)).filter(t => X.ty === "All" || X.ty === t).map(t => `<h3 class="rs-gh">${esc(t)}${SUB[t] ? `<small>${SUB[t]}</small>` : ""}</h3>${l.filter(x => x.type === t).map(row).join("")}`).join("");
  const crumb = (...p) => `<nav class="rs-cr" aria-label="위치">${p.map(([t, k], i) => i < p.length - 1 ? `<button data-rs="${esc(k)}">${t}</button>${ic(I.chev, 13)}` : `<b aria-current="page">${t}</b>`).join("")}</nav>`;
  const kv = (l) => `<dl class="rs-kv">${l.filter(x => x[1]).map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("")}</dl>`;
  const envB = (n) => IXD?.env?.some(e => e.name === n) ? `<button class="rs-env mono" data-rs="${esc(pos("env", n))}" title="Environment에서 보기">${esc(n)}</button>` : `<span class="mono">${esc(n)}</span>`;
  const list = (cls, head, rows) => `<div class="rs-ls ${cls}"><div class="rs-r rs-hd" aria-hidden="true">${head.map(h => `<span>${h}</span>`).join("")}</div>${rows}</div>`;
  const empty = (b, p, more = "") => `<div class="dv-empty"><b>${b}</b><p>${p}</p>${more}</div>`;

  /* ---- Storage ---- */
  const UNIT = { Relational: ["Tables", "Table"], Document: ["Collections", "Collection"], "Key-value": ["Keys", "Key"], Vector: ["Collections", "Collection"], Object: ["Containers", "Container"] };
  const unit = (s, n) => (UNIT[s.type] || UNIT.Relational)[n === 1 ? 1 : 0];
  const envs = (s) => uniq(s.conn.map(c => c.env[0]).filter(Boolean));
  const key = (t) => t.unk ? "~" : t.dbo ? `~${t.dbo.schema}:${t.dbo.name}` : t.n;
  const purposeS = (s) => s.lib ? { t: [s.t.some(isCk) ? "대화 상태(checkpoint)" : "", s.t.some(t => t.lib === "store") ? "장기 기억(store)" : ""].filter(Boolean).join("와 ") + (s.t.some(t => t.lib === "store") ? "을" : "를") + " 저장" } : s.why;
  const purposeT = (t) => t.lib && LGT[t.lib] ? { t: t.lib === "checkpoints" && !split(t) ? "단계마다 State 전체를 남기는 저장 기록. 중단된 실행을 이 시점부터 다시 시작" : LGT[t.lib] } : t.why;
  const usedBy = (acc) => {  // "Node 3, API 2"
    const l = who(acc), n = (k) => l.filter(u => u.k === k).length, all = l.some(u => u.k === "lib");
    return [all ? "모든 노드" : n("node") ? `Node ${n("node")}` : "", n("tool") ? `Tool ${n("tool")}` : "", n("api") ? `API ${n("api")}` : "", n("start") ? `Start ${n("start")}` : "", !all && !n("node") && !n("tool") && !n("api") && n("fn") ? `Function ${n("fn")}` : ""].filter(Boolean).join(", ") || none;
  };
  const connOf = (s) => { const e = envs(s); return e.length ? `<span class="mono">${e.slice(0, 2).map(esc).join(", ")}${e.length > 2 ? ` <span class="rs-mu">외 ${e.length - 2}</span>` : ""}</span>` : `<span class="rs-mu">${s.conn[0] ? "접속 변수 찾지 못함" : "연결 코드 찾지 못함"}</span>`; };
  const more = () => `${D.unknown.length ? `<button class="btn sm" data-dv-dlg="un">확인 못함 ${D.unknown.length}</button>` : ""}${IXD?.tables?.length ? `<button class="btn sm" data-rs="${pos("db", "~rel")}">Relations</button>` : ""}`;
  function storeRow(s) {
    const acc = s.t.flatMap(t => t.acc), real = DBV.tables(s).filter(t => !t.unk), n = (k) => acc.some(a => rwOf(a).includes(k));
    return `<div class="rs-s"><button class="rs-hit" data-rs="${esc(pos("db", s.id))}" aria-label="${esc(`${s.label} ${envs(s).join(", ")}`)} 열기"></button>${mark(s.kind, 38)}<span class="rs-n"><b>${esc(s.label)}</b>${connOf(s)}</span><span class="rs-w">${why1(purposeS(s))}</span><span class="rs-sc rs-mu"><span>${real.length ? `${real.length} ${unit(s, real.length).toLowerCase()}` : ""}${s.t.some(t => t.unk) ? chip("u", "이름 확인 못함") : ""}${!s.t.length && !real.length ? "쓰는 코드 못 찾음" : ""}</span>${acc.length ? `<span>${[n("write") ? "Write" : "", n("read") ? "Read" : ""].filter(Boolean).join(", ")}</span><span>${usedBy(acc)}</span>` : ""}</span><span class="rs-cx">${DBV.cell(s)}</span>${go1}</div>`;
  }
  const stateNote = () => live.length || !CK.length ? "" : `<div class="rs-note">${icon("db")}<span>${esc(saySaver())}</span><button class="btn sm" data-rs="${pos("db", "ck", "State")}">State 필드 보기</button></div>`;
  function storage(p) {
    if (p[1] === "ck") return statePage();
    const s = ST.find(x => x.id === p[1]);
    if (!s) return ST.length ? `<div class="rs-bar">${seg(ST)}<span class="rs-more">${more()}</span></div>${stateNote()}<div class="rs-ls rs-ss">${groups(ST, storeRow)}</div>`
      : `${D.unknown.length || IXD?.tables?.length ? `<div class="rs-bar"><span class="rs-more">${more()}</span></div>` : ""}${stateNote()}${empty("코드에서 저장소를 찾지 못했습니다", "SQL, SQLAlchemy, SQLModel, MongoDB, Redis, 벡터 DB, Blob Storage, LangGraph 체크포인터를 찾아봤습니다.")}`;
    return storePage(s, p[2] && DBV.tables(s).find(x => key(x) === p[2]), p[2] === "~query" && DBV.on(s));
  }
  /* one storage: the bar, its tables, and the chosen table or the query beside them */
  const part = (t) => t.only ? "DB only" : !t.lib ? "Project" : /^store|^vector/.test(t.lib) ? "Store" : "Checkpoint";
  const PARTS = ["Project", "Checkpoint", "Store", "DB only"];
  const thing = (s) => ({ Document: "컬렉션", "Key-value": "키", Vector: "컬렉션", Object: "컨테이너" })[s.type] || "테이블";
  // where the columns on the screen were read: the code names them, LangGraph's are fixed in this app, the database has them
  const shape = (s, l) => {
    const src = (t) => { const o = [...(t.cols.length ? [t.lib ? "LangGraph 기본값" : "프로젝트 코드"] : []), ...(DBV.about(s, t)?.cols?.length ? ["DB"] : [])]; return o.length ? o : [""]; };
    const all = l.flatMap(src), have = ["LangGraph 기본값", "프로젝트 코드", "DB"].filter(x => all.includes(x));
    return `구조: ${have.length ? have.join(", ") + (all.includes("") ? ", 일부는 찾지 못함" : "") : "찾지 못함"}`;
  };
  const pill2 = (k, n, z = "") => n ? `<span class="rs-pl ${k}">${ic(I[k], 12)}${k === "w" ? "Write" : "Read"} ${n}</span>` : z;
  const cnt = (l, k) => l.filter(c => c.rw === k).length;
  const word = (s, t) => s.kind === "mongo" ? "field" : t.lib || s.type === "Relational" || t.cols.some(c => !c.seen) ? "column" : "field";
  function bar(s, query) {
    const e = envs(s), w = purposeS(s), at = s.conn.slice(0, 5).map(c => LONG(c.at)).join(", ");
    return `<header class="db-bar${DBV.on(s) && DBV.writing(s) ? " w" : ""}">${mark(s.kind, 38)}<div class="db-id"><h2>${esc(s.label)}${e.map(envB).join(" ") || `<span class="rs-mu">접속 변수 찾지 못함</span>`}</h2><p>${why1(w)}</p><small>${s.conn.length ? `<span>연결 코드 ${at}${s.conn.length > 5 ? ` 외 ${s.conn.length - 5}` : ""}</span>` : "<span>연결 코드 찾지 못함</span>"}${w?.at ? `<span>설명 출처 ${LONG(w.at)}</span>` : ""}</small></div>${DBV.side(s, query)}</header>`;
  }
  const VIEWS = { v: "View", m: "Materialized view", f: "Foreign table" };
  const nameOf = (s, t) => `${DBV.space(s, t) ? `<span class="rs-sn">${esc(DBV.space(s, t))}.</span>` : ""}${esc(t.n)}`;
  function tableRow(s, t, cur, query, stop) {
    const c = cards(t), n = DBV.merged(s, t).length, w = word(s, t), live = DBV.rows(s, t), y = purposeT(t)?.t, dy = y ? "" : DBV.about(s, t)?.doc, on = !!cur && key(t) === key(cur);
    return `<button class="rs-t" ${query ? `data-db-ins="${esc(key(t))}" data-sid="${esc(s.id)}"` : `data-rs="${esc(pos("db", s.id, key(t)))}"`} aria-current="${on}"${stop === undefined || stop ? "" : ' tabindex="-1"'}${t.only ? " data-private" : ""}><span class="ti">${ic(I.tb, 18)}</span><span class="rs-n"><b class="${t.unk ? "" : "mono"}">${t.unk ? "이름 확인 못함" : nameOf(s, t)}</b>${t.only && VIEWS[t.dbo.kind] ? chip("n", VIEWS[t.dbo.kind]) : flags(t)}<span class="td${y || dy ? "" : " no"}"${dy ? " data-private" : ""}>${t.unk ? "실행할 때 정해지는 이름" : y || dy ? esc(y || dy) : t.only ? "DB에 적힌 설명 없음" : "코드에 적힌 설명 없음"}</span></span><span class="ct"><span>${[n ? `${n} ${w}${n === 1 ? "" : "s"}` : "", live].filter(Boolean).join(", ")}</span>${t.only ? "" : c.length ? pill2("w", cnt(c, "write"), "<i></i>") + pill2("r", cnt(c, "read"), "<i></i>") : `<span class="rs-pl un">사용 코드 못 찾음</span>`}</span>${go1}</button>`;
  }
  const MANY = 20;  // more tables than this: the list gets a name filter, and the arrow keys move in it (one Tab stop)
  function rowsOf(s, t, query) {
    const all = DBV.tables(s).filter(x => !query || !x.unk), q = X.qs === s.id ? X.q.trim().toLowerCase() : "", many = all.length > MANY, hit = many && q ? all.filter(x => !x.unk && `${DBV.space(s, x)}.${x.n}`.toLowerCase().includes(q)) : all;
    const num = (x) => x.filter(t => !t.unk).length, gs = PARTS.filter(g => hit.some(t => part(t) === g)), bands = all.some(t => part(t) !== "Project"), stop = many ? (t && hit.find(x => key(x) === key(t))) || gs.length && hit.find(x => part(x) === gs[0]) : null;
    const html = gs.map(g => { const x = hit.filter(t => part(t) === g), n = num(x), whole = all.filter(t => part(t) === g); return `${bands ? `<h4 class="rs-gh"><b>${g}${n ? `<small>${n.toLocaleString("en-US")} ${unit(s, n).toLowerCase()}</small>` : ""}</b><em>${shape(s, whole)}</em></h4>` : ""}${x.map(x => tableRow(s, x, t, query, many ? x === stop : undefined)).join("")}`; }).join("");
    return { many, bands, n: num(all), html: html || `<p class="rs-none" role="status">찾는 이름이 없습니다.</p>` };
  }
  function storePage(s, t, query) {
    const e = envs(s), ck = s.t.some(isCk) && saySaver(), L = rowsOf(s, t, query), any = DBV.tables(s).length;
    const names = `<div class="rs-hh${L.many ? " many" : ""}"><h3 class="rs-lh">${unit(s, 2)}${L.n ? `<small class="num">${L.n.toLocaleString("en-US")}</small>` : ""}</h3>${query ? "" : DBV.head(s)}${L.many ? `<label class="rs-fi">${ic(I.find, 14)}<input id="rsq" type="text" data-sid="${esc(s.id)}" value="${esc(X.qs === s.id ? X.q : "")}" placeholder="${thing(s)} 이름 찾기" aria-label="${thing(s)} 이름 찾기" autocomplete="off" autocapitalize="off" spellcheck="false"></label>` : ""}</div>${query ? `<p class="rs-hint">누르면 조회 쿼리가 채워집니다</p>` : ""}<div id="rsr" class="${L.bands ? "by" : ""}">${L.html}</div>`;
    return `${crumb(["Storage", "db"], ...(t || query ? [[esc(s.label), pos("db", s.id)], [query ? "Query" : t.unk ? "이름 확인 못함" : `<span class="mono"${t.only ? " data-private" : ""}>${nameOf(s, t)}</span>`]] : [[esc(s.label)]]))}${bar(s, query)}${DBV.strip(s)}
      ${e.length > 1 && !t ? `<div class="rs-note">${icon("info")}<span>접속 변수가 ${e.length}개입니다. 어느 테이블이 어느 쪽에 있는지는 코드만으로 확인하지 못했습니다.</span></div>` : ""}${ck && !t && !query ? `<div class="rs-note">${icon("info")}<span>${esc(ck)} ${D.ck.exit.length ? lk(D.ck.exit[0]) : ""}</span></div>` : ""}
      ${any ? `<div class="db-body${t || query ? " open" : ""}"><div class="rs-tl" id="rsl">${names}</div>${query ? `<section class="rs-dt" id="rsd" aria-label="Query">${DBV.query(s)}</section>` : t ? `<section class="rs-dt" id="rsd" aria-label="${esc(t.unk ? "이름 확인 못함" : t.n)}"${t.only ? " data-private" : ""}>${detail(s, t)}</section>` : ""}</div>` : query ? `<div class="db-body"><section class="rs-dt" id="rsd">${DBV.query(s)}</section></div>` : `${DBV.head(s) ? `<div class="rs-tl">${DBV.head(s)}</div>` : ""}${empty("읽고 쓰는 코드를 찾지 못했습니다", "연결하는 코드는 있지만, 어떤 테이블을 쓰는지는 찾지 못했습니다.")}`}`;
  }
  const flags = (t) => `${t.guess ? chip("u", "추정", "코드에 저장 방식의 이름만 글자로 적혀 있습니다") : ""}${t.soft ? chip("u", "이름이 바뀔 수 있음", "환경 변수의 기본값이거나, 코드가 여러 이름 중에서 고릅니다") : ""}${!t.lib && t.infra && !t.acc.length && !t.cols.length ? chip("u", "추정", "SQL 문자열에서만 봤습니다") : ""}`;

  /* one table */
  const cards = (t) => {  // one function that touches the table the same way in two lines is one card
    const m = new Map();
    for (const a of t.acc) for (const rw of rwOf(a)) { const k = [rw, a.fn, a.at[0], a.drop, a.op, a.fn ? a.cols.join() : a.at[1], JSON.stringify(a.who)].join("|"), c = m.get(k); if (c) { c.ats.push(a.at); c.as.push(a); } else m.set(k, { id: k, rw, a, as: [a], ats: [a.at] }); }
    return [...m.values()];
  };
  function person(u) {
    return `<span class="rs-p"><span class="k">${KIND[u.k] || "Function"}</span><b title="${esc(u.gs?.length > 1 ? u.gs.join("\n") : label(u.k, u.n))}">${u.k === "lib" ? "모든 노드" : esc(label(u.k, u.n))}</b>${u.gs?.length > 1 ? `<small>그래프 ${u.gs.length}개</small>` : ""}${u.k === "node" ? `<button class="rs-map" data-dv-go="${esc(u.n)}" title="지도에서 보기" aria-label="${esc(label(u.k, u.n))} 지도에서 보기">${icon("graph")}</button>` : ""}</span>`;
  }
  // one function that uses the table: what it does, who runs it, where; every column it names when `full`
  function use(c, t, full, only) {
    const a = c.a, l = people(a), lost = !a.who.length, said = l[0].k === "lib" ? AUTO[t.lib]?.() || "LangGraph가 저장" : a.op === "graph" ? "대화를 이어서 실행할 때 읽음" : a.op && a.op !== "setup" ? `<span class="mono">${esc(a.op)}()</span>` : a.fn && !lost ? `<span class="mono">${esc(a.fn)}()</span>` : a.op === "setup" ? "테이블을 만들거나 구조를 바꿈" : "";
    const cols = a.cols.includes("*") ? `모든 ${t.cols.some(x => !x.seen) ? "컬럼" : "필드"}` : inOrder(t, a.cols).join(", ");
    return `<div class="rs-u">${full ? "" : `<span class="rw ${c.rw === "write" && !only ? "w" : "r"}">${only ? "조건" : c.rw === "write" ? "Write" : "Read"}</span>`}<div><div class="rs-who"><div>${l.slice(0, 5).map(person).join("")}</div>${a.drop ? chip("w", "Delete") : ""}${lost ? chip("u", "No caller found", "노드, Tool, API에서 이 함수를 부르는 길을 찾지 못했습니다") : ""}${a.conf && a.conf !== "confirmed" ? chip("u", "추정") : ""}</div>${l.length > 5 ? `<details class="rs-fold"><summary>외 ${l.length - 5}</summary>${l.slice(5).map(person).join("")}</details>` : ""}${said ? `<div class="rs-l">${said}</div>` : ""}
      ${full && cols ? `<div class="rs-c">${esc(cols)}${a.some ? " 외 확인 못한 이름" : ""}</div>` : ""}${a.cond?.length ? `<div class="rs-c">조건: ${esc(a.cond.join(", "))}</div>` : ""}</div><div class="rs-at">${c.ats.slice(0, 3).map(LONG).join("")}${c.ats.length > 3 ? `<span class="rs-mu">외 ${c.ats.length - 3}</span>` : ""}</div></div>`;
  }
  const inOrder = (t, l) => { const o = new Map(t.cols.map((c, i) => [c.name.toLowerCase(), i])), n = (x) => o.get(x.toLowerCase()) ?? 1e6; return [...l].sort((a, b) => n(a) - n(b)); };
  const NOTDEL = "다른 서비스가 쓰거나 이름을 실행할 때 정할 수 있어, 이 결과만 보고 삭제하면 안 됩니다.";
  // the code that touches one column, and the code nobody could tell about
  const sets = (c, n) => c.as.some(a => c.rw === "write" && hits(a, "write", n));  // an update that only filters on the column reads it
  const ofCol = (all, n) => all.filter(c => c.rw === "read" ? c.as.some(a => hits(a, "read", n)) : sets(c, n) || c.as.some(a => a.cond?.includes(n) && !rwOf(a).includes("read")));
  function detail(s, t) {
    const ck = state(t), all = cards(t), live = DBV.on(s) && !t.unk, tcols = t.unk ? t.cols : DBV.merged(s, t), m = DBV.about(s, t), tabs = [...(tcols.length || t.only ? [["schema", "Schema", tcols.length]] : []), ...(ck ? [["state", "State fields", CK.length]] : []), ...(t.only ? [] : [["used", "Used in", all.length]]), ...(live ? [["data", "Data", ""]] : [])];
    if (!tabs.some(x => x[0] === X.b)) X.b = tabs[0][0];
    if (!(X.f.startsWith("state:") ? ck && CK.some(c => X.f === "state:" + c.n) : !t.only && tcols.some(c => c.name === X.f))) X.f = "";
    const w = purposeT(t), db = m?.doc, pk = tcols.filter(c => c.pk).map(c => c.name);
    const facts = [pk.length ? `Primary key <span class="mono">${pk.map(esc).join(", ")}</span>` : "", t.lib ? `LangGraph가 만드는 ${thing(s)}` : "", t.lib || m?.cols?.length ? shape(s, [t]) : "", t.only && VIEWS[t.dbo.kind] || "", m?.seen ? `필드는 최근 문서 ${m.seen}개에서 읽음` : "", m?.hid ? `이름이 값처럼 보이는 필드 ${m.hid}개는 남기지 않음` : "", m?.cut ? `컬럼이 많아 일부만 읽음` : "", t.def ? `정의 ${LONG([t.def.file, t.def.line])}` : "", envs(s).length > 1 ? `접속 변수 ${envs(s).length}개 중 확인 못함` : "", w?.at ? `설명 출처 ${LONG(w.at)}` : !w?.t && db ? "설명 출처 DB" : ""].filter(Boolean);
    return `<header class="rs-dh"><h2>${ic(I.tb, 19)}${t.unk ? "이름 확인 못함" : `<span class="mono">${nameOf(s, t)}</span>`}${flags(t)}</h2><p class="${w?.t || db ? "" : "rs-mu"}"${!w?.t && db ? " data-private" : ""}>${t.unk ? "실행할 때 정해지는 이름입니다." : w?.t ? esc(w.t) : db ? esc(db) : t.only ? "DB에 적힌 설명이 없습니다." : "코드에 적힌 설명이 없습니다."}</p>${facts.length ? `<div class="rs-fx">${facts.map(f => `<span>${f}</span>`).join("")}</div>` : ""}</header>
      <div class="rs-tabs" role="tablist" aria-label="테이블 정보">${tabs.map(([k, n, c]) => `<button role="tab" data-rs-b="${k}" aria-selected="${X.b === k}">${n}${c === "" ? "" : `<small class="num">${c}</small>`}</button>`).join("")}</div>
      <div class="rs-pane ${X.b}" role="tabpanel">${X.b === "schema" ? schema(s, t, all) : X.b === "state" ? stateTab(s, t) : X.b === "used" ? usedIn(t, all) + (tcols.length ? "" : `<p class="rs-none">코드에서 구조를 찾지 못했습니다.</p>`) + (ck ? deletes() : "") : DBV.data(s, t)}</div>`;
  }
  // both types when they differ, or when it cannot be said whether they do; else the database's own
  const types = (c) => {
    const a = c.type, b = c.d && DBV.short(c.d.type); if (!a || !b) return a || b ? `<span${a ? "" : " data-private"}>${esc(a || b)}</span>` : '<span class="rs-mu">타입 없음</span>';
    const k = DBV.same(a, b); return k === "same" ? `<span data-private>${esc(b)}</span>` : `<span class="rs-t2${k ? " no" : ""}"><small>코드</small><span>${esc(a)}</span><small data-private>DB</small><span data-private>${esc(b)}</span></span>`;
  };
  const MARKS = { "DB에만 있음": ["g", "코드에서는 이 이름을 찾지 못했습니다"], "코드에만 있음": ["u", "가져온 DB 스키마에는 이 이름이 없습니다"], "DB에 없음": ["u", "가져온 DB 스키마에는 이 이름이 없습니다"], "표본에 없음": ["u", "읽은 문서에 이 필드가 없었습니다. 다른 문서에는 있을 수 있습니다"] };
  const markOf = (c) => c.mark ? chip(MARKS[c.mark][0], c.mark, MARKS[c.mark][1]) : "";
  function schema(s, t, all) {
    const cols = DBV.merged(s, t), lone = !t.cols.length && !t.only, flat = t.lib || t.only, def = !t.lib && t.cols.some(c => !c.seen), known = cols.filter(c => !def || !c.seen), extra = def ? cols.filter(c => c.seen) : [];
    const row = (c) => {
      const n = c.name, l = flat ? [] : ofCol(all, n), on = X.f === n, said = t.lib ? lgCol(t, n) : c.db ? "" : c.doc, doc = said || c.d?.doc, unsureL = on ? all.filter(x => !l.includes(x) && x.as.some(unsure)) : [], fk = String(c.fk || "").split("."), to = fk.length > 1 ? fk.at(-2) : fk[0], tosch = c.db || c.dfk ? fk.at(-3) : "";
      const cells = `<span class="rs-cn"><b class="mono">${esc(n)}</b>${c.pk ? `<span class="rs-key">${ic(I.key, 13)}PK</span>` : ""}${c.fk ? `<span class="rs-key f"${c.dfk ? " data-private" : ""}>${ic(I.ln, 13)}${esc(c.fk)}</span>` : ""}${flat ? markOf(c) : ""}${doc ? `<span class="de"${said ? "" : " data-private"}>${esc(doc)}${!said && !c.db ? `<small>출처: DB</small>` : ""}</span>` : ""}</span><span class="rs-ty mono"${c.d && !c.d.null ? ' title="NOT NULL"' : ""}>${types(c)}</span>`, own = c.db ? " data-private" : "";
      if (flat) return `<div class="rs-co lib"${own}><div class="rs-cb">${cells}</div></div>`;
      const openT = to && DBV.tables(s).find(x => x.n.toLowerCase() === to.toLowerCase() && key(x) !== key(t) && (!tosch || DBV.about(s, x)?.schema === tosch));
      const uses = l.length ? pill2("w", l.filter(x => sets(x, n)).length, "<i></i>") + pill2("r", l.filter(x => !sets(x, n)).length) : c.mark === "DB에만 있음" ? "" : `<span class="rs-mu">사용 코드 못 찾음</span>`;
      return `<div class="rs-co${on ? " on" : ""}"${own}><button class="rs-cb" data-rs-c="${esc(n)}" aria-expanded="${on}">${cells}<span class="us">${markOf(c)}${uses}</span>${ic(I.chev, 15)}</button>${on ? `<div class="rs-ex">${openT ? `<button class="rs-lk" data-rs="${esc(pos("db", s.id, key(openT)))}">${esc(openT.n)} 테이블 열기</button>` : ""}${l.map(x => use(x, t, false, x.rw === "write" && !sets(x, n))).join("") || `<p class="rs-mu">이 이름을 쓰는 코드를 찾지 못했습니다. ${NOTDEL}</p>`}${unsureL.length ? `<h4>Not sure <span class="num">${unsureL.length}</span></h4><p class="rs-mu">이 ${s.type === "Document" ? "컬렉션" : "테이블"}을 쓰지만 어떤 ${word(s, t) === "column" ? "컬럼" : "필드"}인지 확인하지 못한 코드입니다.</p>${unsureL.map(x => use(x, t)).join("")}` : ""}</div>` : ""}</div>`;
    };
    const w = word(s, t) === "column" ? "컬럼" : "필드", m = DBV.about(s, t);
    return `${!cols.length ? `<p class="rs-none">${m?.late ? "필드를 읽지 못했습니다." : m?.cut ? `컬럼이 많아 이 ${thing(s)}의 컬럼은 가져오지 않았습니다.` : `DB에서 ${w}를 찾지 못했습니다.`.replace("컬럼를", "컬럼을")}</p>` : lone ? `<p class="rs-none">코드에서 구조를 찾지 못해, DB에서 읽은 ${w}입니다.</p>` : !def && !flat && !t.def ? `<p class="rs-none">${cols.some(c => c.db) ? `코드에서는 이름을 쓴 ${w}만 확인했습니다. 정의한 곳은 찾지 못했습니다.` : `코드에서 확인한 ${w}만 나옵니다. 정의한 곳은 찾지 못했습니다.`}</p>` : ""}${known.map(row).join("")}${extra.length ? `<h3 class="rs-lh in">Not in the definition<small>코드에는 나오지만 테이블 정의에 없는 이름</small></h3>${extra.map(row).join("")}` : ""}`;
  }
  function usedIn(t, all) {
    const sec = (rw, h) => { const x = all.filter(c => c.rw === rw); return x.length ? `<h4>${h} <span class="num">${x.length}</span></h4>${x.map(c => use(c, t, true)).join("")}` : ""; };
    return `<div class="rs-us">${sec("write", "Write")}${sec("read", "Read")}${all.length ? "" : `<div class="rs-none"><b>쓰는 코드를 찾지 못했습니다.</b><p>${NOTDEL}</p></div>`}</div>`;
  }
  const stateTab = (s, t) => {
    const z = sizesOf(t), say = saySaver(), btn = pg && t.db === "postgres" ? `<button class="btn sm" data-dv-dlg="size">${ic(I.rul)}${X.sizes ? "크기 다시 확인" : "DB에서 크기 확인"}</button>` : "";
    return `<div class="rs-sh"><p class="rs-mu">${t.lib === "blobs" || t.lib === "writes" ? "blob에 들어가는 State 필드입니다." : t === STATE ? "체크포인터가 저장할 State 필드입니다." : "checkpoint에 들어가는 State 필드입니다."}${say ? ` ${esc(say)} ${D.ck.exit.length ? lk(D.ck.exit[0]) : ""}` : ""}</p>${btn}</div>${stateRows(t, z)}`;
  };
  function statePage() {  // no database keeps the State: its fields still have a page
    if (!CK.some(c => X.f === "state:" + c.n)) X.f = "";
    return `${crumb(["Storage", "db"], ["State 필드"])}<div class="db-body"><section class="rs-dt" id="rsd"><header class="rs-dh"><h2>State 필드</h2><p>체크포인터를 연결하면 저장되는 값</p></header><div class="rs-pane state">${stateTab(null, STATE)}</div></section></div>`;
  }

  /* the State fields a checkpointer keeps: sizes when pasted, else why one may grow, and who changes it */
  const bySize = (z) => z ? [...CK].sort((a, b) => (z.m[b.n]?.b || 0) - (z.m[a.n]?.b || 0)) : CK;
  function stateRows(t, z) {
    const L = bySize(z), cut = !z && !X.more && L.length > 24 && !X.f.startsWith("state:") ? Math.max(24, L.filter(c => c.lv).length) : L.length;
    const right = (c) => { const q = z?.m[c.n], sh = q ? q.b / z.sum * 100 : 0; return z ? `<span class="dv-real"><span class="bar"><i style="width:${q ? Math.max(sh, .6) : 0}%"></i></span><b class="num">${!q ? "" : sh < 1 ? "<1%" : Math.round(sh) + "%"}</b><small>${q ? `최대 ${size(q.max)}` : "표본에 없음"}</small></span>` : ""; };
    const row = (c) => { const f = "state:" + c.n, on = X.f === f, w = uniq(c.w, x => nodeId(x.who)).length, r = uniq(c.r, x => nodeId(x.who)).length; return `<div class="rs-co${on ? " on" : ""}"><button class="rs-cb" data-rs-c="${esc(f)}" aria-expanded="${on}"><span class="rs-cn"><b class="mono">${esc(c.n)}</b>${c.why.map((x, i) => `<span class="rs-y${c.lv === 2 && !i ? " bad" : ""}">${c.lv === 2 && !i ? ic(I.warn, 13) : ""}<span>${esc(why(x))}</span></span>`).join("")}</span><span class="rs-ty mono" title="${esc(c.t || "")}">${esc(shortT(c.t || ""))}</span>${z ? right(c) : `<span class="us">${w || r ? pill2("w", w, "<i></i>") + pill2("r", r) : c.api ? '<span class="rs-mu">API 요청이 채움</span>' : ""}</span>`}${ic(I.chev, 15)}</button>${on ? `<div class="rs-ex">${stateUse(c)}</div>` : ""}</div>`; };
    const other = z?.other.length ? `<p class="rs-none">State 필드가 아닌 항목 ${z.other.length}개, ${Math.round(z.other.reduce((a, [, c]) => a + c.b, 0) / z.sum * 100)}% (LangGraph가 다음 노드를 정할 때 쓰는 값이거나, 지도가 모르는 필드)</p>` : "";
    const note = z ? `<div class="dv-note"><span>${X.sizes.total[t.n] ? `테이블 전체 약 ${size(X.sizes.total[t.n])}. ` : ""}비중은 표본으로 계산했습니다. 표본에는 드문 큰 행이 빠질 수 있습니다.${X.sizes.first ? ` 표본에서 가장 오래된 체크포인트는 ${esc(X.sizes.first)} 주입니다.` : ""}${X.sizes.bad ? ` 읽지 못한 줄 ${X.sizes.bad}개는 뺐습니다.` : ""}</span><button class="btn sm" data-dv-dlg="big">가장 큰 행 찾기</button></div>
      <div class="dv-keep"><span>${X.saved ? `이 컴퓨터에 저장됨 · ${esc(X.saved)}` : "붙여넣은 결과는 이 화면에만 있습니다"}</span>${canSave() && !X.saved ? `<button class="btn sm" data-dv="save">이 컴퓨터에 저장</button>` : ""}<button class="btn sm" data-dv="drop">지우기</button></div>` : "";
    return `<div${z ? " data-private" : ""}>${z ? `<h3 class="rs-lh in">저장 크기 비중<small>붙여넣은 표본</small></h3>` : ""}${note}${whole ? `<p class="rs-none">이 체크포인터는 단계마다 State 전체를 한 행에 넣습니다. 바뀌지 않은 필드도 매번 다시 저장됩니다.</p>` : ""}${CK.length ? "" : `<p class="rs-none">State 필드를 찾지 못했습니다.</p>`}${L.slice(0, cut).map(row).join("")}${cut < L.length ? `<button class="rs-rest" data-dv="more">나머지 필드 ${L.length - cut}개</button>` : ""}${other}</div>`;
  }
  const bars = (b) => { const m = Math.max(...b, 1), mb = m >= 1048576, v = b.map(x => mb ? +(x / 1048576).toFixed(1) : Math.round(x / 1024)), up = b.length > 2 && b.slice(1).every((x, i) => x / b[i] > 1.9 && x / b[i] < 2.1); return `<div class="dv-gr"><span>가장 큰 대화에서 이 필드, 최근 ${b.length}단계</span><div>${v.map((x, i) => `<i style="height:${Math.max(4, b[i] / m * 54)}px"><b class="num">${x}</b></i>`).join("")}</div><small>단위 ${mb ? "MB" : "KB"}${up ? ", 단계마다 약 2배" : ""}</small></div>`; };
  function stateUse(c) {
    const sec = (h, l) => { const m = new Map(); for (const x of l) { const id = nodeId(x.who), u = m.get(id); if (u) u.gs.push(x.who); else m.set(id, { k: "node", n: x.who, gs: [x.who], at: x.at }); } return m.size ? `<h4>${h} <span class="num">${m.size}</span></h4>${[...m.values()].map(u => `<div class="rs-u"><div>${person(u)}</div><div class="rs-at">${LONG(u.at)}</div></div>`).join("")}` : ""; };
    return `<div class="rs-fact${c.lv === 2 ? " bad" : ""}"><ul>${c.why.map(x => `<li>${esc(why(x))} ${lk(x.at)}</li>`).join("") || `<li>크게 늘어날 이유를 코드에서 찾지 못했습니다.</li>`}${c.red ? `<li>합치는 함수 <code>${esc(c.red)}</code></li>` : ""}${c.sites.some(x => x?.[0]) ? `<li>정의 ${c.sites.map(lk).join(" ")}</li>` : ""}</ul>${c.lv ? `<p>코드만 보고 고른 후보입니다. 실제 크기는 DB에서 확인하세요.</p>` : ""}${X.grow?.f === c.n ? `<div data-private>${bars(X.grow.b)}</div>` : ""}</div>${c.api ? `<p class="rs-none in">API 요청이 채우는 필드입니다.</p>` : ""}${sec("Changed by", c.w)}${sec("Saved again unchanged", c.again)}${sec("Read by", c.r)}`;
  }
  const deletes = () => !live.length ? "" : `<div class="rs-del"><h4>${ic(I.trash, 13)}Deleted at <span class="num">${D.ck.deletes.length}</span></h4>${D.ck.deletes.length ? `<div class="rs-l">${D.ck.deletes.slice(0, 6).map(d => LONG([d.file, d.line])).join("<br>")}</div><p>기간이 지난 대화를 지우는지는 이 코드에서 확인하세요.</p>` : `<p>체크포인트를 지우는 코드를 찾지 못했습니다. DB나 배치 작업에서 지울 수도 있습니다.</p>`}</div>`;
  function saySaver() {
    if (!savers.length) return "코드에서 체크포인터를 찾지 못했습니다. 저장된다면 들어갈 State 필드입니다.";
    if (!live.length) return "체크포인터가 메모리에만 저장합니다. 프로그램이 꺼지면 사라집니다.";
    return D.ck.exit.length ? "실행이 끝날 때 한 번만 저장하는 설정(durability=\"exit\")이 있습니다." : "";
  }

  /* ---- Models ---- */
  const ids = (l, f) => { const n = {}; return l.map(x => { const k = f(x); n[k] = (n[k] || 0) + 1; return { ...x, id: n[k] > 1 ? `${k}#${n[k]}` : k }; }); };
  const MD = ids(D?.models || [], m => `${m.type}:${m.n || m.envn || m.cls || "?"}`), AP = ids(D?.apis || [], a => a.n || "?");
  const callers = (calls) => who(calls);
  const mName = (m) => m.n ? `<b class="mono">${esc(m.n)}</b>` : m.envn ? `<b class="mono">${esc(m.envn)}</b>` : chip("u", "이름 확인 못함", m.unset ? "모델 이름을 넘기는 코드가 없습니다" : "실행할 때 정해지는 이름입니다");
  // the same value can come from more than one variable (a or b, another caller); a value nobody could name says where it comes from
  const alt = (l) => l?.length ? ` <span class="rs-mu" title="${esc(l.join(", "))}">외 ${l.length}</span>` : "";
  const alts = (l) => l?.length ? `<br><span class="rs-mu">또는</span> ${l.map(envB).join(", ")}` : "";
  const src = (at, link) => at?.[0] ? `<span class="rs-mu">값이 오는 곳 ${link ? LONG(at) : `<span class="mono">${esc(at0(at))}</span>`}</span>` : "";
  const mSub = (m, link) => m.envn ? `<span class="rs-mu">${m.n ? `<span class="mono">${esc(m.envn)}</span>로 바꿀 수 있음` : "이름은 환경 변수로 지정"}${link ? "" : alt(m.also?.[m.envn])}</span>${link ? alts(m.also?.[m.envn]) : ""}` : m.n ? "" : src(m.from, link);
  const endp = (m) => m.env?.[0] ? envB(m.env[0]) + alts([...m.env.slice(1), ...(m.also?.[m.env[0]] || []).filter(x => !m.env.includes(x))]) : m.url ? `<span class="mono">${esc(m.url)}</span>` : src(m.afrom, true);
  const endt = (m) => m.env?.[0] || m.url ? `<span class="mono">${esc(m.env?.[0] || m.url)}</span>${alt(m.also?.[m.env?.[0]])}` : src(m.afrom);
  const cut2 = (l) => l?.length ? `<span title="${esc(l.join(", "))}">${esc(l.slice(0, 4).join(", "))}${l.length > 4 ? ` 외 ${l.length - 4}` : ""}</span>` : none;
  function models(p) {
    const m = p[1] && MD.find(x => x.id === p[1]);
    if (!m) return MD.length ? `<div class="rs-bar">${seg(MD)}</div>${list("rs-md", ["", "Model", "Purpose", "Connection", "Called by", ""], groups(MD, x => `<button class="rs-r" data-rs="${esc(pos("md", x.id))}">${lineIc("llm", 30)}<span class="rs-n">${mName(x)}${mSub(x)}</span><span class="rs-w">${why1(x.why)}</span><span data-h="Connection">${esc(x.cls || "")}${endt(x) ? `<br>${endt(x)}` : ""}</span><span data-h="Called by">${cap(callers(x.calls), nm)}</span>${go1}</button>`))}`
      : empty("코드에서 모델을 찾지 못했습니다", "LangChain 모델, OpenAI·Anthropic·Google 등 공급사 SDK, LiteLLM, 판단 모델을 부르는 코드를 찾아봤습니다.");
    const L = m.type === "LLM", h = L ? ["Tools", "Output schema"] : m.type === "Decision" ? ["Labels", ""] : ["Used for", ""];
    const row = (c) => `<div class="rs-r"><span class="rs-cn">${people(c).slice(0, 6).map(person).join("")}${people(c).length > 6 ? `<details class="rs-fold"><summary>외 ${people(c).length - 6}</summary>${people(c).slice(6).map(person).join("")}</details>` : ""}${c.who.length ? "" : chip("u", "No caller found")}<span class="rs-l">${LONG(c.at)}</span></span><span data-h="Method" class="mono">${esc(c.m)}</span>${L ? `<span data-h="Tools">${cut2(c.tools)}</span><span data-h="Output schema">${c.out ? `<span class="mono">${esc(c.out)}</span>` : none}</span>` : `<span class="rs-2" data-h="${h[0]}">${m.type === "Decision" ? esc((c.labels || []).join(", ")) || none : c.used ? `<span class="mono">${esc(c.used)}</span> 검색에 사용` : none}</span>`}</div>`;
    return `${crumb(["Models", "md"], [m.type, "md"], [mName(m)])}<header class="rs-top"><div><h2>${mName(m)}${chip("n", m.type)}</h2>${mSub(m, true)}<p>${why1(m.why)}</p>${from(m.why)}</div>${kv([["Client", esc(m.cls || "") || `<span class="rs-mu">확인 못함</span>`], ["Endpoint", endp(m) || `<span class="rs-mu">${m.type === "Decision" || !m.at?.length ? "확인 못함" : "코드에 없음 (라이브러리 기본값)"}</span>`], ["Created at", (m.at || []).slice(0, 4).map(LONG).join("<br>")]])}</header>
      <div class="rs-two"><section class="rs-a" id="rsa"><div class="rs-ph"><h3>Called by</h3><small class="num">${m.calls.length}</small></div>${m.calls.length ? `<div class="rs-r rs-hd" aria-hidden="true"><span>Caller</span><span>Method</span><span>${h[0]}</span><span>${h[1]}</span></div>${m.calls.map(row).join("")}` : `<p class="rs-none">이 모델을 부르는 코드를 찾지 못했습니다.</p>`}</section>
      <aside class="rs-b" id="rsb"><div class="rs-ph"><h3>Parameters</h3><small>코드에 적힌 값</small></div>${(m.prm || []).length ? `<dl class="rs-kv rs-pr">${m.prm.map(([k, v, t]) => `<dt class="mono">${esc(k)}</dt><dd>${t === "env" ? envB(v) : `<span class="${t === "code" ? "mono" : ""}">${esc(v)}</span>`}</dd>`).join("")}</dl>` : `<p class="rs-none">코드에 적힌 값이 없습니다.</p>`}</aside></div>`;
  }

  /* ---- APIs ---- */
  const aName = (a) => a.n ? `<b class="${a.type === "Observability" ? "" : "mono"}">${esc(a.n)}</b>` : chip("u", "주소 확인 못함", "실행할 때 정해지는 주소입니다");
  const aIc = (a) => lineIc(a.type === "Observability" ? "observability" : "ext", 30);
  function apis(p) {
    const a = p[1] && AP.find(x => x.id === p[1]);
    if (!a) return AP.length ? `<div class="rs-bar">${seg(AP)}</div>${list("rs-md", ["", "API", "Purpose", "Endpoints", "Called by", ""], groups(AP, x => { const e = uniq(x.calls.map(c => c.ep)); return `<button class="rs-r" data-rs="${esc(pos("ap", x.id))}">${aIc(x)}<span class="rs-n">${aName(x)}${x.also?.length ? `<span class="rs-mu">또는 <span class="mono">${esc(x.also[0])}</span>${alt(x.also.slice(1))}</span>` : ""}${x.n ? "" : src(x.from?.[0])}</span><span class="rs-w">${why1(x.why)}</span><span data-h="Endpoints"><span class="rs-ns" ${e.length > 5 ? `title="${esc(e.join("\n"))}"` : ""}>${e.slice(0, 5).map(y => `<span class="mono">${esc(y)}</span>`).join("")}${e.length > 5 ? `<span class="rs-mu">외 ${e.length - 5}</span>` : ""}</span></span><span data-h="Called by">${cap(callers(x.calls), nm)}</span>${go1}</button>`; }))}`
      : empty("코드에서 외부 API 호출을 찾지 못했습니다", "httpx, requests, aiohttp로 부르는 주소와 Langfuse, LangSmith 같은 추적 도구를 찾아봤습니다.");
    return `${crumb(["APIs", "ap"], [a.type, "ap"], [aName(a)])}<header class="rs-top"><div><h2>${aName(a)}${chip("n", a.type)}</h2><p>${why1(a.why)}</p>${from(a.why)}</div>${kv([["Address", a.env ? envB(a.n) + alts(a.also) : !a.n && a.from?.length ? `<span class="rs-mu">값이 오는 곳</span> ${a.from.slice(0, 5).map(LONG).join("<br>")}` : a.n && a.type !== "Observability" ? `<span class="mono">${esc(a.n)}</span>` : ""], ["Endpoints", String(uniq(a.calls.map(c => c.ep)).length)]])}</header>
      ${list("rs-ap", ["Endpoint", "Tool / function", "Called by", "Code"], a.calls.map(c => `<div class="rs-r"><b class="mono rs-n">${esc(c.ep)}</b><span data-h="Function" class="mono">${esc(c.fn || "—")}</span><span data-h="Called by"><span class="rs-ns">${c.who.length ? people(c).slice(0, 6).map(person).join("") + (people(c).length > 6 ? `<span class="rs-mu">외 ${people(c).length - 6}</span>` : "") : chip("u", "No caller found")}</span></span><span data-h="Code">${LONG(c.at)}</span></div>`).join(""))}`;
  }

  /* ---- By node: everything one node or one endpoint uses ---- */
  const runOrder = (g) => {  // as a run meets them: from the start, breadth first; what no edge reaches comes last
    const nx = {}; for (const e of g.edges || []) (nx[e.source] ||= []).push(e.target);
    const seen = new Set(), q = ["__start__", "START"]; while (q.length) { const x = q.shift(); if (seen.has(x)) continue; seen.add(x); q.push(...(nx[x] || [])); }
    const at = [...seen]; return [...g.nodes].sort((a, b) => (at.indexOf(a.name) + 1 || 1e6) - (at.indexOf(b.name) + 1 || 1e6));
  };
  const UM = new Map();
  function usesOf(k, n) {
    const id = `${k}|${n}`; if (UM.has(id)) return UM.get(id);
    const tools = new Set(k === "node" ? (() => { const [g, x] = n.split(" › "); return (G[g]?.nodes.find(y => y.name === x)?.events || []).filter(e => e.kind === "tool").map(e => e.extra?.tool || e.label); })() : []);
    const mine = (a) => a.who.some(([x, y]) => x === k && y === n) ? "" : (a.who.find(([x, y]) => x === "tool" && tools.has(y)) || [])[1] ?? null;
    const st = [], md = [], ap = [];
    for (const s of ST) for (const t of s.t) for (const c of cards(t)) { if (c.a.op === "graph") continue; const v = mine(c.a); if (v !== null) st.push({ s, t, c, v }); }
    for (const m of MD) for (const c of m.calls) { const v = mine(c); if (v !== null) md.push({ m, c, v }); }
    for (const a of AP) for (const c of a.calls) { if (k === "node" && a.type === "Observability") continue; const v = mine(c); if (v !== null) ap.push({ a, c, v }); }
    const out = { st, md, ap, n: st.length + md.length + ap.length }; UM.set(id, out); return out;
  }
  const NG = [...M.graphs].sort((a, b) => (b.kind === "main") - (a.kind === "main")).filter(g => g.nodes.length);
  const EPS = uniq([...(M.entrypoints || []).flatMap(e => e.routes || []), ...(D ? [...D.tables.flatMap(t => t.acc), ...MD.flatMap(m => m.calls), ...AP.flatMap(a => a.calls)].flatMap(a => a.who.filter(w => w[0] === "api").map(w => w[1])) : [])]);
  function byNode(p) {
    const first = NG.flatMap(g => runOrder(g).map(n => `${g.id} › ${n.name}`)).find(n => usesOf("node", n).n) || (NG[0] && `${NG[0].id} › ${runOrder(NG[0])[0].name}`);
    const [k, n] = p[1] && p[2] ? [p[1], p[2]] : first ? ["node", first] : ["api", EPS[0]];
    if (!n) return empty("노드와 API를 찾지 못했습니다", "");
    const b = (kk, full, text) => { const c = usesOf(kk, full).n, on = k === kk && n === full; return `<button class="rs-nb" data-rs="${esc(pos("nd", kk, full))}" aria-current="${on}"><span class="mono" title="${esc(text)}">${esc(text)}</span><small class="num${c ? "" : " z"}">${c}</small></button>`; };
    const u = usesOf(k, n), via = (v) => v ? `<span class="rs-mu">tool ${esc(v)}</span>` : "";
    const row = (i, a, rw, w, f) => `<div class="rs-r">${i}<span class="rs-n">${a}</span><span>${RW[rw]()}</span><span class="rs-w">${w || none}</span><span class="rs-l">${f}</span></div>`;
    const sec = (h, l) => l.length ? `<h3 class="rs-gh">${h} <span class="num">${l.length}</span></h3>${l.join("")}` : "";
    const obs = AP.filter(a => a.type === "Observability").map(a => a.n), auto = [live.length ? "checkpoint 저장" : "", ...obs.map(o => `${esc(o)} 전송`)].filter(Boolean);
    const gn = (g) => NG.length > 1 ? gLabel(g.id) || displayName(g) : "";
    return `<div class="rs-bn"><nav class="rs-side" id="rsa" aria-label="노드와 API">${NG.map(g => `<h3 class="rs-gh">${esc(gn(g) || "Nodes")}<small>실행 순서</small></h3>${runOrder(g).map(x => b("node", `${g.id} › ${x.name}`, x.name)).join("")}`).join("")}${EPS.length ? `<h3 class="rs-gh">API endpoints</h3>${EPS.map(x => b("api", x, x)).join("")}` : ""}</nav>
      <section class="rs-main rs-un" id="rsb"><div class="rs-ph"><h3 class="mono">${esc(k === "node" ? label("node", n) : n)}</h3><small>이 코드가 쓰는 리소스 <span class="num">${u.n}</span></small>${k === "node" ? `<button class="btn sm" data-dv-go="${esc(n)}">${icon("graph")}지도에서 보기</button>` : ""}</div>
      ${sec("Storage", u.st.map(({ s, t, c, v }) => row(mark(s.kind), `<button class="rs-o" data-rs="${esc(pos("db", s.id, key(t)))}">${t.unk ? "이름 확인 못함" : `<b class="mono">${esc(t.n)}</b>`}</button><span class="rs-mu">${esc(s.label)}</span>`, c.rw, [c.a.cols.includes("*") ? "모든 컬럼" : esc(inOrder(t, c.a.cols).join(", ")), c.a.drop ? "행 삭제" : "", c.a.cond?.length ? `<span class="rs-mu">조건 ${esc(c.a.cond.join(", "))}</span>` : "", via(v)].filter(Boolean).join("<br>"), `${c.a.fn ? `<span class="mono">${esc(c.a.fn)}</span><br>` : ""}${LONG(c.a.at)}`)))}
      ${sec("Models", u.md.map(({ m, c, v }) => row(lineIc("llm", 30), `<button class="rs-o" data-rs="${esc(pos("md", m.id))}">${mName(m)}</button><span class="rs-mu">${esc(m.type)}${m.cls ? ` · ${esc(m.cls)}` : ""}</span>`, "call", [c.tools?.length ? `tool ${esc(c.tools.join(", "))}` : "", c.out ? `출력 <span class="mono">${esc(c.out)}</span>` : "", c.labels?.length ? esc(c.labels.join(", ")) : "", via(v)].filter(Boolean).join("<br>") || `<span class="mono">${esc(c.m)}</span>`, LONG(c.at))))}
      ${sec("APIs", u.ap.map(({ a, c, v }) => row(aIc(a), `<button class="rs-o" data-rs="${esc(pos("ap", a.id))}"><b class="mono">${esc(c.ep)}</b></button><span class="rs-mu">${esc(a.n || "주소 확인 못함")}</span>`, "call", v ? via(v) : `<span class="mono">${esc(c.fn || "")}</span>`, LONG(c.at))))}
      ${u.n ? "" : `<p class="rs-none">이 코드가 쓰는 저장소, 모델, API를 찾지 못했습니다.</p>`}${k === "node" && auto.length ? `<p class="rs-none">${auto.join("과 ")}은 모든 노드에서 자동으로 일어나므로 여기서 제외합니다.</p>` : ""}</section></div>`;
  }

  /* ---- Disconnected: in the deployment files, never reached by this code ---- */
  const disc = () => `<div class="rs-note"><span><b>배포 파일에는 있지만 에이전트 코드에 접속하는 곳이 없습니다.</b> 연결이 끊긴 장애 상태를 뜻하지 않습니다.</span></div>${D.off.length ? list("rs-di", ["", "Resource", "Used by", "Defined in"], D.off.map(o => `<div class="rs-r">${o.label === "MinIO" ? brand("minio", 30) : mark(o.kind)}<span class="rs-n"><b>${esc(o.label)}</b><span class="rs-mu">${esc(o.type)}${o.n ? ` · <span class="mono">${esc(o.n)}</span>` : ""}</span></span><span data-h="Used by">${o.users.length ? `${o.users.map(u => `<span class="mono">${esc(u)}</span>`).join(", ")} 서비스` : `<span class="rs-mu">쓰는 서비스 확인 못함</span>`}</span><span data-h="Defined in">${LONG(o.at)}</span></div>`).join("")) : empty("해당하는 리소스가 없습니다", "배포 파일에 정의된 저장소는 모두 코드에서 접속하거나, 접속 여부를 확인하지 못했습니다.")}`;

  /* ---- dialogs ---- */
  const Q1 = /*__DV_SIZE__*/"", Q2 = /*__DV_BIG__*/"";
  const UN = { sqlfile: "해석하지 못한 .sql 파일", sql: "실행할 때 만들어지는 SQL", name: "테이블 이름이 실행할 때 정해짐", llm: "LLM이 SQL을 만듦", parse: "SQL을 해석하지 못함", lib: "라이브러리는 있지만 읽고 쓰는 코드를 찾지 못함" };
  function dialog() {
    if (!X.dlg) return "";
    if (DBV.mine(X.dlg)) return DBV.dialog();
    const top = (t, cls) => `<div class="dv-dim" data-dv="shut"></div><div class="dv-dlg ${cls || ""}" role="dialog" aria-modal="true" aria-label="${t}"><header><h2>${t}</h2><button class="icon-btn" data-dv="shut" aria-label="닫기">${ic(I.x)}</button></header>`;
    if (X.dlg === "un") return `${top(`확인 못함 ${D.unknown.length}`, "s")}<p class="dv-say">코드만 보고는 어떤 테이블인지 알 수 없는 곳입니다. 목록에는 없습니다.</p><ul class="ul">${D.unknown.map(u => `<li><span>${UN[u.why] || esc(u.why)}${u.kind ? ` <small>${esc(D.stores.find(s => s.kind === u.kind)?.label || u.kind)}</small>` : ""}</span>${lk([u.file, u.line])}</li>`).join("")}</ul></div>`;
    const B = X.dlg === "big", cost = B ? [["읽는 양", "본문을 뺀 테이블 전체"], ["제한 시간", "쿼리마다 30초"], ["실행 시점", "사용이 적은 시간"], ["결과에 없는 것", "대화 내용, thread_id 원래 값"]] : [["읽는 양", "테이블마다 약 16 MB"], ["제한 시간", "쿼리마다 5초"], ["잠금 대기", "0.5초"], ["결과에 없는 것", "대화 내용, thread_id"]];
    return `${top("DB에서 크기 확인")}<div class="ix-seg dv-qs" role="group" aria-label="쿼리 종류"><button data-dv-dlg="size" aria-pressed="${!B}">필드별 비중</button><button data-dv-dlg="big" aria-pressed="${B}">가장 큰 행</button></div>
      <ol><li><div class="h"><b>쿼리 복사</b><span>읽기 전용 쿼리입니다. DB를 볼 수 있는 사람이 psql이나 DB 도구에서 실행하세요.</span></div><div class="cost">${cost.map(([a, b]) => `<span><b>${a}</b>${b}</span>`).join("")}</div><pre tabindex="0" aria-label="쿼리">${esc(B ? Q2 : Q1)}</pre><button class="btn" data-dv="copy">${ic(I.copy)}<span>쿼리 복사</span></button></li>
      <li data-private><div class="h"><b>결과 붙여넣기</b><span>이 화면에서만 읽습니다. 서버나 AI에 보내지 않습니다.</span></div><textarea id="dvp" aria-label="쿼리 결과" placeholder="psql 이나 DB 도구에서 나온 표를 열 이름까지 붙여넣으세요" spellcheck="false">${esc(X.paste)}</textarea><div class="fr"><div class="err" role="alert">${esc(X.err)}</div><button class="btn btn-primary" data-dv="apply">화면에 표시</button></div></li></ol></div>`;
  }

  /* ---- keep on this computer: only when asked, only the numbers, only in the app ---- */
  const API = IN_APP && !new URLSearchParams(location.search).get("ver") && !new URLSearchParams(location.search).get("trace"), PATH = new URLSearchParams(location.search).get("path");
  const canSave = () => API && !!window.LGS_EXPLAIN;
  const call = (body) => fetch("/api/data/sizes", { method: "POST", headers: { "Content-Type": "application/json", "X-LGS-Explain": window.LGS_EXPLAIN }, body: JSON.stringify({ path: PATH, ...body }) }).then(r => r.json()).catch(() => ({ error: "앱 서버에 연결하지 못했습니다" }));
  const day = (t) => { const d = new Date(t * 1000); return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`; };
  async function save() { const j = await call({ do: "save", sizes: X.sizes, grow: X.grow }); if (j.error) return toast(j.error); X.saved = day(j.made); draw(); }
  async function load() { if (!canSave() || !pg) return; const j = await call({ do: "load" }); if (!j.sizes || X.sizes) return; X.sizes = { bad: 0, first: "", total: {}, ...j.sizes }; X.grow = j.grow || null; X.saved = day(j.made); if (on()) draw(); }
  if (API) addEventListener("DOMContentLoaded", load);

  /* ---- draw ---- */
  const on = () => !!$("#v-infra .rs");
  // the reading stops at a fixed amount of work, never at a time: the same code always gives the same page
  function stopped() {
    const l = D?.left, e = (IXD?.coverage?.skipped || []).find(s => s.reason === "limit" || s.reason === "time"), out = [];
    if (D?.partial) out.push(`코드가 너무 커서 끝까지 읽지 못했습니다. 저장소, 테이블, 모델, 외부 API와 그것을 쓰는 코드가 빠져 있을 수 있습니다.${l ? ` 읽지 못한 파일 ${l[0]}개: <span class="mono">${l[1].map(esc).join(", ")}</span>${l[0] > l[1].length ? " 등" : ""}` : ""}`);
    if (e) out.push(`파일이 너무 많아 환경 변수와 배포 설정을 끝까지 읽지 못했습니다. 빠진 항목이 있을 수 있습니다.${e.file !== "…" ? ` 여기부터 읽지 못함: <span class="mono">${esc(e.file)}</span>` : ""}`);
    return out.join("<br>");
  }
  const note = (t) => `<div class="dv-note top">${icon("warn")}<span>${t}</span></div>`;
  const notes = () => [D.parser ? "" : "SQL을 읽는 부품(sqlglot)을 불러오지 못해 SQL 문자열 안의 테이블과 필드는 빠져 있습니다. 앱을 업데이트하거나 다시 설치하면 돌아옵니다.", stopped()].filter(Boolean).map(note).join("");
  const canBuild = () => NOTIFY?.acts?.rebuild || BR.enabled && BR.rebuild;
  const oldNote = () => OLD ? `<div class="dv-note top">${icon("info")}<span>이전 버전으로 만든 지도라 용도, 모델, API 정보가 없습니다.${canBuild() ? " 다시 분석하면 보입니다." : ' <span class="mono">lgs build</span> 로 다시 만들면 보입니다.'}</span>${canBuild() ? `<button class="btn sm" data-dv="rebuild">다시 분석</button>` : ""}</div>` : "";
  let was = "";
  function html() {
    const p = at(); if (was !== (S.ix || "db")) { was = S.ix || "db"; if (!X.keep) { X.f = ""; if (X.b === "state") X.b = "schema"; } X.keep = false; }
    const f = { db: storage, md: models, ap: apis, nd: byNode, di: disc }[p[0]] || storage;
    return `<div class="rs">${oldNote()}${D ? notes() + `<div class="rs-pg${f === storage && p[1] ? " fit" : ""}">${f(p)}</div>${dialog()}` : ""}</div>`;
  }
  function draw(keep = true) {
    const v = $("#v-infra .rs"); if (!v) return;
    const box = [".rs-pg", "#rsa", "#rsb", "#rsl", "#rsd", ".rs-ls", ".db-gr", ".dv-dlg", "#dbq"], y = box.map(i => keep ? [$("#v-infra " + i)?.scrollTop || 0, $("#v-infra " + i)?.scrollLeft || 0] : [0, 0]), a = document.activeElement, was = a?.closest?.(".rs") && focusKey(a), sel = was && a.selectionStart != null && /^(text|password|textarea)$/.test(a.type) ? [a.selectionStart, a.selectionEnd] : null;
    v.outerHTML = html(); box.forEach((i, n) => { const el = $("#v-infra " + i); if (el) { if (y[n][0]) el.scrollTop = y[n][0]; if (y[n][1]) el.scrollLeft = y[n][1]; } });
    DBV.filled();
    const to = was && $(`${X.dlg ? ".dv-dlg" : ".rs"} ${was}`);
    if (to) { to.focus({ preventScroll: true }); if (sel) try { to.setSelectionRange(...sel); } catch {} } else if (X.dlg) ($("#dbGo:not(:disabled)") || $(".dv-dlg .icon-btn"))?.focus({ preventScroll: true });
    pill();
  }
  const focusKey = (a) => a.id ? "#" + CSS.escape(a.id) : a.name ? `[name="${CSS.escape(a.name)}"]` : [...a.attributes].filter(x => x.name.startsWith("data-") && x.value).map(x => `[${x.name}="${CSS.escape(x.value)}"]`).join("") || null;
  // the app's chat button floats above this page: out of the way while a dialog is open
  const pill = () => { try { if (IN_APP) parent.document.body.classList.toggle("dv-dlg-on", !!X.dlg); } catch {} };
  addEventListener("pagehide", () => { X.dlg = ""; pill(); });
  // scrolls the nearest scrolling box only: scrollIntoView also shifts the page itself inside the app's frame
  const into = (el, top, pad = 0) => {  // pad: what stays over the top of the box
    let b = el?.parentElement; while (b && !(/auto|scroll/.test(getComputedStyle(b).overflowY) && b.scrollHeight > b.clientHeight)) b = b.parentElement;
    if (!b || b === document.body || b === document.documentElement) return;
    const r = el.getBoundingClientRect(), v = b.getBoundingClientRect();
    if (top || r.top < v.top + pad) b.scrollTop += r.top - v.top - pad; else if (r.bottom > v.bottom) b.scrollTop += Math.min(r.bottom - v.bottom, r.top - v.top);
  };
  const see = () => { for (const q of ['.rs-nb[aria-current="true"]', '.rs-t[aria-current="true"]', ".rs-co.on"]) into($("#v-infra " + q)); };
  let from1 = null;  // the control a dialog was opened from: focus goes back to it
  document.addEventListener("click", (e) => {
    const b = e.target.closest?.("#v-infra :is([data-dv], [data-rs], [data-rs-ty], [data-rs-c], [data-rs-b], [data-dv-dlg], [data-dv-go])"); if (!b) return;
    const d = b.dataset;
    if (d.dvGo) { const [g, n] = d.dvGo.split(" › "); go({ tab: "map", graph: g, node: n }); return; }
    if (d.rs) { const l = "#v-infra :is(.rs-side, .rs-tl)", y = $(l)?.scrollTop, was = $(".rs-t[aria-current]") && at()[1]; go({ tab: "infra", ix: d.rs }); if (y && $(l) && (!was || was === at()[1])) $(l).scrollTop = y; if (b.classList.contains("rs-t")) $('.rs-t[aria-current="true"]')?.focus({ preventScroll: true }); if (b.classList.contains("rs-nb") && matchMedia("(max-width:900px)").matches) into($("#rsb"), 1); return; }
    if (d.rsTy) X.ty = d.rsTy;
    else if (d.rsC !== undefined) X.f = X.f === d.rsC ? "" : d.rsC;
    else if (d.rsB) { X.b = d.rsB; X.f = ""; draw(); if ($("#rsd")) $("#rsd").scrollTop = 0; return; }
    else if (d.dvDlg) { if (!X.dlg) from1 = focusKey(b); X.paste = X.dlg && X.dlg !== d.dvDlg ? "" : $("#dvp")?.value || ""; X.err = ""; X.dlg = d.dvDlg; }
    else if (d.dv === "shut") { shut(); return; }
    else if (d.dv === "rebuild") { if (NOTIFY?.acts?.rebuild) NOTIFY.acts.rebuild(); else $("#rebuildBtn")?.click(); return; }
    else if (d.dv === "more") X.more = true;
    else if (d.dv === "copy") { copyQ(b); return; }
    else if (d.dv === "save") { save(); return; }
    else if (d.dv === "drop") { X.sizes = X.grow = null; if (X.saved) call({ do: "drop" }); X.saved = ""; }
    else if (d.dv === "apply") {
      X.paste = $("#dvp").value;
      try { if (X.dlg === "big") { X.grow = readGrow(X.paste); X.b = "state"; if (known.has(X.grow.f)) X.f = "state:" + X.grow.f; else toast("가장 큰 행의 필드가 이 지도의 State에 없습니다"); } else { X.sizes = readSizes(X.paste); const p = at(); if (!X.sizes.tables[p[2]]) { const n = Object.keys(X.sizes.tables)[0]; if (ST.some(s => s.id === p[1] && s.t.some(t => t.n === n))) S.ix = was = pos("db", p[1], n); } X.b = "state"; } X.err = X.paste = X.dlg = ""; X.saved = ""; hashNow(); }
      catch (x) { X.err = x instanceof Bad ? x.message : "결과를 읽지 못했습니다."; }
    }
    draw(d.rsTy === undefined);
    if (d.rsC !== undefined && X.f) into($("#v-infra .rs-co.on"));
    if (X.err) $("#dvp")?.focus();
  });
  function copyQ(b) { const t = X.dlg === "big" ? Q2 : Q1, ok = () => { $("span", b).textContent = "복사됨"; }; (navigator.clipboard?.writeText(t) || Promise.reject()).then(ok).catch(() => { const a = Object.assign(document.createElement("textarea"), { value: t }); a.style.cssText = "position:fixed;left:-99px"; b.after(a); a.select(); document.execCommand("copy") ? ok() : toast("복사하지 못했습니다. 쿼리를 직접 선택해 복사하세요."); a.remove(); }); }
  function shut() { X.dlg = X.err = X.paste = ""; DBV.closed(); draw(); if (from1) $("#v-infra " + from1)?.focus({ preventScroll: true }); }
  addEventListener("keydown", (e) => {  // before the map's own keys
    if (!X.dlg || !$("#v-infra .dv-dlg")) return;
    if (e.key === "Escape") { e.preventDefault(); e.stopImmediatePropagation(); shut(); return; }
    if (e.key !== "Tab") return;
    const f = $$(".dv-dlg :is(button, textarea, input, select, pre[tabindex]):not(:disabled)"), i = f.indexOf(document.activeElement);
    if (e.shiftKey ? i <= 0 : i === f.length - 1 || i < 0) { e.preventDefault(); f.at(e.shiftKey ? -1 : 0).focus(); }
  }, true);
  document.addEventListener("input", (e) => {  // the rows alone: the box being typed in stays as it is
    if (e.target.id !== "rsq") return; const s = ST.find(s => s.id === e.target.dataset.sid), p = at(); X.qs = s.id; X.q = e.target.value;
    const q = p[2] === "~query", L = rowsOf(s, p[2] && !q && DBV.tables(s).find(x => key(x) === p[2]), q); $("#rsr").innerHTML = L.html;
  });
  addEventListener("keydown", (e) => {
    const a = document.activeElement, box = a?.id === "rsq"; if (X.dlg || e.isComposing || !box && !a?.matches?.(".many ~ #rsr .rs-t")) return;
    if (box && e.key === "Escape" && a.value) { e.preventDefault(); e.stopImmediatePropagation(); a.value = ""; a.dispatchEvent(new Event("input", { bubbles: true })); return; }
    const l = $$("#rsr .rs-t"), i = l.indexOf(a), to = e.key === "ArrowDown" ? l[i + 1] : box ? null : e.key === "ArrowUp" ? i ? l[i - 1] : $("#rsq") : e.key === "Home" ? l[0] : e.key === "End" ? l.at(-1) : null;
    if (to) { e.preventDefault(); e.stopImmediatePropagation(); to.focus({ preventScroll: true }); if (to !== $("#rsq")) into(to, 0, 130); }
  }, true);
  (window.lgsFloats || []).push((w) => { if (w === "view" && X.dlg) { X.dlg = X.err = X.paste = ""; DBV.closed(); pill(); } });

  DBV.lend({ X, ic, I, pos, mark, shut, draw: () => { if (on()) draw(); }, key, stores: () => ST, store: (sid) => ST.find(s => s.id === sid), table: () => { const p = at(), s = ST.find(s => s.id === p[1]); return s && DBV.tables(s).find(t => key(t) === p[2]); }, from: (b) => { from1 = focusKey(b); },
    arrive: (sid) => { if (at()[1] === sid) draw(); else go({ tab: "infra", ix: pos("db", sid) }); $("#v-infra .db-seg button")?.focus({ preventScroll: true }); },
    left: (sid) => { if (X.b === "data") X.b = "schema"; const p = at(); if (p[1] === sid && p[2] && !DBV.tables(ST.find(s => s.id === sid)).some(t => key(t) === p[2])) { S.ix = was = pos("db", sid); hashNow(); } } });

  /* ---- ways in: header search, a State field's panel, a node's panel, a table chip of Deployment ---- */
  function open(table, field = "", sid = "") {
    const low = String(table).toLowerCase(), s = ST.find(s => (!sid || s.id === sid) && s.t.some(t => t.n.toLowerCase() === low)); if (!s) return false;
    Object.assign(X, { f: field, b: field.startsWith("state:") ? "state" : "schema", dlg: "", keep: true }); was = "";
    IX.sel = IX.node = null; go({ tab: "infra", ix: pos("db", s.id, s.t.find(t => t.n.toLowerCase() === low).n) }); requestAnimationFrame(see); return true;
  }
  let ix = null;
  const index = () => ix ||= [ST.flatMap(s => s.t.filter(t => !t.unk).map(t => ({ name: t.n, sub: s.label, ic: "db", more: purposeT(t)?.t || "", desc: "", run: () => open(t.n, "", s.id) }))),
    ST.flatMap(s => s.t.filter(t => !t.lib).flatMap(t => t.cols.map(c => ({ name: c.name, sub: `${t.n} · ${s.label}`, ic: "db", more: `${t.n}.${c.name}`, desc: "", run: () => open(t.n, c.name, s.id) })))),
    [...MD.filter(m => m.n || m.envn).map(m => ({ name: m.n || m.envn, sub: `${m.type}${m.cls ? " · " + m.cls : ""}`, ic: "llm", more: m.env?.[0] || "", desc: "", run: () => go({ tab: "infra", ix: pos("md", m.id) }) })), ...AP.filter(a => a.n).map(a => ({ name: a.n, sub: a.type, ic: "http", more: a.calls.map(c => c.ep).join(" "), desc: "", run: () => go({ tab: "infra", ix: pos("ap", a.id) }) }))]];
  function ofState(it) {  // the State field's own panel: how the checkpointer keeps it
    const c = CK.find(c => c.n === it.name); if (!c || !live.length || !saved) return "";
    return `<section class="fsec"><h3>${icon("db")}체크포인트 저장${c.lv ? ` <span class="ftag warn">먼저 볼 필드</span>` : ""}</h3><div class="dv-in">${c.why.map(w => `<p>${esc(why(w))} ${lk(w.at)}</p>`).join("") || `<p class="muted">크게 늘어날 이유를 코드에서 찾지 못했습니다.</p>`}<button class="btn sm" data-dv-open="${esc(saved.n)}" data-sid="${esc(saved.s)}" data-f="${esc("state:" + c.n)}">${icon("db")}Storage에서 보기</button></div></section>`;
  }
  function ofNode(g, n) {  // the tables, models and APIs this node reaches
    if (!D) return "";
    const u = usesOf("node", `${g.id} › ${n.name}`), t = uniq(u.st, x => x.t).filter(x => !x.t.unk), rw = (x) => { const k = new Set(u.st.filter(y => y.t === x.t).map(y => y.c.rw)); return k.size > 1 ? "Read, Write" : k.has("write") ? "Write" : "Read"; };
    const m = uniq(u.md.map(x => x.m)), a = uniq(u.ap.map(x => x.a)).filter(x => x.n);
    return t.length || m.length || a.length ? `<div class="dv-in dv-tabs">${t.map(x => `<button class="chip" data-dv-open="${esc(x.t.n)}" data-sid="${esc(x.s.id)}">${icon("db")}${esc(x.t.n)} <span class="muted">${rw(x)}</span></button>`).join("")}${m.map(x => `<button class="chip" data-rs-open="${esc(pos("md", x.id))}">${icon("spark")}${esc(x.n || x.envn || x.cls || x.type)}</button>`).join("")}${a.map(x => `<button class="chip" data-rs-open="${esc(pos("ap", x.id))}">${icon("globe")}${esc(x.n)}</button>`).join("")}</div>` : "";
  }
  document.addEventListener("click", (e) => { const b = e.target.closest?.("[data-dv-open], [data-rs-open]"); if (!b) return; if (b.dataset.rsOpen) go({ tab: "infra", ix: b.dataset.rsOpen }); else open(b.dataset.dvOpen, b.dataset.f || "", b.dataset.sid || ""); });
  const nodesOf = (name) => { const m = new Map(); for (const t of D?.tables || []) if (!t.lib && t.n.toLowerCase() === String(name).toLowerCase()) for (const a of t.acc) for (const [k, n] of a.who) if (k === "node") { const u = m.get(n) || m.set(n, { rw: new Set(), at: a.at, conf: a.conf }).get(n); rwOf(a).forEach(x => u.rw.add(x)); } return [...m].map(([n, u]) => { const [graph, node] = n.split(" › "); return { graph, node, rw: u.rw.size > 1 ? "read+write" : [...u.rw][0], file: u.at[0], line: u.at[1], conf: u.conf || "inferred" }; }); };
  const nodePos = (g, n) => pos("nd", "node", `${g} › ${n}`);
  return { on: !!D, old: OLD, nodesOf, nodePos, count: { db: ST.length, md: MD.length, ap: AP.length, di: D?.off.length || 0 }, total: TOTAL, html, begin: DBV.begin, stopped: () => stopped() && note(stopped()), after: see, open, index, ofState, ofNode, crumb, read: { sizes: readSizes, grow: readGrow } };
})();
window.lgsData = DV;
