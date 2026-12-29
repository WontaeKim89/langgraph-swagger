// 상세설명 on the Versions screen (lgs app only): one merge explained as a document by the user's own AI (explain.py).
// The button in the PR card starts it or opens the kept document; the window lies over the Versions view. Nothing is
// made without a click. The document is drawn by the server (explain_page.py) and shown in a frame that runs no script.
(() => {
  if (!window.lgsMap || new URLSearchParams(location.search).get("embed") || new URLSearchParams(location.search).get("ver")) return;
  const E = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const I = (n, cls = "i") => `<svg class="${cls}" aria-hidden="true"><use href="#i-${n}"/></svg>`;
  const PATH = new URLSearchParams(location.search).get("path") || "", TOKEN = window.LGS_EXPLAIN || "";
  const chat = () => { try { return parent !== window ? parent.lgsChat : null; } catch { return null; } };
  const D = { docs: [], job: null, ended: {}, policy: "allow" };  // the server's answer
  const W = { on: false, list: false, key: "", label: "", title: "", need: null, src: null, html: "" };  // the window
  const doc = (key) => D.docs.find((x) => x.key === key);
  const mine = () => (D.job?.mine ? D.job : null);
  const when = (t) => { const d = new Date(t * 1000), p = (n) => String(n).padStart(2, "0"); return Date.now() - d < 60e3 ? "방금" : `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`; };

  async function call(name, body) {
    const opt = { headers: { "X-LGS-Explain": TOKEN } };
    if (body) Object.assign(opt, { method: "POST", body: JSON.stringify({ path: PATH, ...body }) }, { headers: { ...opt.headers, "Content-Type": "application/json" } });
    return fetch(`/api/explain/${name}${body ? "" : `?path=${encodeURIComponent(PATH)}`}`, opt).then((r) => r.json()).catch(() => ({ error: "앱 서버에 연결하지 못했습니다" }));
  }
  let timer = 0, seq = 0;
  async function load() {
    clearTimeout(timer);
    const id = ++seq, was = mine(), j = await call("state");
    if (id !== seq) return;
    if (!j.error) Object.assign(D, j);
    sync();
    if (was && !j.error && mine()?.key !== was.key) finished(was);
    if (D.job) timer = setTimeout(load, 1000);  // only while one is being made
  }
  function finished(was) {  // the window shows it by itself when it is open on that document
    const end = D.ended[was.key], made = doc(was.key);
    if (W.on && !W.list && W.key === was.key && S.tab === "versions") return;
    if (end?.kind === "cancel" || (!made && !end)) return;
    const title = end ? `${was.label} 설명자료를 만들지 못했습니다` : `${was.label} 상세설명을 만들었습니다`;
    say(title, was.key);
    try { parent.lgsNotify?.log({ sec: "git", level: end ? "warn" : "info", title, text: end ? "" : made.title || "", acts: [["보기", `map:explain:${was.key}`]] }, PATH); } catch {}
  }

  // ---- what the Versions screen shows of it (changes.js calls these while drawing)
  function btn(key, label, title) {
    const at = `data-xd="${E(key)}" data-label="${E(label)}" data-title="${E(title)}"`;
    if (!key) return "";
    if (mine()?.key === key) return `<button class="btn sm xd-btn" ${at}><span class="spin sm"></span>만드는 중</button>`;
    if (doc(key)) return `<button class="btn sm xd-btn made" ${at} title="이미 만든 문서를 엽니다. AI 를 쓰지 않습니다">${I("okc")}상세설명 보기</button>`;
    return `<button class="btn sm xd-btn" ${at} title="${D.policy === "deny" ? "팀 옵션으로 AI 사용이 꺼져 있습니다" : "AI 로 이 변경의 설명 문서를 만듭니다"}">${I("sparkc", "i spark")}상세설명</button>`;
  }
  const button = (r, a) => (a ? btn(`${a}-${r.sha}`, r.pr ? `#${r.pr}` : r.short, r.title) : "");
  const mark = (r) => mine()?.key.endsWith(r.sha) ? `<span class="xd-mark" title="상세설명 만드는 중"><span class="spin sm"></span></span>`
    : D.docs.some((x) => x.b === r.sha) ? `<span class="xd-mark" title="상세설명 있음">${I("file")}</span>` : "";
  const foot = () => `<button class="lnk" data-xl>만든 상세설명 ${D.docs.length}개</button><span>AI 없이 코드 비교로 만든 문장</span>`;
  function sync() {
    const b = $("#cPR .xd-btn");
    if (b) { const h = btn(b.dataset.xd, b.dataset.label, b.dataset.title); if (b._h !== h) { const f = b === document.activeElement; b.outerHTML = h; const n = $("#cPR .xd-btn"); n._h = h; if (f) n.focus(); } }
    window.lgsVersionsRepaint?.();
    win();
  }

  // ---- the window
  const B = (k, t, cls = "", ic = "") => `<button class="btn sm ${cls}" data-x="${k}">${ic ? I(ic) : ""}${t}</button>`;
  const msg = (cls, ic, h, body, acts) => `<div class="xd-mid ${cls}"><div class="xd-msg"><div class="hd ${cls}">${I(ic)}<h3>${h}</h3></div>${body}<div class="xd-acts">${acts}</div></div></div>`;
  function runHtml(j) {
    const steps = [["변경 내용 모으기", j.source ? `PR 본문, ${j.files ? `파일 ${j.files}개의 ` : ""}diff, 바뀐 함수를 부르는 곳, 이후 커밋` : "PR 본문, 지도 비교 (코드는 보내지 않음)"],
      [`${E(j.model || "AI")} 이 쓰는 중`, ""], ["구조, 길이, 말투 검사", j.fixing ? "맞지 않는 곳이 있어서 AI 가 고쳐 쓰는 중입니다" : "맞지 않으면 AI 가 한 번만 고쳐 씁니다"], ["이 컴퓨터에 저장", ""]];
    return `<div class="xd-mid"><div class="xd-run" role="status"><h3>AI를 활용하여 해당 개발분에 대한 설명자료를 생성하고 있습니다...</h3><div class="lgs-bar"></div>
      <ul class="xd-steps">${steps.map(([a, b], i) => `<li class="${i < j.step ? "ok" : i === j.step ? "now" : "wait"}"><span class="m">${i < j.step ? I("okc") : i === j.step ? `<span class="spin sm"></span>` : ""}</span><span>${a}${b ? `<small>${b}</small>` : ""}</span><span class="t"></span></li>`).join("")}</ul>
      <div class="xd-end"><span>창을 닫아도 계속 만듭니다. 끝나면 알림으로 알려드립니다.</span>${B("cancel", "취소")}</div></div></div>`;
  }
  // how far it got and with what; the same line is in app.log
  const facts = (x) => x.step ? `<dl class="xd-facts">${[["멈춘 단계", x.step], ["AI", x.model], ["CLI", (x.cli || "").replace(" CLI", "")], ["걸린 시간", x.sec < 60 ? `${x.sec}초` : `${Math.floor(x.sec / 60)}분 ${x.sec % 60}초`]].filter(([, v]) => v).map(([k, v]) => `<div><dt>${k}</dt><dd>${E(v)}</dd></div>`).join("")}</dl>` : "";
  function endHtml(x) {
    if (x.kind === "limit") {
      const u = x.usage || {}, left = u.resetsAt ? Math.max(0, Math.round((u.resetsAt * 1000 - Date.now()) / 3600e3)) : null;
      return msg("warn", "clock", "이 계정의 사용 한도를 다 썼습니다", `<p>${left != null ? `${u.rateLimitType === "seven_day" ? "주간" : "5시간"} 한도 · ${left < 1 ? "1시간 안에" : `${left}시간 뒤`} 초기화됩니다. ` : ""}설명자료는 저장하지 않았습니다.</p>${x.text ? `<pre>${E(x.text)}</pre>` : ""}${facts(x)}`, B("other", "다른 AI 연결", "pri") + B("start", "다시 시도"));
    }
    if (x.kind === "login") return msg("warn", "linkc", E(x.text), `<p>다시 로그인하면 <b>${E(W.label)}</b> 설명자료를 바로 만들기 시작합니다.</p>`, B("other", "다시 로그인", "pri") + B("close", "닫기"));
    if (x.kind === "install") return msg("bad", "xc", E(x.text), `<p>CLI 를 설치하거나 다른 AI 를 연결한 다음 다시 만들어 주세요.</p>`, B("other", "AI 연결", "pri") + B("close", "닫기"));
    if (x.kind === "cancel") return msg("", "info", "만들기를 취소했습니다", `<p>취소하기 전까지 쓴 AI 사용량은 되돌릴 수 없습니다.</p>`, B("start", "다시 만들기", "pri") + B("close", "닫기"));
    return msg("bad", "xc", "설명자료를 만들지 못했습니다", `<pre>${E(x.text)}</pre>${[x.hint, x.old].filter(Boolean).map((t) => `<p class="todo">${E(t)}</p>`).join("")}${facts(x)}<p class="muted">문서를 저장하지 않았습니다. 다시 만들면 AI 사용량이 한 번 더 듭니다.</p>`, B("start", "다시 만들기", "pri") + B("close", "닫기"));
  }
  const DENY = () => msg("", "lockc", "이 레포에서는 상세설명을 만들 수 없습니다", `<p>팀 옵션(<span class="mono">.github/langgraph-swagger.yml</span>)에서 AI 사용이 꺼져 있습니다. 코드와 PR 설명을 AI 로 보내지 않습니다.</p>`, B("close", "닫기"));
  function askHtml(n) {  // connected already: what goes out, once per repo (and once per Claude account)
    const who = n.provider === "codex" ? "ChatGPT" : "Claude", rd = (v, t, s) => `<label><input type="radio" name="xdsrc" value="${v}" ${W.src === v ? "checked" : ""}><span><b>${t}</b><small>${s}</small></span></label>`;
    return msg("", "lockc", "AI 에 보낼 내용을 확인해 주세요", `<p>${who} 계정${n.account ? ` <b>${E(n.account)}</b>` : ""} 의 구독 사용량에서 차감됩니다.${n.source == null ? " 보낼 내용은 이 레포에서 한 번만 묻고, 채팅의 소스 읽기 설정과 같이 씁니다." : ""}</p>${
      n.source == null ? `<fieldset class="xd-src" aria-label="보낼 내용">${rd("on", "바뀐 코드까지 보내기", "원인과 동작 경로를 코드로 확인해서 씁니다. .env·키 파일과 비밀 값, 환경변수 값은 빼고 보냅니다.")}${rd("off", "PR 설명과 지도만 보내기", "코드는 나가지 않습니다. 확인 필요 항목이 많아집니다.")}</fieldset>`
        : `<p>${n.source ? "바뀐 코드까지 보냅니다. .env·키 파일과 비밀 값, 환경변수 값은 빼고 보냅니다." : "PR 설명과 지도만 보냅니다. 코드는 나가지 않습니다."}</p>`}`,
      `<button class="btn sm pri" data-x="askok" ${n.source == null && !W.src ? "disabled" : ""}>상세설명 만들기</button>` + B("close", "취소"));
  }
  const NEED = () => msg("need", "linkc", "AI 연결이 필요합니다", chat() ? `<p>상세설명은 이 컴퓨터에 로그인된 Claude 나 ChatGPT 계정으로 만듭니다. 오른쪽 창에서 연결하면 <b>${E(W.label)}</b> 설명자료를 바로 만들기 시작합니다.</p>` : `<p>앱 창에서 AI 를 연결한 다음 다시 만들어 주세요.</p>`, B("close", "취소"));
  const listHtml = () => `<div class="xd-list">${D.docs.length ? `<table><thead><tr><th>머지</th><th>만든 때</th><th>AI</th><th><span class="xd-sr">할 일</span></th></tr></thead><tbody>${D.docs.map((x) => `<tr><td><button class="lnk t" data-xo="${x.key}"><span class="pr">${E(x.label)}</span>${E(x.title)}</button></td><td>${when(x.made)}</td><td>${E(x.model)}</td><td><button class="btn sm" data-xo="${x.key}">열기</button><button class="btn sm" data-xre="${x.key}">다시 만들기</button><button class="btn sm del" data-xdel="${x.key}">삭제</button></td></tr>`).join("")}</tbody></table>` : `<div class="empty">만든 문서가 없습니다.</div>`}
    <p class="xd-note">문서는 이 컴퓨터에만 저장됩니다. 이 프로젝트를 최근 목록에서 지우면 문서도 함께 삭제됩니다.</p></div>`;
  const theme = () => document.documentElement.dataset.theme === "dark" ? "dark" : "light";
  function win() {
    const v = $("#v-versions"); if (!v || S.tab !== "versions") return;
    let el = v.querySelector(".xd-win");
    $$("#v-versions > :not(.xd-win)").forEach((x) => { x.inert = W.on; });
    if (!W.on) { el?.remove(); W.html = ""; return; }
    const d = doc(W.key), j = mine()?.key === W.key ? mine() : null, end = D.ended[W.key];
    let h, frame = "", acts = "", title = `<b class="pr">${E(W.label)}</b><span class="ttl">${E(W.title)}</span>`;
    if (W.list) { h = listHtml(); title = `<b>만든 상세설명 ${D.docs.length}개</b>`; acts = D.docs.length ? B("delall", "모두 삭제", "del", "trashc") : ""; }
    else if (j) h = runHtml(j);
    else if (W.need) h = W.need.need === "deny" ? DENY() : W.need.need === "source" ? askHtml(W.need) : NEED();
    else if (end) h = endHtml(end);
    else if (d) {
      frame = `/api/explain/doc?path=${encodeURIComponent(PATH)}&key=${d.key}&v=${d.made}&theme=${theme()}&t=${encodeURIComponent(TOKEN)}`;
      h = `<iframe title="상세설명" sandbox="allow-same-origin"></iframe>`; title += `<span class="when">${when(d.made)} · ${E(d.model)}</span>`;
      acts = B("re", "다시 만들기", "", "redo") + B("del", "삭제", "del", "trashc");
    } else h = `<div class="xd-mid"><span class="spin"></span></div>`;
    h = `<div class="xd-bar"><span class="g">${title}</span>${acts}${W.list ? "" : B("list", `만든 상세설명 ${D.docs.length}`, "", "file")}<button class="icon-btn" data-x="close" title="닫기 (Esc)" aria-label="닫기">${I("xc")}</button></div>${h}`;
    if (!el) { el = document.createElement("section"); el.className = "xd-win panel"; el.tabIndex = -1; el.setAttribute("role", "dialog"); el.setAttribute("aria-label", "상세설명"); v.appendChild(el); W.html = ""; el.focus({ preventScroll: true }); }
    if (W.html !== h + frame) {  // redrawn only when something changed: the document keeps its place
      const inside = el.contains(document.activeElement);
      el.innerHTML = h; W.html = h + frame;
      if (frame) { const f = el.querySelector("iframe"); f.onload = () => { try { f.contentDocument.addEventListener("keydown", (e) => { if (e.key === "Escape") close(); }); } catch {} }; f.src = frame; }
      if (inside) el.focus({ preventScroll: true });
    }
    if (j) { const t = el.querySelector(".xd-steps .now .t"); if (t) t.textContent = `${j.sec}초 지남`; }
  }
  // the app's theme changed while a document is open
  new MutationObserver(() => { try { const d = $("#v-versions .xd-win iframe")?.contentDocument; if (d) d.documentElement.dataset.theme = theme(); } catch {} }).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });

  function show(key, label, title) { Object.assign(W, { on: true, list: false, key, label, title, need: null }); win(); }
  async function close() {
    const { key, need, list } = W;
    Object.assign(W, { on: false, list: false, need: null }); win();
    if (need && need.need !== "source" && need.need !== "deny") chat()?.connectFor(null);
    if (!list && D.ended[key]) { delete D.ended[key]; await call("clear", { key }); }
    $("#cPR .xd-btn")?.focus();
  }
  async function start(opt = {}) {
    const { key, label } = W;
    W.need = null; delete D.ended[key];
    const j = await call("start", { a: key.slice(0, 40), b: key.slice(41), ...opt });
    if (j.need === "wait") { say(j.error); if (!doc(key)) W.on = false; }
    else if (j.need) { W.need = j; if (W.src == null && j.need === "source" && chat()?.isPublic?.()) W.src = "on"; if (!["deny", "source"].includes(j.need)) connect(j); }
    else if (j.error) D.ended[key] = { kind: "fail", text: j.error };
    else D.job = { key, label, mine: true, step: 0, sec: 0, model: "", source: true };
    if (j.ok) load(); else sync();
  }
  // the chat's own connection screen, holding this document until it is connected or closed
  function connect(need) {
    W.need = need; win();
    const { key, label, title } = W;
    chat()?.connectFor({ label, ask: need.source == null && !need.fixed,
      ready: (source) => { show(key, label, title); start({ confirm: true, ...(source == null ? {} : { source }) }); },
      cancel: () => { if (W.on && W.key === key && W.need) { W.on = false; W.need = null; sync(); } } });
  }
  function ask(h, p, ok, safe, fn) {
    const d = document.createElement("div"), back = document.activeElement; d.className = "xd-dim";
    d.innerHTML = `<div class="xd-dlg" role="alertdialog" aria-modal="true" aria-label="${E(h)}"><h3>${E(h)}</h3><p>${p}</p><div class="xd-acts"><button class="btn sm" data-no>취소</button><button class="btn sm ${safe ? "pri" : "dng"}" data-ok>${ok}</button></div></div>`;
    const end = (go) => { d.remove(); back?.focus?.(); if (go) fn(); };
    d.onclick = (e) => { e.stopPropagation(); if (e.target.closest("[data-ok]")) end(true); else if (e.target === d || e.target.closest("[data-no]")) end(); };
    d.onkeydown = (e) => { if (e.key !== "Tab") return; e.preventDefault(); const b = [...d.querySelectorAll("button")]; b[(b.indexOf(document.activeElement) + 1) % 2].focus(); };
    d._end = end; document.body.appendChild(d); d.querySelector("[data-no]").focus();
  }
  function say(t, key) {
    $(".xd-toast")?.remove();
    const d = document.createElement("div"); d.className = "xd-toast"; d.setAttribute("role", "status");
    d.innerHTML = `${E(t)}${key ? `<button data-xo="${E(key)}">보기</button>` : ""}`; document.body.appendChild(d); setTimeout(() => d.remove(), 5000);
  }
  function open(key) {
    const d = doc(key), last = mine()?.key === key ? mine() : null;
    $(".xd-toast")?.remove();
    if (S.tab !== "versions") go({ tab: "versions" });
    show(key, d?.label || last?.label || W.label || key.slice(41, 48), d?.title || (W.key === key ? W.title : ""));
  }
  const del = (key) => ask(`${doc(key).label} 상세설명을 삭제할까요?`, "되돌릴 수 없습니다. 다시 만들면 AI 사용량이 한 번 더 듭니다.", "삭제", false, async () => { const l = doc(key).label; await call("delete", { key }); if (!W.list) W.on = false; await load(); say(`${l} 상세설명을 삭제했습니다`); });
  const again = (key) => ask(`${doc(key).label} 상세설명을 다시 만들까요?`, "새 문서가 완성되면 지금 문서를 바꿉니다. AI 사용량이 한 번 더 듭니다.", "다시 만들기", true, () => { const d = doc(key); show(key, d.label, d.title); start(); });
  const ACT = {
    close, start: () => start(), askok: () => start({ confirm: true, ...(W.need?.source == null ? { source: W.src === "on" } : {}) }),
    cancel: async () => { await call("cancel", {}); load(); }, list: () => { W.list = true; win(); }, re: () => again(W.key), del: () => del(W.key),
    other: () => { const { key } = W; delete D.ended[key]; call("clear", { key }); connect({ need: "provider", source: true }); },
    delall: () => ask("이 프로젝트의 상세설명을 모두 삭제할까요?", `문서 ${D.docs.length}개를 삭제합니다. 되돌릴 수 없습니다.`, "모두 삭제", false, async () => { await call("delete-all", {}); load(); }),
  };
  document.addEventListener("click", (e) => {
    const t = e.target.closest?.("[data-xd],[data-xl],[data-x],[data-xo],[data-xre],[data-xdel]"); if (!t || t.disabled) return;
    const d = t.dataset;
    if (d.xl !== undefined) { Object.assign(W, { on: true, list: true, need: null }); win(); }
    else if (d.xo) open(d.xo); else if (d.xre) again(d.xre); else if (d.xdel) del(d.xdel);
    else if (d.xd) { show(d.xd, d.label, d.title); if (!doc(d.xd) && mine()?.key !== d.xd && !D.ended[d.xd]) start(); }
    else ACT[d.x]?.();
  });
  document.addEventListener("change", (e) => { if (e.target.name === "xdsrc") { W.src = e.target.value; const b = $('.xd-win [data-x="askok"]'); if (b) b.disabled = false; } });
  addEventListener("keydown", (e) => {  // before the map's own keys
    if (e.key !== "Escape") return;
    const d = $(".xd-dim");
    if (!d && !(W.on && S.tab === "versions")) return;
    e.preventDefault(); e.stopImmediatePropagation();
    if (d) d._end(); else close();
  }, true);
  const act0 = window.lgsNotifyAct;
  window.lgsNotifyAct = (a) => (a.startsWith("explain:") ? open(a.slice(8)) : act0?.(a));
  window.lgsExplain = { button, mark, foot, win };
  load();
})();
