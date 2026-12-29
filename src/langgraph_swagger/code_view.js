// Code: the project's source as a sidebar view of the app's map (⌘8). Served by the app into its own /map only:
// a map file opened elsewhere (lgs serve, Pages) has no file API. Read only; the server refuses secret files and
// redacts values (codeview.read). Links: #tab=code&file=<path>&line=<n>. A node's function line links back to the map.
(() => {
  if (!window.lgsMap || !window.lgsHooks || window.lgsCode || new URLSearchParams(location.search).get("ver")) return;
  const PATH = new URLSearchParams(location.search).get("path") || "";
  const MODK = IS_MAC ? "⌘" : "Ctrl+";
  const K = { tabs: [], active: null, line: null, cache: {}, tree: {}, open: new Set(), files: null, q: "", qi: 0, list: [], find: null, jump: false };
  const get = (route, o) => fetch(`/api/${route}?` + new URLSearchParams({ path: PATH, ...o })).then((r) => r.json()).catch(() => ({ error: "앱 서버에 연결하지 못했습니다" }));
  const PY = (f) => /\.pyi?$/.test(f);
  const fic = (f) => icon(PY(f) ? "code" : "file", "i fi");
  const proj = () => { try { return parent.lgsApp?.project?.() || null; } catch { return null; } };

  // nodes by the file their function lives in (static maps' unimported builders are not graphs)
  const NODES = {};
  for (const g of M.graphs || []) {
    if (g.kind === "orphan") continue;
    for (const n of g.nodes || []) {
      const f = n.func?.file, l = n.func?.line;
      if (f && l && n.func.project !== false) (NODES[f] ||= []).push({ line: l, g, n });
    }
  }
  const nodeKey = (x) => `${x.g.id}\u0001${x.n.name}`;
  const nodeBtn = (x, cls = "cd-nd") => `<button class="${cls}" data-cnode="${esc(nodeKey(x))}" title="Map 에서 ${esc(displayName(x.g))} › ${esc(x.n.name)} 노드 보기">${icon("graph")}<span>${esc(x.n.name)}</span></button>`;

  function setHash() {
    if (S.tab !== "code") return;
    history.replaceState(null, "", "#" + new URLSearchParams({ tab: "code", ...(K.active ? { file: K.active } : {}), ...(K.active && K.line ? { line: K.line } : {}) }));
  }
  async function loadDir(dir) { K.tree[dir] = { loading: true }; const j = await get("tree", { dir }); K.tree[dir] = j.error ? { error: j.error } : j; }
  async function reveal(file) {
    const parts = file.split("/");
    for (let i = 1; i < parts.length; i++) { const d = parts.slice(0, i).join("/"); K.open.add(d); if (!K.tree[d]) await loadDir(d); }
    paintTree();
    $("#cdTree .on")?.scrollIntoView({ block: "nearest" });
  }
  // the one way in: the sidebar, ⌘8, a 코드 button, the chat, a link
  async function open(file, line) {
    if (file) { if (!K.tabs.includes(file)) K.tabs.push(file); K.active = file; K.line = +line || null; K.jump = true; }
    if (S.tab !== "code") go({ tab: "code" }); else { setHash(); paintMain(); }
    if (!K.tree[""]) { await loadDir(""); paintTree(); }
    if (!file) return;
    if (!K.cache[file] || K.cache[file].error) { K.cache[file] = { loading: true }; paintMain(); K.cache[file] = await get("file", { file }); }
    if (K.active === file) { paintMain(); reveal(file); }
  }
  // the same file pane over the Flow, beside the node panel: a panel row shows its line without leaving the map.
  // It lives inside #v-map, so any full redraw of the map takes it away; the big Code view stays one button off
  const docked = () => !!$("#cdDock");
  async function dock(file, line, keep) {
    const lp = $("#v-map .lp"), stacked = lp && getComputedStyle($("#work")).display !== "grid";
    if (!lp || (stacked && !keep)) return open(file, line);  // stacked (narrow) layout: no room beside the panel
    if (stacked) lp.scrollIntoView({ block: "start" });  // a search result: the code above, its list below
    if (!docked()) {
      lp.insertAdjacentHTML("beforeend", `<section class="cd-main cd-dock" id="cdDock" aria-label="코드"><div class="cd-crumbs" id="cdCrumbs"></div><div class="cd-pane" id="cdPane"></div><div id="cdFindBox"></div></section>`);
      K.rendered = null;
    }
    const same = K.rendered === file && $("#cdRows");
    K.active = file; K.line = +line || null;
    if (same) {
      $$("#cdRows .hl").forEach((r) => r.classList.remove("hl", "flash"));
      const r = $("#cdL" + K.line), p = $("#cdPane");
      paintCrumbs();
      if (!r) return;
      r.classList.add("hl", "flash");
      const a = r.getBoundingClientRect(), b = p.getBoundingClientRect();
      if (a.top < b.top + 60 || a.bottom > b.bottom - 60)  // already on screen: only the highlight moves
        p.scrollTo({ top: p.scrollTop + a.top - b.top - b.height / 2, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
      return;
    }
    K.jump = true;
    if (!K.cache[file] || K.cache[file].error) { K.cache[file] = { loading: true }; paintMain(); K.cache[file] = await get("file", { file }); }
    if (K.active === file && docked()) { K.jump = true; paintMain(); }
  }
  function undock() {
    if (!docked()) return false;
    closeFind(); $("#cdDock").remove(); K.rendered = null;
    $$(".erow.at, .frow.at").forEach((r) => { r.classList.remove("at"); delete r.dataset.pin; });
    return true;
  }
  // a file's source lines as HTML, for a panel that quotes them (null: not readable)
  async function lines(file) {
    if (!K.cache[file]?.lines) { const d = await get("file", { file }); if (!K.cache[file]?.lines) K.cache[file] = d; }
    return K.cache[file].lines || null;
  }
  // ---------------------------------------------------------------- for the one search box (template.html)
  const PAGE = Math.random().toString(36).slice(2);  // the server drops this page's older search, not another window's
  const search = (q, o, signal) => fetch("/api/code/search?" + new URLSearchParams({ path: PATH, page: PAGE, q, ...Object.fromEntries(Object.entries(o).map(([k, v]) => [k, v ? 1 : 0])) }), { signal })
    .then((r) => r.json()).catch((e) => (e.name === "AbortError" ? null : { error: "앱 서버에 연결하지 못했습니다" }));
  // file names that match, best first; null while the list is read (then `later` runs)
  function findFiles(raw, later) {
    if (!K.files || Date.now() - K.filesAt > 15000) {
      K.filesAt = Date.now();
      get("files", {}).then((j) => { const first = !K.files; K.files = j.files || K.files || []; if (first && $("#results").classList.contains("open")) later(); });
    }
    const q = raw.toLowerCase().replace(/\s+/g, "");
    return K.files && K.files.map((f) => [f, score(f, q)]).filter((x) => x[1] >= 0).sort((a, b) => b[1] - a[1]).map((x) => x[0]);
  }
  // names of the nodes whose function starts on one of these lines of the file (all of its nodes without lines)
  const nodesIn = (file, at) => [...new Set((NODES[file] || []).filter((x) => !at || at.includes(x.line)).map((x) => x.n.name))];

  // ---------------------------------------------------------------- the view
  function view() {
    const p = proj(), remote = p && p.source === "remote" && p.remote;
    $("#v-code").innerHTML = `<div class="cd-wrap">
      <aside class="cd-side panel">
        <label class="cd-q">${icon("search")}<input id="cdQ" autocorrect="off" autocapitalize="off" value="${esc(K.q)}" placeholder="파일 이름으로 찾기" spellcheck="false" autocomplete="off" aria-label="파일 찾기"></label>
        <div class="cd-root" title="${esc(p?.code_root || "")}">${icon(remote ? "merge" : "file")}<b>${esc(p?.name || PROJECT)}</b>${remote ? `<span class="cd-where" title="지도용 체크아웃">origin/${esc(p.branch)} · <span class="mono">${esc(p.remote.short)}</span></span>` : `<span class="cd-where">내 작업 폴더</span>`}</div>
        <div class="cd-tree" id="cdTree"></div>
      </aside>
      <section class="cd-main panel"><div class="cd-tabs" id="cdTabs"></div><div class="cd-crumbs" id="cdCrumbs"></div><div class="cd-pane" id="cdPane"></div><div id="cdFindBox"></div></section>
    </div>`;
    if (K.active && !K.tabs.includes(K.active)) K.tabs.push(K.active);  // last seen beside the panel
    wireQ();
    paintTree(); paintMain();
    setHash();
    if (!K.tree[""]) loadDir("").then(paintTree);
  }

  function treeHTML(dir, depth) {
    const t = K.tree[dir], pad = (d) => `style="padding-left:${d * 12 + 8}px"`;
    if (!t || t.loading) return `<div class="cd-ld" ${pad(depth + 1)}>${window.lgsLoading ? lgsLoading("불러오는 중") : "불러오는 중"}</div>`;
    if (t.error) return `<div class="cd-ld" ${pad(depth + 1)}>${esc(t.error)}</div>`;
    return t.entries.map((e) => {
      if (e.dir) {
        const o = K.open.has(e.path);
        return `<button class="d${o ? " open" : ""}" data-cdir="${esc(e.path)}" ${pad(depth)}><svg class="i tw"><use href="#i-chev"/></svg>${icon("file", "i fi")}<span>${esc(e.name)}</span></button>${o ? treeHTML(e.path, depth + 1) : ""}`;
      }
      const n = (NODES[e.path] || []).length;
      return `<button class="${PY(e.name) ? "py" : ""}${e.path === K.active ? " on" : ""}" data-cfile="${esc(e.path)}" ${pad(depth)}><span class="tw"></span>${fic(e.name)}<span>${esc(e.name)}</span>${n ? `<em title="이 파일에 함수가 있는 노드 ${n}개">${n}</em>` : ""}</button>`;
    }).join("") || `<div class="cd-ld" ${pad(depth + 1)}>비어 있음</div>`;
  }
  // name search: subsequence match, file name first
  function score(f, q) {
    const name = f.split("/").pop().toLowerCase(), path = f.toLowerCase();
    if (name.startsWith(q)) return 1000 - name.length;
    if (name.includes(q)) return 800 - name.length;
    if (path.includes(q)) return 500 - path.length;
    let i = 0; for (const c of path) if (c === q[i]) i++;
    return i === q.length ? 100 - path.length / 10 : -1;
  }
  function hitsHTML() {
    const q = K.q.toLowerCase().replace(/\s+/g, "");
    if (!K.files) return `<div class="cd-ld">${window.lgsLoading ? lgsLoading("파일 목록을 읽는 중") : "파일 목록을 읽는 중"}</div>`;
    K.list = K.files.map((f) => [f, score(f, q)]).filter((x) => x[1] >= 0).sort((a, b) => b[1] - a[1]).slice(0, 80).map((x) => x[0]);
    K.qi = Math.min(K.qi, Math.max(0, K.list.length - 1));
    const mark = (s) => { const k = s.toLowerCase().indexOf(q); return k >= 0 ? `${esc(s.slice(0, k))}<mark>${esc(s.slice(k, k + q.length))}</mark>${esc(s.slice(k + q.length))}` : esc(s); };
    if (!K.list.length) return `<div class="cd-ld">'${esc(K.q)}' 와 맞는 파일이 없습니다</div>`;
    return K.list.map((f, i) => { const n = f.split("/").pop(), d = f.slice(0, -n.length - 1); return `<button class="hit${i === K.qi ? " on" : ""}" data-cfile="${esc(f)}">${fic(n)}<span><b>${mark(n)}</b><small>${esc(d)}</small></span></button>`; }).join("");
  }
  function paintTree() {
    const t = $("#cdTree"); if (!t) return;
    const top = t.scrollTop;
    t.innerHTML = K.q.trim() ? hitsHTML() : treeHTML("", 0);
    t.classList.toggle("hits", !!K.q.trim());
    if (!K.q.trim()) t.scrollTop = top;
  }
  function wireQ() {
    const i = $("#cdQ");
    i.onfocus = async () => { if (!K.files) { const j = await get("files", {}); K.files = j.files || []; if (K.q.trim()) paintTree(); } };
    i.oninput = () => { K.q = i.value; K.qi = 0; paintTree(); };
    i.onkeydown = (e) => {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); K.qi = Math.max(0, Math.min(K.list.length - 1, K.qi + (e.key === "ArrowDown" ? 1 : -1))); paintTree(); $("#cdTree .on")?.scrollIntoView({ block: "nearest" }); }
      else if (e.key === "Enter" && K.q.trim()) { e.preventDefault(); const f = K.list[K.qi]; if (f) { K.q = ""; i.value = ""; open(f); i.blur(); } }
      else if (e.key === "Escape") { e.stopPropagation(); if (K.q) { K.q = ""; i.value = ""; paintTree(); } else i.blur(); }
    };
  }

  function paneHTML(d) {
    const f = K.active;
    if (!f) return `<div class="empty cd-empty">${icon("code")}<b>파일을 선택하세요</b><p>왼쪽 트리에서 고르거나 이름으로 찾습니다. 지도 곳곳의 <span class="cd-pill">${icon("code")}코드</span> 버튼을 누르면 그 줄로 바로 옵니다.</p>
      <div class="keys"><span><span class="kbd">${MODK}P</span>파일 찾기</span><span><span class="kbd">${IS_MAC ? "⌘⇧" : "Ctrl+Shift+"}F</span>전체 코드에서 찾기</span><span><span class="kbd">${MODK}F</span>파일 안에서 찾기</span><span><span class="kbd">Esc</span>이전 화면</span></div></div>`;
    if (!d || d.loading) return `<div class="empty cd-empty">${window.lgsLoading ? lgsLoading("여는 중") : "여는 중"}</div>`;
    if (d.error) return `<div class="empty cd-empty">${icon("lock")}<b>열 수 없습니다</b><p>${esc(d.error)}</p></div>`;
    if (d.too_big || d.binary) return `<div class="empty cd-empty">${icon("warn")}<b>${d.binary ? "바이너리 파일이라 표시하지 않습니다" : `파일이 너무 커서 표시하지 않습니다 (${(d.size / 1048576).toFixed(1)} MB, 1.5 MB 까지)`}</b><p><a class="btn" href="vscode://file${encodeURI(d.abs)}">${icon("ext")}VS Code에서 열기</a></p></div>`;
    const at = {};
    for (const x of NODES[f] || []) (at[x.line] ||= []).push(x);
    return `<div class="cd-rows" id="cdRows">${d.lines.map((l, i) => `<div class="r${i + 1 === K.line ? " hl" : ""}" id="cdL${i + 1}"><span class="n">${i + 1}</span><span class="x">${l || " "}</span>${at[i + 1] ? `<span class="lens">${at[i + 1].map((x) => nodeBtn(x)).join("")}</span>` : ""}</div>`).join("")}</div>`;
  }
  // the pane only: scrollIntoView would also scroll the clipped page around it
  const center = (r) => { const p = $("#cdPane"); p.scrollTop = r.offsetTop - p.clientHeight / 2 + 10; };
  function paintMain() {
    const tabs = $("#cdTabs"), pane = $("#cdPane"); if (!pane) return;
    const f = K.active, d = f && K.cache[f];
    if (tabs) tabs.innerHTML = K.tabs.map((t) => `<button class="cd-tab${PY(t) ? " py" : ""}${t === f ? " on" : ""}" data-ctab="${esc(t)}" title="${esc(t)}">${fic(t)}<span>${esc(t.split("/").pop())}</span><span class="tx" data-cclose="${esc(t)}" title="닫기" role="button" aria-label="${esc(t)} 닫기">${icon("x")}</span></button>`).join("");
    paintCrumbs();
    const same = K.rendered === f, top = pane.scrollTop;
    pane.innerHTML = paneHTML(d);
    $("#cdFindBox").innerHTML = K.find && d && d.lines ? findHTML() : "";
    if (K.jump && $("#cdRows")) {
      const r = K.line && $("#cdL" + K.line);
      if (r) { r.classList.add("flash"); center(r); } else pane.scrollTop = 0;
      K.jump = false;
    } else if (same) pane.scrollTop = top;
    K.rendered = d && !d.loading ? f : null;
    $$("#cdTree [data-cfile]").forEach((b) => b.classList.toggle("on", b.dataset.cfile === f && !b.classList.contains("hit")));
    if (K.find) wireFind();
    window.lgsLogic?.lens(f);  // 판단 N on the def lines, and the switch above the file
  }
  function paintCrumbs() {
    const f = K.active, d = f && K.cache[f];
    const parts = f ? f.split("/") : [];
    const nodes = (f && NODES[f]) || [];
    $("#cdCrumbs").innerHTML = f ? `<span class="path">${parts.map((x, i) => (i === parts.length - 1 ? `<b>${esc(x)}</b>` : `${esc(x)}<i>/</i>`)).join("")}${K.line ? `<span class="ln">:${K.line}</span>` : ""}</span>
      ${nodes.length ? `<span class="cd-nodes" title="이 파일에 함수가 있는 노드">${nodes.slice(0, 6).map((x) => nodeBtn(x)).join("")}${nodes.length > 6 ? `<span class="cmore">+${nodes.length - 6}</span>` : ""}</span>` : ""}
      ${d && d.abs ? `<a class="btn sm" href="vscode://file${encodeURI(d.abs)}${K.line ? ":" + K.line : ""}" title="${esc(d.abs)}">${icon("ext")}VS Code</a><button class="btn sm" data-creveal title="Finder에서 보기">${icon("ext")}Finder</button>` : ""}${docked() ? `<button class="btn sm" data-cbig title="Code 화면에서 열기 (파일 트리와 함께)">${icon("code")}Code 화면</button><button class="icon-btn" data-cundock title="코드 닫고 그래프 보기 (Esc)" aria-label="코드 닫기">${icon("x")}</button>` : ""}` : "";
    $("#cdCrumbs").hidden = !f;
    window.lgsLogic?.crumbs(f);
  }

  // ---------------------------------------------------------------- ⌘F (CSS Custom Highlight API, no DOM rewrites)
  function findHTML() { return `<div class="cd-find">${icon("search")}<input id="cdFind" autocorrect="off" autocapitalize="off" value="${esc(K.find.q)}" placeholder="파일에서 찾기" spellcheck="false" autocomplete="off"><span class="cnt" id="cdCnt"></span><button class="icon-btn" data-cfd="-1" title="이전 (⇧Enter)">${icon("chev", "i up")}</button><button class="icon-btn" data-cfd="1" title="다음 (Enter)">${icon("chev")}</button><button class="icon-btn" data-cfd="x" title="닫기 (Esc)">${icon("x")}</button></div>`; }
  function openFind() { if (!K.active) return; K.find = K.find || { q: "", hits: [], i: 0 }; const sel = String(getSelection() || "").trim(); if (sel && !sel.includes("\n")) K.find.q = sel; paintMain(); $("#cdFind").focus(); $("#cdFind").select(); }
  function runFind(move) {
    const F = K.find; if (!F) return;
    const q = F.q.toLowerCase(), hl = window.CSS && CSS.highlights;
    F.hits = [];
    if (q) $$("#cdRows .x").forEach((x) => {
      const text = x.textContent.toLowerCase(); let at = text.indexOf(q);
      if (at < 0) return;
      const nodes = [], w = document.createTreeWalker(x, NodeFilter.SHOW_TEXT); let n, off = 0;
      while ((n = w.nextNode())) { nodes.push([n, off]); off += n.length; }
      const pos = (k) => { for (let i = nodes.length - 1; i >= 0; i--) if (nodes[i][1] <= k) return [nodes[i][0], k - nodes[i][1]]; return [nodes[0][0], 0]; };
      while (at >= 0) { const r = new Range(), [a, ao] = pos(at), [b, bo] = pos(at + q.length); r.setStart(a, ao); r.setEnd(b, bo); F.hits.push({ r, row: x.parentElement }); at = text.indexOf(q, at + q.length); }
    });
    if (move === false) { const top = $("#cdPane").scrollTop; F.i = Math.max(0, F.hits.findIndex((h) => h.row.offsetTop >= top)); }
    F.i = F.hits.length ? (F.i + F.hits.length) % F.hits.length : 0;
    if (hl) { hl.set("cd-find", new Highlight(...F.hits.map((h) => h.r))); hl.set("cd-cur", F.hits[F.i] ? new Highlight(F.hits[F.i].r) : new Highlight()); }
    else $$("#cdRows .r").forEach((r) => r.classList.toggle("hit", F.hits.some((h) => h.row === r)));
    const c = $("#cdCnt"); if (c) { c.textContent = q ? (F.hits.length ? `${F.i + 1}/${F.hits.length}` : "없음") : ""; c.classList.toggle("none", !!q && !F.hits.length); }
    if (F.hits[F.i] && move !== undefined) center(F.hits[F.i].row);
  }
  function stepFind(d) { const F = K.find; if (!F || !F.hits.length) return; F.i += d; runFind(true); }
  function closeFind() { K.find = null; if (window.CSS && CSS.highlights) { CSS.highlights.delete("cd-find"); CSS.highlights.delete("cd-cur"); } $(".cd-find")?.remove(); }
  function wireFind() {
    const i = $("#cdFind"); if (!i) return;
    i.oninput = () => { K.find.q = i.value; runFind(false); };
    i.onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); stepFind(e.shiftKey ? -1 : 1); } else if (e.key === "Escape") { e.stopPropagation(); closeFind(); } };
    runFind(K.find.q ? false : undefined);
  }

  // ---------------------------------------------------------------- clicks and keys
  document.addEventListener("click", async (e) => {
    if (S.tab !== "code" && !docked()) return;
    const t = e.target.closest?.("[data-cbig],[data-cundock],[data-cdir],[data-cfile],[data-ctab],[data-cnode],[data-creveal],[data-cfd],#cdRows .n");
    if (!t) return;
    if (t.dataset.cbig !== undefined) return open(K.active, K.line);
    if (t.dataset.cundock !== undefined) return undock();
    if (t.dataset.cdir !== undefined) { const d = t.dataset.cdir; if (K.open.has(d)) K.open.delete(d); else { K.open.add(d); if (!K.tree[d]) { paintTree(); await loadDir(d); } } return paintTree(); }
    if (t.dataset.cfile !== undefined) { if (t.classList.contains("hit")) { K.q = ""; $("#cdQ").value = ""; } return open(t.dataset.cfile); }
    if (t.dataset.ctab !== undefined) {
      const c = e.target.closest("[data-cclose]");
      if (c) { const x = c.dataset.cclose, i = K.tabs.indexOf(x); K.tabs.splice(i, 1); if (K.active === x) { K.active = K.tabs[Math.max(0, i - 1)] || null; K.line = null; } setHash(); return paintMain(); }
      K.active = t.dataset.ctab; K.line = null; setHash(); paintMain(); return reveal(K.active);
    }
    if (t.dataset.cnode !== undefined) { const [gid, name] = t.dataset.cnode.split("\u0001"); return go({ tab: "map", graph: gid, node: name }); }
    if (t.dataset.creveal !== undefined) return fetch("/api/reveal-file", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ path: PATH, file: K.active }) });
    if (t.dataset.cfd !== undefined) return t.dataset.cfd === "x" ? closeFind() : stepFind(+t.dataset.cfd);
    if (t.matches(".n")) { K.line = +t.textContent; $$("#cdRows .r.hl").forEach((r) => r.classList.remove("hl")); t.parentElement.classList.add("hl"); setHash(); paintCrumbLine(); }
  });
  function paintCrumbLine() { const p = $("#cdCrumbs .path"); if (!p) return; p.querySelector(".ln")?.remove(); if (K.line) p.insertAdjacentHTML("beforeend", `<span class="ln">:${K.line}</span>`); window.lgsLogic?.crumbs(K.active); }
  // capture: runs before the map's own Esc (previous screen) and digit keys
  document.addEventListener("keydown", (e) => {
    const mod = e.metaKey || e.ctrlKey;
    if (mod && e.code === "Digit8" && !e.altKey && !e.shiftKey) { e.preventDefault(); e.stopImmediatePropagation(); open(); return; }
    if (S.tab !== "code" && !docked()) return;
    if (mod && e.code === "KeyF" && !e.altKey && !e.shiftKey) { e.preventDefault(); e.stopImmediatePropagation(); openFind(); return; }
    if (mod && e.code === "KeyG" && K.find) { e.preventDefault(); e.stopImmediatePropagation(); stepFind(e.shiftKey ? -1 : 1); return; }
    if (e.key === "Escape" && K.find && !document.activeElement?.closest?.("#cdQ")) { e.stopImmediatePropagation(); closeFind(); }
  }, true);
  // 코드 buttons in a frame inside this one (Versions' graph) ask their parent: this map
  addEventListener("message", (ev) => { if (ev.origin === location.origin && ev.data?.lgs === "code") open(String(ev.data.file), Number(ev.data.line) || null); });

  // ---------------------------------------------------------------- wiring into the map
  $("main.main").insertAdjacentHTML("beforeend", `<section class="view" id="v-code"></section>`);
  VIEW_TITLE.code = "Code";
  const H = window.lgsHooks, nav0 = H.nav;
  H.views.code = view;
  H.nav = (row) => (nav0?.(row) || "") + row("code", "Code", "code", "", `${MODK}8`);
  window.lgsCode = { open, quick: (area) => openSearch(area || "file"), search, findFiles, nodesIn, dock, undock, lines, docked, state: () => ({ file: K.active, line: K.line }) };
  $("#q").placeholder = "필드, 노드, 파일, 코드 찾기  ( / )";
  const h = new URLSearchParams(location.hash.slice(1));
  if (h.get("tab") === "code") open(h.get("file") || null, h.get("line")); else renderNavList();
  addEventListener("hashchange", () => {  // a pasted #tab=code link on an open map (the map itself only reads its hash at load)
    const q = new URLSearchParams(location.hash.slice(1));
    if (q.get("tab") === "code" && (q.get("file") !== K.active || +q.get("line") !== K.line)) open(q.get("file") || null, q.get("line"));
  });
})();
