"""Static (AST-only) map, used when importing the target fails.

Reads source text only: ``StateGraph(...)`` builders, ``add_node`` / ``add_edge`` /
``add_conditional_edges`` / ``set_entry_point`` calls, the node functions they name,
and what those functions read from and return into the state. Nothing is imported,
so LLM/tool call tracing, values computed at runtime and anything built dynamically
are missing; the page says so with a banner.
"""

from __future__ import annotations

import ast
import os
import sys

from langgraph_swagger.analyzer import MUTATORS
from langgraph_swagger.audit import iter_source_files

START, END = "__start__", "__end__"
EDGE_CALLS = {
    "add_node",
    "add_edge",
    "add_conditional_edges",
    "set_entry_point",
    "set_finish_point",
    "add_sequence",
}
DICT_METHODS = {"get", "keys", "values", "items", "copy", "update", "setdefault", "pop"}


class Project:
    """Parsed files, by module name, plus tiny name resolution across imports."""

    def __init__(self, root: str, exclude: tuple[str, ...] = ()) -> None:
        self.root = os.path.realpath(root)
        self.files: dict[str, str] = {}  # module -> path
        self.built: list[dict] | None = None  # find_builders
        self._rels: dict[str, str] = {}  # module -> path from the root
        self.trees: dict[str, ast.Module] = {}
        self._imp: dict[str, dict[str, tuple[str, str | None]]] = {}
        self.outputs: dict[str, dict] = {}  # LLM output class -> {fields, file, line}, as the live analyzer notes them
        for path in iter_source_files(self.root, exclude):
            rel = os.path.relpath(path, self.root)[:-3].replace(os.sep, ".")
            mod = rel.removesuffix(".__init__")
            mod = mod.removeprefix("src.")  # src/ layout: imported without the prefix
            try:
                with open(path, encoding="utf-8") as fh:
                    self.trees[mod] = ast.parse(fh.read())
                self.files[mod] = path
            except (OSError, SyntaxError, UnicodeDecodeError, ValueError):
                continue

    def methods(self) -> dict[str, list[tuple[str, ast.AST]]]:
        """method name -> [(module, def)] over every class in the project (cached)."""
        if not hasattr(self, "_methods"):
            self._methods: dict[str, list[tuple[str, ast.AST]]] = {}
            for mod, tree in self.trees.items():
                for cls in ast.walk(tree):
                    if isinstance(cls, ast.ClassDef):
                        for st in cls.body:
                            if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef)):
                                self._methods.setdefault(st.name, []).append((mod, st))
        return self._methods

    def rel(self, mod: str) -> str:
        if mod not in self._rels:
            self._rels[mod] = os.path.relpath(self.files[mod], self.root).replace(os.sep, "/")
        return self._rels[mod]

    def _imports(self, mod: str) -> dict[str, tuple[str, str | None]]:
        """local name -> (module, attr or None for ``import x``)."""
        if mod in self._imp:
            return self._imp[mod]
        out = self._imp[mod] = {}
        pkg = mod if self.files.get(mod, "").endswith("__init__.py") else mod.rpartition(".")[0]
        for st in ast.walk(self.trees[mod]):
            if isinstance(st, ast.ImportFrom):
                base = st.module or ""
                if st.level:
                    parts = pkg.split(".") if pkg else []
                    parts = parts[: len(parts) - (st.level - 1)] if st.level > 1 else parts
                    base = ".".join([*parts, base] if base else parts)
                for a in st.names:
                    out[a.asname or a.name] = (base, a.name)
            elif isinstance(st, ast.Import):
                for a in st.names:
                    out[a.asname or a.name.split(".")[0]] = (
                        a.name if a.asname else a.name.split(".")[0],
                        None,
                    )
        return out

    def lookup(self, mod: str, name: str, depth: int = 0) -> tuple[str, ast.AST] | None:
        """Top-level def/class/assignment ``name`` as seen from ``mod``."""
        if mod not in self.trees or depth > 4:
            return None
        for st in self.trees[mod].body:
            if (
                isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                and st.name == name
            ):
                return mod, st
            if isinstance(st, (ast.Assign, ast.AnnAssign)):
                targets = st.targets if isinstance(st, ast.Assign) else [st.target]
                if any(isinstance(t, ast.Name) and t.id == name for t in targets) and st.value:
                    return mod, st
        src = self._imports(mod).get(name)
        if src and src[1]:
            if f"{src[0]}.{src[1]}" in self.trees:  # from pkg import submodule
                return None
            return self.lookup(src[0], src[1], depth + 1)
        return None

    def resolve(self, mod: str, expr: ast.AST) -> tuple[str, ast.AST] | None:
        """``fn`` / ``module.fn`` / ``Class.attr`` -> its definition."""
        if isinstance(expr, ast.Name):
            return self.lookup(mod, expr.id)
        if isinstance(expr, ast.Attribute) and isinstance(expr.value, ast.Name):
            src = self._imports(mod).get(expr.value.id)
            if src:
                target_mod = f"{src[0]}.{src[1]}" if src[1] else src[0]
                if target_mod in self.trees:
                    return self.lookup(target_mod, expr.attr)
            owner = self.resolve(mod, expr.value)
            if owner and isinstance(owner[1], ast.ClassDef):
                for st in owner[1].body:
                    if (
                        isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef))
                        and st.name == expr.attr
                    ):
                        return owner[0], st
                    if isinstance(st, (ast.Assign, ast.AnnAssign)):
                        targets = st.targets if isinstance(st, ast.Assign) else [st.target]
                        if any(isinstance(t, ast.Name) and t.id == expr.attr for t in targets):
                            return owner[0], st
        return None

    def const(self, mod: str, expr: ast.AST | None) -> str | None:
        """String a node/edge name expression stands for (``"x"``, ``NAME``, ``Nodes.X``)."""
        if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
            return expr.value
        if isinstance(expr, ast.Name) and expr.id in ("START", "END"):
            return START if expr.id == "START" else END
        hit = self.resolve(mod, expr) if expr is not None else None
        if hit and isinstance(hit[1], (ast.Assign, ast.AnnAssign)):
            val = hit[1].value
            if isinstance(val, ast.Constant) and isinstance(val.value, str):
                return val.value
        return None


def _scope_of(tree: ast.Module) -> dict[int, ast.AST]:
    """id(node) -> innermost enclosing function (or the module)."""
    out: dict[int, ast.AST] = {}

    def walk(node: ast.AST, scope: ast.AST) -> None:
        for child in ast.iter_child_nodes(node):
            out[id(child)] = scope
            walk(
                child,
                child if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) else scope,
            )

    walk(tree, tree)
    return out


def _is_call(node: ast.AST, name: str) -> bool:
    if not isinstance(node, ast.Call):
        return False
    f = node.func
    return (isinstance(f, ast.Name) and f.id == name) or (
        isinstance(f, ast.Attribute) and f.attr == name
    )


def _arg(call: ast.Call, i: int, kw: str) -> ast.AST | None:
    if len(call.args) > i:
        return call.args[i]
    return next((k.value for k in call.keywords if k.arg == kw), None)


def _func_info(p: Project, mod: str, fn: ast.AST) -> dict:
    doc = (
        ast.get_docstring(fn) or ""
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))
        else ""
    )
    return {
        "qualname": getattr(fn, "name", "<lambda>"),
        "module": mod,
        "file": p.rel(mod),
        "line": fn.lineno,
        "doc": doc.split("\n\n")[0].strip(),
        "doc_full": doc.strip(),
        "sig": _ast_sig(fn),
        "project": True,
    }


def _ast_sig(fn: ast.AST) -> dict | None:
    args = getattr(fn, "args", None)
    if args is None:
        return None
    def t(a: ast.AST | None) -> str | None:
        if a is None:
            return None
        return a.value if isinstance(a, ast.Constant) and isinstance(a.value, str) else ast.unparse(a)

    every = args.posonlyargs + args.args + ([args.vararg] if args.vararg else []) + args.kwonlyargs + ([args.kwarg] if args.kwarg else [])
    params = [{"name": a.arg, "type": t(a.annotation)} for a in every if a.arg not in ("self", "cls")]
    return {"params": params, "returns": t(getattr(fn, "returns", None))}


def _state_param(fn: ast.AST) -> str | None:
    args = getattr(fn, "args", None)
    if args is None:
        return None
    names = [a.arg for a in args.posonlyargs + args.args]
    if names and names[0] in ("self", "cls"):
        names = names[1:]
    return names[0] if names else None


def _dict_keys(p: Project, mod: str, d: ast.AST) -> tuple[set[str], bool]:
    if isinstance(d, ast.Dict):
        keys = {p.const(mod, k) for k in d.keys if k is not None}
        partial = None in keys or any(k is None for k in d.keys)
        return {k for k in keys if k}, partial
    if _is_call(d, "dict"):
        return {k.arg for k in d.keywords if k.arg}, any(k.arg is None for k in d.keywords) or bool(
            d.args
        )
    return set(), True


def _key_lines(p: Project, mod: str, d: ast.AST) -> list[tuple[str, int]]:
    if isinstance(d, ast.Dict):
        return [(p.const(mod, k), k.lineno) for k in d.keys if k is not None]
    return [(k.arg, k.lineno) for k in d.keywords if k.arg] if _is_call(d, "dict") else []


def node_io(p: Project, mod: str, fn: ast.AST, state: str | None = None) -> dict:
    """reads / writes / mutations / gotos of one node function, from its own body (``state``: its name there)."""
    state = state or _state_param(fn)
    reads: dict[str, list[int]] = {}
    mutations: dict[str, list[int]] = {}
    writes: set[str] = set()
    gotos: set[str] = set()
    partial = False
    local_dicts: dict[str, set[str]] = {}
    local_lines: dict[str, list] = {}  # the same dicts: (key, line it is set on)
    lines: list[tuple[str, int]] = []
    body = fn.body if isinstance(fn.body, list) else [fn.body]
    nodes = [n for st in body for n in ast.walk(st)]
    for n in nodes:  # dicts built up in a local before being returned
        if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
            keys, _ = _dict_keys(p, mod, n.value)
            if isinstance(n.value, ast.Dict) or _is_call(n.value, "dict"):
                local_dicts.setdefault(n.targets[0].id, set()).update(keys)
                local_lines.setdefault(n.targets[0].id, []).extend(_key_lines(p, mod, n.value))
        if (
            isinstance(n, ast.Assign)
            and isinstance(n.targets[0], ast.Subscript)
            and isinstance(n.targets[0].value, ast.Name)
            and n.targets[0].value.id in local_dicts
        ):
            k = p.const(mod, n.targets[0].slice)
            if k:
                local_dicts[n.targets[0].value.id].add(k)
                local_lines[n.targets[0].value.id].append((k, n.lineno))
    for n in nodes:
        if (
            state
            and isinstance(n, ast.Subscript)
            and isinstance(n.value, ast.Name)
            and n.value.id == state
        ):
            k = p.const(mod, n.slice)
            if k:
                (mutations if isinstance(n.ctx, ast.Store) else reads).setdefault(k, []).append(
                    n.lineno
                )
        elif (
            state
            and isinstance(n, ast.Attribute)
            and isinstance(n.value, ast.Name)
            and n.value.id == state
        ):
            if n.attr not in DICT_METHODS:
                (mutations if isinstance(n.ctx, ast.Store) else reads).setdefault(
                    n.attr, []
                ).append(n.lineno)
        elif (
            state
            and isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute)
            and n.func.attr == "get"
            and isinstance(n.func.value, ast.Name)
            and n.func.value.id == state
            and n.args
        ):
            k = p.const(mod, n.args[0])
            if k:
                reads.setdefault(k, []).append(n.lineno)
        elif state and isinstance(n, ast.Call) and getattr(n.func, "id", "") in ("getattr", "hasattr") and len(n.args) > 1:
            k = p.const(mod, n.args[1]) if getattr(n.args[0], "id", "") == state else None
            if k:
                reads.setdefault(k, []).append(n.args[1].lineno)
        # state.x.append(...) and state.x[k] = ... edit the field in place, as the live analysis counts them
        at = n.func.value if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in MUTATORS else (
            n.value if isinstance(n, ast.Subscript) and isinstance(n.ctx, ast.Store) else None)  # fmt: skip
        if state and isinstance(at, (ast.Attribute, ast.Subscript)) and getattr(at.value, "id", "") == state:
            k = at.attr if isinstance(at, ast.Attribute) else p.const(mod, at.slice)
            if k:
                mutations.setdefault(k, []).append(n.lineno)
    returns = (
        [fn.body]
        if isinstance(fn, ast.Lambda)
        else [n.value for n in nodes if isinstance(n, ast.Return) and n.value is not None]
    )
    for v in returns:
        if _is_call(v, "Command"):
            upd, goto = _arg(v, 99, "update"), _arg(v, 99, "goto")
            if upd is not None:
                keys, part = _dict_keys(p, mod, upd)
                lines += _key_lines(p, mod, upd)
                writes |= keys
                partial |= part
            for g in (
                goto.elts if isinstance(goto, (ast.List, ast.Tuple)) else [goto] if goto else []
            ):
                name = p.const(mod, g)
                if name:
                    gotos.add(name)
        elif isinstance(v, ast.Name) and v.id in local_dicts:
            writes |= local_dicts[v.id]
            lines += local_lines[v.id]
        elif isinstance(v, ast.Name) and v.id == state:
            writes |= set(mutations)
            lines += [(k, ln) for k, v in mutations.items() for ln in v]
        elif isinstance(v, ast.Constant) and v.value is None:
            continue
        else:
            keys, part = _dict_keys(p, mod, v)
            lines += _key_lines(p, mod, v)
            writes |= keys
            partial |= part
    return {
        "reads": sorted(reads),
        "read_sites": {k: sorted(v) for k, v in reads.items()},
        "mutations": sorted(mutations),
        "mutation_sites": {k: sorted(v) for k, v in mutations.items()},
        "writes": sorted(writes),
        "write_sites": {f: sorted({ln for k, ln in lines if k == f}) for f in writes if any(k == f for k, _ in lines)},
        "writes_partial": partial,
        "gotos": sorted(gotos),
    }


def helper_io(p: Project, mod: str, fn: ast.AST, io: dict, state: str | None = None, seen: tuple = ()) -> dict:
    """``io`` plus what project functions given the whole state read and edit there, as the live analysis follows them."""
    state = state or _state_param(fn)
    for c in ast.walk(fn) if state and len(seen) < 6 else ():
        args = [*enumerate(c.args), *((k.arg, k.value) for k in c.keywords)] if isinstance(c, ast.Call) else ()
        for at, a in args:
            if not (isinstance(a, ast.Name) and a.id == state):
                continue
            own = isinstance(c.func, ast.Attribute) and getattr(c.func.value, "id", "") in ("self", "cls")
            hit = _self_method(p, mod, fn, c.func.attr) if own else p.resolve(mod, c.func)
            if not hit or not isinstance(hit[1], (ast.FunctionDef, ast.AsyncFunctionDef)) or hit[1] in (fn, *seen):
                continue
            names = [x.arg for x in hit[1].args.posonlyargs + hit[1].args.args][int(own):]
            name = at if isinstance(at, str) else names[at] if at < len(names) else None
            if not name:
                continue
            sub = helper_io(p, hit[0], hit[1], node_io(p, hit[0], hit[1], name), name, (*seen, fn))
            for k in ("read_sites", "mutation_sites"):
                for f, lines in sub[k].items():
                    got = [s if isinstance(s, list) else [p.rel(hit[0]), s] for s in lines]
                    io[k][f] = io[k].get(f, []) + [s for s in got if s not in io[k].get(f, [])]
    io["reads"], io["mutations"] = sorted(io["read_sites"]), sorted(io["mutation_sites"])
    return io


INVOKE = {"invoke", "ainvoke", "stream", "astream", "batch", "abatch", "astream_events"}
EMBED = {"embed_query", "embed_documents", "aembed_query", "aembed_documents"}
HTTP_VERBS = {"get", "post", "put", "patch", "delete", "request", "stream"}
LLM_HINT = (
    "llm",
    "model",
    "chat",
    "chain",
    "structured",
    "openai",
    "claude",
    "gpt",
    "planner",
    "judge",
)
GRAPH_HINT = ("graph", "app", "workflow", "agent")
HTTP_HINT = ("requests", "httpx", "client", "session", "http", "aiohttp")


def _classify(p: Project, mod: str, call: ast.Call, by_def: dict) -> tuple[str, str, dict] | None:
    """(kind, label, extra) for a call that looks like a model/tool/http/graph call.

    ponytail: name heuristics on the receiver (``llm.invoke`` -> LLM). Good enough to
    mark nodes when import failed; the live build replaces it with traced calls.
    """
    f = call.func
    fname = f.id if isinstance(f, ast.Name) else getattr(f, "attr", "")
    if fname == "interrupt":
        return "interrupt", ast.unparse(call)[:90], {}
    if (
        "invoke" in fname and fname not in INVOKE
    ):  # ainvoke_with_config(llm.with_structured_output(X), ...)
        args = [*call.args, *(k.value for k in call.keywords)]
        llm = next((a for a in args if any(h in ast.unparse(a).lower() for h in LLM_HINT)), None)
        if llm is not None:
            return "llm", f"{fname}({ast.unparse(llm)[:50]})", {"method": fname}
    if isinstance(f, ast.Name):
        return None
    if not isinstance(f, ast.Attribute):
        return None
    recv = ast.unparse(f.value)
    low = recv.lower()
    if f.attr in EMBED or low.endswith("embeddings") and f.attr == "create":
        return "embedding", f"{recv}.{f.attr}", {}
    if low.endswith("completions") and f.attr == "create":
        return "llm", f"{recv}.{f.attr}", {"method": "create"}
    if f.attr in INVOKE:
        hit = p.resolve(mod, f.value)
        if hit and id(hit[1]) in by_def:
            return "subgraph", f"{recv}.{f.attr}", {"graph": by_def[id(hit[1])]}
        if "tool" in low:
            return "tool", f"{recv}.{f.attr}", {}
        if any(h in low for h in LLM_HINT):
            return "llm", f"{recv}.{f.attr}", {"method": f.attr}
        if any(h in low.rsplit(".", 1)[-1] for h in GRAPH_HINT):
            return "subgraph", f"{recv}.{f.attr}", {}
        return None
    if f.attr in HTTP_VERBS and any(h in low.rsplit(".", 1)[-1] for h in HTTP_HINT):
        url = call.args[0] if call.args else None
        where = ast.unparse(url)[:60] if url is not None else ""
        return "http", f"{f.attr.upper()} {where}".strip(), {}
    return None


def _output_schema(p: Project, mod: str, body: list, call: ast.Call) -> str | None:
    """``llm.with_structured_output(X).invoke()``, or ``s = llm.with_structured_output(X)`` then ``s.invoke()``:
    the class X, noted in ``p.outputs``. None unless exactly one class is meant."""
    recv = getattr(call.func, "value", None)
    exprs: list[ast.AST] = [call]
    if isinstance(recv, ast.Name):
        exprs += [n.value for st in body for n in ast.walk(st) if isinstance(n, ast.Assign)
                  and any(isinstance(t, ast.Name) and t.id == recv.id for t in n.targets)]  # fmt: skip
    hits = [p.resolve(mod, a) for e in exprs for c in ast.walk(e) if _is_call(c, "with_structured_output")
            and (a := _arg(c, 0, "schema")) is not None]  # fmt: skip
    if not hits or None in hits or len({id(h[1]) for h in hits}) > 1 or not isinstance(hits[0][1], ast.ClassDef):
        return None
    cmod, cls = hits[0]
    at = {"file": p.rel(cmod), "line": cls.lineno}
    name = cls.name
    if {k: p.outputs.get(name, at)[k] for k in at} != at:  # the same class name in another module
        name = f"{cmod}.{name}"
    fields = schema_fields(p, cmod, ast.Name(cls.name))[1]
    p.outputs[name] = {**at, "doc": (ast.get_docstring(cls) or "")[:300], "fields": [
        {"name": f["name"], "type": f["type"], "description": "", "required": f["default"] is None, "site": f["site"]}
        for f in fields]}  # fmt: skip
    return name


def node_calls(p: Project, mod: str, fn: ast.AST, by_def: dict, depth: int = 4) -> list[dict]:
    """Model/tool/http/interrupt/graph calls reachable from ``fn`` through project
    functions (up to ``depth`` hops), each with the chain of functions that leads there."""
    events: list[dict] = []
    seen_fn: set[int] = set()
    seen_ev: set[tuple] = set()
    todo: list[tuple[str, ast.AST, list[str]]] = [(mod, fn, [])]
    while todo:
        m, f, chain = todo.pop(0)
        if id(f) in seen_fn or len(seen_fn) > 200:  # ponytail: cap; huge projects stay fast
            continue
        seen_fn.add(id(f))
        body = f.body if isinstance(f.body, list) else [f.body]
        for st in body:
            for c in ast.walk(st):
                if not isinstance(c, ast.Call):
                    continue
                hit = _classify(p, m, c, by_def)
                if hit:
                    kind, label, extra = hit
                    out = _output_schema(p, m, body, c) if kind == "llm" else None
                    if out:
                        extra = {**extra, "structured_output": out}
                    key = (kind, m, c.lineno)
                    if key not in seen_ev:
                        seen_ev.add(key)
                        events.append(
                            {
                                "kind": kind,
                                "label": label,
                                "file": p.rel(m),
                                "line": c.lineno,
                                "chain": chain,
                                "extra": {**extra, "static": True},
                            }
                        )
                    continue
                if len(chain) >= depth:
                    continue
                target = c.func
                if (
                    isinstance(target, ast.Attribute)
                    and isinstance(target.value, ast.Name)
                    and target.value.id in ("self", "cls")
                ):
                    target = ast.Name(
                        id=target.attr
                    )  # ponytail: self.x -> module-level x or sibling method
                    sub = p.lookup(m, target.id) or _method(p, m, f, c.func.attr)
                else:
                    sub = p.resolve(m, target)
                    if sub is None and isinstance(target, ast.Attribute):
                        sub = _by_method(p, m, target)
                if sub and isinstance(sub[1], (ast.FunctionDef, ast.AsyncFunctionDef)):
                    name = getattr(sub[1], "name", "?")
                    todo.append(
                        (sub[0], sub[1], [*chain, f"{name} ({p.rel(sub[0])}:{sub[1].lineno})"])
                    )
    return events


def _by_method(p: Project, mod: str, f: ast.Attribute) -> tuple[str, ast.AST] | None:
    """``obj.run()``: the class of a module-level ``obj = Cls()``, else the only project
    class that defines ``run`` (ponytail: unique-name guess, skipped when ambiguous)."""
    owner = p.resolve(mod, f.value)
    if (
        owner
        and isinstance(owner[1], (ast.Assign, ast.AnnAssign))
        and isinstance(owner[1].value, ast.Call)
    ):
        cls = p.resolve(owner[0], owner[1].value.func)
        if cls and isinstance(cls[1], ast.ClassDef):
            for st in cls[1].body:
                if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef)) and st.name == f.attr:
                    return cls[0], st
    if "_" not in f.attr.strip("_") or f.attr in DICT_METHODS:
        return None  # one-word names (run, search) are too common to guess
    hits = p.methods().get(f.attr, [])
    return hits[0] if len(hits) == 1 else None


def _self_method(p: Project, mod: str, inside: ast.AST, name: str) -> tuple[str, ast.AST] | None:
    """``self.<name>`` seen in code ``inside`` a class: that class's method, or a base's."""
    for cls in ast.walk(p.trees[mod]):
        if isinstance(cls, ast.ClassDef) and any(n is inside for n in ast.walk(cls)):
            for c_mod, c in [(mod, cls)] + [h for b in cls.bases if (h := p.resolve(mod, b))]:
                if isinstance(c, ast.ClassDef):
                    for st in c.body:
                        if (
                            isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef))
                            and st.name == name
                        ):
                            return c_mod, st
    return None


def _method(p: Project, mod: str, fn: ast.AST, name: str) -> tuple[str, ast.AST] | None:
    """Sibling method ``name`` of the class that defines ``fn``."""
    for cls in ast.walk(p.trees[mod]):
        if isinstance(cls, ast.ClassDef) and fn in cls.body:
            for st in cls.body:
                if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef)) and st.name == name:
                    return mod, st
    return None


def _returned_names(p: Project, mod: str, fn: ast.AST) -> list[str]:
    """Constant strings a router function can return (``return "tools"``)."""
    body = fn.body if isinstance(fn.body, list) else [ast.Return(fn.body)]
    def results(v: ast.AST | None) -> list[ast.AST]:  # where a value can come from, never the test of an if
        if isinstance(v, ast.IfExp):
            return results(v.body) + results(v.orelse)
        if isinstance(v, (ast.List, ast.Tuple, ast.BoolOp)):
            return [x for e in getattr(v, "elts", None) or getattr(v, "values", []) for x in results(e)]
        if isinstance(v, (ast.ListComp, ast.GeneratorExp)):
            return results(v.elt)
        if v is not None and _is_call(v, "Send"):
            return results(_arg(v, 0, "node"))
        return [v] if v is not None else []

    out: list[str] = []
    for n in (x for st in body for x in ast.walk(st)):
        for v in results(n.value) if isinstance(n, ast.Return) else ():
            name = p.const(mod, v)
            if name and name not in out:
                out.append(name)
    return out


def schema_fields(
    p: Project, mod: str, expr: ast.AST | None, depth: int = 0
) -> tuple[str | None, list[dict]]:
    hit = p.resolve(mod, expr) if expr is not None else None
    if not hit or not isinstance(hit[1], ast.ClassDef) or depth > 4:
        return None, []
    cmod, cls = hit
    fields: list[dict] = []
    for base in cls.bases:
        _, inherited = schema_fields(p, cmod, base, depth + 1)
        fields.extend(inherited)
    for st in cls.body:
        if isinstance(st, ast.AnnAssign) and isinstance(st.target, ast.Name):
            ann = st.annotation
            reducer = None
            if isinstance(ann, ast.Subscript) and ast.unparse(ann.value).endswith("Annotated"):
                parts = ann.slice.elts if isinstance(ann.slice, ast.Tuple) else [ann.slice]
                ann, reducer = parts[0], (ast.unparse(parts[1]) if len(parts) > 1 else None)
            fields = [f for f in fields if f["name"] != st.target.id]
            fields.append(
                {
                    "name": st.target.id,
                    "type": ast.unparse(ann)[:80],
                    "reducer": reducer,
                    "default": ast.unparse(st.value)[:60] if st.value is not None else None,
                    "description": None,
                    "owner": cls.name,
                    "site": [p.rel(cmod), st.lineno],
                }
            )
    return f"{cmod}.{cls.name}", fields


def _chain(node: ast.AST | None) -> tuple[ast.AST | None, list[ast.Call]]:
    """``x.add_node(...).add_edge(...)`` -> (``x``, its calls, first one first)."""
    calls: list[ast.Call] = []
    while isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and not _is_call(node, "StateGraph"):
        calls.insert(0, node)
        node = node.func.value
    return node, calls


def _calls_on(p: Project, mod: str, scope: ast.AST, var: str, scopes: dict, depth: int = 0) -> list[ast.Call]:
    """The builder calls made on ``var`` in ``scope``, and in the project functions it is handed to
    (``self._add_edges(workflow)``, ``add_nodes(builder, ...)``), each tagged with the module it is in."""
    out: list[ast.Call] = []
    for c in ast.walk(scope):
        if not isinstance(c, ast.Call) or (scopes and scopes.get(id(c), scope) is not scope):
            continue
        if isinstance(c.func, ast.Attribute) and c.func.attr in EDGE_CALLS and getattr(_chain(c)[0], "id", None) == var:
            c.lgs_mod = mod  # type: ignore[attr-defined]
            out.append(c)
        at = next((i for i, a in enumerate(c.args) if isinstance(a, ast.Name) and a.id == var), None)
        kw = next((k.arg for k in c.keywords if isinstance(k.value, ast.Name) and k.value.id == var), None)
        if depth > 1 or (at is None and kw is None):
            continue
        own = isinstance(c.func, ast.Attribute) and getattr(c.func.value, "id", "") in ("self", "cls")
        hit = _self_method(p, mod, scope, c.func.attr) if own else p.resolve(mod, c.func)
        if hit and isinstance(hit[1], (ast.FunctionDef, ast.AsyncFunctionDef)) and hit[1] is not scope:
            names = [a.arg for a in hit[1].args.posonlyargs + hit[1].args.args]
            names = names[1:] if names[:1] in (["self"], ["cls"]) else names
            name = kw or (names[at] if at is not None and at < len(names) else None)
            if name:
                out += _calls_on(p, hit[0], hit[1], name, {}, depth + 1)
    return out if depth else sorted(out, key=lambda c: (c.lgs_mod != mod, c.lineno, c.end_lineno, c.end_col_offset))


def _agents(p: Project, mod: str, tree: ast.Module) -> list[dict]:
    """``x = create_agent(...)`` / ``create_react_agent(...)`` and ``@entrypoint`` functions, as builders of their own
    (``shape``). Anywhere in the file: an agent is often made inside a function."""
    from langgraph_swagger.lgs import _imported, is_agent_call, is_entrypoint

    names, out, scopes = _imported(tree), [], None
    for n in ast.walk(tree):
        call = getattr(n, "value", None)
        if isinstance(n, (ast.Assign, ast.Return)) and is_agent_call(call, names):
            scopes = scopes or _scope_of(tree)
            t = n.targets[0] if isinstance(n, ast.Assign) else None
            var = getattr(t, "id", None) or getattr(t, "attr", None)
            fname = getattr(scopes.get(id(n), tree), "name", None)
            out.append({"mod": mod, "var": var, "call": call, "calls": [call], "scope": fname, "shape": "agent",
                        "compiled": [var] if var and not fname else [], "name": var or fname or "agent"})  # fmt: skip
        elif is_entrypoint(n, names):
            out.append({"mod": mod, "var": n.name, "call": n, "calls": [n], "scope": n.name, "shape": "entrypoint",
                        "compiled": [n.name], "name": n.name})  # fmt: skip
    return out


def find_builders(p: Project) -> list[dict]:
    """Every ``x = StateGraph(...)`` with the calls made on ``x`` in the same scope (and in the helpers it is
    handed to), then agents and entrypoints. Read once per project; each caller gets its own copies."""
    if p.built is None:
        p.built = _find_builders(p)
    return [dict(b) for b in p.built]


def _find_builders(p: Project) -> list[dict]:
    found = []
    for mod, tree in p.trees.items():
        scopes = None
        for n in ast.walk(tree):
            if not (isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)):
                continue
            made, chained = _chain(n.value)  # x = StateGraph(S), or the whole graph in one chain of calls
            if not _is_call(made, "StateGraph"):
                continue
            scopes = scopes or _scope_of(tree)
            var, scope = n.targets[0].id, scopes.get(id(n), tree)
            calls = [c for c in chained if c.func.attr in EDGE_CALLS] + _calls_on(p, mod, scope, var, scopes)
            compiled = [
                t.id
                for a in ast.walk(tree)
                if isinstance(a, ast.Assign)
                and _is_call(a.value, "compile")
                and isinstance(a.value.func, ast.Attribute)
                and isinstance(a.value.func.value, ast.Name)
                and a.value.func.value.id == var
                and scopes.get(id(a), tree) is scope
                for t in a.targets
                if isinstance(t, ast.Name)
            ]
            if chained and chained[-1].func.attr == "compile":
                compiled.insert(0, var)
            fname = getattr(scope, "name", None)
            found.append(
                {
                    "mod": mod,
                    "var": var,
                    "call": made,
                    "calls": calls,
                    "scope": fname,
                    "compiled": compiled,
                    "name": compiled[0] if compiled else fname or var,
                }
            )
        found += _agents(p, mod, tree)
    return found


def _node(name: str, kind: str = "function") -> dict:
    return {"id": name, "name": name, "kind": kind, "reads": [], "writes": [], "writes_partial": False, "mutations": [],
            "events": [], "unresolved": [], "prompts": [], "func": None, "meta": {}, "gotos": []}  # fmt: skip


def agent_model(p: Project, b: dict, g: dict) -> dict:
    """The loop ``create_agent(...)`` builds, from its arguments: the model, and the tools when there are any."""
    call, mod = b["call"], b["mod"]
    at = {"file": p.rel(mod), "line": call.lineno, "chain": []}
    llm = _node("model" if call.func.id == "create_agent" else "agent", "opaque")
    model, tools = _arg(call, 0, "model"), _arg(call, 1, "tools")
    llm["events"] = [{**at, "kind": "llm", "label": f"model={ast.unparse(model)[:60]}" if model is not None else "model",
                      "extra": {"static": True}}]  # fmt: skip
    g["nodes"] = [llm]
    g["edges"] = [{"source": START, "target": llm["name"], "kind": "normal"}]
    g["notes"].append(f"Made by {call.func.id}(): its loop is drawn from the call's arguments; middleware is not drawn.")
    hit = p.resolve(mod, tools) if isinstance(tools, ast.Name) else None
    if hit and isinstance(hit[1], (ast.Assign, ast.AnnAssign)):
        tools = hit[1].value
    names = [ast.unparse(e)[:60] for e in tools.elts] if isinstance(tools, (ast.List, ast.Tuple)) else [ast.unparse(tools)[:60]] if tools is not None else []
    if not names:
        g["edges"].append({"source": llm["name"], "target": END, "kind": "normal"})
        return g
    box = _node("tools", "tools")
    box["events"] = [{**at, "kind": "tool", "label": f"{n} (ToolNode)", "extra": {"tool": n, "static": True}} for n in names]
    g["nodes"].append(box)
    branch = {"name": "tool calls?", "reads": ["messages"], "events": []}
    g["edges"] += [
        {"source": llm["name"], "target": "tools", "kind": "conditional", "label": "tool calls", "conds": [], "branch": branch},
        {"source": llm["name"], "target": END, "kind": "conditional", "label": "no tool call", "conds": [], "branch": branch},
        {"source": "tools", "target": llm["name"], "kind": "normal"},
    ]
    return g


def entrypoint_model(p: Project, b: dict, g: dict, by_def: dict) -> dict:
    """Functional API: the ``@entrypoint`` function and the ``@task`` functions its code calls."""
    from langgraph_swagger.lgs import _imported

    def is_task(mod: str, fn: ast.AST) -> bool:
        names = _imported(p.trees[mod])
        return any(names.get(getattr(getattr(d, "func", d), "id", "")) == "langgraph.func.task" for d in getattr(fn, "decorator_list", []))

    entry, tasks, seen = b["call"], {}, set()
    todo = [(b["mod"], entry, entry.name)]
    calls: list[tuple[str, str]] = []
    while todo:
        mod, fn, owner = todo.pop(0)
        if id(fn) in seen:
            continue
        seen.add(id(fn))
        for c in ast.walk(fn):
            hit = p.resolve(mod, c.func) if isinstance(c, ast.Call) else None
            if not hit or not isinstance(hit[1], (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if is_task(*hit):
                tasks[hit[1].name] = hit
                if (owner, hit[1].name) not in calls:
                    calls.append((owner, hit[1].name))
                todo.append((*hit, hit[1].name))
            else:
                todo.append((*hit, owner))
    for name, (mod, fn) in {entry.name: (b["mod"], entry), **tasks}.items():
        n = _node(name)
        n["func"] = _func_info(p, mod, fn)
        n["events"] = [e for e in node_calls(p, mod, fn, by_def)
                       if not any(c.split(" (")[0] in tasks for c in e["chain"])]  # those belong to the task  # fmt: skip
        g["nodes"].append(n)
    g["edges"] = [{"source": START, "target": entry.name, "kind": "normal"}]
    g["edges"] += [{"source": a, "target": t, "kind": "conditional", "label": "@task", "conds": []} for a, t in calls]
    g["edges"].append({"source": entry.name, "target": END, "kind": "normal"})
    g["notes"].append(FUNCTIONAL_NOTE)
    return g


FUNCTIONAL_NOTE = ("Functional API: @entrypoint code decides the order at run time, so an arrow to a @task means "
                   "'calls it', not 'runs next'.")  # fmt: skip


def graph_model(p: Project, b: dict, gid: str, kind: str, schemas: dict, by_def: dict) -> dict:
    mod = b["mod"]
    # create_agent's state_schema is a keyword; an @entrypoint function has none
    state = _arg(b["call"], 99 if b.get("shape") else 0, "state_schema") if isinstance(b["call"], ast.Call) else None
    sid, fields = schema_fields(p, mod, state)
    if sid:
        cmod, cls = p.resolve(mod, state)
        schemas.setdefault(sid, {
            "id": sid,
            "name": cls.name,
            "file": p.rel(cmod),
            "line": cls.lineno,
            "doc": (ast.get_docstring(cls) or "").split("\n\n")[0],
            "fields": fields,
        })
    g: dict = {
        "id": gid,
        "kind": kind,
        "parent": None,
        "name": b["name"],
        "built_at": {"file": p.rel(mod), "line": b["call"].lineno},
        "state_schema": sid,
        "nodes": [],
        "edges": [],
        "notes": [],
    }
    if b.get("shape"):
        return agent_model(p, b, g) if b["shape"] == "agent" else entrypoint_model(p, b, g, by_def)
    edges = g["edges"]
    # names known only at run time (a loop over agents): the expression itself, in braces, joins node and edges
    dynamic = {ast.unparse(a) for c in b["calls"] if c.func.attr == "add_node" and _arg(c, 1, "action") is not None
               and (a := _arg(c, 0, "node")) is not None and p.const(getattr(c, "lgs_mod", b["mod"]), a) is None}  # fmt: skip

    def named(expr: ast.AST | None) -> str:
        got = p.const(mod, expr)
        text = ast.unparse(expr) if got is None and expr is not None else ""
        return got or (f"{{{text}}}" if text in dynamic else "?")

    for c in b["calls"]:
        m, mod = c.func.attr, getattr(c, "lgs_mod", b["mod"])
        if m == "add_node":
            first = _arg(c, 0, "node")
            name = p.const(mod, first)
            fn_expr = _arg(c, 1, "action")
            if name is None and fn_expr is not None:
                name = named(first)
                g["notes"].append(f"Node name {ast.unparse(first)} is set at run time ({p.rel(mod)}:{c.lineno}): "
                                  "one box stands for every node made there.")  # fmt: skip
            fn_expr = first if name is None else fn_expr
            hit = None
            if isinstance(fn_expr, ast.Lambda):
                hit = (mod, fn_expr)
            elif isinstance(fn_expr, ast.Call) and _is_call(fn_expr, "partial") and fn_expr.args:
                hit = p.resolve(mod, fn_expr.args[0])
            elif isinstance(fn_expr, ast.Call):  # build_subgraph() -> its compiled graph
                hit = p.resolve(mod, fn_expr.func)
                hit = hit if hit and id(hit[1]) in by_def else None
            elif fn_expr is not None:
                hit = p.resolve(mod, fn_expr)
                if (
                    hit is None
                    and isinstance(fn_expr, ast.Attribute)
                    and getattr(fn_expr.value, "id", "") == "self"
                ):
                    hit = _self_method(p, mod, c, fn_expr.attr)
                if hit is None and isinstance(fn_expr, ast.Attribute):
                    hit = _by_method(p, mod, fn_expr)
            if name is None:
                name = getattr(fn_expr, "id", None) or getattr(fn_expr, "attr", None) or "?"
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
                "meta": {},
                "gotos": [],
            }
            sub = by_def.get(id(hit[1])) if hit else None
            if sub:
                node["kind"], node["subgraph"] = "subgraph", sub
            elif hit and isinstance(hit[1], (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                node["func"] = _func_info(p, hit[0], hit[1])
                node.update(helper_io(p, hit[0], hit[1], node_io(p, hit[0], hit[1])))
                node["events"] = node_calls(p, hit[0], hit[1], by_def)
            else:
                node["kind"] = "opaque"
                node["unresolved"].append(
                    {
                        "file": p.rel(mod),
                        "line": c.lineno,
                        "what": ast.unparse(fn_expr) if fn_expr is not None else "?",
                        "reason": "static analysis could not resolve the node function",
                    }
                )
            g["nodes"].append(node)
        elif m == "add_edge":
            src, dst = _arg(c, 0, "start_key"), _arg(c, 1, "end_key")
            d = named(dst)
            if isinstance(src, (ast.List, ast.Tuple)):
                starts = [named(s) for s in src.elts]
                edges += [
                    {
                        "source": s,
                        "target": d,
                        "kind": "join",
                        "label": f"waits for {', '.join(starts)}",
                    }
                    for s in starts
                ]
            else:
                edges.append({"source": named(src), "target": d, "kind": "normal"})
        elif m == "set_entry_point":
            edges.append(
                {
                    "source": START,
                    "target": named(_arg(c, 0, "key")),
                    "kind": "normal",
                }
            )
        elif m == "set_finish_point":
            edges.append(
                {"source": named(_arg(c, 0, "key")), "target": END, "kind": "normal"}
            )
        elif m == "add_sequence" and c.args and isinstance(c.args[0], (ast.List, ast.Tuple)):
            names = [p.const(mod, e) or getattr(e, "id", "?") for e in c.args[0].elts]
            edges += [
                {"source": a, "target": z, "kind": "normal"} for a, z in zip(names, names[1:])
            ]
        elif m == "add_conditional_edges":
            src = named(_arg(c, 0, "source"))
            path, mapping = _arg(c, 1, "path"), _arg(c, 2, "path_map")
            hit = (
                p.resolve(mod, path)
                if path is not None and not isinstance(path, ast.Lambda)
                else ((mod, path) if path is not None else None)
            )
            branch: dict = {
                "name": getattr(hit[1], "name", "<lambda>")
                if hit
                else ast.unparse(path or ast.Constant(None))
            }
            if hit and isinstance(hit[1], (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                branch["func"] = _func_info(p, hit[0], hit[1])
                io = helper_io(p, hit[0], hit[1], node_io(p, hit[0], hit[1]))
                branch["reads"] = io["reads"]
                branch["read_sites"] = {k: [s if isinstance(s, list) else [p.rel(hit[0]), s] for s in v] for k, v in io["read_sites"].items()}
                branch["events"] = []
            pairs: list[tuple[str, str]] = []
            if isinstance(mapping, ast.Dict):
                pairs = [
                    (p.const(mod, k) or ast.unparse(k), p.const(mod, v) or "?")
                    for k, v in zip(mapping.keys, mapping.values)
                    if k is not None
                ]
            elif isinstance(mapping, (ast.List, ast.Tuple)):
                pairs = [(t, t) for t in (p.const(mod, e) or "?" for e in mapping.elts)]
            elif hit:
                pairs = [(t, t) for t in _returned_names(p, hit[0], hit[1])]
            for dest in dict.fromkeys(d for _, d in pairs) or ["?"]:
                keys = [k for k, d in pairs if d == dest]
                edges.append(
                    {
                        "source": src,
                        "target": dest,
                        "kind": "conditional",
                        "label": "unresolved return"
                        if dest == "?"
                        else ", ".join("END" if k == END else k for k in keys),
                        "conds": [],
                        "branch": branch,
                    }
                )
    known = {n["name"] for n in g["nodes"]} | {END}
    for n in g["nodes"]:
        for goto in n.get("gotos", []):
            if goto in known:
                edges.append(
                    {
                        "source": n["name"],
                        "target": goto,
                        "kind": "command",
                        "label": "Command(goto)",
                    }
                )
    return g


def static_model(
    root: str, target: str, error: str, meta: dict, exclude: tuple[str, ...] = ()
) -> dict | None:
    """The map from source alone, or None when no StateGraph builder is found."""
    p = Project(root, exclude)
    builders = [b for b in find_builders(p) if b["calls"]]
    if not builders:
        return None
    tmod, _, attr = target.partition(":")
    head = attr.split(".")[0]

    tmod = tmod.removeprefix("src.")  # as Project names the modules

    def rank(b: dict) -> tuple:
        mine = b["mod"] == tmod
        named = head in (b["scope"], b["var"], *b["compiled"])
        return (not (mine and named), not mine, -sum(getattr(getattr(c, "func", None), "attr", "") == "add_node" for c in b["calls"]))

    builders.sort(key=rank)
    # node functions that are another builder's compiled graph -> subgraph links
    ids, by_def = {}, {}
    for i, b in enumerate(builders):
        base, n = ("main" if i == 0 else b["name"]), 2
        gid = base
        while gid in ids.values():
            gid, n = f"{base}#{n}", n + 1
        ids[i] = gid
        for var in b["compiled"]:
            hit = p.lookup(b["mod"], var)
            if hit:
                by_def[id(hit[1])] = gid
        if b["scope"]:
            hit = p.lookup(b["mod"], b["scope"])
            if hit:
                by_def[id(hit[1])] = gid
    schemas: dict = {}
    graphs = [
        graph_model(p, b, ids[i], "main" if i == 0 else "orphan", schemas, by_def)
        for i, b in enumerate(builders)
    ]
    if attr and rank(builders[0])[0]:
        graphs[0]["notes"].append(f"{target} could not be followed to the graph it stands for; this is the closest one found.")
    for g in graphs:  # subgraph nodes point back at their parent
        for n in g["nodes"]:
            sub = next((s for s in graphs if s["id"] == n.get("subgraph")), None)
            if sub and sub["kind"] == "orphan":
                sub["kind"], sub["parent"] = "subgraph", g["id"]
    from langgraph_swagger.model import lift_subgraph_io

    lift_subgraph_io(graphs, schemas)
    meta = {
        **meta,
        "loaded_via": "static analysis (import failed)",
        "static": {"error": error[-4000:], "files": len(p.trees)},
    }
    model = {"meta": meta, "graphs": graphs, "schemas": schemas, "tools": [], "entrypoints": [], "output_schemas": p.outputs}
    try:  # what a caller sends, as far as the source shows it (FastAPI)
        from langgraph_swagger import api_request

        model["entrypoints"] = api_request.build(root, exclude, graphs, schemas, p=p)
    except Exception as exc:
        print(f"lgs: API request info skipped ({type(exc).__name__}: {exc})", file=sys.stderr)
    from langgraph_swagger.analyzer import Analyzer
    from langgraph_swagger.audit import audit

    class _B:  # what audit() needs from a Builder
        an = Analyzer(root)

    _B.exclude = exclude
    model["audit"] = audit(_B, model)
    return model


def _demo() -> None:
    import tempfile
    import textwrap

    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "app"))
        open(os.path.join(d, "app", "__init__.py"), "w").close()
        with open(os.path.join(d, "app", "nodes.py"), "w") as fh:
            fh.write(
                textwrap.dedent("""
                ROUTE = "route"
                def ask(q):
                    return llm.invoke(q)
                def plan(state):
                    q = state["question"]
                    ask(q)
                    return {"plan": q, "steps": state.get("n")}
                def route(state):
                    if state["plan"]:
                        return "answer"
                    return END
            """)
            )
        with open(os.path.join(d, "app", "graph.py"), "w") as fh:
            fh.write(
                textwrap.dedent("""
                from typing import TypedDict
                from langgraph.graph import StateGraph, START, END
                from .nodes import plan, route, ROUTE
                class S(TypedDict):
                    question: str
                    plan: str
                def build():
                    g = StateGraph(S)
                    g.add_node("plan", plan)
                    g.add_node("answer", lambda s: {"answer": 1})
                    g.add_edge(START, "plan")
                    g.add_conditional_edges("plan", route, {"answer": "answer", "end": END})
                    g.add_edge("answer", END)
                    return g.compile()
            """)
            )
        m = static_model(d, "app.graph:build", "boom", {"target": "app.graph:build"})
        assert m is not None
        g = m["graphs"][0]
        nodes = {n["name"]: n for n in g["nodes"]}
        assert nodes["plan"]["reads"] == ["n", "question"], nodes["plan"]
        assert nodes["plan"]["writes"] == ["plan", "steps"], nodes["plan"]
        edits = ast.parse("def f(state):\n    state.log.append(1)\n    state['seen']['a'] = 1\n    state.done = True\n    other.log.append(2)").body[0]
        assert node_io(Project(d), "app.nodes", edits)["mutation_sites"] == {"log": [2], "seen": [3], "done": [4]}
        assert nodes["plan"]["write_sites"] == {"plan": [8], "steps": [8]}, nodes["plan"]
        assert {(e["source"], e["target"]) for e in g["edges"]} >= {
            (START, "plan"),
            ("plan", "answer"),
            ("plan", END),
            ("answer", END),
        }
        assert [e["kind"] for e in nodes["plan"]["events"]] == ["llm"], nodes["plan"]["events"]
        assert nodes["plan"]["events"][0]["chain"][0].startswith("ask ")
        assert [f["name"] for f in m["schemas"]["app.graph.S"]["fields"]] == ["question", "plan"]
        assert [f["site"] for f in m["schemas"]["app.graph.S"]["fields"]] == [["app/graph.py", 6], ["app/graph.py", 7]]
        assert m["schemas"]["app.graph.S"]["line"] == 5
        branch = next(e["branch"] for e in g["edges"] if e.get("branch"))
        assert branch["read_sites"] == {"plan": [["app/nodes.py", 10]]}, branch
        assert m["meta"]["static"]["error"] == "boom"
        assert static_model(os.path.join(d, "app", "__pycache__"), "x:y", "", {}) is None
    _demo_shapes()
    print("ok")


def _demo_shapes() -> None:
    """The target in a src/ layout, edges added by helpers, a graph in one chain of calls, node names set at run
    time, an agent from create_agent and the Functional API."""
    import tempfile
    import textwrap

    files = {
        "src/pkg/a.py": """
            from langgraph.graph import StateGraph, START, END
            from langgraph.types import Send
            big = StateGraph(dict)
            for n in ("a", "b", "c", "d"):
                big.add_node(n.name, f)
            for n in "abc": big.add_edge(n.name, END)
            big_graph = big.compile()
            def fan(state):
                return [Send("two", x) for x in state["xs"]] if state["xs"] else END
            class Flow:
                def one(self, state): return {"k": 1}
                def two_step(self, state): return {}
                def _edges(self, g):
                    g.add_edge(START, "one")
                    g.add_conditional_edges("one", fan)
                    g.add_edge("two", END)
                def build(self):
                    w = StateGraph(dict)
                    w.add_node("one", self.one)
                    w.add_node("two", self.two_step)
                    self._edges(w)
                    return w
            small = StateGraph(dict).add_node("s", f).add_edge(START, "s").add_edge("s", END).compile()
            """,
        "src/pkg/b.py": """
            from langchain.agents import create_agent
            from langgraph.func import entrypoint, task
            TOOLS = [search, fetch]
            agent = create_agent("openai:gpt", TOOLS)
            @task
            def think(q): return llm.invoke(q)
            @task()
            def act(q): return 1
            def step(q): return act(q)
            @entrypoint()
            def flow(q):
                think(q).result()
                return step(q)
            """,
    }
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "src", "pkg"))
        for name, text in files.items():
            with open(os.path.join(d, name), "w", encoding="utf-8") as fh:
                fh.write(textwrap.dedent(text))

        def edges(g: dict) -> set:
            return {(e["source"], e["target"]) for e in g["edges"]}

        m = static_model(d, "src.pkg.a:small", "", {})
        assert m
        g = {x["name"]: x for x in m["graphs"]}
        assert m["graphs"][0]["name"] == "small" and edges(g["small"]) == {(START, "s"), ("s", END)}, g["small"]
        assert [n["name"] for n in g["big_graph"]["nodes"]] == ["{n.name}"], g["big_graph"]["nodes"]
        assert edges(g["big_graph"]) == {("{n.name}", END)} and "run time" in g["big_graph"]["notes"][0]
        assert edges(g["build"]) == {(START, "one"), ("one", "two"), ("one", END), ("two", END)}, g["build"]["edges"]
        assert g["build"]["nodes"][0]["writes"] == ["k"] and g["build"]["nodes"][1]["func"]["qualname"] == "two_step"
        assert edges(g["agent"]) == {(START, "model"), ("model", "tools"), ("model", END), ("tools", "model")}
        assert [e["extra"]["tool"] for e in g["agent"]["nodes"][1]["events"]] == ["search", "fetch"]
        assert edges(g["flow"]) == {(START, "flow"), ("flow", "think"), ("flow", "act"), ("flow", END)}
        kinds = {n["name"]: [e["kind"] for e in n["events"]] for n in g["flow"]["nodes"]}
        assert kinds == {"flow": [], "think": ["llm"], "act": []}, kinds


if __name__ == "__main__":
    _demo()
