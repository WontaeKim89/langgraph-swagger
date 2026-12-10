"""``lgs init-ci`` and ``lgs publish``: a team URL for the map (GitHub Actions + Pages).

    lgs init-ci [target] [--branch dev]     # write the workflow file, nothing else
    lgs publish [path] [--branch dev]       # workflow -> PR merged (or --direct) -> Pages
                                            #   -> wait for the deploy -> print + open the URL

Every push to the branch rebuilds the map and deploys it to
https://<owner>.github.io/<repo>/. Repos without Pages keep each map as a run artifact.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import webbrowser
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from importlib import resources
from pathlib import Path

from langgraph_swagger.lgs import find_graphs, preflight, project_root

WORKFLOW = ".github/workflows/langgraph-swagger.yml"
PR_BRANCH = "lgs/publish-map"
COMMIT_MSG = "ci: publish the langgraph-swagger map on every push"
WAIT = 600  # seconds to wait for the run + the Pages site
# scheme://[user@]host[:port]/owner/repo  or  [user@]host:owner/repo (scp-style)
REMOTE = re.compile(
    r"^(?:(?P<scheme>[a-z][a-z0-9+.-]*)://(?:[^@/]+@)?(?P<host>[^/:]+)(?::\d*)?/"
    r"|(?:[^@/:]+@)?(?P<scp>[^/:]+):)"
    r"/*(?P<owner>[^/]+)/(?P<repo>[^/]+?)(?:\.git)?/*$",
    re.I,
)
GITHUB_HOSTS = {"github.com", "ssh.github.com"}  # ssh.github.com = SSH over port 443


class Fail(Exception):
    """One-line reason the command stopped."""


def _run(cmd: list[str], cwd: Path | str | None = None) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    except OSError as e:
        return subprocess.CompletedProcess(cmd, 127, "", str(e))


def _git(cwd: Path, *args: str) -> str:
    r = _run(["git", "-C", str(cwd), *args])
    return r.stdout.strip() if r.returncode == 0 else ""


def _must(cmd: list[str], cwd: Path | str | None = None) -> str:
    r = _run(cmd, cwd)
    if r.returncode:
        msg = (r.stderr or r.stdout).strip().splitlines()
        raise Fail(f"`{' '.join(cmd[:3])}` failed: {msg[-1] if msg else r.returncode}")
    return r.stdout.strip()


# --------------------------------------------------------------------------- shared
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
        ssh = os.environ.get("GIT_SSH_COMMAND") or (cwd and _git(cwd, "config", "core.sshCommand"))
        r = _run([*shlex.split(ssh or "ssh"), "-G", host])
        real = next((ln.split()[1] for ln in r.stdout.splitlines()
                     if ln.lower().startswith("hostname ")), "")  # fmt: skip
        if r.returncode or real.lower() not in GITHUB_HOSTS:
            return None
    return m["owner"], m["repo"]


def resolve(
    path: str | None, target: str | None, branch: str | None, github: bool, repo: str | None = None
) -> dict:
    """Repo top, project dir, GitHub slug, graph target and branch for the workflow."""
    start = Path(path or ".").expanduser().resolve()
    if not start.is_dir():
        raise Fail(f"no such directory: {start}")
    top_s = _git(start, "rev-parse", "--show-toplevel")
    if not top_s:
        raise Fail(f"not inside a git repository: {start}")
    top = Path(top_s).resolve()
    root = project_root(start)
    if root != top and top not in root.parents:
        root = top
    slug = None
    origin = _git(top, "config", "--get", "remote.origin.url")  # raw, before insteadOf
    if github and not origin:
        raise Fail("no `origin` remote; add the GitHub repo with `git remote add origin <url>`")
    repo = repo or os.environ.get("LGS_REPO")
    if repo:
        owner, _, name = repo.strip().strip("/").partition("/")
        if not owner or not name or "/" in name:
            raise Fail(f"--repo/LGS_REPO must be owner/name, got: {repo}")
        slug = (owner, name)
    else:
        slug = github_slug(origin, top) if origin else None
    if github and not slug:
        raise Fail(
            f"origin is not a GitHub repo: {origin}\n"
            "     if it is (e.g. an ssh alias lgs could not resolve), pass --repo owner/name "
            "or set LGS_REPO=owner/name"
        )
    if not target:
        cands = find_graphs(root)
        if not cands:
            raise Fail(f"no LangGraph graph found under {root}; pass the target (module:attr)")
        target = cands[0]["target"]
    default = _git(top, "symbolic-ref", "--short", "refs/remotes/origin/HEAD").partition("/")[2]
    if not default and github and _gh_ok():
        default = _run(
            ["gh", "repo", "view", f"{slug[0]}/{slug[1]}", "--json", "defaultBranchRef",
             "-q", ".defaultBranchRef.name"]
        ).stdout.strip()  # fmt: skip
    return {
        "top": top,
        "workdir": root.relative_to(top).as_posix(),
        "slug": slug,
        "target": target,
        "default": default or "main",
        "branch": branch or default or "main",
    }


def workflow_text(ctx: dict) -> str:
    text = resources.files("langgraph_swagger").joinpath("ci_workflow.yml").read_text("utf-8")
    return (
        text.replace("__BRANCH__", ctx["branch"])
        .replace("__TARGET__", ctx["target"])
        .replace("__WORKDIR__", ctx["workdir"])
    )


def pages_url(slug: tuple[str, str] | None) -> str:
    if not slug:
        return "https://<owner>.github.io/<repo>/"
    owner, repo = slug
    if repo.lower() == f"{owner.lower()}.github.io":
        return f"https://{owner.lower()}.github.io/"
    return f"https://{owner.lower()}.github.io/{repo}/"


def manual_steps(ctx: dict) -> str:
    extra = ""
    if ctx["branch"] != ctx["default"]:
        extra = (
            f"\n     ({ctx['branch']} is not the default branch: Settings -> Environments -> "
            f"github-pages -> Deployment branches -> add {ctx['branch']})"
        )
    return (
        "  1. Settings -> Pages -> Build and deployment -> Source: GitHub Actions" + extra + "\n"
        "  2. Only if importing the graph needs env vars: add a repo secret LGS_ENV with dummy\n"
        "     KEY=value lines and uncomment `env-file:` in the workflow. No LLM key is used."
    )


ARTIFACT_NOTE = (
    "No Pages on your plan (private repo, free plan)? Every run keeps the map as the\n"
    '"langgraph-swagger" artifact: Actions -> langgraph-swagger -> latest run -> Artifacts.'
)


# --------------------------------------------------------------------------- init-ci
def init_ci(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="lgs init-ci", description=f"write {WORKFLOW} (no network)")
    p.add_argument("target", nargs="?", help="module:attr (default: auto-detect)")
    p.add_argument("--branch", help="branch whose pushes publish the map (default: repo default)")
    p.add_argument("--force", action="store_true", help="overwrite an existing workflow")
    args = p.parse_args(argv)
    try:
        ctx = resolve(None, args.target, args.branch, github=False)
    except Fail as e:
        print(f"lgs: {e}", file=sys.stderr)
        return 1
    out = ctx["top"] / WORKFLOW
    if out.exists() and not args.force:
        print(f"lgs: {WORKFLOW} exists (use --force to overwrite)", file=sys.stderr)
        return 1
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(workflow_text(ctx), "utf-8")
    print(f"wrote {WORKFLOW}  (target {ctx['target']}, on push to {ctx['branch']})\n")
    print(f"Once on GitHub:\n{manual_steps(ctx)}\n")
    print(f"Then commit, merge to {ctx['branch']}, and open {pages_url(ctx['slug'])}")
    print(ARTIFACT_NOTE)
    return 0


# --------------------------------------------------------------------------- publish
def _gh_ok() -> bool:
    return bool(shutil.which("gh")) and _run(["gh", "auth", "status"]).returncode == 0


def enable_pages(repo: str) -> str | None:
    """Turn Pages on with the Actions source. Returns the site URL, None if unavailable."""
    api = ["gh", "api", "-H", "Accept: application/vnd.github+json"]
    r = _run([*api, "-X", "POST", f"repos/{repo}/pages", "-f", "build_type=workflow"])
    err = (r.stderr + r.stdout).lower()
    if r.returncode and ("409" in err or "already" in err):  # on already: make the source Actions
        r = _run([*api, "-X", "PUT", f"repos/{repo}/pages", "-f", "build_type=workflow"])
        err = (r.stderr + r.stdout).lower()
    if r.returncode:
        why = "your plan has no Pages for this repo" if "plan" in err or "upgrade" in err else ""
        print(f"lgs: could not enable Pages ({why or err.strip()}); artifact mode")
        return None
    url = _run([*api, f"repos/{repo}/pages", "-q", ".html_url"]).stdout.strip()
    return url or None


def allow_branch(repo: str, branch: str) -> bool:
    """Let ``branch`` deploy to the github-pages environment (best effort)."""
    r = _run(
        ["gh", "api", "-X", "POST",
         f"repos/{repo}/environments/github-pages/deployment-branch-policies",
         "-f", f"name={branch}", "-f", "type=branch"]
    )  # fmt: skip
    return r.returncode == 0 or "already" in (r.stderr + r.stdout).lower()


def _confirm(prompt: str) -> bool:
    try:
        return input(prompt).strip().lower() in ("y", "yes")
    except EOFError:
        return False


def _commit_direct(ctx: dict, text: str) -> str:
    top = ctx["top"]
    out = top / WORKFLOW
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, "utf-8")
    _must(["git", "add", WORKFLOW], top)
    _must(["git", "commit", "-m", COMMIT_MSG, "--", WORKFLOW], top)
    cur = _git(top, "branch", "--show-current")
    if not cur:
        raise Fail("detached HEAD; check out a branch or drop --direct")
    upstream = _git(top, "rev-parse", "--abbrev-ref", "@{upstream}")
    _must(["git", "push"] if upstream else ["git", "push", "-u", "origin", cur], top)
    return cur


def _commit_pr(ctx: dict, text: str, gh: bool) -> str:
    """Commit on a fresh branch cut from origin/<branch> in a temp worktree; your checkout
    is not touched. Returns the PR (or compare) URL."""
    top, branch = ctx["top"], ctx["branch"]
    tmp = Path(tempfile.mkdtemp(prefix="lgs-publish-"))
    try:
        _must(["git", "worktree", "add", "-q", "-b", PR_BRANCH, str(tmp), f"origin/{branch}"], top)
        (tmp / WORKFLOW).parent.mkdir(parents=True, exist_ok=True)
        (tmp / WORKFLOW).write_text(text, "utf-8")
        _must(["git", "add", WORKFLOW], tmp)
        _must(["git", "commit", "-q", "-m", COMMIT_MSG], tmp)
        _must(["git", "push", "-q", "-u", "origin", PR_BRANCH], tmp)
    finally:
        _run(["git", "-C", str(top), "worktree", "remove", "--force", str(tmp)])
        shutil.rmtree(tmp, ignore_errors=True)
    repo = "/".join(ctx["slug"])
    if not gh:
        return f"https://github.com/{repo}/compare/{branch}...{PR_BRANCH}?expand=1"
    body = (
        "Adds the langgraph-swagger workflow (written by `lgs publish`).\n\n"
        f"After this merges, every push to `{branch}` rebuilds the map of "
        f"`{ctx['target']}` and deploys it to {pages_url(ctx['slug'])}. "
        "No LLM key is needed; the build only imports the graph."
    )
    return _must(
        ["gh", "pr", "create", "--repo", repo, "--base", branch, "--head", PR_BRANCH,
         "--title", COMMIT_MSG, "--body", body],
        top,
    )  # fmt: skip


def publish(argv: list[str]) -> int:
    p = argparse.ArgumentParser(
        prog="lgs publish",
        description="publish the map at a team URL: workflow + PR + GitHub Pages",
    )
    p.add_argument("path", nargs="?", help="repo or project directory (default: here)")
    p.add_argument("--target", help="module:attr (default: auto-detect)")
    p.add_argument("--branch", help="branch whose pushes publish the map (default: repo default)")
    p.add_argument(
        "--direct", action="store_true", help="commit to the current branch and push (no PR)"
    )
    p.add_argument("--repo", help="GitHub owner/name (default: from origin; env LGS_REPO)")
    p.add_argument("--no-merge", action="store_true", help="open the PR but leave it unmerged")
    p.add_argument("--no-open", action="store_true", help="print the URL, do not open a browser")
    p.add_argument("-y", "--yes", action="store_true", help="do not ask for confirmation")
    args = p.parse_args(argv)
    try:
        start = Path(args.path or ".").expanduser()
        # an iCloud folder with files not downloaded yet hangs read() forever: fail loudly
        stuck = preflight(project_root(start.resolve())) if start.is_dir() else None
        if stuck:
            raise Fail(stuck)
        return _publish(args)
    except Fail as e:
        print(f"lgs: {e}", file=sys.stderr)
        return 1


def _publish(args: argparse.Namespace) -> int:
    gh = _gh_ok()
    ctx = resolve(args.path, args.target, args.branch, github=True, repo=args.repo)
    top, branch, repo = ctx["top"], ctx["branch"], "/".join(ctx["slug"])
    text = workflow_text(ctx)
    if _run(["git", "-C", str(top), "fetch", "-q", "origin", branch]).returncode:
        raise Fail(f"branch {branch} not found on origin; pick one with --branch")
    remote_has = _run(["git", "-C", str(top), "cat-file", "-e", f"origin/{branch}:{WORKFLOW}"])
    already = remote_has.returncode == 0
    if not (already or args.direct) and (
        _git(top, "rev-parse", "--verify", "--quiet", PR_BRANCH)
        or _git(top, "ls-remote", "--heads", "origin", PR_BRANCH)
    ):
        raise Fail(f"branch {PR_BRANCH} already exists; merge or delete it, then rerun")
    pages = "enable with gh (Source: GitHub Actions)" if gh else "manual (gh missing/logged out)"
    if already:
        step = f"workflow already on {branch}: only make sure Pages is on and rebuild now"
    elif args.direct:
        step = f"commit {WORKFLOW} to {_git(top, 'branch', '--show-current')} and push"
    else:
        step = f"commit {WORKFLOW} on {PR_BRANCH} and open a PR into {branch}"
        step += "" if args.no_merge else ", then merge it"
    print(
        f"repo    {repo}\n"
        f"graph   {ctx['target']}" + (f"  (in {ctx['workdir']})" if ctx["workdir"] != "." else "")
        + f"\nbranch  {branch}  (every push rebuilds the map)\n"
        f"step    {step}\n"
        f"pages   {pages}\n"
        f"url     {pages_url(ctx['slug'])}"
    )  # fmt: skip
    if not args.yes and not _confirm("Proceed? [y/N] "):
        print("lgs: nothing changed")
        return 1

    pr = sha = None
    if not already:
        if args.direct:
            pushed = _commit_direct(ctx, text)
            sha = _git(top, "rev-parse", "HEAD")
            print(f"lgs: pushed {WORKFLOW} to {pushed}")
        else:
            pr = _commit_pr(ctx, text, gh)
            print(f"lgs: {'PR' if gh else 'open the PR here'}: {pr}")

    if not gh:
        print(f"\ngh is not installed or not logged in (`gh auth login`). Do these once:\n"
              f"{manual_steps(ctx)}\n{ARTIFACT_NOTE}")  # fmt: skip
        return 0

    site = enable_pages(repo)
    if site and branch != ctx["default"] and not allow_branch(repo, branch):
        print(
            f"lgs: allow {branch} to deploy: Settings -> Environments -> github-pages -> "
            f"Deployment branches -> add {branch}"
        )
    actions = f"https://github.com/{repo}/actions/workflows/langgraph-swagger.yml"
    since = datetime.now(timezone.utc) - timedelta(seconds=30)  # runner/local clock skew
    if already:
        wf = Path(WORKFLOW).name
        r = _run(["gh", "workflow", "run", wf, "--repo", repo, "--ref", branch])
        if r.returncode:
            raise Fail(f"could not start a rebuild: {(r.stderr or r.stdout).strip()}; {actions}")
        print("lgs: rebuild started")
    elif pr:
        if args.no_merge:
            print(f"lgs: merge the PR; the merge to {branch} builds and deploys the map")
            print(f"runs: {actions}")
            print(f"map:  {site}" if site else ARTIFACT_NOTE)
            return 0
        sha = merge_pr(repo, pr)
        if not sha:
            return 0
        _git(top, "branch", "-D", PR_BRANCH)  # gh skips the local branch with --repo
        print(f"lgs: merged into {branch}")
    elif _git(top, "branch", "--show-current") != branch:
        print(f"lgs: the map builds on the next push to {branch}")
        print(f"map:  {site}" if site else ARTIFACT_NOTE)
        return 0

    deadline = time.time() + WAIT
    run = follow_run(repo, sha, since, deadline)
    deploy = next((j for j in run["jobs"] if j["name"] == "deploy"), {})
    if run["conclusion"] != "success":
        raise Fail(f"run {run['conclusion']}: {run['url']}")
    if not site or deploy.get("conclusion") != "success":
        print("lgs: no Pages deploy; the map is the run's langgraph-swagger artifact:")
        show(run["url"], not args.no_open)
        return 0
    started = datetime.fromisoformat(run["createdAt"].replace("Z", "+00:00"))
    wait_site(site, started, deadline, run["url"])
    print("lgs: done, the map is live:")
    show(site, not args.no_open)
    return 0


def merge_pr(repo: str, pr: str) -> str | None:
    """Merge with a method the repo allows. Returns the merge commit, None when it must wait."""
    allowed = json.loads(
        _run(["gh", "repo", "view", repo, "--json",
              "mergeCommitAllowed,squashMergeAllowed,rebaseMergeAllowed"]).stdout or "{}"
    )  # fmt: skip
    method = next(
        (m for m, k in (("merge", "mergeCommitAllowed"), ("squash", "squashMergeAllowed"),
                        ("rebase", "rebaseMergeAllowed")) if allowed.get(k)),
        "merge",
    )  # fmt: skip
    cmd = ["gh", "pr", "merge", pr, "--repo", repo, f"--{method}", "--delete-branch"]
    r = _run(cmd)
    if r.returncode:
        why = ((r.stderr or r.stdout).strip().splitlines() or ["merge refused"])[-1]
        auto = _run([*cmd[:-1], "--auto"]).returncode == 0
        then = "auto-merge is on, it deploys once checks pass" if auto else "merge it by hand"
        print(f"lgs: could not merge now ({why}); {then}: {pr}")
        return None
    oid = ["--json", "mergeCommit", "-q", ".mergeCommit.oid"]
    return _run(["gh", "pr", "view", pr, "--repo", repo, *oid]).stdout.strip() or None


def follow_run(repo: str, sha: str | None, since: datetime, deadline: float) -> dict:
    """Find the workflow run for ``sha`` (or the newest one since ``since``) and wait for it."""
    actions = f"https://github.com/{repo}/actions/workflows/langgraph-swagger.yml"
    wf, run = Path(WORKFLOW).name, None
    while run is None:
        out = _run(["gh", "run", "list", "--repo", repo, "--workflow", wf, "-L", "10",
                    "--json", "databaseId,headSha,createdAt"]).stdout  # fmt: skip
        for r in json.loads(out or "[]"):
            created = datetime.fromisoformat(r["createdAt"].replace("Z", "+00:00"))
            if r["headSha"] == sha if sha else created >= since:
                run = r
                break
        else:
            if time.time() > deadline:
                raise Fail(f"no workflow run showed up; check {actions}")
            time.sleep(3)
    tty, last, t0 = sys.stdout.isatty(), "", time.time()
    while True:
        v = json.loads(_must(["gh", "run", "view", str(run["databaseId"]), "--repo", repo,
                              "--json", "status,conclusion,jobs,url,createdAt"]))  # fmt: skip
        jobs = ", ".join(f"{j['name']} {j['conclusion'] or j['status']}" for j in v["jobs"])
        line = f"lgs: run {v['status']}" + (f" ({jobs})" if jobs else "")
        if tty:
            print(f"\r\033[K{line}  {int(time.time() - t0)}s", end="", flush=True)
        elif line != last:
            print(line, flush=True)
        last = line
        if v["status"] == "completed" or time.time() > deadline:
            print("\n" if tty else "", end="")
        if v["status"] == "completed":
            return v
        if time.time() > deadline:
            raise Fail(f"timed out after {WAIT // 60} min waiting for the run: {v['url']}")
        time.sleep(5)


def wait_site(site: str, since: datetime, deadline: float, run_url: str) -> None:
    """Poll the Pages URL until it answers 200 with content built after ``since``."""
    n = 0
    while time.time() < deadline:
        n += 1
        try:  # the query string skips the CDN cache
            with urllib.request.urlopen(f"{site}?lgs={int(time.time())}{n}", timeout=10) as r:
                lm = r.headers.get("Last-Modified")
                if r.status == 200 and lm and parsedate_to_datetime(lm) >= since:
                    return
        except OSError:
            pass
        time.sleep(5)
    raise Fail(f"timed out after {WAIT // 60} min waiting for {site} to update; run: {run_url}")


def show(url: str, open_it: bool) -> None:
    """The URL on its own line (an OSC 8 hyperlink on a terminal), then the browser."""
    print(f"\033]8;;{url}\033\\{url}\033]8;;\033\\" if sys.stdout.isatty() else url, flush=True)
    if open_it:
        webbrowser.open(url)
