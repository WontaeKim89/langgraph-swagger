# ruff: noqa: E501
"""Infra › Models, APIs, Disconnected: which model, outside API and deployed service the code uses, and who calls it.

Rides on the reader of ``dbmap`` (one pass over the source): it asks here what a constructor makes (``made``) and tells
here about every call (``call``). A library is known by what the code *imports*, never by how a variable is called.
Environment variables are followed to their name (through settings, helper functions, arguments), never to their value.
What cannot be followed has no name and says so; nothing is guessed.
"""

from __future__ import annotations

import ast
import collections
import re

SECRET = ("key", "token", "secret", "password", "credential", "auth", "cert")
INVOKE = {"invoke", "ainvoke", "stream", "astream", "batch", "abatch", "astream_events", "generate", "agenerate", "predict", "apredict", "transform", "atransform", "run", "arun"}
EMBED = {"embed_query", "embed_documents", "aembed_query", "aembed_documents", "encode"}
CHAIN = {"bind_tools", "with_structured_output", "with_config", "with_retry", "with_fallbacks", "bind", "pipe", "configurable_fields", "configurable_alternatives", "with_types", "assign", "get", "with_options"}
# completion models and others whose class is not called Chat…; only from a langchain package
LLM_CLS = {"OpenAI", "AzureOpenAI", "Ollama", "OllamaLLM", "Bedrock", "BedrockLLM", "VertexAI", "GoogleGenerativeAI", "HuggingFaceEndpoint", "HuggingFacePipeline", "HuggingFaceHub", "LlamaCpp", "VLLM", "VLLMOpenAI",
           "AzureAIChatCompletionsModel", "AzureAIOpenAIApiChatModel", "Tongyi", "Anthropic", "Cohere", "Replicate", "Together", "Fireworks", "FakeListChatModel", "GenericFakeChatModel"}  # fmt: skip
NOT_MODEL = ("prompts", "messages", "schema", "memory", "chat_message_histories", "chat_history", "output_parsers", "outputs", "document_loaders", "chat_loaders", "callbacks", "tools", "agents")
SDK = {  # package -> client classes; the model is named at each call
    "openai": {"OpenAI", "AsyncOpenAI", "AzureOpenAI", "AsyncAzureOpenAI"},
    "langfuse.openai": {"OpenAI", "AsyncOpenAI", "AzureOpenAI", "AsyncAzureOpenAI"},
    "anthropic": {"Anthropic", "AsyncAnthropic", "AnthropicBedrock", "AsyncAnthropicBedrock", "AnthropicVertex", "AsyncAnthropicVertex"},
    "groq": {"Groq", "AsyncGroq"}, "mistralai": {"Mistral", "MistralClient"}, "together": {"Together", "AsyncTogether"},
    "google.genai": {"Client"}, "cohere": {"Client", "AsyncClient", "ClientV2", "AsyncClientV2"}, "ollama": {"Client", "AsyncClient"},
    "huggingface_hub": {"InferenceClient", "AsyncInferenceClient"}, "voyageai": {"Client", "AsyncClient"}, "cerebras.cloud.sdk": {"Cerebras", "AsyncCerebras"},
}  # fmt: skip
SDK_CALL = {  # the end of client.<path>() -> type
    "chat.completions.create": "LLM", "chat.completions.parse": "LLM", "chat.completions.stream": "LLM", "completions.create": "LLM", "responses.create": "LLM", "responses.parse": "LLM", "responses.stream": "LLM",
    "messages.create": "LLM", "messages.stream": "LLM", "messages.parse": "LLM", "models.generate_content": "LLM", "models.generate_content_stream": "LLM", "chat.complete": "LLM", "chat.complete_async": "LLM",
    "chat.stream": "LLM", "chat": "LLM", "chat_stream": "LLM", "generate": "LLM", "chat_completion": "LLM", "text_generation": "LLM",
    "embeddings.create": "Embedding", "embeddings.create_async": "Embedding", "models.embed_content": "Embedding", "embed": "Embedding", "embeddings": "Embedding", "feature_extraction": "Embedding",
}  # fmt: skip
SDK_FN = {"litellm.completion": "LLM", "litellm.acompletion": "LLM", "litellm.responses": "LLM", "litellm.aresponses": "LLM", "litellm.embedding": "Embedding", "litellm.aembedding": "Embedding",
          "ollama.chat": "LLM", "ollama.generate": "LLM", "ollama.embed": "Embedding", "ollama.embeddings": "Embedding", "openai.chat.completions.create": "LLM", "openai.embeddings.create": "Embedding",
          "openai.ChatCompletion.create": "LLM", "openai.Embedding.create": "Embedding"}  # fmt: skip
NAMED = ("model", "model_name", "azure_deployment", "deployment_name", "deployment", "model_id", "repo_id", "model_name_or_path")
ENDPOINT = ("base_url", "openai_api_base", "azure_endpoint", "endpoint", "api_base", "endpoint_url", "anthropic_api_url", "host", "url")
CALLBACKS = {"callbacks", "callback_manager", "tags", "metadata", "messages", "input", "contents", "prompt", "http_client", "http_async_client", "tools", "system", "text", "texts", "query"}
WEB = {"httpx", "requests", "aiohttp"}
WEB_CLIENT = {"Client", "AsyncClient", "Session", "session", "ClientSession"}
VERBS = {"get", "post", "put", "patch", "delete", "head", "request", "stream"}
OBSERVE = {"langfuse": ("Langfuse", {"Langfuse", "CallbackHandler", "get_client", "observe"}), "langsmith": ("LangSmith", {"Client", "AsyncClient", "traceable", "trace", "tracing_context"}),
           "opentelemetry": ("OpenTelemetry", {"TracerProvider", "get_tracer"}), "phoenix": ("Phoenix", {"register", "launch_app"}), "agentops": ("AgentOps", {"init"})}  # fmt: skip
ENV_CALL = re.compile(r"(os\.)?getenv|(os\.)?environ\.get")
LOCAL = ("localhost", "127.0.0.1", "0.0.0.0")


def _attr(n: ast.AST) -> str:
    f = n.func if isinstance(n, ast.Call) else n
    return f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""


def _first(e, *names):
    return next((k.value for k in e.keywords if k.arg in names), None)


# ---------------------------------------------------------------------------- what a constructor makes
def which(d: str) -> tuple | None:
    """(family, type, class) of an imported name: a model object, a provider's client, a web client."""
    if not d:
        return None
    parts = d.split(".")
    top, last = parts[0], parts[-1]
    if top.startswith("langchain") and top != "langchain_core" or d.startswith("langchain_core.language_models.fake"):
        if last == "init_chat_model":
            return "obj", "LLM", last
        if last == "init_embeddings":
            return "obj", "Embedding", last
        name = last if last[:1].isupper() else parts[-2] if len(parts) > 1 and parts[-2][:1].isupper() and last.startswith("from_") else ""
        if name and not any(x in NOT_MODEL for x in parts[:-1]):
            if name.endswith("Embeddings"):
                return "obj", "Embedding", name
            if name.startswith(("Chat", "AzureChat")) and not name.startswith(("ChatPrompt", "ChatMessage", "ChatGeneration", "ChatResult")) or name in LLM_CLS:
                return "obj", "LLM", name
    if d in ("sentence_transformers.SentenceTransformer",):
        return "obj", "Embedding", last
    if d == "google.generativeai.GenerativeModel":
        return "obj", "LLM", last
    for pk, names in SDK.items():
        if d.startswith(pk + ".") and last in names:
            return "sdk", "", last
    if top in WEB and last in WEB_CLIENT:
        return "web", "", d
    return None


def both(a, b):
    """Two answers for one name: when both are models, either can be meant."""
    if a and b and a[0] == b[0] == "model":
        return "model", a[1] | b[1], tuple(dict.fromkeys(a[2] + b[2])), a[3] or b[3], a[4] or b[4]
    return a or b


def made(r, sc, e: ast.Call, depth: int) -> tuple | None:
    """The type of a call for ``Reader.typ``: ("model", ids, tools, output schema, wrapper) / ("sdk", client) / ("web", base)."""
    f = e.func.value if isinstance(e.func, ast.Subscript) else e.func
    d = r.dotted(sc.fn.mod, f)
    w = which(d)
    if not w and not d and isinstance(f, (ast.Name, ast.Attribute)):
        k = r.cls_of(sc.fn.mod, f)
        if k and _is_model(r, k):
            w = ("obj", "LLM", k[1].split(".")[-1])
    if w and w[0] == "obj":
        return "model", frozenset([_entry(r, sc, e, w[1], w[2])]), (), None, None
    if w and w[0] == "sdk":
        env, url = _base(r, sc, _first(e, *ENDPOINT))
        return "sdk", w[2], tuple(env), url, (r.p.rel(sc.fn.mod), e.lineno), tuple(tuple(x) for x in _params(r, sc, e)), ()
    if w and w[0] == "web":
        return "web", *_where(r, sc, _first(e, "base_url") or (e.args[0] if e.args and "aiohttp" in d else None))
    if d and (d.startswith(("langchain", "langgraph", "trustcall", "deepagents", "instructor")) and not d.startswith(("langchain_core.messages", "langchain.messages")) and not r.ctor(sc.fn.mod, f)):
        got = None  # a library function that is given a model (an agent, a chain): calling it calls the model
        for x in [*e.args[:3], *(k.value for k in e.keywords if k.arg not in ("tools", "store", "checkpointer"))]:
            t = r.typ(sc, x, depth + 1) if isinstance(x, (ast.Name, ast.Attribute, ast.Call, ast.BinOp)) else None
            got = both(got, t) if t and t[0] == "model" else got
            if t and t[0] == "sdk" and d.startswith("instructor"):
                return t
        if got:
            tools = _tools(r, sc, _first(e, "tools") or (e.args[1] if len(e.args) > 1 and isinstance(e.args[1], (ast.List, ast.Name)) else None))
            out = _first(e, "response_format", "output_schema", "schema")
            return "model", got[1], tuple(dict.fromkeys(got[2] + tools)), _said(out) or got[3], (d.split(".")[-1], r.p.rel(sc.fn.mod), e.lineno)
    return None


def _is_model(r, k) -> bool:
    for m, q in r.mro(k):
        for b in r.classes[(m, q)].bases:
            d = r.dotted(m, b)
            if d.startswith("langchain_core.language_models") or which(d) and which(d)[:2] == ("obj", "LLM"):
                return True
    return False


def _said(e) -> str | None:
    return ast.unparse(e)[:60] if e is not None and not (isinstance(e, ast.Constant) and e.value is None) else None


def chained(r, sc, e: ast.Call, t: tuple) -> tuple | None:
    """``llm.bind_tools([...])`` and the like: still the same model. An answer of the model is not."""
    a = _attr(e)
    if t[0] == "sdk":
        return t if a in ("with_options", "copy") else None
    if a not in CHAIN:
        return None
    if a == "bind_tools":
        return "model", t[1], tuple(dict.fromkeys(t[2] + _tools(r, sc, e.args[0] if e.args else _first(e, "tools")))), t[3], t[4]
    if a == "with_structured_output":
        return "model", t[1], t[2], _said(e.args[0] if e.args else _first(e, "schema")) or t[3], t[4]
    if a == "with_fallbacks":
        for x in getattr(e.args[0] if e.args else _first(e, "fallbacks"), "elts", []):
            t = both(t, m) if (m := r.typ(sc, x)) and m[0] == "model" else t
    return t


def _tools(r, sc, e, depth: int = 0) -> tuple:
    if isinstance(e, (ast.List, ast.Tuple, ast.Set)):
        return tuple(x for y in e.elts for x in (_tools(r, sc, y.value, depth + 1) if isinstance(y, ast.Starred) else (_attr(y.value if isinstance(y, ast.Attribute) and y.attr == "tool" else y),)) if x)
    if isinstance(e, ast.BinOp):
        return _tools(r, sc, e.left, depth + 1) + _tools(r, sc, e.right, depth + 1)
    if isinstance(e, ast.Name) and depth < 4:
        for sc2, v in _values(r, sc, e):
            got = _tools(r, sc2, v, depth + 1)
            if got:
                return got
    return ()


# ---------------------------------------------------------------------------- following a name to where it is given
def _values(r, sc, e, calls: bool = False) -> list:
    """The expressions a name or attribute stands for, each with the scope it is written in. ``calls``: an argument is followed to the callers."""
    from langgraph_swagger.dbmap import FN, Scope, _own

    if isinstance(e, ast.Name):
        o = sc.fn
        while o is not None:
            got = [n.value for n in _own(o.node) if isinstance(n, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and n.value is not None and n.value is not e
                   and any(getattr(t, "id", None) == e.id for t in (n.targets if isinstance(n, ast.Assign) else [n.target]))]
            if got:
                return [(sc if o is sc.fn else r.scope(o), v) for v in got]
            if isinstance(o.node, FN) and e.id in {a.arg for a in [*o.node.args.posonlyargs, *o.node.args.args, *o.node.args.kwonlyargs]}:
                return r.sites(o, e.id) if calls else []
            o = o.outer
        st = r.p.lookup(sc.fn.mod, e.id)
        if st and isinstance(st[1], (ast.Assign, ast.AnnAssign)) and f"{st[0]}::" in r.fns and st[1].value is not e:
            return [(Scope(r.fns[f"{st[0]}::"], r.scope(r.fns[f"{st[0]}::"]).vars, {}), st[1].value)]
        return []
    if isinstance(e, ast.Attribute):
        got = r.p.resolve(sc.fn.mod, e)
        if got and isinstance(got[1], (ast.Assign, ast.AnnAssign)) and got[1].value is not None and f"{got[0]}::" in r.fns:
            return [(r.scope(r.fns[f"{got[0]}::"]), got[1].value)]
        me = isinstance(e.value, ast.Name) and e.value.id in ("self", "cls")
        t = None if me else r.typ(sc, e.value)
        k = r.own_cls(sc.fn) if me else t[1] if t and t[0] == "inst" else None
        out = []
        for m, q in r.mro(k) if k else ():
            c = r.classes[(m, q)]
            for s in c.body:
                if isinstance(s, (ast.Assign, ast.AnnAssign)) and s.value is not None and any(getattr(x, "id", None) == e.attr for x in (s.targets if isinstance(s, ast.Assign) else [s.target])):
                    out.append((r.scope(r.fns[f"{m}::"]), s.value))
                if isinstance(s, FN) and f"{m}::{q}.{s.name}" in r.fns:
                    f = r.fns[f"{m}::{q}.{s.name}"]
                    if s.name == e.attr and any(_attr(d) in ("property", "cached_property") for d in s.decorator_list):
                        out += [(r.scope(f), n.value) for n in _own(s) if isinstance(n, ast.Return) and n.value is not None]
                    out += [(r.scope(f), n.value) for n in _own(s) if isinstance(n, (ast.Assign, ast.AnnAssign)) and n.value is not None
                            and any(isinstance(x, ast.Attribute) and x.attr == e.attr and getattr(x.value, "id", "") in ("self", "cls") for x in (n.targets if isinstance(n, ast.Assign) else [n.target]))]  # fmt: skip
            if out:
                break
        return out
    return []


def _returns(r, sc, e: ast.Call) -> list:
    from langgraph_swagger.dbmap import _own

    f = [x for x in r.callee(sc, e.func) if x.name != "__init__"]
    if len(f) != 1:
        return []
    to = r.bound(sc, f[0], e) or r.scope(f[0])
    return [(to, n.value) for n in _own(f[0].node) if isinstance(n, ast.Return) and n.value is not None]


PLAIN = {"rstrip", "strip", "lstrip", "removesuffix", "removeprefix", "format", "replace", "get_secret_value", "unicode_string", "geturl"}


def env_of(r, sc, e, depth: int = 0) -> list[str]:
    """Names of the environment variables an expression is made from, in the order they are written. Never a value."""
    if e is None or depth > 7:
        return []
    out: list[str] = []
    if isinstance(e, ast.Await):
        return env_of(r, sc, e.value, depth + 1)
    if isinstance(e, ast.Call):
        if e.args and ENV_CALL.fullmatch(ast.unparse(e.func)):
            s = r.text(sc, e.args[0])
            return [s] if isinstance(s, str) and "x__hole" not in s else []
        if isinstance(e.func, ast.Attribute) and e.func.attr in PLAIN:
            return env_of(r, sc, e.func.value, depth + 1)
        ret = _returns(r, sc, e)
        for s2, v in ret:
            out += env_of(r, s2, v, depth + 1)
        if not ret and r.dotted(sc.fn.mod, e.func).split(".")[-1:] != [""]:  # str(url), urljoin(base, path), SecretStr(x)
            for x in e.args[:2] if _attr(e) in ("str", "urljoin", "SecretStr", "AnyHttpUrl", "URL", "Secret") else ():
                out += env_of(r, sc, x, depth + 1)
    elif isinstance(e, ast.Subscript) and re.fullmatch(r"(os\.)?environ", ast.unparse(e.value)):
        s = r.text(sc, e.slice)
        return [s] if isinstance(s, str) else []
    elif isinstance(e, ast.Attribute):
        via = r.via.get(e.attr, set())
        if len(via) == 1 and not (isinstance(e.value, ast.Name) and e.value.id == "self" and not _values(r, sc, e)):
            got = [x for s2, v in _values(r, sc, e) for x in env_of(r, s2, v, depth + 1)]
            return list(dict.fromkeys(got)) or [next(iter(via))]
        for s2, v in _values(r, sc, e):
            out += env_of(r, s2, v, depth + 1)
    elif isinstance(e, ast.Name):
        for s2, v in _values(r, sc, e, calls=True)[:8]:
            out += env_of(r, s2, v, depth + 1)
    elif isinstance(e, (ast.JoinedStr, ast.BinOp, ast.BoolOp, ast.IfExp, ast.FormattedValue)):
        for x in ast.iter_child_nodes(e):
            if not (isinstance(e, ast.IfExp) and x is e.test):
                out += env_of(r, sc, x, depth + 1)
    return list(dict.fromkeys(out))


def _flat(r, sc, e, depth: int = 0) -> list:
    """An address as pieces: text, or (scope, expression) where it is not written out."""
    if isinstance(e, ast.Constant):
        return [str(e.value)]
    if isinstance(e, ast.JoinedStr):
        return [x for v in e.values for x in _flat(r, sc, v.value if isinstance(v, ast.FormattedValue) else v, depth + 1)]
    if isinstance(e, ast.BinOp) and isinstance(e.op, ast.Add):
        return _flat(r, sc, e.left, depth + 1) + _flat(r, sc, e.right, depth + 1)
    if isinstance(e, ast.Call) and _attr(e) == "urljoin" and len(e.args) == 2:
        return [*_flat(r, sc, e.args[0], depth + 1), "/", *_flat(r, sc, e.args[1], depth + 1)]
    if isinstance(e, ast.Call) and isinstance(e.func, ast.Attribute) and e.func.attr in ("rstrip", "strip", "lstrip"):
        return _flat(r, sc, e.func.value, depth + 1)
    s = r.text(sc, e)
    if isinstance(s, str) and "\x00" not in s and "x__hole" not in s and not env_of(r, sc, e):
        return [s]
    if depth < 5 and isinstance(e, (ast.Name, ast.Attribute, ast.Call)):
        got = _returns(r, sc, e) if isinstance(e, ast.Call) else _values(r, sc, e)
        if len(got) == 1 and isinstance(got[0][1], (ast.JoinedStr, ast.BinOp, ast.Call, ast.Attribute, ast.Name)) and not (isinstance(got[0][1], ast.Call) and ENV_CALL.fullmatch(ast.unparse(got[0][1].func))):
            return _flat(r, *got[0], depth + 1)
    return [(sc, e)]


def _where(r, sc, e) -> tuple:
    """(variable name, host, path) of an address. Only one of the first two; neither when the code does not say."""
    if e is None:
        return None, None, ""
    env, text = None, ""
    for x in _flat(r, sc, e):
        if isinstance(x, str):
            text += x
            continue
        got = env_of(r, *x) if not text else []
        if got and env is None:
            env = got[0]
        else:
            nm = _attr(x[1]) or "…"
            text += "{" + nm + "}"
    text = text.split("?")[0]
    m = re.match(r"\w+://([^/{}]+)(.*)", text, re.S)
    if m and not env:
        return None, m.group(1).split("@")[-1], m.group(2)
    return env, None, text


def _base(r, sc, e) -> tuple[list, str | None]:
    if e is None:
        return [], None
    env = env_of(r, sc, e)
    return (env[:1], None) if env else ([], _where(r, sc, e)[1])


# ---------------------------------------------------------------------------- models
def _named(r, sc, e) -> tuple[str | None, str | None]:
    """(name written in the code, environment variable that sets it)."""
    if e is None:
        return None, None
    env = env_of(r, sc, e)
    s = r.text(sc, e)
    if isinstance(s, tuple) and s[0] == "param" and not env:  # an argument: what the callers write, else its own default
        got = {x if isinstance(x := r.text(s2, v), str) else None for s2, v in r.sites(sc.fn, s[1])}
        s = ("any", sorted(got)) if got and None not in got else None
    if isinstance(s, tuple) and s[0] == "any" and 0 < len(s[1]) < 6 and all(isinstance(x, str) for x in s[1]):
        s = ", ".join(dict.fromkeys(s[1]))
    s = s if isinstance(s, str) and s and "x__hole" not in s and "\x00" not in s and "\x02" not in s else None
    return s, env[0] if env else None


def _kws(r, sc, e: ast.Call) -> list:
    out = []
    for k in e.keywords:
        if k.arg:
            out.append((k.arg, sc, k.value))
            continue
        for s2, v in _values(r, sc, k.value) if isinstance(k.value, (ast.Name, ast.Attribute)) else [(sc, k.value)]:
            if isinstance(v, ast.Dict):
                out += [(a.value, s2, b) for a, b in zip(v.keys, v.values) if isinstance(a, ast.Constant) and isinstance(a.value, str)]
            elif isinstance(v, ast.Call) and _attr(v) == "dict":
                out += [(x.arg, s2, x.value) for x in v.keywords if x.arg]
    return out


def _params(r, sc, e: ast.Call) -> list:
    out = []
    for k, s2, v in _kws(r, sc, e):
        if k in NAMED or k in ENDPOINT or k in CALLBACKS or any(x in k.lower() for x in SECRET if not k.startswith("max_")):
            continue
        env = env_of(r, s2, v)
        c = v.value if isinstance(v, ast.Constant) else r.text(s2, v)
        if env:
            out.append([k, env[0], "env"])
        elif isinstance(v, ast.Constant) or isinstance(c, str) and "x__hole" not in c:
            out.append([k, {True: "true", False: "false", None: "None"}.get(c, str(c)) if not isinstance(c, (int, float)) or isinstance(c, bool) else str(c)])
        else:
            out.append([k, ast.unparse(v)[:60], "code"])
    return out


def _entry(r, sc, e: ast.Call, typ: str, cls: str, sdk: tuple | None = None) -> tuple:
    """The key of one model: type, name, class, address. The same model made in two places is one row with two places."""
    kws = {k: (s, v) for k, s, v in _kws(r, sc, e)}
    at = next((kws[k] for k in NAMED if k in kws), None)
    if not at and e.args and (cls in ("init_chat_model", "init_embeddings", "GenerativeModel", "SentenceTransformer") or sdk):
        at = (sc, e.args[0]) if isinstance(e.args[0], (ast.Constant, ast.Name, ast.Attribute, ast.Call)) else None
    name, envn = _named(r, *at) if at else (None, None)
    if sdk:
        env, url = list(sdk[2]), sdk[3]
    else:
        x = next((kws[k] for k in ENDPOINT if k in kws), None)
        env, url = _base(r, *x) if x else ([], None)
    key = (typ, name, envn, cls, tuple(env), url)
    m = r.llm.setdefault(key, {"type": typ, "n": name, "envn": envn, "cls": cls, "env": env, "url": url, "none": at is None, "at": [], "prm": [], "calls": [], "fns": []})
    place = [r.p.rel(sc.fn.mod), e.lineno]
    if sdk and list(sdk[4]) not in m["at"]:
        m["at"].append(list(sdk[4]))
    if not sdk and place not in m["at"]:
        m["at"].append(place)
        m["fns"].append(sc.fn.id)
    for p in [*([list(x) for x in sdk[5]] if sdk else []), *_params(r, sc, e)]:
        if p not in m["prm"]:
            m["prm"].append(p)
    return key


# ---------------------------------------------------------------------------- calls
def call(r, sc, n: ast.Call, a: str, t: tuple | None) -> None:
    f = n.func
    d = r.dotted(sc.fn.mod, f) if isinstance(f, (ast.Name, ast.Attribute)) else ""
    at = [r.p.rel(sc.fn.mod), n.lineno]
    if t and t[0] == "model":
        if a in INVOKE | EMBED:
            _use(r, sc, n, a, t, at)
        return
    if t and t[0] == "sdk" or d in SDK_FN:
        path = ".".join([*(t[6] if t else ()), a])
        typ = SDK_FN.get(d) if not t else next((SDK_CALL[p] for p in (path, path.removeprefix("beta.")) if p in SDK_CALL), None)
        if typ:
            key = _entry(r, sc, n, typ, t[1] if t else d.split(".")[0], t or ("sdk", d, (), None, at, (), ()))
            tools, out = _tools(r, sc, _first(n, "tools")), _said(_first(n, "response_format", "response_model", "text_format"))
            r.llm[key]["calls"].append({"m": a if t is None or not t[6] else path.split(".", 1)[-1] if path.startswith("beta.") else path, "at": at, "fnid": sc.fn.id, "tools": list(tools), "out": out})
        return
    if (t and t[0] == "web" or d.split(".")[0] in WEB and d.count(".") == 1) and a in VERBS:
        _web(r, sc, n, a, t, at)
        return
    o = OBSERVE.get(d.split(".")[0]) if d else None
    if o and a in o[1] and not d.startswith("langfuse.openai"):
        r.watch.append({"n": o[0], "ep": a, "at": at, "fnid": sc.fn.id})
    if a == "add_node" and len(n.args) > 1:  # an agent used as a node as it is
        m = r.typ(sc, n.args[1])
        nm = r.text(sc, n.args[0])
        if m and m[0] == "model" and isinstance(nm, str):
            for k in m[1]:
                r.llm[k]["calls"].append({"m": m[4][0] if m[4] else "invoke", "at": at, "fnid": None, "node": nm, "tools": list(m[2]), "out": m[3], "via": m[4]})


def _use(r, sc, n, a, t, at) -> None:
    """One call of a model. In a helper that is *given* the model, each caller is the one that calls it."""
    from langgraph_swagger.dbmap import FN

    f = sc.fn
    ps = [x.arg for x in [*f.node.args.posonlyargs, *f.node.args.args, *f.node.args.kwonlyargs]] if isinstance(f.node, FN) else []
    base = n.func.value
    seen = {x.id for x in ast.walk(base) if isinstance(x, ast.Name)}
    for _ in range(3):  # runnable = llm.with_structured_output(X); runnable.invoke()
        seen |= {y.id for nm in list(seen) for _s, v in _values(r, sc, ast.Name(nm, ast.Load())) if v is not None for y in ast.walk(v) if isinstance(y, ast.Name)}
    given = next((p for p in ps if p in seen and r.given(f, p)), None)
    where = [(sc, x, s2) for s2, x in r.sites(f, given, True)] if given else []
    rows = []
    for _sc, c, s2 in where[:12]:
        v = r.typ(s2, c[1])
        if v and v[0] == "model":
            rows.append((s2.fn, both_chain(t, v), [r.p.rel(s2.fn.mod), c[0].lineno]))
    for fn, m, place in rows or [(f, t, at)]:
        for k in m[1]:
            row = {"m": a, "at": place, "fnid": fn.id, "tools": list(m[2]), "out": m[3], "via": m[4]}
            if place is not at:
                row["in"] = at
            if row not in r.llm[k]["calls"]:
                r.llm[k]["calls"].append(row)


def both_chain(t, v):
    """The model of this caller, with the tools and output the helper adds."""
    return "model", v[1], tuple(dict.fromkeys(v[2] + (t[2] if len(t[1]) == 1 else ()))), v[3] or t[3], v[4] or t[4]


def _web(r, sc, n, a, t, at) -> None:
    from langgraph_swagger.dbmap import FN, _own

    i = 1 if a in ("request", "stream") else 0
    u = _first(n, "url") or (n.args[i] if len(n.args) > i else None)
    verb = r.text(sc, n.args[0]) if i and n.args else a

    def row(s, fn, place):
        env, host, path = _where(r, s, u)
        if t and not env and not host:
            env, host, path = t[1], t[2], (t[3] or "") + path if t[1] or t[2] else path
        v = r.text(s, n.args[0]) if i and n.args else verb
        return {"env": env, "host": host, "ep": f"{v.upper() if isinstance(v, str) else 'HTTP'} {path or '/'}", "at": place, "fnid": fn.id, "home": sc.fn.id}

    f, one = sc.fn, row(sc, sc.fn, at)
    ps = {x.arg for x in [*f.node.args.posonlyargs, *f.node.args.args, *f.node.args.kwonlyargs]} if isinstance(f.node, FN) else set()
    hole = {x for x in re.findall(r"\{(\w+)\}", one["ep"])} & ps or (not one["env"] and not one["host"])
    if hole and ps and u is not None:  # call_backend("/api/fares"): the path is what each caller gives
        got = []
        for s2, x in r.sites(f, None, True)[:40]:
            to = r.bound(s2, f, x[0])
            if to is None:
                continue
            for y in _own(f.node):
                if y is n:
                    break
                r.bind(to, y)
            got.append(row(to, s2.fn, [r.p.rel(s2.fn.mod), x[0].lineno]))
        if got:
            r.web += [g for g in got if g not in r.web]
            return
    r.web.append(one)


# ---------------------------------------------------------------------------- what the page shows
def doc_of(r, mod: str) -> dict | None:
    """First line of a file's docstring, with its place."""
    b = r.p.trees[mod].body
    if b and isinstance(b[0], ast.Expr) and isinstance(b[0].value, ast.Constant) and isinstance(b[0].value.value, str):
        s = next((x.strip() for x in b[0].value.value.splitlines() if x.strip()), "")
        return {"t": s[:200], "at": [r.p.rel(mod), b[0].lineno]} if s else None
    return None


def fn_doc(r, f) -> dict | None:
    b = f.node.body if f and f.qual else []
    if b and isinstance(b[0], ast.Expr) and isinstance(b[0].value, ast.Constant) and isinstance(b[0].value.value, str):
        s = next((x.strip() for x in b[0].value.value.splitlines() if x.strip()), "")
        return {"t": s[:200], "at": [r.p.rel(f.mod), b[0].lineno]} if s else None
    return None


def class_doc(r, k) -> dict | None:
    b = r.classes[k].body
    if b and isinstance(b[0], ast.Expr) and isinstance(b[0].value, ast.Constant) and isinstance(b[0].value.value, str):
        s = next((x.strip() for x in b[0].value.value.splitlines() if x.strip()), "")
        return {"t": s[:200], "at": [r.p.rel(k[0]), b[0].lineno]} if s else None
    return None


def addressy(name: str) -> bool:
    return bool(re.search(r"URL|URI|HOST|ENDPOINT|DSN|CONN", name, re.I)) and not re.search(r"PASS|USER|PORT", name, re.I)


def first_doc(r, files) -> dict | None:
    mods = {r.p.rel(m): m for m in r.mods}
    return next((d for f in files if f in mods and (d := doc_of(r, mods[f]))), None)


def ids(r) -> set[str]:
    return {c["fnid"] for m in r.llm.values() for c in m["calls"] if c["fnid"]} | {w["fnid"] for w in [*r.web, *r.watch]}


def attach(model: dict, r, own: dict, data: dict) -> None:
    fname = lambda i: r.fns[i].qual or None if i else None  # noqa: E731
    named = collections.defaultdict(list)  # node name -> its full names, for an agent handed to add_node
    for g in model.get("graphs", []):
        for n in g.get("nodes", []):
            named[n["name"]].append(["node", f"{g['id']} › {n['name']}"])
    rows = _models(model, r, own, named, fname)
    dec, homes = _decisions(model, r)
    web = [w for w in r.web if w["home"] not in homes]
    apis: dict[tuple, dict] = {}
    for w in web:
        k = (w["env"], w["host"])
        a = apis.setdefault(k, {"type": "External API", "n": w["env"] or w["host"], "env": bool(w["env"]), "calls": []})
        a["calls"].append({"ep": w["ep"], "fn": fname(w["fnid"]), "who": [list(x) for x in own.get(w["fnid"], [])], "at": w["at"]})
    for w in r.watch:
        a = apis.setdefault((w["n"],), {"type": "Observability", "n": w["n"], "env": False, "calls": []})
        a["calls"].append({"ep": w["ep"], "fn": fname(w["fnid"]), "who": [list(x) for x in own.get(w["fnid"], [])], "at": w["at"]})
    seen = {tuple(c["at"]) for a in apis.values() for c in a["calls"]} | {tuple(w["in"]) for w in r.web if w.get("in")} | {tuple(w["at"]) for w in r.web}
    _more_web(model, r, apis, seen, homes)
    for a in apis.values():
        a["why"] = first_doc(r, dict.fromkeys(c["at"][0] for c in a["calls"]))
        a["calls"] = [dict(t) for t in {str(c): c for c in a["calls"]}.values()]
    data["models"] = sorted(rows + dec, key=lambda m: ({"LLM": 0, "Decision": 1}.get(m["type"], 2), not m["calls"], (m["envn"] or m["n"] or "~").lower()))
    data["apis"] = sorted(apis.values(), key=lambda a: (a["type"] != "External API", a["n"] is None, (a["n"] or "").lower()))
    data["off"] = disconnected(model, data)


def _models(model: dict, r, own: dict, named: dict, fname) -> list[dict]:
    from langgraph_swagger.dbmap import _own

    # a factory's own line, read without its caller's argument, is not a model of its own
    full = {tuple(p) for m in r.llm.values() if m["n"] or m["envn"] for p in m["at"]}
    rows = [m for m in r.llm.values() if m["calls"] or m["n"] or m["envn"] or not any(tuple(p) in full for p in m["at"])]
    at: dict[tuple, list] = collections.defaultdict(list)
    for m in rows:
        ran = {c["via"] for c in m["calls"] if c.get("via")}
        for x in r.agents:  # an agent that is made and never called by name here: the place it is made
            if tuple(x["key"]) == (m["type"], m["n"], m["envn"], m["cls"], tuple(m["env"]), m["url"]) and x["via"] not in ran:
                m["calls"].append({"m": x["via"][0], "at": list(x["via"][1:]), "fnid": x["fnid"], "tools": x["tools"], "out": x["out"]})
        for c in m["calls"]:
            c["fn"] = fname(c["fnid"])
            c["who"] = list(named.get(c.pop("node", None), [])) or [list(w) for w in own.get(c["fnid"], [])]
            at[(c["at"][0], c["at"][1])].append((m, c))
            if c.get("in"):
                at[tuple(c["in"])].append((m, c))
    born = {tuple(x["via"][1:]): (x, m) for x in r.agents if x["via"] for m in rows if tuple(x["key"]) == (m["type"], m["n"], m["envn"], m["cls"], tuple(m["env"]), m["url"])}
    lost: dict[tuple, dict] = {}
    for g in model.get("graphs", []):
        for n in g.get("nodes", []):
            for e in n.get("events", []):
                if e["kind"] not in ("llm", "embedding"):
                    continue
                x, me = e.get("extra") or {}, ["node", f"{g['id']} › {n['name']}"]
                hit = at.get((e.get("file"), e.get("line")), [])
                cls = str(x.get("model") or "").split(":")[0]
                hit = [h for h in hit if h[0]["cls"] == cls] or hit
                if hit:  # the live analysis followed this call: it knows its node, tools and output for sure
                    if any(me in c["who"] for _m, c in hit):
                        pass
                    elif len(hit) == 1 or not any(c["who"] for _m, c in hit):
                        for _m, c in hit:
                            c["who"].append(me)
                    for _m, c in hit if len(hit) == 1 else ():
                        c["tools"] = sorted(set(x.get("tools") or [])) or c["tools"]
                        c["out"] = x.get("structured_output") or c["out"]
                    continue
                if (e.get("file"), e.get("line")) in born:  # the node is an agent: it calls the model the agent was made with
                    x, m = born[(e["file"], e["line"])]
                    place = [e["file"], e["line"]]
                    row = next((c for c in m["calls"] if c["at"] == place and c["m"] == x["via"][0]), None)
                    if not row:
                        row = {"m": x["via"][0], "at": place, "fnid": None, "fn": fname(x["fnid"]), "tools": list(x["tools"]), "out": x["out"], "who": []}
                        m["calls"].append(row)
                    if me not in row["who"]:
                        row["who"].append(me)
                    continue
                typ = "LLM" if e["kind"] == "llm" else "Embedding"
                same = [m for m in rows if m["cls"] == cls and m["type"] == typ] if cls else []
                to = same[0] if len(same) == 1 else lost.setdefault((typ, cls), {"type": typ, "n": None, "envn": None, "cls": cls or None, "env": [], "url": None, "at": [], "prm": [], "calls": [], "fns": [], "lost": True})
                row = next((c for c in to["calls"] if c["at"] == [e.get("file"), e.get("line")] and c["m"] == (x.get("method") or e["label"].split(".")[-1])), None)
                if not row:
                    fn = (e.get("chain") or [""])[-1].split(" (")[0] or (n.get("func") or {}).get("qualname")
                    row = {"m": x.get("method") or e["label"].split(".")[-1], "at": [e.get("file") or (n.get("func") or {}).get("file"), e.get("line") or (n.get("func") or {}).get("line")], "tools": sorted(set(x.get("tools") or [])), "out": x.get("structured_output"), "fn": fn, "who": []}
                    to["calls"].append(row)
                if me not in row["who"]:
                    row["who"].append(me)
    for m in [*rows, *lost.values()]:
        f = next((r.fns[i] for i in m["fns"] if r.fns[i].qual and any(isinstance(y, ast.Return) and y.value is not None for y in _own(r.fns[i].node)) and (r.returns(r.fns[i]) or ("",))[0] == "model"), None)
        m["why"] = (fn_doc(r, f) if f else None) or first_doc(r, [p[0] for p in m["at"]])  # the factory that returns it, else its file
        if m["type"] == "Embedding":
            for c in r.embeds:
                if c["key"] == (m["type"], m["n"], m["envn"], m["cls"], tuple(m["env"]), m["url"]):
                    for a in [a for a in r.acc if a["kind"] == c["kind"] and a["table"] == c["table"]]:
                        row = {"m": a.get("op") or a["rw"], "at": [a["file"], a["line"]], "fn": fname(a["fn"]), "who": [list(w) for w in own.get(a["fn"], [])], "tools": [], "out": None, "used": a["table"]}
                        m["calls"].append(row) if row not in m["calls"] else None
    out = []
    for m in [*rows, *lost.values()]:
        m = {k: v for k, v in m.items() if k not in ("fns", "none") and v not in (None, False)} | {"n": m["n"], "envn": m["envn"], **({"unset": True} if m.get("none") else {})}
        m["calls"] = [{k: v for k, v in c.items() if k not in ("fnid", "via") and (v or k in ("fn", "who", "at", "m"))} for c in m["calls"]]
        out.append(m)
    return out


def _decisions(model: dict, r) -> tuple[list[dict], set[str]]:
    """Decision models: the project's function that asks one (the analysis names it), and the address it posts to."""
    from langgraph_swagger.dbmap import _own

    out: dict[str, dict] = {}
    homes: set[str] = set()
    for g in model.get("graphs", []):
        for n in g.get("nodes", []):
            for e in n.get("events", []):
                if e["kind"] != "decision":
                    continue
                x = e.get("extra") or {}
                key = x.get("function") or x.get("url") or e["label"]
                m = out.get(key)
                if not m:
                    f = next((f for f in r.fns.values() if x.get("function") in (f"{f.mod}.{f.qual}", f"src.{f.mod}.{f.qual}")), None)
                    near = [f, *(r.fns[i] for i in f.calls)] if f else []
                    web = [w for w in r.web if w["home"] in {y.id for y in near}] or [w for w in r.web if w["at"] == [e.get("file"), e.get("line")]]
                    homes |= {w["home"] for w in web}
                    name = envn = None
                    prm: list = []
                    for y in near:  # {"model": ...} of the request it sends
                        for z in _own(y.node):
                            if isinstance(z, ast.Dict):
                                v = next((v for k, v in zip(z.keys, z.values) if isinstance(k, ast.Constant) and k.value == "model"), None)
                                if v is not None and not (name or envn):
                                    name, envn = _named(r, r.scope(y), v)
                            if isinstance(z, ast.Call) and _attr(z) in VERBS | WEB_CLIENT:
                                prm += [p for p in _params(r, r.scope(y), z) if p[0] == "timeout" and p not in prm]
                    w = web[0] if web else {}
                    m = out[key] = {"type": "Decision", "n": name, "envn": envn, "cls": "HTTP" if web else "", "env": [w["env"]] if w.get("env") else [], "url": w.get("host"), "at": [w["at"]] if w else [[r.p.rel(f.mod), f.line]] if f else [],
                                    "prm": prm, "calls": [], "why": (fn_doc(r, f) if f else None) or first_doc(r, [w["at"][0]] if w else []), "fnn": (f.qual if f else None), "unset": not (name or envn)}  # fmt: skip
                me, at = ["node", f"{g['id']} › {n['name']}"], [e.get("file"), e.get("line")]
                row = next((c for c in m["calls"] if c["at"] == at), None)
                if not row:
                    fn = next((f for f in sorted(r.fns.values(), key=lambda f: -f.line) if f.qual and r.p.rel(f.mod) == at[0] and f.line <= (at[1] or 0) <= (f.node.end_lineno or 0)), None)
                    labels = []
                    for z in _own(fn.node) if fn else ():
                        if isinstance(z, ast.Call) and z.lineno == at[1] and _attr(z) == e["label"]:
                            y = _first(z, "criteria", "choices", "labels", "options") or (z.args[1] if len(z.args) > 1 else None)
                            labels = r.words(r.at(fn, z), y) if y is not None else []
                    row = {"m": x.get("method") or e["label"], "at": at, "fn": fn.qual if fn else None, "who": [], "labels": labels or ([x["labels"]] if x.get("labels") else [])}
                    m["calls"].append(row)
                if me not in row["who"]:
                    row["who"].append(me)
    return list(out.values()), homes


def _more_web(model: dict, r, apis: dict, seen: set, homes: set) -> None:
    """HTTP calls only the live analysis followed (a client the text does not type)."""
    data_at = {(a["file"], a["line"]) for a in r.acc}
    lines = {tuple(w["at"]) for w in r.web} | {(r.p.rel(r.fns[w["home"]].mod), None) for w in r.web if w["home"] in homes}
    spans = [(r.p.rel(r.fns[w["home"]].mod), r.fns[w["home"]].line, getattr(r.fns[w["home"]].node, "end_lineno", 10**9) or 10**9) for w in r.web]
    for g in model.get("graphs", []):
        for n in g.get("nodes", []):
            for e in n.get("events", []):
                at = (e.get("file"), e.get("line"))
                if e["kind"] != "http" or at in seen or at in lines or any(f == at[0] and a <= (at[1] or 0) <= b for f, a, b in spans):
                    continue
                x = e.get("extra") or {}
                url = str(x.get("url") or e["label"].split(" ", 1)[-1])
                if at in data_at or not re.match(r"\w+://|/|\{|os\.|settings\.|self\.", url):  # session.get(Model, id) is a database, not a web call
                    continue
                m = re.match(r"\w+://([^/{}]+)(.*)", url)
                host, path = (m.group(1).split("@")[-1], m.group(2)) if m else (None, url)
                a = apis.setdefault((None, host), {"type": "External API", "n": host, "env": False, "calls": []})
                row = next((c for c in a["calls"] if c["at"] == list(at)), None)
                if not row:
                    fn = (e.get("chain") or [""])[-1].split(" (")[0] or (n.get("func") or {}).get("qualname")
                    row = {"ep": f"{x.get('method') or e['label'].split(' ')[0]} {path.split('?')[0] or '/'}", "fn": fn, "who": [], "at": list(at)}
                    a["calls"].append(row)
                row["who"].append(["node", f"{g['id']} › {n['name']}"])


# ---------------------------------------------------------------------------- in the deployment files, never reached by the code
STORE_KIND = {"postgres": {"postgres"}, "mysql": {"mysql"}, "redis": {"redis"}, "mongo": {"mongo"}, "cosmos": {"cosmos", "mongo"}, "storage": {"blob", "s3", "minio"}, "search": {"search", "elastic"},
              "vector": {"qdrant", "chroma", "milvus", "weaviate", "pinecone"}, "clickhouse": {"clickhouse"}, "observability": {"observability"}}  # fmt: skip
STORE_TYPE = {"postgres": "Relational", "mysql": "Relational", "clickhouse": "Relational", "redis": "Key-value", "mongo": "Document", "cosmos": "Document", "storage": "Object", "search": "Vector", "vector": "Vector", "observability": "Observability"}


def disconnected(model: dict, data: dict) -> list[dict]:
    """Stores a deployment file defines and no line of this code connects to. Unsure ones are left out, not listed."""
    inf = model.get("infra") or {}
    res = inf.get("resources", [])
    env = inf.get("env", [])
    code = {s["kind"] for s in data["stores"]} | {u["kind"] for u in data["unknown"] if u.get("kind")} | ({"observability"} if any(a["type"] == "Observability" for a in data["apis"]) else set())
    out = []

    IMAGE = (("clickhouse", "clickhouse"), ("minio", "storage"), ("postgres", "postgres"), ("pgvector", "postgres"), ("mysql", "mysql"), ("mariadb", "mysql"), ("redis", "redis"), ("valkey", "redis"), ("mongo", "mongo"), ("qdrant", "vector"))

    def kind(x):  # what the image is, before what the service is called ("langfuse-db" on a postgres image is PostgreSQL)
        img = str((x.get("attrs") or {}).get("image") or "").split("@")[0].split(":")[0].split("/")[-1].lower()
        return next((k for w, k in IMAGE if w in img), x["kind"])

    # a service that is a known product (Langfuse, a gateway …); any other one may be this code
    product = {x["id"] for x in res if x["kind"] not in ("container", "other", "code", "deploy", "platform") and x.get("category") != "agent"}
    for x in res:
        k = kind(x)
        if k not in STORE_KIND or x["source"] not in ("compose", "k8s", "terraform") or x["source"] == "k8s" and x["label"] == "Service":
            continue
        defs = [(e, d) for e in env for d in e["defined_in"] if d.get("ref") == x["id"]]
        if any(link["to"] == x["id"] and link["conf"] == "confirmed" for link in inf.get("links", [])) or any([y for y in e["read_by"] if not y.get("side")] for e, _d in defs):
            continue
        users = {d["resource"] for _e, d in defs if d.get("resource")} | {y["id"] for y in res if x["id"] in (y.get("refs") or [])}
        users = {u for u in users if u != x["id"]}
        reach = bool(STORE_KIND[k] & code) or "sql" in code and k in ("postgres", "mysql", "clickhouse")
        if reach and not (users and users <= product):  # the code does use this kind: only one that belongs to other services is left
            continue
        names = {y["id"]: y["names"].get("default") or y["label"] for y in res}
        img = f"{(x.get('attrs') or {}).get('image') or ''} {x['names'].get('default') or ''}".lower()
        if k == "observability":
            label = next((v[0] for w, v in OBSERVE.items() if w in img), "Tracing")
        elif x["source"] == "terraform":
            label = x["label"]
        else:
            label = {"clickhouse": "ClickHouse", "storage": "MinIO" if "minio" in img else x["label"], "postgres": "PostgreSQL", "mysql": "MySQL", "redis": "Redis", "mongo": "MongoDB", "vector": "Qdrant" if "qdrant" in img else x["label"]}.get(k, x["label"])
        out.append({"id": x["id"], "kind": k, "type": STORE_TYPE[k], "label": label, "n": x["names"].get("default") or "", "users": sorted(names.get(u, u) for u in users), "at": [x["file"], x["line"]], "source": x["source"]})
    return out
