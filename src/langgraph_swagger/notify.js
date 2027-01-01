// The notification center: one store for every notice the app used to show as a banner, chip or auto-opened popup.
// Sources replace their own list each time they look (set(src, items, path)): a notice disappears when its cause does.
// One-off events go through log(). The bell in the top bar shows the unread count, coloured by the worst unread level.
// item: { id, sec, level: "warn"|"info", title, text, detail, at (ms), acts: [[label, act, primary?]], unread?: bool }
// act strings run through on(name, fn): "name" or "name:arg" (fn gets arg). No network, no LLM.
(() => {
  const SECS = [["collab", "의견·멘션"], ["analysis", "분석 상태"], ["update", "업데이트"], ["git", "동기화·Git"], ["inspect", "점검"], ["etc", "기타"]];
  const E = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const svg = (d) => `<svg class="i" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${d}</svg>`;
  const BELL = svg(`<path d="M6 16.5V11a6 6 0 0 1 12 0v5.5l1.5 2h-15z"/><path d="M10 20.5a2 2 0 0 0 4 0"/>`);
  const load = (k, d) => { try { return JSON.parse(localStorage.getItem(k)) || d; } catch { return d; } };
  const N = {
    src: {},                              // "src|path" -> items
    seen: load("lgs-notify", {}),         // id -> { s: signature, at: first seen ms, r: signature read }
    log: load("lgs-notify-log", []),      // one-off entries (newest first, capped)
    acts: {}, open: false, path: null, wide: {},
  };
  const save = () => { try { localStorage.setItem("lgs-notify", JSON.stringify(N.seen)); localStorage.setItem("lgs-notify-log", JSON.stringify(N.log)); } catch { /* private mode */ } };
  const sig = (x) => [x.title, x.text, x.detail ? x.detail.length : 0, x.stamp || ""].join("|");
  const ago = (ms) => { const s = (Date.now() - ms) / 1000; if (!(s >= 0) || s < 60) return "방금"; if (s < 3600) return `${Math.floor(s / 60)}분 전`; if (s < 86400) return `${Math.floor(s / 3600)}시간 전`; if (s < 86400 * 7) return `${Math.floor(s / 86400)}일 전`; const d = new Date(ms); return `${d.getMonth() + 1}-${String(d.getDate()).padStart(2, "0")}`; };

  function all() {
    const p = N.path, out = [];
    for (const [k, xs] of Object.entries(N.src)) { const at = k.slice(k.indexOf("|") + 1); if (!at || at === p) out.push(...xs); }
    out.push(...N.log.filter((x) => !x.path || x.path === p));
    return out.map((x) => {
      const s = sig(x), m = N.seen[x.id];
      return { ...x, at: x.at || m?.at || Date.now(), un: (x.unread ?? true) && m?.r !== s, s };
    });
  }
  function note(xs) {  // first-seen time and signature, so a changed notice is unread again
    let dirty = false;
    xs.forEach((x) => { const s = sig(x), m = N.seen[x.id]; if (!m || m.s !== s) { N.seen[x.id] = { s, at: x.at || Date.now(), r: m?.r }; dirty = true; } });
    const ids = Object.keys(N.seen);
    if (ids.length > 400) ids.sort((a, b) => N.seen[a].at - N.seen[b].at).slice(0, ids.length - 300).forEach((k) => delete N.seen[k]);  // ponytail: trims oldest by first-seen
    if (dirty) save();
  }
  function render() {
    const b = document.getElementById("nBell"); if (!b) return;
    const xs = all().filter((x) => x.un), warn = xs.some((x) => x.level === "warn");
    const h = `${BELL}${xs.length ? `<span class="nnum ${warn ? "warn" : "info"}">${xs.length > 9 ? "9+" : xs.length}</span>` : ""}`;
    if (b._h !== h) { b.innerHTML = h; b._h = h; }
    b.title = xs.length ? `알림 ${xs.length}개 안 읽음${warn ? " · 확인이 필요한 항목 있음" : ""}` : "알림";
    b.setAttribute("aria-label", b.title); b.setAttribute("aria-expanded", String(N.open));
    if (N.open) pop();
  }
  function row(x) {
    const acts = (x.acts || []).map(([l, a, pr]) => `<button class="btn sm${pr ? " primary" : ""}" data-nact="${E(a)}" data-nid="${E(x.id)}">${E(l)}</button>`).join("");
    const det = x.detail ? `<button class="btn sm ghost" data-nwide="${E(x.id)}" aria-expanded="${!!N.wide[x.id]}">${E(x.detailLabel || "전체 오류 보기")}</button>` : "";
    return `<div class="nrow ${x.level || "info"}${x.un ? " un" : ""}" data-nid="${E(x.id)}"><i class="ndot" aria-hidden="true"></i>
      <div class="nc"><button class="nt" data-nread="${E(x.id)}"><b>${E(x.title)}</b>${x.text ? `<span>${E(x.text)}</span>` : ""}</button>
        ${N.wide[x.id] ? `<pre class="ndet">${E(x.detail)}</pre>` : ""}
        <div class="nf"><small>${E(ago(x.at))}${x.un ? " · 안 읽음" : ""}</small>${acts || det ? `<span class="na">${det}${acts}</span>` : ""}</div></div></div>`;
  }
  function pop() {
    let p = document.getElementById("nPop");
    if (!p) { document.body.insertAdjacentHTML("beforeend", `<div class="npop" id="nPop" role="dialog" aria-label="알림 센터"></div>`); p = document.getElementById("nPop"); }
    const xs = all().sort((a, b) => b.at - a.at), un = xs.filter((x) => x.un).length;
    const secs = SECS.map(([k, l]) => [k, l, xs.filter((x) => (SECS.some((s) => s[0] === x.sec) ? x.sec : "etc") === k)]).filter(([, , v]) => v.length);
    const foot = N.foot ? N.foot() : "";
    const h = `<div class="nh"><b>알림</b><span class="muted">${un ? `안 읽음 ${un}` : xs.length ? "모두 읽음" : ""}</span>${un ? `<button class="btn sm ghost" data-nall>모두 읽음</button>` : ""}</div>
      <div class="nl">${secs.map(([k, l, v]) => `<section class="nsec" data-sec="${k}"><h4>${E(l)}<span class="num">${v.length}</span>${v.some((x) => x.un) ? `<i class="ndot ${v.some((x) => x.un && x.level === "warn") ? "warn" : "info"}"></i>` : ""}</h4>${v.map(row).join("")}</section>`).join("")
        || `<div class="nempty">${BELL}<p>새 알림이 없습니다</p></div>`}</div>${foot ? `<div class="nfoot">${foot}</div>` : ""}`;
    if (p._h !== h) { const sc = p.querySelector(".nl")?.scrollTop || 0; p.innerHTML = h; p._h = h; const l = p.querySelector(".nl"); if (l) l.scrollTop = sc; }
    const b = document.getElementById("nBell").getBoundingClientRect();
    p.style.top = `${b.bottom + 8}px`; p.style.right = `${Math.max(8, Math.min(innerWidth - b.right, innerWidth - 420) - 8)}px`;  // 420: its width, never past the left edge
    p.classList.add("on");
  }
  const read = (id) => { const x = all().find((y) => y.id === id); if (x) { N.seen[id] = { ...(N.seen[id] || { at: x.at }), s: x.s, r: x.s }; save(); } };
  const close = () => { N.open = false; document.getElementById("nPop")?.classList.remove("on"); render(); };
  function run(a) {
    const i = a.indexOf(":"), name = i < 0 ? a : a.slice(0, i), arg = i < 0 ? "" : a.slice(i + 1);
    try { N.acts[name]?.(arg); } catch (e) { console.warn("notify action", a, e); }
  }
  document.addEventListener("click", (e) => {
    if (e.target.closest("#nBell")) { N.open = !N.open; if (!N.open) document.getElementById("nPop")?.classList.remove("on"); render(); return; }
    const pop = e.target.closest("#nPop");
    if (!pop) { if (N.open) close(); return; }
    const t = e.target.closest("[data-nact],[data-nread],[data-nwide],[data-nall]"); if (!t) return;
    if (t.dataset.nall !== undefined) { all().forEach((x) => { N.seen[x.id] = { ...(N.seen[x.id] || { at: x.at }), s: x.s, r: x.s }; }); save(); render(); return; }
    if (t.dataset.nwide) { N.wide[t.dataset.nwide] = !N.wide[t.dataset.nwide]; read(t.dataset.nwide); render(); return; }
    if (t.dataset.nread) { read(t.dataset.nread); const x = all().find((y) => y.id === t.dataset.nread); if (x?.go) { close(); run(x.go); } else render(); return; }
    if (t.dataset.nid) read(t.dataset.nid);
    close(); run(t.dataset.nact);
  });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && N.open) close(); });
  addEventListener("resize", () => { if (N.open) pop(); });

  window.lgsNotify = {
    // replace the source's notices for one project (path) or for the whole app (path null)
    set(src, items, path) {
      const k = `${src}|${path || ""}`, xs = (items || []).filter(Boolean);
      if (JSON.stringify(N.src[k] || []) === JSON.stringify(xs)) return;
      if (xs.length) N.src[k] = xs; else delete N.src[k];
      note(xs); render();
    },
    // a one-off event (an action's failure, an applied merge): stays until it ages out of the log
    log(x, path) {
      const it = { at: Date.now(), ...x, path: path || null, id: x.id || `log-${Date.now()}-${Math.random().toString(36).slice(2, 6)}` };
      N.log = [it, ...N.log.filter((y) => y.id !== it.id)].slice(0, 40);
      note([it]); save(); render();
    },
    on(name, fn) { N.acts[name] = fn; },
    project(path) { if (N.path !== path) { N.path = path; N.wide = {}; render(); } },
    foot(fn) { N.foot = fn; },
    open() { N.open = true; render(); },
    close,
    items: () => all(),
    unread: () => all().filter((x) => x.un).length,
  };
  render();
})();
