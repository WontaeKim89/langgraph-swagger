/* ---------- Entry points › SSE 응답: what an API streams, one situation (one ending) at a time ----------
   Everything here was read from the code (sse.py, entrypoints[].response): a value the code fixes is plain text, one it
   does not fix is a made-up example (dotted), and what it does not show is said to be unknown.
   원문 is the text the server sends, character for character: what is drawn, what a drag selects and what is copied are the
   same (.github/e2e/sse_raw.mjs). Everything that is not that text (numbers, marks, headings) is outside the selection.
   AI 예시 (app only, on a click): values written by the user's own AI (sse_fill.py) are put into this page's own copy of the
   events by their place, so they cannot add, drop or change one. They always carry "AI 추정", also in the copied text. */
const SSE = (() => {
  const Q = new URLSearchParams(location.search), OFF = !!TR || !!Q.get("embed");
  const BY = new Map(OFF ? [] : M.entrypoints.filter(e => e.response).map(e => [apiKey(e), e]));
  const GROUPS = [["end", "끝까지 진행"], ["ask", "사용자 응답 대기"], ["stop", "중간에 종료"], ["error", "오류"]];
  const V = { api: null, sit: null, tab: "raw", ev: 0, ai: false, q: "", fmt: "msg", f: { fields: true, base: true, opt: true, cond: false, file: false, node: false }, title: null, open: new Set(), exp: new Set(), sec: new Map(), gate: new Set(), type: null, who: null, always: false, cut: false, allt: false, off: true };
  const D = { docs: [], job: null, ended: {}, policy: "allow", need: null, src: null };  // AI 예시: the server's answer
  const el = (s) => document.querySelector(`#v-entry ${s}`);
  const ep = () => BY.get(V.api), resp = () => ep().response;

  // ---- situations the user hid: on this computer only
  const hideKey = () => `lgs-sse-hide:${Q.get("path") || M.meta.root || ""}:${V.api}`;
  const store = () => { try { return JSON.parse(localStorage.getItem(hideKey()) || "[]"); } catch { return []; } };
  function setHidden(id, on) {
    const l = store().filter(x => x !== id && resp().cases.some(c => c.id === x)); if (on) l.push(id);
    try { l.length ? localStorage.setItem(hideKey(), JSON.stringify(l)) : localStorage.removeItem(hideKey()); } catch { toast("이 브라우저에는 저장할 수 없습니다"); }
  }
  const shown = () => { const h = store(), l = resp().cases.filter(c => !h.includes(c.id)); return l.length ? l : resp().cases; };
  const hidden = () => { const s = shown(); return resp().cases.filter(c => !s.includes(c)); };
  const cur = () => resp().cases.find(c => c.id === V.sit) || shown()[0];
  const nameOf = (c) => c.name || c.pub;
  const subOf = (c) => c.sub ?? (c.ran === undefined && resp().cases.some(x => x !== c && nameOf(x) === nameOf(c)) ? c.conds[0] || "" : "");  // a map made before v1.53 has no "sub"
  const fullOf = (c) => nameOf(c) + (subOf(c) ? ` · ${subOf(c)}` : "");

  // ---- values -> the text that goes out. A part is [text, kind, title]: "" | "x" example | "ai" | "more" unknown rest | "k" key |
  // "l" number, true, null. "(" and ")" have no text: what is between them stays on one line, or carries a title
  const uesc = (t) => t.replace(/[^\x00-\x7f]/g, (c) => `\\u${c.charCodeAt(0).toString(16).padStart(4, "0")}`);
  const pyJson = (v, o) => {  // json.dumps of a plain value, with the options the code gives it (o.a: ensure_ascii, so \uXXXX goes out)
    const s = o.k ? [",", ":"] : o.sep || [", ", ": "], str = (t) => o.a ? uesc(JSON.stringify(t)) : JSON.stringify(t);
    const w = (x) => typeof x === "string" ? str(x) : Array.isArray(x) ? `[${x.map(w).join(s[0])}]` : x && typeof x === "object" ? `{${Object.entries(x).map(([k, y]) => str(k) + s[1] + w(y)).join(s[0])}}` : JSON.stringify(x ?? null);
    return w(v);
  };
  const pyStr = (v) => typeof v === "string" ? v : v === true ? "True" : v === false ? "False" : v == null ? "None" : typeof v === "object" ? pyJson(v, {}) : String(v);
  function put(v, at, fill, js, out, d = 0) {  // js: null = as text, else the JSON options of what it is in; js.q = inside a JSON string
    const say = (t, k = "", more) => out.push([t, k, more]);
    const val = (x, k = js && !js.q && typeof x !== "string" ? "l" : "") => { const t = !js ? pyStr(x) : js.q ? pyJson(pyStr(x), js).slice(1, -1) : pyJson(x, js); say(t, k, js?.a && /\\u/.test(t) ? pyStr(x) : undefined); };
    if ("c" in v) { v.p && js && !js.q ? say(v.p, "l") : val(v.c); return; }
    if ("x" in v) { const ai = fill && at in fill; val(ai ? fill[at] : v.x, ai ? "ai" : "x"); return; }
    if ("j" in v) { if (js) { const t = []; put(v.j, at, fill, v, t); t.forEach(([s, ...r]) => out.push([pyJson(s, js).slice(1, -1), ...r])); } else put(v.j, at, fill, v, out); return; }
    if ("r" in v) { const n = v.r.length - 1; if (n) say("", "(", `다른 값 ${n}개가 더 있습니다`); put(v.r[0], at, fill, js, out, d); if (n) say("", ")"); return; }
    if ("s" in v) {
      const q = js && !js.q; if (q) say('"');
      v.s.forEach((x, i) => put(x, `${at}#${i}`, fill, js ? { ...js, q: 1 } : null, out, d));
      if (q) say('"'); return;
    }
    const o = js && !js.q ? js : {}, [c, k] = o.k ? [",", ":"] : o.sep || [", ", ": "];
    const nl = o.n ? "\n" + "  ".repeat(d + 1) : "", sep = o.n ? c.trimEnd() + nl : c, list = "l" in v ? v.l.map((x, i) => [null, x, `${at}[${i}]`]) : v.o.map(([n, x]) => [n, x, `${at}.${n}`]);
    say(("l" in v ? "[" : "{") + (list.length ? nl : ""));
    list.forEach(([n, x, p], i) => {
      if (n == null) { if (i) say(sep); put(x, p, fill, o, out, d + 1); return; }
      const t = [[pyJson(n, o) + k, "k"]], end = i < list.length - 1 || v.m ? sep : ""; put(x, p, fill, o, t, d + 1);
      const len = t.reduce((a, y) => a + y[0].length, 0), keep = !o.n && len < 30 && !t.some(y => y[0].includes("\n"));  // a short pair, with its comma, is not split over two lines
      if (keep) say("", "("); out.push(...t); say(keep ? end.trimEnd() : end); if (keep) { say("", ")"); say(end.slice(end.trimEnd().length)); }
    });
    if (v.m) say((list.length ? sep : "") + "…", "more");
    say((o.n && list.length ? "\n" + "  ".repeat(d) : "") + ("l" in v ? "]" : "}"));
  }
  const parts = (v, at, fill) => { const t = []; put(v, at, fill, null, t); return t; };
  const plain = (t) => t.map(x => x[0]).join("");
  const AT = { comment: ": ", id: "id: ", event: "event: ", data: "data: ", retry: "retry: " };

  // ---- one situation's events, with the AI's values when they are on
  const docOf = (c) => D.docs.find(d => d.api === V.api && d.case === c.id && d.dg === c.dg);
  const aiOn = (c = cur()) => V.ai && !!docOf(c);
  function frames(c, ai = aiOn(c)) {
    const doc = ai ? docOf(c) : null;
    return c.fr.map((f, i) => { const ev = f.e == null ? null : resp().events[f.e], fill = doc?.values[i]; return { ...f, ...(f.cut && c.group !== "error" ? { cut: 0, opt: 1 } : {}), i, ev, fill, name: ev ? ev.name || "(이름 없음)" : "", unk: !ev, site: ev ? ev.site : f.u }; });
  }
  // [prefix, parts] per line of the event
  function lines(f) {
    if (f.unk) return f.fill ? [["", [[String(f.fill.content), "ai"]]]] : [["", [["(내용을 코드로 확인 못함)", "more"]]]];
    return f.ev.f.map(([k, v]) => { const t = parts(v, k, f.fill); return [AT[k] ?? "", AT[k] && resp().how !== "StreamingResponse" ? t.map(([s, c]) => [s.replace(/\n/g, "\n" + AT[k]), c]) : t, k]; });
  }
  const SAY = { ai: "AI 추정", x: "예시 값", more: "코드로 확인 못한 필드가 더 있을 수 있음" };
  const mark = ([t, k, m]) => k === "(" ? `<span class="${m ? "sx-r" : "sx-np"}"${m ? ` title="${esc(m)}"` : ""}>` : k === ")" ? "</span>" : !t ? "" : k || m ? `<span class="${k ? `sx-${k}` : ""}"${SAY[k] || m ? ` title="${esc([SAY[k], m].filter(Boolean).join(": "))}"` : ""}>${esc(t)}</span>` : esc(t);
  // one row per line of the text. The value that names the event is marked, wherever the code puts it
  function rawHtml(f) {
    let named = f.unk || !f.ev.name;
    return lines(f).flatMap(([p, t, k]) => {
      const rows = [[]];
      t.forEach(([s, c, m]) => {
        if (!named && s && c !== "k" && (k === "event" || s === pyJson(f.ev.name, {}) || s === pyJson(f.ev.name, { a: 1 }))) { c = "t"; named = k !== "event"; }
        s.split("\n").forEach((x, i) => { if (i) rows.push([]); rows.at(-1).push([x, c, m]); });
      });
      return rows.map((r, i) => { const pre = !p ? "" : i ? (r[0]?.[0].startsWith(p) ? p : "") : p; if (i && pre) r[0] = [r[0][0].slice(p.length), ...r[0].slice(1)]; const h = r.map(mark).join(""); return `<div class="sx-wl">${pre ? `<span class="sx-fk">${pre.trimEnd()}</span>${pre.slice(pre.trimEnd().length)}` : ""}${h || (pre ? "" : "<br>")}</div>`; });
    }).join("");
  }
  const rawText = (f) => lines(f).map(([p, t]) => p + plain(t)).join("\n");
  const escaped = (f) => /\\u[0-9a-f]{4}/.test(rawText(f)) && !!f.ev && JSON.stringify(f.ev.f).includes('"a":true');  // json.dumps without ensure_ascii=False

  // ---- fields of an event: the keys of its JSON (two levels), or the text itself
  const TYPE = (v) => "x" in v ? v.t : "c" in v ? (v.c === null ? "null" : typeof v.c === "string" ? "str" : typeof v.c === "boolean" ? "bool" : Number.isInteger(v.c) && !v.p ? "int" : "float") : "o" in v ? "object" : "l" in v ? "list" : "r" in v ? [...new Set(v.r.map(TYPE))].filter(Boolean).join(" | ") || null : "str";
  const jsonOf = (ev) => {  // the JSON an event carries and its place, or its text
    const x = ev.f.find(([k]) => k === "data" || k === "raw"); if (!x) return null;
    const [k, v] = x, i = Array.isArray(v.s) ? v.s.findIndex(y => "j" in y) : -1, one = i >= 0 && v.s.filter(y => "j" in y).length === 1;
    return { j: one ? v.s[i].j : "j" in v ? v.j : v, at: one ? `${k}#${i}` : k };
  };
  function fieldsOf(ev, deep) {  // deep: one level more, and the objects themselves
    const out = [], keys = (v, name, at, opt, d) => {
      const o = "r" in v ? null : "o" in v ? v : null;
      if (o && d < (deep ? 3 : 2)) { if (deep && name) out.push({ name, at, v, opt, obj: true }); o.o.forEach(([k, x, p]) => keys(x, name ? `${name}.${k}` : k, `${at}.${k}`, opt || !!p, d + 1)); if (o.m) out.push({ name: name ? `${name}.…` : "…", at, v: null, opt: false }); if (deep && name || o.o.length || o.m) return; }
      out.push({ name: name || "data", at, v, opt });
    };
    ev.f.forEach(([k, v]) => { if (k === "event") return; if (k === "data" || k === "raw") { const j = jsonOf({ f: [[k, v]] }); keys(j.j, "", j.at, false, 0); } else out.push({ name: k, at: k, v, opt: false }); });
    return out;
  }
  const isFixed = (v) => v && !JSON.stringify(v, (k, x) => x && typeof x === "object" && !Array.isArray(x) && "x" in x && "t" in x ? { open: 1 } : x).includes('"open":1');
  const show = (x, fill) => x.v ? parts({ j: x.v, a: false }, x.at, fill) : [["코드로 확인 못한 필드가 더 있을 수 있음", "more"]];

  // ---- what the list of routes shows
  function cell(e, big) {
    const r = e.response, k = apiKey(e);
    if (!r) return big ? "" : e.request?.stream ? `<span class="muted">확인 못함</span>` : `<span class="muted">—</span>`;
    let n; { const at = V.api; V.api = k; n = shown().length; V.api = at; }
    return `<button class="sx-lk${big ? " big" : ""}" data-sse="${esc(k)}" title="이 API 가 보내는 SSE 이벤트를 상황별로 보기">${icon("tokens")}${r.cases.length ? big ? `SSE 응답 · 상황 ${n}` : `SSE 상황 ${n}` : "SSE 확인 못함"}</button>`;
  }
  const has = () => !OFF && (BY.size > 0 || !!M.sse);
  function server() {  // langgraph.json and no route of its own that streams
    if (OFF || !M.sse) return "";
    const c = M.sse.custom || [];
    return `<div class="callout sx-srv">${icon("info")}<div><b>LangGraph Server 가 SSE 형식을 정하는 레포입니다</b><p>langgraph.json 으로 배포하는 레포라 응답을 보내는 코드가 이 레포에 없습니다. 이벤트 이름과 순서는 서버 버전과 요청의 <span class="mono">stream_mode</span> 에 따라 달라져 코드로 확인하지 못합니다.</p>${
      c.length ? `<details><summary>노드가 직접 보내는 custom 이벤트 ${c.length}종</summary>${c.map(v => `<pre>${parts({ j: v, a: false }, "", null).map(mark).join("")}</pre>`).join("")}</details>` : ""}</div></div>`;
  }

  // ---- the screen of one API
  const cbtn = (at, full) => at ? srcBtn(at, full) : "";
  const baseOf = () => { const h = M.meta.history; return SRC ? `${SRC.branch} ${SRC.commit.slice(0, 7)}` : [(h?.ref || "").replace(/^origin\//, ""), h?.head?.short || M.meta.git || ""].filter(Boolean).join(" ") || "커밋 정보 없음"; };
  const madeOn = () => (M.meta.generated_at || "").slice(0, 10);
  // ---- how often an event goes out, and who sends it
  const MK = { always: ['<circle cx="6" cy="6" r="4.2" fill="currentColor"/>', "항상 나감"], opt: ['<circle cx="6" cy="6" r="3.7" fill="none" stroke="currentColor" stroke-width="1.6"/>', "있을 때만"], rep: ['<path d="M9.9 4.6A4.3 4.3 0 1 0 10.3 6.6M10.2 1.8v3H7.3" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>', "반복"], cut: ['<circle cx="6" cy="6" r="3.7" fill="none" stroke="currentColor" stroke-width="1.6" stroke-dasharray="2 1.9"/>', "오류 전까지 나갈 수 있음"] };
  const how = (f) => f.cut ? "cut" : f.rep ? "rep" : f.opt ? "opt" : "always";
  const mk = (k) => `<span class="sx-mk" role="img" aria-label="${MK[k][1]}" title="${MK[k][1]}"><svg viewBox="0 0 12 12">${MK[k][0]}</svg></span>`;
  const WHO = { own: "API 코드", node: "그래프 노드", api: "실행 중 API가 전달", x: "확인 못함" };
  const whoOf = (f) => !f.w ? "" : ["node", "api", "x"].includes(f.w) ? f.w : "own";
  const nodesOn = (f) => [f.n, ...(f.also || [])].join(" 또는 ");
  const tyOf = (f) => f.unk ? "확인 못함" : f.name;
  // the stream as sections: what the API sends before the graph, each node, what the API passes on while it runs, after it.
  // A map made before v1.53 does not say who sends: its events are one section without a heading
  function sections(c) {
    const out = [];
    frames(c).forEach((f) => { const k = !f.w ? "" : f.w === "node" ? `n:${nodesOn(f)}` : f.w; let s = out.at(-1); if (!s || s.k !== k || !!s.cut !== !!f.cut) { s = { k, cut: f.cut, f, fr: [], key: `${k}:${f.i}` }; out.push(s); } s.fr.push(f.i); });
    return out;
  }
  const pass = (f) => (!V.type || tyOf(f) === V.type) && (!V.who || whoOf(f) === V.who) && (!V.always || how(f) === "always");
  const filtered = () => !!(V.type || V.who || V.always);
  const secKey = (s) => `${V.tab}:${V.sit}:${s.key}`;
  function shut_(s, c) {  // folded? 원문 starts all open, 요약 folds what goes out only sometimes
    if (filtered() || !s.f.w) return false;
    const k = secKey(s); if (V.sec.has(k)) return V.sec.get(k);
    return V.tab === "read" && s.fr.length > 1 && s.f.w !== "api" && s.fr.every(i => how(c.fr[i]) !== "always");
  }
  const count = (l) => { const m = new Map(); l.forEach(f => m.set(tyOf(f), (m.get(tyOf(f)) || 0) + 1)); return [...m]; };
  const nar = () => $("#v-entry").clientWidth < 1080;
  const link = epLink;
  const filesOf = (l) => { const s = [...new Set(l.filter(f => f.site).map(f => f.site[0].split("/").pop()))]; return s.length ? esc(s[0]) + (s.length > 1 ? ` 외 ${s.length - 1}` : "") : ""; };

  // ---- 요약: one line per event. Which fields say something is decided per event type, over all its events
  const alts = (v) => "r" in v ? v.r.flatMap(alts) : [v];
  function leaves(v, at = "", out = []) { if ("o" in v) v.o.forEach(([k, x]) => leaves(x, at ? `${at}.${k}` : k, out)); else out.push([at, v]); return out; }
  function txt(v) {  // a text value -> [text with … where the run decides, share of fixed characters]
    if ("c" in v) return typeof v.c === "string" ? [v.c, 1] : null;
    if (!Array.isArray(v.s)) return null;
    let t = "", fix = 0, gap = 0;
    for (const p of v.s) { const a = txt(p); t += a ? a[0] : "…"; if (a) { fix += a[0].length * a[1]; if (a[1] < 1) gap += 4; } else gap += 6; }
    return [t.replace(/…(\s*…)+/g, "…"), fix / Math.max(1, fix + gap)];
  }
  const letters = (t) => (t.match(/\p{L}/gu) || []).length, says = (t) => letters(t) > 3 && (/\s/.test(t.trim()) || /[^\x00-\x7f]/.test(t));
  let PL = { of: null };
  function planOf(name) {
    const r = resp(); if (PL.of !== r) {
      PL = { of: r, m: new Map() }; const by = new Map(); [...r.events, ...(r.extra || [])].forEach(e => (by.get(e.name) || by.set(e.name, []).get(e.name)).push(e));
      by.forEach((es, n) => {
        const f = new Map();
        es.forEach(e => { const j = jsonOf(e); if (j) leaves(j.j).forEach(([k, v]) => { const o = f.get(k) || f.set(k, { n: 0, len: 0, vals: new Set(), k }).get(k), a = alts(v), t = a.map(txt).filter(Boolean); if (!t.length) return; o.n++; o.len += Math.max(...t.map(x => says(x[0].replace(/…/g, "")) ? x[0].length : 0)); if (a.length === 1 && "c" in v) o.vals.add(v.c); }); });
        const l = [...f.values()].filter(o => ![...o.vals].includes(n)), w = (o) => o.len / o.n * Math.min(1, o.n / es.length * 1.5), say = l.filter(o => o.len > 0).sort((a, b) => w(b) - w(a))[0]?.k;
        PL.m.set(n, { say, tags: l.filter(o => o.k !== say && o.k && (o.vals.size > 1 || es.length === 1 && o.vals.size === 1) && o.n >= es.length / 4).slice(0, 3).map(o => o.k) });
      });
    }
    return PL.m.get(name) || { tags: [] };
  }
  function bits(v, at, fill) {  // text of a value as [text, "" | "u" the run decides | "ai"]
    if ("c" in v) return [[pyStr(v.c), ""]]; if ("x" in v) return [fill && at in fill ? [pyStr(fill[at]), "ai"] : ["…", "u"]];
    if ("r" in v) return bits(v.r[0], at, fill); if ("j" in v) return bits(v.j, at, fill); if (Array.isArray(v.s)) return v.s.flatMap((p, i) => bits(p, `${at}#${i}`, fill)); return [["…", "u"]];
  }
  function sumHtml(f) {
    if (f.unk) return f.fill ? `<span class="sx-ai" title="AI 추정">${esc(String(f.fill.content).split("\n").join(" "))}</span>` : `<span class="sx-un">내용을 코드로 확인 못함</span>`;
    const j = jsonOf(f.ev); if (!j) return `<span class="sx-un">${esc(lines(f).map(([p, t]) => p + plain(t)).join(" "))}</span>`;
    const p = planOf(f.ev.name), m = new Map(leaves(j.j)), at = (k) => k ? `${j.at}.${k}` : j.at;
    const draw = (k) => { const v = m.get(k); if (!v) return ""; const b = bits(v, at(k), f.fill); if (!b.some(x => x[1] !== "u" && x[0].trim())) return ""; const first = []; for (const [t, c] of b) { const [a, ...r] = (first.length ? t : t.replace(/^\s+/, "")).split("\n"); first.push(c === "ai" ? `<span class="sx-ai" title="AI 추정">${esc(a)}</span>` : esc(a)); if (r.length) break; } return first.join("").replace(/…(\s*…)+/g, "…"); };
    const lead = p.tags.map(draw).filter(Boolean).map((t, n) => n ? t : `<b>${t}</b>`).join(" · "), ai = f.fill && [...m].map(([k]) => k).find(k => Object.keys(f.fill).some(x => x === at(k) || x.startsWith(`${at(k)}#`)));
    const key = m.has(p.say) ? p.say : ai, text = key != null ? draw(key) : "", n = key != null && m.get(key) && "r" in m.get(key) ? m.get(key).r.length - 1 : 0, open = [...m].filter(([, v]) => alts(v).some(a => !txt(a) && !("c" in a))).map(([k]) => k);
    if (!lead && !text) return `<span class="sx-un">${open.length ? `${open.slice(0, 2).some(Boolean) ? `${esc(open.slice(0, 2).filter(Boolean).join(", "))}: ` : ""}값은 실행할 때 정해짐` : m.size ? esc([...m].map(([k, v]) => "c" in v && v.c !== f.ev.name && k ? `${k} ${pyStr(v.c)}` : "").filter(Boolean).join(" · ")) || "고정된 내용" : "내용 없음"}</span>`;
    return (lead ? `<em>${lead}</em>` : "") + text + (n ? ` <span class="sx-un">외 ${n}가지</span>` : "");
  }
  const pretty = (f) => { const j = f.ev && jsonOf(f.ev); return !j || !("o" in j.j || "l" in j.j) ? esc(rawText(f)) : parts({ j: j.j, a: false, n: 1 }, j.at, f.fill).map(mark).join(""); };

  // ---- the stream
  const evRaw = (f) => `<div class="sx-w sx-w-${whoOf(f) || "none"}${V.ev === f.i ? " on" : ""}${f.unk ? " unk" : ""}" data-evr="${f.i}"><button class="ix" data-ev="${f.i}" aria-pressed="${V.ev === f.i}" aria-label="${f.i + 1}번 ${esc(tyOf(f))}, ${MK[how(f)][1]}, 필드 보기">${f.i + 1}</button>${mk(how(f))}<div class="sx-raw">${rawHtml(f)}</div></div>${nar() && V.exp.has(f.i) ? opened(f) : ""}`;
  const evRow = (f) => { const on = V.exp.has(f.i); return `<button class="sx-e sx-w-${whoOf(f) || "none"}" data-ev="${f.i}" aria-expanded="${on}"><span class="ix">${f.i + 1}</span>${mk(how(f))}<span class="ty">${esc(tyOf(f))}</span><span class="su">${sumHtml(f)}</span><span class="sx-at">${f.site ? esc(epFile(f.site)) : ""}</span></button>${on ? opened(f) : ""}`; };
  const opened = (f) => `<div class="sx-op"><div class="otb">${link(f.site)}${!f.cut && f.left?.length ? `<span>조건 <code>${esc(f.left.join(" and "))}</code></span>` : f.rep ? `<span>횟수는 실행할 때 정해짐</span>` : ""}<span class="sp"></span>${f.unk && !f.fill ? "" : `<button class="btn sm" data-cp="${f.i}">${icon("file")}이 이벤트 복사</button>`}</div>${V.tab === "raw" ? "" : `<pre>${pretty(f)}</pre>`}${nar() ? `<div class="sx-fi">${side(f)}</div>` : ""}</div>`;
  const whereOf = (s, c) => ({ pre: "그래프 실행 전", post: c.group === "error" ? "오류 처리" : "그래프 실행이 끝난 뒤", err: "오류 처리", own: c.ran === 0 ? "그래프를 실행하지 않음" : "", api: "그래프가 도는 동안 전달. 위 노드들의 이벤트 사이사이에 나감", x: "나가는 것은 확인했지만 보낸 곳은 코드로 알 수 없음" })[s.f.w] ?? "";
  function stream(c) {
    const fs = frames(c), nodes = new Map((G[resp().graph]?.nodes || []).map(n => [n.id, n])), draw = V.tab === "raw" ? evRaw : evRow; let par = null, out = "", band = "";
    sections(c).forEach((s, n) => {
      const l = s.fr.map(i => fs[i]).filter(pass); if (!l.length) return;
      const w = whoOf(s.f), fo = shut_(s, c), p = fs[s.fr[0]].cut ? null : s.fr.map(i => fs[i].par).find(x => x != null) ?? null;
      if (s.cut && !band) { band = "cut"; if (!filtered()) out += `<button class="sx-cut" data-cut aria-expanded="${V.cut}">${icon("chev", "i ep-ch")}오류 전까지 나갈 수 있는 이벤트 ${fs.filter(f => f.cut).length}<span>어디서 끊길지는 코드로 확인하지 못합니다</span></button>`; }
      if (s.cut && !V.cut && !filtered()) return;
      if (par != null && p !== par) { out += "</div>"; par = null; }
      if (!s.cut && band === "cut") { band = "end"; out += `<p class="sx-note">${icon("warn")}여기부터는 오류가 난 뒤 나가는 이벤트입니다.</p>`; }
      if (p != null && par == null) { par = p; out += `<div class="sx-par"><p class="sx-note">${icon("route")}동시에 실행됩니다. 순서는 매번 바뀔 수 있습니다.</p>`; }
      const nm = s.f.w === "node" ? [s.f.n, ...(s.f.also || [])].map(x => nodes.has(x) ? `<button class="nm mono" data-node="${esc(x)}" title="지도에서 이 노드 보기">${esc(x)}</button>` : `<span class="nm mono">${esc(x)}</span>`).join(`<span class="or">또는</span>`) : `<span class="nm">${w === "x" ? "보낸 곳 확인 못함" : "API 코드"}</span>`;
      const ds = s.f.w === "node" ? s.f.also ? "같은 함수를 쓰는 노드. 어느 쪽인지는 실행할 때 정해짐" : resp().docs?.[s.f.n] || nodes.get(s.f.n)?.doc?.split("\n")[0] || "설명이 코드에 없습니다" : whereOf(s, c);
      out += `<div class="sx-sg sx-w-${w || "none"}" id="sxg${n}">${!w ? "" : `<div class="sx-sh" data-on="${!fo}"><button class="sx-cov" data-sec="${esc(s.key)}" aria-expanded="${!fo}" aria-label="${esc(s.f.w === "node" ? nodesOn(s.f) : WHO[w])} 이벤트 ${l.length}개 ${fo ? "펼치기" : "접기"}"></button>${icon("chev", "i ep-ch")}<span class="nms">${nm}</span><span class="ds" title="${esc(ds)}">${esc(ds)}</span><span class="ct">${V.tab === "raw" && !fo ? filesOf(l) : count(l).map(([t, k]) => `<b>${esc(t)}</b> ${k}`).join(" · ")}</span></div>`}${fo ? "" : l.map(draw).join("")}</div>`;
    });
    if (par != null) out += "</div>";
    return out || `<p class="muted sx-no">조건에 맞는 이벤트가 이 상황에 없습니다.</p>`;
  }
  const strip = (c) => { const fs = frames(c); return `<div class="sx-map" role="group" aria-label="이 상황의 이벤트 흐름">${sections(c).map((s, n) => `<div class="g sx-w-${whoOf(s.f) || "none"}" style="--n:${s.fr.length}">${s.fr.map(i => `<button data-i="${i}" class="${how(fs[i]) === "always" ? "" : "o"}${pass(fs[i]) ? "" : " dim"}${V.ev === i ? " on" : ""}" tabindex="${i === V.ev ? 0 : -1}" title="${i + 1}번 ${esc(tyOf(fs[i]))}${s.f.w ? ` · ${esc(s.f.w === "node" ? nodesOn(s.f) : s.f.w === "x" ? "보낸 곳 확인 못함" : WHO[whoOf(s.f)])}` : ""}" aria-label="${i + 1}번 ${esc(tyOf(fs[i]))}"></button>`).join("")}</div>`).join("")}</div>`; };
  function filters(c) {
    const fs = frames(c), w = new Map(); fs.forEach(f => f.w && w.set(whoOf(f), (w.get(whoOf(f)) || 0) + 1));
    const t = count(fs).sort((a, b) => b[1] - a[1]), few = t.filter(([k, n], i) => i < 5 && n > 1 || t.length < 7 || V.allt || k === V.type), always = fs.filter(f => how(f) === "always").length;
    return `<div class="sx-lg">${w.size ? `<span class="lb">보낸 곳</span>${[...w].map(([k, n]) => `<button class="sx-w-${k}" data-who="${k}" aria-pressed="${V.who === k}"><span class="sq"></span>${WHO[k]} <span class="num">${n}</span></button>`).join("")}<span class="sep"></span>` : ""}<button data-always aria-pressed="${V.always}">${mk("always")}항상만 <span class="num">${always}</span></button></div>
      ${t.length > 1 ? `<div class="sx-lg"><span class="lb">타입</span>${few.map(([k, n]) => `<button data-type="${esc(k)}" aria-pressed="${V.type === k}"><span class="ty">${esc(k)}</span> <span class="num">${n}</span></button>`).join("")}${t.length > few.length || V.allt ? `<button data-allt aria-expanded="${V.allt}">${V.allt ? "줄이기" : `외 ${t.length - few.length}종`}</button>` : ""}</div>` : ""}`;
  }
  // open what holds event i, then bring it to the top
  const show_ = (i) => el(`.sx-main [data-ev="${i}"]`)?.closest(".sx-w, .sx-e")?.scrollIntoView({ block: "start" });
  function goEv(i) { const c = cur(), s = sections(c).find(s => s.fr.includes(i)); V.ev = i; V.sec.set(secKey(s), false); if (c.fr[i].cut) V.cut = true; if (filtered() && !pass(frames(c)[i])) Object.assign(V, { type: null, who: null, always: false }); paint(); show_(i); }
  function sync() {  // the strip shows which part of the stream is on screen
    const m = el(".sx-main"), t = [...document.querySelectorAll("#v-entry .sx-map [data-i]")]; if (!m || !t.length) return;
    const B = m.getBoundingClientRect(), on = new Set([...m.querySelectorAll("[data-ev]")].filter(e => { const r = (e.closest(".sx-w") || e).getBoundingClientRect(); return r.bottom > Math.max(0, B.top) + 28 && r.top < Math.min(B.bottom, innerHeight) - 8; }).map(e => +e.dataset.ev));
    t.forEach(e => e.classList.toggle("see", on.has(+e.dataset.i)));
  }
  function info(c) {  // what this situation is, folded: conditions, headers, where the name comes from
    const r = resp(), by = { text: "이 상황에서만 나가는 문구에서 가져옴", value: "이 상황에서만 나가는 값에서 가져옴", node: "마지막으로 실행된 노드에서 가져옴", cond: "쓸 만한 문구가 코드에 없어 조건을 그대로 표시" }[c.by], h = r.headers.length + 1;
    return `<details class="sx-why"${V.open.has("why") ? " open" : ""}><summary>조건 ${c.conds.length} · 응답 헤더 ${h}${by ? ` · 이름은 ${by}` : ""}${gapN() ? ` · <b>이벤트가 더 있을 수 있음</b>` : ""}</summary><div class="b">${c.conds.length ? c.conds.map(x => `<code>${esc(x)}</code>`).join("<span>그리고</span>") : "<span>조건 없음</span>"}${c.notes.map(n => `<code>${esc(n)}</code>`).join("")} ${c.where.slice(0, 4).map(link).join(" ")}</div><div class="b"><code>content-type: ${esc(r.type)}</code>${r.headers.map(([k, v]) => `<code>${esc(k)}: ${esc(v)}</code>`).join("")}${r.more_headers ? `<span>더 있을 수 있음</span>` : ""}</div></details>`;
  }
  const gapN = () => { const r = resp(); return (r.extra?.length || 0) + (r.unknown?.length || 0) + (r.partial ? 1 : 0); };
  function gaps() {  // what the reading did not see, or saw without a place in the order
    const r = resp(), x = r.extra || [], u = r.unknown || [];
    if (!x.length && !u.length && !r.partial) return "";
    return `<details class="sx-gap"${V.open.has("gap") ? " open" : ""}><summary>${icon("warn")}<b>이벤트가 더 있을 수 있음</b><span>${[x.length && `순서를 확인 못한 이벤트 ${x.length}`, u.length && `내용을 확인 못한 곳 ${u.length}`, r.partial && "코드가 커서 끝까지 읽지 못함"].filter(Boolean).join(" · ")}</span></summary>
      ${x.map(e => `<div class="sx-row"><pre>${rawHtml({ ev: e })}</pre>${cbtn(e.site, true)}</div>`).join("")}${u.map(([f, l, t]) => `<div class="sx-row"><code>${esc(t || "보내는 내용을 확인 못함")}</code>${cbtn([f, l], true)}</div>`).join("")}</details>`;
  }
  // ---- fields of one event, over every event of its type
  function side(f) {
    if (!f) return "";
    const head = nar() ? "" : `<div class="sx-fm"><span>${f.i + 1}번</span>${link(f.site)}${f.unk && !f.fill ? "" : `<button class="btn sm" data-cp="${f.i}">${icon("file")}이 이벤트 복사</button>`}</div>${!f.cut && f.left?.length ? `<p class="q">조건 <code>${esc(f.left.join(" and "))}</code></p>` : ""}`;
    if (f.unk) return `<div class="nm">코드로 확인 못함</div>${head}<p class="q">여기에서 이벤트가 나가는 것은 확인했습니다. 내용은 이 레포의 코드에 없거나 실행해야 정해집니다.${f.fill ? " 가운데의 내용은 AI 가 추정했습니다." : ""}</p>`;
    const evs = [...resp().events, ...(resp().extra || [])].filter(e => e.name === f.ev.name), cs = shown().filter(k => k.fr.some(x => x.e != null && resp().events[x.e].name === f.ev.name)), by = new Map();
    evs.forEach(e => { const seen = new Set(); fieldsOf(e, true).forEach(x => { const o = by.get(x.name) || by.set(x.name, { n: 0, t: new Set(), v: new Set(), open: false, nul: false, more: !x.v, obj: false }).get(x.name);
      if (!seen.has(x.name) && !x.opt) o.n++; seen.add(x.name); if (!x.v) return; if (x.obj) { o.obj = true; o.t.add("object"); return; }
      const all = "r" in x.v ? x.v.r : [x.v]; o.nul ||= !!x.v.z; all.forEach(y => { const t = TYPE(y); if (t) o.t.add(t); if (isFixed(y)) o.v.add(plain(parts({ j: y, a: false }, "", null))); else o.open = true; }); }); });
    const sites = [...new Map(evs.map(e => [e.site.join(":"), e.site])).values()], cutTo = (x) => x.length > 60 ? `${x.slice(0, 59)}…` : x;
    // a field and what is in it stand together, whichever event showed it first
    const order = [...by].map(([n, o], i) => [n, o, i]), pos = new Map(order.map(([n, , i]) => [n, i])), path = (n) => n.split(".").map((_, i, a) => pos.get(a.slice(0, i + 1).join(".")) ?? 1e6);
    order.sort((a, b) => { const x = path(a[0]), y = path(b[0]); for (let i = 0; i < Math.max(x.length, y.length); i++) { const d = (x[i] ?? -1) - (y[i] ?? -1); if (d) return d; } return a[2] - b[2]; });
    const row = ([n, o]) => { const up = n.split(".").slice(0, -1).join("."), d = by.get(up)?.obj ? Math.min(2, n.split(".").length - 1) : 0; if (o.more) return `<div class="sx-frw in${d}"><span class="m">필드가 더 있을 수 있음. 코드로 확인 못함</span></div>`;
      const vs = [...o.v]; return `<div class="sx-frw in${d}"><div class="l"><b>${esc(d ? n.split(".").pop() : n)}</b><i>${esc([...o.t, ...(o.nul ? ["null"] : [])].join(" | ") || "타입 확인 못함")}</i><span class="ep-need${o.n >= evs.length ? "" : " o"}">${o.n >= evs.length ? "항상" : "있을 때만"}</span></div>${o.obj && !vs.length && !o.open ? "" : `<div class="vs">${vs.slice(0, 3).map(x => `<code${x.length > 60 ? ` title="${esc(x)}"` : ""}>${esc(cutTo(x))}</code>`).join("")}${vs.length > 3 ? `<span class="m" title="${esc(vs.slice(3).join("\n"))}">외 ${vs.length - 3}개</span>` : ""}${o.open ? `<span class="m">${vs.length ? "그 밖은 " : ""}실행할 때 정해짐</span>` : ""}</div>`}</div>`; };
    return `<div class="nm">${esc(f.name)}</div>${head}<p class="q">${MK[how(f)][1]}.${how(f) === "rep" ? " 횟수는 실행할 때 정해집니다." : ""}${evs.length > 1 ? ` 이 타입의 이벤트 ${evs.length}곳을 모은 것입니다.` : ""}</p>
      <h3>필드 ${[...by.values()].filter(o => !o.more).length}</h3>${order.map(row).join("")}
      <details><summary>이 타입이 나가는 상황 ${cs.length}</summary><div>${cs.map(k => `<button data-sit="${k.id}" data-keep="${esc(f.ev.name)}">${esc(fullOf(k))}</button>`).join("")}</div></details><details><summary>보내는 코드 ${sites.length}</summary><div>${sites.map(link).join("")}</div></details>`;
  }
  const names = (c) => [...new Set(c.fr.filter(f => f.e != null).map(f => resp().events[f.e].name || "(이름 없음)"))];
  const lastName = (c) => { const f = c.fr.at(-1); return !f || f.e == null ? "확인 못함" : f.rep || f.opt || f.cut ? "매번 다름" : resp().events[f.e].name || "(이름 없음)"; };
  // ---- 상황 비교: situations down, event types across
  function compare(c) {
    const cs = shown(), types = [...new Set(cs.flatMap(names))], ends = new Set(cs.map(lastName)), vals = new Map();
    const line = (k) => { const fs = frames(k, false); return `<tr class="${k === c ? "cur" : ""}"><th scope="row"><button data-sit="${k.id}" title="${esc(fullOf(k))}">${esc(fullOf(k))}</button></th>${types.map(t => { const l = fs.filter(f => !f.unk && f.name === t); if (!l.length) return `<td class="z" aria-label="없음">·</td>`; const s = l.filter(f => !f.cut); return `<td>${mk(!s.length ? "cut" : s.some(f => how(f) === "always") ? "always" : s.some(f => f.rep) ? "rep" : "opt")}</td>`; }).join("")}<td class="la">${esc(lastName(k))}</td></tr>`; };
    const G3 = [[1, "그래프를 실행하는 상황"], [0, "그래프 실행 없이 끝나는 상황"], [null, "그래프를 실행하는지 확인하지 못한 상황"]].map(([v, t]) => [t, cs.filter(k => (k.ran ?? null) === v)]).filter(([, l]) => l.length);
    cs.forEach(k => frames(k, false).forEach(f => { const e = f.unk || f.cut ? null : f.ev; if (!e || !ends.has(e.name)) return;
      fieldsOf(e).forEach(x => { if (!x.v || !isFixed(x.v)) return; const n = `${e.name}.${x.name}`, o = vals.get(n) || vals.set(n, new Map()).get(n), t = plain(show(x, null)); (o.get(t) || o.set(t, new Set()).get(t)).add(k); }); }));
    const diff = [...vals].filter(([, o]) => o.size > 1);
    return `<table><thead><tr><th scope="col">상황</th>${types.map(t => `<th scope="col">${esc(t)}</th>`).join("")}<th scope="col" class="la">마지막</th></tr></thead><tbody>${G3.map(([t, l]) => `${G3.length > 1 ? `<tr class="gp"><th colspan="${types.length + 2}">${t} ${l.length}</th></tr>` : ""}${l.map(line).join("")}`).join("")}</tbody></table>
      ${diff.length ? `<details class="sx-df"${V.open.has("df") ? " open" : ""}><summary>상황마다 값이 달라지는 필드 ${diff.length}</summary><dl>${diff.map(([n, o]) => `<dt>${esc(n)}</dt><dd>${[...o].map(([v, ks]) => `<code>${esc(v)}</code> <span class="muted">${[...ks].slice(0, 6).map(k => esc(fullOf(k))).join(" / ")}${ks.size > 6 ? ` 외 ${ks.size - 6}` : ""}</span>`).join("<br>")}</dd>`).join("")}</dl></details>` : ""}`;
  }
  // ---- the list of situations
  const SI = { end: "check", ask: "info", stop: "skip", error: "warn" };
  function item(c, off) {
    const n = nameOf(c), sub = subOf(c);
    return `<div class="sx-s"${c === cur() ? ` aria-current="true"` : ""}><button class="go" data-sit="${c.id}" title="${esc([n, sub && `(${sub})`, c.conds.length && `조건: ${c.conds.join(" 그리고 ")}`].filter(Boolean).join("\n"))}">${icon(SI[c.group], `i k-${c.group}`)}<span${c.by === "cond" ? ` class="cx"` : ""}>${esc(n)}</span>${sub ? `<span class="sb">${esc(sub)}</span>` : ""}</button>${docOf(c) ? `<span class="aid" title="AI 예시가 있습니다">AI</span>` : ""}${off ? `<button class="btn sm" data-show="${c.id}">복원</button>` : resp().cases.length > 1 ? `<button class="hd" data-hide="${c.id}" title="숨기기 (이 컴퓨터에서만)" aria-label="${esc(n)} 숨기기">${icon("x")}</button>` : ""}</div>`;
  }
  function listHtml() {
    const q = V.q.trim().toLowerCase(), hit = (c) => !q || [fullOf(c), ...c.conds, ...names(c)].join("\n").toLowerCase().includes(q), cs = shown().filter(hit), hid = hidden().filter(hit), split = resp().cases.some(c => c.ran === 1);
    const off = split ? cs.filter(c => c.ran === 0) : [], run = cs.filter(c => !off.includes(c)), by = new Map(), open = V.off || !!q || off.includes(cur());
    off.forEach(c => { const g = c.gate && off.filter(x => x.gate === c.gate).length > 1 ? c.gate : ""; (by.get(g) || by.set(g, []).get(g)).push(c); });
    return (cs.length ? GROUPS.map(([k, t]) => { const l = run.filter(c => c.group === k); return l.length ? `<h3>${t} <span class="num">${l.length}</span></h3>${l.map(c => item(c)).join("")}` : ""; }).join("") : `<p class="muted sx-no">찾는 상황이 없습니다.</p>`)
      + (off.length ? `<div class="sx-fold"><button data-off aria-expanded="${open}">${icon("chev", "i ep-ch")}그래프 실행 없이 끝남<span class="num">${off.length}</span></button>${!open ? "" : [...by].map(([g, l]) => { if (!g) return l.map(c => item(c)).join(""); const o = !!q || V.gate.has(g) || l.includes(cur()); return `<div class="sx-gt"><button data-gate="${esc(g)}" aria-expanded="${o}" title="${esc(`이 조건에서 갈라진 상황: ${g}`)}">${icon("chev", "i ep-ch")}<span class="c">${esc(g)}</span><span class="num">${l.length}</span></button>${o ? l.map(c => item(c)).join("") : ""}</div>`; }).join("")}</div>` : "")
      + (hid.length ? `<details class="sx-hid"${V.open.has("hid") ? " open" : ""}><summary>숨긴 상황 ${hid.length}</summary>${hid.map(c => item(c, true)).join("")}</details>` : "");
  }

  // ---- AI 예시
  const TOKEN = () => window.LGS_EXPLAIN || "", chat = () => { try { return parent !== window ? parent.lgsChat : null; } catch { return null; } };
  const AI = () => !!TOKEN() && !!Q.get("path") && !Q.get("ver");
  const mine = (c) => D.job?.mine && D.job.api === V.api && D.job.case === c.id ? D.job : null;
  const can = (c) => c.fr.some(f => f.e == null || resp().events[f.e].f.some(([, v]) => !isFixed(v)));
  const endOf = (c) => D.ended[`${V.api}\n${c.id}`];
  const SRCQ = [["이 상황의 코드까지 보내기", "이 이벤트를 보내는 함수만 보냅니다. .env·키 파일과 비밀 값, 환경변수 값은 뺍니다."], ["이벤트와 필드만 보내기", "코드는 나가지 않습니다. 값이 실제와 덜 비슷할 수 있습니다."]];
  const B = (k, t, cls = "", ic = "") => `<button class="btn sm ${cls}" data-ai="${k}">${ic ? icon(ic) : ""}${t}</button>`;
  function aiHead(c) {
    if (!AI() || V.tab === "cmp") return "";
    if (docOf(c)) return `<div class="seg" role="group" aria-label="값의 출처"><button data-src="code" aria-pressed="${!V.ai}">코드 기반</button><button data-src="ai" aria-pressed="${V.ai}">AI 예시</button></div>`;
    if (mine(c)) return "";
    return !can(c) ? "" : `<button class="btn sm" data-ai="start" ${D.policy === "deny" ? `disabled title="팀 옵션으로 AI 사용이 꺼져 있습니다"` : `title="예시 값과 상황 설명을 내 AI 로 채웁니다. 이벤트와 필드는 바뀌지 않습니다"`}>${icon("sparkc", "i spark")}AI로 예시 채우기</button>`;
  }
  function aiBox(c) {
    if (!AI() || V.tab === "cmp") return "";
    const j = mine(c), d = docOf(c), x = endOf(c), box = (cls, h, p, acts) => `<div class="sx-aib ${cls}" role="status"><div><b>${h}</b>${p ? `<p>${p}</p>` : ""}</div><div class="xd-acts">${acts}</div></div>`;
    if (j) return box("run", `<span class="spin sm"></span>${["보낼 내용을 모으는 중", `${esc(j.model || "AI")} 이 예시를 쓰는 중`, j.fixing ? "맞지 않는 곳이 있어 AI 가 고쳐 쓰는 중" : "코드와 맞는지 검사하는 중", "저장하는 중"][j.step] || ""} <span class="t">${j.sec}초</span>`, "다른 화면으로 가도 계속 만듭니다. 끝나면 알림으로 알려드립니다.", B("cancel", "취소"));
    if (D.need && D.need.key === `${V.api}\n${c.id}` && D.need.need !== "source") return box("", D.need.need === "deny" ? "이 레포에서는 AI 를 쓸 수 없습니다" : "AI 연결이 필요합니다", D.need.need === "deny" ? `팀 옵션(<span class="mono">.github/langgraph-swagger.yml</span>)에서 AI 사용이 꺼져 있습니다.` : chat() ? "이 컴퓨터에 로그인된 Claude 나 ChatGPT 계정으로 만듭니다. 오른쪽 창에서 연결하면 바로 채우기 시작합니다." : "앱 창에서 AI 를 연결한 다음 다시 눌러 주세요.", B("nope", D.need.need === "deny" ? "닫기" : "취소"));
    if (x && x.kind !== "cancel") {
      const u = x.usage || {}, left = u.resetsAt ? Math.max(0, Math.round((u.resetsAt * 1000 - Date.now()) / 3600e3)) : null, at = x.step ? `<small>${[x.step, x.model, (x.cli || "").replace(" CLI", ""), x.sec != null && `${x.sec}초`].filter(Boolean).map(esc).join(" · ")}</small>` : "";
      if (x.kind === "limit") return box("warn", "이 계정의 사용 한도를 다 썼습니다", `${left != null ? `${left < 1 ? "1시간 안에" : `${left}시간 뒤`} 초기화됩니다. ` : ""}코드에서 읽은 내용은 그대로 볼 수 있습니다.${at}`, B("other", "다른 AI 연결") + B("start", "다시 시도") + B("clear", "닫기"));
      if (x.kind === "login" || x.kind === "install") return box("warn", esc(x.text), `연결하면 바로 다시 채우기 시작합니다.${at}`, B("other", x.kind === "login" ? "다시 로그인" : "AI 연결") + B("clear", "닫기"));
      return box("warn", "AI 예시를 만들지 못해 코드 기반으로 보여줍니다", `${esc(x.text)}${[x.hint, x.old].filter(Boolean).map(t => ` ${esc(t)}`).join("")}${at}`, B("start", "다시 만들기") + B("clear", "닫기"));
    }
    if (d && V.ai) return `<div class="sx-aib made"><div><b><span class="ftag sx-ait">AI 추정</span>${esc(d.model)} 이 예시 값을 썼습니다</b><p>이벤트, 필드, 순서와 코드에 적힌 값은 그대로입니다. ${ago(d.made)}${M.meta.history?.head?.sha && !d.key.startsWith(M.meta.history.head.sha) ? ` · 커밋 ${esc(d.key.slice(0, 7))} 에서 만듦` : ""}${d.left ? ` · 값 ${d.left}개는 채우지 않음` : ""}</p></div><div class="xd-acts">${B("again", "다시 만들기")}${B("del", "삭제")}</div></div>`;
    return "";
  }
  const ago = (t) => { const d = new Date(t * 1000), p = (n) => String(n).padStart(2, "0"); return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`; };
  async function call(name, body) {
    const opt = { headers: { "X-LGS-Explain": TOKEN() } };
    if (body) Object.assign(opt, { method: "POST", body: JSON.stringify({ path: Q.get("path"), ...body }) }, { headers: { ...opt.headers, "Content-Type": "application/json" } });
    return fetch(`/api/sse/${name}${body ? "" : `?path=${encodeURIComponent(Q.get("path"))}`}`, opt).then(r => r.json()).catch(() => ({ error: "앱 서버에 연결하지 못했습니다" }));
  }
  const labelOf = (j) => { const c = BY.get(j.api)?.response.cases.find(x => x.id === j.case); return c ? nameOf(c) : j.label; };
  let timer = 0, seq = 0, keys = {};  // keys: job key -> which situation, so an ended one is shown where it belongs
  async function load() {
    if (!AI()) return;
    clearTimeout(timer);
    const id = ++seq, was = D.job?.mine ? D.job : null, j = await call("state");
    if (id !== seq) return;
    if (!j.error) {
      if (j.job?.mine) keys[j.job.key] = [j.job.api, j.job.case];
      Object.assign(D, j, { ended: Object.fromEntries(Object.entries(j.ended).filter(([k]) => keys[k]).map(([k, x]) => [keys[k].join("\n"), { ...x, key: k }])) });
    }
    if (was && !j.error && D.job?.key !== was.key) done(was);
    const sec = D.job && was?.key === D.job.key && was.step === D.job.step && !!was.fixing === !!D.job.fixing && was.model === D.job.model && el(".sx-aib.run .t");
    if (sec) sec.textContent = `${D.job.sec}초`; else paint();  // a repaint each second would drop what is selected
    if (D.job) timer = setTimeout(load, 1000);  // only while one is being made
  }
  function done(was) {
    const end = D.ended[`${was.api}\n${was.case}`], made = D.docs.some(d => d.key === was.key), here = S.tab === "entry" && V.api === was.api && S.sse && cur().id === was.case;
    if (end?.kind === "cancel" || (!end && !made)) return;
    if (made && here) V.ai = true;
    if (here) return;
    const title = end ? `${labelOf(was)} 상황의 AI 예시를 만들지 못했습니다` : `${labelOf(was)} 상황의 AI 예시를 만들었습니다`;
    toast(title);
    try { parent.lgsNotify?.log({ sec: "git", level: end ? "warn" : "info", title, text: "", acts: [["보기", `map:sse:${was.case}:${was.api}`]] }, Q.get("path")); } catch {}
  }
  async function start(opt = {}) {
    const c = cur(), api = V.api, key = `${api}\n${c.id}`;
    D.need = null; delete D.ended[key];
    const j = await call("start", { api, case: c.id, ...opt });
    if (j.need === "wait") toast(j.error);
    else if (j.need === "source") { D.need = { ...j, key }; if (D.src == null && chat()?.isPublic?.()) D.src = "on"; ask(j); }
    else if (j.need) { D.need = { ...j, key }; if (j.need !== "deny") connect(j, api, c.id); }
    else if (j.error) D.ended[key] = { kind: "fail", text: j.error };
    else { keys[j.key] = [api, c.id]; D.job = { key: j.key, api, case: c.id, label: nameOf(c), mine: true, step: 0, sec: 0, model: "" }; load(); return; }
    paint();
  }
  function connect(need, api, id) {
    chat()?.connectFor({ label: nameOf(cur()), say: { h: "예시를 채울 AI 를 연결하세요", then: "상황의 예시를 바로 채우기 시작합니다.", go: "연결하고 채우기", on: SRCQ[0], off: SRCQ[1] }, ask: need.source == null && !need.fixed,
      ready: (source) => { open(api, id); start({ confirm: true, ...(source == null ? {} : { source }) }); },
      cancel: () => { if (D.need) { D.need = null; paint(); } } });
  }
  function ask(n) {  // connected already: what goes out, once per repo (and once per Claude account)
    const who = n.provider === "codex" ? "ChatGPT" : "Claude", rd = (v, t, s) => `<label><input type="radio" name="sxsrc" value="${v}" ${D.src === v ? "checked" : ""}><span><b>${t}</b><small>${s}</small></span></label>`;
    dialog("AI 에 보낼 내용을 확인해 주세요", `<div class="sx-p"><p>${who} 계정${n.account ? ` <b>${esc(n.account)}</b>` : ""} 의 구독 사용량에서 차감됩니다.${n.source == null ? " 보낼 내용은 이 레포에서 한 번만 묻고, 채팅의 소스 읽기 설정과 같이 씁니다." : ""}</p>${
      n.source == null ? `<fieldset class="xd-src" aria-label="보낼 내용">${rd("on", ...SRCQ[0])}${rd("off", ...SRCQ[1])}</fieldset>`
        : `<p>${n.source ? "이 이벤트를 보내는 함수까지 보냅니다. .env·키 파일과 비밀 값, 환경변수 값은 뺍니다." : "이벤트와 필드만 보냅니다. 코드는 나가지 않습니다."}</p>`}</div>`,
      `<button class="btn" data-ai="nope">취소</button><button class="btn sx-pri" data-ai="askok" ${n.source == null && !D.src ? "disabled" : ""}>채우기</button>`, "sx-ask");
  }
  const ACT = {
    start: () => start(), cancel: async () => { await call("cancel", {}); load(); },
    askok: () => { const n = D.need; shut(); start({ confirm: true, ...(n?.source == null ? { source: D.src === "on" } : {}) }); },
    nope: () => { const n = D.need; shut(); D.need = null; if (n && !["source", "deny"].includes(n.need)) chat()?.connectFor(null); paint(); },
    clear: async () => { const k = `${V.api}\n${cur().id}`, x = D.ended[k]; delete D.ended[k]; paint(); if (x?.key) call("clear", { key: x.key }); },
    other: () => { const c = cur(), k = `${V.api}\n${c.id}`, x = D.ended[k]; delete D.ended[k]; if (x?.key) call("clear", { key: x.key }); D.need = { need: "provider", source: true, key: k }; connect(D.need, V.api, c.id); paint(); },
    again: () => sure("AI 예시를 다시 만들까요?", "새 예시가 완성되면 지금 예시를 바꿉니다. AI 사용량이 한 번 더 듭니다.", "다시 만들기", "againok"), againok: () => { shut(); start(); },
    del: () => sure("AI 예시를 삭제할까요?", "코드에서 읽은 내용은 그대로 남습니다. 다시 만들면 AI 사용량이 한 번 더 듭니다.", "삭제", "delok"),
    delok: async () => { const d = docOf(cur()); shut(); V.ai = false; if (d) await call("delete", { key: d.key }); await load(); toast("AI 예시를 삭제했습니다"); },
  };
  const sure = (h, p, ok, k) => dialog(h, `<div class="sx-p"><p>${p}</p></div>`, `<button class="btn" data-ai="nope">취소</button><button class="btn sx-pri" data-ai="${k}">${ok}</button>`, "sx-ask");

  // ---- the copied text. File paths, functions and conditions stay out unless they are ticked
  function text(c) {
    const ai = aiOn(c), doc = ai ? docOf(c) : null, fs = frames(c, ai), md = V.fmt === "doc", bul = md ? "- " : "· ", L = [], o = V.f, ti = V.title ?? (c.pub || c.name), cut = fs.some(f => f.cut), sent = fs.filter(f => !f.cut && (o.opt || !f.opt)), left = fs.filter(f => !f.cut && f.opt && !o.opt);
    const uniq = (a) => [...new Set(a)], nm = (a) => uniq(a.map(f => f.name)).join(", ");
    L.push(md ? `### SSE 응답 예시: ${ti}` : `[SSE 응답 예시] ${ti}`, "", `${bul}API: ${ep().routes[0]}`);
    if (doc) L.push(`${bul}상황: ${doc.sentence} (AI 추정)`);
    if (o.base) L.push(`${bul}기준: ${baseOf()} (${madeOn()})`);
    L.push(`${bul}값: ${ai ? "AI 예시 (코드에 없는 값은 AI 추정)" : "코드 기반"}`);
    if (o.cond && c.conds.length) L.push(`${bul}조건: ${c.conds.join(" 그리고 ")}`);
    L.push(""); if (md) L.push("```");
    let gap = false;
    fs.forEach(f => {
      if (o.node && !f.cut && f.n && sent.includes(f)) L.push(`(노드 ${nodesOn(f)})`);
      if (f.cut) { if (!gap) L.push("(오류 전까지 진행된 이벤트)", ""); gap = true; return; }
      if (!sent.includes(f)) return;
      if (f.unk) L.push(f.fill ? "(다음 이벤트는 내용 전체가 AI 추정)" : "(이벤트 1개: 내용을 코드로 확인 못함)", ...(f.fill ? [rawText(f)] : []), ""); else L.push(rawText(f), "");
    });
    if (L.at(-1) === "") L.pop(); if (md) L.push("```"); L.push("");
    const holes = uniq(sent.filter(f => !f.unk).flatMap(f => fieldsOf(f.ev).filter(x => x.v && !isFixed(x.v) && !(ai && f.fill)).map(x => `${f.name}.${x.name}`))), guess = uniq(sent.filter(f => !f.unk && f.fill).flatMap(f => fieldsOf(f.ev).filter(x => x.v && !isFixed(x.v)).map(x => `${f.name}.${x.name}`)));
    if (cut) L.push(`${bul}오류 전에 어떤 이벤트까지 나갈지는 매번 다릅니다.`);
    if (sent.some(escaped)) L.push(`${bul}영문이 아닌 글자는 \\uXXXX 형태로 나가서 그대로 적었습니다`);
    const rep = sent.filter(f => f.rep), opt = sent.filter(f => f.opt), par = sent.filter(f => f.par != null);
    if (rep.length) L.push(`${bul}${nm(rep)}: 여러 번 반복. 횟수는 매번 다름`);
    if (opt.length) L.push(`${bul}${nm(opt)}: 있을 때만 나감`);
    if (left.length) L.push(`${bul}있을 때만 나가는 이벤트는 뺐습니다: ${nm(left)}`);
    if (par.length) L.push(`${bul}${nm(par)} ${par.length}건: 순서가 바뀔 수 있음`);
    if (guess.length) L.push(`${bul}AI 추정 값: ${guess.join(", ")}`);
    if (holes.length) L.push(`${bul}예시 값: ${holes.join(", ")}`);
    if (sent.some(f => f.unk && !f.fill)) L.push(`${bul}내용을 코드로 확인 못한 이벤트가 있습니다`);
    if (resp().unknown?.length || resp().extra?.length || resp().partial) L.push(`${bul}이벤트가 더 있을 수 있습니다`);
    if (o.fields) {
      const by = new Map(); sent.filter(f => !f.unk).forEach(f => { const m = by.get(f.name) || by.set(f.name, { n: 0, f: new Map() }).get(f.name); m.n++; fieldsOf(f.ev).forEach(x => { if (!x.v) return; const y = m.f.get(x.name) || m.f.set(x.name, { t: new Set(), n: 0 }).get(x.name); const t = TYPE(x.v); if (t) y.t.add(t); if (!x.opt) y.n++; }); });
      const t = (y) => [...y.t].join(" 또는 ") || "타입 확인 못함";
      if (by.size) { L.push(""); if (md) { L.push("| 이벤트 | 필드 | 타입 | 여부 |", "|---|---|---|---|"); by.forEach((m, n) => m.f.forEach((y, k) => L.push(`| ${n} | ${k} | ${t(y).replace(/\|/g, "\\|")} | ${y.n >= m.n ? "항상" : "있을 때만"} |`))); }
        else { L.push("필드"); by.forEach((m, n) => m.f.size && L.push(`· ${n}: ${[...m.f].map(([k, y]) => `${k}(${t(y)}${y.n >= m.n ? "" : ", 있을 때만"})`).join(", ")}`)); } }
    }
    if (o.file) L.push("", "코드 위치", ...uniq(sent.map(f => `${bul}${f.name || "확인 못한 이벤트"}: ${f.site.join(":")}`)));
    return L.join("\n").trimEnd();
  }
  async function copy() {
    const c = cur(), t = text(c), ai = aiOn(c); let ok = true;
    try { await navigator.clipboard.writeText(t); } catch { ok = byHand(t); }
    shut(); toast(ok ? `${ai ? "AI 예시로" : "코드 기반으로"} 복사했습니다${V.f.file || V.f.cond || V.f.node ? "" : ". 파일, 조건, 노드 이름은 뺐습니다"}` : "복사하지 못했습니다");
  }
  function options() {
    const c = cur(), fr = frames(c, false), n = fr.filter(f => f.opt).length, ck = (k, t, d) => `<label class="sx-ck"><input type="checkbox" data-f="${k}"${V.f[k] ? " checked" : ""}><span>${t}</span>${d ? `<small>${d}</small>` : ""}</label>`;
    dialog("복사 옵션", `<div class="bd"><div class="op"><label class="t"><span class="l">상황 이름</span><input type="text" data-title value="${esc(V.title ?? (c.pub || c.name))}"></label>
      ${docOf(c) ? `<fieldset><legend class="l">값</legend><div class="seg"><button data-src="code" aria-pressed="${!V.ai}">코드 기반</button><button data-src="ai" aria-pressed="${V.ai}">AI 예시</button></div></fieldset>` : ""}
      <fieldset><legend class="l">형식</legend><div class="seg"><button data-fmt="msg" aria-pressed="${V.fmt === "msg"}">메신저</button><button data-fmt="doc" aria-pressed="${V.fmt === "doc"}">문서 (Markdown)</button></div></fieldset>
      <fieldset><legend class="l">같이 넣을 것</legend>${ck("fields", "필드 설명")}${n ? ck("opt", `있을 때만 나가는 이벤트 ${n}`) : ""}${ck("base", "기준 브랜치와 커밋")}</fieldset><fieldset><legend class="l">내부 정보</legend>${fr.some(f => f.n) ? ck("node", "노드 이름", "지도에 있는 노드 이름이 들어갑니다") : ""}${ck("cond", "조건 코드", "내부 변수 이름이 들어갑니다")}${ck("file", "파일 위치", "파일 경로와 줄 번호가 들어갑니다")}</fieldset></div><pre tabindex="0" aria-label="복사될 내용"></pre></div>`,
      `<span>복사될 내용을 그대로 보여줍니다.</span><button class="btn" data-sx="shut">닫기</button><button class="btn sx-pri" data-sx="copy">${icon("file")}복사</button>`, "copy");
    preview();
  }
  const preview = () => { const p = document.querySelector(".sx-dlg.copy pre"); if (p) p.textContent = text(cur()); };

  // ---- dialogs
  let back = null;
  const pill = (on) => { try { const p = parent !== window && parent.document.getElementById("cpill"); if (p) p.style.visibility = on ? "hidden" : ""; } catch {} };  // the app's chat button lies over this page
  function dialog(h, body, foot, cls) {
    const was = document.querySelector(".sx-dim"); if (!was) back = document.activeElement; was?.remove();
    const d = document.createElement("div"); d.className = "sx-dim";
    d.innerHTML = `<div class="sx-dlg ${cls}" role="dialog" aria-modal="true" aria-label="${esc(h)}"><header><h2>${esc(h)}</h2><button class="icon-btn" data-sx="shut" aria-label="닫기">${icon("x")}</button></header>${body}<footer>${foot}</footer></div>`;
    document.body.append(d); pill(true); (d.querySelector("footer .sx-pri:not([disabled])") || d.querySelector("footer .btn")).focus();
  }
  function shut() { const d = document.querySelector(".sx-dim"); if (!d) return; d.remove(); pill(false); const b = back; back = null; if (b?.isConnected) b.focus?.(); }

  // ---- drawing
  function view() {
    const e = ep(), r = resp(), c = cur(), root = $("#v-entry"), w = root.clientWidth, cls = `sx${w && w < 1080 ? " nar" : ""}${w && w < 700 ? " pho" : ""}`;
    if (!r.cases.length) { root.innerHTML = `<div class="${cls}">${top_(e)}<section class="panel" style="flex:1"><div class="scroll"><div class="sx-em"><h2>SSE 를 보내지만 이벤트를 코드로 확인하지 못했습니다</h2><p>보내는 내용이 이 레포의 코드에 없거나 실행해야 정해집니다.</p>${gaps()}</div></div></section></div>`; return; }
    if (V.optOf !== c.id) { V.optOf = c.id; V.f.opt = frames(c, false).filter(f => f.opt).length <= 12; }  // a long list of "only sometimes" is left out of the copy, and said so
    V.sit = c.id; if (V.ev >= c.fr.length) V.ev = 0;
    const cmp = V.tab === "cmp", n = r.cases.length, ai = aiOn(c), fs = frames(c), doc = ai ? docOf(c) : null, long = fs.length > 6, side_ = !cmp && !nar(), leg = (k, t) => `<span>${mk(k)}${t}</span>`;
    root.innerHTML = `<div class="${cls}">${top_(e, true)}
      <select class="sx-sel" aria-label="상황 선택">${GROUPS.map(([k, t]) => { const l = shown().filter(x => x.group === k); return l.length ? `<optgroup label="${t}">${l.map(x => `<option value="${x.id}"${x === c ? " selected" : ""}>${esc(fullOf(x))}</option>`).join("")}</optgroup>` : ""; }).join("")}</select>
      <div class="sx-g${cmp ? " one" : side_ ? "" : " nop"}">${cmp ? "" : `<section class="panel sx-pl" aria-label="상황"><div class="panel-h"><h2>상황</h2><span class="chip">${shown().length}</span></div>${n > 8 ? `<div class="sx-find">${icon("search")}<input type="search" data-q placeholder="이름, 조건, 타입" aria-label="상황 찾기" value="${esc(V.q)}"></div>` : ""}<div class="scroll sx-list">${listHtml()}</div></section>`}
      <section class="panel sx-pm"><div class="sx-mh"><div class="a"><h2${!cmp && c.by === "cond" ? ` class="cx"` : ""}>${cmp ? "상황 비교" : esc(nameOf(c))}</h2>${cmp ? "" : `<span class="chip">이벤트 ${fs.length}</span>`}<span class="sp"></span>${aiHead(c)}<div class="seg" role="group" aria-label="보기 방식">${[["raw", "원문"], ["read", "요약"], ...(shown().length > 1 ? [["cmp", "상황 비교"]] : [])].map(([k, t]) => `<button data-tab="${k}" aria-pressed="${V.tab === k}">${t}</button>`).join("")}</div></div>
        ${cmp ? "" : `${doc ? `<p class="say">${esc(doc.sentence)} <span class="ftag sx-ait">AI 추정</span></p>` : ""}${aiBox(c)}${info(c)}${long ? strip(c) + filters(c) : ""}`}</div>
        ${cmp ? `<div class="sx-cm">${compare(c)}</div>` : `<div class="sx-main ${V.tab}">${stream(c)}${gaps()}</div>`}
        <div class="sx-ft">${leg("always", "항상")}${leg("opt", "있을 때만")}${leg("rep", "반복")}${cmp || fs.some(f => f.cut) ? leg("cut", "오류 전까지 나갈 수 있음") : ""}${cmp ? "" : `<span><span class="sx-x">점선 글자</span>예시 값</span>${ai ? `<span><span class="sx-ai">보라색 글자</span>AI 추정</span>` : ""}${V.tab === "raw" && fs.some(escaped) ? `<span>영문이 아닌 글자는 <code>\\uXXXX</code> 로 나감. 요약에서 풀어서 보여줌</span>` : ""}${long && c.fr.some(f => f.w) ? `<span class="end"><button class="btn sm" data-all="1">모두 펼치기</button><button class="btn sm" data-all="0">모두 접기</button></span>` : ""}`}</div></section>
      ${side_ ? `<section class="panel sx-ps" aria-label="이벤트 필드"><div class="panel-h"><h2>이벤트 필드</h2></div><div class="sx-side sx-fp">${side(fs[V.ev] || fs[0])}</div></section>` : ""}</div></div>`;
  }
  function top_(e, copy) {
    const [m, p] = epRoute(e.routes[0]);
    return `<div class="sx-top"><button class="bk" data-sx="back">${icon("back")}Entry points</button>${m ? epVerb(m) : ""}<h1>${epPath(p)}</h1><span class="m">SSE 응답 · 기준 <code>${esc(baseOf())}</code>${SRC ? "" : " 내 작업 폴더"}</span><span class="sp"></span>${API_BY.has(V.api) ? `<button class="btn" data-api="${esc(V.api)}">${icon("entry")}요청 정보</button>` : ""}${copy ? `<span class="sx-split"><button class="btn sx-pri" data-sx="copy">${icon("file")}이 상황 복사</button><button class="btn sx-pri" data-sx="opts" aria-label="복사 옵션" title="복사 옵션">${icon("chev")}</button></span>` : ""}</div>`;
  }
  const KEPT = [".sx-list", ".sx-main", ".sx-side", ".sx", ".sx-cm"], FOCUS = ["ev", "sit", "tab", "src", "ai", "hide", "sx", "q", "i", "sec", "type", "who", "gate", "off", "always", "allt", "all", "cut", "cp"];
  function paint() {  // keeps where the lists are scrolled to and what has the focus
    if (S.tab !== "entry" || !S.sse || !ep()) return;
    const y = KEPT.map(s => el(s)?.scrollTop || 0), a = document.activeElement, at = a?.closest?.("#v-entry") ? FOCUS.filter(k => a.dataset[k] !== undefined).map(k => `[data-${k}="${CSS.escape(a.dataset[k])}"]`)[0] : null, sel = a?.selectionStart;
    view(); KEPT.forEach((s, i) => { const x = el(s); if (x) x.scrollTop = y[i]; });
    if (at) { const n = el(at); n?.focus({ preventScroll: true }); if (n?.matches("input") && sel != null) n.setSelectionRange(sel, sel); }
    sync(); hashNow();
  }
  function pick(id, keep) {  // keep: an event type to stay on
    const c = resp().cases.find(x => x.id === id); if (!c) return;
    const i = keep ? c.fr.findIndex(f => f.e != null && resp().events[f.e].name === keep) : -1;
    const cut = frames(c, false).findLastIndex(f => f.cut), first = cut < c.fr.length - 1 ? cut + 1 : 0;  // the first event after an error, not one that may have gone out before it
    Object.assign(V, { sit: id, title: null, cut: false, type: null, who: null, always: false, exp: new Set(i >= 0 ? [i] : []), ev: i >= 0 ? i : first });
    if (V.tab === "cmp") V.tab = "raw";
    if (i >= 0) { goEv(i); return; }
    paint(); [".sx-main", ".sx"].forEach(s => { if (el(s)) el(s).scrollTop = 0; }); sync();
  }
  const reset = (api) => Object.assign(V, { api, sit: null, q: "", tab: "raw", ev: 0, open: new Set(), exp: new Set(), sec: new Map(), gate: new Set(), type: null, who: null, always: false, cut: false, allt: false, off: true });
  function open(api, id) {
    if (!BY.has(api)) return;
    if (V.api !== api) reset(api);
    go({ tab: "entry", sse: api });
    const c = resp().cases.find(x => x.id === (id || V.sit)) || shown()[0]; if (c) pick(c.id);
  }
  async function copyOne(i) {
    const t = rawText(frames(cur())[i]); let ok = true;
    try { await navigator.clipboard.writeText(t); } catch { ok = byHand(t); }
    toast(ok ? "이 이벤트의 원문을 복사했습니다" : "복사하지 못했습니다");
  }
  function byHand(t) { const a = document.createElement("textarea"); a.value = t; document.body.append(a); a.select(); const ok = document.execCommand("copy"); a.remove(); return ok; }
  const flip = (s, k) => s.has(k) ? s.delete(k) : s.add(k);
  document.addEventListener("click", (e) => {
    const q = (s) => e.target.closest?.(s); let x;
    if ((x = q("[data-sse]"))) { e.stopImmediatePropagation(); open(x.dataset.sse); return; }
    if (e.target.classList?.contains("sx-dim")) { D.need?.need === "source" ? ACT.nope() : shut(); return; }
    if (!q(".sx, .sx-dim")) return;
    if ((x = q("[data-sx]"))) ({ back: () => go({ tab: "entry", sse: null }), copy, opts: options, shut: () => D.need?.need === "source" ? ACT.nope() : shut() })[x.dataset.sx]();
    else if ((x = q("[data-ai]"))) ACT[x.dataset.ai]();
    else if ((x = q("[data-src]"))) { V.ai = x.dataset.src === "ai"; paint(); if (q(".sx-dim")) options(); }
    else if ((x = q("[data-fmt]"))) { V.fmt = x.dataset.fmt; options(); }
    else if (q(".sx-dim")) return;
    else if ((x = q("[data-hide]"))) { const c = resp().cases.find(k => k.id === x.dataset.hide); if (shown().length < 2) { toast("상황이 하나만 남아 숨길 수 없습니다"); return; } setHidden(c.id, true); if (V.sit === c.id) V.sit = shown()[0].id; toast("숨겼습니다. 목록 아래 '숨긴 상황'에서 되돌립니다"); paint(); }
    else if ((x = q("[data-show]"))) { setHidden(x.dataset.show, false); paint(); }
    else if ((x = q("[data-sit]"))) pick(x.dataset.sit, x.dataset.keep);
    else if ((x = q("[data-tab]"))) { V.tab = x.dataset.tab; V.exp.clear(); paint(); if (el(".sx-main")) el(".sx-main").scrollTop = 0; sync(); }
    else if (q("[data-off]")) { V.off = q("[data-off]").getAttribute("aria-expanded") !== "true"; paint(); }
    else if ((x = q("[data-gate]"))) { flip(V.gate, x.dataset.gate); paint(); }
    else if ((x = q("[data-cp]"))) copyOne(+x.dataset.cp);
    else if ((x = q("[data-node]"))) go({ tab: "map", graph: resp().graph, node: x.dataset.node });
    else if ((x = q("[data-type]"))) { V.type = V.type === x.dataset.type ? null : x.dataset.type; paint(); }
    else if ((x = q("[data-who]"))) { V.who = V.who === x.dataset.who ? null : x.dataset.who; paint(); }
    else if (q("[data-always]")) { V.always = !V.always; paint(); }
    else if (q("[data-allt]")) { V.allt = !V.allt; paint(); }
    else if (q("[data-cut]")) { V.cut = !V.cut; paint(); }
    else if ((x = q("[data-all]"))) { const on = x.dataset.all === "1"; sections(cur()).forEach(s => V.sec.set(secKey(s), !on)); V.cut = on; if (!on) V.exp.clear(); paint(); }
    else if ((x = q("[data-sec]"))) { const c = cur(), s = sections(c).find(s => s.key === x.dataset.sec); V.sec.set(secKey(s), !shut_(s, c)); paint(); }
    else if ((x = q("[data-i]"))) goEv(+x.dataset.i);
    else if (q(".fcode, .ep-src, summary, a, input, .sx-op, .sx-fp")) return;
    else if ((x = q("[data-ev], [data-evr]"))) {
      if (x.dataset.ev === undefined && !getSelection().isCollapsed) return;  // the end of a drag, not a click
      const i = +(x.dataset.ev ?? x.dataset.evr); V.ev = i; flip(V.exp, i); paint(); el(`.sx-main [data-ev="${i}"]`)?.focus({ preventScroll: true });
    }
  }, true);
  document.addEventListener("scroll", (e) => { if (e.target.matches?.(".sx-main, .sx")) sync(); }, true);
  let wide = 0; addEventListener("resize", () => { const w = $("#v-entry").clientWidth; if (w && w !== wide && S.tab === "entry" && S.sse && el(".sx")) { wide = w; paint(); } });
  document.addEventListener("toggle", (e) => { const k = e.target.matches?.(".sx-hid") ? "hid" : e.target.matches?.(".sx-gap") ? "gap" : e.target.matches?.(".sx-why") ? "why" : e.target.matches?.(".sx-df") ? "df" : null; if (k) V.open[e.target.open ? "add" : "delete"](k); }, true);
  document.addEventListener("change", (e) => {
    const t = e.target;
    if (t.matches(".sx-sel")) pick(t.value); else if (t.dataset?.f && t.closest(".sx-dlg")) { V.f[t.dataset.f] = t.checked; preview(); }
    else if (t.name === "sxsrc") { D.src = t.value; const b = document.querySelector('.sx-dlg [data-ai="askok"]'); if (b) b.disabled = false; }
  });
  document.addEventListener("input", (e) => { if (e.target.dataset?.title !== undefined && e.target.closest(".sx-dlg")) { V.title = e.target.value; preview(); } else if (e.target.dataset?.q !== undefined && e.target.closest(".sx")) { V.q = e.target.value; el(".sx-list").innerHTML = listHtml(); } });
  addEventListener("keydown", (e) => {  // before the map's own keys
    const at = e.target.dataset?.i, to = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
    if (at !== undefined && to && e.target.closest(".sx-map")) { const i = +at + to; if (i >= 0 && i < cur().fr.length) { e.preventDefault(); goEv(i); el(`[data-i="${i}"]`)?.focus({ preventScroll: true }); } return; }
    const d = document.querySelector(".sx-dim"); if (!d) return;
    if (e.key === "Escape") { e.preventDefault(); e.stopImmediatePropagation(); D.need?.need === "source" ? ACT.nope() : shut(); return; }
    if (e.key !== "Tab") return;
    const f = [...d.querySelectorAll("button:not([disabled]), input, pre[tabindex]")], i = f.indexOf(document.activeElement);
    if (e.shiftKey ? i <= 0 : i === f.length - 1) { e.preventDefault(); f.at(e.shiftKey ? -1 : 0).focus(); }
  }, true);
  addEventListener("DOMContentLoaded", () => load());  // the token comes after this script
  return { BY, has, cell, server, open, view: () => { if (V.api !== S.sse) reset(S.sse); view(); sync(); }, sit: () => V.sit, set: (id) => { V.sit = id; }, text: () => text(cur()), raw: (i, hole) => lines(frames(cur())[i]).map(([p, t]) => p + (hole == null ? plain(t) : t.map(([x, k]) => k === "x" ? hole : x).join(""))).join("\n"), paint, V, D };
})();
window.lgsSse = SSE;
