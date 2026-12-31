// The in-app chat ("화면에 묻기"): asks the user's own AI CLI (Claude Code or Codex/ChatGPT,
// picked on first open) about what is on screen.
// Loaded after app.html's script, so its helpers ($, $$, esc, ic, morph, api, toast, ago, S,
// openCode, rebuildOrRefresh, modalKind, MOD, isMac) are in scope.
(() => {
  const C = {
    open: false, mode: "float", x: null, y: null, w: 420, h: 640,
    path: null, st: null, conv: null, ver: -1, polling: false,
    snap: null, pinned: null, off: false, removed: new Set(),
    applied: {}, aiMsg: null, pop: null, ac: null, openSteps: new Set(), hint: null, lastSel: null,
    sending: false, pick: null, switching: false, att: [],
  };
  const frame = () => $("#map");
  const map = () => { try { return frame()?.contentWindow?.lgsMap || null; } catch { return null; } };
  const PROV = { claude: { name: "Claude", full: "Claude (구독 계정)", cli: "Claude Code CLI" }, codex: { name: "ChatGPT", full: "ChatGPT (구독 계정)", cli: "OpenAI Codex CLI" } };
  const provIc = (p, cls = "") => `<svg class="i pv pv-${p} ${cls}" role="img" aria-label="${PROV[p]?.name || ""}"><title>${PROV[p]?.name || ""}</title><use href="#i-${p === "codex" ? "openai" : "claude"}"/></svg>`;
  const modelName = (p, id) => (C.st?.providers?.[p]?.models || []).find((m) => m.id === id)?.name || id || "";
  const VIEW_KO = { "Map": "지도", "State": "State", "Components": "Components", "Entry points": "Entry points", "Inspection": "Inspection" };
  const VIEW_ID = { overview: "Overview", map: "Map", state: "State", components: "Components", entry: "Entry points", refactor: "Inspection", inspection: "Inspection", health: "Map",
    tools: "Components · Tool", llm: "Components · LLM", hitl: "Components · HITL", http: "Components · HTTP", audit: "Map" };
  const q = (o) => Object.entries(o).map(([k, v]) => `${k}=${encodeURIComponent(v ?? "")}`).join("&");
  const post = (route, body) => fetch(route, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).then((r) => r.json()).catch(() => ({ error: "앱 서버에 연결하지 못했습니다" }));

  // ---------------------------------------------------------------- mount
  // provider marks: the official marks, unmodified, only to identify the connected service (trademarks of their owners).
  // Claude: Anthropic's Claude mark in its brand color #D97757 — Simple Icons 16.41.0, slug "claude" (CC0 path data).
  // ChatGPT: OpenAI's logo mark, black on light / white on dark (CSS .pv-codex) — Simple Icons 15.22.0, slug "openai"
  // (CC0 path data; the last release that ships it, the icon was dropped in 16.0.0). Guidelines: https://openai.com/brand
  document.body.insertAdjacentHTML("beforeend", `<svg width="0" height="0" style="position:absolute" aria-hidden="true"><defs>
    <symbol id="i-claude" viewBox="0 0 24 24"><path fill="#D97757" stroke="none" d="m4.7144 15.9555 4.7174-2.6471.079-.2307-.079-.1275h-.2307l-.7893-.0486-2.6956-.0729-2.3375-.0971-2.2646-.1214-.5707-.1215-.5343-.7042.0546-.3522.4797-.3218.686.0608 1.5179.1032 2.2767.1578 1.6514.0972 2.4468.255h.3886l.0546-.1579-.1336-.0971-.1032-.0972L6.973 9.8356l-2.55-1.6879-1.3356-.9714-.7225-.4918-.3643-.4614-.1578-1.0078.6557-.7225.8803.0607.2246.0607.8925.686 1.9064 1.4754 2.4893 1.8336.3643.3035.1457-.1032.0182-.0728-.164-.2733-1.3539-2.4467-1.445-2.4893-.6435-1.032-.17-.6194c-.0607-.255-.1032-.4674-.1032-.7285L6.287.1335 6.6997 0l.9957.1336.419.3642.6192 1.4147 1.0018 2.2282 1.5543 3.0296.4553.8985.2429.8318.091.255h.1579v-.1457l.1275-1.706.2368-2.0947.2307-2.6957.0789-.7589.3764-.9107.7468-.4918.5828.2793.4797.686-.0668.4433-.2853 1.8517-.5586 2.9021-.3643 1.9429h.2125l.2429-.2429.9835-1.3053 1.6514-2.0643.7286-.8196.85-.9046.5464-.4311h1.0321l.759 1.1293-.34 1.1657-1.0625 1.3478-.8804 1.1414-1.2628 1.7-.7893 1.36.0729.1093.1882-.0183 2.8535-.607 1.5421-.2794 1.8396-.3157.8318.3886.091.3946-.3278.8075-1.967.4857-2.3072.4614-3.4364.8136-.0425.0304.0486.0607 1.5482.1457.6618.0364h1.621l3.0175.2247.7892.522.4736.6376-.079.4857-1.2142.6193-1.6393-.3886-3.825-.9107-1.3113-.3279h-.1822v.1093l1.0929 1.0686 2.0035 1.8092 2.5075 2.3314.1275.5768-.3218.4554-.34-.0486-2.2039-1.6575-.85-.7468-1.9246-1.621h-.1275v.17l.4432.6496 2.3436 3.5214.1214 1.0807-.17.3521-.6071.2125-.6679-.1214-1.3721-1.9246L14.38 17.959l-1.1414-1.9428-.1397.079-.674 7.2552-.3156.3703-.7286.2793-.6071-.4614-.3218-.7468.3218-1.4753.3886-1.9246.3157-1.53.2853-1.9004.17-.6314-.0121-.0425-.1397.0182-1.4328 1.9672-2.1796 2.9446-1.7243 1.8456-.4128.164-.7164-.3704.0667-.6618.4008-.5889 2.386-3.0357 1.4389-1.882.929-1.0868-.0062-.1579h-.0546l-6.3385 4.1164-1.1293.1457-.4857-.4554.0608-.7467.2307-.2429 1.9064-1.3114Z"/></symbol>
    <symbol id="i-openai" viewBox="0 0 24 24"><path fill="currentColor" stroke="none" d="M22.2819 9.8211a5.9847 5.9847 0 0 0-.5157-4.9108 6.0462 6.0462 0 0 0-6.5098-2.9A6.0651 6.0651 0 0 0 4.9807 4.1818a5.9847 5.9847 0 0 0-3.9977 2.9 6.0462 6.0462 0 0 0 .7427 7.0966 5.98 5.98 0 0 0 .511 4.9107 6.051 6.051 0 0 0 6.5146 2.9001A5.9847 5.9847 0 0 0 13.2599 24a6.0557 6.0557 0 0 0 5.7718-4.2058 5.9894 5.9894 0 0 0 3.9977-2.9001 6.0557 6.0557 0 0 0-.7475-7.0729zm-9.022 12.6081a4.4755 4.4755 0 0 1-2.8764-1.0408l.1419-.0804 4.7783-2.7582a.7948.7948 0 0 0 .3927-.6813v-6.7369l2.02 1.1686a.071.071 0 0 1 .038.052v5.5826a4.504 4.504 0 0 1-4.4945 4.4944zm-9.6607-4.1254a4.4708 4.4708 0 0 1-.5346-3.0137l.142.0852 4.783 2.7582a.7712.7712 0 0 0 .7806 0l5.8428-3.3685v2.3324a.0804.0804 0 0 1-.0332.0615L9.74 19.9502a4.4992 4.4992 0 0 1-6.1408-1.6464zM2.3408 7.8956a4.485 4.485 0 0 1 2.3655-1.9728V11.6a.7664.7664 0 0 0 .3879.6765l5.8144 3.3543-2.0201 1.1685a.0757.0757 0 0 1-.071 0l-4.8303-2.7865A4.504 4.504 0 0 1 2.3408 7.872zm16.5963 3.8558L13.1038 8.364 15.1192 7.2a.0757.0757 0 0 1 .071 0l4.8303 2.7913a4.4944 4.4944 0 0 1-.6765 8.1042v-5.6772a.79.79 0 0 0-.407-.667zm2.0107-3.0231l-.142-.0852-4.7735-2.7818a.7759.7759 0 0 0-.7854 0L9.409 9.2297V6.8974a.0662.0662 0 0 1 .0284-.0615l4.8303-2.7866a4.4992 4.4992 0 0 1 6.6802 4.66zM8.3065 12.863l-2.02-1.1638a.0804.0804 0 0 1-.038-.0567V6.0742a4.4992 4.4992 0 0 1 7.3757-3.4537l-.142.0805L8.704 5.459a.7948.7948 0 0 0-.3927.6813zm1.0976-2.3654l2.602-1.4998 2.6069 1.4998v2.9994l-2.5974 1.4997-2.6067-1.4997Z"/></symbol>
  </defs></svg>`);
  document.body.insertAdjacentHTML("beforeend", `
    <button class="cpill" id="cpill" hidden aria-label="화면에 묻기 (${MOD}K)">${ic("spark", "spark")}<span>화면에 묻기</span><kbd>${MOD}K</kbd></button>
    <div class="chint" id="chint" hidden></div>
    <section class="chat" id="chat" hidden role="dialog" aria-label="화면에 묻기">
      <div class="grip" data-dir="w"></div><div class="grip" data-dir="n"></div><div class="grip" data-dir="nw"></div><div class="grip" data-dir="sw"></div>
      <header class="ch-h" id="ch-h"></header>
      <div class="cnotes" id="cnotes"></div>
      <div class="ctx" id="ctx"></div>
      <div class="cbody" id="cbody" aria-live="polite"></div>
      <div class="catt" id="catt" role="group" aria-label="첨부한 항목" hidden></div>
      <div class="ccomp" id="ccomp">
        <div class="cin" id="cin"><span class="mini-l">${ic("spark", "spark")}</span><textarea id="cq" rows="1" placeholder="이 화면에 대해 물어보세요" aria-label="질문"></textarea>
          <button class="cmic" id="cmic" type="button">${ic("mic")}</button><button class="csend" id="csend" aria-label="보내기">${ic("up")}</button>
          <span class="mini-r"><button class="icon-btn" data-c="expand" title="펼치기" aria-label="펼치기">${ic("expand")}</button><button class="icon-btn" data-c="close" title="닫기 (${MOD}K)" aria-label="닫기">${ic("x")}</button></span></div>
        <div class="cvox" id="cvox" role="status" hidden></div>
        <div class="cmeta" id="cmeta"></div>
      </div>
    </section>`);
  const el = { pill: $("#cpill"), hint: $("#chint"), chat: $("#chat"), head: $("#ch-h"), notes: $("#cnotes"), ctx: $("#ctx"), body: $("#cbody"), att: $("#catt"), comp: $("#ccomp"), cin: $("#cin"), q: $("#cq"), send: $("#csend"), mic: $("#cmic"), vox: $("#cvox"), meta: $("#cmeta") };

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
    else { dropWant(); closeAC(); dropVoice(); document.body.classList.remove("chat-focus"); }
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
  function setMode(m) { setTimeout(() => document.body.classList.toggle("chat-focus", m === "float" && C.open && el.chat.contains(document.activeElement))); if (m === "mini" && C.mode !== "mini") C.prevMode = C.mode; C.mode = m; if (m !== "float") { C.x = C.y = null; } C.pop = null; place(); render(); saveUI(); }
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
    if (C.thread) s.thread = C.thread;  // a map comment thread the user brought in (collab.js)
    return s;
  }
  function whereHTML(s) {
    if (!s) return window.lgsLoading ? lgsLoading("지도를 불러오는 중") : `<span class="muted">지도를 불러오는 중</span>`;
    const parts = [esc(VIEW_KO[s.view] || s.view)];
    if (s.component) parts.push(esc(s.component));
    if (s.view === "Map" || s.graph) parts.push(esc(s.graph));
    if (s.right_panel?.sub_graph) parts.push(`${esc(s.right_panel.sub_graph.name)} 열림`);  // opened on the right of the Map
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
      morph(el.ctx, `<div class="ctx-h">${ic("eye")}<span class="lab">맥락 없음</span><span class="where">화면과 상관없는 일반 질문으로 보냅니다</span>
        <button class="icon-btn" data-c="ctx-on" title="화면 맥락 다시 붙이기" aria-label="화면 맥락 다시 붙이기">${ic("refresh")}</button></div>`);
      el.ctx.className = "ctx off"; return;
    }
    el.ctx.className = `ctx${C.pinned ? " pinned" : ""}`;
    const chips = [];
    if (s?.selected && !C.removed.has("sel")) chips.push(`<button class="cchip hot" data-rm="sel" title="맥락에서 빼기">${esc(s.selected.name)}</button>`);
    if (s?.hovered && !C.removed.has("hov")) chips.push(`<button class="cchip" data-rm="hov" title="마우스를 올린 항목 · 맥락에서 빼기">${ic("pointer")}${esc(s.hovered.name)}</button>`);
    const vis = (s?.visible || []).filter((v) => v !== s?.selected?.name && v !== s?.hovered?.name && !C.removed.has("v:" + v));
    if (!C.thread) vis.slice(0, 4).forEach((v) => chips.push(`<button class="cchip" data-rm="v:${esc(v)}" title="맥락에서 빼기">${esc(v)}</button>`));
    const more = vis.length - 4 + (s?.visible_total ? s.visible_total - s.visible.length : 0);
    if (more > 0 && !C.thread) chips.push(`<span class="cchip meta">+${more}</span>`);
    if (s?.map_commit) chips.push(`<span class="cchip meta">${ic("git")}지도 ${esc(s.map_commit)}</span>`);
    if (srcOn()) chips.push(`<span class="cchip meta">${ic("code")}소스 읽기 켜짐</span>`);  // off: the notice above says so
    const t = C.thread;
    if (t) {
      const who = new Set(t.posts.map((p) => p.author)).size, a = t.anchor || {};
      chips.unshift(`<button class="cchip hot thr" data-c="thread-off" title="가져온 의견 · 눌러서 맥락에서 빼기"><svg class="i"><use href="#i-cm"/></svg>의견 #${t.number} · ${who}명 · 글 ${t.posts.length}</button>`
        + (a.node ? `<span class="cchip meta">${esc(a.graph)} › ${esc(a.node)}</span>` : "") + (a.sha ? `<span class="cchip meta">${ic("git")}${esc(a.sha)}</span>` : "")
        + (a.code ? `<span class="cchip meta">${ic("code")}${esc(a.code)}</span>` : ""));
    }
    morph(el.ctx, `<div class="ctx-h">${ic("eye")}<span class="lab">보고 있는 것</span><span class="where" title="${esc(whereText(s))}">${whereHTML(s)}</span>
      <button class="icon-btn" data-c="pin" aria-pressed="${!!C.pinned}" title="${C.pinned ? "고정 풀기 (화면을 따라갑니다)" : "이 맥락 고정 (다른 화면으로 가도 유지)"}" aria-label="맥락 고정">${ic("pin")}</button>
      <button class="icon-btn" data-c="ctx-off" title="맥락 없이 묻기" aria-label="맥락 없이 묻기">${ic("x")}</button></div>
      <div class="chips">${chips.join("")}</div>${C.thread ? `<div class="cthr-act"><button class="act go" data-c="issue-draft">${ic("send")}GitHub 이슈 초안 만들기</button></div>` : ""}`);
  }
  // what the user attached with right-click › AI에게 질문하기 (collab.js askItem): goes with the next question, then the chips clear
  function renderAtt() {
    el.att.hidden = !C.att.length;
    morph(el.att, C.att.map((a, i) => {
      const held = a.code && C.st?.settings?.source === false;  // chat.py leaves source text out too
      const tip = [a.screen, a.graph, a.section, a.label, a.at && `${a.at}${a.end ? `–${a.end}` : ""}`, a.version && `과거 버전 ${a.version}`].filter(Boolean).join(" › ");
      return `<button class="cchip hot" data-att-rm="${i}" title="${esc(tip)}${a.text && !held ? `\n\n${esc(a.text.slice(0, 600))}` : ""}\n\n눌러서 빼기" aria-label="첨부 빼기: ${esc(a.label)}">${ic("spark")}<b>${esc(a.label)}</b>${a.selected && !held && !a.label.endsWith(a.text.replace(/^"|"$/g, "")) ? `<q>${esc(a.text.replace(/\s+/g, " ").slice(0, 80))}</q>` : ""}${a.cut && !held ? `<em>일부만 첨부 (${a.text.length.toLocaleString()} / ${a.cut.toLocaleString()}자)</em>` : ""}${held ? `<em>위치만 첨부 · 소스 읽기 꺼짐</em>` : ""}${ic("x")}</button>`;
    }).join(""));
    if (C.mode === "mini") place();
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
      if (C.path) C.att = [];
      C.path = p.path; C.st = null; C.conv = null; C.thread = null; C.ver = -1; C.pinned = null; C.removed.clear(); C.applied = {}; C.aiMsg = null; C.fresh = false;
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
    renderAtt();
    if (!C.open || !C.st) { el.pill.classList.toggle("busy", busy()); if (C.open) renderHead(); return; }
    renderHead(); renderNotes(); renderCtx(); renderBody(); renderComp();
  }
  function renderHead() {
    const conv = curConv();
    const mini = C.mode === "mini";
    const P = C.st?.provider, A = C.st?.auth || {};
    let pop = "";
    if (C.pop === "hist") {
      const list = C.st?.convs || [];
      pop = `<div class="cpop" role="menu"><button class="it" data-c="new">${ic("plus")}<span class="t"><b>새 대화</b></span><kbd>${MOD}N</kbd></button><hr>
        <div class="lbl">이 레포의 대화</div>${list.length ? list.map((c) => `<div class="it${c.id === C.conv ? " cur" : ""}" role="menuitem" tabindex="0" data-conv="${esc(c.id)}">${ic("chat")}<span class="t"><b>${esc(c.title)}</b><span>${esc(ago(c.updated))}</span></span>
          <button class="icon-btn del" data-del="${esc(c.id)}" title="이 대화 삭제" aria-label="이 대화 삭제">${ic("x")}</button></div>`).join("") : `<div class="empty">아직 대화가 없습니다</div>`}</div>`;
    } else if (C.pop === "more") {
      const lay = (m, label, svg) => `<button data-mode="${m}" aria-pressed="${C.mode === m}">${svg}${label}</button>`;
      pop = `<div class="cpop" role="menu"><div class="lbl">창 배치</div><div class="lays">
          ${lay("float", "떠 있기", `<svg viewBox="0 0 44 28" fill="none" stroke="currentColor"><rect x=".5" y=".5" width="43" height="27" rx="4" opacity=".5"/><rect x="25" y="5" width="15" height="19" rx="2.5" fill="currentColor" fill-opacity=".18"/></svg>`)}
          ${lay("dock", "오른쪽에 붙이기", `<svg viewBox="0 0 44 28" fill="none" stroke="currentColor"><rect x=".5" y=".5" width="43" height="27" rx="4" opacity=".5"/><path d="M28 .5h12a3.5 3.5 0 0 1 3.5 3.5v20a3.5 3.5 0 0 1-3.5 3.5H28z" fill="currentColor" fill-opacity=".18"/></svg>`)}
          ${lay("mini", "한 줄로 접기", `<svg viewBox="0 0 44 28" fill="none" stroke="currentColor"><rect x=".5" y=".5" width="43" height="27" rx="4" opacity=".5"/><rect x="17" y="19" width="23" height="5" rx="2.5" fill="currentColor" fill-opacity=".18"/></svg>`)}
        </div><hr>
        <button class="it" data-c="src" role="menuitemcheckbox" aria-checked="${srcOn()}">${ic("code")}<span class="t"><b>소스 읽기 허용</b><span>${srcOn() ? "필요한 줄만, 한 번에 최대 200줄" : "지도 구조만으로 답합니다"}</span></span><span class="sw${srcOn() ? " on" : ""}"></span></button>
        <button class="it" data-c="new">${ic("plus")}<span class="t"><b>새 대화</b></span><kbd>${MOD}N</kbd></button>
        ${C.aiMsg || map()?.hasAI() ? `<button class="it" data-c="clear-ai">${ic("eraser")}<span class="t"><b>지도 표시 해제</b></span><kbd>Esc</kbd></button>` : ""}
        ${P ? `<hr><div class="lbl">${provIc(P)} ${esc(PROV[P].full)}${A.account ? ` · ${esc(A.account)}` : ""}</div>
        <button class="it" data-c="switch">${ic("refresh")}<span class="t"><b>다른 모델로 바꾸기</b><span>Claude ↔ ChatGPT · 새 대화로 시작합니다</span></span></button>
        <button class="it danger" data-c="disconnect">${ic("power")}<span class="t"><b>연결 해제</b><span>CLI 로그인은 그대로 둡니다</span></span></button>` : ""}</div>`;
    }
    const ca = curAcct();
    const who = P && !gate() ? (ca ? `<button class="who wbtn" data-c="acct" title="계정 바꾸기 (${MOD}⇧A)">${dot(ca)}<b class="albl">${esc(ca.label)}</b><span class="acct">${esc(ca.account || "")}</span>${ca.plan ? `<span class="plan">${esc(planName(ca.plan))}</span>` : ""}${ic("chev")}</button>`
      : `<span class="who" title="${esc(PROV[P].full)}${A.account ? " · " + esc(A.account) : ""}">${provIc(P)}<span class="acct">${esc(A.account || PROV[P].full)}</span>${A.plan ? `<span class="plan">${esc(A.plan)}</span>` : ""}</span>`) : "";
    morph(el.head, `${ic("spark", "spark")}<div class="ch-title"><b>화면에 묻기</b>${who || `<span>${esc(conv ? conv.title : mini ? "질문을 입력하세요" : "새 대화")}</span>`}</div>
      ${mini ? "" : `<button class="icon-btn" data-c="hist" aria-pressed="${C.pop === "hist"}" title="이전 대화" aria-label="이전 대화">${ic("clock")}</button>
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
        n.push(`<div class="cnote">${ic("alert")}<span class="g"><b>지도가 레포보다 오래되었습니다</b> <span class="mono">지도 ${esc(mc)} · HEAD ${esc(C.st.head)}</span></span><button class="btn" data-c="rebuild">다시 그리기</button></div>`);
      }
    }
    if (a.installed && !a.logged_in && curConv()) n.push(`<div class="cnote">${ic("key")}<span class="g"><b>${esc(PROV[C.st.provider]?.name || "")} 로그인이 풀렸습니다</b></span><button class="btn" data-login="${esc(C.st.provider)}">다시 로그인</button></div>`);
    const rd = ACCTS().find((x) => x.id === C.st.settings.account);
    if (rd && rd.id !== C.st.account) n.push(`<div class="cnote acct">${dot(rd)}<span class="g"><b>이 레포는 ${esc(rd.label)} 계정으로 지정돼 있습니다</b> · 지금 ${esc(curAcct()?.label || "")} 계정</span><button class="btn" data-acct="${esc(rd.id)}">${esc(rd.label)}로 바꾸기</button></div>`);
    if (C.st.settings.source === false) n.push(`<div class="cnote info">${ic("lock")}<span class="g"><b>이 레포는 소스 읽기가 꺼져 있습니다</b> · 지도 구조만으로 답합니다</span><button class="btn" data-c="src">켜기</button></div>`);
    el.notes.hidden = !n.length || C.mode === "mini" || gate();
    morph(el.notes, n.join(""));
    el.ctx.hidden = C.mode === "mini" || !!gate() || !!C.adding || C.confirmQ != null;
  }
  const gate = () => {
    if (!C.st) return null;
    const a = C.st.auth || {};
    if (C.want) return "provider";  // Versions › 상세설명 waits for a connection
    if (C.switching || !C.st.provider || !a.installed || (!a.logged_in && !curConv())) return "provider";
    if (C.st.settings.source === undefined) return "source";
    return null;
  };
  const wantReady = () => !C.want?.ask || typeof C.want.src === "boolean";
  function dropWant(tell = true) { const w = C.want; C.want = null; if (w) { C.pick = null; if (tell) w.cancel?.(); } }
  // first run (and after 연결 해제 / 다른 모델로 바꾸기): pick a provider, then connect it explicitly
  function providerHTML() {
    const ps = C.st.providers || {}, L = C.st.login || {};
    const ready = (p) => ps[p]?.installed && ps[p]?.logged_in;
    if (C.pick && !ps[C.pick]?.installed) C.pick = null;
    const card = (p) => {
      const a = ps[p] || {}, l = L[p] || {}, on = C.pick === p, cur = C.st.provider === p && !C.switching;
      const row = (ok, txt, extra = "") => `<li class="${ok === true ? "ok" : ok === false ? "no" : "wait"}">${ic(ok === true ? "check" : ok === false ? "x" : "key")}<span>${txt}</span>${extra}</li>`;
      let rows = row(!!a.installed, a.installed ? `${PROV[p].cli} 설치됨` : `${PROV[p].cli} 가 없습니다`);
      if (a.installed) {
        if (a.logged_in) rows += row(true, `로그인됨${a.account ? ` · <b>${esc(a.account)}</b>` : ""}${a.plan ? ` <span class="plan">${esc(a.plan)}</span>` : ""}`);
        else if (l.running) rows += `<li class="wait"><span class="spin"></span><span>브라우저에서 로그인을 마치면 자동으로 돌아옵니다${l.url ? ` · <a href="${esc(l.url)}" target="_blank" rel="noopener">로그인 페이지 열기</a>` : ""}</span></li>`;
        else rows += row(null, a.api_key ? "API 키로 로그인돼 있습니다. ChatGPT 계정으로 다시 로그인하세요" : "로그인이 필요합니다", `<button class="btn sm" data-login="${p}">로그인</button>`);
      }
      const inst = a.installed ? "" : `<div class="pinst">${(a.install || []).map((c) => `<div class="cmd"><span>${esc(c)}</span><button class="icon-btn" data-copy="${esc(c)}" title="복사" aria-label="설치 명령 복사">${ic("copy")}</button></div>`).join("")}</div>`;
      return `<div class="pcard${on ? " on" : ""}${a.installed ? "" : " off"}" role="radio" aria-checked="${on}" aria-disabled="${!a.installed}" tabindex="${a.installed ? 0 : -1}" data-pick="${p}">
        <span class="pmark">${provIc(p)}</span><div class="pbody"><div class="pname"><b>${esc(PROV[p].full)}</b>${cur ? `<span class="tag">연결됨</span>` : ""}<span class="radio"></span></div>
        <ul class="pst">${rows}</ul>${inst}</div></div>`;
    };
    const w = C.want, can = C.pick && ready(C.pick) && (!w || wantReady());
    const why = !C.pick ? "답할 AI 를 선택하세요" : !ps[C.pick]?.logged_in ? `${PROV[C.pick].name} 로그인을 먼저 마치세요` : w && !wantReady() ? "보낼 내용을 선택하세요" : "";
    const say = w?.say || { h: "상세설명을 만들 AI 를 연결하세요", then: "문서를 바로 만들기 시작합니다.", go: "연결하고 만들기",
      on: ["바뀐 코드까지 보내기", "원인과 동작 경로를 코드로 확인해서 씁니다. .env·키 파일과 비밀 값, 환경변수 값은 빼고 보냅니다."], off: ["PR 설명과 지도만 보내기", "코드는 나가지 않습니다. 확인 필요 항목이 많아집니다."] };
    if (w) return `<div class="cgate pgate"><span class="badge">${ic("spark")}</span><h3>${say.h}</h3>
      <p>연결하면 <b>${esc(w.label)}</b> ${say.then}</p>
      <div class="pcards" role="radiogroup" aria-label="AI 선택">${card("claude")}${card("codex")}</div>
      ${w.ask ? `<div class="srcq" role="radiogroup" aria-label="보낼 내용">
        <label><input type="radio" name="wsrc" value="on" ${w.src === true ? "checked" : ""}><span><b>${say.on[0]}</b><small>${say.on[1]}</small></span></label>
        <label><input type="radio" name="wsrc" value="off" ${w.src === false ? "checked" : ""}><span><b>${say.off[0]}</b><small>${say.off[1]}</small></span></label></div>` : ""}
      <button class="btn primary lg" data-c="connect" ${can ? "" : "disabled"}>${ic("link")}${C.pick ? `${PROV[C.pick].name} ${say.go}` : say.go}</button>
      ${why ? `<span class="fine">${why}</span>` : ""}
      <span class="fine">이 계정의 구독 사용량에서 차감됩니다. ${w.ask ? "보낼 내용은 채팅의 소스 읽기 설정과 같이 씁니다. " : ""}앱은 CLI 의 토큰을 읽거나 저장하지 않습니다.
        <a href="#" data-c="want-cancel">취소</a> · <a href="#" data-c="recheck">다시 확인</a></span></div>`;
    return `<div class="cgate pgate"><span class="badge">${ic("spark")}</span><h3>어떤 AI 로 답할까요?</h3>
      <p>이 컴퓨터에 로그인된 구독 계정을 그대로 씁니다. API 키는 필요 없습니다.</p>
      <div class="pcards" role="radiogroup" aria-label="AI 선택">${card("claude")}${card("codex")}</div>
      <button class="btn primary lg" data-c="connect" ${can ? "" : "disabled"}>${ic("link")}${C.pick ? `${PROV[C.pick].name} 연결` : "연결"}</button>
      ${why ? `<span class="fine">${why}</span>` : ""}
      <span class="fine">답변은 각 구독의 사용량에서 차감됩니다. 앱은 CLI 의 토큰을 읽거나 저장하지 않습니다.
        ${C.switching ? `<a href="#" data-c="switch-cancel">돌아가기</a> · ` : ""}<a href="#" data-c="recheck">다시 확인</a></span></div>`;
  }
  function gateHTML(g) {
    if (g === "provider") return providerHTML();
    const pub = C.st.public;
    const rec = pub ? "on" : "off";
    return `<div class="cgate"><span class="badge">${ic("lock")}</span><h3>소스 코드를 읽어도 될까요?</h3>
      <p>${pub ? "공개 GitHub 레포입니다." : pub === false ? "공개 레포가 아닙니다. 회사 코드라면 끄는 걸 권장합니다." : "레포 공개 여부를 확인하지 못했습니다."} 이 레포에서 한 번만 묻고, 설정에서 언제든 바꿀 수 있습니다.</p>
      <div class="srcq">
        <label><input type="radio" name="src" value="on" ${rec === "on" ? "checked" : ""}><span><b>소스 읽기 허용 ${rec === "on" ? `<span class="rec">권장</span>` : ""}</b><small>근거가 필요할 때 해당 줄만 읽습니다 (한 번에 최대 200줄, 레포 밖과 .env·키 파일은 못 봅니다). 읽은 줄은 ${esc(PROV[C.st.provider || C.pick]?.name || "AI")} 로 전송됩니다.</small></span></label>
        <label><input type="radio" name="src" value="off" ${rec === "off" ? "checked" : ""}><span><b>지도만 사용 ${rec === "off" ? `<span class="rec">권장</span>` : ""}</b><small>노드·경로·state·tool 구조만으로 답합니다. 코드는 나가지 않습니다.</small></span></label>
      </div>
      <button class="btn primary lg" data-c="src-set">계속</button></div>`;
  }
  const SUGS = {
    node: (n) => [[`<code>${esc(n)}</code> 다음 경로와 분기 조건`, `\`${n}\` 다음에 이어지는 경로와 분기 조건을 설명해 주세요.`, "route"],
      [`<code>${esc(n)}</code> 수정 시 영향받는 노드`, `\`${n}\` 를 수정하면 영향받는 노드를 찾아 지도에 표시해 주세요.`, "graph"],
      [`<code>${esc(n)}</code> 의 state 읽기·쓰기`, `\`${n}\` 노드가 읽고 쓰는 state 필드를 정리해 주세요.`, "state"]],
    Map: () => [["그래프 흐름 단계별 설명", "이 그래프의 흐름을 START 부터 END 까지 단계별로 설명해 주세요.", "route"],
      ["LLM 호출 노드 표시", "LLM 을 호출하는 노드를 찾아 지도에 표시해 주세요.", "graph"],
      ["사람 확인(HITL) 지점", "사람 확인(interrupt, HITL)이 들어가는 노드를 알려 주세요.", "alert"]],
    Tools: (s) => [["호출되지 않는 tool", "이 화면의 tool 중 bind 만 되고 실제로 호출되지 않는 tool 을 찾아 주세요.", "tool"],
      [s?.selected ? `<code>${esc(s.selected.name)}</code> 를 호출하는 노드` : "HTTP 호출 tool 을 쓰는 노드", s?.selected ? `\`${s.selected.name}\` 를 호출하는 노드를 찾아 지도에 표시해 주세요.` : "HTTP 를 호출하는 tool 과 그 tool 을 쓰는 노드를 알려 주세요.", "route"],
      ["에이전트별 tool 수", "에이전트별 tool 수를 많은 순서로 정리해 주세요.", "graph"]],
    State: (s) => [[s?.selected ? `<code>${esc(s.selected.name)}</code> 를 읽고 쓰는 노드` : "여러 노드가 공유하는 필드", s?.selected ? `\`${s.selected.name}\` 를 쓰는 노드와 읽는 노드를 알려 주세요.` : "여러 노드가 함께 쓰는 state 필드를 알려 주세요.", "state"],
      ["쓰기만 하고 읽지 않는 필드", "쓰기만 하고 어느 노드도 읽지 않는 state 필드를 찾아 주세요.", "alert"],
      ["messages 를 변경하는 노드", "messages 필드를 변경하는 노드를 알려 주세요.", "route"]],
    other: () => [["현재 화면 한 줄 요약", "지금 보고 있는 화면을 요약해 주세요.", "eye"],
      ["그래프별 모델 호출 위치", "모델(LLM)을 호출하는 곳을 그래프별로 정리해 주세요.", "graph"],
      ["가장 복잡한 노드", "호출이 가장 많은 노드 3개와 이유를 알려 주세요.", "route"]],
  };
  function emptyHTML() {
    const s = C.snap;
    const sel = s?.selected?.kind === "node" ? s.selected.name : null;
    const list = sel ? SUGS.node(sel) : (SUGS[s?.view === "Components" && s.component === "Tool" ? "Tools" : s?.view] || SUGS.other)(s);
    return `<div class="cempty"><div class="hi"><span class="av">${ic("spark")}</span><div><b>지금 화면에 대해 물어보세요</b><span>${esc(whereText(s))} 를 보고 있습니다</span></div></div>
      <div class="sugs">${list.map(([h, t, i]) => `<button class="sug" data-ask="${esc(t)}">${ic(i)}<span>${h}</span>${ic("right")}</button>`).join("")}</div>
      <div class="tips"><span><kbd>@</kbd> 노드·tool·state 이름 넣기</span><span>${ic("pointer")}지도의 노드를 입력창으로 끌어 놓기</span><span>우클릭 → AI에게 질문하기</span></div></div>`;
  }
  function renderBody() {
    if (!C.open || !C.st) return;
    if (C.mode === "mini") { el.body.hidden = true; return; }
    el.body.hidden = false;
    const g = gate();
    const conv = curConv();
    const stick = el.body.scrollHeight - el.body.scrollTop - el.body.clientHeight < 60;
    if (C.adding) morph(el.body, addHTML());
    else if (C.confirmQ != null && curAcct()) morph(el.body, confirmHTML(curAcct()));
    else if (g) morph(el.body, gateHTML(g));
    else if (!conv || !conv.messages.length) morph(el.body, emptyHTML());
    else morph(el.body, conv.messages.map((m, i) => (m.role === "user" ? userHTML(m) : answerHTML(m, conv.id + ":" + i, i))).join(""));
    if (C.adding || C.confirmQ != null) el.body.scrollTop = 0;
    else if ((stick && !C.want) || busy()) el.body.scrollTop = el.body.scrollHeight;
  }
  const userHTML = (m) => `<div class="mu"><div class="bub">${esc(m.text)}</div>${(m.attached || []).map((a) => `<span class="seen" title="${esc(a.label)}">${ic("spark")}${esc(a.label)}</span>`).join("")}${m.shown?.where ? `<span class="seen">${ic("eye")}${esc(m.shown.where)}</span>` : ""}</div>`;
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
    C.mdKey = key;
    const text = m.text ? md(run ? m.text + "\u2063" : m.text).replace("\u2063", `<span class="caret"></span>`) : "";
    const caret = "";
    const thinking = run && !m.text ? `<span class="thinking"><span class="dots"><i></i><i></i><i></i></span>${steps.length ? "지도를 살펴보는 중…" : "thinking…"}</span>` : "";
    const acts = actsHTML(m, key);
    const err = m.status === "error" ? `<div class="merr">${ic("alert")}<span>${esc(m.error || "답을 받지 못했습니다")}</span><button class="btn" data-retry="${i}">다시 시도</button></div>` : "";
    const stop = m.status === "stopped" ? `<span class="mstop">${ic("stop")}여기서 멈췄습니다</span>` : "";
    const warn = m.warn ? `<div class="cnote">${ic("alert")}<span class="g">${esc(m.warn)}</span></div>` : "";
    const foot = m.status === "done" ? `<div class="mfoot"><button class="icon-btn" data-copy-msg="${i}" title="복사" aria-label="답 복사">${ic("copy")}</button><button class="icon-btn" data-retry="${i}" title="다시 답하기" aria-label="다시 답하기">${ic("refresh")}</button>
      <span class="sp">${esc(m.model_name || modelName(m.provider || "claude", m.model))}${m.ms ? ` · ${(m.ms / 1000).toFixed(1)}초` : ""}</span></div>` : "";
    const mp = m.provider || "claude";
    return `<div class="ma"><div class="ma-h"><span class="av">${provIc(mp)}</span><b>${PROV[mp].name}</b></div>${warn}${st}${text || caret ? `<div class="md">${text}${caret}</div>` : ""}${thinking}${acts}${err}${stop}${foot}</div>`;
  }
  function actsHTML(m, key) {
    const a = m.actions || [];
    if (!a.length) return "";
    const out = [];
    const hl = [...a].reverse().find((x) => x.kind === "highlight");
    if (hl) {
      const on = C.aiMsg === key;
      out.push(on ? `<button class="act" data-clear-ai title="이 답변이 지도에 표시한 강조를 해제합니다 (Esc)">${ic("eraser")}지도 표시 해제 · ${hl.nodes.length}개</button>`
        : `<button class="act off" data-reapply="${key}" title="이 답의 표시를 지도에 다시 칠합니다">${ic("brush")}지도에 다시 표시</button>`);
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
      if (/^```/.test(l)) { flush(); const buf = []; i++; while (i < lines.length && !/^```/.test(lines[i])) buf.push(lines[i++]);
        // the AI's issue draft: an editable preview card (collab.js); nothing goes to GitHub until the user presses 이슈 만들기
        if (/^```\s*lgs-issue/.test(l) && window.lgsCollabShell) out.push(window.lgsCollabShell.issueCard(buf.join("\n"), C.mdKey));
        else out.push(`<pre><code>${esc(buf.join("\n"))}</code></pre>`);
        i++; continue; }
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
    el.q.placeholder = g ? "위에서 먼저 설정을 마치세요" : C.att.length ? "첨부한 항목에 대해 물어보세요" : C.mode === "mini" ? "화면에 대해 묻기…  (@ 로 이름 넣기)" : "이 화면에 대해 물어보세요";
    el.send.classList.toggle("stop", b);
    el.send.innerHTML = ic(b ? "stop" : "up");
    el.send.setAttribute("aria-label", b ? "멈추기 (Esc)" : "보내기 (Enter)");
    el.send.disabled = !b && (!!g || !el.q.value.trim());
    const P = C.st?.provider;
    const pick = P ? `<button class="mpick" data-c="model" aria-haspopup="menu" aria-expanded="${C.pop === "model"}" title="${esc(PROV[P].name)} · 모델 바꾸기" ${b ? "disabled" : ""}>${provIc(P)}<span>${esc(modelName(P, C.st.settings.model))}</span>${ic("chev")}</button>` : "";
    const ca = curAcct();
    const achip = ca ? `<button class="apick" data-c="acct" aria-haspopup="menu" aria-expanded="${C.pop === "acct"}" title="${esc(ca.account || "")} · 계정 바꾸기 (${MOD}⇧A)" ${b ? "disabled" : ""}>${dot(ca)}<span>${esc(ca.label)}</span>${ic("chev")}</button>` : "";
    const pickA = achip + pick;
    morph(el.meta, b ? `${pickA}<span class="thinking"><span class="dots"><i></i><i></i><i></i></span>답하는 중</span><span class="sp"></span><span><kbd>Esc</kbd> 멈추기</span>`
      : `${pickA}<span>${srcOn() ? "소스 읽기 켜짐" : "지도만 사용"}</span><span class="sp"></span><span><kbd>Enter</kbd> 보내기</span><span><kbd>⇧Enter</kbd> 줄바꿈</span>`);
    renderModelPop();
    renderAcctPop();
    renderVoice();
    grow();
  }
  // the model menu (above the composer): models grouped by provider, then switch / disconnect
  function renderModelPop() {
    let box = $(".mpop", el.comp);
    if (C.pop !== "model" || !C.st?.provider || gate()) { box?.remove(); return; }
    const ps = C.st.providers || {}, P = C.st.provider, cur = C.st.settings.model;
    const group = (p) => {
      const a = ps[p] || {}, ready = a.installed && a.logged_in;
      const ms = a.models || [];
      const head = `<div class="lbl">${provIc(p)}${esc(PROV[p].name)}${a.account ? `<span class="sub">${esc(a.account)}</span>` : ""}${!ready ? `<span class="sub">${a.installed ? "로그인 필요" : "설치 필요"}</span>` : ""}</div>`;
      if (!ready) return head;
      return head + ms.map((m) => { const on = p === P && m.id === cur;
        return `<button class="it${on ? " cur" : ""}" role="menuitemradio" aria-checked="${on}" data-model="${esc(m.id)}" data-prov="${p}">${provIc(p)}<span class="t"><b>${esc(m.name)}</b><span>${esc(m.desc || "")}</span></span>${on ? ic("check") : ""}</button>`; }).join("");
    };
    const html = `${group(P)}<hr>${group(P === "claude" ? "codex" : "claude")}<hr>
      <button class="it" data-c="switch">${ic("link")}<span class="t"><b>다른 provider 연결</b><span>바꾸면 새 대화로 시작합니다</span></span></button>
      <button class="it danger" data-c="disconnect">${ic("power")}<span class="t"><b>연결 해제</b></span></button>`;
    if (!box) { box = document.createElement("div"); box.className = "cpop mpop"; box.setAttribute("role", "menu"); el.comp.appendChild(box); }
    morph(box, html);
  }
  // ---- Claude accounts (one Claude Code config folder each; the app never sees a token)
  const ACCTS = () => (C.st?.provider === "claude" ? C.st.accounts || [] : []);
  const curAcct = () => ACCTS().find((a) => a.id === C.st?.account) || null;
  const PERSONAL = /^(pro|max|ultra|free)/i;  // subscriptionType of a personal plan
  const planName = (p) => ({ max: "Max", pro: "Pro", ultra: "Ultra", enterprise: "Enterprise", team: "Team" })[String(p || "").toLowerCase()] || p || "";
  const dot = (a, cls = "") => `<i class="adot ${cls}" style="--ac:${esc(a?.color || "#888")}"></i>`;
  const bill = (a) => PERSONAL.test(a?.plan || "")
    ? `<span class="bill p" title="claude -p 사용량은 개인 구독의 사용 한도에서 차감됩니다 (Claude 웹·Claude Code 와 같은 한도)">구독 한도에서 차감</span>`
    : a?.plan ? `<span class="bill o" title="조직 계약에 따라 청구됩니다 (사용량 기준 Enterprise 는 API 요금)">조직 계약으로 청구</span>` : "";
  const usage = (a) => {
    const u = a?.usage; if (!u || u.utilization == null) return "";
    const pct = Math.round(u.utilization > 1 ? u.utilization : u.utilization * 100), left = u.resetsAt ? Math.max(0, Math.round((u.resetsAt * 1000 - Date.now()) / 3600e3)) : null;
    return `<span class="use"><span class="bar" style="--p:${pct}%"></span>${u.rateLimitType === "seven_day" ? "주간" : "5시간"} 한도 ${pct}%${left != null ? ` · ${left}시간 뒤 초기화` : ""}</span>`;
  };
  function acctMenu() {
    const list = ACCTS(), cur = C.st.account, rdef = C.st.settings.account;
    const rows = list.map((a, i) => `<button class="it acct${a.id === cur ? " cur" : ""}" role="menuitemradio" aria-checked="${a.id === cur}" data-acct="${esc(a.id)}">${dot(a)}<span class="t">
        <b>${esc(a.label)}<span class="em">${esc(a.account || "로그인 필요")}</span>${a.plan ? `<span class="plan">${esc(planName(a.plan))}</span>` : ""}</b>
        <span class="row2">${bill(a)}${rdef === a.id ? `<span class="rdef">이 레포 기본</span>` : ""}${usage(a)}</span></span>${a.id === cur ? ic("check") : `<kbd>${i + 1}</kbd>`}</button>`).join("");
    const ca = curAcct();
    return `<div class="lbl">${provIc("claude")}Claude 계정<span class="sub">전환 <kbd>${MOD}⇧A</kbd></span></div>${rows}<hr>
      <button class="it" data-c="acct-default" role="menuitemcheckbox" aria-checked="${rdef === cur}">${ic("pin")}<span class="t"><b>이 레포는 항상 ${esc(ca?.label || "")} 계정</b><span>이 레포를 열면 이 계정으로 시작합니다</span></span><span class="sw${rdef === cur ? " on" : ""}"></span></button>
      <button class="it" data-c="acct-edit">${ic("sliders")}<span class="t"><b>${esc(ca?.label || "")} 계정 이름·색 바꾸기</b><span>${ca && ca.id !== "default" ? "이 계정 제거도 여기서 합니다" : "터미널 Claude Code 의 기본 로그인입니다"}</span></span></button>
      <button class="it" data-c="acct-add">${ic("plus")}<span class="t"><b>계정 추가</b><span>다른 계정의 로그인은 그대로 둡니다</span></span></button>`;
  }
  function renderAcctPop() {
    let box = $(".apop", el.comp);
    if (C.pop !== "acct" || !ACCTS().length || gate()) { box?.remove(); return; }
    if (!box) { box = document.createElement("div"); box.className = "cpop apop"; box.setAttribute("role", "menu"); el.comp.appendChild(box); }
    morph(box, acctMenu());
  }
  function confirmHTML(a) {
    const personal = PERSONAL.test(a.plan || "");
    return `<div class="cgate aconf"><span class="badge" style="--ac:${esc(a.color)}">${dot(a, "lg")}</span><h3>${esc(a.label)} 계정으로 처음 묻습니다</h3>
      <div class="afacts">
        <div><span class="k">계정</span><span class="v"><b>${esc(a.account || "")}</b> <span class="plan">${esc(planName(a.plan))}</span></span></div>
        <div><span class="k">사용량</span><span class="v">${personal ? `개인 구독의 <b>사용 한도</b>에서 차감됩니다. Claude 웹·터미널 Claude Code 와 같은 한도입니다.${usage(a) ? `<br>${usage(a)}` : ""}` : `조직 계약에 따라 청구됩니다. 사용량 기준 Enterprise 는 API 요금으로 회사에 청구됩니다.`}</span></div>
        <div><span class="k">보내는 것</span><span class="v">질문, 지금 화면 정보(노드·필터)${C.att.length ? ", 첨부한 항목" : ""}${srcOn() ? ", 필요한 소스 줄(.env·키 파일 제외)" : ""}이 이 계정으로 Anthropic 에 전송됩니다.</span></div>
      </div>
      ${C.confirmQ ? `<div class="aq">${ic("chat")}<span>${esc(C.confirmQ)}</span></div>` : ""}
      <div class="abtns"><button class="btn primary lg" data-c="acct-ok">${esc(a.label)} 계정으로 보내기</button>${ACCTS().filter((x) => x.id !== a.id).map((x) => `<button class="btn lg" data-acct="${esc(x.id)}">${dot(x)}${esc(x.label)} 계정으로 바꾸기</button>`).join("")}</div>
      <span class="fine">계정마다 한 번만 묻습니다. 앱은 CLI 의 토큰을 읽거나 저장하지 않습니다.</span></div>`;
  }
  function addHTML() {
    const f = C.adding || {};
    const sw = ["#e8833a", "#3b6cf6", "#16a34a", "#9b5de5", "#e5484d"];
    const L = C.st.login || {}, l = f.id ? L["claude:" + f.id] : null;
    const color = `<div class="fld"><span class="k">색</span><span class="sws">${sw.map((c) => `<button class="swc${(f.color || sw[0]) === c ? " on" : ""}" data-af-color="${c}" style="--ac:${c}" aria-label="색 ${c}"></button>`).join("")}</span></div>`;
    const name = `<label><span class="k">이름</span><input class="inp" data-af="label" value="${esc(f.label ?? "개인")}" maxlength="20"></label>`;
    if (f.edit) {  // rename / recolour / remove an account (the default login is only renamed)
      const a = ACCTS().find((x) => x.id === f.edit) || {};
      return `<div class="cgate aadd"><span class="badge" style="--ac:${esc(f.color || a.color)}">${dot({ color: f.color || a.color }, "lg")}</span><h3>계정 이름·색</h3>
        <p>${esc(a.account || "")}${a.plan ? ` · ${esc(planName(a.plan))}` : ""}</p>
        <div class="aform">${name}${color}</div>
        <div class="abtns"><button class="btn primary lg" data-c="acct-save">저장</button>
          ${a.id !== "default" ? `<button class="btn lg danger" data-c="acct-remove">${ic("trash")}이 계정 제거</button>` : ""}</div>
        <span class="fine">${a.id === "default" ? "기본 계정은 터미널 Claude Code 의 로그인입니다. 앱에서 로그아웃하지 않습니다." : "제거하면 이 계정의 설정 폴더에서 로그아웃하고 폴더를 지웁니다. 다른 계정은 그대로입니다."} <a href="#" data-c="acct-cancel">취소</a></span></div>`;
    }
    const failed = l && !l.running && !l.kept;
    return `<div class="cgate aadd"><span class="badge">${ic("plus")}</span><h3>Claude 계정 추가</h3>
      <p>새 설정 폴더에 따로 로그인합니다. 지금 쓰는 계정의 로그인은 그대로 남습니다.</p>
      <div class="aform">
        ${name}${color}
        <div class="fld"><span class="k">로그인</span><span class="segs"><button class="${!f.sso ? "on" : ""}" data-af-sso="0">Claude 구독 (Pro·Max)</button><button class="${f.sso ? "on" : ""}" data-af-sso="1">회사 SSO</button></span></div>
        <label><span class="k">이메일</span><input class="inp" data-af="email" placeholder="로그인 화면에 미리 채움 (선택)" value="${esc(f.email || "")}"></label>
      </div>
      ${l?.running ? `<div class="await"><span class="spin"></span><span>브라우저에서 로그인을 마치면 자동으로 돌아옵니다${l.url ? ` · <a href="${esc(l.url)}" target="_blank" rel="noopener">로그인 페이지 열기</a>` : ""}</span></div>`
        : `${failed ? `<div class="afail">${ic("alert")}<span>로그인을 마치지 못해 계정을 추가하지 않았습니다.${l.tail?.length ? ` ${esc(l.tail.join(" ").slice(0, 160))}` : ""}</span></div>` : ""}<button class="btn primary lg" data-c="acct-login">${ic("external")}${failed ? "다시 로그인" : "브라우저에서 로그인"}</button>`}
      <span class="fine">로그인 정보는 Claude Code 가 계정마다 키체인에 따로 저장합니다. 앱은 이름·색·폴더 위치만 기억합니다. <a href="#" data-c="acct-cancel">취소</a></span></div>`;
  }
  async function watchAdd(id) {  // an added account's browser login: kept by the server only if it worked
    for (let n = 0; n < 300 && C.adding?.id === id; n++) {
      await new Promise((r) => setTimeout(r, 2000));
      await load();
      const l = C.st?.login?.["claude:" + id];
      if (!l || l.running) continue;
      if (l.kept) { const label = C.adding.label; C.adding = null; await useAcct(id, true); toast(`${label} 계정을 추가했습니다`); }
      return render();
    }
  }
  function nextAcct() {  // ⌘⇧A: the next account (two accounts = back and forth); false when there is none
    const L = ACCTS(); if (!C.open || L.length < 2 || busy()) return false;
    const i = L.findIndex((a) => a.id === C.st.account);
    useAcct(L[(i + 1) % L.length].id); return true;
  }
  async function useAcct(id, quiet) {
    const a = ACCTS().find((x) => x.id === id); if (!a || busy()) return;
    C.pop = null;
    const j = await post("/api/chat/account", { id });
    if (j.error) { toast(j.error, "alert"); return; }
    C.conv = null; C.fresh = false;
    await load();
    if (!quiet) toast(`${a.label} 계정으로 바꿨습니다 · ${a.account || ""}`);
  }
  function grow() { el.q.style.height = "30px"; el.q.style.height = `${Math.min(132, el.q.scrollHeight)}px`; }

  // ---------------------------------------------------------------- actions
  async function send(text, attached = C.att) {
    text = (text ?? el.q.value).trim();
    if (!text || busy() || gate() || C.sending) return;
    dropVoice();
    const ca = curAcct();
    if (ca && !ca.confirmed && !C.confirmOk) { C.confirmQ = text; el.q.value = ""; render(); return; }
    C.confirmOk = false;
    C.sending = true;
    const p = repo();
    const ctx = context();
    const shown = { where: C.off ? "맥락 없음" : whereText(C.pinned || C.snap) };
    el.q.value = ""; closeAC(); renderComp();
    const j = await post("/api/chat/send", { path: p.path, conv: C.conv || "", text, screen: ctx, shown, attached });
    C.sending = false;
    if (j.error) {
      if (j.need) { await load(); return; }
      toast(j.error, "alert"); el.q.value = text; renderComp(); return;
    }
    C.att = C.att.filter((a) => !attached.includes(a));
    C.conv = j.conv; C.fresh = false;
    await load();
    poll();
  }
  async function stop() { if (!busy()) return; await post("/api/chat/stop", { path: C.path }); }
  function newConv() { C.conv = null; C.fresh = true; C.pop = null; C.applied = {}; if (C.aiMsg) clearAI(); load(); el.q.focus(); }
  async function login(p) {
    C.pick = p;
    const j = await post("/api/chat/login", { provider: p });
    if (j.error) { toast(j.error, "alert"); return; }
    await load(); watchLogin(p);
  }
  async function watchLogin(p) {  // the browser login finishes in the CLI; we only ask "logged in yet?"
    p = p || Object.keys(C.st?.login || {}).find((k) => C.st.login[k].running && PROV[k]);  // "claude:<id>" = an added account (watchAdd)
    if (!p || watchLogin.on) return; watchLogin.on = true;
    for (let n = 0; n < 150 && C.path; n++) {
      await new Promise((r) => setTimeout(r, 2000));
      const a = await post("/api/chat/auth", {});
      if (a[p]?.logged_in && C.want && C.pick === p && wantReady()) { await load(); await connect(p); break; }  // 상세설명 was waiting for this
      if (a[p]?.logged_in) { toast(`${PROV[p].name} 에 로그인했습니다${C.want ? (wantReady() ? "" : ". 보낼 내용을 선택하세요") : C.st?.provider === p ? "" : ". 연결을 눌러 시작하세요"}`); break; }
      await load();
      if (!C.st?.login?.[p]?.running) break;
    }
    watchLogin.on = false; load();
  }
  async function connect(p) {
    if (!p) return;
    const same = C.st?.provider === p;
    const j = await post("/api/chat/connect", { provider: p });
    if (j.error) { toast(j.error, "alert"); return load(); }
    C.switching = false; C.pick = null; C.pop = null;
    if (!same) { C.conv = null; C.fresh = true; C.applied = {}; if (C.aiMsg) clearAI(); }
    toast(`${PROV[p].name} 에 연결했습니다`);
    const w = C.want;
    if (w) { C.want = null; toggle(false); return w.ready(w.ask ? w.src : null); }  // the document starts by itself
    await load(); el.q.focus();
  }
  async function disconnect() {
    await post("/api/chat/disconnect", {});
    C.conv = null; C.fresh = true; C.pop = null; C.pick = null; C.switching = false;
    toast("연결을 해제했습니다");
    load();
  }
  async function setSettings(kw) { const j = await post("/api/chat/settings", { path: C.path, ...kw }); if (j.error) toast(j.error, "alert"); if (j.settings && C.st) C.st.settings = j.settings; render(); }
  function retry(i) {
    const conv = curConv(); if (!conv) return;
    const u = [...conv.messages.slice(0, i)].reverse().find((m) => m.role === "user");
    if (u) send(u.text, u.attached || []);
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
  el.q.addEventListener("input", () => { if (V.s) dropVoice(); V.err = null; updateAC(); renderComp(); });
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

  // ---------------------------------------------------------------- voice input
  // Spoken words go into the text box at the caret; nothing is sent by itself. The audio stays on this computer: the macOS app
  // recognises it there (Shell.swift, class Voice), and a browser is used only when it confirms that it works on the device.
  // Both answer with prep / ready / mic / level / text (all words so far) / end / error, for the press of the button with that id.
  // It works like Claude's own dictation (code.claude.com/docs/en/voice-dictation): click, or hold Space, to talk; Esc cancels and puts
  // back what the box held; it stops by itself after 60 seconds without a word or after 10 minutes.
  const V = { s: null, id: 0, err: null, off: "", mic: "" }, VLANG = document.documentElement.lang === "en" ? "en-US" : "ko-KR";
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  const VMSG = {
    "mic-denied": window.lgsNative ? ["마이크 권한이 꺼져 있습니다. 시스템 설정 › 개인정보 보호 및 보안 › 마이크에서 LangGraph Swagger 를 켜고 다시 누르세요.", "Privacy_Microphone"]
      : ["마이크 권한이 꺼져 있습니다. 주소창 왼쪽의 사이트 설정에서 마이크를 허용하고 다시 누르세요."],
    "speech-denied": ["음성 인식 권한이 꺼져 있습니다. 시스템 설정 › 개인정보 보호 및 보안 › 음성 인식에서 LangGraph Swagger 를 켜고 다시 누르세요.", "Privacy_SpeechRecognition"],
    "no-mic": ["연결된 마이크가 없습니다. 마이크를 연결하고 다시 누르세요."],
    "no-lang": ["이 컴퓨터에 한국어 음성 인식 모델이 없습니다. 인터넷에 연결한 뒤 다시 누르면 모델을 내려받습니다. 음성은 보내지 않습니다."],
    dictation: ["이 Mac 에서 한국어 음성 인식을 쓸 수 없습니다. 시스템 설정 › 키보드 › 받아쓰기를 켜고 언어에 한국어를 추가한 뒤 다시 누르세요."],
    idle: ["1분 동안 들린 말이 없어 멈췄습니다. 더 말하려면 다시 누르세요."],
    limit: ["10분이 지나 멈췄습니다. 더 말하려면 다시 누르세요."],
    get nothing() { return [V.mic ? `들린 말이 없습니다. 지금 마이크는 "${V.mic}" 입니다. 다른 마이크를 쓰려면 시스템 설정 › 사운드 › 입력에서 고르고 다시 누르세요.` : "들린 말이 없습니다. 마이크 입력을 확인하고 다시 누르세요."]; },
    failed: ["음성 인식이 중단됐습니다. 다시 누르세요."],
  };
  const VSAY = { start: "마이크 준비 중", prep: "한국어 인식 모델을 내려받는 중 · 처음 한 번만", listen: "듣는 중 · 다시 누르면 마침 · Esc 취소", hold: "듣는 중 · Space 를 떼면 마침 · Esc 취소", finish: "마무리하는 중" };
  // names said in English are written as in the code (Apple takes up to 100)
  const spoken = () => [...new Set(["LangGraph", "LLM", "API", "state", "node", "edge", "tool", "prompt", "endpoint", "entry point", ...names().list.map((x) => x.name.replace(/[_.]+/g, " ").trim())])].slice(0, 100);
  const VOPT = { langs: [VLANG], processLocally: true };  // on the device: "available", "downloadable" (its language model, once), "downloading" or not at all
  const local = async () => { try { return SR && "processLocally" in SR.prototype ? await SR.available(VOPT) : ""; } catch { return ""; } };
  const mic = window.lgsNative ? { start: (id) => lgsNative.voice("start", id, VLANG, spoken()), stop: () => lgsNative.voice("stop") } : {
    async start(id) {
      const on = (type, more) => heard({ id, type, ...more });
      const st = await local();
      if (st !== "available") { on("prep"); await SR.install?.(VOPT).catch(() => 0); if ((await local()) !== "available") return on("error", { code: "no-lang" }); }
      if (V.s?.id !== id) return;
      const r = this.r = new SR();
      Object.assign(r, { lang: VLANG, continuous: true, interimResults: true, processLocally: true });
      r.onstart = () => on("ready");
      r.onresult = (e) => on("text", { text: [...e.results].map((x) => x[0].transcript).join("") });
      r.onerror = (e) => { const code = { "not-allowed": "mic-denied", "service-not-allowed": "mic-denied", "audio-capture": "no-mic", "language-not-supported": "no-lang" }[e.error]; if (e.error !== "no-speech" && e.error !== "aborted") on("error", { code: code || "failed" }); };
      r.onend = () => on("end");
      r.start();
    },
    stop() { this.r?.stop(); this.r = null; },
  };
  if (!window.lgsNative) {
    V.off = "이 브라우저에서는 음성 입력을 쓸 수 없습니다. 소리를 이 컴퓨터 안에서만 처리하는지 확인되지 않습니다. macOS 앱에서 쓸 수 있습니다.";
    local().then((st) => { if (["available", "downloadable", "downloading"].includes(st)) { V.off = ""; renderVoice(); } });
  } else if (!lgsNative.voice) V.off = "앱을 업데이트하면 음성 입력을 쓸 수 있습니다.";  // the app window is older than this page

  function startVoice(hold) {
    const t = el.q, a = t.selectionStart ?? t.value.length, z = t.selectionEnd ?? a, now = Date.now();
    V.err = null; closeAC();
    V.s = { id: ++V.id, phase: "start", head: t.value.slice(0, a), tail: t.value.slice(z), at: a, was: t.value, sel: [a, z], hold, said: "", seen: now, t0: now, place: voicePlace(), tick: setInterval(tickVoice, 300) };
    renderVoice(); t.focus();
    Promise.resolve(mic.start(V.s.id)).catch(() => heard({ id: V.id, type: "error", code: "failed" }));
  }
  function endVoice(err = null) { clearInterval(V.s?.tick); V.s = null; V.err = err; renderVoice(); }
  function dropVoice() { if (V.s) mic.stop(); if (V.s || V.err) endVoice(); }  // what is in the box stays, later words are ignored
  function cancelVoice() {  // Esc
    const { was, sel, said } = V.s; dropVoice();
    if (said) { el.q.value = was; el.q.setSelectionRange(...sel); renderComp(); }
  }
  // `why`: it was not the user who stopped it (true: nothing to say about it)
  function stopVoice(why) {  // the microphone is off now; the last words may still follow
    const s = V.s; if (!s || s.phase === "finish") return;
    if (s.phase !== "listen") return dropVoice();
    mic.stop(); s.phase = "finish"; s.why = why; s.seen = Date.now(); renderVoice();
  }
  const voicePlace = () => `${repo()?.path}|${snapshot()?.view || ""}`;
  function tickVoice() {
    const s = V.s, idle = Date.now() - s.seen, at = voicePlace();
    if (s.place.endsWith("|")) s.place = at;
    if (!C.open || el.comp.hidden || document.hidden || modalKind || (at !== s.place && !at.endsWith("|"))) return s.phase === "finish" ? 0 : stopVoice(true);
    if (s.hold && !document.hasFocus()) return stopVoice(true);  // the key's release went to another window
    if (s.phase === "finish" && idle > 8000) endVoice(verdict(s));
    else if (s.phase === "listen" && idle > 60000) stopVoice("idle");
    else if (s.phase === "listen" && Date.now() - s.t0 > 600000) stopVoice("limit");
  }
  const verdict = (s) => (s.why === true ? null : s.why || (s.said ? null : "nothing"));
  function heard(e) {
    const s = V.s; if (!s || e.id !== s.id) return;
    if (e.type === "level") return el.mic.style.setProperty("--lv", e.v);
    if (e.type === "prep") s.phase = "prep";
    else if (e.type === "ready") { s.phase = "listen"; s.seen = Date.now(); V.mic = e.mic || ""; }
    else if (e.type === "mic") V.mic = e.mic || "";
    else if (e.type === "text") { if (e.text.trim() !== s.said) { s.said = e.text.trim(); s.seen = Date.now(); putVoice(s); } return; }
    else if (e.type === "error") return endVoice(VMSG[e.code] ? e.code : "failed");
    else if (e.type === "end") return endVoice(verdict(s));
    renderVoice();
  }
  function putVoice(s) {
    const t = el.q, a = t.selectionStart, z = t.selectionEnd, was = s.at;
    const front = s.head + (s.said && /\S$/.test(s.head) ? " " : "") + s.said;
    t.value = front + (s.said && /^\S/.test(s.tail) ? " " : "") + s.tail; s.at = front.length;
    const move = (i) => (i >= was ? i + s.at - was : Math.min(i, s.at));  // the caret follows the words, a caret put elsewhere stays there
    t.setSelectionRange(move(a), move(z));
    renderComp(); t.scrollTop = t.value.length === s.at ? t.scrollHeight : t.scrollTop;
  }
  function renderVoice() {
    const s = V.s, m = s ? null : V.err === "off" ? [V.off] : VMSG[V.err], h = el.vox.hidden;
    el.mic.classList.toggle("on", s?.phase === "listen");
    if (!s) el.mic.style.removeProperty("--lv");
    el.mic.classList.toggle("wait", !!s && s.phase !== "listen");
    el.mic.setAttribute("aria-disabled", String(!!V.off));
    el.mic.setAttribute("aria-pressed", String(!!s));
    el.mic.setAttribute("aria-label", s ? "듣기 멈추기" : "말로 입력");
    el.mic.title = V.off || (s ? `듣기 마치기 (${MOD}E)` : `말로 입력 (${MOD}E 또는 Space 길게)\n소리는 이 컴퓨터 안에서만 처리합니다`);
    el.vox.hidden = !s && !m;
    el.vox.classList.toggle("err", !!m);
    const upd = V.err === "off" && window.lgsNative && S?.update?.latest;
    morph(el.vox, s ? `<i class="vd ${s.phase}"></i><span>${VSAY[s.hold && s.phase === "listen" ? "hold" : s.phase]}</span>` : m ? `${ic("alert")}<span>${esc(m[0])}${m[1] && window.lgsNative ? ` <a href="x-apple.systempreferences:com.apple.preference.security?${m[1]}">설정 열기</a>` : ""}${upd ? ` <button type="button" data-c="voice-upd">업데이트 보기</button>` : ""}</span>` : "");
    if (h !== el.vox.hidden && C.mode === "mini") place();
  }
  // ⌘E / Ctrl+E, also from the map's frame: start (opening the chat), again: stop. The key by its place, for a Korean layout.
  // Ctrl+E stays the end of the line on a Mac
  function voiceKey(e) {
    if (e.code !== "KeyE" || !(isMac ? e.metaKey && !e.ctrlKey : e.ctrlKey) || e.shiftKey || e.altKey || !frame() || modalKind) return false;
    e.preventDefault(); e.stopPropagation();
    if (!e.repeat) pressVoice();
    return true;
  }
  async function pressVoice() {
    if (V.s) return stopVoice();
    if (!C.open) { toggle(true); if (!C.st) await load(); }
    if (!C.st || !C.open || gate()) return;  // no AI chosen yet: the chat shows that first
    if (V.off) { V.err = "off"; renderVoice(); } else if (!V.s) startVoice();
  }
  addEventListener("lgs:voice", (e) => heard(e.detail));  // the macOS app
  addEventListener("pagehide", dropVoice);
  // Space held in the box: talk until it is released. The spaces typed meanwhile are taken back
  let held = null;
  el.q.addEventListener("keydown", (e) => {
    if (e.code !== "Space" || e.metaKey || e.ctrlKey || e.altKey || e.shiftKey || V.off) return;
    if (V.s?.hold) return e.preventDefault();
    if (!e.repeat) { held = V.s ? null : { at: Date.now(), v: el.q.value, a: el.q.selectionStart, z: el.q.selectionEnd }; return; }
    if (!held || V.s || Date.now() - held.at < 400) return;
    e.preventDefault(); el.q.value = held.v; el.q.setSelectionRange(held.a, held.z); held = null; startVoice(true);
  });
  addEventListener("keyup", (e) => { if (e.code === "Space") { held = null; if (V.s?.hold) stopVoice(); } }, true);
  el.mic.addEventListener("click", () => { if (V.off) { V.err = V.err ? null : "off"; renderVoice(); } else if (V.s) stopVoice(); else startVoice(); });

  // clicks inside the window
  el.chat.addEventListener("click", async (e) => {
    const t = e.target.closest("button, [data-conv], [data-pick], a[data-c]");
    if (!t) { if (C.pop && !e.target.closest(".cpop")) { C.pop = null; renderHead(); renderModelPop(); } return; }
    const d = t.dataset;
    if (d.del) { e.stopPropagation(); await post("/api/chat/delete", { path: C.path, conv: d.del }); if (d.del === C.conv) C.conv = null; return load(); }
    if (d.conv) { C.conv = d.conv; C.pop = null; C.applied = {}; if (C.aiMsg) clearAI(); return load(); }
    if (d.pick) { if (t.getAttribute("aria-disabled") !== "true") { C.pick = d.pick; renderBody(); } return; }
    if (d.login) return login(d.login);
    if (d.acct) return useAcct(d.acct);
    if (d.afColor) { C.adding.color = d.afColor; return renderBody(); }
    if (d.afSso) { C.adding.sso = d.afSso === "1"; return renderBody(); }
    if (d.model) {
      C.pop = null;
      if (d.prov !== C.st?.provider) { await connect(d.prov); }
      return setSettings({ model: d.model });
    }
    if (d.mode) return setMode(d.mode);
    if (d.attRm) { C.att.splice(+d.attRm, 1); render(); return el.q.focus(); }
    if (d.rm) { C.removed.add(d.rm); return renderCtx(); }
    if (d.ask !== undefined) return send(d.ask);
    if (d.steps) { C.openSteps.has(d.steps) ? C.openSteps.delete(d.steps) : C.openSteps.add(d.steps); return renderBody(); }
    if (d.ref) return d.kind === "node" ? map()?.focus(null, d.ref) : map()?.openView(d.kind === "tool" ? "tools" : "state", d.ref);
    if (d.file) return openCode(d.file, Number(d.line) || null);
    if (d.focus) return map()?.focus(d.graph, d.focus);
    if (d.view) return map()?.openView(d.view, d.filter);
    if ("clearAi" in d) return clearAI();
    if (d.reapply) return reapply(d.reapply);
    if (d.retry) return retry(+d.retry);
    if (d.copyMsg) { navigator.clipboard?.writeText(curConv()?.messages[+d.copyMsg]?.text || ""); return toast("답을 복사했습니다"); }
    if (d.copy) { navigator.clipboard?.writeText(d.copy); return toast("복사했습니다"); }
    const c = d.c;
    if (!c) return;
    if (["hist", "model", "more", "acct"].includes(c)) { C.pop = C.pop === c ? null : c; renderHead(); renderAcctPop(); return renderModelPop(); }
    C.pop = null;
    if (c === "close") return toggle(false);
    if (c === "mini") return setMode("mini");
    if (c === "expand") return setMode(C.prevMode || "float");
    if (c === "new") return newConv();
    if (c === "pin") { C.pinned = C.pinned ? null : structuredClone(C.snap); return renderCtx(); }
    if (c === "ctx-off") { C.off = true; return renderCtx(); }
    if (c === "thread-off") { C.thread = null; window.lgsCollabShell?.dropThread(); return renderCtx(); }
    if (c === "issue-draft") return send("이 스레드 내용으로 GitHub 이슈 초안을 만들어 줘.");
    if (c === "ctx-on") { C.off = false; C.removed.clear(); return renderCtx(); }
    if (c === "src") return setSettings({ source: !srcOn() });
    if (c === "src-set") return setSettings({ source: $("input[name=src]:checked", el.body)?.value === "on" });
    if (c === "recheck") { e.preventDefault(); await post("/api/chat/auth", {}); return load(); }
    if (c === "connect") return connect(C.pick);
    if (c === "switch") { C.switching = true; C.pick = C.st?.provider === "claude" ? "codex" : "claude"; return render(); }
    if (c === "want-cancel") { e.preventDefault(); return toggle(false); }
    if (c === "switch-cancel") { e.preventDefault(); C.switching = false; C.pick = null; return render(); }
    if (c === "disconnect") return disconnect();
    if (c === "acct-add") { C.adding = { label: "개인", color: "#e8833a" }; return render(); }
    if (c === "acct-cancel") { e.preventDefault(); C.adding = null; return render(); }
    if (c === "acct-login") {
      el.body.querySelectorAll("[data-af]").forEach((i) => { C.adding[i.dataset.af] = i.value.trim(); });
      const j = await post("/api/chat/account", { add: true, ...C.adding });
      if (j.error) return toast(j.error, "alert");
      C.adding.id = j.id; await load(); return watchAdd(j.id);
    }
    if (c === "acct-edit") { const a = curAcct(); if (a) C.adding = { edit: a.id, label: a.label, color: a.color }; return render(); }
    if (c === "acct-save") {
      el.body.querySelectorAll("[data-af]").forEach((i) => { C.adding[i.dataset.af] = i.value.trim(); });
      const j = await post("/api/chat/account", { edit: true, id: C.adding.edit, label: C.adding.label, color: C.adding.color });
      if (j.error) return toast(j.error, "alert");
      C.adding = null; return load();
    }
    if (c === "acct-remove") {
      const a = ACCTS().find((x) => x.id === C.adding?.edit); if (!a) return;
      if (!confirm(`${a.label} 계정을 제거할까요? 이 계정의 설정 폴더에서 로그아웃하고 폴더를 지웁니다.`)) return;
      const j = await post("/api/chat/account", { remove: true, id: a.id });
      if (j.error) return toast(j.error, "alert");
      C.adding = null; C.conv = null; toast(`${a.label} 계정을 제거했습니다`); return load();
    }
    if (c === "acct-default") { const id = C.st.settings.account === C.st.account ? "" : C.st.account; return setSettings({ account: id }); }
    if (c === "acct-ok") { const q = C.confirmQ; C.confirmQ = null; await post("/api/chat/account", { confirm: true, id: C.st.account }); C.confirmOk = true; await load(); return send(q); }
    if (c === "voice-upd") return window.lgsUpdate?.show();
    if (c === "rebuild") return rebuildOrRefresh();
    if (c === "clear-ai") return clearAI();
  });
  el.chat.addEventListener("change", (e) => { if (e.target.name === "wsrc" && C.want) { C.want.src = e.target.value === "on"; render(); } });
  el.chat.addEventListener("keydown", (e) => {
    const r = e.target.closest("[data-conv], [data-pick]");
    if (r && r === e.target && (e.key === "Enter" || (e.key === " " && r.dataset.pick))) { e.preventDefault(); r.click(); }
  });
  // node chips in answers light up their node on the map
  el.body.addEventListener("mouseover", (e) => { const b = e.target.closest(".nref.node"); if (b) map()?.glow(b.dataset.ref); });
  el.body.addEventListener("mouseout", (e) => { if (e.target.closest(".nref.node")) map()?.glow(null); });
  el.pill.addEventListener("click", () => toggle(true));
  // the app behind dims while the floating window has focus (not when docked or folded to one line)
  const focusDim = () => document.body.classList.toggle("chat-focus", C.open && C.mode === "float" && el.chat.contains(document.activeElement));
  el.chat.addEventListener("focusin", focusDim);
  el.chat.addEventListener("focusout", () => setTimeout(focusDim));

  // keys: ⌘K toggles, ⌘N new conversation (inside the chat), Esc stops / clears marks / closes
  function esc_() {
    if (V.s) { cancelVoice(); return true; }
    if (C.ac) { closeAC(); return true; }
    if (C.pop) { C.pop = null; renderHead(); renderModelPop(); return true; }
    if (busy()) { stop(); return true; }
    if (map()?.hasAI()) { clearAI(); return true; }
    if (C.open) { toggle(false); return true; }
    return false;
  }
  addEventListener("keydown", (e) => {
    const mod = e.metaKey || e.ctrlKey;
    if (!frame() || modalKind) return;
    if (mod && e.code === "KeyK") { e.preventDefault(); toggle(); return; }
    if (voiceKey(e)) return;
    if (C.pop === "acct" && !mod && /^[1-9]$/.test(e.key) && ACCTS()[+e.key - 1]) { e.preventDefault(); useAcct(ACCTS()[+e.key - 1].id); return; }  // account menu: 1, 2, …
    if (mod && e.shiftKey && e.code === "KeyA" && nextAcct()) { e.preventDefault(); return; }
    if (mod && e.code === "KeyN" && C.open && el.chat.contains(document.activeElement)) { e.preventDefault(); newConv(); return; }
    if (e.key === "Escape" && (C.open || map()?.hasAI())) {
      if (esc_()) { e.preventDefault(); e.stopImmediatePropagation(); }
    }
  }, true);  // capture: decide before the code viewer's own Esc closes it
  // the map (iframe) calls these
  window.lgsChat = {
    toggle: () => toggle(),
    voiceKey,
    nextAccount: () => nextAcct(),
    busy: () => busy() || !!C.sending,  // an answer is streaming: the app does not swap the map under it
    esc: () => (C.open || map()?.hasAI() ? esc_() : false),
    attach(it) {  // right-click › AI에게 질문하기: nothing is sent, the conversation goes on
      if (!C.open) toggle(true);
      if (C.att.some((a) => JSON.stringify(a) === JSON.stringify(it))) toast("이미 첨부한 항목입니다");
      else if (C.att.length >= 10) toast("한 번에 10개까지 첨부합니다", "alert");
      else C.att.push(it);
      render(); el.q.focus();
    },
    askAbout(name) { if (!C.open) toggle(true); C.pinned = null; C.removed.clear(); C.off = false; insertName(name); },
    dragOver(x, y) {
      const r = el.cin.getBoundingClientRect();
      const on = C.open && !el.chat.hidden && x >= r.left - 12 && x <= r.right + 12 && y >= r.top - 16 && y <= r.bottom + 12;
      el.cin.classList.toggle("drop", on);
      return on;
    },
    dropNode(x, y, name) { const on = this.dragOver(x, y); el.cin.classList.remove("drop"); if (on) insertName(name); return on; },
    // the map's Settings: which provider answers in the chat, and with which model
    settings() {
      const ps = C.st?.providers || {};
      return { provider: C.st?.provider || null, model: C.st?.settings?.model || null,
        providers: Object.fromEntries(Object.keys(PROV).map((p) => { const a = ps[p] || {};
          return [p, { name: PROV[p].name, installed: !!a.installed, logged_in: !!a.logged_in, account: a.account || "", models: (a.models || []).map((m) => ({ id: m.id, name: m.name })) }]; })) };
    },
    async setProvider(p) {
      const a = C.st?.providers?.[p] || {};
      if (!PROV[p]) return false;
      // not installed or not logged in: the chat's own connect screen walks through it
      if (!a.installed || !a.logged_in) { if (!C.open) toggle(true); C.switching = true; C.pick = p; render(); return false; }
      if (C.st?.provider !== p) await connect(p);
      return true;
    },
    // Versions › 상세설명 (or, with its own words in `say`, SSE 응답 › AI 예시) without a usable AI: this screen, held for it. null: it was closed there
    connectFor(w) {
      if (!w) { if (C.want) { dropWant(false); toggle(false); } return; }
      C.want = { ...w, src: C.st?.public ? true : null }; C.adding = null; C.confirmQ = null; C.pick = null;
      if (C.mode === "mini") C.mode = "float";
      toggle(true); el.body.scrollTop = 0;
    },
    isPublic: () => C.st?.public === true,
    attachThread(t) { if (!C.open) toggle(true); C.thread = t; C.off = false; renderCtx(); el.q.focus(); },
    rerender: () => renderBody(),
    sourceSetting: () => (C.st ? C.st.settings?.source ?? null : null),
    setSource: (on) => setSettings({ source: !!on }),
    async setModel(p, id) {
      if (C.st?.provider !== p && !(await this.setProvider(p))) return false;
      await setSettings({ model: id });
      return true;
    },
  };
  load();
})();
