/* ---------- Inspection view (model.inspection): 자체 점검 — secure coding · LLM · open source · config · personal data,
   with the Refactoring rules as the 품질/리팩토링 tab. Code, config and lock files only; no run, no AI. ---------- */
const IND = M.inspection || null;
const INS = { cat: IND ? "all" : "quality", sev: "all", q: "", tag: "", side: false, showIgn: false, sel: null, chk: new Set(), db: IND?.sca?.db || null, ex: null, cov: null };
const INS_SEV = { high: "높음", medium: "중간", low: "낮음" };
const insSev = (s) => `<span class="chip ins-s ${s}">${INS_SEV[s] || s}</span>`;
const insRule = (r) => IND?.rules?.[r] || {};
const insLoc = (it) => `${it.file}${it.line ? ":" + it.line : ""}`;
// 품질/리팩토링 (model.refactor) as rows of the 전체 list: 수정 후보 = 중간, 삭제 후보 = 낮음 (inspection.QUALITY_SEV)
const INS_QSEV = { fix: "medium", remove: "low" };
const INQ = (RFD?.items || []).map((r) => ({ key: r.key, rule: r.rule, cat: "quality", severity: INS_QSEV[r.group] || "low", file: r.file || "", line: r.line,
  why: r.why, evidence: r.evidence, code: r.code, side: false, rf: r, get ignored() { return r.ignored; } }));
const insAll = () => IND ? [...IND.items, ...INQ] : [];
const insTitle = (it) => it.rf ? it.rf.title : insRule(it.rule).title;

/* ---------- 적용 기준 (model.inspection.standards; maps from before v1.30 fall back to the rule's own fields) ---------- */
const STD = IND?.standards || null;
const STD_NAME = { lgs: "LGS 자체 규칙", kisa: "KISA", mois: "행안부", cwe: "CWE", top10: "OWASP Top 10", llm: "OWASP LLM" };
function insTags(rule) {
  if (STD?.tags?.[rule]) return STD.tags[rule];
  const m = insRule(rule);
  return [{ std: "lgs", id: rule, label: `LGS-${rule}`, title: m.title || RFD?.rules?.[rule]?.[1] || "" },
    ...(m.kisa && !m.kisa.startsWith("(") ? [{ std: "kisa", id: m.kisa, label: `KISA ${m.kisa}`, title: "" }] : []),
    ...(m.cwe || []).map((c) => ({ std: "cwe", id: c, label: c, title: "" })),
    ...(m.owasp || []).map((o) => ({ std: o.startsWith("LLM") ? "llm" : "top10", id: o, label: o.startsWith("LLM") ? o : `OWASP ${o}`, title: "" }))];
}
const insTagKey = (t) => `${t.std}:${t.id}`;
const STD_SHORT = { kisa: "KISA Python 시큐어코딩", mois: "행안부 진단가이드", cwe: "CWE", top10: "OWASP Top 10", llm: "OWASP LLM Top 10" };
// list rows and the detail: our rule + the mapped items (행안부 only in the popup: it mirrors KISA)
const insTagBtns = (rule, max) => {
  const ts = insTags(rule).filter((t) => t.std !== "mois"), shown = max ? ts.slice(0, max) : ts;
  return shown.map((t) => `<button class="ins-tag ${t.std}${INS.tag === insTagKey(t) ? " on" : ""}" data-instag="${esc(rule)}" data-std="${esc(insTagKey(t))}"
    title="${esc(STD_NAME[t.std] || t.std)}${t.title ? " · " + esc(t.title) : ""} — 판단 기준 보기">${esc(t.label)}</button>`).join("")
    + (max && ts.length > max ? `<span class="ins-tag more">+${ts.length - max}</span>` : "");
};
function insStrip() {
  if (!STD) return "";
  const rs = STD.ruleset || {}, t = rs.test || {};
  const eds = (STD.eds || []).map((e) => `<button class="ins-ed" data-inscov="${esc(e.key)}" title="${esc(e.name)} ${esc(e.edition)} — 기준 대응표에서 보기"><span>${esc(STD_SHORT[e.key] || e.name)}</span><b>${esc(e.edition)}</b></button>`).join("");
  return `<section class="ins-strip" aria-label="적용 기준">
    <div class="ins-st-h"><b>적용 기준</b><span class="muted">기준표 ${esc(STD.table)}</span>
      <span class="sp"></span><button class="btn sm" data-inscat="std" aria-pressed="${INS.cat === "std"}">${icon("audit")}기준 대응표</button></div>
    <div class="ins-eds"><button class="ins-ed own" data-rfhelp="lgs" title="${esc(rs.covers || "")}"><span>LGS 자체 규칙</span><b>v${esc(rs.version || "")} · ${rs.count || 0}종</b></button>${eds}</div>
    <p class="ins-st-n">LGS 자체 규칙 = 공인 기준에 없는 LangGraph·LLM 에이전트 전용 검사${"hit" in t ? ` · 규칙 시험 ${t.hit}/${t.expected} 검출 · 오탐 ${t.false}/${t.must_not}` : ""} · 모든 항목에 기준 태그가 붙습니다</p></section>`;
}

// items left after the side / ignored toggles (category, severity, tag and search narrow further)
const insBase = () => insAll().filter((i) => (INS.side || !i.side) && (INS.showIgn || !i.ignored));
function insShown() {
  const q = INS.q.trim().toLowerCase();
  return insBase().filter((i) => (INS.cat === "all" || INS.cat === "std" || i.cat === INS.cat) && (INS.sev === "all" || i.severity === INS.sev)
    && (!INS.tag || insTags(i.rule).some((t) => insTagKey(t) === INS.tag))
    && (!q || [i.file, i.why, i.rule, insTitle(i), i.rf?.target, i.rf ? RF_GRP[i.rf.group] : "", ...insTags(i.rule).flatMap((t) => [t.label, t.id, t.title])].join(" ").toLowerCase().includes(q)));
}
function insTagSelect() {
  const n = new Map();
  insBase().filter((i) => INS.cat === "all" || i.cat === INS.cat).forEach((i) => insTags(i.rule).forEach((t) => { const k = insTagKey(t), x = n.get(k) || { t, c: 0 }; x.c++; n.set(k, x); }));
  if (INS.tag && !n.has(INS.tag)) INS.tag = "";
  const grp = ["kisa", "cwe", "top10", "llm", "mois", "lgs"].map((s) => [s, [...n.values()].filter((x) => x.t.std === s).sort((a, b) => a.t.label.localeCompare(b.t.label, "ko", { numeric: true }))]).filter(([, xs]) => xs.length);
  return `<label class="ins-tagsel${INS.tag ? " on" : ""}">${icon("audit")}<select id="insTag" aria-label="기준 항목으로 거르기"><option value="">기준 항목 전체</option>
    ${grp.map(([s, xs]) => `<optgroup label="${esc(STD_NAME[s])}">${xs.map((x) => `<option value="${esc(insTagKey(x.t))}" ${INS.tag === insTagKey(x.t) ? "selected" : ""}>${esc(x.t.label)}${x.t.title ? ` · ${esc(x.t.title)}` : ""} (${x.c})</option>`).join("")}</optgroup>`).join("")}</select></label>`;
}
function insHead() {
  const n = (c) => insBase().filter((i) => c === "all" || i.cat === c).length;
  const nq = (RFD?.items || []).filter((i) => !i.ignored).length;
  const cats = Object.entries(IND?.cats || { quality: "품질/리팩토링" }).filter(([c]) => c !== "quality" && n(c));
  const db = INS.db, age = db?.age_days ?? null;
  const dbChip = !IND ? "" : IN_APP && RF_PATH ? `<button class="btn sm ins-db${!db || age > 30 ? " warn" : ""}" data-insdb>${icon(db ? "clock" : "warn")}${db ? `취약점 DB ${esc(db.date)}${age > 30 ? ` · ${age}일 지남` : ""}` : "취약점 DB 없음"}</button>`
    : `<span class="chip">${db ? `취약점 DB ${esc(db.date)}` : "취약점 DB 없음"}</span>`;
  return `<div class="head"><div><h1>Inspection</h1><p><b>자체 점검 결과</b></p></div>
      <div class="ins-hx">${dbChip}${IND ? `<button class="btn sm" data-insexp aria-haspopup="menu">${icon("down")}내보내기</button>` : ""}</div></div>
    ${IND ? insStrip() : ""}
    <div class="ins-tabs seg" role="tablist" aria-label="카테고리">${IND ? `<button role="tab" aria-selected="${INS.cat === "all"}" aria-pressed="${INS.cat === "all"}" data-inscat="all">전체 <span class="num muted">${n("all")}</span></button>` : ""}
      ${cats.map(([c, l]) => `<button role="tab" aria-selected="${INS.cat === c}" aria-pressed="${INS.cat === c}" data-inscat="${c}">${esc(l)} <span class="num muted">${n(c)}</span></button>`).join("")}
      <button role="tab" aria-selected="${INS.cat === "quality"}" aria-pressed="${INS.cat === "quality"}" data-inscat="quality">품질/리팩토링 <span class="num muted">${nq}</span></button></div>`;
}

function renderInspection() {
  if (INS.cat === "quality" || !IND) return renderRefactor();
  if (INS.cat === "std") return renderStd();
  const v = $("#v-refactor"), shown = insShown();
  if (!shown.some((i) => i.key === INS.sel)) INS.sel = shown[0]?.key || null;
  const cur = insAll().find((i) => i.key === INS.sel);
  if (cur?.rf) RF.sel = cur.key;  // the Refactoring detail (patch, copy, origin) reads RF.sel
  const sideN = (IND.items || []).filter((i) => i.side && (INS.showIgn || !i.ignored)).length, ignN = insAll().filter((i) => i.ignored).length;
  const row = (it) => { const l = RF.issues[it.key], on = INS.chk.has(it.key);
    return `<div class="rf-it ins-it${it.key === INS.sel ? " on" : ""}${it.ignored ? " ign" : ""}${on ? " chk" : ""}" data-ins="${esc(it.key)}" tabindex="0" role="button" aria-pressed="${it.key === INS.sel}">
    <input type="checkbox" class="ins-cb" data-inschk="${esc(it.key)}" ${on ? "checked" : ""} aria-label="${esc(insTitle(it))} ${esc(insLoc(it))} 선택">${insSev(it.severity)}
    <span class="t">${esc(insTitle(it))}</span><span class="lc">${esc(rfShort(it.file))}${it.line ? ":" + it.line : ""}</span>
    <span class="w">${it.rf ? `<span class="ins-kind ${it.rf.group}">${RF_GRP[it.rf.group]}</span>` : ""}${esc(it.why)}${it.ignored ? (it.rf ? " · 숨김" : " · 제외") : ""}${it.side ? " · 테스트·스크립트" : ""}${l ? ` · <span class="ins-isn">#${l.number}</span>` : ""}</span>
    <span class="ins-tags">${insTagBtns(it.rule, 4)}</span></div>`; };
  const tri = (xs) => { const c = xs.filter((i) => INS.chk.has(i.key)).length; return c === 0 ? "none" : c === xs.length ? "all" : "some"; };
  const grp = (s) => { const xs = shown.filter((i) => i.severity === s); if (!xs.length) return "";
    const st = tri(xs);
    return `<div class="rf-grp ins-grp"><label class="ins-all"><input type="checkbox" class="ins-cb" data-inschkall="${s}" data-tri="${st}" ${st === "all" ? "checked" : ""}>${INS_SEV[s]} <span class="n num">${xs.length}</span><span class="ins-all-t">${st === "all" ? "모두 선택됨" : "전체 선택"}</span></label></div>${xs.map(row).join("")}`; };
  const sel = [...INS.chk].filter((k) => insAll().some((i) => i.key === k)), stAll = tri(shown);
  v.innerHTML = `${insHead()}
    <div class="rf-bar ins-bar"><div class="seg sm" role="group" aria-label="심각도">${[["all", "전체"], ["high", "높음"], ["medium", "중간"], ["low", "낮음"]].map(([s, l]) =>
      `<button aria-pressed="${INS.sev === s}" data-inssev="${s}">${l}</button>`).join("")}</div>
      <label class="ins-q">${icon("search")}<input id="insQ" autocorrect="off" autocapitalize="off" spellcheck="false" type="search" placeholder="파일·규칙·CWE-89·KISA 1-1 검색" value="${esc(INS.q)}" autocomplete="off"></label>
      ${insTagSelect()}
      <button class="btn sm rf-help" data-rfhelp aria-haspopup="dialog">${icon("info")}판단 기준</button><span class="sp"></span>
      ${sideN ? `<label class="rf-tog"><input type="checkbox" id="insSide" ${INS.side ? "checked" : ""}> 테스트·스크립트 ${sideN}건</label>` : ""}
      ${ignN ? `<label class="rf-tog"><input type="checkbox" id="insIgn" ${INS.showIgn ? "checked" : ""}> 제외 ${ignN}건 보기</label>` : ""}</div>
    <div class="rf-body">
      <div class="panel"><div class="panel-h">${icon("audit")}<h2>점검 결과</h2><span class="chip">${shown.length}</span>${INS.tag ? `<button class="chip ins-tagon" data-instagclr title="기준 항목 거르기 해제">${esc(INS.tag.split(":").slice(1).join(":"))} ${icon("x")}</button>` : ""}</div>
        ${shown.length ? `<div class="ins-selbar${sel.length ? " on" : ""}" role="region" aria-label="선택">
          <label class="ins-all"><input type="checkbox" class="ins-cb" data-inschkall="*" data-tri="${stAll}" ${stAll === "all" ? "checked" : ""}>전체 선택 <span class="num muted">${shown.length}</span></label>
          <span class="ins-seln" aria-live="polite">${sel.length ? `<b class="num">${sel.length}</b>건 선택됨` : "항목을 체크하세요"}</span>
          ${sel.length ? `<button class="btn sm ghost" data-insclear>선택 해제</button>` : ""}<span class="sp"></span>
          ${IN_APP && RF_PATH ? `<button class="btn btn-primary sm" data-insbulk ${sel.length ? "" : "disabled"} title="등록 전에 미리보기에서 제목·본문을 확인하고 고칠 수 있습니다">${icon("gh")}선택한 ${sel.length}건 Issue 등록…</button>` : ""}</div>` : ""}
        <div class="rf-list">${shown.length ? ["high", "medium", "low"].map(grp).join("")
          : `<div class="empty">${icon("check")}${insAll().length ? "조건에 맞는 항목이 없습니다." : "규칙에 걸린 항목이 없습니다."}</div>`}</div>
        <details class="rf-foot ins-nc"><summary>${icon("info")}<span><b>검사하지 않은 것</b> — 0건이 “안전”을 뜻하지 않습니다.</span></summary>
          <ul>${(IND.not_checked || []).map((x) => `<li>${esc(x)}</li>`).join("")}</ul><p>파일 ${IND.stats?.files ?? 0}개 · ${IND.stats?.seconds ?? 0}초</p></details></div>
      <div class="panel rf-dp ins-dp">${insDetail(cur)}</div>
    </div>`;
  v.querySelectorAll('[data-tri="some"]').forEach((c) => { c.indeterminate = true; });
}
function insRedraw() { const dp = $(".ins-dp"); if (!dp) return renderInspection(); const y = dp.querySelector(".rf-d")?.scrollTop || 0; dp.innerHTML = insDetail(insAll().find((i) => i.key === INS.sel)); const d = dp.querySelector(".rf-d"); if (d) d.scrollTop = y; }

function insDetail(it) {
  if (!it) return `<div class="empty">${icon("check")}선택할 항목이 없습니다.</div>`;
  if (it.rf) return rfDetail(it.rf, `${insSev(it.severity)}<span class="chip">${esc(IND.cats.quality || "품질/리팩토링")}</span>`);
  const m = insRule(it.rule), l = RF.issues[it.key];
  const where = it.file ? `<button class="loc" data-copy="${esc(insLoc(it))}" title="Copy path">${esc(insLoc(it))}</button>${it.file.endsWith(".py") || it.code ? codeBtn(it.file, it.line) : ""}` : "";
  const ev = [["규칙", `${esc(m.title)} <span class="muted">${esc(it.rule)}</span>`], ["위치", where], ...(it.evidence || []).map((e, i) => [i ? "" : "근거", esc(e)])];
  const code = it.code?.lines?.length ? `<div class="rf-box"><div class="rf-cap">${icon("file")}${esc(it.file)}<span class="sp"></span>${it.code.start}–${it.code.start + it.code.lines.length - 1}</div>
    <div class="rf-code">${it.code.lines.map((s, i) => `<div class="ln${it.code.start + i === it.line ? " hl" : ""}"><span><b>${it.code.start + i}</b>${esc(s) || " "}</span></div>`).join("")}</div></div>` : "";
  const ig = it.ignored;
  const ex = INS.ex === it.key ? `<div class="ins-ex"><label for="insWhy">제외 사유 <span class="muted">(필수 · 진단원에게 그대로 제출됩니다)</span></label>
      <textarea id="insWhy" rows="3" placeholder="예: 관리자 전용 내부 스크립트라 사용자 입력이 들어오지 않음"></textarea>
      <div class="rf-acts"><button class="btn btn-primary sm" data-insexsave>제외하기</button><button class="btn sm" data-insexno>취소</button>
      <span class="muted hint-sm">레포의 <span class="mono">${esc(IND.ignore_file)}</span> 에 키·사유·작성자·날짜를 저장합니다</span></div></div>` : "";
  const hide = IN_APP && RF_PATH ? (ig ? `<button class="btn" data-insun="${esc(it.key)}">${icon("read")}제외 취소</button>` : `<button class="btn" data-insex="${esc(it.key)}">${icon("x")}제외</button>`)
    : `<span class="rf-hint">제외하려면 레포의 <span class="mono">${esc(IND.ignore_file)}</span> 에 <button class="loc" data-copy="${esc(it.key)}">${esc(it.key)}</button> 와 사유를 넣고 다시 빌드하세요.</span>`;
  const iss = !IN_APP || !RF_PATH ? "" : l ? `<button class="btn" data-rfiopen="${esc(l.url)}">${icon("gh")}Issue #${l.number} 보기</button>`
    : `<button class="btn" data-insone="${esc(it.key)}" title="제목·본문을 미리 보고 고친 뒤 등록합니다">${icon("gh")}이 항목 Issue 등록…</button>`;
  return `<div class="panel-h">${insSev(it.severity)}<span class="chip">${esc(IND.cats[it.cat])}</span><h2 class="rf-tt">${esc(m.title)}</h2>
      <span class="muted hint-sm rf-rn">${esc(insLoc(it))}<button class="rf-q" data-rfhelp="${esc(it.rule)}" aria-label="${esc(m.title)} 판단 기준" title="판단 기준">?</button></span></div>
    <div class="rf-d">
      <p class="rf-say">${esc(it.why)}</p>
      <div class="ins-dtags"><span class="ins-dtags-h">기준 항목</span>${insTagBtns(it.rule)}</div>
      ${ig ? `<div class="rf-why ins-ig">${icon("x")}<span><b>제외됨</b> ${esc(ig.reason)}${ig.by || ig.at ? ` <span class="muted">— ${esc(ig.by)} ${esc(ig.at)}</span>` : ""}</span></div>` : ""}
      <div><h3>근거</h3><div class="rf-box"><table class="rf-ev">${ev.map(([k, val]) => `<tr><td>${k}</td><td>${val}</td></tr>`).join("")}</table></div></div>
      ${code ? `<div><h3>코드</h3>${code}</div>` : ""}
      <div class="rf-why">${icon("info")}<span><b>고치는 법</b> ${esc(m.text?.[3] || "")}</span></div>
      ${ex}<div class="rf-acts">${iss}${INS.ex === it.key ? "" : hide}</div>
    </div>`;
}

/* ---------- clicks: tabs, filters, selection, exclude ---------- */
document.addEventListener("click", async (e) => {
  if (S.tab !== "refactor") return;
  const q = (s) => e.target.closest(s);
  if (q("[data-instag]")) { e.preventDefault(); e.stopPropagation(); const b = q("[data-instag]"); rfHelp(b.dataset.instag, b.dataset.std); return; }
  if (q("[data-inscov]")) { INS.cat = "std"; INS.cov = q("[data-inscov]").dataset.inscov; renderInspection(); $(`#cov-${INS.cov}`)?.scrollIntoView({ block: "start" }); return; }
  if (q("[data-inscat]")) { INS.cat = q("[data-inscat]").dataset.inscat; renderInspection(); return; }
  if (!IND) return;
  if (q("[data-instagclr]")) { INS.tag = ""; renderInspection(); return; }
  if (q("[data-inssev]")) { INS.sev = q("[data-inssev]").dataset.inssev; renderInspection(); return; }
  if (q("[data-inschkall]")) { const s = q("[data-inschkall]"), all = s.dataset.inschkall === "*", xs = insShown().filter((i) => all || i.severity === s.dataset.inschkall);
    const on = s.dataset.tri !== "all"; xs.forEach((i) => on ? INS.chk.add(i.key) : INS.chk.delete(i.key)); renderInspection(); return; }
  if (q("[data-inschk]")) { const c = q("[data-inschk]"); c.checked ? INS.chk.add(c.dataset.inschk) : INS.chk.delete(c.dataset.inschk); renderInspection(); $(`[data-inschk="${CSS.escape(c.dataset.inschk)}"]`)?.focus(); return; }
  if (q("[data-insclear]")) { INS.chk.clear(); renderInspection(); return; }
  if (q("[data-ins]") && !q(".loc, .code-btn, .ins-tag")) { INS.sel = q("[data-ins]").dataset.ins; INS.ex = null; renderInspection(); return; }
  if (q("[data-insbulk]")) { const xs = insAll().filter((i) => INS.chk.has(i.key)); if (xs.length) insIssue(xs); return; }
  if (q("[data-insone]")) { insIssue(IND.items.filter((i) => i.key === q("[data-insone]").dataset.insone)); return; }
  if (q("[data-insex]")) { INS.ex = q("[data-insex]").dataset.insex; insRedraw(); $("#insWhy")?.focus(); return; }
  if (q("[data-insexno]")) { INS.ex = null; insRedraw(); return; }
  if (q("[data-insexsave]")) { const r = $("#insWhy").value.trim(); if (!r) { toast("제외 사유를 입력하세요"); $("#insWhy").focus(); return; } insIgnore(INS.ex, true, r); return; }
  if (q("[data-insun]")) { insIgnore(q("[data-insun]").dataset.insun, false, ""); return; }
  if (q("[data-insexp]")) { insExpMenu(q("[data-insexp]")); return; }
  if (q("[data-insdb]")) { insDb(); return; }
});
document.addEventListener("keydown", (e) => {
  if (S.tab !== "refactor" || !IND || e.target.matches?.("input, textarea")) return;
  const r = e.target.closest?.("[data-ins]");
  if (r && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); INS.sel = r.dataset.ins; renderInspection(); $(`[data-ins="${CSS.escape(INS.sel)}"]`)?.focus(); }
});
document.addEventListener("input", (e) => { if (e.target.id === "insQ") { INS.q = e.target.value; const p = e.target.selectionStart; renderInspection(); const x = $("#insQ"); x.focus(); x.setSelectionRange(p, p); } });
document.addEventListener("change", (e) => {
  if (e.target.id === "insSide") { INS.side = e.target.checked; renderInspection(); }
  if (e.target.id === "insIgn") { INS.showIgn = e.target.checked; renderInspection(); }
  if (e.target.id === "insTag") { INS.tag = e.target.value; renderInspection(); $("#insTag")?.focus(); }
});
async function insIgnore(key, on, reason) {
  const it = IND.items.find((i) => i.key === key); if (!it) return;
  try {
    const r = await (await fetch("/api/inspection/ignore", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ path: RF_PATH, key, on, reason }) })).json();
    if (r.error) throw new Error(r.error);
    if (on) it.ignored = r.ignore[key]; else delete it.ignored;
    INS.ex = null; INS.chk.delete(key);
    toast(on ? `제외했습니다 · ${IND.ignore_file} 에 저장` : "다시 표시합니다");
    renderInspection();
  } catch (err) { toast(`저장하지 못했습니다: ${err.message}`); }
}
// the repo's ignore file wins over the saved map; the DB header is the app's current one
if (IN_APP && RF_PATH && IND) fetch(`/api/inspection/ignore?path=${encodeURIComponent(RF_PATH)}`).then((r) => r.json()).then((j) => {
  if (!j.ignore) return;
  IND.items.forEach((i) => { if (j.ignore[i.key]) i.ignored = j.ignore[i.key]; else delete i.ignored; });
  if (j.db) INS.db = { ...j.db, age_days: Math.floor((Date.now() - Date.parse(j.db.date)) / 864e5) };
  else INS.db = null;
  window.lgsNotifyRefresh?.();
  if (S.tab === "refactor" && INS.cat !== "quality") renderInspection();
}).catch(() => {});

/* ---------- 내보내기: HTML 보고서 · CSV · Markdown (the app writes to Downloads) ---------- */
function insExpMenu(btn) {
  let m = $("#insExp");
  if (m) { m.remove(); return; }
  btn.insertAdjacentHTML("afterend", `<div class="ins-menu" id="insExp" role="menu">
    ${IN_APP && RF_PATH ? [["html", "HTML 보고서", "보안성 검토 제출용 · 적용 기준 표지·대응표·제외 사유 포함"], ["csv", "CSV", "엑셀에서 열기"], ["md", "Markdown 체크리스트", "Issue·위키에 붙여 넣기"], ["sarif", "SARIF 2.1.0", "GitHub code scanning · SonarQube 로 가져가기"]].map(([f, t, s]) =>
      `<button role="menuitem" data-insfmt="${f}"><b>${t}</b><span>${s}</span></button>`).join("")
      : `<p>앱에서 열면 파일로 저장합니다. 터미널: <span class="mono">langgraph-swagger inspect --html report.html --sarif report.sarif</span></p>`}
    <label class="rf-tog"><input type="checkbox" id="insExpSide" ${INS.side ? "checked" : ""}> 테스트·스크립트 포함</label></div>`);
  $("#insExp button")?.focus();
}
document.addEventListener("click", async (e) => {
  const f = e.target.closest("[data-insfmt]");
  if (!f) { if (!e.target.closest("#insExp, [data-insexp]")) $("#insExp")?.remove(); return; }
  const side = $("#insExpSide")?.checked; $("#insExp")?.remove();
  try {
    const r = await (await fetch("/api/inspection/export", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path: RF_PATH, fmt: f.dataset.insfmt, data: IND, refactor: RFD, side, git: M.meta.git || "" }) })).json();
    if (r.error) throw new Error(r.error);
    toast(`다운로드 폴더에 저장했습니다 · ${r.file.split(/[\\/]/).pop()}`);
  } catch (err) { toast(`내보내지 못했습니다: ${err.message}`); }
});

/* ---------- 취약점 DB: the OSV PyPI all.zip, brought in as a file (closed network) ---------- */
function insShell(id) {
  let s = $("#" + id);
  if (!s) { document.body.insertAdjacentHTML("beforeend", `<div class="scrim ins-scrim" id="${id}" aria-hidden="true"></div>`); s = $("#" + id); }
  rfhBack = document.activeElement; s.classList.add("on"); s.setAttribute("aria-hidden", "false");
  return s;
}
function insClose(id) { const s = $("#" + id); if (!s?.classList.contains("on")) return; s.classList.remove("on"); s.setAttribute("aria-hidden", "true"); rfhBack?.focus?.(); }
function insDb(msg = "") {
  const s = insShell("insDlg"), db = INS.db;
  s.innerHTML = `<div class="modal ins-dbm" role="dialog" aria-modal="true" aria-labelledby="insDbT"><div class="modal-h">${icon("lock")}<h2 id="insDbT">취약점 DB (오픈소스 점검)</h2>
      <button class="icon-btn" style="margin-left:auto" data-insclose aria-label="닫기">${icon("x")}</button></div>
    <div class="modal-b">
      <p class="rfi-why">${icon(db ? "check" : "warn")}<span>${db ? `<b>${esc(db.date)}</b> 기준 · 취약점 ${Number(db.records || 0).toLocaleString()}건 · ${esc(db.source || "")} (가져온 날 ${esc(db.imported || "")})${db.age_days > 30 ? ` · <b>${db.age_days}일 지났습니다</b>` : ""}` : "가져온 DB 가 없어 오픈소스 취약점은 검사하지 않았습니다. 나머지 카테고리는 그대로 점검합니다."}</span></p>
      <ol class="ins-steps"><li>인터넷이 되는 PC 에서 <span class="mono">https://osv-vulnerabilities.storage.googleapis.com/PyPI/all.zip</span> 을 받습니다(약 40MB, 매일 갱신).</li>
        <li>USB·내부 공유로 이 PC 에 옮깁니다.</li><li>아래에서 파일을 고르거나 경로를 넣고 가져온 뒤, 다시 분석합니다.</li></ol>
      <label for="insDbPath">all.zip 경로</label><div class="ins-dbrow"><input id="insDbPath" placeholder="${IS_MAC ? "~/Downloads/all.zip" : "C:\\Users\\me\\Downloads\\all.zip"}" autocomplete="off">
        ${IS_MAC ? `<button class="btn sm" data-insdbpick>파일 선택</button>` : ""}</div>
      ${msg ? `<p class="rfi-why">${msg}</p>` : ""}</div>
    <div class="modal-f"><button class="btn" data-insclose>닫기</button><button class="btn btn-primary" data-insdbgo>가져오기</button></div></div>`;
  s.querySelector("#insDbPath").focus();
}
async function insDbImport(body) {
  const go = $("[data-insdbgo]"); if (go) { go.disabled = true; go.textContent = "가져오는 중…"; }
  try {
    const r = await (await fetch("/api/osv/import", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ path: RF_PATH, ...body }) })).json();
    if (r.cancelled) { insDb(); return; }
    if (r.error) throw new Error(r.error);
    INS.db = { ...r.db, age_days: Math.floor((Date.now() - Date.parse(r.db.date)) / 864e5) };
    insDb(`${icon("check")}<span>가져왔습니다(${esc(r.db.date)}, ${Number(r.db.records).toLocaleString()}건). <button class="btn btn-primary sm" data-insrebuild>다시 분석</button> 하면 오픈소스 결과가 반영됩니다.</span>`);
  } catch (err) { insDb(`${icon("warn")}<span>${esc(err.message)}</span>`); }
}
document.addEventListener("click", (e) => {
  const q = (s) => e.target.closest(s);
  if (!q("#insDlg")) return;
  if (q("[data-insclose]") || e.target.id === "insDlg") { insClose("insDlg"); return; }
  if (q("[data-insdbpick]")) { insDbImport({ pick: true }); return; }
  if (q("[data-insdbgo]")) { const p = $("#insDbPath").value.trim(); if (!p) { toast("all.zip 경로를 입력하세요"); return; } insDbImport({ file: p }); return; }
  if (q("[data-insrebuild]")) { fetch("/api/build", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ path: RF_PATH }) }); insClose("insDlg"); toast("다시 분석합니다"); }
});

/* ---------- GitHub Issue: nothing is filed until the user picked the items, saw the drafts and pressed the
   final button. One finding = the editable preview (title / body), as in Refactoring. Several = one issue
   each (every draft can be opened and edited) or one summary checklist; duplicates skipped, failures kept. ---------- */
const BI = { items: [], plan: null, mode: "each", st: {}, run: false, stop: false, open: new Set(), dupOk: false };
const insPick = (i) => ({ key: i.key, rule: i.rule, severity: i.severity, file: i.file, line: i.line, why: i.why, evidence: i.evidence, code: i.code,
  ...(i.rf ? { group: i.rf.group, title: i.rf.title, target: i.rf.target, fix: i.rf.fix, before: RF_BEFORE[i.rule] || "" } : {}) });
async function insIssue(items) {
  if (!items.length) return;
  const s = insShell("insIssue");
  Object.assign(BI, { items, plan: null, mode: items.length > 30 ? "summary" : "each", st: {}, run: false, stop: false, open: new Set(), dupOk: false });
  s.innerHTML = `<div class="modal rfi ins-bi" role="dialog" aria-modal="true" aria-labelledby="biT"><div class="modal-h">${icon("gh")}<h2 id="biT">GitHub Issue 등록 미리보기</h2>
    <button class="icon-btn" style="margin-left:auto" data-biclose aria-label="닫기">${icon("x")}</button></div><div class="modal-b"><p class="muted">초안을 만들고 이미 등록된 Issue 를 찾는 중…</p></div></div>`;
  s.querySelector("[data-biclose]").focus();
  try {
    const p = await (await fetch("/api/inspection/issue", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path: RF_PATH, action: "plan", items: items.map(insPick), git: M.meta.git || "" }) })).json();
    if (p.error) throw new Error(p.error);
    BI.plan = p;
    Object.entries(p.dups || {}).forEach(([k, v]) => { RF.issues[k] = v; BI.st[k] = { s: "dup", link: v }; });
    if (p.mode !== "api" && items.length > 1) BI.mode = "summary";
    biDraw();
  } catch (err) { s.querySelector(".modal-b").innerHTML = `<p class="callout bad">${icon("warn")}초안을 만들지 못했습니다: ${esc(err.message)}</p>`; }
}
const BI_ST = { wait: ["등록 전", ""], go: ["만드는 중…", "go"], ok: ["만듦", "ok"], dup: ["이미 있음 · 건너뜀", "dup"], bad: ["실패", "bad"] };
const biDraft = (key) => BI.plan.drafts.find((x) => x.key === key);
// keep what the user typed in a draft across redraws
function biKeep() {
  $("#insIssue")?.querySelectorAll("[data-bit]").forEach((x) => { const d = biDraft(x.dataset.bit); if (d) d.title = x.value; });
  $("#insIssue")?.querySelectorAll("[data-bib]").forEach((x) => { const d = biDraft(x.dataset.bib); if (d) d.body = x.value; });
  if ($("#biTitle")) { BI.plan.summary.title = $("#biTitle").value; BI.plan.summary.body = $("#biBody").value; }
}
function biOne() {  // one finding: the Refactoring dialog (editable preview → 등록)
  const p = BI.plan, it = BI.items[0], d = biDraft(it.key), st = BI.st[it.key] || {}, dup = st.s === "dup" && !BI.dupOk ? st.link : null;
  const m = $("#insIssue .modal");
  m.innerHTML = `<div class="modal-h">${icon("gh")}<h2 id="biT">${p.mode === "copy" ? "Issue 내용" : "GitHub Issue 등록 미리보기"}</h2>${p.repo ? `<span class="chip mono">${esc(p.repo)}</span>` : ""}
      <button class="icon-btn" style="margin-left:auto" data-biclose aria-label="닫기">${icon("x")}</button></div>
    <div class="modal-b">${dup ? `<div class="rfi-dup" role="status">${icon("warn")}<div><b>이 항목의 열린 Issue 가 이미 있습니다</b>
        <a href="${esc(dup.url)}" data-rfiopen="${esc(dup.url)}">#${dup.number} ${esc(dup.title || "")}</a>
        <div class="rfi-dupa"><button class="btn btn-primary sm" data-rfiopen="${esc(dup.url)}">기존 Issue 열기</button><button class="btn sm" data-bidupok>그래도 새로 만들기</button></div></div></div>` : ""}
      ${p.why ? `<p class="rfi-why">${icon("info")}<span>${esc(p.why)}</span></p>` : ""}${p.dup_error ? `<p class="rfi-why">${icon("warn")}<span>중복 확인을 하지 못했습니다: ${esc(p.dup_error)}</span></p>` : ""}
      <p class="bi-what">${insSev(it.severity)}<b>${esc(insTitle(it))}</b><span class="mono muted">${esc(insLoc(it))}</span></p>
      <label for="biT1">제목</label><input id="biT1" data-bit="${esc(it.key)}" value="${esc(d.title)}" autocomplete="off">
      <label for="biB1">본문 <span class="muted">(Markdown)</span></label><textarea id="biB1" data-bib="${esc(it.key)}" spellcheck="false" rows="16">${esc(d.body)}</textarea>
      <p class="rfi-note">비밀 값으로 보이는 값은 가린 상태입니다. ${p.mode === "api" ? `<b>Issue 등록</b> 을 눌러야 만들어집니다. 라벨 <span class="mono">lgs:inspection</span>·<span class="mono">severity:*</span> 을 붙입니다(권한이 없으면 생략). ` : ""}본문 끝에 중복 확인용 숨은 표시가 붙습니다.</p></div>
    <div class="modal-f"><button class="btn" data-bicopy style="margin-right:auto">${icon("copy")}내용 복사</button><button class="btn" data-biclose>취소</button>
      ${p.mode === "api" ? (dup ? "" : `<button class="btn btn-primary" data-bigo>${icon("gh")}Issue 등록</button>`) : p.mode === "url" ? `<button class="btn btn-primary" data-biurl>${icon("ext")}브라우저에서 열기</button>` : ""}</div>`;
  (m.querySelector(dup ? ".rfi-dup .btn-primary" : "#biT1")).focus();
}
function biDraw() {
  if (!BI.plan) return;
  biKeep();
  if (BI.items.length === 1) return biOne();
  const p = BI.plan, m = $("#insIssue .modal"), n = BI.items.length, todo = BI.items.filter((i) => BI.st[i.key]?.s !== "dup" && BI.st[i.key]?.s !== "ok");
  const cnt = (k) => Object.values(BI.st).filter((x) => x.s === k).length, done = cnt("ok"), bad = cnt("bad"), dupN = cnt("dup");
  const each = BI.mode === "each", started = Object.values(BI.st).some((x) => x.s === "ok" || x.s === "bad" || x.s === "go");
  const rows = BI.items.map((it) => { const st = BI.st[it.key] || { s: "wait" }, [t, c] = BI_ST[st.s], d = biDraft(it.key), op = BI.open.has(it.key), edit = !started && st.s !== "dup";
    return `<tr class="${op ? "open" : ""}"><td><button class="bi-x" data-biopen="${esc(it.key)}" aria-expanded="${op}" aria-label="${esc(insLoc(it))} 초안 ${op ? "접기" : "펼치기"}">${icon("chev")}</button></td>
      <td>${insSev(it.severity)}</td><td><b class="bi-tt">${esc(d.title)}</b><span class="mono muted">${esc(insLoc(it))}</span></td>
      <td class="bi-st ${c}">${st.link ? `<a href="${esc(st.link.url)}" data-rfiopen="${esc(st.link.url)}">#${st.link.number}</a> ` : ""}${t}${st.err ? `<span class="muted"> · ${esc(st.err)}</span>` : ""}</td></tr>
      ${op ? `<tr class="bi-ed"><td></td><td colspan="3"><label>제목<input data-bit="${esc(it.key)}" value="${esc(d.title)}" ${edit ? "" : "readonly"} autocomplete="off"></label>
        <label><span>본문 <span class="muted">(Markdown)</span></span><textarea data-bib="${esc(it.key)}" rows="10" spellcheck="false" ${edit ? "" : "readonly"}>${esc(d.body)}</textarea></label></td></tr>` : ""}`; }).join("");
  const sum = p.summary;
  const primary = p.mode === "api" ? (BI.run ? `<button class="btn" data-bistop>멈추기</button>` : bad && started ? `<button class="btn btn-primary" data-bigo>${icon("redo")}실패한 ${bad}건 다시</button>`
      : `<button class="btn btn-primary" data-bigo ${todo.length && !(each ? false : started) ? "" : "disabled"}>${icon("gh")}${each ? (todo.length ? `${todo.length}건 등록` : "모두 등록됨") : `요약 1건 등록 (${n}건 체크리스트)`}</button>`)
    : p.mode === "url" ? `<button class="btn btn-primary" data-biurl ${each ? "disabled" : ""}>${icon("ext")}브라우저에서 열기</button>` : "";
  m.innerHTML = `<div class="modal-h">${icon("gh")}<h2 id="biT">GitHub Issue 등록 미리보기 · ${n}건</h2>${p.repo ? `<span class="chip mono">${esc(p.repo)}</span>` : ""}
      <button class="icon-btn" style="margin-left:auto" data-biclose aria-label="닫기">${icon("x")}</button></div>
    <div class="modal-b">${p.why ? `<p class="rfi-why">${icon("info")}<span>${esc(p.why)}${p.mode === "url" ? " 여러 건은 요약 1건으로 엽니다." : ""}</span></p>` : ""}
      ${p.dup_error ? `<p class="rfi-why">${icon("warn")}<span>중복 확인을 하지 못했습니다: ${esc(p.dup_error)}</span></p>` : ""}
      <div class="seg bi-mode" role="radiogroup" aria-label="등록 방식"><button role="radio" aria-checked="${each}" aria-pressed="${each}" data-bimode="each" ${p.mode !== "api" || started ? "disabled" : ""}>항목마다 1개 <span class="num muted">${n}</span></button>
        <button role="radio" aria-checked="${!each}" aria-pressed="${!each}" data-bimode="summary" ${started ? "disabled" : ""}>요약 1개 (체크리스트)</button></div>
      ${n > 30 && each ? `<p class="rfi-why">${icon("warn")}<span>30건이 넘습니다. GitHub 보조 제한(분당 생성 수)에 걸릴 수 있어 요약 1건을 권장합니다.</span></p>` : ""}
      ${each ? `<p class="bi-hint">${icon("info")}<span>행을 펼치면 Issue 초안(제목·본문)을 보고 고칠 수 있습니다. 아래 <b>${todo.length}건 등록</b> 을 눌러야 만들어집니다${dupN ? ` · 이미 있는 ${dupN}건은 건너뜁니다` : ""}.</span>
          ${started ? "" : `<button class="btn sm ghost" data-biall>${BI.open.size === n ? "모두 접기" : "모두 펼치기"}</button>`}</p>
        <div class="bi-tbl"><table><thead><tr><th></th><th>심각도</th><th>Issue 제목 · 위치</th><th>상태</th></tr></thead><tbody>${rows}</tbody></table></div>
        ${started ? `<div class="bi-prog" role="status"><span style="width:${Math.round(100 * (done + dupN) / n)}%"></span></div><p class="rfi-note">만듦 ${done} · 건너뜀 ${dupN} · 실패 ${bad} / ${n}건${BI.run ? " · 항목 사이 1초씩 쉽니다" : ""}</p>` : ""}`
        : `<label for="biTitle">제목</label><input id="biTitle" value="${esc(sum.title)}" autocomplete="off"><label for="biBody">본문 <span class="muted">(Markdown)</span></label><textarea id="biBody" spellcheck="false" rows="12">${esc(sum.body)}</textarea>
        ${dupN ? `<p class="rfi-why">${icon("info")}<span>이미 Issue 가 있는 ${dupN}건도 체크리스트에 들어 있습니다. 필요 없으면 본문에서 지우세요.</span></p>` : ""}`}
      <p class="rfi-note">비밀 값으로 보이는 값은 가린 상태입니다. ${p.mode === "api" ? `라벨 <span class="mono">lgs:inspection</span>·<span class="mono">severity:*</span> 을 붙입니다(권한이 없으면 생략). ` : ""}본문 끝에 항목마다 중복 확인용 숨은 표시가 붙어 다음 등록 때 건너뜁니다.</p></div>
    <div class="modal-f"><button class="btn" data-bicopy style="margin-right:auto">${icon("copy")}Markdown 복사</button>${IN_APP ? `<button class="btn" data-bicsv>CSV 저장</button>` : ""}<button class="btn" data-biclose>${started && !BI.run ? "닫기" : "취소"}</button>${primary}</div>`;
}
async function biRun() {
  biKeep();
  const p = BI.plan, post = (b) => fetch("/api/inspection/issue", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ path: RF_PATH, action: "create", ...b }) }).then((r) => r.json());
  BI.run = true; BI.stop = false;
  if (BI.mode === "summary" && BI.items.length > 1) {
    biDraw(); $("[data-bistop]")?.remove();
    try {
      const r = await post({ keys: BI.items.map((i) => i.key), title: p.summary.title, body: p.summary.body, severity: "" });
      if (r.error) throw new Error(r.error);
      BI.items.forEach((i) => { RF.issues[i.key] = { number: r.number, url: r.url }; });
      BI.run = false; insClose("insIssue"); INS.chk.clear(); renderInspection();
      toast(`Issue #${r.number} 을 만들었습니다 (${BI.items.length}건 체크리스트)`);
    } catch (err) { BI.run = false; biDraw(); toast(`등록하지 못했습니다: ${err.message}`); }
    return;
  }
  if (BI.items.length === 1) {  // the single preview: one button press, one issue
    const it = BI.items[0], d = biDraft(it.key), go = $("[data-bigo]");
    if (go) { go.disabled = true; go.innerHTML = `${icon("gh")}등록하는 중…`; }
    try {
      const r = await post({ keys: [it.key], title: d.title, body: d.body, severity: it.severity });
      if (r.error) throw new Error(r.error);
      RF.issues[it.key] = { number: r.number, url: r.url }; INS.chk.delete(it.key);
      BI.run = false; insClose("insIssue"); renderInspection();
      toast(`Issue #${r.number} 을 만들었습니다${r.labeled ? "" : " · 라벨 권한이 없어 라벨은 생략했습니다"}`);
    } catch (err) { BI.run = false; toast(`등록하지 못했습니다: ${err.message}`); if (go) { go.disabled = false; go.innerHTML = `${icon("gh")}Issue 등록`; } }
    return;
  }
  BI.open.clear();
  for (const it of BI.items) {
    if (BI.stop || !$("#insIssue")?.classList.contains("on")) break;
    const st = BI.st[it.key];
    if (st?.s === "dup" || st?.s === "ok") continue;
    BI.st[it.key] = { s: "go" }; biDraw();
    const d = biDraft(it.key);
    try {
      const r = await post({ keys: [it.key], title: d.title, body: d.body, severity: it.severity });
      if (r.error) throw new Error(r.error);
      BI.st[it.key] = { s: "ok", link: { number: r.number, url: r.url } }; RF.issues[it.key] = { number: r.number, url: r.url }; INS.chk.delete(it.key);
    } catch (err) { BI.st[it.key] = { s: "bad", err: err.message }; }
    biDraw();
    await new Promise((res) => setTimeout(res, 1100));
  }
  BI.run = false; biDraw(); renderInspection();
  const ok = Object.values(BI.st).filter((x) => x.s === "ok").length, bad = Object.values(BI.st).filter((x) => x.s === "bad").length;
  toast(`Issue ${ok}건 만듦${bad ? ` · 실패 ${bad}건은 다시 보낼 수 있습니다` : ""}`);
}
const biText = () => { biKeep(); const one = BI.items.length === 1 ? biDraft(BI.items[0].key) : null, t = one || BI.plan.summary;
  return `# ${t.title}\n\n${t.body}\n`; };
document.addEventListener("input", (e) => { if (e.target.closest?.("#insIssue") && e.target.matches("[data-bit]")) { const d = biDraft(e.target.dataset.bit); if (d) { d.title = e.target.value; const b = e.target.closest("tr")?.previousElementSibling?.querySelector(".bi-tt"); if (b) b.textContent = d.title; } } });
document.addEventListener("click", (e) => {
  const q = (s) => e.target.closest(s);
  if (!q("#insIssue")) return;
  if (q("[data-rfiopen]")) return;  // refactor_view.js opens it
  if (q("[data-biclose]") || e.target.id === "insIssue") { BI.stop = true; insClose("insIssue"); renderInspection(); return; }
  if (q("[data-bidupok]")) { BI.dupOk = true; delete BI.st[BI.items[0].key]; biDraw(); return; }
  if (q("[data-biopen]")) { const k = q("[data-biopen]").dataset.biopen; biKeep(); BI.open.has(k) ? BI.open.delete(k) : BI.open.add(k); biDraw(); $(`[data-biopen="${CSS.escape(k)}"]`)?.focus(); return; }
  if (q("[data-biall]")) { biKeep(); if (BI.open.size === BI.items.length) BI.open.clear(); else BI.items.forEach((i) => BI.open.add(i.key)); biDraw(); return; }
  if (q("[data-bimode]")) { biKeep(); BI.mode = q("[data-bimode]").dataset.bimode; biDraw(); return; }
  if (q("[data-bistop]")) { BI.stop = true; return; }
  if (q("[data-bigo]")) { if (!BI.run) { BI.items.forEach((i) => { if (BI.st[i.key]?.s === "bad") delete BI.st[i.key]; }); biRun(); } return; }
  if (q("[data-bicopy]")) { const t = biText(), ok = () => toast("Markdown 으로 복사했습니다"); navigator.clipboard?.writeText ? navigator.clipboard.writeText(t).then(ok, () => rfCopyOld(t, ok)) : rfCopyOld(t, ok); return; }
  if (q("[data-bicsv]")) {
    const keys = new Set(BI.items.map((i) => i.key));
    fetch("/api/inspection/export", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ path: RF_PATH, fmt: "csv", side: true, data: { ...IND, items: IND.items.filter((i) => keys.has(i.key)) }, refactor: RFD && { ...RFD, items: RFD.items.filter((i) => keys.has(i.key)) } }) })
      .then((r) => r.json()).then((r) => toast(r.error ? `저장하지 못했습니다: ${r.error}` : `다운로드 폴더에 저장했습니다 · ${r.file.split(/[\\/]/).pop()}`));
    return;
  }
  if (q("[data-biurl]")) {  // GitHub without a connection: the prefilled page (full text on the clipboard)
    const t = biText(), one = BI.items.length === 1 ? biDraft(BI.items[0].key) : BI.plan.summary, u = new URL(BI.plan.url);
    const marks = BI.items.map((i) => `<!-- lgs:inspection ${i.key} -->`).join("\n");
    let body = one.body, cut = false;
    u.searchParams.set("title", one.title);
    for (;;) {  // GitHub refuses new-issue URLs past ~8 KB
      u.searchParams.set("body", `${body}${cut ? "\n\n…(전체 내용은 클립보드에 있습니다)" : ""}\n\n${marks}`);
      if (u.href.length <= 7600 || body.length < 200) break;
      body = body.slice(0, Math.floor(body.length * 0.8)); cut = true;
    }
    navigator.clipboard?.writeText?.(t).catch(() => {});
    window.open(u.href, "_blank", "noopener"); insClose("insIssue"); toast(cut ? "본문이 길어 일부만 채웠습니다. 전체 내용은 복사했습니다" : "브라우저에서 새 Issue 화면을 엽니다");
  }
});
document.addEventListener("keydown", (e) => {
  const open = [$("#insIssue"), $("#insDlg")].find((s) => s?.classList.contains("on"));
  if (!open) return;
  if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); BI.stop = true; insClose(open.id); }
  else if (e.key === "Tab") rfTrap(e, open);
}, true);

/* ---------- 기준 대응표: per standard, items with a rule / statically possible but no rule / not decidable from code ---------- */
function renderStd() {
  const v = $("#v-refactor"), cov = STD?.coverage || [], rs = STD?.ruleset || {}, t = rs.test || {};
  const bar = (c) => `<div class="cov-bar" role="img" aria-label="규칙 연결 ${c.linked} · 규칙 없음 ${c.none} · 판정 불가 ${c.out} / ${c.n}"><span class="a" style="width:${c.linked / c.n * 100}%"></span><span class="b" style="width:${c.none / c.n * 100}%"></span><span class="c" style="width:${c.out / c.n * 100}%"></span></div>`;
  const ruleLinks = (rs_) => rs_.map((r) => `<button class="ins-tag lgs" data-rfhelp="${esc(r)}" title="${esc(insRule(r).title || r)} 판단 기준">LGS-${esc(r)}</button>`).join("");
  const STATE = { linked: ["규칙 연결", "a"], none: ["규칙 없음", "b"], out: ["판정 불가", "c"] };
  const items = (c) => `<table class="cov-t sm cov-items"><thead><tr><th>항목</th><th>제목</th><th>대응</th><th>규칙</th></tr></thead><tbody>${c.items.map((i) =>
    `<tr><td class="mono">${esc(c.key === "kisa" || c.key === "mois" ? `${i.short} · ${i.id}` : i.id)}${i.rank ? ` <span class="muted">#${i.rank}</span>` : ""}</td><td>${esc(i.title)}</td>
      <td><span class="cov-st ${STATE[i.state][1]}">${STATE[i.state][0]}</span>${i.out ? `<span class="muted"> · ${esc(i.out)}</span>` : ""}</td><td>${ruleLinks(i.rules)}</td></tr>`).join("")}</tbody></table>`;
  v.innerHTML = `${insHead()}
    <div class="cov">
      <div class="panel"><div class="panel-h">${icon("audit")}<h2>기준별 대응</h2><span class="muted hint-sm">LGS 자체 규칙 v${esc(rs.version || "")} · 기준표 ${esc(STD?.table || "")}</span><span class="sp"></span>
        <span class="cov-key"><i class="a"></i>규칙 연결 <i class="b"></i>규칙 없음(정적 가능) <i class="c"></i>코드만으로 판정 불가</span></div>
        <div class="cov-list"><div class="cov-hd" aria-hidden="true"><span>기준 · 판</span><span class="num">항목</span><span>대응</span><span class="num">연결</span><span class="num">없음</span><span class="num">판정 불가</span><span>검토</span></div>${cov.map((c) => `<details class="cov-row" id="cov-${esc(c.key)}" ${INS.cov === c.key ? "open" : ""}><summary>
          <span class="cov-nm"><span><span class="cov-chev">${icon("chev")}</span><b>${esc(c.name)}</b> <span class="mono">${esc(c.edition)}</span></span><span class="muted">${esc(c.unit || "")}</span></span>
          <span class="num cov-n">${c.n}</span>${bar(c)}<span class="num cov-a">${c.linked}</span><span class="num">${c.none}</span><span class="num muted">${c.out}</span></summary>
          <div class="cov-in"><p class="cov-lic">${icon("info")}<span>${esc(c.license || "")} <a href="${esc(c.url)}" target="_blank" rel="noopener">원문 ↗</a>${c.top_url ? ` · <a href="${esc(c.top_url)}" target="_blank" rel="noopener">${esc(c.top)} ↗</a>` : ""}</span></p>${items(c)}</div></details>`).join("")}</div>
        <p class="cov-note">${icon("info")}<span>“규칙 연결”은 그 항목에 규칙이 하나 이상 있다는 뜻입니다. 항목의 모든 경우를 찾는다는 뜻은 아닙니다. 숫자는 늘 세 개(연결·없음·판정 불가)를 같이 봅니다. 항목 번호와 제목만 싣고 원문은 링크로 엽니다.</span></p></div>
      <div class="cov-2">
        <div class="panel"><div class="panel-h">${icon("check")}<h2>LGS 자체 규칙 · 규칙 시험</h2><span class="muted hint-sm">v${esc(rs.version || "")} · 점검 ${rs.count || 0}종${rs.quality ? ` + 품질 ${rs.quality}종` : ""}</span></div>
          <p class="cov-cov">${esc(rs.covers || "")}</p>
          ${"hit" in t ? `<div class="cov-nums"><div><b class="num">${t.hit}/${t.expected}</b><span>심은 문제 검출</span></div><div><b class="num">${t.false}/${t.must_not}</b><span>안전 코드 오탐</span></div><div><b class="num">${t.fired}/${t.rules}</b><span>규칙 작동${t.not_fired?.length ? ` · ${esc(t.not_fired.join(", "))} 는 취약점 DB·설치 패키지 필요` : ""}</span></div></div>`
            : `<p class="cov-note">${icon("warn")}<span>규칙 시험을 실행하지 못했습니다${t.error ? `: ${esc(t.error)}` : ""}.</span></p>`}
          <p class="mono cov-cmd">${esc(rs.cmd || "langgraph-swagger inspect --selftest")}</p>
          <p class="cov-note">${icon("info")}<span>우리가 만든 예제 코드라 실제 탐지율이 아닙니다. 앱과 함께 배포되는 예제를 누구나 같은 명령으로 다시 돌려 볼 수 있고, 매 PR 마다 CI 가 같은 숫자를 확인합니다.</span></p></div>
        <div class="panel"><div class="panel-h">${icon("file")}<h2>참고만 하는 기준</h2><span class="muted hint-sm">항목 연결 안 함</span></div>
          <table class="cov-t sm"><tbody>${(STD?.refs || []).map((x) => `<tr><td><b>${esc(x.name)}</b></td><td class="mono">${esc(x.edition)}</td><td class="muted">${esc(x.use)}</td></tr>`).join("")}</tbody></table>
          ${Object.entries(STD?.notes || {}).map(([r, n]) => `<p class="cov-note">${icon("info")}<span><b>LGS-${esc(r)}</b> ${esc(n)}</span></p>`).join("")}</div>
      </div>
    </div>`;
}
document.addEventListener("toggle", (e) => { if (e.target.classList?.contains("cov-row") && e.target.open) INS.cov = e.target.id.slice(4); }, true);
