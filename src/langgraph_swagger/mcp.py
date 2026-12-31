# ruff: noqa: E501
"""``lgs mcp``: read-only LangGraph map tools over MCP (stdio), for any MCP client.

    lgs mcp [--root <project>] [--target module:attr]        # standalone: Claude Code, Codex, ...
    lgs mcp --root <code root> --app <url> [--token <t> --repo <path> --settings <file>]  # in-app chat

Query tools read the map (``.langgraph-swagger/model.json``) and, when the repo allows it,
a few lines of source (secrets filtered). Standalone (no ``--app``), the map is built or
refreshed on demand the way the app builds it: the project's own Python with outbound network
blocked and placeholder credentials, or static analysis when there is no working environment.
The graph is never run from here and no LLM is called; the build writes only inside ``.langgraph-swagger/``.
Screen tools (highlight, focus, open_view, show_code) exist only when the app is attached:
they check their arguments against the map and hand them to the running app.

One JSON-RPC message per line on stdin/stdout (the MCP stdio transport).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from collections import deque
from pathlib import Path

from langgraph_swagger import codeview, redact, views
from langgraph_swagger.cli import STATE_DIR

MAX_LINES = 200
MAX_TEXT = 60_000  # characters per answer; past it the client spends the user's context
BUILD_TIMEOUT = 600
FRESH_CHECK_S = 3.0  # at most one walk of the tree per this many seconds
REF_OK = __import__("re").compile(r"^[\w./~^@{}-]{1,120}$")
# sidebar views; tools/llm/hitl/http open the matching Components tab; audit/health (old) = map
VIEWS = ("map", "state", "components", "entry", "refactor", "tools", "llm", "hitl", "http", "infra")

_S = {"type": "string"}
_G = {**_S, "description": "graph name (see `overview`), when a name is not unique"}
_TOOLS = [
    ("overview", "Start here. The LangGraph map of this project: every graph and sub-graph (sub-agents) "
     "with node / LLM / tool counts, totals of LLM, tool, HTTP calls and interrupts, HTTP entry points, "
     "coverage (what the map may miss) and how the map was built (imported or static-only).", {}, []),
    ("get_graph", "One graph's flow: every node with its file:line, every edge with its kind (normal, "
     "conditional, Command, Send) and condition, the state schema and the graph's parent / sub-graphs. "
     "Without `graph`, the list of graphs.", {"graph": _G}, []),
]
_TOOLS += [
    ("get_node", "A node's file:line, docstring, state reads/writes, model/tool/HTTP calls and routes out.",
     {"name": _S, "graph": {**_S, "description": "graph name, when the node name is not unique"}}, ["name"]),
    ("find_path", "Shortest route between two nodes of one graph, with each edge's kind and condition.",
     {"from": _S, "to": _S, "graph": _S}, ["from", "to"]),
    ("who_uses_tool", "Which nodes bind or call a tool, and its endpoints.", {"name": _S}, ["name"]),
    ("state_field_usage", "Which nodes read or write a state field (`field` or `Schema.field`), each with file:line, and "
     "where the field is declared.",
     {"field": _S}, ["field"]),
    ("search", "Find nodes, state fields and tools whose name (or reads/writes/calls) contain text.",
     {"text": _S}, ["text"]),
    ("list_llm_calls", "Every model call site (LLM, embedding, decision model) per graph and node, with "
     "the call, its shape (invoke / stream / structured output / bound tools), file:line and depth.",
     {}, []),
    ("list_entry_points", "How requests reach the graph: HTTP routes (FastAPI ...) with file:line, whether "
     "they invoke the graph and which state fields they fill. For FastAPI also what a caller sends: full "
     "path, token, headers, request values with the state field each goes into, and a curl example.", {}, []),
    ("list_versions", "Merges (or every commit) on a branch, newest first, from local git only: sha, date, "
     "author, PR number, subject. Use a sha with `compare_versions`.",
     {"ref": {**_S, "description": "branch, tag or sha (default HEAD)"},
      "all_commits": {"type": "boolean", "description": "every commit, not only merges"},
      "limit": {"type": "integer", "description": "at most this many (default 30, max 200)"}}, []),
    ("compare_versions", "What changed in the agent between two git refs: commits, changed files, and the "
     "map difference (nodes added / removed, routes, LLM / tool / HTTP calls and state reads / writes per "
     "node). Both maps are drawn by static analysis of the committed code (never imported or run).",
     {"base": {**_S, "description": "older ref (sha, tag, branch, HEAD~3 ...)"},
      "head": {**_S, "description": "newer ref (default HEAD)"}}, ["base"]),
    ("get_infra", "What the agent runs on, from the repo's infra files (Terraform, compose, k8s, CI, "
     "migrations, models): resources, DB tables, env NAMES and which node uses which resource; and from the code, "
     "which node, tool or API reads and writes each table, what each table is for (only when the code says so), the models and "
     "outside APIs it calls, and which State fields may grow in the checkpointer. Never "
     "values. Give `resource` (an id, a table or an env name) for one item.", {"resource": _S}, []),
    ("get_refactor", "Refactoring candidates proved from the code alone (remove / fix, each with its rule, "
     "evidence and file:line; rules the repo keeps from judging are listed), or with `gaps` true, what "
     "the map could not draw and why.", {"gaps": {"type": "boolean"}, "rule": _S}, []),
    ("get_inspection", "Inspection (자체 점검) findings: secure-coding, LLM-agent, open-source (OSV, from a "
     "local DB only), config and personal-data rules with severity, file:line, CWE / OWASP ids and the "
     "standard items they map to (KISA, 행안부 ...). A self-check, not an official audit.",
     {"severity": {"type": "string", "enum": ["high", "medium", "low"],
                   "description": "only this severity and above"},
      "rule": {**_S, "description": "only this rule id"}}, []),
    ("read_source", f"Lines start..end (1-based, at most {MAX_LINES}) of a file in the repo. "
     "Refused when source reading is off for this repo.",
     {"file": _S, "start": {"type": "integer"}, "end": {"type": "integer"}}, ["file", "start", "end"]),
    ("rebuild_map", "Draw the map again now (it is also refreshed by itself when .py or infra files "
     "change). Returns how it was built.", {}, []),
    ("highlight", "Paint nodes and edges on the user's map (cleared by the user). Edges as 'a->b'.",
     {"nodes": {"type": "array", "items": _S}, "edges": {"type": "array", "items": _S}, "graph": _S},
     ["nodes"]),
    ("focus", "Move the user's map to a node and open its panel.", {"node": _S, "graph": _S}, ["node"]),
    ("open_view", f"Suggest opening another view ({', '.join(VIEWS)}) with a filter; the user clicks it.",
     {"view": _S, "filter": _S}, ["view"]),
    ("show_code", "Offer to open the code viewer at file:line.", {"file": _S, "line": {"type": "integer"}},
     ["file"]),
]  # fmt: skip
TOOLS = [
    {"name": n, "description": d, "inputSchema": {"type": "object", "properties": p, "required": r},
     "annotations": {"readOnlyHint": True, "openWorldHint": False}}
    for n, d, p, r in _TOOLS
]
SCREEN = {"highlight", "focus", "open_view", "show_code"}
STANDALONE_ONLY = {"rebuild_map"}  # in the app, the app builds the map
INSTRUCTIONS = (
    "Read-only map of the LangGraph agent in this repository (static analysis; the graph is never "
    "run). Call `overview` first, then `get_graph` / `get_node` / `search`; `read_source` for code. "
    "Cite file:line from the answers. The first call may take a while: it draws the map."
)


class NoGraph(LookupError):
    pass


class Tools:
    def __init__(self, root: str, settings: str | None, app: str | None, token: str, repo: str,
                 standalone: bool = False, target: str | None = None):  # fmt: skip
        self.root, self.settings, self.app, self.token, self.repo = root, settings, app, token, repo
        self.standalone, self.target = standalone, target
        self._model: dict | None = None
        self._mtime = 0.0
        self._lock = threading.Lock()
        self._checked = 0.0
        self.last_build: dict = {}

    def tools(self) -> list[dict]:
        drop = SCREEN if not self.app else set()
        drop = drop | (set() if self.standalone else STANDALONE_ONLY)
        return [t for t in TOOLS if t["name"] not in drop]

    # ---- standalone: the map is drawn here when missing or older than the code
    def _state(self) -> Path:
        return Path(self.root) / STATE_DIR

    def stale(self) -> str | None:
        """Why the map must be drawn (again), or None when it is of this code."""
        from langgraph_swagger.lgs import infra_files, py_files

        model = self._state() / "model.json"
        if not model.exists():
            return "no map yet"
        try:
            sig = json.loads((self._state() / "mcp.json").read_text("utf-8")).get("sig")
        except (OSError, ValueError):
            sig = None
        drawn, total, newest = model.stat().st_mtime, 0, 0.0
        root = Path(self.root)
        for f in (*py_files(root), *infra_files(root)):
            try:
                newest = max(newest, f.stat().st_mtime)
            except OSError:
                continue
            total += 1
        if newest > drawn:
            return "code changed since the map was drawn"
        if sig and sig[0] != total:
            return "a file was added or deleted"
        from langgraph_swagger.cli import SCHEMA
        from langgraph_swagger.lgs import load_build_json

        if (load_build_json(root).get("schema") or 0) < SCHEMA:
            return "drawn by an older langgraph-swagger"
        return None

    def ensure(self, force: bool = False) -> None:
        if not self.standalone:
            return
        with self._lock:
            if not force and time.monotonic() - self._checked < FRESH_CHECK_S:
                return
            why = "asked" if force else self.stale()
            if why:
                self.build(why)
            self._checked = time.monotonic()

    def build(self, why: str) -> None:
        """Lock held. The app's build: the project's Python (import with network blocked and fake
        credentials), else static analysis. Never ``uv run`` (it would create .venv and download)."""
        from langgraph_swagger.app import _signature, pick_python
        from langgraph_swagger.cli import build_command
        from langgraph_swagger.lgs import find_graphs, load_build_json, plan

        root = Path(self.root)
        if root == Path.home() or root.parent == root:
            raise NoGraph(f"`{root}` is a home or top folder, not a project. Start the server in the "
                          "project folder, or pass --root <project>.")  # fmt: skip
        spec = load_build_json(root)
        argv = [self.target] if self.target else []
        build_argv, _ = plan(root, argv, spec)
        if build_argv is None:
            raise NoGraph(
                f"No LangGraph graph found under {root}: no langgraph.json, no module-level "
                "`<builder>.compile()` and no function returning a StateGraph. Start the server in "
                "the agent's repository (or pass --root), or name the graph with "
                "--target package.module:attr."
            )
        py, source = pick_python(root, None, spec)
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "LGS_OFFLINE": "1"}
        if source in ("none", "uv run"):  # no environment: static analysis, like the app
            py, env["LGS_STATIC_REASON"] = [sys.executable], "env"
        cmd = build_command({"python": py, "argv": build_argv})
        t0 = time.time()
        try:
            r = subprocess.run(cmd, cwd=root, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                               text=True, encoding="utf-8", errors="replace", timeout=BUILD_TIMEOUT)  # fmt: skip
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"Drawing the map took over {BUILD_TIMEOUT}s and was stopped.") from None
        log = [ln for ln in (r.stderr or "").splitlines() if ln.strip()]
        if r.returncode:
            cands = [c["target"] for c in find_graphs(root)[:6]]
            raise RuntimeError(
                f"Drawing the map of `{build_argv[0]}` failed (exit {r.returncode}).\n"
                + redact.text("\n".join(log[-25:]))
                + (f"\nOther graphs found: {', '.join(cands)} (pass --target)." if cands else "")
            )
        summary = next((ln for ln in reversed(log) if ln.startswith("graphs=")), "")
        self.last_build = {"why": why, "target": build_argv[0], "python": " ".join(py),
                           "seconds": round(time.time() - t0, 1), "summary": summary}  # fmt: skip
        (self._state() / "mcp.json").write_text(
            json.dumps({"sig": list(_signature(root)), **self.last_build}), "utf-8"
        )
        self._model = None

    @property
    def model(self) -> dict:
        self.ensure()
        p = os.path.join(self.root, STATE_DIR, "model.json")
        if not os.path.exists(p):
            raise FileNotFoundError("No map yet: open this project in the app (or run `lgs`) first.")
        m = os.path.getmtime(p)
        if self._model is None or m != self._mtime:  # the map was rebuilt mid-conversation
            with open(p, encoding="utf-8") as fh:
                self._model, self._mtime = json.load(fh), m
        return self._model

    def source_ok(self) -> bool:
        if not self.settings:
            return True
        try:
            with open(self.settings, encoding="utf-8") as fh:
                return bool(json.load(fh).get("source"))
        except (OSError, ValueError):
            return False  # unknown: do not send code

    def _graphs_with(self, *names: str, graph: str | None = None) -> list[dict]:
        gs = [views.find_graph(self.model, graph)] if graph else self.model["graphs"]
        names = tuple(x for x in names if x not in ("__start__", "__end__"))
        return [g for g in gs if g and all(any(n["name"] == x for n in g["nodes"]) for x in names)]

    # ---- query
    def overview(self) -> str:
        m = self.model
        st = m["meta"].get("static")
        how = (
            "static analysis only (the project could not be imported: LLM / tool call tracing is "
            "partial)" if st else f"imported by the project's Python {m['meta'].get('python') or ''}".rstrip()
        )
        b = self.last_build
        note = f"\n\nMap: {how}; drawn {m['meta'].get('generated_at')}"
        if b:
            note += f" ({b['why']}, {b['seconds']}s)"
        return views.summary_md(m).replace(
            "Drill down: `langgraph-swagger show lgs://graph/main`, "
            "`langgraph-swagger show lgs://node/main#<node>`, `langgraph-swagger find <text>`.",
            "Drill down: `get_graph`, `get_node`, `search`, `list_llm_calls`, `list_entry_points`.",
        ) + note

    def get_graph(self, graph: str | None = None) -> str:
        if not graph:
            return views.graphs_index(self.model)
        g = views.find_graph(self.model, graph)
        if not g:
            raise ValueError(f"No graph `{graph}`.\n\n" + views.graphs_index(self.model))
        return views.graph_md(self.model, g)

    def list_llm_calls(self) -> str:
        return views.llm_md(self.model)

    def list_entry_points(self) -> str:
        eps = self.model.get("entrypoints") or []
        if not eps:
            return "No HTTP entry points found (no FastAPI / Starlette route reaches the graph)."
        from langgraph_swagger.api_request import request_md

        out = [f"# Entry points ({len(eps)})", ""]
        for e in eps:
            out.append(
                f"- {', '.join(e.get('routes') or ['?'])} → `{e.get('function')}` "
                f"{e.get('file')}:{e.get('line')}"
                + (" — invokes the graph" if e.get("invokes_graph") else "")
                + (f"; fills state {', '.join(e['state_inputs'])}" if e.get("state_inputs") else "")
                + (f" — {e['doc']}" if e.get("doc") else "")
            )
            for c in e.get("graph_calls") or []:
                out.append(f"  - line {c.get('line')}: `{c.get('call')}`")
            out += request_md(e)
        return "\n".join(out)

    def _git(self, *a: str) -> str:
        r = subprocess.run(["git", "-C", self.root, *a], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=60, stdin=subprocess.DEVNULL,
                           env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})  # fmt: skip
        if r.returncode:
            raise ValueError((r.stderr or "git failed").strip().splitlines()[-1])
        return r.stdout

    def _sha(self, ref: str) -> str:
        if not REF_OK.match(ref or "") or ref.startswith("-"):
            raise ValueError(f"`{ref}` is not a git ref.")
        return self._git("rev-parse", "--verify", "--quiet", ref + "^{commit}").strip()

    def list_versions(self, ref: str | None = None, all_commits: bool = False,
                      limit: int | None = None) -> str:  # fmt: skip
        from langgraph_swagger import versions

        sha = self._sha(ref or "HEAD")
        n = max(1, min(int(limit or 30), 200))
        rows = versions.listing(self.root, sha, all_commits, n)[:n]
        if not rows:
            return f"No {'commits' if all_commits else 'merges'} on {ref or 'HEAD'} (try all_commits)."
        out = [f"# {'Commits' if all_commits else 'Merges'} on {ref or 'HEAD'} ({len(rows)})", ""]
        for v in rows:
            pr = f" #{v['pr']}" if v.get("pr") else ""
            out.append(f"- `{v['short']}` {str(v.get('date'))[:10]} {v.get('by') or ''}{pr} — {v['subject']}")
        return "\n".join(out)

    def _static_at(self, sha: str, target: str) -> dict:
        """The map of a commit, from its source text alone (cached per sha)."""
        import tarfile
        from types import SimpleNamespace

        from langgraph_swagger.lgs import DEFAULT_EXCLUDES
        from langgraph_swagger.model import Builder
        from langgraph_swagger.static import static_model

        cache = self._state() / "mcp-versions"
        hit = cache / f"{sha}.json"
        if hit.exists():
            return json.loads(hit.read_text("utf-8"))
        src = cache / sha
        shutil.rmtree(src, ignore_errors=True)
        src.mkdir(parents=True)
        try:
            tar = subprocess.run(["git", "-C", self.root, "archive", "--format=tar", sha],
                                 capture_output=True, timeout=120, stdin=subprocess.DEVNULL).stdout  # fmt: skip
            import io

            with tarfile.open(fileobj=io.BytesIO(tar)) as tf:
                kw = {"filter": "data"} if hasattr(tarfile, "data_filter") else {}
                tf.extractall(src, **kw)  # data filter where Python has it (git paths are relative anyway)
            meta = Builder.meta(SimpleNamespace(root=str(src), target=target, how=""))  # type: ignore[arg-type]
            m = static_model(str(src), target, "", meta, tuple(DEFAULT_EXCLUDES)) or {"graphs": []}
        finally:
            shutil.rmtree(src, ignore_errors=True)
        m = redact.scrub(m)
        olds = sorted(cache.glob("*.json"), key=lambda f: f.stat().st_mtime)
        for f in olds[:-7]:  # ponytail: keep the last 8 commits' maps
            f.unlink(missing_ok=True)
        hit.write_text(json.dumps(m, default=str), "utf-8")
        return m

    def compare_versions(self, base: str, head: str | None = None) -> str:
        from langgraph_swagger import changes, versions
        from langgraph_swagger.lgs import load_build_json, plan

        a, b = self._sha(base), self._sha(head or "HEAD")
        if not a or not b:
            raise ValueError(f"Unknown ref: {base if not a else head}.")
        target = self.target or (load_build_json(Path(self.root)).get("argv") or [None])[0]
        if not target:
            target = (plan(Path(self.root), [], {})[0] or [""])[0]
        log = self._git("log", "--first-parent", "-n50", "--format=%h %ad %an — %s", "--date=short",
                        f"{a}..{b}").strip().splitlines()  # fmt: skip
        files = [f for f in changes.files(self.root, a, b) if not f["noise"]]
        out = [f"# {base} ({a[:7]}) → {head or 'HEAD'} ({b[:7]})", "",
               f"## Commits ({len(log)}{'+' if len(log) == 50 else ''})", *([f"- {x}" for x in log] or ["- none"]),
               "", f"## Files ({len(files)})"]  # fmt: skip
        out += [f"- {f['path']}" + (f" (from {f['old']})" if f["old"] else "") + f" +{f['add']} -{f['del']}"
                for f in files[:80]]  # fmt: skip
        if len(files) > 80:
            out.append(f"- … {len(files) - 80} more")
        d = versions.diff(self._static_at(a, target), self._static_at(b, target))
        out += ["", "## Map difference (static analysis of both commits)"]
        for ln in d["lines"]:
            g = f"[{ln['graph']}] " if ln.get("graph") else ""
            out.append(f"- {ln['kind']}: {g}{ln['text']}" + (f" ({ln['code']})" if ln.get("code") else ""))
        for r in d["rename"]:
            out.append(f"- probably renamed: {r['from']} → {r['to']} in {r['graph']}")
        return "\n".join(out)

    def rebuild_map(self) -> str:
        self.ensure(force=True)
        b = self.last_build
        return f"Map drawn again from `{b.get('target')}` in {b.get('seconds')}s with {b.get('python')}.\n{b.get('summary', '')}"

    def get_node(self, name: str, graph: str | None = None) -> str:
        hit = views.find_node(self.model, graph, name)
        if not hit:
            raise ValueError(f"No node `{name}`.\n\n" + views.find_md(self.model, name))
        return views.node_md(self.model, *hit)

    def find_path(self, start: str, end: str, graph: str | None = None) -> str:
        start = "__start__" if start.upper() in ("START", "__START__") else start
        end = "__end__" if end.upper() in ("END", "__END__") else end
        for g in self._graphs_with(start, graph=graph):
            prev: dict[str, dict | None] = {start: None}
            q = deque([start])
            while q:
                x = q.popleft()
                if x == end:
                    break
                for e in g["edges"]:
                    if e["source"] == x and e["target"] not in prev:
                        prev[e["target"]] = e
                        q.append(e["target"])
            if end not in prev:
                continue
            hops, x = [], end
            while prev[x]:
                hops.append(prev[x])
                x = prev[x]["source"]
            lines = [
                f"# Path in graph `{views.display_name(g)}`: {start} -> {end} ({len(hops)} hops)"
            ]
            for e in reversed(hops):
                lines.append(f"- {e['source']} " + views._edge_line(self.model, e).lstrip("- "))
            return "\n".join(lines)
        raise ValueError(f"No path from `{start}` to `{end}` inside one graph.")

    def who_uses_tool(self, name: str) -> str:
        return views.tool_md(self.model, name)

    def state_field_usage(self, field: str) -> str:
        return views.field_md(self.model, field)

    def search(self, text: str) -> str:
        return views.find_md(self.model, text)

    def get_infra(self, resource: str | None = None) -> str:
        return views.infra_md(self.model, resource or "")

    def get_refactor(self, gaps: bool = False, rule: str | None = None) -> str:
        return views.gaps_md(self.model) if gaps else views.refactor_md(self.model, rule or "all")

    def get_inspection(self, severity: str | None = None, rule: str | None = None) -> str:
        from langgraph_swagger import inspection

        d = self.model.get("inspection")
        if not d:
            return "No inspection data in this map (rebuild it)."
        order = {"high": 0, "medium": 1, "low": 2}
        cut = order.get(severity or "low", 2)
        live = [i for i in d.get("items", []) if not i.get("ignored") and not i["side"]
                and order.get(i["severity"], 2) <= cut and (not rule or i["rule"] == rule)]  # fmt: skip
        out = [f"# Inspection (자체 점검) — {len(live)} findings", "", inspection.note(d), ""]
        for it in live[:300]:
            m = inspection.RULES.get(it["rule"], {})
            tags = " · ".join(t["label"] for t in inspection._tags(d, it["rule"]))
            ids = ", ".join(m.get("cwe") or []) or inspection.CATS.get(m.get("cat"), "")
            out.append(f"- [{it['severity']}] {it['rule']}: {m.get('title', '')} `{it['file']}:{it['line']}`"
                       f" — {it['why']} ({ids}){f' [{tags}]' if tags else ''}")  # fmt: skip
        if len(live) > 300:
            out.append(f"- … {len(live) - 300} more (filter with severity / rule)")
        return "\n".join(out)

    def read_source(self, file: str, start: int, end: int) -> str:
        if not self.source_ok():
            raise PermissionError(
                "Source reading is off for this repo. Answer from the map tools only, and say so."
            )
        p = codeview.safe(self.root, file[2:] if file.startswith("./") else file)
        if not p or not p.is_file():
            raise ValueError(f"`{file}` is not a file inside the repo.")
        if redact.denied(file) or redact.denied(str(p)):
            raise PermissionError(f"`{file}` may hold secrets; it is never read. Do not retry.")
        start = max(1, int(start))
        end = min(int(end), start + MAX_LINES - 1)
        if p.stat().st_size > 5_000_000:
            raise ValueError(f"`{file}` is over 5 MB; not read.")
        with open(p, encoding="utf-8", errors="replace") as fh:
            lines = redact.text(fh.read()).splitlines()
        body = "\n".join(f"{i:>5}  {lines[i - 1]}" for i in range(start, min(end, len(lines)) + 1))
        return f"# {file}:{start}-{min(end, len(lines))} (of {len(lines)})\n{body}"

    # ---- screen
    def _send(self, action: dict) -> str:
        if not self.app:
            return "The app is not connected; nothing was shown."
        req = urllib.request.Request(
            self.app.rstrip("/") + "/api/chat/screen",
            data=json.dumps({"path": self.repo, "token": self.token, "action": action}).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=5) as r:
            j = json.load(r)
        if j.get("error"):
            raise RuntimeError(j["error"])
        return "Shown to the user."

    def highlight(self, nodes: list, edges: list | None = None, graph: str | None = None) -> str:
        nodes = [str(n) for n in nodes or []][:60]
        pairs = []
        for e in edges or []:
            a, sep, b = str(e).partition("->")
            if sep:
                pairs.append([a.strip(), b.strip()])
        names = (set(nodes) | {x for p in pairs for x in p}) - {"__start__", "__end__"}
        gs = self._graphs_with(*names, graph=graph) if names else []
        if not gs:
            unknown = [x for x in names if not views.find_node(self.model, graph, x)]
            raise ValueError(
                f"Not all in one graph, or unknown: {', '.join(sorted(unknown)) or names}"
            )
        g = gs[0]
        self._send({"kind": "highlight", "graph": g["id"], "nodes": nodes, "edges": pairs})
        return (
            f"Highlighted {len(nodes)} nodes and {len(pairs)} edges in `{views.display_name(g)}`."
        )

    def focus(self, node: str, graph: str | None = None) -> str:
        hit = views.find_node(self.model, graph, node)
        if not hit:
            raise ValueError(f"No node `{node}`.")
        return self._send({"kind": "focus", "graph": hit[0]["id"], "node": node})

    def open_view(self, view: str, filter: str | None = None) -> str:
        if view not in VIEWS:
            raise ValueError(f"view must be one of {', '.join(VIEWS)}")
        self._send({"kind": "open_view", "view": view, "filter": filter or ""})
        return "Offered to the user as a button (the view does not switch by itself)."

    def show_code(self, file: str, line: int | None = None) -> str:
        if not codeview.safe(self.root, file):
            raise ValueError(f"`{file}` is not inside the repo.")
        if redact.denied(file):
            raise PermissionError(f"`{file}` may hold secrets; it is not shown.")
        self._send({"kind": "show_code", "file": file, "line": int(line or 1)})
        return "Offered to the user as a file:line link."

    def call(self, name: str, args: dict) -> str:
        if name not in {t["name"] for t in self.tools()}:
            raise ValueError(f"unknown tool {name}")
        if name == "find_path":
            args = {
                "start": args.get("from", ""),
                "end": args.get("to", ""),
                "graph": args.get("graph"),
            }
        text = redact.text(getattr(self, name)(**args))  # older maps were built unmasked
        if len(text) > MAX_TEXT:
            text = text[:MAX_TEXT] + f"\n\n[cut at {MAX_TEXT} characters; ask for less]"
        return text


def serve(tools: Tools, inp=sys.stdin, out=sys.stdout) -> None:
    def reply(mid, result=None, error=None):
        msg = {"jsonrpc": "2.0", "id": mid}
        msg.update({"error": error} if error else {"result": result})
        out.write(json.dumps(msg, ensure_ascii=False) + "\n")
        out.flush()

    for line in inp:
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
        if mid is None:
            continue  # notifications (initialized, cancelled)
        if method == "initialize":
            reply(mid, {
                "protocolVersion": params.get("protocolVersion", "2024-11-05"),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "langgraph-swagger", "version": _version()},
                "instructions": INSTRUCTIONS,
            })  # fmt: skip
        elif method == "tools/list":
            reply(mid, {"tools": tools.tools()})
        elif method == "tools/call":
            try:
                text, bad = tools.call(params.get("name", ""), params.get("arguments") or {}), False
            except Exception as e:  # the model reads the message and tries something else
                text, bad = str(e) or type(e).__name__, True
            reply(mid, {"content": [{"type": "text", "text": text}], "isError": bad})
        elif method == "ping":
            reply(mid, {})
        else:
            reply(mid, error={"code": -32601, "message": f"no method {method}"})


def _version() -> str:
    from langgraph_swagger import __version__

    return __version__


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="lgs mcp", description=__doc__.split("\n\n")[0])
    p.add_argument(
        "--root", help="the project folder (default: the current folder); holds .langgraph-swagger/"
    )
    p.add_argument("--target", help="the graph as module:attr, when it is not found by itself")
    p.add_argument("--repo", default="", help="the app's id for the project (its recent-list path)")
    p.add_argument("--app", help="the running app's URL, for the screen tools")
    p.add_argument("--token", default=os.environ.get("LGS_CHAT_TOKEN", ""))
    p.add_argument("--settings", help="per-repo chat settings JSON (source reading on/off)")
    a = p.parse_args(argv)
    if a.app:
        root = a.root or os.getcwd()
    else:  # a client starts us in the repo: map the project around it, like `lgs`
        from langgraph_swagger.lgs import project_root

        root = str(project_root(Path(a.root or os.getcwd()).resolve()))
    t = Tools(root, a.settings, a.app, a.token, a.repo or root, standalone=not a.app, target=a.target)
    if t.standalone:  # draw a missing / stale map while the client starts up
        threading.Thread(target=_warm, args=(t,), daemon=True).start()
    out, sys.stdout = sys.stdout, sys.stderr  # stdout is the protocol: a stray print must not reach it
    serve(t, out=out)
    return 0


def _warm(t: Tools) -> None:
    try:
        t.ensure()
    except Exception:  # the first tool call reports it
        t._checked = 0.0


if __name__ == "__main__":
    raise SystemExit(main())
