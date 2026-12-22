/* ---------- Refactoring view + the Map's trace-gap line (model.refactor, model.gaps) ----------
   Candidates proved from the code alone by guarded rules (refactor.py). No run, no AI. */
const RFD = M.refactor || null, GPD = M.gaps || null;
const RF = { seg: "all", sel: null, showIgnored: false, issues: {}, imode: null, split: localStorage.getItem("lgs-diff-split") === "1", shut: new Set(), origin: {} };
const RF_PATH = new URLSearchParams(location.search).get("path") || "";
const rfGroupChip = (it) => it.risk ? `<span class="chip rf-risk">${icon("warn")}위험</span>`
  : it.group === "remove" ? `<span class="chip rf-del">삭제 후보</span>` : `<span class="chip rf-fix">수정 후보</span>`;
const rfShort = (f) => (f || "").split("/").pop();
const RF_GRP = { remove: "삭제 후보", fix: "수정 후보" };
// redraw whichever Inspection tab is on (품질/리팩토링 or the 전체 list that also carries these items)
const rfRender = () => typeof renderInspection === "function" ? renderInspection() : renderRefactor();

function renderRefactor() {
  const v = $("#v-refactor");
  if (!RFD) {
    v.innerHTML = `${insHead()}<div class="empty">${icon("info")}후보를 아직 불러오지 못했습니다. 지도를 다시 그리면 표시됩니다.</div>`;
    return;
  }
  const all = RFD.items.filter(i => RF.showIgnored || !i.ignored);
  const ign = RFD.items.filter(i => i.ignored).length;
  const shown = all.filter(i => RF.seg === "all" || i.group === RF.seg);
  if (!shown.some(i => i.key === RF.sel)) RF.sel = shown[0]?.key || null;
  const n = (g) => all.filter(i => g === "all" || i.group === g).length;
  const row = (it) => `<button class="rf-it${it.key === RF.sel ? " on" : ""}${it.ignored ? " ign" : ""}" data-rf="${esc(it.key)}">${rfGroupChip(it)}
    <span class="t">${esc(it.target)}</span><span class="lc">${esc(rfShort(it.file))}${it.line ? ":" + it.line : ""}</span>
    <span class="w">${esc(it.title)}${it.ignored ? " · 숨김" : ""}</span></button>`;
  const grp = (g, label) => { const xs = shown.filter(i => i.group === g); return xs.length ? `<div class="rf-grp">${label} <span class="n num">${xs.length}</span></div>${xs.map(row).join("")}` : ""; };
  const quiet = RFD.silenced.length ? `<div class="rf-quiet">${icon("info")}<div><b>이 레포에서 판단하지 않은 규칙 ${new Set(RFD.silenced.map(s => s.rule)).size}개</b> — 0건이 "문제 없음"이라는 뜻은 아닙니다.
    <ul>${RFD.silenced.map(s => `<li><span>${esc(s.title)}</span> ${esc(s.why)}</li>`).join("")}</ul></div></div>` : "";
  v.innerHTML = `
    ${insHead()}<p class="ins-sub">품질/리팩토링: 코드만 읽고 확실하게 증명되는 것만 모았습니다. 규칙 ${Object.keys(RFD.rules).length}종, 확실하지 않으면 제외합니다.</p>
    <div class="rf-bar"><div class="seg" role="group" aria-label="후보 묶음">${[["all", "전체"], ["remove", "삭제 후보"], ["fix", "수정 후보"]].map(([id, l]) =>
      `<button aria-pressed="${RF.seg === id}" data-rfseg="${id}">${l} <span class="num muted">${n(id)}</span></button>`).join("")}</div>
      <button class="btn sm rf-help" data-rfhelp aria-haspopup="dialog">${icon("info")}판단 기준</button>
      <span class="sp"></span>${ign ? `<label class="rf-tog"><input type="checkbox" id="rfIgn" ${RF.showIgnored ? "checked" : ""}> 숨긴 항목 ${ign}개 보기</label>` : ""}</div>
    ${quiet}
    <div class="rf-body">
      <div class="panel"><div class="panel-h">${icon("redo")}<h2>후보</h2><span class="chip">${shown.length}</span></div>
        <div class="rf-list">${shown.length ? grp("remove", "삭제 후보") + grp("fix", "수정 후보")
          : `<div class="empty">${icon("check")}${RFD.items.length ? "이 묶음에는 후보가 없습니다." : "규칙에 걸린 후보가 없습니다."}</div>`}</div>
        <div class="rf-foot">${icon("info")}<span>이름을 문자열로 호출하거나(getattr, importlib, 설정 파일) API 가 State 를 통째로 내보내면, 그 규칙은 아무것도 표시하지 않습니다.</span></div></div>
      <div class="panel rf-dp">${rfDetail(RFD.items.find(i => i.key === RF.sel))}</div>
    </div>`;
}

// the suggested change (refactor.py → suggest.py): 삭제 / 제안 patch, or the lines to look at
const RF_FX = {
  remove: ["삭제 패치", "빨간 줄을 삭제합니다. 앞뒤 3줄은 동일하게 보여 줍니다. 적용 후에도 프로젝트가 import 되는지 검증한 규칙으로 만듭니다."],
  suggest: ["제안 패치", "동작은 동일하게 두고 try/except 로 감싸기만 하는 제안입니다. except 안의 처리를 채워서 사용하세요."],
  highlight: ["확인할 위치", ""],
};
function rfFix(it) {
  const fx = it.fix;
  if (!fx) return "";
  const [title, say] = RF_FX[fx.kind] || RF_FX.highlight, patch = fx.kind !== "highlight";
  const add = fx.files.reduce((a, f) => a + f.add, 0), del = fx.files.reduce((a, f) => a + f.del, 0);
  const files = fx.files.map((f) => ({ ...f, hunks: f.hunks || [] }));
  return `<div class="rf-fx" id="rfFx"><div class="rf-fxh"><h3>${fx.kind === "suggest" ? `<span class="chip rf-fix">제안</span>` : ""}${esc(title)}</h3>
      ${patch ? `<span class="num add">+${add}</span><span class="num del">−${del}</span>` : ""}<span class="muted hint-sm">파일 ${fx.files.length}</span><span class="sp"></span>
      ${patch ? `<div class="seg sm" role="group" aria-label="diff 보기"><button aria-pressed="${!RF.split}" data-rfsplit="0">통합</button><button aria-pressed="${RF.split}" data-rfsplit="1">나란히</button></div>` : ""}</div>
    <div class="rf-fxa">${patch ? `<button class="btn btn-primary sm" data-rfcopy>${icon("copy")}패치 복사</button>` : ""}${IN_APP && it.file ? `<button class="btn sm" data-code="${esc(it.file)}" data-line="${it.line ?? ""}">${icon("code")}코드 보기</button>` : ""}<span id="rfOrigin">${RF.origin[`${it.file}:${it.line}`]?.sha ? rfOriginLink(RF.origin[`${it.file}:${it.line}`], it) : ""}</span></div>
    ${fx.note || say ? `<p class="rf-fxn">${icon("info")}<span>${esc(fx.note || say)}</span></p>` : ""}
    ${files.length ? lgsDiff(files, { id: "rfx", split: RF.split && patch, shut: RF.shut }) : ""}</div>`;
}
function rfRedraw() {  // only the detail panel, keeping its scroll
  if ($(".ins-dp")) return insRedraw();
  const dp = $(".rf-dp"), y = dp?.querySelector(".rf-d")?.scrollTop || 0;
  if (!dp) return renderRefactor();
  dp.innerHTML = rfDetail(RFD.items.find(i => i.key === RF.sel));
  const d = dp.querySelector(".rf-d"); if (d) d.scrollTop = y;
}
function rfDetail(it, lead = "") {
  if (!it) return `<div class="empty">${icon("check")}선택할 항목이 없습니다.</div>`;
  const [, title, proves] = RFD.rules[it.rule] || [];
  const where = it.file ? `<button class="loc" data-copy="${esc(it.file)}:${it.line ?? ""}" title="Copy path">${esc(it.file)}${it.line ? ":" + it.line : ""}</button>${it.fix ? `<button class="code-btn" data-rfjump title="변경 위치 보기">${icon("code")}<span>코드</span></button>` : codeBtn(it.file, it.line)}` : "";
  const ev = [["규칙", esc(title) + (it.why === proves ? "" : ` — ${esc(proves)}`)], ["위치", where], ...it.evidence.map((e, i) => [i ? "" : "찾아본 결과", esc(e)])];
  const code = !it.fix && it.code?.lines?.length ? `<div class="rf-box"><div class="rf-cap">${icon("file")}${esc(it.file)}<span class="sp"></span>${it.code.start}–${it.code.start + it.code.lines.length - 1}</div>
    <div class="rf-code">${it.code.lines.map((s, i) => `<div class="ln${it.code.start + i === it.line ? " hl" : ""}"><span><b>${it.code.start + i}</b>${esc(s) || " "}</span></div>`).join("")}</div></div>` : "";
  const hide = IN_APP && RF_PATH
    ? `<button class="btn" data-rfhide="${esc(it.key)}">${icon(it.ignored ? "read" : "x")}${it.ignored ? "다시 보이기" : "이 항목 숨기기"}</button>`
    : `<span class="rf-hint">숨기려면 레포의 <span class="mono">${esc(RFD.ignore_file)}</span> 에 <button class="loc" data-copy="${esc(it.key)}">${esc(it.key)}</button> 를 넣고 다시 빌드하세요.</span>`;
  if (IN_APP && RF_PATH && it.file && it.line && RF.origin[`${it.file}:${it.line}`] === undefined) rfOrigin(it);
  return `<div class="panel-h">${lead}${rfGroupChip(it)}<h2 class="mono rf-tt" title="${esc(it.target)}">${esc(it.target)}</h2><span class="muted hint-sm rf-rn">${esc(it.title)}<button class="rf-q" data-rfhelp="${esc(it.rule)}" aria-label="${esc(it.title)} 판단 기준" title="판단 기준">?</button></span></div>
    <div class="rf-d">
      <p class="rf-say">${esc(it.why)}</p>
      ${rfFix(it)}
      <div><h3>근거</h3><div class="rf-box"><table class="rf-ev">${ev.map(([k, val]) => `<tr><td>${k}</td><td>${val}</td></tr>`).join("")}</table></div></div>
      ${code ? `<div><h3>코드</h3>${code}</div>` : ""}
      <div class="rf-why">${icon("info")}<span><b>${it.group === "remove" ? "삭제 전에" : "수정 전에"}</b> ${esc(RF_BEFORE[it.rule] || "같은 이름을 쓰는 곳이 레포 밖(다른 서비스·배포 설정)에 있는지 확인하세요.")}</span></div>
      <div class="rf-acts">${it.goto ? `<button class="btn btn-primary" data-goto='${esc(JSON.stringify(it.goto))}'>${icon("graph")}지도에서 보기</button>` : ""}${rfiBtn(it)}${hide}</div>
    </div>`;
}
// the merge (in Versions' list) that brought this line in: git blame, asked once per item
const rfOriginLink = (og, it) => `<button class="lnk rf-og" data-rforigin="${esc(og.sha)}" data-f="${esc(it.file)}" data-l="${it.line}">${icon("merge")}이 상태를 만든 머지 <b>${og.pr ? "#" + og.pr : esc(og.short)}</b></button>`;
function rfOrigin(it) {
  const k = `${it.file}:${it.line}`;
  RF.origin[k] = null;
  fetch(`/api/changes/origin?path=${encodeURIComponent(RF_PATH)}&file=${encodeURIComponent(it.file)}&line=${it.line}`).then((r) => r.json()).then((j) => {
    RF.origin[k] = j;
    const cur = RFD.items.find((i) => i.key === RF.sel);
    if (j.sha && cur && `${cur.file}:${cur.line}` === k && $("#rfOrigin")) $("#rfOrigin").innerHTML = rfOriginLink(j, cur);
  }).catch(() => {});
}
function rfCopy(text) {
  const ok = () => toast("패치를 복사했습니다 · 레포 루트에서 git apply 로 적용하세요");
  if (navigator.clipboard?.writeText) return navigator.clipboard.writeText(text).then(ok, () => rfCopyOld(text, ok));
  rfCopyOld(text, ok);
}
function rfCopyOld(text, ok) {
  const t = document.createElement("textarea"); t.value = text; t.style.cssText = "position:fixed;opacity:0"; document.body.appendChild(t); t.select();
  try { document.execCommand("copy"); ok(); } catch { toast("복사하지 못했습니다"); }
  t.remove();
}
const RF_BEFORE = {
  unreachable_node: "이 노드로 가는 경로나 분기가 누락되지 않았는지 확인하세요.",
  unused_tool: "다른 서비스가 이 tool 을 이름으로 호출하지 않는지 확인하세요.",
  field_unused: "다른 서비스가 이 필드를 state 에 넣어 보내지 않는지 확인하세요.",
  field_written_never_read: "프런트엔드나 로그 수집이 이 필드를 읽지 않는지 확인하세요.",
  field_read_never_written: "이 필드를 채우는 노드나 API 입력이 누락되지 않았는지 확인하세요.",
  dead_route_key: "라우터에 이 값을 반환하는 경우가 누락되지 않았는지 확인하세요.",
  duplicate: "한쪽만 수정될 위험이 있습니다. 하나로 합쳐 공유하세요.",
  pass_through: "향후 사용을 위해 남겨 둔 자리인지 확인하세요.",
  subagent_never_invoked: "배포 설정이나 다른 진입점이 이 파일을 직접 import 하지 않는지 확인하세요.",
  hitl_no_resume: "배포 환경이 checkpointer 를 넣어 주는지 확인하세요. 없으면 compile(checkpointer=...) 를 넘기세요.",
  http_no_error_handling: "try/except 로 감싸거나 add_node(..., retry_policy=RetryPolicy()) 를 붙이세요.",
  dead_branch: "배포 때 값을 바꾸는 스크립트가 없는지 확인하세요.",
  function_nothing_calls: "다른 레포나 노트북에서 이 함수를 import 하지 않는지 확인하세요.",
};
document.addEventListener("click", async (e) => {
  if (S.tab !== "refactor") return;
  const q = (s) => e.target.closest(s);
  if (q("[data-rfseg]")) { RF.seg = q("[data-rfseg]").dataset.rfseg; renderRefactor(); return; }
  if (q("[data-rf]") && !q(".loc, .code-btn")) { RF.sel = q("[data-rf]").dataset.rf; RF.shut.clear(); renderRefactor(); return; }
  const cur = () => RFD.items.find(i => i.key === RF.sel);
  if (q("[data-rfsplit]")) { RF.split = q("[data-rfsplit]").dataset.rfsplit === "1"; localStorage.setItem("lgs-diff-split", RF.split ? "1" : "0"); rfRedraw(); return; }
  if (q("#rfFx [data-cfold]")) { const p = q(".cfile").dataset.path; RF.shut.has(p) ? RF.shut.delete(p) : RF.shut.add(p); rfRedraw(); return; }
  if (q("[data-rfcopy]")) { rfCopy(lgsPatch(cur().fix.files)); return; }
  if (q("[data-rfjump]")) { const x = $("#rfFx"); x?.scrollIntoView({ block: "start", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" }); x?.classList.remove("flash"); void x?.offsetWidth; x?.classList.add("flash"); return; }
  const og = q("[data-rforigin]");
  if (og) { if (window.lgsChangesOpen) lgsChangesOpen(og.dataset.rforigin, og.dataset.f, +og.dataset.l); else toast("Versions 는 앱에서만 열립니다"); return; }
  const h = q("[data-rfhide]"); if (!h) return;
  const it = RFD.items.find(i => i.key === h.dataset.rfhide); if (!it) return;
  try {
    const r = await (await fetch("/api/refactor/ignore", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ path: RF_PATH, key: it.key, on: !it.ignored }) })).json();
    if (r.error) throw new Error(r.error);
    it.ignored = !it.ignored;
    toast(it.ignored ? `숨겼습니다 · ${RFD.ignore_file} 에 저장` : "다시 표시합니다");
    rfRender();
  } catch (err) { toast(`저장하지 못했습니다: ${err.message}`); }
});
// in the app the repo's ignore file wins over the saved map (hidden or shown again since the last build)
if (IN_APP && RF_PATH && RFD) fetch(`/api/refactor/ignore?path=${encodeURIComponent(RF_PATH)}`).then(r => r.json()).then(j => {
  if (!Array.isArray(j.ignore)) return;
  const keys = new Set(j.ignore);
  RFD.items.forEach(i => { i.ignored = keys.has(i.key); });
  if (S.tab === "refactor" && INS.cat !== "std") rfRender();
}).catch(() => {});
document.addEventListener("change", (e) => { if (e.target.id === "rfIgn") { RF.showIgnored = e.target.checked; renderRefactor(); } });

/* ---------- Entry points: model calls made by API code itself (not by a node) ---------- */
function apiCallsSec() {
  const xs = GPD?.api_calls || [];
  if (!xs.length) return "";
  return `<div class="panel"><div class="panel-h">${icon("llm")}<h2>API 코드가 직접 하는 Call</h2><span class="chip">${xs.length}</span><span class="muted hint-sm">노드가 아니라 API 쪽 코드(시작 점검 등)가 호출합니다</span></div>
    <div class="scroll"><table><thead><tr><th>Call</th><th>In function</th><th>Site</th></tr></thead><tbody>${xs.map(c => `<tr><td class="mono">${esc(c.call)}</td><td class="mono muted">${esc(c.function)}</td><td>${loc(c.file, c.line, true)}</td></tr>`).join("")}</tbody></table></div></div>`;
}

/* ---------- 판단 기준: what each rule finds, why it is certain, what it leaves out, what to do ---------- */
const rhN = (x, y, w, t, c = "") => `<g class="n ${c}"><rect x="${x}" y="${y}" width="${w}" height="24" rx="7"/><text x="${x + w / 2}" y="${y + 15.5}">${t}</text></g>`;
const rhE = (d, c = "") => `<path class="e ${c}" d="${d}" marker-end="url(#rfhA${c.includes("x") ? "x" : c.includes("ok") ? "o" : ""})"/>`;
const rhT = (x, y, s, c = "", a = "start") => `<text class="t ${c}" x="${x}" y="${y}" text-anchor="${a}">${s}</text>`;
// a code box: rows of [text, class] (class: "" | "dim" | "x" = struck)
const rhC = (x, y, w, rows, title = "") => {
  const h = rows.length * 15 + 14 + (title ? 14 : 0), y0 = y + (title ? 21 : 7);
  return `<g class="cb"><rect x="${x}" y="${y}" width="${w}" height="${h}" rx="8"/>${title ? `<text class="cap" x="${x + 9}" y="${y + 13}">${title}</text><path class="sep" d="M${x} ${y + 18} H${x + w}"/>` : ""}
  ${rows.map(([s, c = ""], i) => `<text class="${c}" x="${x + 9}" y="${y0 + 11 + i * 15}" xml:space="preserve">${s}</text>${c === "x" ? `<path class="sk" d="M${x + 7} ${y0 + 7 + i * 15} H${x + 9 + s.trimEnd().length * 6.3}"/>` : ""}`).join("")}</g>`;
};
const RH_FIG = {
  unreachable_node: rhN(8, 18, 50, "START", "s") + rhE("M58 30 H74") + rhN(78, 18, 56, "plan") + rhE("M134 30 H150") + rhN(154, 18, 62, "answer") + rhE("M216 30 H232") + rhN(236, 18, 44, "END", "s")
    + rhN(154, 76, 62, "legacy", "x") + rhE("M216 88 H258 V46", "dim") + rhT(150, 106, "들어오는 경로 0", "x", "end"),
  unused_tool: rhN(8, 46, 54, "llm") + rhT(70, 84, "bind_tools", "dim") + rhE("M62 52 C100 52 100 30 140 30") + rhE("M62 58 C100 58 100 58 140 58") + rhN(144, 18, 76, "search") + rhN(144, 46, 76, "weather")
    + rhN(144, 82, 76, "translate", "x") + rhT(228, 98, "bind 0 · 호출 0", "x") + rhT(228, 112, "이름 0", "x"),
  field_unused: rhC(8, 8, 210, [["class State(TypedDict):"], ["    query: str"], ["    answer: str"], ["    legacy_flag: bool", "x"]], "state.py")
    + rhT(226, 78, "읽기 0 · 쓰기 0", "x") + rhT(226, 92, "설정·문자열 0", "x"),
  field_written_never_read: rhN(8, 46, 76, "summarize") + rhE("M84 58 H118", "") + rhT(101, 50, "쓰기", "", "middle") + rhN(122, 46, 84, "debug_info", "f")
    + rhE("M206 58 H240", "x") + rhN(244, 46, 68, "읽는 곳", "x") + rhT(278, 88, "노드·API 응답 0", "x", "middle"),
  field_read_never_written: rhN(8, 46, 76, "쓰는 곳", "x") + rhE("M84 58 H118", "x") + rhN(122, 46, 84, "user_tier", "f") + rhE("M206 58 H240") + rhT(223, 50, "읽기", "", "middle") + rhN(244, 46, 68, "route")
    + rhT(46, 88, "노드·API 입력 0", "x", "middle") + rhT(164, 88, "기본값 없음", "x", "middle"),
  dead_route_key: rhC(8, 8, 156, [["def route(s):"], ["  if s[\"ok\"]:"], ["    return \"done\""], ["  return \"retry\""]], "router")
    + rhE("M168 52 H182", "dim") + rhC(186, 8, 130, [["{\"done\": END,"], [" \"retry\": \"plan\","], [" \"fallback\": …}", "x"]], "분기 표") + rhT(190, 104, "return 하는 곳 0", "x"),
  duplicate: rhC(8, 10, 138, [["def clean_a(s):"], ["  t = s[\"q\"].strip()"], ["  return {\"q\": t}"]]) + rhC(174, 10, 138, [["def clean_b(s):"], ["  t = s[\"q\"].strip()"], ["  return {\"q\": t}"]])
    + `<g class="eq"><circle cx="160" cy="40" r="10"/><text x="160" y="44">=</text></g>` + rhT(160, 98, "본문 AST 일치 → 하나로 합치기", "ok", "middle"),
  pass_through: rhT(8, 33, "전", "dim") + rhN(28, 18, 50, "plan") + rhE("M78 30 H96") + rhN(100, 18, 108, "noop · return {}", "x") + rhE("M208 30 H226") + rhN(230, 18, 50, "answer")
    + rhT(8, 91, "후", "ok") + rhN(28, 76, 50, "plan") + rhE("M78 88 H226", "ok") + rhN(230, 76, 50, "answer"),
  subagent_never_invoked: rhN(8, 18, 70, "main.py") + rhE("M78 30 H104") + rhN(108, 18, 76, "agent.py") + rhE("M184 30 H210") + rhN(214, 18, 70, "tools.py") + rhT(93, 12, "import", "dim", "middle") + rhT(199, 12, "import", "dim", "middle")
    + rhN(108, 76, 106, "sub_agent.py", "x") + rhT(222, 85, "StateGraph 있음", "dim") + rhT(222, 99, "import 0", "x"),
  hitl_no_resume: rhN(8, 46, 58, "review") + rhE("M66 58 H92") + rhN(96, 46, 92, "interrupt()", "h") + rhE("M188 58 H226", "x") + rhN(230, 46, 82, "이어서 실행", "x")
    + rhT(207, 38, "재개", "x", "middle") + rhT(142, 92, "checkpointer= 0곳 → 멈춘 상태를 저장하지 못함", "x", "middle"),
  http_no_error_handling: rhN(8, 46, 58, "fetch") + rhE("M66 58 H92") + rhN(96, 46, 96, "requests.get", "w") + rhE("M192 58 H222", "x") + rhN(226, 46, 86, "백엔드 오류", "x")
    + rhE("M144 70 V92", "x") + rhT(144, 106, "그래프 실행 실패", "x", "middle") + `<rect class="wrap" x="2" y="38" width="196" height="40" rx="10"/>` + rhT(4, 30, "try/except · RetryPolicy 0", "dim"),
  dead_branch: rhC(8, 8, 196, [["DEBUG = False"], [""], ["if DEBUG:"], ["    dump_state(s)", "x"], ["    send_trace(s)", "x"]], "config.py · graph.py") + rhT(212, 33, "대입 1곳", "x") + rhT(212, 47, "환경변수·설정 0", "x") + rhT(212, 92, "실행되지 않음", "x"),
  function_nothing_calls: rhN(8, 18, 92, "build_graph") + rhE("M100 30 H128") + rhN(132, 18, 76, "helper") + rhT(114, 12, "호출", "dim", "middle")
    + rhN(132, 76, 96, "legacy_parse", "x") + rhT(236, 85, "호출 0 · 참조 0", "x") + rhT(236, 99, "문자열·설정 0", "x"),
};
// [찾는 것, 확실한 이유, 표시하지 않는 경우, 할 일]
const RH_TXT = {
  unreachable_node: ["START 에서 출발해 어떤 경로로도 닿지 않는 노드입니다.", "일반 경로·분기·Command(goto)·Send 를 모두 따라가 본 결과입니다. LangGraph 는 닿지 않는 노드를 실행하지 않습니다.", "그래프에 실행 중에 정해지는 goto·Send·분기가 하나라도 있으면 그 그래프는 판단하지 않습니다. 정적 분석 지도도 제외합니다.", "빠진 경로가 없는지 확인하고, 필요 없으면 add_node 와 함수를 지웁니다."],
  unused_tool: ["어떤 LLM 에도 bind 되지 않고 어떤 노드도 호출하지 않는 tool 입니다.", "bind_tools·노드 호출이 0곳이고, 변수 이름과 tool 이름이 코드·설정 파일 어디에도 없습니다.", "이름이 문자열이나 설정 파일(yaml·json·toml 등)에 한 번이라도 나오거나, globals() 로 이름을 찾는 모듈에 있으면 제외합니다. 정적 분석 지도도 제외합니다.", "다른 서비스가 이 tool 을 이름으로 호출하지 않는지 확인하고 정의를 지웁니다."],
  field_unused: ["선언만 있고 읽기·쓰기가 하나도 없는 state 필드입니다.", "state.x, state[\"x\"], .get(\"x\"), 반환 dict 의 키, 키워드 인자까지 셌는데 0곳입니다.", "이름이 문자열·설정 파일에 따로 나오거나, f\"{prefix}_…\" 처럼 키를 만들어 쓰는 접두어와 맞으면 제외합니다.", "필드 선언을 지웁니다."],
  field_written_never_read: ["쓰는 노드는 있는데 읽는 곳이 없는 state 필드입니다.", "노드와 API 응답 코드까지 읽기가 0곳입니다.", "API 가 state 를 통째로 반환하면(프런트엔드가 읽을 수 있음) 그 schema 는 판단하지 않습니다. reducer 가 붙은 필드(messages 등)도 제외합니다.", "읽는 쪽이 정말 없으면 필드와 쓰는 코드를 지웁니다."],
  field_read_never_written: ["읽기만 하고 아무도 채우지 않는 state 필드입니다.", "쓰는 노드·API 입력·기본값이 모두 없어 실행 중 항상 비어 있습니다.", "기본값이 있거나 API 입력으로 들어오는 필드, 키를 만들어 쓰는 접두어와 맞는 필드는 제외합니다.", "채우는 노드를 추가하거나 기본값을 넣습니다."],
  dead_route_key: ["add_conditional_edges 분기 표에 있는데 라우터가 반환하지 않는 키입니다.", "라우터의 return 이 모두 상수이고, 그중 이 값이 없습니다.", "return 중 하나라도 state 값이나 계산 결과를 돌려주면 그 라우터는 판단하지 않습니다.", "분기 표에서 키를 지우거나, 누락된 return 을 추가합니다."],
  duplicate: ["본문이 완전히 같은 노드 함수, 120자 넘게 똑같은 프롬프트 문자열입니다.", "AST 로 비교합니다. 공백·주석 차이는 무시하고 코드는 글자 하나까지 같아야 합니다.", "한 줄짜리 함수, 120자 미만 문자열, 비슷하지만 다른 코드는 제외합니다.", "하나로 합치고 양쪽에서 공유합니다. 한쪽만 고쳐지는 일을 막습니다."],
  pass_through: ["본문이 return {} · pass · return None 뿐인 노드입니다.", "state 를 바꾸지 않고 호출도 없어, 지우고 앞뒤를 이어도 흐름이 같습니다.", "분기 출발점, interrupt_before/after 대상, join 지점, 나가는 경로가 2개 이상인 노드, 하위 클래스가 덮어쓰는 hook 메서드는 제외합니다.", "앞뒤 노드를 직접 잇고 노드를 지웁니다."],
  subagent_never_invoked: ["StateGraph 를 만드는데 에이전트 코드 어디에서도 import 하지 않는 파일입니다.", "빌드 대상에서 시작한 import 그래프에 이 파일이 없습니다.", "langgraph.json 이 있으면(플랫폼이 그래프를 직접 불러올 수 있음) 규칙 전체를 끕니다. importlib 동적 import 접두어와 맞는 파일도 제외합니다.", "배포 설정에서 쓰지 않는지 확인하고, 파일을 지우거나 에이전트에 연결합니다."],
  hitl_no_resume: ["interrupt() 를 쓰는데 checkpointer 가 프로젝트 어디에도 없는 경우입니다.", "checkpointer 가 없으면 멈춘 상태를 저장하지 못해 이어서 실행할 수 없습니다.", "langgraph.json 이 있으면(플랫폼이 checkpointer 를 넣어 줌) 제외합니다. 설정 파일에 checkpointer 가 나와도 제외합니다.", "compile(checkpointer=...) 를 넘깁니다."],
  http_no_error_handling: ["노드 안의 HTTP 호출이 그 함수와 호출 경로 어디에서도 try/except 밖에 있는 경우입니다.", "호출 경로를 거슬러 올라가며 감싸는 try 를 찾았는데 없습니다. 백엔드 오류가 그대로 그래프 실패가 됩니다.", "add_node(..., retry_policy=...) 가 붙은 노드, 오류 처리가 들어 있는 ToolNode 의 tool, retry 데코레이터·contextlib.suppress 안의 호출, 정적 분석 지도는 제외합니다.", "try/except 로 감싸거나 RetryPolicy 를 붙입니다. 목록에는 위험으로 표시합니다."],
  dead_branch: ["if False 처럼 항상 거짓인 조건, 또는 거짓으로 한 번만 정한 대문자 상수 조건입니다.", "상수 대입이 딱 한 곳이고 환경변수·설정에서 바꾸지 않아 안쪽 코드가 실행되지 않습니다.", "TYPE_CHECKING, 두 번 이상 대입되는 상수, 설정 파일에 같은 이름이 있는 상수는 제외합니다.", "안쪽 코드를 지웁니다. 계속 쓸 코드면 조건을 설정으로 옮깁니다."],
  function_nothing_calls: ["호출·참조·문자열 사용이 프로젝트 어디에도 없는 함수입니다.", "이름으로 된 호출·참조·문자열·설정을 모두 셌는데 0곳입니다.", "데코레이터가 붙은 함수(라우트·tool 등록), __all__, main, 빌드 대상, getattr 접두어와 맞는 이름, 테스트·스크립트에서만 쓰는 함수는 제외합니다. getattr(self, 변수) 가 있으면 메서드는 판단하지 않습니다.", "다른 레포·노트북에서 import 하지 않는지 확인하고 지웁니다."],
};
const RH_DEFS = `<svg width="0" height="0" style="position:absolute" aria-hidden="true"><defs>
  <marker id="rfhA" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto"><path class="ah" d="M0 0 L8 4 L0 8 z"/></marker>
  <marker id="rfhAx" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto"><path class="ah x" d="M0 0 L8 4 L0 8 z"/></marker>
  <marker id="rfhAo" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto"><path class="ah ok" d="M0 0 L8 4 L0 8 z"/></marker></defs></svg>`;
let rfhBack = null;
function rfHelpHtml() {
  const rules = RFD?.rules || {}, quiet = new Set((RFD?.silenced || []).map((s) => s.rule));
  const cnt = (r) => (RFD?.items || []).filter((i) => i.rule === r && !i.ignored).length;
  const ids = Object.keys(RH_TXT).filter((r) => rules[r] || !RFD);
  const grp = (g) => ids.filter((r) => (rules[r]?.[0] || "remove") === g);
  const ins = M.inspection?.rules || {}, icnt = (r) => (M.inspection?.items || []).filter((i) => i.rule === r && !i.ignored && !i.side).length;
  const icats = Object.entries(M.inspection?.cats || {}).filter(([c]) => c !== "quality");
  const nav = (M.inspection ? `<div class="rfh-ng">적용 기준</div><a href="#rfh-lgs" data-rfhgo="lgs">LGS 자체 규칙 · 기준</a>` : "") + icats.map(([c, l]) => `<div class="rfh-ng">${esc(l)}</div>${Object.entries(ins).filter(([, m]) => m.cat === c).map(([r, m]) =>
    `<a href="#rfh-${r}" data-rfhgo="${r}">${esc(m.title)}<span class="num">${icnt(r) || ""}</span></a>`).join("")}`).join("")
    + (M.inspection ? `<div class="rfh-ng">품질 · 심각도</div><a href="#rfh-qsev" data-rfhgo="qsev">삭제·수정 후보의 심각도</a>` : "") + [["remove", "삭제 후보"], ["fix", "수정 후보"]].map(([g, l]) => `<div class="rfh-ng">${icats.length ? "품질 · " : ""}${l}</div>${grp(g).map((r) =>
    `<a href="#rfh-${r}" data-rfhgo="${r}">${esc(rules[r]?.[1] || r)}<span class="num">${cnt(r) || ""}</span></a>`).join("")}`).join("");
  const isec = (r) => {
    const m = ins[r], [what, sure, not, todo] = m.text;
    return `<section class="rfh-r" id="rfh-${r}" aria-labelledby="rfh-${r}-t">
      <div class="rfh-rh">${insSev(m.sev)}<span class="chip">${esc(M.inspection.cats[m.cat])}</span><h3 id="rfh-${r}-t">${esc(m.title)}</h3>
        <span class="mono muted">${r}</span><span class="sp"></span>${icnt(r) ? `<span class="chip rfh-n">이 레포 ${icnt(r)}건</span>` : ""}</div>
      <div class="rfh-rb ins"><dl><dt>찾는 것</dt><dd>${esc(what)}</dd><dt>확실한 이유</dt><dd>${esc(sure)}</dd><dt>표시하지 않는 경우</dt><dd>${esc(not)}</dd><dt>고치는 법</dt><dd>${esc(todo)}</dd></dl>${rfhMap(r)}</div>
    </section>`;
  };
  const sec = (r) => {
    const [g, title] = rules[r] || ["remove", r], [what, sure, not, todo] = RH_TXT[r];
    return `<section class="rfh-r" id="rfh-${r}" aria-labelledby="rfh-${r}-t">
      <div class="rfh-rh">${M.inspection ? insSev(INS_QSEV[g]) : ""}${g === "remove" ? `<span class="chip rf-del">삭제 후보</span>` : `<span class="chip rf-fix">수정 후보</span>`}<h3 id="rfh-${r}-t">${esc(title)}</h3>
        <span class="mono muted">${r}</span><span class="sp"></span>${quiet.has(r) ? `<span class="chip">이 레포에서 판단하지 않음</span>` : cnt(r) ? `<span class="chip rfh-n">이 레포 ${cnt(r)}건</span>` : ""}</div>
      <div class="rfh-rb"><figure class="rfh-fig"><svg viewBox="0 0 320 118" role="img" aria-label="${esc(title)} 예시">${RH_FIG[r]}</svg></figure>
        <dl><dt>찾는 것</dt><dd>${esc(what)}</dd><dt>확실한 이유</dt><dd>${esc(sure)}</dd><dt>표시하지 않는 경우</dt><dd>${esc(not)}</dd><dt>할 일</dt><dd>${esc(todo)}</dd></dl></div>
    </section>`;
  };
  return `<div class="modal rfh" role="dialog" aria-modal="true" aria-labelledby="rfhT">
    <div class="modal-h">${icon("info")}<h2 id="rfhT">판단 기준</h2><span class="muted hint-sm">규칙 ${ids.length + Object.keys(ins).length}종</span>
      <button class="icon-btn" style="margin-left:auto" data-rfhclose aria-label="닫기">${icon("x")}</button></div>
    <div class="rfh-body"><nav class="rfh-nav" aria-label="규칙">${nav}</nav>
      <div class="rfh-main" tabindex="-1"><p class="rfh-lead">코드만 읽고 판단합니다. 실행하지 않고 AI 도 쓰지 않습니다. 모든 조건을 통과한 것만 후보로 표시하고, 하나라도 확실하지 않으면 표시하지 않습니다. 그래서 0건이 “문제 없음”을 뜻하지는 않습니다.</p>
        ${M.inspection ? rfhLgs() : ""}${Object.keys(ins).map(isec).join("")}${M.inspection && ids.length ? `<section class="rfh-r rfh-qsev" id="rfh-qsev" aria-labelledby="rfh-qsev-t"><div class="rfh-rh"><h3 id="rfh-qsev-t">품질/리팩토링 항목의 심각도</h3></div>
          <table class="rfh-std"><tr><th>묶음</th><th>심각도</th><th>이유</th></tr>
            <tr><td><span class="chip rf-fix">수정 후보</span></td><td>${insSev("medium")}</td><td>실행 중에 드러나는 결함입니다. 항상 비어 있는 필드, 멈춘 뒤 재개할 수 없는 HITL, 백엔드 오류가 그대로 그래프 실패가 되는 HTTP 호출, 한쪽만 고쳐질 중복 코드.</td></tr>
            <tr><td><span class="chip rf-del">삭제 후보</span></td><td>${insSev("low")}</td><td>실행되지 않는 코드입니다. 지워도 동작은 같고, 남겨 두면 읽고 고치는 비용만 듭니다.</td></tr></table>
          <p class="rfh-note">${icon("info")}<span>높음은 악용할 수 있는 보안약점에만 씁니다. 품질 항목은 높음이 없습니다. 전체 탭·심각도 필터·Issue·내보내기(CSV·HTML·Markdown·SARIF)가 모두 이 표를 씁니다.</span></p></section>` : ""}${ids.map(sec).join("")}
        <p class="rfh-foot">${icon("info")}<span>.venv·build·node_modules 등은 읽지 않습니다. tests·scripts·docs·examples 는 에이전트로 보지 않지만, 그 안의 이름 참조는 셉니다.</span></p></div></div></div>`;
}
// the standard items one rule maps to: 기준 · 판 / 항목 / 공식 제목 / 관계
function rfhMap(r) {
  const S = M.inspection?.standards, eds = Object.fromEntries((S?.eds || []).map((e) => [e.key, e])), rel = S?.rel || {};
  const rows = insTags(r), note = S?.notes?.[r];
  const ed = (k) => k === "lgs" ? `LGS 자체 규칙 <span class="muted">v${esc(S?.ruleset?.version || "")}</span>` : eds[k] ? `${esc({ kisa: "KISA", mois: "행안부", cwe: "CWE", top10: "OWASP", llm: "OWASP LLM" }[k] || eds[k].name)} <span class="muted">${esc(eds[k].edition)}</span>` : esc(STD_NAME[k] || k);
  return `<div class="rfh-map"><div class="rfh-mh"><b>기준 항목</b></div>
    <table class="rfh-std"><tr><th>기준 · 판</th><th>항목</th><th>제목</th><th>관계</th></tr>${rows.map((t) => `<tr data-std="${esc(t.std + ":" + t.id)}"><td>${ed(t.std)}</td>
      <td class="mono" title="${esc(t.id)}">${esc(t.std === "kisa" || t.std === "mois" ? t.label.split(" ").pop() : t.std === "top10" ? t.id : t.label)}</td><td>${esc(t.title || "")}</td><td class="muted">${esc(rel[t.rel] || "")}</td></tr>`).join("")}
    ${!rows.some((t) => t.std === "kisa") ? `<tr><td>KISA Python <span class="muted">${esc(eds.kisa?.edition || "2023 개정")}</span></td><td colspan="3" class="muted">해당 항목 없음 (46개 밖)</td></tr>` : ""}</table>
    ${note ? `<p class="rfh-note">${icon("info")}<span>${esc(note)}</span></p>` : ""}</div>`;
}
function rfhLgs() {
  const S = M.inspection?.standards;
  if (!S) return `<section class="rfh-r" id="rfh-lgs"><p class="rfh-lead">기준 판 정보를 아직 불러오지 못했습니다. 지도를 다시 그리면 표시됩니다.</p></section>`;
  const rs = S.ruleset || {}, t = rs.test || {};
  return `<section class="rfh-r rfh-lgs" id="rfh-lgs" aria-labelledby="rfh-lgs-t">
    <div class="rfh-rh"><h3 id="rfh-lgs-t">적용 기준</h3><span class="muted">기준표 ${esc(S.table)}</span></div>
    <table class="rfh-std rfh-crit"><tr><th>기준</th><th>판</th><th>근거 · 비고</th></tr>
      <tr data-std="lgs"><td><b>LGS 자체 규칙</b> <span class="muted">점검 ${rs.count || 0}종${rs.quality ? ` + 품질 ${rs.quality}종` : ""}</span></td><td class="mono">v${esc(rs.version || "")}</td>
        <td>${esc(rs.covers || "")}<br>${"hit" in t ? `규칙 시험: 심은 문제 ${t.hit}/${t.expected} 검출 · 안전 코드 ${t.must_not}곳 오탐 ${t.false} · 규칙 ${t.fired}/${t.rules}종 작동` : "규칙 시험을 실행하지 못했습니다"} <span class="mono">${esc(rs.cmd || "")}</span> <span class="muted">(우리가 만든 예제라 실제 탐지율이 아님)</span></td></tr>
      ${(S.eds || []).map((e) => `<tr data-std="${esc(e.key)}"><td><b>${esc(e.name)}</b></td><td class="mono">${esc(e.edition)}</td><td><a href="${esc(e.url)}" target="_blank" rel="noopener">원문 ↗</a> <span class="muted">항목 번호·제목만 싣습니다</span></td></tr>`).join("")}</table></section>`;
}
function rfHelp(rule, std) {
  let s = $("#rfHelp");
  if (!s) { document.body.insertAdjacentHTML("beforeend", `${RH_DEFS}<div class="scrim rfh-scrim" id="rfHelp" aria-hidden="true"></div>`); s = $("#rfHelp"); }
  rfhBack = document.activeElement;
  s.innerHTML = rfHelpHtml(); s.classList.add("on"); s.setAttribute("aria-hidden", "false");
  const main = s.querySelector(".rfh-main"), go = (r) => { const t = s.querySelector(`#rfh-${r}`); if (t) main.scrollTop = t.offsetTop - main.offsetTop - 8; rfhMark(r); };
  if (rule) go(rule); else rfhMark(s.querySelector("[data-rfhgo]")?.dataset.rfhgo);
  (rule ? s.querySelector(`#rfh-${rule}`) : null)?.classList.add("flash");
  if (rule && std) s.querySelector(`#rfh-${rule} tr[data-std="${CSS.escape(std)}"]`)?.classList.add("hit");
  main.addEventListener("scroll", () => {
    const y = main.scrollTop + main.offsetTop + 40;
    const cur = [...s.querySelectorAll(".rfh-r")].filter((x) => x.offsetTop <= y).pop();
    if (cur) rfhMark(cur.id.slice(4));
  }, { passive: true });
  (s.querySelector(`[data-rfhgo="${rule}"]`) || s.querySelector("[data-rfhclose]")).focus({ preventScroll: true });
}
function rfhMark(r) { $("#rfHelp")?.querySelectorAll("[data-rfhgo]").forEach((a) => a.toggleAttribute("aria-current", a.dataset.rfhgo === r)); }
function rfhClose() { const s = $("#rfHelp"); if (!s?.classList.contains("on")) return false; s.classList.remove("on"); s.setAttribute("aria-hidden", "true"); rfhBack?.focus?.(); return true; }
document.addEventListener("click", (e) => {
  const q = (x) => e.target.closest(x);
  if (q("[data-rfhelp]")) { rfHelp(q("[data-rfhelp]").dataset.rfhelp || ""); return; }
  if (!q("#rfHelp")) return;
  if (q("[data-rfhclose]") || e.target.id === "rfHelp") { rfhClose(); return; }
  const a = q("[data-rfhgo]");
  if (a) { e.preventDefault(); const main = $("#rfHelp .rfh-main"), t = $(`#rfh-${a.dataset.rfhgo}`); main.scrollTo({ top: t.offsetTop - main.offsetTop - 8, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" }); rfhMark(a.dataset.rfhgo); }
});
// keyboard for both Refactoring dialogs: Esc closes, Tab stays inside
function rfTrap(e, box) {
  const f = [...box.querySelectorAll("button, a[href], input, textarea, [tabindex='0']")].filter((x) => !x.disabled && x.offsetParent);
  if (!f.length) return;
  const i = f.indexOf(document.activeElement);
  if (e.shiftKey && i <= 0) { e.preventDefault(); f[f.length - 1].focus(); } else if (!e.shiftKey && i === f.length - 1) { e.preventDefault(); f[0].focus(); }
}
document.addEventListener("keydown", (e) => {
  const open = [$("#rfIssue"), $("#rfHelp")].find((s) => s?.classList.contains("on"));
  if (!open) return;
  if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); open.id === "rfIssue" ? rfiClose() : rfhClose(); }
  else if (e.key === "Tab") rfTrap(e, open);
}, true);

/* ---------- GitHub Issue 등록: preview (editable) → confirm → issue in the analysed repo ---------- */
const RFI = { key: null, d: null, busy: false };
const rfiBtn = (it) => {
  if (!IN_APP || !RF_PATH) return "";
  const l = RF.issues[it.key];
  if (l) return `<button class="btn" data-rfiopen="${esc(l.url)}">${icon("gh")}Issue #${l.number} 보기</button>`;
  return `<button class="btn" data-rfissue="${esc(it.key)}">${icon(RF.imode === "copy" ? "copy" : "gh")}${RF.imode === "copy" ? "Issue 내용 복사" : "GitHub Issue 등록"}</button>`;
};
function rfiShell() {
  let s = $("#rfIssue");
  if (!s) { document.body.insertAdjacentHTML("beforeend", `<div class="scrim rfi-scrim" id="rfIssue" aria-hidden="true"></div>`); s = $("#rfIssue"); }
  return s;
}
async function rfIssue(it) {
  const s = rfiShell();
  RFI.key = it.key; RFI.d = null; rfhBack = document.activeElement;
  s.innerHTML = `<div class="modal rfi" role="dialog" aria-modal="true" aria-labelledby="rfiT"><div class="modal-h">${icon("gh")}<h2 id="rfiT">GitHub Issue 등록</h2>
    <button class="icon-btn" style="margin-left:auto" data-rficlose aria-label="닫기">${icon("x")}</button></div><div class="modal-b"><p class="muted">초안을 만드는 중…</p></div></div>`;
  s.classList.add("on"); s.setAttribute("aria-hidden", "false"); s.querySelector("[data-rficlose]").focus();
  const [, , proves] = RFD.rules[it.rule] || [];
  try {
    const d = await (await fetch("/api/refactor/issue", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path: RF_PATH, action: "draft", item: it, git: M.meta.git || "", proves, before: RF_BEFORE[it.rule] || "" }) })).json();
    if (d.error) throw new Error(d.error);
    if (RFI.key !== it.key) return;
    RFI.d = d; RF.imode = d.mode;
    if (d.dup) { RF.issues[it.key] = d.dup; }
    rfiDraw();
  } catch (err) { s.querySelector(".modal-b").innerHTML = `<p class="callout bad">${icon("warn")}초안을 만들지 못했습니다: ${esc(err.message)}</p>`; }
}
function rfiDraw(dupDismissed) {
  const d = RFI.d, s = $("#rfIssue"), m = s.querySelector(".modal");
  const primary = { api: [`${icon("gh")}Issue 등록`, "rfigo"], url: [`${icon("ext")}브라우저에서 열기`, "rfiurl"], copy: [null] }[d.mode];
  const dup = d.dup && !dupDismissed ? `<div class="rfi-dup" role="status">${icon("warn")}<div><b>이 항목의 열린 Issue 가 이미 있습니다</b>
      <a href="${esc(d.dup.url)}" data-rfiopen="${esc(d.dup.url)}">#${d.dup.number} ${esc(d.dup.title || "")}</a>
      <div class="rfi-dupa"><button class="btn btn-primary sm" data-rfiopen="${esc(d.dup.url)}">기존 Issue 열기</button><button class="btn sm" data-rfidupok>그래도 새로 만들기</button></div></div></div>` : "";
  m.innerHTML = `<div class="modal-h">${icon("gh")}<h2 id="rfiT">${d.mode === "copy" ? "Issue 내용" : "GitHub Issue 등록"}</h2>${d.repo ? `<span class="chip mono">${esc(d.repo)}</span>` : ""}
      <button class="icon-btn" style="margin-left:auto" data-rficlose aria-label="닫기">${icon("x")}</button></div>
    <div class="modal-b">${dup}${d.why ? `<p class="rfi-why">${icon("info")}<span>${esc(d.why)}</span></p>` : ""}${d.dup_error ? `<p class="rfi-why">${icon("warn")}<span>중복 확인을 하지 못했습니다: ${esc(d.dup_error)}</span></p>` : ""}
      <label for="rfiTitle">제목</label><input id="rfiTitle" value="${esc(d.title)}" autocomplete="off">
      <label for="rfiBody">본문 <span class="muted">(Markdown)</span></label><textarea id="rfiBody" spellcheck="false" rows="16">${esc(d.body)}</textarea>
      <p class="rfi-note">비밀 값으로 보이는 값은 가린 상태입니다. ${d.mode === "api" ? `등록할 때 한 번 더 확인하고, 라벨 <span class="mono">${esc(d.label)}</span> 을 붙입니다(권한이 없으면 생략). ` : ""}본문 끝에 중복 확인용 숨은 표시 <span class="mono">${esc(d.marker)}</span> 가 붙습니다.</p></div>
    <div class="modal-f"><button class="btn" data-rficopy style="margin-right:auto">${icon("copy")}내용 복사</button><button class="btn" data-rficlose>취소</button>
      ${primary[0] ? `<button class="btn btn-primary" data-${primary[1]} ${d.dup && !dupDismissed ? "disabled" : ""}>${primary[0]}</button>` : ""}</div>`;
  (m.querySelector(d.dup && !dupDismissed ? ".rfi-dup .btn-primary" : "#rfiTitle")).focus();
}
function rfiClose() { const s = $("#rfIssue"); if (!s?.classList.contains("on")) return; s.classList.remove("on"); s.setAttribute("aria-hidden", "true"); RFI.key = null; rfhBack?.focus?.(); }
const rfiText = () => `# ${$("#rfiTitle").value}\n\n${$("#rfiBody").value}\n\n${RFI.d.marker}\n`;
function rfiCopy(msg) {
  const t = rfiText(), ok = () => toast(msg || "Issue 내용을 Markdown 으로 복사했습니다");
  if (navigator.clipboard?.writeText) return navigator.clipboard.writeText(t).then(ok, () => rfCopyOld(t, ok));
  rfCopyOld(t, ok);
}
document.addEventListener("click", async (e) => {
  const q = (x) => e.target.closest(x);
  const o = q("[data-rfiopen]");
  if (o) { e.preventDefault(); window.open(o.dataset.rfiopen, "_blank", "noopener"); if (q("#rfIssue")) { rfiClose(); rfRender(); } return; }
  if (q("[data-rfissue]")) { const it = RFD.items.find((i) => i.key === q("[data-rfissue]").dataset.rfissue); if (it) rfIssue(it); return; }
  if (!q("#rfIssue")) return;
  if (q("[data-rficlose]") || e.target.id === "rfIssue") { rfiClose(); return; }
  if (q("[data-rfidupok]")) { rfiDraw(true); return; }
  if (q("[data-rficopy]")) { rfiCopy(); return; }
  if (q("[data-rfiurl]")) {  // GitHub without a connection: the prefilled page (the full text also on the clipboard)
    const full = $("#rfiBody").value, u = new URL(RFI.d.url);
    let body = full, cut = false;
    u.searchParams.set("title", $("#rfiTitle").value);
    for (;;) {  // GitHub refuses new-issue URLs past ~8 KB: cut the body, the full text goes to the clipboard
      u.searchParams.set("body", `${body}${cut ? "\n\n…(전체 내용은 클립보드에 있습니다)" : ""}\n\n${RFI.d.marker}`);
      if (u.href.length <= 7600 || body.length < 200) break;
      body = body.slice(0, Math.floor(body.length * 0.8)); cut = true;
    }
    rfiCopy(cut ? "본문이 길어 일부만 채웠습니다. 전체 내용은 복사했습니다" : "브라우저에서 새 Issue 화면을 엽니다");
    window.open(u.href, "_blank", "noopener"); rfiClose(); return;
  }
  const go = q("[data-rfigo]");
  if (!go || RFI.busy) return;
  RFI.busy = true; go.disabled = true; go.innerHTML = `${icon("gh")}등록하는 중…`;
  const key = RFI.key;
  try {
    const r = await (await fetch("/api/refactor/issue", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path: RF_PATH, action: "create", key, title: $("#rfiTitle").value, body: $("#rfiBody").value }) })).json();
    if (r.error) throw new Error(r.error);
    if (r.dup) { RF.issues[key] = r.dup; RFI.d.dup = r.dup; rfiDraw(); return; }
    RF.issues[key] = { number: r.number, url: r.url };
    rfiClose(); rfRender();
    toast(`Issue #${r.number} 을 만들었습니다${r.labeled ? "" : " · 라벨 권한이 없어 라벨은 생략했습니다"}`);
  } catch (err) { toast(`등록하지 못했습니다: ${err.message}`); go.disabled = false; go.innerHTML = `${icon("gh")}Issue 등록`; }
  finally { RFI.busy = false; }
});
if (IN_APP && RF_PATH && (RFD || M.inspection)) fetch(`/api/refactor/issues?path=${encodeURIComponent(RF_PATH)}`).then((r) => r.json()).then((j) => {
  RF.issues = j.links || {}; RF.imode = j.mode || null;
  if (S.tab === "refactor") INS.cat === "quality" || !M.inspection ? rfRedraw() : renderInspection();
}).catch(() => {});
if (!document.getElementById("i-gh")) document.body.insertAdjacentHTML("beforeend", `<svg width="0" height="0" style="position:absolute" aria-hidden="true"><defs>
  <symbol id="i-gh" viewBox="0 0 24 24"><path fill="currentColor" stroke="none" d="M12 .297c-6.63 0-12 5.373-12 12 0 5.303 3.438 9.8 8.205 11.385.6.113.82-.258.82-.577 0-.285-.01-1.04-.015-2.04-3.338.724-4.042-1.61-4.042-1.61C4.422 18.07 3.633 17.7 3.633 17.7c-1.087-.744.084-.729.084-.729 1.205.084 1.838 1.236 1.838 1.236 1.07 1.835 2.809 1.305 3.495.998.108-.776.417-1.305.76-1.605-2.665-.3-5.466-1.332-5.466-5.93 0-1.31.465-2.38 1.235-3.22-.135-.303-.54-1.523.105-3.176 0 0 1.005-.322 3.3 1.23.96-.267 1.98-.399 3-.405 1.02.006 2.04.138 3 .405 2.28-1.552 3.285-1.23 3.285-1.23.645 1.653.24 2.873.12 3.176.765.84 1.23 1.91 1.23 3.22 0 4.61-2.805 5.625-5.475 5.92.42.36.81 1.096.81 2.22 0 1.606-.015 2.896-.015 3.286 0 .315.21.69.825.57C20.565 22.092 24 17.592 24 12.297c0-6.627-5.373-12-12-12"/></symbol></defs></svg>`);
