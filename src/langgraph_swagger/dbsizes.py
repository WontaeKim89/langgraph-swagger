"""Table sizes the user pasted into Infra › Storage and asked to keep on this computer.

Only numbers and field names, checked again here, in the app's own folder (never in the project, a map, an export or a log).
The pasted text itself never comes to the server. One file per project; it goes away with "지우기" or when the project is
removed from the app.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path

NAME = re.compile(r"[^\x00-\x1f]{1,200}")
TABLES = {"checkpoints", "checkpoint_blobs", "checkpoint_writes"}
TOP = 1 << 60


def _file(home: Path, path: str) -> Path:
    return home / "sizes" / (hashlib.sha256(path.encode()).hexdigest()[:24] + ".json")


def _n(v: object) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v < TOP:
        raise ValueError("number")
    return v


def clean(body: dict) -> dict:
    """The parts that are kept, rebuilt from checked values; ValueError when something else is in there."""
    s = body.get("sizes")
    if not isinstance(s, dict) or not isinstance(s.get("tables"), dict) or not s["tables"]:
        raise ValueError("sizes")
    tables: dict[str, dict] = {}
    for t, fields in s["tables"].items():
        if t not in TABLES or not isinstance(fields, dict) or len(fields) > 500:
            raise ValueError("table")
        tables[t] = {}
        for f, c in fields.items():
            if not NAME.fullmatch(f):
                raise ValueError("field")
            tables[t][f] = {"b": _n(c["b"]), "max": _n(c["max"])}
    total = {t: _n(v) for t, v in (s.get("total") or {}).items() if t in TABLES}
    first = s.get("first") or ""
    out: dict = {"sizes": {"tables": tables, "total": total, "first": first if re.fullmatch(r"\d{4}-\d\d-\d\d", first) else ""}}
    g = body.get("grow")
    if g:
        if not NAME.fullmatch(str(g["f"])) or len(g["b"]) > 6:
            raise ValueError("grow")
        out["grow"] = {"f": str(g["f"]), "b": [_n(x) for x in g["b"]]}
    return out


def route(home: Path, path: str, body: dict) -> tuple[dict, int]:
    f, do = _file(home, path), body.get("do")
    if do == "load":
        try:
            return json.loads(f.read_text("utf-8")), 200
        except (OSError, ValueError):
            return {}, 200
    if do == "drop":
        f.unlink(missing_ok=True)
        return {"ok": True}, 200
    if do != "save":
        return {"error": "모르는 요청입니다."}, 400
    try:
        rec = {**clean(body), "made": int(time.time())}
    except (ValueError, KeyError, TypeError, AttributeError):
        return {"error": "저장할 수 없는 값이 있습니다."}, 400
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(rec, fh, ensure_ascii=False)
    os.replace(tmp, f)
    return {"made": rec["made"]}, 200


def forget(home: Path, path: str) -> None:
    _file(home, path).unlink(missing_ok=True)


if __name__ == "__main__":  # self-check
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        h, ok = Path(d), {"tables": {"checkpoint_blobs": {"messages": {"b": 10, "max": 5}}}, "total": {"checkpoint_blobs": 99}, "first": "2026-01-05", "raw": "pasted text"}
        assert route(h, "/p", {"do": "load"}) == ({}, 200)
        assert route(h, "/p", {"do": "save", "sizes": ok, "grow": {"f": "messages", "b": [1, 2]}})[1] == 200
        got = route(h, "/p", {"do": "load"})[0]
        assert got["sizes"]["tables"] == ok["tables"] and got["grow"]["b"] == [1, 2] and "raw" not in json.dumps(got)
        assert route(h, "/other", {"do": "load"}) == ({}, 200)
        for bad in ({"tables": {"users": {}}}, {"tables": {"checkpoint_blobs": {"a\nb": {"b": 1, "max": 1}}}}, {"tables": {"checkpoint_blobs": {"a": {"b": "1", "max": 1}}}}, {"tables": {"checkpoint_blobs": {"a": {"b": -1, "max": 1}}}}, {}, None):
            assert route(h, "/p", {"do": "save", "sizes": bad})[1] == 400, bad
        assert route(h, "/p", {"do": "drop"})[1] == 200 and route(h, "/p", {"do": "load"}) == ({}, 200)
    print("dbsizes ok")
