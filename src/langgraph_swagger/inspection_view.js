/* ---------- Inspection: what to fix in the code (model.inspection: security, agent, packages, config, personal data;
   model.refactor: quality), why each was flagged, how to tell a false alarm, and filing it as a GitHub issue.
   Code, config and lock files only; no run, no AI. The texts per rule are fixed (rule_text.json, put in by render.py). ---------- */
const IND = M.inspection || null, RFD = M.refactor || null, GPD = M.gaps || null;
const INS_TXT = /*__INSPECTION_TEXT__*/{};
const INS_PATH = new URLSearchParams(location.search).get("path") || "";
const INS_ACT = IN_APP && !!INS_PATH;  // marking and filing need the app; a map file only shows
const INS_SEV = { high: "높음", medium: "중간", low: "낮음" };
const INS_CAT = { secure: "보안", llm: "에이전트", oss: "패키지", config: "설정", privacy: "개인정보", quality: "품질" };
const INS_ST = { open: "고칠 곳", issue: "Issue 등록됨", fp: "오탐" };
const INS_KIND = { remove: "삭제 후보", fix: "수정 후보" };
const INS_QSEV = { fix: "medium", remove: "low" };  // inspection.QUALITY_SEV
const INS_CAP = 10;  // rows a group shows before "더 보기"
// one list of both kinds; `src` is the item in the model (its `ignored` is the mark)
const INS_ALL = [...(IND?.items || []), ...(RFD?.items || [])].filter((x) => INS_TXT.rules?.[x.rule]).map((x, id) => ({ id, src: x, key: x.key, rule: x.rule, cat: x.cat || "quality",
  sev: x.severity || INS_QSEV[x.group] || "low", file: x.file || "", line: x.line || 0, why: x.why || "", side: !!x.side, code: x.code, fix: x.fix, goto: x.goto, group: x.group, target: x.target }));
const INS = { st: "open", sev: "all", cat: "", q: "", side: false, sel: null, at: 0, chk: new Set(), more: new Set(), detail: false, skip: false,
  links: {}, mode: null, origin: {}, shut: new Set(), split: localStorage.getItem("lgs-diff-split") === "1", db: IND?.sca?.db || null };
const insTxt = (it) => INS_TXT.rules[it.rule];
const insLoc = (it) => it.file ? `${it.file}${it.line ? ":" + it.line : ""}` : it.target || "";
const insState = (it) => it.src.ignored ? "fp" : INS.links[it.key] ? "issue" : "open";
const insSev = (s) => `<span class="ins-sv ${s}"><i></i>${INS_SEV[s] || esc(s)}</span>`;
const insDbAge = () => INS.db?.date ? Math.floor((Date.now() - Date.parse(INS.db.date)) / 864e5) : null;
function insHome() { Object.assign(INS, { st: "open", sev: "all", cat: "", q: "", sel: null, at: 0, detail: false }); INS.chk.clear(); }

/* ---------- the list ---------- */
// state, kind and search narrow first; the severity buttons count what is left
function insFound(st = INS.st) {
  const q = INS.q.trim().toLowerCase();
  return INS_ALL.filter((i) => (INS.side || !i.side) && insState(i) === st && (!INS.cat || i.cat === INS.cat)
    && (!q || [i.file, insLoc(i), i.why, i.rule, i.target, INS_KIND[i.group], insTxt(i).title, insTxt(i).find].join(" ").toLowerCase().includes(q)));
}
const insShown = () => { const xs = insFound().filter((i) => INS.sev === "all" || i.sev === INS.sev); return ["high", "medium", "low"].flatMap((s) => insGroups(xs, s).flatMap(([, ys]) => ys)); };
function insGroups(xs, sev) { const g = new Map(); xs.forEach((i) => { if (i.sev === sev) g.has(i.rule) ? g.get(i.rule).push(i) : g.set(i.rule, [i]); }); return [...g]; }
const insTri = (xs) => { const n = xs.filter((i) => INS.chk.has(i.key)).length; return !n ? "" : n === xs.length ? "all" : "some"; };
const insCb = (what, xs, label) => !INS_ACT ? "" : `<label class="ins-cb"><input type="checkbox" data-inschk="${esc(what)}" data-tri="${insTri(xs)}" ${insTri(xs) === "all" ? "checked" : ""} aria-label="${esc(label)} 선택"></label>`;
function insRow(it) {
  const cut = insLoc(it).lastIndexOf("/") + 1;  // a narrow row shortens the folder, never the file:line
  const t = insTxt(it), st = insState(it), l = INS.links[it.key], name = it.target && it.target !== insLoc(it) && it.target !== it.file && !insLoc(it).endsWith("/" + it.target) ? it.target : "";
  const end = st === "issue" ? `<span class="chip ok">Issue #${l.number}</span>` : st === "fp" && it.src.ignored.reason ? `<span class="ins-why">${esc(it.src.ignored.reason)}</span>` : "";
  return `<div class="ins-r${it.id === INS.sel ? " on" : ""}">${insCb(`i:${it.id}`, [it], `${t.title} ${insLoc(it)}`)}
    <button class="ins-rb" data-ins="${it.id}" ${it.id === INS.sel ? `aria-current="true"` : ""}><span class="ins-vh">${esc(t.title)} </span><span class="f" title="${esc(insLoc(it))}"><span>${esc(insLoc(it).slice(0, cut))}</span><span>${esc(insLoc(it).slice(cut))}</span></span>${name ? `<span class="n" title="${esc(name)}">${esc(name)}</span>` : ""}${end}</button></div>`;
}
function insList(xs) {
  return ["high", "medium", "low"].map((s) => { const gs = insGroups(xs, s), all = gs.flatMap(([, ys]) => ys); if (!all.length) return "";
    return `<section aria-label="${INS_SEV[s]}"><div class="ins-sh">${insCb(`s:${s}`, all, `${INS_SEV[s]} 전체`)}${insSev(s)}<span class="muted num">${all.length}건</span></div>${gs.map(([r, ys]) => {
      const id = `${s}:${r}`, full = INS.more.has(id) || ys.length <= INS_CAP + 2, t = insTxt(ys[0]), cut = full ? ys : ys.filter((i, n) => n < INS_CAP || i.id === INS.sel);
      return `<div class="ins-g"><div class="ins-gt">${ys.length > 1 ? insCb(`g:${id}`, ys, `${t.title} 전체`) : ""}<h3>${esc(t.title)}</h3>${ys.length > 1 ? `<span class="muted num">${ys.length}곳</span>` : ""}${t.check ? "" : `<span class="ins-sure">확실함</span>`}</div>
        ${cut.map(insRow).join("")}${full ? "" : `<button class="linkbtn ins-more" data-insmore="${esc(id)}">${ys.length - cut.length}곳 더 보기</button>`}</div>`; }).join("")}</section>`; }).join("");
}
function insEmpty() {
  const any = INS_ALL.some((i) => INS.side || !i.side), narrowed = INS.q || INS.cat || INS.sev !== "all";
  const n = Object.keys(INS_TXT.rules || {}).length;
  if (!IND && !RFD) return `<div class="empty">${icon("info")}<b>이 지도에는 점검 결과가 없습니다</b><span>다시 빌드하면 표시됩니다.</span></div>`;
  if (!any) return `<div class="empty">${icon("check")}<b>고칠 곳을 찾지 못했습니다</b><span>Python 파일 ${IND?.stats?.files ?? 0}개와 설정 파일을 규칙 ${n}개로 확인했습니다.<br>검사하지 않는 항목도 있습니다. 오른쪽 위 검사 범위에서 볼 수 있습니다.</span></div>`;
  if (narrowed) return `<div class="empty"><b>조건에 맞는 항목이 없습니다</b><button class="btn sm" data-insreset>조건 지우기</button></div>`;
  return `<div class="empty">${INS.st === "open" ? icon("check") : ""}<b>${{ open: "남은 고칠 곳이 없습니다", issue: "등록한 Issue가 없습니다", fp: "오탐으로 표시한 항목이 없습니다" }[INS.st]}</b></div>`;
}
function insBulk(xs) {  // the bar under the list: what to do with the ticked ones
  if (!INS_ACT || !xs.length) return "";
  const n = insPicked().length;
  if (!n) return `<div class="ins-act"><span class="muted">여러 건을 선택하면 한 번에 처리할 수 있습니다</span></div>`;
  return `<div class="ins-act">${INS.st === "open" ? `<button class="btn btn-primary" data-insdo="issue">${icon("gh")}${n}건 Issue 등록</button>` : `<button class="btn" data-insdo="undo">${n}건 고칠 곳으로 되돌리기</button>`}
    ${INS.st === "fp" ? "" : `<button class="btn" data-insdo="fp">오탐으로 표시</button>`}<button class="btn ins-quiet" data-insdo="clear">선택 해제</button></div>`;
}
const insPicked = () => insShown().filter((i) => INS.chk.has(i.key));

function insRender() {
  const v = $("#v-refactor");
  if (S.ins) {  // another screen's link to one item
    const it = INS_ALL.find((i) => i.key === S.ins); delete S.ins;
    if (it) { insHome(); INS.st = insState(it); INS.side ||= it.side; INS.sel = it.id; INS.detail = true; INS.skip = true; }
  }
  const xs = insShown(), found = insFound(), n = (s) => s === "all" ? found.length : found.filter((i) => i.sev === s).length, cats = Object.keys(INS_CAT).filter((c) => INS_ALL.some((i) => i.cat === c));
  let cur = xs.findIndex((i) => i.id === INS.sel);
  if (cur < 0) { cur = Math.min(INS.at, xs.length - 1); INS.sel = xs[cur]?.id ?? null; }  // the one that took its place
  INS.at = Math.max(cur, 0);
  const keys = new Set(xs.map((i) => i.key)); INS.chk.forEach((k) => keys.has(k) || INS.chk.delete(k));  // only what is on screen can be acted on
  const y = v.querySelector(".ins-ls")?.scrollTop || 0, a = document.activeElement, mark = v.contains(a) && ["data-ins", "data-inschk", "data-insst", "data-inssev", "id"].map((k) => a.getAttribute(k) !== null && `[${k}="${CSS.escape(a.getAttribute(k))}"]`).find(Boolean);
  const caret = a?.id === "insQ" ? a.selectionStart : null, age = insDbAge(), side = INS_ALL.filter((i) => i.side && insState(i) === INS.st).length;
  v.innerHTML = `<div class="ins-hd"><div><h1>Inspection</h1><p>코드에서 고칠 곳을 찾고, 이유를 확인한 뒤 GitHub Issue로 등록합니다.</p></div>
      ${IND ? `<div class="ins-hx"><button class="btn" data-insrange aria-haspopup="dialog">${icon("audit")}검사 범위${!INS.db ? `<span class="chip warn">취약점 DB 없음</span>` : age > 30 ? `<span class="chip warn">취약점 DB ${age}일 지남</span>` : ""}</button><button class="btn" data-insexp aria-haspopup="menu">${icon("down")}내보내기</button></div>` : ""}</div>
    ${INS_ALL.length ? `<div class="ins-bar"><div class="seg" role="group" aria-label="처리 상태">${Object.entries(INS_ST).map(([k, l]) => `<button data-insst="${k}" aria-pressed="${INS.st === k}">${l} <span class="num">${INS_ALL.filter((i) => (INS.side || !i.side) && insState(i) === k).length}</span></button>`).join("")}</div>
      <div class="ins-flt"><div class="seg" role="group" aria-label="심각도">${["all", "high", "medium", "low"].map((s) => `<button data-inssev="${s}" aria-pressed="${INS.sev === s}">${INS_SEV[s] || "전체"} <span class="num">${n(s)}</span></button>`).join("")}</div>
      <select id="insCat" aria-label="종류"><option value="">모든 종류</option>${cats.map((c) => `<option value="${c}" ${INS.cat === c ? "selected" : ""}>${INS_CAT[c]}</option>`).join("")}</select>
      <label class="ins-q">${icon("search")}<input id="insQ" type="search" placeholder="파일, 문제, CWE-89 검색" aria-label="파일, 문제, 규칙 번호 검색" value="${esc(INS.q)}" autocomplete="off" autocorrect="off" autocapitalize="off" spellcheck="false"></label></div></div>` : ""}
    <div class="ins-b${INS.detail ? " det" : ""}${xs.length ? "" : " none"}"><div class="panel ins-lp"><div class="ins-ls">${xs.length ? insList(xs) : insEmpty()}
        ${side ? `<label class="ins-side"><input type="checkbox" id="insSide" ${INS.side ? "checked" : ""}> 테스트·스크립트 폴더에서 걸린 ${side}건도 보기</label>` : ""}</div>${insBulk(xs)}</div>
      ${xs.length ? `<div class="panel ins-dp" role="region" aria-label="걸린 이유">${insDetail(xs[INS.at])}</div>` : ""}</div>`;
  v.querySelectorAll('[data-tri="some"]').forEach((c) => { c.indeterminate = true; });
  const ls = v.querySelector(".ins-ls"); ls.scrollTop = y;
  if (INS.skip) { INS.skip = false; v.querySelector(".ins-r.on")?.scrollIntoView({ block: "center" }); }
  if (mark) { const f = v.querySelector(mark) || v.querySelector(".ins-r.on .ins-rb"); f?.focus({ preventScroll: true }); if (caret !== null) f?.setSelectionRange(caret, caret); }
}
// only the right panel, keeping its scroll (the patch's layout, a link that arrived)
function insRedraw() {
  const p = $(".ins-dp"), it = INS_ALL[INS.sel]; if (!p || !it) return;
  const y = p.querySelector(".ins-d")?.scrollTop || 0; p.innerHTML = insDetail(it); p.querySelector(".ins-d").scrollTop = y;
}

/* ---------- one finding: 문제, 걸린 코드, 왜 걸렸나, 오탐인지 확인, 고치는 법, 적용된 규칙, 제외하는 경우 ---------- */
const INS_EV = { "SQL 시작": "찾은 SQL (X는 변수 자리)", "조립 방식": "값을 넣은 방식", USER: "USER 지시어", config: "찾은 설정", "호출": "찾은 호출", "사용": "찾은 코드", "대입": "찾은 코드", "인자": "넘긴 값", "명령": "실행하는 명령",
  "줄": "찾은 줄", "형식": "찾은 값", "이름": "변수 이름", timeout: "timeout 설정", Loader: "Loader 설정", weights_only: "weights_only 설정", options: "options 설정" };
function insEvidence(it) {  // what the rule found, as [label, value]
  const quality = it.cat === "quality";
  return (it.src.evidence || []).map((e) => { const m = !quality && e.match(/^([^:(){}="'…]{1,20}):\s+([^]+)$/), v = m ? m[2].replace(/^\(없음\)$/, "없음") : e;
    return [m ? INS_EV[m[1]] || m[1] : quality || !/[=({]|^(import|FROM|ADD|ENV|ARG|curl)\b/.test(e) ? "확인한 것" : "찾은 코드", v]; });
}
const INS_MONO = /[({=]|^FROM |^SELECT |^[\w.-]+$|\w+\.\w+:\d+/;
function insCode(it) {
  const fx = it.fix, marks = fx?.kind === "highlight" && fx.files?.some((f) => f.hunks?.length);
  if (marks) return lgsDiff(fx.files.map((f) => ({ ...f, hunks: f.hunks || [] })), { id: "insx", shut: INS.shut });  // every place, for code written twice
  const c = it.code; if (!c?.lines?.length) return "";
  return `<div class="ins-cd" tabindex="0" role="region" aria-label="걸린 코드">${c.lines.map((s, i) => `<div class="${c.start + i === it.line ? "hl " + it.sev : ""}"><b>${c.start + i}</b>${esc(s) || " "}</div>`).join("")}</div>`;
}
function insPatch(it) {  // the patch a quality rule can write (refactor.py → suggest.py)
  const fx = it.fix; if (!fx || fx.kind === "highlight") return fx?.note ? `<p class="ins-note">${esc(fx.note)}</p>` : "";
  const sum = (k) => fx.files.reduce((a, f) => a + f[k], 0);
  return `<div class="ins-fx"><div class="ins-fxh"><b>${fx.kind === "suggest" ? "제안 패치" : "지우는 패치"}</b><span class="num add">+${sum("add")}</span><span class="num del">−${sum("del")}</span><span class="sp"></span>
      <div class="seg" role="group" aria-label="패치 보기"><button aria-pressed="${!INS.split}" data-inssplit="0">통합</button><button aria-pressed="${INS.split}" data-inssplit="1">나란히</button></div><button class="btn sm" data-inspatch>${icon("copy")}패치 복사</button></div>
    ${fx.note || fx.kind === "suggest" ? `<p class="ins-note">${esc(fx.note || "동작은 그대로 두고 try/except로 감싸기만 합니다. except 안의 처리는 직접 채우세요.")}</p>` : ""}
    ${lgsDiff(fx.files.map((f) => ({ ...f, hunks: f.hunks || [] })), { id: "insx", split: INS.split, shut: INS.shut })}</div>`;
}
const insOriginLink = (o) => o?.sha ? `<button class="linkbtn" data-insorigin="${esc(o.sha)}" title="이 줄을 만든 머지를 Versions에서 봅니다">${icon("merge")}이 줄을 만든 머지 ${o.pr ? "#" + esc(o.pr) : esc(o.short)}</button>` : "";
function insDetail(it) {
  const t = insTxt(it), st = insState(it), l = INS.links[it.key], ig = it.src.ignored, ev = insEvidence(it), code = insCode(it), ok = `${it.file}:${it.line}`;
  if (INS_ACT && it.file && it.line && INS.origin[ok] === undefined) insOrigin(it);
  const same = INS_ALL.filter((i) => i.key === it.key && i.id !== it.id);
  return `<div class="ins-d"><button class="linkbtn ins-back" data-insback>${icon("back")}목록으로</button>
      <div class="ins-k">${insSev(it.sev)}<span class="muted">${INS_CAT[it.cat]}${it.group ? `, ${INS_KIND[it.group]}` : ""}${it.side ? ", 테스트·스크립트" : ""}</span>${st === "issue" ? `<span class="chip ok">Issue #${l.number}</span>` : st === "fp" ? `<span class="chip">오탐</span>` : ""}</div>
      <h2>${esc(t.title)}</h2>
      <div class="ins-lo">${it.file ? `<button class="loc" data-copy="${esc(insLoc(it))}" title="경로 복사">${esc(insLoc(it))}</button>` : ""}${it.target && it.cat === "quality" && it.target !== it.file ? `<span class="mono">${esc(it.target)}</span>` : ""}
        ${IN_APP && it.file && (it.file.endsWith(".py") || it.code) ? `<button class="linkbtn" data-code="${esc(it.file)}" data-line="${it.line || ""}">${icon("code")}코드 열기</button>` : ""}${it.goto ? `<button class="linkbtn" data-goto='${esc(JSON.stringify(it.goto))}'>${icon("graph")}${it.goto.tab === "state" ? "State에서 보기" : it.goto.tab === "parts" ? "Components에서 보기" : "지도에서 보기"}</button>` : ""}<span id="insOrigin">${insOriginLink(INS.origin[ok])}</span></div>
      <p class="ins-bad">${esc(t.bad)}</p>
      ${ig ? `<div class="ins-box">${icon("x")}<span><b>오탐으로 표시함</b>${ig.reason ? ` ${esc(ig.reason)}` : ""}${ig.by || ig.at ? ` <span class="muted">${esc([ig.by, ig.at].filter(Boolean).join(", "))}</span>` : ""}</span></div>` : ""}
      ${code ? `<h3>걸린 코드</h3>${code}` : ""}
      <h3>왜 걸렸나</h3><p>${esc(it.why)}</p>${same.length ? `<p class="ins-note">같은 항목으로 함께 처리하는 곳: ${same.map((i) => esc(insLoc(i))).join(", ")}</p>` : ""}
      ${ev.length ? `<table class="ins-t">${ev.map(([k, v], i) => `<tr><th scope="row">${i && ev[i - 1][0] === k ? "" : esc(k)}</th><td class="${(it.cat === "quality" ? /\.\w+:\d+$/ : INS_MONO).test(v) && !/없음/.test(v) ? "mono" : ""}">${esc(v)}</td></tr>`).join("")}</table>` : ""}
      <h3>오탐인지 확인</h3>${t.check ? `<div class="ins-box wa">${icon("info")}<span>${esc(t.check)}</span></div>` : `<div class="ins-box ok">${icon("check")}<span>코드에 그대로 적혀 있어 따로 확인할 것이 없습니다.</span></div>`}
      <h3>고치는 법</h3><p>${esc(t.fix)}</p>${insPatch(it)}
      <h3>적용된 규칙</h3><table class="ins-t"><tr><th scope="row">LangGraph Swagger 규칙</th><td>${esc(t.name)}</td></tr>${t.std.map(([s, n, name, url]) => `<tr><th scope="row">${esc(s)}</th><td><a href="${esc(url)}" target="_blank" rel="noopener">${esc(n)} ${esc(name)} ${icon("ext")}</a></td></tr>`).join("")}</table>
      <h3>이 규칙이 제외하는 경우</h3><p class="muted">${esc(t.skip)}</p></div>
    <div class="ins-act">${insActs(it, st, l)}</div>`;
}
function insActs(it, st, l) {
  if (!INS_ACT) return `<span class="muted">오탐으로 표시하거나 Issue로 등록하려면 LangGraph Swagger 앱에서 여세요.</span>`;
  const see = l ? `<button class="btn" data-insopen="${esc(l.url)}">${icon("gh")}Issue #${l.number} 보기</button>` : "";
  if (st === "fp") return `<button class="btn" data-insone="undo">고칠 곳으로 되돌리기</button>${see}`;
  if (st === "issue") return `${see}<button class="btn" data-insone="fp">오탐으로 표시</button><button class="btn ins-quiet" data-insone="undo" title="Issue를 닫았거나 지웠을 때 씁니다. GitHub의 Issue는 그대로 둡니다.">고칠 곳으로 되돌리기</button>`;
  return `<button class="btn btn-primary" data-insone="issue">${icon("gh")}${INS.mode === "copy" ? "Issue 내용 만들기" : "Issue 등록"}</button><button class="btn" data-insone="fp">오탐으로 표시</button>`;
}
// the merge (in Versions' list) that brought this line in: git blame, asked once per line
function insOrigin(it) {
  const k = `${it.file}:${it.line}`; INS.origin[k] = null;
  fetch(`/api/changes/origin?path=${encodeURIComponent(INS_PATH)}&file=${encodeURIComponent(it.file)}&line=${it.line}`).then((r) => r.json()).then((j) => {
    INS.origin[k] = j; const cur = INS_ALL[INS.sel];
    if (cur && `${cur.file}:${cur.line}` === k && $("#insOrigin")) $("#insOrigin").innerHTML = insOriginLink(j);
  }).catch(() => {});
}
function insCopyText(text, msg) {
  const ok = () => toast(msg), old = () => { const t = document.createElement("textarea"); t.value = text; t.style.cssText = "position:fixed;opacity:0"; document.body.appendChild(t); t.select(); try { document.execCommand("copy"); ok(); } catch { toast("복사하지 못했습니다"); } t.remove(); };
  navigator.clipboard?.writeText ? navigator.clipboard.writeText(text).then(ok, old) : old();
}

/* ---------- clicks and keys ---------- */
function insPickRow(id, focus) { INS.sel = +id; INS.detail = true; INS.shut.clear(); insRender(); if (focus) $(".ins-r.on .ins-rb")?.focus({ preventScroll: true }); const d = $(".ins-d"); if (d) d.scrollTop = 0; }
document.addEventListener("click", (e) => {
  if (S.tab !== "refactor" || !e.target.closest("#v-refactor")) return;
  const q = (s) => e.target.closest(s), val = (k) => q(`[data-${k}]`)?.dataset[k];
  if (q("[data-ins]")) return insPickRow(val("ins"), true);  // WebKit does not focus a clicked button; ↑ ↓ need it
  if (q("[data-insst]")) { INS.st = val("insst"); INS.at = 0; INS.sel = null; INS.detail = false; INS.chk.clear(); return insRender(); }
  if (q("[data-inssev]")) { INS.sev = val("inssev"); INS.at = 0; INS.detail = false; return insRender(); }
  if (q("[data-insreset]")) { Object.assign(INS, { sev: "all", cat: "", q: "" }); return insRender(); }
  if (q("[data-insmore]")) { INS.more.add(val("insmore")); return insRender(); }
  if (q("[data-insback]")) { INS.detail = false; insRender(); $(".ins-r.on .ins-rb")?.focus(); return; }
  if (q("[data-inssplit]")) { INS.split = val("inssplit") === "1"; localStorage.setItem("lgs-diff-split", INS.split ? "1" : "0"); return insRedraw(); }
  if (q(".ins-d [data-cfold]")) { const p = q(".cfile").dataset.path; INS.shut.has(p) ? INS.shut.delete(p) : INS.shut.add(p); return insRedraw(); }
  if (q("[data-inspatch]")) return insCopyText(lgsPatch(INS_ALL[INS.sel].fix.files), "패치를 복사했습니다. 레포 루트에서 git apply로 적용하세요");
  if (q("[data-insorigin]")) { const it = INS_ALL[INS.sel]; window.lgsChangesOpen ? lgsChangesOpen(val("insorigin"), it.file, it.line) : toast("Versions는 앱에서만 열립니다"); return; }
  if (q("[data-insopen]")) { window.open(val("insopen"), "_blank", "noopener"); return; }
  if (q("[data-insone]")) return insDo(val("insone"), [INS_ALL[INS.sel]]);
  if (q("[data-insdo]")) return val("insdo") === "clear" ? (INS.chk.clear(), insRender()) : insDo(val("insdo"), insPicked());
  if (q("[data-insrange]")) return insRange();
  if (q("[data-insexp]")) return insExpMenu(q("[data-insexp]"));
});
function insDo(what, items) { if (!items.length) return; if (what === "issue") insIssue(items); else if (what === "fp") insFp(items); else insUndo(items); }
document.addEventListener("change", (e) => {
  const t = e.target;
  if (t.id === "insSide") { INS.side = t.checked; insRender(); $("#insSide")?.focus(); }
  if (t.id === "insCat") { INS.cat = t.value; INS.at = 0; insRender(); }
  if (t.dataset?.inschk) {  // i:<row> · g:<severity>:<rule> · s:<severity>
    const [k, a, b] = t.dataset.inschk.split(":"), xs = insShown().filter((i) => k === "i" ? i.id === +a : i.sev === a && (k === "s" || i.rule === b)), on = t.dataset.tri !== "all";
    xs.forEach((i) => on ? INS.chk.add(i.key) : INS.chk.delete(i.key)); insRender();
  }
});
document.addEventListener("input", (e) => { if (e.target.id === "insQ" && !e.isComposing) { INS.q = e.target.value; INS.at = 0; insRender(); } });
document.addEventListener("compositionend", (e) => { if (e.target.id === "insQ") { INS.q = e.target.value; INS.at = 0; insRender(); } });  // Hangul: a redraw in the middle breaks the letter
document.addEventListener("keydown", (e) => {  // ↑ ↓ between rows
  const r = S.tab === "refactor" && e.target.closest?.(".ins-rb"); if (!r || (e.key !== "ArrowDown" && e.key !== "ArrowUp")) return;
  e.preventDefault();
  const rs = [...document.querySelectorAll(".ins-rb")], to = rs[rs.indexOf(r) + (e.key === "ArrowDown" ? 1 : -1)];
  if (to) { const wide = !matchMedia("(max-width: 900px)").matches; if (wide) insPickRow(to.dataset.ins, true); else to.focus(); $(".ins-rb:focus")?.scrollIntoView({ block: "nearest" }); }
});
// in the app the repo's files win over the saved map (marked or taken back since the last build); the DB is the app's current one
if (INS_ACT && (IND || RFD)) {
  const redraw = () => { window.lgsNotifyRefresh?.(); if (S.tab === "refactor" && !document.querySelector(".scrim.on")) insRender(); };
  fetch(`/api/inspection/ignore?path=${encodeURIComponent(INS_PATH)}`).then((r) => r.json()).then((j) => {
    if (!j.ignore) return;
    INS_ALL.forEach((i) => { i.src.ignored = j.ignore[i.key] || false; }); INS.db = j.db || null; redraw();
  }).catch(() => {});
  fetch(`/api/refactor/issues?path=${encodeURIComponent(INS_PATH)}`).then((r) => r.json()).then((j) => { INS.links = j.links || {}; INS.mode = j.mode || null; redraw(); }).catch(() => {});
}

/* ---------- dialogs: one shell, Esc and the dark area close it, Tab stays inside, focus goes back ---------- */
let insBackTo = null;
function insOpen(id, html) {
  let s = $("#" + id);
  if (!s) { document.body.insertAdjacentHTML("beforeend", `<div class="scrim ins-scrim" id="${id}"></div>`); s = $("#" + id); }
  if (!s.classList.contains("on")) { const a = document.activeElement; insBackTo = ["data-insone", "data-insdo", "data-insrange"].map((k) => a?.getAttribute?.(k) !== null && a?.hasAttribute?.(k) && `[${k}="${a.getAttribute(k)}"]`).find(Boolean) || null; }
  s.innerHTML = html; s.classList.add("on"); return s;
}
function insClose(id) { const s = $("#" + id); if (!s?.classList.contains("on")) return; s.classList.remove("on"); s.innerHTML = ""; ((insBackTo && $(insBackTo)) || $(".ins-r.on .ins-rb"))?.focus({ preventScroll: true }); }
const insModal = (cls, title, body, foot, ic = "") => `<div class="modal ${cls}" role="dialog" aria-modal="true" aria-label="${esc(title)}"><div class="modal-h">${ic ? icon(ic) : ""}<h2>${esc(title)}</h2><button class="icon-btn ins-x" data-insx aria-label="닫기">${icon("x")}</button></div><div class="modal-b">${body}</div>${foot ? `<div class="modal-f">${foot}</div>` : ""}</div>`;
document.addEventListener("click", (e) => { const s = e.target.closest(".ins-scrim"); if (s && (e.target === s || e.target.closest("[data-insx]"))) { if (s.id === "insIssue") BI.stop = true; insClose(s.id); } });
document.addEventListener("keydown", (e) => {
  const s = [...document.querySelectorAll(".ins-scrim.on")].pop(); if (!s) return;
  if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); if (s.id === "insIssue") BI.stop = true; insClose(s.id); }
  else if (e.key === "Tab") {
    const f = [...s.querySelectorAll("button, a[href], input, textarea, select")].filter((x) => !x.disabled && x.offsetParent), i = f.indexOf(document.activeElement);
    if (f.length && (e.shiftKey ? i <= 0 : i === f.length - 1)) { e.preventDefault(); f[e.shiftKey ? f.length - 1 : 0].focus(); }
  }
}, true);

/* ---------- 오탐으로 표시: a reason, kept in the repo ---------- */
const FP = { items: [] };
function insFp(items) {
  FP.items = items;
  const q = items.every((i) => i.cat === "quality"), s = items.every((i) => i.cat !== "quality"), one = items.length === 1 ? items[0] : null;
  const why = [...(s ? ["값이 코드 안에서만 정해짐"] : q ? ["프로젝트 밖에서 쓰고 있음", "일부러 이렇게 둔 코드", "다른 곳에서 이미 처리하고 있음"] : []), ...(q ? [] : ["다른 곳에서 이미 막고 있음", "운영에 쓰지 않는 코드"]), "직접 입력"];
  insOpen("insFp", insModal("ins-fp", `${one ? "" : items.length + "건을 "}오탐으로 표시`,
    `<p class="muted">${one ? `${esc(insTxt(one).title)}, ${esc(insLoc(one))}` : [...new Set(items.map((i) => insTxt(i).title))].slice(0, 3).map(esc).join(", ") + (new Set(items.map((i) => i.rule)).size > 3 ? " 등" : "")}</p>
     <fieldset><legend>이유</legend>${why.map((w) => `<label><input type="radio" name="insWhy" value="${esc(w)}"><span>${esc(w)}</span></label>`).join("")}</fieldset>
     <label for="insMemo" class="ins-lb">자세한 이유 <span class="muted">(직접 입력을 고르면 필수)</span></label><textarea id="insMemo" rows="2" maxlength="400"></textarea>
     <p class="ins-err" role="alert" hidden></p><p class="ins-note">이유, 작성자, 날짜를 프로젝트의 .langgraph-swagger 폴더에 저장합니다. 이 파일을 커밋하면 팀원에게도 같은 상태로 보이고, 내보낸 보고서에도 이유가 나옵니다.</p>`,
    `<button class="btn" data-insx>취소</button><button class="btn btn-primary" data-fpok>오탐으로 표시</button>`)).querySelector("input").focus();
}
async function insSave(items, on, reason) {
  const keys = [...new Set(items.map((i) => i.key))];
  const r = await (await fetch("/api/inspection/ignore", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ path: INS_PATH, keys, on, reason }) })).json();
  if (r.error) throw new Error(r.error);
  INS_ALL.forEach((i) => { i.src.ignored = r.ignore[i.key] || false; }); keys.forEach((k) => INS.chk.delete(k));
  window.lgsNotifyRefresh?.();
}
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-fpok]"); if (!b) return;
  const w = $("#insFp input:checked")?.value, memo = $("#insMemo").value.trim(), err = $("#insFp .ins-err"), bad = (t, f) => { err.textContent = t; err.hidden = false; f?.focus(); };
  if (!w) return bad("이유를 하나 고르세요.", $("#insFp input"));
  if (w === "직접 입력" && !memo) return bad("이유를 적어 주세요.", $("#insMemo"));
  b.disabled = true;
  try {
    await insSave(FP.items, true, w === "직접 입력" ? memo : memo ? `${w}: ${memo}` : w);
    INS.detail = false; insRender(); insClose("insFp"); toast(`${FP.items.length}건을 오탐으로 표시했습니다`);
  } catch (x) { b.disabled = false; bad(`저장하지 못했습니다. ${x.message}`); }
});
["input", "change"].forEach((k) => document.addEventListener(k, (e) => { const x = e.target.closest?.("#insFp")?.querySelector(".ins-err"); if (x) x.hidden = true; }));
async function insUndo(items) {  // marks come off; an issue link is only forgotten here (GitHub keeps the issue)
  const fp = items.filter((i) => i.src.ignored), iss = items.filter((i) => !i.src.ignored && INS.links[i.key]);
  try {
    if (fp.length) await insSave(fp, false, "");
    if (iss.length) {
      const keys = [...new Set(iss.map((i) => i.key))], r = await insPost({ action: "forget", keys });
      if (r.error) throw new Error(r.error);
      keys.forEach((k) => { delete INS.links[k]; INS.chk.delete(k); });
    }
    INS.detail = false; window.lgsNotifyRefresh?.(); insRender(); toast(`${items.length}건을 되돌렸습니다`);
  } catch (x) { toast(`되돌리지 못했습니다: ${x.message}`); }
}

/* ---------- 검사 범위: what was read, the vulnerability DB, what is not checked ---------- */
function insRange() {
  const rs = Object.values(INS_TXT.rules), n = (c) => rs.filter((r) => r.cat === c).length, db = INS.db, age = insDbAge(), quiet = RFD?.silenced || [];
  insOpen("insRangeDlg", insModal("ins-rg", "검사 범위", `<table class="ins-t">
      <tr><th scope="row">검사한 파일</th><td>Python 파일 ${IND.stats?.files ?? 0}개, Dockerfile, 설정 파일, 잠금 파일<br><span class="muted">코드를 읽기만 합니다. 실행하지 않고 AI도 쓰지 않습니다.</span></td></tr>
      <tr><th scope="row">규칙</th><td>${rs.length}개 (${Object.entries(INS_CAT).map(([c, l]) => `${l} ${n(c)}`).join(", ")})</td></tr>
      <tr><th scope="row">패키지 취약점 DB</th><td>${db ? `${esc(db.date)} 기준, 취약점 ${Number(db.records || 0).toLocaleString()}건${age > 30 ? `<br><b class="ins-old">${age}일 지났습니다.</b> 새로 가져오면 그 뒤에 공개된 취약점도 검사합니다.` : ""}` : "없음. 가져오면 패키지에 알려진 취약점이 있는지도 검사합니다."}${INS_ACT ? `<br><button class="linkbtn" data-insdb>${db ? "새로 가져오기" : "가져오기"}</button>` : ""}</td></tr>
      <tr><th scope="row">검사하지 않는 것</th><td><ul>${INS_TXT.not_checked.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></td></tr>
      ${quiet.length ? `<tr><th scope="row">이 프로젝트에서 판단하지 않은 규칙</th><td><ul>${quiet.map((q) => `<li><b>${esc(INS_TXT.rules[q.rule]?.title || q.title)}</b><br><span class="muted">${esc(q.why)}</span></li>`).join("")}</ul></td></tr>` : ""}</table>`,
    `<button class="btn" data-insx>닫기</button>`)).querySelector(".modal-f .btn").focus();
}
document.addEventListener("click", (e) => { if (e.target.closest("#insRangeDlg [data-insdb]")) { insClose("insRangeDlg"); insBackTo = `[data-insrange=""]`; insDb(); } });

/* ---------- 내보내기: HTML 보고서 · CSV · Markdown · SARIF (the app writes to Downloads) ---------- */
function insExpMenu(btn) {
  const m = $("#insExp");
  if (m) { m.remove(); return; }
  btn.insertAdjacentHTML("afterend", `<div class="ins-menu" id="insExp" role="menu">
    ${INS_ACT ? [["html", "HTML 보고서", "보안성 검토 제출용. 적용 기준, 기준 대응표, 오탐 사유 포함"], ["csv", "CSV", "엑셀에서 열기"], ["md", "Markdown 체크리스트", "Issue나 위키에 붙여 넣기"], ["sarif", "SARIF 2.1.0", "GitHub code scanning, SonarQube로 가져가기"]].map(([f, t, s]) =>
      `<button role="menuitem" data-insfmt="${f}"><b>${t}</b><span>${s}</span></button>`).join("")
      : `<p>앱에서 열면 파일로 저장합니다. 터미널: <span class="mono">langgraph-swagger inspect --html report.html --sarif report.sarif</span></p>`}
    <label class="ins-side"><input type="checkbox" id="insExpSide" ${INS.side ? "checked" : ""}> 테스트·스크립트 포함</label></div>`);
  $("#insExp button")?.focus();
}
const insExport = async (body) => {
  try {
    const r = await (await fetch("/api/inspection/export", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ path: INS_PATH, data: IND, refactor: RFD, git: M.meta.git || "", ...body }) })).json();
    if (r.error) throw new Error(r.error);
    toast(`다운로드 폴더에 저장했습니다 · ${r.file.split(/[\\/]/).pop()}`);
  } catch (err) { toast(`내보내지 못했습니다: ${err.message}`); }
};
document.addEventListener("click", (e) => {
  const f = e.target.closest("[data-insfmt]");
  if (!f) { if (!e.target.closest("#insExp, [data-insexp]")) $("#insExp")?.remove(); return; }
  const side = $("#insExpSide")?.checked; $("#insExp")?.remove(); $("[data-insexp]")?.focus(); insExport({ fmt: f.dataset.insfmt, side });
});
document.addEventListener("keydown", (e) => {
  const m = $("#insExp"); if (!m) return;
  if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); m.remove(); $("[data-insexp]")?.focus(); }
  const bs = [...m.querySelectorAll("button, input")], i = bs.indexOf(document.activeElement);
  if (i >= 0 && (e.key === "ArrowDown" || e.key === "ArrowUp")) { e.preventDefault(); bs[(i + (e.key === "ArrowDown" ? 1 : -1) + bs.length) % bs.length].focus(); }
}, true);

/* ---------- 취약점 DB: the OSV PyPI all.zip, brought in as a file (closed network) ---------- */
function insDb(msg = "") {
  const db = INS.db, age = insDbAge();
  insOpen("insDlg", insModal("ins-dbm", "패키지 취약점 DB 가져오기", `
      <p class="ins-box${db && age <= 30 ? " ok" : " wa"}">${icon(db && age <= 30 ? "check" : "info")}<span>${db ? `<b>${esc(db.date)}</b> 기준, 취약점 ${Number(db.records || 0).toLocaleString()}건 (가져온 날 ${esc(db.imported || "")})${age > 30 ? `. <b>${age}일 지났습니다</b>` : ""}` : "가져온 DB가 없어 패키지 취약점은 검사하지 않았습니다. 나머지 항목은 그대로 검사합니다."}</span></p>
      <ol class="ins-steps"><li>인터넷이 되는 PC에서 <span class="mono">https://osv-vulnerabilities.storage.googleapis.com/PyPI/all.zip</span>을 받습니다(약 40MB, 매일 갱신).</li>
        <li>USB나 내부 공유로 이 PC에 옮깁니다.</li><li>아래에서 파일을 고르거나 경로를 넣고 가져온 뒤, 다시 분석합니다.</li></ol>
      <label for="insDbPath">all.zip 경로</label><div class="ins-dbrow"><input id="insDbPath" placeholder="${IS_MAC ? "~/Downloads/all.zip" : "C:\\Users\\me\\Downloads\\all.zip"}" autocomplete="off">
        ${IS_MAC ? `<button class="btn" data-insdbpick>파일 선택</button>` : ""}</div>
      ${msg}`, `<button class="btn" data-insx>닫기</button><button class="btn btn-primary" data-insdbgo>가져오기</button>`, "lock")).querySelector("#insDbPath").focus();
}
async function insDbImport(body) {
  const go = $("[data-insdbgo]"); if (go) { go.disabled = true; go.textContent = "가져오는 중…"; }
  try {
    const r = await (await fetch("/api/osv/import", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ path: INS_PATH, ...body }) })).json();
    if (r.cancelled) { insDb(); return; }
    if (r.error) throw new Error(r.error);
    INS.db = r.db; window.lgsNotifyRefresh?.(); if (S.tab === "refactor") insRender();
    insDb(`<p class="ins-box ok">${icon("check")}<span>가져왔습니다(${esc(r.db.date)}, ${Number(r.db.records).toLocaleString()}건). 다시 분석하면 패키지 결과에 반영됩니다. <button class="btn sm" data-insrebuild>다시 분석</button></span></p>`);
  } catch (err) { insDb(`<p class="ins-err" role="alert">${esc(err.message)}</p>`); }
}
document.addEventListener("click", (e) => {
  const q = (s) => e.target.closest(s);
  if (!q("#insDlg")) return;
  if (q("[data-insdbpick]")) { insDbImport({ pick: true }); return; }
  if (q("[data-insdbgo]")) { const p = $("#insDbPath").value.trim(); if (!p) { toast("all.zip 경로를 입력하세요"); return; } insDbImport({ file: p }); return; }
  if (q("[data-insrebuild]")) { fetch("/api/build", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ path: INS_PATH }) }); insClose("insDlg"); toast("다시 분석합니다"); }
});

/* ---------- GitHub Issue: nothing is filed until the user picked the items, saw the drafts and pressed the
   final button. One finding = the editable preview (title / body). Several = one issue each (every draft can be
   opened and edited) or one checklist; duplicates skipped, failures kept. ---------- */
const BI_MAX = 200;  // one request (app.py); a checklist of this many fits an issue
const BI = { items: [], rest: 0, plan: null, mode: "each", st: {}, run: false, stop: false, open: new Set(), dupOk: false };
const insPost = (b) => fetch("/api/inspection/issue", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ path: INS_PATH, ...b }) }).then((r) => r.json());
const insPick = (i) => ({ key: i.key, rule: i.rule, severity: i.sev, file: i.file, line: i.line, why: i.why, evidence: i.src.evidence, code: i.code, target: i.target, group: i.group, fix: i.fix,
  also: INS_ALL.filter((x) => x.key === i.key && x.id !== i.id).map(insLoc) });
async function insIssue(items) {
  items = [...new Map(items.map((i) => [i.key, i])).values()];  // lines that share a key are one item
  const rest = items.length - BI_MAX; items = items.slice(0, BI_MAX);
  Object.assign(BI, { items, rest: Math.max(rest, 0), plan: null, mode: items.length > 30 ? "summary" : "each", st: {}, run: false, stop: false, open: new Set(), dupOk: false });
  const wait = insModal("ins-bi", "GitHub Issue 등록", `<p class="muted">내용을 만들고 이미 등록한 Issue가 있는지 찾는 중…</p>`, "", "gh"), s = insOpen("insIssue", wait);
  s.querySelector("[data-insx]").focus();
  try {
    const p = await insPost({ action: "plan", items: items.map(insPick), git: M.meta.git || "" });
    if (p.error) throw new Error(p.error);
    if (BI.items !== items || !s.classList.contains("on")) return;  // closed meanwhile
    BI.plan = p;
    Object.entries(p.dups || {}).forEach(([k, v]) => { INS.links[k] = v; BI.st[k] = { s: "dup", link: v }; });
    if (p.mode !== "api" && items.length > 1) BI.mode = "summary";
    biDraw();
  } catch (err) { s.querySelector(".modal-b").innerHTML = `<p class="ins-err" role="alert">내용을 만들지 못했습니다: ${esc(err.message)}</p>`; }
}
const BI_ST = { wait: ["등록 전", ""], go: ["만드는 중…", "go"], ok: ["등록함", "ok"], dup: ["이미 있음", "dup"], bad: ["실패", "bad"] };
const biDraft = (key) => BI.plan.drafts.find((x) => x.key === key);
// keep what the user typed in a draft across redraws
function biKeep() {
  $("#insIssue")?.querySelectorAll("[data-bit]").forEach((x) => { const d = biDraft(x.dataset.bit); if (d) d.title = x.value; });
  $("#insIssue")?.querySelectorAll("[data-bib]").forEach((x) => { const d = biDraft(x.dataset.bib); if (d) d.body = x.value; });
  if ($("#biTitle")) { BI.plan.summary.title = $("#biTitle").value; BI.plan.summary.body = $("#biBody").value; }
}
const biNotes = (p, many) => (p.why ? `<p class="ins-box">${icon("info")}<span>${esc(p.why)}${many && p.mode === "url" ? " 여러 건은 하나로 묶어 엽니다." : ""}</span></p>` : "") + (p.dup_error ? `<p class="ins-box wa">${icon("info")}<span>이미 등록한 Issue가 있는지 확인하지 못했습니다: ${esc(p.dup_error)}</span></p>` : "");
const biFoot = (p) => `<p class="ins-note">비밀 값으로 보이는 값은 가렸습니다.${p.mode === "api" ? ` 라벨 <span class="mono">lgs:inspection</span>, <span class="mono">severity:*</span>를 붙입니다(권한이 없으면 생략).` : ""} 본문 끝에 중복을 확인하는 숨은 표시가 붙습니다.</p>`;
function biOne() {
  const p = BI.plan, it = BI.items[0], d = biDraft(it.key), st = BI.st[it.key] || {}, dup = st.s === "dup" && !BI.dupOk ? st.link : null;
  const s = insOpen("insIssue", insModal("ins-bi", p.mode === "copy" ? "Issue 내용" : "GitHub Issue 등록", `${p.repo ? `<p class="muted">${esc(p.repo)}</p>` : ""}
      ${dup ? `<div class="ins-box wa" role="status">${icon("info")}<span><b>이 항목의 열린 Issue가 이미 있습니다.</b> <button class="linkbtn" data-insdup="${esc(dup.url)}">#${dup.number} ${esc(dup.title || "")}</button><br><button class="btn sm" data-bidupok>그래도 새로 만들기</button></span></div>` : ""}
      ${biNotes(p)}<label for="biT1">제목</label><input id="biT1" data-bit="${esc(it.key)}" value="${esc(d.title)}" autocomplete="off">
      <label for="biB1">내용 <span class="muted">(Markdown)</span></label><textarea id="biB1" data-bib="${esc(it.key)}" spellcheck="false" rows="18">${esc(d.body)}</textarea>${biFoot(p)}`,
    `<button class="btn ins-left" data-bicopy>${icon("copy")}내용 복사</button><button class="btn" data-insx>취소</button>${p.mode === "api" ? (dup ? "" : `<button class="btn btn-primary" data-bigo>${icon("gh")}등록</button>`) : p.mode === "url" ? `<button class="btn btn-primary" data-biurl>${icon("ext")}브라우저에서 열기</button>` : ""}`, "gh"));
  s.querySelector(dup ? "[data-insdup]" : "#biT1").focus();
}
function biDraw() {
  if (!BI.plan) return;
  biKeep();
  if (BI.items.length === 1) return biOne();
  const p = BI.plan, n = BI.items.length, todo = BI.items.filter((i) => BI.st[i.key]?.s !== "dup" && BI.st[i.key]?.s !== "ok");
  const cnt = (k) => Object.values(BI.st).filter((x) => x.s === k).length, done = cnt("ok"), bad = cnt("bad"), dupN = cnt("dup");
  const each = BI.mode === "each", started = Object.values(BI.st).some((x) => x.s === "ok" || x.s === "bad" || x.s === "go");
  const rows = BI.items.map((it) => { const st = BI.st[it.key] || { s: "wait" }, [t, c] = BI_ST[st.s], d = biDraft(it.key), op = BI.open.has(it.key), edit = !started && st.s !== "dup";
    return `<tr class="${op ? "open" : ""}"><td><button class="bi-x" data-biopen="${esc(it.key)}" aria-expanded="${op}" aria-label="${esc(insLoc(it))} 내용 ${op ? "접기" : "펼치기"}">${icon("chev")}</button></td>
      <td>${insSev(it.sev)}</td><td><b class="bi-tt">${esc(insTxt(it).title)}</b><span class="mono muted">${esc(insLoc(it))}</span></td>
      <td class="bi-st ${c}">${st.link ? `<button class="linkbtn" data-insdup="${esc(st.link.url)}">#${st.link.number}</button> ` : ""}${t}${st.err ? `<span class="muted"> ${esc(st.err)}</span>` : ""}</td></tr>
      ${op ? `<tr class="bi-ed"><td></td><td colspan="3"><label>제목<input data-bit="${esc(it.key)}" value="${esc(d.title)}" ${edit ? "" : "readonly"} autocomplete="off"></label>
        <label>내용 (Markdown)<textarea data-bib="${esc(it.key)}" rows="10" spellcheck="false" ${edit ? "" : "readonly"}>${esc(d.body)}</textarea></label></td></tr>` : ""}`; }).join("");
  const primary = p.mode === "api" ? (BI.run ? `<button class="btn" data-bistop>멈추기</button>` : bad ? `<button class="btn btn-primary" data-bigo>${icon("redo")}실패한 ${bad}건 다시</button>`
      : !each || todo.length ? `<button class="btn btn-primary" data-bigo>${icon("gh")}${each ? `${todo.length}개 등록` : "하나로 등록"}</button>` : "")
    : p.mode === "url" ? `<button class="btn btn-primary" data-biurl>${icon("ext")}브라우저에서 열기</button>` : "";
  const top = $("#insIssue .modal-b")?.scrollTop || 0;
  const s = insOpen("insIssue", insModal("ins-bi", `GitHub Issue 등록, ${n}건`, `${p.repo ? `<p class="muted">${esc(p.repo)}</p>` : ""}${BI.rest ? `<p class="ins-box wa">${icon("info")}<span>한 번에 ${BI_MAX}건까지 등록합니다. 나머지 ${BI.rest}건은 고칠 곳에 남습니다.</span></p>` : ""}${biNotes(p, true)}
      <div class="seg bi-mode" role="group" aria-label="등록 방식"><button aria-pressed="${each}" data-bimode="each" ${p.mode !== "api" || started ? "disabled" : ""}>한 건씩 ${n}개</button><button aria-pressed="${!each}" data-bimode="summary" ${started ? "disabled" : ""}>하나로 묶기</button></div>
      ${each ? `<div class="bi-hint"><span>${n > 30 && !started ? "30건이 넘어 GitHub의 생성 제한에 걸릴 수 있습니다. 하나로 묶기를 권장합니다." : "행을 펼치면 내용을 보고 고칠 수 있습니다."}${dupN ? ` 이미 있는 ${dupN}건은 건너뜁니다.` : ""}</span>${started ? "" : `<button class="linkbtn" data-biall>${BI.open.size === n ? "모두 접기" : "모두 펼치기"}</button>`}</div>
        <div class="bi-tbl"><table><tbody>${rows}</tbody></table></div>
        ${started ? `<div class="bi-prog"><span style="width:${Math.round(100 * (done + dupN) / n)}%"></span></div><p class="ins-note" role="status">등록 ${done}, 건너뜀 ${dupN}, 실패 ${bad} / ${n}건${BI.run ? ". 한 건마다 1초씩 쉽니다" : ""}</p>` : ""}`
        : `<label for="biTitle">제목</label><input id="biTitle" value="${esc(p.summary.title)}" autocomplete="off"><label for="biBody">내용 <span class="muted">(Markdown)</span></label><textarea id="biBody" spellcheck="false" rows="16">${esc(p.summary.body)}</textarea>
        ${dupN ? `<p class="ins-box wa">${icon("info")}<span>이미 Issue가 있는 ${dupN}건도 들어 있습니다. 필요 없으면 내용에서 지우세요.</span></p>` : ""}`}${biFoot(p)}`,
    `<button class="btn ins-left" data-bicopy>${icon("copy")}내용 복사</button><button class="btn" data-bicsv>CSV 저장</button><button class="btn" data-insx>${started && !BI.run ? "닫기" : "취소"}</button>${primary}`, "gh"));
  s.querySelector(".modal-b").scrollTop = top;
  if (!s.contains(document.activeElement) || document.activeElement === document.body) s.querySelector("[data-bigo], [data-bistop], [data-biurl], .modal-f [data-insx]")?.focus({ preventScroll: true });
}
const biFiled = (keys, r) => keys.forEach((k) => { INS.links[k] = { number: r.number, url: r.url }; INS.chk.delete(k); });
async function biRun() {
  biKeep();
  const p = BI.plan, one = BI.items.length === 1, sum = BI.mode === "summary" && !one;
  const create = async (b) => { const r = await insPost({ action: "create", ...b }); if (r.error) throw new Error(r.error); return r; };
  BI.run = true; BI.stop = false;
  if (one || sum) {  // one press, one issue
    const it = BI.items[0], d = one ? biDraft(it.key) : p.summary, keys = BI.items.map((i) => i.key), go = $("[data-bigo]");
    if (go) { go.disabled = true; go.innerHTML = `${icon("gh")}등록하는 중…`; }
    try {
      const r = await create({ keys, title: d.title, body: d.body, severity: one ? it.sev : "" });
      biFiled(keys, r); INS.detail = false; insRender(); insClose("insIssue"); window.lgsNotifyRefresh?.();
      toast(`Issue #${r.number}을 등록했습니다${r.labeled ? "" : " (라벨 권한이 없어 라벨은 생략)"}`);
    } catch (err) { toast(`등록하지 못했습니다: ${err.message}`); if (go?.isConnected) { go.disabled = false; go.innerHTML = `${icon("gh")}${one ? "등록" : "하나로 등록"}`; } }
    BI.run = false; return;
  }
  BI.open.clear();
  for (const it of BI.items) {
    if (BI.stop) break;
    const st = BI.st[it.key]; if (st?.s === "dup" || st?.s === "ok") continue;
    BI.st[it.key] = { s: "go" }; biDraw();
    const d = biDraft(it.key);
    try { const r = await create({ keys: [it.key], title: d.title, body: d.body, severity: it.sev }); BI.st[it.key] = { s: "ok", link: { number: r.number, url: r.url } }; biFiled([it.key], r); }
    catch (err) { BI.st[it.key] = { s: "bad", err: err.message }; }
    if (!BI.stop) { biDraw(); await new Promise((res) => setTimeout(res, 1100)); }
  }
  BI.run = false; INS.detail = false;
  if ($("#insIssue")?.classList.contains("on")) biDraw();
  if (S.tab === "refactor") insRender();
  window.lgsNotifyRefresh?.();
  const n = (k) => Object.values(BI.st).filter((x) => x.s === k).length;
  toast(`Issue ${n("ok")}개를 등록했습니다${n("bad") ? `. 실패한 ${n("bad")}건은 다시 보낼 수 있습니다` : ""}`);
}
const biPicked = () => { biKeep(); return BI.items.length === 1 ? biDraft(BI.items[0].key) : BI.plan.summary; };
document.addEventListener("click", (e) => {
  const q = (s) => e.target.closest(s);
  if (!q("#insIssue") || !BI.plan) return;
  if (q("[data-insdup]")) { window.open(q("[data-insdup]").dataset.insdup, "_blank", "noopener"); return; }
  if (q("[data-bidupok]")) { BI.dupOk = true; delete BI.st[BI.items[0].key]; biDraw(); return; }
  if (q("[data-biopen]")) { const k = q("[data-biopen]").dataset.biopen; biKeep(); BI.open.has(k) ? BI.open.delete(k) : BI.open.add(k); biDraw(); $(`[data-biopen="${CSS.escape(k)}"]`)?.focus(); return; }
  if (q("[data-biall]")) { biKeep(); if (BI.open.size === BI.items.length) BI.open.clear(); else BI.items.forEach((i) => BI.open.add(i.key)); biDraw(); $("[data-biall]")?.focus(); return; }
  if (q("[data-bimode]")) { const m = q("[data-bimode]").dataset.bimode; biKeep(); BI.mode = m; biDraw(); $(`[data-bimode="${m}"]`)?.focus(); return; }
  if (q("[data-bistop]")) { BI.stop = true; return; }
  if (q("[data-bigo]")) { if (!BI.run) { BI.items.forEach((i) => { if (BI.st[i.key]?.s === "bad") delete BI.st[i.key]; }); biRun(); } return; }
  if (q("[data-bicopy]")) { const t = biPicked(); insCopyText(`# ${t.title}\n\n${t.body}\n`, "내용을 복사했습니다"); return; }
  if (q("[data-bicsv]")) { const keys = new Set(BI.items.map((i) => i.key)), cut = (d) => d && { ...d, items: d.items.filter((i) => keys.has(i.key)) }; insExport({ fmt: "csv", side: true, data: cut(IND), refactor: cut(RFD) }); return; }
  if (q("[data-biurl]")) {  // GitHub without a connection: the prefilled page (full text on the clipboard)
    const t = biPicked(), u = new URL(BI.plan.url), marks = BI.items.map((i) => `<!-- lgs:inspection ${i.key} -->`).join("\n");
    let body = t.body, cut = false;
    u.searchParams.set("title", t.title);
    for (;;) {  // GitHub refuses new-issue URLs past ~8 KB
      u.searchParams.set("body", `${body}${cut ? "\n\n…(전체 내용은 클립보드에 있습니다)" : ""}\n\n${marks}`);
      if (u.href.length <= 7600 || body.length < 200) break;
      body = body.slice(0, Math.floor(body.length * 0.8)); cut = true;
    }
    navigator.clipboard?.writeText?.(`# ${t.title}\n\n${t.body}\n\n${marks}\n`).catch(() => {});
    window.open(u.href, "_blank", "noopener"); insClose("insIssue"); toast(cut ? "내용이 길어 일부만 채웠습니다. 전체 내용은 복사했습니다" : "브라우저에서 새 Issue 화면을 엽니다");
  }
});
if (!document.getElementById("i-gh")) document.body.insertAdjacentHTML("beforeend", `<svg width="0" height="0" style="position:absolute" aria-hidden="true"><defs>
  <symbol id="i-gh" viewBox="0 0 24 24"><path fill="currentColor" stroke="none" d="M12 .297c-6.63 0-12 5.373-12 12 0 5.303 3.438 9.8 8.205 11.385.6.113.82-.258.82-.577 0-.285-.01-1.04-.015-2.04-3.338.724-4.042-1.61-4.042-1.61C4.422 18.07 3.633 17.7 3.633 17.7c-1.087-.744.084-.729.084-.729 1.205.084 1.838 1.236 1.838 1.236 1.07 1.835 2.809 1.305 3.495.998.108-.776.417-1.305.76-1.605-2.665-.3-5.466-1.332-5.466-5.93 0-1.31.465-2.38 1.235-3.22-.135-.303-.54-1.523.105-3.176 0 0 1.005-.322 3.3 1.23.96-.267 1.98-.399 3-.405 1.02.006 2.04.138 3 .405 2.28-1.552 3.285-1.23 3.285-1.23.645 1.653.24 2.873.12 3.176.765.84 1.23 1.91 1.23 3.22 0 4.61-2.805 5.625-5.475 5.92.42.36.81 1.096.81 2.22 0 1.606-.015 2.896-.015 3.286 0 .315.21.69.825.57C20.565 22.092 24 17.592 24 12.297c0-6.627-5.373-12-12-12"/></symbol></defs></svg>`);
