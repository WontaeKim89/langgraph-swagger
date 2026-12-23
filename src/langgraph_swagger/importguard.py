# ruff: noqa: E501, SIM115
"""Make ``build``'s import of the target safe without real secrets.

The map is built from live graph objects, so ``build`` imports the project, and
importing runs module-level code. Many agents create their LLM clients at import
(``llm = AzureChatOpenAI(...)``); those constructors only check that a key *exists*
(no network call), so a missing key fails the whole import. ``build`` runs in its
own subprocess, and only there this module:

* loads the project's ``.env`` (values never printed, existing variables win),
* fills well-known SDK credential variables that are still unset with obvious
  placeholders, so constructors pass,
* blocks outbound network, so import-time code that does try to call out fails at
  once instead of hanging (and nothing real is ever called). Loopback and Unix
  sockets still work.

The graph itself is never invoked.
"""

from __future__ import annotations

import errno
import os
import re
import socket
import stat
import sys

PLACEHOLDER = "lgs-placeholder-not-a-real-key"
CONFIG_PREFIX = "lgs-config:"  # fake value of a project config key; the key name follows
FAKE_ENV = {
    "OPENAI_API_KEY": PLACEHOLDER,
    "AZURE_OPENAI_API_KEY": PLACEHOLDER,
    "AZURE_OPENAI_ENDPOINT": "https://lgs-placeholder.invalid",
    "OPENAI_API_VERSION": "2024-10-21",
    "AZURE_OPENAI_API_VERSION": "2024-10-21",
    "ANTHROPIC_API_KEY": PLACEHOLDER,
    "GOOGLE_API_KEY": PLACEHOLDER,
    "GEMINI_API_KEY": PLACEHOLDER,
    "LANGSMITH_API_KEY": PLACEHOLDER,
    "LANGCHAIN_API_KEY": PLACEHOLDER,
    "COHERE_API_KEY": PLACEHOLDER,
    "CO_API_KEY": PLACEHOLDER,
    "MISTRAL_API_KEY": PLACEHOLDER,
    "GROQ_API_KEY": PLACEHOLDER,
    "TOGETHER_API_KEY": PLACEHOLDER,
    "FIREWORKS_API_KEY": PLACEHOLDER,
    "DEEPSEEK_API_KEY": PLACEHOLDER,
    "XAI_API_KEY": PLACEHOLDER,
    "TAVILY_API_KEY": PLACEHOLDER,
    "PINECONE_API_KEY": PLACEHOLDER,
    "HUGGINGFACEHUB_API_TOKEN": PLACEHOLDER,
    "AZURE_SEARCH_ENDPOINT": "https://lgs-placeholder.invalid",
    "AZURE_SEARCH_KEY": PLACEHOLDER,
    "AZURE_SEARCH_API_KEY": PLACEHOLDER,
}
# Always off during a build, even if .env turns them on: tracing would send runs out.
FORCE_ENV = {"LANGCHAIN_TRACING_V2": "false", "LANGSMITH_TRACING": "false"}


ENV_MAX = 1_000_000  # bytes; a real .env is a few KB
_BIND = (  # one binding, by python-dotenv's grammar
    r"""\s*(?:export[^\S\r\n]+)?(?:'(?P<qk>[^']+)'|(?P<key>(?!'|export[^\S\r\n])[^=\#\s]+))[^\S\r\n]*"""
    r"""(?:=[^\S\r\n]*(?:'(?P<sq>(?:\\[\s\S]|[^'\\])*)'|"(?P<dq>(?:\\[\s\S]|[^"\\])*)"|(?P<raw>(?:(?<==)\#[^\r\n]*|[^\s'"\#][^\r\n]*)?)))?"""
)
_LINE = re.compile(_BIND + r"[^\S\r\n]*(?:\#[^\r\n]*)?(?:\r\n|\n|\r|\Z)")
_PART = re.compile(_BIND)
_GAP = re.compile(r"\s*")
_REST = re.compile(r"[^\r\n]*(?:\r\n|\n|\r|\Z)")
_ESCAPES = {"a": "\a", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v"}
_POSIX = re.compile(r"\$\{(?P<name>[^}:]*)(?::-(?P<default>[^}]*))?\}")


def parse_dotenv(text: str, over: bool = False) -> dict[str, str]:
    """The variables of a ``.env`` as python-dotenv reads them: any name without ``=``, ``#`` or a space, ``export``,
    quotes, escapes, values over several lines, comments, ``${OTHER}``. A line it cannot read is skipped.
    ``over``: the file wins over the environment inside ``${...}`` too (python-dotenv's ``override``)."""
    out: dict[str, str] = {}
    text, at = text.removeprefix("\ufeff"), 0

    def other(m: re.Match) -> str:
        first, then = (out, os.environ) if over else (os.environ, out)
        got = first.get(m["name"], then.get(m["name"]))
        return (m["default"] or "") if got is None else got

    while at < len(text):
        m = _LINE.match(text, at)
        if not m or m.end() == at:
            part = _PART.match(text, at)  # a broken line ends after what could be read of it
            at = max(_REST.match(text, part.end() if part else _GAP.match(text, at).end()).end(), at + 1)  # type: ignore[union-attr]
            continue
        at = m.end()
        if m["sq"] is not None:
            val = re.sub(r"\\([\\'])", r"\1", m["sq"])
        elif m["dq"] is not None:
            val = re.sub(r"\\([\\'\"abfnrtv])", lambda x: _ESCAPES.get(x[1], x[1]), m["dq"])
        elif m["raw"] is not None:
            val = re.sub(r"\s+#.*", "", m["raw"]).rstrip()
        else:  # a name alone: no value, and none from a line above
            out.pop(m["qk"] or m["key"], None)
            continue
        out[m["qk"] or m["key"]] = _POSIX.sub(other, val)
    return out


class EnvFileError(OSError):
    """A file that is not read as a ``.env``. ``args[0]``: gone / refused / link / kind / big / binary / other."""


def read_env_file(path: str, follow: bool = False) -> str:
    """The text of a ``.env``: a regular text file of at most 1 MB. Not through a link (unless ``follow``), not a
    device or a pipe: opened without waiting, and checked after opening, so it cannot be swapped in between."""
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0) | getattr(os, "O_CLOEXEC", 0)
    try:
        if not follow and (os.path.islink(path) or getattr(os.lstat(path), "st_reparse_tag", 0) in (0xA000000C, 0xA0000003)):
            raise EnvFileError("link")
        fd = os.open(path, flags if follow else flags | getattr(os, "O_NOFOLLOW", 0))
    except EnvFileError:
        raise
    except FileNotFoundError:
        raise EnvFileError("gone") from None
    except PermissionError:
        raise EnvFileError("kind" if os.path.isdir(path) else "refused") from None
    except OSError as e:
        raise EnvFileError("link" if e.errno == errno.ELOOP else "other") from None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise EnvFileError("kind")
        if st.st_size > ENV_MAX:
            raise EnvFileError("big")
        with os.fdopen(os.dup(fd), "rb") as fh:
            data = fh.read(ENV_MAX + 1)
    except PermissionError:
        raise EnvFileError("refused") from None
    finally:
        os.close(fd)
    if len(data) > ENV_MAX:
        raise EnvFileError("big")
    try:
        if b"\0" in data:
            raise EnvFileError("binary")
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise EnvFileError("binary") from None


def load_dotenv(root: str) -> list[str]:
    """Variables of ``<root>/.env`` that are not already set. Returns names."""
    try:
        got = parse_dotenv(read_env_file(os.path.join(root, ".env"), follow=True))
    except OSError:
        return []
    loaded = [k for k in got if k not in os.environ]
    os.environ.update({k: got[k] for k in loaded})
    return loaded


def stub_credentials() -> list[str]:
    """Set placeholders for unset (or empty) SDK variables. Returns the names set."""
    injected = [k for k in FAKE_ENV if not os.environ.get(k)]
    for k in injected:
        os.environ[k] = FAKE_ENV[k]
    os.environ.update(FORCE_ENV)
    return injected


class NetworkBlocked(ConnectionRefusedError):
    """Raised for any outbound connection while the target is imported."""


def _loopback(host: object) -> bool:
    if host is None:
        return True
    h = host.decode() if isinstance(host, bytes) else str(host)
    return h in ("localhost", "::1", "") or h.startswith("127.") or h.endswith(".localhost")


def _caller() -> str:
    """The first frame in project code (not stdlib, not site-packages): tells the user
    which module tried to call out. Falls back to the first library frame."""
    import sysconfig

    stdlib = os.path.realpath(sysconfig.get_paths()["stdlib"])
    f, first = sys._getframe(2), None
    while f is not None:
        mod = f.f_globals.get("__name__", "?")
        path = os.path.realpath(f.f_code.co_filename)
        if (
            mod != __name__
            and not path.startswith(stdlib)
            and not f.f_code.co_filename.startswith("<")
        ):
            if "site-packages" not in path:
                return f"{mod}:{f.f_lineno}"
            first = first or f"{mod}:{f.f_lineno}"
        f = f.f_back
    return first or "?"


blocked: list[str] = []


def block_network() -> None:
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex
    real_getaddrinfo = socket.getaddrinfo

    def refuse(host: object, port: object) -> NetworkBlocked:
        where = _caller()
        msg = f"lgs: blocked network call to {host}:{port} from {where} (build never calls out)"
        if msg not in blocked:
            blocked.append(msg)
            print(msg, file=sys.stderr, flush=True)
        return NetworkBlocked(msg)

    def check(sock: socket.socket, address: object) -> None:
        if sock.family in (socket.AF_INET, socket.AF_INET6) and isinstance(address, tuple):
            if not _loopback(address[0]):
                raise refuse(address[0], address[1] if len(address) > 1 else "")

    def connect(self, address):  # type: ignore[no-untyped-def]
        check(self, address)
        return real_connect(self, address)

    def connect_ex(self, address):  # type: ignore[no-untyped-def]
        check(self, address)
        return real_connect_ex(self, address)

    def getaddrinfo(host, port, *args, **kwargs):  # type: ignore[no-untyped-def]
        if not _loopback(host):
            raise refuse(host, port)
        return real_getaddrinfo(host, port, *args, **kwargs)

    socket.socket.connect = connect  # type: ignore[method-assign]
    socket.socket.connect_ex = connect_ex  # type: ignore[method-assign]
    socket.getaddrinfo = getaddrinfo


STUB_ENV = "LGS_CONFIG_STUB"  # set on the build's second attempt
CONFIG_WORDS = (
    "KEY",
    "SECRET",
    "TOKEN",
    "PASSWORD",
    "URL",
    "URI",
    "ENDPOINT",
    "HOST",
    "BASE",
    "NAME",
    "MODEL",
    "DEPLOYMENT",
    "VERSION",
    "ID",
    "REGION",
    "PATH",
    "DSN",
)
stubbed: list[str] = []


def _stub_value(key: str) -> str | None:
    """Fake value for an unset config-looking key, None for anything else (flags like
    ``DEBUG`` or ``ENABLE_X`` keep their defaults, so the graph's shape does not change)."""
    if not _from_project():
        return None  # libraries (SDKs, zoneinfo, ...) see the real environment
    k = key.upper().replace("-", "_")
    words = set(k.split("_"))
    if not any(w in words or k.endswith(w) for w in CONFIG_WORDS):
        return None
    if key not in stubbed:
        stubbed.append(key)
    if words & {"DATABASE", "DB", "SQLALCHEMY", "POSTGRES", "PG", "MYSQL"} and words & {"URL", "URI", "DSN"}:
        return "sqlite://"  # create_engine() at import accepts it with no driver installed
    if words & {"URL", "URI", "ENDPOINT", "HOST", "BASE", "DSN"}:
        return "https://lgs-placeholder.invalid"
    if "VERSION" in words:
        return "2024-10-21"
    return f"{CONFIG_PREFIX}{key}"  # the map shows "config key <key>", never a fake value


_Environ = type(os.environ)


_STDLIB = os.path.dirname(os.__file__)
_OWN = os.path.dirname(os.path.abspath(__file__)) + os.sep


def _from_project() -> bool:
    """Is the code asking for this variable the project's own (not stdlib/site-packages)?"""
    f = sys._getframe(2)
    while f is not None:
        name = f.f_code.co_filename
        if name != __file__ and not name.startswith("<frozen"):
            if name.startswith(_OWN):  # langgraph-swagger itself (history, ci): never stubbed
                return False
            return not (name.startswith(_STDLIB) or "site-packages" in name or name.startswith("<"))
        f = f.f_back
    return False


class _StubEnviron(_Environ):  # type: ignore[misc]
    """``os.environ`` that answers unset config keys with a fake value.

    Only lookups without a default (``os.environ[k]``, ``getenv(k)``, ``get(k)``) are
    filled; a caller's own default always wins. Nothing is written to the environment.
    """

    def __getitem__(self, key):  # type: ignore[no-untyped-def]
        try:
            return super().__getitem__(key)
        except KeyError:
            fake = _stub_value(key) if isinstance(key, str) else None
            if fake is None:
                raise
            return fake

    def __contains__(self, key):  # type: ignore[no-untyped-def]
        try:
            _Environ.__getitem__(self, key)
        except KeyError:
            return False
        return True

    def get(self, key, default=None):  # type: ignore[no-untyped-def]
        try:
            return _Environ.__getitem__(self, key)
        except KeyError:
            pass
        if default is not None or not isinstance(key, str):
            return default
        return _stub_value(key)


def stub_config(on: bool) -> None:
    """Turn the fake-config ``os.environ`` on (import) or off (analysis)."""
    os.environ.__class__ = _StubEnviron if on else _Environ


def keep_clean(root: str) -> None:
    """Import the project without leaving ``__pycache__`` in its folder. Installed packages (its .venv) still get
    their bytecode cached, or every build would compile them again."""
    from importlib.machinery import SourceFileLoader

    top, write = os.path.realpath(root) + os.sep, SourceFileLoader.set_data

    def set_data(self, path, data, **kw):
        real = os.path.realpath(path)
        if real.startswith(top) and "site-packages" not in real:
            return None
        return write(self, path, data, **kw)

    SourceFileLoader.set_data = set_data  # type: ignore[method-assign]


def prepare(root: str) -> None:
    """Everything above, logged by name only (values are never printed)."""
    keep_clean(root)
    # a past commit's map (the app's hidden checkout) reads the project's own .env (git ignores it)
    loaded = load_dotenv(os.environ.get("LGS_DOTENV_DIR") or root)
    injected = stub_credentials()
    block_network()
    if os.environ.get(STUB_ENV):
        stub_config(True)
        print("lgs: second attempt: unset config keys answer with fake values", file=sys.stderr)
    if loaded:
        print(f"lgs: loaded {len(loaded)} variable(s) from .env", file=sys.stderr)
    if injected:
        print(
            "lgs: placeholder credentials for import (names only, fake values): "
            + ", ".join(injected),
            file=sys.stderr,
        )
    print("lgs: outbound network blocked during build; a build never runs the graph", file=sys.stderr)


if __name__ == "__main__":  # self-check: python -m langgraph_swagger.importguard
    os.environ.pop("GROQ_API_KEY", None)
    os.environ["OPENAI_API_KEY"] = "mine"
    names = stub_credentials()
    assert os.environ["OPENAI_API_KEY"] == "mine" and "OPENAI_API_KEY" not in names
    assert os.environ["GROQ_API_KEY"] == PLACEHOLDER and "GROQ_API_KEY" in names
    block_network()
    try:
        socket.create_connection(("example.com", 443), timeout=5)
        raise AssertionError("network not blocked")
    except NetworkBlocked:
        pass
    s = socket.socket()
    try:
        s.connect(("127.0.0.1", 9))  # loopback passes the guard (refused by the OS is fine)
    except NetworkBlocked:
        raise AssertionError("loopback blocked") from None
    except OSError:
        pass
    finally:
        s.close()
    # second attempt: project code gets fake values for unset config, libraries do not
    stub_config(True)
    ns: dict = {}
    code = (
        "import os; a = os.getenv('app-llm-base-url'); "
        "b = os.environ.get('MY_API_KEY', 'd'); c = os.getenv('DEBUG')"
    )
    exec(compile(code, "/project/app/config.py", "exec"), ns)
    assert (ns["a"], ns["b"], ns["c"]) == ("https://lgs-placeholder.invalid", "d", None), ns
    assert os.getenv("app-llm-base-url") is None  # noqa: SIM112 - asked from here, not project code
    stub_config(False)
    assert stubbed == ["app-llm-base-url"] and "app-llm-base-url" not in os.environ
    text = (
        "\ufeffapp-llm-api-key=k-1\r\nexport a.b = 'x y' # note\r\nC=\"1\\n2\"\nPEM='one\ntwo=2\n'\n"
        "D=v#1 #c\nE=${D}/${NOPE_X:-d}\nbroken line\nF=\n#G=1\nH"
    )
    want = {"app-llm-api-key": "k-1", "a.b": "x y", "C": "1\n2", "PEM": "one\ntwo=2\n"}
    want |= {"D": "v#1", "E": "v#1/d", "F": ""}
    assert parse_dotenv(text) == want, parse_dotenv(text)
    import tempfile

    with tempfile.TemporaryDirectory() as t:
        f = os.path.join(t, ".env")
        with open(f, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.environ["D"] = "mine"  # what is already set wins in a build
        assert load_dotenv(t) == ["app-llm-api-key", "a.b", "C", "PEM", "E", "F"]
        assert os.environ["app-llm-api-key"] == "k-1" and os.environ["D"] == "mine"  # noqa: SIM112
        for make, why in ((lambda: open(f, "wb").write(b"A=\0"), "binary"), (lambda: open(f, "wb").write(b"A" * (ENV_MAX + 1)), "big"),
                          (lambda: (os.remove(f), os.mkdir(f)), "kind"), (lambda: os.rmdir(f), "gone")):  # fmt: skip
            make()
            try:
                raise AssertionError(read_env_file(f))
            except EnvFileError as e:
                assert e.args[0] == why, (e.args, why)
        if os.name != "nt":
            os.symlink(os.devnull, f)
            try:
                raise AssertionError(read_env_file(f))
            except EnvFileError as e:
                assert e.args[0] == "link"
            os.remove(f)
            os.mkfifo(f)
            assert load_dotenv(t) == []  # a pipe nobody writes to: refused at once
    print("ok")
