// The order of decisions in a function (판단 순서), and the same function before and after a merge (판단 비교).
// Served by the app into its own /map only, after code_view.js. Everything shown comes from logic.py, which reads the
// source (no AI, no project code run): a spot it could not follow says so where it stands.
// It opens where the code opens: over the Flow beside the node panel, or over the file in the Code view.
(() => {
  if (!window.lgsMap || !window.lgsHooks || !window.lgsCode || window.lgsLogic) return;
  const PATH = new URLSearchParams(location.search).get("path") || "";
  const get = (route, o) => fetch(`/api/${route}?` + new URLSearchParams({ path: PATH, ...o })).then((r) => r.json()).catch(() => ({ error: "앱 서버에 연결하지 못했습니다" }));
  const L = { files: {}, F: null, stack: [], open: new Set(), un: new Set(), want: null, all: false, off: false, code: {} };
  const LONG = 10;  // more steps than this: the inner ones start folded
  const E = esc, I = (n, c) => icon(n, c);
  const base = (f) => f.split("/").pop();

  // ---------------------------------------------------------------- which functions have decisions
  // the functions of a file with their counts: from memory at once, asked again after 15 s (files change under the app)
  function list(file, then) {
    const c = L.files[file];
    if (then && (!c || (!c.wait && Date.now() - c.t > 15000))) {
      const p = L.files[file] = { fns: c?.fns || null, wait: true, t: Date.now() };
      get("logic", { file }).then((j) => { p.wait = false; p.fns = j.fns || []; then(p.fns); });
    }
    return L.files[file]?.fns || null;
  }
  const at = (file, line) => (list(file) || []).find((x) => x.line === +line);
  const btn = (file, x, short) => `<button class="lv-btn" data-lv="${E(file)}:${x.line}" title="이 함수가 어떤 순서로 판단하는지 봅니다">${I("route")}판단${short ? "" : " 순서"} ${x.n}</button>`;

  // ---------------------------------------------------------------- words
  const KIND = { cond: "조건", regex: "정규식", decision: "Decision", llm: "LLM", graph: "sub-graph", call: "함수", unk: "확인 못함", error: "오류 처리", loop: "반복" };
  const KC = { decision: "kc-decision", llm: "kc-llm", graph: "kc-subgraph" };
  const kc = (k) => `<span class="kc ${KC[k] || `lv-k lv-k-${k}`}">${KIND[k] || k}</span>`;
  const UNK = `<span class="lv-unk">코드로 확인 못함</span>`;
  const ENV = "환경 변수로 바뀔 수 있는 값입니다. 코드의 기본값을 표시했습니다";
  const loc = (file, l) => `<button class="lv-loc" data-lvgo="${E(file)}:${l}" title="이 줄의 코드 보기">${E(base(file))}:${l}</button>`;
  const part = (p, o = {}) => p[0] === "v"
    ? `<b class="${o.mark || ""}">${E(p[1])}</b>${p[2] && p[2] !== p[1] ? ` <small>${E(p[2])}</small>` : ""}${p[3] ? ` <small class="lv-env" title="${ENV}">환경 변수</small>` : ""}`
    : p[0] === "c" ? `<code>${E(p[1])}</code>` : p[2] ? `<span title="${E(p[2])}">${E(p[1])}</span>` : E(p[1]);
  const say = (s, o) => {
    if (!s.say) return `<code>${E(s.ask)}</code>`;
    if (Array.isArray(s.say)) return s.say.map((p) => part(p, o)).join(" ");
    const all = s.say.all;
    return `${all ? "모두 맞을 때" : "하나라도 맞을 때"}<ul>${(all || s.say.any).map((x) => `<li>${x.map((p) => part(p, o)).join(" ")}</li>`).join("")}</ul>`;
  };
  function title(s, o) {
    if (s.kind === "decision") return `${s.input?.[0] ? `<code>${E(s.input[0][1])}</code> 분류` : `<code>${E(s.fn)}</code> 호출`}${s.choices?.items ? ` · 선택지 ${s.choices.items.length}개` : ""}`;
    if (s.kind === "error") return `<code>${E(s.ask)}</code> 처리${s.what ? ` <small>${E(s.what)}</small>` : ""}`;
    if (s.kind === "loop") return s.each ? `<code>${E(s.ask)}</code> 하나씩 <small>${E(s.each)}</small>` : E(s.ask);
    if (s.fn) return `<code>${E(s.fn)}</code> 호출`;
    return say(s, o);
  }
  // when a call happens at all, and how: "a and model(x)", one per item, together, later
  const how = (s) => [...(s.only || []).map(([c, and]) => `<code>${E(c)}</code> ${and ? "이 맞을 때만" : "이 아닐 때만"}`), s.kind !== "loop" && s.each && `<code>${E(s.each)}</code> 마다`, s.together && "동시에 호출", s.later && "나중에 실행",
    s.why && `${E(s.why)} ${UNK}`].filter(Boolean).map((x) => `<div class="lv-how">${x}</div>`).join("");
  const no2 = (s) => s.no;
  function vals(v) {
    return (v || []).map(([k, x, , by]) => `${k ? `<small>${E(k)}</small> ` : ""}${by ? `<span title="${E(x)}">${E(x)} <small class="by">${E(by)}번에서 받은 값</small></span>` : E(x)}`).join(`<span class="lv-cm">, </span>`);
  }
  function exit(x) {
    const n = x.note ? `<small class="lv-un">${E(x.note)}</small>` : "";
    if (x.how === "return") return `<span class="v">${vals(x.v)}</span>${n}`;
    if (x.how === "raise") return `<span class="nx">오류 발생</span> <span class="v">${vals(x.v)}</span>${n}`;
    return (x.how === "end" ? `<span class="nx">함수 끝</span>` : x.how === "continue" ? `<span class="nx">다음 항목</span>` : x.how === "break" ? `<span class="nx">반복 끝</span>` : UNK) + n;
  }
  const refs = (r, file) => (r || []).map((x) => `<button class="lv-ref" data-lv="${E(x.file)}:${x.line}" data-lvin title="${E(x.code || x.fn)}">${E(x.fn)} 판단 ${x.n} 보기${x.poly ? " (하위 클래스에 따라 다름)" : ""}</button>`).join("");
  const went = (o) => o.none ? `<span class="lv-un">이 함수에 처리 없음</span>` : "back" in o ? `<span class="nx">${E(o.back)}번으로 돌아가 다음 항목</span>` : "to" in o ? `<span class="nx">→ ${E(o.to)}</span>` : o.exit ? exit(o.exit) : UNK;
  const label = (x) => { const v = x.v || [], e = v.find((q) => q[2] === "s") || v[0]; return x.how === "return" && e ? (e[3] ? `${e[3]}번에서 받은 값` : e[1]) : null; };
  function outs(s, o = {}) {
    return s.outs.map((x) => `<div class="${o.got?.(s, x) ? "got" : ""}"><span class="w" ${x.err ? `title="${E(x.err)} · ${x.errline}번 줄"` : ""}>${E(x.w)}</span><span class="lv-to">${x.err ? `<small class="lv-un">${E(cut(x.err, 60))}</small>` : ""}${(x.set || []).map(([t]) => `<span class="v set">${E(t)}</span>`).join("")}${x.more ? `<small class="lv-un">외 ${x.more}개</small>` : ""}${went(x)}${o.plain ? "" : refs(x.exit?.refs || x.refs)}</span></div>`).join("");
  }

  // ---------------------------------------------------------------- one step, opened
  const pieces = (p) => p.pattern === null || p.pattern === undefined ? "" : `<div class="lv-px">${p.parts ? p.parts.map(([t], i) => `<span class="lv-p${i % 5}">${E(t)}</span>`).join("") : E(p.pattern)}</div>${p.parts
    ? `<dl class="lv-t">${p.parts.map(([t, w], i) => `<dt class="px lv-p${i % 5}">${E(t)}</dt><dd>${E(w)}</dd>`).join("")}${p.flags ? `<dt>옵션</dt><dd><code>${E(p.flags)}</code></dd>` : ""}</dl>`
    : `<dl class="lv-t">${p.flags ? `<dt>옵션</dt><dd><code>${E(p.flags)}</code></dd>` : ""}<dt>풀이</dt><dd>${UNK}</dd></dl>`}`;
  const rx = (r) => `<div class="lv-rx">${r.name ? `<div class="lv-rn"><code>${E(r.name)}</code>${r.file ? loc(r.file, r.line) : ""}</div>` : ""}${r.many ? r.many.map(pieces).join("") : r.pattern === null ? `<div class="lv-how">정규식 원문 ${UNK} · 실행할 때 만들어집니다${!r.name && r.file ? " " + loc(r.file, r.line) : ""}</div>` : pieces(r)}</div>`;
  function choices(s) {
    const c = s.choices;
    if (!c) return "";
    return `<dl class="lv-t">${c.items ? c.items.map(([k, v]) => `<dt><code>${E(k)}</code></dt><dd>${E(v)}</dd>`).join("") : `<dt>선택지</dt><dd>${UNK}${c.name ? ` · <code>${E(c.name)}</code>` : ""}</dd>`}</dl>`;
  }
  const gate = (s, o = {}) => !s.gate ? "" : `<dl class="lv-t"><dt>기준</dt><dd><code>${E(s.gate.of)}</code> ${part(["v", s.gate.value, s.gate.name, s.gate.env], o)} ${E(s.gate.op)} ${o.plain ? "" : loc(o.file, s.gate.line)}</dd></dl>`;
  function detail(F, s) {
    const o = [], row = (k, v) => `<dl class="lv-t"><dt>${k}</dt><dd>${v}</dd></dl>`;
    (s.regex || []).forEach((r) => o.push(rx(r)));
    if (s.kind === "decision") o.push(choices(s), gate(s, { file: F.file }), row("호출 함수", `<code>${E(s.fn)}</code>`));
    if (s.kind === "llm") {
      if (s.input?.length) o.push(row("입력", s.input.map(([k, v]) => `<div>${k ? `<small>${E(k)}</small> ` : ""}<code>${E(v)}</code></div>`).join("")));
      o.push(row("출력 형식", s.form ? `<code>${E(s.form.name)}</code>${s.form.fields.length ? `<div>${s.form.fields.map(([k, t]) => `<code>${E(k)}</code> <small>${E(t)}</small>`).join("<br>")}</div>` : ""}` : "이 호출에 지정 없음"));
    }
    if (s.to) o.push(row("이어지는 함수", `<button class="lv-ref" data-lv="${E(s.to.file)}:${s.to.line}" data-lvin>${E(s.to.fn)}${s.to.n ? ` 판단 ${s.to.n}` : ""} 보기</button>${s.to.poly ? " 하위 클래스에 따라 다름" : ""}`));
    const from = (s.from || []).filter((x) => x[1] || x[2]);
    if (from.length) o.push(`<dl class="lv-t">${from.map(([n, v, by, l]) => `<dt><code>${E(n)}</code></dt><dd>${by ? `${E(by)}번에서 받은 값` : `<code>${E(v)}</code> ${loc(F.file, l)}`}</dd>`).join("")}</dl>`);
    if (s.refs?.length) o.push(`<div class="lv-refs">${refs(s.refs)}</div>`);
    o.push(`<div class="lv-code" data-lvcode="${s.code[0]}-${Math.min(Math.max(s.code[1], s.gate?.code?.[1] || 0), s.code[0] + 24)}"></div>`);
    return `<div class="lv-d">${o.join("")}</div>`;
  }
  const MORE = { regex: "정규식 풀이", decision: "선택지와 기준", llm: "입력과 출력", call: "이어지는 함수", graph: "코드" };
  function li(F, s, on, got) {
    const op = L.open.has(s.no), inner = F.steps.filter((x) => x.no.startsWith(s.no + ".")).length, top = !s.depth;
    return `<li class="lv-r${s.depth ? " sub" : ""}${on && !on.has(s.no) ? " off" : ""}" style="--dp:${Math.min(s.depth, 4)}" data-no="${s.no}" data-line="${s.line}"><span class="no">${s.no}</span><span class="lvk">${kc(s.kind)}</span>
      <div class="lv-q"><div class="lv-h"><div class="say">${title(s)}</div><div class="lv-meta">${loc(F.file, s.line)}<button class="lv-more" data-lvmore="${s.no}" aria-expanded="${op}">${I("chev")}${MORE[s.kind] || "코드"}</button></div></div>${how(s)}${s.note ? `<div class="lv-note"># ${E(s.note)}</div>` : ""}${s.refs?.length && !op ? `<div class="lv-refs">${refs(s.refs)}</div>` : ""}
        ${top && inner && F.steps.length > LONG ? `<button class="lv-more" data-lvun="${s.no}" aria-expanded="${L.un.has(s.no)}">${I("chev")}안쪽 판단 ${inner}개</button>` : ""}${op ? detail(F, s) : ""}</div>
      <div class="lv-o">${outs(s, { got })}</div></li>`;
  }

  // ---------------------------------------------------------------- the results, and the steps on the way to one
  function results(F) {
    const m = new Map(), put = (k, no) => { if (k !== null && k !== undefined) { if (!m.has(k)) m.set(k, []); if (!m.get(k).includes(no)) m.get(k).push(no); } };
    for (const s of F.steps) for (const o of s.outs) if (o.exit) put(label(o.exit), s.no);
    if (F.fall) put(label(F.fall), F.steps.at(-1)?.no);
    return m;
  }
  // can this end give the result too? "yes": written out, "pick": one of the choices of the step it was received from, "ask": decided when it runs
  function gives(F, k, x) {
    if (label(x) === k) return "yes";
    if (x.how !== "return") return null;
    const ends = [...F.steps.flatMap((s) => s.outs.map((o) => o.exit)), F.fall].filter((e) => e && label(e) === k), keys = new Set(ends.flatMap((e) => e.v.filter((q) => q[2] === "s" && q[1] === k).map((q) => q[0])));
    let r = null;
    for (const q of x.v || []) if (keys.has(q[0])) {
      if (q[2] === "s") { if (q[1] === k) return "yes"; continue; }
      const c = q[3] && F.steps.find((s) => s.no === q[3])?.choices?.items;
      if (!c) r = r || "ask"; else if (c.some(([n]) => n === k)) r = "pick";
    }
    return r;
  }
  const where = (F, k, how) => [...new Set([...F.steps.filter((s) => s.outs.some((o) => o.exit && gives(F, k, o.exit) === how)).map(no2), ...(F.fall && gives(F, k, F.fall) === how ? [F.steps.at(-1).no] : [])])];
  function way(F, k) {  // every step some path to this result runs through (backwards over the arrows)
    const on = new Set(F.steps.filter((s) => s.outs.some((o) => o.exit && /yes|pick/.test(gives(F, k, o.exit)))).map(no2));
    for (let n = -1; n !== on.size;) { n = on.size; for (const s of F.steps) if (s.outs.some((o) => on.has(o.to) || (on.has(o.back) && !on.has(s.no)))) on.add(s.no); }
    return on;
  }
  const cut = (t, n) => t.length > n ? t.slice(0, n - 1) + "…" : t;
  function view(F) {
    if (!F) return window.lgsLoading ? lgsLoading("코드를 읽는 중") : `<div class="lv-msg">코드를 읽는 중</div>`;
    if (F.error) return `<div class="lv-msg">${E(F.error)}</div>`;
    if (!F.steps.length) return `<div class="lv-msg">이 함수에는 결과나 다음 순서가 나뉘는 판단이 없습니다.</div>`;
    const res = results(F), keys = [...res.keys()], long = F.steps.length > LONG;
    if (L.want !== null && !res.has(L.want)) L.want = null;
    const on = L.want !== null ? way(F, L.want) : null, got = on && ((s, o) => o.exit && /yes|pick/.test(gives(F, L.want, o.exit))), pick = on ? where(F, L.want, "pick") : [], ask = on ? where(F, L.want, "ask") : [];
    const shown = F.steps.filter((s) => !s.depth || !long || L.un.has(s.no.split(".")[0]) || on?.has(s.no)), hid = F.steps.length - shown.length;
    const some = L.all ? keys : keys.slice(0, 12);
    const same = F.fall && F.steps.some((s) => s.outs.some((o) => o.exit && o.exit.line === F.fall.line && o.exit.how === F.fall.how));
    const warn = [
      F.blind.length && `<div>확인 못한 호출 ${F.blind.length}개. 안에서 무엇을 하는지 코드로 알 수 없습니다: ${F.blind.slice(0, 4).map(([t, l]) => `<code>${E(cut(t, 60))}</code> ${loc(F.file, l)}`).join(", ")}${F.blind.length > 4 ? ` 외 ${F.blind.length - 4}개` : ""}</div>`,
      F.deco.length && `<div>데코레이터 ${F.deco.map((d) => `<code>@${E(cut(d, 60))}</code>`).join(", ")} 가 이 함수를 감쌉니다. 실행 방식을 바꾸는지는 확인하지 않았습니다.</div>`].filter(Boolean).join("");
    const off = F.asks.length || F.hidden.length;
    return `<div class="lv-top"><b class="t">판단 ${F.n}</b>${keys.length ? `<span>결과</span>${some.map((r) => `<button class="lv-res" data-lvwant="${E(r)}" aria-pressed="${L.want === r}" title="${E(r)}&#10;이 결과가 나오는 길만 보기">${E(cut(r, 28))}</button>`).join("")}${keys.length > some.length ? `<button class="lv-more" data-lvall>외 ${keys.length - some.length}개</button>` : ""}` : ""}<span class="sp"></span>${long && F.steps.some((s) => s.depth) && !on ? `<button class="btn sm" data-lvfold>${hid ? `안쪽 판단 ${hid}개 펼치기` : "안쪽 판단 접기"}</button>` : ""}</div>
      ${on ? `<div class="lv-path"><b>${E(cut(L.want, 80))}</b> ${where(F, L.want, "yes").join(", ")}번에서 나옵니다.${pick.length ? ` ${pick.join(", ")}번에서 끝날 때도 모델이 이 선택지를 고르면 나옵니다.` : ""}${ask.length ? ` ${ask.join(", ")}번에서 끝날 때는 값이 실행 중에 정해져서 이 결과가 나오는지 ${UNK}.` : ""} 거칠 수 있는 판단 ${on.size}개를 진하게 표시했습니다.</div>` : ""}
      ${warn ? `<div class="lv-warn">${I("warn")}<div>${warn}</div></div>` : ""}
      <ol class="lv-s">${shown.map((s) => li(F, s, on, got)).join("")}</ol>
      ${F.fall && !same ? `<div class="lv-end${on && !/yes|pick/.test(gives(F, L.want, F.fall)) ? " off" : ""}"><span></span><span>끝</span><span>위에서 끝나지 않으면 ${loc(F.file, F.fall.line)}</span><span class="lv-o"><span class="lv-to">${exit(F.fall)}</span></span></div>` : ""}
      ${off ? `<div class="lv-off"><button class="lv-more" data-lvoff aria-expanded="${L.off}">${I("chev")}단계로 표시하지 않은 조건 ${F.asks.length || F.hidden.length}개</button>${L.off ? `<p>결과나 순서를 직접 나누지 않는다고 본 조건입니다. 로그, 값 읽기, 목록 거르기 같은 곳입니다.</p><dl class="lv-t">${F.asks.length ? F.asks.map(([l, t]) => `<dt>${loc(F.file, l)}</dt><dd><code>${E(t)}</code></dd>`).join("") : F.hidden.map((l) => `<dt>${loc(F.file, l)}</dt><dd></dd>`).join("")}</dl>` : ""}</div>` : ""}`;
  }
  // the source lines of the opened steps: the Code view's own coloured lines
  async function fill(root, F) {
    const els = $$("[data-lvcode]", root); if (!els.length) return;
    const lines = await lgsCode.lines(F.file);
    for (const el of els) {
      const [a, b] = el.dataset.lvcode.split("-").map(Number);
      const t = (lines || []).slice(a - 1, b), plain = (h) => h.replace(/<[^>]+>/g, ""), d = Math.min(...t.filter((x) => plain(x).trim()).map((x) => plain(x).search(/\S/)), 80);
      const cutTo = (h) => { let n = d, out = ""; for (const m of h.matchAll(/<[^>]+>|&[^;]+;|[^<&]/g)) { if (m[0][0] !== "<" && n > 0) { n--; continue; } out += m[0]; } return out; };
      el.innerHTML = lines ? t.map((x, i) => `<div><i>${a + i}</i><span>${cutTo(x) || " "}</span></div>`).join("") : `<div><i></i><span>코드를 읽지 못했습니다</span></div>`;
    }
  }

  // ---------------------------------------------------------------- where it opens
  const box = () => $("#lvDock");
  const seg = (on, key) => `<div class="seg sm lv-seg" role="group" aria-label="판단 순서와 코드"><button data-lvsw="logic" data-k="${E(key)}" aria-pressed="${on === "logic"}">판단 순서</button><button data-lvsw="code" data-k="${E(key)}" aria-pressed="${on === "code"}">코드</button></div>`;
  function paint(keep) {
    const d = box(); if (!d) return;
    const F = L.F, body = $(".lv-body", d), top = keep ? body.scrollTop : 0, key = `${L.file}:${L.line}`;
    $(".cd-crumbs", d).innerHTML = `${L.stack.length ? `<button class="icon-btn" data-lvback title="${E(L.stack.at(-1).fn)} 로 돌아가기" aria-label="${E(L.stack.at(-1).fn)} 로 돌아가기">${I("back")}</button>` : ""}<span class="path"><b class="lv-fn">${E(F?.fn || L.name || "")}</b><span class="ln">${E(base(L.file))}:${L.line}</span></span>${seg("logic", key)}<button class="icon-btn" data-lvclose title="닫기 (Esc)" aria-label="판단 순서 닫기">${I("x")}</button>`;
    body.innerHTML = view(F);
    body.scrollTop = top;
    if (F?.steps) fill(body, F);
  }
  async function open(file, line, o = {}) {
    const inCode = S.tab === "code", host = inCode ? $("#v-code .cd-main") : $("#v-map .lp");
    if (!host) return;
    if (!inCode) raw.undock();
    if (o.inner && L.F?.fn) L.stack.push({ file: L.file, line: L.line, fn: L.F.fn }); else if (!o.back) L.stack = [];
    if (!box() || box().parentElement !== host) { box()?.remove(); host.insertAdjacentHTML("beforeend", `<section class="cd-main cd-dock" id="lvDock" aria-label="판단 순서"><div class="cd-crumbs"></div><div class="lv-body"></div></section>`); }
    if (!inCode && getComputedStyle($("#work")).display !== "grid") host.scrollIntoView({ block: "start" });  // narrow: stacked, the panel is below
    Object.assign(L, { file, line: +line, F: null, open: new Set(), un: new Set(), want: null, all: false, off: false, name: at(file, line)?.fn.split(".").pop() || "" });
    paint();
    const F = await get("logic", { file, line });
    if (L.file !== file || L.line !== +line || !box()) return;
    L.F = F.steps ? F : { error: F.error || "이 함수의 판단을 읽지 못했습니다." };
    if (F.steps && F.steps.length <= LONG) F.steps.forEach((s) => (s.kind === "regex" || s.kind === "decision") && L.open.add(s.no));
    paint();
  }
  function close() { const d = box(); if (!d) return false; d.remove(); return true; }

  // the code pane and this one take turns in the same place
  const raw = { dock: lgsCode.dock, undock: lgsCode.undock, open: lgsCode.open };
  lgsCode.dock = (...a) => { close(); return raw.dock(...a); };
  lgsCode.open = (...a) => { close(); return raw.open(...a); };
  lgsCode.undock = () => { const a = close(); return raw.undock() || a; };
  const toCode = (file, line) => { close(); if (S.tab === "map") raw.dock(file, +line, true); else raw.open(file, +line); };

  // ---------------------------------------------------------------- the ways in
  // the function of a node, by its line, else by its name (the file changed after the map was built)
  function ofNode(n, then) {
    const f = n?.func; if (!f?.file || !f.line || f.project === false) return null;
    const x = list(f.file, then), nm = (f.qualname || f.name || "").split(".").pop();
    const hit = x && (x.find((y) => y.line === f.line && (!nm || y.fn.split(".").pop() === nm)) || (nm && x.filter((y) => y.fn.split(".").pop() === nm).length === 1 && x.find((y) => y.fn.split(".").pop() === nm)));
    return hit && hit.n ? hit : null;
  }
  const H = window.lgsHooks, det0 = H.detail;
  H.detail = (g, n, head, body, inSub) => {
    det0?.(g, n, head, body, inSub);
    const put = () => {
      const x = ofNode(n), r = head?.isConnected && x && [head, body].filter(Boolean).map((q) => q.querySelector(`[data-code="${CSS.escape(n.func.file)}"][data-line="${n.func.line}"]`)).find(Boolean);
      if (r && r.parentElement && !r.parentElement.querySelector(".lv-btn")) r.insertAdjacentHTML("afterend", btn(n.func.file, x));
    };
    ofNode(n, put); put();
  };
  // Code: the def line of every function with decisions, and the switch above the file
  function lens(file) {
    if (!/\.py$/.test(file || "") || file.startsWith("lib:")) return;
    const put = () => {
      if (lgsCode.state().file !== file || !$("#cdRows")) return;
      for (const x of list(file) || []) {
        const r = x.n && $("#cdL" + x.line); if (!r || r.querySelector(".lv-btn")) continue;
        if (!r.querySelector(".lens")) r.insertAdjacentHTML("beforeend", `<span class="lens"></span>`);
        $(".lens", r).insertAdjacentHTML("beforeend", btn(file, x, true));
      }
      crumbs(file);
    };
    list(file, put); put();
  }
  function crumbs(file) {  // the function the marked line is in
    const c = $("#cdCrumbs"), l = lgsCode.state().line; c?.querySelector(".lv-seg")?.remove();
    const x = l && (list(file) || []).filter((y) => y.n && y.line <= l && l <= (y.end || y.line)).sort((a, b) => b.line - a.line)[0];
    if (c && x) c.querySelector(".path")?.insertAdjacentHTML("afterend", seg("code", `${file}:${x.line}`));
  }

  // ---------------------------------------------------------------- clicks and keys
  const split = (k) => [k.slice(0, k.lastIndexOf(":")), +k.slice(k.lastIndexOf(":") + 1)];
  document.addEventListener("click", (e) => {
    const t = e.target.closest?.("[data-lv],[data-lvgo],[data-lvsw],[data-lvclose],[data-lvback],[data-lvmore],[data-lvun],[data-lvwant],[data-lvall],[data-lvfold],[data-lvoff]");
    if (!t) { if (box() && S.tab === "code" && e.target.closest?.("#v-code [data-cfile], #v-code [data-ctab], #v-code [data-cnode]")) close(); return; }
    if (t.closest(".lv-cmp") && !t.dataset.lv) return;  // the comparison has its own (changes.js)
    const d = t.dataset, sw = (set, k) => { set.has(k) ? set.delete(k) : set.add(k); paint(true); };
    e.stopPropagation(); hideTip();
    if (d.lv) { if (S.tab === "versions") { const [f, l] = split(d.lv); go({ tab: "code" }); raw.open(f, l).then(() => open(f, l)); return; } return void open(...split(d.lv), { inner: "lvin" in d }); }
    if (d.lvgo) return toCode(...split(d.lvgo));
    if (d.lvsw) { const [f, l] = split(d.k); if (d.lvsw === "logic") { if (!box()) open(f, l); } else if (box()) toCode(f, l); return; }
    if ("lvclose" in d) return void close();
    if ("lvback" in d) { const b = L.stack.pop(); return void open(b.file, b.line, { back: true }); }
    if (d.lvmore) return sw(L.open, d.lvmore);
    if (d.lvun) return sw(L.un, d.lvun);
    if (d.lvwant !== undefined) { L.want = L.want === d.lvwant ? null : d.lvwant; return paint(true); }
    if ("lvall" in d) { L.all = true; return paint(true); }
    if ("lvfold" in d) { if (L.F.steps.every((s) => !s.depth || L.un.has(s.no.split(".")[0]))) L.un.clear(); else L.F.steps.forEach((s) => s.depth && L.un.add(s.no.split(".")[0])); return paint(true); }
    if ("lvoff" in d) { L.off = !L.off; return paint(true); }
  }, true);
  document.addEventListener("keydown", (e) => {  // the Code view's Esc is "previous screen": first this closes
    if (e.key === "Escape" && box() && S.tab === "code" && !$("#cmMenu.on") && !e.target.closest?.("input, textarea")) { e.stopImmediatePropagation(); close(); }
  }, true);

  // ================================================================ before and after (Versions › 판단 비교)
  const WHAT = { ask: "조건", regex: "정규식", value: "기준", choices: "선택지", form: "출력 형식", input: "입력", from: "값을 만드는 코드", when: "실행 조건", outs: "결과", under: "감싸는 조건" };
  const TAG = { "+": ["add", "추가"], "-": ["del", "삭제"], "~": ["chg", "변경"], "^": ["chg", "순서 변경"] };
  function side(d, s, r, old) {
    if (!s) return `<span class="no2">없음</span>`;
    const w = new Set(r.what), diff = r.op === "~" || r.op === "^", mark = diff && w.has("value") ? (old ? "o" : "n") : "", o = { mark, plain: true };
    const from = (diff && w.has("from") ? s.from || [] : []).filter((x) => x[1]);
    return `<div class="say">${title(s, o)}</div>${how(s)}${(s.regex || []).filter(() => !diff || w.has("regex") || w.has("ask")).map((x) => `${x.many ? x.many.map(pieces).join("") : x.pattern === null ? `<div class="lv-how">정규식 원문 ${UNK}</div>` : pieces(x)}`).join("")}${!diff || w.has("choices") ? choices(s) : ""}${!diff || w.has("value") ? gate(s, o) : ""}
      ${(!diff || w.has("form")) && s.form ? `<div class="no2">출력 형식 <code>${E(s.form.name)}</code>${s.form.fields.length ? ` ${s.form.fields.map(([k]) => E(k)).join(", ")}` : ""}</div>` : ""}${diff && w.has("input") ? (s.input || []).map(([k, v]) => `<div class="no2">${k ? E(k) + " " : ""}<code>${E(v)}</code></div>`).join("") : ""}
      ${from.map(([n, v]) => `<div class="no2"><code>${E(n)}</code> = <code>${E(v)}</code></div>`).join("")}<div class="lv-o">${outs(s, { plain: true })}</div><div class="lv-meta">${old ? `<span title="수정 전 파일의 줄 번호">${E(base(d.old?.[0] || d.file))}:${s.line}</span>` : `<button class="lv-loc" data-lvdiff="${E(d.file)}:${s.line}" title="Files changed 에서 이 줄 보기">${E(base(d.file))}:${s.line}</button>`}</div>`;
  }
  function row(d, r) {
    const s = r.b || r.a, [c, t] = TAG[r.op], what = r.what.map((k) => WHAT[k]).filter(Boolean);
    return `<div class="c k"><span class="lv-tag ${c}">${t}</span>${kc(s.kind)}${what.length ? `<span class="no2">${what.join(", ")}</span>` : ""}</div><div class="c" data-h="수정 전">${side(d, r.a, r, true)}</div><div class="c" data-h="수정 후">${side(d, r.b, r, false)}</div>`;
  }
  const whose = (d) => d.nodes.length ? `${d.nodes.slice(0, 3).map(E).join(", ")} 노드` : d.by ? `${E(d.by[1])} 가 호출 · ${d.by[0].slice(0, 3).map(E).join(", ")}${d.by[0].length > 3 ? ` 외 ${d.by[0].length - 3}` : ""} 노드` : "지도에서 연결된 노드를 찾지 못함";
  const codes = (l) => l.map((t) => `<code>${E(t)}</code>`).join(", ");
  function fnHtml(d, st) {
    const id = `${d.file}::${d.fn}`, kept = d.kept || [], op = st.same.has(id), whole = d.what !== "changed";
    const nw = d.newres?.length ? ` · 새 결과 ${codes(d.newres)}` : "", gn = d.goneres?.length ? ` · 없어진 결과 ${codes(d.goneres)}` : "";
    const notes = [d.off?.["+"] && `단계로 표시하지 않는 조건 추가: ${codes(d.off["+"].slice(0, 8))}`, d.off?.["-"] && `단계로 표시하지 않는 조건 삭제: ${codes(d.off["-"].slice(0, 8))}`, d.blind?.length && `확인 못한 호출 ${d.blind.length}개: ${codes(d.blind.slice(0, 4).map((x) => cut(x[0], 60)))}`].filter(Boolean);
    return `<section class="lv-fnc" data-fn="${E(id)}"><h3><code>${E(d.fn)}</code>${whole ? `<span class="lv-tag ${d.what === "new" ? "add" : "del"}">함수 ${d.what === "new" ? "추가" : "삭제"}</span>` : ""}<span>${whose(d)} · 판단 ${whole ? d.nb || d.na : `${d.na} → ${d.nb}`}${nw}${gn}</span></h3>
      ${whole ? `<ol class="lv-s">${d.rows.map((r) => { const s = r.b || r.a; return `<li class="lv-r${s.depth ? " sub" : ""}" style="--dp:${Math.min(s.depth, 4)}"><span class="no">${s.no}</span><span class="lvk">${kc(s.kind)}</span><div class="lv-q">${side(d, s, { op: r.op, what: [] }, d.what === "gone").replace(/<div class="lv-o">[\s\S]*?(?=<div class="lv-meta">)/, "")}</div><div class="lv-o">${outs(s, { plain: true })}</div></li>`; }).join("")}</ol>${d.last && !d.rows.some((r) => (r.b || r.a).outs.some((o) => o.exit?.line === d.last.line)) ? `<div class="lv-end"><span></span><span>끝</span><span>위에서 끝나지 않으면</span><span class="lv-o"><span class="lv-to">${exit(d.last)}</span></span></div>` : ""}`
      : d.rows.length || d.fall ? `<div class="lv-ct"><div class="hd">변경</div><div class="hd">수정 전</div><div class="hd">수정 후</div>
        ${kept.length ? `<div class="lv-same"><button class="lv-more" data-lvsame="${E(id)}" aria-expanded="${op}">${I("chev")}바뀌지 않은 판단 ${kept.length}개</button>${op ? `<ol>${kept.map(([no, k, t, l]) => `<li><span class="no">${no}</span>${kc(k)}<code>${E(t)}</code><small>${l}번 줄</small></li>`).join("")}</ol>` : ""}</div>` : ""}
        ${d.rows.map((r) => row(d, r)).join("")}${d.fall ? `<div class="c k"><span class="lv-tag chg">변경</span><span class="no2">마지막 결과</span></div>${d.fall.map((x, i) => `<div class="c" data-h="${i ? "수정 후" : "수정 전"}"><div class="lv-o"><span class="lv-to">${exit(x)}</span></div></div>`).join("")}` : ""}</div>` : ""}
      ${notes.length ? `<div class="lv-notes">${notes.map((x) => `<div>${x}</div>`).join("")}</div>` : ""}</section>`;
  }
  // fns: /api/logic/compare; st: {same: Set} kept by the caller while the merge stays selected
  function compare(fns, st) {
    const real = fns.filter((d) => d.rows.length || d.off || d.fall), on = real.filter((d) => d.nodes.length || d.by), un = real.filter((d) => !on.includes(d));
    const keep = fns.filter((d) => d.keep), bad = fns.filter((d) => d.error);
    if (!fns.length) return `<div class="lv-cmp"><div class="lv-msg">이 머지에서 판단이 바뀐 함수가 없습니다.</div></div>`;
    return `<div class="lv-cmp">${real.length ? "" : `<div class="lv-msg">판단이 바뀐 함수가 없습니다.</div>`}${on.map((d) => fnHtml(d, st)).join("")}
      ${un.length ? `<details class="lv-un-d"${on.length && !st.un ? "" : " open"}><summary>지도에서 연결된 노드를 찾지 못한 함수 ${un.length}개</summary>${un.map((d) => fnHtml(d, st)).join("")}</details>` : ""}
      ${keep.length ? `<p class="lv-foot">함수는 바뀌었지만 판단은 그대로: ${codes(keep.slice(0, 20).map((d) => d.fn))}${keep.length > 20 ? ` 외 ${keep.length - 20}개` : ""}</p>` : ""}${bad.length ? `<p class="lv-foot lv-unk">비교하지 못한 함수: ${codes(bad.map((d) => d.fn))}. Files changed 에서 확인하세요.</p>` : ""}</div>`;
  }
  const changedN = (fns) => fns.filter((d) => d.rows.length || d.off || d.fall).length;

  window.lgsLogic = { open, close, lens, crumbs, ofNode, compare, changedN, state: () => ({ file: L.file, line: L.line, fn: L.F?.fn || "" }) };
  if (S.tab === "map" && S.node) renderDetail();
  // the node files' counts, one file at a time while nothing else runs: the right-click menu has to know at once
  const files = [...new Set(M.graphs.flatMap((g) => g.nodes || []).filter((n) => n.func?.file && n.func.project !== false).map((n) => n.func.file))];
  const next = () => { const f = files.shift(); if (f) list(f, () => setTimeout(next, 30)) && L.files[f].wait === false && next(); };
  setTimeout(next, 1200);
})();
