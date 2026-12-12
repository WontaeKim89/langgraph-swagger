// The in-app chat ("화면에 묻기"): asks the user's own Claude Code about what is on screen.
// Loaded after app.html's script, so its helpers ($, $$, esc, ic, morph, api, toast, ago, S,
// openCode, rebuildOrRefresh, CV, modalKind, sheetOpen, MOD, isMac) are in scope.
(() => {
  const C = {
    open: false, mode: "float", x: null, y: null, w: 420, h: 640,
    path: null, st: null, conv: null, ver: -1, polling: false,
    snap: null, pinned: null, off: false, removed: new Set(),
    applied: {}, aiMsg: null, pop: null, ac: null, openSteps: new Set(), hint: null, lastSel: null,
    sending: false,
  };
  const frame = () => $("#map");
  const map = () => { try { return frame()?.contentWindow?.lgsMap || null; } catch { return null; } };
  const MODELS = { sonnet: ["Sonnet", "빠르고 크레딧을 덜 써요"], opus: ["Opus", "더 깊게 따져요. 크레딧을 더 써요"] };
  const VIEW_KO = { "Map": "지도", "State": "State", "Tools": "Tools", "Model calls": "Model calls", "Entry points": "Entry points", "Coverage": "Coverage", "Human-in-the-loop": "HITL", "HTTP endpoints": "HTTP" };
  const VIEW_ID = { map: "Map", state: "State", tools: "Tools", llm: "Model calls", entry: "Entry points", audit: "Coverage", hitl: "Human-in-the-loop", http: "HTTP endpoints" };
  const q = (o) => Object.entries(o).map(([k, v]) => `${k}=${encodeURIComponent(v ?? "")}`).join("&");
  const post = (route, body) => fetch(route, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).then((r) => r.json()).catch(() => ({ error: "앱 서버에 연결하지 못했어요" }));

  // ---------------------------------------------------------------- mount
  document.body.insertAdjacentHTML("beforeend", `
    <button class="cpill" id="cpill" hidden aria-label="화면에 묻기 (${MOD}K)">${ic("spark", "spark")}<span>화면에 묻기</span><kbd>${MOD}K</kbd></button>
    <div class="chint" id="chint" hidden></div>
    <section class="chat" id="chat" hidden role="dialog" aria-label="화면에 묻기">
      <div class="grip" data-dir="w"></div><div class="grip" data-dir="n"></div><div class="grip" data-dir="nw"></div><div class="grip" data-dir="sw"></div>
      <header class="ch-h" id="ch-h"></header>
      <div class="cnotes" id="cnotes"></div>
      <div class="ctx" id="ctx"></div>
      <div class="cbody" id="cbody" aria-live="polite"></div>
      <div class="ccomp" id="ccomp">
        <div class="cin" id="cin"><span class="mini-l">${ic("spark", "spark")}</span><textarea id="cq" rows="1" placeholder="이 화면에 대해 물어보세요" aria-label="질문"></textarea>
          <button class="csend" id="csend" aria-label="보내기">${ic("up")}</button>
          <span class="mini-r"><button class="icon-btn" data-c="expand" title="펼치기" aria-label="펼치기">${ic("expand")}</button><button class="icon-btn" data-c="close" title="닫기 (${MOD}K)" aria-label="닫기">${ic("x")}</button></span></div>
        <div class="cmeta" id="cmeta"></div>
      </div>
    </section>`);
  const el = { pill: $("#cpill"), hint: $("#chint"), chat: $("#chat"), head: $("#ch-h"), notes: $("#cnotes"), ctx: $("#ctx"), body: $("#cbody"), comp: $("#ccomp"), cin: $("#cin"), q: $("#cq"), send: $("#csend"), meta: $("#cmeta") };

  // ---------------------------------------------------------------- server state
  const repo = () => (typeof S !== "undefined" && S && S.current ? S.current : null);
  async function load(fresh) {
    const p = repo(); if (!p) return;
    const st = await fetch(`/api/chat/state?${q({ path: p.path, conv: C.conv || "" })}`).then((r) => r.json()).catch(() => null);
    if (!st || repo()?.path !== p.path) return;
    if (st.ui && !load.ui) { load.ui = true; Object.assign(C, pickUI(st.ui)); }
    if (!C.conv && !C.fresh && st.convs?.length) { C.conv = st.convs[0].id; return load(fresh); }  // back to the last conversation
    C.st = st; C.ver = st.ver;
    if (st.busy && st.conv) poll();
    render();
    if (fresh && st.login?.running) watchLogin();
  }
  const pickUI = (u) => { const o = Object.fromEntries(Object.entries(u).filter(([k, v]) => v !== null && v !== undefined && k !== "prev")); if (u.prev) o.prevMode = u.prev; return o; };
  async function poll() {
    if (C.polling) return;
    C.polling = true;
    try {
      while (C.path && C.st) {
        const p = C.path;
        const st = await fetch(`/api/chat/poll?${q({ path: p, ver: C.ver, conv: C.conv || "" })}`).then((r) => r.json()).catch(() => null);
        if (!st || C.path !== p) break;
        C.st = { ...C.st, ...st }; C.ver = st.ver;
        applyActions();
        render();
        if (!st.busy) break;
      }
    } finally { C.polling = false; }
  }
  let saveT = 0;
  function saveUI() { clearTimeout(saveT); saveT = setTimeout(() => post("/api/chat/ui", { mode: C.mode, prev: C.prevMode, x: C.x, y: C.y, w: C.w, h: C.h }), 400); }

  // ---------------------------------------------------------------- open / close / layout
  function toggle(force) {
    const want = force ?? !C.open;
    if (want && !frame()) return;
    C.open = want;
    if (want) { C.pop = null; load(true); requestAnimationFrame(() => el.q.focus()); }
    else closeAC();
    place(); render();
  }
  function bounds() {  // the map area: below the top bar, above the footer
    const bar = $(".bar")?.getBoundingClientRect(), foot = $("#foot");
    const top = bar ? bar.bottom : 0, bottom = innerHeight - (foot && !foot.hidden ? foot.getBoundingClientRect().height : 0);
    return { top, bottom, left: 0, right: innerWidth };
  }
  function place() {
    const show = !!frame();
    el.pill.hidden = !show || C.open;
    el.chat.hidden = !show || !C.open;
    document.body.classList.toggle("chat-docked", show && C.open && C.mode === "dock");
    document.documentElement.style.setProperty("--chat-w", `${Math.round(C.w)}px`);
    const b = bounds();
    el.pill.style.bottom = `${innerHeight - b.bottom + 20}px`;
    el.hint.style.bottom = `${innerHeight - b.bottom + 70}px`;
    el.chat.classList.toggle("dock", C.mode === "dock");
    el.chat.classList.toggle("mini", C.mode === "mini");
    const s = el.chat.style;
    if (C.mode === "dock") {
      C.w = Math.min(Math.max(C.w, 340), innerWidth * 0.6);
      Object.assign(s, { left: `${innerWidth - C.w}px`, top: `${b.top}px`, width: `${C.w}px`, height: `${b.bottom - b.top}px` });
      return;
    }
    const w = Math.min(Math.max(C.w, 340), innerWidth - 32);
    const h = C.mode === "mini" ? null : Math.min(Math.max(C.h, 300), b.bottom - b.top - 32);
    const x = C.x ?? innerWidth - w - 22;
    const y = C.mode === "mini" ? b.bottom - 22 - (el.chat.offsetHeight || 112) : C.y ?? b.bottom - h - 22;
    Object.assign(s, {
      width: `${w}px`, height: h ? `${h}px` : "auto",
      left: `${Math.min(Math.max(8, x), innerWidth - w - 8)}px`,
      top: `${Math.min(Math.max(b.top + 8, y), b.bottom - (h || 60) - 8)}px`,
    });
  }
  function setMode(m) { if (m === "mini" && C.mode !== "mini") C.prevMode = C.mode; C.mode = m; if (m !== "float") { C.x = C.y = null; } C.pop = null; place(); render(); saveUI(); }
  addEventListener("resize", place);
  // drag the header (floating) and resize from the edges
  el.chat.addEventListener("pointerdown", (e) => {
    const grip = e.target.closest(".grip");
    const head = !grip && e.target.closest("#ch-h") && !e.target.closest("button");
    if (e.button !== 0 || !(grip || (head && C.mode === "float"))) return;
    const r = el.chat.getBoundingClientRect(), x0 = e.clientX, y0 = e.clientY, dir = grip?.dataset.dir || "move";
    el.chat.setPointerCapture(e.pointerId); el.chat.classList.add("dragging");
    const move = (ev) => {
      const dx = ev.clientX - x0, dy = ev.clientY - y0;
      if (dir === "move") { C.x = r.left + dx; C.y = r.top + dy; }
      if (dir.includes("w")) { C.w = r.width - dx; if (C.mode !== "dock") C.x = r.right - Math.max(340, C.w); }
      if (dir.includes("n")) { C.h = r.height - dy; C.y = r.bottom - Math.max(300, C.h); }
      if (dir === "sw") { C.h = r.height + dy; C.y = r.top; }
      place();
    };
    const up = () => { el.chat.classList.remove("dragging"); el.chat.removeEventListener("pointermove", move); saveUI(); };
    el.chat.addEventListener("pointermove", move);
    el.chat.addEventListener("pointerup", up, { once: true });
    el.chat.addEventListener("pointercancel", up, { once: true });
  });

  // ---------------------------------------------------------------- screen context
  function snapshot() { const m = map(); try { return m ? m.snapshot() : null; } catch { return null; } }
  function context() {  // what goes with the question: layers 1-2, minus what the user took out
    if (C.off) return {};
    const s = structuredClone(C.pinned || C.snap || {});
    if (s.visible) s.visible = s.visible.filter((v) => !C.removed.has("v:" + v));
    if (s.selected && C.removed.has("sel")) delete s.selected;
    if (s.hovered && C.removed.has("hov")) delete s.hovered;
    s.source_reading = srcOn() ? "on" : "off";
    return s;
  }
  function whereHTML(s) {
    if (!s) return `<span class="muted">지도를 불러오는 중</span>`;
    const parts = [esc(VIEW_KO[s.view] || s.view)];
    if (s.view === "Map" || s.graph) parts.push(esc(s.graph));
    let tail = "";
    if (s.selected) tail = ` › <b>${esc(s.selected.name)}</b> 선택`;
    else if (s.filter && typeof s.filter === "object") { const f = Object.values(s.filter).filter(Boolean); if (f.length) tail = ` · 필터 <b>${esc(f.join(", "))}</b>`; }
    else if (s.filter) tail = ` · 필터 <b>${esc(s.filter)}</b>`;
    if (s.focus) tail += " · 포커스";
    return parts.join(" › ") + tail;
  }
  const whereText = (s) => whereHTML(s).replace(/<[^>]+>/g, "").replace(/&gt;/g, ">").replace(/&amp;/g, "&");
  function renderCtx() {
    const s = C.pinned || C.snap;
    if (C.off) {
      morph(el.ctx, `<div class="ctx-h">${ic("eye")}<span class="lab">맥락 없음</span><span class="where">화면과 상관없는 일반 질문으로 보내요</span>
        <button class="icon-btn" data-c="ctx-on" title="화면 맥락 다시 붙이기" aria-label="화면 맥락 다시 붙이기">${ic("refresh")}</button></div>`);
      el.ctx.className = "ctx off"; return;
    }
    el.ctx.className = `ctx${C.pinned ? " pinned" : ""}`;
    const chips = [];
    if (s?.selected && !C.removed.has("sel")) chips.push(`<button class="cchip hot" data-rm="sel" title="맥락에서 빼기">${esc(s.selected.name)}</button>`);
    if (s?.hovered && !C.removed.has("hov")) chips.push(`<button class="cchip" data-rm="hov" title="마우스를 올린 항목 · 맥락에서 빼기">${ic("pointer")}${esc(s.hovered.name)}</button>`);
    const vis = (s?.visible || []).filter((v) => v !== s?.selected?.name && v !== s?.hovered?.name && !C.removed.has("v:" + v));
    vis.slice(0, 4).forEach((v) => chips.push(`<button class="cchip" data-rm="v:${esc(v)}" title="맥락에서 빼기">${esc(v)}</button>`));
    const more = vis.length - 4 + (s?.visible_total ? s.visible_total - s.visible.length : 0);
    if (more > 0) chips.push(`<span class="cchip meta">+${more}</span>`);
    if (s?.map_commit) chips.push(`<span class="cchip meta">${ic("git")}지도 ${esc(s.map_commit)}</span>`);
    if (srcOn()) chips.push(`<span class="cchip meta">${ic("code")}소스 읽기 켜짐</span>`);  // off: the notice above says so
    morph(el.ctx, `<div class="ctx-h">${ic("eye")}<span class="lab">보고 있는 것</span><span class="where" title="${esc(whereText(s))}">${whereHTML(s)}</span>
      <button class="icon-btn" data-c="pin" aria-pressed="${!!C.pinned}" title="${C.pinned ? "고정 풀기 (화면을 따라가요)" : "이 맥락 고정 (다른 화면으로 가도 유지)"}" aria-label="맥락 고정">${ic("pin")}</button>
      <button class="icon-btn" data-c="ctx-off" title="맥락 없이 묻기" aria-label="맥락 없이 묻기">${ic("x")}</button></div>
      <div class="chips">${chips.join("")}</div>`);
  }
  // follow the screen while the chat is open (and hint at a selection while it is closed)
  setInterval(() => {
    place();
    if (!frame()) { if (C.open) { C.open = false; place(); } return; }
    const s = snapshot();
    const k = JSON.stringify(s);
    if (k !== C.snapKey) {
      C.snapKey = k; C.snap = s;
      const sel = s?.selected?.kind === "node" ? s.selected.name : null;
      if (sel && sel !== C.lastSel && !C.open) showHint(sel);
      C.lastSel = sel;
      if (C.open) { renderCtx(); if (!curConv()?.messages?.length) renderBody(); }
    }
    const p = repo();
    if (p && p.path !== C.path) {  // another project: its own conversations, settings, layout
      C.path = p.path; C.st = null; C.conv = null; C.ver = -1; C.pinned = null; C.removed.clear(); C.applied = {}; C.aiMsg = null; C.fresh = false;
      if (C.open) load(true); else load();
    }
  }, 600);
  function showHint(name) {
    clearTimeout(C.hintT);
    el.hint.innerHTML = `<code>${esc(name)}</code> 에 대해 물어보세요`;
    el.hint.hidden = false; el.hint.style.animation = "none"; void el.hint.offsetWidth; el.hint.style.animation = "";
    C.hintT = setTimeout(() => { el.hint.hidden = true; }, 3000);
  }

  // ---------------------------------------------------------------- AI marks on the map
  function applyActions() {
    const conv = curConv(); if (!conv) return;
    conv.messages.forEach((m, i) => {
      if (m.role !== "assistant" || m.status !== "run") return;
      const key = conv.id + ":" + i;
      const done = C.applied[key] || 0;
      (m.actions || []).slice(done).forEach((a) => {
        const mm = map(); if (!mm) return;
        if (a.kind === "highlight") { mm.highlight(a.graph, a.nodes, a.edges); C.aiMsg = key; }
        else if (a.kind === "focus") mm.focus(a.graph, a.node);
      });
      C.applied[key] = (m.actions || []).length;
    });
  }
  function clearAI() { const had = map()?.clearAI(); C.aiMsg = null; renderBody(); return had; }
  function reapply(key) {
    const [cid, i] = key.split(":"); const m = curConv()?.id === cid && curConv().messages[+i];
    const a = [...(m?.actions || [])].reverse().find((x) => x.kind === "highlight");
    if (a && map()?.highlight(a.graph, a.nodes, a.edges)) { C.aiMsg = key; renderBody(); }
  }

  // ---------------------------------------------------------------- render
  const curConv = () => C.st?.conv || null;
  const srcOn = () => !!C.st?.settings?.source;
  const busy = () => !!C.st?.busy;
  function render() {
    if (!C.open || !C.st) { el.pill.classList.toggle("busy", busy()); if (C.open) renderHead(); return; }
    renderHead(); renderNotes(); renderCtx(); renderBody(); renderComp();
  }
  function renderHead() {
    const conv = curConv();
    const model = C.st?.settings?.model || "sonnet";
    const mini = C.mode === "mini";
    let pop = "";
    if (C.pop === "hist") {
      const list = C.st?.convs || [];
      pop = `<div class="cpop" role="menu"><button class="it" data-c="new">${ic("plus")}<span class="t"><b>새 대화</b></span><kbd>${MOD}N</kbd></button><hr>
        <div class="lbl">이 레포의 대화</div>${list.length ? list.map((c) => `<div class="it${c.id === C.conv ? " cur" : ""}" role="menuitem" tabindex="0" data-conv="${esc(c.id)}">${ic("chat")}<span class="t"><b>${esc(c.title)}</b><span>${esc(ago(c.updated))}</span></span>
          <button class="icon-btn del" data-del="${esc(c.id)}" title="이 대화 지우기" aria-label="이 대화 지우기">${ic("x")}</button></div>`).join("") : `<div class="empty">아직 대화가 없어요</div>`}</div>`;
    } else if (C.pop === "model") {
      pop = `<div class="cpop" role="menu" style="right:76px"><div class="lbl">모델 · 이 레포에서 기억해요</div>${Object.entries(MODELS).map(([k, [n, d]]) =>
        `<button class="it${k === model ? " cur" : ""}" data-model="${k}">${ic(k === model ? "check" : "spark")}<span class="t"><b>${n}</b><span>${d}</span></span></button>`).join("")}</div>`;
    } else if (C.pop === "more") {
      const lay = (m, label, svg) => `<button data-mode="${m}" aria-pressed="${C.mode === m}">${svg}${label}</button>`;
      pop = `<div class="cpop" role="menu"><div class="lbl">창 배치</div><div class="lays">
          ${lay("float", "떠 있기", `<svg viewBox="0 0 44 28" fill="none" stroke="currentColor"><rect x=".5" y=".5" width="43" height="27" rx="4" opacity=".5"/><rect x="25" y="5" width="15" height="19" rx="2.5" fill="currentColor" fill-opacity=".18"/></svg>`)}
          ${lay("dock", "오른쪽에 붙이기", `<svg viewBox="0 0 44 28" fill="none" stroke="currentColor"><rect x=".5" y=".5" width="43" height="27" rx="4" opacity=".5"/><path d="M28 .5h12a3.5 3.5 0 0 1 3.5 3.5v20a3.5 3.5 0 0 1-3.5 3.5H28z" fill="currentColor" fill-opacity=".18"/></svg>`)}
          ${lay("mini", "한 줄로 접기", `<svg viewBox="0 0 44 28" fill="none" stroke="currentColor"><rect x=".5" y=".5" width="43" height="27" rx="4" opacity=".5"/><rect x="17" y="19" width="23" height="5" rx="2.5" fill="currentColor" fill-opacity=".18"/></svg>`)}
        </div><hr>
        <button class="it" data-c="src" role="menuitemcheckbox" aria-checked="${srcOn()}">${ic("code")}<span class="t"><b>소스 읽기 허용</b><span>${srcOn() ? "필요한 줄만, 한 번에 최대 200줄" : "지도 구조만으로 답해요"}</span></span><span class="sw${srcOn() ? " on" : ""}"></span></button>
        <button class="it" data-c="new">${ic("plus")}<span class="t"><b>새 대화</b></span><kbd>${MOD}N</kbd></button>
        ${C.aiMsg || map()?.hasAI() ? `<button class="it" data-c="clear-ai">${ic("eraser")}<span class="t"><b>지도 표시 지우기</b></span><kbd>Esc</kbd></button>` : ""}</div>`;
    }
    morph(el.head, `${ic("spark", "spark")}<div class="ch-title"><b>화면에 묻기</b><span>${esc(conv ? conv.title : mini ? "질문을 입력하세요" : "새 대화")}</span></div>
      ${mini ? "" : `<button class="mpick" data-c="model" aria-haspopup="menu" aria-expanded="${C.pop === "model"}" title="모델">${MODELS[model][0]}${ic("chev")}</button>
      <button class="icon-btn" data-c="hist" aria-pressed="${C.pop === "hist"}" title="이전 대화" aria-label="이전 대화">${ic("clock")}</button>
      <button class="icon-btn" data-c="more" aria-pressed="${C.pop === "more"}" title="설정" aria-label="설정">${ic("dots")}</button>`}
      <button class="icon-btn" data-c="${mini ? "expand" : "mini"}" title="${mini ? "펼치기" : "한 줄로 접기"}" aria-label="${mini ? "펼치기" : "접기"}">${ic(mini ? "expand" : "minus2")}</button>
      <button class="icon-btn" data-c="close" title="닫기 (${MOD}K)" aria-label="닫기">${ic("x")}</button>${pop}`);
  }
  function renderNotes() {
    const n = [];
    const a = C.st.auth || {};
    const s = C.snap;
    if (s?.map_commit && C.st.head) {
      const mc = s.map_commit.split(" ")[0];
      if (mc && mc !== "no" && !C.st.head.startsWith(mc.slice(0, 7)) && !mc.startsWith(C.st.head)) {
        n.push(`<div class="cnote">${ic("alert")}<span class="g"><b>지도가 레포보다 오래됐어요</b> <span class="mono">지도 ${esc(mc)} · HEAD ${esc(C.st.head)}</span></span><button class="btn" data-c="rebuild">다시 그리기</button></div>`);
      }
    }
    if (a.installed && !a.logged_in && curConv()) n.push(`<div class="cnote">${ic("key")}<span class="g"><b>Claude 로그인이 풀렸어요</b></span><button class="btn" data-c="login">다시 로그인</button></div>`);
    if (C.st.settings.source === false) n.push(`<div class="cnote info">${ic("lock")}<span class="g"><b>이 레포는 소스 읽기가 꺼져 있어요</b> · 지도 구조만으로 답해요</span><button class="btn" data-c="src">켜기</button></div>`);
    el.notes.hidden = !n.length || C.mode === "mini" || gate();
    morph(el.notes, n.join(""));
    el.ctx.hidden = C.mode === "mini" || !!gate();
  }
  const gate = () => {
    const a = C.st?.auth || {};
    if (!a.installed) return "install";
    if (!a.logged_in && !curConv()) return "login";
    if (C.st.settings.source === undefined) return "source";
    return null;
  };
  function gateHTML(g) {
    if (g === "install") return `<div class="cgate"><span class="badge">${ic("terminal")}</span><h3>Claude Code 가 필요해요</h3>
      <p>이 채팅은 이 Mac 에 설치된 Claude Code 를 엔진으로 써요. 설치한 뒤 다시 확인을 눌러 주세요.</p>
      <div class="cmd"><span>curl -fsSL https://claude.ai/install.sh | bash</span><button class="icon-btn" data-copy="curl -fsSL https://claude.ai/install.sh | bash" title="복사" aria-label="설치 명령 복사">${ic("copy")}</button></div>
      <button class="btn primary lg" data-c="recheck">${ic("refresh")}다시 확인</button>
      <span class="fine"><a href="https://docs.anthropic.com/en/docs/claude-code/setup" target="_blank" rel="noopener">설치 방법 보기</a> · 지도 만들기는 Claude 없이도 그대로 돼요</span></div>`;
    if (g === "login") {
      const L = C.st.login || {};
      return `<div class="cgate"><span class="badge">${ic("spark")}</span><h3>Claude 계정을 연결하세요</h3>
        <p>이 Mac 의 Claude Code 로그인을 그대로 써요. API 키는 필요 없어요.</p>
        ${L.running ? `<span class="wait"><span class="spin"></span>브라우저에서 로그인을 마치면 자동으로 넘어가요</span>${L.url ? `<span class="fine">브라우저가 안 열렸다면 <a href="${esc(L.url)}" target="_blank" rel="noopener">로그인 페이지 열기</a></span>` : ""}`
          : `<button class="btn primary lg" data-c="login">${ic("key")}Claude 로 로그인</button>`}
        <span class="fine">답변은 Claude 구독의 Agent SDK 월 크레딧에서 차감돼요. 앱은 토큰을 읽거나 저장하지 않아요.</span></div>`;
    }
    const pub = C.st.public;
    const rec = pub ? "on" : "off";
    return `<div class="cgate"><span class="badge">${ic("lock")}</span><h3>소스 코드를 읽어도 될까요?</h3>
      <p>${pub ? "공개 GitHub 레포예요." : pub === false ? "공개 레포가 아니에요. 회사 코드라면 끄는 걸 권해요." : "레포 공개 여부를 확인하지 못했어요."} 이 레포에서 한 번만 묻고, 설정에서 언제든 바꿀 수 있어요.</p>
      <div class="srcq">
        <label><input type="radio" name="src" value="on" ${rec === "on" ? "checked" : ""}><span><b>소스 읽기 허용 ${rec === "on" ? `<span class="rec">권장</span>` : ""}</b><small>근거가 필요할 때 해당 줄만 읽어요 (한 번에 최대 200줄, 레포 밖은 못 봐요). 읽은 줄은 Claude 로 전송돼요.</small></span></label>
        <label><input type="radio" name="src" value="off" ${rec === "off" ? "checked" : ""}><span><b>지도만 사용 ${rec === "off" ? `<span class="rec">권장</span>` : ""}</b><small>노드·간선·state·tool 구조만으로 답해요. 코드는 나가지 않아요.</small></span></label>
      </div>
      <button class="btn primary lg" data-c="src-set">계속</button></div>`;
  }
  const SUGS = {
    node: (n) => [[`<code>${esc(n)}</code> 다음엔 어디로 가고, 언제 갈라져?`, `\`${n}\` 다음엔 어디로 가고, 언제 갈라져?`, "route"],
      [`<code>${esc(n)}</code> 를 고치면 영향받는 노드는?`, `\`${n}\` 를 고치면 영향받는 노드는 어디야? 지도에 표시해줘`, "graph"],
      [`<code>${esc(n)}</code> 가 읽고 쓰는 state 를 정리해줘`, `\`${n}\` 가 읽고 쓰는 state 필드를 정리해줘`, "state"]],
    Map: () => [["이 그래프의 흐름을 단계별로 설명해줘", "이 그래프의 흐름을 START 부터 END 까지 단계별로 설명해줘", "route"],
      ["LLM 을 호출하는 노드를 지도에 표시해줘", "LLM 을 호출하는 노드를 찾아서 지도에 표시해줘", "graph"],
      ["사람 확인(HITL)이 끼는 지점이 있어?", "사람 확인(interrupt, HITL)이 끼는 지점이 있어? 어느 노드야?", "alert"]],
    Tools: (s) => [["실제로 호출되지 않는 tool 이 있어?", "이 화면의 tool 중 바인딩만 되고 실제로 호출되지 않는 게 있어?", "tool"],
      [s?.selected ? `<code>${esc(s.selected.name)}</code> 는 어느 노드에서 불려?` : "HTTP 를 부르는 tool 은 어떤 노드가 써?", s?.selected ? `\`${s.selected.name}\` 는 어느 노드에서 불려? 지도에 표시해줘` : "HTTP 를 부르는 tool 은 어떤 노드가 써?", "route"],
      ["tool 이 가장 많은 에이전트는?", "tool 이 가장 많은 에이전트는 어디고, 각각 몇 개야?", "graph"]],
    State: (s) => [[s?.selected ? `<code>${esc(s.selected.name)}</code> 는 누가 쓰고 누가 읽어?` : "여러 노드가 같이 쓰는 필드는?", s?.selected ? `\`${s.selected.name}\` 는 누가 쓰고 누가 읽어?` : "여러 노드가 같이 쓰는 state 필드는 뭐야?", "state"],
      ["쓰기만 하고 아무도 안 읽는 필드가 있어?", "쓰기만 하고 아무 노드도 읽지 않는 state 필드가 있어?", "alert"],
      ["messages 는 어디서 바뀌어?", "messages 필드는 어느 노드에서 바뀌어?", "route"]],
    other: () => [["이 화면을 한 줄로 요약해줘", "지금 보고 있는 화면을 요약해줘", "eye"],
      ["모델을 부르는 곳을 그래프별로 정리해줘", "모델(LLM)을 부르는 곳을 그래프별로 정리해줘", "graph"],
      ["가장 복잡한 노드는 어디야?", "호출이 가장 많은 노드 3개와 이유를 알려줘", "route"]],
  };
  function emptyHTML() {
    const s = C.snap;
    const sel = s?.selected?.kind === "node" ? s.selected.name : null;
    const list = sel ? SUGS.node(sel) : (SUGS[s?.view] || SUGS.other)(s);
    return `<div class="cempty"><div class="hi"><span class="av">${ic("spark")}</span><div><b>지금 화면에 대해 물어보세요</b><span>${esc(whereText(s))} 를 보고 있어요</span></div></div>
      <div class="sugs">${list.map(([h, t, i]) => `<button class="sug" data-ask="${esc(t)}">${ic(i)}<span>${h}</span>${ic("right")}</button>`).join("")}</div>
      <div class="tips"><span><kbd>@</kbd> 노드·tool·state 이름 넣기</span><span>${ic("pointer")}지도의 노드를 입력창으로 끌어 놓기</span><span>노드 우클릭 → 바로 묻기</span></div></div>`;
  }
  function renderBody() {
    if (!C.open || !C.st) return;
    if (C.mode === "mini") { el.body.hidden = true; return; }
    el.body.hidden = false;
    const g = gate();
    const conv = curConv();
    const stick = el.body.scrollHeight - el.body.scrollTop - el.body.clientHeight < 60;
    if (g) morph(el.body, gateHTML(g));
    else if (!conv || !conv.messages.length) morph(el.body, emptyHTML());
    else morph(el.body, conv.messages.map((m, i) => (m.role === "user" ? userHTML(m) : answerHTML(m, conv.id + ":" + i, i))).join(""));
    if (stick || busy()) el.body.scrollTop = el.body.scrollHeight;
  }
  const userHTML = (m) => `<div class="mu"><div class="bub">${esc(m.text)}</div>${m.shown?.where ? `<span class="seen">${ic("eye")}${esc(m.shown.where)}</span>` : ""}</div>`;
  const argText = (inp) => Object.values(inp || {}).map((v) => (Array.isArray(v) ? v.join(", ") : v)).filter((v) => v !== "" && v != null).join(" · ");
  const stepHTML = (s) => `<div class="step ${s.status}"><i></i><b>${esc(s.name)}</b><span class="a">${esc(argText(s.input))}</span></div>`;
  function answerHTML(m, key, i) {
    const run = m.status === "run";
    const steps = m.steps || [];
    let st = "";
    if (steps.length && run) st = `<div class="steps">${steps.map(stepHTML).join("")}</div>`;
    else if (steps.length) {
      const open = C.openSteps.has(key);
      st = `<div class="steps done${open ? " open" : ""}"><button class="ssum" data-steps="${key}" aria-expanded="${open}">${ic("tool")}도구 ${steps.length}번 사용${ic("chev")}</button><div class="list">${steps.map(stepHTML).join("")}</div></div>`;
    }
    // the caret sits at the end of the last line being written (inside its paragraph or list item)
    const text = m.text ? md(run ? m.text + "\u2063" : m.text).replace("\u2063", `<span class="caret"></span>`) : "";
    const caret = "";
    const thinking = run && !m.text ? `<span class="thinking"><span class="dots"><i></i><i></i><i></i></span>${steps.length ? "지도를 살펴보는 중…" : "thinking…"}</span>` : "";
    const acts = actsHTML(m, key);
    const err = m.status === "error" ? `<div class="merr">${ic("alert")}<span>${esc(m.error || "답을 받지 못했어요")}</span><button class="btn" data-retry="${i}">다시 시도</button></div>` : "";
    const stop = m.status === "stopped" ? `<span class="mstop">${ic("stop")}여기서 멈췄어요</span>` : "";
    const warn = m.warn ? `<div class="cnote">${ic("alert")}<span class="g">${esc(m.warn)}</span></div>` : "";
    const foot = m.status === "done" ? `<div class="mfoot"><button class="icon-btn" data-copy-msg="${i}" title="복사" aria-label="답 복사">${ic("copy")}</button><button class="icon-btn" data-retry="${i}" title="다시 답하기" aria-label="다시 답하기">${ic("refresh")}</button>
      <span class="sp">${MODELS[m.model]?.[0] || ""}${m.ms ? ` · ${(m.ms / 1000).toFixed(1)}초` : ""}</span></div>` : "";
    return `<div class="ma"><div class="ma-h"><span class="av">${ic("spark")}</span><b>Claude</b></div>${warn}${st}${text || caret ? `<div class="md">${text}${caret}</div>` : ""}${thinking}${acts}${err}${stop}${foot}</div>`;
  }
  function actsHTML(m, key) {
    const a = m.actions || [];
    if (!a.length) return "";
    const out = [];
    const hl = [...a].reverse().find((x) => x.kind === "highlight");
    if (hl) {
      const on = C.aiMsg === key;
      out.push(on ? `<button class="act" data-clear-ai title="이 답이 칠한 표시를 지워요 (Esc)">${ic("eraser")}지도 표시 지우기 · ${hl.nodes.length}개</button>`
        : `<button class="act off" data-reapply="${key}" title="이 답의 표시를 지도에 다시 칠해요">${ic("brush")}지도에 다시 표시</button>`);
    }
    a.filter((x) => x.kind === "focus").slice(-1).forEach((x) => out.push(`<button class="act go" data-focus="${esc(x.node)}" data-graph="${esc(x.graph)}">${ic("target")}${esc(x.node)} 로 이동함</button>`));
    a.filter((x) => x.kind === "open_view").forEach((x) => out.push(`<button class="act go" data-view="${esc(x.view)}" data-filter="${esc(x.filter)}">${esc(VIEW_ID[x.view] || x.view)}${x.filter ? ` · ${esc(x.filter)}` : ""} 에서 보기${ic("right")}</button>`));
    a.filter((x) => x.kind === "show_code").forEach((x) => out.push(`<button class="act go" data-file="${esc(x.file)}" data-line="${x.line}">${ic("code")}${esc(x.file)}:${x.line} 열기</button>`));
    return `<div class="acts">${out.join("")}</div>`;
  }
  // markdown, small: paragraphs, lists, **bold**, `code`, code fences, ### headings, tables. Names become chips.
  let NAMES = null;
  function names() {
    if (!NAMES || NAMES.path !== C.path) {
      const list = map()?.names() || [];
      NAMES = { path: C.path, list, by: new Map(list.map((x) => [x.name, x.kind])) };
      if (!list.length) NAMES.path = null;  // the map was not ready: ask again next time
    }
    return NAMES;
  }
  function inline(s) {
    const N = names().by;
    const parts = s.split(/(`[^`\n]+`)/g);
    return parts.map((p) => {
      if (/^`[^`]+`$/.test(p)) {
        const t = p.slice(1, -1), kind = N.get(t);
        const f = t.match(/^([\w./-]+\.\w+):(\d+)(?:-\d+)?$/);
        if (f) return `<button class="fref" data-file="${esc(f[1])}" data-line="${f[2]}">${esc(t)}</button>`;
        if (kind) return `<button class="nref ${kind}" data-ref="${esc(t)}" data-kind="${kind}">${esc(t)}</button>`;
        return `<code>${esc(t)}</code>`;
      }
      return esc(p)
        .replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>")
        .replace(/(^|[\s(])((?:[\w.-]+\/)*[\w.-]+\.(?:py|ts|js|json|yaml|yml|toml|md)):(\d+)(?:-\d+)?/g, (_, pre, f, __, l) => `${pre}<button class="fref" data-file="${f}" data-line="${l}">${f}:${l}</button>`)
        .replace(/[(（]\s*(추정|guess)\s*[)）]/gi, '<em class="guess">$1</em>');
    }).join("");
  }
  function md(text) {
    const out = [], lines = text.replace(/\r/g, "").split("\n");
    let list = null, para = [], i = 0;
    const flush = () => { if (para.length) { out.push(`<p>${inline(para.join(" "))}</p>`); para = []; } if (list) { out.push(`<${list.t}>${list.items.map((x) => `<li>${inline(x)}</li>`).join("")}</${list.t}>`); list = null; } };
    while (i < lines.length) {
      const l = lines[i];
      if (/^```/.test(l)) { flush(); const buf = []; i++; while (i < lines.length && !/^```/.test(lines[i])) buf.push(lines[i++]); out.push(`<pre><code>${esc(buf.join("\n"))}</code></pre>`); i++; continue; }
      if (/^\s*\|.*\|\s*$/.test(l) && /^\s*\|[\s:|-]+\|\s*$/.test(lines[i + 1] || "")) {
        flush(); const row = (x) => x.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
        const h = row(l); i += 2; const rows = [];
        while (i < lines.length && /^\s*\|/.test(lines[i])) rows.push(row(lines[i++]));
        out.push(`<table><thead><tr>${h.map((c) => `<th>${inline(c)}</th>`).join("")}</tr></thead><tbody>${rows.map((r) => `<tr>${r.map((c) => `<td>${inline(c)}</td>`).join("")}</tr>`).join("")}</tbody></table>`);
        continue;
      }
      const hm = l.match(/^#{1,6}\s+(.*)/);
      const lm = l.match(/^\s*(?:([-*•])|(\d+)[.)])\s+(.*)/);
      if (hm) { flush(); out.push(`<h3>${inline(hm[1])}</h3>`); }
      else if (lm) { const t = lm[1] ? "ul" : "ol"; if (para.length) { out.push(`<p>${inline(para.join(" "))}</p>`); para = []; } if (!list || list.t !== t) { if (list) flush(); list = { t, items: [] }; } list.items.push(lm[3]); }
      else if (!l.trim()) flush();
      else if (list && /^\s{2,}/.test(l)) list.items[list.items.length - 1] += " " + l.trim();
      else { if (list) flush(); para.push(l.trim()); }
      i++;
    }
    flush();
    return out.join("");
  }
  function renderComp() {
    const g = gate(), b = busy();
    el.comp.hidden = !!g;  // first run: the card above is the only thing to do
    el.q.disabled = !!g;
    el.q.placeholder = g ? "위에서 먼저 설정을 마쳐 주세요" : C.mode === "mini" ? "화면에 대해 묻기…  (@ 로 이름 넣기)" : "이 화면에 대해 물어보세요";
    el.send.classList.toggle("stop", b);
    el.send.innerHTML = ic(b ? "stop" : "up");
    el.send.setAttribute("aria-label", b ? "멈추기 (Esc)" : "보내기 (Enter)");
    el.send.disabled = !b && (!!g || !el.q.value.trim());
    morph(el.meta, b ? `<span class="thinking"><span class="dots"><i></i><i></i><i></i></span>답하는 중</span><span class="sp"></span><span><kbd>Esc</kbd> 멈추기</span>`
      : `<span>${esc(MODELS[C.st?.settings?.model || "sonnet"][0])} · ${srcOn() ? "소스 읽기 켜짐" : "지도만 사용"}</span><span class="sp"></span><span><kbd>Enter</kbd> 보내기</span><span><kbd>⇧Enter</kbd> 줄바꿈</span>`);
    grow();
  }
  function grow() { el.q.style.height = "30px"; el.q.style.height = `${Math.min(132, el.q.scrollHeight)}px`; }

  // ---------------------------------------------------------------- actions
  async function send(text) {
    text = (text ?? el.q.value).trim();
    if (!text || busy() || gate() || C.sending) return;
    C.sending = true;
    const p = repo();
    const ctx = context();
    const shown = { where: C.off ? "맥락 없음" : whereText(C.pinned || C.snap) };
    el.q.value = ""; closeAC(); renderComp();
    const j = await post("/api/chat/send", { path: p.path, conv: C.conv || "", text, screen: ctx, shown });
    C.sending = false;
    if (j.error) {
      if (j.need) { await load(); return; }
      toast(j.error, "alert"); el.q.value = text; renderComp(); return;
    }
    C.conv = j.conv; C.fresh = false;
    await load();
    poll();
  }
  async function stop() { if (!busy()) return; await post("/api/chat/stop", { path: C.path }); }
  function newConv() { C.conv = null; C.fresh = true; C.pop = null; C.applied = {}; if (C.aiMsg) clearAI(); load(); el.q.focus(); }
  async function login() {
    const j = await post("/api/chat/login", {});
    if (j.error) { toast(j.error, "alert"); return; }
    await load(); watchLogin();
  }
  async function watchLogin() {  // the browser login finishes in Claude Code; we only ask "logged in yet?"
    if (watchLogin.on) return; watchLogin.on = true;
    for (let n = 0; n < 150 && C.path; n++) {
      await new Promise((r) => setTimeout(r, 2000));
      const a = await post("/api/chat/auth", {});
      if (a.logged_in) { toast("Claude 계정을 연결했어요"); break; }
      await load();
      if (!C.st?.login?.running) break;
    }
    watchLogin.on = false; load();
  }
  async function setSettings(kw) { const j = await post("/api/chat/settings", { path: C.path, ...kw }); if (j.settings && C.st) C.st.settings = { model: "sonnet", ...j.settings }; render(); }
  function retry(i) {
    const conv = curConv(); if (!conv) return;
    const u = [...conv.messages.slice(0, i)].reverse().find((m) => m.role === "user");
    if (u) send(u.text);
  }
  function insertName(name) {
    const t = el.q, v = t.value, at = t.selectionStart ?? v.length;
    const before = v.slice(0, at).replace(/@[\w.-]*$/, ""), add = `@${name} `;
    t.value = before + add + v.slice(at);
    t.focus(); const c = before.length + add.length; t.setSelectionRange(c, c);
    closeAC(); renderComp();
  }

  // @ autocomplete
  function closeAC() { C.ac = null; $(".cac", el.comp)?.remove(); }
  function updateAC() {
    const t = el.q, m = t.value.slice(0, t.selectionStart).match(/(?:^|\s)@([\w.-]*)$/);
    if (!m) return closeAC();
    const w = m[1].toLowerCase();
    const list = names().list.filter((x) => x.name.toLowerCase().includes(w))
      .sort((a, b) => (a.name.toLowerCase().startsWith(w) ? 0 : 1) - (b.name.toLowerCase().startsWith(w) ? 0 : 1) || a.name.length - b.name.length).slice(0, 8);
    if (!list.length) return closeAC();
    C.ac = { list, i: Math.min(C.ac?.i || 0, list.length - 1) };
    const hl = (s) => { const k = s.toLowerCase().indexOf(w); return k < 0 || !w ? esc(s) : esc(s.slice(0, k)) + `<mark>${esc(s.slice(k, k + w.length))}</mark>` + esc(s.slice(k + w.length)); };
    const html = list.map((x, i) => `<button class="${i === C.ac.i ? "on" : ""}" data-ac="${i}"><span class="k">${{ node: "node", tool: "tool", state: "state" }[x.kind]}</span>${hl(x.name)}<span class="s">${esc(x.sub || "")}</span></button>`).join("");
    let box = $(".cac", el.comp);
    if (!box) { box = document.createElement("div"); box.className = "cac"; box.setAttribute("role", "listbox"); el.comp.appendChild(box); }
    morph(box, html);
  }
  el.q.addEventListener("input", () => { updateAC(); renderComp(); });
  el.q.addEventListener("click", updateAC);
  el.q.addEventListener("keydown", (e) => {
    if (C.ac) {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); C.ac.i = (C.ac.i + (e.key === "ArrowDown" ? 1 : -1) + C.ac.list.length) % C.ac.list.length; updateAC(); return; }
      if (e.key === "Enter" || e.key === "Tab") { e.preventDefault(); insertName(C.ac.list[C.ac.i].name); return; }
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeAC(); return; }
    }
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); }
  });
  el.comp.addEventListener("mousedown", (e) => { const b = e.target.closest("[data-ac]"); if (b) { e.preventDefault(); insertName(C.ac.list[+b.dataset.ac].name); } });
  el.send.addEventListener("click", () => (busy() ? stop() : send()));

  // clicks inside the window
  el.chat.addEventListener("click", async (e) => {
    const t = e.target.closest("button, [data-conv]");
    if (!t) { if (C.pop && !e.target.closest(".cpop")) { C.pop = null; renderHead(); } return; }
    const d = t.dataset;
    if (d.del) { e.stopPropagation(); await post("/api/chat/delete", { path: C.path, conv: d.del }); if (d.del === C.conv) C.conv = null; return load(); }
    if (d.conv) { C.conv = d.conv; C.pop = null; C.applied = {}; if (C.aiMsg) clearAI(); return load(); }
    if (d.model) { C.pop = null; return setSettings({ model: d.model }); }
    if (d.mode) return setMode(d.mode);
    if (d.rm) { C.removed.add(d.rm); return renderCtx(); }
    if (d.ask !== undefined) return send(d.ask);
    if (d.steps) { C.openSteps.has(d.steps) ? C.openSteps.delete(d.steps) : C.openSteps.add(d.steps); return renderBody(); }
    if (d.ref) return d.kind === "node" ? map()?.focus(null, d.ref) : map()?.openView(d.kind === "tool" ? "tools" : "state", d.ref);
    if (d.file) { CV.jump = true; return openCode(d.file, Number(d.line) || null); }
    if (d.focus) return map()?.focus(d.graph, d.focus);
    if (d.view) return map()?.openView(d.view, d.filter);
    if ("clearAi" in d) return clearAI();
    if (d.reapply) return reapply(d.reapply);
    if (d.retry) return retry(+d.retry);
    if (d.copyMsg) { navigator.clipboard?.writeText(curConv()?.messages[+d.copyMsg]?.text || ""); return toast("답을 복사했어요"); }
    if (d.copy) { navigator.clipboard?.writeText(d.copy); return toast("복사했어요"); }
    const c = d.c;
    if (!c) return;
    if (["hist", "model", "more"].includes(c)) { C.pop = C.pop === c ? null : c; return renderHead(); }
    C.pop = null;
    if (c === "close") return toggle(false);
    if (c === "mini") return setMode("mini");
    if (c === "expand") return setMode(C.prevMode || "float");
    if (c === "new") return newConv();
    if (c === "pin") { C.pinned = C.pinned ? null : structuredClone(C.snap); return renderCtx(); }
    if (c === "ctx-off") { C.off = true; return renderCtx(); }
    if (c === "ctx-on") { C.off = false; C.removed.clear(); return renderCtx(); }
    if (c === "src") return setSettings({ source: !srcOn() });
    if (c === "src-set") return setSettings({ source: $("input[name=src]:checked", el.body)?.value === "on" });
    if (c === "login") return login();
    if (c === "recheck") { await post("/api/chat/auth", {}); return load(); }
    if (c === "rebuild") return rebuildOrRefresh();
    if (c === "clear-ai") return clearAI();
  });
  el.chat.addEventListener("keydown", (e) => { const r = e.target.closest("[data-conv]"); if (r && e.key === "Enter") r.click(); });
  // node chips in answers light up their node on the map
  el.body.addEventListener("mouseover", (e) => { const b = e.target.closest(".nref.node"); if (b) map()?.glow(b.dataset.ref); });
  el.body.addEventListener("mouseout", (e) => { if (e.target.closest(".nref.node")) map()?.glow(null); });
  el.pill.addEventListener("click", () => toggle(true));

  // keys: ⌘K toggles, ⌘N new conversation (inside the chat), Esc stops / clears marks / closes
  function esc_() {
    if (C.ac) { closeAC(); return true; }
    if (C.pop) { C.pop = null; renderHead(); return true; }
    if (busy()) { stop(); return true; }
    if (map()?.hasAI()) { clearAI(); return true; }
    if (C.open) { toggle(false); return true; }
    return false;
  }
  addEventListener("keydown", (e) => {
    const mod = e.metaKey || e.ctrlKey;
    if (!frame() || modalKind || sheetOpen || (CV.open && !$("#cv").hidden)) return;
    if (mod && e.code === "KeyK") { e.preventDefault(); toggle(); return; }
    if (mod && e.code === "KeyN" && C.open && el.chat.contains(document.activeElement)) { e.preventDefault(); newConv(); return; }
    if (e.key === "Escape" && (C.open || map()?.hasAI())) {
      if (esc_()) { e.preventDefault(); e.stopImmediatePropagation(); }
    }
  }, true);  // capture: decide before the code viewer's own Esc closes it
  // the map (iframe) calls these
  window.lgsChat = {
    toggle: () => toggle(),
    esc: () => (C.open || map()?.hasAI() ? esc_() : false),
    askAbout(name) { if (!C.open) toggle(true); C.pinned = null; C.removed.clear(); C.off = false; insertName(name); },
    dragOver(x, y) {
      const r = el.cin.getBoundingClientRect();
      const on = C.open && !el.chat.hidden && x >= r.left - 12 && x <= r.right + 12 && y >= r.top - 16 && y <= r.bottom + 12;
      el.cin.classList.toggle("drop", on);
      return on;
    },
    dropNode(x, y, name) { const on = this.dragOver(x, y); el.cin.classList.remove("drop"); if (on) insertName(name); return on; },
  };
  load();
})();
