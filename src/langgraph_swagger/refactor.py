"""Trace gaps and refactoring candidates, from model.json + the source AST only.

``attach(model, root)`` adds two keys to the model:

* ``gaps``: what the map could not draw, after taking out code the agent never
  uses (files nothing imports, functions nothing calls). Each remaining gap has
  a reason; the Map shows them as one line, hidden at zero.
* ``refactor``: candidates a reader can act on (remove / fix), each proved by a
  rule that only fires when every guard passes. Missing a candidate is allowed;
  showing a wrong one is not. Rules a repo's shape keeps from judging are listed
  in ``silenced`` so zero never reads as "nothing to do".

No import, no run, no LLM. Static-mode maps (import failed) skip the rules that
need the runtime picture (tool bindings, edges) and say so.
"""

from __future__ import annotations

import ast
import collections
import datetime
import json
import os
import re
from typing import Any

from langgraph_swagger.views import display_name

SKIP = {
    ".venv",
    "venv",
    "node_modules",
    ".git",
    "__pycache__",
    "build",
    "dist",
    "site-packages",
    ".claude",
}
SIDE = {
    "tests",
    "test",
    "scripts",
    "docs",
    "frontend",
    "examples",
}  # not the agent; their refs still count
IGNORE_FILE = os.path.join(".langgraph-swagger", "refactor-ignore.json")
INV = re.compile(r"^a?(invoke|stream)$")

# rule id -> (group, Korean title, what it proves) : the UI and GUIDE use the same words
RULES = {
    "unreachable_node": (
        "remove",
        "도달 불가 노드",
        "START 에서 어떤 경로·분기·Command(goto)·Send 로도 도달하지 않습니다. LangGraph 는 도달하지 않는 노드를 실행하지 않습니다.",
    ),
    "unused_tool": (
        "remove",
        "미사용 tool",
        "어떤 LLM 에도 bind 되지 않고, 어떤 노드도 호출하지 않으며, 코드·설정 어디에도 이름이 없습니다.",
    ),
    "field_unused": (
        "remove",
        "미사용 state 필드",
        "선언 외에는 코드·설정 어디에도 이름이 없습니다.",
    ),
    "field_written_never_read": (
        "remove",
        "읽기 없는 state 필드",
        "쓰는 곳은 있는데 읽는 곳(노드·API 응답 포함)이 없습니다.",
    ),
    "field_read_never_written": (
        "fix",
        "쓰기 없는 state 필드",
        "읽는 곳은 있는데 쓰는 노드·API 입력·기본값이 없어 항상 비어 있습니다.",
    ),
    "dead_route_key": (
        "remove",
        "반환되지 않는 분기 키",
        "분기 표의 키인데 라우터의 어떤 return 도 이 값을 내지 않습니다.",
    ),
    "duplicate": (
        "fix",
        "중복 노드 함수·프롬프트",
        "본문 AST 가 완전히 같거나, 120자 넘는 프롬프트 문자열이 완전히 같습니다.",
    ),
    "pass_through": (
        "remove",
        "통과 전용 노드",
        "본문이 return {}·pass·return None 뿐이고 분기·interrupt·join 지점이 아닙니다.",
    ),
    "subagent_never_invoked": (
        "remove",
        "미연결 sub-agent",
        "이 StateGraph 가 있는 파일을 에이전트 코드 어디서도 import 하지 않습니다.",
    ),
    "hitl_no_resume": (
        "fix",
        "재개 불가 HITL",
        "interrupt() 가 있는데 checkpointer 가 프로젝트 어디에도 없어 멈춘 뒤 이어서 실행할 수 없습니다.",
    ),
    "http_no_error_handling": (
        "fix",
        "예외 처리 없는 HTTP",
        "HTTP 호출이 그 함수와 호출 경로 어디에서도 try/except·재시도 밖입니다. 백엔드 오류가 그래프 실패로 이어집니다.",
    ),
    "dead_branch": (
        "remove",
        "항상 거짓인 조건",
        "조건이 상수 거짓이거나, 거짓으로 한 번만 정한 대문자 상수라 안쪽 코드가 실행되지 않습니다.",
    ),
    "function_nothing_calls": (
        "remove",
        "호출되지 않는 함수",
        "이 이름을 호출·참조하거나 문자열로 쓰는 곳이 프로젝트 어디에도 없습니다.",
    ),
}
# rules a static-mode map cannot back: tool bindings and edges come from the runtime
STATIC_OFF = {
    "unreachable_node",
    "unused_tool",
    "dead_route_key",
    "pass_through",
    "http_no_error_handling",
}


# --------------------------------------------------------------------------- the repo index
class Repo:
    """Every .py file of the agent parsed once, plus the name indexes the rules share."""

    def __init__(self, model: dict, root: str, exclude: tuple = (), imports: tuple = ()) -> None:
        self.m, self.root, self.imports = model, root, imports
        self.files: list[str] = []
        self.side: list[str] = []
        cfg: list[str] = []
        for d, ds, fs in os.walk(root):
            rel_d = os.path.relpath(d, root)
            ds[:] = [x for x in ds if x not in SKIP and not x.startswith(".")]
            top = rel_d.split(os.sep)[0]
            for f in fs:
                p = os.path.normpath(os.path.join(rel_d, f)).replace(os.sep, "/")
                if any(p == e.strip("/") or p.startswith(e.strip("/") + "/") for e in exclude):
                    (self.side if f.endswith(".py") else []).append(p)
                    continue
                if f.endswith(".py"):
                    test = f.startswith("test_") or f.endswith("_test.py") or f == "conftest.py"
                    (self.side if test or top in SIDE else self.files).append(p)
                elif (
                    f.endswith((".yaml", ".yml", ".json", ".toml", ".ini", ".cfg"))
                    and top not in SIDE
                ):
                    full = os.path.join(d, f)
                    try:
                        if os.path.getsize(full) < 2_000_000:
                            with open(full, encoding="utf-8", errors="ignore") as fh:
                                cfg.append(fh.read())
                    except OSError:
                        pass
        self.cfg = "\n".join(cfg)
        self.T: dict[str, ast.Module | None] = {f: self._parse(f) for f in self.files}
        self.mod_of = {f: f[:-3].replace("/", ".").removesuffix(".__init__") for f in self.files}
        self.file_of = {m: f for f, m in self.mod_of.items()}
        self.lgjson = os.path.exists(os.path.join(root, "langgraph.json"))
        self.static = bool(model["meta"].get("static"))
        self._index()
        self.IMP = {f: self._imports(f) for f in self.files}
        self.closure = self._closure()

    def _parse(self, rel: str) -> ast.Module | None:
        try:
            with open(os.path.join(self.root, rel), encoding="utf-8") as fh:
                return ast.parse(fh.read())
        except (OSError, SyntaxError, ValueError, UnicodeDecodeError):
            return None

    def in_cfg(self, name: str) -> bool:
        return (
            bool(name)
            and re.search(r"(?<![\w-])" + re.escape(name) + r"(?![\w-])", self.cfg) is not None
        )

    def _index(self) -> None:
        C = collections.Counter
        self.names, self.attrs, self.strs = C(), C(), C()
        self.attr_ctx: dict = collections.defaultdict(C)
        self.sub_ctx: dict = collections.defaultdict(C)
        self.get_keys, self.dict_keys, self.kwargs, self.stores = C(), C(), C(), C()
        self.dyn_keys: set = set()
        self.dyn_self_prefix: set = set()
        self.dyn_mod_prefix: set = set()
        self.dyn_import_prefix: set = set()
        self.globals_mods: set = set()
        self.dict_kw_keys: C = C()  # {"checkpointer": ...} passed as **opts
        self.refs: dict = collections.defaultdict(list)  # name -> [(file, enclosing qualname)]
        self.fns: dict = {}  # file -> [FunctionDef]
        # names bound to re.compile(...) anywhere, plus loop variables over them: `.search` on
        # those is a regex call, never a project method of the same name
        self._regex = {"re", "regex"}
        self._regex_fns: set = set()  # functions returning re.compile(...)
        for t in self.T.values():
            for n in _walk(t) if t else ():
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    rets = [
                        r.value for r in n.body if isinstance(r, ast.Return) and r.value is not None
                    ]
                    if rets and all(
                        isinstance(v, ast.Call) and getattr(v.func, "attr", "") == "compile"
                        for v in rets
                    ):
                        self._regex_fns.add(n.name)
        for t in self.T.values():
            for n in _walk(t) if t else ():
                if (
                    isinstance(n, ast.Assign)
                    and isinstance(n.value, ast.Call)
                    and getattr(n.value.func, "attr", "") == "compile"
                ):
                    self._regex |= {tg.id for tg in n.targets if isinstance(tg, ast.Name)}
        for t in self.T.values():
            for n in _walk(t) if t else ():
                if (
                    isinstance(n, (ast.For, ast.comprehension))
                    and isinstance(n.target, ast.Name)
                    and isinstance(n.iter, (ast.Tuple, ast.List))
                    and n.iter.elts
                    and all(isinstance(e, ast.Name) and e.id in self._regex for e in n.iter.elts)
                ):
                    self._regex.add(n.target.id)
        for f, t in self.T.items():
            if t is None:
                continue
            mod_alias = self._module_aliases(t)
            self.fns[f] = [
                n for n in _walk(t) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
            ]
            self._refs(f, t, "")
            for n in _walk(t):
                if isinstance(n, ast.Name):
                    if isinstance(n.ctx, ast.Load):
                        self.names[n.id] += 1
                    else:
                        self.stores[n.id] += 1
                elif isinstance(n, ast.Attribute):
                    self.attrs[n.attr] += 1
                    store = isinstance(n.ctx, ast.Store)
                    self.attr_ctx[n.attr]["store" if store else "load"] += 1
                    if store:
                        self.stores[n.attr] += 1
                elif (
                    isinstance(n, ast.Subscript)
                    and isinstance(n.slice, ast.Constant)
                    and isinstance(n.slice.value, str)
                ):
                    self.sub_ctx[n.slice.value][
                        "store" if isinstance(n.ctx, ast.Store) else "load"
                    ] += 1
                elif isinstance(n, ast.Dict):
                    for k in n.keys:
                        if isinstance(k, ast.Constant) and isinstance(k.value, str):
                            self.dict_keys[k.value] += 1
                        elif isinstance(k, ast.JoinedStr):
                            self.dyn_keys.add(_fprefix(k))
                elif isinstance(n, ast.Constant) and isinstance(n.value, str):
                    self.strs[n.value] += 1
                elif isinstance(n, ast.Global):
                    for g in n.names:
                        self.stores[g] += 1
                elif isinstance(n, ast.Call):
                    self._call(f, n, mod_alias)

    def _module_aliases(self, t: ast.Module) -> set:
        out = set()
        tops = {m.split(".")[0] for m in self.file_of} if hasattr(self, "file_of") else set()
        for n in _walk(t):
            if isinstance(n, ast.Import):
                out |= {
                    (a.asname or a.name.split(".")[0])
                    for a in n.names
                    if a.name.split(".")[0] in tops
                }
            elif isinstance(n, ast.ImportFrom) and n.module:
                out |= {
                    (a.asname or a.name) for a in n.names if f"{n.module}.{a.name}" in self.file_of
                }
        return out

    def _call(self, f: str, n: ast.Call, mod_alias: set) -> None:
        fn = n.func
        for kw in n.keywords:
            if kw.arg:
                self.kwargs[kw.arg] += 1
            elif isinstance(kw.value, ast.Dict):
                self.dict_kw_keys.update(
                    k.value for k in kw.value.keys if isinstance(k, ast.Constant)
                )
        if (
            isinstance(fn, ast.Attribute)
            and fn.attr in ("get", "pop", "setdefault")
            and n.args
            and _cstr(n.args[0])
        ):
            self.get_keys[n.args[0].value] += 1
        name = getattr(fn, "id", getattr(fn, "attr", ""))
        if (
            isinstance(fn, ast.Name)
            and fn.id in ("getattr", "hasattr", "setattr")
            and len(n.args) > 1
        ):
            a1 = n.args[1]
            if _cstr(a1):
                self.get_keys[a1.value] += 1
            else:
                pre = _fprefix(a1) if isinstance(a1, ast.JoinedStr) else _binprefix(a1)
                recv = n.args[0]
                if isinstance(recv, ast.Name) and recv.id in mod_alias:
                    self.dyn_mod_prefix.add(pre)  # functions of a project module
                else:
                    self.dyn_self_prefix.add(pre)  # methods of some project object
        if name in ("import_module", "__import__"):
            a0 = n.args[0] if n.args else None
            if isinstance(a0, ast.JoinedStr):
                self.dyn_import_prefix.add(_fprefix(a0))
            elif not _cstr(a0):
                self.dyn_import_prefix.add(_binprefix(a0) if a0 is not None else "")
        if name == "globals" or name == "vars" and not n.args:
            self.globals_mods.add(f)

    def _refs(self, f: str, node: ast.AST, fn: str) -> None:
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                for d in getattr(ch, "decorator_list", []):
                    self._refs(f, d, fn)
                self._refs(f, ch, (fn + "." if fn else "") + ch.name)
                continue
            if isinstance(ch, ast.Name) and isinstance(ch.ctx, ast.Load):
                self.refs[ch.id].append((f, fn))
            elif isinstance(ch, ast.Attribute):
                v = ch.value
                regex = (isinstance(v, ast.Name) and v.id in self._regex) or (
                    isinstance(v, ast.Call) and getattr(v.func, "id", "") in self._regex_fns
                )
                if not regex:
                    self.refs[ch.attr].append((f, fn, v.id if isinstance(v, ast.Name) else ""))
            elif (
                isinstance(ch, ast.Constant)
                and isinstance(ch.value, str)
                and ch.value.isidentifier()
            ):
                self.refs[ch.value].append((f, fn))
            self._refs(f, ch, fn)

    def _imports(self, f: str) -> set:
        res: set = set()
        t = self.T.get(f)
        if t is None:
            return res
        pkg = (
            self.mod_of[f].split(".")
            if f.endswith("__init__.py")
            else self.mod_of[f].split(".")[:-1]
        )
        mods: set = set()
        for n in _walk(t):
            if isinstance(n, ast.Import):
                mods |= {a.name for a in n.names}
            elif isinstance(n, ast.ImportFrom):
                base = n.module or ""
                if n.level:
                    base = ".".join(pkg[: len(pkg) - n.level + 1] + ([base] if base else []))
                mods.add(base)
                mods |= {f"{base}.{a.name}" for a in n.names}
            elif (
                isinstance(n, ast.Call)
                and getattr(n.func, "attr", getattr(n.func, "id", ""))
                in ("import_module", "__import__")
                and n.args
                and _cstr(n.args[0])
            ):
                mods.add(n.args[0].value)
        for m in mods:
            p = m.split(".")
            for i in range(len(p), 0, -1):  # a module and its parent packages get imported
                if ".".join(p[:i]) in self.file_of:
                    res.add(self.file_of[".".join(p[:i])])
        return res

    def _closure(self) -> set:
        m = self.m
        # a graph nothing links (kind orphan: a static map lists unimported builders too) is not a root
        live = [g for g in m["graphs"] if g.get("kind") != "orphan"]
        roots = {g["built_at"]["file"] for g in live if g.get("built_at")}
        roots |= {e["file"] for e in m.get("entrypoints", []) if e.get("file")}
        for g in live:
            for n in g["nodes"]:
                fl = (n.get("func") or {}).get("file")
                if fl:
                    roots.add(fl)
        tgt = (m["meta"].get("target") or "").split(":")[0]
        if tgt in self.file_of:
            roots.add(self.file_of[tgt])
        for imp in self.imports:
            if imp in self.file_of:
                roots.add(self.file_of[imp])
        out: set = set()
        st = [r for r in roots if r in self.T]
        while st:
            f = st.pop()
            if f in out:
                continue
            out.add(f)
            st += self.IMP.get(f, ())
        return out

    # helpers the rules share
    def fn_ast(self, file: str | None, line: int | None, name: str = "") -> Any:
        for n in self.fns.get(file or "", ()):
            if n.lineno == line or (name and n.name == name and line and abs(n.lineno - line) <= 3):
                return n
        return None

    def guarded(self, file: str, line: int) -> bool | None:
        """True when the line sits in a try body, under a retry decorator, or in contextlib.suppress."""
        t = self.T.get(file)
        if t is None:
            return None
        for n in _walk(t):
            if (
                isinstance(n, ast.Try)
                and n.handlers
                and any(b.lineno <= line <= (b.end_lineno or b.lineno) for b in n.body)
            ):
                return True
            if isinstance(n, (ast.With, ast.AsyncWith)) and n.lineno <= line <= (
                n.end_lineno or n.lineno
            ):
                if any("suppress" in ast.unparse(i.context_expr) for i in n.items):
                    return True
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.lineno <= line <= (
                n.end_lineno or n.lineno
            ):
                if any(re.search(r"retry|backoff", ast.unparse(d)) for d in n.decorator_list):
                    return True
        return False


_WALK: dict = {}


def _walk(t: Any) -> list:
    """ast.walk of a module tree, computed once per build (the rules walk every tree many times)."""
    got = _WALK.get(id(t))
    if got is None or got[0] is not t:
        got = _WALK[id(t)] = (t, list(ast.walk(t)))
    return got[1]


def _cstr(n: Any) -> bool:
    return isinstance(n, ast.Constant) and isinstance(n.value, str)


def _fprefix(j: ast.JoinedStr) -> str:
    return j.values[0].value if j.values and _cstr(j.values[0]) else ""


def _binprefix(n: Any) -> str:
    """'tp.plugins.' + name -> 'tp.plugins.'; anything else -> '' (matches everything)."""
    while isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
        n = n.left
    return n.value if _cstr(n) else ""


# --------------------------------------------------------------------------- gaps
GAP_REASON = {
    "dynamic route": "분기 함수의 반환값을 코드만으로 정하지 못했습니다.",
    "state_route": "분기 함수가 state 값을 그대로 돌려줍니다. 어디로 갈지는 실행 중에 정해집니다.",
    "goto": "Command(goto) 목적지를 실행 중에 state 값으로 정합니다. 실행하지 않고는 알 수 없습니다.",
    "send": "Send 목적지를 실행 중에 state 값으로 정합니다.",
    "tool_by_name": "LLM 이 선택한 tool 을 이름으로 찾아 실행합니다. 실행 중에 정해집니다.",
    "call": "이 호출을 하는 노드를 추적하지 못했습니다.",
    "graph": "StateGraph 를 만들지만 지도의 어느 그래프와도 이어지지 않았습니다.",
    "route": "그래프를 쓰는 API 파일인데 빌드 때 import 하지 않았습니다. --import 로 넘기면 그립니다.",
    "depth": "호출 추적 깊이 한도에 도달해 중단했습니다.",
}


UNRESOLVED_KO = {
    "invoke on unresolved receiver": "호출하는 객체가 무엇인지 코드만으로 정하지 못했습니다.",
    "state passed to unresolved callee": "state 를 넘겨받는 함수를 코드만으로 정하지 못했습니다.",
    "on library object": "라이브러리 객체의 메서드라 내부를 추적하지 않았습니다.",
    "not a project function": "노드 함수가 프로젝트 코드 밖에 있습니다.",
    "static analysis could not resolve": "정적 분석이 노드 함수를 찾지 못했습니다.",
}


def _why_unused(
    repo: Repo, f: str, qual: str, depth: int = 0, stack: frozenset = frozenset()
) -> str | None:
    """DEAD (no caller) / OUT (callers only outside the agent) / API (called from entry-point
    code, not a node) / None (in use, or cannot tell)."""
    parts = qual.split(".")
    rs = [r for r in repo.refs.get(parts[-1], []) if not (r[0] == f and r[1].startswith(qual))]
    t = repo.T.get(f)
    is_method = (
        len(parts) > 1
        and t is not None
        and any(isinstance(n, ast.ClassDef) and n.name == parts[-2] for n in t.body)
    )
    if is_method:
        # class-aware: inside its own class a method is reached through self/cls; `self._client.search`
        # there is another object's method. (Regex `.search` calls never enter refs: see _refs.)
        own = parts[-2]
        rs = [
            r
            for r in rs
            if not (
                r[0] == f
                and r[1].startswith(own + ".")
                and len(r) > 2
                and r[2] not in ("self", "cls", own)
            )
        ]
    stack = stack | {(f, qual)}
    got = _judge(repo, rs, depth, stack)
    if got is None and is_method:  # still unsure: judge the class itself
        crs = [
            r
            for r in repo.refs.get(parts[-2], [])
            if not (r[0] == f and r[1].startswith(".".join(parts[:-1])))
        ]
        got = _judge(repo, crs, depth, stack)
    return got


def _judge(repo: Repo, rs: list, depth: int, stack: frozenset = frozenset()) -> str | None:
    if not rs:
        return "DEAD"
    if depth > 6:
        return None
    entry = {e["file"] for e in repo.m.get("entrypoints", []) if e.get("file")}
    kinds = set()
    for rf, rfn, *_ in rs:
        if rf not in repo.closure:
            kinds.add("OUT")
        elif not rfn:
            kinds.add("LIVE")
        elif (rf, rfn) in stack:
            kinds.add("DEAD")  # a call back into the chain being judged adds no caller
        else:
            k = _why_unused(repo, rf, rfn, depth + 1, stack)
            kinds.add(
                k if k in ("DEAD", "OUT") else ("API" if rf in entry or k == "API" else "LIVE")
            )
    for verdict, allowed in (
        ("DEAD", {"DEAD"}),
        ("OUT", {"DEAD", "OUT"}),
        ("API", {"DEAD", "OUT", "API"}),
    ):
        if kinds <= allowed:
            return verdict
    return None


def gaps(repo: Repo) -> dict:
    a = repo.m["audit"]
    items: list[dict] = []
    outside = collections.Counter()
    api: list[dict] = []
    graph_files = {g["built_at"]["file"] for g in repo.m["graphs"] if g.get("built_at")}
    tgt = repo.file_of.get((repo.m["meta"].get("target") or "").split(":")[0])
    route_imports_graph = {}
    for r in a.get("route_files_not_imported", []):
        seen, st = set(), [r["file"]]
        while st:
            f = st.pop()
            if f not in seen:
                seen.add(f)
                st += repo.IMP.get(f, ())
        route_imports_graph[r["file"]] = bool(seen & (graph_files | {tgt}) - {r["file"]})
    for s in a["invoke_sites"]:
        if (
            s["reached"] or repo.static
        ):  # a static map never follows calls: no per-call gaps to claim
            continue
        if s["file"] in route_imports_graph:
            if route_imports_graph[s["file"]]:
                continue  # counted once below, as the route file
            outside["다른 앱의 API 파일"] += 1
            continue
        if s["file"] not in repo.closure:
            outside["에이전트가 import 하지 않는 파일"] += 1
            continue
        k = _why_unused(repo, s["file"], s["function"]) if s["function"] != "<module>" else None
        if k == "DEAD":
            outside["호출되지 않는 함수"] += 1
        elif k == "OUT":
            outside["지도 밖 코드만 호출하는 함수"] += 1
        elif k == "API":
            api.append(
                {"file": s["file"], "line": s["line"], "call": s["call"], "function": s["function"]}
            )
        else:
            items.append(
                {
                    "kind": "call",
                    "file": s["file"],
                    "line": s["line"],
                    "what": s["call"],
                    "function": s["function"],
                    "reason": GAP_REASON["call"],
                    "runtime": False,
                }
            )
    for gsite in a["graph_sites"]:
        if gsite["mapped"]:
            continue
        if gsite["file"] not in repo.closure:
            outside["에이전트가 import 하지 않는 파일"] += 1
            continue
        items.append(
            {
                "kind": "graph",
                "file": gsite["file"],
                "line": gsite["line"],
                "what": "StateGraph(...)",
                "reason": GAP_REASON["graph"],
                "runtime": False,
            }
        )
    tools_by_graph = collections.defaultdict(set)
    for t in repo.m["tools"]:
        for b in t["bound_by"]:
            tools_by_graph[b.split(" › ")[0]].add(t["name"])
    for u in a["unresolved"]:
        r, w = u.get("reason", ""), u.get("what", "")
        it = {
            "kind": "unresolved",
            "file": u.get("file"),
            "line": u.get("line"),
            "what": w,
            "graph": u.get("graph"),
            "node": u.get("node"),
            "runtime": False,
        }
        if "dynamic route" in r:
            continue  # taken from the edges below, with the router's own place
        elif "Command(goto)" in r:
            it.update(reason=GAP_REASON["goto"], runtime=True)
        elif w.startswith("Send(") or "Send target" in r:
            it.update(reason=GAP_REASON["send"], runtime=True)
        elif re.search(r"\btools?(_\w+)?(\[[^\]]*\])?\.a?(invoke|run)\b", w):
            it.update(
                reason=GAP_REASON["tool_by_name"],
                runtime=True,
                candidates=sorted(tools_by_graph.get(u.get("graph"), ())),
            )
        elif "dynamic state field" in r:
            it.update(reason="state 필드 이름을 실행 중에 정합니다.", runtime=True)
        else:
            it["reason"] = next((ko for en, ko in UNRESOLVED_KO.items() if en in r), r + ".")
        items.append(it)
    for g in repo.m["graphs"]:
        for e in g["edges"]:
            if e["target"] != "?":
                continue
            fn = (e.get("branch") or {}).get("func") or {}
            params = (fn.get("sig") or {}).get("params") or [{}]
            p0 = re.escape(params[0].get("name") or "state")
            rets = [c.get("returns", "") for c in e.get("conds", [])]
            from_state = rets and all(
                re.match(rf"\s*(\[\s*)?(Send\(|{p0}\s*(\[|\.get\(|\.))", x) for x in rets
            )
            send = any("Send(" in x for x in rets)
            items.append(
                {
                    "kind": "route",
                    "file": fn.get("file"),
                    "line": fn.get("line"),
                    "what": f"{fn.get('qualname') or 'router'} → "
                    + (", ".join(x for x in rets if x)[:80] or "?"),
                    "graph": g["id"],
                    "node": e["source"],
                    "reason": GAP_REASON[
                        "send" if send else "state_route" if from_state else "dynamic route"
                    ],
                    "runtime": bool(from_state),
                    "candidates": sorted(
                        {
                            x["target"]
                            for x in g["edges"]
                            if x["source"] == e["source"] and x["target"] != "?"
                        }
                    ),
                }
            )
    for r in a.get("route_files_not_imported", []):
        if route_imports_graph.get(r["file"]):
            mod = repo.mod_of.get(r["file"], r["file"])
            items.append(
                {
                    "kind": "import",
                    "file": r["file"],
                    "line": r["line"],
                    "what": f"--import {mod}",
                    "reason": GAP_REASON["route"],
                    "runtime": False,
                }
            )
        else:
            outside["다른 앱의 API 파일"] += 1
    for t in a.get("truncated", []):
        items.append(
            {
                "kind": "depth",
                "file": t.get("file"),
                "line": t.get("line"),
                "what": t.get("function", ""),
                "reason": GAP_REASON["depth"],
                "runtime": False,
            }
        )
    return {
        "count": len(items),
        "items": items,
        "outside": dict(outside),
        "api_calls": api,
        "static": repo.static,
    }


# --------------------------------------------------------------------------- rules
def rules(repo: Repo) -> tuple[list[dict], list[dict]]:
    m = repo.m
    out: list[dict] = []
    silenced: list[dict] = []

    def hit(
        rule: str,
        target: str,
        file: Any,
        line: Any,
        why: str,
        evidence: list | None = None,
        goto: dict | None = None,
        risk: bool = False,
    ) -> None:
        out.append(
            {
                "rule": rule,
                "group": RULES[rule][0],
                "title": RULES[rule][1],
                "target": target,
                "file": file,
                "line": line,
                "why": why,
                "evidence": evidence or [],
                "goto": goto,
                "risk": risk,
            }
        )

    def quiet(rule: str, why: str) -> None:
        silenced.append({"rule": rule, "title": RULES[rule][1], "why": why})

    if repo.static:
        for r in sorted(STATIC_OFF):
            quiet(
                r,
                "정적 분석 지도라 tool 연결·경로를 실행 시점 그대로 확인하지 못했습니다. 이 규칙은 판단하지 않았습니다.",
            )
    run = lambda r: r not in STATIC_OFF or not repo.static  # noqa: E731

    # ---- unreachable nodes
    if run("unreachable_node"):
        off = 0
        for g in m["graphs"]:
            computed = (
                any(e["target"] == "?" for e in g["edges"])
                or any(
                    "Command(goto)" in u.get("reason", "") or "Send" in u.get("what", "")
                    for n in g["nodes"]
                    for u in n.get("unresolved", [])
                )
                or any(
                    e["kind"] == "send" and not (e.get("extra") or {}).get("goto")
                    for n in g["nodes"]
                    for e in n["events"]
                )
            )
            adj = collections.defaultdict(set)
            for e in g["edges"]:
                adj[e["source"]].add(e["target"])
            seen, st = set(), ["__start__"]
            while st:
                c = st.pop()
                if c not in seen:
                    seen.add(c)
                    st += adj[c]
            lost = [n for n in g["nodes"] if n["name"] not in seen]
            if lost and computed:
                off += 1
                continue
            for n in lost:
                fn = n.get("func") or {}
                where = (
                    (fn.get("file"), fn.get("line"))
                    if fn.get("file")
                    else _add_node_site(repo, g, n["name"])
                )
                hit(
                    "unreachable_node",
                    n["name"],
                    *where,
                    RULES["unreachable_node"][2],
                    [
                        f"그래프 {display_name(g)} 의 경로 {len(g['edges'])}개 중 이 노드로 들어오는 경로 0"
                    ],
                    {"tab": "map", "graph": g["id"], "node": n["name"]},
                )
        if off:
            quiet(
                "unreachable_node",
                f"그래프 {off}개에 실행 중 정해지는 goto·Send·분기가 있어 그 그래프는 판단하지 않았습니다.",
            )

    # ---- unused tools
    if run("unused_tool"):
        for t in m["tools"]:
            if t["bound_by"] or t["called_by"]:
                continue
            fn = t.get("func") or {}
            if not fn.get("file"):
                continue
            var = (t.get("defined_as") or "").split(".")[-1] or t["name"]
            if (
                repo.names[var]
                or repo.attrs[var]
                or repo.strs[t["name"]]
                or repo.in_cfg(t["name"])
                or fn["file"] in repo.globals_mods
            ):
                continue
            hit(
                "unused_tool",
                t["name"],
                fn["file"],
                fn.get("line"),
                RULES["unused_tool"][2],
                ["bind_tools 0곳", "노드 호출 0곳", f"이름 '{t['name']}' 코드·설정 0곳"],
                {"tab": "parts", "cseg": "tool", "tool": t["name"]},
            )

    # ---- state fields
    _fields(repo, hit, quiet)

    # ---- dead route keys
    if run("dead_route_key"):
        for g in m["graphs"]:
            by_src = collections.defaultdict(list)
            for e in g["edges"]:
                if e["kind"] == "conditional":
                    by_src[e["source"]].append(e)
            for src, es in by_src.items():
                conds = [c for e in es for c in e.get("conds", [])]
                if any(e["target"] == "?" for e in es) or any(
                    c.get("from_state") or not c.get("targets") for c in conds
                ):
                    continue
                for e in es:
                    if e.get("unreachable_by_code"):
                        fn = (es[0].get("branch") or {}).get("func") or {}
                        hit(
                            "dead_route_key",
                            f"{src}:{e.get('label')}",
                            fn.get("file"),
                            fn.get("line"),
                            f"라우터가 '{e.get('label')}' 을 반환하는 return 이 없습니다 (→ {e['target']}).",
                            [
                                f"return {len(conds)}개 모두 상수",
                                f"'{e.get('label')}' 을 내는 return 0",
                            ],
                            {"tab": "map", "graph": g["id"], "node": src},
                        )

    _duplicates(repo, hit)
    if run("pass_through"):
        _pass_through(repo, hit)

    # ---- sub-agents nothing imports
    for gs in m["audit"]["graph_sites"]:
        if gs["mapped"] or gs["file"] in repo.closure or gs["file"] not in repo.T:
            continue
        if repo.lgjson:
            quiet(
                "subagent_never_invoked",
                "langgraph.json 이 있어 플랫폼이 그래프를 직접 불러올 수 있습니다.",
            )
            break
        if any(repo.mod_of[gs["file"]].startswith(p) for p in repo.dyn_import_prefix):
            continue
        hit(
            "subagent_never_invoked",
            gs["file"],
            gs["file"],
            gs["line"],
            RULES["subagent_never_invoked"][2],
            ["에이전트 import 그래프에 없음", "importlib 동적 import 접두어와 안 맞음"],
        )

    # ---- HITL with no checkpointer
    hitl = [
        (f, n.lineno)
        for f, t in repo.T.items()
        if t is not None and f in repo.closure
        for n in _walk(t)
        if isinstance(n, ast.Call)
        and getattr(n.func, "id", getattr(n.func, "attr", "")) == "interrupt"
    ]
    has_cp = (
        repo.kwargs["checkpointer"]
        or repo.dict_kw_keys["checkpointer"]
        or repo.dict_keys["checkpointer"]
        or repo.in_cfg("checkpointer")
    )
    if hitl and not has_cp:
        if repo.lgjson:
            quiet(
                "hitl_no_resume",
                "langgraph.json 이 있어 플랫폼이 checkpointer 를 넣어줄 수 있습니다.",
            )
        else:
            f, ln = hitl[0]
            hit(
                "hitl_no_resume",
                f"interrupt {len(hitl)}곳",
                f,
                ln,
                RULES["hitl_no_resume"][2],
                ["checkpointer= 0곳", f"interrupt() {len(hitl)}곳"],
            )

    if run("http_no_error_handling"):
        _http(repo, hit)
    _dead_branches(repo, hit)
    _uncalled(repo, hit, quiet)
    return out, silenced


def _add_node_site(repo: Repo, g: dict, name: str) -> tuple:
    """Where add_node("name", ...) is, for nodes whose function is not project code (ToolNode)."""
    f = (g.get("built_at") or {}).get("file")
    for n in _walk(repo.T.get(f)) if repo.T.get(f) else ():
        if (
            isinstance(n, ast.Call)
            and getattr(n.func, "attr", "") == "add_node"
            and n.args
            and _cstr(n.args[0])
            and n.args[0].value == name
        ):
            return f, n.lineno
    return None, None


def _fields(repo: Repo, hit: Any, quiet: Any) -> None:
    m = repo.m
    api_inputs = {f for ep in m.get("entrypoints", []) for f in ep.get("state_inputs", [])}
    decl = {}
    names = {s["name"] for s in m["schemas"].values()}
    for f, t in repo.T.items():
        if t is None:
            continue
        for n in _walk(t):
            if isinstance(n, ast.ClassDef) and n.name in names:
                for s in n.body:
                    if isinstance(s, ast.AnnAssign) and isinstance(s.target, ast.Name):
                        decl[(n.name, s.target.id)] = (f, s.lineno, s.value is not None)
    exported = _exported(repo)
    if "*" in exported:
        quiet(
            "field_written_never_read",
            "API 가 어느 그래프의 결과인지 모를 state 를 통째로 내보냅니다. 이 규칙은 판단하지 않았습니다.",
        )
    for sid, sch in m["schemas"].items():
        if sch["name"] in exported and "*" not in exported:
            quiet(
                "field_written_never_read",
                f"API 가 {sch['name']} state 를 통째로 내보냅니다. 이 schema 는 판단하지 않았습니다.",
            )
        for fl in sch["fields"]:
            nm = fl["name"]
            d = decl.get((sch["name"], nm))
            if not d or any(nm.startswith(p) for p in repo.dyn_keys):
                continue
            reads = repo.attr_ctx[nm]["load"] + repo.sub_ctx[nm]["load"] + repo.get_keys[nm]
            writes = (
                repo.attr_ctx[nm]["store"]
                + repo.sub_ctx[nm]["store"]
                + repo.dict_keys[nm]
                + repo.kwargs[nm]
                + (nm in api_inputs)
            )
            other = (
                repo.strs[nm]
                - repo.get_keys[nm]
                - repo.sub_ctx[nm]["load"]
                - repo.sub_ctx[nm]["store"]
                - repo.dict_keys[nm]
            )
            if other > 0 or repo.in_cfg(nm):
                continue
            target = f"{sch['name']}.{nm}"
            goto = {"tab": "state", "schema": sid, "field": nm}
            if reads == 0 and writes == 0:
                hit(
                    "field_unused",
                    target,
                    d[0],
                    d[1],
                    RULES["field_unused"][2],
                    ["읽기 0곳", "쓰기 0곳", "설정 0곳"],
                    goto,
                )
            elif reads == 0 and not ({"*", sch["name"]} & exported) and not fl.get("reducer"):
                hit(
                    "field_written_never_read",
                    target,
                    d[0],
                    d[1],
                    f"{writes}곳에서 쓰지만 읽는 곳이 없습니다 (API 응답 포함).",
                    [f"쓰기 {writes}곳", "읽기 0곳"],
                    goto,
                )
            elif (
                writes == 0
                and reads > 0
                and not d[2]
                and fl.get("default") in (None, "", "None")
                and nm not in api_inputs
            ):
                hit(
                    "field_read_never_written",
                    target,
                    d[0],
                    d[1],
                    RULES["field_read_never_written"][2],
                    [f"읽기 {reads}곳", "쓰기·API 입력·기본값 0"],
                    goto,
                )


def _exported(repo: Repo) -> set:
    """Schema names whose whole state leaves through the API ('*' when we cannot tell which)."""
    factory_schema = {}
    for f, t in repo.T.items():
        sg = (
            [
                c
                for c in _walk(t)
                if isinstance(c, ast.Call)
                and getattr(c.func, "id", getattr(c.func, "attr", "")) == "StateGraph"
                and c.args
            ]
            if t
            else []
        )
        for c in sg:  # the innermost function around StateGraph(Schema) is the graph factory
            fn = min(
                (
                    n
                    for n in repo.fns.get(f, ())
                    if n.lineno <= c.lineno <= (n.end_lineno or n.lineno)
                ),
                key=lambda n: (n.end_lineno or n.lineno) - n.lineno,
                default=None,
            )
            if fn is not None:
                factory_schema[fn.name] = ast.unparse(c.args[0]).split(".")[-1]
    exported: set = set()
    for t in (
        repo.T.values()
    ):  # outermost functions and methods that run a graph (a nested def is in their walk)
        lines = [
            c.lineno
            for c in (_walk(t) if t else ())
            if isinstance(c, ast.Call) and INV.match(getattr(c.func, "attr", ""))
        ]
        tops = [
            n
            for n in (t.body if t else [])
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
        ]
        tops += [
            m
            for c in (t.body if t else [])
            if isinstance(c, ast.ClassDef)
            for m in c.body
            if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef))
        ]
        for fn in tops:
            if not any(fn.lineno <= ln <= (fn.end_lineno or fn.lineno) for ln in lines):
                continue
            res_vars, factories = set(), set()
            for c in ast.walk(fn):
                if (
                    isinstance(c, ast.Assign)
                    and len(c.targets) == 1
                    and isinstance(c.targets[0], ast.Name)
                ):
                    v = c.value.value if isinstance(c.value, ast.Await) else c.value
                    if isinstance(v, ast.Call) and INV.match(getattr(v.func, "attr", "")):
                        res_vars.add(c.targets[0].id)
                if (
                    isinstance(c, ast.Call)
                    and isinstance(c.func, ast.Name)
                    and c.func.id in factory_schema
                ):
                    factories.add(factory_schema[c.func.id])
            for c in ast.walk(fn):
                whole = False
                if isinstance(c, ast.Return) and c.value is not None:
                    v = c.value.value if isinstance(c.value, ast.Await) else c.value
                    whole = (
                        (isinstance(v, ast.Name) and v.id in res_vars)
                        or (
                            isinstance(v, ast.Call)
                            and INV.match(getattr(v.func, "attr", "")) is not None
                        )
                        or (
                            isinstance(v, ast.Call)
                            and getattr(v.func, "id", "") in ("dict", "vars")
                            and v.args
                            and isinstance(v.args[0], ast.Name)
                            and v.args[0].id in res_vars
                        )
                    )
                if (
                    isinstance(c, ast.Call)
                    and getattr(c.func, "attr", "") in ("model_dump", "model_dump_json")
                    and isinstance(c.func.value, ast.Name)
                    and c.func.value.id in res_vars
                ):
                    whole = True
                if whole:
                    exported |= factories or {"*"}
    return exported


def _body(fn: Any) -> list:
    b = fn.body
    return b[1:] if b and isinstance(b[0], ast.Expr) and _cstr(getattr(b[0], "value", None)) else b


def _duplicates(repo: Repo, hit: Any) -> None:
    groups = collections.defaultdict(list)
    for g in repo.m["graphs"]:
        for n in g["nodes"]:
            fn = n.get("func") or {}
            a = repo.fn_ast(
                fn.get("file"), fn.get("line"), (fn.get("qualname") or "").split(".")[-1]
            )
            if a is None or len(_body(a)) < 2:
                continue
            key = ast.dump(
                ast.Module(body=_body(a), type_ignores=[]), annotate_fields=False
            ) + ast.dump(a.args, annotate_fields=False)
            if (fn["file"], a.lineno) not in [(x[1], x[2]) for x in groups[key]]:
                groups[key].append((n["name"], fn["file"], a.lineno, g["id"]))
    for mem in groups.values():
        if len(mem) > 1:
            hit(
                "duplicate",
                "=".join(x[0] for x in mem),
                mem[0][1],
                mem[0][2],
                f"노드 함수 {len(mem)}개의 본문이 글자 하나까지 같습니다 (AST 일치).",
                [f"{x[0]} · {x[1]}:{x[2]}" for x in mem],
                {"tab": "map", "graph": mem[0][3], "node": mem[0][0]},
            )
    pr = collections.defaultdict(list)
    for f, t in repo.T.items():
        if t is None or f not in repo.closure:
            continue
        for n in _walk(t):
            if isinstance(n, ast.Assign) and _cstr(n.value) and len(n.value.value) >= 120:
                pr[n.value.value] += [
                    (tg.id, f, n.lineno) for tg in n.targets if isinstance(tg, ast.Name)
                ]
    for mem in pr.values():
        if len(mem) > 1:
            hit(
                "duplicate",
                "=".join(x[0] for x in mem),
                mem[0][1],
                mem[0][2],
                f"프롬프트 {len(mem)}개가 완전히 같은 문자열입니다.",
                [f"{x[0]} · {x[1]}:{x[2]}" for x in mem],
            )


def _pass_through(repo: Repo, hit: Any) -> None:
    defs = collections.Counter(
        s.name
        for t in repo.T.values()
        if t
        for c in _walk(t)
        if isinstance(c, ast.ClassDef)
        for s in c.body
        if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef))
    )
    anchors: set = set()
    for t in repo.T.values():
        for n in _walk(t) if t else ():
            if isinstance(n, (ast.keyword, ast.Dict)):
                pairs = (
                    [(n.arg, n.value)]
                    if isinstance(n, ast.keyword)
                    else [(getattr(k, "value", None), v) for k, v in zip(n.keys, n.values)]
                )
                for k, v in pairs:
                    if k in ("interrupt_before", "interrupt_after") and isinstance(
                        v, (ast.List, ast.Tuple)
                    ):
                        anchors |= {e.value for e in v.elts if _cstr(e)}
    for g in repo.m["graphs"]:
        outs = collections.Counter(e["source"] for e in g["edges"])
        cond = {e["source"] for e in g["edges"] if e["kind"] == "conditional"}
        joins = {e["target"] for e in g["edges"] if e["kind"] == "join"}
        for n in g["nodes"]:
            fn = n.get("func") or {}
            a = repo.fn_ast(
                fn.get("file"), fn.get("line"), (fn.get("qualname") or "").split(".")[-1]
            )
            if a is None:
                continue
            b = _body(a)
            trivial = len(b) == 1 and (
                isinstance(b[0], ast.Pass)
                or (
                    isinstance(b[0], ast.Return)
                    and (
                        b[0].value is None
                        or (isinstance(b[0].value, ast.Dict) and not b[0].value.keys)
                        or (isinstance(b[0].value, ast.Constant) and b[0].value.value is None)
                    )
                )
            )
            if (
                trivial
                and defs[a.name] <= 1
                and n["name"] not in anchors | cond | joins
                and outs[n["name"]] <= 1
                and not n["events"]
            ):
                hit(
                    "pass_through",
                    n["name"],
                    fn["file"],
                    a.lineno,
                    RULES["pass_through"][2],
                    ["본문 1줄", "이벤트 0", "분기·interrupt·join 아님"],
                    {"tab": "map", "graph": g["id"], "node": n["name"]},
                )


def _http(repo: Repo, hit: Any) -> None:
    retry_nodes: set = set()
    for t in repo.T.values():
        for n in _walk(t) if t else ():
            if (
                isinstance(n, ast.Call)
                and getattr(n.func, "attr", "") == "add_node"
                and any(k.arg in ("retry", "retry_policy") for k in n.keywords)
                and n.args
                and _cstr(n.args[0])
            ):
                retry_nodes.add(n.args[0].value)
    seen: set = set()
    for g in repo.m["graphs"]:
        for n in g["nodes"]:
            if n["name"] in retry_nodes or n.get("kind") == "tools":
                continue  # RetryPolicy / ToolNode (handle_tool_errors) catch it
            for e in n["events"]:
                if e["kind"] != "http" or not e.get("file") or (e["file"], e["line"]) in seen:
                    continue
                seen.add((e["file"], e["line"]))
                if repo.guarded(e["file"], e["line"]) is not False:
                    continue
                frames = [re.search(r"\((.+):(\d+)\)$", c) for c in e.get("chain", [])]
                if any(f and repo.guarded(f.group(1), int(f.group(2))) for f in frames):
                    continue
                hit(
                    "http_no_error_handling",
                    f"{display_name(g)} › {n['name']}",
                    e["file"],
                    e["line"],
                    f"{e['label'][:60]} 에 try/except·재시도가 없습니다. 백엔드 오류가 그래프 실패로 이어집니다.",
                    ["try/except 0 (호출 경로 포함)", "RetryPolicy 없음"],
                    {"tab": "map", "graph": g["id"], "node": n["name"]},
                    risk=True,
                )


def _dead_branches(repo: Repo, hit: Any) -> None:
    consts = {}
    for f, t in repo.T.items():
        for s in t.body if t else ():
            if (
                isinstance(s, ast.Assign)
                and len(s.targets) == 1
                and isinstance(s.targets[0], ast.Name)
                and isinstance(s.value, ast.Constant)
                and s.value.value in (False, None, 0)
                and s.targets[0].id.isupper()
            ):
                consts[s.targets[0].id] = f
    for f, t in repo.T.items():
        if t is None or f not in repo.closure:
            continue
        for n in _walk(t):
            if not isinstance(n, (ast.If, ast.While)):
                continue
            tv = n.test
            if isinstance(tv, ast.Constant) and not tv.value:
                hit(
                    "dead_branch",
                    f"if {ast.unparse(tv)}",
                    f,
                    n.lineno,
                    "조건이 항상 거짓이라 안쪽 코드가 실행되지 않습니다.",
                    [f"조건 {ast.unparse(tv)}"],
                )
            elif (
                isinstance(tv, ast.Name)
                and tv.id in consts
                and repo.stores[tv.id] == 1
                and tv.id != "TYPE_CHECKING"
                and not repo.in_cfg(tv.id)
            ):
                hit(
                    "dead_branch",
                    f"if {tv.id}",
                    f,
                    n.lineno,
                    f"{tv.id} 는 {consts[tv.id]} 에서 거짓 상수로 한 번만 정해지고 변경되지 않습니다.",
                    [f"{tv.id} 대입 1곳", "환경변수·설정 0"],
                )


def _uncalled(repo: Repo, hit: Any, quiet: Any) -> None:
    side: set = set()
    for p in repo.side:
        try:
            with open(os.path.join(repo.root, p), encoding="utf-8") as fh:
                t = ast.parse(fh.read())
        except (OSError, SyntaxError, ValueError, UnicodeDecodeError):
            continue
        for n in ast.walk(t):
            if isinstance(n, ast.Name):
                side.add(n.id)
            elif isinstance(n, ast.Attribute):
                side.add(n.attr)
            elif isinstance(n, ast.alias):
                side.add(n.name.split(".")[-1])
    side_only = 0
    if "" in repo.dyn_self_prefix:
        quiet(
            "function_nothing_calls",
            "이름을 변수로 만드는 getattr 가 있어 메서드는 판단하지 않았습니다. 모듈 함수만 봤습니다.",
        )
    # the build target (and --import entry points) are called by whoever runs the agent
    spec = (repo.m["meta"].get("target") or "").split(":")
    entry = (repo.file_of.get(spec[0]), spec[-1].split(".")[0]) if len(spec) == 2 else None
    for f, t in repo.T.items():
        if t is None or f not in repo.closure:
            continue
        all_names: set = set()
        for s in t.body:
            if (
                isinstance(s, ast.Assign)
                and any(getattr(x, "id", "") == "__all__" for x in s.targets)
                and isinstance(s.value, (ast.List, ast.Tuple))
            ):
                all_names |= {e.value for e in s.value.elts if _cstr(e)}
        cands = [
            (s, None) for s in t.body if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef))
        ]
        cands += [
            (s, c.name)
            for c in t.body
            if isinstance(c, ast.ClassDef)
            for s in c.body
            if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef))
            and s.name.startswith("_")
            and not s.name.startswith("__")
        ]
        for fn, cls in cands:
            nm = fn.name
            if fn.decorator_list or nm in all_names or nm.startswith("__") or nm == "main":
                continue
            if not cls and (f, nm) == entry:
                continue
            if repo.names[nm] or repo.attrs[nm] or repo.strs[nm] or repo.in_cfg(nm):
                continue
            if nm in side:
                side_only += 1
                continue
            if any(
                nm.startswith(p) for p in (repo.dyn_self_prefix if cls else repo.dyn_mod_prefix)
            ):
                continue
            if not cls and f in repo.globals_mods:
                continue
            hit(
                "function_nothing_calls",
                f"{cls}.{nm}" if cls else nm,
                f,
                fn.lineno,
                RULES["function_nothing_calls"][2],
                ["호출 0", "참조 0", "문자열·설정 0", "테스트·스크립트 0"],
            )
    if side_only:
        quiet(
            "function_nothing_calls",
            f"테스트·스크립트에서만 쓰는 함수 {side_only}개는 제외했습니다.",
        )


# --------------------------------------------------------------------------- ignore file + entry
def _key(it: dict) -> str:
    return f"{it['rule']}:{it['target']}"


def _once(model: dict, items: list[dict]) -> list[dict]:
    """A node used by several graphs is found once per graph: the same rule, target and place is one item.
    The key stays what it was, so marks and filed issues still belong to it."""
    out: dict[tuple, list[dict]] = {}
    for it in items:
        out.setdefault((_key(it), it["file"], it["line"]), []).append(it)
    names = {g["id"]: display_name(g) for g in model["graphs"]}
    for first, *more in out.values():
        if more:
            gs = [names.get((x["goto"] or {}).get("graph", "")) for x in (first, *more)]
            said = [e for x in (first, *more) for e in x["evidence"]]
            graphs = [f"그래프 {len(gs)}개에서 같은 결과: {', '.join(gs)}"] if all(gs) else []
            first["evidence"] = list(dict.fromkeys([*said, *graphs]))
    return [x[0] for x in out.values()]


def load_ignore(root: str) -> dict[str, dict]:
    """{key: {reason, by, at}}: ``ignore`` is the list of keys (all there was before v1.62.0, and what an
    older app reads), ``reasons`` says why."""
    try:
        with open(os.path.join(root, IGNORE_FILE), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    keys, why = (data.get("ignore"), data.get("reasons")) if isinstance(data, dict) else (data, None)
    why = why if isinstance(why, dict) else {}
    row = lambda r: {k: str((r if isinstance(r, dict) else {}).get(k) or "") for k in ("reason", "by", "at")}  # noqa: E731
    return {str(k): row(why.get(str(k))) for k in (keys if isinstance(keys, list) else [])}


def save_ignore(
    root: str, keys: list[str], on: bool, reason: str = "", by: str = ""
) -> dict[str, dict]:
    """Add (on) or drop item keys; the file lives in the repo so the team shares it."""
    rows = load_ignore(root)
    for key in keys:
        if on:
            at = datetime.date.today().isoformat()
            rows[key] = {"reason": reason.strip()[:500], "by": by[:80], "at": at}
        else:
            rows.pop(key, None)
    path = os.path.join(root, IGNORE_FILE)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = {"ignore": sorted(rows), "reasons": {k: v for k, v in sorted(rows.items()) if v["reason"]}}
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
        fh.write("\n")
    return rows


def attach(model: dict, root: str, exclude: tuple = (), imports: tuple = ()) -> None:
    _WALK.clear()
    repo = Repo(model, root, tuple(exclude or ()), tuple(imports or ()))
    model["gaps"] = gaps(repo)
    items, silenced = rules(repo)
    items = _once(model, items)
    ignored = load_ignore(root)
    src: dict = {}
    for it in items:
        it["key"] = _key(it)
        it["ignored"] = ignored.get(it["key"]) or False
        f, ln = it.get("file"), it.get("line")
        if (
            f and ln and f.endswith(".py") and f in repo.T
        ):  # a few lines around it (scrubbed with the model)
            if f not in src:
                try:
                    with open(os.path.join(root, f), encoding="utf-8") as fh:
                        src[f] = fh.read().splitlines()
                except OSError:
                    src[f] = []
            lo = max(1, ln - 3)
            it["code"] = {"start": lo, "lines": [x[:200] for x in src[f][lo - 1 : ln + 6]]}
    from langgraph_swagger import suggest

    suggest.attach(repo, items)  # the suggested change per item (diff / 제안 / highlight)
    _WALK.clear()
    model["refactor"] = {
        "items": items,
        "silenced": silenced,
        "rules": {k: list(v) for k, v in RULES.items()},
        "ignore_file": IGNORE_FILE.replace(os.sep, "/"),
    }


if __name__ == "__main__":  # self-check: one place, one item, whatever the number of graphs
    _it = lambda g, t, ln: {"rule": "pass_through", "target": t, "file": "a.py", "line": ln, "evidence": ["본문 1줄"], "goto": {"tab": "map", "graph": g, "node": t}}  # noqa: E731
    _m = {"graphs": [{"id": "main"}, {"id": "app.quick.quick"}]}
    _got = _once(_m, [_it("main", "noop", 3), _it("main", "skip", 3), _it("app.quick.quick", "noop", 3), _it("main", "noop", 9)])
    assert [(_key(i), i["line"]) for i in _got] == [("pass_through:noop", 3), ("pass_through:skip", 3), ("pass_through:noop", 9)]
    assert len(_got[0]["evidence"]) == 2 and "main" in _got[0]["evidence"][1] and len(_got[1]["evidence"]) == 1, _got
    print("refactor ok")
