"""``lgs init-ci`` and ``lgs publish``: a team URL for the map (GitHub Actions + Pages).

    lgs init-ci [target] [--branch dev]     # write the workflow file, nothing else
    lgs publish [path] [--branch dev]       # workflow -> PR (or --direct) -> Pages on

Every push to the branch rebuilds the map and deploys it to
https://<owner>.github.io/<repo>/. Repos without Pages keep each map as a run artifact.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from importlib import resources
from pathlib import Path

from langgraph_swagger.lgs import find_graphs, project_root

WORKFLOW = ".github/workflows/langgraph-swagger.yml"
PR_BRANCH = "lgs/publish-map"
COMMIT_MSG = "ci: publish the langgraph-swagger map on every push"
GITHUB = re.compile(r"github\.com[:/]([^/]+)/(.+?)(?:\.git)?/?$")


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
def resolve(path: str | None, target: str | None, branch: str | None, github: bool) -> dict:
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
    m = GITHUB.search(origin)
    if m:
        slug = (m[1], m[2])
    elif github:
        raise Fail(f"origin is not a GitHub repo: {origin}")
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
    p.add_argument("-y", "--yes", action="store_true", help="do not ask for confirmation")
    args = p.parse_args(argv)
    try:
        return _publish(args)
    except Fail as e:
        print(f"lgs: {e}", file=sys.stderr)
        return 1


def _publish(args: argparse.Namespace) -> int:
    gh = _gh_ok()
    ctx = resolve(args.path, args.target, args.branch, github=True)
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

    pr = None
    if not already:
        if args.direct:
            pushed = _commit_direct(ctx, text)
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
    if already:
        wf = Path(WORKFLOW).name
        r = _run(["gh", "workflow", "run", wf, "--repo", repo, "--ref", branch])
        print("lgs: rebuild started" if r.returncode == 0 else "lgs: could not start a rebuild")
    elif pr:
        print(f"lgs: merge the PR; the merge to {branch} builds and deploys the map")
    elif _git(top, "branch", "--show-current") == branch:
        print(f"lgs: the push to {branch} started the first build")
    else:
        print(f"lgs: the map builds on the next push to {branch}")
    print(f"runs: {actions}")
    if site:
        print(f"map:  {site}")
    else:
        print(ARTIFACT_NOTE)
    return 0
