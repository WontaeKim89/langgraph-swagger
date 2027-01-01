# ruff: noqa: E501
"""What filing a finding as a GitHub issue needs besides its text (``inspection_issue`` writes that).

``how`` says how it can be filed: ``api`` (connected in Settings › GitHub), ``url`` (GitHub without a
connection: the prefilled new-issue page), ``copy`` (GitLab, no remote). ``permalink`` is the line on
GitHub at the analysed commit. Issue links made here are kept per repo in the app folder
(``refactor-issues.json``, the name from when only Refactoring filed issues).
"""

from __future__ import annotations

import functools
import json
import re
import subprocess
import time
import urllib.parse
from pathlib import Path

from langgraph_swagger.codehost import Remote, unsupported

LABEL = "lgs:inspection"
URL_MAX = 6000  # GitHub refuses new-issue URLs past ~8 KB


def _git(root: str, *args: str) -> str:
    try:
        r = subprocess.run(["git", "-C", root, *args], capture_output=True, text=True, timeout=5)
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _fence(text: str) -> str:
    n = max([3, *(len(m) + 1 for m in re.findall(r"`{3,}", text))])
    return "`" * n


@functools.lru_cache(maxsize=8)
def _ref(root: str, short: str, _tick: int) -> tuple[str, str, str]:
    """(ref to link to, analysed commit, the project's folder in the repo): the same for every item of one request,
    so git is asked once (200 items asked it 800 times); ``_tick`` lets it go after a few seconds."""
    sha = _git(root, "rev-parse", "--verify", "--quiet", f"{short.replace('+dirty', '')}^{{commit}}") if short else ""
    ref = sha if sha and _git(root, "branch", "-r", "--contains", sha) else ""
    if not ref:
        ref = (_git(root, "rev-parse", "--abbrev-ref", "origin/HEAD") or "origin/main").split("/", 1)[-1]
    return ref, sha, _git(root, "rev-parse", "--show-prefix")


def permalink(remote: Remote | None, root: str, short: str, file: str, line) -> tuple[str, str]:
    """(link, commit) for ``file:line`` at the analysed commit; the default branch when that
    commit is not on the remote (a local commit would 404)."""
    if not remote or not file:
        return "", ""
    ref, sha, prefix = _ref(root, short, int(time.time() // 5))
    path = prefix + file
    q = urllib.parse.quote(path)
    return f"{remote.web}/{remote.slug}/blob/{ref}/{q}" + (f"#L{line}" if line else ""), sha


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


if __name__ == "__main__":  # self-check, no network
    u, cut = new_issue_url(Remote("github.com", "o", "r"), "t", "b" * 9000)
    assert cut and len(u) < 8192 and "labels=lgs%3Ainspection" in u
    assert how(None, None)[0] == "copy" and how(Remote("github.com", "o", "r"), None)[0] == "url"
    print("refactor_issue ok")
