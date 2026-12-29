/* ---------- Infra › 데이터: every table the code reads or writes, its fields, and who does it (model.data, dbmap.py) ----------
   Three columns: stores and tables, fields, who. The tables LangGraph keeps the State in list the State fields and why one may
   grow, each reason with its place in the code. Real sizes only ever come from a query result the user pastes: read here, kept in
   this page (or on this computer when the user asks), never sent anywhere. */
const DV = (() => {
  const D = M.data || null;
  // the checkpointer keeps a field by its name: the same name in two State classes is one row
  const CK = (() => {
    const m = new Map(), add = (a, b, k) => { b.forEach(x => { if (!a.some(y => k(y) === k(x))) a.push(x); }); return a; };
    for (const c of D?.ck?.fields || []) { const o = m.get(c.n); if (!o) { m.set(c.n, { ...c, w: [...c.w], r: [...c.r], again: [...c.again], why: [...c.why], sites: [c.site] }); continue; } for (const k of ["w", "r", "again"]) add(o[k], c[k], x => x.who); add(o.why, c.why, x => x.k); add(o.sites, [c.site], String); o.lv = Math.max(o.lv, c.lv); o.api ||= c.api; o.red ||= c.red; }
    return [...m.values()].sort((a, b) => b.lv - a.lv);
  })();
  const ic = (d, w = 15) => `<svg viewBox="0 0 24 24" width="${w}" height="${w}" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${d}</svg>`;
  const I = { find: '<circle cx="11" cy="11" r="6.5"/><path d="m16 16 4.5 4.5"/>', warn: '<path d="M12 4 2.8 20h18.4zM12 10v4.5M12 17.4v.1"/>', x: '<path d="m6 6 12 12M18 6 6 18"/>', chev: '<path d="m9 6 6 6-6 6"/>', rul: '<path d="M4 19V9M10 19V5M16 19v-7M21 19H3"/>', copy: '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V4H4v12h4"/>', trash: '<path d="M4 7h16M9 7V4h6v3M6.5 7l1 13h9l1-13"/>' };
  const MARK = { postgres: "postgresql", mysql: "mysql", sqlite: "sqlite", mongo: "mongodb", redis: "redis", qdrant: "qdrant", elastic: "elasticsearch" };
  const LINE = { blob: "storage", search: "search", ck: "database" };
  const mark = (id, w = 24) => MARK[id] ? brand(MARK[id], w) : lineIc(IXK[LINE[id]] ? LINE[id] : "database", w);
  const KIND_KO = { node: ["노드", "agent"], tool: ["Tool", "tool"], api: ["API", "http"], lib: ["LangGraph", "llm"], code: ["코드", "code"] };
  const base = (f) => String(f || "").split("/").pop();
  const X = { s: "", t: "", f: "", u: "", rw: "", q: "", more: false, dlg: "", big: false, paste: "", err: "", open: new Set(), sizes: null, grow: null, saved: "", made: 0 };

  /* ---- the model as this screen needs it ---- */
  const savers = (D?.savers || []).filter(s => s.how !== "store"), live = savers.filter(s => s.how !== "memory"), pg = live.some(s => s.kind === "postgres");
  const whole = live.length && live.every(s => s.how === "whole");
  const isCk = (t) => !!t.lib && t.lib !== "store";
  const rowOf = (a) => a.who.length ? a.who : [["code", a.fn ? `${a.fn}()` : base(a.at[0])]];
  function stores() {
    if (!D) return [];
    const lib = D.tables.filter(t => t.lib), out = [];
    if (lib.length || CK.length) {
      const t = lib.length ? lib.map(t => ({ ...t })) : [{ db: "ck", n: "State", cols: [], acc: [], lib: "none" }];
      const kinds = [...new Set(lib.map(t => D.stores.find(s => s.id === t.db)?.label || t.db))];
      out.push({ id: "ck", mk: lib[0]?.db || "ck", label: "LangGraph 저장", sub: kinds.join(", ") || (savers.length ? "메모리에만 저장" : "체크포인터 찾지 못함"), conn: [...lib.length ? D.stores.filter(s => lib.some(t => t.db === s.id)).flatMap(s => s.conn.filter(c => /Saver|Store/.test(c.what))) : []], t });
    }
    for (const o of D.stores) { const s = lib.length ? { ...o, conn: o.conn.filter(c => !/Saver|Store$/.test(c.what)) } : o; const t = D.tables.filter(t => t.db === s.id && !t.lib); if (t.length || !lib.some(x => x.db === s.id)) out.push({ ...s, mk: s.id, sub: s.conn.map(c => c.what).filter((x, i, a) => a.indexOf(x) === i).slice(0, 2).join(", ") || "연결 코드 찾지 못함", t }); }
    return out;
  }
  const ST = stores(), TOTAL = ST.reduce((a, s) => a + s.t.length, 0);
  if (TOTAL <= 40) ST.forEach(s => X.open.add(s.id));
  const st = () => ST.find(s => s.id === X.s) || ST[0], tb = () => st()?.t.find(t => t.n === X.t) || st()?.t[0];
  const state = (t) => isCk(t) && t.lib !== "checkpoints" || t.lib === "none" || isCk(t) && !tableSplit(t);  // which tables list State fields
  function tableSplit(t) { return ["postgres", "mysql"].includes(t.db); }

  // one node function drawn in several graphs is one row (its graphs in `gs`), the main graph's name first
  const FID = new Map();
  const nodeId = (full) => { if (!FID.has(full)) { const [g, n] = full.split(" › "), f = G[g]?.nodes.find(x => x.name === n)?.func; FID.set(full, f?.file ? `node|${n}|${f.file}:${f.line}` : `node|${full}`); } return FID.get(full); };
  // who touches a table: kind|name -> { k, n, w: fields, r: fields, at: [[file, line]], part: some fields are not known }
  const UC = new Map();
  function users(t) {
    if (UC.has(t)) return UC.get(t);
    const m = new Map(), get = (k, n) => { const id = k === "node" ? nodeId(n) : `${k}|${n}`, u = m.get(id); if (u) { if (k === "node" && !u.gs.includes(n)) { u.gs.push(n); if (G[n.split(" › ")[0]]?.kind === "main") u.n = n; } return u; } return m.set(id, { id, k, n, gs: [n], w: new Set(), r: new Set(), ag: new Set(), at: { w: [], r: [], ag: [] }, of: { w: Object.create(null), r: Object.create(null), ag: Object.create(null) }, part: { w: false, r: false }, drop: false, conf: null }).get(id); };
    if (state(t)) {
      for (const c of CK) for (const [key, list] of [["w", c.w], ["r", c.r], ["ag", c.again]]) for (const x of list) { const u = get("node", x.who); u[key].add(c.n); u.at[key].push(x.at); u.of[key][c.n] ||= x.at; }
    } else for (const a of t.acc) for (const [k, n] of rowOf(a)) for (const key of a.rw === "both" ? ["w", "r"] : [a.rw[0]]) {
      const u = get(k, n); a.cols.forEach(c => { u[key].add(c); u.of[key][c] ||= a.at; }); u.at[key].push(a.at); if (!a.cols.length || a.some) u.part[key] = true; if (a.drop) u.drop = true; if (a.conf) u.conf = a.conf;
    }
    const out = [...m.values()]; UC.set(t, out); return out;
  }
  const does = (u, k) => u.at[k].length > 0;
  const has = (u, k, c) => u[k].has(c) || u[k].has("*");
  const cnt = (t) => { const u = users(t); return state(t) ? [u.filter(x => does(x, "w") || does(x, "ag")).length, u.filter(x => does(x, "r")).length] : [u.filter(x => does(x, "w")).length, u.filter(x => does(x, "r")).length]; };
  const names = (t) => state(t) ? CK.map(c => c.n) : t.cols.map(c => c.name);
  const hit = (t, s) => { const q = X.q.trim().toLowerCase(); if (X.u && !users(t).some(x => x.id === X.u)) return false; if (X.rw && !cnt(t)[X.rw === "w" ? 0 : 1]) return false; return !q || t.n.toLowerCase().includes(q) || `${s.label} ${s.sub}`.toLowerCase().includes(q) || names(t).some(n => n.toLowerCase().includes(q)); };

  /* ---- why a State field is worth a look: what the code shows, with the place. Never a size. ---- */
  const WHY = {
    double: (w) => w.loop ? "반복하는 구간에서 State를 통째로 반환해, 돌 때마다 이 목록이 2배" : `State를 통째로 반환하는 노드를 한 번에 ${w.n}개까지 지나며, 그때마다 이 목록이 2배`,
    append: (w) => `이어 붙이는 필드인데 State를 통째로 반환하는 노드가 ${w.n}개`,
    messages: () => "대화 메시지가 계속 쌓이는 필드", docs: () => "검색한 문서 본문이 들어가는 타입", table: () => "표 전체가 들어가는 타입", bytes: () => "파일 바이트가 들어가는 타입", api: () => "API 응답 전체를 넣는 코드" };
  const why = (w) => (WHY[w.k] || (() => w.k))(w);
  const lk = (at) => at?.[0] ? epLink(at) : "";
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

  /* ---- columns ---- */
  const tag = (t, title, cls = "") => `<span class="dv-tag ${cls}" title="${esc(title)}">${t}</span>`;
  function tree() {
    const q = X.q.trim().toLowerCase(); let shown = 0;
    const body = ST.map(s => {
      const l = s.t.filter(t => hit(t, s)); shown += l.length; if (!l.length) return X.q || X.u || X.rw || s.t.length ? "" : `<section class="dv-s"><div class="dv-sh flat">${mark(s.mk)}<span class="tx"><b>${esc(s.label)}</b><small>${esc(s.sub)}</small></span></div><p class="dv-none in">읽고 쓰는 코드를 찾지 못했습니다</p></section>`;
      const open = q || X.u || X.rw || s === st() || X.open.has(s.id);
      return `<section class="dv-s"><button class="dv-sh" data-dv-s="${esc(s.id)}" aria-expanded="${!!open}">${mark(s.mk)}<span class="tx"><b>${esc(s.label)}</b><small>${esc(s.sub)}</small></span><span class="n num">${l.length}</span><i class="cv">${ic(I.chev, 13)}</i></button>${open ? l.map(t => {
        const [w, r] = cnt(t), m = q && !t.n.toLowerCase().includes(q) ? names(t).find(n => n.toLowerCase().includes(q)) : "", red = state(t) && t.lib !== "checkpoint_writes" && CK.some(c => c.lv === 2);
        return `<button class="dv-t" data-dv-t="${esc(t.n)}" data-of="${esc(s.id)}" aria-current="${s === st() && t === tb()}" title="${esc(t.n)}"><span class="nm">${esc(t.lib === "none" ? "State 필드" : t.n)}${m ? `<small>${esc(m)}</small>` : ""}</span>${red ? `<i class="al" title="먼저 확인할 필드가 있습니다">${ic(I.warn, 14)}</i>` : ""}<span class="c w${w ? "" : " z"}">${w || "·"}</span><span class="c r${r ? "" : " z"}">${r || "·"}</span></button>`; }).join("") : ""}</section>`;
    }).join("");
    const u = X.u && ST.flatMap(s => s.t).flatMap(users).find(x => x.id === X.u);
    return `<aside class="dv-a"><div class="dv-find">${ic(I.find)}<input id="dvq" value="${esc(X.q)}" placeholder="테이블, 필드 찾기" aria-label="테이블, 필드 찾기" autocomplete="off">${X.q ? `<button data-dv="clr" aria-label="지우기">${ic(I.x, 13)}</button>` : ""}</div>
      <div class="dv-seg" role="group" aria-label="쓰기, 읽기로 거르기">${[["", "전체"], ["w", "쓰기"], ["r", "읽기"]].map(([k, l]) => `<button data-dv-rw="${k}" aria-pressed="${X.rw === k}">${l}</button>`).join("")}<span class="hd" aria-hidden="true"><span>쓰기</span><span>읽기</span></span></div>
      ${u ? `<div class="dv-by"><b title="${esc(label(u))}">${esc(label(u))}</b><span>테이블 ${shown}개</span><button data-dv="u0" aria-label="거르기 해제">${ic(I.x, 13)}</button></div>` : ""}
      <div class="dv-list" id="dvl">${body || `<p class="dv-none">맞는 테이블이 없습니다.</p>`}</div>
      <div class="dv-foot">저장소 ${ST.length} · 테이블 ${ST.reduce((a, s) => a + s.t.filter(t => t.lib !== "none").length, 0)}${D.unknown.length ? `<button data-dv-dlg="un">확인 못함 ${D.unknown.length}</button>` : ""}</div></aside>`;
  }
  const label = (u) => u.k === "node" ? (() => { const [g, n] = u.n.split(" › "); return ([gLabel(g), n].filter(Boolean).join(" › ") || u.n); })() : u.n;
  const rwTag = (k, n) => `<span class="dv-rw ${k}${n ? "" : " z"}">${k === "w" ? "쓰기" : "읽기"}<b class="num">${n}</b></span>`;
  function saySaver() {
    if (!savers.length) return "코드에서 체크포인터를 찾지 못했습니다. 아래는 저장된다면 들어갈 State 필드입니다.";
    if (!live.length) return "체크포인터가 메모리에만 저장합니다. 프로그램이 꺼지면 사라집니다.";
    if (D.ck.exit.length) return "실행이 끝날 때 한 번만 저장하는 설정(durability=\"exit\")이 있습니다.";
    return "";
  }
  function fields(s, t) {
    const ck = state(t), z = ck && sizesOf(t), [w, r] = cnt(t);
    const head = `<header><div class="ti"><h2 title="${esc(t.n)}">${esc(t.lib === "none" ? "State 필드" : t.n)}</h2>${ck ? "" : rwTag("w", w) + rwTag("r", r)}${t.guess ? tag("추정", "코드에 저장 방식의 이름만 글자로 적혀 있습니다") : ""}${t.soft ? tag("이름이 바뀔 수 있음", "환경 변수의 기본값이거나, 코드가 여러 이름 중에서 고릅니다") : ""}${!t.lib && t.infra && !t.acc.length && !t.cols.length ? tag("추정", "SQL 문자열에서만 봤습니다") : ""}
        ${ck && pg && t.db === "postgres" ? `<button class="btn dv-sz" data-dv-dlg="${X.dlg || "size"}">${ic(I.rul)}${X.sizes ? "크기 다시 확인" : "DB에서 크기 확인"}</button>` : ""}</div>
      ${(() => { const c = s.conn, env = [...new Set(c.flatMap(x => x.env))], say = ck || t.lib ? saySaver() : ""; return say || env.length || c.length ? `<p>${say ? `<span>${esc(say)}</span>` : ""}${D.ck.exit.length && ck ? lk(D.ck.exit[0]) : ""}${env.slice(0, 4).map(e => `<span class="dv-ev" title="연결에 쓰는 환경 변수 이름">${esc(e)}</span>`).join("")}${c[0] ? lk(c[0].at) : ""}${t.def ? `<span>만드는 곳</span>${lk([t.def.file, t.def.line])}` : ""}</p>` : ""; })()}
      ${ck && whole ? `<p>${esc(s.sub)} 체크포인터는 단계마다 State 전체를 한 행에 넣습니다. 바뀌지 않은 필드도 매번 다시 저장됩니다.</p>` : ""}</header>`;
    let l = ck ? [...CK] : t.cols, cold = [];
    if (z) l.sort((a, b) => (z.m[b.n]?.b || 0) - (z.m[a.n]?.b || 0)); else if (ck) { cold = l.filter(c => !c.lv && c.n !== X.f); l = X.more ? [...l.filter(c => !cold.includes(c)), ...cold] : l.filter(c => !cold.includes(c)); }
    const seen = (c) => X.u && !users(t).some(x => x.id === X.u && (has(x, "w", c) || has(x, "r", c) || x.ag.has(c)));
    const row = (c) => {
      const n = ck ? c.n : c.name, us = users(t), pw = us.some(x => does(x, "w") && has(x, "w", n)) ? " w" : "", pr = us.some(x => does(x, "r") && has(x, "r", n)) ? " r" : "";
      const right = z ? (() => { const q = z.m[n], sh = q ? q.b / z.sum * 100 : 0; return `<span class="dv-real"><span class="bar"><i style="width:${q ? Math.max(sh, .6) : 0}%"></i></span><b class="num">${!q ? "" : sh < 1 ? "<1%" : Math.round(sh) + "%"}</b><small>${q ? `최대 ${size(q.max)}` : "표본에 없음"}</small></span>`; })()
        : ck ? `<span class="why">${c.why.map((x, i) => `<span class="${c.lv === 2 && !i ? "bad" : ""}">${c.lv === 2 && !i ? ic(I.warn, 13) : ""}<span>${esc(why(x))} <small>${esc(at0(x.at))}</small></span></span>`).join("")}</span>`
        : `<span class="ty">${esc(c.type || (c.seen ? "타입 모름" : ""))}${c.null === false && !c.pk ? " <small>NOT NULL</small>" : ""}</span>`;
      return `<button class="dv-f${ck ? " ck" : ""}${seen(n) ? " dim" : ""}" data-dv-f="${esc(n)}" aria-pressed="${X.f === n}"><span class="nm">${c.pk ? `<i class="k">PK</i>` : c.fk ? `<i class="k fk" title="${esc(c.fk)}">FK</i>` : ""}${esc(n)}${ck && c.t ? `<small title="${esc(c.t)}">${esc(shortT(c.t))}</small>` : ""}</span>${right}<span class="dv-pt${pw}${pr}"></span></button>`;
    };
    const rest = ck && !z && (cold.length || X.more) ? `<button class="dv-more" data-dv="more" aria-expanded="${X.more}">${X.more ? "접기" : `나머지 필드 ${cold.length}개`}<small>${X.more ? "" : "커질 이유를 코드에서 찾지 못했습니다"}</small></button>` : "";
    const none = !l.length && !rest ? `<p class="dv-none">${ck ? "State 필드를 찾지 못했습니다." : "코드에 필드 이름이 나오지 않습니다."}</p>` : ck && !z && !CK.some(c => c.lv) ? `<p class="dv-none">코드에서 크게 늘어날 이유가 있는 필드를 찾지 못했습니다. 실제 크기는 DB에서만 알 수 있습니다.</p>` : "";
    const other = z && z.other.length ? `<p class="dv-none">State 필드가 아닌 항목 ${z.other.length}개, ${Math.round(z.other.reduce((a, [, c]) => a + c.b, 0) / z.sum * 100)}% <span class="muted">(LangGraph가 다음 노드를 정할 때 쓰는 값이거나, 지도가 모르는 필드)</span></p>` : "";
    const note = z ? `<div class="dv-note"><span>${X.sizes.total[t.n] ? `테이블 전체 약 ${size(X.sizes.total[t.n])}. ` : ""}비중은 표본으로 계산했습니다. 표본에는 드문 큰 행이 빠질 수 있습니다.${X.sizes.first ? ` 표본에서 가장 오래된 체크포인트는 ${esc(X.sizes.first)} 주입니다.` : ""}${X.sizes.bad ? ` 읽지 못한 줄 ${X.sizes.bad}개는 뺐습니다.` : ""}</span><button class="btn sm" data-dv-dlg="big">가장 큰 행 찾기</button></div>
      <div class="dv-keep"><span>${X.saved ? `이 컴퓨터에 저장됨 · ${esc(X.saved)}` : "붙여넣은 결과는 이 화면에만 있습니다"}</span>${canSave() && !X.saved ? `<button class="btn sm" data-dv="save">이 컴퓨터에 저장</button>` : ""}<button class="btn sm" data-dv="drop">지우기</button></div>` : "";
    const del = ck && live.length ? `<footer>${ic(I.trash)}${D.ck.deletes.length ? `<b>지우는 곳 ${D.ck.deletes.length}</b>${D.ck.deletes.slice(0, 4).map(d => lk([d.file, d.line])).join("")}<span>기간이 지난 대화를 지우는지는 이 코드에서 확인하세요</span>` : `<b>체크포인트를 지우는 코드를 찾지 못했습니다</b><span>DB나 배치 작업에서 지울 수도 있습니다</span>`}</footer>` : "";
    return `<section class="dv-b"${z ? " data-private" : ""}>${head}<div class="dv-fh${ck ? " ck" : ""}">${ck ? `<span>State 필드 <b class="num">${CK.length}</b></span><span>${z ? "저장 크기 비중 (붙여넣은 표본)" : "먼저 볼 이유 (코드로 추정)"}</span>` : `<span>필드 <b class="num">${l.length}</b></span><span>타입</span>`}</div>
      <div class="dv-fl" id="dvf">${none}${l.map(row).join("")}${rest}${other}</div>${note}${del}</section>`;
  }
  const bars = (b) => { const m = Math.max(...b, 1), mb = m >= 1048576, v = b.map(x => mb ? +(x / 1048576).toFixed(1) : Math.round(x / 1024)), up = b.length > 2 && b.slice(1).every((x, i) => x / b[i] > 1.9 && x / b[i] < 2.1); return `<div class="dv-gr"><span>가장 큰 대화에서 이 필드, 최근 ${b.length}단계</span><div>${v.map((x, i) => `<i style="height:${Math.max(4, b[i] / m * 54)}px"><b class="num">${x}</b></i>`).join("")}</div><small>단위 ${mb ? "MB" : "KB"}${up ? ", 단계마다 약 2배" : ""}</small></div>`; };
  function who(t) {
    const ck = state(t), l = users(t), f = X.f, c = ck && f && CK.find(x => x.n === f);
    const card = (u, k) => {
      const [kl, kc] = KIND_KO[u.k] || KIND_KO.code, at = f && (u.of[k][f] || u.of[k]["*"]) || u.at[k][0], fs = u[k];
      const fc = k === "ag" ? "State 통째로" : fs.has("*") ? "모든 필드" : fs.size ? (fs.size > 1 ? `필드 ${fs.size}${u.part[k] ? "+" : ""}` : [...fs][0]) : u.drop && k === "w" ? "행 삭제" : "필드 모름";
      return `<div class="dv-u ${k}${X.u === u.id ? " on" : ""}"><span class="dv-kd ${kc}">${kl}</span><span class="tx"><button class="dv-um" data-dv-u="${esc(u.id)}" data-k="${k}" aria-pressed="${X.u === u.id}" title="${esc(label(u))}">${esc(label(u))}</button><span class="at">${lk(at)}${f ? "" : `<span class="fc" title="${esc([...fs].join(", "))}">${esc(fc)}</span>`}${f && u.gs.length > 1 ? `<small title="${esc(u.gs.join(", "))}">그래프 ${u.gs.length}개</small>` : ""}</span></span>${u.k === "node" ? `<button class="dv-go" data-dv-go="${esc(u.n)}" title="지도에서 보기" aria-label="${esc(label(u))} 지도에서 보기">${icon("graph")}</button>` : ""}</div>`;
    };
    const pick = (k) => l.filter(u => does(u, k) && (!f || (ck ? u[k].has(f) : has(u, k, f))));
    const part = f && !ck ? l.filter(u => ["w", "r"].some(k => does(u, k) && !has(u, k, f) && u.part[k])) : [];
    const grp = (cls, title, a) => a.length ? `<div class="dv-g ${cls}"><h3>${title}<b class="num">${a.length}</b></h3>${a.map(u => card(u, cls)).join("")}</div>` : "";
    const w = pick("w"), ag = ck ? pick("ag") : [], r = pick("r");
    const facts = c ? `<div class="dv-fact${c.lv === 2 ? " bad" : ""}"><h3>${esc(c.n)}<button data-dv-f="${esc(c.n)}" aria-label="선택 해제">${ic(I.x, 13)}</button></h3><ul>${c.why.map(x => `<li>${esc(why(x))} ${lk(x.at)}</li>`).join("") || `<li>크게 늘어날 이유를 코드에서 찾지 못했습니다.</li>`}${c.red ? `<li>합치는 함수 <code>${esc(c.red)}</code></li>` : ""}${c.sites.some(x => x?.[0]) ? `<li>정의 ${c.sites.map(lk).join(" ")}</li>` : ""}</ul>${c.lv ? `<p>코드만 보고 고른 후보입니다. 실제 크기는 DB에서 확인하세요.</p>` : ""}${X.grow?.f === c.n ? `<div data-private>${bars(X.grow.b)}</div>` : ""}</div>` : "";
    const empty = !w.length && !ag.length && !r.length;
    return `<aside class="dv-c" id="dvc">${facts}${c?.api ? `<p class="dv-none in">API 요청이 채우는 필드입니다.</p>` : ""}${grp("w", ck ? "값을 바꾸는 노드" : "쓰는 곳", w)}${grp("ag", "바꾸지 않고 다시 저장하는 노드", ag)}${grp("r", ck ? "State에서 읽는 노드" : "읽는 곳", r)}${part.length ? `<div class="dv-g un"><h3>이 필드를 쓰는지 확인 못한 곳<b class="num">${part.length}</b></h3>${part.map(u => card(u, does(u, "w") ? "w" : "r")).join("")}</div>` : ""}
      ${empty && !part.length && !c?.api ? `<p class="dv-none">${f ? "이 필드를 쓰거나 읽는 코드를 찾지 못했습니다." : "이 테이블을 쓰거나 읽는 코드를 찾지 못했습니다."}</p>` : ""}</aside>`;
  }

  /* ---- dialogs ---- */
  const Q1 = /*__DV_SIZE__*/"", Q2 = /*__DV_BIG__*/"";
  const UN = { sql: "실행할 때 만들어지는 SQL", name: "테이블 이름이 실행할 때 정해짐", llm: "LLM이 SQL을 만듦", parse: "SQL을 해석하지 못함", lib: "라이브러리는 있지만 읽고 쓰는 코드를 찾지 못함" };
  function dialog() {
    if (!X.dlg) return "";
    const top = (t, cls) => `<div class="dv-dim" data-dv="shut"></div><div class="dv-dlg ${cls || ""}" role="dialog" aria-modal="true" aria-label="${t}"><header><h2>${t}</h2><button class="icon-btn" data-dv="shut" aria-label="닫기">${ic(I.x)}</button></header>`;
    if (X.dlg === "un") return `${top(`확인 못함 ${D.unknown.length}`, "s")}<p class="dv-say">코드만 보고는 어떤 테이블인지 알 수 없는 곳입니다. 왼쪽 목록에는 없습니다.</p><ul class="ul">${D.unknown.map(u => `<li><span>${UN[u.why] || esc(u.why)}${u.kind ? ` <small>${esc(D.stores.find(s => s.id === u.kind)?.label || u.kind)}</small>` : ""}</span>${lk([u.file, u.line])}</li>`).join("")}</ul></div>`;
    const B = X.dlg === "big", cost = B ? [["읽는 양", "본문을 뺀 테이블 전체"], ["제한 시간", "쿼리마다 30초"], ["실행 시점", "사용이 적은 시간"], ["결과에 없는 것", "대화 내용, thread_id 원래 값"]] : [["읽는 양", "테이블마다 약 16 MB"], ["제한 시간", "쿼리마다 5초"], ["잠금 대기", "0.5초"], ["결과에 없는 것", "대화 내용, thread_id"]];
    return `${top("DB에서 크기 확인")}<div class="ix-seg dv-qs" role="group" aria-label="쿼리 종류"><button data-dv-dlg="size" aria-pressed="${!B}">필드별 비중</button><button data-dv-dlg="big" aria-pressed="${B}">가장 큰 행</button></div>
      <ol><li><div class="h"><b>쿼리 복사</b><span>읽기 전용입니다. 앱은 DB에 접속하지 않으니, DB를 볼 수 있는 사람이 실행하세요.</span></div><div class="cost">${cost.map(([a, b]) => `<span><b>${a}</b>${b}</span>`).join("")}</div><pre tabindex="0" aria-label="쿼리">${esc(B ? Q2 : Q1)}</pre><button class="btn" data-dv="copy">${ic(I.copy)}<span>쿼리 복사</span></button></li>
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

  /* ---- lines from the chosen field (or the chosen node) to the other side ---- */
  function wires() {
    const g = $("#dvw"), box = $(".dv"); if (!g || !box) return; g.innerHTML = "";
    const fe = $("#dvf"), ce = $("#dvc"); if (!fe || !ce || !(X.f || X.u)) return;
    const B = box.getBoundingClientRect(), F = fe.getBoundingClientRect(), C = ce.getBoundingClientRect(); if (C.left < F.right - 2) return;  // stacked: no room for lines
    const t = tb(), us = users(t), mid = (r) => (r.top + r.bottom) / 2, vis = (r, a) => mid(r) > a.top + 2 && mid(r) < a.bottom - 2; let h = ""; const seen = new Set();
    for (const f of $$(".dv-f", fe)) {
      const n = f.dataset.dvF; if (X.f && n !== X.f) continue; const a = f.getBoundingClientRect(); if (!vis(a, F)) continue;
      for (const e of $$(".dv-u .dv-um", ce)) {
        const u = us.find(x => x.id === e.dataset.dvU), k = e.dataset.k; if (!u || X.u && u.id !== X.u || !(k === "ag" ? u.ag.has(n) : has(u, k, n))) continue;
        const b = e.closest(".dv-u").getBoundingClientRect(); if (!vis(b, C)) continue;
        const x1 = C.left - B.left - 1, x2 = b.left - B.left, sp = x1 + { w: 14, ag: 21, r: 28 }[k], y1 = mid(a) - B.top + { w: -6, ag: 0, r: 6 }[k], y2 = mid(b) - B.top, q = Math.min(6, Math.abs(y2 - y1) / 2), s = y2 > y1 ? 1 : -1;
        h += `<path class="${k}" d="M${x1 + (k === "r" ? 0 : 7)} ${y1} H${sp - q} Q${sp} ${y1} ${sp} ${y1 + s * q} V${y2 - s * q} Q${sp} ${y2} ${sp + q} ${y2} H${x2 - (k === "r" ? 7 : 0)}"/>`;
        const p = k === "r" ? `M${x2 - 8} ${y2 - 4.5} L${x2 - 1} ${y2} L${x2 - 8} ${y2 + 4.5}z` : `M${x1 + 8} ${y1 - 4.5} L${x1 + 1} ${y1} L${x1 + 8} ${y1 + 4.5}z`; if (!seen.has(p)) { seen.add(p); h += `<path class="h ${k}" d="${p}"/>`; }
      }
    }
    g.innerHTML = h;
  }

  /* ---- draw ---- */
  const on = () => !!$("#v-infra .dv");
  const notes = () => [D.parser ? "" : "SQL을 읽는 부품(sqlglot)을 불러오지 못해 SQL 문자열 안의 테이블과 필드는 빠져 있습니다. 앱을 업데이트하거나 다시 설치하면 돌아옵니다.", D.partial ? "코드가 많아 시간 안에 다 읽지 못했습니다. 빠진 테이블이 있을 수 있습니다." : ""].filter(Boolean).map(t => `<div class="dv-note top">${icon("warn")}<span>${t}</span></div>`).join("");
  const html = () => !TOTAL ? `<div class="ix-canvas"><div class="dv-empty"><b>코드에서 테이블을 찾지 못했습니다</b><p>SQL, SQLAlchemy, SQLModel, MongoDB, Redis, 벡터 DB, LangGraph 체크포인터를 찾아봤습니다.${D.unknown.length ? ` 어떤 테이블인지 알 수 없는 곳은 ${D.unknown.length}곳 있습니다.` : ""}</p>${D.unknown.length ? `<button class="btn" data-dv-dlg="un">확인 못한 곳 보기</button>` : ""}</div>${dialog()}</div>`
    : `<div class="dv-box">${notes()}<div class="dv" id="dvg">${tree()}${fields(st(), tb())}${who(tb())}<svg class="dv-w" id="dvw" aria-hidden="true"></svg></div>${dialog()}</div>`;
  function draw(top) {
    const v = $("#v-infra .dv-box, #v-infra .ix-canvas"); if (!v) return;
    const ids = ["dvg", "dvl", "dvf", "dvc"], y = ids.map((i, n) => top && n > 1 ? 0 : $("#" + i)?.scrollTop || 0), a = document.activeElement, typed = a?.id === "dvq" ? a.selectionStart : null, was = a?.closest?.(".dv-box") && [...a.attributes].filter(x => x.name.startsWith("data-")).map(x => `[${x.name}="${CSS.escape(x.value)}"]`).join("");
    v.outerHTML = html(); bind(); ids.forEach((i, n) => { if (y[n] && $("#" + i)) $("#" + i).scrollTop = y[n]; });
    if (typed != null) { const q = $("#dvq"); q.focus(); q.setSelectionRange(typed, typed); } else if (X.dlg) $(".dv-dlg .icon-btn")?.focus({ preventScroll: true }); else if (was) $(`.dv-box ${was}`)?.focus({ preventScroll: true });
    wires(); pill();
  }
  // the app's chat button floats above this page: out of the way while a dialog is open
  const pill = () => { try { if (IN_APP) parent.document.body.classList.toggle("dv-dlg-on", !!X.dlg); } catch {} };
  addEventListener("pagehide", () => { X.dlg = ""; pill(); });
  function bind() { ["dvl", "dvf", "dvc"].forEach(i => $("#" + i)?.addEventListener("scroll", wires, { passive: true })); }
  const see = () => { const e = $('.dv-t[aria-current="true"]'), l = $("#dvl"); if (e && l) { const r = e.getBoundingClientRect(), b = l.getBoundingClientRect(); if (r.top < b.top + 42 || r.bottom > b.bottom) l.scrollTop += r.top - b.top - 90; } const f = $('.dv-f[aria-pressed="true"]'); f?.scrollIntoView({ block: "nearest" }); };
  const toMid = () => { const g = $("#dvg"), m = $(".dv-b"); if (g && m && m.offsetLeft < 20) g.scrollTop = m.offsetTop; };  // stacked (a narrow window): on to the fields
  let from = null;  // the control a dialog was opened from: focus goes back to it
  document.addEventListener("click", (e) => {
    const b = e.target.closest?.("#v-infra [data-dv], #v-infra [data-dv-s], #v-infra [data-dv-t], #v-infra [data-dv-f], #v-infra [data-dv-u], #v-infra [data-dv-rw], #v-infra [data-dv-dlg], #v-infra [data-dv-go]"); if (!b) return;
    const d = b.dataset;
    if (d.dvGo) { const [g, n] = d.dvGo.split(" › "); go({ tab: "map", graph: g, node: n }); return; }
    if (d.dvT) { X.s = d.of; X.t = d.dvT; X.f = ""; X.more = false; }
    else if (d.dvS) { if (d.dvS === st().id) { X.open.delete(d.dvS); return; } X.open.has(d.dvS) ? X.open.delete(d.dvS) : X.open.add(d.dvS); }
    else if (d.dvF !== undefined) { X.f = X.f === d.dvF ? "" : d.dvF; X.u = ""; }
    else if (d.dvU !== undefined) { X.u = X.u === d.dvU ? "" : d.dvU; X.f = ""; }
    else if (d.dvRw !== undefined) X.rw = d.dvRw;
    else if (d.dvDlg) { if (!X.dlg) from = d.dvDlg; X.paste = X.dlg && X.dlg !== d.dvDlg ? "" : $("#dvp")?.value || ""; X.err = ""; X.dlg = d.dvDlg; }
    else if (d.dv === "shut") { shut(); return; }
    else if (d.dv === "clr") X.q = ""; else if (d.dv === "u0") X.u = ""; else if (d.dv === "more") X.more = !X.more;
    else if (d.dv === "copy") { copyQ(b); return; }
    else if (d.dv === "save") { save(); return; }
    else if (d.dv === "drop") { X.sizes = X.grow = null; if (X.saved) call({ do: "drop" }); X.saved = ""; }
    else if (d.dv === "apply") {
      X.paste = $("#dvp").value;
      try { if (X.dlg === "big") { X.grow = readGrow(X.paste); if (known.has(X.grow.f)) X.f = X.grow.f; else toast("가장 큰 행의 필드가 이 지도의 State에 없습니다"); } else { X.sizes = readSizes(X.paste); if (!X.sizes.tables[tb().n]) { const n = Object.keys(X.sizes.tables)[0]; if (ST[0].t.some(t => t.n === n)) { X.s = "ck"; X.t = n; } } } X.err = X.paste = X.dlg = ""; X.saved = ""; X.u = ""; }
      catch (x) { X.err = x instanceof Bad ? x.message : "결과를 읽지 못했습니다."; }
    }
    draw(d.dvT !== undefined);
    if (d.dvT || d.dv === "apply" && !X.err) toMid();
    if (X.err) $("#dvp")?.focus();
  });
  function copyQ(b) { const t = X.dlg === "big" ? Q2 : Q1, ok = () => { $("span", b).textContent = "복사됨"; }; (navigator.clipboard?.writeText(t) || Promise.reject()).then(ok).catch(() => { const a = Object.assign(document.createElement("textarea"), { value: t }); a.style.cssText = "position:fixed;left:-99px"; b.after(a); a.select(); document.execCommand("copy") ? ok() : toast("복사하지 못했습니다. 쿼리를 직접 선택해 복사하세요."); a.remove(); }); }
  function shut() { X.dlg = X.err = X.paste = ""; draw(); $(`[data-dv-dlg="${from}"]`)?.focus({ preventScroll: true }); }
  document.addEventListener("input", (e) => { if (e.target.id === "dvq") { X.q = e.target.value; draw(true); } });
  addEventListener("keydown", (e) => {  // before the map's own keys
    if (!X.dlg || !on() && !$("#v-infra .dv-dlg")) return;
    if (e.key === "Escape") { e.preventDefault(); e.stopImmediatePropagation(); shut(); return; }
    if (e.key !== "Tab") return;
    const f = $$(".dv-dlg :is(button, textarea, pre[tabindex])"), i = f.indexOf(document.activeElement);
    if (e.shiftKey ? i <= 0 : i === f.length - 1 || i < 0) { e.preventDefault(); f.at(e.shiftKey ? -1 : 0).focus(); }
  }, true);
  (window.lgsFloats || []).push((w) => { if (w === "view" && X.dlg) { X.dlg = X.err = X.paste = ""; pill(); } });
  document.fonts?.ready.then(wires);

  /* ---- ways in: header search, a State field's panel, a node's panel, a table chip of 구성도 ---- */
  function open(table, field = "", db = "") {
    const s = ST.find(s => (!db || s.id === db) && s.t.some(t => t.n.toLowerCase() === table.toLowerCase())); if (!s) return false;
    Object.assign(X, { s: s.id, t: s.t.find(t => t.n.toLowerCase() === table.toLowerCase()).n, f: field, u: "", q: "", rw: "", dlg: "", more: false });
    IX.sub = "db"; IX.dbv = "list"; IX.sel = IX.node = null; go({ tab: "infra" }); requestAnimationFrame(() => { see(); toMid(); wires(); }); return true;
  }
  let ix = null;
  const index = () => ix ||= [ST.flatMap(s => s.t.filter(t => t.lib !== "none").map(t => ({ name: t.n, sub: s.label, ic: "db", more: "", desc: "", run: () => open(t.n, "", s.id) }))),
    ST.flatMap(s => s.t.filter(t => !state(t)).flatMap(t => t.cols.map(c => ({ name: c.name, sub: `${t.n} · ${s.label}`, ic: "db", more: `${t.n}.${c.name}`, desc: "", run: () => open(t.n, c.name, s.id) }))))];
  function ofState(it) {  // the State field's own panel: how the checkpointer keeps it
    const c = CK.find(c => c.n === it.name); if (!c || !live.length) return "";
    const t = ST[0].t.find(state); if (!t) return "";
    return `<section class="fsec"><h3>${icon("db")}체크포인트 저장${c.lv ? ` <span class="ftag warn">먼저 볼 필드</span>` : ""}</h3><div class="dv-in">${c.why.map(w => `<p>${esc(why(w))} ${lk(w.at)}</p>`).join("") || `<p class="muted">크게 늘어날 이유를 코드에서 찾지 못했습니다.</p>`}<button class="btn sm" data-dv-open="${esc(t.n)}" data-f="${esc(c.n)}">${icon("db")}데이터에서 보기</button></div></section>`;
  }
  function ofNode(g, n) {  // tables this node reaches
    const id = nodeId(`${g.id} › ${n.name}`), l = ST.flatMap(s => s.t.filter(t => !t.lib).map(t => [t, users(t).find(u => u.id === id)])).filter(x => x[1]);
    return l.length ? `<div class="dv-in dv-tabs"><span class="muted">데이터에서 열기</span>${l.map(([t, u]) => `<button class="chip" data-dv-open="${esc(t.n)}">${icon("db")}${esc(t.n)} <span class="muted">${does(u, "w") ? does(u, "r") ? "쓰기·읽기" : "쓰기" : "읽기"}</span></button>`).join("")}</div>` : "";
  }
  document.addEventListener("click", (e) => { const b = e.target.closest?.("[data-dv-open]"); if (b) open(b.dataset.dvOpen, b.dataset.f || ""); });
  const nodesOf = (name) => ST.flatMap(s => s.t).filter(t => !t.lib && t.n.toLowerCase() === String(name).toLowerCase()).flatMap(users).filter(u => u.k === "node").flatMap(u => u.gs.map(n => [u, n])).map(([u, n]) => { const [graph, node] = n.split(" › "), a = u.at.w[0] || u.at.r[0]; return { graph, node, rw: does(u, "w") ? does(u, "r") ? "read+write" : "write" : "read", file: a[0], line: a[1], conf: u.conf || "inferred" }; });
  return { on: !!D, nodesOf, total: ST.reduce((a, s) => a + s.t.filter(t => t.lib !== "none").length, 0), any: !!D && (TOTAL > 0 || D.unknown.length > 0), html, after: () => { bind(); see(); wires(); }, open, index, ofState, ofNode, wires, read: { sizes: readSizes, grow: readGrow } };
})();
window.lgsData = DV;
