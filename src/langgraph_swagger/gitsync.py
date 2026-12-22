# ruff: noqa: E501
"""Remote-branch mode for ``lgs app``: map ``origin/<branch>``, not the working copy.

The user's own folder is never pulled into (it may be on a feature branch, or
dirty). Instead each project gets a hidden, map-only checkout in the app folder:
``git worktree add --detach <app>/checkouts/<id> origin/<branch>`` (a shallow
clone when a worktree cannot be made). 새로고침 fetches the branch, moves that
checkout to the new head and the app rebuilds the map from it.

Every git call runs with prompts off (``GIT_TERMINAL_PROMPT=0``, no tty), so a
missing login fails fast with a message we can classify instead of hanging.
Tokens are never stored here: login goes through ``gh`` and git's credential helper.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ENV = {"GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never", "LC_ALL": "C", "LANG": "C"}
BRANCH_OK = re.compile(r"^(?!-)(?!.*\.\.)[\w./@+-]+$")
# scheme://[user@]host[:port]/owner/repo  or  [user@]host:owner/repo (scp-style)
REMOTE = re.compile(
    r"^(?:(?P<scheme>[a-z][a-z0-9+.-]*)://(?:[^@/]+@)?(?P<host>[^/:]+)(?::\d*)?/"
    r"|(?:[^@/:]+@)?(?P<scp>[^/:]+):)"
    r"/*(?P<owner>[^/]+)/(?P<repo>[^/]+?)(?:\.git)?/*$",
    re.I,
)
GITHUB_HOSTS = {"github.com", "ssh.github.com"}  # ssh.github.com = SSH over port 443

# Windows: a repo's own paths plus the app folder's pass 260 characters easily
GIT = ["git", *(["-c", "core.longpaths=true"] if os.name == "nt" else [])]


def git(
    args: list[str], cwd: str | Path | None = None, timeout: float = 60
) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            [*GIT, *args],
            cwd=cwd,
            env={**os.environ, **ENV},
            capture_output=True,
            text=True,
            errors="replace",
            stdin=subprocess.DEVNULL,
            timeout=timeout,
            start_new_session=True,  # no controlling tty: ssh cannot prompt either
        )
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(args, 124, "", f"timed out after {timeout:.0f}s")
    except OSError as e:
        return subprocess.CompletedProcess(args, 127, "", str(e) if has_git() else NO_GIT)


NO_GIT = "git is not installed"  # also what lgs.no_git_dialog's stand-in says


def has_git() -> bool:
    found = shutil.which("git")
    return bool(found) and Path(found).parent.name != "no-git"  # lgs.no_git_dialog's stand-in


def out(r: subprocess.CompletedProcess) -> str:
    return r.stdout.strip() if r.returncode == 0 else ""


# --------------------------------------------------------------------------- errors
_KINDS = [
    (NO_GIT, "no_git", "git 이 설치되어 있지 않습니다. 설치한 다음 앱을 다시 실행하세요 (https://git-scm.com/downloads)"),
    (r"Permission denied \(publickey|Host key verification failed|sign_and_send_pubkey",
     "ssh_key", "SSH 키로 GitHub 에 접속하지 못했습니다"),
    (r"Authentication failed|could not read (Username|Password)|terminal prompts disabled"
     r"|returned error: 40[13]|HTTP 40[13]|\b403\b|Invalid username or (password|token)",
     "https_auth", "GitHub 로그인이 필요합니다"),
    (r"Repository not found|repository '.*' not found|does not appear to be a git repository",
     "not_found", "저장소를 찾지 못했습니다"),
    (r"couldn't find remote ref|Remote branch .* not found|invalid refspec",
     "no_branch", "원격에 그 브랜치가 없습니다"),
    (r"Could not resolve host|Network is unreachable|Connection (timed out|refused)|timed out"
     r"|Failed to connect|unable to access",
     "network", "원격 저장소에 연결하지 못했습니다 (인터넷·VPN 확인)"),
]  # fmt: skip


def classify(stderr: str) -> dict:
    """What went wrong with a fetch / ls-remote, from git's (C-locale) stderr."""
    for rx, kind, message in _KINDS:
        if re.search(rx, stderr, re.I):
            break
    else:
        kind, message = "git", "git 명령이 실패했습니다"
    lines = [ln for ln in stderr.strip().splitlines() if ln.strip()]
    return {"kind": kind, "message": message, "detail": "\n".join(lines[-6:])}


# --------------------------------------------------------------------------- tools
def gh_path() -> str | None:
    found = shutil.which("gh")
    if found:
        return found
    for p in ("/opt/homebrew/bin/gh", "/usr/local/bin/gh", str(Path.home() / ".local/bin/gh")):
        if os.access(p, os.X_OK):
            return p
    return None


def gh_logged_in(gh: str | None) -> bool:
    if not gh:
        return False
    try:
        r = subprocess.run(
            [gh, "auth", "status", "-h", "github.com"],
            capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL,
        )  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


GH_INSTALL = r"""set -e
for b in brew /opt/homebrew/bin/brew /usr/local/bin/brew; do
  if command -v "$b" >/dev/null 2>&1; then echo "==> brew install gh"; exec "$b" install gh; fi
done
echo "==> GitHub CLI 공식 바이너리를 내려받아 ~/.local/bin/gh 에 설치"
V=$(curl -fsSL https://api.github.com/repos/cli/cli/releases/latest | sed -n 's/.*"tag_name": *"v\([^"]*\)".*/\1/p' | head -1)
[ -n "$V" ] || { echo "최신 버전을 알아내지 못했습니다 (인터넷 연결 확인)"; exit 1; }
case "$(uname -s)-$(uname -m)" in
  Darwin-*) A="macOS_universal.zip" ;;
  Linux-x86_64) A="linux_amd64.tar.gz" ;;
  Linux-aarch64|Linux-arm64) A="linux_arm64.tar.gz" ;;
  *) echo "이 OS 는 자동 설치를 지원하지 않습니다: https://cli.github.com"; exit 1 ;;
esac
T=$(mktemp -d)
echo "==> gh $V ($A)"
curl -fL --progress-bar -o "$T/gh.pkg" "https://github.com/cli/cli/releases/download/v$V/gh_${V}_$A"
case "$A" in *.zip) unzip -q "$T/gh.pkg" -d "$T" ;; *) tar -xzf "$T/gh.pkg" -C "$T" ;; esac
mkdir -p "$HOME/.local/bin"
cp "$T"/gh_*/bin/gh "$HOME/.local/bin/gh"
rm -rf "$T"
"$HOME/.local/bin/gh" --version | head -1
"""


# --------------------------------------------------------------------------- repo facts
def checkout_dir(home: Path, path: str) -> Path:
    tag = hashlib.sha1(path.encode()).hexdigest()[:10]
    name = re.sub(r"[^\w.-]+", "-", Path(path).name)[:40] or "project"
    return home / "checkouts" / f"{name}-{tag}"


def info(path: str) -> dict:
    """Is ``path`` in a repo, its origin, the branch checked out and whether it is clean."""
    gh = gh_path()
    top = out(git(["-C", path, "rev-parse", "--show-toplevel"], timeout=10))
    if not top:
        return {"repo": False, "gh": bool(gh)}
    origin = out(git(["-C", top, "config", "--get", "remote.origin.url"], timeout=10))
    return {
        "repo": True,
        "top": top,
        "origin": origin,
        "local_branch": out(git(["-C", top, "branch", "--show-current"], timeout=10)),
        "dirty": bool(out(git(["-C", top, "status", "--porcelain", "-uno"], timeout=20))),
        "gh": bool(gh),
    }


def https_url(url: str, cwd: str | None) -> str | None:
    """The https form of a GitHub remote (ssh host aliases resolved)."""
    slug = github_slug(url, Path(cwd) if cwd else None)
    return f"https://github.com/{slug[0]}/{slug[1]}.git" if slug else None


# --------------------------------------------------------------------------- other accounts
def _run(cmd: list[str], timeout: float) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            cmd, capture_output=True, text=True, errors="replace", timeout=timeout,
            stdin=subprocess.DEVNULL, start_new_session=True, env={**os.environ, **ENV},
        )  # fmt: skip
    except (OSError, subprocess.SubprocessError) as e:
        return subprocess.CompletedProcess(cmd, 124, "", str(e))


def _ssh(cwd: str | None) -> list[str]:
    """The ssh command git uses (``GIT_SSH_COMMAND``, ``core.sshCommand``, else ssh)."""
    cmd = os.environ.get("GIT_SSH_COMMAND")
    if not cmd and cwd:
        cmd = out(git(["-C", cwd, "config", "core.sshCommand"], timeout=10))
    return shlex.split(cmd or "ssh", posix=os.name != "nt")


def _hostname(ssh: list[str], alias: str) -> str:
    r = _run([*ssh, "-G", alias], timeout=5)
    return next((ln.split()[1].lower() for ln in r.stdout.splitlines()
                 if ln.lower().startswith("hostname ")), "")  # fmt: skip


def github_slug(url: str, cwd: Path | None = None) -> tuple[str, str] | None:
    """(owner, repo) when ``url`` points at github.com, else None. SSH host aliases
    (``git@github-work:o/r.git`` with ``HostName github.com`` in ~/.ssh/config) are
    resolved with ``ssh -G``, using the same ssh command git would."""
    m = REMOTE.match(url.strip())
    if not m:
        return None
    host = (m["host"] or m["scp"]).lower()
    if host not in GITHUB_HOSTS:
        if m["scheme"] and m["scheme"].lower() not in ("ssh", "git+ssh", "ssh+git"):
            return None  # an http(s)/git host is what it says it is
        if _hostname(_ssh(str(cwd) if cwd else None), host) not in GITHUB_HOSTS:
            return None
    return m["owner"], m["repo"]


def _github_aliases(ssh: list[str]) -> list[str]:
    """``Host`` names in the ssh config (``-F`` file, else ~/.ssh/config) that lead to
    github.com. Read only: the app never edits ~/.ssh."""
    conf = Path.home() / ".ssh" / "config"
    if "-F" in ssh[:-1]:
        conf = Path(ssh[ssh.index("-F") + 1]).expanduser()
    try:
        text = conf.read_text("utf-8", "replace")
    except OSError:
        return []
    # ponytail: Include'd files are not followed; add when someone keeps hosts there
    names = [h for m in re.finditer(r"^\s*Host\s+(.+)$", text, re.I | re.M)
             for h in m[1].split() if not re.search(r"[*?!]", h)]  # fmt: skip
    names = list(dict.fromkeys(names))
    with ThreadPoolExecutor(8) as ex:
        real = list(ex.map(lambda h: _hostname(ssh, h), names))
    return [h for h, r in zip(names, real) if r in GITHUB_HOSTS]


def _ssh_account(ssh: list[str], alias: str) -> str | None:
    """The GitHub account an alias's key logs in as (``ssh -T``: "Hi <name>!")."""
    cmd = [*ssh, "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", f"git@{alias}"]
    m = re.search(r"Hi ([\w.-]+)!", _run(cmd, timeout=12).stderr)
    return m[1] if m else None


def _gh_account() -> str | None:
    gh = gh_path()
    r = _run([gh, "api", "user", "--jq", ".login"], timeout=10) if gh else None
    return r.stdout.strip() or None if r and r.returncode == 0 else None


def other_accounts(url: str, cwd: str | None) -> dict | None:
    """An ssh URL to GitHub failed (not found / no access): try every other ssh Host alias
    for github.com and https (git's own credentials, e.g. gh) with ``ls-remote``, and say
    which GitHub account each one is. None when ``url`` is not ssh to GitHub."""
    m = REMOTE.match(url.strip())
    if not m or (m["scheme"] and m["scheme"].lower() not in ("ssh", "git+ssh", "ssh+git")):
        return None
    host, owner, repo = (m["host"] or m["scp"]), m["owner"], m["repo"]
    ssh = _ssh(cwd)
    if host.lower() not in GITHUB_HOSTS and _hostname(ssh, host) not in GITHUB_HOSTS:
        return None

    def ssh_try(alias: str) -> dict:
        u = f"git@{alias}:{owner}/{repo}.git"
        ok = git(["ls-remote", "--heads", u], cwd=cwd, timeout=20).returncode == 0
        return {
            "via": "ssh",
            "alias": alias,
            "url": u,
            "ok": ok,
            "account": _ssh_account(ssh, alias),
        }

    def https_try() -> dict:
        u = f"https://github.com/{owner}/{repo}.git"
        ok = git(["ls-remote", "--heads", u], cwd=cwd, timeout=20).returncode == 0
        return {"via": "https", "alias": "https", "url": u, "ok": ok, "account": _gh_account()}

    with ThreadPoolExecutor(8) as ex:
        tried = ex.submit(_ssh_account, ssh, host)
        jobs = [ex.submit(ssh_try, a) for a in _github_aliases(ssh) if a != host]
        jobs.append(ex.submit(https_try))
        alts = [j.result() for j in jobs]
    return {"tried": {"alias": host, "account": tried.result()}, "alts": alts}


def branches(remote: str, cwd: str | None) -> dict:
    """Remote branches (``git ls-remote``) and the remote's default branch. An ssh URL to
    GitHub that fails also reports which other keys (or https) can read it."""
    r = git(["ls-remote", "--symref", remote, "HEAD", "refs/heads/*"], cwd=cwd, timeout=45)
    if r.returncode:
        err = classify(r.stderr or r.stdout)
        if err["kind"] in ("not_found", "ssh_key"):
            err.update(other_accounts(remote, cwd) or {})
        return {"error": err}
    default, names = None, []
    for line in r.stdout.splitlines():
        if line.startswith("ref: ") and line.endswith("\tHEAD"):
            default = line[5:-5].removeprefix("refs/heads/")
        elif "\trefs/heads/" in line:
            names.append(line.split("\trefs/heads/", 1)[1])
    names.sort(key=lambda b: (b != default, b not in ("dev", "develop", "main", "master"), b))
    return {"default": default or (names[0] if names else None), "branches": names}


def head(co: Path) -> dict:
    fmt = "%H%x00%h%x00%s%x00%cI%x00%an"
    parts = out(git(["-C", str(co), "log", "-1", f"--format={fmt}"], timeout=15)).split("\0")
    if len(parts) != 5:
        return {}
    return dict(zip(("sha", "short", "subject", "date", "author"), parts))


def refspec(branch: str) -> str:
    return f"+refs/heads/{branch}:refs/remotes/origin/{branch}"


def behind(co: Path, branch: str) -> dict:
    """Fetch ``branch`` and count commits the map checkout does not have yet."""
    r = git(["-C", str(co), "fetch", "--no-tags", "origin", refspec(branch)], timeout=120)
    if r.returncode:
        return {"error": classify(r.stderr)}
    n = out(git(["-C", str(co), "rev-list", "--count", f"HEAD..origin/{branch}"], timeout=15))
    return {"behind": int(n) if n.isdigit() else 0, "new": new_merges(str(co), branch)}


def new_merges(root: str, branch: str) -> list[dict]:
    """PRs merged on origin/<branch> that HEAD does not have yet (newest first)."""
    from langgraph_swagger import history

    ms, _ = history.merges(root, f"HEAD..origin/{branch}", scan=200)
    return [{k: m[k] for k in ("pr", "title", "short", "by", "date")} for m in ms]


def local_behind(path: str) -> dict | None:
    """Local mode: fetch origin/<the folder's branch> (refs only, the files are untouched)
    and say how far the folder is behind. None when there is nothing to compare with."""
    i = info(path)
    b = i.get("local_branch")
    if not i.get("repo") or not b or not i.get("origin") or not BRANCH_OK.match(b):
        return None
    top = i["top"]
    r = git(["-C", top, "fetch", "--quiet", "--no-tags", "origin", refspec(b)], timeout=90)
    if r.returncode:
        e = classify(r.stderr)
        return None if e["kind"] == "no_branch" else {"branch": b, "error": e}  # never pushed

    def count(rng: str) -> int:
        n = out(git(["-C", top, "rev-list", "--count", rng], timeout=15))
        return int(n) if n.isdigit() else 0

    return {
        "branch": b,
        "behind": count(f"HEAD..origin/{b}"),
        "ahead": count(f"origin/{b}..HEAD"),
        "dirty": i["dirty"],
        "new": new_merges(top, b),
    }


def pull_local(path: str, branch: str) -> dict:
    """Update the user's own folder, only when that cannot touch their work."""
    i = info(path)
    if not i.get("repo"):
        return {"error": "git 저장소가 아닙니다."}
    if i["local_branch"] != branch:
        cur = i["local_branch"] or "(detached HEAD)"
        return {
            "error": f"내 작업 폴더는 '{cur}' 브랜치입니다. '{branch}' 를 받으면 섞이니 pull 하지 않았습니다."
        }
    if i["dirty"]:
        return {
            "error": "저장하지 않은(커밋하지 않은) 변경이 있어 pull 하지 않았습니다. 커밋하거나 stash 한 뒤 다시 시도하세요."
        }
    r = git(["-C", i["top"], "pull", "--ff-only", "origin", branch], timeout=180)
    if r.returncode:
        e = classify(r.stderr)
        if "Not possible to fast-forward" in r.stderr or "diverg" in r.stderr:
            e = {
                "kind": "diverged",
                "message": "내 로컬 커밋이 있어 fast-forward 할 수 없습니다.",
                "detail": r.stderr.strip(),
            }
        return {"error": e["message"], "detail": e["detail"]}
    return {"ok": True, "message": (r.stdout.strip().splitlines() or ["Already up to date."])[-1]}


# --------------------------------------------------------------------------- 새로고침 (subprocess)
def _emit(tag: str, **data) -> None:
    print(f"@{tag} {json.dumps(data, ensure_ascii=False)}", flush=True)


def _say(r: subprocess.CompletedProcess, cmd: str) -> None:
    print(f"$ {cmd}", flush=True)
    for line in (r.stdout + r.stderr).strip().splitlines()[-20:]:
        print(line, flush=True)


def sync_main(argv: list[str]) -> int:
    """``python -m langgraph_swagger.gitsync PATH --branch B --co DIR``: fetch origin/B
    and move the map checkout DIR to it (creating it first). Reports ``@step``/``@result``."""
    p = argparse.ArgumentParser(prog="langgraph_swagger.gitsync")
    p.add_argument("path")
    p.add_argument("--branch", required=True)
    p.add_argument("--co", required=True)
    a = p.parse_args(argv)
    b, co = a.branch, Path(a.co)

    def fail(r: subprocess.CompletedProcess) -> int:
        _emit("result", error=classify(r.stderr or r.stdout))
        return 0

    if not BRANCH_OK.match(b):
        _emit(
            "result",
            error={
                "kind": "no_branch",
                "message": f"브랜치 이름이 올바르지 않습니다: {b}",
                "detail": "",
            },
        )
        return 0
    _emit("step", step="fetch", file=a.path)
    top = out(git(["-C", a.path, "rev-parse", "--show-toplevel"], timeout=15))
    if not top:
        _emit(
            "result", error={"kind": "no_repo", "message": "git 저장소가 아닙니다.", "detail": ""}
        )
        return 0
    sub = os.path.relpath(os.path.realpath(a.path), os.path.realpath(top)).replace(os.sep, "/")
    fresh = not (co / ".git").exists()
    where = top if fresh else str(co)
    # a shallow clone (repos opened by URL) keeps 50 commits so the map can list recent merges.
    # Once it holds more (Versions fetched older history for a filter), a plain fetch keeps it:
    # --depth=50 would cut it back to 50 on every refresh
    shallow = out(git(["-C", where, "rev-parse", "--is-shallow-repository"], timeout=10)) == "true"
    held = out(git(["-C", where, "rev-list", "--count", "--all"], timeout=30)) if shallow else ""
    depth = ["--depth=50"] if shallow and int(held or 0) < 50 else []
    r = git(["-C", where, "fetch", "--no-tags", *depth, "origin", refspec(b)], timeout=300)
    _say(r, f"git fetch origin {b}")
    if r.returncode:
        return fail(r)
    _emit("step", step="checkout", file=str(co))
    if fresh:
        shutil.rmtree(co, ignore_errors=True)
        co.parent.mkdir(parents=True, exist_ok=True)
        git(["-C", top, "worktree", "prune"], timeout=30)
        r = git(
            ["-C", top, "worktree", "add", "--detach", "--force", str(co), f"origin/{b}"],
            timeout=300,
        )
        _say(r, f"git worktree add --detach {co} origin/{b}")
        if r.returncode:  # e.g. a git too old for worktrees: a shallow clone does the job
            shutil.rmtree(co, ignore_errors=True)
            url = out(git(["-C", top, "remote", "get-url", "origin"], timeout=10))
            r = git(
                ["clone", "--depth", "1", "--no-tags", "--branch", b, url, str(co)], timeout=600
            )
            _say(r, f"git clone --depth 1 --branch {b} {url}")
            if r.returncode:
                return fail(r)
    else:
        r = git(
            ["-C", str(co), "checkout", "-q", "--detach", "--force", f"origin/{b}"], timeout=120
        )
        _say(r, f"git checkout --detach origin/{b}")
        if r.returncode:
            return fail(r)
    h = head(co)
    print(f"{h.get('short', '?')} {h.get('subject', '')}", flush=True)
    _emit("result", **h, co_root=str(co / sub) if sub != "." else str(co), branch=b)
    return 0


if __name__ == "__main__":
    raise SystemExit(sync_main(sys.argv[1:]))
