// The Versions screen (lgs app only): the merges, who made them, what they mean on the graph, the code diff, the
// comments judged against that merge's map, and the map as it was then. (Versions and Changes were one screen
// from v1.29: this was Changes; collab.js gives the 의견 tab and 이 시점 지도 열기.)
// Two places in one file: the map page's "Versions" view (list + PR description + graph / files changed / 의견), and an
// embedded copy of a version's map (?embed=1) that draws the usual Flow with the changed nodes/edges marked and
// tells the parent which node or edge was clicked. Sentences come from changes.py (no AI).
(() => {
  if (!window.lgsMap || !window.lgsHooks) return;
  const E = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const I = (n, cls = "i") => `<svg class="${cls}"><use href="#i-${n}"/></svg>`;
  const Q = new URLSearchParams(location.search);
  const PATH = Q.get("path") || "";

  // ======================================================================= embedded version map (?embed=1)
  if (Q.get("embed")) {
    document.documentElement.classList.add("chg-embed");
    let mark = { graph: "", nodes: [], edges: [], add: [] };
    const svgs = () => [FLOW, FSUB].filter((F) => F.el?.isConnected && F.el.querySelector("svg"));
    const paint = (svg, F) => {
      const g = G[F.gid]; if (!g) return;
      const here = (gname) => gname === displayName(g);
      const nodes = new Set(mark.nodes.filter((k) => here(k[0])).map((k) => k[1]));
      const add = new Set(mark.add.filter((k) => here(k[0])).map((k) => k[1]));
      const edges = new Set(mark.edges.filter((k) => here(k[0]) && k[3] === "add").map((k) => `${k[1]}>${k[2]}`));
      const name = (id) => F.nodes[id]?.name ?? String(id).replace(/^n_/, "");
      svg.querySelectorAll(".node[data-nid]").forEach((el) => {
        const n = name(el.dataset.nid);
        el.classList.toggle("cv-add", add.has(n)); el.classList.toggle("cv-chg", nodes.has(n) && !add.has(n));
      });
      svg.querySelectorAll("path.lk[data-s]").forEach((p) => {
        const on = edges.has(`${name(p.dataset.s)}>${name(p.dataset.t)}`);
        p.classList.toggle("chg-edge", on);
        if (on && !p._chg) { p._chg = 1; p.addEventListener("click", (e) => { e.stopPropagation(); parent.postMessage({ lgs: "chg-edge", s: name(p.dataset.s), t: name(p.dataset.t), graph: displayName(g) }, location.origin); }); }
      });
      svg.classList.toggle("cv-on", !!(nodes.size || edges.size));
    };
    let seek = false;  // after a new mark (or a redraw), bring the first changed node into view once
    const show = () => {
      if (!seek) return;
      for (const F of svgs()) {
        const el = F.el.querySelector(".node.cv-add, .node.cv-chg"), box = F.box;
        if (!el || !box) continue;
        seek = false;
        const r = el.getBoundingClientRect(), bb = box.getBoundingClientRect();
        if (r.left < bb.left || r.right > bb.right || r.top < bb.top || r.bottom > bb.bottom)
          box.scrollTo({ left: box.scrollLeft + r.left + r.width / 2 - (bb.left + bb.width / 2), top: box.scrollTop + r.top + r.height / 2 - (bb.top + bb.height / 2) });
        return;
      }
    };
    const repaint = () => { svgs().forEach((F) => paint(F.el.querySelector("svg"), F)); setTimeout(show, 350); };
    const flow0 = window.lgsHooks.flow;
    window.lgsHooks.flow = (svg, F) => { flow0?.(svg, F); paint(svg, F); seek = true; setTimeout(show, 450); parent.postMessage({ lgs: "chg-drawn" }, location.origin); };
    const click = (name) => parent.postMessage({ lgs: "chg-node", name, graph: displayName(G[S.sub] || G[S.graph]) }, location.origin);
    const c0 = window.lgsClick, s0 = window.lgsSubClick;
    window.lgsClick = (id) => { const n = FLOW.nodes[id]; if (n?.card) return c0(id); click(n?.name ?? id); };  // a sub-agent card still opens it
    window.lgsSubClick = (id) => { click(FSUB.nodes[id]?.name ?? id); s0?.(id); };
    addEventListener("message", (e) => {
      if (e.origin !== location.origin || e.data?.lgs !== "chg-mark") return;
      mark = e.data; seek = true; repaint();
    });
    // 크게 보기 inside the frame: the parent lets the frame fill the window
    new MutationObserver(() => parent.postMessage({ lgs: "chg-big", on: document.body.classList.contains("big") }, location.origin)).observe(document.body, { attributes: true, attributeFilter: ["class"] });
    parent.postMessage({ lgs: "chg-ready" }, location.origin);
    // drawn: the first Flow is usually drawn before this file runs (the hook above sees only redraws). A timer, not
    // requestAnimationFrame: a hidden frame may get no frames.
    const drawn = (n) => svgs().some((F) => F.el.querySelector(".node[data-nid]")) ? parent.postMessage({ lgs: "chg-drawn" }, location.origin) : n < 600 && setTimeout(() => drawn(n + 1), 50);
    drawn(0);  // gives up after 30 s (the parent's load timer takes over)
    return;
  }

  // ======================================================================= the Versions view
  const VIEW = "versions";
  // base: the merge the selected one is compared with (null = the one right before it); pick: choosing it in the list
  const X = { list: null, err: null, sel: null, tab: "files", diffs: {}, open: new Set(), shut: new Set(), focus: null, body: false, poll: 0, frames: new Map(), loading: null, shown: null,
    f: { p: "", since: "", until: "", who: "", q: "", c: "" }, n: 20, req: 0, busy: false, restored: false, base: null, pick: false, cmp: {}, vm: {}, logic: {}, lsame: {}, lfocus: null };
  // ---- the filter: period (a preset or from–to), person, text. Empty = the fast default (the latest 20).
  const PER = [["", "최근 20개"], ["7", "최근 7일"], ["30", "최근 30일"], ["90", "최근 90일"], ["all", "전체 기간"], ["custom", "기간 지정"]];
  const day = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const active = (f = X.f) => !!(f.p || f.who || f.q);
  function query(save) {
    const f = X.f, o = new URLSearchParams({ path: PATH });
    if (active()) {
      const since = /^\d+$/.test(f.p) ? day(new Date(Date.now() - (+f.p) * 864e5)) : f.p === "custom" ? f.since : "";
      if (since) o.set("since", since);
      if (f.p === "custom" && f.until) o.set("until", f.until);
      if (f.who) o.set("who", f.who);
      if (f.q) o.set("q", f.q);
      o.set("all", "1"); o.set("n", X.n);
    }
    if (f.c) o.set("c", "1");  // 모든 커밋: plain commits too (not a filter: the fast default list has it too)
    if (save) { o.set("save", "1"); o.set("p", f.p); if (f.p === "custom") { o.set("since", f.since); o.set("until", f.until); } }
    return o;
  }
  const perLabel = (f) => f.p === "custom" ? `${f.since || "처음"} ~ ${f.until || "오늘"}` : (PER.find((x) => x[0] === f.p) || PER[0])[1];
  const ago = (iso) => { const d = new Date(iso); if (isNaN(d)) return ""; const s = (Date.now() - d) / 1000; if (s < 3600) return `${Math.max(1, Math.floor(s / 60))}분 전`; if (s < 86400) return `${Math.floor(s / 3600)}시간 전`; if (s < 86400 * 7) return `${Math.floor(s / 86400)}일 전`; return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };
  const hue = (s) => { let h = 0; for (const c of String(s)) h = (h * 31 + c.charCodeAt(0)) % 360; return h; };
  const av = (n) => `<span class="cav" style="--h:${hue(n)}" aria-hidden="true">${E(String(n || "?")[0].toLowerCase())}</span>`;
  const row = () => X.list?.rows.find((r) => r.sha === X.sel);
  const NOISE = { tests: "테스트·문서만", format: "포맷만", move: "파일 이동만" };
  const TAG = { node: ["노드", "n"], route: ["경로", "r"], call: ["Call", "c"], state: ["state", "s"], prompt: ["프롬프트", "p"], tool: ["tool", "t"], model: ["모델", "m"], logic: ["로직", "l"], move: ["이동", "x"], config: ["설정", "f"], revert: ["되돌림", "v"], unexplained: ["확인 필요", "u"], infra: ["인프라", "i"] };
  const people = (r) => [...r.who.authors, ...r.who.co];

  async function load(save) {
    const id = ++X.req;
    const j = await fetch(`/api/changes?${query(save)}`).then((r) => r.json()).catch(() => ({ error: "앱 서버에 연결하지 못했습니다" }));
    if (id !== X.req) return;  // a newer filter was asked for meanwhile
    X.busy = false;
    if (j.error) { X.err = j.error; return; }
    X.list = j; X.err = null;
    if (!X.sel || !j.rows.some((r) => r.sha === X.sel)) X.sel = (j.rows.find((r) => !r.noise) || j.rows[0])?.sha || null;
    if (!X.restored) {  // the first answer: bring back this project's last filter (the default list was fast to show)
      X.restored = true;
      let sv = j.saved;
      // before v1.29 the old Versions screen kept 머지만/모든 커밋 in this browser: carry it over once
      const old = JSON.parse(localStorage.getItem("lgs-cm-vfilter") || "{}");
      if (old.all) {  // once: then the flag goes (the comment filters in the same key stay)
        if (!(sv && "c" in sv)) { sv = { ...(sv || {}), c: "1" }; X.migrate = true; }
        localStorage.setItem("lgs-cm-vfilter", JSON.stringify({ ...old, all: false }));
      }
      if (sv && (active(sv) || sv.c) && !active() && !X.f.c) { X.f = { p: sv.p || "", since: sv.since || "", until: sv.until || "", who: sv.who || "", q: sv.q || "", c: sv.c || "" }; setTimeout(() => refilter(!!X.migrate)); return; }
    }
    const b = j.build, queued = new Set(b && !b.done ? [...b.queue, b.sha] : []);
    if (j.need.some((x) => !queued.has(x))) {  // the selected merge first, the rest in the background
      const r = row(), first = r ? [r.sha, r.prev].filter((x) => j.need.includes(x)) : [];
      if (first.length) await build(first);
      await build(j.need, true);
    }
    clearTimeout(X.poll);
    if (j.need.length || j.pending || (b && !b.done)) X.poll = setTimeout(async () => { if (S.tab !== VIEW || X.busy || X.moreBusy) return; await load(); paint(); }, 1500);
  }
  // a new filter: the list shows the loading state, the PR and graph stay as they are until the answer comes
  function refilter(save = true) {
    X.n = 20; X.busy = true; clearTimeout(X.poll);
    paint();
    load(save).then(paint);
  }

  const build = (shas, low) => fetch("/api/collab/version-build", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ path: PATH, shas, low: !!low }) }).catch(() => {});
  function waitHtml(r) {  // where this merge's maps are in the server's queue
    const b = X.list.build, mine = [r.sha, r.prev].filter((x) => (X.list.need || []).includes(x)), fail = mine.map((x) => b?.failed?.[x]).find(Boolean);
    if (fail) return `<div class="cwait"><b>이 머지의 지도를 그리지 못했습니다</b><span class="muted">${E(fail)}</span></div>`;
    const now = b && !b.done && mine.includes(b.sha), ahead = b && !b.done && !now ? Math.max(0, ...mine.map((x) => b.queue.indexOf(x))) + (b.sha ? 1 : 0) : 0;
    return `<div class="cwait"><span class="spin"></span><b>${now ? "이 머지의 지도를 그리는 중입니다" : ahead ? `순서를 기다리는 중입니다 · 앞에 ${ahead}개` : "지도를 준비하는 중입니다"}</b><span class="muted">PR 설명과 Files changed 는 지금 볼 수 있습니다</span></div>`;
  }

  // ---- markdown, small: headings, lists, code, quotes, links, bold, inline code (escaped first)
  function md(t) {
    const inl = (s) => E(s).replace(/`([^`]+)`/g, "<code>$1</code>").replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>")
      .replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>').replace(/(^|\s)#(\d+)\b/g, "$1<b>#$2</b>");
    const out = []; let list = null, code = null;
    const close = () => { if (list) { out.push(`</${list}>`); list = null; } };
    for (const ln of String(t || "").replace(/<!--[\s\S]*?-->/g, "").split("\n")) {
      if (code !== null) { if (/^```/.test(ln)) { out.push(`<pre>${E(code.join("\n"))}</pre>`); code = null; } else code.push(ln); continue; }
      if (/^```/.test(ln)) { close(); code = []; continue; }
      let m;
      if ((m = ln.match(/^(#{1,4})\s+(.*)/))) { close(); out.push(`<h4>${inl(m[2])}</h4>`); }
      else if ((m = ln.match(/^\s*[-*]\s+(.*)/)) || (m = ln.match(/^\s*\d+[.)]\s+(.*)/))) { const k = /^\s*\d/.test(ln) ? "ol" : "ul"; if (list !== k) { close(); out.push(`<${k}>`); list = k; } out.push(`<li>${inl(m[1].replace(/^\[( |x)\]\s*/, (_, x) => (x === "x" ? "☑ " : "☐ ")))}</li>`); }
      else if ((m = ln.match(/^>\s?(.*)/))) { close(); out.push(`<blockquote>${inl(m[1])}</blockquote>`); }
      else if (!ln.trim()) close();
      else { close(); out.push(`<p>${inl(ln)}</p>`); }
    }
    if (code) out.push(`<pre>${E(code.join("\n"))}</pre>`);
    close();
    return out.join("");
  }

  // ---- right: the filter, then the list grouped by merge
  const lbl = (r) => r ? (r.pr ? `#${r.pr}` : r.short) : "";
  function grp(r) {
    const on = r.sha === X.sel, nz = r.noise, open = X.open.has(r.sha) || (on && nz), P = on ? pair() : null;
    const src = P && P.custom ? P : r;  // the selected merge against a chosen base: that pair's sentences
    const q = X.f.q.toLowerCase(), hit = (x) => q && !/^#?\d+$/.test(q) && [x.node, ...(x.also || [])].some((n) => n && String(n).toLowerCase().includes(q));
    const lines = src.lines === null ? `<div class="cl-wait">${P && P.custom ? `${E(lbl(P.ra))} → ${E(lbl(r))} 비교 · 지도 준비 중` : `${E(r.files)}개 파일 · 문장 준비 중`}</div>`
      : (P && P.custom ? `<div class="cl-cmp muted">${E(lbl(P.ra))} → ${E(lbl(r))} 비교</div>` : "")
      + src.lines.map((x, i) => `<button class="cl${X.focus?.sha === r.sha && X.focus.i === i ? " on" : ""}${hit(x) ? " qhit" : ""}" data-cline="${i}" data-sha="${E(r.sha)}"><i class="ctg ctg-${TAG[x.tag]?.[1] || "c"}" title="${E(TAG[x.tag]?.[0] || "")}"></i><span>${E(x.text)}${x.sub ? `<span class="lv-sub">${E(x.sub)}</span>` : ""}</span></button>`).join("");
    const cm = window.lgsVersions?.count(r.sha), base = X.base === r.sha;
    return `<div class="cg${on ? " on" : ""}${nz ? " nz" : ""}${base ? " base" : ""}${X.pick && !on ? " pickable" : ""}">
      <button class="cg-h" data-csel="${E(r.sha)}" aria-expanded="${!nz || open}"${X.pick && !on ? ` title="이 머지를 비교 기준으로"` : ""}>
        <span class="cg-t">${r.pr ? `<b class="pr">#${r.pr}</b>` : `<span class="mono">${E(r.short)}</span>`}<span class="ttl">${E(r.title)}</span>${cm?.n ? `<span class="cg-cm" title="이 버전에서 남긴 의견 ${cm.n}개 (열림 ${cm.open})">${I("cm", "i sm")}${cm.n}</span>` : ""}${window.lgsExplain?.mark(r) || ""}</span>
        <span class="cg-m">${av(r.who.authors[0] || "?")}<span class="nm">${E(r.who.authors.join(", "))}${r.who.co.length ? ` <span class="muted">+ ${E(r.who.co.join(", "))}</span>` : ""}</span>${r.current ? `<span class="cst open">지도 기준</span>` : ""}${base ? `<span class="cst me">비교 기준</span>` : ""}<span class="muted">${ago(r.date)}</span></span>
        ${nz ? `<span class="cg-nz">${I("cfold", "i sm")}접힘 · ${NOISE[nz]}</span>` : r.chips.length || r.by_file ? `<span class="cg-c">${r.by_file ? `<span class="cst done" title="이 머지의 지도가 아직 없어 노드가 든 파일을 바꿨는지로 찾았습니다">파일 기준</span>` : ""}${r.chips.map((c) => `<span class="cst ${/−/.test(c) && !/\+/.test(c) ? "gone" : /^노드 \+|^경로 \+|^tool/.test(c) ? "ok" : "chg"}">${E(c)}</span>`).join("")}</span>` : ""}
      </button>${!nz || open ? `<div class="cg-l">${lines}</div>` : ""}</div>`;
  }
  function listShell() {  // once: typing in the search box must survive the list repainting under it
    return `<div class="panel-h">${I("merge")}<h2>머지 이력</h2><span class="muted hint-sm cf-sum" id="cSum"></span></div>
      <div class="cf-bar" id="cFilt">
        <div class="seg sm" role="group" aria-label="목록에 넣을 커밋"><button data-cc="" title="PR 머지만">머지만</button><button data-cc="1" title="머지가 아닌 커밋도">모든 커밋</button></div>
        <select class="sel sm" data-cper aria-label="기간">${PER.map(([k, t]) => `<option value="${k}">${t}</option>`).join("")}</select>
        <span class="cf-range" id="cRange" hidden><input type="date" class="cf-d" data-cfrom aria-label="시작일"><span class="muted">~</span><input type="date" class="cf-d" data-cto aria-label="종료일"></span>
        <select class="sel sm" data-cwho aria-label="작성자"></select>
        <label class="cf-q">${I("search", "i sm")}<input type="search" data-cq autocorrect="off" autocapitalize="off" spellcheck="false" placeholder="PR 제목·번호, 파일, 노드" aria-label="검색"></label>
      </div>
      <div class="cf-note" id="cNote" hidden></div>
      <div class="scroll" id="cRows"></div>
      <div class="chfoot muted" id="cFoot">AI 없이 코드 비교로 만든 문장</div>`;
  }
  function listPaint() {
    const L = X.list, f = X.f, on = active(), sv = (sel, v) => { const el = $(sel); if (el && document.activeElement !== el && el.value !== v) el.value = v; };
    if (!$("#cFilt")) $("#cList").innerHTML = listShell();
    sv("[data-cper]", f.p); sv("[data-cfrom]", f.since); sv("[data-cto]", f.until); sv("[data-cq]", f.q);
    $("#cRange").hidden = f.p !== "custom";
    $$("#cFilt [data-cc]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.cc === (f.c || ""))));
    // people: the whole period's when filtered (from the server), else the loaded 20
    if (window.lgsExplain) { const h = lgsExplain.foot(), el = $("#cFoot"); if (el._h !== h) { el.classList.add("xd"); el.innerHTML = h; el._h = h; } }
    const names = on && L.authors ? L.authors : [...new Set(L.rows.flatMap(people))].sort();
    if (f.who && !names.includes(f.who)) names.unshift(f.who);
    const wh = `<option value="">모든 작성자${on && L.authors ? ` (${L.authors.length})` : ""}</option>${names.map((n) => `<option${n === f.who ? " selected" : ""}>${E(n)}</option>`).join("")}`;
    const ws = $("[data-cwho]"); if (ws.dataset.h !== wh && document.activeElement !== ws) { ws.innerHTML = wh; ws.dataset.h = wh; }
    const bits = [E(L.ref), E(perLabel(f)), f.c && "모든 커밋", f.who && E(f.who), f.q && `“${E(f.q)}”`].filter(Boolean);
    $("#cSum").innerHTML = X.busy ? `${bits.join(" · ")} · 찾는 중` : `${bits.join(" · ")} · <b>${on ? `${L.total ?? L.rows.length}건` : `${L.rows.length}개`}</b>${on ? ` <button class="lnk cf-x" data-cclear>필터 지우기</button>` : ""}`;
    $("#cFilt").classList.toggle("on", on);
    const note = !X.busy && on && L.note, bell = typeof NOTIFY !== "undefined" && NOTIFY;
    // shallow history (deepened or not): the bell's 동기화·Git in the app
    if (bell && !X.busy) bell.set("changes", note ? [{ id: `shallow:${PATH}`, sec: "git", level: L.deep ? "info" : "warn", stamp: note, title: L.deep ? "이전 git 기록을 더 가져왔습니다" : "git 기록이 일부만 있습니다 (얕은 복제)", text: note, acts: [["Versions 보기", "map:go:versions"]] }] : [], PATH);
    $("#cNote").hidden = !note || !!bell; if (note && !bell) $("#cNote").innerHTML = `${I(L.deep ? "merge" : "info", "i sm")}<span>${E(note)}</span>`;
    const box = $("#cRows");
    if (X.busy) { box.innerHTML = window.lgsLoading ? lgsLoading(on ? "이전 머지를 찾는 중" : "최근 머지를 읽는 중", { rows: 5 }) : `<div class="empty">머지를 찾는 중</div>`; X.waitRows = true; return; }
    const keep = X.waitRows ? 0 : box.scrollTop;
    const more = on && L.total > L.rows.length;
    box.innerHTML = (X.pick ? `<div class="cf-pick">${I("hist", "i sm")}<span>비교 기준으로 쓸 머지를 고르세요</span><button class="lnk" data-cpick="0">취소</button></div>` : "")
      + (L.rows.map(grp).join("") || `<div class="empty">${L.no_git ? "git 이 설치되어 있지 않아 머지 기록을 읽지 못합니다. https://git-scm.com/downloads 에서 설치한 다음 앱을 다시 실행하세요." : on ? "조건에 맞는 머지가 없습니다." : f.c ? "커밋 기록이 없습니다." : "머지 기록이 없습니다. '모든 커밋'을 선택하세요."}</div>`)
      + (more ? `<div class="cf-more">${X.moreBusy ? (window.lgsLoading ? lgsLoading("더 읽는 중") : "더 읽는 중") : `<button class="btn sm" data-cmore>더 보기 <span class="muted">${L.rows.length} / ${L.total}</span></button>`}</div>` : "");
    box.scrollTop = keep;
    if (X.waitRows) { X.waitRows = false; window.lgsFadeIn?.(box); }
  }

  // ---- top: the PR description
  function prHtml(r) {
    if (!r) return `<div class="empty">오른쪽 목록에서 머지를 선택하세요.</div>`;
    const w = r.who, by = r.gh_merger || w.merger;
    const body = String(r.body || "").trim();
    const P = pair();
    const cmp = `<div class="cp-cmp"><span class="muted">비교</span><b>${P.ra ? E(lbl(P.ra)) : P.a ? `<span class="mono">${E(P.a.slice(0, 7))}</span>` : "—"}</b><span class="muted">→</span><b>${E(lbl(r))}</b>${P.custom ? `<span class="cst me">직접 고른 기준</span><button class="lnk" data-cbase="">바로 앞 머지로</button>` : ""}
        <button class="lnk" data-cpick="${X.pick ? 0 : 1}">${X.pick ? "기준 고르기 취소" : "기준 바꾸기"}</button></div>`;
    return `<div class="cp-h"><div class="cp-t"><h2>${E(r.title)}</h2>${r.pr ? `<span class="cp-n">#${r.pr}</span>` : `<span class="mono muted">${E(r.short)}</span>`}</div>
        ${window.lgsExplain?.button(r, P.a) || ""}<button class="btn sm" data-cvopen="${E(r.sha)}" title="${r.current ? "지금 지도가 이 시점입니다" : "이 머지 직후의 지도를 엽니다 (읽기 전용, 자동 반영 멈춤)"}">${I("eyec")}${r.current ? "지도 보기" : "이 시점 지도 열기"}</button>
        ${r.url ? `<a class="btn sm" href="${E(r.url)}" target="_blank" rel="noopener">${I("gh")}GitHub</a>` : ""}</div>${cmp}
      <div class="cp-m">${av(w.authors[0] || "?")}<b>${E(w.authors.join(", ") || "?")}</b>${r.gh_author && !w.authors.includes(r.gh_author) ? `<span class="muted">@${E(r.gh_author)}</span>` : ""}
        ${w.co.length ? `<span class="muted">공동 ${E(w.co.join(", "))}</span>` : ""}<span class="csep">·</span><span>머지 ${by ? `<b>${E(by)}</b>` : `<span class="muted" title="squash 머지는 git 에 누가 눌렀는지 남지 않습니다. GitHub 에 연결하면 보입니다">알 수 없음</span>`}</span>
        <span class="csep">·</span><span class="muted" title="${E(r.date)}">${ago(r.date)}</span><span class="csep">·</span><span class="mono muted">${E(r.short)}</span>
        <span class="cp-s"><span class="num add">+${r.add}</span><span class="num del">−${r.del}</span><span class="muted">파일 ${r.files}</span></span></div>
      ${body ? `<div class="cp-b${X.body ? " open" : ""}">${md(body)}</div>${body.split("\n").length > 4 || body.length > 320 ? `<button class="lnk cp-more" data-cbody>${X.body ? "접기" : "더 보기"}</button>` : ""}`
        : `<p class="muted cp-b">설명이 없습니다${r.gh ? "" : " · GitHub 에 연결하면 PR 본문을 보여줍니다"}.</p>`}${!r.gh && body ? `<span class="cp-src muted">머지 커밋 메시지</span>` : ""}`;
  }

  // ---- what is compared: the selected merge (b) against the one before it, or a chosen base (a).
  // A chosen base needs both maps: the sentences come from /api/collab/version-diff (the same engine)
  function pair(r = row()) {
    if (!r) return {};
    if (!X.base || X.base === r.prev || r.sha !== X.sel) return { a: r.prev, b: r.sha, ra: X.list.rows.find((x) => x.sha === r.prev), lines: r.lines, nodes: r.nodes, edges: r.edges, removed: r.removed, rename: r.rename, reused: r.reused };
    const key = `${X.base}..${r.sha}`, d = X.cmp[key], ra = X.list.rows.find((x) => x.sha === X.base);
    if (!d) cmpLoad(X.base, r.sha);
    const ok = d && !d.error;
    return { custom: true, a: X.base, b: r.sha, ra, lines: ok ? d.lines.filter((x) => x.kind !== "keep") : null, nodes: ok ? d.nodes : [], edges: ok ? d.edges : [], removed: ok ? d.removed : [], rename: ok ? d.rename : [], err: d?.error && !d.need ? d.error : "" };
  }
  async function cmpLoad(a, b) {
    const key = `${a}..${b}`;
    if (X.cmp[key] === 0) return;
    X.cmp[key] = 0;  // asked
    const bl = await fetch("/api/collab/version-build", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ path: PATH, shas: [b, a] }) }).then((x) => x.json()).catch(() => ({}));
    if (bl.error) { X.cmp[key] = { error: bl.error }; paint(); return; }
    for (let i = 0; i < 400; i++) {  // the two maps first (the build queue), then the sentences
      const d = await fetch(`/api/collab/version-diff?path=${encodeURIComponent(PATH)}&a=${a}&b=${b}`).then((x) => x.json()).catch(() => ({ error: "앱 서버에 연결하지 못했습니다" }));
      if (!d.need) { X.cmp[key] = d; break; }
      await new Promise((res) => setTimeout(res, 1500));
      if (X.base !== a || X.sel !== b) { delete X.cmp[key]; return; }
    }
    if (X.base === a && X.sel === b) paint();
  }

  // ---- middle: graph (the version's own map), files changed, or the comments.
  // Each merge's map is an iframe in #cGraph, drawn hidden in the background after the diff is on screen (one at a
  // time), so Graph shows at once. Kept: the selected merge, the next one down the list, the one last shown.
  const graphReady = (r, P = pair(r)) => !P.err && (P.custom ? P.lines !== null : r.current || r.lines !== null || (X.list.need || []).indexOf(r.sha) < 0);
  const fkey = (r) => { const P = pair(r); return `${r.sha}|${(P.nodes?.[0] || P.edges?.[0] || [])[0] || ""}`; };
  const recOf = (win) => [...X.frames.values()].find((x) => x.f.contentWindow === win);
  const curRec = () => X.tab === "graph" && X.shown && X.frames.get(X.shown) || null;
  function nextRow(r) {  // the merge most likely picked next: the one below (else above), not a folded one
    const rows = X.list.rows, i = rows.indexOf(r);
    return rows.slice(i + 1).find((x) => !x.noise) || rows.slice(0, i).reverse().find((x) => !x.noise);
  }
  function frameStart(r) {
    const k = fkey(r), g = k.split("|")[1], f = document.createElement("iframe");
    f.className = "cframe"; f.title = "이 머지 직후의 그래프"; f.tabIndex = -1;
    f.src = `/map?path=${encodeURIComponent(PATH)}&ver=${r.sha}&embed=1#tab=map${g ? `&graph=${encodeURIComponent(g)}` : ""}`;
    const rec = { f, k, sha: r.sha, ok: false };
    f.addEventListener("load", () => setTimeout(() => frameDone(rec), 8000));  // a map with no Flow never says drawn
    X.frames.set(k, rec); X.loading = rec;
    $("#cGraph").appendChild(f);
    return rec;
  }
  function frameDone(rec) {
    if (rec.ok || !rec.f.isConnected) return;
    rec.ok = true; if (X.loading === rec) X.loading = null;
    sendMark(rec);
    if (curRec() === rec) bodyEl();
    pump();
  }
  function frameDrop(rec) { rec.f.remove(); X.frames.delete(rec.k); if (X.loading === rec) X.loading = null; }
  // keep the selected, the next and the last shown; a background build nobody needs any more stops
  function prune() {
    const r = row(); if (!r) return;
    const keep = new Set([fkey(r), X.shown]), n = nextRow(r); if (n) keep.add(fkey(n));
    for (const rec of [...X.frames.values()]) if (!keep.has(rec.k)) frameDrop(rec);
  }
  // the next frame to draw, if none is drawing: the selected merge, then the next one (only maps already built)
  function pump() {
    if (!$("#cGraph") || !X.list) return;
    prune();  // a list refresh can change a merge's key (its first changed graph): drop the stale frame
    if (X.loading) return;
    const r = row(); if (!r) return;
    for (const x of [r, nextRow(r)]) if (x && graphReady(x) && !X.frames.has(fkey(x))) { frameStart(x); return; }
  }
  const idle = (fn) => window.requestIdleCallback ? requestIdleCallback(fn, { timeout: 600 }) : setTimeout(fn, 150);  // WebKit has none
  function sendMark(rec = curRec()) {
    if (!rec?.f.contentWindow) return;
    const r = X.list?.rows.find((x) => x.sha === rec.sha), P = r ? pair(r) : {};
    const add = P.lines ? P.lines.filter((x) => x.tag === "node" && x.kind === "add").map((x) => [x.graph, x.node]) : [];
    rec.f.contentWindow.postMessage({ lgs: "chg-mark", nodes: P.nodes || [], edges: P.edges || [], add }, location.origin);
  }
  function graphShow(rec) {  // null: nothing on top (the body shows a wait, an error or another tab)
    const gb = $("#cGraph"); if (!gb) return;
    for (const x of X.frames.values()) x.f.classList.toggle("cur", x === rec);
    gb.classList.toggle("on", !!rec?.ok);
    $("#cBody").classList.toggle("off", !!rec?.ok);
  }
  function bodyEl() {
    const r = row(), box = $("#cBody"); if (!box || !r) return;
    const P = pair();
    if (X.tab === "graph") {
      if (P.err) { box.innerHTML = `<div class="cwait"><b>비교하지 못했습니다</b><span class="muted">${E(P.err)}</span></div>`; graphShow(null); $("#cLegend").innerHTML = ""; return; }
      if (!graphReady(r, P)) { box.innerHTML = P.custom ? `<div class="cwait"><span class="spin"></span><b>${E(lbl(P.ra) || P.a.slice(0, 7))} 와 ${E(lbl(r))} 의 지도를 준비하는 중입니다</b><span class="muted">Files changed 는 지금 볼 수 있습니다</span></div>` : waitHtml(r); graphShow(null); $("#cLegend").innerHTML = ""; return; }
      const k = fkey(r);
      let rec = X.frames.get(k);
      if (!rec) { if (X.loading) frameDrop(X.loading); rec = frameStart(r); }  // the one on screen goes first
      X.shown = k;
      // still drawing (picked before the background got to it): the shared loading state for the time left
      if (!rec.ok && !box.querySelector(".cgload")) box.innerHTML = `<div class="cgload">${window.lgsLoading ? lgsLoading("그래프 그리는 중") : `<div class="cwait"><span class="spin"></span><b>그래프 그리는 중</b></div>`}</div>`;
      graphShow(rec);
      if (rec.ok) sendMark(rec);
      const gone = P.removed || [];
      $("#cLegend").innerHTML = `${P.reused ? `<span class="muted" title="이 머지가 바꾼 파일은 지도를 그릴 때 읽지 않는 파일입니다">${E(P.reused)} 지도 재사용</span>` : ""}<span><i class="cvk add"></i>신규 생성</span><span><i class="cvk chg"></i>변경</span>${gone.length ? `<span class="muted">삭제: ${E(gone.map((k) => k[1]).join(", "))}</span>` : ""}`;
      return;
    }
    $("#cLegend").innerHTML = "";
    graphShow(null);
    if (box.querySelector(".cgload")) box.innerHTML = "";
    if (X.tab === "notes") { notesEl(box, r, P); idle(pump); return; }
    if (X.tab === "logic" && window.lgsLogic) { logicEl(box, r, P); idle(pump); return; }
    const key = `${P.a}..${r.sha}`, d = X.diffs[key];
    if (!d) { box.innerHTML = window.lgsLoading ? lgsLoading("diff 읽는 중", { rows: 4 }) : `<div class="cwait"><span class="spin"></span><b>diff 읽는 중</b></div>`; fetch(`/api/changes/diff?path=${encodeURIComponent(PATH)}&a=${P.a}&b=${r.sha}`).then((x) => x.json()).then((j) => { X.diffs[key] = j.files || []; if (row() === r && X.tab === "files") { bodyEl(); jump(); } }); return; }
    box.innerHTML = filesHtml(d, r);
    idle(pump);  // the diff is on screen: now draw the graph hidden
  }
  // 판단 비교: every function whose decisions changed (logic.py compares the two commits, logic_view.js draws it)
  function logicOf(r, P) {  // the answer, null while asked; undefined: the two maps are not here yet
    if (!r || !P.a || !(P.custom ? P.lines : r.lines)) return undefined;
    const key = `${P.a}..${r.sha}`;
    if (!(key in X.logic)) {
      X.logic[key] = null;
      fetch(`/api/logic/compare?path=${encodeURIComponent(PATH)}&a=${P.a}&b=${r.sha}`).then((x) => x.json()).catch(() => ({ error: "앱 서버에 연결하지 못했습니다" })).then((j) => { X.logic[key] = j; if (row() === r) { logicN(r); if (X.tab === "logic") bodyEl(); } });
    }
    return X.logic[key];
  }
  function logicN(r) { const el = $("#cNL"), d = el && logicOf(r, pair()); if (el) el.textContent = d?.fns ? lgsLogic.changedN(d.fns) || "" : ""; }
  function logicEl(box, r, P) {
    const d = logicOf(r, P), key = `${P.a}..${r.sha}`;
    if (X.lsame.key !== key) X.lsame = { key, same: new Set() };
    if (P.err || d?.error || d?.need) { box.innerHTML = `<div class="cwait"><b>비교하지 못했습니다</b><span class="muted">${E(P.err || d.error || "두 시점의 지도가 아직 없습니다")}</span></div>`; return; }
    if (d === undefined) { box.innerHTML = P.custom ? `<div class="cwait"><span class="spin"></span><b>두 시점의 지도를 준비하는 중입니다</b><span class="muted">Files changed 는 지금 볼 수 있습니다</span></div>` : waitHtml(r); return; }
    if (d === null) { box.innerHTML = window.lgsLoading ? lgsLoading("판단을 비교하는 중", { rows: 4 }) : `<div class="cwait"><b>판단을 비교하는 중</b></div>`; return; }
    const top = box.querySelector(".lv-cmp")?.dataset.key === key ? box.querySelector(".lv-cmp").scrollTop : 0;
    box.innerHTML = lgsLogic.compare(d.fns, X.lsame);
    const c = box.querySelector(".lv-cmp"); c.dataset.key = key; c.scrollTop = top;
    if (X.lfocus) { const s = [...c.querySelectorAll(".lv-fnc")].find((x) => x.dataset.fn === X.lfocus); X.lfocus = null; if (s) { const o = s.closest("details"); if (o) o.open = true; s.classList.add("at"); c.scrollTop += s.getBoundingClientRect().top - c.getBoundingClientRect().top - 8; } }
  }
  // 의견: collab.js draws the threads, judged against this merge's own map (fetched once per merge)
  function notesEl(box, r, P) {
    if (!window.lgsVersions) { box.innerHTML = `<div class="empty">의견은 앱에서만 보입니다.</div>`; return; }
    if (!box.querySelector(".vcm-box")) box.innerHTML = `<div class="vcm-box"></div>`;
    const m = X.vm[r.sha];
    lgsVersions.comments(box.querySelector(".vcm-box"), { sha: r.sha, label: lbl(r), graphs: m?.graphs || null, rename: P.rename || [], changed: (P.nodes || []).map((k) => k[1]) });
    if (m === undefined) {
      X.vm[r.sha] = null;
      fetch(`/api/collab/version-model?path=${encodeURIComponent(PATH)}&sha=${r.sha}`).then((x) => x.json()).then((j) => { if (j.graphs) X.vm[r.sha] = j; else delete X.vm[r.sha]; if (row() === r && X.tab === "notes") bodyEl(); }).catch(() => { delete X.vm[r.sha]; });
    }
  }
  const filesHtml = (files) => window.lgsDiff(files, { tree: true, shut: X.shut, open: X.open });  // diffview.js
  // the hunk for what was clicked: the node's function lines, else a line naming the node / edge
  function jump() {
    const r = row(), fc = X.focus, files = X.diffs[`${pair().a}..${r?.sha}`], box = $("#cDiffs");
    if (!fc || !files || !box || fc.sha !== r.sha) return;
    const changed = (f) => f.hunks.flatMap((h) => h.lines.filter((x) => x[0] !== " ").map((x) => ({ f, x })));
    let hit = null;
    if (fc.code) {
      const [p, ln] = [fc.code.replace(/:\d+$/, ""), +fc.code.split(":").pop()];
      const f = files.find((x) => x.path === p);
      const span = fc.span || [ln, ln + 40];
      if (f) hit = changed(f).find(({ x }) => (x[2] ?? x[1]) >= span[0] && (x[2] ?? x[1]) <= span[1]);
    }
    const all = files.filter((f) => !f.noise).flatMap(changed);
    const q = (n) => new RegExp(`["']${n.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}["']|def ${n}\\b`);
    if (!hit && fc.edge) hit = all.find(({ x }) => q(fc.edge[1]).test(x[3]) && q(fc.edge[2]).test(x[3])) || all.find(({ x }) => q(fc.edge[2]).test(x[3]));
    if (!hit && fc.node) hit = all.find(({ x }) => q(fc.node).test(x[3]));
    hit = hit || all[0];
    if (!hit) return;
    const i = files.indexOf(hit.f), sec = $(`#cf-${i}`);
    if (sec?.classList.contains("shut")) { X.shut.delete(hit.f.path); X.open.add(`f:${hit.f.path}`); bodyEl(); return jump(); }
    const tr = sec?.querySelector(`tr[data-${hit.x[2] != null ? "n" : "o"}="${hit.x[2] ?? hit.x[1]}"]${hit.x[0] === "+" ? ".a" : hit.x[0] === "-" ? ".d" : ""}`);
    if (!tr) return;
    $$("#cDiffs tr.hit").forEach((x) => x.classList.remove("hit"));
    let t = tr; while (t && !t.classList.contains("hk") && (t.classList.contains("a") || t.classList.contains("d"))) { t.classList.add("hit"); t = t.nextElementSibling; }
    const top = tr.getBoundingClientRect().top - box.getBoundingClientRect().top + box.scrollTop - 90;
    box.scrollTo({ top, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  }

  function paint() {
    const v = $("#v-versions"); if (!v) return;
    if (!X.list) { v.innerHTML = `<div class="head"><h1 class="gtitle">Versions</h1></div>${X.err || !window.lgsLoading ? `<div class="empty">${X.err ? E(X.err) : "최근 머지를 읽는 중"}</div>` : lgsLoading("최근 머지를 읽는 중", { rows: 6 })}`; X.waited = true; return; }
    const r = row(), b = X.list.build && !X.list.build.done ? X.list.build : null;
    if (!$("#cGrid")) {
      v.innerHTML = `<div class="head chead"><h1 class="gtitle">Versions</h1><span class="muted hint-sm" id="cHint"></span></div>
        <div class="cgrid" id="cGrid"><div class="cmain"><section class="panel cpr" id="cPR"></section>
          <section class="panel cwork" id="cWork"><div class="panel-h"><div class="seg" role="tablist"><button data-ctab="files" role="tab">${I("file")}Files changed <span class="num" id="cNF"></span></button>${window.lgsLogic ? `<button data-ctab="logic" role="tab" title="함수마다 판단하는 순서를 머지 전과 후로 비교합니다">${I("route")}판단 비교 <span class="num" id="cNL"></span></button>` : ""}<button data-ctab="graph" role="tab">${I("graph")}Graph</button><button data-ctab="notes" role="tab">${I("cm")}의견 <span class="num" id="cNC"></span></button></div><div class="clegend" id="cLegend"></div>
            <span class="muted hint-sm chint">노드·경로이나 오른쪽 문장을 누르면 그 코드로 갑니다</span></div><div class="cstage"><div class="cbody" id="cBody"></div><div class="cgraph" id="cGraph"></div></div></section></div>
          <section class="panel clist" id="cList"></section></div>`;
      if (X.waited) { X.waited = false; window.lgsFadeIn?.(v); }  // after the loading state: fade the screen in
    }
    const left = (X.list.need || []).length;
    $("#cHint").innerHTML = b || left ? `<span class="spin sm"></span>지난 지도 그리는 중${left ? ` · 남은 ${left}개` : ""}` : `머지마다 그 시점의 그래프와 코드를 비교합니다`;
    listPaint();
    $("#cPR").innerHTML = prHtml(r);
    $("#cNF").textContent = r ? r.files : "";
    const cm = r && window.lgsVersions?.count(r.sha); $("#cNC").textContent = cm?.n || ""; if (window.lgsLogic) logicN(r);
    $$("#cWork [data-ctab]").forEach((x) => x.setAttribute("aria-pressed", String(x.dataset.ctab === X.tab)));
    bodyEl();
    window.lgsExplain?.win();  // its window lies over this view, which was just drawn (again)
  }
  const vtHash = () => { const h = new URLSearchParams(location.hash.slice(1)); if (h.get("tab") !== VIEW) return; if (X.tab === "files") h.delete("vt"); else h.set("vt", X.tab); history.replaceState(null, "", "#" + h); };
  function select(sha, focus) {
    if (sha !== X.sel) {
      X.sel = sha; X.body = false; X.base = null; X.pick = false;
      prune();
      const r = row(), need = r ? [r.sha, r.prev].filter((x) => (X.list.need || []).includes(x)) : [];
      if (need.length) build(need).then(() => load()).then(paint);  // to the front of the queue
    }
    X.focus = focus || null;
    if (focus) { X.tab = focus.cmp && window.lgsLogic ? "logic" : "files"; X.lfocus = focus.cmp || null; vtHash(); }
    paint();
    if (focus && getComputedStyle($("#cGrid")).display === "flex") $("#cWork").scrollIntoView({ block: "start" });  // narrow: it stands below the list
    if (X.tab === "files") jump();
  }
  // entering the view: Files changed, unless a link asks for another tab (#tab=versions&vt=graph, or #tab=graph)
  function view() {
    if (!$("#cGrid")) { X.frames.clear(); X.loading = null; X.shown = null; X.tab = "files"; }  // the view's DOM (and the frames) went when it was left
    if (X.want) { X.tab = X.want; X.want = null; }
    vtHash();
    paint();
    if (!X.list || !X.list.rows) load().then(paint);
  }

  // ---- events
  document.addEventListener("click", (e) => {
    if (!e.target.closest("#v-versions") || e.target.closest(".vcm-box")) return;
    const t = e.target;
    const pk = t.closest("[data-cpick]"); if (pk) { X.pick = pk.dataset.cpick === "1"; paint(); return; }
    const bs = t.closest("[data-cbase]"); if (bs) { X.base = null; prune(); paint(); return; }
    const cc = t.closest("[data-cc]"); if (cc) { if ((X.f.c || "") !== cc.dataset.cc) { X.f.c = cc.dataset.cc; refilter(); } return; }
    const vo = t.closest("[data-cvopen]"); if (vo) { const r = X.list.rows.find((x) => x.sha === vo.dataset.cvopen); if (r?.current) go({ tab: "map" }); else window.lgsVersions?.openVersion(vo.dataset.cvopen, X.base && X.base !== r?.prev ? X.base : null); return; }
    const tab = t.closest("[data-ctab]"); if (tab) { X.tab = tab.dataset.ctab; vtHash(); paint(); if (X.tab === "files") jump(); return; }
    const ln = t.closest("[data-cline]");
    if (ln) { const r = X.list.rows.find((x) => x.sha === ln.dataset.sha), x = (r.sha === X.sel ? pair().lines : r.lines)[+ln.dataset.cline]; select(r.sha, { sha: r.sha, i: +ln.dataset.cline, code: x.code, span: x.span, node: x.node, edge: x.edge, cmp: x.cmp }); return; }
    const lg = t.closest("[data-lvdiff]"); if (lg) { const k = lg.dataset.lvdiff, l = +k.slice(k.lastIndexOf(":") + 1); select(X.sel, { sha: X.sel, code: k, span: [l, l + 40] }); return; }
    const ls = t.closest("[data-lvsame]"); if (ls) { const s = X.lsame.same, k = ls.dataset.lvsame; s.has(k) ? s.delete(k) : s.add(k); bodyEl(); return; }
    const g = t.closest("[data-csel]");
    if (g && X.pick && g.dataset.csel !== X.sel) { X.pick = false; X.base = g.dataset.csel; prune(); paint(); return; }
    if (g) { const r = X.list.rows.find((x) => x.sha === g.dataset.csel); if (r.noise && r.sha === X.sel) { X.open.has(r.sha) ? X.open.delete(r.sha) : X.open.add(r.sha); } else if (r.noise) X.open.add(r.sha); select(r.sha); return; }
    if (t.closest("[data-cclear]")) { X.f = { p: "", since: "", until: "", who: "", q: "", c: X.f.c }; refilter(); return; }
    if (t.closest("[data-cmore]")) { X.n += 20; X.moreBusy = true; clearTimeout(X.poll); listPaint(); load().then(() => { X.moreBusy = false; paint(); }); return; }
    if (t.closest("[data-cbody]")) { X.body = !X.body; $("#cPR").innerHTML = prHtml(row()); return; }
    const f = t.closest("[data-cfile]");
    if (f) { const files = X.diffs[`${pair().a}..${X.sel}`], x = files[+f.dataset.cfile]; X.focus = { sha: X.sel, code: `${x.path}:1`, span: [0, 1e9] }; if (!x.hunks.length || x.denied) { $(`#cf-${f.dataset.cfile}`)?.scrollIntoView({ block: "start" }); return; } jump(); return; }
    const fold = t.closest("[data-cfold]");
    if (fold) { const sec = fold.closest(".cfile"), p = sec.dataset.path; if (sec.classList.contains("shut")) { X.shut.delete(p); X.open.add(`f:${p}`); } else { X.shut.add(p); X.open.delete(`f:${p}`); } const top = $("#cDiffs").scrollTop; bodyEl(); $("#cDiffs").scrollTop = top; }
  });
  document.addEventListener("change", (e) => {
    const t = e.target; if (!t.closest("#cFilt")) return;
    if (t.matches("[data-cper]")) { X.f.p = t.value; if (t.value === "custom" && !X.f.since) { X.f.since = day(new Date(Date.now() - 180 * 864e5)); X.f.until = day(new Date()); } }
    else if (t.matches("[data-cfrom]")) X.f.since = t.value;
    else if (t.matches("[data-cto]")) X.f.until = t.value;
    else if (t.matches("[data-cwho]")) X.f.who = t.value;
    else return;
    refilter();
  });
  let qt = 0;  // search: as you type, after a short pause (Enter: at once)
  document.addEventListener("input", (e) => { const t = e.target.closest("[data-cq]"); if (!t) return; clearTimeout(qt); qt = setTimeout(() => { if (t.value.trim() !== X.f.q) { X.f.q = t.value.trim(); refilter(); } }, 350); });
  document.addEventListener("keydown", (e) => { const t = e.target.closest?.("[data-cq]"); if (!t || e.key !== "Enter") return; clearTimeout(qt); if (t.value.trim() !== X.f.q) { X.f.q = t.value.trim(); refilter(); } });
  addEventListener("message", (e) => {
    if (e.origin !== location.origin || S.tab !== VIEW || !e.data?.lgs?.startsWith?.("chg-")) return;
    const d = e.data, r = row(), rec = recOf(e.source); if (!r || !rec) return;
    if (d.lgs === "chg-ready") { sendMark(rec); return; }
    if (d.lgs === "chg-drawn") { frameDone(rec); return; }
    if (rec !== curRec()) return;
    if (d.lgs === "chg-big") { $("#cWork")?.classList.toggle("big", !!d.on); document.body.classList.toggle("chg-big", !!d.on); return; }
    const P = pair(), i = (P.lines || []).findIndex((x) => d.lgs === "chg-node" ? x.node === d.name || (x.also || []).includes(d.name) : x.edge && x.edge[1] === d.s && x.edge[2] === d.t);
    const x = i >= 0 ? P.lines[i] : null;
    if (d.lgs === "chg-node" && !x && !(P.nodes || []).some((k) => k[1] === d.name)) { toast(`${d.name} 은 이 머지에서 변경되지 않았습니다`); return; }
    select(r.sha, { sha: r.sha, i, code: x?.code, span: x?.span, node: d.lgs === "chg-node" ? d.name : x?.node, edge: d.lgs === "chg-edge" ? [d.graph, d.s, d.t] : x?.edge });
  });
  document.addEventListener("keydown", (e) => {
    if (S.tab === VIEW && e.key === "Escape" && X.pick) { X.pick = false; paint(); return; }
    if (S.tab === VIEW && e.key === "Escape" && document.body.classList.contains("chg-big")) { curRec()?.f.contentWindow?.setBig?.(false); }
  });

  // Refactoring's "이 상태를 만든 머지": open that merge's Files changed at the line
  window.lgsChangesOpen = async (sha, file, line) => {
    const focus = { sha, code: `${file}:${line}`, span: [line - 2, line + 40] };
    X.want = "files"; X.sel = sha; X.focus = focus; X.base = null;
    go({ tab: VIEW });
    if (!X.list?.rows) await load();
    if (X.list?.rows?.some((r) => r.sha === sha)) select(sha, focus);
  };

  // the map's merge popover (#verBtn) and the node panel lead here: a merge by PR number, a node by name
  async function openPr(pr) {
    go({ tab: VIEW });
    if (!X.list?.rows) await load();
    const r = X.list?.rows?.find((x) => x.pr === pr);
    if (r) select(r.sha); else { X.f.q = `#${pr}`; refilter(false); }
  }
  function openNode(name) { X.want = "graph"; go({ tab: VIEW }); X.f.q = name; refilter(false); }
  const pop = $("#verPop");
  if (pop) new MutationObserver(() => {
    pop.querySelectorAll("li").forEach((li) => {
      const pr = +(li.querySelector(".n")?.textContent || "").replace("#", "");
      if (!pr || li.querySelector(".vgo")) return;
      li.insertAdjacentHTML("beforeend", `<button class="vgo" data-vgo="${pr}" title="Versions 에서 이 머지 보기">Versions</button>`);
    });
  }).observe(pop, { childList: true });
  document.addEventListener("click", (e) => { const b = e.target.closest?.("[data-vgo]"); if (!b) return; e.preventDefault(); e.stopPropagation(); $("#verPop").classList.remove("on"); openPr(+b.dataset.vgo); }, true);
  document.addEventListener("click", (e) => { const b = e.target.closest?.("[data-vnode]"); if (b) openNode(b.dataset.vnode); });
  const H0 = window.lgsHooks, det0 = H0.detail;
  H0.detail = (g, n, head, b, inSub) => {  // the node panel: what the loaded list knows, and the search
    det0?.(g, n, head, b, inSub);
    if (inSub || !b || !n?.name) return;
    const hits = (X.list?.rows || []).filter((r) => (r.nodes || []).some((k) => k[1] === n.name));
    b.insertAdjacentHTML("afterbegin", `<div class="cnhist">${I("merge", "i sm")}<span>${hits.length ? `최근 ${X.list.rows.length}개 머지 중 <b>${hits.length}개</b>가 이 노드를 바꿨습니다 · ${hits.slice(0, 3).map((r) => E(lbl(r))).join(" ")}` : "이 노드를 바꾼 머지"}</span><button class="lnk" data-vnode="${E(n.name)}">Versions 에서 보기</button></div>`);
  };
  window.lgsVersionsRepaint = () => { if (S.tab === VIEW && X.list && !X.busy) listPaint(); };
  if (typeof LEGACY !== "undefined") LEGACY.changes = { tab: VIEW };  // #tab=changes links, the chat's open_view

  // ---- wiring: the view (collab.js puts the sidebar row, ⌘7 and the mention badge)
  $("main.main").insertAdjacentHTML("beforeend", `<section class="view" id="v-versions"></section>`);
  VIEW_TITLE[VIEW] = "Versions";
  const H = window.lgsHooks;
  H.views[VIEW] = view;
  document.body.insertAdjacentHTML("beforeend", `<svg width="0" height="0" style="position:absolute" aria-hidden="true"><defs>
    <symbol id="i-cfold" viewBox="0 0 24 24"><path d="m8 10 4 4 4-4"/></symbol></defs></svg>`);
  const want = new URLSearchParams(location.hash.slice(1)).get("tab");
  const vt = want === "graph" ? "graph" : new URLSearchParams(location.hash.slice(1)).get("vt");
  if (["graph", "notes", "logic"].includes(vt)) X.want = vt;  // #tab=graph or #tab=versions&vt=graph|notes: that tab
  if (want === "changes" || want === VIEW || want === "graph") go({ tab: VIEW }); else renderNavList();
})();
