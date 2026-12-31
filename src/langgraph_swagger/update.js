// The update notice. The state (version, 최신 / 업데이트 있음 / 확인 중 / 확인 불가, the update button) lives in the
// map's sidebar bottom (template.html navUpd) and the home screen's footer; this banner is the detail card:
// release notes + 지금 업데이트, opened from either, and shown by itself only while an update installs.
// Loaded after app.html's script: uses its $, esc, ic, morph, toast, S (the /api/state poll), native.
(() => {
  const U = { open: null, phase: null, ver: null, seen: null, checking: 0, at: null, log: false };
  const post = (body) => fetch("/api/update", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).then((r) => r.json()).catch(() => ({}));
  document.body.insertAdjacentHTML("beforeend", `<section class="ubanner" id="ubanner" hidden role="status" aria-live="polite"></section>`);
  const box = $("#ubanner");
  post({ action: "client", native: !!window.lgsNative, shell: window.lgsNative?.version });

  // the banner shows itself only while installing; the sidebar / footer open it (close overrides until the phase changes)
  const working = (u) => ["queued", "running", "restarting"].includes(u.phase);
  // a failure (also an update restart that kept the old version) goes to the bell (업데이트) with its log, not here
  const shown = (u) => (U.open ?? working(u)) && (!!u.latest || u.phase !== "idle");
  function notices(u) {
    const L = u.latest || {}, xs = [];
    if (u.phase === "failed") xs.push({ id: "upd-fail", sec: "update", level: "warn", stamp: `${L.version || ""}|${u.cause || u.error || ""}`,
      title: "업데이트하지 못했습니다", text: `${u.cause || u.error || ""}${u.mismatch ? " · 앱을 다시 시작했지만 이전 버전 그대로입니다" : ""}`,
      detail: (u.detail || []).join("\n") || u.error || "", detailLabel: "자세한 기록", acts: [["자세히", "upd:show"], ["다시 시도", "upd:start", true]] });
    else if (u.latest && !working(u)) xs.push({ id: `upd-new:${L.version}`, sec: "update", level: "info", title: `새 버전 v${L.version}`,
      text: (L.notes || []).slice(0, 2).join(" · ") || `지금은 v${u.current}`, acts: [["변경 사항", "upd:show"], ["업데이트", "upd:start", true]] });
    if (u.ok === false && !u.latest) xs.push({ id: "upd-check", sec: "update", level: "info", stamp: (u.why || []).join("|"), title: "업데이트 확인 불가",
      text: `${u.why?.[0] || ""} ${u.why?.[1] || "업데이트 서버에 연결할 수 없습니다 (오프라인·사내망)"}`.trim(), acts: [["다시 확인", "upd:check"]] });
    const cur = W.log?.versions?.find((v) => v.version === W.log.current);
    if (cur) xs.push({ id: "whatsnew", sec: "update", level: "info", unread: false, go: "upd:news", title: "업데이트 내역",
      text: `v${cur.version} · ${cur.title?.ko || ""}`, acts: [["보기", "upd:news"]] });
    window.lgsNotify?.set("update", xs, null);
  }
  window.lgsNotify?.on("upd", (a) => (a === "check" ? check() : a === "start" ? window.lgsUpdate.start() : a === "news" ? news() : window.lgsUpdate.show()));

  // ---- 업데이트 내역 (What's new): the changelog inside the package, per version. Opened from the version in the
  // sidebar / home footer or the bell; after an update it opens by itself once per launch until 다시 보지 않기.
  const W = { log: null, auto: false, shown: false };
  const SECS = [["new", "새 기능"], ["improved", "개선"], ["fixed", "수정"]];
  document.body.insertAdjacentHTML("beforeend", `<div class="wn-back" id="wnBack" hidden><section class="wn" id="wn" role="dialog" aria-modal="true" aria-labelledby="wnT" tabindex="-1"></section></div>`);
  const wnBack = $("#wnBack"), wn = $("#wn");
  const changelog = () => W.log ? Promise.resolve(W.log) : fetch("/api/changelog").then((r) => r.json()).then((j) => (W.log = j)).catch(() => null);
  function newsHTML(d, auto) {
    const vs = d.versions || [], cur = d.current;
    const one = (v) => `<article class="wv${v.version === cur ? " cur" : ""}"><h4><span class="vn">v${esc(v.version)}</span>${v.version === cur ? `<span class="now">지금 버전</span>` : ""}<time>${esc(v.date || "")}</time></h4>
      ${v.title?.ko ? `<p class="wt">${esc(v.title.ko)}</p>` : ""}
      ${SECS.filter(([k]) => v.ko?.[k]?.length).map(([k, l]) => `<div class="ws ${k}"><h5>${l}</h5><ul>${v.ko[k].map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>`).join("")}</article>`;
    const older = d.earlier?.ko?.length ? `<article class="wv old"><h4><span class="vn">이전 주요 기능</span></h4><ul>${d.earlier.ko.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></article>` : "";
    return `<header class="wh"><span class="uic">${ic("spark")}</span><div class="ut"><b id="wnT">업데이트 내역</b><span>${auto ? `v${esc(cur)} 으로 업데이트했습니다` : `지금 v${esc(cur)} · 버전별로 추가·수정된 것`}</span></div>
      <button class="icon-btn" data-wn="close" title="닫기 (Esc)" aria-label="닫기">${ic("x")}</button></header>
      <div class="wbody">${vs.length ? vs.map(one).join("") + older : `<p class="muted">이 버전에는 업데이트 내역이 없습니다.</p>`}</div>
      <footer class="wf">${auto ? `<button class="btn ghost" data-wn="never">다시 보지 않기</button>` : ""}<span class="grow"></span><button class="btn primary" data-wn="close">확인</button></footer>`;
  }
  async function news(auto = false) {
    const d = await changelog(); if (!d) return toast("업데이트 내역을 읽지 못했습니다", "alert");
    if (auto) W.shown = true;
    W.auto = auto; wn.innerHTML = newsHTML(d, auto); wnBack.hidden = false;
    requestAnimationFrame(() => wn.focus());
  }
  async function newsClose(never) {
    wnBack.hidden = true;
    if (never) { await fetch("/api/changelog", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }).catch(() => {}); if (S) S.whatsnew = null; }
  }
  wnBack.addEventListener("click", (e) => {
    const b = e.target.closest("[data-wn]");
    if (b) return newsClose(b.dataset.wn === "never");
    if (e.target === wnBack) newsClose(false);
  });
  addEventListener("keydown", (e) => { if (e.key === "Escape" && !wnBack.hidden) { e.preventDefault(); e.stopImmediatePropagation(); newsClose(false); } }, true);
  changelog().then(() => S?.update && notices(S.update));

  function body(u) {
    const L = u.latest || {};
    const head = `<div class="uh"><span class="uic">${ic("download")}</span><div class="ut"><b>새 버전 v${esc(L.version || "")}</b><span>${esc(L.title && L.title !== L.tag ? L.title.replace(/^v[\d.]+\s*[·—-]\s*/, "") : `지금은 v${u.current}`)}</span></div>
      <button class="icon-btn" data-u="close" title="닫기" aria-label="닫기">${ic("x")}</button></div>`;
    if (u.phase === "queued") return head + `<div class="ustate"><span class="spin"></span><span><b>${esc(u.busy || "진행 중인 작업")}</b> 이 끝나면 바로 업데이트합니다</span></div>`;
    if (u.phase === "running") {
      const s = u.step || { i: 0, of: 4, label: "준비" };
      const last = (u.log || []).filter((x) => x.trim() && !x.startsWith("$")).slice(-1)[0] || "";
      return head + `<div class="uprog"><div class="ul"><span>${esc(s.label)} 중</span><span class="muted">${s.i + 1}/${s.of} · ${Math.round(u.elapsed)}초</span></div>
        <div class="ubar"><i style="--p:${(s.i + 0.5) / s.of}"></i></div>${last ? `<code>${esc(last)}</code>` : ""}</div>`;
    }
    if (u.phase === "restarting") return head + `<div class="ustate"><span class="spin"></span><span><b>설치 완료</b> · 앱을 다시 시작하고 지금 레포를 다시 엽니다</span></div>`;
    const notes = (L.notes || []).length ? `<ul class="unotes">${L.notes.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>` : "";
    // failed: the cause in plain words, the log under a fold, and 수동 업데이트 (one command that works)
    const fail = u.phase === "failed" ? `<div class="ufail">${ic("alert")}<span>업데이트하지 못했습니다. ${esc(u.cause || u.error || "")}</span></div>
      <details class="ulog" data-u="log" ${U.log ? "open" : ""}><summary>자세한 기록</summary><pre>${esc((u.detail || []).join("\n") || u.error || "")}</pre></details>
      <div class="ucmd"><span class="ul">수동 업데이트</span><code>${esc(u.manual || u.command)}</code><button class="icon-btn" data-u="copy-manual" title="복사" aria-label="수동 업데이트 명령 복사">${ic("copy")}</button></div>
      <span class="fine ufine">터미널에 붙여 넣으면 지금 버전은 그대로 둔 채 새 버전을 설치합니다</span>` : "";
    const link = L.url ? `<a href="${esc(L.url)}" target="_blank" rel="noopener">릴리스 노트</a>` : "";
    if (!u.native) {  // a browser window cannot replace the app: hand over the command
      return head + notes + `<div class="ucmd"><code>${esc(u.command)}</code><button class="icon-btn" data-u="copy" title="복사" aria-label="업데이트 명령 복사">${ic("copy")}</button></div>
        <div class="uact"><span class="fine">터미널에 붙여 넣으면 업데이트됩니다 ${link ? "· " + link : ""}</span><button class="btn ghost" data-u="later">나중에</button></div>`;
    }
    return head + notes + fail + `<div class="uact"><label class="uauto"><input type="checkbox" data-u="auto" ${u.auto ? "checked" : ""}><span class="sw"></span>자동 업데이트</label><span class="grow"></span>
      <button class="btn ghost" data-u="later">나중에</button><button class="btn primary" data-u="start">${ic(u.phase === "failed" ? "refresh" : "download", "sm")}${u.phase === "failed" ? "다시 시도" : "지금 업데이트"}</button></div>
      ${link ? `<span class="fine">${link} · 진행 중인 빌드·채팅이 있으면 끝난 뒤 업데이트합니다</span>` : ""}`;
  }

  function render() {
    const u = S && S.update;
    if (!u) return;
    notices(u);
    const show = shown(u);
    box.hidden = !show;
    box.classList.toggle("home", !$("#bar") || $("#bar").hidden);
    const at = !box.classList.contains("home") && U.at;  // next to the sidebar block that opened it
    box.style.left = at ? `${Math.round(at.x)}px` : ""; box.style.bottom = at ? `${Math.round(innerHeight - at.y)}px` : "";
    box.classList.toggle("side", !!at);
    if (show) morph(box, body(u));
  }
  async function reconnect() {  // a browser window: the server comes back on the same port
    for (let i = 0; i < 120; i++) {
      await new Promise((ok) => setTimeout(ok, 1000));
      try { const v = (await (await fetch("/api/state")).json()).version; if (v && v !== U.ver) return location.reload(); } catch (e) {}
    }
  }
  box.addEventListener("click", async (e) => {
    const t = e.target.closest("[data-u]"); if (!t) return;
    const a = t.dataset.u;
    if (a === "close") { U.open = false; return render(); }
    if (a === "copy") { navigator.clipboard?.writeText(S.update.command); return toast("업데이트 명령을 복사했습니다"); }
    if (a === "copy-manual") { navigator.clipboard?.writeText(S.update.manual || S.update.command); return toast("수동 업데이트 명령을 복사했습니다"); }
    if (a === "later") { U.open = null; S.update = await post({ action: "later" }); return render(); }
    if (a === "start") { const j = await post({ action: "start" }); if (j.error) toast(j.error, "alert"); U.open = j.error ? U.open : true; return render(); }
  });
  box.addEventListener("toggle", (e) => { if (e.target.dataset.u === "log") U.log = e.target.open; }, true);  // keep the fold across re-renders
  box.addEventListener("change", async (e) => {
    if (e.target.dataset.u === "auto") { S.update = await post({ action: "auto", on: e.target.checked }); render(); toast(S.update.auto ? "새 버전이 나오면 알아서 업데이트합니다" : "자동 업데이트를 껐습니다"); }
  });
  setInterval(() => {
    const u = S && S.update; if (!u) return;
    if (U.ver === null) U.ver = S.version;
    if (u.phase === "restarting" && U.phase !== "restarting" && !window.lgsNative) reconnect();
    if (U.phase !== null && u.phase !== U.phase) U.open = null;
    if (u.latest && U.seen && u.latest.version !== U.seen) U.open = null;  // a newer release than the one closed
    U.phase = u.phase; U.seen = u.latest?.version || U.seen;
    render();
    if (S.whatsnew && S.whatsnew === S.version && !W.shown && wnBack.hidden && !working(u)) news(true);  // after an update: once
  }, 1000);
  // the app stays open for days: ask again when the window comes back (the server throttles)
  const nudge = () => document.visibilityState === "visible" && post({ action: "focus" });
  window.addEventListener("focus", nudge); document.addEventListener("visibilitychange", nudge);
  // checking: the server's flag arrives with the next poll; show it at once on a click
  const check = () => { U.checking = Date.now(); return post({ action: "check" }).finally(() => setTimeout(() => { U.checking = 0; }, 1500)); };
  window.lgsUpdate = {
    check,
    news: () => news(false),
    show: (at) => { U.open = true; U.at = at || null; render(); },
    start: async (at) => {
      U.at = at || null;
      if (!S.update?.native) { U.open = true; return render(); }  // a browser window: the banner hands over the command
      const j = await post({ action: "start" }); if (j.error) toast(j.error, "alert");
      U.open = true; render();
    },
    state: () => S && S.update && { ...S.update, checking: S.update.checking || !!U.checking },
  };
})();
