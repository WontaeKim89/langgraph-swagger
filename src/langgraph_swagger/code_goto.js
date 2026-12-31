// Go to definition in the Code view, as VS Code does it (goto.py finds the places). Loaded after code_view.js.
// Cmd (Ctrl on Windows and Linux) over a name: underlined, a preview of the definition. Click or F12: go there; several
// definitions: a list to pick from; on the definition itself, or Shift+F12: every place that uses it.
// Back and forward (code_view.js step) return to the places left.
(() => {
  if (!window.lgsCode || window.lgsGoto) return;
  const PATH = new URLSearchParams(location.search).get("path") || "";
  const OFF = "앱 서버에 연결하지 못했습니다";
  const get = (route, o) => fetch(`/api/code/${route}?` + new URLSearchParams({ path: PATH, ...o })).then((r) => r.json()).catch(() => ({ targets: [], refs: [], why: OFF }));
  const D = { at: null, on: null, x: 0, y: 0, over: false, key: false, busy: null, next: null, seen: new Map(), warm: false, peek: null, turn: 0 };
  const MOD = (e) => (IS_MAC ? e.metaKey && !e.ctrlKey : e.ctrlKey && !e.metaKey) && !e.altKey && !e.shiftKey;
  const WORD = /[\p{L}\p{N}_]/u;
  const base = (f) => f.split("/").pop();
  const shown = (f) => (f.startsWith("lib:") ? f.slice(f.indexOf("/") + 1) : f);
  const PY = (f) => /\.pyi?$/.test(f || "");

  // ---------------------------------------------------------------- the name at a place of the page
  function wordAt(node, off) {  // {row, x, line, col, word, a, b}: col counts characters as Python does, a..b as JavaScript does
    const x = node && (node.nodeType === 3 ? node.parentElement : node).closest?.("#cdRows .x"); if (!x) return null;
    const r = new Range(); r.selectNodeContents(x); try { r.setEnd(node, off); } catch { return null; }
    const text = x.textContent, i = r.toString().length;
    let a = i, b = i;
    while (a > 0 && WORD.test(text[a - 1])) a--;
    while (b < text.length && WORD.test(text[b])) b++;
    const word = text.slice(a, b);
    if (!word || /^\p{N}/u.test(word)) return null;
    return { row: x.parentElement, x, line: +x.previousElementSibling.textContent, col: [...text.slice(0, a)].length, word, a, b, file: lgsCode.state().file };
  }
  function rangeOf(w) {
    const t = document.createTreeWalker(w.x, NodeFilter.SHOW_TEXT), r = new Range(); let n, off = 0, set = false;
    while ((n = t.nextNode())) {
      if (!set && w.a < off + n.length) { r.setStart(n, w.a - off); set = true; }
      if (set && w.b <= off + n.length) { r.setEnd(n, w.b - off); return r; }
      off += n.length;
    }
    return null;
  }
  function underPointer(x, y) {
    const p = document.caretPositionFromPoint?.(x, y), c = p ? [p.offsetNode, p.offset] : ((r) => r && [r.startContainer, r.startOffset])(document.caretRangeFromPoint?.(x, y));
    const w = c && wordAt(...c), r = w && rangeOf(w);  // the nearest letter: it counts only when the pointer is on the word
    if (!r || ![...r.getClientRects()].some((q) => x >= q.left && x <= q.right && y >= q.top && y <= q.bottom)) return null;
    const cls = r.startContainer.parentElement.className;
    return cls === "tc" || cls === "tk" ? null : w;  // a comment, a keyword
  }
  const same = (a, b) => !!a && !!b && a.file === b.file && a.line === b.line && a.col === b.col && a.word === b.word;
  const id = (w) => `${w.file}\n${w.line}:${w.col}:${w.word}`;

  // ---------------------------------------------------------------- questions: one at a time, only the newest waits
  function ask(w) {
    const k = id(w), old = D.seen.get(k);
    if (old && performance.now() - old.t < 20000) return old.p;
    const p = new Promise((done) => { D.next?.done(null); D.next = { w, k, done }; run(); });
    return p;
  }
  function run() {
    if (D.busy || !D.next) return;
    const { w, k, done } = D.next; D.next = null;
    const p = D.busy = get("def", { file: w.file, line: w.line, col: w.col, word: w.word });
    D.seen.set(k, { t: performance.now(), p }); if (D.seen.size > 400) D.seen.delete(D.seen.keys().next().value);
    p.then((r) => { if (!r.targets?.length) D.seen.delete(k); D.busy = null; done(r); run(); });
  }

  // ---------------------------------------------------------------- Cmd held: underline, hand, preview
  const HL = window.CSS && CSS.highlights;
  function unlink() {
    if (!D.on) return;
    D.on = null; HL?.delete("cd-link"); $("#cdPane")?.classList.remove("cd-link");
    if (lgsTips.open().includes(PREVIEW)) lgsTips.hide();
  }
  async function look() {
    const w = D.over && D.key && PY(lgsCode.state().file) ? underPointer(D.x, D.y) : null;
    if (same(w, D.at)) return;
    D.at = w; unlink();
    if (!w) return;
    const r = await ask(w);
    if (!same(w, D.at) || !r?.targets?.length || !w.x.isConnected) return;
    D.on = w; const g = rangeOf(w); if (!g) return;
    HL?.set("cd-link", new Highlight(g)); $("#cdPane").classList.add("cd-link");
    PREVIEW.r = r; PREVIEW.g = g; lgsTips.show(PREVIEW, w.x);
  }
  const drop = () => { D.key = false; D.at = null; unlink(); };
  // near a word: under it, or above it near the window's edge
  function put(el, g) {
    if (!el.isConnected) document.body.appendChild(el);
    el.hidden = false; el.style.left = el.style.top = "0";
    const q = g.getBoundingClientRect(), w = el.offsetWidth, h = el.offsetHeight;
    el.style.left = `${Math.max(8, Math.min(q.left, innerWidth - w - 8))}px`;
    el.style.top = `${q.top - h - 6 >= 8 ? q.top - h - 6 : Math.min(q.bottom + 6, innerHeight - h - 8)}px`;
  }
  const pop = Object.assign(document.createElement("div"), { className: "cdg-tip", hidden: true });
  const PREVIEW = lgsTips.kind({ find: () => null, el: () => pop, hide: () => { pop.hidden = true; },
    show() {
      const t = this.r.targets;
      pop.innerHTML = t.length > 1 ? `<p>정의 ${t.length}개 · 클릭하면 목록을 봅니다</p>`
        : this.r.here ? `<p>여기가 정의입니다 · 클릭하면 사용하는 곳을 봅니다</p>`
        : `<pre>${t[0].code.join("\n") || esc(t[0].text)}</pre><p>${t[0].lib ? `<b>${esc(t[0].lib)}</b> ` : ""}<span class="mono">${esc(shown(t[0].file))}:${t[0].line}</span></p>`;
      put(pop, this.g);
    } });
  const note = Object.assign(document.createElement("div"), { className: "cdg-tip note", hidden: true }); note.setAttribute("role", "status");
  const NOTE = lgsTips.kind({ find: () => null, el: () => note, hide: () => { note.hidden = true; }, show() { note.textContent = this.text; put(note, this.g); } });
  function say(w, text) { const g = rangeOf(w); if (!g || !w.x.isConnected) return toast(text); NOTE.text = text; NOTE.g = g; lgsTips.show(NOTE, w.x); }

  // ---------------------------------------------------------------- going there
  const goTo = async (t) => {
    closePeek();
    await (lgsCode.docked() ? lgsCode.dock : lgsCode.open)(t.file, t.line, { jump: true });
    const x = $(`#cdL${t.line} .x`); if (!x || lgsCode.state().file !== t.file) return;
    // the caret goes along: F12 and Shift+F12 work on the name that was reached
    let n, off = 0; const js = [...x.textContent].slice(0, t.col).join("").length, w = document.createTreeWalker(x, NodeFilter.SHOW_TEXT);
    while ((n = w.nextNode())) { if (js < off + n.length) { getSelection().collapse(n, js - off); break; } off += n.length; }
  };
  async function follow(w, what) {
    const turn = ++D.turn; closePeek(); lgsCode.visit(w.line);  // back returns to this line
    const slow = setTimeout(() => turn === D.turn && say(w, "찾는 중"), 350);
    const late = () => { clearTimeout(slow); if (turn !== D.turn || lgsCode.state().file !== w.file || !w.x.isConnected) return true; if (lgsTips.open().includes(NOTE)) lgsTips.hide(); return false; };
    if (what === "def") {
      let r = await ask(w);
      if (!r || (!r.targets?.length && !r.none)) r = await get("def", { file: w.file, line: w.line, col: w.col, word: w.word, same: 1 });
      if (late() || r.none) return;
      if (r.targets.length > 1) return peek(w, { title: `정의 ${r.targets.length}개`, rows: r.targets });
      if (r.targets.length && !r.here) return goTo(r.targets[0]);
      if (!r.targets.length) return r.same?.length ? peek(w, { title: "정의를 확정하지 못했습니다", rows: [], same: r.same, guess: true }) : say(w, r.why || `'${w.word}' 의 정의를 찾지 못했습니다`);
    }
    const slow2 = what === "def" && setTimeout(() => turn === D.turn && say(w, "사용하는 곳을 찾는 중"), 350);
    const u = await get("refs", { file: w.file, line: w.line, col: w.col, word: w.word });
    clearTimeout(slow2); if (late()) return;
    const uses = (u.refs || []).filter((x) => !x.def), rows = u.refs || [];
    if (uses.length === 1 && !u.same?.length && !u.cut && uses[0].line !== w.line) return goTo(uses[0]);  // one place: go there, as VS Code
    if (!uses.length && !u.same?.length) return say(w, u.why || `프로젝트에서 '${w.word}' 을(를) 사용하는 곳을 찾지 못했습니다`);
    peek(w, { title: `사용하는 곳 ${uses.length}개`, rows, same: u.same, cut: u.cut });
  }

  // ---------------------------------------------------------------- the list, open under the line (VS Code's peek)
  function closePeek(back) { if (!D.peek) return false; const p = D.peek; D.peek = null; p.el.remove(); p.stop(); if (back) { $("#cdPane")?.focus({ preventScroll: true }); } return true; }
  function peek(w, o) {
    closePeek();
    const all = [...o.rows.map((r) => ({ ...r })), ...(o.same || []).map((r) => ({ ...r, maybe: true }))];
    const mark = (r) => { const s = r.text, m = [...s.matchAll(new RegExp(`(?<![\\p{L}\\p{N}_])${w.word}(?![\\p{L}\\p{N}_])`, "gu"))][0]; return m ? `${esc(s.slice(0, m.index))}<mark>${esc(w.word)}</mark>${esc(s.slice(m.index + w.word.length))}` : esc(s); };
    const list = (rows, from) => { let f = null; return rows.map((r, i) => `${r.file !== f ? `<h5 title="${esc(shown(f = r.file))}"><b>${esc(base(r.file))}</b><small>${esc(shown(r.file).slice(0, -base(r.file).length - 1))}</small></h5>` : ""}<button role="option" data-pk="${from + i}" tabindex="-1"><i>${r.line}</i><span>${mark(r)}</span>${r.def ? "<em>정의</em>" : ""}</button>`).join(""); };
    const el = document.createElement("div"); el.className = "cdg-peek"; el.setAttribute("role", "dialog"); el.setAttribute("aria-label", `${w.word} ${o.title}`);
    el.innerHTML = `<header><b class="mono">${esc(w.word)}</b><span>${esc(o.title)}</span><button class="lnk" data-pkgo title="이 위치 열기 (Enter)"></button><button class="icon-btn" data-pkx title="닫기 (Esc)" aria-label="닫기">${icon("x")}</button></header>
      <div class="bd"><div class="src" tabindex="-1"></div><div class="ls" role="listbox" tabindex="0">${list(o.rows, 0)}${o.same?.length ? `<h4>${o.guess ? "이름이 같은 정의" : "이름만 같은 곳"} ${o.same.length}개<small>${o.guess ? "같은 것인지는 코드로 확인하지 못했습니다" : "이 정의를 가리키는지 확인하지 못했습니다"}</small></h4>${list(o.same, o.rows.length)}` : ""}${o.cut ? `<h4>일부만 찾았습니다<small>프로젝트가 커서 끝까지 확인하지 못했습니다</small></h4>` : ""}</div></div>`;
    w.row.after(el);
    const ls = $(".ls", el), src = $(".src", el), P = D.peek = { el, i: -1, w, stop: () => ro.disconnect() };
    const ro = new ResizeObserver(() => { const n = $("#cdPane")?.clientWidth; if (n) { el.style.width = `${n}px`; el.classList.toggle("thin", n < 620); } }); ro.observe($("#cdPane"));
    P.pick = async (i, focus = true) => {
      if (i < 0 || i >= all.length) return;
      P.i = i; const r = all[i];
      $$("[data-pk]", ls).forEach((b) => b.setAttribute("aria-selected", +b.dataset.pk === i));
      const b = $(`[data-pk="${i}"]`, ls), a = b.getBoundingClientRect(), q = ls.getBoundingClientRect();
      if (a.top < q.top + 24 || a.bottom > q.bottom - 8) ls.scrollTop += a.top - q.top - q.height / 3;
      if (focus) ls.focus({ preventScroll: true });
      $("[data-pkgo]", el).innerHTML = `<span class="mono">${esc(base(r.file))}:${r.line}</span> 열기`;
      const lines = await lgsCode.lines(r.file);
      if (D.peek !== P || P.i !== i) return;
      const from = Math.max(0, r.line - 60), part = (lines || []).slice(from, r.line + 60);
      src.innerHTML = lines ? part.map((l, k) => `<div class="sr${from + k + 1 === r.line ? " on" : ""}"><i>${from + k + 1}</i><span>${l || " "}</span></div>`).join("") : `<p>파일을 읽지 못했습니다</p>`;
      const on = $(".sr.on", src); if (on) src.scrollTop = on.offsetTop - src.clientHeight / 2 + 10;
    };
    P.go = () => all[P.i] && goTo(all[P.i]);
    P.move = (d) => P.pick(Math.max(0, Math.min(all.length - 1, P.i + d)));
    el.addEventListener("click", (e) => {
      const b = e.target.closest("[data-pk],[data-pkx],[data-pkgo]"); if (!b) return; e.stopPropagation();
      if ("pkx" in b.dataset) return void closePeek(true);
      if ("pkgo" in b.dataset) return void P.go();
      P.pick(+b.dataset.pk); if (MOD(e) || el.classList.contains("thin")) P.go();  // too narrow for the preview: one click opens
    });
    el.addEventListener("dblclick", (e) => { if (e.target.closest("[data-pk]")) P.go(); });
    // the line and the list in view
    const p = $("#cdPane"), bot = el.offsetTop + el.offsetHeight; if (bot > p.scrollTop + p.clientHeight) p.scrollTop = Math.min(w.row.offsetTop - 20, bot - p.clientHeight + 12);
    const near = all.findIndex((r) => r.file === w.file && r.line === w.line), first = all.findIndex((r) => !r.def);
    P.pick(o.title.startsWith("사용") && near >= 0 && all[near].def ? Math.max(0, first) : Math.max(0, near));
  }

  // ---------------------------------------------------------------- pointer and keys
  const live = () => S.tab === "code" || lgsCode.docked();
  const seen = (e) => { D.x = e.clientX; D.y = e.clientY; D.over = e.pointerType !== "touch" && !!e.target.closest?.("#cdRows .x"); };
  addEventListener("pointermove", (e) => {
    seen(e);
    if (D.over && !D.warm && PY(lgsCode.state().file)) { D.warm = true; get("warm", {}); setTimeout(() => (D.warm = false), 300000); }  // started by the first look at Python code
    if (e.buttons) return;
    const k = MOD(e); if (!k && !D.key) return;
    D.key = k; look();
  }, { passive: true });
  addEventListener("keydown", (e) => {
    if (!live()) return;
    if (e.key === (IS_MAC ? "Meta" : "Control") && MOD(e)) { if (!e.repeat) { D.key = true; look(); } return; }
    if (D.key) drop();  // another key with it: a shortcut, not a link
    const P = D.peek;
    if (P && P.el.contains(document.activeElement)) {
      const d = { ArrowDown: 1, ArrowUp: -1, PageDown: 10, PageUp: -10 }[e.key];
      if (d) { e.preventDefault(); e.stopImmediatePropagation(); P.move(d); return; }
      if (e.key === "Enter" && !e.target.closest("[data-pkx]")) { e.preventDefault(); e.stopImmediatePropagation(); P.go(); return; }
    }
    if (e.key === "Escape" && P && !e.isComposing) { e.preventDefault(); e.stopImmediatePropagation(); closePeek(true); return; }
    if (e.key === "F12" && !e.metaKey && !e.ctrlKey && !e.altKey && PY(lgsCode.state().file)) {
      const s = getSelection(), w = s.rangeCount && wordAt(s.focusNode, s.focusOffset);
      const full = w || (s.rangeCount && wordAt(s.anchorNode, s.anchorOffset));
      e.preventDefault(); e.stopImmediatePropagation();
      if (full) follow(full, e.shiftKey ? "refs" : "def"); else toast("코드에서 이름을 먼저 클릭하세요");
    }
  }, true);
  addEventListener("pointerdown", (e) => { seen(e); D.down = [e.clientX, e.clientY]; }, true);
  addEventListener("keyup", (e) => { if (e.key === (IS_MAC ? "Meta" : "Control")) drop(); }, true);
  addEventListener("blur", drop);
  document.addEventListener("scroll", (e) => { if (e.target.id === "cdPane" && D.on) { D.at = null; unlink(); } }, true);
  document.addEventListener("click", (e) => {
    if (e.button || !e.target.closest?.("#cdRows .x")) return;
    const s = getSelection(), still = D.down && Math.hypot(e.clientX - D.down[0], e.clientY - D.down[1]) < 4;  // not the end of a drag
    if (MOD(e) && still && e.detail < 2 && s.isCollapsed && PY(lgsCode.state().file)) {
      const w = underPointer(e.clientX, e.clientY); if (!w) return;
      e.preventDefault(); e.stopPropagation(); D.at = null; unlink(); follow(w, "def");
    } else if (s.isCollapsed && !e.metaKey && !e.ctrlKey && !e.shiftKey) lgsCode.visit(+e.target.closest(".r").querySelector(".n").textContent);  // the caret's line, for back
  }, true);
  window.lgsGoto = { closePeek, at: () => D.on && { word: D.on.word, line: D.on.line } };
})();
