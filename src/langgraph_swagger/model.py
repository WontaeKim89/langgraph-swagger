"""Build the model: graphs, nodes, edges, state, tools, LLM calls, entry points."""

from __future__ import annotations

import ast
import datetime as _dt
import importlib
import inspect
import os
import re
import subprocess
import sys
import traceback
import typing
import weakref
from typing import Any

from langgraph_swagger.analyzer import (
    Analyzer,
    CommandVal,
    Const,
    DictKeys,
    Obj,
    StateRef,
    _graph_name,
    _tool_functions,
    is_llm,
    is_pregel,
    is_tool,
    llm_model_name,
    short,
    unwrap_callable,
)

START, END = "__start__", "__end__"
ROUTE_DECORATORS = {"get", "post", "put", "patch", "delete", "websocket", "route", "api_route"}

_BUILDERS: list[weakref.ref] = []


# --------------------------------------------------------------------------- loading
def _install_builder_recorder(root: str | None = None) -> None:
    """Remember where every StateGraph builder is constructed (records only).

    Without ``root`` (in-process use, where the project root is not known yet)
    the innermost frame outside the standard library and site-packages wins.
    """
    try:
        from langgraph.graph import StateGraph
    except ImportError:
        return
    if getattr(StateGraph.__init__, "_lgs_wrapped", False):
        return
    original = StateGraph.__init__
    real_root = os.path.realpath(root) if root else None
    stdlib = os.path.realpath(os.path.dirname(os.__file__))

    def _is_user_frame(path: str) -> bool:
        real = os.path.realpath(path)
        if real_root:
            return real.startswith(real_root)
        return not (
            "site-packages" in real
            or real.startswith(stdlib)
            or path.startswith("<")
            or real.startswith(os.path.dirname(os.path.realpath(__file__)))
        )

    def __init__(self, *args, **kwargs):
        original(self, *args, **kwargs)
        site = None
        for frame in reversed(traceback.extract_stack()[:-1]):
            if _is_user_frame(frame.filename):
                site = (frame.filename, frame.lineno)
                break
        try:
            object.__setattr__(self, "_lgs_site", site)
        except Exception:
            pass
        _BUILDERS.append(weakref.ref(self))

    __init__._lgs_wrapped = True  # type: ignore[attr-defined]
    StateGraph.__init__ = __init__


def _ci_source() -> dict | None:
    """Repo, branch and commit the map was built from, when built in GitHub Actions."""
    repo, sha = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_SHA")
    if not (repo and sha):
        return None
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
    return {
        "repo": repo,
        "branch": os.environ.get("GITHUB_HEAD_REF") or os.environ.get("GITHUB_REF_NAME"),
        "commit": sha,
        "url": f"{server}/{repo}/commit/{sha}",
    }


def load_target(spec: str, root: str, call_args: dict | None = None) -> tuple[Any, str]:
    """Import ``module:attr`` and return a compiled graph."""
    root = os.path.realpath(root)
    if root not in sys.path:
        sys.path.insert(0, root)
    src = os.path.join(root, "src")
    # src/ layout: this root's packages, not the ones an editable install points at (the user's
    # folder, while a past commit's checkout is drawn). Not when a file there hides the stdlib.
    if os.path.isdir(src) and not {f.removesuffix(".py") for f in os.listdir(src)} & (sys.stdlib_module_names | {"__init__"}):
        sys.path.insert(1, src)
    _install_builder_recorder(root)
    module_name, _, attr = spec.partition(":")
    module = importlib.import_module(module_name)
    obj = module
    for part in (attr or "").split("."):
        if part:
            obj = getattr(obj, part)
    how = "object"
    if not is_pregel(obj) and hasattr(obj, "compile") and hasattr(obj, "add_node"):
        obj = obj.compile()
        how = "StateGraph.compile()"
    elif not is_pregel(obj) and callable(obj):
        obj = obj(**(call_args or {}))
        how = f"{attr}()"
        if hasattr(obj, "compile") and hasattr(obj, "add_node"):
            obj = obj.compile()
    if not is_pregel(obj):
        raise TypeError(f"{spec} did not resolve to a compiled LangGraph (got {type(obj)!r})")
    return obj, how


def project_modules(an: Analyzer) -> list[Any]:
    mods = []
    for mod in list(sys.modules.values()):
        path = getattr(mod, "__file__", None)
        if path and an.is_project_file(path):
            mods.append(mod)
    return mods


# --------------------------------------------------------------------------- naming
def _cell_full(cell: Any) -> bool:
    try:
        cell.cell_contents  # noqa: B018
    except ValueError:  # still empty
        return False
    return True


class Names:
    """Human names for live objects found in project modules."""

    def __init__(self, an: Analyzer, modules: list[Any]) -> None:
        self.by_id: dict[int, str] = {}
        self.tools: dict[int, Any] = {}
        self.graphs: dict[int, Any] = {}
        self.at: dict[int, set[tuple[str, str]]] = {}  # graph -> {(file, variable)} it is held in
        for mod in modules:
            self._file, self._mod = os.path.realpath(mod.__file__), mod.__name__
            for var, val in list(vars(mod).items()):
                if var.startswith("__"):
                    continue
                self._visit(val, f"{mod.__name__}.{var}", depth=0)

    def _visit(self, val: Any, name: str, depth: int) -> None:
        if is_pregel(val):
            self.by_id.setdefault(id(val), name)
            self.graphs[id(val)] = val
            self.at.setdefault(id(val), set()).add((self._file, name.removeprefix(self._mod)))
            return
        if is_tool(val):
            self.by_id.setdefault(id(val), name)
            self.tools[id(val)] = val
            return
        if depth > 1:
            return
        if isinstance(val, (list, tuple)):
            for i, item in enumerate(val[:300]):
                if is_tool(item) or is_pregel(item):
                    self._visit(item, f"{name}[{i}]", depth + 1)
        elif isinstance(val, dict):
            for k, item in list(val.items())[:300]:
                if is_tool(item) or is_pregel(item):
                    self._visit(item, f"{name}[{k!r}]", depth + 1)
        elif (
            not inspect.isclass(val)
            and not inspect.ismodule(val)
            and not inspect.isroutine(val)
            and hasattr(val, "__dict__")
        ):
            try:
                attrs = list(vars(val).items())
            except TypeError:
                return
            for attr, item in attrs[:100]:
                if is_pregel(item) or is_tool(item) or isinstance(item, (list, tuple)):
                    self._visit(item, f"{name}.{attr}", depth + 1)


# --------------------------------------------------------------------------- branch labels

def _delegate(func: Any, fn: Any, slf: Any, gl: dict) -> Any:
    """The project function a router's `return <call>(...)` hands off to."""
    import types as _types
    if isinstance(func, ast.Name):
        got = gl.get(func.id)
        return got if isinstance(got, _types.FunctionType) else None
    if not isinstance(func, ast.Attribute) or slf is None:
        return None
    mro = type(slf).__mro__
    if isinstance(func.value, ast.Name) and func.value.id == "self":
        got = inspect.getattr_static(type(slf), func.attr, None)
    elif isinstance(func.value, ast.Call) and getattr(func.value.func, "id", "") == "super":
        owner = next((i for i, c in enumerate(mro) if c.__dict__.get(fn.__name__) is fn), None)
        got = None
        if owner is not None:
            got = next((c.__dict__[func.attr] for c in mro[owner + 1:] if func.attr in c.__dict__), None)
    else:
        return None
    got = getattr(got, "__func__", got)  # staticmethod / classmethod
    return got if isinstance(got, _types.FunctionType) else None


def branch_conditions(an: Analyzer, fn: Any, slf: Any = None, _rdepth: int = 0) -> list[dict]:
    """Every ``return`` of a routing function with the if-conditions guarding it."""
    located = an.function_ast(fn)
    if located is None:
        return []
    node, _path = located
    out: list[dict] = []
    gl = getattr(fn, "__globals__", {})

    local_assigns: dict[str, list] = {}
    for sub in ast.walk(node):
        if isinstance(sub, ast.Assign):
            for t in sub.targets:
                if isinstance(t, ast.Name):
                    local_assigns.setdefault(t.id, []).append(sub.value)
    state_param = None
    params = node.args.posonlyargs + node.args.args
    if params:
        state_param = (
            params[1].arg if params[0].arg in ("self", "cls") and len(params) > 1 else params[0].arg
        )

    def state_fields(expr: Any) -> list[str]:
        out_fields = []
        for sub in ast.walk(expr):
            if (
                isinstance(sub, ast.Attribute)
                and isinstance(sub.value, ast.Name)
                and sub.value.id == state_param
            ):
                out_fields.append(f"state.{sub.attr}")
        return out_fields

    def value_of(expr: Any, _depth: int = 0) -> tuple[str, list[str]]:
        text = ast.unparse(expr)
        targets: list[str] = []
        if isinstance(expr, ast.Name) and expr.id in local_assigns and _depth < 3:
            for val in local_assigns[expr.id]:
                targets.extend(value_of(val, _depth + 1)[1])
            return text, targets
        # Only the *result* positions of an expression are destinations:
        # `"a" if cond else "b"` -> a, b (never constants inside `cond`).
        if isinstance(expr, ast.IfExp):
            return text, value_of(expr.body, _depth)[1] + value_of(expr.orelse, _depth)[1]
        if isinstance(expr, ast.BoolOp):
            return text, [t for v in expr.values for t in value_of(v, _depth)[1]]
        if isinstance(expr, (ast.List, ast.Tuple, ast.Set)):
            return text, [t for v in expr.elts for t in value_of(v, _depth)[1]]
        if isinstance(expr, (ast.ListComp, ast.SetComp, ast.GeneratorExp)):
            return text, value_of(expr.elt, _depth)[1]
        if isinstance(expr, ast.Call) and getattr(expr.func, "id", getattr(expr.func, "attr", "")) == "Send":
            dest = expr.args[0] if expr.args else next((k.value for k in expr.keywords if k.arg == "node"), None)
            return text, value_of(dest, _depth)[1] if dest is not None else []
        if isinstance(expr, ast.Call) and _rdepth < 3:
            # `return self._other(state)` / `return super().route(state)` /
            # `return helper(state)`: the router delegates, so take the callee's returns
            callee = _delegate(expr.func, fn, slf, gl)
            if callee is not None:
                for c in branch_conditions(an, callee, slf, _rdepth + 1):
                    targets.extend(c["targets"])
                return text, targets
        if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
            targets.append(expr.value)
        elif isinstance(expr, (ast.Name, ast.Attribute)):
            val = _resolve_dotted(expr, gl)
            if isinstance(val, str):
                targets.append(val)
        return text, targets

    def always_returns(body: list) -> bool:
        return bool(body) and isinstance(body[-1], (ast.Return, ast.Raise))

    def fallthrough(st: ast.If) -> list[str] | None:
        """Conditions under which control falls past ``st`` (None = never)."""
        test = short(ast.unparse(st.test), 160)
        if not always_returns(st.body):
            return []
        if not st.orelse:
            return [f"not ({test})"]
        if len(st.orelse) == 1 and isinstance(st.orelse[0], ast.If):
            rest = fallthrough(st.orelse[0])
            return None if rest is None else [f"not ({test})"] + rest
        return None if always_returns(st.orelse) else [f"not ({test})"]

    def walk(body: list, conds: list[str]) -> None:
        conds = list(conds)
        for st in body:
            if isinstance(st, ast.If):
                test = short(ast.unparse(st.test), 160)
                walk(st.body, conds + [test])
                walk(st.orelse, conds + [f"not ({test})"])
                after = fallthrough(st)
                if after is None:
                    return
                conds.extend(after)
            elif isinstance(st, ast.Return) and st.value is not None:
                text, targets = value_of(st.value)
                dyn: list[str] = []
                if isinstance(st.value, ast.Name):
                    for val in local_assigns.get(st.value.id, []):
                        dyn.extend(state_fields(val))
                else:
                    dyn.extend(
                        f for f in state_fields(st.value) if not isinstance(st.value, ast.Constant)
                    )
                out.append(
                    {
                        "line": getattr(st, "lineno", node.lineno),
                        "returns": short(text, 120),
                        "targets": targets,
                        "conds": conds,
                        "from_state": sorted(set(dyn)),
                    }
                )
            elif isinstance(st, (ast.For, ast.While, ast.With, ast.AsyncWith, ast.AsyncFor)):
                walk(st.body, conds + [f"in {type(st).__name__.lower()}"])
            elif isinstance(st, ast.Try):
                walk(st.body, conds)
                for h in st.handlers:
                    walk(h.body, conds + ["on exception"])
                walk(st.finalbody, conds)
            elif type(st).__name__ == "Match":
                for case in st.cases:
                    walk(case.body, conds + [f"case {ast.unparse(case.pattern)}"])

    body = (
        node.body
        if isinstance(node.body, list)
        else [ast.Return(node.body, lineno=node.lineno, col_offset=0)]
    )
    walk(body, [])
    return out


def _resolve_dotted(expr: Any, gl: dict) -> Any:
    """``END`` / ``Routes.DONE`` against module globals, without calling anything."""
    parts = []
    while isinstance(expr, ast.Attribute):
        parts.append(expr.attr)
        expr = expr.value
    if not isinstance(expr, ast.Name) or expr.id not in gl:
        return None
    val = gl[expr.id]
    for attr in reversed(parts):
        try:
            val = inspect.getattr_static(val, attr)
        except AttributeError:
            return None
        val = getattr(val, "value", val) if type(val).__name__ == "member" else val
    return val


# --------------------------------------------------------------------------- schema
def schema_fields(schema: Any, an: Analyzer) -> list[dict]:
    fields: list[dict] = []
    if schema is None:
        return fields
    owners: dict[str, str] = {}
    for cls in reversed(getattr(schema, "__mro__", [schema])):
        for name in getattr(cls, "__annotations__", {}) or {}:
            owners[name] = cls.__name__
    model_fields = getattr(schema, "model_fields", None)
    try:
        hints = typing.get_type_hints(schema, include_extras=True)
    except Exception:
        hints = dict(getattr(schema, "__annotations__", {}) or {})
    names = list(model_fields) if model_fields else list(hints)
    for name in names:
        owner, site = an.field_site(schema, name)
        hint = hints.get(name)
        reducer = None
        if typing.get_origin(hint) is typing.Annotated:
            for meta in typing.get_args(hint)[1:]:
                if callable(meta):
                    reducer = getattr(meta, "__name__", repr(meta))
        default = None
        description = None
        if model_fields and name in model_fields:
            f = model_fields[name]
            description = f.description
            if f.default_factory is not None:
                default = f"{getattr(f.default_factory, '__name__', 'factory')}()"
            elif not f.is_required():
                default = repr(f.default)
            else:
                default = "required"
        fields.append(
            {
                "name": name,
                "type": _type_text(hint),
                "reducer": reducer,
                "default": short(default, 60) if default else None,
                "description": description,
                "owner": owner or owners.get(name, getattr(schema, "__name__", "?")),
                "site": site,
            }
        )
    return fields


def _type_text(hint: Any) -> str:
    if hint is None:
        return "?"
    if typing.get_origin(hint) is typing.Annotated:
        hint = typing.get_args(hint)[0]
    text = getattr(hint, "__name__", None) if isinstance(hint, type) else None
    text = text or repr(hint)
    return short(text.replace("typing.", ""), 80)


# --------------------------------------------------------------------------- build
def lift_subgraph_io(graphs: list, schemas: dict) -> None:
    """A subgraph node reads/writes whatever its inner nodes do on shared keys."""
    by_id = {g["id"]: g for g in graphs}
    for g in graphs:
        parent_fields = {
            f["name"]
            for f in schemas.get(g.get("state_schema") or "", {}).get("fields", [])
        }
        for n in g["nodes"]:
            sub = by_id.get(n.get("subgraph") or "")
            if n["kind"] != "subgraph" or sub is None:
                continue
            reads, writes = set(), set()
            for inner in sub["nodes"]:
                reads |= set(inner.get("reads", []))
                writes |= set(inner.get("writes", [])) | set(inner.get("mutations", []))
            if parent_fields:
                reads &= parent_fields | {"*all*"}
                writes &= parent_fields | {"*all*"}
            n["reads"], n["writes"] = sorted(reads), sorted(writes)
            n["io_via_subgraph"] = True


class Builder:
    """Collects everything into a JSON-serialisable dict."""

    def __init__(self, root: str, graph: Any, target: str, how: str, max_depth: int = 14) -> None:
        self.an = Analyzer(root, max_depth=max_depth)
        self.root = self.an.root
        self.main = graph
        self.target = target
        self.how = how
        self.modules = project_modules(self.an)
        self.names = Names(self.an, self.modules)
        self.graph_ids: dict[int, str] = {}
        self.graphs: list[dict] = []
        self.schemas: dict[str, dict] = {}
        self._queue: list[tuple[Any, str, str, str | None]] = []

    # ---- ids
    def gid(self, g: Any, hint: str) -> str:
        if id(g) in self.graph_ids:
            return self.graph_ids[id(g)]
        base = hint or self.names.by_id.get(id(g)) or _graph_name(g)
        gid = base
        n = 2
        taken = set(self.graph_ids.values())
        while gid in taken:
            gid = f"{base}#{n}"
            n += 1
        self.graph_ids[id(g)] = gid
        return gid

    def enqueue(self, g: Any, hint: str, kind: str, parent: str | None) -> str:
        known = id(g) in self.graph_ids
        gid = self.gid(g, hint)
        if not known:
            self._queue.append((g, gid, kind, parent))
        return gid

    # ---- run
    def build(self) -> dict:
        self.enqueue(self.main, "main", "main", None)
        self._drain()
        self._orphans()
        lift_subgraph_io(self.graphs, self.schemas)
        tools = self.tools_model()
        entrypoints = self.entrypoints_model()
        model = {
            "meta": self.meta(),
            "graphs": self.graphs,
            "schemas": self.schemas,
            "tools": tools,
            "entrypoints": entrypoints,
            "prompts": self.an.prompt_texts,
            "output_schemas": self.an.output_schemas,
        }
        from langgraph_swagger.audit import audit

        model["audit"] = audit(self, model)
        return model

    def _orphans(self) -> None:
        """Graphs alive in the process but not reachable from the main graph."""
        seen = set(self.graph_ids)
        candidates = dict(self.names.graphs)
        for gid_obj, g in list(self.an.graphs.items()):
            candidates.setdefault(gid_obj, g)
        # src/ layout: the target file is imported as src.pkg.graph and, by the package itself, as
        # pkg.graph: two modules of one file, so every graph in it exists twice
        drawn = {at for key in seen for at in self.names.at.get(key, ())}
        for key, g in candidates.items():
            if key not in seen and not drawn & self.names.at.get(key, set()):
                self.enqueue(g, self.names.by_id.get(key, ""), "orphan", None)
        self._drain()

    def _drain(self) -> None:
        while self._queue:
            g, gid, kind, parent = self._queue.pop(0)
            try:
                self.graphs.append(self.graph_model(g, gid, kind, parent))
            except Exception as exc:
                self.graphs.append(
                    {
                        "id": gid,
                        "kind": kind,
                        "parent": parent,
                        "name": gid,
                        "built_at": None,
                        "nodes": [],
                        "edges": [],
                        "notes": [
                            f"langgraph-swagger failed on this graph:{type(exc).__name__}: {exc}"
                        ],
                    }
                )

    def meta(self) -> dict:
        def version(pkg: str) -> str | None:
            try:
                from importlib.metadata import version as v

                return v(pkg)
            except Exception:
                return None

        sha = None
        try:
            sha = (
                subprocess.run(
                    ["git", "-C", self.root, "rev-parse", "--short", "HEAD"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                ).stdout.strip()
                or None
            )
            dirty = subprocess.run(
                ["git", "-C", self.root, "status", "--porcelain"],
                capture_output=True,
                text=True,
                timeout=5,
            ).stdout.splitlines()
            # what installing or running a project leaves behind is not an edit
            dirty = [x for x in dirty if not re.fullmatch(r"\?\? .*(\.egg-info|__pycache__)/\"?", x)]
            if sha and dirty:
                sha += "+dirty"
        except Exception:
            pass
        return {
            "target": self.target,
            "loaded_via": self.how,
            "root": os.path.basename(self.root),
            "generated_at": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "git": sha,
            "python": sys.version.split()[0],
            "langgraph": version("langgraph"),
            "langchain_core": version("langchain-core"),
            "version": __import__("langgraph_swagger").__version__,
            "source": _ci_source(),
        }

    # ---- graph
    def graph_model(self, g: Any, gid: str, kind: str, parent: str | None) -> dict:
        builder = getattr(g, "builder", None)
        site = getattr(builder, "_lgs_site", None) if builder is not None else None
        model: dict = {
            "id": gid,
            "kind": kind,
            "parent": parent,
            "name": self.names.by_id.get(id(g), _graph_name(g)),
            "built_at": {"file": self.an.rel(site[0]), "line": site[1]} if site else None,
            "nodes": [],
            "edges": [],
            "notes": [],
        }
        if builder is None or not hasattr(builder, "nodes"):
            if self._entrypoint_graph(g, gid, model):
                return model
            model["notes"].append("No StateGraph builder; structure from get_graph() only.")
            return self._fallback_graph(g, model)
        schema = getattr(builder, "state_schema", None)
        model["state_schema"] = self.schema_id(schema)
        for extra in ("input_schema", "output_schema"):
            s = getattr(builder, extra, None)
            if s is not None and s is not schema:
                model[extra] = self.schema_id(s)
        for name, spec in builder.nodes.items():
            model["nodes"].append(self.node_model(gid, name, spec))
        if model["built_at"] is None:
            model["built_at"] = self._infer_built_at(model["nodes"])
        model["edges"] = self.edges_model(builder, model["nodes"])
        self._cross_check(g, model)
        return model

    def _infer_built_at(self, nodes: list[dict]) -> dict | None:
        """Where a graph was built when the recorder was not installed yet.

        Happens in-process when graphs are compiled at import time, before
        ``/agent-docs`` was imported. Pick the ``StateGraph(...)`` call in the
        file that defines most of the graph's node functions.
        """
        import ast
        from collections import Counter

        files = Counter(
            (n.get("func") or {}).get("file") for n in nodes if (n.get("func") or {}).get("file")
        )

        def site_in(rel: str) -> dict | None:
            tree = self.an.module_ast(os.path.join(self.root, rel))
            for node in ast.walk(tree) if tree is not None else ():
                if isinstance(node, ast.Call):
                    f = node.func
                    name = f.id if isinstance(f, ast.Name) else getattr(f, "attr", None)
                    if name == "StateGraph":
                        return {"file": rel, "line": node.lineno, "inferred": True}
            return None

        # 1) the files that define the nodes
        for rel, _count in files.most_common():
            hit = site_in(rel)
            if hit:
                return hit
        # 2) nodes split into a sub-package (agent.py builds, flows/*.py hold nodes):
        #    look in the node files' folder, then up to two parents
        for rel, _count in files.most_common():
            folder = os.path.dirname(rel)
            for _ in range(3):
                full = os.path.join(self.root, folder)
                if os.path.isdir(full):
                    for name in sorted(os.listdir(full)):
                        if name.endswith(".py"):
                            hit = site_in(os.path.join(folder, name))
                            if hit:
                                return hit
                if not folder:
                    break
                folder = os.path.dirname(folder)
        return None

    def _entrypoint_graph(self, g: Any, gid: str, model: dict) -> bool:
        """Functional API: ``@entrypoint`` compiles to one runnable. Draw its function and the ``@task`` functions
        that its code (and the project functions it calls) names."""
        from langgraph_swagger.static import FUNCTIONAL_NOTE

        found = [(name, fn) for name, spec in getattr(g, "nodes", {}).items()
                 for fn, _ in unwrap_callable(getattr(spec, "bound", None)) if self.an.is_project_fn(fn)]  # fmt: skip
        if not found:
            return False
        entry, fn = found[0]
        tasks: dict[str, Any] = {}
        calls: list[tuple[str, str]] = []
        todo, seen = [(fn, entry)], set()
        while todo:
            cur, owner = todo.pop(0)
            at = self.an.function_ast(cur) if cur not in seen else None
            seen.add(cur)
            for c in ast.walk(at[0]) if at else ():
                obj = _resolve_dotted(c.func, getattr(cur, "__globals__", {})) if isinstance(c, ast.Call) else None
                if type(obj).__name__ == "_TaskFunction":
                    pair = next((f for f, _ in unwrap_callable(obj.func)), None)
                    if pair is None:
                        continue
                    name = getattr(pair, "__name__", "task")
                    tasks[name] = obj.func
                    if (owner, name) not in calls:
                        calls.append((owner, name))
                    todo.append((pair, name))
                elif inspect.isfunction(obj) and self.an.is_project_fn(obj):
                    todo.append((obj, owner))
        for name, target in {entry: fn, **tasks}.items():
            node = self.node_model(gid, name, target)
            node["events"] = [e for e in node["events"] if not any(c.split(" (")[0] in tasks for c in e["chain"])]
            model["nodes"].append(node)
        model["edges"] = [{"source": START, "target": entry, "kind": "normal"}]
        model["edges"] += [{"source": a, "target": t, "kind": "conditional", "label": "@task", "conds": []} for a, t in calls]
        model["edges"].append({"source": entry, "target": END, "kind": "normal"})
        model["built_at"] = {k: model["nodes"][0]["func"][k] for k in ("file", "line")} if model["nodes"][0].get("func") else None
        model["notes"].append(FUNCTIONAL_NOTE)
        return True

    def _fallback_graph(self, g: Any, model: dict) -> dict:
        try:
            dg = g.get_graph()
        except Exception as exc:
            model["notes"].append(f"get_graph() failed: {exc}")
            return model
        for nid in dg.nodes:
            if nid not in (START, END):
                model["nodes"].append(
                    {
                        "id": nid,
                        "name": nid,
                        "kind": "opaque",
                        "reads": [],
                        "writes": [],
                        "events": [],
                        "unresolved": [],
                    }
                )
        for e in dg.edges:
            model["edges"].append(
                {
                    "source": e.source,
                    "target": e.target,
                    "kind": "conditional" if e.conditional else "normal",
                    "label": e.data or "",
                }
            )
        return model

    def _cross_check(self, g: Any, model: dict) -> None:
        try:
            dg = g.get_graph()
            names = {n for n in dg.nodes if n not in (START, END)}
            mine = {n["name"] for n in model["nodes"]}
            if not mine <= names | {n for n in names if ":" in n}:
                missing = sorted(mine - names)
                if missing:
                    model["notes"].append(f"get_graph() lacks nodes: {missing}")
            model["crosscheck"] = {
                "get_graph_nodes": len(names),
                "swagger_nodes": len(mine),
                "get_graph_edges": len(dg.edges),
            }
        except Exception as exc:
            model["notes"].append(f"get_graph() cross-check failed: {exc}")

    def schema_id(self, schema: Any) -> str | None:
        if schema is None:
            return None
        sid = f"{getattr(schema, '__module__', '')}.{getattr(schema, '__qualname__', schema)}"
        if sid not in self.schemas:
            at = self.an.class_ast(schema)
            file, line = self.an.class_site(schema) or (None, None)
            self.schemas[sid] = {
                "id": sid,
                "name": getattr(schema, "__name__", sid),
                "file": file,
                "line": line,
                "doc": ((ast.get_docstring(at[0]) if at else "") or "").split("\n\n")[0],
                "fields": schema_fields(schema, self.an),
            }
        return sid

    # ---- node
    def node_model(self, gid: str, name: str, spec: Any) -> dict:
        runnable = getattr(spec, "runnable", spec)
        node: dict = {
            "id": name,
            "name": name,
            "kind": "function",
            "reads": [],
            "writes": [],
            "writes_partial": False,
            "mutations": [],
            "events": [],
            "unresolved": [],
            "prompts": [],
            "func": None,
        }
        meta = {}
        for attr in ("retry_policy", "cache_policy", "defer", "metadata"):
            val = getattr(spec, attr, None)
            if val:
                meta[attr] = short(repr(val), 120)
        declared = getattr(spec, "ends", None)
        if declared:
            meta["declared_destinations"] = list(declared)
        node["meta"] = meta
        if is_pregel(runnable):
            node["kind"] = "subgraph"
            node["subgraph"] = self.enqueue(runnable, f"{gid}/{name}", "subgraph", gid)
            return node
        tools_by_name = getattr(runnable, "tools_by_name", None)
        if isinstance(tools_by_name, dict):
            node["kind"] = "tools"
            if any(getattr(runnable, k, None) for k in ("_wrap_tool_call", "_awrap_tool_call")) or not type(runnable).__module__.startswith(("langgraph.", "langchain")):
                node["wraps"] = True  # code around each tool run: it can change the arguments
            for tname, tool in tools_by_name.items():
                self.an.tools[id(tool)] = tool
                node["events"].append(
                    {
                        "kind": "tool",
                        "label": f"{tname} (ToolNode)",
                        "file": None,
                        "line": None,
                        "chain": [],
                        "extra": {"tool": tname},
                    }
                )
            return node
        pairs = [(fn, slf) for fn, slf in unwrap_callable(runnable) if self.an.is_project_fn(fn)]
        if not pairs:
            node["kind"] = "opaque"
            # create_agent / create_react_agent: the library's own node function holds the model
            held = [c.cell_contents for f, _ in unwrap_callable(runnable) for c in getattr(f, "__closure__", None) or ()
                    if _cell_full(c) and is_llm(c.cell_contents)]  # fmt: skip
            if held:
                made = llm_model_name(held[0])
                node["events"].append({"kind": "llm", "label": "llm.invoke", "file": None, "line": None, "chain": [],
                                       "extra": {"method": "invoke", **({"model": made} if made else {})}})  # fmt: skip
                return node
            node["unresolved"].append(
                {
                    "file": None,
                    "line": None,
                    "what": f"node runnable {type(runnable).__name__}",
                    "reason": "not a project function",
                }
            )
            return node
        fn, slf = pairs[0]
        node["func"] = self.an.describe_fn(fn)
        if slf is not None and (at := self.an.class_site(type(slf))):
            node["func"]["cls"] = list(at)  # the class of the object, where the method can come from a base class
        result = self.an.analyze(fn, slf, self._state_binding(fn, slf))
        self._fill_from_result(node, result, gid)
        return node

    def _state_binding(self, fn: Any, slf: Any) -> dict:
        located = self.an.function_ast(fn)
        if located is None:
            return {}
        args = located[0].args
        names = [a.arg for a in args.posonlyargs + args.args]
        if slf is not None and names:
            names = names[1:]
        return {names[0]: [StateRef()]} if names else {}

    def _fill_from_result(self, node: dict, result: Any, gid: str) -> None:
        facts = result.facts
        node["reads"] = sorted(facts.reads)
        node["read_sites"] = {k: sorted(v) for k, v in facts.reads.items()}
        node["mutations"] = sorted(facts.mutations)
        node["mutation_sites"] = {k: sorted(v) for k, v in facts.mutations.items()}
        writes: set[str] = set()
        partial = False
        gotos: list[str] = []
        sites: dict[str, set] = {}
        for atom in result.ret:
            d = atom.update if isinstance(atom, CommandVal) else atom
            for k, at in d.sites if isinstance(d, DictKeys) else ():
                sites.setdefault(k, set()).add(at)
            if isinstance(atom, DictKeys):
                writes |= set(atom.keys)
                partial |= atom.partial
            elif isinstance(atom, CommandVal):
                gotos.extend(atom.goto)
                if atom.update is not None:
                    writes |= set(atom.update.keys)
                    partial |= atom.update.partial
            elif isinstance(atom, Const) and atom.value is None:
                continue
            elif isinstance(atom, StateRef) and atom.field is None:
                # ``return state`` after in-place edits: the edited fields are the writes
                node["returns_state"] = True
                writes |= set(facts.mutations)
                for k, v in facts.mutations.items():
                    sites.setdefault(k, set()).update(v)
            elif isinstance(atom, Obj) and isinstance(atom.value, dict):
                writes |= {str(k) for k in atom.value}
            else:
                partial = True
        node["writes"] = sorted(writes)
        node["write_sites"] = {k: sorted(v) for k, v in sites.items()}
        node["writes_partial"] = partial
        node["gotos"] = sorted(set(gotos))
        node["events"] = [self._event_json(e, gid) for e in facts.events if e.kind != "env"]
        # env reads on the node's call path: a list of their own, not events (Versions stays quiet)
        env: dict[str, dict] = {}
        for e in facts.events:
            if e.kind == "env":
                x = env.setdefault(e.label, {"name": e.label, "file": e.file, "line": e.line, "chain": list(e.chain),
                                             "default": bool(e.extra.get("has_default")), "dynamic": not e.extra.get("name")})  # fmt: skip
                x["default"] = x["default"] or bool(e.extra.get("has_default"))
        node["env"] = sorted(env.values(), key=lambda x: x["name"])
        node["unresolved"] = facts.unresolved
        node["prompts"] = sorted(facts.prompts)

    def _event_json(self, e: Any, gid: str) -> dict:
        extra = dict(e.extra)
        if e.kind == "subgraph" and "graph_id" in extra:
            g = self.an.graphs.get(extra.pop("graph_id"))
            if g is not None:
                extra["graph"] = self.enqueue(g, self.names.by_id.get(id(g), ""), "hidden", gid)
        return {
            "kind": e.kind,
            "label": e.label,
            "file": e.file,
            "line": e.line,
            "chain": list(e.chain),
            "extra": extra,
        }

    # ---- edges
    def edges_model(self, builder: Any, nodes: list[dict]) -> list[dict]:
        edges: list[dict] = []
        for src, dst in sorted(getattr(builder, "edges", set())):
            edges.append({"source": src, "target": dst, "kind": "normal"})
        for starts, dst in sorted(getattr(builder, "waiting_edges", set()), key=repr):
            for src in starts:
                edges.append(
                    {
                        "source": src,
                        "target": dst,
                        "kind": "join",
                        "label": f"waits for {', '.join(starts)}",
                    }
                )
        branches = getattr(builder, "branches", {}) or {}
        for src, specs in branches.items():
            for bname, bspec in specs.items():
                edges.extend(self._branch_edges(src, bname, bspec))
        known_nodes = {n["name"] for n in nodes} | {END}
        for n in nodes:
            for goto in n.get("gotos", []):
                if goto in known_nodes:
                    edges.append(
                        {
                            "source": n["name"],
                            "target": goto,
                            "kind": "command",
                            "label": "Command(goto)",
                        }
                    )
            for dest in n.get("meta", {}).get("declared_destinations", []):
                if not any(e["source"] == n["name"] and e["target"] == dest for e in edges):
                    edges.append(
                        {
                            "source": n["name"],
                            "target": dest,
                            "kind": "command",
                            "label": "declared destination",
                        }
                    )
        return edges

    def _branch_edges(self, src: str, bname: str, bspec: Any) -> list[dict]:
        path = getattr(bspec, "path", None)
        pairs = [(fn, s) for fn, s in unwrap_callable(path) if self.an.is_project_fn(fn)]
        conds: list[dict] = []
        branch: dict = {"name": bname}
        if pairs:
            fn, slf = pairs[0]
            branch["func"] = self.an.describe_fn(fn)
            conds = branch_conditions(self.an, fn, slf)
            res = self.an.analyze(fn, slf, self._state_binding(fn, slf))
            branch["reads"] = sorted(res.facts.reads)
            branch["read_sites"] = {k: sorted(v) for k, v in res.facts.reads.items()}
            branch["events"] = [self._event_json(e, "") for e in res.facts.events if e.kind != "env"]
        ends = getattr(bspec, "ends", None)
        mapping = dict(ends) if ends else {}
        targets: dict[str, list[dict]] = {}
        for c in conds:
            # `return route` where route comes from a state field: the branch can go
            # to any mapped destination, chosen by an earlier node's write.
            if c.get("from_state") and mapping:
                for key, dest in mapping.items():
                    if key in c["targets"]:
                        continue
                    targets.setdefault(dest, []).append(
                        {**c, "conds": c["conds"] + [f"{' / '.join(c['from_state'])} == {key!r}"]}
                    )
                for t in c["targets"]:
                    targets.setdefault(mapping.get(t, t), []).append(c)
                continue
            known = [t for t in c["targets"] if not mapping or t in mapping]
            for t in known or ["?"]:
                dest = mapping.get(t, t) if mapping else t
                targets.setdefault(dest, []).append(c)
        if mapping:
            for key, dest in mapping.items():
                targets.setdefault(dest, [])
        edges = []
        for dest, cs in targets.items():
            if dest == "?":
                edges.append(
                    {
                        "source": src,
                        "target": "?",
                        "kind": "conditional",
                        "label": "unresolved return",
                        "conds": cs,
                        "branch": branch,
                    }
                )
                continue
            keys = [k for k, v in mapping.items() if v == dest] if mapping else [dest]
            edges.append(
                {
                    "source": src,
                    "target": dest,
                    "kind": "conditional",
                    "label": ", ".join(k if k != END else "END" for k in keys),
                    "conds": cs,
                    "branch": branch,
                    "unreachable_by_code": bool(mapping) and not cs and bool(conds),
                }
            )
        return edges

    # ---- tools
    def tools_model(self) -> list[dict]:
        pool: dict[int, Any] = {}
        pool.update(self.names.tools)
        pool.update(self.an.tools)
        bound: dict[str, set] = {}
        called: dict[str, set] = {}
        for g in self.graphs:
            for n in g["nodes"]:
                for e in n["events"]:
                    where = f"{g['id']} › {n['name']}"
                    for t in e["extra"].get("tools", []):
                        bound.setdefault(t, set()).add(where)
                    if e["kind"] == "tool":
                        called.setdefault(e["extra"].get("tool", "?"), set()).add(where)
        out = []
        seen_names: set[str] = set()
        for tool in pool.values():
            name = getattr(tool, "name", "?")
            if name in seen_names:
                continue
            seen_names.add(name)
            fn_pairs = [(f, s) for f, s in _tool_functions(tool) if self.an.is_project_fn(f)]
            endpoints, llm_calls, func = [], [], None
            for f, s in fn_pairs[:1]:
                func = self.an.describe_fn(f)
                res = self.an.analyze(f, s, {})
                for e in res.facts.events:
                    if e.kind == "http":
                        endpoints.append(e.label)
                    elif e.kind in ("llm", "embedding", "decision"):
                        llm_calls.append(f"{e.label} ({e.file}:{e.line})")
            try:
                args = tool_args(tool, fn_pairs[0][0] if fn_pairs else None)
            except Exception:
                args = {}
            out.append(
                {
                    "name": name,
                    # full text: it is what the model sees when the tool is bound
                    "description": getattr(tool, "description", "") or "",
                    "args": args,
                    "defined_as": self.names.by_id.get(id(tool)),
                    "func": func,
                    "endpoints": sorted(set(endpoints)),
                    "llm_calls": llm_calls,
                    "bound_by": sorted(bound.get(name, [])),
                    "called_by": sorted(called.get(name, [])),
                    "return_direct": bool(getattr(tool, "return_direct", False)),
                }
            )
        for name in sorted(set(bound) - seen_names):
            out.append(
                {
                    "name": name,
                    "description": "(not a BaseTool object we could resolve)",
                    "args": {},
                    "defined_as": None,
                    "func": None,
                    "endpoints": [],
                    "llm_calls": [],
                    "bound_by": sorted(bound[name]),
                    "called_by": sorted(called.get(name, [])),
                    "return_direct": False,
                }
            )
        return sorted(out, key=lambda t: t["name"])

    # ---- HTTP entry points
    def entrypoints_model(self) -> list[dict]:
        out = []
        main_schema = getattr(getattr(self.main, "builder", None), "state_schema", None)
        schema_name = getattr(main_schema, "__name__", None)
        for mod in self.modules:
            path = getattr(mod, "__file__", "")
            tree = self.an.module_ast(path)
            if tree is None:
                continue
            for node in tree.body:
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                routes = []
                for dec in node.decorator_list:
                    call = dec if isinstance(dec, ast.Call) else None
                    f = call.func if call else dec
                    if isinstance(f, ast.Attribute) and f.attr in ROUTE_DECORATORS:
                        route = ast.unparse(call.args[0]) if call and call.args else ""
                        routes.append(f"{f.attr.upper()} {route.strip(chr(39) + chr(34))}")
                if not routes:
                    continue
                fn = getattr(mod, node.name, None)
                fn = inspect.unwrap(fn) if callable(fn) else None
                graph_calls, state_inputs = [], {}
                for sub in ast.walk(node):
                    if (
                        isinstance(sub, ast.Call)
                        and isinstance(sub.func, ast.Attribute)
                        and sub.func.attr
                        in ("astream", "ainvoke", "invoke", "stream", "astream_events")
                        and "graph" in ast.unparse(sub.func.value).lower()
                    ):
                        kw = {k.arg: ast.unparse(k.value) for k in sub.keywords if k.arg}
                        graph_calls.append(
                            {
                                "line": sub.lineno,
                                "call": short(ast.unparse(sub.func), 80),
                                "kwargs": kw,
                            }
                        )
                    if (
                        schema_name
                        and isinstance(sub, ast.Call)
                        and isinstance(sub.func, ast.Name)
                        and sub.func.id == schema_name
                    ):
                        for k in sub.keywords:
                            if k.arg:
                                state_inputs.setdefault(k.arg, []).append((self.an.rel(path), k.lineno))
                events = []
                if fn is not None and self.an.is_project_fn(fn):
                    res = self.an.analyze(fn, None, {})
                    events = [
                        self._event_json(e, "")
                        for e in res.facts.events
                        if e.kind in ("subgraph", "llm", "http")
                    ]
                out.append(
                    {
                        "routes": routes,
                        "function": node.name,
                        "file": self.an.rel(path),
                        "line": node.lineno,
                        "doc": (ast.get_docstring(node) or "").split("\n\n")[0],
                        "invokes_graph": bool(graph_calls)
                        or any(e["kind"] == "subgraph" for e in events),
                        "graph_calls": graph_calls,
                        "state_inputs": sorted(state_inputs),
                        "input_sites": state_inputs,
                        "events": events[:40],
                    }
                )
        try:  # full paths, token, headers and request values (FastAPI); never breaks the map
            from langgraph_swagger import api_request

            out = api_request.build(self.root, tuple(getattr(self, "exclude", ()) or ()), self.graphs, self.schemas, out, self.modules)
        except Exception as exc:
            print(f"lgs: API request info skipped ({type(exc).__name__}: {exc})", file=sys.stderr)
        return sorted(out, key=lambda e: (not e["invokes_graph"], e["file"], e["line"]))


# ---- tool arguments: type, required/default, description from schema, Annotated or docstring
_DOC_HEAD = re.compile(r"^\s*(Args|Arguments|Parameters|Params|Keyword Args)\s*:?\s*$", re.I)


def doc_args(doc: str | None) -> dict[str, str]:
    """Per-argument text from a docstring: Google (``Args:``), NumPy (``Parameters`` + dashes)
    and reST (``:param x:``) styles."""
    if not doc:
        return {}
    import inspect as _inspect

    lines = _inspect.cleandoc(doc).splitlines()
    out: dict[str, str] = {}
    for ln in lines:  # reST
        m = re.match(r"\s*:param\s+(?:[\w\[\], |.]+\s+)?(\w+)\s*:\s*(.*)", ln)
        if m:
            out[m.group(1)] = m.group(2).strip()
    i = 0
    while i < len(lines):
        if not _DOC_HEAD.match(lines[i]):
            i += 1
            continue
        i += 1
        numpy = i < len(lines) and re.match(r"^\s*-{3,}\s*$", lines[i])
        if numpy:
            i += 1
        base = None
        cur = None
        while i < len(lines):
            ln = lines[i]
            if not ln.strip():
                i += 1
                if numpy:
                    continue
                cur = None
                continue
            ind = len(ln) - len(ln.lstrip())
            if base is None:
                base = ind
            if ind < base or (ind == base and re.match(r"^\s*\w[\w ]*:?\s*$", ln) and i + 1 < len(lines) and re.match(r"^\s*-{3,}", lines[i + 1])):
                break
            if ind == base:
                m = re.match(r"\s*\*{0,2}(\w+)\s*(?:\(([^)]*)\))?\s*:\s*(.*)$", ln)
                if not m:
                    break
                cur = m.group(1)
                out.setdefault(cur, "")
                if m.group(3) and not numpy:
                    out[cur] = m.group(3).strip()
            elif cur:
                out[cur] = (out[cur] + " " + ln.strip()).strip()
            i += 1
    return {k: v for k, v in out.items() if v}


def tool_args(tool: Any, fn: Any = None) -> dict:
    schema = {}
    try:
        schema = tool.args_schema.model_json_schema() if hasattr(tool.args_schema, "model_json_schema") else {}
    except Exception:
        schema = {}
    required = set(schema.get("required") or [])
    visible = None
    try:
        visible = set((tool.tool_call_schema.model_json_schema().get("properties") or {}).keys())
    except Exception:
        pass
    docs = doc_args(getattr(fn, "__doc__", None) or getattr(getattr(tool, "func", None) or getattr(tool, "coroutine", None), "__doc__", None))
    hints = {}
    try:
        import typing

        hints = typing.get_type_hints(fn, include_extras=True) if fn else {}
    except Exception:
        hints = {}
    out = {}
    for k, v in (tool.args or {}).items():
        a = {kk: vv for kk, vv in v.items() if kk in ("type", "description", "default", "enum")}
        if "type" not in a and v.get("anyOf"):
            a["type"] = " | ".join(str(x.get("type", "?")) for x in v["anyOf"])
            if isinstance(v.get("anyOf")[0].get("items"), dict):
                a["type"] = a["type"].replace("array", f"array[{v['anyOf'][0]['items'].get('type', '?')}]", 1)
        a["required"] = k in required
        f = (getattr(getattr(tool, "args_schema", None), "model_fields", None) or {}).get(k)
        if f is not None and not a["required"] and "default" not in a:
            made = getattr(f, "default_factory", None)
            if made is not None:
                a.update(default=made(), runtime=False) if made in (list, dict, str) else a.update(runtime=True)
        meta = getattr(hints.get(k), "__metadata__", ())
        ann = next((m for m in meta if isinstance(m, str)), None)
        if not a.get("description"):
            desc = ann or docs.get(k)
            if desc:
                a["description"] = desc
                a["description_from"] = "Annotated" if ann else "docstring"
        if visible is not None and k not in visible or any("Injected" in type(m).__name__ or "Injected" in str(m) for m in meta):
            a["injected"] = True
        out[k] = a
    return out



def _demo_sites() -> None:
    """Where fields are declared: inheritance (TypedDict, dataclass) and one class name in two modules."""
    import tempfile

    head = "import typing; from dataclasses import dataclass\n"
    files = {
        "lgs_demo_a": head + "class S(typing.TypedDict):\n    a: int\n@dataclass\nclass D:\n    q: str = ''\n",
        "lgs_demo_b": head + "import lgs_demo_a\nclass S(lgs_demo_a.S):\n    b: int\n@dataclass\nclass D(lgs_demo_a.D):\n    r: str = ''\n"
                      "T = typing.TypedDict('T', {'z': int})\n",
    }  # fmt: skip
    with tempfile.TemporaryDirectory() as d:
        for name, text in files.items():
            with open(os.path.join(d, name + ".py"), "w") as fh:
                fh.write(text)
        sys.path.insert(0, d)
        a, b = importlib.import_module("lgs_demo_a"), importlib.import_module("lgs_demo_b")
        an = Analyzer(d)
        got = {c: {f["name"]: (f["owner"], f["site"]) for f in schema_fields(c, an)} for c in (a.S, b.S, b.D, b.T)}
        assert got[a.S] == {"a": ("S", ("lgs_demo_a.py", 3))}, got
        assert got[b.S] == {"a": ("S", ("lgs_demo_a.py", 3)), "b": ("S", ("lgs_demo_b.py", 4))}, got
        assert got[b.D] == {"q": ("D", ("lgs_demo_a.py", 6)), "r": ("D", ("lgs_demo_b.py", 7))}, got
        assert got[b.T] == {"z": ("T", None)}, got  # no class statement: no position
        assert (an.class_site(a.S), an.class_site(b.S)) == (("lgs_demo_a.py", 2), ("lgs_demo_b.py", 3))


def _demo_templates() -> None:
    """The shape of LangChain's own templates: a src/ layout whose package imports the target file again, models
    from a factory function, a model picked per run, and a router that returns a list of Send."""
    import subprocess
    import tempfile

    files = {
        "src/tpl_agent/__init__.py": "from tpl_agent.graph import graph\n",
        "src/tpl_agent/utils.py": """
            from langchain_core.language_models import BaseChatModel
            def init_chat_model(name=None, **kw):
                return _ConfigurableModel()
            class _ConfigurableModel:
                _default_config = {}
                def bind_tools(self, tools): return self
            def load_chat_model(name: str) -> BaseChatModel:
                return CACHE[name]
            CACHE = {}
            """,
        "src/tpl_agent/graph.py": """
            from typing import TypedDict
            from langgraph.graph import START, StateGraph
            from langgraph.types import Send
            from tpl_agent.utils import init_chat_model, load_chat_model
            picked = init_chat_model()
            class S(TypedDict):
                q: str
            async def call_model(state: S):
                model = load_chat_model("x").bind_tools([])
                await model.ainvoke(state["q"])
                await init_chat_model("y").ainvoke(state["q"])
                await picked.with_config({}).ainvoke(state["q"])
                return {"q": ""}
            def work(state: S):
                return {"q": ""}
            def fan_out(state: S):
                if not state["q"]:
                    return "work"
                return [Send("work", {"q": c}) for c in state["q"]]
            b = StateGraph(S)
            b.add_node("call_model", call_model)
            b.add_node("work", work)
            b.add_edge(START, "call_model")
            b.add_conditional_edges("call_model", fan_out)
            graph = b.compile()
            """,
        "flow.py": """
            from langgraph.func import entrypoint, task
            from src.tpl_agent.utils import init_chat_model
            @task
            def think(q): return init_chat_model("x").invoke(q)
            @task
            async def act(q): return 1
            def step(q): return act(q)
            @entrypoint()
            async def flow(q):
                await think(q)
                return await step(q)
            """,
    }
    import textwrap

    with tempfile.TemporaryDirectory() as d:
        for name, text in files.items():
            os.makedirs(os.path.dirname(os.path.join(d, name)), exist_ok=True)
            with open(os.path.join(d, name), "w", encoding="utf-8") as fh:
                fh.write(textwrap.dedent(text))
        # a fresh process: this one has langgraph's builders and the demo modules loaded already
        code = ("import json, sys; from langgraph_swagger.model import Builder, load_target; r = sys.argv[1]; "
                "g, how = load_target(sys.argv[2], r); "
                "print(json.dumps(Builder(r, g, 't', how).build()['graphs']))")  # fmt: skip
        env = {**os.environ, "PYTHONPATH": os.path.dirname(os.path.dirname(os.path.abspath(__file__)))}
        import json

        def draw(target: str) -> list[dict]:
            r = subprocess.run([sys.executable, "-c", code, d, target], capture_output=True, text=True, env=env)
            assert r.returncode == 0, r.stderr
            return json.loads(r.stdout)

        graphs, flow = draw("src.tpl_agent.graph:graph"), draw("flow:flow")[0]
    kinds = {n["name"]: [e["kind"] for e in n["events"]] for n in flow["nodes"]}
    assert kinds == {"flow": [], "think": ["llm"], "act": []}, kinds  # the Functional API: entrypoint and its tasks
    assert {(e["source"], e["target"]) for e in flow["edges"]} == {
        (START, "flow"), ("flow", "think"), ("flow", "act"), ("flow", END)}, flow["edges"]  # fmt: skip
    assert len(graphs) == 1, [g["id"] for g in graphs]  # not a second time as an orphan
    node = next(n for n in graphs[0]["nodes"] if n["name"] == "call_model")
    assert [e["kind"] for e in node["events"]] == ["llm"] * 3, node["events"]
    out = {(e["target"], e["kind"]) for e in graphs[0]["edges"] if e["source"] == "call_model"}
    assert out == {("work", "conditional")}, out  # and no "?" for the list of Send


if __name__ == "__main__":  # self-check: python -m langgraph_swagger.model
    g = doc_args("X.\n\n    Args:\n        q: the question.\n        opts: up to five\n            choices.\n\n    Returns:\n        str\n")
    assert g == {"q": "the question.", "opts": "up to five choices."}, g
    assert doc_args("X\n\nParameters\n----------\na : int\n    first\n") == {"a": "first"}
    assert doc_args(":param a: alpha\n:param str b: beta") == {"a": "alpha", "b": "beta"}
    _demo_sites()
    _demo_templates()
    print("ok")
