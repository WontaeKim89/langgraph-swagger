// Map comments, mentions and "chat -> issue" (lgs app only; a map file opened elsewhere never loads this).
// One file, two places: inside the map iframe (pins, right-click, composer, thread panel, Settings view)
// and in the app shell (the header bell, the account chip, the chat's thread chip and issue draft card).
// Every GitHub write is a button the user pressed; the AI chat never gets a token or a write tool.
(() => {
  const ICONS = `<svg width="0" height="0" style="position:absolute" aria-hidden="true"><defs>
    <symbol id="i-cm" viewBox="0 0 24 24"><path d="M4.5 5.5h15a1.5 1.5 0 0 1 1.5 1.5v9a1.5 1.5 0 0 1-1.5 1.5H10l-4.5 3.5V17.5h-1A1.5 1.5 0 0 1 3 16V7a1.5 1.5 0 0 1 1.5-1.5z"/></symbol>
    <symbol id="i-bell" viewBox="0 0 24 24"><path d="M6 16.5V11a6 6 0 0 1 12 0v5.5l1.5 2h-15z"/><path d="M10 20.5a2 2 0 0 0 4 0"/></symbol>
    <symbol id="i-lockc" viewBox="0 0 24 24"><rect x="5" y="10.5" width="14" height="10" rx="2.5"/><path d="M8 10.5V8a4 4 0 0 1 8 0v2.5"/></symbol>
    <symbol id="i-linkc" viewBox="0 0 24 24"><path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/></symbol>
    <symbol id="i-sparkc" viewBox="0 0 24 24"><path d="M12 3.5c.6 4.4 2.6 6.9 8 8.5-5.4 1.6-7.4 4.1-8 8.5-.6-4.4-2.6-6.9-8-8.5 5.4-1.6 7.4-4.1 8-8.5z"/><path d="M19 3v3M17.5 4.5h3"/></symbol>
    <symbol id="i-okc" viewBox="0 0 24 24"><path d="m5 12.5 4.5 4.5L19 7.5"/></symbol>
    <symbol id="i-xc" viewBox="0 0 24 24"><path d="M6 6l12 12M18 6 6 18"/></symbol>
    <symbol id="i-eyec" viewBox="0 0 24 24"><path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z"/><circle cx="12" cy="12" r="2.8"/></symbol>
    <symbol id="i-codec" viewBox="0 0 24 24"><path d="m8.5 8-4 4 4 4M15.5 8l4 4-4 4"/></symbol>
    <symbol id="i-sendc" viewBox="0 0 24 24"><path d="M4 12 20 4l-6 16-2.5-6.5z"/></symbol>
    <symbol id="i-issue" viewBox="0 0 24 24"><circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="1.6" fill="currentColor"/></symbol>
    <symbol id="i-hist" viewBox="0 0 24 24"><path d="M4 12a8 8 0 1 0 2.4-5.7L4 8.5"/><path d="M4 4v4.5h4.5M12 8v4.5l3 2"/></symbol>
    <symbol id="i-copyc" viewBox="0 0 24 24"><rect x="8.5" y="8.5" width="11.5" height="11.5" rx="2.2"/><path d="M15.5 8.5V6.2A2.2 2.2 0 0 0 13.3 4H6.2A2.2 2.2 0 0 0 4 6.2v7.1a2.2 2.2 0 0 0 2.2 2.2h2.3"/></symbol>
    <symbol id="i-penc" viewBox="0 0 24 24"><path d="M4 20h4L19 9l-4-4L4 16z"/></symbol>
    <symbol id="i-trashc" viewBox="0 0 24 24"><path d="M5 7h14M10 7V5h4v2M7 7l1 13h8l1-13"/></symbol>
    <symbol id="i-keyc" viewBox="0 0 24 24"><circle cx="8" cy="15" r="4"/><path d="m10.8 12.2 8.7-8.7M16.5 6.5l2.5 2.5"/></symbol>
    <symbol id="i-dbc" viewBox="0 0 24 24"><ellipse cx="12" cy="6" rx="7.5" ry="2.8"/><path d="M4.5 6v12c0 1.5 3.4 2.8 7.5 2.8s7.5-1.3 7.5-2.8V6M4.5 12c0 1.5 3.4 2.8 7.5 2.8s7.5-1.3 7.5-2.8"/></symbol>
    <symbol id="i-sync" viewBox="0 0 24 24"><path d="M20 11a8 8 0 0 0-14.6-4.5L4 8"/><path d="M4 4v4h4"/><path d="M4 13a8 8 0 0 0 14.6 4.5L20 16"/><path d="M20 20v-4h-4"/></symbol>
    <!-- GitHub's mark (Simple Icons "github", CC0 path data), unmodified, to name the service -->
    <symbol id="i-gh" viewBox="0 0 24 24"><path fill="currentColor" stroke="none" d="M12 .297c-6.63 0-12 5.373-12 12 0 5.303 3.438 9.8 8.205 11.385.6.113.82-.258.82-.577 0-.285-.01-1.04-.015-2.04-3.338.724-4.042-1.61-4.042-1.61C4.422 18.07 3.633 17.7 3.633 17.7c-1.087-.744.084-.729.084-.729 1.205.084 1.838 1.236 1.838 1.236 1.07 1.835 2.809 1.305 3.495.998.108-.776.417-1.305.76-1.605-2.665-.3-5.466-1.332-5.466-5.93 0-1.31.465-2.38 1.235-3.22-.135-.303-.54-1.523.105-3.176 0 0 1.005-.322 3.3 1.23.96-.267 1.98-.399 3-.405 1.02.006 2.04.138 3 .405 2.28-1.552 3.285-1.23 3.285-1.23.645 1.653.24 2.873.12 3.176.765.84 1.23 1.91 1.23 3.22 0 4.61-2.805 5.625-5.475 5.92.42.36.81 1.096.81 2.22 0 1.606-.015 2.896-.015 3.286 0 .315.21.69.825.57C20.565 22.092 24 17.592 24 12.297c0-6.627-5.373-12-12-12"/></symbol>
  </defs></svg>`;
  document.body.insertAdjacentHTML("beforeend", ICONS);
  const E = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const I = (n, cls = "i") => `<svg class="${cls}"><use href="#i-${n}"/></svg>`;
  const POST = (route, body) => fetch(route, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).then((r) => r.json()).catch(() => ({ error: "앱 서버에 연결하지 못했습니다" }));
  const ROLES = ["READ", "TRIAGE", "WRITE", "MAINTAIN", "ADMIN"];
  const atLeast = (r, need) => !!r && ROLES.indexOf(r) >= ROLES.indexOf(need);
  const ROLE_KO = { READ: "의견", TRIAGE: "이슈 생성", WRITE: "이슈 생성", MAINTAIN: "관리", ADMIN: "관리" };
  const ago = (iso) => { const s = (Date.now() - new Date(iso)) / 1000; if (!(s >= 0)) return ""; if (s < 60) return "방금"; if (s < 3600) return `${Math.floor(s / 60)}분 전`; if (s < 86400) return `${Math.floor(s / 3600)}시간 전`; if (s < 86400 * 7) return `${Math.floor(s / 86400)}일 전`; const d = new Date(iso); return `${d.getMonth() + 1}-${String(d.getDate()).padStart(2, "0")}`; };
  const hue = (login) => { let h = 0; for (const c of String(login)) h = (h * 31 + c.charCodeAt(0)) % 360; return h; };
  const av = (login, cls = "") => `<span class="cav ${cls}" style="--h:${hue(login)}" aria-hidden="true">${E(String(login || "?")[0].toLowerCase())}</span>`;
  // a post's text: escaped, then **bold**, `code`, @mentions, http(s) links, line breaks (nothing else)
  const md = (t) => E(t).replace(/`([^`\n]+)`/g, "<code>$1</code>").replace(/\*\*([^*\n]+)\*\*/g, "<b>$1</b>")
    .replace(/!\[([^\]\n]*)\]\((https?:\/\/[^)\s]+)\)/g, `<a class="cimg" href="$2" target="_blank" rel="noopener">${I("eyec", "i sm")}$1 · 첨부 이미지 (GitHub 에서 보기)</a>`)
    .replace(/\[([^\]\n]+)\]\((https?:\/\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>')
    .replace(/(^|[^\w/])@([A-Za-z0-9][\w-]{0,38})/g, '$1<span class="cmen">@$2</span>').replace(/\n/g, "<br>");
  const body = (t) => String(t || "").replace(/^\*\*지도 의견\*\*[^\n]*\n+/, "").replace(/<!--[\s\S]*?-->/g, "").trim();
  const IN_MAP = !!window.lgsMap;

  // ======================================================================= the map (iframe)
  if (IN_MAP) {
    const PATH = new URLSearchParams(location.search).get("path") || "";
    const C = { st: parent.lgsCollabState || null, panel: null, comp: null, hide: localStorage.getItem("lgs-cm-hide") === "1", resolved: false, menu: null, setTab: "ai", tabNode: null };
    const shaNow = () => String(HIST?.head?.short || M.meta.git || "").replace("+dirty", "");
    const prNow = () => (HIST?.merges || [])[0]?.pr;
    const conn = () => !!(C.st && C.st.login && C.st.info);
    const me = () => C.st?.info?.viewer || C.st?.login || "";
    const role = () => C.st?.info?.role || null;
    const threads = () => (C.st?.threads || []);
    const gByName = (name, graphs = M.graphs) => graphs.find((g) => displayName(g) === name) || (graphs === M.graphs ? G[name] : null);
    const KABBR = { llm: "LLM", decision: "DEC", tool: "TOOL", http: "HTTP", interrupt: "HITL", subgraph: "SUB", embedding: "EMB" };
    function sig(g, n) {  // what a node does, short: compared across commits to say "changed"
      const c = evCounts(n);
      const calls = Object.keys(KABBR).filter((k) => c[k]).map((k) => KABBR[k] + c[k]).join(",");
      const out = [...new Set(g.edges.filter((e) => e.source === n.name).map((e) => e.target === "__end__" ? "END" : e.target))].sort().join(",");
      return `r:${(n.reads || []).length} w:${(n.writes || []).length} calls:${calls} out:${out}`;
    }
    function sigDiff(a, b) {
      const p = (s) => Object.fromEntries(String(s).split(" ").map((x) => [x.split(":")[0], x.slice(x.indexOf(":") + 1)]));
      const A = p(a), B = p(b), L = { r: "받는 state", w: "Output", calls: "Call", out: "나가는 경로" };
      return Object.keys(L).filter((k) => A[k] !== B[k]).map((k) => `${L[k]} ${A[k] || "없음"} → ${B[k] || "없음"}`).join(" · ");
    }
    // where a thread's anchor is in this map: same / changed (what) / gone / none (anchor lost on GitHub web)
    function status(t, graphs = M.graphs) {
      const a = t.anchor;
      if (!a) return { s: "none" };
      const g = gByName(a.graph, graphs);
      if (!g) return { s: "gone" };
      if (a.kind === "edge") return g.edges.some((e) => e.source === a.edge?.[0] && e.target === a.edge?.[1]) ? { s: "same", g } : { s: "gone", g };
      if (a.kind === "view") return { s: "same", g };
      if (a.kind === "region") { const k = (a.nodes || []).filter((x) => g.nodes.some((n) => n.name === x)).length; return k ? { s: k === (a.nodes || []).length ? "same" : "changed", g, what: k < (a.nodes || []).length ? `영역의 노드 ${(a.nodes || []).length - k}개 삭제됨` : "" } : { s: "gone", g }; }
      const n = g.nodes.find((x) => x.name === a.node);
      if (!n) return { s: "gone", g };
      const now = sig(g, n);
      return a.sig && a.sig !== now ? { s: "changed", g, n, what: sigDiff(a.sig, now) } : { s: "same", g, n };
    }
    const onNode = (t, g, name) => t.anchor && t.anchor.graph === displayName(g) && (t.anchor.node === name || (t.anchor.kind === "edge" && t.anchor.edge?.[0] === name));
    const nodeThreads = (g, name) => threads().filter((t) => onNode(t, g, name) && status(t).s !== "gone");
    const openOf = (list) => list.filter((t) => !t.closed);
    const gone = () => threads().filter((t) => !t.closed && ["gone", "none"].includes(status(t).s));

    // ---- pins on the flow: count of open threads per node (blue), orange dot = mentions me, white dot = node changed
    function pins(svg, F) {
      svg.querySelectorAll(".cpin").forEach((x) => x.remove());
      if (!conn() || C.hide) return;
      const g = G[F.gid]; if (!g) return;
      const byId = new Map(g.nodes.map((n) => [mid(n.name), n]));
      svg.querySelectorAll(".node").forEach((el) => {
        const n = byId.get(el.dataset.nid); if (!n) return;
        const list = nodeThreads(g, n.name), open = openOf(list);
        if (!open.length && !(C.resolved && list.length)) return;
        const r = el.querySelector("rect.label-container, rect"); if (!r) return;
        const x = +r.getAttribute("x") + +r.getAttribute("width") - 10, y = +r.getAttribute("y") - 9;
        const num = open.length || list.length, w = num > 9 ? 30 : 25;
        const mine = open.some((t) => t.me), changed = list.some((t) => status(t).s === "changed");
        const p = document.createElementNS("http://www.w3.org/2000/svg", "g");
        p.setAttribute("class", `cpin${open.length ? "" : " done"}`);
        p.setAttribute("transform", `translate(${x} ${y})`);
        p.dataset.node = n.name; p.dataset.graph = g.id;
        p.innerHTML = `<title>${open.length ? `열린 의견 ${open.length}` : `해결된 의견 ${list.length}`}${changed ? " · 작성 후 노드 변경" : ""}</title><rect width="${w}" height="16" rx="5"/>
          <path class="bub" d="M5 4.5h7a1.5 1.5 0 0 1 1.5 1.5v3.5A1.5 1.5 0 0 1 12 11H8.2L6 12.8V11h-1A1.5 1.5 0 0 1 3.5 9.5V6A1.5 1.5 0 0 1 5 4.5z"/>
          <text x="${num > 9 ? 21 : 19}" y="8.3" dy=".35em" text-anchor="middle">${num}</text>${mine ? `<circle class="me" cx="${w}" cy="0" r="3.4"/>` : ""}${changed ? `<circle class="chg" cx="0" cy="16" r="3"/>` : ""}`;
        p.addEventListener("pointerdown", (e) => e.stopPropagation());
        p.addEventListener("click", (e) => { e.stopPropagation(); const l = open.length ? open : list; l.length === 1 ? openThread(l[0].id) : openList({ graph: g.id, node: n.name }); });
        el.appendChild(p);
      });
    }
    const flows = () => [FLOW, FSUB].filter((F) => F.el?.isConnected && F.el.querySelector("svg"));
    const repin = () => flows().forEach((F) => pins(F.el.querySelector("svg"), F));

    // ---- what the right panel shows: a thread, or a list (node / old-version / all)
    function openThread(id) { C.panel = { mode: "thread", id }; showPanel(); markRead(id); }
    function openList(f) { C.panel = { mode: "list", ...f }; showPanel(); }
    function closePanel() { C.panel = null; const rp = $("#rp"); if (rp) rp.dataset.mode = ""; renderRight(); }
    function showPanel() {
      if (S.tab !== "map") { go({ tab: "map" }); return; }
      if (UI.detailCollapsed) toggleDetail(false);
      renderRight();
    }
    function markRead(id) {
      const t = threads().find((x) => x.id === id);
      if (t && (C.st?.notifs || []).some((n) => n.unread && (n.number === t.number || n.title === t.title))) POST("/api/collab/act", { path: PATH, do: "read", thread: id }).then(() => parent.lgsCollabShell?.refresh());
    }
    const stChip = (st) => ({
      same: `<span class="cst ok">${I("okc")}이 버전에도 동일</span>`,
      changed: `<span class="cst chg">${I("hist")}변경</span>`,
      gone: `<span class="cst gone">삭제됨</span>`,
      none: `<span class="cst gone">위치 없음</span>`,
    })[st.s];
    function threadPanel(rp, t) {
      closeAC();
      const st = status(t), a = t.anchor || {};
      const where = a.kind === "edge" ? `${E(a.edge?.[0])} → ${E(a.edge?.[1])}` : a.kind === "view" ? E(a.view_name || "") : a.kind === "region" ? `영역 · 노드 ${(a.nodes || []).length}` : `${E(a.node || "")}${a.item ? ` · ${E(a.item.name)}` : ""}`;
      const stLine = { same: `지금 지도(${E(shaNow())})와 쓴 시점(${E(a.sha)})의 노드가 동일합니다`, changed: `작성 후 변경: ${E(st.what || "")}`, gone: `지금 지도에는 이 노드가 없습니다. 이전 버전 의견입니다`, none: "GitHub 웹에서 숨은 위치 정보가 삭제되었습니다. 작성자가 다시 붙일 수 있습니다" }[st.s];
      const posts = [t, ...t.replies].filter((p) => !p.hidden);
      const mine = (p) => p.author === me();
      const canClose = t.author === me() || atLeast(role(), "TRIAGE");
      const iss = (t.issues || []).map((n) => ({ n, ...(C.st.issues?.[n] || {}) }));
      const closedIssue = !t.closed && iss.find((x) => x.state === "closed");
      const ai = parent.lgsCollabShell?.aiAllowed?.() !== false;
      rp.innerHTML = `<div class="panel-h">${I("cm")}<h2>의견 #${t.number}</h2><span class="cst ${t.closed ? "done" : "open"}">${t.closed ? (t.reason === "outdated" ? "이전 버전" : "해결됨") : "열림"}</span>
          <div class="act"><a class="btn" href="${E(t.url)}" target="_blank" rel="noopener">${I("gh")}GitHub 에서 보기</a><button class="icon-btn" data-cm="close" title="닫기 (Esc)" aria-label="닫기">${I("xc")}</button></div></div>
        <div class="scroll cthread">
          <div class="canc"><div class="l1">${I("cm", "i sm")}<b class="mono">${E(a.graph || "")} › ${where}</b><span class="mono muted">${E(a.sha || "")}</span>${a.code ? `<button class="loc" data-code="${E(a.code.split(":")[0])}" data-line="${E(a.code.split(":")[1] || "")}">${E(a.code)}</button>` : ""}</div>
            ${(a.moved || []).length ? `<div class="l2 muted">이전 위치: ${a.moved.map((m) => `${E(m.node)} (${E(m.sha)}) · ${E(m.by)} 가 이동`).join(" → ")}</div>` : ""}
            <div class="l2">${stChip(st)}<span class="muted">${stLine}</span>${st.s !== "gone" && st.s !== "none" && a.node ? `<button class="lnk" data-cm="focus" data-g="${E(a.graph)}" data-n="${E(a.node)}">지도에서 보기</button>` : ""}</div></div>
          ${a.kind === "region" ? `<div class="cregcard"><svg viewBox="0 0 64 40" aria-hidden="true"><rect x="6" y="6" width="52" height="28" rx="5"/></svg><span><b>선택 영역</b><small>${E((a.nodes || []).join(" · ") || "노드 없음")} · 노드로 다시 그림</small></span><button class="btn sm" data-cm="region">지도에서 보기</button></div>` : ""}
          ${closedIssue ? `<div class="cask">${I("issue")}<span>연결된 이슈 <b>#${closedIssue.n}</b> 이 닫혔습니다. 이 의견도 해결로 표시할까요?</span>${canClose ? `<button class="btn" data-cm="resolve">해결로 표시</button>` : ""}</div>` : ""}
          <div class="cposts">${posts.map((p) => `<div class="cpost" data-post="${E(p.id)}">${av(p.author)}<div class="cb"><div class="ch"><b>${E(p.author)}</b><span class="muted">${ago(p.created)}${p.edited ? " · 수정됨" : ""}</span>
              ${mine(p) && !t.locked ? `<span class="pact"><button class="icon-btn sm" data-cm="edit" data-post="${E(p.id)}" title="수정" aria-label="수정">${I("penc")}</button><button class="icon-btn sm" data-cm="del" data-post="${E(p.id)}" title="삭제" aria-label="삭제">${I("trashc")}</button></span>` : ""}</div>
              <div class="ct">${body(p.body) === "_(삭제된 의견)_" ? `<span class="muted">삭제된 의견</span>` : md(body(p.body))}</div></div></div>`).join("")}</div>
          ${t.locked ? `<p class="muted csm">${I("lockc", "i sm")}잠긴 스레드입니다. 답글을 달 수 없습니다.</p>` : `<div class="creply"><span class="mini">${I("cm", "i sm")}</span><input id="cmReply" placeholder="답글 쓰기, @ 로 멘션" aria-label="답글" autocomplete="off"><kbd>⌘Enter</kbd></div>`}
          <div class="cacts">${ai ? `<button class="btn btn-primary" data-cm="chat">${I("cm")}채팅으로 가져오기</button>` : ""}
            ${t.closed ? `<button class="btn" data-cm="reopen" ${canClose ? "" : "disabled"}>다시 열기</button>` : `<button class="btn" data-cm="resolve" ${canClose ? "" : "disabled"}>${I("okc")}해결로 표시</button>`}
            <button class="btn" data-cm="copy">${I("linkc")}링크 복사</button></div>
          ${ai ? "" : `<p class="muted csm">${I("lockc", "i sm")}이 레포는 팀 옵션으로 AI 채팅에 쓰지 않습니다.</p>`}
          ${canClose ? "" : `<p class="muted csm">다른 사람의 스레드는 triage 이상이 해결합니다. <button class="lnk" data-cm="perm">권한 보기</button></p>`}
          <div class="cissues">${iss.length ? iss.map((x) => `<a class="ciss" href="${E(x.url || "#")}" target="_blank" rel="noopener">${I("issue")}<b>#${x.n}</b><span>${E(x.title || "")}</span><span class="cst ${x.state === "closed" ? "done" : "open"}">${x.state === "closed" ? "닫힘" : "열림"}</span></a>`).join("") : `<p class="muted csm">연결된 이슈 없음. 채팅에서 이슈를 만들면 여기에 붙습니다.</p>`}</div>
        </div>`;
      const inp = $("#cmReply", rp);
      if (inp) { mentionAC(inp); inp.addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey || !C.ac)) { if (C.ac && !(e.metaKey || e.ctrlKey)) return; e.preventDefault(); closeAC(); act({ do: "reply", thread: t.id, text: inp.value }, () => { inp.value = ""; inp.blur(); toast("답글을 달았습니다"); }); } }); }
    }
    const row = (t) => { const st = status(t), a = t.anchor || {};
      return `<button class="crow" data-cm="open" data-id="${E(t.id)}">${av(t.author)}<span class="cc"><span class="t1"><b>${E(t.author)}</b><span class="muted">#${t.number} · ${ago(t.created)}</span>${t.me ? `<span class="cst me">@ 나를 멘션</span>` : ""}${t.closed ? `<span class="cst done">해결됨</span>` : st.s === "changed" ? `<span class="cst chg">바뀜</span>` : ""}</span>
        <span class="t2">${E(body(t.body).slice(0, 120))}</span><span class="t3 mono muted">${E(a.graph || "")} › ${E(a.node || (a.edge || []).join(" → ") || a.view_name || "위치 없음")} · ${E(a.sha || "")}${t.replies.length ? ` · 답글 ${t.replies.length}` : ""}</span></span></button>`; };
    // offline / closed network: GitHub did not answer the last sync; the cached comments stay readable
    const offNote = () => C.st && C.st.offline ? `<div class="cwarn">${I("alert", "i sm")}<span>GitHub 에 연결할 수 없습니다. 마지막으로 받은 의견만 표시합니다.</span></div>` : "";
    function listPanel(rp, p) {
      let list = threads(), title = "의견", sub = "";
      if (p.node) { const g = G[p.graph]; list = list.filter((t) => onNode(t, g, p.node)); title = `${p.node} 의 의견`; }
      else if (p.old) { list = gone(); title = "이전 버전 의견"; sub = "지금 지도에 없는 노드 · 위치를 잃은 의견"; }
      const open = list.filter((t) => !t.closed), done = list.filter((t) => t.closed);
      const back = (C.st.returned || []).map((x) => `<div class="cback">${I("sync", "i sm")}<span><b>보내지 못한 ${x.do === "comment" ? "의견" : "글"}</b> · ${E((x.text || "").slice(0, 60))}<small>${E(x.reason || "")}</small></span><button class="btn sm" data-cm="resend" data-q="${E(x.qid)}">다시 보내기</button><button class="btn sm" data-cm="drop" data-q="${E(x.qid)}">버리기</button></div>`).join("");
      rp.innerHTML = `<div class="panel-h">${I("cm")}<h2>${E(title)}</h2><span class="muted hint-sm">열림 <span class="num">${open.length}</span>${sub ? ` · ${E(sub)}` : ""}</span><div class="act"><button class="icon-btn" data-cm="close" aria-label="닫기" title="닫기 (Esc)">${I("xc")}</button></div></div>
        <div class="scroll clist">${offNote()}${back}${open.map(row).join("") || `<div class="empty">${I("cm")}<div><b>열린 의견이 없습니다</b><br>노드를 우클릭하거나 노드를 선택한 뒤 C 를 눌러 남깁니다.</div></div>`}
        ${done.length ? `<div class="sech">해결된 의견 <span class="muted num">${done.length}</span></div>${done.map(row).join("")}` : ""}</div>`;
    }

    // ---- the composer (right-click › 의견 남기기, or C on the selected node)
    function anchorFor(tg) {
      const g = tg.g, n = tg.node && g.nodes.find((x) => x.name === tg.node);
      const a = { kind: tg.kind, graph: displayName(g), sha: shaNow() };
      if (n) { a.node = n.name; a.ref = refNode(g, n); a.sig = sig(g, n); if (n.func) a.code = `${n.func.file}:${n.func.line}`; }
      if (tg.edge) { a.edge = tg.edge; a.ref = `lgs://edge/${displayName(g)}#${tg.edge.join(">")}`; }
      if (tg.item) a.item = tg.item;
      if (tg.view_name) { a.view_name = tg.view_name; a.ref = `lgs://view/${tg.view}#${tg.view_name}`; }
      if (tg.kind === "region") { a.nodes = tg.nodes; a.edges = tg.edges; a.view = tg.rect; a.ref = `lgs://graph/${displayName(g)}`; }
      const el = n && FLOW.el?.querySelector(`.node[data-nid="${mid(n.name)}"]`);
      if (el) { const b = el.getBBox(); const m = (el.getAttribute("transform") || "").match(/translate\(([-\d.]+)[ ,]+([-\d.]+)/);
        a.view = { x: Math.round((m ? +m[1] : 0) + b.x), y: Math.round((m ? +m[2] : 0) + b.y), w: Math.round(b.width), h: Math.round(b.height) }; }
      if (a.view) a.dir = (tg.F || FLOW).dir || "TB";  // view coordinates belong to the direction they were drawn in
      return a;
    }
    const dkey = (a) => `lgs-cm-draft:${C.st?.remote?.slug}:${a.graph}:${a.node || (a.edge || []).join(">") || a.view_name}`;
    function compose(tg, at) {
      closeMenu();
      if (!conn()) { go({ tab: "settings" }); C.setTab = "github"; render(); toast("먼저 GitHub 에 연결하세요"); return; }
      const a = anchorFor(tg);
      C.comp = { a, tg };
      const pub = C.st.info && !C.st.info.private;
      const where = a.kind === "region" ? `${a.graph} › 영역 · 노드 ${a.nodes.length} · 경로 ${a.edges.length}` : a.node ? `${a.graph} › ${a.node}${a.item ? ` · ${a.item.name}` : ""}` : a.edge ? `${a.graph} › ${a.edge.join(" → ")}` : `${a.view_name}`;
      const canImg = a.kind === "region" && atLeast(role(), "WRITE") && C.st.options?.image_attach !== false;
      let box = $("#cmComp"); if (!box) { document.body.insertAdjacentHTML("beforeend", `<div class="ccomp-pop" id="cmComp" role="dialog" aria-label="의견 남기기"></div>`); box = $("#cmComp"); }
      const mode = C.st.info.mode === "discussions" ? `Discussions "Map comments"` : "Issues + lgs:comment";
      box.innerHTML = `<div class="cch"><b>의견 남기기</b><span class="muted">초안 자동 저장</span><button class="icon-btn sm" data-cm="cancel" aria-label="닫기">${I("xc")}</button></div>
        <div class="cachip"><span class="aw">${I("cm", "i sm")}${E(where)}</span><span class="mono">${E(a.sha)}</span>${prNow() ? `<span class="muted">#${prNow()} 기준</span>` : ""}</div>
        <textarea id="cmText" rows="4" placeholder="무엇이 이상한지, @ 로 볼 사람을 호출합니다" aria-label="의견">${E(localStorage.getItem(dkey(a)) || "")}</textarea>
        <div class="cwarn" id="cmWarn" hidden></div>
        ${a.kind === "region" ? `<label class="cattach${canImg ? "" : " dis"}"><input type="checkbox" id="cmImg" ${canImg ? "" : "disabled"}>${I("eyec", "i sm")}<span><b>선택 영역 첨부</b><small>${canImg ? "PNG 를 이 레포의 lgs-assets 브랜치에 올려 본문에 링크합니다. 끄면 좌표만 저장(앱이 다시 그림)" : "좌표만 저장합니다. 이미지는 write 이상이고 팀 옵션이 켜져 있어야 합니다"}</small></span></label>` : ""}
        <div class="cfoot">${pub ? `<span class="pub">${I("eyec", "i sm")}공개 레포 · 누구나 볼 수 있음</span>` : `<span class="muted">${I("lockc", "i sm")}비공개 레포 · ${E(mode)}</span>`}
          <span class="sp"></span><button class="btn" data-cm="cancel">취소</button><button class="btn btn-primary" data-cm="send">${I("sendc")}보내기 <kbd>⌘↵</kbd></button></div>`;
      const r = at || { x: innerWidth / 2 - 200, y: innerHeight / 3 };
      box.style.left = `${Math.max(8, Math.min(r.x, innerWidth - 420))}px`;
      box.classList.add("on");
      box.style.top = `${Math.max(8, Math.min(r.y, innerHeight - box.offsetHeight - 8))}px`;
      const ta = $("#cmText");
      ta.focus(); ta.setSelectionRange(ta.value.length, ta.value.length);
      ta.addEventListener("input", () => { localStorage.setItem(dkey(a), ta.value); unknownMention(ta); });
      ta.addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); send(); } });
      mentionAC(ta);
    }
    function unknownMention(ta) {
      const people = new Set((C.st.people || []).map((p) => p.login.toLowerCase()));
      const bad = [...ta.value.matchAll(/(?:^|[^\w/])@([A-Za-z0-9][\w-]{0,38})(?=[\s,.!?)])/g)].map((m) => m[1]).filter((x) => !people.has(x.toLowerCase()));
      const w = $("#cmWarn"); if (!w) return;
      w.hidden = !bad.length;
      if (bad.length) w.innerHTML = `${I("bell", "i sm")}<span><b>@${E(bad.join(", @"))}</b> 는 이 레포 권한이 없어 알림이 가지 않습니다.</span>`;
    }
    function closeComp() { $("#cmComp")?.classList.remove("on"); C.comp = null; closeAC(); }
    async function send(publicOk) {
      const ta = $("#cmText"); if (!ta || !C.comp) return;
      const a = C.comp.a, text = ta.value.trim();
      if (!text) { ta.focus(); return; }
      const b = $('[data-cm="send"]', $("#cmComp")); b.disabled = true;
      const image = $("#cmImg")?.checked ? await regionPNG(C.comp.tg) : null;
      if ($("#cmImg")?.checked && !image) toast("이 창에서는 이미지를 만들 수 없어 좌표만 보냅니다");
      const j = await POST("/api/collab/act", { path: PATH, do: "comment", anchor: a, text, public_ok: !!publicOk, ...(image ? { image } : {}) });
      b.disabled = false;
      if (j.need === "public_ok") {
        const w = $("#cmWarn"); w.hidden = false;
        requestAnimationFrame(() => { const bx = $("#cmComp"); bx.style.top = `${Math.max(8, Math.min(parseFloat(bx.style.top), innerHeight - bx.offsetHeight - 8))}px`; });
        w.innerHTML = `${I("eyec", "i sm")}<span><b>공개 레포입니다.</b> 이 의견은 GitHub 에서 누구나 볼 수 있습니다. 고객 코드·데이터를 적지 마세요.</span><button class="btn" data-cm="send-pub">확인하고 보내기</button>`;
        return;
      }
      if (j.error) { toast(j.error); return; }
      clearRegion();
      localStorage.removeItem(dkey(a)); closeComp(); toast(j.queued ? `오프라인입니다. 보내기 대기열에 넣었습니다 · ${j.note}` : `의견 #${j.number} 을 남겼습니다`);
      parent.lgsCollabShell?.refresh();
    }
    async function act(body, done) {
      const j = await POST("/api/collab/act", { path: PATH, ...body });
      if (j.error) { if (j.need === "role") toastPerm(j.error); else toast(j.error); return; }
      if (j.queued) { done?.(j); toast(`오프라인입니다. 보내기 대기열에 넣었습니다 · ${j.note}`); parent.lgsCollabShell?.refresh(); return; }
      done?.(j); parent.lgsCollabShell?.refresh();
    }
    function toastPerm(msg) { toast(msg); }

    // ---- @mention autocomplete (people who can see the repo, from GitHub)
    function closeAC() { $("#cmAC")?.remove(); C.ac = null; }
    function mentionAC(inp) {
      const upd = () => {
        const v = inp.value.slice(0, inp.selectionStart), m = v.match(/(?:^|\s)@([\w-]*)$/);
        if (!m) { closeAC(); return; }
        const q = m[1].toLowerCase(), list = (C.st.people || []).filter((p) => p.login.toLowerCase().startsWith(q) || (p.name || "").toLowerCase().includes(q)).slice(0, 6);
        if (!list.length) { closeAC(); return; }
        C.ac = { inp, list, i: Math.min(C.ac?.i || 0, list.length - 1), q };
        let box = $("#cmAC"); if (!box) { document.body.insertAdjacentHTML("beforeend", `<div class="cac" id="cmAC" role="listbox"></div>`); box = $("#cmAC"); }
        box.innerHTML = list.map((p, i) => `<button role="option" aria-selected="${i === C.ac.i}" data-login="${E(p.login)}">${av(p.login)}<b>${E(p.login)}</b><span class="muted">${E(p.name || "")}</span></button>`).join("")
          + `<div class="cach muted">레포 권한이 있는 사람만 보입니다 · ↑↓ 선택 · Enter</div>`;
        const r = inp.getBoundingClientRect(), h = box.offsetHeight;
        box.style.left = `${Math.min(r.left + 24, innerWidth - 260)}px`;
        box.style.top = `${r.bottom + 4 + h < innerHeight ? r.bottom + 4 : Math.max(4, r.top - h - 4)}px`;
      };
      inp.addEventListener("input", upd);
      inp.addEventListener("keydown", (e) => {
        if (!C.ac) return;
        if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); C.ac.i = (C.ac.i + (e.key === "ArrowDown" ? 1 : C.ac.list.length - 1)) % C.ac.list.length; upd(); }
        else if ((e.key === "Enter" && !(e.metaKey || e.ctrlKey)) || e.key === "Tab") { e.preventDefault(); e.stopImmediatePropagation(); pickAC(C.ac.list[C.ac.i].login); }
        else if (e.key === "Escape") { e.stopPropagation(); closeAC(); }
      }, true);
      inp.addEventListener("blur", () => setTimeout(closeAC, 150));
    }
    document.addEventListener("pointerdown", (e) => { if (e.target.closest("#cmAC")) e.preventDefault(); }, true);  // keep the input focused
    document.addEventListener("click", (e) => { const o = e.target.closest("#cmAC [data-login]"); if (o && C.ac) pickAC(o.dataset.login); });
    function pickAC(login) {
      const { inp } = C.ac, pos = inp.selectionStart, v = inp.value;
      const start = v.slice(0, pos).lastIndexOf("@");
      inp.value = v.slice(0, start) + "@" + login + " " + v.slice(pos);
      inp.selectionStart = inp.selectionEnd = start + login.length + 2;
      closeAC(); inp.dispatchEvent(new Event("input")); inp.focus();
    }

    // ---- right-click menu
    function target(e) {
      const pin = e.target.closest(".cpin"); if (pin || e.target.closest("[data-private]")) return null;  // rows of a database, an address: never into a comment or a question
      const svgNode = e.target.closest(".diagram svg .node");
      const F = svgNode ? (svgNode.closest("#subDiagram") ? FSUB : FLOW) : null;
      if (svgNode && F) { const g = G[F.gid], n = g.nodes.find((x) => mid(x.name) === svgNode.dataset.nid); return n ? { kind: "node", g, node: n.name } : null; }
      const lk = e.target.closest(".diagram svg .lk");
      if (lk) { const F2 = lk.closest("#subDiagram") ? FSUB : FLOW, g = G[F2.gid]; const nm = (id) => id === "__start__" ? "__start__" : id === "__end__" ? "__end__" : g.nodes.find((x) => mid(x.name) === id)?.name;
        const s = nm(lk.dataset.s), t = nm(lk.dataset.t); return s && t ? { kind: "edge", g, edge: [s, t] } : null; }
      // the drawer of an opened sub-graph shows that graph's node, #detail the map's
      const sub = !!e.target.closest("#dHead, #dBody"), g = G[sub ? S.sub : S.graph], node = sub ? S.subNode : S.node;
      const it = e.target.closest(":is(#detail, #dBody) :is(.chip, .ev, .route, .mcard, .erow:not(.cmt))");
      const pick = e.target.closest("#rp [data-pick], #detail [data-pick]");
      if (pick && g && !(it && RANGE?.intersectsNode(it))) return { kind: "node", g, node: pick.dataset.pick, el: pick };
      if (it && node) return { kind: "item", g, node, el: it, item: { type: it.classList.contains("route") ? "route" : it.matches(".ev, .mcard, .erow.call") ? "call" : "field", name: ($(".ecx", it) || it).innerText.trim().split("\n")[0].slice(0, 80) } };
      const el = e.target.closest(".view:not(#v-map):not(#v-settings) tbody tr, .cd-rows .r, .lv-r[data-line], .ins-r, .trow, #rp :is(.frow, .qt tr, .fxt tbody tr), #stDock tbody tr");
      if (!el || e.target.closest("input, textarea, select")) return null;
      if (el.matches(".cd-rows .r") && window.lgsCode?.state().file?.startsWith("lib:")) return null;  // a library's source is not the project's: no comments on it
      const lv = el.matches(".lv-r") && window.lgsLogic?.state();  // a step of 판단 순서: its line in the code
      if (lv) return { kind: "view", g: G[S.graph] || M.graphs[0], el, line: `${lv.file}:${el.dataset.line}`, view: "code", view_name: `Code · ${lv.file}:${el.dataset.line}` };
      const line = el.matches(".cd-rows .r") ? `${window.lgsCode?.state().file}:${$(".n", el).textContent}` : el.closest(".cfile") && (el.dataset.n || el.dataset.o) ? `${el.closest(".cfile").dataset.path}:${el.dataset.n || el.dataset.o}` : null;
      const view = el.matches(".cd-rows .r") ? "code" : S.tab;
      return { kind: "view", g: G[S.graph] || M.graphs[0], el, line, view, view_name: `${VIEW_TITLE[view] || view} · ${line || el.innerText.split("\t").slice(0, 2).join(" · ").replace(/\s+/g, " ").trim().slice(0, 80)}` };
    }

    // ---- "AI에게 질문하기": what was clicked, as the chat's attachment (chat.js draws the chip, chat.py masks it and adds the source lines)
    const canAsk = () => !!parent.lgsChat?.attach && C.st?.options?.ai_chat !== "deny" && parent.lgsCollabShell?.aiAllowed?.() !== false;
    const ASK_MAX = 4000;  // characters of text one item carries; the chip says when it was cut
    function askItem(tg) {
      const a = anchorFor(tg), el = tg.el, n = tg.node && tg.g.nodes.find((x) => x.name === tg.node), view = tg.view || S.tab;
      const flat = (x) => (x.querySelector(":scope > .eno") ? $(".ecx", x).innerText + " " + $$(".etg, .elin", x).map((y) => y.innerText).join(" ") : x.innerText).replace(/\s*\t\s*/g, " | ").replace(/\s+/g, " ").trim();
      const it = { screen: VIEW_TITLE[view] || view, ref: a.ref };
      if (M.meta.version_view) it.version = M.meta.version_view.short;  // a past map: its lines are not today's files
      if (tg.kind === "view") it.label = tg.line ? tg.line.split("/").pop() : tg.view_name;
      else { it.graph = a.graph; it.label = tg.edge ? tg.edge.join(" → ") : tg.kind === "region" ? `영역 · 노드 ${tg.nodes.length} · 경로 ${tg.edges.length}` : `${tg.node}${tg.item ? ` · ${tg.item.name}` : ""}`; }
      if (n) { it.node = n.name; it.at = a.code; }
      if (tg.edge) it.edge = tg.edge;
      if (tg.kind === "region") {
        it.nodes = tg.nodes.map((name) => { const f = tg.g.nodes.find((x) => x.name === name)?.func; return f ? `${name} (${f.file}:${f.line})` : name; });
        it.edges = tg.edges.map((x) => x.join(" → "));
      }
      if (el && ["item", "view"].includes(tg.kind)) {
        // the panel or block the row stands in, and the line the row itself points at
        const f = $(".ef", el), head = el.closest(".editor") ? $(".cmt", el.closest(".editor")) : el.closest(".fsec") ? $("h3", el.closest(".fsec")) : null;
        const sec = [el.closest("#rp") && tg.kind === "view" ? $("#detailHead h2")?.innerText : view === "state" ? M.schemas[S.schema]?.name : "", head && flat(head).replace(/^# /, "")].filter(Boolean).join(" › ");
        if (sec) it.section = sec;
        if (f) { it.field = f.innerText.replace(/^"|"$/g, ""); if (tg.node) it.label = `${tg.node} · ${it.field}`; }
        const sites = $("[data-sites]", el), code = $("[data-code]", el);
        if (tg.line) it.at = tg.line;
        else if (sites) { const l = JSON.parse(sites.dataset.sites), on = $("span", sites)?.textContent; it.at = (l.find((x) => String(x[1]) === on) || l[0]).join(":"); if (l.length > 1) it.sites = l.slice(0, 8).map((x) => x.join(":")); }
        else if (code) it.at = `${code.dataset.code}:${code.dataset.line}`;
        else it.at = el.innerText.match(/[\w./-]+\.\w+:\d+/)?.[0] || it.at;
      }
      it.code = !!el?.closest(".cd-rows, table.cd, .lv-r");  // its text is source code: goes out only when source reading is on
      const text = tg.text || (el && ["item", "view"].includes(tg.kind) ? flat(el) : "");
      if (tg.text) it.selected = true;
      if (tg.text && el.matches(".cd-rows .r")) {  // several lines selected: first and last
        const on = $$(".r", el.parentNode).filter((r) => tg.range.intersectsNode(r)).map((r) => +$(".n", r).textContent);
        if (on.length > 1) { it.at = it.at.replace(/\d+$/, on[0]); it.end = on.at(-1); it.label = `${it.label.replace(/\d+$/, on[0])}–${it.end}`; }
      }
      if (text) it.text = text.slice(0, ASK_MAX);
      if (text.length > ASK_MAX) it.cut = text.length;
      return it;
    }
    // the text the user had selected when the right button went down: WebKit (and Chrome on a Mac) then selects the word under
    // the pointer by itself. The menu puts the user's own selection back, and nothing else counts as selected
    let RANGE = null, pressed = false;
    const selRange = () => { const s = getSelection(); return s.rangeCount && !s.isCollapsed ? s.getRangeAt(0).cloneRange() : null; };
    const setRange = (r) => { const s = getSelection(); s.removeAllRanges(); if (r) s.addRange(r); };
    document.addEventListener("pointerdown", (e) => { if (e.button === 2 || (e.button === 0 && e.ctrlKey)) { RANGE = selRange(); pressed = true; } }, true);
    // a ⌃-click's release counts as a click on the selection and clears it (WebKit), after the menu opened
    document.addEventListener("mouseup", () => { const r = C.menu && RANGE; if (r) setTimeout(() => { if (C.menu && !selRange()) setRange(r); }); }, true);
    function closeMenu() {
      const m = $("#cmMenu"), mn = C.menu; C.menu = null;
      if (m) { m.classList.remove("on"); m.inert = true; }
      if (mn?.tg.kind === "region" && !mn.keep) clearRegion();
    }
    // with the map's other floating layers (template.html closeFloats); a comment box with text stays until the view changes (its draft is saved either way)
    window.lgsFloats?.push((why) => { closeMenu(); closeAC(); if (C.comp && (why === "view" || !$("#cmText")?.value.trim())) closeComp(); });
    document.addEventListener("contextmenu", (e) => {
      if (e.target.closest?.("#cmMenu")) { e.preventDefault(); return; }
      if (!pressed) RANGE = selRange();  // the keyboard's menu key: no press before it
      pressed = false;
      const tg = target(e); if (!tg) return;
      e.preventDefault(); e.stopPropagation(); hideTip();  // this menu replaces right-click → chat (it has AI에게 질문하기)
      setRange(RANGE);
      if (RANGE && tg.el && RANGE.intersectsNode(tg.el) && !$$("[data-private]").some((x) => RANGE.intersectsNode(x))) { tg.range = RANGE; tg.text = String(getSelection()).trim(); }
      showMenu(tg, e.clientX, e.clientY);
    }, true);
    function showMenu(tg, x, y) {
      closeMenu();
      const a = anchorFor(tg), ask = canAsk(), region = tg.kind === "region";
      C.menu = { tg, x, y, ask: ask && askItem(tg), back: document.activeElement };
      const nList = tg.node ? threads().filter((t) => onNode(t, tg.g, tg.node)) : [];
      const isNode = tg.kind === "node";
      let m = $("#cmMenu"); if (!m) { document.body.insertAdjacentHTML("beforeend", `<div class="cmenu" id="cmMenu" role="menu" tabindex="-1"></div>`); m = $("#cmMenu"); }
      const n = tg.node && tg.g.nodes.find((x) => x.name === tg.node);
      m.innerHTML = `<div class="mh mono">${E(region ? `영역 · 노드 ${tg.nodes.length} · 경로 ${tg.edges.length}` : a.ref || a.view_name || "")}</div>
        <button role="menuitem" class="hot" data-cm="m-comment">${I("cm")}의견 남기기<kbd>C</kbd></button>
        ${ask ? `<button role="menuitem" data-cm="m-ask">${I("sparkc")}AI에게 질문하기<kbd>A</kbd></button>` : ""}
        ${nList.length ? `<button role="menuitem" data-cm="m-list">${I("eyec")}이 ${isNode ? "노드" : "항목"}의 의견 ${nList.length}개 보기</button>` : ""}
        ${n && window.lgsLogic?.ofNode(n) ? `<div class="msep"></div><button role="menuitem" data-cm="m-logic">${I("route")}판단 순서 보기</button>` : ""}
        ${n?.func ? `${n && window.lgsLogic?.ofNode(n) ? "" : `<div class="msep"></div>`}<button role="menuitem" data-cm="m-code">${I("codec")}코드 보기</button>` : ""}
        ${a.ref && !region ? `<button role="menuitem" data-cm="m-link">${I("linkc")}링크 복사</button>` : ""}
        ${tg.text ? `<button role="menuitem" data-cm="m-copy">${I("copyc")}선택한 텍스트 복사</button>` : ""}
        ${region ? "" : `<div class="msep"></div><div class="mhint">${I("eyec", "i sm")}영역 선택으로 ${ask ? "의견·질문" : "의견"}<kbd>⇧ 드래그</kbd></div>`}`;
      // a row stays readable: the menu opens under it, or above it near the window's bottom edge
      const r = tg.kind !== "node" && tg.el?.getBoundingClientRect(), row = r && r.height < 60 && y >= r.top && y <= r.bottom ? r : null;
      const h = m.offsetHeight, top = row ? row.bottom + 4 : y;
      m.style.left = `${Math.max(8, Math.min(x, innerWidth - m.offsetWidth - 8))}px`;
      m.style.top = `${Math.max(8, top + h + 8 <= innerHeight ? top : row && row.top - h - 4 >= 8 ? row.top - h - 4 : innerHeight - h - 8)}px`;
      m.inert = false; m.classList.add("on");
      focusItem(m);
    }
    // focus inside the menu, without the text selection going away (WebKit clears it when focus moves)
    function focusItem(b) { const r = selRange(); b?.focus({ preventScroll: true }); if (r && !selRange()) setRange(r); }
    document.addEventListener("mousedown", (e) => { if (e.target.closest("#cmMenu")) e.preventDefault(); });  // a click in the menu keeps it too
    document.addEventListener("pointerdown", (e) => {
      if (!e.target.closest("#cmMenu")) closeMenu();
      if (!e.target.closest("#cmComp, #cmAC, #cmMenu") && C.comp && !$("#cmText")?.value.trim()) closeComp();
    });

    // ---- every click in this file's UI
    document.addEventListener("click", (e) => {
      const b = e.target.closest("[data-cm]"); if (!b) return;
      const k = b.dataset.cm, t = C.panel?.mode === "thread" && threads().find((x) => x.id === C.panel.id);
      const mn = C.menu;
      ({
        "m-comment": () => { mn.keep = true; compose(mn.tg, { x: mn.x + 8, y: mn.y + 8 }); },
        "m-list": () => { closeMenu(); openList({ graph: mn.tg.g.id, node: mn.tg.node }); },
        "m-ask": () => { closeMenu(); parent.lgsChat?.attach(mn.ask); },
        "m-copy": () => { closeMenu(); navigator.clipboard?.writeText(mn.tg.text); toast("복사했습니다"); },
        "m-logic": () => { closeMenu(); const { g, node } = mn.tg, n = g.nodes.find((x) => x.name === node), x = lgsLogic.ofNode(n); if (x) { if (g.id === S.graph) go({ tab: "map", graph: g.id, node }); lgsLogic.open(n.func.file, x.line); } },
        "m-code": () => { closeMenu(); const n = mn.tg.g.nodes.find((x) => x.name === mn.tg.node); parent.postMessage({ lgs: "code", file: n.func.file, line: n.func.line }, location.origin); },
        "m-link": () => { closeMenu(); const a = anchorFor(mn.tg); navigator.clipboard?.writeText(`lgs://open?repo=${C.st?.remote?.slug || ""}&sha=${a.sha}&ref=${encodeURIComponent(a.ref)}`); toast("링크를 복사했습니다"); },
        "cancel": closeComp,
        "send": () => send(false),
        "send-pub": () => send(true),
        "close": closePanel,
        "open": () => openThread(b.dataset.id),
        "region": () => t && showRegion(t),
        "resend": () => { const it = (C.st.returned || []).find((x) => x.qid === b.dataset.q); if (it) act({ ...it, do: it.do, qid: undefined }, () => act({ do: "drop", qid: it.qid })); },
        "drop": () => act({ do: "drop", qid: b.dataset.q }, () => toast("삭제했습니다")),
        "focus": () => { const g = gByName(b.dataset.g); if (g) go({ tab: "map", graph: g.id, node: b.dataset.n }); },
        "resolve": () => t && act({ do: "resolve", thread: t.id }, () => toast("해결로 표시했습니다")),
        "reopen": () => t && act({ do: "reopen", thread: t.id }, () => toast("다시 열었습니다")),
        "copy": () => { if (!t) return; navigator.clipboard?.writeText(`lgs://open?repo=${C.st.remote.slug}&sha=${t.anchor?.sha || ""}&ref=${encodeURIComponent(t.anchor?.ref || "")}&thread=${t.number}`); toast("링크를 복사했습니다 (GitHub 주소는 'GitHub 에서 보기')"); },
        "chat": () => t && parent.lgsCollabShell?.importThread(t, threadFacts(t)),
        "perm": () => { C.setTab = "github"; go({ tab: "settings" }); },
        "edit": () => t && editPost(t, b.dataset.post),
        "del": () => t && confirmBox(b.closest(".cpost"), "이 글을 삭제할까요? 첫 글이면 스레드는 남고 '삭제된 의견'으로 표시됩니다.", "삭제", () => act({ do: "delete", thread: t.id, post: b.dataset.post }, () => toast("삭제했습니다"))),
        "list-all": () => openList({}),
        "list-old": () => openList({ old: true }),
        "toggle-hide": () => { C.hide = !C.hide; localStorage.setItem("lgs-cm-hide", C.hide ? "1" : "0"); repin(); mapHead(); },
      })[k]?.();
    });
    function confirmBox(host, msg, ok, fn) {  // inline confirm (no browser dialogs)
      host.querySelector(".cconf")?.remove();
      host.insertAdjacentHTML("beforeend", `<div class="cconf"><span>${E(msg)}</span><button class="btn" data-x="no">취소</button><button class="btn bad" data-x="ok">${E(ok)}</button></div>`);
      const box = host.querySelector(".cconf");
      box.addEventListener("click", (e) => { const x = e.target.closest("[data-x]"); if (!x) return; box.remove(); if (x.dataset.x === "ok") fn(); });
    }
    function editPost(t, id) {
      const p = id === t.id ? t : t.replies.find((x) => x.id === id), host = $(`.cpost[data-post="${CSS.escape(id)}"] .ct`); if (!p || !host) return;
      host.innerHTML = `<textarea class="cedit" rows="3">${E(body(p.body))}</textarea><div class="cacts"><button class="btn" data-x="no">취소</button><button class="btn btn-primary" data-x="ok">저장</button></div>`;
      host.addEventListener("click", (e) => { const x = e.target.closest("[data-x]"); if (!x) return; e.stopPropagation(); if (x.dataset.x === "no") renderRight(); else act({ do: "edit", thread: t.id, post: id, text: $(".cedit", host).value }, () => toast("수정했습니다")); });
    }
    // what the chat gets for this thread: its posts, the anchor, and the node's facts on this map
    function threadFacts(t) {
      const st = status(t);
      return { status: st.s, changed: st.what || null, node: st.n && st.g ? nodeFacts(st.g, st.n) : null };
    }

    // ---- region: Shift+drag on the flow, then a comment on what the box covers (stored as svg coordinates) or a question about it
    const svgPt = (svg, x, y) => { const p = svg.createSVGPoint(); p.x = x; p.y = y; return p.matrixTransform(svg.getScreenCTM().inverse()); };
    const hit = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
    function clearRegion() { $$(".cregion").forEach((x) => x.remove()); }
    function drawRegion(svg, r, label, live) {
      clearRegion();
      const ns = "http://www.w3.org/2000/svg", g2 = document.createElementNS(ns, "g");
      g2.setAttribute("class", `cregion${live ? " live" : ""}`);
      g2.innerHTML = `<rect x="${r.x}" y="${r.y}" width="${r.w}" height="${r.h}" rx="10"/>${label ? `<g transform="translate(${r.x} ${r.y - 20})"><rect class="lb" width="${label.length * 7 + 18}" height="17" rx="5"/><text x="9" y="8.5" dy=".35em">${E(label)}</text></g>` : ""}`;
      svg.appendChild(g2);
    }
    document.addEventListener("pointerdown", (e) => {
      if (!e.shiftKey || e.button !== 0 || !(conn() || canAsk())) return;
      const box = e.target.closest(".fscroll"); if (!box) return;
      const F = box.id === "subScroll" ? FSUB : FLOW, svg = F.el?.querySelector("svg"); if (!svg) return;
      e.preventDefault(); e.stopPropagation();
      const p0 = svgPt(svg, e.clientX, e.clientY), c0 = { x: e.clientX, y: e.clientY };
      let r = null, sr = null;
      const mv = (ev) => { const p1 = svgPt(svg, ev.clientX, ev.clientY); r = { x: Math.min(p0.x, p1.x), y: Math.min(p0.y, p1.y), w: Math.abs(p1.x - p0.x), h: Math.abs(p1.y - p0.y) };
        sr = { x: Math.min(c0.x, ev.clientX), y: Math.min(c0.y, ev.clientY), w: Math.abs(ev.clientX - c0.x), h: Math.abs(ev.clientY - c0.y) }; drawRegion(svg, r, "", true); };
      const scr = (el) => { const b = el.getBoundingClientRect(); return { x: b.left, y: b.top, w: b.width, h: b.height }; };
      const up = (ev) => {
        removeEventListener("pointermove", mv, true); removeEventListener("pointerup", up, true);
        if (!r || r.w < 12 || r.h < 12) { clearRegion(); return; }
        const g = G[F.gid], byId = new Map(g.nodes.map((n) => [mid(n.name), n.name]));
        const nodes = [...svg.querySelectorAll(".node")].filter((el) => byId.has(el.dataset.nid) && hit(sr, scr(el))).map((el) => byId.get(el.dataset.nid));
        const edges = [...new Set([...svg.querySelectorAll("path.lk")].filter((el) => hit(sr, scr(el)))
          .map((el) => { const s2 = byId.get(el.dataset.s) || el.dataset.s, t2 = byId.get(el.dataset.t) || el.dataset.t; return `${s2}>${t2}`; }))].map((x) => x.split(">"));
        const rr = { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.w), h: Math.round(r.h) };
        drawRegion(svg, rr, `영역 · 노드 ${nodes.length} · 경로 ${edges.length}`);
        const tg = { kind: "region", g, nodes, edges, rect: rr, F };
        if (canAsk()) showMenu(tg, ev.clientX + 12, ev.clientY - 40); else compose(tg, { x: ev.clientX + 12, y: ev.clientY - 40 });
      };
      addEventListener("pointermove", mv, true); addEventListener("pointerup", up, true);
    }, true);
    async function regionPNG(tg) {  // the region as a picture (Chrome; WebKit refuses SVG-with-HTML on a canvas)
      try {
        const svg = (tg.F || FLOW).el.querySelector("svg"), r = tg.rect, pad = 12;
        const clone = svg.cloneNode(true);
        clone.querySelectorAll(".cregion, .cpin").forEach((x) => x.remove());
        clone.setAttribute("viewBox", `${r.x - pad} ${r.y - pad} ${r.w + pad * 2} ${r.h + pad * 2}`);
        clone.setAttribute("width", r.w + pad * 2); clone.setAttribute("height", r.h + pad * 2);
        clone.setAttribute("data-theme", document.documentElement.dataset.theme || "light");
        const css = [...document.styleSheets].map((ss) => { try { return [...ss.cssRules].map((x) => x.cssText).join("\n"); } catch { return ""; } }).join("\n");
        const st = document.createElementNS("http://www.w3.org/2000/svg", "style"); st.textContent = css; clone.prepend(st);
        clone.style.background = getComputedStyle(document.body).backgroundColor;
        const img = new Image();
        let k = 2;
        img.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(new XMLSerializer().serializeToString(clone));
        await img.decode();
        const cv = document.createElement("canvas"); cv.width = (r.w + pad * 2) * k; cv.height = (r.h + pad * 2) * k;
        const cx = cv.getContext("2d"); cx.fillStyle = getComputedStyle(document.body).backgroundColor; cx.fillRect(0, 0, cv.width, cv.height); cx.drawImage(img, 0, 0, cv.width, cv.height);
        let url = cv.toDataURL("image/png");
        if (url.length > 1.3e6 && k > 1) { k = 1; cv.width /= 2; cv.height /= 2; cx.fillStyle = getComputedStyle(document.body).backgroundColor; cx.fillRect(0, 0, cv.width, cv.height); cx.drawImage(img, 0, 0, cv.width, cv.height); url = cv.toDataURL("image/png"); }
        return url.length > 1.3e6 ? null : url;
      } catch { return null; }
    }
    // reproduce a region comment's box: its own coordinates in the direction it was drawn in (older ones: top-down),
    // else the box around its nodes as drawn now; a region with no node is shown in its own direction for a moment
    async function showRegion(t) {
      const a = t.anchor, g = gByName(a.graph); if (!g) return;
      const dir = a.dir || "TB";
      if (S.graph !== g.id) go({ tab: "map", graph: g.id });
      await FLOW.drawn;
      let svg = FLOW.el?.querySelector("svg"); if (!svg) return;
      const label = `영역 · 노드 ${(a.nodes || []).length} · 경로 ${(a.edges || []).length}`;
      const els = (a.nodes || []).map((n) => svg.querySelector(`.node[data-nid="${mid(n)}"]`)).filter(Boolean);
      if (FLOW.dir !== dir && !els.length) {
        DIR_TMP[g.id] = dir; renderMap(); await FLOW.drawn; svg = FLOW.el?.querySelector("svg"); if (!svg) return;
        toast(`이 의견은 ${dir === "LR" ? "가로" : "세로"} 그림에서 쓴 영역이라 잠시 ${dir === "LR" ? "가로" : "세로"}로 보여 줍니다`);
      }
      if (FLOW.dir === dir) drawRegion(svg, a.view, label);
      else {
        const bs = els.map((el) => { const b = el.getBBox(), m = (el.getAttribute("transform") || "").match(/translate\(([-\d.e]+)[ ,]+([-\d.e]+)/), sp = svg.getScreenCTM().inverse().multiply(el.parentNode.getScreenCTM());
          const p = new DOMPoint((m ? +m[1] : 0) + b.x, (m ? +m[2] : 0) + b.y).matrixTransform(sp); return { x: p.x, y: p.y, w: b.width, h: b.height }; });
        const x = Math.min(...bs.map((b) => b.x)) - 12, y = Math.min(...bs.map((b) => b.y)) - 12;
        drawRegion(svg, { x, y, w: Math.max(...bs.map((b) => b.x + b.w)) + 12 - x, h: Math.max(...bs.map((b) => b.y + b.h)) + 12 - y }, label + " · 노드로 다시 그림");
      }
      svg.querySelector(".cregion")?.scrollIntoView({ block: "center", inline: "center", behavior: "smooth" });
    }

    // ---- C: comment on the selected node, A: ask the AI about it; inside the menu ↑ ↓ Enter, C and A act on what was clicked
    document.addEventListener("keydown", (e) => {
      const menu = $("#cmMenu.on");
      if (menu && !e.metaKey && !e.ctrlKey && !e.altKey) {
        const bs = $$("button", menu), i = bs.indexOf(document.activeElement);
        const to = { ArrowDown: i + 1, ArrowUp: i < 0 ? -1 : i - 1, Home: 0, End: -1 }[e.key];
        if (to !== undefined) { e.preventDefault(); e.stopImmediatePropagation(); focusItem(bs.at(to % bs.length)); return; }
        if (e.key === "Tab") { e.preventDefault(); closeMenu(); return; }
        const hot = { KeyC: "m-comment", KeyA: "m-ask" }[e.code];
        if (hot) { e.preventDefault(); e.stopImmediatePropagation(); $(`[data-cm="${hot}"]`, menu)?.click(); return; }
      }
      if (e.key === "Escape" && C.comp) { e.stopImmediatePropagation(); closeComp(); return; }
      if (e.key === "Escape" && menu) { e.stopImmediatePropagation(); const { back } = C.menu; closeMenu(); if (back?.isConnected && back !== document.body) focusItem(back); return; }
      if (e.key === "Escape" && C.panel && S.tab === "map" && !/INPUT|TEXTAREA/.test(document.activeElement?.tagName || "")) { e.stopImmediatePropagation(); closePanel(); return; }
      if ((e.metaKey || e.ctrlKey) && e.code === "Digit7" && !e.altKey && !e.shiftKey) { e.preventDefault(); go({ tab: "versions" }); return; }
      const ask = e.code === "KeyA" && canAsk();
      if ((e.code !== "KeyC" && !ask) || e.metaKey || e.ctrlKey || e.altKey || /INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName || "")) return;
      if (S.tab !== "map") return;
      const gid = S.sub && S.subNode ? S.sub : S.graph, name = S.sub && S.subNode ? S.subNode : S.node || AI.hover;
      if (!name) { toast(`${ask ? "질문할" : "의견을 남길"} 노드를 먼저 선택하세요 (우클릭도 됩니다)`); return; }
      const el = (gid === S.sub ? FSUB : FLOW).el?.querySelector(`.node[data-nid="${mid(name)}"]`);
      const r = el?.getBoundingClientRect();
      e.preventDefault();
      if (ask) { parent.lgsChat.attach(askItem({ kind: "node", g: G[gid], node: name })); return; }
      compose({ kind: "node", g: G[gid], node: name }, r ? { x: r.right + 10, y: r.top } : null);
    }, true);

    // ---- Flow header: 의견 N · 숨김, and "이전 버전 의견 N" on the version line
    function mapHead() {
      const act = $("#v-map .lp .panel-h .act"); if (!act) return;
      $("#cmHead")?.remove(); $("#cmOld")?.remove(); $(".cmq")?.remove();
      if (!conn()) return;
      const g = G[S.graph], open = openOf(threads()).length;
      const old = gone().length;
      act.insertAdjacentHTML("afterbegin", `<div class="seg cmseg" id="cmHead" role="group" aria-label="의견"><button data-cm="list-all" aria-pressed="${!C.hide && C.panel?.mode === "list" && !C.panel.old && !C.panel.node}" title="이 레포의 의견 목록">${I("cm", "i sm")}의견 <span class="num">${open}</span></button>${old ? `<button class="cold" id="cmOld" data-cm="list-old" aria-pressed="${!!C.panel?.old}" title="지금 지도에 없는 노드에 달린 의견">${I("hist", "i sm")}이전 버전 <span class="num">${old}</span></button>` : ""}<button data-cm="toggle-hide" aria-pressed="${C.hide}" title="지도 위 핀 숨기기">숨김</button></div>${(C.st.queue || []).length ? `<span class="cst chg cmq" title="연결되면 순서대로 보냅니다">${I("sync", "i sm")}보내기 대기 ${C.st.queue.length}</span>` : ""}`);
      void g;
    }
    // node panel: "의견 N" tab + the node's threads at the bottom
    function detail(g, n, head, bodyEl) {
      if (!conn() || !head || !bodyEl) return;
      const list = threads().filter((t) => onNode(t, g, n.name)), open = list.filter((t) => !t.closed);
      bodyEl.insertAdjacentHTML("afterbegin", `<div class="ctabs" role="tablist"><button role="tab" aria-selected="true">상세</button><button role="tab" aria-selected="false" data-cm-jump>의견 <span class="num">${open.length}</span></button><button class="lnk" data-cm-new>${I("cm", "i sm")}의견 남기기</button></div>`);
      bodyEl.querySelector(".detail")?.insertAdjacentHTML("beforeend", `<div class="sec" id="cmSec"><h3>${I("cm", "i")}이 노드의 의견 <span class="cst open">열림 ${open.length}</span></h3>${list.length ? list.map(row).join("") : `<span class="muted">아직 없습니다. 우클릭 › 의견 남기기 또는 C.</span>`}</div>`);
      bodyEl.querySelector("[data-cm-jump]").onclick = () => $("#cmSec")?.scrollIntoView({ behavior: "smooth", block: "start" });
      bodyEl.querySelector("[data-cm-new]").onclick = (e) => { const r = e.target.getBoundingClientRect(); compose({ kind: "node", g, node: n.name }, { x: r.left - 380, y: r.bottom + 6 }); };
    }
    function nodeList(g) {
      if (!conn()) return;
      const open = openOf(threads().filter((t) => t.anchor?.graph === displayName(g))).length;
      const h = $("#detailHead .hint-sm"); if (h && open) h.insertAdjacentHTML("beforeend", ` · 열린 의견 <span class="num">${open}</span>`);
      $$("#detail .nrow[data-pick]").forEach((r) => {
        const l = nodeThreads(g, r.dataset.pick), o = openOf(l).length, d = l.length - o;
        if (o) r.insertAdjacentHTML("beforeend", `<span class="cnb${l.some((t) => t.me && !t.closed) ? " me" : ""}">${I("cm", "i sm")}${o}</span>`);
        else if (d) r.insertAdjacentHTML("beforeend", `<span class="cnb done">해결 ${d}</span>`);
      });
    }

    // ================================================================= Settings (a page, in the app)
    const TABS = [["ai", "AI", "cm"], ["github", "GitHub", "gh"], ["notify", "알림", "bell"], ["perm", "권한", "keyc"], ["data", "데이터·개인정보", "lockc"]];
    function settings() {
      const v = $("#v-settings");
      v.innerHTML = `<div class="head"><h1 class="gtitle">Settings</h1></div>
        <div class="stabs" role="tablist">${TABS.map(([id, l, ic]) => `<button role="tab" aria-selected="${C.setTab === id}" data-st="${id}">${I(ic)}${l}</button>`).join("")}</div>
        <div class="sgrid" id="sBody"></div>`;
      $$(".stabs [data-st]", v).forEach((b) => b.onclick = () => { C.setTab = b.dataset.st; settings(); });
      ({ ai: setAI, github: setGH, notify: setNotify, perm: setPerm, data: setData })[C.setTab]?.($("#sBody"));
    }
    const card = (title, sub, inner, extra = "") => `<section class="panel scard"><div class="panel-h">${title}${sub ? `<span class="muted hint-sm">${sub}</span>` : ""}${extra ? `<div class="act">${extra}</div>` : ""}</div><div class="sbody">${inner}</div></section>`;
    const toggle = (key, on, title, sub, dis) => `<label class="stog${dis ? " dis" : ""}"><input type="checkbox" data-tog="${key}" ${on ? "checked" : ""} ${dis ? "disabled" : ""}><span class="sw"></span><span><b>${title}</b><small>${sub}</small></span></label>`;
    function setAI(box) {
      const c = parent.lgsChat?.settings?.() || { providers: {} }, P = c.provider;
      const src = parent.lgsCollabShell?.chatSource?.();
      const provs = Object.entries(c.providers).map(([p, a]) => `<button class="spick" data-prov="${p}" aria-pressed="${p === P}"><span class="rd"></span><span><b>${E(a.name)}</b><small>${E(a.name === "Claude" ? "Claude Code CLI" : "Codex CLI")} · ${a.installed ? (a.logged_in ? E(a.account || "구독 계정") : "로그인 필요") : "설치 필요"}</small></span>${a.installed && a.logged_in ? `<span class="cst ok">${I("okc")}로그인됨</span>` : ""}</button>`).join("");
      const cur = P && c.providers[P];
      const models = cur?.models?.length ? `<select class="sel" data-set-model>${cur.models.map((m) => `<option value="${E(m.id)}"${m.id === c.model ? " selected" : ""}>${E(m.name)}</option>`).join("")}</select>` : `<span class="muted">${P ? "연결 후 고를 수 있습니다" : "AI 제공자를 먼저 선택하세요"}</span>`;
      box.innerHTML = `<div class="scol">${card(`${I("cm")}<h2>AI 제공자</h2>`, "이 컴퓨터에 로그인한 구독 CLI 를 씁니다. API 키는 받지 않습니다",
        `<div class="spicks">${provs}</div><div class="srow"><span class="sl">모델</span>${models}</div>
         <div class="sl2">채팅에 보내는 내용</div>
         ${toggle("screen", true, "화면에 보이는 지도 요약", "항상 보냄. 노드·경로·지금 연 패널", true)}
         ${C.st?.options?.ai_chat === "no_source" ? toggle("source", false, "노드 코드 원문", "팀 옵션이 '코드 원문 제외'라 이 레포는 보내지 않습니다", true) : toggle("source", src === true, "노드 코드 원문", src == null ? "레포를 연 뒤 바꿀 수 있습니다" : "답에 필요할 때 레포 안 파일을 200줄까지 읽습니다", src == null)}
         ${toggle("thread", true, "가져온 의견 스레드", "\"채팅으로 가져오기\"를 누른 스레드만", true)}`)}</div>
        <div class="scol">${card(`${I("sync")}<h2>연결 확인</h2>`, "", `<div class="slog">${Object.values(c.providers).map((a) => `<div>${a.installed ? "✓" : "✗"} ${E(a.name)} CLI ${a.installed ? "찾음" : "없음"}${a.installed ? ` · ${a.logged_in ? "로그인됨" : "로그인 필요"}` : ""}</div>`).join("")}<div>✓ GitHub 쓰기 도구 없음 (이슈·답글은 앱이 버튼으로 직접)</div></div>`)}
          ${card(`${I("bell")}<h2>사용량 안내</h2>`, "", `<p class="sp1">앱이 Claude 구독 CLI 를 호출하면 2026-06-15 부터 구독의 Agent SDK 월 크레딧에서 차감됩니다. 남은 크레딧은 claude.ai 설정에서 확인합니다. ChatGPT(Codex CLI)는 그 요금제의 사용량 규칙을 따릅니다.</p>`)}</div>`;
      $$("[data-prov]", box).forEach((b) => b.onclick = () => parent.lgsChat?.setProvider(b.dataset.prov).then(() => settings()));
      $("[data-set-model]", box)?.addEventListener("change", (e) => parent.lgsChat.setModel(P, e.target.value).then(() => toast("채팅 모델을 변경했습니다")));
      $('[data-tog="source"]', box)?.addEventListener("change", (e) => parent.lgsCollabShell?.setChatSource(e.target.checked).then(() => settings()));
    }
    function setGH(box) {
      const st = C.st || {}, i = st.info, rem = st.remote, lj = st.login_job || {};
      if (!rem) { box.innerHTML = `<div class="scol">${card(`${I("gh")}<h2>GitHub 연결</h2>`, "", `<p class="sp1">${E(st.reason || "이 레포에는 GitHub 원격(origin)이 없습니다. 의견·멘션·이슈는 GitHub 레포에서만 쓸 수 있습니다.")}</p>`)}</div>`; return; }
      const accts = st.gh?.accounts || [];
      const ghCard = st.login ? `<div class="sacct">${av(st.login, "lg")}<span><b>${E(st.login)}</b><small>${E(rem.host)} · 토큰은 키 저장소에 보관 · ${st.method === "gh" ? "gh CLI 로그인 재사용" : "기기 코드 로그인"}</small></span><button class="btn" data-gh="switch">계정 바꾸기</button><button class="btn" data-gh="off">연결 해제</button></div>`
        : `<button class="spick" data-gh="gh" aria-pressed="${!!accts.length}"><span class="rd"></span><span><b>gh CLI 로그인 재사용</b><small>${st.gh?.installed ? (accts.length ? `${E(rem.host)} 에 ${E(accts.join(", "))} 로 로그인됨` : `${E(rem.host)} 에 로그인된 gh 계정이 없습니다`) : "gh 가 설치돼 있지 않습니다"}</small></span>${accts.length ? `<span class="cst ok">${I("okc")}감지됨</span>` : ""}</button>
           ${accts.length > 1 ? `<div class="srow"><span class="sl">계정</span><select class="sel" id="ghUser">${accts.map((a) => `<option>${E(a)}</option>`).join("")}</select></div>` : ""}
           <button class="spick" data-gh="device" aria-pressed="false"><span class="rd"></span><span><b>GitHub 기기 코드 로그인</b><small>gh 에 다른 계정을 더할 때. 브라우저에서 ${E(rem.host)}/login/device 에 코드를 넣습니다</small></span><span class="btn">코드 받기</span></button>
           ${lj.code && !lj.done ? `<div class="scode"><span>이 코드를 넣으세요</span><b class="mono">${E(lj.code)}</b><a class="btn" href="https://${E(rem.host)}/login/device" target="_blank" rel="noopener">${I("gh")}${E(rem.host)}/login/device 열기</a></div>` : ""}
           ${lj.done && lj.ok ? `<div class="scode ok"><span>gh 로그인 완료. 이제 위 "gh CLI 로그인 재사용"으로 연결합니다.</span></div>` : ""}
           ${accts.length ? `<div class="srow end"><button class="btn btn-primary" data-gh="connect">${I("gh")}이 계정으로 연결</button></div>` : ""}`;
      const need = `<div class="sl2">필요한 권한</div><div class="sneed">${[["레포 읽기", "지도 빌드, 멘션 가능 사용자, 라벨 목록"], ["Discussions · Issues 쓰기", "의견, 답글, 해결, 이슈 만들기"], ["알림 읽기", "헤더 종과 나를 멘션 목록"]].map(([a, b]) => `<div>${I("okc", "i sm")}<span><b>${a}</b><small>${b}</small></span></div>`).join("")}</div>`;
      const read = i ? `<div class="sl2">이 레포에서 읽어 온 것</div><div class="schips"><span class="chip">멘션 가능 사용자 ${(st.people || []).length}</span><span class="chip">라벨 ${i.labels.length}</span><span class="chip">의견 스레드 ${(st.threads || []).length}</span></div>` : "";
      const modeTxt = !i ? "—" : i.mode === "discussions" ? `Discussions<small>Map comments</small>` : `Issues + 라벨<small>${i.discussions ? "\"Map comments\" 카테고리 없음" : "Discussions 꺼짐"}</small>`;
      const modeChip = !i ? "" : i.mode === "discussions" ? `<span class="cst ok">연결됨</span>` : `<span class="cst chg">대체 사용</span>`;
      const fix = i && i.mode !== "discussions" ? `<p class="sp1 muted">${i.discussions ? `Discussions 에 <b>Map comments</b> 카테고리를 만들면 다음 동기화부터 그곳에 저장합니다 (maintain 이상, GitHub 웹에서 한 번).` : `레포 Settings › Features 에서 Discussions 를 켜고 <b>Map comments</b> 카테고리를 만들면 그곳에 저장합니다 (maintain 이상).`} ${atLeast(i.role, "MAINTAIN") ? `<a class="lnk" href="${E(i.url)}/${i.discussions ? "discussions/categories/new" : "settings"}" target="_blank" rel="noopener">GitHub 에서 열기</a>` : `<button class="lnk" data-gh="ask">관리자 요청문 복사</button>`}</p>` : "";
      const r = st.rate?.graphql || st.rate?.rest;
      const syncLog = st.login ? `<div class="slog"><div>${st.synced ? `✓ 마지막 동기화 ${ago(new Date(st.synced * 1000).toISOString())}` : "… 첫 동기화 중"}${st.busy ? " · 가져오는 중" : ""}</div>${st.error ? `<div class="bad">✗ ${E(st.error)}</div>` : ""}${r ? `<div>✓ GitHub 호출 한도 이번 시간 ${r.remaining.toLocaleString()} / ${r.limit.toLocaleString()} 남음</div>` : ""}<div>✓ 알림 ${(st.notifs || []).filter((n) => n.unread).length}건 안 읽음</div></div>
        ${toggle("sync_back", st.sync_back !== false, "앱이 뒤에 있을 때도 5분마다 확인", "끄면 앱을 앞으로 가져올 때만 가져옵니다")}` : `<p class="sp1 muted">연결하면 앱이 앞에 있을 때 60초마다 가져옵니다.</p>`;
      const auto = parent.lgsApp?.settings?.();
      box.innerHTML = `<div class="scol">${card(`${I("gh")}<h2>GitHub 연결</h2>`, "의견, 멘션, 이슈, 권한을 모두 이 연결로 처리합니다", ghCard + need + read)}</div>
        <div class="scol">${card(`${I("dbc")}<h2>이 레포 상태</h2>`, "", `<table class="stbl"><thead><tr><th>레포</th><th>내 역할</th><th>의견 저장</th><th></th></tr></thead><tbody><tr><td class="mono">${E(rem.slug)}<small>${i ? (i.private ? "비공개" : "공개") : E(rem.host)}</small></td><td class="mono">${i ? E(i.role.toLowerCase()) : "—"}</td><td>${modeTxt}</td><td>${modeChip}</td></tr></tbody></table>${fix}`)}
          ${card(`${I("sync")}<h2>동기화</h2>`, "앱이 앞에 있을 때 60초마다", syncLog + (auto ? toggle("auto_apply", !!auto.auto_apply, "원격 새 머지 자동 반영", "손을 멈췄을 때 지금 화면 그대로 지도를 바꿉니다") : ""), st.login ? `<button class="btn" data-gh="sync">${I("sync")}지금 동기화</button>` : "")}</div>`;
      $$("[data-gh]", box).forEach((b) => b.onclick = () => ghAct(b.dataset.gh));
      $('[data-tog="sync_back"]', box)?.addEventListener("change", (e) => POST("/api/collab/notify", { path: PATH, sync_back: e.target.checked }).then(() => parent.lgsCollabShell?.refresh()));
      $('[data-tog="auto_apply"]', box)?.addEventListener("change", (e) => parent.lgsApp?.setAutoApply(e.target.checked));
    }
    async function ghAct(k) {
      const st = C.st || {};
      if (k === "gh" || k === "connect") { const j = await POST("/api/collab/connect", { path: PATH, user: $("#ghUser")?.value || "" }); if (j.error) toast(j.error); else toast(`${j.login} 로 연결했습니다`); }
      if (k === "device" || k === "switch") { const j = await POST("/api/collab/login", { path: PATH }); if (j.error) toast(j.error); }
      if (k === "off") { await POST("/api/collab/disconnect", { path: PATH }); toast("연결을 해제했습니다. 저장된 토큰도 삭제했습니다"); }
      if (k === "sync") { await POST("/api/collab/sync", { path: PATH }); toast("가져오는 중입니다"); }
      if (k === "ask") { navigator.clipboard?.writeText(`${st.remote.slug} 레포에서 GitHub Discussions 를 켜고 "Map comments" 카테고리를 만들어 주세요. LangGraph Swagger 지도 의견을 그곳에 모으려고 합니다. (Settings › Features › Discussions, 그다음 Discussions › 카테고리 편집 › New category)`); toast("요청문을 복사했습니다"); return; }
      parent.lgsCollabShell?.refresh();
    }
    // ---- 권한: GitHub's repo roles, shown and explained (never stored); team options change by PR
    const APP_ROLE = (r) => ({ READ: ["의견", "done"], TRIAGE: ["이슈 생성", "ok"], WRITE: ["이슈 생성", "ok"], MAINTAIN: ["관리", "open"], ADMIN: ["관리", "open"] })[r] || ["보기", "done"];
    const OPT_UI = {
      issue_min: ["채팅에서 이슈 만들기", [["READ", "read 이상"], ["TRIAGE", "triage 이상"], ["WRITE", "write 이상"], ["OFF", "끔"]]],
      ai_chat: ["이 레포를 AI 채팅에 쓰기", [["allow", "허용"], ["no_source", "코드 원문 제외"], ["deny", "금지"]]],
      image_attach: ["스크린샷 이미지 첨부", [[true, "켬 (write 이상)"], [false, "끔"]]],
      storage: ["의견 저장 방식", [["discussions", "Discussions · Map comments"], ["issues", "Issues + 라벨"]]],
    };
    function setPerm(box) {
      const st = C.st || {}, i = st.info, rem = st.remote;
      if (!i) { box.innerHTML = `<div class="scol">${card(`${I("keyc")}<h2>권한</h2>`, "", `<p class="sp1">GitHub 에 연결하면 이 레포의 역할을 보여줍니다. <button class="lnk" data-st2="github">GitHub 연결</button></p>`)}</div>`; $("[data-st2]", box).onclick = () => { C.setTab = "github"; settings(); }; return; }
      const last = (login) => { const t = threads().flatMap((x) => [x, ...x.replies]).filter((p) => p.author === login).sort((a, b) => (b.created > a.created ? 1 : -1))[0]; return t ? ago(t.created) : "없음"; };
      const [myRole, myTone] = APP_ROLE(i.role);
      const members = st.members ? `<table class="stbl"><thead><tr><th>사람</th><th>GitHub 역할</th><th>앱 역할</th><th>최근 의견</th></tr></thead><tbody>${st.members.map((m) => `<tr><td>${av(m.login)} ${E(m.login)}${m.login === i.viewer ? ` <span class="muted">(나)</span>` : ""}</td><td class="mono">${E(m.role.toLowerCase())}</td><td><span class="cst ${APP_ROLE(m.role)[1]}">${APP_ROLE(m.role)[0]}</span></td><td class="muted">${last(m.login)}</td></tr>`).join("")}</tbody></table>`
        : `<p class="sp1 muted">레포 멤버와 역할 목록은 GitHub 가 write 이상에게만 보여줍니다. 멘션할 수 있는 사람 ${(st.people || []).length}명: ${E((st.people || []).map((p) => p.login).join(", "))}</p>`;
      const Y = "✓", N = "–", O = (x) => `<span class="cst chg">${x}</span>`;
      const rows = [["지도·의견 보기, 쓰기", Y, Y, Y], ["채팅으로 가져오기", Y, Y, Y], ["다른 사람의 스레드 해결", N, Y, Y], ["채팅에서 이슈 만들기", O("옵션"), Y, Y], ["라벨·담당자 지정", N, Y, Y], ["이미지 첨부", N, O("write"), Y], ["숨기기·잠그기", N, N, Y], ["팀 옵션 변경", N, N, Y]];
      const can = atLeast(i.role, "MAINTAIN"), o = { ...(st.options || {}), ...(C.optDraft || {}) };
      const opts = Object.entries(OPT_UI).map(([k, [lab, vals]]) => `<label class="sopt"><span class="sl2">${lab}</span><select class="sel" data-opt="${k}" ${can ? "" : "disabled"}>${vals.map(([v, l]) => `<option value="${v}"${String(o[k]) === String(v) ? " selected" : ""}>${l}</option>`).join("")}</select></label>`).join("");
      const hist = (st.options_history || []).map((h) => `<tr><td class="mono">${h.pr ? "#" + h.pr : E(h.sha)}</td><td>${E(h.title)}</td><td class="muted">${E(h.by)} · ${ago(h.date)}</td></tr>`).join("");
      box.innerHTML = `<div class="sban">${I("keyc")}<span><b>권한의 원본은 GitHub 레포 역할입니다.</b> 앱은 역할을 저장하지 않습니다. 바꾸려면 GitHub 레포 설정의 Collaborators 에서 바꿉니다.</span><span class="mono chip">${E(rem.slug)}</span><a class="btn" href="${E(i.url)}/settings/access" target="_blank" rel="noopener">${I("gh")}GitHub 에서 열기</a></div>
        <div class="scol">${card(`${I("cm")}<h2>멤버</h2>`, st.members ? `${st.members.length}명 · GitHub 에서 읽음` : "내 역할만", members +
          `<div class="sl2">내 역할</div><div class="sacct">${av(i.viewer, "lg")}<span><b>${E(i.viewer)} · ${E(i.role.toLowerCase())} → ${myRole}</b><small>${atLeast(i.role, "WRITE") ? "이미지 첨부 가능. " : ""}${atLeast(i.role, "MAINTAIN") ? "팀 옵션을 바꿀 수 있습니다" : "숨기기·잠그기와 팀 옵션 변경은 관리 역할(maintain 이상)만 됩니다"}</small></span></div>
          <div class="sl2">역할을 바꾸려면</div><p class="sp1 muted">GitHub 레포 Settings → Collaborators and teams 에서 바꿉니다. 앱은 다음 동기화(최대 60초) 때 새 역할을 읽습니다.</p><div><button class="btn" data-preq>${I("copyc")}요청문 복사</button></div>`)}</div>
        <div class="scol">${card(`${I("keyc")}<h2>역할별로 할 수 있는 일</h2>`, "", `<table class="stbl mat"><thead><tr><th></th><th>의견<br><small>read</small></th><th>이슈 생성<br><small>triage · write</small></th><th>관리<br><small>maintain · admin</small></th></tr></thead><tbody>${rows.map((r) => `<tr><td>${r[0]}</td>${r.slice(1).map((c2) => `<td class="${c2 === Y ? "y" : ""}">${c2}</td>`).join("")}</tr>`).join("")}</tbody></table>`)}
          ${card(`${I("sync")}<h2>팀 옵션</h2>`, ".github/langgraph-swagger.yml", `<div class="sopts">${opts}</div>${can ? `<div class="srow end"><button class="btn btn-primary" data-optpr>${I("gh")}PR 로 바꾸기</button></div>` : `<p class="sp1 muted">관리 역할만 바꿀 수 있습니다. 바꾸면 이 파일을 수정하는 PR 이 만들어집니다.</p>`}
            <p class="sp1 muted">앱 안의 약속입니다. GitHub 웹에서는 GitHub 역할대로 동작합니다(보안 경계는 GitHub 역할).</p>${hist ? `<div class="sl2">변경 이력</div><table class="stbl">${hist}</table>` : ""}`, can ? "관리 역할만 변경 · 변경은 PR 로" : "")}</div>`;
      $("[data-preq]", box).onclick = () => { navigator.clipboard?.writeText(`${rem.slug} 레포에서 제 역할을 triage 로 바꿔 주세요. LangGraph Swagger 에서 지도 의견을 이슈로 만들고 해결 처리하려고 합니다. (GitHub: Settings › Collaborators and teams)`); toast("요청문을 복사했습니다"); };
      $$("[data-opt]", box).forEach((x) => x.addEventListener("change", () => { C.optDraft = { ...(C.optDraft || {}), [x.dataset.opt]: x.dataset.opt === "image_attach" ? x.value === "true" : x.value }; }));
      $("[data-optpr]", box)?.addEventListener("click", async (e) => {
        const options = { ...(C.optDraft || {}) };
        e.target.disabled = true;
        const j = await POST("/api/collab/act", { path: PATH, do: "options", options });
        e.target.disabled = false;
        if (j.error) { toast(j.error); return; }
        C.optDraft = null;
        toast(`PR #${j.number} 을 만들었습니다. 머지되면 팀 전체에 적용됩니다`); window.open(j.url, "_blank");
      });
    }
    // ---- 데이터·개인정보: what this Mac keeps, and clearing it
    async function setData(box) {
      const d = await (await fetch(`/api/collab/data?path=${encodeURIComponent(PATH)}`)).json().catch(() => ({}));
      const st = C.st || {}, mb = (x) => `${((x || 0) / 1048576).toFixed(1)}MB`, o = st.options || {};
      const q = (st.queue || []).map((x) => `<div class="cback">${I("sync", "i sm")}<span><b>${E({ comment: "의견", reply: "답글", resolve: "해결", reopen: "다시 열기", edit: "수정", outdated: "이전 버전 표시" }[x.do] || x.do)}</b> · ${E((x.text || "").slice(0, 50))}<small>${E(x.at)} · 연결되면 보냅니다</small></span></div>`).join("");
      box.innerHTML = `<div class="scol">${card(`${I("dbc")}<h2>로컬 캐시</h2>`, "이 컴퓨터의 앱 폴더", `<div class="slog"><div>의견 캐시 ${mb(d.collab_bytes)} (GitHub 에서 다시 받을 수 있습니다)</div><div>과거 버전 지도 ${d.maps || 0}개 · ${mb(d.maps_bytes)} (최근 30개 · 1GB 상한, 의견이 달린 버전은 유지)</div></div><div class="srow end"><button class="btn" data-dclear>캐시 비우기</button></div>`)}
          ${card(`${I("sync")}<h2>보내기 대기열</h2>`, "오프라인일 때 쓴 글", (q || `<p class="sp1 muted">기다리는 글이 없습니다.</p>`) + `<p class="sp1 muted">연결되면 순서대로 보냅니다. 그사이 스레드가 닫히거나 잠기면 보내지 않고 초안으로 돌려줍니다. 이슈 만들기는 대기열에 넣지 않습니다.</p>`)}</div>
        <div class="scol">${card(`${I("cm")}<h2>AI 채팅</h2>`, "", `<div class="slog"><div>이 레포 팀 옵션: ${E({ allow: "허용", no_source: "코드 원문 제외", deny: "금지" }[o.ai_chat] || "허용")}</div><div>채팅 기록 ${d.chats || 0}개 · 이 Mac 에만 저장 (레포마다 최근 50개)</div><div>GitHub 에 대화 원문을 올리지 않습니다. 이슈에 들어가는 건 미리보기에서 확인한 본문뿐</div></div><div class="srow end"><button class="btn bad" data-dchat>이 레포 채팅 기록 삭제</button></div>`)}
          ${card(`${I("lockc")}<h2>GitHub 토큰</h2>`, "", `<p class="sp1">이 컴퓨터의 키 저장소(macOS 키체인, Windows·Linux 는 사용자만 읽을 수 있는 파일)에만 있습니다. 설정 › GitHub › 연결 해제를 누르면 함께 삭제합니다. 레포 접근 권한을 잃으면 다음 동기화 때 그 레포의 의견 캐시를 삭제합니다.</p>`)}</div>`;
      $("[data-dclear]", box).onclick = (e) => confirmBox(e.target.closest(".sbody"), "의견 캐시와 과거 버전 지도를 삭제할까요? 의견은 GitHub 에 그대로 있습니다.", "비우기", async () => { await POST("/api/collab/cache-clear", { path: PATH }); toast("비웠습니다"); parent.lgsCollabShell?.refresh(); settings(); });
      $("[data-dchat]", box).onclick = (e) => confirmBox(e.target.closest(".sbody"), "이 레포의 채팅 기록과 엔진 세션을 삭제할까요? 되돌릴 수 없습니다.", "삭제", async () => { await POST("/api/collab/chat-clear", { path: PATH }); toast("채팅 기록을 삭제했습니다"); settings(); });
    }
    function setNotify(box) {
      const n = C.st?.notify || {};
      box.innerHTML = `<div class="scol">${card(`${I("bell")}<h2>헤더 종에 띄울 것</h2>`, "GitHub 알림 중 이 레포 것만 세요",
        toggle("mention", n.mention !== false, "나를 멘션", "의견이나 답글에서 @나 를 불렀을 때") + toggle("reply", n.reply !== false, "내 스레드에 답글", "내가 쓴 의견에 누가 답했을 때") + toggle("issue", n.issue !== false, "연결 이슈 상태 변경", "의견에서 만든 이슈가 닫히거나 다시 열릴 때"))}</div>
        <div class="scol">${card(`${I("bell")}<h2>${/Mac/.test(navigator.platform) ? "macOS 알림" : "알림"}</h2>`, "", (/Mac/.test(navigator.platform) ? toggle("macos", !!n.macos, "macOS 알림 사용", "새로 안 읽은 알림이 오면 화면 오른쪽 위에 띄웁니다") : "") +
          `<div class="srow"><span class="sl">방해 금지 시간</span><select class="sel" data-quiet><option value="">없음</option>${["22-08", "23-07", "18-09"].map((q) => `<option value="${q}"${n.quiet === q ? " selected" : ""}>${q.replace("-", "시 ~ ")}시</option>`).join("")}</select></div>
          <p class="sp1 muted">알림 자체는 GitHub 가 보냅니다. 앱에서 스레드를 열면 GitHub 알림도 읽음으로 변경됩니다.</p>`)}</div>`;
      $$("[data-tog]", box).forEach((x) => x.addEventListener("change", () => POST("/api/collab/notify", { path: PATH, [x.dataset.tog]: x.checked }).then(() => parent.lgsCollabShell?.refresh())));
      $("[data-quiet]", box).addEventListener("change", (e) => POST("/api/collab/notify", { path: PATH, quiet: e.target.value }));
    }

    // ================================================================= Versions › 의견 tab (the view itself is changes.js)
    // the threads judged against the selected merge's own map (same / changed / gone), the ones on the
    // nodes this merge changed first; filters open/resolved · @me · node · author (kept in localStorage)
    const VF = Object.assign({ open: true, me: false, node: "", author: "", all: false }, JSON.parse(localStorage.getItem("lgs-cm-vfilter") || "{}"));
    const saveVF = () => localStorage.setItem("lgs-cm-vfilter", JSON.stringify(VF));
    const VC = { ctx: null, box: null };
    const ofSha = (sha) => threads().filter((t) => t.anchor?.sha && sha.startsWith(t.anchor.sha));
    function vComments(box, ctx) {
      if (box) VC.box = box;
      if (ctx) VC.ctx = ctx;
      box = VC.box; ctx = VC.ctx;
      if (!box?.isConnected || !ctx) return;
      if (!conn()) { box.innerHTML = `<div class="empty">${I("gh")}<div>GitHub 에 연결하면 이 레포의 의견이 보입니다. <button class="lnk" data-cm="perm">연결하기</button></div></div>`; return; }
      const graphs = ctx.graphs;
      let list = threads().filter((t) => (VF.open ? !t.closed : t.closed));
      if (VF.me) list = list.filter((t) => t.me);
      if (VF.node) list = list.filter((t) => t.anchor?.node === VF.node);
      if (VF.author) list = list.filter((t) => t.author === VF.author);
      const hot = (t) => (ctx.changed || []).includes(t.anchor?.node) ? 0 : 1;
      list = list.map((t, i) => [t, i]).sort((a, b) => hot(a[0]) - hot(b[0]) || a[1] - b[1]).map((x) => x[0]);
      const st = (t) => graphs ? status(t, graphs) : { s: "none" };
      const goneN = graphs ? threads().filter((t) => !t.closed && st(t).s === "gone").length : 0;
      const nodes = [...new Set(threads().map((t) => t.anchor?.node).filter(Boolean))].sort(), authors = [...new Set(threads().map((t) => t.author))].sort();
      const cnt = (f) => threads().filter(f).length;
      const rowT = (t) => {
        const x = st(t), a = t.anchor || {}, ren = x.s === "gone" && (ctx.rename || []).find((r) => r.from === a.node);
        const tag = { same: `<span class="cst ok">${I("okc")}동일</span>`, changed: `<span class="cst chg" title="${E(x.what || "")}">변경</span>`, gone: `<span class="cst gone">삭제됨</span>`, none: `<span class="cst done">${graphs ? "위치 없음" : "판정 대기"}</span>` }[x.s];
        const canMove = t.author === me() || atLeast(role(), "TRIAGE");
        return `<div class="vt-row${x.s === "gone" ? " gone" : ""}"><button class="vt-main" data-cm="open" data-id="${E(t.id)}"><b>#${t.number}</b><span class="ttl">${E(body(t.body).split("\n")[0].slice(0, 70))}</span>
          <span class="mono muted">${E(a.graph || "")} › ${E(a.node || (a.nodes || []).join(", ") || a.view_name || "—")} · ${E(t.author)} · ${ago(t.created)} · 답글 ${t.replies.length}${hot(t) ? "" : ` · <b>이 머지가 바꾼 노드</b>`}</span></button>
          <span class="vt-tags">${tag}${t.me ? `<span class="cst me">@ 나</span>` : ""}${(t.issues || []).map((n) => `<span class="cst open">${I("issue", "i sm")}이슈 #${n}</span>`).join("")}
          ${x.s === "gone" && a.sha ? `<button class="btn sm" data-vopen="${E(a.sha)}">${E(a.sha)} 지도로 열기</button>` : ""}
          ${ren && canMove ? `<button class="btn sm" data-move="${E(t.id)}" data-to="${E(ren.to)}">${E(ren.to)} 로 옮기기</button>` : x.s === "gone" ? `<button class="btn sm" data-vmove="${E(t.id)}" ${canMove ? "" : "disabled title='작성자나 triage 이상'"}>위치 옮기기</button>` : ""}</span></div>`;
      };
      const keep = box.querySelector(".vthreads")?.scrollTop || 0;
      box.innerHTML = `<div class="vfilters"><div class="seg"><button data-vf="open" aria-pressed="${VF.open}">열림 <span class="num">${cnt((t) => !t.closed)}</span></button><button data-vf="done" aria-pressed="${!VF.open}">해결됨 <span class="num">${cnt((t) => t.closed)}</span></button></div>
          <button class="btn sm" data-vf="me" aria-pressed="${VF.me}">@ 나를 멘션 <span class="num">${cnt((t) => t.me && !t.closed)}</span></button>
          <select class="sel sm" data-vsel="node" aria-label="노드"><option value="">노드: 전체</option>${nodes.map((x) => `<option${x === VF.node ? " selected" : ""}>${E(x)}</option>`).join("")}</select>
          <select class="sel sm" data-vsel="author" aria-label="작성자"><option value="">작성자: 전체</option>${authors.map((x) => `<option${x === VF.author ? " selected" : ""}>${E(x)}</option>`).join("")}</select>
          <span class="sp"></span><span class="muted hint-sm">${E(ctx.label)} 지도 기준으로 위치 판정${graphs ? "" : " · 지도를 읽는 중"}</span>${goneN ? `<span class="cst chg">${I("hist", "i sm")}이전 버전 의견 ${goneN}</span>` : ""}</div>
        <div class="scroll vthreads">${list.map(rowT).join("") || `<div class="empty">조건에 맞는 의견이 없습니다.</div>`}</div>`;
      box.querySelector(".vthreads").scrollTop = keep;
    }
    document.addEventListener("click", async (e) => {
      const t = e.target;
      if (!t.closest("#v-versions .vcm-box")) return;
      const f = t.closest("[data-vf]"); if (f) { const k = f.dataset.vf; if (k === "open") VF.open = true; else if (k === "done") VF.open = false; else VF.me = !VF.me; saveVF(); vComments(); return; }
      const o = t.closest("[data-vopen]"); if (o) { openVersion(o.dataset.vopen); return; }
      const sigOf = (name) => { for (const g of M.graphs) { const n = g.nodes.find((x) => x.name === name); if (n) return sig(g, n); } return null; };
      const mv = t.closest("[data-move]"); if (mv) { const n = mv.dataset.to; act({ do: "move", thread: mv.dataset.move, node: n, sha: shaNow(), sig: sigOf(n) }, () => toast(`${n} 로 이동했습니다. 이전 위치는 이력으로 남깁니다`)); return; }
      const vm = t.closest("[data-vmove]"); if (vm) { const to = await pickNode(vm); if (to) act({ do: "move", thread: vm.dataset.vmove, node: to, sha: shaNow(), sig: sigOf(to) }, () => toast(`${to} 로 이동했습니다`)); }
    });
    document.addEventListener("change", (e) => { const s2 = e.target.closest("#v-versions [data-vsel]"); if (!s2) return; VF[s2.dataset.vsel] = s2.value; saveVF(); vComments(); });
    function pickNode(host) {  // a small inline picker of this map's nodes
      return new Promise((res) => {
        host.insertAdjacentHTML("afterend", `<select class="sel sm vpick"><option value="">새 위치(노드) 선택</option>${M.graphs.flatMap((g) => g.nodes.map((n) => `<option>${E(n.name)}</option>`)).join("")}</select>`);
        const s2 = host.nextElementSibling; s2.focus(); s2.addEventListener("change", () => { res(s2.value); s2.remove(); }, { once: true });
      });
    }
    // 이 시점 지도 열기: the past map in the frame (built first when missing)
    async function openVersion(sha, cmp) {
      const b = await POST("/api/collab/version-build", { path: PATH, shas: [sha, cmp].filter(Boolean) });
      if (b.error) { toast(b.error); return false; }
      if (!b.ready) { toast("그 버전의 지도를 그리는 중입니다. 끝나면 열 수 있습니다"); return false; }
      parent.lgsCollabShell?.openVersion(sha, cmp);
      return true;
    }
    window.lgsVersions = { comments: vComments, count: (sha) => { const n = ofSha(sha); return { n: n.length, open: n.filter((t) => !t.closed).length }; }, openVersion, me: () => VF };
    // ---- two versions laid over one map: added green, changed orange, removed listed (they are not on this map)
    function overlay(d) {
      flows().forEach((F) => {
        const svg = F.el.querySelector("svg"), g = G[F.gid]; if (!svg || !g) return;
        const key = (k) => k[0] === displayName(g);
        const add = new Set(d.added.filter(key).map((k) => mid(k[1]))), chg = new Set(d.changed.filter(key).map((k) => mid(k[1])));
        svg.querySelectorAll(".node").forEach((el) => { el.classList.toggle("cv-add", add.has(el.dataset.nid)); el.classList.toggle("cv-chg", chg.has(el.dataset.nid)); });
        svg.classList.add("cv-on");
      });
      $("#cvCard")?.remove();
      $("main.main").insertAdjacentHTML("beforeend", `<div class="cvcard" id="cvCard"><b>${I("hist", "i sm")}두 버전 겹쳐 보기</b><span><i class="cvk add"></i>추가 ${d.added.length}</span><span><i class="cvk chg"></i>변경 ${d.changed.length}</span><span><i class="cvk del"></i>삭제 ${d.removed.length}${d.removed.length ? `: ${E(d.removed.map((k) => k[1]).join(", "))}` : ""}</span><button class="btn sm" data-cvoff>끄기</button></div>`);
      $("#cvCard [data-cvoff]").onclick = () => { $("#cvCard")?.remove(); $$(".cv-add, .cv-chg").forEach((x) => x.classList.remove("cv-add", "cv-chg")); };
      C.overlay = d;
    }
    // a past version's map: a banner, and the app does not swap it for new merges meanwhile
    const VV = M.meta.version_view;
    if (VV) {
      $("main.main").insertAdjacentHTML("afterbegin", `<div class="vbanner">${I("hist")}<span><b>과거 버전을 보는 중</b> · ${VV.pr ? `#${VV.pr} ` : ""}${E(VV.subject || "")} <span class="mono">${E(VV.short)}</span> · 새 머지 자동 반영은 멈춥니다</span><button class="btn btn-primary" data-vlatest>최신 지도로</button></div>`);
      $("[data-vlatest]").onclick = () => parent.lgsCollabShell?.openVersion(null);
      const cmp = new URLSearchParams(location.hash.slice(1)).get("cmp");
      if (cmp) fetch(`/api/collab/version-diff?path=${encodeURIComponent(PATH)}&a=${cmp}&b=${VV.sha}`).then((r) => r.json()).then((d) => { if (!d.error) setTimeout(() => overlay(d), 900); });
    }

    // ================================================================= wiring into the map
    $("main.main").insertAdjacentHTML("beforeend", `<section class="view" id="v-settings"></section>`);
    VIEW_TITLE.settings = "Settings";
    window.lgsHooks = {
      views: { settings },  // + versions (changes.js)
      nav: (row) => { const n = threads().filter((t) => t.me && !t.closed).length; return row("versions", "Versions", "merge", n ? `<span class="cnbadge" aria-label="나를 멘션한 열린 의견 ${n}">${n}</span>` : "", `${IS_MAC ? "⌘" : "Ctrl+"}7`); },
      flow: (svg, F) => pins(svg, F),
      map: () => mapHead(),
      list: (g) => nodeList(g),
      detail: (g, n, head, b, inSub) => { if (!inSub) detail(g, n, head, b); },
      right(rp) {
        const t = C.panel?.mode === "thread" && threads().find((x) => x.id === C.panel.id);
        if (C.panel?.mode === "thread" && !t) { C.panel = null; return false; }
        if (!C.panel || S.sub) return false;
        $("#work")?.classList.remove("wide");
        rp.dataset.mode = "collab"; rp.dataset.open = "";
        t ? threadPanel(rp, t) : listPanel(rp, C.panel);
        return true;
      },
      leave: () => { C.panel = null; },  // a field picked in the search takes the panel's place
      busy: () => !!(C.comp || C.panel || $("#cmMenu.on") || M.meta.version_view),
    };
    // a node picked on the map leaves the thread panel
    const pick0 = window.lgsClick;
    if (pick0) window.lgsClick = (id) => { C.panel = null; pick0(id); };
    window.lgsCollab = {
      update(st) {
        const was = C.st?.ver, wasConn = conn();
        C.st = st;
        if (was === st?.ver && wasConn === conn()) return;
        repin(); mapHead();
        if (S.tab === "map" && !$("#cmComp.on") && !document.activeElement?.matches?.("#rp input, #rp textarea")) renderRight();
        if (S.tab === "settings" && !document.activeElement?.closest?.("#v-settings select, #v-settings input")) settings();
        if (S.tab === "versions" && !document.activeElement?.matches?.("#v-versions select")) { vComments(); window.lgsVersionsRepaint?.(); }
      },
      openThread(id) { openThread(id); },
      // an lgs:// link: the thread, else the node it points at; a link from another commit says so
      link(q) {
        const t = q.thread && threads().find((x) => String(x.number) === String(q.thread));
        if (t) openThread(t.id);
        else if (q.thread && !conn()) { C.setTab = "github"; go({ tab: "settings" }); toast("의견을 보려면 GitHub 에 연결하세요"); return; }
        const m = String(q.ref || "").match(/^lgs:\/\/node\/([^#]+)#(.+)$/);
        if (!t && m) { const g = gByName(m[1]); if (g && g.nodes.some((n) => n.name === m[2])) go({ tab: "map", graph: g.id, node: m[2] }); else toast(`지금 지도에 ${m[2]} 노드가 없습니다`); }
        if (q.sha && shaNow() && !shaNow().startsWith(q.sha) && !q.sha.startsWith(shaNow())) toast(`링크는 커밋 ${q.sha} 기준입니다. 지금 지도는 ${shaNow()} 입니다`);
      },
      openSettings(tab) { C.setTab = tab || "github"; go({ tab: "settings" }); },
    };
    // first paint ran before this file: redo what needs the hooks
    if (parent.lgsCollabPending) { const q = parent.lgsCollabPending; parent.lgsCollabPending = null; setTimeout(() => lgsCollab.link(q), 600); }
    const want = new URLSearchParams(location.hash.slice(1)).get("tab");
    if (want === "settings") go({ tab: "settings" }); else { renderNavList(); if (S.tab === "map") { repin(); mapHead(); } }
    if (!C.st) fetch(`/api/collab/state?path=${encodeURIComponent(PATH)}`).then((r) => r.json()).then((st) => lgsCollab.update(st)).catch(() => {});
    return;
  }

  // ======================================================================= the app shell
  const SH = { st: null, open: false, created: JSON.parse(localStorage.getItem("lgs-cm-issues") || "{}"), drafts: {}, thread: null };
  const cur = () => (typeof S !== "undefined" && S && S.current ? S.current : null);
  const frameWin = () => { try { return $("#map")?.contentWindow || null; } catch { return null; } };
  let tick = 0, lastPath = null, lastTab = null;
  async function poll(nav) {
    const p = cur();
    if (!p || !$("#map")) { renderBar(); return; }
    let tab = null; try { tab = frameWin()?.S?.tab || null; } catch { /* not loaded */ }
    nav = nav || p.path !== lastPath || tab !== lastTab; lastPath = p.path; lastTab = tab;
    const front = document.visibilityState === "visible" && document.hasFocus();
    try {
      const st = await (await fetch(`/api/collab/state?path=${encodeURIComponent(p.path)}&front=${front ? 1 : 0}&nav=${nav ? 1 : 0}`)).json();
      SH.st = st; window.lgsCollabState = st;
      // team option "코드 원문 제외": source reading stays off for this repo
      if (st.options?.ai_chat === "no_source" && window.lgsChat?.sourceSetting?.() === true) window.lgsChat.setSource(false);
      frameWin()?.lgsCollab?.update(st);
    } catch { /* server restarting */ }
    renderBar();
  }
  setInterval(() => { tick++; poll(false); }, 4000);
  addEventListener("focus", () => poll(true));
  const unread = () => {
    const st = SH.st; if (!st?.notifs) return [];
    const n = st.notify || {};
    const ok = (r) => (n.mention !== false && ["mention", "team_mention"].includes(r)) || (n.reply !== false && ["author", "comment"].includes(r)) || (n.issue !== false && r === "state_change");
    return st.notifs.filter((x) => x.unread && ok(x.reason));
  };
  function renderBar() {
    const acts = $("#bar .actions");
    if (!acts) return;
    let w = $("#cmBar");
    if (!w) { $("#b-quit")?.insertAdjacentHTML("beforebegin", `<span class="cmbar" id="cmBar"></span>`); w = $("#cmBar"); if (!w) return; }
    const st = SH.st, on = !!(cur() && st && st.remote && !st.reason);
    w.hidden = !on;
    notices(on ? st : null);
    if (!on) return;
    const vv = SH.ver && SH.ver.path === cur()?.path ? `<span class="cmver" title="과거 버전 지도를 보는 중 · 새 머지 자동 반영은 멈춥니다">${I("hist", "i sm")}<span class="vlab">과거 버전 보는 중 · </span><span class="mono">${E(SH.ver.sha.slice(0, 7))}</span><button class="lnk" id="cmVerOff">최신으로</button></span>` : "";
    const html = vv + (st.login ? `<button class="cme" id="cmMe" title="${E(st.login)} · ${E(st.remote.host)}${st.info ? ` · ${E(st.info.role.toLowerCase())}` : ""}">${av(st.login)}<span>${E(st.login)}</span></button>` : `<button class="btn ghost cme-off" id="cmMe">${I("gh")}GitHub 연결</button>`);
    if (w._h !== html) { w.innerHTML = html; w._h = html; }
  }
  // 의견·멘션 in the notification center (notify.js): open threads that mention me, then other GitHub activity on this repo
  function notices(st) {
    const N = window.lgsNotify, p = cur(); if (!N || !p) return;
    const xs = [];
    if (st && st.login) {
      const un = unread();
      const unreadT = (t) => un.some((n) => n.number === t.number || n.title === t.title);
      (st.threads || []).filter((t) => t.me && !t.closed).slice(0, 12).forEach((t) => xs.push({ id: `cm:${t.id}`, sec: "collab", level: "info", stamp: t.updated, at: Date.parse(t.updated) || 0, unread: unreadT(t),
        title: body(t.body).split("\n")[0].slice(0, 70), text: `#${t.number} · ${t.author} · ${t.anchor?.graph || ""} › ${t.anchor?.node || ""}`, go: `thread:${t.id}`, acts: [["의견 열기", `thread:${t.id}`]] }));
      un.filter((n) => !(st.threads || []).some((t) => t.me && !t.closed && (t.number === n.number || t.title === n.title))).forEach((n) => xs.push({ id: `gh:${n.number || n.title}:${n.updated}`, sec: "collab", level: "info", at: Date.parse(n.updated) || 0, unread: true,
        title: n.title, text: { author: "내 스레드 활동", comment: "답글", state_change: "상태 변경", mention: "멘션", team_mention: "팀 멘션" }[n.reason] || n.reason }));
      if (st.offline) xs.push({ id: `cm-off:${p.path}`, sec: "git", level: "warn", title: "GitHub 에 연결할 수 없습니다", text: "마지막으로 받은 의견만 표시합니다. 연결되면 다시 동기화합니다." });
    }
    N.set("collab", xs, p.path);
  }
  window.lgsNotify?.on("thread", (id) => frameWin()?.lgsCollab?.openThread(id));
  window.lgsNotify?.on("cm", (a) => frameWin()?.lgsCollab?.openSettings(a));
  window.lgsNotify?.foot(() => {
    const st = SH.st; if (!cur() || !st || !st.remote || st.reason) return "";
    return st.login ? `<button class="btn sm ghost" data-nact="cm:notify">알림 설정</button><a class="btn sm ghost" href="https://${E(st.remote.host)}/notifications" target="_blank" rel="noopener">GitHub 알림 열기</a>`
      : `<span class="muted" style="font-size:11.5px;align-self:center">GitHub 에 연결하면 나를 멘션한 의견도 여기에 모입니다</span><button class="btn sm" data-nact="cm:github">GitHub 연결</button>`;
  });
  document.addEventListener("click", (e) => {
    if (e.target.closest("#cmVerOff")) { window.lgsCollabShell.openVersion(null); return; }
    if (e.target.closest("#cmMe")) { frameWin()?.lgsCollab?.openSettings("github"); return; }
  });

  // ---- chat: the imported thread, and the issue draft card the AI writes (```lgs-issue)
  function threadCtx() {
    const t = SH.thread; if (!t) return null;
    const st = SH.st || {}, i = st.info || {};
    return {
      number: t.t.number, title: t.t.title, url: t.t.url, status: t.f.status, changed_since: t.f.changed,
      anchor: t.t.anchor, posts: [t.t, ...t.t.replies].filter((p) => !p.hidden).map((p) => ({ author: p.author, at: p.created, text: body(p.body) })),
      node: t.f.node, linked_issues: t.t.issues,
      issue_target: { repo: st.remote?.slug, labels: (i.labels || []).filter((x) => x !== "lgs:comment"), assignable: i.assignable || [], me: i.viewer },
    };
  }
  // a past version's map in the frame (Versions › 이 버전으로 지도 열기); null = back to the latest
  if (typeof mapSrc === "function") {
    const mapSrc0 = mapSrc;
    window.mapSrc = (p) => mapSrc0(p) + (SH.ver && SH.ver.path === p.path ? `&ver=${SH.ver.sha}${SH.ver.cmp ? `#cmp=${SH.ver.cmp}` : ""}` : "");
  }
  window.lgsCollabShell = {
    openVersion(sha, cmp) {
      const p = cur(); if (!p || !$("#map")) return;
      SH.ver = sha ? { path: p.path, sha, cmp: cmp || null } : null;
      $("#map").src = window.mapSrc(p);
      renderBar();
    },
    refresh: () => poll(true),
    async openLink(u) {
      let q;
      try { q = Object.fromEntries(new URL(u.replace(/^lgs:\/\//, "https://x/")).searchParams); } catch { toast("링크를 읽지 못했습니다", "alert"); return; }
      const j = await (await fetch("/api/collab/find", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ repo: q.repo || "" }) })).json().catch(() => ({ error: "앱 서버에 연결하지 못했습니다" }));
      if (j.error) { toast(j.error, "alert"); return; }
      if (cur()?.path === j.path && frameWin()?.lgsCollab) { frameWin().lgsCollab.link(q); return; }
      window.lgsCollabPending = q;  // the map picks it up when it loads
      if (typeof open === "function") open(j.path, "link");
    },
    aiAllowed: () => SH.st?.options?.ai_chat !== "deny",  // team option: this repo is never sent to the AI chat
    importThread(t, f) {
      SH.thread = { t, f };
      window.lgsChat?.attachThread?.(threadCtx());
    },
    thread: () => threadCtx(),
    dropThread() { SH.thread = null; },
    chatSource: () => window.lgsChat?.sourceSetting?.(),
    setChatSource: (on) => window.lgsChat?.setSource?.(on) || Promise.resolve(),
    // the AI's draft, as an editable preview card; nothing is sent until "이슈 만들기"
    issueCard(raw, key) {
      let d;
      try { d = JSON.parse(raw); } catch { return `<div class="idraft wait"><span class="thinking">이슈 초안을 쓰는 중…</span></div>`; }
      const st = SH.st || {}, i = st.info || {}, t = SH.thread?.t;
      const made = SH.created[key];
      if (made) return `<div class="idraft made">${I("issue")}<span>이슈 <b>#${made.number}</b> 을 만들었습니다${made.thread ? ` · 의견 #${made.thread} 에 링크 답글을 달았습니다` : ""}</span><a class="btn" href="${E(made.url)}" target="_blank" rel="noopener">${I("gh")}GitHub 에서 보기</a></div>`;
      const ed = SH.drafts[key] ||= { title: d.title || "", body: d.body || "", labels: (d.labels || []).filter((x) => (i.labels || []).includes(x)), assignees: (d.assignees || []).filter((x) => (i.assignable || []).includes(x)) };
      const need = "TRIAGE", can = atLeast(i.role, need) && !!t;
      const chip = (kind, v, on) => `<button class="ich${on ? " on" : ""}" data-ik="${kind}" data-v="${E(v)}" data-key="${E(key)}" aria-pressed="${on}">${kind === "a" ? av(v) : ""}${E(v)}</button>`;
      const extraL = (i.labels || []).filter((x) => x !== "lgs:comment" && !ed.labels.includes(x)).slice(0, 3), extraA = (i.assignable || []).filter((x) => !ed.assignees.includes(x)).slice(0, 4);
      return `<div class="idraft" data-key="${E(key)}"><div class="ih">${I("gh")}<b>${E(st.remote?.slug || "")}</b><span class="muted">새 이슈 미리보기</span><span class="cst chg">아직 안 올림</span></div>
        <label class="if"><span>제목</span><input data-if="title" data-key="${E(key)}" value="${E(ed.title)}"></label>
        <label class="if"><span>본문</span><textarea data-if="body" data-key="${E(key)}" rows="7">${E(ed.body)}</textarea></label>
        <div class="if"><span>라벨</span><div class="ichips">${ed.labels.map((x) => chip("l", x, true)).join("")}${extraL.map((x) => chip("l", x, false)).join("")}</div></div>
        <div class="if"><span>담당</span><div class="ichips">${ed.assignees.map((x) => chip("a", x, true)).join("")}${extraA.map((x) => chip("a", x, false)).join("")}</div></div>
        <div class="ifoot"><span class="muted">${t ? `만들면 의견 #${t.number} 에 링크 답글이 달립니다` : "의견 스레드를 먼저 채팅으로 가져와야 만들 수 있습니다"}</span>
          ${can ? `<button class="btn" data-ia="cancel" data-key="${E(key)}">취소</button><button class="btn primary" data-ia="create" data-key="${E(key)}">${I("issue")}이슈 만들기</button>`
            : `<button class="btn" data-ia="copy" data-key="${E(key)}">${I("copyc")}초안 복사</button>${t ? `<button class="btn" data-ia="perm">권한 보기</button>` : ""}`}</div>
        ${t && !atLeast(i.role, need) ? `<p class="iperm">이 레포에서 채팅으로 이슈를 만들려면 triage 이상 역할이 필요합니다. 지금 역할: ${E((i.role || "없음").toLowerCase())}</p>` : ""}</div>`;
    },
  };
  document.addEventListener("input", (e) => { const f = e.target.closest("[data-if]"); if (f && SH.drafts[f.dataset.key]) SH.drafts[f.dataset.key][f.dataset.if] = f.value; });
  document.addEventListener("click", async (e) => {
    const c = e.target.closest("[data-ik]");
    if (c) { const d = SH.drafts[c.dataset.key], k = c.dataset.ik === "l" ? "labels" : "assignees"; d[k] = d[k].includes(c.dataset.v) ? d[k].filter((x) => x !== c.dataset.v) : [...d[k], c.dataset.v]; window.lgsChat?.rerender?.(); return; }
    const b = e.target.closest("[data-ia]"); if (!b) return;
    const key = b.dataset.key, d = SH.drafts[key];
    if (b.dataset.ia === "perm") { frameWin()?.lgsCollab?.openSettings("github"); return; }
    if (b.dataset.ia === "copy") { navigator.clipboard?.writeText(`${d.title}\n\n${d.body}`); toast("초안을 복사했습니다"); return; }
    if (b.dataset.ia === "cancel") { b.closest(".idraft").classList.add("gone"); return; }
    if (b.dataset.ia === "create") {
      if (!d.title.trim()) { toast("제목을 입력하세요", "alert"); return; }
      b.disabled = true;
      const t = SH.thread?.t;
      const j = await (await fetch("/api/collab/act", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ path: cur().path, do: "issue", thread: t.id, ...d }) })).json().catch(() => ({ error: "앱 서버에 연결하지 못했습니다" }));
      b.disabled = false;
      if (j.error) { toast(j.error, "alert"); return; }
      SH.created[key] = { number: j.number, url: j.url, thread: t.number };
      localStorage.setItem("lgs-cm-issues", JSON.stringify(SH.created));
      toast(`이슈 #${j.number} 을 만들었습니다`); window.lgsChat?.rerender?.(); poll(true);
    }
  });
  poll(true);
})();
