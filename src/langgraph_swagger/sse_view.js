/* ---------- Entry points › SSE 응답: what an API streams, one situation (one ending) at a time ----------
   Everything here was read from the code (sse.py, entrypoints[].response): a value the code fixes is plain text, one it
   does not fix is a made-up example (dotted), and what it does not show is said to be unknown.
   AI 예시 (app only, on a click): values written by the user's own AI (sse_fill.py) are put into this page's own copy of the
   events by their place, so they cannot add, drop or change one. They always carry "AI 추정", also in the copied text. */
const SSE = (() => {
  const Q = new URLSearchParams(location.search), OFF = !!TR || !!Q.get("embed");
  const BY = new Map(OFF ? [] : M.entrypoints.filter(e => e.response).map(e => [apiKey(e), e]));
  const GROUPS = [["end", "끝까지 진행"], ["ask", "사용자 응답 대기"], ["stop", "중간에 종료"], ["error", "오류"]];
  const V = { api: null, sit: null, tab: "raw", ev: 0, ai: false, q: "", fmt: "msg", f: { fields: true, base: true, opt: true, cond: false, file: false }, title: null, open: new Set() };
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

  // ---- values -> the text that goes out. A part is [text, "" | "x" example | "ai" | "more" unknown rest]
  const pyJson = (v, o) => {  // json.dumps of a plain value, with the options the code gives it; \uXXXX is said (escaped), not written out
    const s = o.k ? [",", ":"] : o.sep || [", ", ": "], str = (t) => JSON.stringify(t);
    const w = (x) => typeof x === "string" ? str(x) : Array.isArray(x) ? `[${x.map(w).join(s[0])}]` : x && typeof x === "object" ? `{${Object.entries(x).map(([k, y]) => str(k) + s[1] + w(y)).join(s[0])}}` : JSON.stringify(x ?? null);
    return w(v);
  };
  const pyStr = (v) => typeof v === "string" ? v : v === true ? "True" : v === false ? "False" : v == null ? "None" : typeof v === "object" ? pyJson(v, {}) : String(v);
  function put(v, at, fill, js, out, d = 0) {  // js: null = as text, else the JSON options of what it is in; js.q = inside a JSON string
    const say = (t, k = "") => out.push([t, k]);
    const val = (x, k) => say(!js ? pyStr(x) : js.q ? pyJson(pyStr(x), js).slice(1, -1) : pyJson(x, js), k);
    if ("c" in v) { v.p && js && !js.q ? say(v.p) : val(v.c); return; }
    if ("x" in v) { const ai = fill && at in fill; val(ai ? fill[at] : v.x, ai ? "ai" : "x"); return; }
    if ("j" in v) { if (js) { const t = []; put(v.j, at, fill, v, t); t.forEach(([s, k]) => say(pyJson(s, js).slice(1, -1), k)); } else put(v.j, at, fill, v, out); return; }
    if ("r" in v) { put(v.r[0], at, fill, js, out, d); return; }
    if ("s" in v) {
      const q = js && !js.q; if (q) say('"');
      v.s.forEach((x, i) => put(x, `${at}#${i}`, fill, js ? { ...js, q: 1 } : null, out, d));
      if (q) say('"'); return;
    }
    const o = js && !js.q ? js : {}, [c, k] = o.k ? [",", ":"] : o.sep || [", ", ": "];
    const nl = o.n ? "\n" + "  ".repeat(d + 1) : "", sep = o.n ? c.trimEnd() + nl : c, list = "l" in v ? v.l.map((x, i) => [null, x, `${at}[${i}]`]) : v.o.map(([n, x]) => [n, x, `${at}.${n}`]);
    say(("l" in v ? "[" : "{") + (list.length ? nl : ""));
    list.forEach(([n, x, p], i) => { if (i) say(sep); if (n != null) say(pyJson(n, o) + k); put(x, p, fill, o, out, d + 1); });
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
  const mark = ([t, k]) => k ? `<span class="sx-${k}"${k === "ai" ? ` title="AI 추정"` : k === "x" ? ` title="예시 값"` : ` title="코드로 확인 못한 필드가 더 있을 수 있음"`}>${esc(t)}</span>` : esc(t);
  const rawHtml = (f) => lines(f).map(([p, t, k]) => (p ? `<span class="sxk">${p}</span>` : "") + (k === "event" ? `<span class="sxn">${t.map(mark).join("")}</span>` : t.map(mark).join(""))).join("\n");
  const escaped = (f) => !!f.ev && JSON.stringify(f.ev.f).includes('"a":true') && /[^\x00-\x7f]/.test(rawText(f));  // json.dumps without ensure_ascii=False
  const rawText = (f) => lines(f).map(([p, t]) => p + plain(t)).join("\n");

  // ---- fields of an event: the keys of its JSON (two levels), or the text itself
  const TYPE = (v) => "x" in v ? v.t : "c" in v ? (v.c === null ? "null" : typeof v.c === "string" ? "str" : typeof v.c === "boolean" ? "bool" : Number.isInteger(v.c) && !v.p ? "int" : "float") : "o" in v ? "object" : "l" in v ? "list" : "r" in v ? [...new Set(v.r.map(TYPE))].filter(Boolean).join(" | ") || null : "str";
  function fieldsOf(ev) {
    const out = [], keys = (v, name, at, opt, d) => {
      const o = "r" in v ? null : "o" in v ? v : null;
      if (o && d < 2) { o.o.forEach(([k, x, p]) => keys(x, name ? `${name}.${k}` : k, `${at}.${k}`, opt || !!p, d + 1)); if (o.m) out.push({ name: name ? `${name}.…` : "…", at, v: null, opt: false }); if (o.o.length || o.m) return; }
      out.push({ name: name || "data", at, v, opt });
    };
    ev.f.forEach(([k, v]) => { if (k === "event") return; if (k === "data" || k === "raw") { const i = Array.isArray(v.s) ? v.s.findIndex(x => "j" in x) : -1, one = i >= 0 && v.s.filter(x => "j" in x).length === 1; keys(one ? v.s[i].j : "j" in v ? v.j : v, "", one ? `${k}#${i}` : k, false, 0); } else out.push({ name: k, at: k, v, opt: false }); });
    return out;
  }
  const isFixed = (v) => v && !JSON.stringify(v, (k, x) => x && typeof x === "object" && !Array.isArray(x) && "x" in x && "t" in x ? { open: 1 } : x).includes('"open":1');
  const show = (x, fill) => x.v ? parts("o" in x.v || "l" in x.v ? { j: x.v, a: false } : x.v, x.at, fill) : [["코드로 확인 못한 필드가 더 있을 수 있음", "more"]];

  // ---- what the list of routes shows
  function cell(e) {
    const r = e.response, k = apiKey(e);
    if (!r) return e.request?.stream ? `<span class="muted">확인 못함</span>` : `<span class="muted">—</span>`;
    let n; { const at = V.api; V.api = k; n = shown().length; V.api = at; }
    return `<button class="sx-lk" data-sse="${esc(k)}" title="이 API 가 보내는 SSE 이벤트를 상황별로 보기">${icon("tokens")}${r.cases.length ? `SSE 상황 ${n}` : "SSE 확인 못함"}</button>`;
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
  function tags(f, cut) {
    const t = [];
    if (f.unk && !f.fill) t.push(`<span class="ftag warn">코드로 확인 못함</span>`);
    if (f.fill) t.push(`<span class="ftag sx-ait">AI 추정</span>`);
    if (!cut && f.rep) t.push(`<span class="ftag b">반복</span>`);
    if (!cut && f.opt) t.push(`<span class="ftag sx-op"${f.left?.length ? ` title="${esc(f.left.join(" and "))}"` : ""}>있을 때만</span>`);
    return t.join("");
  }
  function frame(f, cut) {
    const on = f.i === V.ev, read = V.tab === "read" && !f.unk && f.ev.f.some(x => x[0] !== "raw");
    const body = read ? `<div class="rd"><b>${esc(f.name)}</b><dl>${fieldsOf(f.ev).map(x => `<dt>${esc(x.name)}</dt><dd>${show(x, f.fill).map(mark).join("")}${x.opt ? ` <span class="ftag sx-op">있을 때만</span>` : ""}</dd>`).join("")}</dl></div>` : `<pre>${rawHtml(f)}</pre>`;
    return `<div class="sx-fr${on ? " on" : ""}${f.unk ? " sx-unk" : ""}"><button class="sx-pick" data-ev="${f.i}" aria-pressed="${on}" aria-label="${esc(f.unk ? "내용을 확인 못한 이벤트" : f.name)} 이벤트 ${f.i + 1} 필드 보기"></button>${body}<div class="sx-tg">${tags(f, cut)}${cbtn(f.site)}</div></div>`;
  }
  const RUN = 5;  // more optional events in a row than this fold
  function stream(c) {
    const fs = frames(c), out = [];
    for (let i = 0; i < fs.length;) {
      let j = i + 1; const f = fs[i], same = (g) => f.cut ? g.cut : f.par != null ? g.par === f.par && !g.cut : false;
      while (j < fs.length && same(fs[j])) j++;
      const run = fs.slice(i, j), h = fold(run, `g${i}`, f.cut);
      if (f.cut) out.push(`<div class="sx-grp"><p>${icon("skip")}오류 전까지 나갈 수 있는 이벤트. 어디서 끊길지는 코드로 확인 못함</p>${h}</div>`);
      else if (run.length > 1) out.push(`<div class="sx-grp"><p>${icon("route")}동시에 실행되는 노드. 순서는 매번 바뀔 수 있음</p>${h}</div>`);
      else {  // a long stretch of events that go out only sometimes
        while (f.opt && j < fs.length && fs[j].opt && !fs[j].cut && fs[j].par == null) j++;
        out.push(fold(fs.slice(i, j), `o${i}`, false));
      }
      i = j;
    }
    return out.join("");
  }
  function fold(run, id, cut) {
    if (run.length <= RUN + 2 || V.open.has(id) || run.slice(RUN).some(f => f.i === V.ev)) return run.map(f => frame(f, cut)).join("");
    return run.slice(0, RUN).map(f => frame(f, cut)).join("") + `<button class="btn sm sx-more" data-open="${id}">${cut ? "" : "있을 때만 나가는 "}이벤트 ${run.length - RUN}개 더 보기</button>`;
  }
  function cond(c) {
    const r = resp(), doc = aiOn(c) ? docOf(c) : null;
    return `<dl class="sx-cond">${doc ? `<dt>설명</dt><dd class="sx-say">${esc(doc.sentence)} <span class="ftag sx-ait">AI 추정</span></dd>` : ""}<dt>조건</dt><dd>${c.conds.length ? c.conds.map(x => `<code>${esc(x)}</code>`).join(`<span class="and">그리고</span>`) : `<span class="muted">조건 없음</span>`}${c.notes.map(n => `<span class="and">·</span><code>${esc(n)}</code>`).join("")} <span class="sx-ws">${c.where.slice(0, 4).map(a => cbtn(a)).join("")}</span></dd>
      <dt>응답 헤더</dt><dd><code>content-type: ${esc(r.type)}</code>${r.headers.map(([k, v]) => `<span class="and">·</span><code>${esc(k)}: ${esc(v)}</code>`).join("")}${r.more_headers ? `<span class="and">·</span><span class="muted">더 있을 수 있음</span>` : ""}</dd></dl>`;
  }
  function gaps() {  // what the reading did not see, or saw without a place in the order
    const r = resp(), x = r.extra || [], u = r.unknown || [];
    if (!x.length && !u.length && !r.partial) return "";
    return `<details class="sx-gap"${V.open.has("gap") ? " open" : ""}><summary>${icon("warn")}<b>이벤트가 더 있을 수 있음</b><span>${[x.length && `순서를 확인 못한 이벤트 ${x.length}`, u.length && `내용을 확인 못한 곳 ${u.length}`, r.partial && "코드가 커서 끝까지 읽지 못함"].filter(Boolean).join(" · ")}</span></summary>
      ${x.map(e => `<div class="sx-row"><pre>${rawHtml({ ev: e })}</pre>${cbtn(e.site, true)}</div>`).join("")}${u.map(([f, l, t]) => `<div class="sx-row"><code>${esc(t || "보내는 내용을 확인 못함")}</code>${cbtn([f, l], true)}</div>`).join("")}</details>`;
  }
  function side(c) {
    const fs = frames(c), f = fs[V.ev] || fs[0]; if (!f) return "";
    if (f.unk) return `<div class="sx-fp"><h3>코드로 확인 못함</h3><p>여기에서 이벤트가 나가는 것은 확인했습니다. 내용은 이 레포의 코드에 없거나 실행해야 정해집니다.${f.fill ? " 왼쪽의 내용은 AI 가 추정했습니다." : ""}</p><h3>보내는 코드</h3><div class="sx-cs">${cbtn(f.site, true)}</div></div>`;
    const evs = [...resp().events, ...(resp().extra || [])].filter(e => e.name === f.ev.name), cs = shown().filter(k => k.fr.some(x => x.e != null && resp().events[x.e].name === f.ev.name)), by = new Map();
    evs.forEach(e => { const seen = new Set(); fieldsOf(e).forEach(x => { const o = by.get(x.name) || by.set(x.name, { n: 0, t: new Set(), v: new Set(), open: false, nul: false, more: !x.v }).get(x.name);
      if (!seen.has(x.name) && !x.opt) o.n++; seen.add(x.name); if (!x.v) return;
      const all = "r" in x.v ? x.v.r : [x.v]; o.nul ||= !!x.v.z; all.forEach(y => { const t = TYPE(y); if (t) o.t.add(t); if (isFixed(y)) o.v.add(plain(parts("o" in y || "l" in y || typeof y.c === "string" ? { j: y, a: false } : y, "", null))); else o.open = true; }); }); });
    const cut = f.cut, sites = [...new Map(evs.map(e => [e.site.join(":"), e.site])).values()], vals = (o) => { const l = [...o.v]; return l.slice(0, 6).map(v => `<code>${esc(v)}</code>`).join("<br>") + (l.length > 6 ? `<br><span class="muted">외 ${l.length - 6}개</span>` : ""); };
    return `<div class="sx-fp"><div class="nm">${esc(f.name)}</div>${!cut && f.opt && f.left?.length ? `<p>조건 ${f.left.map(x => `<code>${esc(x)}</code>`).join(" 그리고 ")}</p>` : ""}${f.rep && !cut ? `<p>여러 번 나갑니다. 횟수는 실행할 때 정해집니다.</p>` : ""}
      <h3>필드 ${[...by.values()].filter(o => !o.more).length}</h3><table class="sx-ft"><tbody>${[...by].map(([n, o]) => o.more ? `<tr><td colspan="2"><span class="muted">필드가 더 있을 수 있음. 코드로 확인 못함</span></td></tr>` : `<tr><td><b>${esc(n)}</b><i>${esc([...o.t, ...(o.nul ? ["null"] : [])].join(" | ") || "타입 확인 못함")}</i></td><td><span class="ftag ${o.n === evs.length ? "sx-al" : "sx-op"}">${o.n === evs.length ? "항상" : "있을 때만"}</span>${o.v.size ? `<br>${vals(o)}` : ""}${o.open ? `<br><span class="muted">실행할 때 정해짐</span>` : ""}</td></tr>`).join("")}</tbody></table>
      <h3>이 이벤트가 나가는 상황 ${cs.length}</h3><div class="sx-in">${cs.slice(0, 12).map(k => `<button data-sit="${k.id}" data-keep="${esc(f.ev.name)}" aria-current="${k === c}">${esc(nameOf(k))}</button>`).join("")}${cs.length > 12 ? `<span class="muted">외 ${cs.length - 12}개</span>` : ""}</div>
      <h3>보내는 코드 ${sites.length}</h3><div class="sx-cs">${folded(sites.map(a => cbtn(a, true)), 6)}</div></div>`;
  }
  const names = (c) => [...new Set(c.fr.filter(f => f.e != null).map(f => resp().events[f.e].name || "(이름 없음)"))];
  function matrix(c) {
    const cs = shown(), types = [...new Set(cs.flatMap(names))];
    const count = (k, t) => { const fs = frames(k, false).filter(f => f.e != null && (resp().events[f.e].name || "(이름 없음)") === t); if (!fs.length) return `<span class="no" aria-label="없음">—</span>`; const s = fs.filter(f => !f.cut); return !s.length ? "나갈 수 있음" : s.some(f => f.rep) ? "반복" : s.every(f => f.opt) ? "있을 때만" : s.length > 1 ? `${s.length}번` : "1번"; };
    const last = lastName, ends = new Set(cs.map(last)), vals = new Map();
    cs.forEach(k => frames(k, false).forEach(f => { const e = f.e == null || f.cut ? null : resp().events[f.e]; if (!e || !ends.has(e.name)) return;
      fieldsOf(e).forEach(x => { if (!x.v || !isFixed(x.v)) return; const o = vals.get(`${e.name}.${x.name}`) || vals.set(`${e.name}.${x.name}`, new Map()).get(`${e.name}.${x.name}`), t = plain(show(x, null)); (o.get(t) || o.set(t, new Set()).get(t)).add(k); }); }));
    const diff = [...vals].filter(([, o]) => o.size > 1), th = (k) => `<th class="${k === c ? "cur" : ""}" scope="col"><button class="hb" data-sit="${k.id}">${esc(nameOf(k))}</button></th>`, td = (k, h) => `<td class="${k === c ? "cur" : ""}">${h}</td>`;
    return `<div class="sx-mxw"><table class="sx-mx" style="min-width:${150 + cs.length * 108}px"><thead><tr><th scope="col">이벤트</th>${cs.map(th).join("")}</tr></thead><tbody>${types.map(t => `<tr><th scope="row">${esc(t)}</th>${cs.map(k => td(k, count(k, t))).join("")}</tr>`).join("")}<tr><th scope="row" class="b">마지막</th>${cs.map(k => td(k, `<code>${esc(last(k))}</code>`)).join("")}</tr></tbody></table></div>
      ${diff.length ? `<div class="sx-df"><h3>상황마다 값이 달라지는 필드</h3><table><tbody>${diff.map(([n, o]) => `<tr><td>${esc(n)}</td><td>${[...o].map(([v, ks]) => `<code>${esc(v)}</code> <span class="muted">${[...ks].slice(0, 6).map(k => esc(nameOf(k))).join(" / ")}${ks.size > 6 ? ` 외 ${ks.size - 6}` : ""}</span>`).join("<br>")}</td></tr>`).join("")}</tbody></table></div>` : ""}`;
  }
  const lastName = (c) => { const f = c.fr.at(-1); return !f || f.e == null ? "확인 못함" : f.rep || f.opt || f.cut ? "매번 다름" : resp().events[f.e].name || "(이름 없음)"; };
  function item(c, off) {
    const sub = c.by === "cond" ? c.conds.slice(1, 2) : c.conds.slice(0, 1);
    return `<div class="sx-it${off ? " off" : ""}"${c === cur() ? ` aria-current="true"` : ""}><button class="sx-go" data-sit="${c.id}"><b${c.by === "cond" ? ` class="mono"` : ""}>${esc(nameOf(c))}</b>${sub.map(x => `<code>${esc(x)}</code>`).join("")}<span class="e">마지막 이벤트 ${esc(lastName(c))}${docOf(c) ? ` · AI 예시 있음` : ""}</span></button>${off ? `<button class="btn sm" data-show="${c.id}">복원</button>` : resp().cases.length > 1 ? `<button class="icon-btn sx-hide" data-hide="${c.id}" title="숨기기 (이 컴퓨터에서만)" aria-label="${esc(nameOf(c))} 숨기기">${icon("x")}</button>` : ""}</div>`;
  }
  function listHtml() {
    const q = V.q.trim().toLowerCase(), hit = (c) => !q || [nameOf(c), ...c.conds, ...names(c)].join("\n").toLowerCase().includes(q), cs = shown().filter(hit), hid = hidden().filter(hit);
    return (cs.length ? GROUPS.map(([k, t]) => { const l = cs.filter(c => c.group === k); return l.length ? `<h3>${t} <span class="num">${l.length}</span></h3>${l.map(c => item(c)).join("")}` : ""; }).join("") : `<p class="muted sx-no">찾는 상황이 없습니다.</p>`)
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
    paint();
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
      if (f.cut) { if (!gap) L.push("(오류 전까지 진행된 이벤트)", ""); gap = true; return; }
      if (!sent.includes(f)) return;
      if (f.unk) L.push(f.fill ? "(다음 이벤트는 내용 전체가 AI 추정)" : "(이벤트 1개: 내용을 코드로 확인 못함)", ...(f.fill ? [rawText(f)] : []), ""); else L.push(rawText(f), "");
    });
    if (L.at(-1) === "") L.pop(); if (md) L.push("```"); L.push("");
    const holes = uniq(sent.filter(f => !f.unk).flatMap(f => fieldsOf(f.ev).filter(x => x.v && !isFixed(x.v) && !(ai && f.fill)).map(x => `${f.name}.${x.name}`))), guess = uniq(sent.filter(f => !f.unk && f.fill).flatMap(f => fieldsOf(f.ev).filter(x => x.v && !isFixed(x.v)).map(x => `${f.name}.${x.name}`)));
    if (cut) L.push(`${bul}오류 전에 어떤 이벤트까지 나갈지는 매번 다릅니다.`);
    if (sent.some(escaped)) L.push(`${bul}영문이 아닌 글자는 \\uXXXX 형태로 나갑니다. 여기에는 풀어서 적었습니다`);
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
    try { await navigator.clipboard.writeText(t); } catch { const a = document.createElement("textarea"); a.value = t; document.body.append(a); a.select(); ok = document.execCommand("copy"); a.remove(); }
    shut(); toast(ok ? `${ai ? "AI 예시로" : "코드 기반으로"} 복사했습니다${V.f.file || V.f.cond ? "" : ". 파일 이름과 조건은 뺐습니다"}` : "복사하지 못했습니다");
  }
  function options() {
    const c = cur(), n = frames(c, false).filter(f => f.opt).length, ck = (k, t, d) => `<label class="sx-ck"><input type="checkbox" data-f="${k}"${V.f[k] ? " checked" : ""}><span>${t}</span>${d ? `<small>${d}</small>` : ""}</label>`;
    dialog("복사 옵션", `<div class="bd"><div class="op"><label class="t"><span class="l">상황 이름</span><input type="text" data-title value="${esc(V.title ?? (c.pub || c.name))}"></label>
      ${docOf(c) ? `<fieldset><legend class="l">값</legend><div class="seg"><button data-src="code" aria-pressed="${!V.ai}">코드 기반</button><button data-src="ai" aria-pressed="${V.ai}">AI 예시</button></div></fieldset>` : ""}
      <fieldset><legend class="l">형식</legend><div class="seg"><button data-fmt="msg" aria-pressed="${V.fmt === "msg"}">메신저</button><button data-fmt="doc" aria-pressed="${V.fmt === "doc"}">문서 (Markdown)</button></div></fieldset>
      <fieldset><legend class="l">같이 넣을 것</legend>${ck("fields", "필드 설명")}${n ? ck("opt", `있을 때만 나가는 이벤트 ${n}`) : ""}${ck("base", "기준 브랜치와 커밋")}</fieldset><fieldset><legend class="l">내부 정보</legend>${ck("cond", "조건 코드", "내부 변수 이름이 들어갑니다")}${ck("file", "파일 위치", "파일 경로와 줄 번호가 들어갑니다")}</fieldset></div><pre tabindex="0" aria-label="복사될 내용"></pre></div>`,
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
    const e = ep(), r = resp(), c = cur(), root = $("#v-entry");
    if (!r.cases.length) { root.innerHTML = `<div class="sx">${top_(e)}<section class="panel" style="flex:1"><div class="scroll"><div class="sx-em"><h2>SSE 를 보내지만 이벤트를 코드로 확인하지 못했습니다</h2><p>보내는 내용이 이 레포의 코드에 없거나 실행해야 정해집니다.</p>${gaps()}</div></div></section></div>`; return; }
    if (V.optOf !== c.id) { V.optOf = c.id; V.f.opt = frames(c, false).filter(f => f.opt).length <= 12; }  // a long list of "only sometimes" is left out of the copy, and said so
    V.sit = c.id; if (V.ev >= c.fr.length) V.ev = 0;
    const cmp = V.tab === "cmp", n = r.cases.length, ai = aiOn(c);
    root.innerHTML = `<div class="sx">${top_(e, true)}
      <select class="sx-sel" aria-label="상황 선택">${GROUPS.map(([k, t]) => { const l = shown().filter(x => x.group === k); return l.length ? `<optgroup label="${t}">${l.map(x => `<option value="${x.id}"${x === c ? " selected" : ""}>${esc(nameOf(x))}</option>`).join("")}</optgroup>` : ""; }).join("")}</select>
      <div class="sx-g${cmp ? " cmp" : ""}"><section class="panel sx-pl" aria-label="상황"><div class="panel-h"><h2>상황</h2><span class="chip">${shown().length}</span></div>${n > 8 ? `<div class="sx-find">${icon("search")}<input type="search" data-q placeholder="이름, 조건, 이벤트" aria-label="상황 찾기" value="${esc(V.q)}"></div>` : ""}<div class="scroll sx-list">${listHtml()}</div></section>
      <section class="panel sx-pm"><div class="panel-h sx-panelh"><h2>${cmp ? "상황 비교" : esc(nameOf(c))}</h2><div class="act">${aiHead(c)}<div class="seg" role="group" aria-label="보기 방식">${[["raw", "원문"], ["read", "필드별"], ...(shown().length > 1 ? [["cmp", "상황 비교"]] : [])].map(([k, t]) => `<button data-tab="${k}" aria-pressed="${V.tab === k}">${t}</button>`).join("")}</div></div></div>
        <div class="scroll sx-main">${cmp ? matrix(c) : `${aiBox(c)}${cond(c)}<div class="sx-st">${stream(c)}</div>${gaps()}`}</div>
        ${cmp ? "" : `<div class="sx-leg"><span>일반 글자: 코드에 적힌 값</span><span><span class="sx-x">점선 글자</span>: 예시 값</span>${ai ? `<span><span class="sx-ai">보라색 글자</span>: AI 추정</span>` : ""}${frames(c).some(escaped) ? `<span>영문이 아닌 글자는 <code>\\uXXXX</code> 형태로 나가지만 풀어서 표시</span>` : ""}</div>`}</section>
      ${cmp ? "" : `<section class="panel sx-ps"><div class="panel-h"><h2>이벤트 필드</h2></div><div class="scroll sx-side">${side(c)}</div></section>`}</div></div>`;
  }
  const top_ = (e, copy) => `<div class="sx-top"><div><button class="sx-back" data-sx="back">Entry points</button><h1>${esc(e.routes[0])}</h1><div class="sx-meta"><span>SSE 응답</span><span>기준 <code>${esc(baseOf())}</code></span>${SRC ? "" : `<span>내 작업 폴더</span>`}</div></div>
      <div class="sx-acts">${API_BY.has(V.api) ? `<button class="btn" data-api="${esc(V.api)}">${icon("entry")}요청 정보</button>` : ""}${copy ? `<span class="sx-split"><button class="btn sx-pri" data-sx="copy">${icon("file")}이 상황 복사</button><button class="btn sx-pri" data-sx="opts" aria-label="복사 옵션" title="복사 옵션">${icon("chev")}</button></span>` : ""}</div></div>`;
  function paint() {  // keeps where the lists are scrolled to and what has the focus
    if (S.tab !== "entry" || !S.sse || !ep()) return;
    const keep = [".sx-list", ".sx-main", ".sx-side"], y = keep.map(s => el(s)?.scrollTop || 0), a = document.activeElement, at = a?.closest?.("#v-entry") ? ["ev", "sit", "tab", "src", "ai", "hide", "sx", "q"].filter(k => a.dataset[k] !== undefined).map(k => `[data-${k}="${CSS.escape(a.dataset[k])}"]`)[0] : null, sel = a?.selectionStart;
    view(); keep.forEach((s, i) => { const x = el(s); if (x) x.scrollTop = y[i]; });
    if (at) { const n = el(at); n?.focus({ preventScroll: true }); if (n?.matches("input") && sel != null) n.setSelectionRange(sel, sel); }
    hashNow();
  }
  // the event that tells this situation apart: the last one
  function pick(id, keep) {
    const c = resp().cases.find(x => x.id === id); if (!c) return;
    const i = keep ? c.fr.findIndex(f => f.e != null && resp().events[f.e].name === keep) : -1;
    Object.assign(V, { sit: id, title: null, ev: i >= 0 ? i : keep || c.group === "end" ? 0 : c.fr.length - 1 }); V.open = new Set([...V.open].filter(k => k === "hid" || k === "gap"));
    if (V.tab === "cmp" && !keep) V.tab = "raw";
    paint(); if (!keep && el(".sx-main")) el(".sx-main").scrollTop = 0;
  }
  function open(api, id) {
    if (!BY.has(api)) return;
    if (V.api !== api) Object.assign(V, { api, sit: null, q: "", tab: "raw", ev: 0, open: new Set() });
    go({ tab: "entry", sse: api });
    const c = resp().cases.find(x => x.id === (id || V.sit)) || shown()[0]; if (c) pick(c.id);
  }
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
    else if ((x = q("[data-tab]"))) { V.tab = x.dataset.tab; paint(); }
    else if ((x = q("[data-open]"))) { V.open.add(x.dataset.open); paint(); }
    else if (q(".code-btn, .fcode, summary, a, input")) return;
    else if ((x = q(".sx-fr")) && getSelection().isCollapsed) { V.ev = +x.querySelector("[data-ev]").dataset.ev; paint(); el(`[data-ev="${V.ev}"]`)?.focus({ preventScroll: true }); }
  }, true);
  document.addEventListener("toggle", (e) => { const k = e.target.matches?.(".sx-hid") ? "hid" : e.target.matches?.(".sx-gap") ? "gap" : null; if (k) V.open[e.target.open ? "add" : "delete"](k); }, true);
  document.addEventListener("change", (e) => {
    const t = e.target;
    if (t.matches(".sx-sel")) pick(t.value); else if (t.dataset?.f && t.closest(".sx-dlg")) { V.f[t.dataset.f] = t.checked; preview(); }
    else if (t.name === "sxsrc") { D.src = t.value; const b = document.querySelector('.sx-dlg [data-ai="askok"]'); if (b) b.disabled = false; }
  });
  document.addEventListener("input", (e) => { if (e.target.dataset?.title !== undefined && e.target.closest(".sx-dlg")) { V.title = e.target.value; preview(); } else if (e.target.dataset?.q !== undefined && e.target.closest(".sx")) { V.q = e.target.value; el(".sx-list").innerHTML = listHtml(); } });
  addEventListener("keydown", (e) => {  // before the map's own keys
    const d = document.querySelector(".sx-dim"); if (!d) return;
    if (e.key === "Escape") { e.preventDefault(); e.stopImmediatePropagation(); D.need?.need === "source" ? ACT.nope() : shut(); return; }
    if (e.key !== "Tab") return;
    const f = [...d.querySelectorAll("button:not([disabled]), input, pre[tabindex]")], i = f.indexOf(document.activeElement);
    if (e.shiftKey ? i <= 0 : i === f.length - 1) { e.preventDefault(); f.at(e.shiftKey ? -1 : 0).focus(); }
  }, true);
  addEventListener("DOMContentLoaded", () => load());  // the token comes after this script
  return { BY, has, cell, server, open, view: () => { if (V.api !== S.sse) Object.assign(V, { api: S.sse, sit: null, tab: "raw", ev: 0 }); view(); }, sit: () => V.sit, set: (id) => { V.sit = id; }, text: () => text(cur()), V, D };
})();
window.lgsSse = SSE;
