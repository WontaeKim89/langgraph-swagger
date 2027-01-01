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
import re
import sys
import time
from pathlib import Path, PurePosixPath, PureWindowsPath

COMMANDS = {
    "build", "show", "find", "serve", "inbox", "install-claude", "watch", "inspect", "osv-import"
}  # fmt: skip
STATE_DIR = ".langgraph-swagger"
# What model.json holds. Bump it when a build adds or changes something the screens read
# (a new view's data, a renamed key): the app then redraws maps an older build left behind.
# 1 = Inspection (model.inspection with standards) and the stamp itself.
# 2 = the real app version in the stamps (installed apps' builds wrote "dev").
# 3 = where each returned value is set. 4 = where each field and schema is declared, and branch reads.
# 5 = what a node does with each field it receives (uses). 6 = in-place edits and sub-graph fields in static maps.
# 7 = what an API route is sent: full path, token, headers, request values (entrypoints[].request).
# 8 = create_agent / @entrypoint graphs, models a factory returns, helpers that build a graph.
# 9 = where the app that serves a route is (request.app), for a run from the app.
# 10 = has a value to be given and what it is when it is not: Unused, Never set, defaults, who fills a tool argument.
# 11 = the exact name each place reads a variable by (read_by[].name).
# 12 = who fills a tool argument is read through shared executors, and says so when it is not known.
# 13 = which reads of a variable a run can reach, and names taken from lists, tables and arguments (read_by[].side/off/idle/named).
# 14 = what an API answers over SSE, per situation (entrypoints[].response).
# 15 = the map page closes its tooltips itself (tips.js): a map saved before keeps the old page until it is drawn again.
# 16 = who sends each of its events, which situations run the graph, their names (response.cases[].fr[].w/n, ran, gate, sub).
# 17 = which tables and fields the code reads and writes, and who; which State fields the checkpointer saves (data).
# 18 = .sql files, what a table is for, LangGraph's own tables; models, APIs and services no code connects to (data.models/apis/off).
# 19 = ⌘E in the map frame starts the voice input (chat.js): a map saved before keeps the old page.
# 20 = 18 with every connection, model and API named after the setting it is read from, or where its value comes from.
# 21 = what a column is (COMMENT ON COLUMN, a comment beside it, comment= / doc=), and the new storage screens in the page.
# 22 = the tables of one database in groups, with where their structure comes from (data_view.js).
# 23 = the structure of a connected database, kept and merged with the code's (db_view.js); data.tables[].sch.
# 24 = tables only where SQL puts one, variables read through another name or a shared settings class, one quality item per place; page fixes.
SCHEMA = 24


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


PATH_FLAGS = ("--root", "--dir", "--out", "--json", "--mermaid-js")  # build arguments that name a file or folder


def load_spec(state_dir: str | os.PathLike) -> dict:
    """``build.json`` (how the map in ``state_dir`` was built), for the folder it is in *now*; {} without one.

    It records absolute paths. When the project was moved, renamed or copied since, they point at the old
    folder: gone, or worse, still there and somebody else's work. So every recorded path under the old project
    becomes the same path here; one outside it stays while it exists, else it is left out."""
    here = Path(os.path.abspath(state_dir))
    try:
        spec = json.loads((here / "build.json").read_text("utf-8"))
        argv = [str(a) for a in spec.get("argv") or []]
    except (OSError, ValueError, AttributeError):
        return {}
    args: list[tuple[str, str]] = []  # (flag or "", value)
    it = iter(argv)
    for a in it:
        flag, eq, v = a.partition("=")
        args.append((flag, v if eq else next(it, "")) if flag in PATH_FLAGS else ("", a))
    rec = {f: v for f, v in args if f}
    root = rec.get("--root") or (os.path.dirname(rec["--dir"]) if rec.get("--dir") else "")
    if not root:
        return spec
    # the other system's paths too: a folder carried over from Windows
    kind = PureWindowsPath if re.match(r"[A-Za-z]:[\\/]|\\\\", root) else PurePosixPath
    old_root = kind(root)
    old_dir = kind(rec.get("--dir") or old_root / STATE_DIR)
    try:
        if os.path.samefile(str(old_dir), here):
            return spec
    except OSError:
        pass  # the old folder is gone
    old = old_root  # the project's old top folder: holds both the code and the map
    while old not in old_dir.parents and old.parent != old:
        old = old.parent
    inner = old_dir.relative_to(old).parts if old in old_dir.parents else ()
    if old == old.parent or here.parts[-len(inner):] != inner:  # the map folder alone was moved or renamed
        old, inner = old_dir.parent, (here.name,)
    new = here.parents[len(inner) - 1]

    def moved(p: str) -> str:
        try:
            return str(new.joinpath(*kind(p).relative_to(old).parts))
        except ValueError:
            return p  # outside the project

    out: list[str] = []
    for flag, v in args:
        p = moved(v) if flag else v
        if flag == "--dir":
            p = str(here)
        elif flag == "--root" and not os.path.isdir(p):
            p = str(new)
        elif flag == "--mermaid-js" and not os.path.exists(p):
            continue
        elif flag in ("--out", "--json") and p == v and not os.path.isdir(os.path.dirname(p)):
            continue
        out += [flag, p] if flag else [p]
    if "--dir" not in rec:
        out += ["--dir", str(here)]
    spec = {**spec, "argv": out}
    for k in ("python", "pkg"):  # without them: found again, and this app's own code
        if isinstance(spec.get(k), str):
            spec[k] = moved(spec[k])
            if not os.path.exists(spec[k]):
                del spec[k]
    return spec


def build_command(spec: dict) -> list[str]:
    """Command that rebuilds the map described by a build.json ``spec``."""
    python = spec.get("python")
    if not python:  # the recorded one is gone
        from langgraph_swagger.lgs import project_python

        python = project_python(Path(spec["argv"][spec["argv"].index("--root") + 1]), None)
    python = python if isinstance(python, list) else [python]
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
    from langgraph_swagger.render import copy_vendor, render_html

    root = os.path.abspath(args.root)
    state_dir = os.path.abspath(args.dir) if args.dir else os.path.join(root, STATE_DIR)
    extra = [os.path.abspath(p) for p in (args.out, args.json_out) if p]
    mermaid = os.path.abspath(args.mermaid_js) if args.mermaid_js else None
    cwd, env0 = os.getcwd(), dict(os.environ)
    if not args.no_chdir:
        os.chdir(root)
    t0 = time.time()
    try:  # the map is kept beside the code: find out before the work, not after it
        os.makedirs(state_dir, exist_ok=True)
        with open(os.path.join(state_dir, ".write-test"), "w"):
            pass
        os.remove(os.path.join(state_dir, ".write-test"))
    except OSError as e:
        print(f"lgs: cannot write the map to {state_dir} ({e.strerror or e}). Allow writing to this folder, or copy "
              "the project to a folder of yours and open that (or save elsewhere with --dir)", file=sys.stderr)  # fmt: skip
        return 3
    from concurrent.futures import ThreadPoolExecutor

    from langgraph_swagger import history, importguard, redact

    # the app's hidden checkout (a past commit's map): no merge history (never shown), and
    # every file the build opens / folder it lists is kept, so a later commit that touches
    # none of them can reuse this map instead of building again
    past = bool(env0.get("LGS_PAST_BUILD"))
    inputs = _record_inputs(root) if past else None
    # which merges the map shows: git + one gh call, in parallel with the analysis
    hist = None
    if not past:
        hist_pool = ThreadPoolExecutor(1)
        hist = hist_pool.submit(history.collect, root, env0)
        hist_pool.shutdown(wait=False)

    # the app found that no file the graph was drawn from changed since a cached past map:
    # take its graph part as it is and redo only the repo-wide scans (Infra, Refactoring)
    base = _read_base(env0.get("LGS_REUSE_GRAPH")) if past else None
    if base:
        scans = ("infra", "data", "gaps", "refactor", "inspection")
        model = {k: v for k, v in base.items() if k not in scans}
        model["meta"] = {k: v for k, v in base["meta"].items() if k not in ("inputs", "reused")}
        model["meta"]["git"] = env0.get("LGS_MAP_REF") or model["meta"].get("git")
        graph_inputs = base["meta"]["inputs"]["graph"]
    else:
        model = None
    importguard.prepare(root)  # .env, placeholder keys, no network: only in this process
    try:
        if model is not None:
            raise _Reused
        graph, how = load_target(args.target, root)
        import importlib

        for mod in args.imports:
            importlib.import_module(mod)
    except _Reused:
        pass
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
        ran = [str(getattr(m, "__file__", None) or "") for m in list(sys.modules.values())]  # what starting the graph really runs
        model = builder.build()
        top = os.path.realpath(root) + os.sep
        model["meta"]["ran"] = sorted({f[len(top) :].replace(os.sep, "/") for f in map(os.path.realpath, filter(None, ran)) if f.startswith(top) and f.endswith(".py") and "site-packages" not in f})
        if importguard.stubbed:
            model["meta"]["config_stub"] = list(importguard.stubbed)
            print(
                "lgs: built with fake values for unset config (names only): "
                + ", ".join(importguard.stubbed),
                file=sys.stderr,
            )
    if not base:
        try:  # what each node does with the fields it receives (AST only); never breaks the map
            from langgraph_swagger import uses
            from langgraph_swagger.static import Project

            source = Project(root, tuple(args.exclude))
            uses.attach(model, root, tuple(args.exclude), source)
        except Exception as exc:
            source = None
            print(f"lgs: field uses skipped ({type(exc).__name__}: {exc})", file=sys.stderr)
        try:  # what has to be given and what a value is when it is not (AST only); never breaks the map
            from langgraph_swagger import values

            values.attach(model, root, tuple(args.exclude), source)
            from langgraph_swagger import toolfill

            toolfill.attach(model, source or Project(root, tuple(args.exclude)))  # who fills each tool argument
        except Exception as exc:
            print(f"lgs: required / default values skipped ({type(exc).__name__}: {exc})", file=sys.stderr)
        try:  # what each API answers over SSE (AST only); last, it changes the parsed source. Never breaks the map
            from langgraph_swagger import sse

            sse.attach(model, source or Project(root, tuple(args.exclude)))
        except Exception as exc:
            print(f"lgs: SSE responses skipped ({type(exc).__name__}: {exc})", file=sys.stderr)
    if inputs is not None and not base:  # what the graph part read (import, analysis, audit)
        graph_inputs = {k: sorted(v) for k, v in inputs.items()}
    try:  # the Infra view: repo files + node links; never breaks the map
        from langgraph_swagger import infra

        model["infra"] = infra.scan(root, model, tuple(args.exclude), tuple(args.imports))
        infra.link(model)
    except Exception as exc:
        print(f"lgs: infra scan skipped ({type(exc).__name__}: {exc})", file=sys.stderr)
    try:  # which database, table and field the code touches, and who (source text only); never breaks the map
        from langgraph_swagger import dbmap

        dbmap.attach(model, root, tuple(args.exclude))
    except Exception as exc:
        print(f"lgs: database reads / writes skipped ({type(exc).__name__}: {exc})", file=sys.stderr)
    try:  # trace gaps + Refactoring candidates (model.json + AST only); never breaks the map
        from langgraph_swagger import refactor

        refactor.attach(model, root, tuple(args.exclude), tuple(args.imports))
    except Exception as exc:
        print(f"lgs: refactoring rules skipped ({type(exc).__name__}: {exc})", file=sys.stderr)
    try:  # Inspection: secure-coding / SCA / config rules (code + lock files only)
        from langgraph_swagger import inspection

        inspection.attach(model, root, tuple(args.exclude))
    except Exception as exc:
        print(f"lgs: inspection rules skipped ({type(exc).__name__}: {exc})", file=sys.stderr)
    model["meta"]["analysis_seconds"] = round(time.time() - t0, 2)
    model["meta"]["schema"] = SCHEMA
    if env0.get("LGS_MAP_NAME"):  # the app's remote mode builds in a hidden checkout folder
        model["meta"]["project"] = env0["LGS_MAP_NAME"]
    if inputs is not None:
        if base:  # this build read only the scans; the graph's reads count too
            model["meta"]["reused"] = {"graph": True}
            for k in ("files", "dirs"):
                inputs[k] |= set(graph_inputs[k])
        model["meta"]["inputs"] = {k: sorted(v) for k, v in inputs.items()}
        model["meta"]["inputs"]["graph"] = graph_inputs
    elif hist is not None:
        try:  # never hold the map for GitHub: past the budget, use what git alone says
            model["meta"]["history"] = hist.result(timeout=max(0.5, 8 - (time.time() - t0)))
        except Exception:
            model["meta"]["history"] = history.collect(root, env0, gh=False)
    logging.disable(logging.NOTSET)
    model = redact.scrub(model)  # a literal key in code must not reach model.json / the HTML

    os.makedirs(state_dir, exist_ok=True)
    ignore = os.path.join(state_dir, ".gitignore")
    old = None
    if os.path.exists(ignore):
        with open(ignore) as fh:
            old = fh.read()
    # keep generated files out of the user's repo, but share the ignore lists
    if old in (None, "*\n", "*\n!refactor-ignore.json\n"):
        with open(ignore, "w") as fh:
            fh.write("*\n!refactor-ignore.json\n!inspection-ignore.json\n")
    with open(os.path.join(state_dir, "model.json"), "w", encoding="utf-8") as fh:
        json.dump(model, fh, ensure_ascii=False, indent=1, default=str)
    html = render_html(model, mermaid_js=mermaid)
    with open(os.path.join(state_dir, "index.html"), "w", encoding="utf-8") as fh:
        fh.write(html)
    copy_vendor(state_dir)  # mermaid + fonts beside the page: nothing loads from a CDN
    # how to rebuild later (serve's Re-analyze button, agents after editing code)
    build_argv = _absolute_build_argv(raw_argv, root, state_dir)
    with open(os.path.join(state_dir, "build.json"), "w", encoding="utf-8") as fh:
        json.dump(
            {"python": sys.executable, "pkg": PKG_PARENT, "argv": build_argv, "schema": SCHEMA},
            fh,
            indent=1,
        )
    for path in extra:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            if path.endswith(".json"):
                json.dump(model, fh, ensure_ascii=False, indent=1, default=str)
            else:
                fh.write(html)
        if not path.endswith(".json"):
            copy_vendor(os.path.dirname(os.path.abspath(path)))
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


class _Reused(Exception):
    """The graph part comes from a cached past map (``LGS_REUSE_GRAPH``): no import."""


def _read_base(path: str | None) -> dict | None:
    try:
        with open(path or "", encoding="utf-8") as fh:
            m = json.load(fh)
        return m if (m.get("meta") or {}).get("inputs", {}).get("graph") else None
    except (OSError, ValueError):
        return None


def _record_inputs(root: str) -> dict[str, set[str]]:
    """Files opened and folders listed under the repo from now on (an audit hook, so imports,
    source reads, the static scan and the Infra scan are all seen), relative to the repo top
    (what ``git diff --name-status`` names)."""
    top = root
    while not os.path.exists(os.path.join(top, ".git")) and os.path.dirname(top) != top:
        top = os.path.dirname(top)
    if not os.path.exists(os.path.join(top, ".git")):
        top = root
    pre, seen = top.rstrip(os.sep) + os.sep, {"files": set(), "dirs": set()}
    skip = (os.sep + ".git" + os.sep, os.sep + "__pycache__" + os.sep, os.sep + STATE_DIR + os.sep)

    def hook(ev: str, args: tuple) -> None:
        kind = "files" if ev == "open" else "dirs" if ev in ("os.listdir", "os.scandir") else None
        if not kind:
            return
        p = args[0] if args else None
        if p is None and kind == "dirs":
            p = "."
        if isinstance(p, bytes):
            p = os.fsdecode(p)
        if not isinstance(p, str):
            return  # a file descriptor
        p = os.path.abspath(p)
        if (p + os.sep).startswith(pre) and not any(x in p + os.sep for x in skip):
            seen[kind].add(os.path.relpath(p, top))

    sys.addaudithook(hook)  # ponytail: never removed; a build is its own process
    return seen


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
        # "env": the app knows the project's environment is missing or failed to install
        model["meta"]["static"]["reason"] = os.environ.get("LGS_STATIC_REASON") or None
    if model is not None:  # (otherwise the caller re-raises and Python prints it)
        # the whole traceback is in the map (the bell in the app, the banner in a browser)
        last = error.strip().splitlines()[-1]
        print(
            f"lgs: the project could not be imported ({last}), so this map is drawn from the source text only: "
            "calls inside nodes are estimated",
            file=sys.stderr,
        )
        if last.startswith("ModuleNotFoundError"):
            print(
                "lgs: for the full map, install the project's packages into its .venv (`uv sync`, or "
                "`uv venv && uv pip install -r requirements.txt`) and run lgs again",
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
    elif what == "inspection":
        from langgraph_swagger import inspection

        d = model.get("inspection")
        print(inspection.summary_md(d) if d else "No inspection data in this map (rebuild first).")
    elif what in ("gaps", "refactor"):
        print(views.gaps_md(model) if what == "gaps" else views.refactor_md(model))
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


def port_error(port: int, e: OSError) -> str:
    return (f"lgs: cannot listen on 127.0.0.1:{port} ({e.strerror or e}). Another program uses this port: "
            "pick another with --port, or leave --port out")  # fmt: skip


def cmd_serve(args: argparse.Namespace) -> int:
    from langgraph_swagger import bridge

    state_dir = _find_state_dir(args.dir)
    rebuild = None
    build_file = os.path.join(state_dir, "build.json")
    if os.path.exists(build_file):
        rebuild = build_command(load_spec(state_dir))
    if args.host not in ("127.0.0.1", "localhost", "::1"):
        print("refusing to bind outside localhost; the bridge writes files", file=sys.stderr)
        return 2
    try:
        server = bridge.serve(state_dir, args.host, args.port, rebuild, args.mermaid_js, args.live)
    except OSError as e:
        print(port_error(args.port, e), file=sys.stderr)
        return 1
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


def cmd_inspect(args: argparse.Namespace) -> int:
    from langgraph_swagger import inspection, osv

    if args.selftest:
        r = inspection.selftest()
        rs = inspection.ruleset()
        print(f"{inspection.stamp_line()}")
        print(f"rules fired {r['fired']}/{r['rules']} · expected {r['expected']} · hit {r['hit']} · "
              f"must-not {r['must_not']} · false {r['false']} · unexpected {r['unexpected']}")  # fmt: skip
        if r["not_fired"]:
            print(f"not exercised here: {', '.join(r['not_fired'])} (need the OSV DB / installed packages)")
        for k in ("miss", "fp", "extra"):
            for x in r[k]:
                print(k.upper(), *x)
        print(f"\nLGS 자체 규칙 v{rs['version']}: our own examples, a self-test, not a detection rate.", file=sys.stderr)
        return 0 if r["ok"] else 1
    root = os.path.abspath(args.path)
    data = inspection.scan(root, tuple(args.exclude), args.osv)
    live = [i for i in data["items"] if not i.get("ignored") and (args.side or not i["side"])]
    outs = {args.csv_out: lambda: inspection.to_csv(data, side=args.side),
            args.html_out: lambda: inspection.to_html(
                data, side=args.side, project=os.path.basename(root)),
            args.md_out: lambda: inspection.to_md(data, side=args.side),
            args.sarif_out: lambda: inspection.to_sarif(
                data, side=args.side, project=os.path.basename(root))}  # fmt: skip
    for path, make in outs.items():
        if path:
            with open(path, "w", encoding="utf-8", newline="") as fh:
                fh.write(make())
    if args.sbom_out:
        with open(args.sbom_out, "w", encoding="utf-8") as fh:
            json.dump(osv.sbom(root, osv.pins(root)[0]), fh, indent=1)
    if args.json_out:
        text = json.dumps(data, ensure_ascii=False, indent=1)
        if args.json_out == "-":
            print(text)
        else:
            with open(args.json_out, "w", encoding="utf-8") as fh:
                fh.write(text)
    if args.json_out != "-":
        for it in live:
            rule = inspection.RULES[it["rule"]]["title"]
            print(f"{inspection.SEV[it['severity']]:2} {it['file']}:{it['line']}  [{rule}] {it['why']}")
        db = data["sca"].get("db")
        side = sum(1 for i in data["items"] if i["side"] and not i.get("ignored"))
        print(
            f"\n자체 점검 결과: {len(live)}건"
            + f" (오탐 {sum(1 for i in data['items'] if i.get('ignored'))}"
            + (f", 테스트·스크립트 {side}건은 --side" if side and not args.side else "")
            + f") · 파일 {data['stats']['files']} · {data['stats']['seconds']}s · 취약점 DB "
            + (f"{db['date']}" if db else "없음 (langgraph-swagger osv-import all.zip)"),
            file=sys.stderr,
        )
    if args.fail_on:
        rank = {"high": 0, "medium": 1, "low": 2}
        return 1 if any(rank[i["severity"]] <= rank[args.fail_on] for i in live) else 0
    return 0


def cmd_osv_import(args: argparse.Namespace) -> int:
    from langgraph_swagger import osv

    try:
        head = osv.import_zip(args.zip, os.path.dirname(osv.db_path()))
    except (OSError, ValueError, KeyError) as exc:
        print(f"lgs: import failed: {exc}", file=sys.stderr)
        return 1
    print(f"OSV PyPI DB {head['date']}: {head['records']} records, "
          f"{head['pairs']} (package, version) pairs -> {osv.db_path()}")
    return 0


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
    b.add_argument("--mermaid-js", help="inline this mermaid.min.js into the page (default: the bundled copy in vendor/ next to the page)")
    b.add_argument("--no-chdir", action="store_true", help="do not chdir into --root first")
    b.add_argument("--quiet-target-logs", action="store_true", help="silence target logging")

    s = sub.add_parser("show", help="print part of the map as markdown (for agents and humans)")
    s.add_argument(
        "what",
        nargs="?",
        help="summary | graphs | llm | audit | gaps | refactor | inspection | all"
        " | lgs://... ref | a node/graph/tool/field name",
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

    n = sub.add_parser(
        "inspect",
        help="self-check for secure-coding, SCA and config issues (no map, no import, no network)",
    )
    n.add_argument("path", nargs="?", default=".", help="project root (default: .)")
    n.add_argument("--exclude", action="append", default=[], help="path prefix to skip")
    n.add_argument("--osv", help="OSV index (.json.gz) or PyPI all.zip (default: imported DB)")
    n.add_argument("--side", action="store_true", help="also list tests / scripts / docs findings")
    n.add_argument("--json", dest="json_out", help="write findings as JSON ('-' = stdout)")
    n.add_argument("--csv", dest="csv_out", help="write a CSV report")
    n.add_argument("--html", dest="html_out", help="write an HTML report")
    n.add_argument("--md", dest="md_out", help="write a Markdown checklist")
    n.add_argument("--sarif", dest="sarif_out", help="write SARIF 2.1.0 (GitHub code scanning, SonarQube)")
    n.add_argument("--selftest", action="store_true",
                   help="run the rules on the bundled test corpus and print hits / false positives")
    n.add_argument("--sbom", dest="sbom_out", help="write a CycloneDX 1.5 SBOM (pinned packages)")
    n.add_argument("--fail-on", choices=["high", "medium", "low"],
                   help="exit 1 when a finding at or above this severity remains")  # fmt: skip

    o = sub.add_parser("osv-import", help="import the OSV PyPI dump (all.zip) for offline SCA")
    o.add_argument("zip", help="PyPI all.zip from https://osv-vulnerabilities.storage.googleapis.com/PyPI/all.zip")

    c = sub.add_parser("install-claude", help="install the Claude Code skill (and optional hook)")
    c.add_argument("--project", default=".", help="project root that has the .claude/ folder")
    c.add_argument("--hook", action="store_true", help="also add the UserPromptSubmit hook")
    c.add_argument("--dir", help=f"map directory if it is not <project>/{STATE_DIR}")
    return p


def main(argv: list[str] | None = None) -> int:
    if argv is None:
        from langgraph_swagger.lgs import utf8_mode

        utf8_mode("langgraph_swagger.cli")
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] in (["--version"], ["-V"]):  # install.sh checks the installed version with this
        from langgraph_swagger import __version__

        print(__version__)
        return 0
    if argv[:1] == ["mcp"]:  # `langgraph-swagger mcp` (uvx --from git+…): the MCP server (same as `lgs mcp`)
        from langgraph_swagger import mcp

        return mcp.main(argv[1:])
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
        "inspect": cmd_inspect,
        "osv-import": cmd_osv_import,
    }[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
