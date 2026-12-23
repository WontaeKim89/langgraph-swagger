// home: first-visit intro, shown only while the recent list is empty (see renderHome in app.html).
// Each tile: what the task took before → what the map gives. Drawings use the fictional demo repo travel-agent.
const F3 = [
  { k: "map", t: "Map", pain: "graph.py 부터 파일 20개를 열어 흐름 추적", gain: "노드 · 경로 · 호출을 지도 한 장으로", meta: "노드 9 · 경로 12 · LLM 4" },
  { k: "state", t: "State", pain: "print 로 state 값 추적", gain: "노드별 읽기 · 쓰기 표시", meta: "state 필드 6" },
  { k: "trace", t: "Trace 재생", pain: "로그로 실행 경로 재구성", gain: "지도 위에서 단계별 재생", meta: "7단계 · 5.1s" },
  { k: "refactor", t: "Inspection", pain: "납품 직전 보안 진단에서 처음 보는 지적", gain: "보안약점 · 취약 패키지 · 삭제 후보를 개발 중에", meta: "보안 4 · 삭제 후보 3" },
  { k: "versions", t: "Versions", pain: "머지 diff 를 읽고 언제 흐름이 바뀌었는지 추측", gain: "머지마다 바뀐 노드 · 경로와 그 시점 지도", meta: "#14 · +2 −1" },
  { k: "ask", t: "Ask", pain: "코드 위치를 찾으려고 전체 검색", gain: "지도를 근거로 질문", meta: null },  // Ask: the platform shortcut, filled in at render
];
const ISO3 = "matrix(.866,.5,-.866,.5,0,0)";
const nw = (s) => 26 + s.length * 5.3;
// node: rounded card + kind marker + label (mono)
const ND = (x, y, s, kind = "", cls = "", w = nw(s)) =>
  `<g class="zn ${kind} ${cls}"><rect class="znd" x="${x - w / 2}" y="${y - 12}" width="${w}" height="24" rx="6"/><rect class="zk" x="${x - w / 2 + 8}" y="${y - 3}" width="6" height="6" rx="1.6"/><text class="zt" x="${x - w / 2 + 19}" y="${y + 3}">${s}</text></g>`;
const PL = (x, y, s, cls = "") => { const w = s.length * 5.6 + 18; return `<g class="zn zpill ${cls}"><rect class="znd" x="${x - w / 2}" y="${y - 10}" width="${w}" height="20" rx="10"/><text class="zt zc" x="${x}" y="${y + 3}">${s}</text></g>`; };
const ED = (d, cls = "") => `<path class="ze ${cls}" d="${d}"${cls.includes("zac") ? ' pathLength="1"' : ""}/>`;
const TX = (x, y, s, cls = "") => `<text class="zt ${cls}" x="${x}" y="${y}">${s}</text>`;
const CARD = (x, y, w, h, inner = "", cls = "") => `<g class="zcard ${cls}"><rect class="zsheet" x="${x}" y="${y}" width="${w}" height="${h}" rx="8"/>${inner}</g>`;
const CODE = (x, y, w, rows) => rows.map(([n, c, s], i) =>
  `<rect class="zrow ${c}" x="${x}" y="${y + i * 15}" width="${w}" height="15"/><text class="zt zln" x="${x + 6}" y="${y + i * 15 + 10.5}">${n}</text><text class="zt zcode ${c}" x="${x + 24}" y="${y + i * 15 + 10.5}">${s}</text>`).join("");
const D3 = {
  map: { w: 560, h: 300, g: () =>
    // before: scattered files
    [["graph.py", 18, 36, -6], ["supervisor.py", 40, 112, 4], ["tools.py", 8, 190, -3], ["refund_agent.py", 52, 246, 5]].map(([f, x, y, r]) =>
      `<g class="zfile" transform="rotate(${r} ${x + 50} ${y + 22})">${CARD(x, y, 104, 44, `<text class="zt" x="${x + 8}" y="${y + 13}">${f}</text><rect class="zbar" x="${x + 8}" y="${y + 21}" width="70" height="3.5" rx="1.7"/><rect class="zbar" x="${x + 8}" y="${y + 28}" width="52" height="3.5" rx="1.7"/><rect class="zbar" x="${x + 8}" y="${y + 35}" width="62" height="3.5" rx="1.7"/>`)}</g>`).join("") +
    ED("M162 150C178 150 184 150 196 150", "zgo") + `<path class="zarrow" d="M190 144l8 6-8 6"/>` +
    ED("M234 150H252") + ED("M318 150H336") + ED("M408 150C426 150 426 84 444 84") + ED("M408 150H444") + ED("M408 150C426 150 426 216 444 216") +
    ED("M496 84C512 84 512 150 528 150") + ED("M496 150H528") + ED("M496 216C512 216 512 150 528 150", "zdash") +
    ED("M234 150H252M318 150H336M408 150H444M496 150H528", "zac") +
    PL(216, 150, "START") + ND(285, 150, "guardrail", "k-sub") + ND(372, 150, "supervisor", "k-llm", "hot") +
    ND(470, 84, "fare_agent", "k-agent") + ND(470, 150, "hotel_agent", "k-agent", "hot") + ND(470, 216, "ask_clarify", "k-hitl") + PL(548, 150, "END") },
  state: { w: 300, h: 200, g: () =>
    ND(62, 112, "supervisor", "k-llm", "hot") +
    ED("M100 104C124 104 120 70 142 70", "zdash") + ED("M100 120C126 120 120 106 142 106", "zac") +
    CARD(138, 22, 150, 160, TX(150, 40, "TravelState", "zh") +
      [["messages", "R"], ["route", "W"], ["itinerary", "R"], ["budget", ""], ["traveler", "R"], ["locale", ""]].map(([f, m], i) =>
        `<rect class="zrow ${m === "W" ? "hot" : ""}" x="139" y="${54 + i * 20}" width="148" height="20"/><text class="zt" x="150" y="${68 + i * 20}">${f}</text>${m ? `<rect class="ztag ${m === "W" ? "w" : ""}" x="262" y="${58 + i * 20}" width="16" height="12" rx="3"/><text class="zt zc ztg" x="270" y="${67.5 + i * 20}">${m}</text>` : ""}`).join("")) },
  trace: { w: 300, h: 200, g: () =>
    ED("M58 112C74 112 74 62 90 62") + ED("M150 62C166 62 166 112 182 112") + ED("M232 112C246 112 246 62 260 62", "zdash") +
    ED("M58 112C74 112 74 62 90 62M150 62C166 62 166 112 182 112", "zac") +
    PL(36, 112, "START", "hot") + ND(120, 62, "rewrite", "k-llm", "hot") + ND(207, 112, "supervisor", "k-llm", "hot") + ND(286, 62, "hotel_agent", "k-agent") +
    [[36, 92, 1], [120, 42, 2], [207, 92, 3]].map(([x, y, n]) => `<g class="zstep"><circle cx="${x}" cy="${y}" r="7"/><text class="zt zc" x="${x}" y="${y + 3}">${n}</text></g>`).join("") +
    TX(104, 86, "0.42s", "zdim") + TX(191, 136, "1.18s", "zdim") + `<circle class="zpulse" cx="246" cy="87" r="4.5"/>` +
    `<g class="ztl"><rect class="ztrack" x="20" y="168" width="270" height="5" rx="2.5"/><rect class="zfill" x="20" y="168" width="120" height="5" rx="2.5"/>` +
    [0, 1, 2, 3, 4, 5, 6].map((i) => `<rect class="ztick ${i < 4 ? "on" : ""}" x="${24 + i * 43}" y="160" width="1.5" height="${i < 4 ? 6 : 5}"/>`).join("") + TX(258, 188, "4 / 7", "zdim") + `</g>` },
  versions: { w: 300, h: 200, g: () =>
    ND(46, 60, "supervisor", "k-llm") + ND(52, 128, "ask_clarify", "k-hitl", "add") + ND(56, 176, "clarify", "k-hitl", "del") +
    ED("M46 72V116", "zac") + ED("M30 72C20 110 26 150 40 164", "zgone") +
    `<g class="zbadge add" transform="translate(${52 + nw("ask_clarify") / 2} 117)"><circle r="7"/><path d="M-3 0h6M0 -3v6"/></g>` +
    CARD(118, 18, 176, 168, TX(130, 36, "graph.py", "zh") + TX(250, 36, "+2 −1", "zdim") +
      CODE(119, 46, 174, [["41", "", "add_node(\"supervisor\")"], ["42", "del", "add_node(\"clarify\")"], ["42", "add", "add_node(\"ask_clarify\")"], ["43", "", "add_edge(START, \"guard\")"], ["44", "add", "add_edge(\"supervisor\","], ["45", "add", "  \"ask_clarify\")"], ["46", "", "compile()"], ["47", "", ""]])) },
  refactor: { w: 300, h: 200, g: () =>
    PL(30, 60, "START") + ED("M52 60H72") + ND(120, 60, "supervisor", "k-llm") + ED("M168 60H188") + ND(232, 60, "finalize", "k-llm") +
    ND(84, 130, "legacy_router", "", "dead") + `<g class="zbadge warn" transform="translate(${84 + nw("legacy_router") / 2} 119)"><circle r="7"/><path d="M0 -3v3.4M0 2.6v.4"/></g>` +
    ED("M150 136C164 136 162 150 176 150", "zac") +
    CARD(172, 104, 122, 76, TX(182, 121, "삭제 후보", "zh") + CODE(173, 130, 120, [["17", "del", "add_node(\"legacy…"], ["58", "del", "def legacy_router("], ["59", "del", "  return \"fare\""]])) },
  ask: { w: 300, h: 200, g: () =>
    ED("M66 140H86") + ED("M168 140H186") + ND(36, 140, "guard", "k-sub") + `<rect class="zsel" x="${127 - nw("refund_agent") / 2 - 5}" y="123" width="${nw("refund_agent") + 10}" height="34" rx="9"/>` + ND(127, 140, "refund_agent", "k-agent", "hot") + ND(222, 140, "finalize", "k-llm") +
    `<g class="zcard"><path class="zsheet" d="M96 14h188a8 8 0 0 1 8 8v66a8 8 0 0 1-8 8h-138l-14 14v-14h-36a8 8 0 0 1-8-8v-66a8 8 0 0 1 8-8z"/>` +
    TX(108, 34, "환불은 어느 노드에서 처리하나요?", "zq") + `<rect class="zbar hot" x="108" y="46" width="150" height="4" rx="2"/><rect class="zbar" x="108" y="56" width="120" height="4" rx="2"/>` +
    `<rect class="zref" x="108" y="68" width="118" height="15" rx="4"/>${TX(114, 79, "refund_agent · graph.py:58", "zref-t")}</g>` +
    ((k = MOD + "K", w = 14 + k.length * 6) => `<g class="zkey"><rect class="zkc" x="${278 - w}" y="172" width="${w}" height="18" rx="5"/>${TX(278 - w / 2, 185, k, "zc zkt")}</g>`)() },
};
const WIDE = matchMedia("(min-width: 1441px)");  // matches the 2-column switch in home.css
function iso3(k, uid) {
  const d = D3[k], body = d.g();
  // projected bbox of the flat drawing: x' in [-h*.866, w*.866], y' in [0, (w+h)*.5]
  const x0 = -d.h * 0.866, x1 = d.w * 0.866, y1 = (d.w + d.h) * 0.5;
  const pad = k === "map" ? 10 : 6, W = x1 - x0 + pad * 2, H = y1 + pad * 2 + 8;
  const grid = `<rect class="zgrid" x="-260" y="-260" width="${d.w + 520}" height="${d.h + 520}" fill="url(#${uid}p)"/>`;
  const top = (k === "map" ? 0.2 : 0.34) * H * (WIDE.matches ? 1 : 0);
  return `<svg class="z-svg" viewBox="${x0 - pad} ${-pad - top} ${W} ${H + top}" preserveAspectRatio="xMidYMid slice" aria-hidden="true"><defs>` +
    `<linearGradient id="${uid}g" x1="0" x2="1"><stop offset="0"/><stop offset="1"/></linearGradient>` +
    `<pattern id="${uid}p" width="14" height="14" patternUnits="userSpaceOnUse"><circle cx="1.5" cy="1.5" r="1" class="zgdot"/></pattern></defs>` +
    `<g style="--ac:url(#${uid}g)"><g transform="${ISO3}">${grid}</g>` +
    `<g class="zsides" transform="translate(0,5)"><g transform="${ISO3}">${body}</g></g><g class="ztop" transform="${ISO3}">${body}</g></g></svg>`;
}
function introHTML() {
  // tiles take focus so a keyboard user can play each scene; the label reads the before → after line
  const tile = (f, i) => `<article class="z-t z-${f.k}" tabindex="0" aria-label="${f.t}. 기존: ${f.pain}. 지금: ${f.gain}."><div class="z-art">${iso3(f.k, "z" + i)}</div>
    <header aria-hidden="true"><span class="z-meta">${f.meta ?? MOD + "K"}</span><h4>${f.t}</h4><p><s>${f.pain}</s><span class="z-arr">→</span><b>${f.gain}</b></p></header></article>`;
  return `<div class="z-wrap"><div class="z-head"><div><h3>LangGraph 에이전트의 구조 · 변경 · 실행 경로를 한 화면에서</h3>
    <p>지도는 코드를 읽어서 그리고 그래프를 실행하지 않습니다. 아래 그림은 데모 레포 <span class="mono">travel-agent</span> 예시입니다.</p></div>
    <ol class="z-steps" aria-label="시작 순서"><li><i>1</i>폴더 열기</li><li><i>2</i>지도 생성</li><li><i>3</i>변경 시 자동 갱신</li></ol></div>
    <section class="z-intro" aria-label="기능 소개">${F3.map(tile).join("")}</section></div>`;
}
// the drawings' viewBox depends on the layout, so redraw when the window crosses the 2-column switch
WIDE.addEventListener("change", () => { const w = document.querySelector("#recents > .z-wrap"); if (w) w.outerHTML = introHTML(); });
