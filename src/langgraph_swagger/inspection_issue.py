# ruff: noqa: E501
"""Inspection findings as GitHub issues: one issue per finding, or one summary checklist issue.

Built on the Refactoring issue layer (``refactor_issue``: permalink, new-issue URL, link store,
api / url / copy). Added here: one pass over the open issues to find every finding already filed
(hidden marker ``<!-- lgs:inspection KEY -->``), labels ``lgs:inspection`` + ``severity:*``, and a
create call that waits and retries on 403 / 429 (secondary rate limits) so a bulk run can keep
what it made and report only what failed. The page drives the run one item at a time (about a
second apart), so closing the window keeps every issue already made.
"""

from __future__ import annotations

import re
import time

from langgraph_swagger import inspection, redact, refactor
from langgraph_swagger import refactor_issue as ri
from langgraph_swagger.codehost import HostError
from langgraph_swagger.refactor_issue import _cell, _fence, how

LABEL = "lgs:inspection"
LABEL_COLOR = "d73a4a"
SEV_COLOR = {"high": "b60205", "medium": "fbca04", "low": "c5def5"}
MARK_RE = re.compile(r"<!--\s*lgs:(?:inspection|refactor)\s+(.+?)\s*-->")  # 품질 keys (rule:target) carry spaces
KEY_RE = re.compile(r"^[a-z_]+:.+$")
PAGES = 10  # open labelled issues read for duplicates: 1000


def marker(key: str) -> str:
    return f"<!-- lgs:inspection {key} -->"


def _std(rule: str) -> list[tuple[str, str, str]]:
    """(기준 · 판, 항목, 제목) rows: our own rule first, then the mapped standard items."""
    eds = {s["key"]: f"{s['name']} {s['edition']}" for s in inspection.STD["standards"]}
    rs = inspection.ruleset()
    eds["lgs"] = f"LGS 자체 규칙 v{rs['version']}"
    return [(eds[t["std"]], t["label"] if t["std"] != "kisa" and t["std"] != "mois" else f"{t['id']} ({t['label']})", t["title"]) for t in inspection.tags(rule)]


def _quality(it: dict) -> dict:
    """A 품질/리팩토링 item (Refactoring rule) with the facts the rows need: title, severity, group."""
    g, title, proves = refactor.RULES[it["rule"]]
    return {"title": it.get("title") or title, "group": it.get("group") or g, "proves": proves, "severity": inspection.QUALITY_SEV.get(it.get("group") or g, "low")}


def compose(it: dict, ctx: dict) -> tuple[str, str]:
    """Title and markdown body of one finding (no marker: ``create`` appends it)."""
    if it["rule"] not in inspection.RULES:  # 품질/리팩토링: the Refactoring issue body, Inspection title
        q = _quality(it)
        _, body = ri.compose({**it, "title": q["title"], "group": q["group"]}, {**ctx, "proves": q["proves"], "before": it.get("before") or ""})
        loc = f"{it.get('file')}:{it['line']}" if it.get("line") else str(it.get("file") or "")
        return redact.text(f"[Inspection][{inspection.SEV[q['severity']]}] {q['title']}: {it.get('target') or loc}")[:256], body
    m = inspection.RULES[it["rule"]]
    sev = inspection.SEV.get(it.get("severity"), "")
    loc = f"{it.get('file')}:{it['line']}" if it.get("line") else str(it.get("file") or "")
    link = ctx.get("link")
    where = f"[`{loc}`]({link})" if link else f"`{loc}`"
    commit = (ctx.get("commit") or ctx.get("short") or "")[:7]
    title = f"[Inspection][{sev}] {m['title']}: {loc}"
    out = [f"**{m['title']}** · 심각도 {sev} · {inspection.CATS[m['cat']]}", "", it.get("why") or "", "",
           f"**위치** {where}" + (f" (분석 커밋 `{commit}`)" if commit else ""), "", "### 기준 항목", "",
           "| 기준 · 판 | 항목 | 제목 |", "|---|---|---|", *[f"| {_cell(k)} | {_cell(v)} | {_cell(t)} |" for k, v, t in _std(it["rule"])],
           "", f"<sub>기준표 {inspection.STD['table']}</sub>"]  # fmt: skip
    if it.get("evidence"):
        out += ["", "### 근거", "", *[f"- {e}" for e in it["evidence"]]]
    c = it.get("code") or {}
    if c.get("lines"):
        body = "\n".join(c["lines"])
        f = _fence(body)
        out += ["", f"### 코드 ({it.get('file')}:{c['start']}–{c['start'] + len(c['lines']) - 1})", "", f"{f}{'python' if str(it.get('file')).endswith('.py') else ''}", body, f]
    out += ["", "### 고치는 법", "", m["text"][3], "", "---",
            f"<sub>LangGraph Swagger v{ctx.get('version') or 'dev'} Inspection 자체 점검 결과입니다(코드만 읽고 규칙으로 판단, 실행·AI 없음). "
            f"행안부 진단이나 보안성 검토를 대신하지 않습니다. 항목 키 `{it.get('key')}`</sub>"]  # fmt: skip
    return redact.text(title)[:256], redact.text("\n".join(out))


def _short(s: str, n: int = 140) -> str:
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def compose_summary(items: list[dict], ctxs: dict, ctx: dict) -> tuple[str, str]:
    """One issue with a checklist line per finding (every finding's marker is added by create)."""
    day = time.strftime("%Y-%m-%d")
    order = {"high": 0, "medium": 1, "low": 2}
    items = sorted(items, key=lambda i: (order.get(i.get("severity"), 3), i.get("file") or "", i.get("line") or 0))
    n = {s: sum(1 for i in items if i.get("severity") == s) for s in order}
    title = f"[Inspection] 자체 점검 {day}: {len(items)}건 (높음 {n['high']} · 중간 {n['medium']} · 낮음 {n['low']})"
    out = [f"자체 점검 결과 {len(items)}건입니다. 고친 항목은 체크하세요.", ""]
    for it in items:
        qy = it["rule"] not in inspection.RULES
        m = {"title": _quality(it)["title"], "cat": "quality"} if qy else inspection.RULES[it["rule"]]
        loc = f"{it.get('file')}:{it['line']}" if it.get("line") else str(it.get("file") or "")
        link = (ctxs.get(it["key"]) or {}).get("link")
        std = "" if qy else ", ".join([t["label"] for t in inspection.tags(it["rule"]) if t["std"] in ("kisa", "cwe", "top10", "llm")][:3])
        std = std or (f"LGS-{it['rule']}" if qy else inspection.CATS[m["cat"]])
        out.append(f"- [ ] **{inspection.SEV.get(it.get('severity'), '')}** · {m['title']} · " + (f"[`{loc}`]({link})" if link else f"`{loc}`") + f" · {std} — {_cell(_short(it.get('why') or ''))}")
    commit = (ctx.get("commit") or ctx.get("short") or "")[:7]
    out += ["", "---", f"<sub>LangGraph Swagger v{ctx.get('version') or 'dev'} Inspection 자체 점검 결과" + (f" (분석 커밋 `{commit}`)" if commit else "")
            + f". 적용 기준: {inspection.stamp_line()}. 행안부 진단이나 보안성 검토를 대신하지 않습니다.</sub>"]  # fmt: skip
    return redact.text(title)[:256], redact.text("\n".join(out))


def existing(client) -> dict:
    """{item key: issue link} for every open issue carrying an inspection marker."""
    found: dict = {}
    for q in (f"labels={LABEL}&", ""):
        for page in range(1, (PAGES if q else 1) + 1):
            rows = client.rest("GET", f"/repos/{client.r.slug}/issues?state=open&per_page=100&{q}sort=created&page={page}") or []
            for i in rows:
                if "pull_request" in i:
                    continue
                for k in MARK_RE.findall(i.get("body") or ""):
                    found.setdefault(k, {"number": i["number"], "url": i["html_url"], "title": i["title"]})
            if len(rows) < 100:
                break
    return found


def plan(remote, client, store, items: list[dict], ctxs: dict, ctx: dict) -> dict:
    """Drafts for every item + the summary, how they can be filed, and which exist already."""
    mode, why = how(remote, client)
    out = {"mode": mode, "why": why, "repo": remote.slug if remote else "", "label": LABEL, "dups": {}, "drafts": []}
    for it in items:
        t, b = compose(it, {**ctx, **(ctxs.get(it["key"]) or {})})
        out["drafts"].append({"key": it["key"], "title": t, "body": b, "severity": it.get("severity", "")})
    out["summary"] = dict(zip(("title", "body"), compose_summary(items, ctxs, ctx)))
    if mode == "api":
        try:
            dups = existing(client)
        except HostError as e:
            dups, out["dup_error"] = {}, str(e)
        out["dups"] = {k: v for k, v in dups.items() if k in {i["key"] for i in items}}
        for k, v in out["dups"].items():
            store.put(remote, k, v)
    return out


_labels: dict = {}  # repo -> labels known to exist (or not allowed) this run


def _ensure(client, sev: str) -> list[str]:
    have = _labels.setdefault(client.r.slug, {})
    want = [(LABEL, LABEL_COLOR, "LangGraph Swagger Inspection 자체 점검")]
    if sev in SEV_COLOR:
        want.append((f"severity:{sev}", SEV_COLOR[sev], f"심각도 {inspection.SEV[sev]}"))
    for name, color, desc in want:
        if name not in have:
            have[name] = client.ensure_label(name, color, desc)
    return [n for n, _c, _d in want if have.get(n)]


def create(remote, client, store, keys: list[str], title: str, body: str, sev: str = "", retries: int = 3, sleep=time.sleep) -> dict:
    """File one issue for ``keys`` (one finding, or the summary of many). 403 / 429 wait
    (Retry-After, else 2 / 4 / 8 s) and retry; after ``retries`` the item is reported failed."""
    title = redact.text(title.strip())[:256]
    if not title:
        return {"error": "제목을 입력하세요."}
    body = redact.text(MARK_RE.sub("", body).rstrip()) + "\n\n" + "\n".join(marker(k) for k in keys)
    labels: list = []
    for attempt in range(retries + 1):
        try:
            if not labels:
                labels = _ensure(client, sev) or [""]
            out = client.create_issue(title, body, [x for x in labels if x], [])
            break
        except HostError as e:
            if e.status not in (403, 429, 502, 503) or attempt == retries or (e.status == 403 and "권한" in str(e) and not e.retry_after):
                return {"error": str(e), "status": e.status}
            sleep(min(60.0, e.retry_after or 2.0 ** (attempt + 1)))
    for k in keys:
        store.put(remote, k, out)
    return {"ok": True, **out, "labeled": bool([x for x in labels if x])}


if __name__ == "__main__":  # self-check, no network
    import tempfile
    from pathlib import Path

    from langgraph_swagger.codehost import Remote
    from langgraph_swagger.refactor_issue import Store

    it = {"key": "sql_injection:a.py@12345678", "rule": "sql_injection", "severity": "high", "file": "a.py", "line": 3,
          "why": "w|x", "evidence": ["e"], "code": {"start": 1, "lines": ["k = 'sk-abcdefghijklmnopqrstuvwxyz0123'"]}}  # fmt: skip
    t, b = compose(it, {"version": "9", "link": "https://h/a.py#L3"})
    assert t.startswith("[Inspection][높음] SQL 삽입: a.py:3") and "CWE-89" in b and "전문가 검토 전" not in b and "LGS-sql_injection" in b and "KISA 1-1" in b, (t, b)
    assert "sk-abcdefghijklmnopqrstuvwxyz0123" not in b
    st, sb = compose_summary([it, {**it, "key": "k2", "severity": "low", "line": 9}], {}, {})
    assert "2건 (높음 1 · 중간 0 · 낮음 1)" in st and sb.index("a.py:3") < sb.index("a.py:9") and "w\\|x" in sb
    qi = {"key": "unused_tool:graph › t", "rule": "unused_tool", "severity": "low", "file": "g.py", "line": 4, "why": "w", "target": "graph › t",
          "fix": {"kind": "remove", "files": [{"patch": "--- a/g.py\n+++ b/g.py\n@@ -4 +4 @@\n-x\n"}]}}  # fmt: skip
    qt, qb = compose(qi, {})
    assert qt == "[Inspection][낮음] 미사용 tool: graph › t" and "### 삭제 패치" in qb and "삭제 후보" in qb, (qt, qb)
    st, sb = compose_summary([it, {**qi, "severity": "medium", "group": "fix"}], {}, {})
    assert "높음 1 · 중간 1" in st and "LGS-unused_tool" in sb, sb
    assert MARK_RE.findall(marker(qi["key"])) == [qi["key"]] and MARK_RE.findall("<!-- lgs:refactor dead_route_key:x -->") == ["dead_route_key:x"]

    class Fake:
        r = Remote("github.com", "o", "r")

        def __init__(self, fails):
            self.fails, self.made = fails, []

        def ensure_label(self, *a):
            return True

        def create_issue(self, title, body, labels, assignees):
            if self.fails:
                raise HostError("limit", self.fails.pop(0), 1)
            self.made.append((title, body, labels))
            return {"number": 7, "url": "https://github.com/o/r/issues/7"}

        def rest(self, method, path):
            return [{"number": 41, "html_url": "u41", "title": "t", "body": "x " + marker("k1")}] if "page=1" in path else []

    with tempfile.TemporaryDirectory() as d:
        store, waits = Store(Path(d)), []
        f = Fake([403, 429])
        r = create(f.r, f, store, ["k1", "k2"], "T", "B", "high", sleep=waits.append)
        assert r["ok"] and waits == [1, 1] and f.made[0][2] == ["lgs:inspection", "severity:high"], (r, waits)
        assert marker("k1") in f.made[0][1] and marker("k2") in f.made[0][1]
        assert store.of(f.r)["k2"]["number"] == 7
        r = create(f.r, Fake([429, 429, 429, 429]), store, ["k3"], "T", "B", sleep=lambda s: None)
        assert r["status"] == 429 and "k3" not in store.of(f.r)
        assert existing(Fake([]))["k1"]["number"] == 41
    print("inspection_issue ok")
