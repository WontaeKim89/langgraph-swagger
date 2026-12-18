"""Where the app keeps its folder, tokens and keys on each OS.

Folder: ``LGS_APP_DIR``, else macOS ``~/Library/Application Support/langgraph-swagger``,
Windows ``%LOCALAPPDATA%\\langgraph-swagger``, Linux ``$XDG_DATA_HOME/langgraph-swagger``
(``~/.local/share``; an existing ``~/.config/langgraph-swagger`` from before v1.22 is kept).

Secrets (the GitHub token, Langfuse keys): the macOS Keychain on a Mac (callers use ``security``
themselves); on Windows and Linux a JSON file only the user can read, ``<app folder>/secrets.json``
(mode 600; ``LGS_SECRETS_FILE`` overrides). No extra package: the app stays installable from one
wheel in a closed network.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def app_dir() -> Path:
    if os.environ.get("LGS_APP_DIR"):  # tests: a scratch app folder
        d = Path(os.environ["LGS_APP_DIR"])
    elif sys.platform == "darwin":
        d = Path.home() / "Library" / "Application Support" / "langgraph-swagger"
    elif os.name == "nt":
        d = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "langgraph-swagger"
    else:
        old = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "langgraph-swagger"
        new = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "langgraph-swagger"
        d = old if old.is_dir() and not new.exists() else new
    d.mkdir(parents=True, exist_ok=True)
    return d


def keychain() -> bool:
    """True where secrets go to the macOS Keychain (``security``)."""
    return sys.platform == "darwin" and not os.environ.get("LGS_SECRETS_FILE")


def _file() -> Path:
    f = os.environ.get("LGS_SECRETS_FILE")
    return Path(f) if f else app_dir() / "secrets.json"


def _read() -> dict:
    try:
        d = json.loads(_file().read_text("utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def get(service: str, account: str) -> str | None:
    v = _read().get(service, {}).get(account)
    return v if isinstance(v, str) else None


def put(service: str, account: str, value: str | None) -> bool:
    """Set (or, with None, remove) one secret. The file is rewritten with mode 600."""
    d = _read()
    s = d.setdefault(service, {})
    if value is None:
        s.pop(account, None)
    else:
        s[account] = value
    f = _file()
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_name(f.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(d, fh)
        os.replace(tmp, f)
        if os.name != "nt":
            os.chmod(f, 0o600)
        return True
    except OSError:
        return False


if __name__ == "__main__":  # self-check in a scratch folder
    import tempfile

    with tempfile.TemporaryDirectory() as t:
        os.environ["LGS_SECRETS_FILE"] = str(Path(t) / "s.json")
        assert not keychain() and get("svc", "a") is None
        assert put("svc", "a", "x1") and get("svc", "a") == "x1"
        assert put("svc", "a", None) and get("svc", "a") is None
        if os.name != "nt":
            assert (Path(t) / "s.json").stat().st_mode & 0o777 == 0o600
    print("secretstore ok")
