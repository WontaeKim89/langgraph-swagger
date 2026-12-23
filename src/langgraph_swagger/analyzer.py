"""Runtime-assisted abstract interpretation of node functions.

The analyzer never executes target code. It walks a function's AST and tracks a
small set of *tags* per expression:

* ``StateRef``  - the graph state (or one field of it)
* ``LLMRef``    - a chat model, possibly wrapped / ``with_structured_output`` / ``bind_tools``
* ``GraphRef``  - a compiled LangGraph (Pregel)
* ``ToolRef``   - a LangChain ``BaseTool``
* ``Obj``       - any other live runtime object we could resolve
* ``Const``     - a string / int literal (used to render URLs, branch targets)
* ``DictKeys``  - a dict literal being built (used for state writes)

Names are resolved against the *live* function object: locals, closure cells,
``__globals__``, then builtins. That is what makes aliasing, closures, bound
``self`` and subclass overrides come out right without guessing.

Calls into project code are followed recursively (with memoisation), so an LLM
call three helpers below a node is still attributed to that node, together with
the call chain that leads to it.
"""

from __future__ import annotations

import ast
import builtins
import functools
import inspect
import os
import re
import sys
import types
from dataclasses import dataclass, field
from typing import Any

INVOKE_RE = re.compile(r"^a?(invoke|stream|batch)(_\w+)?$|^astream_(events|log)$")
LLM_CHAIN_METHODS = {
    "with_structured_output",
    "bind_tools",
    "bind",
    "with_config",
    "with_retry",
    "with_fallbacks",
    "with_types",
    "with_listeners",
    "configurable_fields",
}
MUTATORS = {
    "append",
    "extend",
    "insert",
    "update",
    "pop",
    "popitem",
    "setdefault",
    "clear",
    "remove",
    "add",
    "discard",
    "sort",
    "reverse",
}
STATE_WHOLE_READERS = {
    "model_dump",
    "dict",
    "model_dump_json",
    "json",
    "copy",
    "items",
    "keys",
    "values",
}
HTTP_MODULES = ("httpx", "requests", "aiohttp", "urllib")
# Decision models (classifiers that score choices instead of writing text).
# A project function counts as one when its module/class looks like a classifier client AND its
# name is a decision verb; an HTTP call counts as one when its URL hits a decision endpoint.
# Extra words (your own classifier's client or endpoint name) come from a per-user file outside
# any repo: ~/.config/langgraph-swagger/config.toml  [model_calls] decision_words = ["..."].


def user_decision_words() -> list[str]:
    try:
        import tomllib

        with open(os.path.join(os.path.expanduser("~"), ".config", "langgraph-swagger", "config.toml"), "rb") as fh:
            words = tomllib.load(fh).get("model_calls", {}).get("decision_words", [])
    except (OSError, ImportError, ValueError, AttributeError):
        return []
    return [re.escape(str(w)) for w in words if str(w).strip()] if isinstance(words, list) else []


_USER_DECISION = user_decision_words()
DECISION_OWNER_RE = re.compile("|".join([r"decision", r"classif", *_USER_DECISION]), re.I)
DECISION_FN_RE = re.compile(r"choose|choice|noyes|noul|score|classify|decide|^a?ask", re.I)
DECISION_URL_RE = re.compile("|".join([*_USER_DECISION, r"/decision\b", r"/classify\b"]), re.I)
DECISION_METHODS = (("choose", "choice"), ("choice", "choice"), ("noyes", "noyes"), ("noul", "noyes"),
                    ("score", "score"), ("ask", "ask"), ("classify", "choice"), ("decide", "choice"))
# Infra view: libraries whose method calls touch a data store / cloud resource ("resource" events).
RESOURCE_MODULES = ("redis", "valkey", "sqlalchemy", "sqlmodel", "psycopg", "psycopg2", "psycopg_pool", "asyncpg",
                    "pymysql", "aiomysql", "pymongo", "motor", "azure", "qdrant_client", "elasticsearch",
                    "opensearchpy", "chromadb", "pinecone", "weaviate", "sqlite3", "aiosqlite")
RESOURCE_SKIP = re.compile(r"^(__\w+__|select|text|where|order_by|limit|filter|filter_by|join|values|pipeline|close|first|all|one|one_or_none|fetchone|fetchall|mappings|scalar_one|scalar_one_or_none)$")
WRITE_OP = re.compile(r"set|push|add|insert|upsert|update|delete|merge|upload|commit|incr|expire|xadd|publish|put|create|drop|remove|replace|send|enqueue|patch|trim|flush", re.I)
READ_OP = re.compile(r"get|find|search|scalars?|query|range|exists|keys|count|aggregate|fetch|read|download|list|scan|pop|recv|receive|similarity|suggest|autocomplete", re.I)
SQL_VERB = re.compile(r"\b(SELECT|INSERT|UPDATE|DELETE|MERGE)\b", re.I)
SQL_TABLE = re.compile(r"\b(?:FROM|INTO|UPDATE|JOIN)\s+([A-Za-z_][\w.]*)", re.I)
SDK_MODULES = ("openai", "anthropic", "google", "cohere", "mistralai", "boto3")
HTTP_VERBS = {
    "get",
    "post",
    "put",
    "patch",
    "delete",
    "request",
    "stream",
    "head",
    "urlopen",
    "send",
}
PROMPT_MIN_LEN = 120
# Attribute names on a state object that are methods, not fields.
STATE_METHODS = STATE_WHOLE_READERS | {
    "get",
    "model_copy",
    "model_validate",
    "copy",
    "model_fields_set",
    "model_fields",
}
PASS_THROUGH_BUILTINS = {list, tuple, set, frozenset, sorted, reversed, iter}


# --------------------------------------------------------------------------- tags
class _UnknownType:
    __slots__ = ()

    def __repr__(self) -> str:
        return "?"


UNKNOWN = _UnknownType()


@dataclass(frozen=True, eq=False)
class Obj:
    value: Any


@dataclass(frozen=True)
class StateRef:
    field: str | None = None


@dataclass(frozen=True, eq=False)
class LLMRef:
    origin: Any = None
    ops: tuple = ()
    tools: tuple = ()
    schema: str | None = None


@dataclass(frozen=True, eq=False)
class GraphRef:
    graph: Any


@dataclass(frozen=True, eq=False)
class ToolRef:
    tool: Any


@dataclass(frozen=True)
class Const:
    value: Any


@dataclass(frozen=True, eq=False)
class DictKeys:
    """A dict under construction: known keys (for state writes) and possible values."""

    keys: frozenset = frozenset()
    partial: bool = False
    values: tuple = ()
    kv: tuple = ()  # ((const_key, (tags...)), ...) for keys known at analysis time
    sites: tuple = field(default=(), compare=False)  # ((const_key, (file, line)), ...) where each key is set

    def get(self, key: str | None) -> list:
        if key is not None:
            hits = [a for k, tags in self.kv if k == key for a in tags]
            if hits or any(k == key for k, _ in self.kv):
                return hits or [UNKNOWN]
        return list(self.values)


@dataclass(frozen=True, eq=False)
class Seq:
    items: tuple
    positions: tuple = ()  # per-element tag tuples for literal tuples/lists


@dataclass(frozen=True, eq=False)
class ClassStub:
    """An instance of a project class we never saw alive (lazy singleton, local object)."""

    cls: Any
    init: tuple = ()  # frozen constructor bindings: ((param, (tags...)), ...)


@dataclass(frozen=True, eq=False)
class LibObj:
    """An object built from a library class (httpx.Client, OpenAI, ...), plus the
    attribute path walked on it so far (``client.embeddings.create`` -> path)."""

    cls: Any
    path: tuple = ()
    base_url: str | None = None


@dataclass(frozen=True, eq=False)
class BoundStub:
    func: Any
    stub: Any


@dataclass(frozen=True, eq=False)
class Method:
    """``<receiver>.<name>`` where the receiver is a tagged value."""

    name: str
    recv: Any


@dataclass(frozen=True, eq=False)
class NestedDef:
    node: Any
    env: dict


@dataclass(frozen=True)
class CommandVal:
    goto: tuple
    update: DictKeys | None


# --------------------------------------------------------------------------- facts
@dataclass
class Event:
    kind: str  # llm | tool | subgraph | interrupt | embedding | http | command | send | dispatch
    label: str
    file: str
    line: int
    chain: tuple = ()
    extra: dict = field(default_factory=dict)

    def key(self) -> tuple:
        ident = tuple(str(self.extra.get(k)) for k in ("graph_id", "tool", "url", "model"))
        return (self.kind, self.file, self.line, self.label, ident)


@dataclass
class Facts:
    reads: dict = field(default_factory=dict)  # field -> set[(file, line)]
    mutations: dict = field(default_factory=dict)
    events: list = field(default_factory=list)
    unresolved: list = field(default_factory=list)
    prompts: dict = field(default_factory=dict)  # name -> (file, line)

    def add_read(self, name: str, loc: tuple) -> None:
        self.reads.setdefault(name, set()).add(loc)

    def add_mut(self, name: str, loc: tuple) -> None:
        self.mutations.setdefault(name, set()).add(loc)

    def merge(self, other: Facts, frame: str | None) -> None:
        for k, v in other.reads.items():
            self.reads.setdefault(k, set()).update(v)
        for k, v in other.mutations.items():
            self.mutations.setdefault(k, set()).update(v)
        seen = {e.key() for e in self.events}
        for e in other.events:
            if e.key() in seen:
                continue
            seen.add(e.key())
            chain = ((frame,) + e.chain) if frame else e.chain
            self.events.append(Event(e.kind, e.label, e.file, e.line, chain, e.extra))
        useen = {(u["file"], u["line"], u["what"]) for u in self.unresolved}
        for u in other.unresolved:
            if (u["file"], u["line"], u["what"]) not in useen:
                self.unresolved.append(u)
        for k, v in other.prompts.items():
            self.prompts.setdefault(k, v)


@dataclass
class Result:
    facts: Facts
    ret: list


# --------------------------------------------------------------------------- type probes
def _lazy(path: str) -> Any:
    mod, _, name = path.rpartition(".")
    try:
        module = __import__(mod, fromlist=[name])
        return getattr(module, name)
    except Exception:
        return None


_TYPES: dict[str, Any] = {}


def _t(name: str) -> Any:
    if name not in _TYPES:
        _TYPES[name] = {
            "Pregel": lambda: _lazy("langgraph.pregel.Pregel"),
            "BaseLanguageModel": lambda: _lazy("langchain_core.language_models.BaseLanguageModel"),
            "BaseTool": lambda: _lazy("langchain_core.tools.BaseTool"),
            "Embeddings": lambda: _lazy("langchain_core.embeddings.Embeddings"),
            "Runnable": lambda: _lazy("langchain_core.runnables.Runnable"),
            "Command": lambda: _lazy("langgraph.types.Command"),
            "Send": lambda: _lazy("langgraph.types.Send"),
            "interrupt": lambda: _lazy("langgraph.types.interrupt"),
            "BasePromptTemplate": lambda: _lazy("langchain_core.prompts.BasePromptTemplate"),
            "ToolNode": lambda: _lazy("langgraph.prebuilt.ToolNode"),
        }[name]()
    return _TYPES[name]


def _isinst(obj: Any, name: str) -> bool:
    cls = _t(name)
    try:
        return cls is not None and isinstance(obj, cls)
    except Exception:
        return False


def is_pregel(obj: Any) -> bool:
    return _isinst(obj, "Pregel")


def is_tool(obj: Any) -> bool:
    return _isinst(obj, "BaseTool")


def is_llm(obj: Any, _depth: int = 0) -> bool:
    """Chat model, a runnable wrapping one, or a project object holding one."""
    if obj is None or isinstance(obj, (str, bytes, int, float, dict, list, tuple)):
        return False
    if _isinst(obj, "BaseLanguageModel") or type(obj).__name__ == "_ConfigurableModel":
        return True  # the second: init_chat_model(configurable_fields=...), the model picked per run
    if _depth > 2:
        return False
    if _isinst(obj, "Runnable"):
        for attr in ("bound", "first", "last"):
            try:
                inner = getattr(obj, attr, None)
            except Exception:
                inner = None
            if inner is not None and inner is not obj and is_llm(inner, _depth + 1):
                return True
        steps = getattr(obj, "steps", None)
        return isinstance(steps, list) and any(is_llm(s, _depth + 1) for s in steps)
    # Wrapper pattern: a plain project object whose attributes include a model.
    try:
        attrs = vars(obj)
    except TypeError:
        return False
    if inspect.ismodule(obj) or inspect.isclass(obj):
        return False
    return any(_isinst(v, "BaseLanguageModel") for v in list(attrs.values())[:50])


def returns_model(fn: Any) -> bool:
    """A factory of chat models: LangChain's ``init_chat_model``, or a function annotated to return one."""
    if getattr(fn, "__name__", "") == "init_chat_model":
        return True
    ann = (getattr(fn, "__annotations__", None) or {}).get("return")
    if isinstance(ann, str):  # from __future__ import annotations
        name = ann.rpartition(".")[2]
        ann = getattr(fn, "__globals__", {}).get(name)
        if ann is None and name in ("BaseChatModel", "BaseLanguageModel"):  # imported under TYPE_CHECKING
            return True
    base = _t("BaseLanguageModel")
    return inspect.isclass(ann) and base is not None and issubclass(ann, base)


def llm_model_name(obj: Any) -> str | None:
    """Best-effort model identifier without calling anything."""
    seen = 0
    stack = [obj]
    while stack and seen < 20:
        cur = stack.pop()
        seen += 1
        if type(cur).__name__ == "_ConfigurableModel":
            name = (vars(cur).get("_default_config") or {}).get("model")
            return name if isinstance(name, str) else "configurable model"
        if _isinst(cur, "BaseLanguageModel"):
            for attr in ("model_name", "model", "deployment_name", "azure_deployment"):
                val = getattr(cur, attr, None)
                if isinstance(val, str) and val:
                    return f"{type(cur).__name__}:{val}"
            return type(cur).__name__
        try:
            stack.extend(v for v in vars(cur).values() if not isinstance(v, (str, int)))
        except TypeError:
            pass
    return None


def unwrap_callable(obj: Any, _depth: int = 0) -> list[tuple[Any, Any]]:
    """Return ``[(python_function, bound_self_or_None), ...]`` behind ``obj``."""
    if _depth > 6 or obj is None:
        return []
    if isinstance(obj, types.MethodType):
        return [(obj.__func__, obj.__self__)]
    if isinstance(obj, types.FunctionType):
        wrapped = getattr(obj, "__wrapped__", None)
        if wrapped is not None and wrapped is not obj:
            # decorator / functools.wraps: innermost (the code the user wrote) first,
            # the wrapper after it so callers that follow every pair still see both
            return unwrap_callable(wrapped, _depth + 1) + [(obj, None)]
        return [(obj, None)]
    if isinstance(obj, functools.partial):
        return unwrap_callable(obj.func, _depth + 1)
    if isinstance(obj, (staticmethod, classmethod)):
        return unwrap_callable(obj.__func__, _depth + 1)
    if inspect.isclass(obj):
        return []
    # Read instance state directly: RunnableBinding.__getattr__ proxies unknown
    # attributes to the wrapped runnable and hands back library wrapper functions.
    own = getattr(obj, "__dict__", None) or {}
    out: list[tuple[Any, Any]] = []
    bound = own.get("bound")
    if bound is not None and _isinst(obj, "Runnable"):
        return unwrap_callable(bound, _depth + 1)
    for attr in ("afunc", "func"):
        inner = own.get(attr)
        if inner is not None and inner is not obj:
            out.extend(unwrap_callable(inner, _depth + 1))
    if out:
        uniq, seen = [], set()
        for fn, slf in out:
            if (id(fn), id(slf)) not in seen:
                seen.add((id(fn), id(slf)))
                uniq.append((fn, slf))
        return uniq
    steps = own.get("steps") if "steps" in own else getattr(obj, "steps", None)
    if isinstance(steps, list):
        for step in steps:
            out.extend(unwrap_callable(step, _depth + 1))
        return out
    call = getattr(type(obj), "__call__", None)
    if isinstance(call, types.FunctionType):
        return [(call, obj)]
    return []


def safe_getattr(obj: Any, name: str) -> Any:
    """getattr without triggering ``__getattr__`` on arbitrary objects."""
    try:
        static = inspect.getattr_static(obj, name)
    except AttributeError:
        static = inspect._sentinel  # type: ignore[attr-defined]
    except Exception:
        return inspect._sentinel  # type: ignore[attr-defined]
    if static is inspect._sentinel:  # type: ignore[attr-defined]
        if inspect.ismodule(obj):
            return inspect._sentinel  # type: ignore[attr-defined]
        try:  # dynamic attributes (pydantic private attrs, __getattr__ proxies)
            return getattr(obj, name)
        except Exception:
            return inspect._sentinel  # type: ignore[attr-defined]
    if isinstance(static, (types.FunctionType, staticmethod, classmethod, property)) or hasattr(
        static, "__get__"
    ):
        try:
            return getattr(obj, name)
        except Exception:
            if isinstance(static, types.FunctionType) and not inspect.isclass(obj):
                return types.MethodType(static, obj)
            return inspect._sentinel  # type: ignore[attr-defined]
    return static


_SENTINEL = inspect._sentinel  # type: ignore[attr-defined]


def held_tools(obj: Any) -> tuple:
    """The tools a model made at import time already has (``llm_with_tools = llm.bind_tools([...])`` at module level).
    A schema bound for structured output is not a tool."""
    kw = getattr(obj, "kwargs", None)
    if isinstance(kw, dict) and not any("structured_output" in str(k) for k in kw):
        got = kw.get("tools")
        names = [(t.get("function") or t).get("name") if isinstance(t, dict) else getattr(t, "name", None) for t in got] if isinstance(got, (list, tuple)) else []
        if names:
            return tuple(n for n in names if isinstance(n, str))
    late = getattr(obj, "_queued_declarative_operations", None)  # init_chat_model(configurable_fields=...).bind_tools(...)
    for op in late if isinstance(late, (list, tuple)) else ():
        if len(op) == 3 and op[0] == "bind_tools" and op[1]:
            return tuple(n for t in op[1][0] if isinstance(n := getattr(t, "name", None) or getattr(t, "__name__", None), str))
    return held_tools(obj.bound) if getattr(obj, "bound", None) is not None and isinstance(kw, dict) else ()


def wrap(obj: Any) -> Any:
    """Turn a live object into the most specific tag."""
    if is_pregel(obj):
        return GraphRef(obj)
    if is_tool(obj):
        return ToolRef(obj)
    if not inspect.isclass(obj) and not isinstance(obj, types.FunctionType) and is_llm(obj):
        return LLMRef(origin=obj, tools=held_tools(obj))
    return Obj(obj)


def elements(val: list) -> list:
    """Possible element tags of an iterable-valued tag list."""
    out: list = []
    for atom in val:
        if isinstance(atom, Seq):
            out.extend(atom.items)
        elif isinstance(atom, Obj):
            v = atom.value
            if isinstance(v, dict):
                out.extend(wrap(x) for x in list(v.values())[:200])
            elif isinstance(v, (list, tuple, set, frozenset)):
                out.extend(wrap(x) for x in list(v)[:200])
        elif isinstance(atom, DictKeys):
            out.extend(atom.values)
        elif isinstance(atom, (StateRef, LLMRef)):
            out.append(atom)
    return out or [UNKNOWN]


def _sig(val: list) -> tuple:
    parts = []
    for a in val:
        if isinstance(a, StateRef):
            parts.append(("S", a.field))
        elif isinstance(a, LLMRef):
            parts.append(("L", a.ops))
        elif isinstance(a, Const):
            parts.append(("C", a.value))
        elif isinstance(a, (Obj, GraphRef, ToolRef)):
            v = getattr(a, "value", None) or getattr(a, "graph", None) or getattr(a, "tool", None)
            parts.append(("O", id(v)))
        elif isinstance(a, Seq):
            parts.append(("Q", _sig(list(a.items))))
        elif isinstance(a, ClassStub):
            parts.append(("K", id(a)))
    return tuple(sorted(parts, key=repr))


def fn_signature(fn: Any) -> dict | None:
    """Parameters and return type as written in the code (None when not introspectable)."""
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return None

    def ann(a: Any) -> str | None:
        if a is inspect.Parameter.empty:
            return None
        text = a if isinstance(a, str) else inspect.formatannotation(a)
        return re.sub(r"\b(?:[A-Za-z_]\w*\.)+(?=[A-Za-z_])", "", text)  # pkg.mod.State -> State

    params = [{"name": n, "type": ann(p.annotation)} for n, p in sig.parameters.items() if n not in ("self", "cls")]
    return {"params": params, "returns": ann(sig.return_annotation)}


CLIENT_HINT = {  # how a module-level client of each library is usually built
    "sqlalchemy": r"create(_async)?_engine|sessionmaker", "sqlmodel": r"create_engine", "redis": r"Redis\b|from_url",
    "valkey": r"Valkey\b|from_url", "psycopg": r"connect|ConnectionPool", "psycopg2": r"connect|pool", "psycopg_pool": r"Pool",
    "asyncpg": r"create_pool|connect", "pymongo": r"MongoClient", "motor": r"MotorClient", "azure": r"Client\b|from_connection_string",
    "qdrant_client": r"QdrantClient", "elasticsearch": r"Elasticsearch\b", "opensearchpy": r"OpenSearch\b",
}  # fmt: skip


@functools.lru_cache(maxsize=256)
def module_env(module: str, var: str | None, service: str = "") -> list[str]:
    """Env names read where a module-level client is built (``r = redis.Redis(host=os.getenv("H"))``),
    from the source text: the live object may hold real .env values and is never inspected.
    No ``var`` (a client made inside the function, e.g. ``Session(engine)``): the module-level
    assignments that build a client of the same library."""
    import sys

    mod = sys.modules.get(module)
    hint = CLIENT_HINT.get(service)
    try:
        src = inspect.getsource(mod) if mod and (var or hint) else ""
        tree = ast.parse(src) if src else None
    except (OSError, TypeError, SyntaxError):
        return []
    out: list[str] = []
    for st in tree.body if tree else []:
        tgts = st.targets if isinstance(st, ast.Assign) else [st.target] if isinstance(st, ast.AnnAssign) else []
        if var and not any(isinstance(t, ast.Name) and t.id == var for t in tgts):
            continue
        if not var and not (tgts and hint and re.search(hint, ast.unparse(st.value) if st.value else "")):
            continue
        for n in ast.walk(st):
            key = None
            if isinstance(n, ast.Call) and n.args and re.fullmatch(r"(os\.)?(getenv|environ\.get)", ast.unparse(n.func)):
                key = n.args[0]
            elif isinstance(n, ast.Subscript) and re.fullmatch(r"(os\.)?environ", ast.unparse(n.value)):
                key = n.slice
            if isinstance(key, ast.Constant) and isinstance(key.value, str) and key.value not in out:
                out.append(key.value)
    return out


def short(text: str, n: int = 140) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1] + "…"


# --------------------------------------------------------------------------- analyzer
class Analyzer:
    """Follows calls from a node function through project code."""

    def __init__(self, root: str, max_depth: int = 14) -> None:
        self.root = os.path.realpath(root)
        self.max_depth = max_depth
        self._ast_cache: dict[str, ast.Module | None] = {}
        self._fn_cache: dict[Any, tuple[Any, str] | None] = {}
        self._cls_cache: dict[Any, tuple[ast.ClassDef, str] | None] = {}
        self._memo: dict[tuple, Result] = {}
        self._active: set[tuple] = set()
        self.visited_sites: set[tuple[str, int]] = set()
        self.visited_functions: set[tuple[str, int]] = set()
        self.graphs: dict[int, Any] = {}
        self.tools: dict[int, Any] = {}
        self.truncated: list[dict] = []
        self._stubs: dict[tuple, ClassStub] = {}
        self.stub_attrs: dict[int, dict[str, list]] = {}
        self._stub_ready: set[int] = set()
        self.global_assigns: dict[tuple[str, str], list] = {}
        self._global_cache: dict[tuple[str, str], tuple] = {}
        self.model_calls = load_model_calls(self.root)
        self.prompt_texts: dict[str, dict] = {}  # prompt name -> {text, file, line}
        self.output_schemas: dict[str, dict] = {}  # structured-output class -> {fields, file, line}
        self._output_ids: dict[str, Any] = {}  # the same names -> the class itself

    def where_defined(self, name: str, globs: dict) -> tuple[str, int] | None:
        """file:line of ``name = ...`` in the module of ``globs`` or the module it was imported from."""
        path = globs.get("__file__")
        for _ in range(3):
            tree = self.module_ast(path) if path else None
            if tree is None:
                return None
            src = None
            for st in tree.body:
                tg = st.targets if isinstance(st, ast.Assign) else [st.target] if isinstance(st, ast.AnnAssign) else []
                if any(isinstance(t, ast.Name) and t.id == name for t in tg):
                    return (self.rel(path), st.lineno)
                if isinstance(st, ast.ImportFrom) and any((a.asname or a.name) == name for a in st.names):
                    src = st
            if src is None or not src.module:
                return None
            mod = __import__("sys").modules.get(src.module)
            path = getattr(mod, "__file__", None)
            if not path or not self.is_project_file(path):
                return None
        return None

    def note_prompt(self, name: str, value: Any, globs: dict) -> None:
        if name in self.prompt_texts:
            return
        text = value if isinstance(value, str) else prompt_template_text(value)
        if not text:
            return
        where = self.where_defined(name, globs) or (None, None)
        self.prompt_texts[name] = {"text": text[:8000], "chars": len(text), "file": where[0], "line": where[1]}

    def note_schema(self, cls: Any) -> str | None:
        name = getattr(cls, "__name__", None)
        if not name or not inspect.isclass(cls) or cls.__module__ == "builtins":
            return None
        if self._output_ids.setdefault(name, cls) is not cls:  # the same class name in another module
            name = f"{cls.__module__}.{name}"
        if name not in self.output_schemas:
            fields = []
            mf = getattr(cls, "model_fields", None)
            if isinstance(mf, dict):
                for k, f in mf.items():
                    ann = getattr(f, "annotation", None)
                    fields.append({"name": k, "type": _type_text(ann), "description": getattr(f, "description", None) or "",
                                   "required": bool(getattr(f, "is_required", lambda: False)())})
            else:
                for k, ann in getattr(cls, "__annotations__", {}).items():
                    fields.append({"name": k, "type": _type_text(ann), "description": "", "required": True})
            for f in fields:
                f["site"] = self.field_site(cls, f["name"])[1]
            file, line = self.class_site(cls) or (None, None)
            self.output_schemas[name] = {"fields": fields, "doc": short((cls.__doc__ or "").strip(), 300) if cls.__doc__ and "pydantic" not in (cls.__doc__ or "")[:40] else "", "file": file, "line": line}
        return name

    # ---- class stubs (instances we never saw alive)
    def stub(self, cls: Any, init: dict | None = None) -> ClassStub:
        frozen = tuple(sorted((k, tuple(v)) for k, v in (init or {}).items()))
        key = (cls, tuple((k, _sig(list(v))) for k, v in frozen))
        if key not in self._stubs:
            self._stubs[key] = ClassStub(cls, frozen)
        return self._stubs[key]

    def is_project_class(self, cls: Any) -> bool:
        try:
            return inspect.isclass(cls) and self.is_project_file(inspect.getsourcefile(cls))
        except (TypeError, OSError):
            return False

    def stub_attr(self, stub: ClassStub, name: str, depth: int) -> list:
        static = _SENTINEL
        for klass in stub.cls.__mro__:
            if name in vars(klass):
                static = vars(klass)[name]
                break
        if isinstance(static, types.FunctionType):
            return [BoundStub(static, stub)]
        if isinstance(static, staticmethod):
            return [Obj(static.__func__)]
        if isinstance(static, classmethod):
            return [Obj(types.MethodType(static.__func__, stub.cls))]
        if isinstance(static, property) and static.fget is not None:
            if self.is_project_fn(static.fget):
                return self.analyze(static.fget, stub, {}, depth + 1).ret
            return [UNKNOWN]
        out = list(self._instance_attrs(stub, depth).get(name, []))
        if static is not _SENTINEL:
            out.append(wrap(static))
        return out or [UNKNOWN]

    def _instance_attrs(self, stub: ClassStub, depth: int) -> dict[str, list]:
        """Values assigned to ``self.<attr>`` anywhere in the class's own methods."""
        if id(stub) in self._stub_ready:
            return self.stub_attrs.get(id(stub), {})
        self._stub_ready.add(id(stub))
        self.stub_attrs.setdefault(id(stub), {})
        init = dict(stub.init)
        for klass in reversed(stub.cls.__mro__):
            if not self.is_project_class(klass):
                continue
            for mname, member in vars(klass).items():
                if not isinstance(member, types.FunctionType):
                    continue
                located = self.function_ast(member)
                if located is None or not _assigns_self_attr(located[0]):
                    continue
                bindings = {k: list(v) for k, v in init.items()} if mname == "__init__" else {}
                self.analyze(member, stub, bindings, depth + 1)
        return self.stub_attrs[id(stub)]

    # ---- module globals that are None at import time
    def infer_global(self, module_name: str, name: str, depth: int) -> list:
        """Possible values of a module global that is None at import time.

        Only the *plan* (annotation classes + functions that assign the global) is
        cached. Values are recomputed from ``global_assigns`` on every call, because
        the first lookup often happens inside the very function that assigns it.
        """
        key = (module_name, name)
        plan = self._global_cache.get(key)
        if plan is None:
            import sys

            module = sys.modules.get(module_name)
            path = getattr(module, "__file__", None)
            tree = self.module_ast(path) if path else None
            annotated: list = []
            fns: list = []
            if tree is not None:
                gl = vars(module)
                for node in tree.body:
                    if (
                        isinstance(node, ast.AnnAssign)
                        and isinstance(node.target, ast.Name)
                        and node.target.id == name
                    ):
                        for sub in ast.walk(node.annotation):
                            if isinstance(sub, ast.Name) and self.is_project_class(gl.get(sub.id)):
                                annotated.append(gl[sub.id])
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and any(
                        isinstance(g, ast.Global) and name in g.names for g in ast.walk(node)
                    ):
                        fn = gl.get(node.name)
                        fn = getattr(fn, "__wrapped__", fn)
                        if isinstance(fn, types.FunctionType):
                            fns.append(fn)
            plan = (annotated, fns)
            self._global_cache[key] = plan
        annotated, fns = plan
        for fn in fns:
            self.analyze(fn, None, {}, depth + 1)
        out = [
            a for a in self.global_assigns.get(key, []) if not isinstance(a, (_UnknownType, Const))
        ]
        # The annotation is only a fallback: a real `name = Cls(...)` carries the
        # constructor arguments, which is what resolves `self.<attr>` later.
        assigned = {a.cls for a in out if isinstance(a, ClassStub)}
        out.extend(self.stub(c) for c in annotated if c not in assigned)
        return out

    # ---- source helpers
    def rel(self, path: str) -> str:
        real = os.path.realpath(path)
        # "/" on every OS: file:line links, git paths and Changes compare these as text
        return os.path.relpath(real, self.root).replace(os.sep, "/") if real.startswith(self.root) else path

    def is_project_file(self, path: str | None) -> bool:
        if not path:
            return False
        real = os.path.realpath(path)
        if not real.startswith(self.root + os.sep):
            return False
        parts = set(real[len(self.root) :].split(os.sep))
        return not parts & {".venv", "venv", "site-packages", "node_modules", ".tox"}

    def is_project_fn(self, fn: Any) -> bool:
        code = getattr(fn, "__code__", None)
        return code is not None and self.is_project_file(code.co_filename)

    def module_ast(self, path: str) -> ast.Module | None:
        if path not in self._ast_cache:
            try:
                with open(path, encoding="utf-8") as fh:
                    self._ast_cache[path] = ast.parse(fh.read(), filename=path)
            except (OSError, SyntaxError, ValueError):
                self._ast_cache[path] = None
        return self._ast_cache[path]

    def function_ast(self, fn: Any) -> tuple[Any, str] | None:
        code = getattr(fn, "__code__", None)
        if code is None:
            return None
        if code in self._fn_cache:
            return self._fn_cache[code]
        tree = self.module_ast(code.co_filename)
        found = None
        if tree is not None:
            first = code.co_firstlineno
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                    lines = {node.lineno} | {d.lineno for d in getattr(node, "decorator_list", [])}
                    name_ok = isinstance(node, ast.Lambda) or node.name == code.co_name
                    if first in lines and name_ok:
                        found = (node, code.co_filename)
                        break
        self._fn_cache[code] = found
        return found

    def class_ast(self, cls: Any) -> tuple[ast.ClassDef, str] | None:
        """The ``class`` statement of a project class: its own module's file, by qualified name.
        None when that is not exactly one statement (built at runtime, defined twice, a library's)."""
        if cls not in self._cls_cache:
            path = getattr(sys.modules.get(getattr(cls, "__module__", None) or ""), "__file__", None)
            tree = self.module_ast(path) if inspect.isclass(cls) and self.is_project_file(path) else None
            found = [tree] if tree is not None else []
            for part in cls.__qualname__.split(".") if found else ():
                if part != "<locals>":
                    found = [d for scope in found for d in _own_defs(scope) if d.name == part]
            hit = found[0] if len(found) == 1 else None
            self._cls_cache[cls] = (hit, path) if isinstance(hit, ast.ClassDef) else None
        return self._cls_cache[cls]

    def class_site(self, cls: Any) -> tuple[str, int] | None:
        at = self.class_ast(cls)
        return (self.rel(at[1]), at[0].lineno) if at else None

    def field_site(self, cls: Any, name: str) -> tuple[str | None, tuple[str, int] | None]:
        """(class that declares the field, file:line of ``name: type``) through inheritance.
        The line is None when that class has no source here."""
        at = self.class_ast(cls)
        if type(cls).__name__ == "_TypedDictMeta":  # no real bases at runtime: read them from the source
            line = at and _field_line(at[0], name)
            if line:
                return cls.__name__, (self.rel(at[1]), line)
            for b in reversed(at[0].bases if at else []):
                base = _dotted(b.value if isinstance(b, ast.Subscript) else b, vars(sys.modules[cls.__module__]))
                if name in (getattr(base, "__annotations__", None) or {}):
                    return self.field_site(base, name)
            return None, None
        for c in getattr(cls, "__mro__", ()):
            if name in (getattr(c, "__annotations__", None) or {}):
                at = self.class_ast(c)
                line = at and _field_line(at[0], name)
                return c.__name__, (self.rel(at[1]), line) if line else None
        return None, None

    def describe_fn(self, fn: Any) -> dict:
        code = getattr(fn, "__code__", None)
        doc = inspect.getdoc(fn) or ""
        comment = False
        if not doc:  # no docstring: the comment block right above the def (decorators skipped)
            try:
                doc = inspect.cleandoc(re.sub(r"^\s*# ?", "", inspect.getcomments(fn) or "", flags=re.M))
                comment = bool(doc)
            except (TypeError, OSError):
                doc = ""
        return {
            "doc_from_comment": comment,
            "qualname": getattr(fn, "__qualname__", repr(fn)),
            "module": getattr(fn, "__module__", ""),
            "file": self.rel(code.co_filename) if code else None,
            "line": code.co_firstlineno if code else None,
            "doc": doc.split("\n\n")[0].strip(),
            "doc_full": doc.strip(),
            "sig": fn_signature(fn),
            "project": self.is_project_fn(fn),
        }

    # ---- entry point
    def analyze(
        self, fn: Any, self_obj: Any = None, bindings: dict | None = None, depth: int = 0
    ) -> Result:
        bindings = bindings or {}
        # Closures share a code object but not their captured values: key on the
        # function object itself when it has free variables.
        code = getattr(fn, "__code__", fn)
        ident = fn if getattr(fn, "__closure__", None) else code
        key = (ident, id(self_obj), tuple(sorted((k, _sig(v)) for k, v in bindings.items())))
        if key in self._memo:
            return self._memo[key]
        if key in self._active:
            return Result(Facts(), [UNKNOWN])
        # Recursion with different argument tags (``_sanitize(child)``) would otherwise
        # never repeat a key and only stop at max_depth. The body is already being
        # walked by the outer frame, so nothing is lost by stopping here.
        if any(k[0] is ident for k in self._active):
            return Result(Facts(), [UNKNOWN])
        located = self.function_ast(fn)
        if located is None:
            return Result(Facts(), [UNKNOWN])
        if depth > self.max_depth:
            where = (getattr(fn, "__qualname__", "?"), located[0].lineno)
            if any((t["function"], t["line"]) == where for t in self.truncated):
                return Result(Facts(), [UNKNOWN])
            self.truncated.append(
                {
                    "function": getattr(fn, "__qualname__", "?"),
                    "file": self.rel(located[1]),
                    "line": located[0].lineno,
                }
            )
            return Result(Facts(), [UNKNOWN])
        self._active.add(key)
        try:
            walker = _Walker(self, fn, self_obj, located[0], located[1], bindings, depth)
            result = walker.run()
        except RecursionError:
            result = Result(Facts(), [UNKNOWN])
        except Exception as exc:
            facts = Facts()
            facts.unresolved.append(
                {
                    "file": self.rel(located[1]),
                    "line": located[0].lineno,
                    "what": f"analyzer error: {type(exc).__name__}: {exc}",
                    "reason": "internal",
                }
            )
            result = Result(facts, [UNKNOWN])
        finally:
            self._active.discard(key)
        self._memo[key] = result
        code = fn.__code__
        self.visited_functions.add((os.path.realpath(code.co_filename), code.co_firstlineno))
        return result


class _Walker:
    """Walks one function body with an abstract environment."""

    def __init__(
        self, an: Analyzer, fn: Any, self_obj: Any, node: Any, path: str, bindings: dict, depth: int
    ) -> None:
        self.an = an
        self.fn = fn
        self.self_obj = self_obj
        self.node = node
        self.path = path
        self.rel = an.rel(path)
        self.depth = depth
        self.facts = Facts()
        self.ret: list = []
        self.env: dict[str, list] = {}
        self.globals = getattr(fn, "__globals__", {})
        self.closure: dict[str, Any] = {}
        code = fn.__code__
        for name, cell in zip(code.co_freevars, fn.__closure__ or ()):
            try:
                self.closure[name] = cell.cell_contents
            except ValueError:
                pass
        self._called_nested: set[int] = set()
        self._own_prompts: dict[str, tuple] = {}
        self._declared_global: set[str] = {
            n for g in ast.walk(node) if isinstance(g, ast.Global) for n in g.names
        }
        self._nested: list[NestedDef] = []
        self._bind_params(node.args, bindings, self_obj)

    # ---- setup
    def _bind_params(self, args: ast.arguments, bindings: dict, self_obj: Any) -> None:
        positional = [a.arg for a in args.posonlyargs + args.args]
        for name in positional + [a.arg for a in args.kwonlyargs]:
            self.env[name] = list(bindings.get(name, [UNKNOWN]))
        if args.vararg:
            self.env[args.vararg.arg] = [UNKNOWN]
        if args.kwarg:
            self.env[args.kwarg.arg] = [UNKNOWN]
        if self_obj is not None and positional:
            if isinstance(self_obj, ClassStub):
                self.env[positional[0]] = [self_obj]
            else:
                w = wrap(self_obj) if not inspect.isclass(self_obj) else Obj(self_obj)
                # inside a project wrapper's own method, `self` is the wrapper object,
                # not a model: keep it an Obj so self._llm resolves to the inner model
                if isinstance(w, LLMRef) and not _isinst(self_obj, "BaseLanguageModel") and not _isinst(self_obj, "Runnable"):
                    w = Obj(self_obj)
                self.env[positional[0]] = [w]

    def loc(self, node: Any) -> tuple[str, int]:
        return (self.rel, getattr(node, "lineno", self.node.lineno))

    def event(self, kind: str, label: str, node: Any, **extra: Any) -> None:
        self.facts.events.append(
            Event(kind, label, self.rel, getattr(node, "lineno", 0), (), extra)
        )

    def unresolved(self, node: Any, what: str, reason: str) -> None:
        self.facts.unresolved.append(
            {
                "file": self.rel,
                "line": getattr(node, "lineno", 0),
                "what": short(what),
                "reason": reason,
            }
        )

    # ---- run
    def run(self) -> Result:
        body = self.node.body if isinstance(self.node.body, list) else [ast.Return(self.node.body)]
        self.stmts(body)
        # Nested functions never called inline (callbacks, returned closures): still walk
        # them so nothing they do is invisible; their events are marked deferred.
        for nested in self._nested:
            if id(nested.node) not in self._called_nested:
                before = len(self.facts.events)
                self._inline(nested, [], {}, None)
                for ev in self.facts.events[before:]:
                    ev.extra.setdefault("deferred", True)
        # Prompts referenced here belong to LLM calls made here or in helpers this
        # function called with them (nearest referencing function wins). Copy `extra`:
        # merged events share dicts with memoised callee results.
        own = self._own_prompts
        if own:
            for ev in self.facts.events:
                if ev.kind == "llm" and "prompts" not in ev.extra:
                    ev.extra = {**ev.extra, "prompts": sorted(own)}
        return Result(self.facts, self.ret or [Const(None)])

    # ---- statements
    def stmts(self, body: list) -> None:
        for st in body:
            self.stmt(st)

    def stmt(self, st: Any) -> None:
        if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef)):
            nested = NestedDef(st, self.env)
            self._nested.append(nested)
            self.env[st.name] = [nested]
            for dec in st.decorator_list:
                self.ev(dec)
        elif isinstance(st, ast.ClassDef):
            return
        elif isinstance(st, (ast.Import, ast.ImportFrom)):
            self._local_import(st)
        elif isinstance(st, ast.Assign):
            val = self.ev(st.value)
            for target in st.targets:
                self.assign(target, val, st.value)
        elif isinstance(st, ast.AnnAssign):
            val = self.ev(st.value) if st.value else [UNKNOWN]
            if st.value is not None:
                self.assign(st.target, val, st.value)
        elif isinstance(st, ast.AugAssign):
            val = self.ev(st.value)
            self.assign(st.target, val, st.value, augment=True)
        elif isinstance(st, ast.Return):
            if st.value is None:
                self.ret.append(Const(None))
            else:
                self.ret.extend(self.ev(st.value))
        elif isinstance(st, ast.Expr):
            self.ev(st.value)
        elif isinstance(st, (ast.For, ast.AsyncFor)):
            it = self.ev(st.iter)
            self.assign(st.target, elements(it), st.iter)
            self.stmts(st.body)
            self.stmts(st.orelse)
        elif isinstance(st, ast.While) or isinstance(st, ast.If):
            self.ev(st.test)
            self.stmts(st.body)
            self.stmts(st.orelse)
        elif isinstance(st, (ast.With, ast.AsyncWith)):
            for item in st.items:
                val = self.ev(item.context_expr)
                if item.optional_vars is not None:
                    self.assign(item.optional_vars, val, item.context_expr)
            self.stmts(st.body)
        elif isinstance(st, ast.Try) or type(st).__name__ == "TryStar":
            self.stmts(st.body)
            for handler in st.handlers:
                if handler.name:
                    self.env[handler.name] = [UNKNOWN]
                self.stmts(handler.body)
            self.stmts(st.orelse)
            self.stmts(st.finalbody)
        elif type(st).__name__ == "Match":
            self.ev(st.subject)
            for case in st.cases:
                self.stmts(case.body)
        else:
            for child in ast.iter_child_nodes(st):
                if isinstance(child, ast.expr):
                    self.ev(child)
                elif isinstance(child, ast.stmt):
                    self.stmt(child)

    def _local_import(self, st: Any) -> None:
        """Function-local imports (common to dodge import cycles) bind live objects."""
        import importlib
        import sys

        def load(name: str) -> Any:
            mod = sys.modules.get(name)
            if mod is None:
                try:
                    mod = importlib.import_module(name)
                except Exception:
                    return None
            return mod

        if isinstance(st, ast.Import):
            for alias in st.names:
                mod = load(alias.name)
                bind = alias.asname or alias.name.split(".")[0]
                top = load(alias.name.split(".")[0]) if not alias.asname else mod
                self.env[bind] = [Obj(top)] if top is not None else [UNKNOWN]
            return
        base = st.module or ""
        if st.level:
            pkg = (getattr(self.fn, "__module__", "") or "").split(".")
            pkg = pkg[: len(pkg) - st.level] if len(pkg) >= st.level else []
            base = ".".join(pkg + ([st.module] if st.module else []))
        mod = load(base)
        for alias in st.names:
            bind = alias.asname or alias.name
            if mod is None or alias.name == "*":
                self.env[bind] = [UNKNOWN]
                continue
            val = safe_getattr(mod, alias.name)
            if val is _SENTINEL:
                val = load(f"{base}.{alias.name}")
            self.env[bind] = (
                [self._note(wrap(val), bind, st)]
                if val is not None and val is not _SENTINEL
                else [UNKNOWN]
            )

    def assign(self, target: Any, val: list, value_node: Any, augment: bool = False) -> None:
        if isinstance(target, ast.Name):
            if target.id in self._declared_global:
                key = (getattr(self.fn, "__module__", ""), target.id)
                self.an.global_assigns.setdefault(key, []).extend(_keep(val))
            if augment:
                self.env.setdefault(target.id, []).extend(val)
            else:
                # flow-insensitive union keeps both branches of an if/else
                prev = self.env.get(target.id, [])
                keep = [a for a in prev if not isinstance(a, _UnknownType)]
                self.env[target.id] = keep + list(val) if keep else list(val)
        elif isinstance(target, (ast.Tuple, ast.List)):
            seq_items = None
            for atom in val:
                if (
                    isinstance(atom, Seq)
                    and atom.positions
                    and len(atom.positions) == len(target.elts)
                ):
                    for i, elt in enumerate(target.elts):
                        if not isinstance(elt, ast.Starred):
                            self.assign(elt, list(atom.positions[i]) or [UNKNOWN], value_node)
                    return
                if isinstance(atom, Seq) and len(atom.items) == len(target.elts):
                    seq_items = atom.items
                elif (
                    isinstance(atom, Obj)
                    and isinstance(atom.value, tuple)
                    and len(atom.value) == len(target.elts)
                ):
                    seq_items = tuple(wrap(x) for x in atom.value)
            tainted = [a for a in val if isinstance(a, (LLMRef, StateRef))]
            for i, elt in enumerate(target.elts):
                if isinstance(elt, ast.Starred):
                    elt = elt.value
                item = [seq_items[i]] if seq_items else (tainted or [UNKNOWN])
                self.assign(elt, item, value_node)
        elif isinstance(target, ast.Attribute):
            base = self.ev(target.value)
            for atom in base:
                if isinstance(atom, StateRef):
                    self.facts.add_mut(atom.field or target.attr, self.loc(target))
                elif isinstance(atom, ClassStub):
                    slot = self.an.stub_attrs.setdefault(id(atom), {})
                    slot.setdefault(target.attr, []).extend(_keep(val))
        elif isinstance(target, ast.Subscript):
            base = self.ev(target.value)
            key = self.ev(target.slice)
            for atom in base:
                if isinstance(atom, StateRef):
                    name = atom.field or _const_str(key)
                    if name:
                        self.facts.add_mut(name, self.loc(target))
            if isinstance(target.value, ast.Name):
                k = _const_str(key)
                cur = self.env.get(target.value.id, [])
                new = []
                for atom in cur:
                    if isinstance(atom, DictKeys):
                        vals = atom.values + tuple(_keep(val))
                        atom = (
                            DictKeys(
                                atom.keys | {k},
                                atom.partial,
                                vals,
                                atom.kv + ((k, tuple(_keep(val))),),
                                atom.sites + ((k, self.loc(target)),),
                            )
                            if k
                            else DictKeys(atom.keys, True, vals, atom.kv, atom.sites)
                        )
                    new.append(atom)
                self.env[target.value.id] = new
        elif isinstance(target, ast.Starred):
            self.assign(target.value, val, value_node)

    # ---- expressions
    def lookup(self, name: str, node: Any) -> list:
        if name in self.env:
            return self.env[name]
        if name in self.closure:
            return [self._note(wrap(self.closure[name]), name, node)]
        if name in self.globals:
            value = self.globals[name]
            atoms = [self._note(wrap(value), name, node)]
            if value is None:
                atoms += self.an.infer_global(getattr(self.fn, "__module__", ""), name, self.depth)
            return atoms
        if hasattr(builtins, name):
            return [Obj(getattr(builtins, name))]
        return [UNKNOWN]

    def _note(self, atom: Any, name: str, node: Any) -> Any:
        """Record prompt-like values referenced in this function."""
        value = getattr(atom, "value", None)
        if isinstance(atom, Obj) and (
            (isinstance(value, str) and len(value) >= PROMPT_MIN_LEN)
            or _isinst(value, "BasePromptTemplate")
        ):
            self.facts.prompts.setdefault(name, self.loc(node))
            self._own_prompts.setdefault(name, self.loc(node))
            self.an.note_prompt(name, value, self.globals)
        return atom

    def ev(self, node: Any) -> list:
        if node is None:
            return [UNKNOWN]
        if isinstance(node, ast.Constant):
            return [Const(node.value)] if isinstance(node.value, (str, int)) else [UNKNOWN]
        if isinstance(node, ast.Name):
            return self.lookup(node.id, node)
        if isinstance(node, ast.Attribute):
            return self.ev_attr(node)
        if isinstance(node, ast.Call):
            return self.ev_call(node)
        if isinstance(node, ast.Await):
            return self.ev(node.value)
        if isinstance(node, ast.JoinedStr):
            parts = []
            for v in node.values:
                if isinstance(v, ast.Constant):
                    parts.append(str(v.value))
                else:
                    inner = self.ev(v.value)
                    c = _const_str(inner)
                    parts.append(c if c is not None else "{" + ast.unparse(v.value) + "}")
            return [Const("".join(parts))]
        if isinstance(node, ast.BinOp):
            left, right = self.ev(node.left), self.ev(node.right)
            if isinstance(node.op, ast.BitOr):
                llms = [a for a in left + right if isinstance(a, LLMRef)]
                if llms:  # LCEL: prompt | llm | parser
                    first = llms[0]
                    return [LLMRef(first.origin, first.ops + ("pipe",), first.tools, first.schema)]
            if isinstance(node.op, ast.Add):
                lc, rc = _const_str(left), _const_str(right)
                if lc is not None and rc is not None:
                    return [Const(lc + rc)]
                if _is_seqish(left) or _is_seqish(right):
                    return [Seq(tuple(elements(left) + elements(right)))]
            return [UNKNOWN]
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            items: list = []
            positions: list = []
            starred = False
            for elt in node.elts:
                if isinstance(elt, ast.Starred):
                    starred = True
                    items.extend(elements(self.ev(elt.value)))
                else:
                    val = self.ev(elt)
                    positions.append(tuple(_keep(val)))
                    items.extend(val)
            return [Seq(tuple(items), () if starred else tuple(positions))]
        if isinstance(node, ast.Dict):
            keys: set = set()
            partial = False
            values: list = []
            kv: list = []
            sites: list = []
            for k, v in zip(node.keys, node.values):
                vv = self.ev(v)
                if k is None:  # **spread
                    spread = [a for a in vv if isinstance(a, DictKeys)]
                    if spread:
                        for sp in spread:
                            keys |= sp.keys
                            partial |= sp.partial
                            values.extend(sp.values)
                            kv.extend(sp.kv)
                            sites.extend(sp.sites)
                    else:
                        partial = True
                    continue
                values.extend(_keep(vv))
                ks = _const_str(self.ev(k))
                if ks is None:
                    partial = True
                else:
                    keys.add(ks)
                    kv.append((ks, tuple(_keep(vv))))
                    sites.append((ks, self.loc(k)))
            return [DictKeys(frozenset(keys), partial, tuple(values[:200]), tuple(kv), tuple(sites))]
        if isinstance(node, ast.Subscript):
            return self.ev_subscript(node)
        if isinstance(node, (ast.IfExp,)):
            self.ev(node.test)
            return self.ev(node.body) + self.ev(node.orelse)
        if isinstance(node, ast.BoolOp):
            out: list = []
            for v in node.values:
                out.extend(self.ev(v))
            return out
        if isinstance(node, ast.NamedExpr):
            val = self.ev(node.value)
            self.assign(node.target, val, node.value)
            return val
        if isinstance(node, ast.Starred):
            return elements(self.ev(node.value))
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            for gen in node.generators:
                self.assign(gen.target, elements(self.ev(gen.iter)), gen.iter)
                for cond in gen.ifs:
                    self.ev(cond)
            if isinstance(node, ast.DictComp):
                self.ev(node.key)
                return [DictKeys(frozenset(), True, tuple(_keep(self.ev(node.value))))]
            return [Seq(tuple(self.ev(node.elt)))]
        if isinstance(node, ast.Lambda):
            nested = NestedDef(node, self.env)
            self._nested.append(nested)
            return [nested]
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.expr):
                self.ev(child)
        return [UNKNOWN]

    def ev_attr(self, node: ast.Attribute) -> list:
        base = self.ev(node.value)
        out: list = []
        for atom in base:
            if isinstance(atom, StateRef):
                if atom.field is None and node.attr in STATE_METHODS:
                    out.append(Method(node.attr, atom))
                elif atom.field is None:
                    self.facts.add_read(node.attr, self.loc(node))
                    out.append(StateRef(node.attr))
                else:
                    out.append(Method(node.attr, atom))
            elif isinstance(atom, (LLMRef, GraphRef, ToolRef, Seq, DictKeys)):
                out.append(Method(node.attr, atom))
            elif isinstance(atom, Obj):
                value = atom.value
                if isinstance(value, (dict, list, tuple, set)):
                    out.append(Method(node.attr, atom))
                    continue
                got = safe_getattr(value, node.attr)
                if got is _SENTINEL:
                    out.append(Method(node.attr, atom))
                else:
                    out.append(self._note(wrap(got), node.attr, node))
            elif isinstance(atom, ClassStub):
                out.extend(self.an.stub_attr(atom, node.attr, self.depth))
            elif isinstance(atom, LibObj):
                out.append(LibObj(atom.cls, atom.path + (node.attr,), atom.base_url))
            else:
                out.append(UNKNOWN)
        return out or [UNKNOWN]

    def ev_subscript(self, node: ast.Subscript) -> list:
        base = self.ev(node.value)
        key = self.ev(node.slice)
        k = _const_str(key)
        out: list = []
        for atom in base:
            if isinstance(atom, StateRef):
                if atom.field is None and k:
                    self.facts.add_read(k, self.loc(node))
                    out.append(StateRef(k))
                else:
                    out.append(atom)
            elif isinstance(atom, Obj) and atom.value is os.environ:  # env read: the node's env list
                self.event("env", k or "{" + ast.unparse(node.slice) + "}", node, name=k, has_default=False)
                out.append(UNKNOWN)
            elif isinstance(atom, Obj) and isinstance(atom.value, dict):
                if k is not None and k in atom.value:
                    out.append(wrap(atom.value[k]))
                else:
                    out.extend(elements([atom]))
            elif isinstance(atom, Obj) and isinstance(atom.value, (list, tuple)):
                idx = next(
                    (a.value for a in key if isinstance(a, Const) and isinstance(a.value, int)),
                    None,
                )
                if idx is not None and -len(atom.value) <= idx < len(atom.value):
                    out.append(wrap(atom.value[idx]))
                else:
                    out.extend(elements([atom]))
            elif isinstance(atom, Seq):
                out.extend(atom.items)
            elif isinstance(atom, DictKeys):
                out.extend(atom.get(k))
            elif isinstance(atom, LLMRef):
                out.append(atom)
        return out or [UNKNOWN]

    # ---- calls
    def ev_call(self, node: ast.Call) -> list:
        args = [self.ev(a.value if isinstance(a, ast.Starred) else a) for a in node.args]
        kwargs = {kw.arg: self.ev(kw.value) for kw in node.keywords if kw.arg}
        for kw in node.keywords:
            if kw.arg is None:
                self.ev(kw.value)
        func = node.func
        attr = func.attr if isinstance(func, ast.Attribute) else None
        if (
            attr in ("update", "setdefault")
            and isinstance(func.value, ast.Name)
            and any(isinstance(a, DictKeys) for a in self.env.get(func.value.id, []))
        ):
            return self._dict_update(func.value.id, attr, args, kwargs, node)
        if attr and (INVOKE_RE.match(attr) or attr == "create"):
            self.an.visited_sites.add((os.path.realpath(self.path), node.lineno))

        # super().method(...)
        if (
            isinstance(func, ast.Attribute)
            and isinstance(func.value, ast.Call)
            and isinstance(func.value.func, ast.Name)
            and func.value.func.id == "super"
        ):
            target = self._super_method(func.attr)
            if target is not None:
                return self.call_value([Obj(target)], node, args, kwargs, func)
            return [UNKNOWN]

        # getattr(state, "x") / hasattr(state, "x")
        if isinstance(func, ast.Name) and func.id in ("getattr", "hasattr") and args:
            if any(isinstance(a, StateRef) and a.field is None for a in args[0]):
                name = _const_str(args[1]) if len(args) > 1 else None
                if name:
                    self.facts.add_read(name, self.loc(node.args[1]))  # the line with the name, when the call spans several
                    return [StateRef(name)]
                self.facts.add_read("*dynamic*", self.loc(node))
                self.unresolved(node, ast.unparse(node), "dynamic state field access")
                return [UNKNOWN]

        fvals = self.ev(func)
        return self.call_value(fvals, node, args, kwargs, func)

    def _kw_sites(self, node: Any) -> tuple:
        return tuple((k.arg, self.loc(k)) for k in getattr(node, "keywords", []) if k.arg)

    def _dict_update(self, var: str, attr: str, args: list, kwargs: dict, node: Any) -> list:
        """``d.update({...})`` / ``d.setdefault(k, v)`` on a dict being built."""
        add_keys: set = set(kwargs)
        add_vals: list = [x for v in kwargs.values() for x in _keep(v)]
        add_sites = self._kw_sites(node)
        partial = False
        if attr == "setdefault" and args:
            k = _const_str(args[0])
            if k:
                add_keys.add(k)
                add_sites += ((k, self.loc(node)),)
            partial = k is None
            if len(args) > 1:
                add_vals.extend(_keep(args[1]))
        if attr == "update":
            for a in args[0] if args else []:
                if isinstance(a, DictKeys):
                    add_keys |= set(a.keys)
                    partial |= a.partial
                    add_vals.extend(a.values)
                    add_sites += a.sites
                else:
                    partial = True
        add_kv = tuple((k, tuple(_keep(v))) for k, v in kwargs.items())
        for a in args[0] if args and attr == "update" else []:
            if isinstance(a, DictKeys):
                add_kv += a.kv
        self.env[var] = [
            DictKeys(
                a.keys | add_keys, a.partial or partial, a.values + tuple(add_vals), a.kv + add_kv, a.sites + add_sites
            )
            if isinstance(a, DictKeys)
            else a
            for a in self.env[var]
        ]
        return [UNKNOWN]

    def call_value(self, fvals: list, node: Any, args: list, kwargs: dict, func: Any) -> list:
        out: list = []
        handled = False
        for atom in fvals:
            res = self._call_atom(atom, node, args, kwargs)
            if res is not None:
                handled = True
                out.extend(res)
        if not handled:
            text = ast.unparse(func) if func is not None else "?"
            attr = func.attr if isinstance(func, ast.Attribute) else ""
            if attr and INVOKE_RE.match(attr):
                self.unresolved(node, ast.unparse(node), "invoke on unresolved receiver")
            elif attr == "create" and re.search(r"embedd", text):
                self.event("embedding", short(text), node, confidence="by-name")
            elif attr == "create" and re.search(r"completions|messages|responses", text):
                self.event("llm", short(text), node, confidence="by-name")
            elif any(
                isinstance(a, StateRef) and a.field is None
                for v in args + list(kwargs.values())
                for a in v
            ):
                self.unresolved(node, ast.unparse(node), "state passed to unresolved callee")
            return [UNKNOWN]
        return out or [UNKNOWN]

    def _super_method(self, name: str) -> Any:
        if self.self_obj is None:
            return None
        owner_name = self.fn.__qualname__.rsplit(".", 1)[0]
        mro = type(self.self_obj).__mro__
        for i, cls in enumerate(mro):
            if cls.__qualname__ == owner_name:
                for nxt in mro[i + 1 :]:
                    if name in vars(nxt):
                        return getattr(super(cls, self.self_obj), name, None)
        return None

    def _call_atom(self, atom: Any, node: Any, args: list, kwargs: dict) -> list | None:
        if isinstance(atom, Method):
            return self._call_method(atom, node, args, kwargs)
        if isinstance(atom, NestedDef):
            self._called_nested.add(id(atom.node))
            return self._inline(atom, args, kwargs, node)
        if isinstance(atom, BoundStub):
            if self._model_call(atom.func, node, args, kwargs):
                return [UNKNOWN]
            bindings = self._bind_call(atom.func, atom.stub, args, kwargs)
            return self._merge_call(atom.func, atom.stub, bindings, node)
        if isinstance(atom, LibObj):
            return self._call_lib(atom, node, args, kwargs)
        if isinstance(atom, ClassStub):
            res = [
                self._call_atom(c, node, args, kwargs)
                for c in self.an.stub_attr(atom, "__call__", self.depth)
                if isinstance(c, BoundStub)
            ]
            return [x for r in res if r for x in r] or None
        if isinstance(atom, LLMRef):  # calling a model object directly
            return None
        if isinstance(atom, GraphRef):
            return None
        if not isinstance(atom, Obj):
            return None
        target = atom.value
        if target is _t("interrupt"):
            payload = ast.unparse(node.args[0]) if getattr(node, "args", None) else ""
            self.event("interrupt", f"interrupt({short(payload, 80)})", node)
            return [UNKNOWN]
        if target is _t("Command"):
            goto = tuple(x for a in kwargs.get("goto", []) for x in _const_strs(a))
            upd = next((a for a in kwargs.get("update", []) if isinstance(a, DictKeys)), None)
            if goto:
                self.event("command", f"Command(goto={', '.join(goto)})", node, goto=list(goto))
            elif kwargs.get("goto"):  # a computed goto used to vanish silently
                self.unresolved(node, ast.unparse(node), "Command(goto) target computed at runtime")
            return [CommandVal(goto, upd)]
        if target is _t("Send"):
            dest = _const_str(args[0]) if args else None
            self.event("send", f"Send({dest or '?'})", node, goto=[dest] if dest else [])
            return [UNKNOWN]
        if target is getattr and len(args) >= 2 and len(getattr(node, "args", [])) >= 2:
            # getattr(self, "name") / getattr(self, f"_handle_{kind}"): the candidates
            # are the attributes whose name matches the constant prefix
            name_node = node.args[1]
            const = None if isinstance(name_node, ast.JoinedStr) else _const_str(args[1])
            prefix = None
            if const is None and isinstance(name_node, ast.JoinedStr) and name_node.values:
                first = name_node.values[0]
                if isinstance(first, ast.Constant) and isinstance(first.value, str) and len(first.value) >= 2:
                    prefix = first.value
            out: list = []
            for atom in args[0]:
                if not isinstance(atom, Obj) or isinstance(atom.value, (dict, list, tuple, set, str)):
                    continue
                obj = atom.value
                names = [const] if const else [n for n in dir(type(obj)) if prefix and n.startswith(prefix)][:30]
                for n in names:
                    got = safe_getattr(obj, n)
                    if got is not _SENTINEL:
                        out.append(wrap(got))
            if out:
                if prefix:
                    self.event("dispatch", f"getattr dispatch over {len(out)} methods ({prefix}*)", node)
                return out
        if target in PASS_THROUGH_BUILTINS and args:
            return [Seq(tuple(elements(args[0])))]
        if target is next and args:
            return elements(args[0])
        if target is dict:
            return [DictKeys(frozenset(k for k in kwargs), False, sites=self._kw_sites(node))]
        if inspect.isclass(target):
            base_llm = _t("BaseLanguageModel")
            if base_llm is not None and issubclass(target, base_llm):
                return [LLMRef(origin=target)]
            if self.an.is_project_class(target):
                init = next(
                    (vars(k)["__init__"] for k in target.__mro__ if "__init__" in vars(k)), None
                )
                bindings = {}
                if isinstance(init, types.FunctionType) and self.an.is_project_fn(init):
                    bindings = self._bind_call(init, True, args, kwargs)
                return [self.an.stub(target, bindings)]
            top = (getattr(target, "__module__", "") or "").split(".")[0]
            if top in RESOURCE_MODULES:  # a client: its method calls become resource events
                return [LibObj(target, (), None)]
            if top in HTTP_MODULES or top in SDK_MODULES:
                base = kwargs.get("base_url") or kwargs.get("azure_endpoint")
                base_text = _const_str(base) if base else None
                if base and base_text is None:
                    kw = next(
                        (k for k in node.keywords if k.arg in ("base_url", "azure_endpoint")), None
                    )
                    base_text = "{" + ast.unparse(kw.value) + "}" if kw else None
                return [LibObj(target, (), base_text)]
            return [UNKNOWN]
        if isinstance(target, types.BuiltinFunctionType) or not callable(target):
            return [UNKNOWN] if callable(target) else None
        module = getattr(target, "__module__", "") or ""
        # env reads, and data-store calls on live (module-level) clients
        if target is os.getenv or (getattr(target, "__self__", None) is os.environ and getattr(target, "__name__", "") == "get"):
            name = _const_str(args[0]) if args else None
            self.event("env", name or "{" + (ast.unparse(node.args[0]) if node.args else "?") + "}", node, name=name,
                       has_default=len(node.args) > 1 or bool(node.keywords))
            return [UNKNOWN]
        slf = getattr(target, "__self__", None)
        if slf is not None and not inspect.ismodule(slf):
            smod = getattr(type(slf), "__module__", "") or ""
            if smod.split(".")[0] in RESOURCE_MODULES:
                op = getattr(target, "__name__", "?")
                if not RESOURCE_SKIP.match(op):
                    self._resource_event(smod, op, node, type(slf).__name__)
                return [LibObj(type(slf), (op, "()"), None)]
        if module.split(".")[0] in HTTP_MODULES and getattr(target, "__name__", "") in HTTP_VERBS:
            self._http_event(target, node, args, kwargs)
            return [UNKNOWN]
        if module.startswith("openai.") or module.startswith("anthropic."):
            qn = getattr(target, "__qualname__", "")
            if "Embeddings" in qn:
                self.event("embedding", qn, node)
            elif any(s in qn for s in ("Completions", "Messages", "Responses")):
                self.event("llm", qn, node, sdk=module.split(".")[0])
            return [UNKNOWN]
        return self._follow(target, node, args, kwargs)

    def _call_method(self, m: Method, node: Any, args: list, kwargs: dict) -> list | None:
        recv, name = m.recv, m.name
        if isinstance(recv, StateRef):
            if name in MUTATORS:
                self.facts.add_mut(recv.field or "?", self.loc(node))
            elif name in STATE_WHOLE_READERS and recv.field is None:
                self.facts.add_read("*all*", self.loc(node))
            elif name == "get" and recv.field is None and args:
                key = _const_str(args[0])
                if key:
                    self.facts.add_read(key, self.loc(node.args[0]))
                    return [StateRef(key)]
            elif name == "model_copy" and recv.field is None:
                upd = [a for a in kwargs.get("update", []) if isinstance(a, DictKeys)]
                return upd or [UNKNOWN]
            return [UNKNOWN]
        if isinstance(recv, LLMRef):
            if name in LLM_CHAIN_METHODS:
                tools = recv.tools
                schema = recv.schema
                if name == "bind_tools" and args:
                    tools = tools + tuple(_tool_names(elements(args[0])))
                if name == "with_structured_output" and node.args:
                    schema = ast.unparse(node.args[0])
                    cls = next((a.value for a in args[0] if isinstance(a, Obj) and inspect.isclass(a.value)), None) if args else None
                    if cls is not None:
                        schema = self.an.note_schema(cls) or schema
                return [LLMRef(recv.origin, recv.ops + (name,), tools, schema)]
            if INVOKE_RE.match(name):
                label = ".".join(("llm",) + recv.ops + (name,))
                extra: dict = {
                    "method": name,
                    "stream": "stream" in name,
                    "receiver": ast.unparse(node.func.value)
                    if isinstance(node.func, ast.Attribute)
                    else "",
                }
                if recv.tools:
                    extra["tools"] = sorted(set(recv.tools))
                if recv.schema:
                    extra["structured_output"] = recv.schema
                model = llm_model_name(recv.origin) if recv.origin is not None else None
                if model:
                    extra["model"] = model
                self.event("llm", label, node, **extra)
                self._visit_wrapper_method(recv.origin, name)
                return [UNKNOWN]
            # a project wrapper's own method with a non-invoke name (wrapper.ask(...)):
            # follow it, so the inner self._llm.ainvoke becomes the event
            if recv.origin is not None and not recv.ops and not inspect.isclass(recv.origin):
                meth = inspect.getattr_static(type(recv.origin), name, None)
                if isinstance(meth, types.FunctionType) and self.an.is_project_fn(meth):
                    bindings = self._bind_call(meth, recv.origin, args, kwargs)
                    return self._merge_call(meth, recv.origin, bindings, node) or [UNKNOWN]
            return [UNKNOWN]
        if isinstance(recv, GraphRef):
            if INVOKE_RE.match(name):
                self.an.graphs[id(recv.graph)] = recv.graph
                self.event(
                    "subgraph", f"{_graph_name(recv.graph)}.{name}", node, graph_id=id(recv.graph)
                )
                return [UNKNOWN]
            got = safe_getattr(recv.graph, name)
            return (
                self._call_atom(wrap(got), node, args, kwargs)
                if got is not _SENTINEL
                else [UNKNOWN]
            )
        if isinstance(recv, ToolRef):
            tool = recv.tool
            self.an.tools[id(tool)] = tool
            if INVOKE_RE.match(name) or name in ("run", "arun"):
                self.event("tool", f"{tool.name}.{name}", node, tool=tool.name)
                for fn, slf in _tool_functions(tool):
                    if self.an.is_project_fn(fn):
                        self._merge_call(fn, slf, {}, node)
                return [UNKNOWN]
            return [UNKNOWN]
        if isinstance(recv, DictKeys):
            if name in ("get", "pop", "setdefault"):
                key = _const_str(args[0]) if args else None
                vals = [v for v in recv.get(key) if not isinstance(v, _UnknownType)]
                if key is None and any(isinstance(v, (ToolRef, GraphRef, LLMRef)) for v in vals):
                    self.event("dispatch", f"dict dispatch over {len(vals)} values", node)
                return vals or [UNKNOWN]
            if name == "values":
                return [Seq(recv.values)]
            if name == "copy":
                return [recv]
            return [UNKNOWN]
        if isinstance(recv, Seq):
            return [recv] if name == "copy" else [UNKNOWN]
        if isinstance(recv, Obj):
            value = recv.value
            if isinstance(value, dict):
                if name in ("get", "pop", "setdefault"):
                    key = _const_str(args[0]) if args else None
                    if key is not None and key in value:
                        return [wrap(value[key])]
                    cands = list(value.values())
                    if cands and any(callable(c) for c in cands):
                        self.event(
                            "dispatch",
                            f"registry dispatch over {len(cands)} entries",
                            node,
                            candidates=[str(k) for k in list(value)[:50]],
                        )
                    return [wrap(c) for c in cands[:200]] or [UNKNOWN]
                if name in ("values",):
                    return [Seq(tuple(wrap(v) for v in list(value.values())[:200]))]
                if name in ("items", "keys"):
                    return [Seq(tuple(wrap(k) for k in list(value)[:200]))]
                return [UNKNOWN]
            if isinstance(value, (list, tuple, set)):
                if name in ("copy",):
                    return [Seq(tuple(wrap(v) for v in value))]
                return [UNKNOWN]
            return None
        return None

    def _visit_wrapper_method(self, origin: Any, name: str) -> None:
        """Walk a project LLM wrapper's own method so its internals count as reached.

        The call is already recorded as one LLM event; facts from inside the wrapper
        (retries, logging, the inner ``_llm.ainvoke``) are not re-reported.
        """
        if origin is None or inspect.isclass(origin):
            return
        meth = inspect.getattr_static(type(origin), name, None)
        if isinstance(meth, types.FunctionType) and self.an.is_project_fn(meth):
            self.an.analyze(meth, origin, {}, self.depth + 1)

    # ---- following into project code
    def _follow(self, target: Any, node: Any, args: list, kwargs: dict) -> list | None:
        if is_pregel(target):
            return None
        pairs = unwrap_callable(target)
        if not pairs:
            return None
        out: list = []
        followed = False
        for fn, slf in pairs:
            if not self.an.is_project_fn(fn):
                continue
            if self._model_call(fn, node, args, kwargs):
                return [UNKNOWN]
            bindings = self._bind_call(fn, slf, args, kwargs)
            out.extend(self._merge_call(fn, slf, bindings, node))
            followed = True
        if not followed:
            # Library callable that wraps runnables (e.g. RunnableLambda.ainvoke bound
            # method): if it is a bound invoke on a runnable, unwrap the runnable.
            slf = getattr(target, "__self__", None)
            meth = getattr(target, "__name__", "")
            if slf is not None and INVOKE_RE.match(meth):
                if is_llm(slf):
                    self.event(
                        "llm", f"{type(slf).__name__}.{meth}", node, model=llm_model_name(slf)
                    )
                    return [UNKNOWN]
                if is_pregel(slf):
                    self.an.graphs[id(slf)] = slf
                    self.event("subgraph", f"{_graph_name(slf)}.{meth}", node, graph_id=id(slf))
                    return [UNKNOWN]
                if is_tool(slf):
                    return self._call_method(Method(meth, ToolRef(slf)), node, args, kwargs)
                inner = unwrap_callable(slf)
                for fn, inner_self in inner:
                    if self.an.is_project_fn(fn):
                        bindings = self._bind_call(fn, inner_self, args[:1], {})
                        out.extend(self._merge_call(fn, inner_self, bindings, node))
                        followed = True
                if not followed:
                    self.unresolved(
                        node,
                        ast.unparse(node),
                        f"{meth} on library object {type(slf).__name__} "
                        "with no project code inside",
                    )
            if not followed:
                self._callbacks(target, node, args, kwargs)
        if returns_model(target) and not any(isinstance(a, LLMRef) for a in out):
            return [LLMRef(origin=target)]
        return out or [UNKNOWN]

    def _resource_event(self, module: str, op: str, node: Any, client: str = "") -> None:
        """One data-store use (redis.lpush, Session.add, Connection.execute, CosmosClient ...).
        Never reads the live client object: importguard may have filled it from the real .env."""
        parts = module.split(".")
        service = ".".join(parts[:2]) if parts[0] == "azure" and len(parts) > 1 else parts[0]
        src = ast.unparse(node)
        verbs = {v.upper() for v in SQL_VERB.findall(src)}
        tables = {m.lower() for m in SQL_TABLE.findall(src)} if verbs else set()
        for n in ast.walk(node):  # ORM classes named anywhere in the call (select(Booking), s.add(r))
            if isinstance(n, ast.Name):
                for atom in self.lookup(n.id, n):
                    cls = atom.cls if isinstance(atom, ClassStub) else getattr(atom, "value", None)
                    tn = getattr(cls, "__tablename__", None) if inspect.isclass(cls) else None
                    if isinstance(tn, str):
                        tables.add(tn)
        if verbs & {"INSERT", "UPDATE", "DELETE", "MERGE"} or (not verbs and WRITE_OP.search(op)):
            rw = "write" if not verbs & {"SELECT"} else "read+write"
        elif verbs or READ_OP.search(op):
            rw = "read"
        else:
            rw = "use"
        root = node.func
        while isinstance(root, (ast.Attribute, ast.Call)):
            root = root.value if isinstance(root, ast.Attribute) else root.func
        recv = root.id if isinstance(root, ast.Name) else None
        glob = bool(recv and recv not in self.env and recv in self.globals)
        mod = getattr(self.fn, "__module__", "")
        self.event("resource", f"{service}.{op}", node, service=service, client=client, op=op, rw=rw,
                   tables=sorted(tables), receiver=recv, receiver_global=glob,
                   module_env=module_env(mod, recv if glob else None, service.split(".")[0]))

    def _call_lib(self, obj: LibObj, node: Any, args: list, kwargs: dict) -> list:
        cmod = getattr(obj.cls, "__module__", "") or ""
        top = cmod.split(".")[0]
        if top in RESOURCE_MODULES:
            name = obj.path[-1] if obj.path else "__call__"
            if not RESOURCE_SKIP.match(name) and name != "()":
                self._resource_event(cmod, name, node, getattr(obj.cls, "__name__", ""))
            return [LibObj(obj.cls, obj.path + ("()",), obj.base_url)]
        name = obj.path[-1] if obj.path else "__call__"
        dotted = ".".join((obj.cls.__name__,) + obj.path)
        if top in HTTP_MODULES and name in HTTP_VERBS:
            url_val = kwargs.get("url") or (
                args[1] if name == "request" and len(args) > 1 else args[0] if args else None
            )
            path = _const_str(url_val) if url_val else None
            if path is None and getattr(node, "args", None):
                path = "{" + ast.unparse(node.args[0]) + "}"
            url = (obj.base_url or "") + (path or "")
            method = (
                name.upper()
                if name not in ("request", "stream", "send")
                else (_const_str(args[0]) if args else name)
            )
            kind = override_kind(self.an.model_calls, url) or ("decision" if DECISION_URL_RE.search(url) else "http")
            self.event(kind, f"{method} {url}", node, method=method, url=url, client=dotted)
            return [UNKNOWN]
        if top in SDK_MODULES:
            if "embeddings" in obj.path:
                self.event(
                    "embedding", dotted, node, sdk=top, model=_const_str(kwargs.get("model", []))
                )
                return [UNKNOWN]
            if name in ("create", "stream", "parse") and any(
                p in obj.path for p in ("completions", "messages", "responses")
            ):
                self.event(
                    "llm",
                    dotted,
                    node,
                    sdk=top,
                    model=_const_str(kwargs.get("model", [])),
                    stream="stream" in name or bool(kwargs.get("stream")),
                )
                return [UNKNOWN]
        if INVOKE_RE.match(name):
            self.unresolved(node, ast.unparse(node), f"{name} on library object {dotted}")
        return [LibObj(obj.cls, obj.path + ("()",), obj.base_url)]

    def _callbacks(self, target: Any, node: Any, args: list, kwargs: dict) -> None:
        """Project callables handed to a library call (to_thread, run_in_executor,
        executor.submit, add_done_callback, ...) are assumed to run."""
        via = getattr(target, "__name__", type(target).__name__)
        for val in list(args) + list(kwargs.values()):
            for atom in val:
                if isinstance(atom, NestedDef):
                    self._called_nested.add(id(atom.node))
                    self._inline(atom, [], {}, node)
                elif isinstance(atom, BoundStub):
                    res = self.an.analyze(atom.func, atom.stub, {}, self.depth + 1)
                    self.facts.merge(
                        res.facts,
                        f"{atom.func.__qualname__} (callback via {via}, {self.rel}:{node.lineno})",
                    )
                elif (
                    isinstance(atom, Obj)
                    and callable(atom.value)
                    and not inspect.isclass(atom.value)
                ):
                    for fn, slf in unwrap_callable(atom.value):
                        if self.an.is_project_fn(fn):
                            res = self.an.analyze(fn, slf, {}, self.depth + 1)
                            self.facts.merge(
                                res.facts,
                                f"{fn.__qualname__} (callback via {via}, {self.rel}:{node.lineno})",
                            )

    def _merge_call(self, fn: Any, slf: Any, bindings: dict, node: Any) -> list:
        res = self.an.analyze(fn, slf, bindings, self.depth + 1)
        frame = f"{fn.__qualname__} ({self.rel}:{getattr(node, 'lineno', 0)})"
        self.facts.merge(res.facts, frame)
        return res.ret

    def _bind_call(self, fn: Any, slf: Any, args: list, kwargs: dict) -> dict:
        located = self.an.function_ast(fn)
        if located is None:
            return {}
        params = located[0].args
        names = [a.arg for a in params.posonlyargs + params.args]
        if slf is not None and names:
            names = names[1:]
        bindings: dict = {}
        for name, val in zip(names, args):
            bindings[name] = _keep(val)
        kwnames = set(names) | {a.arg for a in params.kwonlyargs}
        for k, v in kwargs.items():
            if k in kwnames:
                bindings[k] = _keep(v)
        return {k: v for k, v in bindings.items() if v}

    def _inline(self, nested: NestedDef, args: list, kwargs: dict, node: Any) -> list:
        """Walk a nested def/lambda in the enclosing environment."""
        saved = self.env
        self.env = dict(nested.env)
        fnode = nested.node
        names = [a.arg for a in fnode.args.posonlyargs + fnode.args.args]
        for name in names + [a.arg for a in fnode.args.kwonlyargs]:
            self.env[name] = [UNKNOWN]
        for name, val in zip(names, args):
            self.env[name] = _keep(val) or [UNKNOWN]
        for k, v in kwargs.items():
            self.env[k] = _keep(v) or [UNKNOWN]
        saved_ret = self.ret
        self.ret = []
        if isinstance(fnode, ast.Lambda):
            result = self.ev(fnode.body)
        else:
            self.stmts(fnode.body)
            result = self.ret or [Const(None)]
        self.ret = saved_ret
        self.env = saved
        return result

    def _model_call(self, fn: Any, node: Any, args: list, kwargs: dict) -> bool:
        """A project function that *is* a model call (pyproject override or decision heuristic):
        record one event and do not follow into it, so its HTTP request is not counted again."""
        module = getattr(fn, "__module__", "") or ""
        qn = getattr(fn, "__qualname__", getattr(fn, "__name__", ""))
        dotted = f"{module}.{qn}"
        kind = override_kind(self.an.model_calls, dotted)
        name = qn.rsplit(".", 1)[-1]
        # owner = module + class, never enclosing functions (<locals>); builders of LLMs are not calls
        owner = module + "." + ".".join(p for p in qn.split(".")[:-1] if p != "<locals>" and p[:1].isupper())
        if kind is None and DECISION_FN_RE.search(name) and DECISION_OWNER_RE.search(owner) and "llm" not in name.lower():
            kind = "decision"
        if kind is None:
            return False
        extra: dict = {"function": dotted}
        if kind == "decision":
            extra["method"] = next((m for k, m in DECISION_METHODS if k in name.lower()), name)
            src = getattr(node, "args", None) or []
            if len(src) > 1:
                extra["labels"] = short(ast.unparse(src[1]), 120)
            elif kwargs.get("criteria") is not None:
                kw = next((k for k in node.keywords if k.arg == "criteria"), None)
                extra["labels"] = short(ast.unparse(kw.value), 120) if kw else None
        self.event(kind, name, node, **extra)
        return True

    def _http_event(self, target: Any, node: Any, args: list, kwargs: dict) -> None:
        verb = getattr(target, "__name__", "request")
        url_val = kwargs.get("url") or (
            args[1] if verb == "request" and len(args) > 1 else args[0] if args else None
        )
        url = _const_str(url_val) if url_val else None
        if url is None and getattr(node, "args", None):
            url = "{" + ast.unparse(node.args[0]) + "}"
        method = (
            verb.upper()
            if verb not in ("request", "send", "stream")
            else (_const_str(args[0]) if args else verb)
        )
        kind = override_kind(self.an.model_calls, url or "") or (
            "decision" if DECISION_URL_RE.search(url or "") else "http"
        )
        self.event(
            kind,
            f"{method} {url}",
            node,
            method=method,
            url=url,
            client=getattr(target, "__module__", ""),
        )


# --------------------------------------------------------------------------- utils
def _own_defs(scope: ast.AST) -> Any:
    """Classes and functions of one scope, also under its if / try / with."""
    for n in ast.iter_child_nodes(scope):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            yield n
        elif isinstance(n, (ast.stmt, ast.excepthandler)):
            yield from _own_defs(n)


def _field_line(cls: ast.ClassDef, name: str) -> int | None:
    """Line of ``name: type`` in a class body (the last one wins, as in Python)."""
    lines = [st.lineno for st in cls.body if isinstance(st, ast.AnnAssign) and getattr(st.target, "id", None) == name]
    return lines[-1] if lines else None


def _dotted(expr: ast.AST, names: dict) -> Any:
    """``Base`` / ``module.Base`` as a live object, None when it is anything else."""
    if isinstance(expr, ast.Name):
        return names.get(expr.id)
    if isinstance(expr, ast.Attribute):
        return getattr(_dotted(expr.value, names), expr.attr, None)
    return None


def _type_text(ann: Any) -> str:
    if ann is None:
        return ""
    if inspect.isclass(ann) and not getattr(ann, "__args__", None):
        return ann.__name__
    return re.sub(r"\b(typing|builtins|[\w.]+\.)(?=\w)", lambda m: "" if m.group(0).endswith(".") else m.group(0), str(ann)).replace("NoneType", "None")


def prompt_template_text(value: Any) -> str | None:
    """Template text of a LangChain prompt (PromptTemplate or ChatPromptTemplate messages)."""
    if isinstance(getattr(value, "template", None), str):
        return value.template
    parts = []
    for m in getattr(value, "messages", None) or []:
        t = getattr(getattr(m, "prompt", None), "template", None)
        role = type(m).__name__.replace("MessagePromptTemplate", "").lower() or "message"
        if isinstance(t, str):
            parts.append(f"[{role}]\n{t}")
        elif isinstance(getattr(m, "content", None), str):
            parts.append(f"[{role}]\n{m.content}")
    return "\n\n".join(parts) or None


def load_model_calls(root: str) -> dict[str, list[str]]:
    """``[tool.langgraph-swagger.model_calls]`` in the project's pyproject.toml:
    ``decision = ["myapp.clients.classifier.*", "*/v1/score"]`` (also ``llm``, ``embedding``).
    Patterns are fnmatch globs over ``module.qualname`` of a project function, or an HTTP URL."""
    path = os.path.join(root, "pyproject.toml")
    try:
        import tomllib

        with open(path, "rb") as fh:
            cfg = tomllib.load(fh)
    except (OSError, ImportError, ValueError):
        return {}
    mc = cfg.get("tool", {}).get("langgraph-swagger", {}).get("model_calls", {})
    return {k: [str(p) for p in v] for k, v in mc.items() if k in ("decision", "llm", "embedding") and isinstance(v, list)}


def override_kind(rules: dict[str, list[str]], name: str) -> str | None:
    import fnmatch

    for kind, pats in rules.items():
        if any(fnmatch.fnmatchcase(name, p) for p in pats):
            return kind
    return None


def _keep(val: list) -> list:
    return [a for a in val if not isinstance(a, _UnknownType)]


def _const_str(val: Any) -> str | None:
    if isinstance(val, list):
        for a in val:
            if isinstance(a, Const) and isinstance(a.value, str):
                return a.value
            if isinstance(a, Obj) and isinstance(a.value, str):
                return a.value
        return None
    return None


def _const_strs(atom: Any) -> list[str]:
    if isinstance(atom, Const) and isinstance(atom.value, str):
        return [atom.value]
    if isinstance(atom, Obj) and isinstance(atom.value, str):
        return [atom.value]
    if isinstance(atom, Seq):
        return [s for a in atom.items for s in _const_strs(a)]
    return []


def _is_seqish(val: list) -> bool:
    return any(
        isinstance(a, Seq) or (isinstance(a, Obj) and isinstance(a.value, (list, tuple)))
        for a in val
    )


def _tool_names(items: list) -> list[str]:
    names = []
    for a in items:
        if isinstance(a, ToolRef):
            names.append(a.tool.name)
        elif isinstance(a, Obj):
            v = a.value
            if isinstance(v, dict) and "name" in v:
                names.append(str(v["name"]))
            elif callable(v) and hasattr(v, "__name__") or inspect.isclass(v):
                names.append(v.__name__)
        elif isinstance(a, _UnknownType):
            names.append("?")
    return names


def _tool_functions(tool: Any) -> list[tuple[Any, Any]]:
    out = []
    for attr in ("coroutine", "func"):
        fn = getattr(tool, attr, None)
        if fn is not None:
            out.extend(unwrap_callable(fn))
    if not out:
        for attr in ("_arun", "_run"):
            meth = getattr(type(tool), attr, None)
            if isinstance(meth, types.FunctionType):
                out.append((meth, tool))
    return out


def _assigns_self_attr(fnode: Any) -> bool:
    args = fnode.args.posonlyargs + fnode.args.args
    if not args:
        return False
    me = args[0].arg
    for sub in ast.walk(fnode):
        if isinstance(sub, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            targets = sub.targets if isinstance(sub, ast.Assign) else [sub.target]
            for t in targets:
                if (
                    isinstance(t, ast.Attribute)
                    and isinstance(t.value, ast.Name)
                    and t.value.id == me
                ):
                    return True
    return False


def _graph_name(graph: Any) -> str:
    return getattr(graph, "name", None) or type(graph).__name__
