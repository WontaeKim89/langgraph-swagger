/* ---------- the run screen's 환경변수 tab: which values a run needs, where each comes from, filling them ----------
   Served inside run_view.js's page only. The app answers names, filled or not, and the source: a value goes from an
   input to the app once and is never sent back. Every piece of the tab is redrawn by itself, so an answer that
   arrives while another value is being typed does not take it away. */
const EV = { find: null, finding: false, paste: false, edit: "", open: {}, note: "", err: "", want: false, off: false, more: false, busy: Promise.resolve(), later: 0 };
const evRows = () => RUN.st?.env?.rows || [];
const evNeed = () => evRows().filter(r => r.required === true);
const evUnsure = () => evRows().filter(r => r.required == null && !r.from);  // empty, and the code does not say whether that is fine
const evLeft = () => evNeed().filter(r => !r.from);
const EV_GROUP = { llm: ["LLM", "llm"], db: ["DB", "schema"], api: ["외부 API", "plug"], trace: ["추적", "clock"], etc: ["기타", "field"] };
const EV_MAC = /Mac/.test(navigator.platform);

function evTake(j) {  // the app's answer to any change
  if (j.env) RUN.st.env = j.env;
  EV.err = j.error || "";
  clearTimeout(EV.later);
  if (RUN.conn && RUN.conn.stamp !== RUN.st.env?.stamp) EV.later = setTimeout(() => runCheck(true), 600);  // other values may name other addresses
  runDraw();
}
const evDo = (name, body) => EV.busy = EV.busy.then(async () => { const j = await runApi(name, body || {}); evTake(j); return j; });
async function evFind() {
  if (EV.finding) return;
  EV.finding = true; runDraw();
  const j = await runApi("envfind", {});
  EV.finding = false;
  if (j.error) { EV.err = j.error; EV.find ||= { files: [], slow: [], refused: [], need: 0 }; } else EV.find = j;
  runDraw();
}
function evSave(input, next) {
  const name = input.dataset.rxval, value = input.value, r = [...evRows(), ...RUN.st.env.extra].find(x => x.name === name);
  if (!r || !value.trim()) return;
  input.value = ""; EV.edit = ""; EV.note = "";
  r.from = "typed";  // shown at once; the app's answer replaces it
  evDo("envset", { name, value });
  runDraw();
  if (next) { const row = $(`[data-seg="${CSS.escape("v:" + name)}"]`); let x = row; while ((x = x?.nextElementSibling) && !x.querySelector("input[data-rxval]")); (x?.querySelector("input[data-rxval]") || row?.querySelector("button"))?.focus(); }
}

// ---- the pieces: [id, html]
const evFrom = { typed: () => ["직접 입력", "이 화면에서 넣은 값"], file: () => [RUN.st.env.file?.label.split("/").pop() || ".env", `연결한 파일 ${RUN.st.env.file?.label || ""}`], own: () => ["프로젝트 .env", "프로젝트 폴더의 .env"], env: () => ["이 PC", "PC 에 설정된 환경변수"] };
function evRow(r, first) {
  const done = r.from && EV.edit !== r.name, n = esc(r.name), [src, tip] = r.from ? evFrom[r.from]() : [];
  const words = r.extra ? "" : `${needTags(r, "env")}${defOf(r, 40)}`;
  return `<div class="ev ${r.from ? "f" : r.required ? "e" : ""}"><span class="st">${icon(r.from ? "check" : r.required ? "warn" : "field")}</span><div class="nm" data-terms><b>${n}</b> ${first ? one(words) : words}</div>${done
    ? `<span class="ebox done"><span class="dots" role="img" aria-label="채워짐">••••••••</span><span class="fro" title="${esc(tip)}">${esc(src)}</span><button type="button" class="icon-btn sm" data-ev="edit" data-name="${n}" title="바꾸기" aria-label="${n} 바꾸기">${icon("pen")}</button>${r.from === "typed" ? `<button type="button" class="icon-btn sm" data-ev="drop" data-name="${n}" title="지우기" aria-label="${n} 지우기">${icon("trash")}</button>` : ""}</span>`
    : `<span class="ebox"><input type="password" data-rxval="${n}" autocomplete="new-password" autocapitalize="off" spellcheck="false" data-1p-ignore data-lpignore="true" aria-label="${n} 값" placeholder="${r.from ? "새 값" : "값 입력"}">${r.from ? `<button type="button" class="icon-btn sm" data-ev="cancel" title="취소" aria-label="바꾸기 취소">${icon("x")}</button>` : ""}</span>`}</div>`;
}
function evTop() {
  const need = evNeed(), left = evLeft().length, n = need.length, ok = n - left, rows = evRows(), open = evUnsure().length + RUN.st.env.made.length;
  const say = !n ? "꼭 필요하다고 확인된 값은 없습니다" : left ? `꼭 필요한 값 ${n}개 중 ${ok}개를 채웠습니다` : `꼭 필요한 값 ${n}개를 모두 채웠습니다`;
  const chip = left ? `<span class="chip warn">${left}개 남음</span>` : n && !open ? `<span class="chip ok">${icon("check")}준비됨</span>` : rows.length ? `<span class="chip">코드가 읽는 이름 ${rows.length}개 중 ${rows.filter(r => r.from).length}개 채워짐</span>` : "";
  return `<div class="ehd"><div class="r"><b>${say}</b>${chip}</div>${n ? `<div class="ebar ${left ? "" : "ok"}" role="progressbar" aria-label="채운 값" aria-valuemin="0" aria-valuemax="${n}" aria-valuenow="${ok}"><i style="width:${ok / n * 100}%"></i></div>` : ""}</div>`;
}
function evTold() {
  const left = evLeft(), out = [], un = RUN.conn && !RUN.want ? runUnseen().length : 0;
  if (EV.err) out.push(`<p class="callout bad" role="alert">${icon("warn")}<span>${esc(EV.err)}</span></p>`);
  if (RUN.st.env.lost) out.push(`<div class="callout warn">${icon("warn")}<div>${RUN.st.env.store === "keychain" ? "키체인" : "저장한 파일"}에서 값을 읽지 못했습니다. <button type="button" class="linkbtn" data-ev="again">다시 읽기</button></div></div>`);
  if (EV.want && left.length) out.push(`<div class="callout warn rx-want" role="alert"><div><b>꼭 필요한 값 ${left.length}개가 비어 있습니다</b><p class="mono">${left.slice(0, 6).map(r => esc(r.name)).join(", ")}${left.length > 6 ? ` 외 ${left.length - 6}개` : ""}</p><p>비워 둔 채 실행하면 이 값을 쓰는 곳에서 멈출 수 있습니다.</p><div class="rx-btns"><button type="button" class="btn btn-primary" id="evFill" data-ev="fill">값 채우기</button><button type="button" class="btn" data-ev="empty-run">비워 둔 채 실행</button></div></div></div>`);
  if (EV.note) out.push(`<p class="callout" role="status">${icon("check")}<span>${EV.note}</span></p>`);
  if (un) out.push(`<div class="callout warn">${icon("plug")}<div>처음 보는 주소 ${un}개는 <b>연결</b>에서 승인해야 접속합니다. 값을 바꿔 주소가 달라지면 다시 승인합니다. <button type="button" class="linkbtn" data-rx="conn">연결 보기</button></div></div>`);
  return out.length ? `<div class="etold">${out.join("")}</div>` : "";
}
const evBlocked = (xs) => `<div class="fr note"><span class="rx-warn">${icon("warn")}</span><small><b class="mono">${xs.map(esc).join(", ")}</b> 폴더를 읽지 못했습니다. ${EV_MAC ? "macOS 가 폴더 접근을 묻고 있으면 허용한 뒤 다시 찾으세요. 거절했다면 시스템 설정 › 개인정보 보호 및 보안 › 파일 및 폴더에서 LangGraph Swagger 를 켜세요." : "폴더 권한을 확인한 뒤 다시 찾으세요."}</small></div>`;
function evSrc() {
  const e = RUN.st.env, f = e.file, s = EV.find;
  if (EV.paste) return `<div class="epst"><textarea id="evPaste" aria-label="환경변수 여러 줄" placeholder="NAME=값&#10;OTHER_NAME=값" spellcheck="false" autocomplete="off"></textarea><div class="r"><button type="button" class="btn btn-primary sm" data-ev="paste-ok">이름에 맞춰 채우기</button><button type="button" class="btn sm" data-ev="paste">취소</button><span class="muted">목록에 없는 이름도 실행에 넘깁니다</span></div></div>`;
  if (f && !f.why) return `<div class="esrc"><div class="fr on"><span class="acc">${icon("link")}</span><span class="t"><b title="${esc(f.folder)}">${esc(f.label)}</b><small>실행할 때마다 이 파일에서 읽습니다. 고치지 않습니다</small></span><button type="button" class="btn sm" data-ev="unlink">연결 끊기</button></div></div>`;
  const lost = f ? `<div class="fr bad" id="rxLost" role="alert" tabindex="-1"><span class="rx-bad">${icon("warn")}</span><span class="t"><b title="${esc(f.folder)}">${esc(f.label)}</b><small>연결한 파일을 읽지 못했습니다. ${esc(f.why)}.${f.denied && EV_MAC ? " macOS 가 폴더 접근을 묻고 있으면 허용하세요." : ""}</small></span><button type="button" class="btn sm" data-ev="unlink">연결 끊기</button></div>` : "";
  const own = e.own && !f ? `<div class="fr on"><span class="acc">${icon("file")}</span><span class="t"><b>프로젝트 폴더의 .env</b><small>실행할 때마다 이 파일에서 읽습니다. 고치지 않습니다</small></span>${EV.more ? "" : `<button type="button" class="btn sm" data-ev="more">다른 .env 연결</button>`}</div>` : "";
  if (own && !EV.more) return `<div class="esrc">${own}</div>`;
  const list = s?.files || [], title = EV.finding ? "같은 레포의 .env 를 찾는 중입니다" : !s ? "" : list.length ? `같은 레포의 .env ${list.length}개를 찾았습니다` : "같은 레포의 폴더에서 .env 를 찾지 못했습니다";
  return `<div class="esrc">${lost}${own}<div class="t0">${icon("search")}<b>${title}</b><button type="button" class="icon-btn sm" data-ev="find" title="다시 찾기" aria-label="다시 찾기" ${EV.finding ? "disabled" : ""}>${icon("redo")}</button></div>
    ${list.map((x, i) => `<div class="fr"><span class="muted">${icon("file")}</span><span class="t"><b title="${esc(x.folder)}">${esc(x.label)}</b><small>${[x.branch && esc(x.branch), x.at && `${esc(relTime(new Date(x.at * 1000).toISOString()))} 수정`, x.why ? esc(x.why) : s.need ? `필요한 ${s.need}개 중 <b>${x.has}개</b> 있음` : s.reads && `코드가 읽는 이름 ${s.reads}개 중 <b>${x.reads}개</b> 있음`].filter(Boolean).join(" · ")}</small></span>${x.why ? "" : `<button type="button" class="btn sm${i || f ? "" : " btn-primary"}" data-ev="link" data-id="${esc(x.id)}" aria-label="${esc(x.label)} 연결">연결</button>`}</div>`).join("")}
    ${s && (s.slow.length || s.refused.length) ? evBlocked([...s.slow, ...s.refused]) : ""}
    <div class="fr"><span></span><small>${s && !s.repo && !EV.finding ? "이 프로젝트 폴더는 git 레포가 아니라 후보를 찾을 수 없습니다. " : ""}목록에 없으면 직접 고를 수 있습니다</small><button type="button" class="btn sm" data-ev="pick">다른 파일</button></div></div>`;
}
const evFold = (key, title, n) => `<div class="eg"><button type="button" class="btn sm" data-ev="fold" data-key="${key}" aria-expanded="${!!EV.open[key]}">${EV.open[key] ? "접기" : "펼치기"}</button>${title} <span class="muted num">${n}</span></div>`;
function evFoot() {
  const e = RUN.st.env, mac = e.store === "keychain";
  return `<div class="eft"><label><input type="checkbox" id="evKeep" ${e.keep ? "checked" : ""}><span>직접 입력한 값을 ${mac ? "이 Mac의 키체인에 저장" : "이 PC에 저장"}${mac ? "" : `<small>내 계정만 읽을 수 있는 파일이지만 <b>암호화되지 않습니다</b></small>`}</span></label><span class="muted">${e.keep ? "다음에도 채워집니다" : "앱을 끄면 지워집니다"}</span></div>`;
}
const EV_SAFE = `<details class="rx-safe"><summary>${icon("lock")}값을 다루는 방법과 막지 못하는 것</summary>
  <b>지키는 것</b><ul><li>값은 화면으로 다시 보내지 않습니다. 이 화면이 받는 것은 이름, 채워졌는지, 어디서 왔는지입니다</li><li>연결한 .env 는 읽기만 합니다. 앱이 기억하는 것은 파일 위치입니다</li><li>실행 기록과 오류 문구에서 .env 와 직접 입력한 값을 가립니다. <code>1</code>, <code>true</code>, <code>info</code> 처럼 흔한 짧은 값은 변수 이름 옆에 있을 때만 가립니다</li><li>주소의 서버 이름과 포트는 승인할 때 봐야 하므로 가리지 않습니다</li><li>채팅의 AI 에게는 .env 를 여는 도구를 주지 않습니다</li></ul>
  <b>막지 못합니다</b><ul><li>값은 내 에이전트 코드에 그대로 전달됩니다. 그 코드가 값을 다른 곳으로 보내거나 파일에 쓰는 것은 앱이 막을 수 없습니다</li></ul></details>`;
function evParts() {
  const e = RUN.st.env, rows = evRows(), out = [["top", evTop()], ["told", evTold()], ["src", evSrc()]];
  let first = true;
  const add = (xs) => xs.forEach(r => { out.push(["v:" + r.name, evRow(r, first)]); first = false; });
  for (const [k, [name, ic]] of Object.entries(EV_GROUP)) {
    const xs = evNeed().filter(r => r.group === k); if (!xs.length) continue;
    out.push(["g:" + k, `<div class="eg">${icon(ic)}${name} <span class="muted num">${xs.filter(r => r.from).length}/${xs.length}</span></div>`]); add(xs);
  }
  for (const [key, title, xs] of [["unsure", "꼭 필요한지 코드만으로 알 수 없는 값", rows.filter(r => r.required == null)], ["opt", "비워도 되는 값", rows.filter(r => r.required === false)]]) {
    if (!xs.length) continue;
    out.push(["g:" + key, evFold(key, title, `${xs.filter(r => r.from).length}/${xs.length}`)]); if (EV.open[key]) add(xs);
  }
  if (e.extra.length) { out.push(["g:extra", `<div class="eg">${icon("field")}목록에 없는 이름 <span class="muted num">${e.extra.length}</span></div><p class="muted enone">코드에서 찾지 못한 이름입니다. 붙여넣은 값은 실행에 함께 넘깁니다.</p>`]); add(e.extra); }
  if (e.made.length) out.push(["made", `<div class="eg">${icon("code")}이름을 코드에서 정하는 변수 <span class="muted num">${e.made.length}</span></div><div class="emade"><p class="muted">실행해 봐야 이름을 알 수 있어 미리 채울 수 없습니다.</p>${e.made.map(m => `<div><code>${esc(m.code || "")}</code> ${runLoc([m.file, m.line])}</div>`).join("")}</div>`]);
  if (!rows.length && !e.made.length) out.push(["none", `<p class="muted enone">이 프로젝트의 코드에서 읽는 환경변수를 찾지 못했습니다.</p>`]);
  out.push(["safe", `<div class="esafe"><p class="muted">값은 내 에이전트 코드에 그대로 전달됩니다. 그 코드가 값을 어디에 쓰는지는 앱이 막을 수 없습니다.</p>${EV_SAFE}</div>`], ["foot", evFoot()]);
  return out;
}
function evPaint(body) {
  const e = RUN.st.env;
  if (!e) { if (body._rx !== "noenv") { body.innerHTML = `<div class="rx-p"><p class="muted">지도가 없어 필요한 환경변수를 알 수 없습니다. 지도를 먼저 그려 주세요.</p></div>`; body._rx = "noenv"; } return; }
  if (body._rx !== "env" || !body.querySelector(".rx-env")) { body.innerHTML = `<div class="rx-env"></div>`; body._rx = "env"; body.scrollTop = 0; }
  const box = body.firstElementChild, have = new Map([...box.children].map(x => [x.dataset.seg, x])), act = document.activeElement;
  let at = null;
  for (const [id, html] of evParts()) {
    let el = have.get(id); have.delete(id);
    if (!el) { el = document.createElement("div"); el.dataset.seg = id; }
    if (el._h !== html && !(el.contains(act) && act.matches?.("input[data-rxval]") && act.value)) {  // a value being typed stays
      const key = el.contains(act) ? act.id || act.dataset.ev || (act.dataset.rxval ? "in" : "") : "", open = el.querySelector("details")?.open;
      el.innerHTML = html; el._h = html;
      if (open) el.querySelector("details").open = true;
      if (key) (document.getElementById(key) || el.querySelector(key === "in" ? "input[data-rxval]" : `[data-ev="${key}"]`) || el.querySelector("input, button"))?.focus({ preventScroll: true });
    }
    if ((at ? at.nextElementSibling : box.firstElementChild) !== el) { if (at) at.after(el); else box.prepend(el); }
    at = el;
  }
  have.forEach(x => x.remove());
  if (!EV.find && !EV.finding && (e.file ? e.file.why : !e.own || EV.more)) evFind();
}
const evHead = () => {  // the two tabs of the panel, on both
  const n = evNeed().length, c = RUN.conn ? RUN.conn.rows.length : "";
  const t = (k, l, x) => `<button type="button" data-rx="${k}" aria-pressed="${RUN.tab === k}">${l}${x !== "" ? ` <span class="num">${x}</span>` : ""}</button>`;
  return `<div class="seg rx-tabs" role="group" aria-label="실행 준비">${t("env", "환경변수", n ? `${n - evLeft().length}/${n}` : "")}${t("conn", "연결", c)}</div>`;
};
const panelEnvHead = () => `${evHead()}<div class="act"><button type="button" class="btn sm" id="evMany" data-ev="paste" aria-pressed="${EV.paste}" ${RUN.st.env ? "" : "disabled"} title="KEY=VALUE 여러 줄을 한 번에 넣기">${icon("field")}여러 줄 붙여넣기</button></div>`;

// ---- clicks, typing, keys
$("#app").addEventListener("click", async (ev) => {
  const b = ev.target.closest("[data-ev]"); if (!b) return;
  const a = b.dataset.ev, name = b.dataset.name, input = (n) => $(`input[data-rxval="${CSS.escape(n)}"]`);
  if (a !== "fold") EV.err = "";
  if (a === "edit") { EV.edit = name; runDraw(); input(name)?.focus(); }
  else if (a === "cancel") { const n = EV.edit; EV.edit = ""; if (input(n)) input(n).value = ""; runDraw(); $(`[data-ev="edit"][data-name="${CSS.escape(n)}"]`)?.focus(); }
  else if (a === "drop") { await evDo("envdrop", { name }); (input(name) || $(`[data-ev="edit"][data-name="${CSS.escape(name)}"]`))?.focus(); }
  else if (a === "fold") { EV.open[b.dataset.key] = !EV.open[b.dataset.key]; runDraw(); }
  else if (a === "find") { EV.find = null; evFind(); }
  else if (a === "more") { EV.more = true; runDraw(); }
  else if (a === "link") { const j = await evDo("envlink", { id: b.dataset.id }); if (!j.error) { EV.note = ""; EV.want = false; $('[data-ev="unlink"]')?.focus(); } }
  else if (a === "pick") { b.disabled = true; toast("파일 선택 창을 엽니다"); await evDo("envpick"); const x = $('[data-ev="pick"]'); if (x) x.disabled = false; }
  else if (a === "unlink") { EV.find = null; await evDo("envunlink"); }
  else if (a === "again") await evDo("envkeep", { on: true });
  else if (a === "paste") { const t = $("#evPaste"); if (t) t.value = ""; EV.paste = !EV.paste; EV.note = ""; runDraw(); (EV.paste ? $("#evPaste") : $("#evMany"))?.focus(); }
  else if (a === "paste-ok") {
    const t = $("#evPaste"), text = t.value; if (!text.trim()) { t.focus(); return; }
    t.value = ""; EV.paste = false;
    const j = await evDo("envpaste", { text });
    if (j.taken != null) { const more = [j.extra.length && `목록에 없는 이름 ${j.extra.length}개도 실행에 함께 넘깁니다`, j.guarded.length && `이 PC 의 설정은 바꾸지 않습니다: <span class="mono">${j.guarded.map(esc).join(", ")}</span>`, j.unread && `알아볼 수 없는 줄 ${j.unread}개는 넣지 않았습니다`].filter(Boolean).join(". "); EV.note = `${j.taken ? `목록의 값 ${j.taken}개를 채웠습니다` : "목록에서 채운 값은 없습니다"}${more ? `. ${more}` : ""}`; if (j.taken) EV.want = false; }
    runDraw(); $("#evMany")?.focus();
  }
  else if (a === "fill") { EV.want = false; runDraw(); $(".ev.e input[data-rxval]")?.focus(); }
  else if (a === "empty-run") { EV.want = false; runStart({ env: true }); }
  else if (a === "off-keep" || a === "off-wipe") runOff(a === "off-wipe");
  else if (a === "off-no") { EV.off = false; runDraw(); }
});
$("#app").addEventListener("change", async (e) => {
  if (e.target.id !== "evKeep") return;
  const on = e.target.checked, j = await evDo("envkeep", { on });
  if (!j.error) toast(on ? "직접 입력한 값을 저장합니다" : "저장한 값을 지웠습니다. 지금 값은 앱을 끌 때까지 씁니다");
});
$("#app").addEventListener("keydown", (e) => {
  if (e.isComposing) return;
  if (e.key === "Enter" && e.target.dataset?.rxval !== undefined) { e.preventDefault(); evSave(e.target, true); }
  else if (e.key === "Escape" && e.target.dataset?.rxval !== undefined && (e.target.value || EV.edit)) { e.stopPropagation(); e.target.value = ""; if (EV.edit) $('[data-ev="cancel"]')?.click(); }
  else if (e.key === "Escape" && e.target.id === "evPaste") { e.stopPropagation(); $("#evMany").click(); }
});
$("#app").addEventListener("focusout", (e) => {
  const i = e.target; if (i.dataset?.rxval === undefined) return;
  if (i.value.trim()) { if (i.isConnected) evSave(i); }
  else if (EV.edit === i.dataset.rxval && !i.closest(".ebox")?.contains(e.relatedTarget)) { EV.edit = ""; setTimeout(runDraw, 0); }
});
