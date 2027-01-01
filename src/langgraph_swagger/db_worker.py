# ruff: noqa: E501
"""One connection to one database, in a process of its own (``python -I db_worker.py``), told what to do by ``dbconn``.

JSON lines over stdin and stdout; nothing else is written anywhere. A driver that hangs takes only this process with it,
and when the app goes away (stdin ends) so does the connection, with whatever was not committed.

Every query passes ``db_gate`` here, right before it runs, and is run with the database's own limits as the second layer:
PostgreSQL in a READ ONLY transaction, one statement, through a cursor, always rolled back; MongoDB with a time limit.
Data changes need ``write`` to be switched on for this connection. PostgreSQL then holds the change in an open
transaction until ``apply`` (or 60 seconds); MongoDB cannot, so it is counted first and runs only on ``apply``.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import queue
import secrets
import sys
import threading
import time

ROWS, PAGE, SECONDS, HOLD = 500, 100, 10.0, 60.0
CELL, TOTAL = 10_000, 4_000_000  # characters: one value, one answer
MAX_COLS = 400
TABLES, FIELDS, SAMPLE = 2000, 60_000, 20  # one reading of the structure: tables, columns of all of them; documents of one collection

if __name__ == "__main__":  # -I: this folder's parent has the package and its dependencies
    sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from langgraph_swagger import db_gate  # noqa: E402
from langgraph_swagger.db_gate import Refused  # noqa: E402


class Trouble(Exception):
    """An answer for the person: ``code`` says which kind, ``text`` why, ``more`` what the database said."""

    def __init__(self, code: str, text: str, more: str = "") -> None:
        super().__init__(text)
        self.code, self.text, self.more = code, text, more


LOST = "DB와 연결이 끊겼습니다. 다시 연결하세요."
UNKNOWN = "적용하는 도중에 연결이 끊겨 결과를 확인하지 못했습니다. 적용되었을 수도 있고 아닐 수도 있습니다. 다시 연결해 데이터를 직접 확인하세요."


def cut(v: str, cell: int) -> object:
    return v if len(v) <= cell else {"v": v[:cell], "n": len(v.encode("utf-8", "replace"))}


def size(c: object) -> int:
    return len(c["v"]) if isinstance(c, dict) and "v" in c else len(c) if isinstance(c, str) else 4


class Base:
    def __init__(self, spec: dict) -> None:
        self.spec = spec
        self.write = False
        self.pending: dict | None = None
        self.guard = threading.Lock()  # held while a cancel request is on its way: the next statement must not get it
        self.running = False
        self.stopped = ""

    # ---- one statement, with an end
    def limit(self, seconds: float = SECONDS):  # noqa: ANN201
        base = self

        class Limit:
            def __enter__(self) -> None:
                with base.guard:
                    base.running, base.stopped = True, ""
                self.t = threading.Timer(seconds, base.stop, ["time"])
                self.t.daemon = True
                self.t.start()

            def __exit__(self, *a: object) -> None:
                self.t.cancel()
                with base.guard:
                    base.running = False

        return Limit()

    def stop(self, why: str = "stop") -> None:
        with self.guard:
            if self.running and not self.stopped:
                self.stopped = why
                self.cancel()

    def cut_off(self) -> Trouble | None:
        if self.stopped == "stop":
            return Trouble("stopped", "실행을 중지했습니다.")
        if self.stopped == "time":
            return Trouble("time", f"{SECONDS:.0f}초 안에 끝나지 않아 중지했습니다. 조건이나 LIMIT 으로 범위를 줄여 보세요.")
        return None

    # ---- a change that waits for "적용"
    def hold(self, **what: object) -> dict:
        self.pending = {"token": secrets.token_urlsafe(18), "until": time.monotonic() + HOLD, **what}
        return self.view()  # type: ignore[return-value]

    def view(self) -> dict | None:
        p = self.pending
        return p and {k: v for k, v in p.items() if k not in ("until", "op")} | {"left": max(0, round(p["until"] - time.monotonic(), 1))}

    def take(self, token: str, sure: str) -> dict:
        p = self.pending
        if not p or not secrets.compare_digest(str(token).encode(), p["token"].encode()):
            raise Trouble("gone", "이미 처리했거나 시간이 지난 변경입니다. 다시 적용하지 않았습니다.")
        if p["whole"] and sure != p["table"]:
            raise Trouble("sure", "테이블 이름을 정확히 입력해야 적용할 수 있습니다." if p["kind"] == "postgres" else "컬렉션 이름을 정확히 입력해야 적용할 수 있습니다.")
        self.pending = None
        return p

    def schema(self, here: bool = False) -> dict | None:
        """Every table this account may read, with its columns: no value of any row. Over a connection of its own, so that this one
        can be used meanwhile; None when a second one is refused, then over this one (``here``)."""
        if here:
            self.free()
            return self.every()
        two = type(self)(self.spec)
        try:
            two.connect()
        except Trouble:  # the account may have one connection only, or its token is over
            return None
        try:
            return two.every()
        finally:
            two.close()

    def free(self) -> None:
        if self.pending:
            raise Trouble("pending", "적용을 기다리는 변경이 있습니다. 먼저 적용하거나 되돌리세요.")


# ---------------------------------------------------------------------- PostgreSQL
SETTINGS = "SET LOCAL standard_conforming_strings=on; SET LOCAL DateStyle='ISO'; SET LOCAL IntervalStyle='postgres'; SET LOCAL extra_float_digits=1; SET LOCAL bytea_output='hex'; SET LOCAL jit=off; "
MINE = "(p.oid >= 16384 AND NOT EXISTS (SELECT FROM pg_depend x WHERE x.classid = 'pg_proc'::regclass AND x.objid = p.oid AND x.deptype = 'e'))"  # made in this database, not by an extension
CHECK = f"""
SELECT 'call', p.proname::text FROM pg_proc p WHERE p.proname = ANY($1::text[]) AND {MINE}
UNION ALL SELECT 'name', p.proname::text FROM pg_proc p WHERE p.proname = ANY($2::text[])
UNION ALL SELECT 'attr', p.proname::text FROM pg_proc p JOIN pg_type t ON t.oid = p.proargtypes[0] WHERE p.proname = ANY($3::text[]) AND {MINE} AND p.pronargs - p.pronargdefaults <= 1 AND t.typtype IN ('c', 'p')
UNION ALL SELECT 'type', t.typname::text FROM pg_type t WHERE t.typname = ANY($4::text[]) AND t.oid >= 16384 AND (
  EXISTS (SELECT FROM pg_constraint k JOIN pg_depend d ON d.classid = 'pg_constraint'::regclass AND d.objid = k.oid AND d.refclassid = 'pg_proc'::regclass JOIN pg_proc p ON p.oid = d.refobjid WHERE k.contypid = t.oid AND {MINE})
  OR EXISTS (SELECT FROM pg_cast c JOIN pg_proc p ON p.oid = c.castfunc WHERE t.oid IN (c.castsource, c.casttarget) AND {MINE}))
UNION ALL SELECT 'op', o.oprname::text FROM pg_operator o JOIN pg_proc p ON p.oid = o.oprcode WHERE o.oprname = ANY($5::text[]) AND {MINE}
LIMIT 1"""
SAID = {
    "call": "{0}() 는 이 DB에 직접 만든 함수가 있어 막혀 있습니다. 데이터를 읽기만 하는지 확인할 수 없습니다.",
    "name": "{0} 은(는) DB에 있는 함수의 이름입니다. WITH 나 별칭의 이름을 바꿔 주세요.",
    "attr": "{0} 은(는) 이 DB에 직접 만든 함수일 수 있어 막혀 있습니다.",
    "type": "{0} 타입은 이 DB에 직접 만든 함수를 부르므로 막혀 있습니다.",
    "op": "{0} 연산자는 이 DB에 직접 만든 함수를 부르므로 막혀 있습니다.",
}
FIND = """SELECT c.oid, n.nspname, c.relname, c.relkind::text, CASE WHEN c.relkind = 'p' THEN (SELECT sum(greatest(l.reltuples, 0))::float8 FROM pg_partition_tree(c.oid) t JOIN pg_class l ON l.oid = t.relid WHERE t.isleaf)
  ELSE c.reltuples::float8 END, obj_description(c.oid, 'pg_class'), pg_table_is_visible(c.oid)
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE c.relkind IN ('r', 'p', 'v', 'm', 'f') AND n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast') AND lower(c.relname) = ANY($1::text[])"""
COLS = """SELECT a.attrelid, a.attname, format_type(a.atttypid, a.atttypmod), a.attnotnull, col_description(a.attrelid, a.attnum),
  coalesce(array_position(i.indkey::int2[], a.attnum), -1) FROM pg_attribute a LEFT JOIN pg_index i ON i.indrelid = a.attrelid AND i.indisprimary
WHERE a.attrelid = ANY($1::oid[]) AND a.attnum > 0 AND NOT a.attisdropped ORDER BY a.attrelid, a.attnum"""

# the whole structure: what this account may read. One row more than is kept, to know that something was cut
EVERY = f"""SELECT c.oid, n.nspname, c.relname, c.relkind::text, CASE WHEN c.relkind = 'p' THEN (SELECT sum(greatest(l.reltuples, 0))::float8 FROM pg_partition_tree(c.oid) t JOIN pg_class l ON l.oid = t.relid WHERE t.isleaf)
  ELSE c.reltuples::float8 END, left(obj_description(c.oid, 'pg_class'), 500)
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE c.relkind IN ('r', 'p', 'v', 'm', 'f') AND NOT c.relispartition AND n.nspname <> 'information_schema' AND left(n.nspname, 3) <> 'pg_'
  AND has_schema_privilege(n.oid, 'USAGE') AND (has_table_privilege(c.oid, 'SELECT') OR has_any_column_privilege(c.oid, 'SELECT'))
ORDER BY array_position($1::text[], n.nspname::text) NULLS LAST, n.nspname, c.relname LIMIT {TABLES + 1}"""
NUMBER = """SELECT count(*), count(*) FILTER (WHERE has_schema_privilege(n.oid, 'USAGE') AND (has_table_privilege(c.oid, 'SELECT') OR has_any_column_privilege(c.oid, 'SELECT')))
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE c.relkind IN ('r', 'p', 'v', 'm', 'f') AND NOT c.relispartition AND n.nspname <> 'information_schema' AND left(n.nspname, 3) <> 'pg_'"""
EACH = f"""SELECT a.attrelid, a.attname, format_type(a.atttypid, a.atttypmod), a.attnotnull, left(col_description(a.attrelid, a.attnum), 500),
  coalesce(array_position(i.indkey::int2[], a.attnum), -1) FROM pg_attribute a LEFT JOIN pg_index i ON i.indrelid = a.attrelid AND i.indisprimary
WHERE a.attrelid = ANY($1::oid[]) AND a.attnum > 0 AND NOT a.attisdropped ORDER BY array_position($1::oid[], a.attrelid), a.attnum LIMIT {FIELDS + 1}"""
LINKS = """SELECT k.conrelid, n.nspname, t.relname,
  array_to_json(ARRAY(SELECT a.attname::text FROM unnest(k.conkey) WITH ORDINALITY u(c, i) JOIN pg_attribute a ON a.attrelid = k.conrelid AND a.attnum = u.c ORDER BY u.i)),
  array_to_json(ARRAY(SELECT a.attname::text FROM unnest(k.confkey) WITH ORDINALITY u(c, i) JOIN pg_attribute a ON a.attrelid = k.confrelid AND a.attnum = u.c ORDER BY u.i))
FROM pg_constraint k JOIN pg_class t ON t.oid = k.confrelid JOIN pg_namespace n ON n.oid = t.relnamespace
WHERE k.contype = 'f' AND k.conparentid = 0 AND k.conrelid = ANY($1::oid[]) ORDER BY k.conrelid, k.conname"""


def plain(name: str) -> bool:
    """A field name a person wrote, not a value used as one (a date, an id, an address, a phone number)."""
    return 0 < len(name) <= 64 and name.replace("_", "a").replace("-", "a").replace(" ", "a").isalnum() and not name[0].isdigit() and sum(c.isdigit() for c in name) <= 3


def honest(seen: dict[str, int], docs: int) -> set[str]:
    """The names of a sample that are field names. When many names come up once each, the names are data and only what most documents share stays."""
    good = {k for k in seen if plain(k)}
    if docs < 5 and len(seen) > 30 or docs >= 5 and sum(n == 1 for n in seen.values()) > 10:
        good = {k for k in good if docs >= 5 and seen[k] * 2 >= docs}
    return good | ({"_id"} & seen.keys()) if len(good) <= 100 else {"_id"} & seen.keys()


class Pg(Base):
    def connect(self) -> dict:
        import psycopg
        from psycopg import pq, sql

        self.pg, self.pq, self.sql = psycopg, pq, sql
        s = self.spec
        kw = {k: v for k, v in s["conn"].items() if v not in (None, "")}
        kw = {"connect_timeout": 8, "gssencmode": "disable", **kw, "passfile": os.devnull, "application_name": "LangGraph Swagger", "client_encoding": "UTF8"}
        try:
            self.c = psycopg.connect(**kw, autocommit=True)
        except psycopg.Error as e:
            raise self.refused(e) from None
        self.p = self.c.pgconn
        got = self.one("SELECT current_setting('server_version'), current_user, current_database(), pg_is_in_recovery(), (SELECT rolsuper FROM pg_roles WHERE rolname = current_user)")
        return {"version": "PostgreSQL " + got[0].split()[0], "user": got[1], "db": got[2], "replica": got[3] == "t", "admin": got[4] == "t", "tls": bool(self.p.ssl_in_use),
                "host": self.c.info.host, "port": self.c.info.port}  # fmt: skip

    def refused(self, e: Exception) -> Trouble:
        t, code = str(e), getattr(e, "sqlstate", None) or ""
        low = t.lower()
        if code in ("28P01", "28000") or "authentication failed" in low or "no password supplied" in low or "pg_hba" in low:
            if self.spec.get("azure"):
                return Trouble("login", "Azure 로그인이 거부되었습니다. DB에 이 Azure 계정이 등록되어 있는지, 계정 이름이 맞는지 확인하세요. 토큰이 만료되었으면 다시 연결할 때 새로 받습니다.", t)
            return Trouble("login", "로그인이 거부되었습니다. 계정과 비밀번호, 접속이 허용된 주소인지 확인하세요.", t)
        if code == "3D000" or "database" in low and "does not exist" in low:
            return Trouble("db", "이 이름의 데이터베이스가 없습니다. DB 이름을 확인하세요.", t)
        if "ssl" in low or "certificate" in low or "tls" in low:
            return Trouble("tls", "암호화 연결(TLS)을 맺지 못했습니다. 서버가 TLS를 지원하는지, 인증서 설정이 맞는지 확인하세요.", t)
        if "translate host name" in low or "resolve" in low or "nodename nor servname" in low:
            return Trouble("host", "주소를 찾지 못했습니다. 주소를 확인하고, 사내 DB라면 VPN에 연결되어 있는지 확인하세요.", t)
        if "timeout" in low or "timed out" in low:
            return Trouble("timeout", "제한 시간 안에 응답이 없습니다. 주소와 포트, 방화벽이나 VPN을 확인하세요.", t)
        if "refused" in low or "unreachable" in low or "no route" in low or "no such file" in low:
            return Trouble("host", "주소에 접속하지 못했습니다. DB가 실행 중인지, 주소와 포트가 맞는지 확인하세요.", t)
        return Trouble("other", "연결하지 못했습니다.", t)

    # ---- the wire: always the extended protocol, so one text can never be two statements
    def run(self, q: str, args: list | None = None):  # noqa: ANN201
        r = self.p.exec_params(q.encode(), [None if a is None else str(a).encode() for a in args or []] or None)
        return self.ok(r)

    def ok(self, r):  # noqa: ANN001, ANN201
        S, F = self.pq.ExecStatus, self.pq.DiagnosticField
        if r.status in (S.COMMAND_OK, S.TUPLES_OK, S.EMPTY_QUERY):
            return r
        state = (r.error_field(F.SQLSTATE) or b"").decode()
        said = (r.error_field(F.MESSAGE_PRIMARY) or r.error_message or b"").decode("utf-8", "replace").strip()
        gone = self.p.status != self.pq.ConnStatus.OK or state[:3] == "57P" or state[:2] == "08"
        if gone:
            raise Trouble("lost", LOST, said)
        late = self.cut_off()
        if late and state == "57014":
            raise late
        text = {"57014": f"{SECONDS:.0f}초 안에 끝나지 않아 중지했습니다. 조건이나 LIMIT 으로 범위를 줄여 보세요.", "42P01": "이 이름의 테이블이 없습니다.", "42703": "이 이름의 컬럼이 없습니다.",
                "42501": "이 계정에 권한이 없습니다.", "25006": "읽기 전용 연결에서는 실행할 수 없는 명령입니다.", "55P03": "다른 작업이 잠그고 있어 기다리다 중지했습니다. 잠시 후 다시 실행하세요.",
                "42601": "쿼리 문법이 맞지 않습니다.", "40P01": "다른 작업과 서로 기다리는 상태(deadlock)라 DB가 중지했습니다.", "23505": "이미 있는 값이라 추가하거나 바꿀 수 없습니다 (중복).",
                "23503": "다른 테이블이 참조하는 값이라 바꿀 수 없습니다 (외래 키).", "23502": "비워 둘 수 없는 컬럼입니다 (NOT NULL).", "23514": "컬럼의 조건(CHECK)에 맞지 않는 값입니다."}.get(state, "DB가 쿼리를 거부했습니다.")  # fmt: skip
        hint = (r.error_field(F.MESSAGE_HINT) or b"").decode("utf-8", "replace")
        raise Trouble("query", text, "\n".join(x for x in (said, hint) if x))

    def rows(self, r) -> list[list]:  # noqa: ANN001
        return [[None if (v := r.get_value(i, j)) is None else v.decode("utf-8", "replace") for j in range(r.nfields)] for i in range(r.ntuples)]

    def one(self, q: str) -> list:
        return self.rows(self.run(q))[0]

    def simple(self, q: str) -> None:  # constant text of this file only
        self.ok(self.p.exec_(q.encode()))

    def begin(self, write: bool = False) -> None:
        ms = int(SECONDS * 1000)
        self.simple(f"BEGIN {'READ WRITE' if write else 'READ ONLY'}; {SETTINGS}SET LOCAL statement_timeout={ms}; SET LOCAL lock_timeout=3000; SET LOCAL idle_in_transaction_session_timeout={int((HOLD + 15) * 1000) if write else ms * 2}")

    def rollback(self) -> bool:
        try:
            if self.p.status == self.pq.ConnStatus.OK and self.p.transaction_status != self.pq.TransactionStatus.IDLE:
                self.p.exec_(b"ROLLBACK")
        except Exception:
            pass
        return self.p.status == self.pq.ConnStatus.OK and self.p.transaction_status == self.pq.TransactionStatus.IDLE

    def cancel(self) -> None:
        try:
            self.c.cancel_safe(timeout=4)
        except Exception:
            pass  # the server's own statement_timeout is still there

    def catalog(self, q: str, args: list):  # noqa: ANN201
        """One of this file's own questions, where no name of the database can stand in for a built-in one."""
        self.simple("SAVEPOINT own; SET LOCAL search_path=pg_catalog")
        got = self.rows(self.run(q, args))
        self.simple("ROLLBACK TO own; RELEASE own")
        return got

    @staticmethod
    def arr(xs) -> str:  # noqa: ANN001
        return "{" + ",".join('"' + str(x).replace("\\", "\\\\").replace('"', '\\"') + '"' for x in xs) + "}"

    def known(self, g: db_gate.Gate) -> None:
        """What only this database can say: a name that passed the gate may be a function of its own."""
        ops = g.ops | ({"<>"} if "!=" in g.ops else set())
        got = self.catalog(CHECK, [self.arr(x) for x in (g.calls, g.names, g.attrs, g.types, ops)])
        if got:
            raise Refused(SAID[got[0][0]].format(got[0][1]))

    def shape(self, q: str, args: int = 0) -> list[dict]:
        """The columns of a statement, without running it."""
        self.ok(self.p.prepare(b"", q.encode()))
        d = self.ok(self.p.describe_prepared(b""))
        if d.nfields > MAX_COLS:
            raise Trouble("wide", f"컬럼이 {d.nfields}개입니다. {MAX_COLS}개까지 표시할 수 있으니 필요한 컬럼만 고르세요.")
        cols = [{"name": (d.fname(i) or b"?column?").decode("utf-8", "replace"), "oid": d.ftype(i)} for i in range(d.nfields)]
        if cols:
            types = self.catalog("SELECT format_type(o, m) FROM unnest($1::oid[], $2::int[]) WITH ORDINALITY t(o, m, i) ORDER BY i", [self.arr(c["oid"] for c in cols), self.arr(d.fmod(i) for i in range(d.nfields))])
            for c, t in zip(cols, types):
                c["type"] = t[0]
        return cols

    @staticmethod
    def texts(cols: list[dict]) -> str:
        """Each value as the database writes it, so that nothing is rounded or converted on the way."""
        out = []
        for i, c in enumerate(cols):
            x = f"c{i}"
            out += [f"pg_catalog.encode(pg_catalog.substring({x}, 1, 48), 'hex') AS t{i}, pg_catalog.octet_length({x}) AS n{i}" if c["oid"] == 17
                    else f"{x}::pg_catalog.text AS t{i}" if c["oid"] == 16 else f"CASE WHEN pg_catalog.num_nulls({x}) = 0 THEN pg_catalog.format('%s', {x}) END AS t{i}"]  # fmt: skip
        return ", ".join(out)

    def cells(self, cols: list[dict]) -> tuple[str, int]:
        cell = max(200, min(CELL, 400_000 // max(1, len(cols))))
        out = []
        for i, c in enumerate(cols):
            out += [f"t{i}, n{i}"] if c["oid"] == 17 else [f"pg_catalog.left(t{i}, {cell + 1}), CASE WHEN pg_catalog.octet_length(t{i}) > {cell} THEN pg_catalog.octet_length(t{i}) END"]
        return ", ".join(out), cell

    def row(self, cols: list[dict], w: list, cell: int) -> list:
        out: list = []
        for i, c in enumerate(cols):
            v, n = w[2 * i], w[2 * i + 1]
            out.append(None if v is None else {"v": v, "n": int(n or 0), "bin": True} if c["oid"] == 17 else {"v": v[:cell], "n": int(n)} if n and len(v) > cell else v)
        return out

    def fetch(self, q: str, args: list, cols: list[dict], limit: int, extra: str = "") -> dict:
        """Read rows of ``q`` (one checked statement) through a cursor until a limit is met."""
        names, (cells, cell) = ", ".join(f"c{i}" for i in range(len(cols))), self.cells(cols)
        self.run(f"DECLARE lgs NO SCROLL CURSOR FOR SELECT {cells}{', ' + extra if extra else ''} FROM (SELECT {self.texts(cols)}{', ' + names if extra else ''} FROM (\n{q}\n) AS q({names}) OFFSET 0) AS r", args)
        rows, keys, total, more = [], None, 0, ""
        while not more:
            got = self.rows(self.run(f"FETCH {min(20, limit + 1 - len(rows))} FROM lgs"))
            for w in got:
                if len(rows) == limit:
                    more = "rows"
                    break
                one = self.row(cols, w, cell)
                total += sum(map(size, one))
                if total > TOTAL and rows:
                    more = "size"
                    break
                rows.append(one)
                keys = w[2 * len(cols) :]
            if len(got) < 20:
                break
        return {"cols": [{"name": c["name"], "type": c["type"]} for c in cols], "rows": rows, "more": more, "keys": keys}

    def query(self, text: str) -> dict:
        self.free()
        g = db_gate.pg(text, self.write)
        t0 = time.monotonic()
        keep = False
        with self.limit():
            try:
                self.begin(g.kind == "write")
                self.known(g)
                if g.kind == "write":
                    out = self.change(g)
                    keep = True
                elif g.kind == "explain":
                    r = self.rows(self.run(g.sql))
                    out = {"cols": [{"name": "QUERY PLAN", "type": "text"}], "rows": [[cut(x[0] or "", CELL)] for x in r[:ROWS]], "more": "rows" if len(r) > ROWS else ""}
                else:
                    cols = self.shape(g.sql)
                    if not cols:
                        raise Trouble("query", "컬럼이 없는 쿼리입니다. 볼 컬럼을 적어 주세요.")
                    out = self.fetch(g.sql, [], cols, ROWS)
                    out.pop("keys")
            finally:
                if not keep and not self.rollback() and sys.exc_info()[0] is None:
                    raise Trouble("lost", LOST)
        return {**out, "seconds": round(time.monotonic() - t0, 3)}

    def change(self, g: db_gate.Gate) -> dict:
        cols = self.shape(g.sql)
        if cols:  # RETURNING: the same limits as for a query
            names, (cells, cell) = ", ".join(f"c{i}" for i in range(len(cols))), self.cells(cols)
            r = self.rows(self.run(f"WITH lgs_change({names}) AS (\n{g.sql}\n) SELECT {cells}, (SELECT pg_catalog.count(*) FROM lgs_change) FROM (SELECT {self.texts(cols)} FROM lgs_change LIMIT {ROWS} OFFSET 0) AS r"))
            n, rows, total = int(r[0][-1]) if r else 0, [], 0
            for w in r:
                rows.append(self.row(cols, w, cell))
                total += sum(map(size, rows[-1]))
                if total > TOTAL:
                    break
            got = {"cols": [{"name": c["name"], "type": c["type"]} for c in cols], "rows": rows, "more": "rows" if n > len(rows) else ""}
        else:
            n, got = int(self.run(g.sql).command_tuples or 0), {"cols": [], "rows": [], "more": ""}
        return {**got, "pending": self.hold(kind="postgres", verb=g.verb, table=g.table, n=n, whole=g.whole and n > 0)}

    def apply(self, token: str, sure: str) -> dict:
        p = self.take(token, sure)
        try:
            r = self.p.exec_(b"COMMIT")
            self.ok(r)
        except Trouble as e:
            if e.code == "lost":
                raise Trouble("unknown", UNKNOWN, e.more) from None
            self.rollback()
            raise Trouble("query", f"적용하지 못했습니다. 바뀐 데이터는 없습니다. {e.text}", e.more) from None
        if (r.command_status or b"") != b"COMMIT":  # the server answers ROLLBACK when the transaction had already failed
            raise Trouble("query", "DB가 변경을 취소했습니다. 바뀐 데이터는 없습니다.")
        return {"done": {"verb": p["verb"], "table": p["table"], "n": p["n"]}}

    def undo(self) -> dict:
        had, self.pending = self.pending, None
        clean = self.rollback()
        if had and not clean:
            raise Trouble("lost", LOST)
        return {"undone": bool(had)}

    def alive(self) -> None:
        """The transaction that waits may have been ended by the server."""
        if self.pending and self.p.transaction_status != self.pq.TransactionStatus.INTRANS:
            self.pending = None

    # ---- what the tables look like
    def meta(self, names: list[str]) -> dict:
        self.free()
        with self.limit():
            try:
                self.begin()
                got = self.catalog(FIND.replace("pg_table_is_visible(c.oid)", "true"), [self.arr({n.lower() for n in names})])
                seen = {r[0] for r in self.rows(self.run("SELECT oid FROM pg_catalog.pg_class WHERE pg_catalog.pg_table_is_visible(oid) AND relkind IN ('r','p','v','m','f')"))}
                pick: dict[str, list] = {}
                for r in got:
                    for n in names:
                        if r[2].lower() == n.lower():
                            rank = (r[2] != n, r[0] not in seen, r[1] != "public", r[1])
                            if n not in pick or rank < pick[n][0]:
                                pick[n] = [rank, r]
                out = {n: {"schema": r[1], "name": r[2], "kind": r[3], "rows": int(float(r[4])) if r[4] is not None and float(r[4]) >= 0 else None, "doc": r[5] or "", "cols": [], "pk": []} for n, (_, r) in pick.items()}
                by = {r[0]: n for n, (_, r) in pick.items()}
                keys: dict[str, list] = {}
                for r in self.catalog(COLS, [self.arr(by)]):
                    for n in [n for n, (_, x) in pick.items() if x[0] == r[0]]:
                        out[n]["cols"].append({"name": r[1], "type": r[2], "null": r[3] != "t", "doc": r[4] or ""})
                        if int(r[5]) >= 0:
                            keys.setdefault(n, []).append((int(r[5]), r[1]))
                for n, k in keys.items():
                    out[n]["pk"] = [x for _, x in sorted(k)]
                return {"tables": out}
            finally:
                self.rollback()

    def every(self) -> dict:
        with self.limit():
            try:
                self.begin()
                path = json.loads(self.one("SELECT pg_catalog.array_to_json(pg_catalog.current_schemas(false))")[0])
                n, may = map(int, self.catalog(NUMBER, [])[0])
                got = self.catalog(EVERY, [self.arr(path)])
                cut, got = len(got) > TABLES, got[:TABLES]
                by = {r[0]: {"schema": r[1], "name": r[2], "kind": r[3], "rows": int(float(r[4])) if r[4] is not None and float(r[4]) >= 0 else None, "doc": r[5] or "", "cols": [], "pk": [], "fk": []} for r in got}
                cols = self.catalog(EACH, [self.arr(by)])
                half = cols[FIELDS][0] if len(cols) > FIELDS else None  # the table the limit fell in, and those after it, have no columns here
                keys: dict[str, list] = {}
                for r in cols[:FIELDS]:
                    t = by[r[0]]
                    if r[0] == half:
                        continue
                    if int(r[5]) >= 0:
                        keys.setdefault(r[0], []).append((int(r[5]), r[1]))
                    if len(t["cols"]) < MAX_COLS:
                        t["cols"].append({"name": r[1], "type": r[2], "null": r[3] != "t", "doc": r[4] or ""})
                    else:
                        t["cut"] = True
                for o, k in keys.items():
                    by[o]["pk"] = [x for _, x in sorted(k)]
                if half:
                    for o in list(by)[list(by).index(half):]:
                        by[o]["cut"] = True
                for r in self.catalog(LINKS, [self.arr(by)]):
                    by[r[0]]["fk"].append({"cols": json.loads(r[3]), "schema": r[1], "table": r[2], "to": json.loads(r[4])})
                return {"path": path, "tables": list(by.values()), "total": may, "cut": cut or bool(half), "denied": n - may}
            finally:
                self.rollback()

    def data(self, schema: str, name: str, after: list | None, page: int) -> dict:
        self.free()
        t0 = time.monotonic()
        with self.limit():
            try:
                self.begin()
                found = [r for r in self.catalog(FIND, [self.arr([name.lower()])]) if r[1] == schema and r[2] == name]
                if not found:
                    raise Trouble("query", "이 DB에 없는 테이블입니다.")
                pk = [r[1] for r in sorted((r for r in self.catalog(COLS, [self.arr([found[0][0]])]) if int(r[5]) >= 0), key=lambda r: int(r[5]))]
                I = self.sql.Identifier  # noqa: E741
                q = self.sql.SQL("SELECT * FROM {}").format(I(schema, name))
                args: list = []
                if pk:
                    cols = self.sql.SQL(", ").join(map(I, pk))
                    if after:
                        if len(after) != len(pk) or not all(isinstance(x, str) for x in after):
                            raise Trouble("query", "다음 페이지의 위치를 해석하지 못했습니다.")
                        args = after
                        q += self.sql.SQL(" WHERE ({}) < ({})").format(cols, self.sql.SQL(", ").join(self.sql.SQL(f"${i + 1}") for i in range(len(pk))))
                    q += self.sql.SQL(" ORDER BY ") + self.sql.SQL(", ").join(self.sql.SQL("{} DESC").format(I(x)) for x in pk)
                q += self.sql.SQL(" LIMIT {}").format(self.sql.SQL(str(PAGE + 1)))
                if not pk and page:
                    q += self.sql.SQL(f" OFFSET {int(page) * PAGE}")
                text = q.as_string(self.c)
                shape = self.shape(text)
                at = {c["name"]: i for i, c in enumerate(shape)}
                out = self.fetch(text, args, shape, PAGE, ", ".join(f"pg_catalog.format('%s', c{at[x]})" for x in pk))
                return {**out, "keys": out["keys"] if pk and out["more"] else None, "next": bool(out["more"]), "by": pk, "seconds": round(time.monotonic() - t0, 3)}
            finally:
                self.rollback()

    def close(self) -> None:
        self.pending = None
        self.rollback()
        self.c.close()


# ---------------------------------------------------------------------- MongoDB
class Mongo(Base):
    def connect(self) -> dict:
        import bson
        import pymongo
        from pymongo import errors

        self.bson, self.m, self.err = bson, pymongo, errors
        s = self.spec["conn"]
        kw = dict(serverSelectionTimeoutMS=8000, connectTimeoutMS=8000, retryWrites=False, retryReads=False, appname="LangGraph Swagger", tz_aware=True,
                  datetime_conversion="DATETIME_AUTO", unicode_decode_error_handler="replace", maxPoolSize=4)  # fmt: skip
        for k in ("username", "password", "authSource", "tls"):
            if s.get(k) not in (None, ""):
                kw[k] = s[k]
        try:
            self.c = pymongo.MongoClient(s["uri"], socketTimeoutMS=int(SECONDS * 1000) + 4000, **kw)
            self.wc = pymongo.MongoClient(s["uri"], socketTimeoutMS=int(HOLD * 1000), **kw)  # changes: cut off late rather than half done
            self.db, self.wdb = self.c[s["db"]], self.wc[s["db"]]
            info = self.c.server_info()
            self.db.list_collection_names(maxTimeMS=5000)  # the login is only checked by a command that needs it
        except Exception as e:
            raise self.refused(e) from None
        host, port = (self.c.address or ("", None))[:2]
        return {"version": f"MongoDB {info['version']}", "user": s.get("username") or "", "db": s["db"], "replica": False, "admin": False, "tls": bool(self.c.options.pool_options._ssl_context), "host": host, "port": port}

    def refused(self, e: Exception) -> Trouble:
        t, low, code = str(e), str(e).lower(), getattr(e, "code", None)
        for tail in (" (configured timeouts", ", Timeout:", ", full error:"):  # pymongo repeats the whole topology after these
            t = t.split(tail)[0]
        if code in (18, 13) or "authentication failed" in low or "requires authentication" in low or "auth" in low and "fail" in low:
            return Trouble("login", "로그인이 거부되었습니다. 계정과 비밀번호, 이 DB를 볼 권한이 있는지 확인하세요.", t)
        if "ssl" in low or "certificate" in low or "tls" in low:
            return Trouble("tls", "암호화 연결(TLS)을 맺지 못했습니다. 서버가 TLS를 쓰는지, 인증서 설정이 맞는지 확인하세요.", t)
        if "nodename nor servname" in low or "name or service" in low or "getaddrinfo" in low or "dns" in low or "does not exist" in low:
            return Trouble("host", "주소를 찾지 못했습니다. 주소를 확인하고, 사내 DB라면 VPN에 연결되어 있는지 확인하세요.", t)
        if "refused" in low or "unreachable" in low:
            return Trouble("host", "주소에 접속하지 못했습니다. DB가 실행 중인지, 주소와 포트가 맞는지 확인하세요.", t)
        if isinstance(e, (self.err.NetworkTimeout, self.err.ServerSelectionTimeoutError)) or "timed out" in low:
            return Trouble("timeout", "제한 시간 안에 응답이 없습니다. 주소와 포트, 방화벽이나 VPN을 확인하세요. 서버가 TLS를 요구할 수도 있습니다.", t)
        if isinstance(e, (self.err.ConfigurationError, self.err.InvalidURI, ValueError)):
            return Trouble("host", "접속 주소의 형식을 해석하지 못했습니다.", "")
        return Trouble("other", "연결하지 못했습니다.", t)

    def said(self, e: Exception) -> Trouble:
        late = self.cut_off()
        if isinstance(e, self.err.ExecutionTimeout) or getattr(e, "code", None) == 50 or late and late.code == "time":
            return Trouble("time", f"{SECONDS:.0f}초 안에 끝나지 않아 중지했습니다. 조건이나 limit 으로 범위를 줄여 보세요.")
        if late:
            return late
        if isinstance(e, self.err.ConnectionFailure):
            return Trouble("lost", LOST, str(e))
        if isinstance(e, self.err.OperationFailure):
            return Trouble("query", "이 계정에 권한이 없습니다." if e.code == 13 else "DB가 쿼리를 거부했습니다.", str((e.details or {}).get("errmsg") or e))
        return Trouble("query", "쿼리를 실행하지 못했습니다.", str(e))

    def cancel(self) -> None:
        try:
            self.c.admin.command({"killSessions": [self.session.session_id]})
        except Exception:
            pass  # maxTimeMS is still there

    # ---- values as text that can be pasted back into a query
    def show(self, v: object, deep: bool = False) -> str:
        b = self.bson
        if v is None:
            return "null"
        if isinstance(v, bool):
            return "true" if v else "false"
        if isinstance(v, b.ObjectId):
            return f'ObjectId("{v}")' if deep else str(v)
        if isinstance(v, _dt.datetime):
            t = v.astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + f"{v.microsecond // 1000:03d}Z"
            return f'ISODate("{t}")' if deep else t
        if isinstance(v, b.datetime_ms.DatetimeMS):
            return f"Date({int(v)})"
        if isinstance(v, b.Decimal128):
            return f'NumberDecimal("{v}")' if deep else str(v)
        if isinstance(v, float):
            return {"inf": "Infinity", "-inf": "-Infinity", "nan": "NaN"}.get(repr(v), repr(v))
        if isinstance(v, int):
            return str(int(v))
        if isinstance(v, str):
            return json.dumps(v, ensure_ascii=False) if deep else v
        if isinstance(v, bytes):
            sub = getattr(v, "subtype", 0)
            if sub in (3, 4) and len(v) == 16:
                h = v.hex()
                return f'UUID("{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:]}")'
            return f"(binary {len(v):,} bytes) {v[:48].hex()}{'…' if len(v) > 48 else ''}"
        if isinstance(v, b.Regex):
            return f"/{v.pattern}/"
        if isinstance(v, dict):
            return "{" + ", ".join(f"{json.dumps(str(k), ensure_ascii=False)}: {self.show(x, True)}" for k, x in v.items()) + "}"
        if isinstance(v, (list, tuple)):
            return "[" + ", ".join(self.show(x, True) for x in v) + "]"
        return str(v)

    def kind_of(self, v: object) -> str:
        b = self.bson
        for t, n in ((bool, "bool"), (b.Int64, "long"), (int, "int"), (float, "double"), (str, "string"), (b.ObjectId, "ObjectId"), (_dt.datetime, "date"), (b.datetime_ms.DatetimeMS, "date"),
                     (b.Decimal128, "decimal"), (dict, "object"), (list, "array"), (bytes, "binary"), (b.Regex, "regex")):  # fmt: skip
            if isinstance(v, t):
                return n
        return "null" if v is None else type(v).__name__

    def table(self, docs, limit: int, wide: int = MAX_COLS) -> dict:  # noqa: ANN001
        cols: dict[str, dict] = {}
        rows: list[dict] = []
        total, more = 0, ""
        for d in docs:
            if len(rows) == limit:
                more = "rows"
                break
            row = {}
            for k, v in d.items():
                if k not in cols:
                    if len(cols) >= wide:
                        continue
                    cols[k] = {"name": k, "seen": {}}
                if v is not None:
                    cols[k]["seen"][self.kind_of(v)] = 1
                row[k] = None if v is None else cut(self.show(v), CELL)
                total += size(row[k])
            if total > TOTAL and rows:
                more = "size"
                break
            rows.append(row)
        names = list(cols)
        return {"cols": [{"name": k, "type": " / ".join(list(c["seen"])[:3]) or "null"} for k, c in cols.items()], "rows": [[r.get(k, {"none": 1}) if k in r else {"none": 1} for k in names] for r in rows], "more": more}

    def read(self, op: db_gate.Op, limit: int) -> dict:
        c, ms, a = self.db[op.coll], int(SECONDS * 1000), op.args
        with self.c.start_session() as self.session, self.limit(SECONDS + 1):
            s = self.session
            try:
                if op.method in ("find", "findOne"):
                    n = 1 if op.method == "findOne" else min(op.limit or limit + 1, limit + 1)
                    cur = c.find(a[0] if a else {}, op.project or None, session=s, max_time_ms=ms, skip=op.skip, limit=n, batch_size=min(n, 100))
                    if op.sort:
                        cur = cur.sort([(k, v if not isinstance(v, float) else int(v)) for k, v in op.sort])
                    with cur:
                        return self.table(cur, limit)
                if op.method == "aggregate":
                    with c.aggregate(a[0], session=s, maxTimeMS=ms, batchSize=100) as cur:
                        return self.table(cur, limit)
                if op.method == "countDocuments":
                    return self.table([{"count": c.count_documents(a[0] if a else {}, session=s, maxTimeMS=ms)}], limit)
                got = c.distinct(a[0], a[1] if len(a) > 1 else {}, session=s, maxTimeMS=ms)
                return self.table(({a[0]: x} for x in got), limit)
            except (self.err.PyMongoError, self.bson.errors.BSONError, OverflowError, TypeError, ValueError) as e:
                raise self.said(e) from None

    def query(self, text: str) -> dict:
        self.free()
        op = db_gate.mongo(text, self.write)
        t0 = time.monotonic()
        out = self.change(op) if op.write else self.read(op, ROWS)
        return {**out, "seconds": round(time.monotonic() - t0, 3)}

    def change(self, op: db_gate.Op) -> dict:
        """Nothing runs here: the documents it would touch are counted, and a few are shown."""
        a, m = op.args, op.method
        if m.startswith("insert"):
            docs = a[0] if m == "insertMany" else a
            n, got = len(docs), self.table(docs, 5)
        else:
            n = int(self.read(db_gate.Op("countDocuments", op.coll, [a[0]]), 1)["rows"][0][0])
            got = self.read(db_gate.Op("find", op.coll, [a[0]], limit=5), 5)
        up = len(a) == 3 and bool(a[2].get("upsert"))
        return {**got, "more": "", "pending": self.hold(kind="mongo", verb=m, table=op.coll, n=n, whole=op.whole and n > 0, one=m.endswith("One"), upsert=up, op=op)}

    def apply(self, token: str, sure: str) -> dict:
        p = self.take(token, sure)
        op, c = p["op"], self.wdb[p["op"].coll]
        a, m = op.args, op.method
        o = a[2] if len(a) == 3 else {}
        try:
            if m == "insertOne":
                r, n = c.insert_one(a[0]), 1
            elif m == "insertMany":
                r = c.insert_many(a[0])
                n = len(r.inserted_ids)
            elif m in ("deleteOne", "deleteMany"):
                r = (c.delete_one if m == "deleteOne" else c.delete_many)(a[0])
                n = r.deleted_count if r.acknowledged else None
            else:
                f = {"updateOne": c.update_one, "updateMany": c.update_many, "replaceOne": c.replace_one}[m]
                kw = {"upsert": bool(o.get("upsert"))} | ({"array_filters": o["arrayFilters"]} if o.get("arrayFilters") else {})
                r = f(a[0], a[1], **kw)
                n = r.modified_count if r.acknowledged else None
            if not r.acknowledged:
                raise Trouble("unknown", "서버가 결과를 알려 주지 않는 설정(w=0)이라 적용 여부를 확인하지 못했습니다. 데이터를 직접 확인하세요.")
            return {"done": {"verb": m, "table": op.coll, "n": n, "matched": getattr(r, "matched_count", None), "upserted": bool(getattr(r, "upserted_id", None))}}
        except self.err.BulkWriteError as e:
            n = (e.details or {}).get("nInserted", 0)
            more = "; ".join(str(x.get("errmsg")) for x in (e.details or {}).get("writeErrors", [])[:3])
            raise Trouble("query", f"문서 {n}개를 추가한 뒤 DB가 거부했습니다. 나머지는 추가하지 않았습니다.", more) from None
        except (self.err.WriteError, self.err.WriteConcernError, self.err.ExecutionTimeout, self.err.OperationFailure) as e:
            some = m.endswith("Many")
            unsure = isinstance(e, (self.err.WriteConcernError, self.err.ExecutionTimeout))
            text = "DB가 결과를 확정하지 못했습니다. 적용되었을 수 있으니 데이터를 직접 확인하세요." if unsure else "DB가 변경을 거부했습니다." + (" 거부하기 전의 문서는 이미 바뀌었을 수 있습니다." if some else " 바뀐 문서는 없습니다.")
            raise Trouble("unknown" if unsure else "query", text, str((e.details or {}).get("errmsg") or e)) from None
        except self.err.ServerSelectionTimeoutError as e:
            raise Trouble("lost", "DB에 접속하지 못해 실행하지 않았습니다. 바뀐 데이터는 없습니다.", str(e)) from None
        except self.err.PyMongoError as e:
            raise Trouble("unknown", UNKNOWN, str(e)) from None
        except (self.bson.errors.BSONError, OverflowError, TypeError, ValueError) as e:
            raise Trouble("query", "보낼 수 없는 값이 있어 실행하지 않았습니다. 바뀐 데이터는 없습니다.", str(e)) from None

    def undo(self) -> dict:
        had, self.pending = self.pending, None
        return {"undone": bool(had)}

    def alive(self) -> None:
        return

    def meta(self, names: list[str]) -> dict:
        try:
            have = {c["name"]: c.get("type") for c in self.db.list_collections(maxTimeMS=5000)}
            out = {}
            for n in names:
                if n in have:
                    view = have[n] != "collection"
                    out[n] = {"schema": "", "name": n, "kind": "v" if view else "r", "rows": None if view else self.db[n].estimated_document_count(maxTimeMS=5000), "doc": "", "cols": [], "pk": ["_id"]}
            return {"tables": out}
        except self.err.PyMongoError as e:
            raise self.said(e) from None

    def every(self) -> dict:
        """The collections, the fields their validator names, and the names and types of the top-level fields of the newest documents.
        The server itself turns a document into names and types: no value is sent."""
        SHAPE = {"$project": {"_id": 0, "f": {"$map": {"input": {"$objectToArray": "$$ROOT"}, "as": "x", "in": {"k": "$$x.k", "t": {"$type": "$$x.v"}}}}}}
        NAME = {"objectId": "ObjectId", "binData": "binary"}
        end, late, denied, out = time.monotonic() + SECONDS, 0, 0, []
        try:
            have = sorted((c for c in self.db.list_collections(maxTimeMS=5000) if not c["name"].startswith("system.")), key=lambda c: c["name"])
            total = len(have)
            for c in have[:TABLES]:
                kind, rule = c.get("type") or "collection", ((c.get("options") or {}).get("validator") or {}).get("$jsonSchema") or {}
                t = {"schema": "", "name": c["name"], "kind": "v" if kind == "view" else "r", "rows": None, "doc": str(rule.get("description") or "")[:500], "cols": [], "pk": ["_id"], "fk": []}
                need, cols = rule.get("required") or [], {}
                for k, v in list((rule.get("properties") or {}).items())[:MAX_COLS]:
                    b = v.get("bsonType") or v.get("type") or "" if isinstance(v, dict) else ""
                    cols[k] = {"name": k, "type": " / ".join(NAME.get(x, x) for x in (b if isinstance(b, list) else [b]) if isinstance(x, str)), "null": k not in need, "doc": str(v.get("description") or "")[:500] if isinstance(v, dict) else ""}
                out.append(t)
                if time.monotonic() > end:
                    late, t["late"] = late + 1, True
                else:
                    ms = max(100, int(min(2.0, end - time.monotonic()) * 1000))
                    try:
                        if kind != "view":
                            t["rows"] = self.db[c["name"]].estimated_document_count(maxTimeMS=ms)
                        # newest first by the index of _id; a view or a time series has no such index
                        got = list(self.db[c["name"]].aggregate([*([{"$sort": {"_id": -1}}] if kind == "collection" else []), {"$limit": SAMPLE}, SHAPE], maxTimeMS=ms))
                        seen: dict[str, dict] = {}
                        for d in got:
                            for f in d.get("f") or []:
                                x = seen.setdefault(f["k"], {"n": 0, "t": {}})
                                x["n"] += 1
                                if f["t"] != "null":
                                    x["t"][NAME.get(f["t"], f["t"])] = 1
                        good = honest({k: x["n"] for k, x in seen.items()}, len(got))
                        for k, x in seen.items():
                            if k in cols:
                                cols[k]["type"] = cols[k]["type"] or " / ".join(list(x["t"])[:3])
                            elif k in good and len(cols) < MAX_COLS:
                                cols[k] = {"name": k, "type": " / ".join(list(x["t"])[:3]), "null": True, "doc": ""}
                        t["seen"] = len(got)
                        t["hid"] = len(seen.keys() - cols.keys())
                    except self.err.OperationFailure as e:
                        if e.code == 13:
                            denied += 1
                            out.pop()
                            continue
                        late, t["late"] = late + 1, True
                t["cols"] = list(cols.values())
            return {"path": [], "tables": out, "total": total - denied, "cut": total > TABLES, "denied": denied, "late": late}
        except self.err.PyMongoError as e:
            raise self.said(e) from None

    def data(self, schema: str, name: str, after: list | None, page: int) -> dict:
        self.free()
        t0 = time.monotonic()
        last: list = []

        def docs(cur):  # noqa: ANN001, ANN202
            for d in cur:
                if len(last) < PAGE:
                    last.append(d.get("_id"))
                yield d

        c, ms = self.db[name], int(SECONDS * 1000)
        with self.c.start_session() as self.session, self.limit(SECONDS + 1):
            try:
                from bson import json_util

                cur = c.find({}, session=self.session, max_time_ms=ms, limit=PAGE + 1, batch_size=50).sort("_id", -1)
                if after:  # an upper bound of the index, not a condition: ids of different types keep one order
                    cur = cur.hint([("_id", 1)]).max([("_id", json_util.loads(str(after[0]))["_id"])])
                with cur:
                    out = self.table(docs(cur), PAGE)
                keys = [json_util.dumps({"_id": last[len(out["rows"]) - 1]}, json_options=json_util.CANONICAL_JSON_OPTIONS)] if out["more"] else None
                return {**out, "keys": keys, "next": bool(out["more"]), "by": ["_id"], "seconds": round(time.monotonic() - t0, 3)}
            except (self.err.PyMongoError, ValueError, KeyError, TypeError) as e:
                raise self.said(e) from None

    def close(self) -> None:
        self.pending = None
        for c in (self.c, self.wc):
            c.close()


# ---------------------------------------------------------------------- the process
def main() -> None:
    out, lock = os.fdopen(os.dup(1), "w", encoding="utf-8", newline="\n"), threading.Lock()
    inp = os.fdopen(os.dup(0), "r", encoding="utf-8")
    null = os.open(os.devnull, os.O_RDWR)
    for fd in (0, 1, 2):  # a driver's words go nowhere
        os.dup2(null, fd)
    spec = json.loads(inp.readline())
    if spec.get("drivers"):
        sys.path.insert(0, spec["drivers"])
    secret = [x for x in spec.pop("secrets", []) if x]
    todo: queue.Queue = queue.Queue()
    db: Base = (Mongo if spec["kind"] == "mongo" else Pg)(spec)

    def mask(t: str) -> str:
        for x in secret:
            t = t.replace(x, "***")
        return t[:1500]

    def answer(i: object, got: dict) -> None:
        with lock:
            out.write(json.dumps({"id": i, **got}) + "\n")
            out.flush()

    def listen() -> None:
        for line in inp:
            q = json.loads(line)
            if q["op"] == "stop":
                db.stop()
            elif q["op"] == "schema":
                threading.Thread(target=read, args=(q,), daemon=True).start()
            else:
                todo.put(q)
        # the app is gone, or wants this over: a statement that still runs is cancelled, the rest is never committed
        db.stop("bye")
        threading.Timer(3, os._exit, [0]).start()
        todo.put(None)

    def read(q: dict) -> None:
        """The structure, beside whatever else this connection does."""
        try:
            got = db.schema()
            if got is None:
                todo.put({**q, "op": "schema here"})  # in its turn
            else:
                answer(q["id"], got)
        except Trouble as e:
            answer(q["id"], {"error": e.text, "code": e.code})
        except Exception as e:
            answer(q["id"], {"error": f"예상하지 못한 오류로 읽지 못했습니다 ({type(e).__name__}).", "code": "other"})

    threading.Thread(target=listen, daemon=True).start()

    def act(q: dict) -> dict:
        op = q["op"]
        if op == "connect":
            return db.connect()
        if op == "write":
            db.write = False
            db.undo()
            db.write = q.get("on") is True
            return {}
        if op == "query":
            return db.query(str(q["text"]))
        if op == "apply":
            return db.apply(q["token"], str(q.get("sure") or ""))
        if op == "undo":
            return db.undo()
        if op == "meta":
            return db.meta([str(x) for x in q["names"]])
        if op == "schema here":
            return db.schema(True) or {}
        if op == "data":
            return db.data(str(q["schema"]), str(q["name"]), q.get("after"), int(q.get("page") or 0))
        return {}  # "state"

    while True:
        wait = max(0.05, db.pending["until"] - time.monotonic()) if db.pending else None
        try:
            q = todo.get(timeout=wait)
        except queue.Empty:
            if db.pending and time.monotonic() >= db.pending["until"]:
                try:
                    db.undo()
                except Trouble:
                    pass
            continue
        if q is None:
            break
        if db.pending and time.monotonic() >= db.pending["until"]:
            try:
                db.undo()
            except Trouble:
                pass
        db.alive()
        try:
            got = act(q)
        except Refused as e:
            got = {"error": str(e), "code": "refused", "offer": e.offer}
        except Trouble as e:
            got = {"error": e.text, "code": e.code, "more": mask(e.more)}
        except Exception as e:  # a driver's surprise: its kind, never its text
            got = {"error": f"예상하지 못한 오류로 실행하지 못했습니다 ({type(e).__name__}).", "code": "other"}
        got = {**got, "wait": db.view(), "write": db.write}
        answer(q["id"], got)
    try:
        db.close()
    except Exception:
        pass
    os._exit(0)


if __name__ == "__main__":
    main()
