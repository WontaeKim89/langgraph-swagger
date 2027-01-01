# ruff: noqa: E501
"""The structure of a database the person connected to, kept on this computer: tables, columns, types, keys, comments.

One file for each project and database (kind, host, port, name) in the app's own folder, readable by this user only. Never in
the project, a map, an export, a log or what the AI gets. What is kept is rebuilt here from known keys, on the way in and on the
way out: no row, no number of rows, no value, no account, no password. A file that cannot be read counts as not there.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
import time
from pathlib import Path
from typing import Any

KINDS = {"r", "p", "v", "m", "f"}


def _dir(home: Path, path: str) -> Path:
    return home / "schemas" / hashlib.sha256(path.encode()).hexdigest()[:24]


def key(kind: str, host: str, port: object, db: str) -> str:
    """Which database this is. Two addresses of one server count as two."""
    return hashlib.sha256(json.dumps([kind, str(host).lower(), str(port or ""), db]).encode()).hexdigest()[:24]


def _t(v: Any, n: int = 300) -> str:
    if not isinstance(v, str):
        raise ValueError("text")
    return v[:n]


def _n(v: Any) -> int:
    return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else 0


def clean(r: dict) -> dict:
    """ValueError, KeyError or TypeError when it is not the structure of a database."""
    tables = []
    for t in r["tables"]:
        if t["kind"] not in KINDS:
            raise ValueError("kind")
        tables.append({"schema": _t(t["schema"]), "name": _t(t["name"]), "kind": t["kind"], "doc": _t(t["doc"], 500),
                       "cols": [{"name": _t(c["name"]), "type": _t(c["type"]), "null": c["null"] is True, "doc": _t(c["doc"], 500)} for c in t["cols"]],
                       "pk": [_t(x) for x in t["pk"]], "fk": [{"cols": [_t(x) for x in f["cols"]], "schema": _t(f["schema"]), "table": _t(f["table"]), "to": [_t(x) for x in f["to"]]} for f in t["fk"]],
                       **{k: True for k in ("cut", "late") if t.get(k) is True}, **{k: _n(t[k]) for k in ("seen", "hid") if k in t}})  # fmt: skip
    return {"kind": _t(r["kind"]), "host": _t(r["host"]), "port": _t(r["port"]), "db": _t(r["db"]), "at": _n(r["at"]), "sids": [_t(x) for x in r["sids"]], "path": [_t(x) for x in r["path"]],
            "tables": tables, "total": _n(r["total"]), "cut": r["cut"] is True, "denied": _n(r.get("denied")), "late": _n(r.get("late"))}  # fmt: skip


def _read(f: Path) -> dict | None:
    try:
        return {**clean(json.loads(f.read_text("utf-8"))), "key": f.stem}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return None


def load(home: Path, path: str) -> list[dict]:
    """Every database kept for this project, the newest reading first."""
    d = _dir(home, path)
    got = [(x["at"], f.stat().st_mtime_ns, x["key"], x) for f in (d.glob("*.json") if d.is_dir() else []) if (x := _read(f))]
    return [x[3] for x in sorted(got, reverse=True)]


def save(home: Path, path: str, sid: str, where: dict, got: dict) -> dict:
    """Keeps ``got`` (what ``db_worker`` read) in place of the last reading of this database."""
    k = key(where["kind"], where["host"], where["port"], where["db"])
    f = _dir(home, path) / f"{k}.json"
    old = _read(f)
    rec = clean({**got, **{x: str(where[x] or "") for x in ("kind", "host", "port", "db")}, "at": int(time.time()), "sids": sorted({sid, *(old or {}).get("sids", [])})})
    f.parent.mkdir(parents=True, exist_ok=True)
    for d in (f.parent.parent, f.parent):
        with contextlib.suppress(OSError):
            os.chmod(d, 0o700)
    tmp = f.with_suffix(f".{os.getpid()}.tmp")
    with contextlib.suppress(OSError):
        tmp.unlink()
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as fh:
        json.dump(rec, fh, ensure_ascii=False)
    os.replace(tmp, f)
    return {**rec, "key": k}


def drop(home: Path, path: str, k: str) -> None:
    for f in _dir(home, path).glob("*.json"):  # a name that was listed, never one put together from the request
        if f.stem == k:
            f.unlink(missing_ok=True)


def forget(home: Path, path: str) -> None:
    shutil.rmtree(_dir(home, path), ignore_errors=True)


def _demo() -> None:  # self-check: python -m langgraph_swagger.dbschema
    import tempfile

    from langgraph_swagger.db_worker import honest, plain

    t = {"schema": "public", "name": "쿠폰", "kind": "r", "rows": 320, "doc": "할인 쿠폰", "cols": [{"name": "id", "type": "integer", "null": False, "doc": "", "default": "'secret'"}], "pk": ["id"], "fk": [{"cols": ["id"], "schema": "public", "table": "x", "to": ["id"]}]}
    got = {"path": ["public"], "tables": [t], "total": 1, "cut": False, "denied": 0, "password": "hunter2", "user": "trip_reader"}
    dev, prod = ({"kind": "postgres", "host": h, "port": "5432", "db": "trip", "user": "trip_reader"} for h in ("dev.example.com", "prod.example.com"))
    with tempfile.TemporaryDirectory() as d:
        h = Path(d)
        assert load(h, "/p") == []
        a, b = save(h, "/p", "postgres", dev, got), save(h, "/p", "postgres", prod, got)
        assert a["key"] != b["key"] and {x["host"] for x in load(h, "/p")} == {"dev.example.com", "prod.example.com"} and load(h, "/q") == []
        save(h, "/p", "postgres.2", dev, {**got, "tables": []})
        x = next(x for x in load(h, "/p") if x["host"] == "dev.example.com")
        assert x["sids"] == ["postgres", "postgres.2"] and x["tables"] == []  # a table that is gone from the database is gone here
        files = list(h.rglob("*.json"))
        text = "".join(f.read_text("utf-8") for f in files)
        assert len(files) == 2 and not any(w in text for w in ("rows", "hunter2", "trip_reader", "secret", "default")), text
        assert os.name == "nt" or all(f.stat().st_mode & 0o777 == 0o600 for f in files)
        for bad in ("", "{", "[]", '{"tables": 3}', '{"tables": [1]}', "null"):
            (h / "schemas" / files[0].parent.name / f"{a['key']}.json").write_text(bad, "utf-8")
            assert [x["host"] for x in load(h, "/p")] == ["prod.example.com"], bad
        assert save(h, "/p", "postgres", dev, got)["tables"]
        drop(h, "/p", "../../x")
        drop(h, "/p", a["key"])
        assert len(load(h, "/p")) == 1
        forget(h, "/p")
        assert not list(h.rglob("*.json"))
    assert all(map(plain, ("_id", "created_at", "address_line2", "여행지", "__v", "firstName"))) and not any(map(plain, ("", "2026-01-01", "a@example.com", "user_12345", "1f", "x.y", "3f2b9c", "a" * 65)))
    assert honest({"_id": 20, "name": 20, "memo": 1}, 20) == {"_id", "name", "memo"}
    assert honest({"_id": 20, "total": 20, **{f"kim{chr(97 + i)}": 1 for i in range(12)}}, 20) == {"_id", "total"}  # one name for each person
    assert honest({"_id": 1, **{f"n{chr(97 + i % 26)}{chr(97 + i // 26)}": 1 for i in range(40)}}, 1) == {"_id"}
    assert honest({"_id": 9, **{f"n{chr(97 + i % 26)}{chr(97 + i // 26)}": 9 for i in range(120)}}, 9) == {"_id"}
    print("dbschema ok")


if __name__ == "__main__":
    _demo()
