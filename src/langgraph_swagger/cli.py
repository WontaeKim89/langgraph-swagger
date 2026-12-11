"""langgraph-swagger: map a LangGraph agent, read the map, talk about it.

``build`` imports the target, so run it with the *target project's* interpreter.
Everything else (show, find, serve, inbox) only reads the saved model.

    langgraph-swagger build my_agent.graph:create_graph --root .
    langgraph-swagger show                      # summary
    langgraph-swagger show lgs://node/main#router
    langgraph-swagger find state_field_name
    langgraph-swagger serve --open              # page + "Ask Claude" bridge
    langgraph-swagger inbox                     # what the page sent
    langgraph-swagger install-claude --hook     # skill + UserPromptSubmit hook
    langgraph-swagger watch --branch dev        # rebuild whenever origin/dev moves
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time

COMMANDS = {"build", "show", "find", "serve", "inbox", "install-claude", "watch"}
STATE_DIR = ".langgraph-swagger"


# --------------------------------------------------------------------------- helpers
def _find_state_dir(explicit: str | None) -> str:
    if explicit:
        return os.path.abspath(explicit)
    cur = os.getcwd()
    while True:
        cand = os.path.join(cur, STATE_DIR)
        if os.path.isfile(os.path.join(cand, "model.json")):
            return cand
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    raise SystemExit(
        f"No {STATE_DIR}/model.json here or in a parent directory. "
        "Run `langgraph-swagger build <module:attr> --root <project>` first, or pass --dir."
    )


# Run langgraph_swagger with another interpreter (the project's) even when it is not
# installed there: put this package's parent on sys.path just long enough to import it.
_BOOT = (
    "import sys; p = sys.argv.pop(1); sys.path.insert(0, p); "
    "import langgraph_swagger.cli as c; sys.path.remove(p); sys.exit(c.main())"
)
PKG_PARENT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def build_command(spec: dict) -> list[str]:
    """Command that rebuilds the map described by a build.json ``spec``."""
    python = spec["python"] if isinstance(spec["python"], list) else [spec["python"]]
    return [*python, "-c", _BOOT, spec.get("pkg", PKG_PARENT), "build", *spec["argv"]]


def _load(state_dir: str) -> dict:
    from langgraph_swagger.bridge import load_model

    return load_model(state_dir)


def _add_dir(p: argparse.ArgumentParser) -> None:
    p.add_argument("--dir", help=f"state directory (default: nearest {STATE_DIR}/ upwards)")


# --------------------------------------------------------------------------- build
def cmd_build(args: argparse.Namespace, raw_argv: list[str]) -> int:
    if args.quiet_target_logs:
        logging.disable(logging.CRITICAL)
    from langgraph_swagger.model import Builder, load_target
    from langgraph_swagger.render import render_html

    root = os.path.abspath(args.root)
    state_dir = os.path.abspath(args.dir) if args.dir else os.path.join(root, STATE_DIR)
    extra = [os.path.abspath(p) for p in (args.out, args.json_out) if p]
    mermaid = os.path.abspath(args.mermaid_js) if args.mermaid_js else None
    cwd, env0 = os.getcwd(), dict(os.environ)
    if not args.no_chdir:
        os.chdir(root)
    t0 = time.time()
    from langgraph_swagger import importguard

    importguard.prepare(root)  # .env, placeholder keys, no network: only in this process
    try:
        graph, how = load_target(args.target, root)
        import importlib

        for mod in args.imports:
            importlib.import_module(mod)
    except BaseException as exc:  # import-time sys.exit() too
        if isinstance(exc, KeyboardInterrupt):
            raise
        if _retry_with_fake_config(exc, raw_argv, cwd, env0):
            return 0
        model = _static_fallback(args, root)
        if model is None:
            raise
    else:
        importguard.stub_config(False)  # analysis reads the real environment
        builder = Builder(root, graph, args.target, how, max_depth=args.max_depth)
        builder.exclude = args.exclude
        model = builder.build()
        if importguard.stubbed:
            model["meta"]["config_stub"] = list(importguard.stubbed)
            print(
                "lgs: built with fake values for unset config (names only): "
                + ", ".join(importguard.stubbed),
                file=sys.stderr,
            )
    model["meta"]["analysis_seconds"] = round(time.time() - t0, 2)
    logging.disable(logging.NOTSET)

    os.makedirs(state_dir, exist_ok=True)
    ignore = os.path.join(state_dir, ".gitignore")
    if not os.path.exists(ignore):  # keep generated files out of the user's repo
        with open(ignore, "w") as fh:
            fh.write("*\n")
    with open(os.path.join(state_dir, "model.json"), "w", encoding="utf-8") as fh:
        json.dump(model, fh, ensure_ascii=False, indent=1, default=str)
    html = render_html(model, mermaid_js=mermaid)
    with open(os.path.join(state_dir, "index.html"), "w", encoding="utf-8") as fh:
        fh.write(html)
    # how to rebuild later (serve's Re-analyze button, agents after editing code)
    build_argv = _absolute_build_argv(raw_argv, root, state_dir)
    with open(os.path.join(state_dir, "build.json"), "w", encoding="utf-8") as fh:
        json.dump({"python": sys.executable, "pkg": PKG_PARENT, "argv": build_argv}, fh, indent=1)
    for path in extra:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            if path.endswith(".json"):
                json.dump(model, fh, ensure_ascii=False, indent=1, default=str)
            else:
                fh.write(html)
    s = model["audit"]["summary"]
    print(f"wrote {state_dir}/model.json, index.html", file=sys.stderr)
    for path in extra:
        print(f"wrote {path}", file=sys.stderr)
    print(
        f"graphs={s['graphs_mapped']} invoke-sites reached {s['invoke_sites_reached']}/"
        f"{s['invoke_sites_total']} unresolved={s['unresolved']} "
        f"unreachable-nodes={s.get('unreachable_nodes', 0)} truncated={s['truncated']} "
        f"unused-tools={s['tools_unused']} ({model['meta']['analysis_seconds']}s)"
        + (" mode=static" if model["meta"].get("static") else ""),
        file=sys.stderr,
    )
    return 0


def _retry_with_fake_config(
    exc: BaseException, raw_argv: list[str], cwd: str, env: dict[str, str]
) -> bool:
    """First import failed: build once more in a fresh process where unset config keys
    answer with fake values (``importguard.STUB_ENV``). A fresh process, because the
    failed import leaves half-initialised modules and config singletons behind.
    True when that build succeeded (it wrote the map)."""
    import subprocess
    import traceback

    from langgraph_swagger import importguard

    if os.environ.get(importguard.STUB_ENV) or isinstance(exc, ModuleNotFoundError):
        return False  # already the retry / a missing package no fake value can fix
    last = traceback.format_exception_only(type(exc), exc)[-1].strip()
    print(f"lgs: import failed ({last}); retrying with fake config values", file=sys.stderr)
    env = {**env, importguard.STUB_ENV: "1"}
    cmd = [sys.executable, "-c", _BOOT, PKG_PARENT, *raw_argv]
    return subprocess.run(cmd, cwd=cwd, env=env).returncode == 0


def _static_fallback(args: argparse.Namespace, root: str) -> dict | None:
    """Import failed: map from source text alone. None when no builder is found."""
    import traceback
    from types import SimpleNamespace

    from langgraph_swagger.model import Builder
    from langgraph_swagger.static import static_model

    error = traceback.format_exc()
    meta = Builder.meta(SimpleNamespace(root=root, target=args.target, how=""))  # type: ignore[arg-type]
    try:
        model = static_model(root, args.target, error, meta, tuple(args.exclude))
    except Exception:  # a bug here must not hide the real import error
        return None
    if model is not None:
        from langgraph_swagger import importguard

        model["meta"]["static"]["retried"] = bool(os.environ.get(importguard.STUB_ENV))
    if model is not None:  # (otherwise the caller re-raises and Python prints it)
        print(error, file=sys.stderr, end="")
        print(
            "lgs: import failed, so this map comes from static analysis only "
            "(LLM/tool call tracing is missing)",
            file=sys.stderr,
        )
    return model


def _absolute_build_argv(raw: list[str], root: str, state_dir: str) -> list[str]:
    out, skip = [], False
    for i, a in enumerate(raw):
        if skip:
            skip = False
            continue
        if a in ("--root", "--dir", "--out", "--json", "--mermaid-js"):
            if a in ("--root", "--dir"):
                skip = True
                continue
            if i + 1 < len(raw):
                out += [a, os.path.abspath(raw[i + 1])]
            skip = True
            continue
        if a.startswith("--root=") or a.startswith("--dir="):
            continue
        out.append(a)
    if out and out[0] == "build":
        out = out[1:]
    return out + ["--root", root, "--dir", state_dir]


# --------------------------------------------------------------------------- read side
def cmd_show(args: argparse.Namespace) -> int:
    from langgraph_swagger import views

    model = _load(_find_state_dir(args.dir))
    what = args.what or "summary"
    if args.json:
        print(json.dumps(model, ensure_ascii=False, indent=1))
        return 0
    if what == "summary":
        print(views.summary_md(model))
    elif what == "graphs":
        print(views.graphs_index(model))
    elif what == "llm":
        print(views.llm_md(model))
    elif what == "audit":
        print(views.audit_md(model))
    elif what == "all":
        print(views.everything_md(model))
    else:
        print(
            views.render_ref(model, what if what.startswith("lgs://") else _guess_ref(model, what))
        )
    return 0


def _guess_ref(model: dict, word: str) -> str:
    """``show supervisor`` -> node, graph, field or tool with that exact name."""
    from langgraph_swagger import views

    if views.find_graph(model, word):
        return f"lgs://graph/{word}"
    hit = views.find_node(model, None, word)
    if hit:
        return views.node_ref(*hit)
    if any(t["name"] == word for t in model["tools"]):
        return f"lgs://tool/{word}"
    if any(
        f["name"] == word.split(".")[-1] for s in model["schemas"].values() for f in s["fields"]
    ):
        return f"lgs://field/{word}"
    return word


def cmd_find(args: argparse.Namespace) -> int:
    from langgraph_swagger import views

    print(views.find_md(_load(_find_state_dir(args.dir)), " ".join(args.text)))
    return 0


def cmd_inbox(args: argparse.Namespace) -> int:
    from langgraph_swagger import bridge

    try:
        state_dir = _find_state_dir(args.dir)
    except SystemExit:
        if args.hook:  # hooks must stay silent outside mapped projects
            return 0
        raise
    if args.hook:
        out = bridge.hook_output(state_dir)
        if out:
            print(out)
        return 0
    items = bridge.read_inbox(state_dir, consume=not args.peek, everything=args.all)
    print(bridge.inbox_md(items))
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    from langgraph_swagger import bridge

    state_dir = _find_state_dir(args.dir)
    rebuild = None
    build_file = os.path.join(state_dir, "build.json")
    if os.path.exists(build_file):
        with open(build_file, encoding="utf-8") as fh:
            spec = json.load(fh)
        rebuild = build_command(spec)
    if args.host not in ("127.0.0.1", "localhost", "::1"):
        print("refusing to bind outside localhost; the bridge writes files", file=sys.stderr)
        return 2
    server = bridge.serve(state_dir, args.host, args.port, rebuild, args.mermaid_js, args.live)
    url = f"http://{args.host}:{server.server_address[1]}/"
    print(f"langgraph-swagger page: {url}  (Ctrl+C to stop)", file=sys.stderr)
    print(f"questions from the page land in {state_dir}/inbox.jsonl", file=sys.stderr)
    if args.open:
        import webbrowser

        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


def cmd_watch(args: argparse.Namespace) -> int:
    from langgraph_swagger.watch import watch

    return watch(
        _find_state_dir(args.dir),
        args.remote,
        args.branch,
        args.interval,
        args.checkout,
        args.setup,
        args.once,
    )


def cmd_install_claude(args: argparse.Namespace) -> int:
    from importlib import resources

    project = os.path.abspath(args.project)
    skill_dir = os.path.join(project, ".claude", "skills", "langgraph-swagger")
    os.makedirs(skill_dir, exist_ok=True)
    text = resources.files("langgraph_swagger").joinpath("claude_skill.md").read_text("utf-8")
    with open(os.path.join(skill_dir, "SKILL.md"), "w", encoding="utf-8") as fh:
        fh.write(text)
    print(f"wrote {skill_dir}/SKILL.md")
    hook_cmd = f'"{sys.executable}" -m langgraph_swagger inbox --hook'
    if args.dir:  # map kept outside the project: tell the hook where it is
        hook_cmd += f' --dir "{os.path.abspath(args.dir)}"'
    entry = {"hooks": [{"type": "command", "command": hook_cmd, "timeout": 5}]}
    if not args.hook:
        print("\nTo let Claude Code pick up questions sent from the page automatically, add:")
        print(json.dumps({"hooks": {"UserPromptSubmit": [entry]}}, indent=2))
        print("to .claude/settings.local.json, or rerun with --hook.")
        return 0
    settings_path = os.path.join(project, ".claude", "settings.local.json")
    settings: dict = {}
    if os.path.exists(settings_path):
        with open(settings_path, encoding="utf-8") as fh:
            settings = json.load(fh)
    hooks = settings.setdefault("hooks", {}).setdefault("UserPromptSubmit", [])
    if not any(
        "langgraph_swagger inbox --hook" in h.get("command", "")
        for e in hooks
        for h in e.get("hooks", [])
    ):
        hooks.append(entry)
    with open(settings_path, "w", encoding="utf-8") as fh:
        json.dump(settings, fh, indent=2)
    print(f"added UserPromptSubmit hook to {settings_path}")
    return 0


# --------------------------------------------------------------------------- entry
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="langgraph-swagger",
        description=__doc__.split("\n\n")[0],
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__.split("\n\n", 2)[2],
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("build", help="analyze a graph and write model.json + index.html")
    b.add_argument("target", help="module:attr of a compiled graph, StateGraph, or builder fn")
    b.add_argument("--root", default=".", help="project root (only code under it is followed)")
    b.add_argument("--dir", help=f"where to write the map (default <root>/{STATE_DIR})")
    b.add_argument("--out", help="also write the page to this .html path")
    b.add_argument("--json", dest="json_out", help="also write the model to this .json path")
    b.add_argument(
        "--exclude", action="append", default=[], help="path prefix to skip in the audit"
    )
    b.add_argument(
        "--import",
        dest="imports",
        action="append",
        default=[],
        help="extra module to import first (e.g. API routers, to map HTTP entry points)",
    )
    b.add_argument("--max-depth", type=int, default=14, help="call-chain depth limit")
    b.add_argument("--mermaid-js", help="inline this mermaid.min.js for fully offline HTML")
    b.add_argument("--no-chdir", action="store_true", help="do not chdir into --root first")
    b.add_argument("--quiet-target-logs", action="store_true", help="silence target logging")

    s = sub.add_parser("show", help="print part of the map as markdown (for agents and humans)")
    s.add_argument(
        "what",
        nargs="?",
        help="summary | graphs | llm | audit | all | lgs://... ref | a node/graph/tool/field name",
    )
    s.add_argument("--json", action="store_true", help="dump the whole model as JSON")
    _add_dir(s)

    f = sub.add_parser("find", help="search nodes, state fields, tools and calls")
    f.add_argument("text", nargs="+")
    _add_dir(f)

    v = sub.add_parser("serve", help="host the page on localhost with the Ask-Claude bridge")
    v.add_argument("--port", type=int, default=8790)
    v.add_argument("--host", default="127.0.0.1")
    v.add_argument("--open", action="store_true", help="open the browser")
    v.add_argument(
        "--live",
        action="store_true",
        help="open pages reload by themselves when the map is rebuilt",
    )
    v.add_argument("--mermaid-js", help="inline this mermaid.min.js")
    _add_dir(v)

    i = sub.add_parser("inbox", help="questions the page sent (marks them read)")
    i.add_argument("--peek", action="store_true", help="do not mark as read")
    i.add_argument("--all", action="store_true", help="include already-read items")
    i.add_argument("--hook", action="store_true", help="print as a UserPromptSubmit hook payload")
    _add_dir(i)

    w = sub.add_parser(
        "watch", help="rebuild the map whenever a remote branch moves (e.g. after a merge to dev)"
    )
    w.add_argument("--remote", default="origin")
    w.add_argument("--branch", default="dev", help="branch to follow (default: dev)")
    w.add_argument("--interval", type=int, default=300, help="seconds between polls (default 300)")
    w.add_argument(
        "--checkout",
        action="store_true",
        help="move the project checkout to the new commit (use a checkout kept only for the map)",
    )
    w.add_argument(
        "--setup", help='command to run when a lock file changed, e.g. "uv sync --frozen"'
    )
    w.add_argument("--once", action="store_true", help="check once and exit (for cron or CI)")
    _add_dir(w)

    c = sub.add_parser("install-claude", help="install the Claude Code skill (and optional hook)")
    c.add_argument("--project", default=".", help="project root that has the .claude/ folder")
    c.add_argument("--hook", action="store_true", help="also add the UserPromptSubmit hook")
    c.add_argument("--dir", help=f"map directory if it is not <project>/{STATE_DIR}")
    return p


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] not in COMMANDS and not argv[0].startswith("-"):
        argv = ["build", *argv]  # old form: langgraph-swagger <target> ...
    args = build_parser().parse_args(argv)
    if args.cmd == "build":
        return cmd_build(args, argv)
    return {
        "show": cmd_show,
        "find": cmd_find,
        "serve": cmd_serve,
        "inbox": cmd_inbox,
        "install-claude": cmd_install_claude,
        "watch": cmd_watch,
    }[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
