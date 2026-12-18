/* The loading state (shared): the app window and every map page (Versions, Changes, the branch dialog, file lists)
   show the same spinner, moving bar and skeleton rows instead of a bare "읽는 중" line. Served by the app as /loading.js;
   it brings its own CSS so a map built by an older version gets it too.
   lgsLoading(label)            -> spinner + label, one line (dialogs, trees, small boxes)
   lgsLoading(label, {rows: n}) -> label, a moving bar and n skeleton rows (a whole view's list)
   lgsFadeIn(el)                -> the content that replaces it fades in */
(() => {
  if (window.lgsLoading) return;
  const css = `
.lgs-ld { display: flex; flex-direction: column; gap: 12px; padding: 16px 2px; color: var(--muted, #667085); font-size: 13px; animation: lgs-fade .22s ease both; }
.lgs-ld .lgs-lh { display: flex; align-items: center; gap: 9px; font-weight: 600; color: var(--ink-2, var(--muted, #475467)); }
.lgs-ld.in { flex-direction: row; align-items: center; gap: 9px; padding: 10px 12px; font-weight: 500; }
.lgs-sp { width: 14px; height: 14px; flex: none; border-radius: 50%; border: 2px solid color-mix(in srgb, var(--accent, #2557D6) 22%, transparent); border-top-color: var(--accent, #2557D6); animation: lgs-rot .8s linear infinite; }
.lgs-bar { position: relative; height: 3px; border-radius: 3px; overflow: hidden; background: color-mix(in srgb, var(--accent, #2557D6) 12%, transparent); }
.lgs-bar::after { content: ""; position: absolute; top: 0; bottom: 0; left: 0; width: 34%; border-radius: 3px; background: var(--accent, #2557D6); animation: lgs-slide 1.25s cubic-bezier(.45, 0, .25, 1) infinite; }
.lgs-sk { display: flex; flex-direction: column; gap: 10px; }
.lgs-sk i { display: block; height: 52px; border-radius: 10px; background: linear-gradient(90deg, var(--line, #E4E7EC) 0%, var(--surface-2, #F2F4F7) 50%, var(--line, #E4E7EC) 100%) 0 0 / 220% 100%; animation: lgs-shim 1.4s linear infinite; }
.lgs-sk i:nth-child(2) { width: 92%; opacity: .85; } .lgs-sk i:nth-child(3) { width: 84%; opacity: .7; }
.lgs-sk i:nth-child(4) { width: 90%; opacity: .55; } .lgs-sk i:nth-child(n+5) { width: 78%; opacity: .4; }
.lgs-fade { animation: lgs-fade .26s ease both; }
@keyframes lgs-rot { to { transform: rotate(360deg); } }
@keyframes lgs-slide { from { transform: translateX(-100%); } to { transform: translateX(300%); } }
@keyframes lgs-shim { from { background-position: 100% 0; } to { background-position: -120% 0; } }
@keyframes lgs-fade { from { opacity: 0; transform: translateY(3px); } to { opacity: 1; transform: none; } }
@media (prefers-reduced-motion: reduce) { .lgs-sp, .lgs-bar::after, .lgs-sk i { animation-duration: 2.6s; } .lgs-ld, .lgs-fade { animation: none; } }`;
  const style = document.createElement("style");
  style.id = "lgs-ld-css";
  style.textContent = css;
  document.head.appendChild(style);
  const E = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  window.lgsLoading = (label, o = {}) => o.rows
    ? `<div class="lgs-ld" role="status" aria-live="polite"><div class="lgs-lh"><span class="lgs-sp" aria-hidden="true"></span>${E(label)}</div><div class="lgs-bar" aria-hidden="true"></div><div class="lgs-sk" aria-hidden="true">${"<i></i>".repeat(o.rows)}</div></div>`
    : `<div class="lgs-ld in" role="status" aria-live="polite"><span class="lgs-sp" aria-hidden="true"></span>${E(label)}</div>`;
  window.lgsFadeIn = (el) => { if (!el) return; el.classList.remove("lgs-fade"); void el.offsetWidth; el.classList.add("lgs-fade"); };
})();
