# ruff: noqa: E501
"""Which merges a map was drawn from: the PRs on the checkout's first-parent history.

GitHub leaves two shapes on a branch: merge commits ("Merge pull request #N from
owner/branch", PR title on the next line) and squash commits ("title (#N)"). Both are
read from ``git log`` alone. When ``gh`` is logged in, PR titles, descriptions and who
merged come from one GraphQL call (cached per merge SHA); without it the commit text is
used. Runs in the build (``cli.cmd_build``, in parallel with the analysis) and in the
app's background "new commits" check.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from pathlib import Path

MERGE = re.compile(r"^Merge pull request #(\d+) from (\S+)")
SQUASH = re.compile(r"^(.*\S)\s+\(#(\d+)\)$")
FMT = "%H%x1f%h%x1f%s%x1f%b%x1f%an%x1f%cI%x1e"
KEEP = 10


def _git(root: str, *args: str, timeout: float = 15) -> str:
    try:
        r = subprocess.run(
            ["git", "-C", root, *args], capture_output=True, text=True, errors="replace",
            timeout=timeout, stdin=subprocess.DEVNULL, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout if r.returncode == 0 else ""


def summary(body: str) -> str:
    """One line from a PR description / commit body: the first real sentence."""
    lead = ""
    for line in (body or "").splitlines():
        if line.lstrip().startswith("#"):
            continue  # a markdown heading ("## 원인"): the text is below it
        s = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", line)  # [text](url) -> text
        s = re.sub(r"^[#>*\-\s]+|`|\*\*|__", "", s).strip()
        if not s or s.lower().startswith(("co-authored-by", "signed-off-by", "<!--", "🤖")):
            continue
        if re.match(r"^(close[sd]?|fix(e[sd])?|resolve[sd]?|refs?)\s+#\d+\W*$", s, re.I):
            continue
        if re.match(r"^(summary|요약|changes?|description|what|why)\s*:?$", s, re.I):
            continue  # a heading, the text is on the next line
        if s.endswith(":"):  # "Owner feedback ..., plus:" leads into a list
            lead = lead or s
            continue
        end = re.search(r"[.!?。](\s|$)", s)  # the first sentence, when it fits
        if end and end.end() <= 160:
            s = s[: end.start() + 1]
        return s if len(s) <= 160 else s[:157].rstrip() + "…"
    return lead[:140]


def parse(log: str) -> tuple[list[dict], int]:
    """(merges newest first, commits on top of the newest merge) from ``git log`` output."""
    merges, after = [], 0
    for rec in log.split("\x1e"):
        f = rec.strip("\n").split("\x1f")
        if len(f) != 6:
            continue
        sha, short, subj, body, who, date = f
        m, s = MERGE.match(subj), SQUASH.match(subj)
        if m:
            lines = [ln for ln in body.splitlines() if ln.strip()]
            title = lines[0].strip() if lines else m[2]
            pr, text = int(m[1]), "\n".join(lines[1:])
        elif s:
            # squash bodies list the PR's commits ("* fix ..."): not a description
            title, pr = s[1], int(s[2])
            text = "" if re.match(r"^\s*\*\s", body) else body
        else:
            if not merges:
                after += 1
            continue
        merges.append({"sha": sha, "short": short, "pr": pr, "title": title,
                       "summary": summary(text), "by": who, "date": date})  # fmt: skip
        if len(merges) >= KEEP:
            break
    return merges, after


def merges(root: str, rev: str = "HEAD", scan: int = 400) -> tuple[list[dict], int]:
    return parse(_git(root, "log", "--first-parent", f"-n{scan}", f"--format={FMT}", rev))


# --------------------------------------------------------------------------- gh
def _cache_file(slug: tuple[str, str]) -> Path:
    base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return base / "langgraph-swagger" / "prs" / f"{slug[0]}__{slug[1]}.json"


def _gh_prs(slug: tuple[str, str], numbers: list[int], env: dict, timeout: float) -> dict:
    from langgraph_swagger.gitsync import gh_path

    gh = gh_path()
    if not gh or not numbers:
        return {}
    fields = "number title body url mergedAt mergedBy { login } author { login }"
    q = " ".join(f"p{n}: pullRequest(number: {n}) {{ {fields} }}" for n in numbers)
    query = f'query {{ repository(owner: "{slug[0]}", name: "{slug[1]}") {{ {q} }} }}'
    try:
        r = subprocess.run(
            [gh, "api", "graphql", "-f", f"query={query}"], capture_output=True, text=True,
            timeout=timeout, stdin=subprocess.DEVNULL, env=env,
        )  # fmt: skip
        repo = (json.loads(r.stdout or "{}").get("data") or {}).get("repository") or {}
    except (OSError, subprocess.SubprocessError, ValueError):
        return {}
    return {int(v["number"]): v for v in repo.values() if v}


GH_QUIET_S = 600
_gh_quiet: dict[tuple[str, str], float] = {}  # slug -> when GitHub last gave no answer


def enrich(merges_: list[dict], slug: tuple[str, str] | None, env: dict | None = None,
           timeout: float = 6) -> None:  # fmt: skip
    """Fill title/summary/by/url from GitHub (gh), cached per merge SHA. In place."""
    if not slug or not merges_:
        return
    for m in merges_:
        m["url"] = f"https://github.com/{slug[0]}/{slug[1]}/pull/{m['pr']}"
    cf = _cache_file(slug)
    try:
        cache = json.loads(cf.read_text("utf-8"))
    except (OSError, ValueError):
        cache = {}
    missing = [m["pr"] for m in merges_ if m["sha"] not in cache]
    # GitHub said nothing lately (offline, no login, rate limit behind a shared NAT): leave it alone a while
    quiet = missing and time.time() - _gh_quiet.get(slug, 0) < GH_QUIET_S
    got = {} if quiet else _gh_prs(slug, missing, env or dict(os.environ), timeout)
    if missing and not quiet and not got:
        _gh_quiet[slug] = time.time()
    for m in merges_:
        pr = got.get(m["pr"])
        if pr and m["sha"] not in cache:
            cache[m["sha"]] = {
                "title": pr.get("title") or m["title"],
                "body": (pr.get("body") or "")[:4000],
                "by": (pr.get("mergedBy") or {}).get("login") or "",
                "author": (pr.get("author") or {}).get("login") or "",
                "merged_at": pr.get("mergedAt") or "",
            }
        c = cache.get(m["sha"])
        if c:
            m.update({k: v for k, v in c.items() if v and k in ("title", "by", "author")}, gh=True)
            m["summary"] = summary(c.get("body") or "") or m["summary"]
            if c.get("merged_at"):
                m["date"] = c["merged_at"]
    if got:
        try:
            cf.parent.mkdir(parents=True, exist_ok=True)
            cf.write_text(json.dumps(cache, ensure_ascii=False), "utf-8")
        except OSError:
            pass


def slug_of(root: str) -> tuple[str, str] | None:
    from langgraph_swagger.gitsync import github_slug

    url = _git(root, "config", "--get", "remote.origin.url", timeout=5).strip()
    return github_slug(url, Path(root)) if url else None


def collect(root: str, env: dict | None = None, gh: bool = True) -> dict | None:
    """``meta.history`` for a map built from ``root``. None outside a git repo."""
    head = _git(root, "log", "-1", "--format=%H%x1f%h%x1f%s%x1f%an%x1f%cI").strip().split("\x1f")
    if len(head) != 5:
        return None
    ms, after = merges(root)
    slug = slug_of(root)
    if (env if env is not None else os.environ).get("LGS_OFFLINE"):
        pass  # `lgs mcp`: no GitHub call, no cache written outside the project
    elif gh:
        enrich(ms, slug, env)
    elif slug:
        enrich(ms, slug, env, timeout=0)  # cache only
    # env = the environment before the build touched it: the import guard's config stub
    # answers unset keys (GITHUB_REF_NAME locally) with fakes while the target imports
    env = env if env is not None else dict(os.environ)
    ref = env.get("LGS_MAP_REF") or env.get("GITHUB_REF_NAME") or ""
    if not ref:
        ref = _git(root, "rev-parse", "--abbrev-ref", "HEAD", timeout=5).strip()
        ref = "" if ref == "HEAD" else ref
    return {
        "head": dict(zip(("sha", "short", "subject", "by", "date"), head)),
        "ref": ref,
        "repo_url": f"https://github.com/{slug[0]}/{slug[1]}" if slug else None,
        "merges": ms,
        "after": after,
        "shallow": _git(root, "rev-parse", "--is-shallow-repository", timeout=5).strip() == "true",
    }


if __name__ == "__main__":
    import sys

    t = parse(
        "a\x1fa1\x1fMerge pull request #47 from u/feat\x1ffeat(app): chat\n\nAdds chat.\n\x1fKim\x1f2026-12-12T10:00:00+09:00\x1e"
        "b\x1fb1\x1ffix: thing (#46)\x1f* one\n* two\x1fLee\x1f2026-12-11T10:00:00+09:00\x1e"
        "c\x1fc1\x1fplain commit\x1f\x1fKim\x1f2026-12-10T10:00:00+09:00\x1e"
    )
    assert [m["pr"] for m in t[0]] == [47, 46] and t[1] == 0, t
    assert t[0][0]["title"] == "feat(app): chat" and t[0][0]["summary"] == "Adds chat."
    assert t[0][1]["title"] == "fix: thing" and t[0][1]["summary"] == ""
    assert parse("x\x1fx1\x1fwip\x1f\x1fK\x1fd\x1e" + "a\x1fa1\x1fx (#1)\x1f\x1fK\x1fd\x1e")[1] == 1
    assert summary("## Summary\n- Adds **the** `thing`\n") == "Adds the thing"
    assert summary("Bumps [x](https://e.com) from 1 to 2.") == "Bumps x from 1 to 2."
    assert summary("Closes #12\n\n긴 답변을 줄입니다. 그리고 더.") == "긴 답변을 줄입니다."
    print(
        json.dumps(collect(sys.argv[1] if len(sys.argv) > 1 else "."), ensure_ascii=False, indent=1)
    )
