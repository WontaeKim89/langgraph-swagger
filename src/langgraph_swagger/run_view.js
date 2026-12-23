/* ---------- run: ask the real agent and watch it on the map ----------
   Only in the page the app serves for /map?run=1: it carries the token the /api/run/* requests need (TR.run).
   The run itself is a process of the app (runs.py, runner.py). This draws it with Trace replay's Flow and timeline:
   RP / RS are filled from every poll, and the replay's functions are replaced where a live run looks different. */
document.body.insertAdjacentHTML("beforeend", `<svg width="0" height="0" style="position:absolute" aria-hidden="true">
  <symbol id="i-stop" viewBox="0 0 24 24"><rect x="7" y="7" width="10" height="10" rx="2" fill="currentColor"/></symbol>
  <symbol id="i-plug" viewBox="0 0 24 24"><path d="M9 3v5M15 3v5M6.5 8h11v3a5.5 5.5 0 0 1-11 0zM12 16.5V21"/></symbol>
  <symbol id="i-trash" viewBox="0 0 24 24"><path d="M4.5 7h15M9.5 7V4.5h5V7M6.5 7l1 12.5a1.5 1.5 0 0 0 1.5 1.5h6a1.5 1.5 0 0 0 1.5-1.5l1-12.5M10 11v6M14 11v6"/></symbol>
  <symbol id="i-pen" viewBox="0 0 24 24"><path d="M4.5 19.5l1-4L16 5a1.8 1.8 0 0 1 2.6 0l.4.4a1.8 1.8 0 0 1 0 2.6L8.500 18.500zM14 7l3 3"/></symbol>
  <symbol id="i-link" viewBox="0 0 24 24"><path d="M10 14a4 4 0 0 0 6 .5l3-3a4 4 0 0 0-5.700-5.700l-1.500 1.500"/><path d="M14 10a4 4 0 0 0-6-.5l-3 3a4 4 0 0 0 5.700 5.700l1.500-1.500"/></symbol>
  <symbol id="i-field" viewBox="0 0 24 24"><rect x="3.500" y="7" width="17" height="10" rx="2.500"/><path d="M7 12h5"/></symbol>
  <symbol id="i-schema" viewBox="0 0 24 24"><ellipse cx="12" cy="6" rx="7" ry="2.800"/><path d="M5 6v12c0 1.500 3.100 2.800 7 2.800s7-1.300 7-2.800V6M5 12c0 1.500 3.100 2.800 7 2.800s7-1.300 7-2.800"/></symbol></svg>`);
window.lgsHooks = { views: {}, nav: () => "" };  // what collab.js gives the map: code_view.js adds itself here
const RUN = { st: null, run: null, tab: "", conn: null, busy: "", err: "", entry: "", form: {}, polling: false, drawn: "" };
const runLive = () => !!RUN.run && !RUN.run.finished;
const runEntry = () => (RUN.st?.entries || []).find(e => e.key === RUN.entry);
async function runApi(name, body, get = false) {
  const h = { "X-LGS-Run": TR.run, "Content-Type": "application/json" };
  try {
    const r = await fetch(get ? `/api/run/${name}?` + new URLSearchParams({ path: rpPath, ...body }) : `/api/run/${name}`, get ? { headers: h } : { method: "POST", headers: h, body: JSON.stringify({ path: rpPath, ...body }) });
    return await r.json();
  } catch { return { error: "앱 서버에 연결하지 못했습니다" }; }
}

// ---- state from the server
function runForm(e) {  // the form of one entry: last used values, else the declared defaults; typed tokens stay in this page only
  if (RUN.form[e.key]) return RUN.form[e.key];
  const last = RUN.st.last?.[e.key] || {}, f = { values: {}, heads: {} };
  e.fields.forEach(x => { const v = last.values && x.name in last.values ? last.values[x.name] : x.default; if (v != null) f.values[x.name] = typeof v === "string" ? v : JSON.stringify(v, null, 1); });
  e.headers.forEach(h => f.heads[h.name] = { env: last.env?.[h.name] || "", value: "", by: last.env?.[h.name] ? "env" : "value" });
  return RUN.form[e.key] = f;
}
function runTake(run) {  // a poll's answer -> RP, RS
  RUN.run = run;
  Object.assign(RP, run.replay);
  Object.keys(RS).forEach(k => delete RS[k]);
  RP.steps.forEach(s => RS[s.id] = s);
  TR.meta.question = run.about.question; TR.meta.id = run.id;
  const bad = RP.steps.find(s => s.node === run.problem?.node && s.error) || [...RP.steps].reverse().find(s => s.running || s.still_paused);
  if (RUN.tab !== "step") rpPos = Math.max(0, bad ? RP.order.indexOf(bad.id) : RP.order.length - 1);
}
async function runLoad() {
  const st = await runApi("state", {}, true);
  if (st.error) { RUN.err = st.error; runDraw(); return; }
  RUN.st = st;
  if (st.on) {
    const want = rpQ.get("api"), has = (k) => (st.entries || []).some(e => e.key === k);
    RUN.entry = has(want) ? want : has(RUN.entry) ? RUN.entry : has(st.last?.entry) ? st.last.entry : ((st.entries || []).find(e => !e.why) || {}).key || "";
    if (st.run) { runTake(st.run); RUN.tab = "run"; if (runLive()) runPoll(); }
    else RUN.tab ||= want ? "form" : evLeft().length ? "env" : "conn";
    if (!RUN.conn) runCheck();
  }
  runDraw(true);
}
async function runPoll() {
  if (RUN.polling) return;
  RUN.polling = true;
  let ver = "", fails = 0;
  while (runLive()) {
    const j = await runApi("poll", { ver }, true);
    if (j.error || !j.run) { if (++fails > 5) { RUN.err = j.error || "실행 상태를 잃었습니다"; break; } await new Promise(r => setTimeout(r, 800)); continue; }
    fails = 0; ver = j.run.ver;
    if (j.run.id !== RUN.run?.id) break;
    runTake(j.run); runDraw();
  }
  RUN.polling = false;
  if (RUN.run?.finished) { const st = await runApi("state", {}, true); if (!st.error) RUN.st = { ...RUN.st, ...st }; runDraw(); if (RUN.tab === "run") runShow(); }
}
async function runCheck(quiet) {  // quiet: after a change to the variables, while the person goes on
  const stamp = RUN.st.env?.stamp;
  if (!quiet) { RUN.busy = "check"; RUN.err = ""; runDraw(); }
  const j = await runApi("check", {});
  if (!quiet) RUN.busy = "";
  if (!j.error) RUN.conn = { ...j, stamp }; else if (!quiet) RUN.err = j.error;
  runDraw();
  return !j.error;
}
const runUnseen = () => (RUN.conn?.rows || []).filter(r => !r.allowed && (r.kind !== "trace" || RUN.st.tracing));
async function runStart(yes = {}) {  // yes: what the person said to go on with (env: empty values, conn: addresses not approved)
  const e = runEntry();
  if (!RUN.st?.on || runLive() || RUN.busy) return;
  if (!e) { RUN.err = "실행할 API 나 그래프를 지도에서 찾지 못했습니다."; runDraw(); return; }
  const f = runForm(e);
  if (e.question && !String(f.values[e.question] ?? "").trim()) { toast("질문을 입력하세요"); $("#rxQ")?.focus(); return; }
  await EV.busy;  // a value typed a moment ago
  const now = await runApi("env", {}, true); if (!now.error) RUN.st.env = now;  // the file may have changed since the last run
  if (!yes.env && (RUN.st.env?.file?.why || evLeft().length)) { RUN.tab = "env"; EV.want = !RUN.st.env.file?.why; if (!EV.want) EV.find = null; runDraw(true); runShow(); $("#detail").scrollTop = 0; ($("#evFill") || $("#rxLost"))?.focus(); return; }
  RUN.go = yes;
  if (!yes.conn && RUN.conn?.stamp !== RUN.st.env?.stamp) await runCheck();
  if (!yes.conn && runUnseen().length) { RUN.tab = "conn"; RUN.want = true; runDraw(true); runShow(); $("#rxApprove")?.focus(); return; }
  RUN.want = false; RUN.busy = "start"; RUN.err = ""; runDraw();
  const headers = e.headers.map(h => ({ name: h.name, in: h.in, ...(f.heads[h.name].by === "env" ? { env: f.heads[h.name].env } : { value: f.heads[h.name].value }) }));
  const values = Object.fromEntries(e.fields.filter(x => x.name in f.values).map(x => [x.name, f.values[x.name]]));
  const j = await runApi("start", { entry: e.key, values, headers });
  RUN.busy = "";
  if (j.error) { RUN.err = j.error; if (/연결한 \.env/.test(j.error)) RUN.tab = "env"; else if (/값|형식|헤더|환경변수|숫자/.test(j.error)) RUN.tab = "form"; runDraw(true); return; }
  RUN.tab = "run"; window.lgsCode?.undock?.();
  const p = await runApi("poll", { ver: "" }, true);
  if (p.run) { runTake(p.run); runDraw(true); runPoll(); }
}
async function runOff(forget) {
  EV.off = false; RUN.st = await runApi("on", { on: false, forget }); runReset(); await runLoad(); $("#rxOn")?.focus();
}
function runReset() { RUN.conn = null; RUN.run = null; RUN.tab = ""; EV.find = null; EV.note = EV.err = ""; EV.more = false; Object.assign(RP, { steps: [], order: [], main: [], missing: { nodes: [], edges: [] } }); }
async function runStop() { await runApi("stop", {}); }
async function runAnswer(value) {
  const a = RUN.run?.ask; if (!a) return;
  $$("#rxAsk button, #rxAsk input").forEach(b => b.disabled = true);
  const j = await runApi("answer", { id: a.id, value });
  if (j.error) toast(j.error);
  if (a.kind === "address" || value === "always" || a.kind === "unseen") { const st = await runApi("state", {}, true); if (!st.error) RUN.st = { ...RUN.st, real: st.real, unseen: st.unseen }; RUN.conn = RUN.conn && { ...RUN.conn, rows: RUN.conn.rows.map(r => r.key === a.key ? { ...r, allowed: r.allowed || !!value, real: r.real || value === "always" } : r) }; }
}

// ---- the bar over the map: question, run / stop, connections
const runWord = { starting: "불러오는 중", running: "실행 중", waiting: "응답 대기", done: "끝까지 실행", failed: "문제 발견", stopped: "중지함", limit: "한도 도달" };
function runBar() {
  const on = RUN.st?.on, e = on && runEntry(), f = e && runForm(e), r = RUN.run, live = runLive(), need = on ? evNeed().length : 0, left = need && evLeft().length;
  const cls = !r ? "" : r.status === "done" ? "ok" : ["failed", "limit"].includes(r.status) ? "bad" : r.status === "stopped" ? "" : "acc";
  return `<form class="rx-bar" id="rxBar" aria-label="실행">
    <input id="rxQ" class="rx-q" aria-label="질문" placeholder="${on ? "에이전트에게 물어볼 내용" : "실행 기능이 꺼져 있습니다"}" autocomplete="off" value="${esc(e?.question ? f.values[e.question] ?? "" : "")}" ${on && e?.question ? "" : "disabled"}>
    <button type="button" class="btn" data-rx="form" aria-pressed="${RUN.tab === "form"}" ${on ? "" : "disabled"}>요청 값</button>
    ${live ? `<button type="button" class="btn rx-stop" data-rx="stop">${icon("stop")}중지</button>` : `<button class="btn btn-primary" id="rxGo" ${on && !RUN.busy ? "" : "disabled"}>${icon("play")}${RUN.busy === "start" ? "시작하는 중" : r ? "다시 실행" : "실행"}</button>`}
    <span class="rx-sep"></span>
    ${r ? `<button type="button" class="chip rx-st ${cls}" data-rx="run" aria-pressed="${RUN.tab === "run"}" title="실행 결과 보기">${icon(r.status === "done" ? "check" : cls === "bad" ? "warn" : live ? "play" : "stop")}${runWord[r.status]}${r.finished ? ` <span class="num">${rpSecs(r.seconds)}</span>` : ""}</button>` : ""}
    <button type="button" class="btn${left ? " rx-left" : ""}" data-rx="env" aria-pressed="${["env", "conn"].includes(RUN.tab)}" ${on ? "" : "disabled"} title="환경변수와 연결">${icon("lock")}환경변수${need ? ` <span class="num">${need - left}/${need}</span>` : ""}</button>
    <button type="button" class="btn" data-rx="close" title="${live ? "실행을 중지하고 지도로" : "실행 화면을 닫고 지도로"}">${icon("x")}${live ? "중지하고 닫기" : "닫기"}</button></form>`;
}

// ---- Flow: what ran, what runs, what failed, what waits
function runState(s) { return s.error && !s.running ? "err" : s.still_paused || (RUN.run.ask?.node === s.node && s.running) ? "ask" : s.running ? "now" : "done"; }
// nodes that certainly come next: the edges without a condition from the last step on
function runNext() {
  const last = RS[RP.main.at(-1)], g = G[last?.graph], out = [];
  if (!g || RUN.run.status === "done") return out;
  for (let cur = last.node; out.length < 6;) {
    const es = g.edges.filter(x => x.source === cur);
    if (es.length !== 1 || es[0].kind === "conditional" || ["__end__", "?"].includes(es[0].target) || out.includes(es[0].target)) break;
    out.push(cur = es[0].target);
  }
  return out;
}
const rpPaint = applyReplay;
applyReplay = function (F) {
  const svg = F.el?.querySelector("svg");
  if (!svg) return;
  if (!RP.order.length) { svg.classList.remove("rp-mode"); return; }
  rpPaint(F);
  if (F !== FLOW || RUN.tab === "step") { svg.querySelectorAll(".rx-err, .rx-ask").forEach(x => x.classList.remove("rx-err", "rx-ask")); return; }
  svg.querySelectorAll(".rp-tag, .rp-ring, .rp-otag").forEach(x => x.remove());
  svg.querySelectorAll(".rp-hide").forEach(x => x.classList.remove("rp-hide"));
  svg.querySelectorAll(".lk.rp-opt").forEach(x => { if (!x.classList.contains("rp-path")) { x.classList.remove("rp-opt", "rp-chosen"); x.classList.add("rp-off"); } });
  const by = {};
  RP.main.map(id => RS[id]).forEach(s => by[mid(s.node)] = runState(s));  // the last visit counts
  svg.querySelectorAll(".node").forEach(el => {
    const id = el.dataset.nid || nodeId(el), st = by[id];
    el.classList.toggle("rx-err", st === "err"); el.classList.toggle("rx-ask", st === "ask"); el.classList.toggle("rp-now", st === "now" || st === "ask");
    if (st) el.classList.remove("rp-dim");
    const r = el.querySelector(":scope > rect.label-container, :scope > rect:not(.plate):not(.ring)");
    if (!r || !st || st === "done") return;
    const word = { err: "멈춤", ask: "응답 대기", now: runLive() ? "실행 중" : "여기까지" }[st], w = word.length * 11 + 14, x = +r.getAttribute("x"), y = +r.getAttribute("y"), W = +r.getAttribute("width");
    const g = document.createElementNS("http://www.w3.org/2000/svg", "g");
    g.setAttribute("class", "rp-add rp-tag"); g.setAttribute("transform", `translate(${x + W / 2 - w / 2}, ${y - 11})`);
    g.innerHTML = `<rect width="${w}" height="17" rx="8.5"/><text x="${w / 2}" y="8.5" dy=".35em" text-anchor="middle">${word}</text>`;
    el.appendChild(g);
  });
};
const rpLine = rpTimeline;
rpTimeline = function () {
  if (!RP.order.length) return `<div class="rp-tl rx-tl" id="rpTl" hidden></div>`;
  const t = document.createElement("div"); t.innerHTML = rpLine();
  const box = t.firstElementChild, segs = box.querySelector(".segs");
  box.classList.add("rx-tl"); box.classList.toggle("live", runLive());
  segs.querySelectorAll(".seg").forEach(el => {
    const s = RS[el.dataset.jump], st = runState(s), d = el.querySelector(".d");
    if (RUN.tab !== "step") el.classList.remove("now");
    if (st === "err") { el.classList.add("rx-err"); d.insertAdjacentHTML("beforeend", `<span>오류</span>`); }
    else if (st !== "done") { el.classList.add("now"); d.textContent = st === "ask" ? "응답 대기" : runLive() ? "실행 중" : "여기까지"; }
  });
  runNext().forEach(n => segs.insertAdjacentHTML("beforeend", `<div class="seg rx-wait" title="앞 단계가 끝나면 실행되는 노드"><span class="n"></span><span class="nm">${esc(n)}</span><span class="d">${runLive() ? "대기" : "실행 안 됨"}</span></div>`));
  return box.outerHTML;
};
const rpMove = rpGo;
rpGo = function (i, o) {
  if (!RP.order.length) return;
  if (runLive()) { toast("실행이 끝나면 단계별 값을 볼 수 있습니다"); return; }
  RUN.tab = "step"; window.lgsCode?.undock?.(); rpMove(i, o); $("#rxBar") && runBarDraw();
};
const rpHit = rpClickNode;
rpClickNode = function (F, id) {
  if (RP.order.length && !runLive()) rpHit(F, id);
  else if (!RP.order.length) toast("실행하면 지나간 노드의 값을 여기서 볼 수 있습니다");
};
rpSnapshot = () => ({ on: true, ai_read: false, note: "실행 화면입니다. 실행 기록의 값은 AI 채팅에 전달하지 않습니다." });

// ---- right panel
const runLoc = (at) => `<span class="rx-loc"><button type="button" class="btn sm" data-rxcode="${esc(at[0])}" data-line="${at[1]}" title="${esc(at[0])}:${at[1]}">${icon("code")}${esc(at[0].split("/").pop())}:${at[1]}</button>${at[2] ? ` <span class="muted mono">${esc(at[2])}</span>` : ""}</span>`;
const runWhy = { dns: "주소를 찾지 못함", timeout: "3초 안에 응답 없음", refused: "연결 거부 (서버가 꺼져 있음)", other: "연결 실패" };
const SAFE = `<details class="rx-safe"><summary>${icon("lock")}앱이 막는 것과 막지 못하는 것</summary>
  <b>보내기 전에 멈춥니다</b><ul><li>GET, HEAD, OPTIONS 가 아닌 HTTP 요청 (httpx, requests, aiohttp, urllib 같은 파이썬 라이브러리)</li><li>승인하지 않은 주소로 가는 연결 (파이썬 소켓과 psycopg)</li><li>다른 프로그램 실행, gRPC, pycurl 처럼 앱이 안을 볼 수 없는 호출. 한 번 허용하면 그 안의 호출은 하나씩 묻지 않습니다</li></ul>
  <b>막지 못합니다</b><ul><li>DB 쓰기, 메시지 큐, 메일, 파일 저장은 확인 없이 그대로 실행됩니다</li><li>LLM 과 임베딩 호출은 확인 없이 나가고 비용이 듭니다</li><li>GET 요청으로 데이터를 바꾸는 서버, 연결한 뒤의 WebSocket 메시지</li><li>위 목록에 없는 네이티브 라이브러리가 직접 하는 통신</li></ul></details>`;
function panelOff() {
  return [icon("play") + "<h2>실행 기능</h2><span class='chip'>꺼짐</span>", `<div class="rx-p">
    <p class="rx-lead">질문을 넣으면 이 프로젝트의 에이전트가 이 PC 에서 실제로 실행됩니다.</p>
    <ul class="rx-ul"><li>프로젝트의 코드를 실행합니다.</li><li>프로젝트의 <code>.env</code> 에 적힌 실제 LLM 과 DB 를 씁니다. <b>비용이 들 수 있습니다.</b></li><li><b>데이터가 바뀔 수 있습니다.</b> DB 쓰기는 앱이 완전히 막을 수 없으니 개발용 DB 나 읽기 전용 계정을 쓰세요.</li><li>실행 기록은 이 PC 의 앱 폴더에만 저장하고 30일 뒤 지웁니다.</li></ul>${SAFE}
    <button class="btn btn-primary" data-rx="on" id="rxOn">이 프로젝트에서 켜기</button><p class="qhelp">켜기 전에는 아무것도 실행하거나 연결하지 않습니다. 프로젝트마다 따로 켭니다.</p></div>`];
}
function panelConn() {
  const c = RUN.conn, s = RUN.st, L = s.limits, un = runUnseen();
  const row = (r) => {
    const trace = r.kind === "trace", off = trace && !s.tracing, g = r.reach;
    const say = off ? "실행 기록을 보내지 않게 끔" : !r.allowed ? "처음 보는 주소입니다. 승인하면 연결을 확인합니다" : !g ? "코드에서 연결한 주소" : g.ok ? `연결됨 <span class="num">${g.ms}ms</span>` : runWhy[g.why] + (g.detail ? ` · ${esc(g.detail)}` : "");
    const pick = trace ? `<select class="sel" data-rxtrace aria-label="${esc(r.label)} 추적 기록"><option value=""${off ? " selected" : ""}>끔</option><option value="1"${off ? "" : " selected"}>켬</option></select>`
      : !r.allowed ? `<button class="btn sm" data-rxallow="${esc(r.key)}">승인</button>`
      : ["llm", "db"].includes(r.kind) ? `<span class="muted hint-sm" title="${r.kind === "llm" ? "LLM 과 임베딩 호출은 확인 없이 나갑니다" : "DB 에 쓰는 것은 앱이 막지 못합니다"}">바로 호출</span>`
      : `<select class="sel" data-rxreal="${esc(r.key)}" aria-label="${esc(r.label)} 쓰기 호출 방식"><option value="">확인 후</option><option value="1"${r.real ? " selected" : ""}>실제 호출</option></select>`;
    return `<li class="rx-cx"><span class="${off || !r.allowed || !g ? "muted" : g.ok ? "rx-ok" : "rx-bad"}">${icon(off ? "stop" : !r.allowed ? "info" : !g ? "http" : g.ok ? "check" : "warn")}</span>
      <div><b>${esc(r.label)}</b><span class="d">${r.env.length ? `<span class="mono">${esc(r.env.join(", "))}</span> · ` : ""}${say}</span><span class="d mono">${esc(r.key)}</span></div>
      <span class="rx-act">${pick}${r.allowed && !off ? `<button class="icon-btn sm" data-rxforget="${esc(r.key)}" title="승인 취소" aria-label="${esc(r.key)} 승인 취소">${icon("x")}</button>` : ""}</span></li>`;
  };
  const callout = RUN.want && un.length ? `<div class="callout warn rx-want"><div><b>처음 보는 주소 ${un.length}개가 있습니다</b><p>실행하면 이 주소에 연결할 수 있습니다. 운영 서버가 아닌지 확인하세요.</p><div class="rx-btns"><button class="btn btn-primary" id="rxApprove" data-rx="approve-run">모두 승인하고 실행</button><button class="btn" data-rx="run-anyway" title="연결하려는 순간에 하나씩 묻습니다">승인 없이 실행</button></div></div></div>` : "";
  return [`${evHead()}<div class="act"><button class="btn sm" data-rx="check" ${RUN.busy ? "disabled" : ""}>${icon("redo")}${RUN.busy === "check" ? "확인하는 중" : "다시 확인"}</button></div>`, `<div class="rx-p">${callout}
    <p class="muted"><code>.env</code> 와 환경변수, 직접 입력한 값에서 찾은 주소입니다. 값은 보여주지 않습니다. 값을 바꿔 주소가 달라지면 다시 승인합니다.</p>
    ${!c ? `<p class="muted">${RUN.busy === "check" ? "주소를 찾는 중입니다." : ""}</p>` : `${c.rows.length ? `<ul class="rx-list">${c.rows.map(row).join("")}</ul>${un.length > 1 && !callout ? `<button class="btn sm" data-rx="approve">모두 승인 (${un.length})</button>` : ""}` : `<p class="muted">주소가 들어 있는 환경변수를 찾지 못했습니다. 코드에 적힌 주소는 연결하는 순간에 묻습니다.</p>`}
      ${c.proxy.length ? `<p class="qhelp">${esc(c.proxy.join(", "))} 가 설정되어 있습니다. 위 결과는 프록시를 거치지 않고 직접 연결한 결과입니다.</p>` : ""}`}
    ${s.unseen?.length ? `<section class="fsec"><h3>${icon("unlock")}안을 볼 수 없지만 허용한 것</h3><ul class="rx-list">${s.unseen.map(k => `<li class="rx-cx"><span class="muted">${icon("code")}</span><div><b class="mono">${esc(k)}</b><span class="d">안에서 하는 호출은 하나씩 묻지 않습니다</span></div><span class="rx-act"><button class="btn sm" data-rxunseen="${esc(k)}">허용 취소</button></span></li>`).join("")}</ul></section>` : ""}
    <section class="fsec"><h3>${icon("lock")}한 번 실행의 한도</h3><div class="rx-lim">${[["steps", "단계", ""], ["seconds", "시간", "초"], ["llm", "LLM 호출", "번"]].map(([k, n, u]) => `<label>${n}<input type="number" min="1" data-rxlimit="${k}" value="${L[k]}">${u}</label>`).join("")}</div><p class="qhelp">넘으면 멈춥니다. 사람이 답하는 시간은 세지 않습니다.</p></section>
    ${SAFE}${EV.off ? `<div class="callout warn rx-want" role="alert"><div><b>직접 입력한 값 ${s.env.typed}개도 지울까요?</b><p>${s.env.keep ? `${s.env.store === "keychain" ? "키체인" : "이 PC"}에 저장한 값도 함께 지웁니다.` : "두면 앱을 끌 때까지 남습니다."}</p><div class="rx-btns"><button type="button" class="btn btn-primary" id="evWipe" data-ev="off-wipe">지우고 끄기</button><button type="button" class="btn" data-ev="off-keep">값은 두고 끄기</button><button type="button" class="btn" data-ev="off-no">취소</button></div></div></div>` : `<p class="rx-off"><button class="btn sm" data-rx="off">이 프로젝트에서 실행 기능 끄기</button></p>`}</div>`];
}
function panelForm() {
  const es = RUN.st.entries || [], e = runEntry(), f = e && runForm(e);
  if (!e) return [`<h2>요청 값</h2>`, `<div class="rx-p"><p class="muted">실행할 API 나 그래프를 지도에서 찾지 못했습니다.</p></div>`];
  const input = (x) => {
    const v = f.values[x.name] ?? "", a = `data-rxv="${esc(x.name)}" id="rxf-${esc(x.name)}" aria-label="${esc(x.name)}"`;
    if (x.kind === "bool") return `<select class="sel" ${a}><option value=""></option>${["true", "false"].map(o => `<option${String(v) === o ? " selected" : ""}>${o}</option>`).join("")}</select>`;
    if (x.kind === "enum") return `<select class="sel" ${a}><option value=""></option>${x.options.map(o => `<option${v === o ? " selected" : ""}>${esc(o)}</option>`).join("")}</select>`;
    if (x.kind === "json") return `<textarea ${a} rows="${Math.min(8, Math.max(2, String(v).split("\n").length))}" spellcheck="false" placeholder="JSON">${esc(v)}</textarea>`;
    return `<input ${a} type="${x.secret ? "password" : "text"}" autocomplete="off" spellcheck="false" value="${esc(v)}">`;
  };
  const tags = (x) => e.kind === "graph" ? "" : needTags({ ...x, default: x.shown }, "api");
  const field = (x) => `<div class="rx-f"><label for="rxf-${esc(x.name)}"><span class="mono">${esc(x.name)}</span> ${tags(x)}${x.name === e.question ? `<span class="ftag">위 질문 칸과 같음</span>` : ""}<small>${esc(x.type || "")}${defOf({ ...x, default: x.shown })}${x.doc ? `${x.type ? " · " : ""}${esc(x.doc)}` : ""}</small></label>${input(x)}</div>`;
  const head = (h) => { const s = f.heads[h.name]; return `<div class="rx-f"><label for="rxh-${esc(h.name)}"><span class="mono">${esc(h.name)}</span> ${tags(h)}<small>${h.scheme ? SCHEME[h.scheme] || "" : "헤더"}${["bearer", "oauth2", "openid"].includes(h.scheme) ? " · 앞의 Bearer 는 빼고 넣어도 됩니다" : h.scheme === "basic" ? " · 사용자:비밀번호" : ""}</small></label>
    <div class="rx-h"><select class="sel" data-rxby="${esc(h.name)}" aria-label="${esc(h.name)} 넣는 방법"><option value="value">직접 입력</option><option value="env"${s.by === "env" ? " selected" : ""}>환경변수</option></select>
    ${s.by === "env" ? `<input id="rxh-${esc(h.name)}" data-rxenv="${esc(h.name)}" value="${esc(s.env)}" placeholder="환경변수 이름" spellcheck="false" autocomplete="off">` : `<input id="rxh-${esc(h.name)}" data-rxhead="${esc(h.name)}" type="password" value="${esc(s.value)}" autocomplete="off" placeholder="값은 저장하지 않습니다">`}</div></div>`; };
  const pinned = e.fields.filter(x => x.required || x.name === e.question), rest = e.fields.filter(x => !pinned.includes(x));
  const idle = (x) => x.unused && !x.required && x.name !== e.question;  // the API does not read it: no need to ask
  const all = e.kind === "graph" ? [pinned, rest] : [e.fields.filter(x => !idle(x)), e.fields.filter(idle)], idleH = e.headers.filter(h => h.unused && !h.required);
  return [`${icon("entry")}<h2>요청 값</h2><span class="chip mono rx-route">${esc(e.route)}</span>`, `<div class="rx-p">
    <label class="qpick">실행할 곳<select class="sel" id="rxEntry">${es.map(x => `<option value="${esc(x.key)}"${x === e ? " selected" : ""}>${esc(x.route)}</option>`).join("")}</select></label>
    ${e.why ? `<p class="callout warn">${icon("warn")}${esc(e.why)}. 다른 API 를 고르거나 그래프를 직접 실행하세요.</p>` : ""}
    <p class="qhelp">${e.kind === "graph" ? "API 를 거치지 않고 시작 state 를 바로 넣습니다. API 가 채우는 로그인 정보 같은 값은 비어 있습니다." : "API 정의에서 만든 양식입니다. 서버를 띄우지 않고 이 프로젝트의 API 코드를 그대로 거칩니다."}</p>
    ${e.headers.length > idleH.length ? `<section class="fsec" data-terms><h3>${icon("lock")}토큰과 헤더</h3>${one(e.headers.filter(h => !idleH.includes(h)).map(head).join(""))}${e.forwards ? `<p class="qhelp">받은 헤더를 통째로 넘기는 코드가 있습니다. 이름을 알 수 없는 헤더는 여기 나오지 않습니다.</p>` : ""}</section>` : ""}
    <section class="fsec" data-terms><h3>${icon("state")}${e.kind === "graph" ? "시작 state" : "요청 값"}</h3>${one(all[0].map(field).join("")) || `<p class="muted">보낼 값이 없습니다.</p>`}${all[1].length + idleH.length ? `<details class="rx-more"><summary>${e.kind === "graph" ? "나머지 필드" : "API 가 읽지 않는 값"} ${all[1].length + idleH.length}개</summary>${idleH.map(head).join("")}${all[1].map(field).join("")}</details>` : ""}</section>
    ${panelRecent()}</div>`];
}
function panelRecent() {
  const xs = RUN.st.recent || [];
  return `<section class="fsec"><h3>${icon("clock")}최근 실행 <span class="muted num">${xs.length}</span></h3>${xs.length ? `<ul class="rx-list">${xs.map(x => `<li class="rx-cx"><span class="${x.run?.status === "done" ? "rx-ok" : ["failed", "limit"].includes(x.run?.status) ? "rx-bad" : "muted"}">${icon(x.run?.status === "done" ? "check" : ["failed", "limit"].includes(x.run?.status) ? "warn" : "stop")}</span>
    <div><button class="linkbtn rx-rec" data-rxrec="${esc(x.id)}">${esc(x.question || "(질문 없음)")}</button><span class="d">${esc(absTime(x.timestamp))} · ${rpSecs(x.run?.seconds)} · ${x.run?.node && x.run.status !== "done" ? `${esc(x.run.node)}에서 멈춤` : esc(runWord[x.run?.status] || "")}</span></div>
    <span class="rx-act"><button class="icon-btn sm" data-rxdel="${esc(x.id)}" title="이 기록 삭제" aria-label="${esc(x.question || x.id)} 기록 삭제">${icon("trash")}</button></span></li>`).join("")}</ul>` : ""}<p class="qhelp">이 PC 의 앱 폴더에만 저장하고 ${esc(parent.lgsApp?.settings?.().trace_keep_days || 30)}일 뒤 지웁니다.</p></section>`;
}
// what the graph asked: its text and the answers it offers
function askOf(v) {
  const xs = Array.isArray(v) ? v : [v], a = xs[0];
  if (a && typeof a === "object" && Array.isArray(a.action_requests)) {  // LangChain's human-in-the-loop middleware
    const n = a.action_requests.length, d = (type) => ({ decisions: Array(n).fill({ type }) });
    return { text: a.action_requests.map(r => r.description || `${r.name || r.action}(${JSON.stringify(r.args || r.arguments || {})})`).join("\n"), opts: [["승인", d("approve")], ["거절", d("reject")]] };
  }
  const text = typeof a === "string" ? a : a?.question || a?.message || a?.prompt || a?.text || a?.query || a?.title;
  const list = a && typeof a === "object" && [a.options, a.choices, a.buttons].find(Array.isArray);
  const rest = a && typeof a === "object" && text ? Object.fromEntries(Object.entries(a).filter(([k, x]) => x !== text && x !== list)) : null;
  return { text: text || JSON.stringify(v, null, 1), more: rest && Object.keys(rest).length ? JSON.stringify(rest, null, 1) : "",
    opts: list ? list.slice(0, 12).map(o => [typeof o === "object" ? o.label || o.title || o.name || JSON.stringify(o) : String(o), typeof o === "object" ? o.value ?? o.id ?? o : o]) : [["예", true], ["아니요", false]], yes: !list };
}
let RX_OPTS = [];
function askHtml(a) {
  const at = a.at ? `<p class="rx-at">${runLoc(a.at)}</p>` : "", more = RUN.run.asks > 1 ? `<span class="chip">남은 질문 ${RUN.run.asks}</span>` : "";
  const box = (title, inner, cls = "") => `<div class="rx-ask ${cls}" role="group" aria-labelledby="rxAskT"><b id="rxAskT" tabindex="-1">${title}</b>${more}${inner}</div>`;
  if (a.kind === "write") return box("데이터를 바꿀 수 있는 호출입니다. 보낼까요?", `<p class="rx-sent mono"><b>${esc(a.method)}</b> ${esc(a.url)}</p>${a.body ? `<pre>${esc(a.body)}</pre>` : `<p class="muted">${a.lib ? "본문 없음" : "본문은 이 라이브러리에서 미리 볼 수 없습니다"}</p>`}${at}<div class="rx-btns"><button class="btn btn-primary" data-rxa="yes">확인하고 보내기</button><button class="btn" data-rxa="no">취소</button><button class="btn" data-rxa="always" title="연결 확인에서 되돌릴 수 있습니다">${esc(a.key)} 은 앞으로 묻지 않기</button></div><p class="qhelp">아직 보내지 않았습니다. 취소하면 이 호출은 실패로 처리됩니다.</p>`, "w");
  if (a.kind === "address") return box("처음 보는 주소에 연결하려고 합니다", `<p class="rx-sent mono">${esc(a.key)}</p>${at}<div class="rx-btns"><button class="btn btn-primary" data-rxa="yes">허용</button><button class="btn" data-rxa="no">막기</button></div><p class="qhelp">허용하면 이 프로젝트에서는 다시 묻지 않습니다.</p>`, "w");
  if (a.kind === "unseen") return box("앱이 안을 볼 수 없는 호출입니다", `<p class="rx-sent mono"><b>${esc(a.key)}</b></p>${a.detail ? `<p class="mono muted">${esc(a.detail)}</p>` : ""}${at}<p>허용하면 그 안에서 하는 호출은 <b>쓰기 호출이라도 하나씩 묻지 않고 그대로 나갑니다.</b></p><div class="rx-btns"><button class="btn" data-rxa="no">막기</button><button class="btn" data-rxa="yes">이 프로젝트에서 허용</button></div>`, "w");
  if (a.kind === "breakpoint") return box(`${esc(a.node)} 앞에서 멈추도록 만든 그래프입니다`, `<div class="rx-btns"><button class="btn btn-primary" data-rxa="yes">이어서 실행</button><button class="btn" data-rx="stop">중지</button></div>`);
  const q = askOf(a.value); RX_OPTS = q.opts;
  return box(esc(q.text), `${q.more ? `<pre>${esc(q.more)}</pre>` : ""}<div class="rx-btns">${q.opts.map(([l, v], i) => `<button class="btn${i ? "" : " btn-primary"}" data-rxo="${i}" title="보내는 값 ${esc(JSON.stringify(v))}">${esc(l)}</button>`).join("")}</div>
    <div class="rx-own"><input id="rxOwn" aria-label="직접 입력" placeholder="직접 입력" autocomplete="off"><button class="btn" data-rxa="own">보내기</button></div>
    <p class="qhelp">응답하면 멈춘 곳부터 이어서 실행합니다. ${RUN.run.about.kind === "api" ? "이어지는 부분은 API 코드를 거치지 않고 그래프에서 바로 실행합니다. " : ""}${q.yes ? "예와 아니요는 true, false 로 보냅니다. " : ""}기다리는 시간은 실행 시간에 넣지 않습니다.</p>`);
}
function rowHtml(r) {
  const v = r.value;
  const val = { loc: () => runLoc(v), text: () => esc(v), code: () => `<code>${esc(v)}</code>`, names: () => v.map(n => `<code>${esc(n)}</code>`).join(" "), pre: () => `<pre>${esc(v)}</pre>`,
    sent: () => `<span class="mono">${esc(v.line)}</span>${v.body ? `<pre>${esc(v.body)}</pre>` : ""}`,
    fields: () => `<ul class="rx-ul">${v.map(f => `<li><code>${esc(f.name || "(전체)")}</code> ${f.type === "missing" ? "빠짐" : esc(f.msg)}</li>`).join("")}</ul>`,
    state: () => `<div class="chips">${v.map(x => `<span class="chip rp-vchip mono" title="${esc(x.name)}">${esc(x.name)} = ${rpVal(x.value, "", true)}</span>`).join("")}</div>`, values: () => `<div class="chips">${v.map(x => `<span class="chip rp-vchip mono">${esc(x.name)} = ${rpVal(x.value, "", true)}</span>`).join("")}</div>` }[r.kind]();
  return `<dt>${esc(r.label)}</dt><dd>${val}</dd>`;
}
const runSignals = (xs) => xs?.length ? `<section class="fsec"><h3>${icon("info")}살펴볼 것</h3><ul class="rx-list">${xs.map(x => `<li class="rx-cx"><span class="${x.kind === "slow" ? "muted" : "rx-warn"}">${icon({ slow: "clock", retry: "redo", cut: "tokens", empty: "search" }[x.kind] || "warn")}</span><div>${x.node ? `<button class="linkbtn mono" data-rxnode="${esc(x.node)}">${esc(x.node)}</button> ` : ""}${esc(x.text)}${x.at ? `<br>${runLoc(x.at)}` : ""}</div></li>`).join("")}</ul></section>` : "";
const runReply = (r) => r.response ? `<details class="rx-raw"><summary>API 응답 <span class="num">${esc(r.response.status)}</span></summary><pre>${esc(prettyJson(r.response.body))}</pre></details>` : "";
function prettyJson(s) { try { return JSON.stringify(JSON.parse(s), null, 1); } catch { return s || "(빈 응답)"; } }
function panelRun() {
  const r = RUN.run, T = RP.totals;
  if (!r.finished) {
    const ask = r.ask, t = ask ? ({ interrupt: "사람 응답 대기", breakpoint: "사람 응답 대기" }[ask.kind] || "확인이 필요합니다") : runWord[r.status];
    return [`${icon(ask ? "hitl" : "clock")}<h2>${t}</h2>${ask?.node ? `<span class="chip acc mono">${esc(ask.node)}</span>` : ""}<div class="act"><span class="chip num" title="사람을 기다린 시간은 뺍니다">${Math.floor(r.active)} / ${r.limits.seconds}초</span><span class="chip num">LLM ${T.llm}번</span></div>`,
      `<div class="rx-p"><div id="rxAsk">${ask ? askHtml(ask) : ""}</div><ol class="rx-log" aria-live="polite" aria-label="실행 기록">${r.log.map(l => `<li class="${l.kind}"><span class="muted num">${l.t.toFixed(2)}</span><span>${l.node ? `<b class="mono">${esc(l.node)}</b> ` : ""}${esc(l.text)}</span></li>`).join("")}</ol></div>`];
  }
  const p = r.problem, ans = r.answer ? `<div class="rx-ans"><span class="muted">답변</span><p>${esc(r.answer)}</p></div>` : "";
  if (p) return [`${icon("warn")}<h2>문제 발견</h2>${p.node ? `<span class="chip bad mono">${esc(p.node)}</span>` : ""}`, `<div class="rx-p"><div class="rx-big" role="alert"><b>${esc(p.title)}</b>${p.sub ? `<span>${esc(p.sub)}</span>` : ""}</div>
      ${p.rows.length ? `<dl class="rx-kv">${p.rows.filter(x => x.kind !== "state").map(rowHtml).join("")}</dl>` : ""}
      ${p.checks.length ? `<section class="fsec"><h3>${icon("check")}확인할 것</h3><ul class="rx-ul">${p.checks.map(c => `<li>${esc(c)}</li>`).join("")}</ul></section>` : ""}
      ${p.rows.filter(x => x.kind === "state").map(x => `<section class="fsec"><h3>${icon("state")}그때의 state</h3>${rowHtml(x).replace(/^.*?<dd>/s, "").replace("</dd>", "")}</section>`).join("")}
      ${p.raw ? `<details class="rx-raw"><summary>원래 오류 보기</summary><pre>${esc(p.raw)}</pre></details>` : ""}${runReply(r)}${ans}${runSignals(r.signals)}</div>`];
  return [`${icon(r.status === "done" ? "check" : "stop")}<h2>${runWord[r.status]}</h2><div class="act"><span class="chip num">${rpSecs(r.seconds)}</span></div>`, `<div class="rx-p">
      ${ans || `<p class="muted">${r.status === "stopped" ? "실행 프로세스를 끝냈습니다." : "답변으로 볼 수 있는 값을 찾지 못했습니다. 아래 단계나 API 응답에서 확인하세요."}</p>`}
      <div class="chips"><span class="chip num">단계 ${T.steps}</span><span class="chip num">LLM ${T.llm}번</span><span class="chip num">토큰 ${rpNum(T.tin + T.tout)}</span>${T.tool ? `<span class="chip num">Tool ${T.tool}번</span>` : ""}${T.http ? `<span class="chip num">HTTP ${T.http}번</span>` : ""}</div>
      <p class="qhelp">${r.status === "done" ? "답이 맞는지는 판정하지 않습니다. " : ""}지도 아래의 단계를 누르면 들어온 값, 바뀐 state, 프롬프트와 답을 볼 수 있습니다.</p>${runSignals(r.signals)}${runReply(r)}${r.id ? `<p><button class="btn sm" data-rxdel="${esc(r.id)}">${icon("trash")}이 기록 삭제</button></p>` : ""}</div>`];
}
const rpStep = rpDetail;
rpDetail = function (head, body) {
  if (RUN.tab === "step" && RP.order.length && !runLive()) {
    rpStep(head, body); body._rx = "";
    head.querySelector(".act")?.insertAdjacentHTML("afterbegin", `<button class="btn sm" data-rx="run">${icon("back")}결과로</button>`);
    return;
  }
  if (RUN.tab === "env" && RUN.st?.on) {  // its pieces are redrawn one by one: run_env.js
    const h = panelEnvHead(); if (head._rx !== h) { head.innerHTML = h; head._rx = h; }
    if (body._tab !== "env") { body._rx = ""; body._tab = "env"; }
    evPaint(body); return;
  }
  const [h, b] = !RUN.st ? ["<h2>실행</h2>", `<div class="rx-p"><p class="muted">${esc(RUN.err || "불러오는 중입니다.")}</p></div>`] : !RUN.st.on ? panelOff() : RUN.tab === "form" ? panelForm() : RUN.tab === "run" && RUN.run ? panelRun() : panelConn();
  const err = RUN.err && RUN.st ? `<p class="callout bad rx-err1" role="alert">${icon("warn")}${esc(RUN.err)}</p>` : "", html = err + b;
  if (head._rx !== h) { head.innerHTML = h; head._rx = h; }
  if (body._rx === html) return;
  // an answer being typed, the scroll position and the focus survive a redraw
  const was = body.querySelector("#rxAsk"), top = body.scrollTop, same = body._tab === RUN.tab, keep = same && RUN.tab === "run" && was && RUN.run?.ask && was.dataset.id === RUN.run.ask.id;
  const id = document.activeElement?.id, log = body.querySelector(".rx-log"), atEnd = !log || body.scrollHeight - body.scrollTop - body.clientHeight < 60;
  const kept = keep ? [...was.childNodes] : null, foc = keep && was.contains(document.activeElement) ? document.activeElement : null;
  body.innerHTML = html; body._rx = html; body._tab = RUN.tab;
  const now = body.querySelector("#rxAsk");
  if (now && RUN.run?.ask) { now.dataset.id = RUN.run.ask.id; if (kept) { now.replaceChildren(...kept); foc?.focus(); } else { body.scrollTop = 0; $("#rxAskT")?.focus({ preventScroll: true }); runShow(); return; } }
  body.scrollTop = !same ? 0 : now && !RUN.run?.ask && runLive() && atEnd ? body.scrollHeight : top;
  if (same && id && !keep) document.getElementById(id)?.focus({ preventScroll: true });
};
function runBarDraw() {
  const old = $("#rxBar"), html = runBar(); if (!old || old._h === html) return;
  const f = document.activeElement, key = f && old.contains(f) ? f.id || f.dataset.rx : "", sel = f?.id === "rxQ" ? [f.selectionStart, f.selectionEnd] : null;
  old.outerHTML = html; const n = $("#rxBar"); n._h = html;
  if (key) { const t = document.getElementById(key) || n.querySelector(`[data-rx="${key}"]`) || n.querySelector('[data-rx="stop"], #rxGo'); t?.focus(); if (sel && t.id === "rxQ") t.setSelectionRange(...sel); }
}
renderReplayMap = function () {
  const g = G[S.graph] || M.graphs[0];
  $("#v-map").innerHTML = `${runBar()}
    <div class="work" id="work"><div class="panel lp"><div class="panel-h">${icon("graph")}<h2>Flow</h2><span class="muted hint-sm">${esc(displayName(g))}</span>
        <div class="act">${dirSeg(g.id)}<button class="icon-btn bigx" id="bigClose" title="크게 보기 닫기 (Esc · F)" aria-label="크게 보기 닫기" onclick="setBig(false)">${icon("x")}</button><button class="icon-btn" title="오른쪽 패널 접기 (${esc(KEYS.detail)})" aria-label="오른쪽 패널 접기" onclick="toggleDetail()"><svg class="i" style="transform:scaleX(-1)"><use href="#i-side"/></svg></button></div></div>
        <div class="flowbox"><div class="scroll fscroll" id="flowScroll"><div class="diagram" id="diagram"></div></div>
          <div class="zoom" role="group" aria-label="Zoom"><button id="zOut" aria-label="Zoom out">−</button><button id="zPct" title="Fit to panel" class="num zpct">100%</button><button id="zIn" aria-label="Zoom in">+</button><button id="zFit" title="Fit">${icon("fit")}Fit</button><button id="zAll" title="그래프 전체를 한 화면에">전체</button><button id="zReset" hidden>레이아웃 초기화</button></div></div>
        ${rpTimeline()}</div>
      <div class="split" id="split" role="separator" aria-orientation="vertical" aria-label="왼쪽·오른쪽 폭 조절 (더블클릭: 기본값)" tabindex="0"></div>
      <div class="panel rp" id="rp"></div></div>`;
  $("#rxBar")._h = runBar();
  const src = flowSource(RP.order.length ? rpGraph(g) : g, g.id);
  Object.assign(FLOW, { el: $("#diagram"), pct: $("#zPct"), fitBtn: $("#zFit"), allBtn: $("#zAll"), reset: $("#zReset"), src });
  zoomWire(FLOW, $("#zIn"), $("#zOut")); splitDrag($("#split")); rpStepsBtn();
  RUN.drawn = src;
  FLOW.drawn = drawDiagram(src);
  renderRight();
};
// stacked (narrow) layout: the panel is under the map, so what asks for the person comes into view
function runShow() { if ($("#work") && getComputedStyle($("#work")).display !== "grid") $("#rp").scrollIntoView({ block: "start" }); }
function runDraw(all) {
  if (S.tab !== "map" || !$("#rxBar")) return;
  if (RUN.tab !== "step" && S.sub) { S.sub = null; S.subNode = null; all = true; }
  if (RP.order.length && mermaidGhost()) { renderReplayMap(); return; }
  runBarDraw();
  if (all) renderRight(); else rpDetail($("#detailHead") || $("#dHead"), $("#detail") || $("#dBody"));
  applyReplay(FLOW);
  const tl = $("#rpTl"), html = rpTimeline(); if (tl && tl.outerHTML !== html) { const x = tl.querySelector(".segs")?.scrollLeft; tl.outerHTML = html; const s = $("#rpTl .segs"); if (s) s.scrollLeft = runLive() ? s.scrollWidth : x || 0; rpStepsBtn(); }
}
// a node that ran but is not on this map: drawn once, as in Trace replay
function mermaidGhost() { const n = RP.missing.nodes.length + RP.missing.edges.length; if (n === (RUN.ghosts || 0)) return false; RUN.ghosts = n; return n > 0; }

// ---- clicks, typing, keys
async function runSet(kind, keys, on) { await runApi("allow", { kind, keys, on }); await runCheck(); }
$("#app").addEventListener("submit", (e) => { if (e.target.id === "rxBar") { e.preventDefault(); if (!runLive()) runStart(); } });
$("#app").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-rx], [data-rxa], [data-rxo], [data-rxcode], [data-rxallow], [data-rxforget], [data-rxunseen], [data-rxrec], [data-rxdel], [data-rxnode]");
  if (!b) return;
  const d = b.dataset;
  if (d.rxcode) { lgsCode?.dock?.(d.rxcode, +d.line || null, true); return; }
  if (d.rxallow) return runSet("address", [d.rxallow], true);
  if (d.rxforget) return runSet("address", [d.rxforget], false);
  if (d.rxunseen) { await runApi("allow", { kind: "unseen", keys: [d.rxunseen], on: false }); RUN.st.unseen = RUN.st.unseen.filter(k => k !== d.rxunseen); return runDraw(); }
  if (d.rxo) return runAnswer(RX_OPTS[+d.rxo][1]);
  if (d.rxa) {
    if (d.rxa !== "own") return runAnswer({ yes: true, no: false, always: "always" }[d.rxa]);
    const v = $("#rxOwn").value; if (!v.trim()) { $("#rxOwn").focus(); return; }
    let out = v; if (/^\s*[\[{]/.test(v)) try { out = JSON.parse(v); } catch { toast("JSON 형식이 아닙니다"); return; }
    return runAnswer(out);
  }
  if (d.rxnode) { const s = RP.steps.find(x => x.node === d.rxnode); if (s) rpGo(RP.order.indexOf(s.id)); return; }
  if (d.rxrec) { const j = await runApi("record", { id: d.rxrec }, true); if (j.error) return toast(j.error); if (runLive()) return toast("실행이 끝난 뒤에 열 수 있습니다"); RUN.tab = "run"; runTake(j); runDraw(true); return; }
  if (d.rxdel) { const j = await runApi("delete", { id: d.rxdel }); if (j.recent) RUN.st.recent = j.recent; toast(j.ok ? "기록을 삭제했습니다" : "삭제하지 못했습니다");
    if (RUN.run?.id === d.rxdel) { RUN.run = null; Object.assign(RP, { steps: [], order: [], main: [], missing: { nodes: [], edges: [] } }); rpPos = 0; RUN.tab = "form"; renderReplayMap(); } else runDraw(); return; }
  const a = d.rx;
  if (a === "stop") return runStop();
  if (a === "close") { if (runLive()) await runStop(); parent.postMessage({ lgs: "run-end" }, location.origin); return; }
  if (a === "check") return runCheck();
  if (a === "off" && RUN.st.env && (RUN.st.env.typed || RUN.st.env.keep)) { EV.off = true; runDraw(); $("#evWipe")?.focus(); return; }
  if (a === "off") return runOff(false);
  if (a === "on") { b.disabled = true; RUN.st = await runApi("on", { on: true }); runReset(); await runLoad(); $("#rxQ")?.focus(); return; }
  if (a === "approve" || a === "approve-run") { await runSet("address", runUnseen().map(r => r.key), true); if (a === "approve-run") runStart({ ...RUN.go, conn: true }); return; }
  if (a === "run-anyway") return runStart({ ...RUN.go, conn: true });
  if (["env", "form", "conn", "run"].includes(a)) { RUN.tab = a; RUN.err = ""; EV.off = EV.want = false; if (a !== "conn") RUN.want = false; if (a === "run" && RUN.run) runTake(RUN.run); window.lgsCode?.undock?.(); if (UI.detailCollapsed) toggleDetail(); runDraw(true); runShow(); }
});
$("#app").addEventListener("input", (e) => {
  const d = e.target.dataset, x = runEntry(), f = x && runForm(x); if (!f) return;
  if (e.target.id === "rxQ") { f.values[x.question] = e.target.value; const t = document.getElementById("rxf-" + x.question); if (t) t.value = e.target.value; }
  else if (d.rxv !== undefined) { if (e.target.value === "" && e.target.tagName === "SELECT") delete f.values[d.rxv]; else f.values[d.rxv] = e.target.value; if (d.rxv === x.question) $("#rxQ").value = e.target.value; }
  else if (d.rxhead !== undefined) f.heads[d.rxhead].value = e.target.value;
  else if (d.rxenv !== undefined) f.heads[d.rxenv].env = e.target.value.trim();
});
$("#app").addEventListener("change", async (e) => {
  const t = e.target, d = t.dataset;
  if (t.id === "rxEntry") { RUN.entry = t.value; runDraw(); $("#rxEntry")?.focus(); }
  else if (d.rxby !== undefined) { runForm(runEntry()).heads[d.rxby].by = t.value; runDraw(); $(`#rxh-${CSS.escape(d.rxby)}`)?.focus(); }
  else if (d.rxreal !== undefined) { await runApi("allow", { kind: "real", keys: [d.rxreal], on: !!t.value }); RUN.conn.rows.forEach(r => { if (r.key === d.rxreal) r.real = !!t.value; }); }
  else if (d.rxtrace !== undefined) { const j = await runApi("options", { tracing: !!t.value }); RUN.st.tracing = j.tracing; runDraw(); }
  else if (d.rxlimit !== undefined) { const j = await runApi("options", { limits: { ...RUN.st.limits, [d.rxlimit]: +t.value } }); if (j.limits) { RUN.st.limits = j.limits; runDraw(); } }
});
$("#app").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && e.target.id === "rxOwn") { e.preventDefault(); $('[data-rxa="own"]').click(); }
});
document.addEventListener("keydown", (e) => {  // Esc in a step: back to the result, unless something is open over it
  if (e.key !== "Escape" || RUN.tab !== "step" || S.tab !== "map" || isBig() || window.lgsCode?.docked?.() || $("#results.open, #verPop.on, #setPop.on, #gPop.on") || e.target.closest?.("input, textarea, select")) return;
  $('#detailHead [data-rx="run"], #dHead [data-rx="run"], .rx-st')?.click();
}, true);
setInterval(() => {  // the seconds move between two events
  if (runLive() && !RUN.run.ask) { RUN.run.active += 1; if (S.tab === "map" && RUN.tab === "run" && $("#detailHead")) rpDetail($("#detailHead"), $("#detail")); }
}, 1000);
addEventListener("beforeunload", () => { RUN.form = {}; });
/*__RUN_ENV_JS__*/
runLoad();
