/* GitHub-like "Files changed" (shared): Changes draws a merge's diff with it, Refactoring a suggested change.
   files: [{path, old?, status, add, del, hunks: [{head, lines: [[sign, old#, new#, text]]}], noise?, denied?, binary?, big?}]
   sign: " " context, "-" removed, "+" added, "!" context to look at (highlight-only views).
   o: { id: section id prefix, tree: file list on the left, split: side by side, shut/open: Sets of folded paths } */
window.lgsDiff = (files, o = {}) => {
  const E = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const ST = { added: ["A", "추가"], deleted: ["D", "삭제"], renamed: ["R", "이름 변경"], modified: ["M", "변경"] };
  const id = o.id || "cf", shut = o.shut || new Set(), open = o.open || new Set();
  const cls = (s) => (s === "+" ? "a" : s === "-" ? "d" : s === "!" ? "h" : "c");
  const sg = (s) => `<span class="sg">${s === "-" ? "−" : s === "+" ? "+" : ""}</span>`;
  const tot = files.reduce((a, f) => [a[0] + f.add, a[1] + f.del], [0, 0]);
  const bar = (f) => { const n = f.add + f.del, k = Math.min(5, n), g = n ? Math.round((k * f.add) / n) : 0; return `<span class="cbar">${"<i class=a></i>".repeat(g)}${"<i class=d></i>".repeat(k - g)}${"<i></i>".repeat(5 - k)}</span>`; };
  const uni = (h) => `<tr class="hk"><td class="ln"></td><td class="ln"></td><td class="cx">${E(h.head)}</td></tr>` + h.lines.map((x) =>
    `<tr class="${cls(x[0])}" data-o="${x[1] ?? ""}" data-n="${x[2] ?? ""}"><td class="ln">${x[1] ?? ""}</td><td class="ln">${x[2] ?? ""}</td><td class="cx">${sg(x[0])}${E(x[3])}</td></tr>`).join("");
  const side = (x, k) => x ? `<td class="ln ${cls(x[0])}">${x[k] ?? ""}</td><td class="cx ${cls(x[0])}">${sg(x[0])}${E(x[3])}</td>` : `<td class="ln e"></td><td class="cx e"></td>`;
  const split = (h) => {  // removed lines on the left, added on the right, paired in order
    const rows = [`<tr class="hk"><td class="ln"></td><td class="cx" colspan="3">${E(h.head)}</td></tr>`];
    for (let i = 0; i < h.lines.length;) {
      const x = h.lines[i];
      if (x[0] !== "-" && x[0] !== "+") { rows.push(`<tr class="${cls(x[0])}" data-o="${x[1] ?? ""}" data-n="${x[2] ?? ""}">${side(x, 1)}${side(x, 2)}</tr>`); i++; continue; }
      const d = [], a = [];
      while (i < h.lines.length && h.lines[i][0] === "-") d.push(h.lines[i++]);
      while (i < h.lines.length && h.lines[i][0] === "+") a.push(h.lines[i++]);
      for (let j = 0; j < Math.max(d.length, a.length); j++)
        rows.push(`<tr class="${d[j] ? "d" : "a"}" data-o="${d[j]?.[1] ?? ""}" data-n="${a[j]?.[2] ?? ""}">${side(d[j], 1)}${side(a[j], 2)}</tr>`);
    }
    return rows.join("");
  };
  const one = (f, i) => {
    const off = shut.has(f.path) || (f.noise && !open.has(`f:${f.path}`));
    const why = f.denied ? "시크릿 값이 들어 있을 수 있는 파일이라 내용을 보여주지 않습니다" : f.binary ? "바이너리 파일" : !f.hunks.length ? "내용 변경 없음 (이름만 변경)" : "";
    return `<section class="cfile${off ? " shut" : ""}" id="${id}-${i}" data-path="${E(f.path)}"><header class="cfh" data-cfold="${i}"><svg class="i sm cchev"><use href="#i-cfold"/></svg>
        <span class="cs cs-${f.status}" title="${ST[f.status]?.[1] || ""}">${ST[f.status]?.[0] || ""}</span>
        <span class="ctp mono">${f.old ? `${E(f.old)} → ` : ""}<b>${E(f.path)}</b></span>${f.noise ? `<span class="cst done">테스트·문서</span>` : ""}${f.big ? `<span class="cst chg">일부만 표시</span>` : ""}
        <span class="sp"></span>${f.add || f.del ? `<span class="num add">+${f.add}</span><span class="num del">−${f.del}</span>${bar(f)}` : ""}</header>
      ${off ? "" : why ? `<div class="cfe muted">${why}</div>` : `<div class="cfs"><table class="cd${o.split ? " sp" : ""}">${o.split ? `<colgroup><col class="lc"><col><col class="lc"><col></colgroup>` : ""}${f.hunks.map(o.split ? split : uni).join("")}</table></div>`}</section>`;
  };
  const body = files.map(one).join("") || `<div class="empty">변경된 파일이 없습니다.</div>`;
  if (!o.tree) return `<div class="cdiffs flat">${body}</div>`;
  const tree = files.map((f, i) => { const p = f.path.split("/"), nm = p.pop(); return `<button class="ctf${f.noise ? " nz" : ""}" data-cfile="${i}" title="${E(f.path)}"><span class="cs cs-${f.status}" title="${ST[f.status][1]}">${ST[f.status][0]}</span><span class="ctp"><span class="muted">${E(p.join("/") + (p.length ? "/" : ""))}</span>${E(nm)}</span><span class="num add">+${f.add}</span><span class="num del">−${f.del}</span></button>`; }).join("");
  return `<div class="cfiles"><nav class="ctree"><div class="ctt"><b>${files.length}개 파일</b><span class="num add">+${tot[0]}</span><span class="num del">−${tot[1]}</span></div>${tree}</nav>
    <div class="cdiffs" id="cDiffs">${body}</div></div>`;
};
// the patch as `git apply` reads it
window.lgsPatch = (files) => files.map((f) => f.patch || "").join("");
if (!document.getElementById("i-cfold")) document.body.insertAdjacentHTML("beforeend", `<svg width="0" height="0" style="position:absolute" aria-hidden="true"><defs>
  <symbol id="i-cfold" viewBox="0 0 24 24"><path d="m8 10 4 4 4-4"/></symbol>
  <symbol id="i-copy" viewBox="0 0 24 24"><rect x="8" y="8" width="12" height="12" rx="2.5"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/></symbol></defs></svg>`);
