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

import base64
import json
import os
import subprocess
import sys
import threading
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


_LOCK = threading.Lock()


def put(service: str, account: str, value: str | None) -> bool:
    """Set (or, with None, remove) one secret. The file is rewritten with mode 600."""
    with _LOCK:
        return _put(service, account, value)


def _put(service: str, account: str, value: str | None) -> bool:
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


# ---- a text of any length and content (the values typed for a run)
PIECE = 2_800  # ``security -i`` reads lines of at most 4,096 characters


class StoreError(OSError):
    """The Keychain did not answer, or refused: not the same as holding nothing."""


def _security(line: str) -> subprocess.CompletedProcess:
    """One ``security`` command through stdin, so the secret is in no argument list."""
    chain = os.environ.get("LGS_KEYCHAIN")  # tests: a scratch keychain file
    try:
        cmd = f"{line} {chain}\n" if chain else f"{line}\n"
        return subprocess.run(["security", "-i"], input=cmd, capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        raise StoreError("keychain") from None


def _piece(service: str, account: str) -> str | None:
    r = _security(f'find-generic-password -s "{service}" -a "{account}" -w')
    if "could not be found" in r.stderr:
        return None
    if r.returncode or "security:" in r.stderr:
        raise StoreError("keychain")
    return r.stdout.strip()


def load(service: str, account: str) -> str | None:
    """What ``save`` kept; None when there is nothing. ``StoreError`` when that cannot be told."""
    if not keychain():
        return get(service, account)
    first = _piece(service, account)
    if first is None:
        return None
    n, _, code = first.partition(":")
    try:
        code += "".join(_piece(service, f"{account}.{i}") or "" for i in range(1, int(n)))
        return base64.b64decode(code, validate=True).decode()
    except ValueError:
        raise StoreError("keychain") from None


def save(service: str, account: str, text: str | None) -> None:
    """Keep ``text`` (None: remove it): Keychain, or the user-only file on Windows and Linux."""
    if not keychain():
        if not put(service, account, text):
            raise StoreError("file")
        return
    code = base64.b64encode((text or "").encode()).decode()
    parts = [code[i : i + PIECE] for i in range(0, len(code), PIECE)] if text is not None else []
    for i in reversed(range(len(parts))):  # the first one last: it says how many there are
        value = f"{len(parts)}:{parts[0]}" if not i else parts[i]
        name = f"{account}.{i}" if i else account
        r = _security(f'add-generic-password -U -s "{service}" -a "{name}" -w "{value}"')
        if r.returncode or "security:" in r.stderr:
            raise StoreError("keychain")
    for i in range(len(parts), 1000):  # what an earlier, longer text left
        name = f"{account}.{i}" if i else account
        r = _security(f'delete-generic-password -s "{service}" -a "{name}"')
        if "could not be found" in r.stderr:
            if i:
                return
        elif r.returncode or "security:" in r.stderr:
            raise StoreError("keychain")


if __name__ == "__main__":  # self-check in a scratch folder
    import tempfile

    with tempfile.TemporaryDirectory() as t:
        os.environ["LGS_SECRETS_FILE"] = str(Path(t) / "s.json")
        assert not keychain() and get("svc", "a") is None
        assert put("svc", "a", "x1") and get("svc", "a") == "x1"
        assert put("svc", "a", None) and get("svc", "a") is None
        if os.name != "nt":
            assert (Path(t) / "s.json").stat().st_mode & 0o777 == 0o600
        text = json.dumps({"A": 'x"y\\ $z\n한글', "B": "b" * 9000})
        save("svc", "p", text)
        assert load("svc", "p") == text
        save("svc", "p", None)
        assert load("svc", "p") is None
    print("secretstore ok")
