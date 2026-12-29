/* ---------- Entry points: the API list. A row opens in place; the map opens by its button ---------- */
const EP = { open: new Set() };
const epFile = (at) => `${String(at[0]).split("/").pop()}:${at[1]}`;
// a file name that opens the code (a click on [data-sites] is handled in one place)
const epLink = (at) => !at?.[0] ? "" : IN_APP ? `<button class="ep-src" data-sites="${esc(JSON.stringify([at]))}" title="${esc(at.join(":"))}" aria-label="코드 보기 ${esc(at.join(":"))}">${esc(epFile(at))}</button>` : `<span class="ep-src" title="${esc(at.join(":"))}">${esc(epFile(at))}</span>`;
const epPath = (p) => esc(p).replace(/([/_-])/g, "$1<wbr>");
const epRoute = (r) => { const i = r.indexOf(" "), m = i < 0 ? "" : r.slice(0, i); return [m, i < 0 ? r : r.slice(i + 1)]; };
const epVerb = (m) => `<span class="ep-mb ep-${esc(m.toLowerCase())}">${esc(m === "WEBSOCKET" ? "WS" : m)}</span>`;
const epCode = (e) => [e.file, e.line];

function epTokens(q) { return [...new Set(q.auth.map(a => SCHEME[a.scheme] || a.scheme))].join(", ") || "코드에 없음"; }
// 필수 / 선택 / 필수 여부 모름 / 안 씀: the words and hover cards of the value tags, as text
function epNeed(x) {
  const d = dflt(x), t = x.required ? ["필수", "req", "api"] : x.unused ? ["안 씀", "un", ""] : x.required == null && !d ? ["필수 여부 모름", "qm", ""] : ["선택", "opt", "api"];
  if (x.required && x.unused) return `<span class="ep-need"${termAt("req", "api")}>필수</span> <span class="ep-need o"${termAt("un", "must")}>안 씀</span>`;
  return `<span class="ep-need${x.required ? "" : " o"}"${termAt(t[1], t[2], t[1] === "opt" ? { v: vWhat(d) } : {})}>${t[0]}</span>`;
}
function epCount(q) {
  const v = topVals(q), n = (f) => v.filter(f).length, a = n(x => x.required), u = n(x => !x.required && x.unused), m = n(x => !x.required && !x.unused && x.required == null && !dflt(x)), o = v.length - a - u - m;
  return v.length ? [[a, "필수"], [o, "선택"], [m, "필수 여부 모름"], [u, "안 씀"]].filter(x => x[0]).map(([k, t]) => `<span>${t} <b>${k}</b></span>`).join(" · ") : q.raw ? "본문 내용 모름" : "요청 값 없음";
}
const EP_IN = { query: "쿼리", path: "경로", cookie: "쿠키", form: "폼" };
function epDetail(e) {
  const q = e.request, st = e.state_inputs, main = q ? topVals(q) : [], kinds = new Set((q?.values || []).map(v => v.in)), key = esc(apiKey(e));
  const row = (v) => `<tr class="${main.includes(v) ? "" : "sub"}"><td>${esc(v.name)}${EP_IN[v.in] && kinds.size > 1 ? ` <small>${EP_IN[v.in]}</small>` : ""}</td><td class="t">${esc(v.type || "타입 모름")}</td><td>${epNeed(v)}</td></tr>`;
  return `<div class="ep-det${st.length ? "" : " two"}">
    ${q ? `<section><h3>요청 값 <span class="num">${main.length}</span></h3>${q.values.length ? `<table class="ep-vt" data-terms><tbody>${one(q.values.map(row).join(""))}</tbody></table>` : `<p class="muted">${q.raw ? "본문을 받지만 어떤 값이 있는지는 코드에 없습니다." : "요청 값을 받지 않습니다."}</p>`}</section>` : ""}
    ${st.length ? `<section><h3>이 API가 채우는 State 필드 <span class="num">${st.length}</span></h3><ul class="ep-cols">${st.map(s => `<li>${esc(s)}</li>`).join("")}</ul></section>` : ""}
    <section>${e.graph_calls.length ? `<h3>그래프 호출</h3>${e.graph_calls.map(g => { const k = Object.entries(g.kwargs); return `<pre class="ep-cd">${esc(g.call)}(${k.length ? `\n${k.map(([n, x]) => `  ${esc(n)}=${esc(x)}`).join(",\n")}\n` : ""})</pre>`; }).join("")}` : `<h3>처리하는 코드</h3>`}
      <dl class="ep-dl"><dt>함수</dt><dd><span class="mono">${esc(e.function)}</span> ${epLink(epCode(e))}</dd>${q ? `<dt>토큰</dt><dd>${esc(epTokens(q))}</dd>
        <dt>헤더</dt><dd data-terms>${[...q.headers.map(h => `<span class="nm1"><span class="mono">${esc(h.name)}</span> ${epNeed(h)}</span>`), ...(q.forwards.length ? [`<span class="ep-wq">받은 헤더를 그대로 넘겨 이름을 알 수 없음</span>`] : [])].join("<br>") || "코드에 없음"}</dd>` : ""}${e.routes.length > 1 ? `<dt>주소</dt><dd class="mono">${e.routes.map(r => epPath(r)).join("<br>")}</dd>` : ""}${e.invokes_graph && !e.graph_calls.length ? `<dt>그래프</dt><dd>실행하는 것은 확인했고, 호출 방식은 코드로 확인하지 못했습니다.</dd>` : ""}</dl>
      ${q && !API_OFF ? `<div class="ep-more"><button class="btn sm" data-api="${key}">${icon("graph")}지도에서 보기</button></div>` : ""}</section></div>`;
}
function epCard(e) {  // an API that runs the graph
  const k = apiKey(e), [m, p] = epRoute(e.routes[0] || e.function), on = EP.open.has(k), q = e.request, more = e.routes.length - 1;
  return `<article class="ep-api"><div class="ep-h"><button class="ep-ap" data-ep="${esc(k)}" aria-expanded="${on}">${icon("chev", "i ep-ch")}${m ? epVerb(m) : ""}<span class="p">${epPath(p)}</span>${more ? `<span class="muted">외 ${more}개 주소</span>` : ""}</button><p class="ep-doc">${esc(e.doc) || "설명이 코드에 없습니다"}</p>
      <div class="ep-acts">${q && !API_OFF ? `<button class="btn" data-api="${esc(k)}" title="지도에서 이 API의 요청 정보를 엽니다">${icon("graph")}지도</button>` : ""}${SSE.has() ? SSE.cell(e, true) : ""}</div></div>
    <div class="ep-fx">${q ? `<span>${epCount(q)}</span>` : ""}<span>State <b>${e.state_inputs.length || "확인 못함"}</b></span>${q ? `<span>토큰 <b>${esc(epTokens(q))}</b></span>${q.headers.length || q.forwards.length ? `<span>헤더 ${q.headers.length ? `<b>${q.headers.length}</b>` : ""}${q.forwards.length ? ` <span class="ep-wq" title="받은 헤더를 통째로 넘기는 코드가 있습니다">이름 모름</span>` : ""}</span>` : ""}${q.stream && !e.response && SSE.has() ? `<span>SSE 응답 <span class="ep-wq">확인 못함</span></span>` : ""}` : ""}<span>${epLink(epCode(e))}</span></div>${on ? epDetail(e) : ""}</article>`;
}
function epRow(e) {
  const k = apiKey(e), [m, p] = epRoute(e.routes[0] || e.function), on = EP.open.has(k), more = e.routes.length - 1;
  return `<div class="ep-rw"><button class="ep-r" data-ep="${esc(k)}" aria-expanded="${on}">${icon("chev", "i ep-ch")}${m ? epVerb(m) : "<span></span>"}<span class="p">${epPath(p)}${more ? ` <span class="muted">외 ${more}</span>` : ""}</span><span class="d" title="${esc(e.doc)}">${esc(e.doc)}</span><span class="v">${e.request ? epCount(e.request) : ""}</span><span class="l">${esc(epFile(epCode(e)))}</span></button>${e.response && SSE.has() ? SSE.cell(e) : ""}</div>${on ? epDetail(e) : ""}`;
}
function epCalls() {  // model calls made by API code itself, not by a node (Inspection's reading)
  const xs = GPD?.api_calls || [];
  return !xs.length ? "" : `<section><div class="ep-sec"><h2>API 코드가 직접 하는 Call</h2><span class="num">${xs.length}</span><span class="d">노드가 아니라 API 쪽 코드(시작 점검 등)가 모델을 부릅니다</span></div><div class="ep-tb">${xs.map(c => `<div class="ep-r ep-call">${icon("llm")}<span class="p">${esc(c.call)}</span><span class="d mono">${esc(c.function)}</span>${epLink([c.file, c.line])}</div>`).join("")}</div></section>`;
}
function renderEntry() {
  if (S.sse && SSE.BY.has(S.sse)) { SSE.view(); return; }
  const eps = M.entrypoints, g = eps.filter(e => e.invokes_graph), o = eps.filter(e => !e.invokes_graph), by = new Map(), root = $("#v-entry"), y = $(".ep-list", root)?.scrollTop || 0, at = document.activeElement?.dataset?.ep;
  o.forEach(e => (by.get(e.file) || by.set(e.file, []).get(e.file)).push(e));
  const all = (l) => { const t = l.map(x => x.request ? epTokens(x.request) : ""); return t[0] && t[0] !== "코드에 없음" && t.every(x => x === t[0]) ? ` · 모두 ${esc(t[0])} 필요` : ""; };
  root.innerHTML = `<div class="ep"><div class="ep-lh"><h1>Entry points</h1><p>${eps.length ? `그래프를 실행하는 API ${g.length}개, 그 밖의 API ${o.length}개. 줄을 누르면 요청 값과 코드 위치가 열립니다.` : "그래프를 부르는 API 와 요청에 필요한 정보입니다."}</p></div>
    ${eps.length ? "" : `<p class="callout warn">${icon("warn")}No routes were imported. Pass <span class="mono">--import your_app.api</span> so routers are loaded. Files with routes that were not imported are listed under Coverage.</p>`}
    <div class="ep-list" tabindex="-1">${SSE.server()}
      ${g.length ? `<section><div class="ep-sec"><h2>그래프를 실행하는 API</h2><span class="num">${g.length}</span></div><div class="ep-gr">${g.map(epCard).join("")}</div></section>` : ""}
      ${o.length ? `<section><div class="ep-sec"><h2>그 밖의 API</h2><span class="num">${o.length}</span><span class="d">파일별로 묶음</span></div><div class="ep-tb">${[...by].map(([f, l]) => `<div class="ep-gh"><b>${esc(f)}</b><span>${l.length}개${all(l)}</span></div>${l.map(epRow).join("")}`).join("")}</div></section>` : ""}
      ${epCalls()}</div></div>`;
  $(".ep-list", root).scrollTop = y;
  if (at) root.querySelector(`[data-ep="${CSS.escape(at)}"]`)?.focus({ preventScroll: true });
}
document.addEventListener("click", (e) => {
  const b = e.target.closest?.("[data-ep]"); if (!b) return;
  const k = b.dataset.ep; EP.open.has(k) ? EP.open.delete(k) : EP.open.add(k); renderEntry();
});
