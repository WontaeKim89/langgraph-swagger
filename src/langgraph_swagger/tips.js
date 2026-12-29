/* Every tooltip of the app and of the map (each frame loads this file), under one rule.
   A tooltip is open only while the pointer, or the keyboard focus, is on its element. It is gone shortly after the pointer leaves,
   and at once on a scroll, zoom, drag, click or Esc, when its element is redrawn, hidden or moved, and when the pointer or the focus
   leaves this frame or the window. One at a time; only something inside an open pop-up may show its own on top of it.
   Kinds: the plain dark one below (title, SVG <title>, data-tip), and those a page adds with lgsTips.kind({...}):
     find(target) -> the element it belongs to     show(at, by) -> false when there is nothing to say     hide(at)
     el(at) -> the pop-up      enter: people move into the pop-up, it stays while the pointer is on it      esc: Esc is used up by closing it
     delay / next: ms before it opens, alone / right after another one      grace: ms it stays after the pointer left
     focus, tap: also opens on keyboard focus, on a touch tap      place(at): put it again (the arrow keys scroll its element)
   Native title tooltips cannot be closed by a page, and WebKit keeps them over a scrolled or redrawn page: while the pointer is on an
   element its title is taken off (a screen reader still gets it) and the text is shown here. */
(() => {
  const KINDS = [], held = new Map(), SVG = "http://www.w3.org/2000/svg";
  let open = [], next = null, wait = 0, shut = 0, still = null, last = -1e9, on = null, inside = false, x = 0, y = 0, cx = 0, cy = 0, touch = false, tapped = null;
  const css = document.createElement("style");
  css.textContent = `.dtip { position: fixed; z-index: 300; left: 0; top: 0; max-width: min(320px, calc(100vw - 16px)); white-space: pre-line; overflow-wrap: anywhere; background: var(--ink); color: var(--surface); font-size: 12px; font-weight: 400; line-height: 1.5; text-align: left; padding: 7px 10px; border-radius: 8px; box-shadow: var(--e3); pointer-events: none; }
.dtip[hidden] { display: none; }`;
  document.head.appendChild(css);
  const inPop = (o, t) => o.kind.enter && !!o.kind.el(o.at)?.contains(t);
  const holds = (o, t) => o.at.contains(t) || inPop(o, t);

  // ---- closing
  function cut(n) {  // close the tooltips from level n up
    clearTimeout(shut); shut = 0;
    while (open.length > n) { const o = open.pop(); o.kind.hide(o.at); last = performance.now(); }
    watch();
  }
  function level(t) { let n = open.length; while (n && open[n - 1].by !== "focus" && !(t && holds(open[n - 1], t))) n--; return n; }  // how many of them the pointer is still on
  function drop() { clearTimeout(wait); next = null; }
  function hide() { still ??= { x, y }; drop(); cut(0); }
  // closed by something else than leaving: a mouse that lies still does not open it again, nor does `at` until the pointer has left it
  function dismiss(at = null) { const esc = open.some((o) => o.kind.esc); still = { x, y, at }; hide(); return esc; }
  function left() { drop(); on = still = null; inside = false; if (open.length && open[0].by !== "focus") cut(0); loud(null); }
  function every(f, others) {  // the same in every frame of the app: the page around the map, the map, a past version's map
    let w = window; try { while (w.parent !== w && w.parent.document) w = w.parent; } catch { /* the page around is another site */ }
    let r = false;
    (function walk(v) { try { if (v.lgsTips && !(others && v === window)) r = f(v.lgsTips) || r; for (let i = 0; i < v.frames.length; i++) walk(v.frames[i]); } catch { /* another site */ } })(w);
    return r;
  }

  // ---- opening
  function find(t) {  // the innermost element with a tooltip
    let best = null;
    for (const kind of KINDS) { const at = kind.find(t); if (at && (!best || (best.at !== at && best.at.contains(at)))) best = { kind, at }; }
    return best;
  }
  function show(kind, at, by = "hover") {
    drop();
    if (!at.isConnected || (kind.ok && !kind.ok(at, by))) return false;
    every((t) => t.left(), true);
    let n = 0; while (n < open.length && inPop(open[n], at)) n++;
    cut(n);
    if (kind.show(at, by) === false) return false;
    const r = at.getBoundingClientRect(); open.push({ kind, at, by, x: r.x, y: r.y });
    watch(); return true;
  }
  function over(e) {
    const far = (p) => Math.abs(e.screenX - p.x) >= 1 || Math.abs(e.screenY - p.y) >= 1;  // WebKit rounds the place in the events it makes itself
    const moved = far({ x, y }), t = e.target, page = t.localName !== "iframe";
    x = e.screenX; y = e.screenY; cx = e.clientX; cy = e.clientY;
    if (e.pointerType === "touch") return;
    if (!inside && page) every((k) => k.left(), true);
    inside = page;
    if (t !== on) loud(t);
    const n = level(t), top = open[n - 1];
    if (n === open.length) { clearTimeout(shut); shut = 0; }
    else if (!shut) { const g = open[n].kind.grace; if (g) shut = setTimeout(() => cut(level(on)), g); else cut(n); }
    if (!moved && t !== on) still ??= { x, y };  // the page moved, not the mouse
    if (still) { if (!far(still) || still.at?.contains(t)) { on = t; return; } still = null; }
    else if (t === on) return;
    on = t;
    const hit = !e.buttons && find(t);
    if (!hit || (top && (hit.at === top.at || (inPop(top, t) && hit.at.contains(top.kind.el(top.at)))))) { drop(); return; }
    if (next === hit.at) return;
    drop(); const { kind, at } = hit, ms = (open.length || performance.now() - last < 200 ? kind.next : kind.delay) || 0;
    if (!ms) { show(kind, at); return; }
    next = at; wait = setTimeout(() => { next = null; show(kind, at); }, ms);
  }
  // its element was redrawn, hidden or moved away under the pointer (a zoom, another screen); the text of a title that changed is shown
  const seen = new MutationObserver(() => {
    if (on) loud(on.isConnected ? on : null);
    for (let i = 0; i < open.length; i++) {
      const o = open[i], r = o.at.isConnected && o.at.getClientRects().length && o.at.getBoundingClientRect();
      if (r && o.by === "focus" && o.kind.place) { if (r.x !== o.x || r.y !== o.y) { o.x = r.x; o.y = r.y; o.kind.place(o.at); } continue; }
      if (r && Math.abs(r.x - o.x) < 6 && Math.abs(r.y - o.y) < 6) continue;
      still = { x, y }; drop(); cut(i); return;
    }
  });

  const watch = () => open.length || held.size ? seen.observe(document, { childList: true, subtree: true, attributes: true, attributeFilter: ["class", "style", "hidden", "open", "title", "data-tip"] }) : seen.disconnect();

  // ---- native titles: off while the pointer is on them
  function loud(t) {  // take the titles off `t` and what is around it, give the others theirs back
    const now = new Set(); for (let n = t; n?.getAttribute; n = n.parentElement) now.add(n);
    for (const [n, h] of held) if (!now.has(n)) {
      held.delete(n);
      if (h.aria) n.removeAttribute(h.aria);
      if (!h.svg) { if (!n.hasAttribute("title")) n.setAttribute("title", h.text); } else if (!h.svg.textContent) h.svg.textContent = h.text;
    }
    for (const n of now) {
      const svg = n.namespaceURI === SVG && n.localName !== "title" ? n.querySelector(":scope > title") : null, text = svg ? svg.textContent : n.localName === "iframe" ? "" : n.getAttribute("title");
      if (!text) continue;
      const named = n.hasAttribute("aria-label") || n.hasAttribute("aria-labelledby") || n.textContent.replace(svg ? text : "", "").trim(), was = held.get(n)?.aria;
      const aria = was || (named ? "aria-description" : "aria-label");
      if (svg) svg.textContent = ""; else n.removeAttribute("title");
      held.set(n, { text, svg, aria: was || !n.hasAttribute(aria) ? aria : "" });
      if (held.get(n).aria) n.setAttribute(aria, text);
      if (open.at(-1)?.kind === TITLE && open.at(-1).at === n) tip.textContent = text;
    }
    watch();
  }

  // ---- the plain one
  const tip = Object.assign(document.createElement("div"), { className: "dtip", hidden: true }); tip.setAttribute("role", "tooltip");
  const clamp = (v, max) => Math.max(8, Math.min(v, max - 8));
  const PLAIN = {
    el: () => tip,
    show(text, r, at) {  // text at a box: above it, else below; `at` = [left, top] puts it there
      if (!tip.isConnected) document.body.appendChild(tip);
      tip.textContent = text; tip.style.left = tip.style.top = "0"; tip.hidden = false;
      const w = tip.offsetWidth, h = tip.offsetHeight, p = at ? at(w, h) : [r.left + r.width / 2 - w / 2, r.top - h - 8 < 8 ? r.bottom + 8 : r.top - h - 8];
      tip.style.left = `${clamp(p[0], innerWidth - w)}px`; tip.style.top = `${clamp(p[1], innerHeight - h)}px`;
    },
    hide() { tip.hidden = true; },
  };
  const kind = (k) => { KINDS.push(k); return k; };
  kind({ el: PLAIN.el, hide: PLAIN.hide, focus: true, tap: true, find: (t) => t.closest("[data-tip]"), show(at) { if (!at.dataset.tip) return false; PLAIN.show(at.dataset.tip, at.getBoundingClientRect()); }, place(at) { this.show(at); } });
  const TITLE = kind({ el: PLAIN.el, hide: PLAIN.hide, delay: 500, next: 80, find(t) { for (let n = t; n; n = n.parentElement) if (held.has(n)) return n; return null; },
    show(at) {  // where the pointer is on a wide or tall element
      const r = at.getBoundingClientRect(), mid = r.width > 240 ? cx : r.left + r.width / 2;
      PLAIN.show(held.get(at).text, r, (w, h) => [mid - w / 2, r.height > 80 ? (cy + 28 + h > innerHeight ? cy - h - 12 : cy + 20) : r.top - h - 8 < 8 ? r.bottom + 8 : r.top - h - 8]);
    } });

  // ---- one set of listeners
  const L = (t, f) => addEventListener(t, f, true);
  L("pointerover", over); L("pointermove", over);
  document.documentElement.addEventListener("pointerleave", (e) => { if (e.pointerType !== "touch") left(); });
  L("pointerdown", (e) => {
    touch = e.pointerType === "touch";
    if (open.some((o) => inPop(o, e.target))) return;
    const at = open[0]?.at || next || find(e.target)?.at || null; tapped = open[0]?.by === "tap" ? at : null;
    every((t) => t.dismiss(), true); dismiss(at?.contains(e.target) ? at : null);
  });
  L("wheel", (e) => { if (!open.some((o) => inPop(o, e.target))) every((t) => t.dismiss()); });
  L("scroll", (e) => open.some((o, i) => {
    if (!e.target.contains?.(o.at) || inPop(o, e.target)) return false;
    if (o.by === "focus" && o.kind.place) { o.kind.place(o.at); return false; }
    still = { x, y }; drop(); cut(i); return true;
  }));
  L("keydown", (e) => { if (e.key === "Escape" && !e.isComposing && every((t) => t.dismiss(t.at()))) { e.preventDefault(); e.stopImmediatePropagation(); } });
  ["dragstart", "contextmenu"].forEach((t) => L(t, () => every((k) => k.dismiss(k.at()))));
  addEventListener("resize", () => dismiss()); addEventListener("blur", () => every((t) => t.dismiss()));
  document.addEventListener("visibilitychange", () => { if (document.hidden) hide(); });
  L("focusin", (e) => {
    const hit = e.target.matches?.(":focus-visible") && find(e.target);
    if (hit && hit.kind.focus) show(hit.kind, hit.at, "focus"); else if (open.some((o) => o.by === "focus" && !holds(o, e.target))) cut(0);
  });
  L("focusout", (e) => { if (open.some((o) => o.by === "focus" && o.at.contains(e.target) && !holds(o, e.relatedTarget))) cut(0); });
  L("click", (e) => {  // touch: a tap opens it, the next one closes it
    if (!touch || open.some((o) => inPop(o, e.target))) return;
    const hit = find(e.target); if (!hit?.kind.tap) return;
    if ((hit.at === tapped || show(hit.kind, hit.at, "tap")) && hit.kind.tap === "only") { e.preventDefault(); e.stopPropagation(); }
  });
  window.lgsTips = { kind, show, hide, clear: () => every((t) => { t.hide(); }), dismiss, left, plain: PLAIN, at: () => open[0]?.at || next, open: () => open.map((o) => o.kind) };
})();
