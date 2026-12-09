"""Keep a map in step with a remote branch.

``watch`` polls ``<remote>/<branch>`` for the project the map was built from.
When the branch moves it updates the checkout, reinstalls dependencies if a
lock file changed, and rebuilds the map with the arguments saved in
``build.json``. A running ``serve --live`` page then reloads itself.

Point it at a checkout used only for the map (``git worktree add --detach``):
with ``--checkout`` it moves that checkout to the new commit, and it refuses to
do so if the checkout has uncommitted changes.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import shlex
import subprocess
import time

from langgraph_swagger.cli import build_command

LOCK_FILES = (
    "uv.lock",
    "poetry.lock",
    "pdm.lock",
    "Pipfile.lock",
    "pyproject.toml",
    "requirements.txt",
    "requirements.in",
)


def _log(msg: str) -> None:
    stamp = _dt.datetime.now().astimezone().isoformat(timespec="seconds")
    print(f"[{stamp}] {msg}", flush=True)


def _git(root: str, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", root, *args], capture_output=True, text=True, check=True
    ).stdout.strip()


def _load(path: str) -> dict:
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _root_from_build(spec: dict) -> str:
    argv = spec.get("argv", [])
    if "--root" in argv:
        return argv[argv.index("--root") + 1]
    raise SystemExit("build.json has no --root; rebuild once with `langgraph-swagger build`")


def check_once(
    state_dir: str,
    remote: str = "origin",
    branch: str = "dev",
    checkout: bool = False,
    setup: str | None = None,
    force: bool = False,
) -> bool:
    """One poll. Returns True when the map was rebuilt."""
    spec = _load(os.path.join(state_dir, "build.json"))
    if not spec:
        raise SystemExit(f"{state_dir}/build.json not found: run `langgraph-swagger build` first")
    root = _root_from_build(spec)
    status_path = os.path.join(state_dir, "watch.json")
    status = _load(status_path)

    _git(root, "fetch", "--quiet", remote, branch)
    target = _git(root, "rev-parse", "FETCH_HEAD")
    built = status.get("built_sha")
    if target == built and not force:
        return False

    head = _git(root, "rev-parse", "HEAD")
    if head != target:
        if not checkout:
            _log(
                f"{remote}/{branch} is at {target[:8]} but {root} is at {head[:8]}; "
                "pass --checkout (on a checkout used only for the map) to follow it"
            )
            return False
        dirty = _git(root, "status", "--porcelain", "--untracked-files=no")
        if dirty:
            _log(f"refusing to move {root}: it has uncommitted changes")
            return False
        _git(root, "checkout", "--quiet", "--detach", target)

    if setup:
        changed = (
            _git(root, "diff", "--name-only", built, target).splitlines()
            if built
            else ["(first run)"]
        )
        if not built or any(os.path.basename(p) in LOCK_FILES for p in changed):
            _log(f"dependencies may have changed; running: {setup}")
            proc = subprocess.run(setup, shell=True, cwd=root)
            if proc.returncode != 0:
                _log(f"setup failed (exit {proc.returncode}); map not rebuilt")
                return False

    cmd = build_command(spec)
    t0 = time.time()
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        _log(f"build failed for {target[:8]}:\n{(proc.stderr or proc.stdout)[-3000:]}")
        status.update({"last_error": (proc.stderr or proc.stdout)[-3000:], "failed_sha": target})
        with open(status_path, "w", encoding="utf-8") as fh:
            json.dump(status, fh, indent=1)
        return False
    subject = _git(root, "log", "-1", "--format=%s", target)
    status = {
        "built_sha": target,
        "ref": f"{remote}/{branch}",
        "subject": subject,
        "built_at": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "seconds": round(time.time() - t0, 1),
    }
    with open(status_path, "w", encoding="utf-8") as fh:
        json.dump(status, fh, indent=1)
    summary = (proc.stderr.strip().splitlines() or [""])[-1]
    _log(f"rebuilt for {remote}/{branch} {target[:8]} ({subject}) · {summary}")
    return True


def watch(
    state_dir: str,
    remote: str,
    branch: str,
    interval: int,
    checkout: bool,
    setup: str | None,
    once: bool,
) -> int:
    _log(
        f"watching {remote}/{branch} every {interval}s for {state_dir}"
        + (f" (setup: {shlex.quote(setup)})" if setup else "")
    )
    while True:
        try:
            check_once(state_dir, remote, branch, checkout, setup)
        except subprocess.CalledProcessError as exc:
            _log(f"git failed: {' '.join(exc.cmd)}\n{exc.stderr}")
        if once:
            return 0
        time.sleep(interval)
