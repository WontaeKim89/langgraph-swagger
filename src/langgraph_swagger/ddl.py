# ruff: noqa: E501
"""Table definitions written as SQL: CREATE TABLE / ALTER TABLE / COMMENT ON in the repo's own ``.sql`` files.

sqlglot reads one statement at a time, so a file with something it does not know (a function body, psql commands)
still gives its tables. Only the structure is taken: names, types, keys, and the comments that describe a table or a column.
Rows in a dump are not read.
"""

from __future__ import annotations

import os
import re
import subprocess

MAX_BYTES = 1_000_000
MAX_FILES = 400
NOT_OURS = re.compile(r"(^|/)(tests?|testing|fixtures|node_modules|vendor|site-packages|\.venv|venv)/")
# what comes after these marks undoes the migration (goose, dbmate, sql-migrate, golang-migrate files)
DOWN = re.compile(r"^\s*--\s*(\+goose\s+down|migrate:down|\+migrate\s+down)\b.*", re.I | re.M | re.S)


def files(root: str, exclude: tuple[str, ...] = ()) -> list[str]:
    """Tracked ``.sql`` files (every one when the folder is not a git repository), in the order migrations run."""
    try:
        out = subprocess.run(["git", "-C", root, "ls-files", "-z", "--", "*.sql"], capture_output=True, timeout=10)
        got = out.stdout.decode("utf-8", "replace").split("\0") if out.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        got = None
    if got is None:
        from langgraph_swagger.infra import SKIP_DIRS

        got = []
        for dp, dn, fn in os.walk(root):
            dn[:] = [d for d in dn if d not in SKIP_DIRS]
            got += [os.path.relpath(os.path.join(dp, f), root).replace(os.sep, "/") for f in fn if f.endswith(".sql")]
    keep = [f for f in got if f and not NOT_OURS.search(f) and not f.endswith((".down.sql", "_down.sql", "/down.sql")) and not any(f == x or f.startswith(x.rstrip("/") + "/") for x in exclude)]
    return sorted(keep, key=lambda f: [(0, int(x), "") if x.isdigit() else (1, 0, x) for x in re.split(r"(\d+)", f)])[:MAX_FILES]


def _type(c, dialect) -> str:
    k = c.args.get("kind")
    if not k:
        return ""
    t = k.sql()  # as it is written, not as one database spells it
    return t if "'" in t or '"' in t else t.lower().replace(", ", ",")


def table(x, exp, dialect=None) -> dict:
    """``CREATE TABLE`` as {name, schema, cols, note}."""
    t = x.this.find(exp.Table)
    body = x.this.expressions if isinstance(x.this, exp.Schema) else []
    cols = []
    for c in body:
        if isinstance(c, exp.ColumnDef):
            cols.append(_col(c, exp, dialect))
        elif isinstance(c, exp.Identifier):  # sqlite: a column without a type
            cols.append({"name": c.name, "type": "", "pk": False, "fk": None, "null": None})
    out = {"name": t.name, "schema": t.db or None, "cols": cols}
    for c in body:
        _keys(out, c, exp)
    note = next((p for p in x.find_all(exp.SchemaCommentProperty)), None)
    if note is not None and note.name:
        out["note"] = note.name
    return out


def _col(c, exp, dialect) -> dict:
    kinds = [k.args.get("kind") for k in c.args.get("constraints") or []]
    ref = next((k for k in kinds if isinstance(k, exp.Reference)), None)
    pk = any(isinstance(k, exp.PrimaryKeyColumnConstraint) for k in kinds)
    doc = next((k.name for k in kinds if isinstance(k, exp.CommentColumnConstraint)), "")  # MySQL: name text COMMENT 'x'
    return {"name": c.name, "type": _type(c, dialect), "pk": pk, "fk": _ref(ref, exp) if ref is not None else None,
            "null": not (pk or any(isinstance(k, exp.NotNullColumnConstraint) and not k.args.get("allow_null") for k in kinds)), **({"doc": doc[:200]} if doc else {})}  # fmt: skip


INLINE = re.compile(r"""\s*[,(]?\s*["`\[]?(\w+)["`\]]?\s+\S.*?--+\s*(.*\S)""")


def _inline(cols: list[dict], stmt: str) -> None:
    """``status text, -- open, paid or cancelled``: the comment at the end of a column's own line."""
    by = {c["name"].lower(): c for c in cols}
    for line in stmt.splitlines()[1:]:
        m = INLINE.match(re.sub(r"'(?:[^']|'')*'", "''", line))
        c = by.get(m.group(1).lower()) if m else None
        if c is not None and not c.get("doc") and any(ch.isalpha() for ch in m.group(2)):
            c["doc"] = line[line.rindex(m.group(2)):].strip()[:200] if m.group(2) in line else m.group(2)[:200]


def carry(cols: list[dict], old: list[dict]) -> None:
    """The same table seen a second time: what the first place said about a column stays."""
    said = {c["name"].lower(): c["doc"] for c in old if c.get("doc")}
    for c in cols:
        if not c.get("doc") and c["name"].lower() in said:
            c["doc"] = said[c["name"].lower()]


def _ref(r, exp) -> str | None:
    t = r.find(exp.Table)
    s = r.this if isinstance(r.this, exp.Schema) else None
    return (t.name + ("." + s.expressions[0].name if s is not None and s.expressions else "")) if t is not None else None


def _keys(out: dict, c, exp) -> None:
    """Table-level PRIMARY KEY (a, b) and FOREIGN KEY (a) REFERENCES t (b), also inside CONSTRAINT x."""
    for k in [c, *c.find_all(exp.PrimaryKey, exp.ForeignKey)]:
        if isinstance(k, exp.PrimaryKey):
            names = {i.name.lower() for e in k.expressions for i in ([e] if isinstance(e, exp.Identifier) else e.find_all(exp.Identifier))}
            for col in out["cols"]:
                if col["name"].lower() in names:
                    col["pk"], col["null"] = True, False
        elif isinstance(k, exp.ForeignKey) and k.args.get("reference") is not None:
            ref = k.args["reference"]
            t = ref.find(exp.Table)
            s = ref.this.expressions if isinstance(ref.this, exp.Schema) else []
            for i, e in enumerate(k.expressions):
                for col in out["cols"]:
                    if t is not None and col["name"].lower() == e.name.lower():
                        col["fk"] = t.name + (f".{s[i].name}" if i < len(s) else "")


ECHO = {"create", "creates", "creating", "table", "tables", "the", "a", "an", "for", "new", "if", "not", "exists", "schema", "definition"} | {str(n) for n in range(30)}


def _note(lines: list[str], ln: int) -> dict | None:
    """The comment right above a statement (or at the end of its first line): what the author says the table is."""
    got = []
    i = ln - 2
    while i >= 0 and lines[i].strip().startswith("--"):
        got.append((i + 1, lines[i].strip().lstrip("-").strip()))
        i -= 1
    if not got and i >= 0 and lines[i].strip().endswith("*/"):
        while i >= 0:
            got.append((i + 1, lines[i].strip().strip("/*").strip(" *")))
            if "/*" in lines[i]:
                break
            i -= 1
    got = [(n, t) for n, t in got[::-1] if any(ch.isalpha() for ch in t) and not (t.startswith("Name:") and "Type:" in t) and not t.lower().startswith(("+goose", "+migrate", "migrate:", "+micrate"))]
    if not got and 0 < ln <= len(lines) and "--" in lines[ln - 1]:
        t = lines[ln - 1].split("--", 1)[1].strip()
        got = [(ln, t)] if any(ch.isalpha() for ch in t) else []
    return {"t": got[0][1][:200], "ln": got[0][0]} if got else None


def read(root: str, lib, dialects: list[str], exclude: tuple[str, ...] = ()) -> tuple[dict, list[dict]]:
    """Every table the files leave behind: {lower name: {name, schema, cols, why, at, files}}, and files that could not be read."""
    tabs: dict[str, dict] = {}
    bad: list[dict] = []
    for rel in files(root, exclude):
        path = os.path.join(root, rel)
        try:
            if os.path.getsize(path) > MAX_BYTES:
                bad.append({"why": "sqlfile", "file": rel, "line": 1})
                continue
            with open(path, encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError:
            continue
        if statements(tabs, DOWN.sub("", text), rel, lib, dialects):
            bad.append({"why": "sqlfile", "file": rel, "line": 1})
    return tabs, bad


def statements(tabs: dict, text: str, rel: str, lib, dialects: list[str]) -> int:
    """Apply the table definitions in a text to ``tabs``, one statement at a time. -> how many CREATE TABLE were not understood."""
    sg, exp = lib
    lines, miss = text.splitlines(), 0
    for ln, stmt in _split(text):
        head = re.sub(r"\s+", " ", stmt[:60]).lower()
        if not head.startswith(("create table", "create unlogged table", "create or replace table", "create temp", "alter table", "comment on table", "comment on column", "drop table")) or head.startswith("create temp"):
            continue
        x = d = None
        for d in dialects:
            try:
                x = sg.parse_one(stmt, read=d)
                if not isinstance(x, exp.Command):
                    break
            except Exception:
                x = None
        if x is None or isinstance(x, exp.Command):
            miss += head.startswith("create")
            continue
        _apply(tabs, x, exp, d, rel, ln, lines, stmt)
    return miss


def _split(text: str):
    """(line, statement) of each statement: ``;`` outside quotes, comments and $$ bodies."""
    i, n, start = 0, len(text), 0
    pat = re.compile(r"--[^\n]*|/\*.*?\*/|'(?:[^']|'')*'|\"[^\"]*\"|`[^`]*`|\$(\w*)\$.*?\$\1\$|;|^GO\s*$|^\\[^\n]*", re.S | re.M | re.I)
    while i < n:
        m = pat.search(text, i)
        if not m:
            break
        i = m.end()
        if m.group(0) == ";" or m.group(0).strip().lower() == "go" or m.group(0).startswith("\\"):
            yield from _one(text, start, m.start())
            start = i
    yield from _one(text, start, n)


def _one(text: str, a: int, b: int):
    s = text[a:b]
    lead = re.match(r"(?:\s+|--[^\n]*(?:\n|$)|/\*.*?\*/)*", s, re.S).end()
    if s[lead:].strip():
        yield text.count("\n", 0, a + lead) + 1, s[lead:]


def _apply(tabs: dict, x, exp, d, rel: str, ln: int, lines: list[str], stmt: str) -> None:
    if isinstance(x, exp.Create):
        if x.kind != "TABLE" or x.this.find(exp.Table) is None:
            return
        got = table(x, exp, d)
        _inline(got["cols"], stmt)
        old = tabs.get(got["name"].lower())
        note = _note(lines, ln)
        if note and not set(re.findall(r"[^\W_]+", note["t"].lower())) - ECHO - set(got["name"].lower().split("_")) - {got["name"].lower().rstrip("s"), got["name"].lower() + "s"}:
            note = None  # "Create flights table" says no more than the name does
        why = {"t": note["t"], "at": [rel, note["ln"]]} if note else {"t": got["note"][:200], "at": [rel, ln]} if got.get("note") else None
        if old and len(old["cols"]) > len(got["cols"]):  # the same table written out twice (a schema file and its migrations): the fuller one
            old["why"] = old["why"] or why
            carry(old["cols"], got["cols"])
            return
        carry(got["cols"], (old or {}).get("cols", []))
        tabs[got["name"].lower()] = {"name": got["name"], "schema": got["schema"], "cols": got["cols"], "why": why or (old or {}).get("why"), "at": [rel, ln]}
        return
    if isinstance(x, exp.Comment) and isinstance(x.this, exp.Column):
        for c in tabs.get(x.this.table.lower(), {}).get("cols", []):
            if c["name"].lower() == x.this.name.lower() and x.expression is not None and x.expression.name:
                c["doc"] = x.expression.name[:200]
        return
    t = x.this if isinstance(x.this, exp.Table) else x.this.find(exp.Table) if x.this is not None else None
    low = t.name.lower() if t is not None else ""
    if isinstance(x, exp.Drop):
        if x.args.get("kind") == "TABLE":
            for y in x.args.get("tables") or [x.this]:  # sqlglot keeps them in "tables" since 30
                tabs.pop(getattr(y, "name", "").lower(), None)
    elif isinstance(x, exp.Comment):
        if low in tabs and x.expression is not None and x.expression.name:
            tabs[low]["why"] = {"t": x.expression.name[:200], "at": [rel, ln]}
    elif isinstance(x, exp.Alter) and low in tabs:
        tab = tabs[low]
        for a in x.args.get("actions") or []:
            names = {c["name"].lower() for c in tab["cols"]}
            for c in [a] if isinstance(a, exp.ColumnDef) else [y for y in getattr(a, "expressions", []) if isinstance(y, exp.ColumnDef)]:
                if c.name.lower() not in names:
                    tab["cols"].append(_col(c, exp, d))
            if isinstance(a, exp.Drop) and a.args.get("kind") == "COLUMN":
                gone = {getattr(y, "name", "").lower() for y in a.args.get("tables") or [a.this]}
                tab["cols"] = [c for c in tab["cols"] if c["name"].lower() not in gone]
            elif isinstance(a, exp.RenameColumn):
                for c in tab["cols"]:
                    if c["name"].lower() == a.this.name.lower():
                        c["name"] = a.args["to"].name
            elif isinstance(a, exp.AlterRename):
                tab["name"] = a.this.name
                tabs[a.this.name.lower()] = tabs.pop(low)
            elif isinstance(a, exp.AlterColumn) and a.args.get("dtype") is not None:
                for c in tab["cols"]:
                    if c["name"].lower() == a.this.name.lower():
                        c["type"] = a.args["dtype"].sql().lower()
            else:
                _keys(tab, a, exp)


def _demo() -> None:  # self-check: python -m langgraph_swagger.ddl
    import tempfile

    from langgraph_swagger.dbmap import _sqlglot

    lib = _sqlglot()
    if not lib:
        print("ddl skipped (no sqlglot)")
        return
    with tempfile.TemporaryDirectory() as root:
        put = {
            "db/002_more.sql": "ALTER TABLE bookings ADD COLUMN IF NOT EXISTS memo text;\nALTER TABLE ONLY public.bookings ADD CONSTRAINT fk FOREIGN KEY (traveler_id) REFERENCES travelers(id);\nALTER TABLE bookings ADD COLUMN gone int;\nALTER TABLE bookings DROP COLUMN gone;\n-- migrate:down\nDROP TABLE bookings;\n",
            "db/010_drop.sql": "drop table old_one;",
            "db/001_init.sql": "\\set x 1\nCREATE FUNCTION f() RETURNS trigger AS $$ BEGIN; CREATE TABLE no (a int); END; $$ LANGUAGE plpgsql;\n\n-- Flight and hotel bookings of a traveler\nCREATE TABLE IF NOT EXISTS public.bookings (\n  id SERIAL PRIMARY KEY, -- the number\n"
            "  traveler_id INTEGER NOT NULL,\n  status VARCHAR(16) DEFAULT 'a;b', -- open -- or paid\n  amount NUMERIC(10,2)\n);\nCREATE TABLE travelers (id int, email text, primary key (id));\nCOMMENT ON TABLE travelers IS 'Who travels';\nCOMMENT ON COLUMN public.travelers.email IS 'It''s where the ticket goes';\nCREATE TABLE old_one (a int);\nINSERT INTO bookings VALUES (1, 2);\n",
        }
        for f, t in put.items():
            os.makedirs(os.path.dirname(os.path.join(root, f)), exist_ok=True)
            with open(os.path.join(root, f), "w", encoding="utf-8") as fh:
                fh.write(t)
        got, bad = read(root, lib, ["postgres"])
        assert set(got) == {"bookings", "travelers"} and not bad, (got, bad)
        b = {c["name"]: c for c in got["bookings"]["cols"]}
        assert list(b) == ["id", "traveler_id", "status", "amount", "memo"] and b["id"]["pk"] and b["status"]["type"] == "varchar(16)" and b["traveler_id"]["fk"] == "travelers.id", b
        assert b["id"]["doc"] == "the number" and b["status"]["doc"] == "open -- or paid" and "doc" not in b["amount"], b
        assert got["travelers"]["cols"][1]["doc"] == "It's where the ticket goes", got["travelers"]["cols"]
        assert got["bookings"]["why"] == {"t": "Flight and hotel bookings of a traveler", "at": ["db/001_init.sql", 4]}, got["bookings"]["why"]
        assert got["travelers"]["why"]["t"] == "Who travels" and got["travelers"]["cols"][0]["pk"]
    print("ddl ok")


if __name__ == "__main__":
    _demo()
