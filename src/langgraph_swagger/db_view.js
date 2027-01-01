/* ---------- Infra › Storage: a person's own connection to a PostgreSQL or MongoDB of the project (dbconn.py) ----------
   The connection bar, the connect dialog, a table's rows (Data), the Query screen and the change that waits for 적용.
   Only in the app and only on a click. Queries, rows and addresses live in this page's memory: every part of the screen
   that shows them is marked data-private, which the AI chat's screen context, 의견 and AI에게 질문하기 leave out.
   The structure of a connected database (no row, no value) is kept on this computer (dbschema.py), merged here with what the code
   says and shown without a connection too; it is marked the same way and never becomes part of the map. */
const DBV = (() => {
  const Q0 = new URLSearchParams(location.search), PATH = Q0.get("path"), APP = IN_APP && !Q0.get("ver") && !Q0.get("trace");
  const PAGE = Array.from(crypto.getRandomValues(new Uint8Array(12)), x => x.toString(16).padStart(2, "0")).join("");  // whose change it is
  const LIVE = { postgres: 1, mongo: 1 }, NAME = { postgres: "PostgreSQL", mongo: "MongoDB" };
  const B = {}, G = {}, R = {}, PICK = {};  // by storage: the databases whose structure is kept (newest first), a reading that runs or failed, rows of each table (connected only), the one chosen
  const C = {}, T = {}, Q = {}, D = {}, W = {}, N = {};  // by storage: the connection, its tables, the query, rows of a table, the waiting change, what to tell
  let H = null, F = null, asked = false, timer = 0, copied = "";  // H: what data_view.js lends (draw, X, name, pos, ic, I)
  const P = { plug: '<path d="M9 3v5M15 3v5M6 8h12v3a6 6 0 0 1-12 0zM12 17v4"/>', play: '<path d="M7 5v14l11-7z"/>', stop: '<path d="M7 7h10v10H7z"/>', lock: '<path d="M6 11h12v9H6zM8.5 11V8a3.5 3.5 0 0 1 7 0v3"/>', pen: '<path d="M4 20h4L19 9l-4-4L4 16z"/>' };
  const can = (s) => APP && !!window.LGS_DB && !!LIVE[s.kind] && s.id !== "ck";
  const on = (s) => !!C[s.id];
  const n0 = (n) => Number(n || 0).toLocaleString("en-US");
  const secs = (s) => s < .01 ? "0.01초 미만" : `${s < 10 ? s.toFixed(2) : s.toFixed(1)}초`;
  const cut = (t, n) => t.length > n ? t.slice(0, n) + "…" : t;
  const call = (name, sid, body = {}, more = {}) => fetch("/api/db/" + name, { method: "POST", headers: { "Content-Type": "application/json", "X-LGS-DB": window.LGS_DB }, body: JSON.stringify({ path: PATH, sid, page: PAGE, ...body }), ...more })
    .then(r => r.json()).catch(() => ({ error: "앱에서 답을 받지 못했습니다. 앱이 실행 중인지 확인하세요.", code: "app" }));
  const host = (c) => `${c.host}${c.port && !/:\d+$/.test(c.host) ? ":" + c.port : ""} / ${c.db}`;

  /* ---- what the server said about a connection ---- */
  function take(sid, j) {
    if (j.conn) C[sid] = j.conn;
    if (j.gone) { lost(sid); N[sid] = { bad: true, t: j.error, again: true }; }
    const w = C[sid]?.wait;
    if (!w) { delete W[sid]; } else if (!j.pending) W[sid] = { ...W[sid], ...w, mine: w.page === PAGE && !!W[sid]?.token, end: Date.now() + w.left * 1000 };
    if (j.pending) W[sid] = { ...j.pending, mine: true, sure: "", end: Date.now() + j.pending.left * 1000 };
    tick(); return j;
  }
  function lost(sid) { delete C[sid]; delete T[sid]; delete G[sid]; delete R[sid]; delete D[sid]; delete W[sid]; if (Q[sid]) Q[sid].res = Q[sid].err = null; }
  async function begin() {  // the page was opened again while the app kept a connection
    if (asked || !APP || !window.LGS_DB) return; asked = true;
    const [k, j] = await Promise.all([call("saved", ""), call("state", "")]);
    Object.assign(B, k.saved || {}); Object.assign(R, k.rows || {});
    for (const [sid, c] of Object.entries(j.conns || {})) { take(sid, { conn: c }); meta(sid); if (c.reading) grab(sid); }
    if (Object.keys(j.conns || {}).length || Object.keys(B).length) S.ix === "db/~rel" ? renderInfra() : H.draw();
  }
  async function meta(sid) {
    const s = H.store(sid); if (!s) return;
    const j = take(sid, await call("meta", sid, { names: s.t.filter(t => !t.unk).map(t => t.n) }));
    if (j.tables && C[sid]) { T[sid] = Object.fromEntries(Object.entries(j.tables).map(([k, v]) => [k.toLowerCase(), v])); if (Q[sid]?.auto && !Q[sid].busy) delete Q[sid]; }
    else if (C[sid]) T[sid] = null;  // not answered: which tables exist is not known, so none is called missing
    H.draw();
  }

  /* ---- the structure of a database: read after connecting, kept until the next reading ---- */
  let ime = false, late = false;  // never draw over a syllable that is being typed
  document.addEventListener("compositionstart", () => { ime = true; }, true);
  document.addEventListener("compositionend", () => { ime = false; if (late) { late = false; setTimeout(H.draw); } }, true);
  const redraw = () => { if (ime) late = true; else H.draw(); };
  async function grab(sid) {
    const g = G[sid] = { busy: true }; redraw();
    const j = await call("schema", sid); if (G[sid] !== g) { if (j.rec) keep(sid, j.rec); return; }
    G[sid] = { err: j.error || "" }; if (j.rec) { keep(sid, j.rec); R[sid] = j.rows || {}; setTimeout(() => { const e = $("#v-infra [data-db-at]"), s = H.store(sid); if (e && C[sid] && e.dataset.dbAt === sid && snap(s) === j.rec) e.textContent = when(s); }, 61e3); }
    redraw();
  }
  const keep = (sid, rec) => { B[sid] = [rec, ...(B[sid] || []).filter(x => x.key !== rec.key)]; };
  const snap = (s) => { const l = B[s.id]; return !can(s) || !l?.length ? null : C[s.id] ? l.find(r => r.key === C[s.id].key) || null : l.find(r => r.key === PICK[s.id]) || l[0]; };
  const low = (x) => String(x).toLowerCase(), BY = new WeakMap(), ALL = new WeakMap();
  const byName = (r) => { let m = BY.get(r); if (!m) { m = new Map(); for (const t of r.tables) { const k = low(t.name); m.has(k) ? m.get(k).push(t) : m.set(k, [t]); } BY.set(r, m); } return m; };
  // one name the code uses in two schemas is one table in the map: who uses which, by the schema each query names
  const part = (t, sch, first) => { const acc = t.acc.filter(a => (a.sch || "") === sch || first && !a.sch), said = new Set(acc.flatMap(a => [...a.cols, ...(a.cond || [])]).map(low)); return { acc, cols: t.cols.filter(c => c.seen ? said.has(low(c.name)) : first) }; };
  // which table of the database a name in the code means: the schema the code gives, else the order of the search path
  function pick(s, t) {
    const r = !t.unk && snap(s); if (!r) return null;
    const want = t.sch && !t.sch.includes("") ? t.sch : null, at = (x) => { const n = r.path.indexOf(x.schema); return n < 0 ? 999 : n; };
    return (byName(r).get(low(t.n)) || []).filter(x => !want || want.includes(x.schema)).sort((a, b) => (a.name !== t.n) - (b.name !== t.n) || at(a) - at(b) || (a.schema !== "public") - (b.schema !== "public"))[0] || null;
  }
  // the tables of the code, then those only the database has. A name another storage of the code uses is not "DB only":
  // it is listed as what the code says it is, unless that storage is known to be a different database
  function tables(s) {
    const r = snap(s); if (!r) return s.t;
    const of = ALL.get(r) || ALL.set(r, {}).get(r), others = H.stores().filter(x => x !== s && x.kind === s.kind && (!snap(x) || snap(x).key === r.key)), id = others.map(x => x.id).join();
    if (of[s.id]?.id === id) return of[s.id].l;
    const used = new Set(s.t.map(t => pick(s, t))), more = others.flatMap(x => x.t).filter(t => !t.unk), l = s.t.map(t => { const d = t.sch?.length > 1 && pick(s, t), o = d && r.tables.some(x => x !== d && low(x.name) === low(d.name) && t.sch.includes(x.schema)) ? part(t, d.schema, true) : null; return o ? { ...t, ...o } : t; });
    for (const d of r.tables) if (!used.has(d)) {
      const c = s.t.find(t => !t.unk && low(t.n) === low(d.name) && t.sch?.includes(d.schema)) || more.find(t => low(t.n) === low(d.name));
      l.push(c ? { ...c, s: s.id, dbo: d, ...(s.t.includes(c) ? { ...part(c, d.schema), why: null, def: null, also: true } : {}) } : { n: d.name, s: s.id, db: s.kind, cols: [], acc: [], dbo: d, only: true });
    }
    of[s.id] = { id, l }; return l;
  }
  const about = (s, t) => t.dbo || pick(s, t) || (!snap(s) || !t.sch ? T[s.id]?.[low(t.n)] : null) || null;
  const gone = (s, t) => { if (t.unk || t.dbo) return false; if (on(s) && T[s.id]) return !about(s, t); const r = snap(s); return !!r && !r.cut && !r.denied && !about(s, t); };
  const count = (s, m) => { const t = T[s.id]?.[low(m.name)]; return t && t.schema === m.schema && t.name === m.name ? t.rows : R[s.id]?.[`${m.schema}.${m.name}`]; };
  const rows = (s, t) => { if (gone(s, t)) return '<span class="db-no">DB에 없음</span>'; const m = on(s) && !t.unk && about(s, t), n = m && count(s, m); return n == null || n < 0 || n === false ? "" : `약 ${n0(n)}${s.kind === "mongo" ? "개" : "행"}`; };
  // the schema's name only where it tells something: outside the search path, or two tables of one name
  const space = (s, t) => { const m = about(s, t), r = snap(s); return m?.schema && r && (!r.path.includes(m.schema) || byName(r).get(low(m.name))?.length > 1) ? m.schema : ""; };

  /* ---- is the code's type the database's? "same", "diff", or "" when that cannot be said ---- */
  const TYPE = Object.fromEntries(Object.entries({ varchar: "string varchar str unicode autostring nvarchar|character varying", text: "text unicodetext", char: "char character bpchar nchar", int4: "integer int int4 serial serial4", int8: "biginteger bigint int8 bigserial serial8", int2: "smallinteger smallint int2 smallserial serial2",
    float8: "float double float8 double_precision|double precision", float4: "real float4", numeric: "numeric decimal", bool: "boolean bool", date: "date", time: "time|time without time zone", timetz: "timetz|time with time zone", ts: "timestamp datetime|timestamp without time zone", tstz: "timestamptz|timestamp with time zone", json: "json", jsonb: "jsonb", uuid: "uuid", bytea: "bytea largebinary bytes blob", interval: "interval" })
    .flatMap(([k, v]) => { const [a, ...b] = v.split("|"); return [...a.split(" "), ...b].map(x => [x, k]); }));
  function kindOf(t) {
    let x = t.trim().replace(/^(?:Mapped|Optional)\[(.*)\]$/, "$1").replace(/\s*\|\s*None$/, "");
    const arr = /\[\]$/.test(x), m = x.replace(/(\[\])+$/, "").match(/^"?([\w.]+(?: [a-z]+)*)"?\s*(?:\(([^()]*)\))?((?: [a-z]+)*)$/i); if (!m) return null;
    const head = low(m[1] + (m[3] || "")).split(".").pop(), f = TYPE[head], loose = x === "str" || f === "ts" && m[1] !== low(m[1]) || x === "datetime";  // DateTime and TIMESTAMP of a model: with a time zone or not is not in the type
    let p = m[2] == null || /^(ts|tstz|time|timetz|interval)$/.test(f) ? "" : low(m[2]).replace(/\s/g, ""); if (f === "numeric" && /^\d+$/.test(p)) p += ",0";
    return { f: f || "?" + head, p, arr, loose };
  }
  function same(code, db) {
    if (low(code) === low(db)) return "same";
    const a = kindOf(code), b = kindOf(db); if (!a || !b) return "";
    if (a.arr !== b.arr) return a.f[0] === "?" ? "" : "diff";
    if (a.loose) return (a.f === "ts" ? /^tst?z?$/ : /^(varchar|text|char)$/).test(b.f) ? "same" : b.f[0] === "?" ? "" : "diff";
    const str = (k) => k.f === "text" ? { ...k, f: "varchar" } : k, x = str(a), y = str(b);
    if (x.f !== y.f) return x.f[0] === "?" || y.f[0] === "?" ? "" : "diff";
    if (x.p === y.p) return "same";
    return x.p && y.p || a.f === "text" || b.f === "text" ? "diff" : "";
  }
  /* the columns of a table as the code has them, as the database has them, and both: { ...column, d: the database's, mark } */
  function merged(s, t) {
    const m = about(s, t), dc = m?.cols || [];
    if (!dc.length) return t.cols;
    const link = (n) => { for (const f of m.fk || []) { const i = f.cols.indexOf(n); if (i >= 0) return `${f.schema && !snap(s)?.path.includes(f.schema) ? f.schema + "." : ""}${f.table}${f.to[i] ? "." + f.to[i] : ""}`; } return null; };
    const of = (d) => ({ name: d.name, type: short(d.type), pk: !!m.pk?.includes(d.name), fk: link(d.name), null: d.null, doc: d.doc, d, db: true }), left = new Set(dc), both = [], code = [];
    for (const c of t.cols) {
      const d = dc.find(d => d.name === c.name) || dc.find(d => low(d.name) === low(c.name) && left.has(d));
      if (d) { left.delete(d); const o = of(d); both.push({ ...c, seen: false, d, pk: c.pk || o.pk, fk: c.fk || o.fk, dfk: !c.fk && !!o.fk, null: c.null ?? o.null, ddoc: d.doc }); }
      else code.push({ ...c, mark: m.cut || m.late ? "" : s.kind === "mongo" ? m.seen ? "표본에 없음" : "" : t.lib ? "DB에 없음" : "코드에만 있음" });
    }
    const only = [...left].map(d => ({ ...of(d), mark: t.only || !t.cols.length ? "" : "DB에만 있음" }));
    return [...both, ...only, ...code];
  }
  const pairs = () => H.stores().filter(s => s.type === "Relational").flatMap(s => s.t.flatMap(t => (pick(s, t)?.fk || []).flatMap(f => f.cols.map((c, i) => [t.n, c, f.table, f.to[i]]))));  // Relations: the database's own foreign keys

  /* ---- what is said about it above the list ---- */
  const when = (s) => { const r = snap(s); if (!r) return ""; const d = new Date(r.at * 1000), p = (n) => String(n).padStart(2, "0"); return on(s) && Date.now() - d < 6e4 ? "DB 스키마를 방금 가져왔습니다" : `${d.getFullYear() === new Date().getFullYear() ? "" : d.getFullYear() + "년 "}${d.getMonth() + 1}월 ${d.getDate()}일 ${p(d.getHours())}:${p(d.getMinutes())}에 가져온 DB 스키마`; };
  function head1(s) {
    const r = snap(s), g = G[s.id], c = C[s.id], mg = s.kind === "mongo", u = mg ? "컬렉션" : "테이블"; if (!c && !r) return "";
    const say = g?.busy ? `<span role="status">DB 스키마를 가져오는 중</span>` : g?.err ? `<span class="db-no" role="status">DB 스키마를 가져오지 못했습니다. ${esc(g.err)}</span>${r ? `<span data-db-at="${esc(s.id)}">${when(s)}</span>` : ""}` : r ? `<span data-db-at="${esc(s.id)}">${when(s)}</span>` : "";
    const l = B[s.id] || [], which = c || !r ? "" : l.length > 1 ? `<select id="dbPick" data-sid="${esc(s.id)}" aria-label="표시할 DB">${l.map(x => `<option value="${esc(x.key)}" ${x === r ? "selected" : ""}>${esc(host(x))}</option>`).join("")}</select>` : `<span class="mono">${esc(host(r))}</span>`;
    const no = r ? [r.total > r.tables.length ? `전체 ${n0(r.total)}개 중 ${n0(r.tables.length)}개 ${u}만 가져왔습니다` : "", r.cut && r.total <= r.tables.length ? "컬럼이 많아 일부 테이블의 컬럼은 가져오지 않았습니다" : "", r.denied ? `이 계정에 읽기 권한이 없는 ${u} ${n0(r.denied)}개는 제외했습니다` : "", r.late ? `컬렉션 ${n0(r.late)}개는 필드를 읽지 못했습니다` : ""].filter(Boolean) : [];
    return `<div class="db-sc" data-private><p>${say}${which}</p>${c ? `<button class="btn sm" data-db="grab" data-sid="${esc(s.id)}" ${g?.busy ? "disabled" : ""}>다시 가져오기</button>` : `<button class="btn sm" data-db="unsave" data-sid="${esc(s.id)}">저장한 스키마 삭제</button>`}</div>${no.length ? `<ul class="db-sn" data-private>${no.map(x => `<li>${x}</li>`).join("")}</ul>` : ""}`;
  }

  /* ---- the waiting change: one second at a time, on every page of its database ---- */
  function tick() {
    const any = Object.keys(W).length; if (!any) { clearInterval(timer); timer = 0; return; }
    if (timer) return; let n = 0;
    timer = setInterval(async () => {
      n++;
      for (const [sid, w] of Object.entries(W)) {
        const left = Math.max(0, Math.ceil((w.end - Date.now()) / 1000)), el = document.querySelector(`[data-db-left="${CSS.escape(sid)}"]`);
        if (el) el.textContent = left; const b = document.querySelector(`[data-db-bar="${CSS.escape(sid)}"]`); if (b) b.style.transform = `scaleX(${Math.min(1, left / 60)})`;
        if (left <= 0 && !w.busy) { w.busy = true; const j = await call("ping", sid); if (j.conn?.wait) { w.end = Date.now() + 1500; w.busy = false; continue; } take(sid, j); if (!j.gone) N[sid] = { t: "60초가 지나 변경을 되돌렸습니다. 바뀐 데이터는 없습니다." }; if (Q[sid]) Q[sid].res = null; H.draw(); }
        else if (n % 4 === 0 && !w.busy) call("ping", sid).then(j => { if (!W[sid] || W[sid].busy) return; if (j.gone || j.conn && !j.conn.wait) { take(sid, j); H.draw(); } });
      }
    }, 1000);
  }
  const VERB = { INSERT: "추가", UPDATE: "수정", DELETE: "삭제", MERGE: "반영", insertOne: "추가", insertMany: "추가", updateOne: "수정", updateMany: "수정", replaceOne: "수정", deleteOne: "삭제", deleteMany: "삭제" };
  const OBJ = (w) => w.kind === "mongo" ? "문서" : "행", CNT = (w, n = w.n) => `${n0(n)}${w.kind === "mongo" ? "개" : "행"}`;
  function waiting(s) {
    const w = W[s.id]; if (!w) return "";
    const v = VERB[w.verb] || "변경", left = Math.max(0, Math.ceil((w.end - Date.now()) / 1000)), pg = w.kind !== "mongo", none = !w.n && !w.upsert;
    const say = pg ? `아직 적용하지 않았습니다. <span class="num" data-db-left="${esc(s.id)}">${left}</span>초 뒤 자동으로 되돌립니다.` : `아직 실행하지 않았습니다. <span class="num" data-db-left="${esc(s.id)}">${left}</span>초 뒤 자동으로 취소됩니다.`;
    const more = pg ? "자동 증가 번호와, 트리거가 DB 밖에서 한 일은 되돌려도 남습니다." : `적용하면 되돌릴 수 없습니다. 그 사이 데이터가 바뀌면 실제 개수가 달라질 수 있습니다.${w.upsert && !w.n ? " 맞는 문서가 없어 새 문서를 추가합니다." : ""}`;
    const whole = w.whole ? `<div class="db-all"><p><b>조건이 없어 ${esc(w.table)} ${pg ? "테이블" : "컬렉션"}의 모든 ${OBJ(w)} ${CNT(w)}${pg ? "이" : "가"} ${v === "삭제" ? "삭제됩니다" : "바뀝니다"}.</b> 계속하려면 ${pg ? "테이블" : "컬렉션"} 이름을 입력하세요.</p><input id="dbSure" class="mono" value="${esc(w.sure || "")}" placeholder="${esc(w.table)}" aria-label="${pg ? "테이블" : "컬렉션"} 이름" autocomplete="off" autocapitalize="off" spellcheck="false" ${w.mine ? "" : "disabled"}></div>` : "";
    return `<div class="db-wait${w.whole ? " all" : ""}" role="region" aria-label="적용을 기다리는 변경" data-private><i class="db-tl"><i data-db-bar="${esc(s.id)}" style="transform:scaleX(${Math.min(1, left / 60)})"></i></i><div class="db-wt"><div><b>${none ? `${esc(w.table)}에서 바뀌는 ${OBJ(w)}이 없습니다`.replace("문서이", "문서가") : `<span class="mono">${esc(w.table)}</span> ${CNT(w)} ${v}`}</b><p>${w.mine || pg ? say : say} ${more}</p>${w.mine ? "" : `<p>다른 창에서 실행한 변경입니다. 여기에서는 되돌리기만 할 수 있습니다.</p>`}</div>
      <div class="db-wb"><button class="btn" data-db="undo" data-sid="${esc(s.id)}" ${w.busy ? "disabled" : ""}>${pg ? "되돌리기" : "취소"}</button>${w.mine ? `<button class="btn db-go" data-db="apply" data-sid="${esc(s.id)}" ${w.busy || none || w.whole && w.sure !== w.table ? "disabled" : ""}>${w.busy ? "적용 중…" : none ? "적용" : `${CNT(w)} ${v} 적용`}</button>` : ""}</div></div>${whole}${w.err ? `<p class="db-er" role="alert">${esc(w.err)}</p>` : ""}</div>`;
  }
  async function apply(sid) {
    const w = W[sid]; if (!w || w.busy) return; w.busy = true; w.err = ""; H.draw();
    const j = await call("apply", sid, { token: w.token, sure: w.sure || "" });
    if (j.done) {
      const d = j.done, m = { kind: w.kind }; delete W[sid]; take(sid, j); D[sid] = {}; if (Q[sid]) { Q[sid].err = null; if (!Q[sid].res?.cols?.length) Q[sid].res = null; }
      N[sid] = { ok: true, t: `${d.table} ${CNT(m, d.upserted ? 1 : d.n)}${w.kind === "mongo" ? "를" : "을"} ${d.upserted ? "추가" : VERB[d.verb] || "변경"}했습니다.${d.matched != null && d.matched !== d.n && !d.upserted ? ` 조건에 맞은 문서는 ${n0(d.matched)}개입니다.` : ""}` }; meta(sid); return;
    }
    w.busy = false; take(sid, j);
    if (j.code === "unknown") N[sid] = { bad: true, t: j.error, again: !!j.gone }; else if (W[sid] && !j.gone) W[sid].err = j.error; else if (!j.gone) N[sid] = { bad: true, t: j.error, m: j.more };
    H.draw();
  }
  async function undo(sid) {
    const w = W[sid]; if (!w || w.busy) return; w.busy = true; H.draw(); const j = take(sid, await call("undo", sid));
    if (!W[sid] && !j.gone) N[sid] = { t: w.kind === "mongo" ? "실행하지 않고 취소했습니다. 바뀐 데이터는 없습니다." : "변경을 되돌렸습니다. 바뀐 데이터는 없습니다." }; else if (W[sid]) { W[sid].busy = false; W[sid].err = j.error || ""; }
    if (Q[sid]) Q[sid].res = null; H.draw();
  }

  /* ---- the bar of one database, the same on every page of it ---- */
  function side(s, query) {
    if (!can(s)) return "";
    const c = C[s.id];
    if (!c) return `<div class="db-rt"><button class="btn btn-primary" data-db="ask" data-sid="${esc(s.id)}">${H.ic(P.plug)}DB 연결</button></div>`;
    return `<div class="db-rt"><span class="ix-seg db-seg" role="group" aria-label="화면"><button data-rs="${esc(H.pos("db", s.id))}" aria-pressed="${!query}">${s.kind === "mongo" ? "Collections" : "Tables"}</button><button data-rs="${esc(H.pos("db", s.id, "~query"))}" aria-pressed="${query}">Query</button></span>
      <button class="db-sw" role="switch" aria-checked="${c.write}" data-db="switch" data-sid="${esc(s.id)}"><i></i>데이터 수정 허용</button>
      <span class="db-on${c.write ? " w" : ""}" data-private><b>${c.write ? "연결됨, 데이터 수정 가능" : "연결됨, 읽기 전용"}</b><span class="mono" title="${esc(`${c.version || ""}\n계정 ${c.user || "없음"}`)}">${esc(cut(host(c), 60))}</span></span><button class="btn sm" data-db="off" data-sid="${esc(s.id)}">연결 끊기</button></div>`;
  }
  const strip = (s) => {  // under the bar: the waiting change, what just happened
    const n = N[s.id], c = C[s.id]; if (n && !n.bad && !n.t0) { n.t0 = 1; setTimeout(() => { if (N[s.id] === n) { delete N[s.id]; H.draw(); } }, 12000); }
    return waiting(s) + (n ? `<div class="db-say ${n.bad ? "bad" : n.ok ? "ok" : ""}" role="status" data-private><span>${esc(n.t)}${n.m ? `<small class="mono">${esc(n.m)}</small>` : ""}</span>${n.again && !c ? `<button class="btn sm" data-db="ask" data-sid="${esc(s.id)}">다시 연결</button>` : ""}<button class="icon-btn" data-db="heard" data-sid="${esc(s.id)}" aria-label="알림 닫기">${H.ic(H.I.x, 14)}</button></div>` : "");
  };
  const cell = (s) => !can(s) ? "" : C[s.id] ? W[s.id] ? '<span class="db-on w"><b>적용 대기 중</b></span>' : `<span class="db-on${C[s.id].write ? " w" : ""}"><b>${C[s.id].write ? "수정 가능" : "연결됨"}</b></span>` : `<button class="btn sm" data-db="ask" data-sid="${esc(s.id)}">${H.ic(P.plug, 14)}연결</button>`;

  /* ---- rows ---- */
  function value(v) {
    if (v === null) return '<i class="nl">NULL</i>';
    if (typeof v !== "object") return esc(cut(String(v), 400));
    if (v.none) return '<i class="nl">없음</i>';
    return v.bin ? `<i class="nl">binary ${n0(v.n)} B</i>` : `${esc(cut(v.v, 400))}<i class="nl"> 전체 ${n0(v.n)}자</i>`;
  }
  const NUM = /^(small|big)?int(eger)?|^(numeric|real|double|oid|money)|^(int|long|double|decimal)( \/|$)/i;
  let GRID = null;  // the rows on the screen: a click opens the whole value
  const grid = (r) => { GRID = r; const nu = r.cols.map(c => NUM.test(c.type)); return `<div class="db-gr" tabindex="0" role="region" aria-label="조회 결과" data-private><table><thead><tr>${r.cols.map(c => `<th scope="col">${esc(c.name)}<small>${esc(short(c.type))}</small></th>`).join("")}</tr></thead><tbody>${r.rows.map((w, i) => `<tr>${w.map((v, k) => `<td${nu[k] ? ' class="nu"' : ""} data-db-v="${i},${k}">${value(v)}</td>`).join("")}</tr>`).join("")}</tbody></table>${r.rows.length ? "" : `<p class="rs-none">결과가 0행입니다.</p>`}</div>`; };
  const short = (t) => t.replace("character varying", "varchar").replace("timestamp without time zone", "timestamp").replace("timestamp with time zone", "timestamptz");
  const wait = (t) => `<div class="db-ld" role="status"><i class="db-pg"></i><span>${t}</span></div>`;

  /* ---- Data: a hundred rows at a time ---- */
  const key = (t) => H.key(t).toLowerCase();
  async function load(s, t, step = 0) {
    const m = about(s, t), box = D[s.id] ||= {}, d = box[key(t)] ||= { at: 0, keys: [null] }; if (!m || d.busy) return;
    d.busy = true; d.err = null; const at = Math.max(0, d.at + step), id = {}; d.id = id; H.draw();
    const j = take(s.id, await call("data", s.id, { schema: m.schema || "", name: m.name, after: d.keys[at] || null, at }));
    if (d.id !== id || D[s.id]?.[key(t)] !== d) return;
    d.busy = false; if (["pending", "busy"].includes(j.code)) { if (!d.res) delete D[s.id][key(t)]; } else if (j.error) d.err = j; else { d.at = at; d.res = j; d.keys[at + 1] = j.keys || null; } H.draw(); if (!j.error) $(".db-gr")?.scrollTo(0, 0);
  }
  function data(s, t) {
    if (T[s.id] === undefined) return wait(s.kind === "mongo" ? "컬렉션 정보를 읽는 중" : "테이블 정보를 읽는 중");
    if (!T[s.id] && !about(s, t)) return G[s.id]?.busy ? wait("DB 스키마를 가져오는 중") : `<p class="rs-none" role="alert"><b>이 DB의 테이블 정보를 읽지 못했습니다.</b></p><div class="db-br"><button class="btn" data-db="grab" data-sid="${esc(s.id)}">다시 가져오기</button></div>`;
    if (gone(s, t)) return `<p class="rs-none"><b>연결한 DB에 이 이름이 없습니다.</b> 다른 DB나 schema에 있거나, 아직 만들지 않았을 수 있습니다.</p>`;
    const d = D[s.id]?.[key(t)], m = about(s, t), mg = s.kind === "mongo", u = mg ? "개" : "행";
    if (!d?.res && W[s.id]) return `<p class="rs-none"><b>적용을 기다리는 변경이 있습니다.</b> 위에서 적용하거나 되돌리면 데이터를 읽습니다.</p>`;
    if (!d) queueMicrotask(() => load(s, t));
    if (d?.err) return `${fail(s, d.err)}<div class="db-br"><button class="btn" data-db="again" data-sid="${esc(s.id)}">다시 읽기</button></div>`;
    if (!d?.res) return wait("데이터를 읽는 중");
    const r = d.res, a = d.at * 100;
    if (!r.rows.length && !d.at) return `<p class="rs-none">${mg ? "문서가 없습니다." : "행이 없습니다."}</p>`;
    return `<div class="db-br${d.busy ? " busy" : ""}"><b>${r.by?.length ? `<span class="mono">${esc(r.by.join(", "))}</span> 큰 값부터` : "정해진 순서 없음"}</b><span class="rs-mu num">${n0(a + 1)}–${n0(a + r.rows.length)}${count(s, m) >= 0 && count(s, m) != null ? `, 전체 약 ${n0(count(s, m))}${u}` : ""}</span>
      <span class="e"><button class="btn sm" data-db="prev" data-sid="${esc(s.id)}" ${d.at && !d.busy ? "" : "disabled"}>이전</button><button class="btn sm" data-db="next" data-sid="${esc(s.id)}" ${r.next && !d.busy ? "" : "disabled"}>다음</button><button class="icon-btn" data-db="again" data-sid="${esc(s.id)}" title="다시 읽기" aria-label="다시 읽기">${H.ic('<path d="M20 11a8 8 0 1 0-2 6M20 5v6h-6"/>')}</button><button class="btn sm" data-db="toq" data-n="${esc(H.key(t))}" data-sid="${esc(s.id)}">Query로 열기</button></span></div>${grid(r)}`;
  }

  /* ---- Query ---- */
  const id = (x) => /^[a-z_][a-z0-9_]*$/.test(x) ? x : `"${x.replace(/"/g, '""')}"`;
  const first = (s, t) => {
    const m = about(s, t), n = m?.name || t.n;
    if (s.kind === "mongo") return `${/^[A-Za-z_]\w*$/.test(n) ? `db.${n}` : `db.getCollection(${JSON.stringify(n)})`}.find({}).sort({ "_id": -1 }).limit(100)`;
    const p = snap(s)?.path || ["public"], own = m?.schema && p.find(x => x === m.schema || byName(snap(s) || { tables: [] }).get(low(n))?.some(y => y.schema === x && y.name === n)) === m.schema;  // the plain name already means this table
    return `SELECT *\nFROM ${m?.schema && !own ? id(m.schema) + "." : ""}${id(n)}${m?.pk?.length ? `\nORDER BY ${m.pk.map(k => id(k) + " DESC").join(", ")}` : ""}\nLIMIT 100;`;
  };
  const qOf = (s) => Q[s.id] ||= { text: (() => { const l = tables(s), t = l.find(t => !t.unk && about(s, t)) || l.find(t => !t.unk); return t ? first(s, t) : ""; })(), res: null, err: null, busy: false, auto: true };
  const TITLE = { refused: "실행하지 않았습니다", stopped: "멈췄습니다", time: "10초가 지나 멈췄습니다", pending: "먼저 끝낼 변경이 있습니다", busy: "다른 작업이 실행 중입니다" };
  const fail = (s, j) => `<div class="db-nb ${["refused", "stopped", "time", "pending", "busy"].includes(j.code) ? "" : "bad"}" role="alert" data-private><b>${TITLE[j.code] || "실행하지 못했습니다"}</b><p>${esc(j.error)}</p>${j.more ? `<small class="mono">${esc(cut(j.more, 600))}</small>` : ""}${j.offer ? `<p>데이터를 바꾸려면 이 연결에 데이터 수정을 허용하세요.</p><button class="btn sm" data-db="switch" data-sid="${esc(s.id)}">데이터 수정 허용</button>` : ""}</div>`;
  function out(s) {
    const q = qOf(s), r = q.res;
    if (q.busy) return wait(`실행 중, <span class="num" id="dbSec">0</span>초`);
    if (q.err) return fail(s, q.err);
    if (!r) return W[s.id] ? "" : `<p class="rs-none">실행하면 결과가 여기에 나옵니다.</p>`;
    if (r.pending && !r.cols.length) return "";
    const u = s.kind === "mongo" ? "개" : "행";
    return `<div class="db-br"><b>${r.pending ? (s.kind === "mongo" ? "대상 문서" : "바뀐 행") : "결과"} <span class="num">${n0(r.rows.length)}${u}</span></b><span class="rs-mu">${secs(r.seconds)}</span>${r.more ? `<span class="rs-mu">${r.pending ? "일부만 표시했습니다" : r.more === "rows" ? `500${u}까지만 표시했습니다. 나머지는 조건을 좁혀 조회하세요.` : "결과가 커서 여기까지만 표시했습니다."}</span>` : ""}</div>${grid(r)}`;
  }
  function query(s) {
    const q = qOf(s), w = C[s.id]?.write;
    return `<div class="db-q"><div class="db-qe" data-private><textarea id="dbq" data-sid="${esc(s.id)}" spellcheck="false" autocapitalize="off" autocomplete="off" aria-label="쿼리">${esc(q.text)}</textarea></div>
      <div class="db-br"><button class="btn btn-primary" id="dbRun" data-db="${q.busy ? "stop" : "run"}" data-sid="${esc(s.id)}" ${W[s.id] ? "disabled" : ""}>${q.busy ? H.ic(P.stop, 14) + "중지" : H.ic(P.play, 14) + "실행"}</button><kbd>${/Mac/.test(navigator.platform) ? "⌘" : "Ctrl"} Enter</kbd><span class="e rs-mu">${w ? "추가, 수정, 삭제는 적용을 눌러야 저장됩니다" : "조회만 가능, 최대 500" + (s.kind === "mongo" ? "개" : "행") + ", 10초"}</span></div><div id="dbOut" aria-live="polite">${out(s)}</div></div>`;
  }
  function paint(s) {  // the result alone: the text being typed stays as it is
    const o = $("#dbOut"), b = $("#dbRun"), q = qOf(s); if (!o || $("#dbq")?.dataset.sid !== s.id) { H.draw(); return; }
    o.innerHTML = out(s); b.dataset.db = q.busy ? "stop" : "run"; b.innerHTML = q.busy ? H.ic(P.stop, 14) + "중지" : H.ic(P.play, 14) + "실행";
  }
  async function run(s) {
    const q = qOf(s); if (q.busy || !C[s.id] || W[s.id]) return;
    q.text = $("#dbq")?.value ?? q.text; q.busy = true; q.auto = false; q.res = q.err = null; delete N[s.id]; H.draw();
    const t0 = Date.now(), iv = setInterval(() => { const x = $("#dbSec"); if (x) x.textContent = Math.floor((Date.now() - t0) / 1000); }, 250);
    const j = await call("query", s.id, { text: q.text }); clearInterval(iv); q.busy = false;
    if (Q[s.id] !== q) return;
    take(s.id, j); if (j.error) q.err = j.gone ? null : j; else q.res = j;
    if (j.pending || j.gone) H.draw(); else paint(s);
  }

  /* ---- dialogs ---- */
  const FROM = { typed: "이 앱에 입력한 값", own: "프로젝트 .env", env: "앱을 실행한 환경" };
  async function ask(sid) {
    const s = H.store(sid); F = { sid, m: "env", look: null, err: "", host: "", port: s.kind === "mongo" ? "27017" : "5432", db: "", user: "", password: "", auth: "", tls: "", name: "" }; const f = F;
    H.X.dlg = "conn"; H.draw(); const j = await call("look", sid); if (F !== f) return;
    if (j.error) { f.look = { ways: [], driver: true }; f.err = j.error; } else f.look = j;
    f.name = f.look.ways.find(w => !w.why)?.name || f.look.ways[0]?.name || ""; if (!f.look.ways.some(w => !w.why)) f.m = "own";
    H.draw(true);
  }
  const inp = (k, l, more = "") => `<label class="${more.includes("w1") ? "" : "w2"}">${l}<input name="${k}" type="${k === "password" ? "password" : "text"}" value="${k === "password" ? "" : esc(F[k])}" autocomplete="${k === "password" ? "new-password" : "off"}" autocapitalize="off" spellcheck="false" ${more.replace("w1", "")}></label>`;
  function conn() {
    const s = H.store(F.sid), mg = s.kind === "mongo", L = F.look, w = L?.ways.find(x => x.name === F.name), busy = F.busy;
    let body;
    if (!L) body = wait("프로젝트 설정에서 접속 값을 찾는 중");
    else if (F.m === "env") {
      const pick = L.ways.length > 1 ? `<label class="db-one">환경 변수<select name="name">${L.ways.map(x => `<option ${x.name === F.name ? "selected" : ""} value="${esc(x.name)}">${esc(x.name)}${x.why ? " (값 없음)" : ""}</option>`).join("")}</select></label>` : "";
      const az = w?.azure && !mg;
      body = !w ? `<p class="rs-none in">연결 코드에서 환경 변수를 찾지 못했습니다. 직접 입력으로 연결하세요.</p>` : `${pick}<dl>${pick ? "" : `<dt>환경 변수</dt><dd class="mono">${esc((w.names || [w.name]).join(", "))}</dd>`}<dt>찾은 곳</dt><dd>${w.from === "file" ? `환경 변수 파일 <span class="mono">${esc(L.file)}</span>` : FROM[w.from] || "찾지 못함"}</dd>${w.why ? `<dt>상태</dt><dd>${esc(w.why)}</dd>` : `<dt>접속할 곳</dt><dd class="mono">${esc(`${w.host}${w.port ? ":" + w.port : ""}`)}</dd>${w.db ? `<dt>DB 이름</dt><dd class="mono">${esc(w.db)}</dd>` : ""}<dt>계정</dt><dd class="mono">${esc(w.user) || '<span class="rs-mu">없음</span>'}</dd>${w.pw ? "<dt>비밀번호</dt><dd>설정에 있음</dd>" : ""}`}</dl>
        ${w.why ? "" : `<div class="db-fl">${w.db ? "" : inp("db", "DB 이름", 'placeholder="예: trip"')}${az ? auth() : ""}${!w.pw && w.user && F.auth !== "azure" ? inp("password", "비밀번호") : ""}</div>`}`;
    } else body = `<div class="db-fl">${inp("host", "주소", `w1 placeholder="예: db.example.com"`)}${inp("port", "포트", 'w1 inputmode="numeric"')}${inp("db", "DB 이름", 'placeholder="예: trip"')}${mg ? "" : auth()}${inp("user", "계정", `placeholder="${F.auth === "azure" ? "비우면 az login 계정" : "예: trip_reader"}"`)}${F.auth === "azure" ? "" : inp("password", "비밀번호")}<label class="w2">암호화 연결(TLS)<select name="tls"><option value="">${mg ? "사용 안 함" : "서버가 지원하면 사용"}</option><option value="on" ${F.tls ? "selected" : ""}>항상 사용</option></select></label></div>`;
    const drv = L && !L.driver ? `<div class="db-dr"><b>처음 한 번 드라이버를 설치합니다</b><p>${L.pins.map(esc).join(", ")}, 약 ${esc(L.size)}. PyPI에서 받아 이 앱의 폴더에만 저장합니다.</p>${F.wheels ? `<p>인터넷이 막힌 곳이면 아래 파일을 구해 폴더에 넣고 다시 누르세요.</p><ul class="mono">${F.wheels.map(x => `<li>${esc(x)}</li>`).join("")}</ul><p class="mono">${esc(F.folder)}</p>` : ""}</div>` : "";
    return `${head(`${NAME[s.kind]} 연결`, H.mark(s.kind, 26))}<div data-private class="db-cx"><div class="ix-seg db-md" role="group" aria-label="접속 정보"><button data-db="mode" data-m="env" aria-pressed="${F.m === "env"}">프로젝트 설정</button><button data-db="mode" data-m="own" aria-pressed="${F.m === "own"}">직접 입력</button></div>
      <form id="dbForm" novalidate>${body}${drv}<div id="dbErr">${bad()}</div><p class="db-n">읽기 전용으로 시작합니다. 연결하면 테이블 구조만 이 컴퓨터에 저장하고, 비밀번호와 조회 결과는 저장하지 않습니다. 모두 AI에 보내지 않습니다. 가장 안전한 방법은 읽기 권한만 있는 DB 계정을 쓰는 것입니다.</p>
      <div class="db-bs"><span id="dbNow" class="rs-mu" role="status">${busy || ""}</span><button type="button" class="btn" data-db="close">취소</button><button class="btn btn-primary" id="dbGo" ${busy || !L ? "disabled" : ""}>${busy ? "연결 중…" : L && !L.driver ? "설치하고 연결" : "연결"}</button></div></form></div></div>`;
  }
  const auth = () => `<label class="w2">로그인 방식<select name="auth"><option value="">계정과 비밀번호</option><option value="azure" ${F.auth === "azure" ? "selected" : ""}>Azure 로그인 (az login)</option></select></label>`;
  const bad = () => F.err ? `<div class="db-nb bad" role="alert"><b>연결하지 못했습니다</b><p>${esc(F.err)}</p>${F.more ? `<small class="mono">${esc(cut(F.more, 500))}</small>` : ""}</div>` : "";
  const head = (t, i = "") => `<div class="dv-dim" data-db="close"></div><div class="dv-dlg s db-dlg" role="dialog" aria-modal="true" aria-label="${t}"><header><h2>${i}${t}</h2><button class="icon-btn" data-db="close" aria-label="닫기">${H.ic(H.I.x)}</button></header>`;
  function allow() {
    const s = H.store(F.sid), c = C[F.sid], mg = s.kind === "mongo"; if (!c) return "";
    return `${head("데이터 수정 허용")}<div data-private class="db-cx"><p class="db-lead">아래 DB의 데이터를 바꿀 수 있게 됩니다. 운영 DB인지 확인하세요.</p><dl><dt>접속한 곳</dt><dd class="mono">${esc(`${c.host}${c.port && !/:\d+$/.test(c.host) ? ":" + c.port : ""}`)}</dd><dt>DB 이름</dt><dd class="mono">${esc(c.db)}</dd><dt>계정</dt><dd class="mono">${esc(c.user) || "없음"}</dd></dl>
      <ul class="db-li"><li>${mg ? "문서 추가, 수정, 삭제만 가능합니다. 컬렉션을 지우거나 구조를 바꾸는 명령은 계속 막습니다." : "INSERT, UPDATE, DELETE, MERGE만 가능합니다. 테이블 구조나 권한을 바꾸는 명령은 계속 막습니다."}</li><li>${mg ? "실행 전에 대상 문서 수를 보여 주고, 적용을 눌러야 실행합니다. 적용한 뒤에는 되돌릴 수 없습니다." : "실행하면 바뀌는 행 수를 먼저 보여 주고, 적용을 눌러야 저장합니다. 60초가 지나면 되돌립니다."}</li><li>연결을 끊거나 앱을 닫으면 다시 읽기 전용이 됩니다.</li></ul>${F.err ? `<div class="db-nb bad" role="alert"><p>${esc(F.err)}</p></div>` : ""}
      <div class="db-bs"><button class="btn" data-db="close">취소</button><button class="btn db-go" data-db="allow" ${F.busy ? "disabled" : ""}>데이터 수정 허용</button></div></div></div>`;
  }
  const whole = () => { const c = GRID?.cols[F.c], v = GRID?.rows[F.r]?.[F.c]; if (!c) return ""; const t = v === null ? "NULL" : typeof v !== "object" ? String(v) : v.none ? "없음" : v.v; return `${head(esc(c.name))}<div data-private class="db-cx"><p class="rs-mu mono">${esc(c.type)}${v?.n ? `, 전체 ${n0(v.n)}${v.bin ? " B" : "자"} 중 앞부분` : ""}</p><pre tabindex="0" class="db-val">${esc(pretty(t))}</pre></div></div>`; };
  const pretty = (t) => { if (!/^[[{]/.test(t)) return t; try { JSON.parse(t); } catch { return t; } let o = "", d = 0, q = false; for (let i = 0; i < t.length; i++) { const c = t[i]; if (q) { o += c; if (c === "\\") o += t[++i] ?? ""; else if (c === '"') q = false; continue; } if (c === '"') { q = true; o += c; } else if ("{[".includes(c)) { if (/^\s*[}\]]/.test(t.slice(i + 1, i + 20))) o += c; else { d++; o += c + "\n" + "  ".repeat(d); } } else if ("}]".includes(c)) { if (/[{[]$/.test(o)) o += c; else { d--; o += "\n" + "  ".repeat(d) + c; } } else if (c === ",") o += ",\n" + "  ".repeat(d); else if (c === ":") o += ": "; else if (!/\s/.test(c)) o += c; } return o; };  // laid out by hand: JSON.parse would round a long number
  const dialog = () => F && H.X.dlg === "conn" ? conn() : F && H.X.dlg === "allow" ? allow() : F && H.X.dlg === "cell" ? whole() : "";
  const mine = (k) => ["conn", "allow", "cell"].includes(k);
  function filled() { const p = $("#dbForm [name=password]"); if (p && F?.password) p.value = F.password; }  // never written into the page's HTML
  function closed() { if (F) { F.password = ""; F.dead = true; } F = null; }
  async function go1() {
    const f = F, sid = f.sid; if (f.busy || !f.look) return; f.err = f.more = ""; const now = (t) => { f.busy = t; if (F === f && H.X.dlg === "conn") { $("#dbErr").innerHTML = ""; $("#dbNow").textContent = t; $("#dbGo").disabled = true; $("#dbGo").textContent = "연결 중…"; } };
    const no = (j) => { f.busy = ""; if (F !== f) return; f.err = j.error; f.more = j.more || ""; if (j.wheels) { f.wheels = j.wheels; f.folder = j.folder; } H.draw(true); const x = j.field && $(`#dbForm [name=${j.field}]`); if (x) x.focus(); else $("#dbGo")?.focus(); };
    if (!f.look.driver) { now("드라이버를 설치하는 중"); const j = await call("driver", sid); if (f.dead) return; if (j.error) return no(j); f.look.driver = true; }
    now("DB에 접속하는 중");
    const j = await call("connect", sid, { mode: f.m, name: f.name, host: f.host, port: f.port, db: f.db, user: f.user, password: f.password, auth: f.auth, tls: f.tls });
    if (f.dead) { if (j.conn) call("disconnect", sid); return; }
    if (!j.conn) return no(j);
    lost(sid); delete N[sid]; delete Q[sid]; H.X.dlg = ""; closed(); take(sid, j); H.arrive(sid); meta(sid); grab(sid);
  }

  /* ---- clicks and keys ---- */
  document.addEventListener("click", async (e) => {
    const v = e.target.closest?.("#v-infra [data-db-v]"); if (v && !String(getSelection())) { const [r, c] = v.dataset.dbV.split(",").map(Number); F = { r, c }; H.X.dlg = "cell"; H.draw(true); return; }
    const ins = e.target.closest?.("#v-infra [data-db-ins]"); if (ins) { const s = H.store(ins.dataset.sid), t = tables(s).find(t => H.key(t) === ins.dataset.dbIns); Object.assign(qOf(s), { text: first(s, t), res: null, err: null, auto: false }); H.draw(); $("#dbq")?.focus(); return; }
    const b = e.target.closest?.("#v-infra [data-db]"); if (!b || b.disabled) return;
    const d = b.dataset, sid = d.sid || F?.sid, s = sid && H.store(sid), t = H.table();
    if (d.db === "ask") { H.from(b); ask(sid); }
    else if (d.db === "close") H.shut();
    else if (d.db === "mode") { if (F.busy) return; F.m = d.m; F.err = ""; H.draw(true); $(`.db-md [data-m=${d.m}]`)?.focus(); }
    else if (d.db === "off") { const w = W[sid]; lost(sid); delete N[sid]; delete Q[sid]; H.left(sid); H.draw(); await call("disconnect", sid); if (w && w.kind !== "mongo") { N[sid] = { t: "연결을 끊으면서 적용하지 않은 변경을 되돌렸습니다." }; H.draw(); } }
    else if (d.db === "switch") { if (C[sid].write) { const j = take(sid, await call("write", sid, { on: false })); if (j.error && !j.gone) N[sid] = { bad: true, t: j.error }; H.draw(); } else { H.from(b); F = { sid, err: "" }; H.X.dlg = "allow"; H.draw(true); } }
    else if (d.db === "allow") { const f = F; f.busy = true; const j = take(sid, await call("write", sid, { on: true })); if (F !== f) { if (j.conn?.write) take(sid, await call("write", sid, { on: false })); H.draw(); return; } if (j.error && !j.gone) { f.busy = false; f.err = j.error; H.draw(true); return; } if (Q[sid]?.err?.offer) Q[sid].err = null; H.shut(); }
    else if (d.db === "grab") grab(sid);
    else if (d.db === "unsave") { const k = snap(s)?.key; b.disabled = true; const j = await call("unsave", sid, { key: k }); if (j.error) { b.disabled = false; toast(j.error); return; } for (const x of Object.keys(B)) B[x] = B[x].filter(r => r.key !== k); H.left(sid); H.draw(); $("#v-infra .db-bar [data-db=ask]")?.focus({ preventScroll: true }); }
    else if (d.db === "heard") { delete N[sid]; H.draw(); }
    else if (d.db === "undo") undo(sid);
    else if (d.db === "apply") apply(sid);
    else if (d.db === "run") run(s);
    else if (d.db === "stop") { b.disabled = true; await call("stop", sid); setTimeout(() => { b.disabled = false; }, 800); }
    else if (d.db === "prev") load(s, t, -1); else if (d.db === "next") load(s, t, 1); else if (d.db === "again") load(s, t, 0);
    else if (d.db === "toq") { Object.assign(qOf(s), { text: first(s, tables(s).find(x => H.key(x) === d.n)), res: null, err: null, auto: false }); go({ tab: "infra", ix: H.pos("db", sid, "~query") }); run(s); }
  });
  document.addEventListener("submit", (e) => { if (e.target.id === "dbForm") { e.preventDefault(); go1(); } });
  document.addEventListener("input", (e) => {
    const x = e.target; if (x.id === "dbq") { const s = H.store(x.dataset.sid); qOf(s).text = x.value; qOf(s).auto = false; return; }
    if (x.id === "dbSure") { const sid = x.closest(".db-wait").querySelector("[data-db=apply]")?.dataset.sid, w = W[sid]; if (w) { w.sure = x.value; x.closest(".db-wait").querySelector("[data-db=apply]").disabled = w.sure !== w.table || w.busy; } return; }
    if (F && x.closest?.("#dbForm") && x.name) { F[x.name] = x.value; if (x.tagName === "SELECT" && x.name !== "tls") { H.draw(true); $(`#dbForm [name=${x.name}]`)?.focus(); } }
  });
  document.addEventListener("change", (e) => { const x = e.target; if (x.id === "dbPick") { PICK[x.dataset.sid] = x.value; H.left(x.dataset.sid); H.draw(); } });
  document.addEventListener("keydown", (e) => {
    if (e.target.id === "dbq" && e.key === "Enter" && (e.metaKey || e.ctrlKey) && !e.isComposing) { e.preventDefault(); e.stopPropagation(); run(H.store(e.target.dataset.sid)); }
    if (e.target.id === "dbSure" && e.key === "Enter" && !e.isComposing) { e.preventDefault(); e.target.closest(".db-wait").querySelector("[data-db=apply]:not(:disabled)")?.click(); }
  }, true);
  addEventListener("pagehide", () => { if (Object.values(W).some(w => w.mine)) call("leave", "", {}, { keepalive: true }); });
  if (APP) addEventListener("DOMContentLoaded", () => { if ($("#v-infra .rs")) { H.draw(); begin(); } });
  return { lend: (h) => { H = h; }, can, on, writing: (s) => !!C[s.id]?.write, side, strip, cell, rows, data, query, dialog, mine, filled, closed, about, begin, tables, merged, same, short, space, snap, head: head1, pairs, ic: P };
})();
