# ruff: noqa: E501
"""A Refactoring candidate as a GitHub issue in the analysed repo.

``draft`` writes the title and markdown body (secret filter applied) and says how it can
be filed: ``api`` (connected in Settings › GitHub), ``url`` (GitHub without a connection:
the prefilled new-issue page), ``copy`` (GitLab, no remote). It also finds an open issue
already filed for the same item (hidden marker) so nobody files it twice. ``create``
files it only when the page sends the confirmed text. Issue links made here are kept per
repo in the app folder (``refactor-issues.json``).
"""

from __future__ import annotations

import json
import re
import subprocess
import urllib.parse
from pathlib import Path

from langgraph_swagger import redact
from langgraph_swagger.codehost import HostError, Remote, unsupported

LABEL = "lgs:refactor"
LABEL_COLOR = "8250df"
MARK_RE = re.compile(r"<!--\s*lgs:refactor\s+(\S+)\s*-->")
URL_MAX = 6000  # GitHub refuses new-issue URLs past ~8 KB


def marker(key: str) -> str:
    return f"<!-- lgs:refactor {key} -->"


def _git(root: str, *args: str) -> str:
    try:
        r = subprocess.run(["git", "-C", root, *args], capture_output=True, text=True, timeout=5)
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _cell(s) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ")


def _fence(text: str) -> str:
    n = max([3, *(len(m) + 1 for m in re.findall(r"`{3,}", text))])
    return "`" * n


def permalink(remote: Remote | None, root: str, short: str, file: str, line) -> tuple[str, str]:
    """(link, commit) for ``file:line`` at the analysed commit; the default branch when that
    commit is not on the remote (a local commit would 404)."""
    if not remote or not file:
        return "", ""
    sha = _git(root, "rev-parse", "--verify", "--quiet", f"{short.replace('+dirty', '')}^{{commit}}") if short else ""
    ref = sha if sha and _git(root, "branch", "-r", "--contains", sha) else ""
    if not ref:
        ref = (_git(root, "rev-parse", "--abbrev-ref", "origin/HEAD") or "origin/main").split("/", 1)[-1]
    path = _git(root, "rev-parse", "--show-prefix") + file
    q = urllib.parse.quote(path)
    return f"{remote.web}/{remote.slug}/blob/{ref}/{q}" + (f"#L{line}" if line else ""), sha


def compose(it: dict, ctx: dict) -> tuple[str, str]:
    """Title and body (markdown, no marker: ``create`` appends it)."""
    rule_title = it.get("title") or it.get("rule")
    group = "삭제 후보" if it.get("group") == "remove" else "수정 후보"
    title = f"[Refactoring] {rule_title}: {it.get('target')}"
    loc = f"{it.get('file')}:{it['line']}" if it.get("line") else str(it.get("file") or "")
    link = ctx.get("link")
    where = f"[`{loc}`]({link})" if link else f"`{loc}`"
    commit = (ctx.get("commit") or ctx.get("short") or "")[:7]
    rows = [("규칙", f"{rule_title} ({group})"), ("판단 근거", ctx.get("proves") or "")]
    rows += [("찾아본 결과" if i == 0 else "", e) for i, e in enumerate(it.get("evidence") or [])]
    out = [
        f"**{rule_title}** · {group}",
        "",
        it.get("why") or "",
        "",
        f"**위치** {where}" + (f" (분석 커밋 `{commit}`)" if commit else ""),
        "",
        "### 근거",
        "",
        "| 항목 | 내용 |",
        "|---|---|",
        *[f"| {_cell(k)} | {_cell(v)} |" for k, v in rows],
    ]
    fx = it.get("fix") or {}
    patch = "".join(f.get("patch") or "" for f in fx.get("files") or [])
    if patch and fx.get("kind") != "highlight":
        f = _fence(patch)
        out += ["", "### 제안 패치" if fx.get("kind") == "suggest" else "### 삭제 패치", "",
                f"{f}diff", patch.rstrip("\n"), f]  # fmt: skip
        if fx.get("note"):
            out += ["", fx["note"]]
        out += ["", "레포 루트에서 `git apply` 로 적용할 수 있습니다."]
    elif (it.get("code") or {}).get("lines"):
        c = it["code"]
        body = "\n".join(c["lines"])
        f = _fence(body)
        out += ["", f"### 코드 ({it.get('file')}:{c['start']}–{c['start'] + len(c['lines']) - 1})", "",
                f"{f}python", body, f]  # fmt: skip
    if ctx.get("before"):
        out += ["", "### 삭제 전에 확인" if it.get("group") == "remove" else "### 수정 전에 확인", "",
                f"- [ ] {ctx['before']}"]  # fmt: skip
    out += ["", "---",
            f"<sub>LangGraph Swagger v{ctx.get('version') or 'dev'} Refactoring 에서 만든 Issue 입니다. "
            "코드만 읽고 규칙으로 판단했습니다(실행·AI 없음). 항목 키 "
            f"`{it.get('key')}`</sub>"]  # fmt: skip
    return redact.text(title), redact.text("\n".join(out))


def new_issue_url(remote: Remote, title: str, body: str) -> tuple[str, bool]:
    """The prefilled new-issue page; (url, cut) — a long body is cut (the full text is copied)."""
    cut = False
    while True:
        q = urllib.parse.urlencode({"title": title, "body": body, "labels": LABEL})
        if len(q) <= URL_MAX or len(body) < 200:
            break
        body, cut = body[: int(len(body) * 0.8)].rstrip() + "\n\n…(전체 내용은 클립보드에 복사했습니다)", True
    return f"{remote.web}/{remote.slug}/issues/new?{q}", cut


class Store:
    """Issue links made from the app: {"host/owner/repo": {item key: {number, url}}}."""

    def __init__(self, home: Path) -> None:
        self.f = home / "refactor-issues.json"

    def all(self) -> dict:
        try:
            return json.loads(self.f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def of(self, remote: Remote | None) -> dict:
        return self.all().get(f"{remote.host}/{remote.slug}", {}) if remote else {}

    def put(self, remote: Remote, key: str, link: dict | None) -> None:
        d = self.all()
        repo = d.setdefault(f"{remote.host}/{remote.slug}", {})
        if link:
            repo[key] = {"number": link["number"], "url": link["url"]}
        else:
            repo.pop(key, None)
        self.f.parent.mkdir(parents=True, exist_ok=True)
        self.f.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def how(remote: Remote | None, client) -> tuple[str, str]:
    """(mode, why) — api / url / copy."""
    if not remote:
        return "copy", "이 프로젝트에는 git remote 가 없습니다. 내용을 복사해 이슈 트래커에 붙여 넣으세요."
    if unsupported(remote):
        return "copy", "GitLab 레포는 아직 Issue 등록을 지원하지 않습니다. 내용을 복사해 붙여 넣으세요."
    if not client:
        return "url", f"{remote.host} 에 연결되어 있지 않아 브라우저의 새 Issue 화면으로 엽니다. 설정 › GitHub 에서 연결하면 앱에서 바로 등록합니다."
    return "api", ""


def draft(remote: Remote | None, client, store: Store, it: dict, ctx: dict) -> dict:
    title, body = compose(it, ctx)
    mode, why = how(remote, client)
    out = {"title": title, "body": body, "mode": mode, "why": why, "repo": remote.slug if remote else "",
           "host": remote.host if remote else "", "marker": marker(it["key"]), "label": LABEL}  # fmt: skip
    if mode == "api":
        try:
            dup = client.find_marked(marker(it["key"]), LABEL)
        except HostError as e:
            dup, out["dup_error"] = None, str(e)
        if dup:
            out["dup"] = dup
            store.put(remote, it["key"], dup)
    return out


def create(remote: Remote, client, store: Store, key: str, title: str, body: str) -> dict:
    """File the confirmed issue: secret filter again (the text was editable), marker last."""
    title = redact.text(title.strip())[:256]
    if not title:
        return {"error": "제목을 입력하세요."}
    body = redact.text(MARK_RE.sub("", body).rstrip()) + "\n\n" + marker(key)
    try:
        dup = client.find_marked(marker(key), LABEL)
        if dup:
            store.put(remote, key, dup)
            return {"dup": dup}
        labeled = client.ensure_label(LABEL, LABEL_COLOR, "LangGraph Swagger Refactoring 후보")
        out = client.create_issue(title, body, [LABEL] if labeled else [], [])
    except HostError as e:
        return {"error": str(e)}
    store.put(remote, key, out)
    return {"ok": True, **out, "labeled": labeled}


if __name__ == "__main__":  # self-check, no network
    it = {"key": "unused_tool:search", "rule": "unused_tool", "group": "remove", "title": "미사용 tool",
          "target": "search", "file": "app/tools.py", "line": 3, "why": "w", "evidence": ["a|b"],
          "fix": {"kind": "remove", "files": [{"patch": "--- a/x\n+++ b/x\n@@ -1 +0,0 @@\n-api_key = 'sk-abcdefghijklmnopqrstuvwxyz0123'\n"}]}}  # fmt: skip
    t, b = compose(it, {"version": "9.9.9", "before": "확인", "proves": "p", "link": "https://h/x#L3"})
    assert t == "[Refactoring] 미사용 tool: search" and "a\\|b" in b and "```diff" in b
    assert "sk-abcdefghijklmnopqrstuvwxyz0123" not in b, b
    assert "v9.9.9" in b and "- [ ] 확인" in b
    u, cut = new_issue_url(Remote("github.com", "o", "r"), t, b * 200)
    assert cut and len(u) < 8192
    assert MARK_RE.search(marker("a:b"))[1] == "a:b"
    print("refactor_issue ok")
