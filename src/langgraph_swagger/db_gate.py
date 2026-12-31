# ruff: noqa: E501
"""Which queries may run on a connected database: PostgreSQL text and shell-like MongoDB calls.

This is the first of two layers; ``db_worker`` adds the database's own (a read-only transaction, limits, rollback). A
read-only transaction alone does not stop an administrator's COPY ... TO PROGRAM, pg_terminate_backend or pg_read_file,
and MongoDB has no read-only session at all. So only what is understood passes, and the rest is refused:

* PostgreSQL text is cut into tokens by PostgreSQL's own rules here. Comments, escape strings and dollar quotes are
  written out plainly, and *that* text is what sqlglot reads and what the server gets: the two cannot disagree about it.
* a name in front of ``(`` is a call. It must be on the list of known built-in functions, or stand in one of the few
  places where a name and ``(`` are something else (``numeric(10, 2)``, ``WITH a (x) AS``, ``t (a, b)``).
* what only the database can answer goes back with the result (``Gate.calls`` and so on): a function of its own that has
  the name of a known one. The worker asks before it runs anything.
* MongoDB calls are read by a small parser, never evaluated; aggregation stages are an allow list at every depth.
"""

from __future__ import annotations

import datetime as _dt
import re
from dataclasses import dataclass, field
from typing import Any

MAX_QUERY = 50_000


class Refused(Exception):
    """Why a query does not run, for the person. ``offer``: it would be allowed with data changes switched on."""

    def __init__(self, text: str, offer: bool = False) -> None:
        super().__init__(text)
        self.offer = offer


# ---------------------------------------------------------------------- PostgreSQL: the words
def _words(s: str) -> frozenset[str]:
    return frozenset(s.split())


# pg_get_keywords(): R can name neither a column nor a function, C is syntax of its own when "(" follows,
# T may be a function name, U may be any name
KW_R = _words("""all analyse analyze and any array as asc asymmetric both case cast check collate column constraint create current_catalog current_date
 current_role current_time current_timestamp current_user default deferrable desc distinct do else end except false fetch for foreign from grant group having
 in initially intersect into lateral leading limit localtime localtimestamp not null offset on only or order placing primary references returning select
 session_user some symmetric system_user table then to trailing true union unique user using variadic when where window with""")
KW_C = _words("""between bigint bit boolean char character coalesce dec decimal exists extract float greatest grouping inout int integer interval
 json_array json_arrayagg json_object json_objectagg least national nchar none normalize nullif numeric out overlay position precision real row setof smallint
 substring time timestamp trim values varchar xmlattributes xmlconcat xmlelement xmlexists xmlforest xmlparse xmlpi xmlroot xmlserialize""")
KW_T = _words("""authorization binary collation concurrently cross current_schema freeze full ilike inner is isnull join left like natural notnull outer
 overlaps right similar tablesample verbose""")
KW_U = _words("""abort absent absolute access action add admin after aggregate also alter always asensitive assertion assignment at atomic attach attribute
 backward before begin breadth by cache call called cascade cascaded catalog chain characteristics checkpoint class close cluster columns comment comments
 commit committed compression configuration conflict connection constraints content continue conversion copy cost csv cube current cursor cycle data database
 day deallocate declare defaults deferred definer delete delimiter delimiters depends depth detach dictionary disable discard document domain double drop each
 enable encoding encrypted enum escape event exclude excluding exclusive execute explain expression extension external family filter finalize first following
 force format forward function functions generated global granted groups handler header hold hour identity if immediate immutable implicit import include
 including increment indent index indexes inherit inherits inline input insensitive insert instead invoker isolation json key keys label language large last
 leakproof level listen load local location lock locked logged mapping match matched materialized maxvalue merge method minute minvalue mode month move name
 names new next nfc nfd nfkc nfkd no normalized nothing notify nowait nulls object of off oids old operator option options ordinality others over overriding
 owned owner parallel parameter parser partial partition passing password plans policy preceding prepare prepared preserve prior privileges procedural
 procedure procedures program publication quote range read reassign recheck recursive ref referencing refresh reindex relative release rename repeatable
 replace replica reset restart restrict return returns revoke role rollback rollup routine routines rows rule savepoint scalar schema schemas scroll search
 second security sequence sequences serializable server session set sets share show simple skip snapshot sql stable standalone start statement statistics stdin
 stdout storage stored strict strip subscription support sysid system tables tablespace temp template temporary text ties transaction transform trigger
 truncate trusted type types uescape unbounded uncommitted unencrypted unknown unlisten unlogged until update vacuum valid validate validator value varying
 version view views volatile whitespace within without work wrapper write xml year yes zone conditional empty error keep merge_action nested path period
 plan quotes source string target unconditional virtual lsn wait""")
KEYWORDS = KW_R | KW_C | KW_T | KW_U | {"treat", "xmlnamespaces", "xmltable", "json_table", "json_exists", "json_query", "json_scalar", "json_serialize", "json_value"}

# words of the grammar that "(" may follow. Not reserved, so a database can have a function of that name: the worker asks
SYNTAX = _words("by filter over sets set key conflict materialized zone like ilike is join cross overlaps cube rollup insert left right within escape binary similar")

# Built-in functions that only compute or describe. Not here, on purpose: anything that writes, sleeps, signals, locks, reads
# files, or runs SQL it is handed as text (query_to_xml, ts_stat, ts_rewrite), and what builds rows of a named type.
SAFE = _words("""
 abs cbrt ceil ceiling degrees div erf erfc exp factorial floor gcd lcm ln log log10 min_scale mod pi power pow radians round scale sign sqrt trim_scale trunc
 width_bucket random random_normal acos acosd asin asind atan atand atan2 atan2d cos cosd cot cotd sin sind tan tand sinh cosh tanh asinh acosh atanh
 ascii btrim bit_length bit_count char_length character_length chr concat concat_ws convert convert_from convert_to decode encode format get_bit get_byte initcap
 length lower lpad ltrim md5 octet_length overlay position quote_ident quote_literal quote_nullable regexp_count regexp_instr regexp_like regexp_match
 regexp_matches regexp_replace regexp_split_to_array regexp_split_to_table regexp_substr repeat replace reverse rpad rtrim set_bit set_byte sha224 sha256 sha384
 sha512 split_part starts_with string_to_array string_to_table strpos substr substring to_ascii to_hex to_bin to_oct translate trim unistr upper normalize casefold crc32 crc32c
 to_char to_date to_number to_timestamp age clock_timestamp date_add date_bin date_part date_subtract date_trunc extract isfinite justify_days justify_hours
 justify_interval make_date make_interval make_time make_timestamp make_timestamptz now statement_timestamp timeofday transaction_timestamp timezone overlaps
 date time timetz timestamp timestamptz interval text varchar bpchar int2 int4 int8 float4 float8 numeric bool bytea json jsonb uuid name
 coalesce greatest least nullif num_nonnulls num_nulls
 count sum avg min max array_agg string_agg bool_and bool_or every bit_and bit_or bit_xor any_value json_agg jsonb_agg json_object_agg jsonb_object_agg
 json_agg_strict jsonb_agg_strict json_object_agg_strict jsonb_object_agg_strict json_object_agg_unique jsonb_object_agg_unique range_agg range_intersect_agg xmlagg
 corr covar_pop covar_samp regr_avgx regr_avgy regr_count regr_intercept regr_r2 regr_slope regr_sxx regr_sxy regr_syy stddev stddev_pop stddev_samp variance
 var_pop var_samp mode percentile_cont percentile_disc rank dense_rank percent_rank cume_dist row_number ntile lag lead first_value last_value nth_value grouping
 generate_series generate_subscripts unnest array_append array_cat array_dims array_fill array_length array_lower array_ndims array_position array_positions
 array_prepend array_remove array_replace array_reverse array_sample array_shuffle array_sort array_to_string array_upper cardinality trim_array
 to_json to_jsonb array_to_json row_to_json json_array json_object json_build_array json_build_object jsonb_build_array jsonb_build_object jsonb_object
 json_array_elements jsonb_array_elements json_array_elements_text jsonb_array_elements_text json_array_length jsonb_array_length json_each jsonb_each json_each_text
 jsonb_each_text json_extract_path jsonb_extract_path json_extract_path_text jsonb_extract_path_text json_object_keys jsonb_object_keys json_strip_nulls
 jsonb_strip_nulls jsonb_set jsonb_set_lax jsonb_insert jsonb_pretty json_typeof jsonb_typeof jsonb_path_exists jsonb_path_match jsonb_path_query
 jsonb_path_query_array jsonb_path_query_first jsonb_path_exists_tz jsonb_path_match_tz jsonb_path_query_tz jsonb_path_query_array_tz jsonb_path_query_first_tz
 jsonb_contains jsonb_contained jsonb_exists jsonb_exists_any jsonb_exists_all json_exists json_query json_value json_scalar json_serialize
 gen_random_uuid uuid_extract_timestamp uuid_extract_version uuidv4 uuidv7
 isempty lower_inc lower_inf upper_inc upper_inf range_merge multirange int4range int8range numrange tsrange tstzrange daterange int4multirange int8multirange
 nummultirange tsmultirange tstzmultirange datemultirange
 array_to_tsvector get_current_ts_config numnode plainto_tsquery phraseto_tsquery websearch_to_tsquery querytree setweight strip to_tsquery to_tsvector json_to_tsvector
 jsonb_to_tsvector ts_delete ts_filter ts_headline ts_rank ts_rank_cd tsquery_phrase tsvector_to_array ts_lexize
 abbrev broadcast family host hostmask inet_merge inet_same_family masklen netmask network set_masklen macaddr8_set7bit
 area center diagonal diameter height isclosed isopen npoints path pclose popen point polygon box circle line lseg slope bound_box radius width
 xpath xpath_exists xml_is_well_formed xmlcomment xmlconcat xmlelement xmlforest xmlexists xmlparse xmlpi xmlroot xmlserialize xmlattributes
 enum_first enum_last enum_range pg_typeof pg_column_size pg_column_compression pg_size_pretty pg_size_bytes pg_relation_size pg_table_size pg_indexes_size
 pg_total_relation_size pg_database_size pg_tablespace_size pg_get_viewdef pg_get_indexdef pg_get_constraintdef pg_get_functiondef pg_get_expr pg_get_triggerdef
 pg_get_userbyid pg_get_partkeydef pg_get_serial_sequence pg_get_keywords obj_description col_description shobj_description format_type to_regclass to_regtype
 to_regproc to_regnamespace to_regrole pg_table_is_visible pg_type_is_visible has_table_privilege has_column_privilege has_schema_privilege
 has_database_privilege has_any_column_privilege pg_has_role version current_setting current_database current_schema current_schemas pg_backend_pid
 pg_is_in_recovery pg_postmaster_start_time pg_encoding_to_char inet_server_addr inet_server_port inet_client_addr txid_current_if_assigned pg_partition_tree
 pg_partition_root pg_partition_ancestors
 """)
# functions of common extensions; good only while every function of that name in the database came with an extension
SAFE |= _words("""similarity word_similarity strict_word_similarity show_trgm unaccent levenshtein levenshtein_less_equal soundex difference metaphone dmetaphone
 cosine_distance l2_distance l1_distance inner_product vector_dims vector_norm l2_normalize subvector binary_quantize hamming_distance jaccard_distance
 halfvec vector sparsevec hstore akeys avals skeys svals st_x st_y st_z st_astext st_asgeojson st_asewkt st_srid st_transform st_setsrid st_makepoint st_point
 st_geomfromtext st_geogfromtext st_distance st_distancesphere st_dwithin st_within st_contains st_covers st_coveredby st_intersects st_intersection st_union
 st_area st_length st_centroid st_buffer st_envelope st_isvalid st_geometrytype""")

OPS = "+-*/<>=~!@#%^&|`?"
DML = {"insert": "INSERT", "update": "UPDATE", "delete": "DELETE", "merge": "MERGE"}


@dataclass
class Tok:
    k: str  # word, quoted, str, num, op, or the character itself
    v: str
    a: int
    b: int


@dataclass
class Gate:
    kind: str  # read, explain, write
    sql: str  # what runs: the same text the checks saw
    verb: str = "SELECT"
    table: str = ""  # write: its target, as written
    whole: bool = False  # write: UPDATE or DELETE without a condition
    returning: bool = False
    calls: set[str] = field(default_factory=set)  # must be built in, or an extension's
    names: set[str] = field(default_factory=set)  # must not be a function at all
    attrs: set[str] = field(default_factory=set)  # x.name: a column, unless a function takes a row of x
    types: set[str] = field(default_factory=set)  # must not check values with code of the database
    ops: set[str] = field(default_factory=set)


def _low(s: str) -> str:  # as PostgreSQL does it: ASCII only
    return "".join(chr(ord(c) + 32) if "A" <= c <= "Z" else c for c in s)


def _at(sql: str, i: int) -> str:
    return f"{sql.count(chr(10), 0, i) + 1}번째 줄"


def _is_name(c: str) -> bool:
    return c == "_" or c.isascii() and c.isalpha() or not c.isascii() and c.isalpha()


def lex(sql: str) -> tuple[list[Tok], str]:
    """PostgreSQL's tokens (scan.l, standard_conforming_strings on), and the text written out plainly."""
    toks: list[Tok] = []
    out: list[str] = []
    n, i, pos = len(sql), 0, 0

    def put(k: str, v: str, text: str) -> None:
        nonlocal pos
        out.append(text)
        toks.append(Tok(k, v, pos, pos + len(text)))
        pos += len(text)

    def blank(text: str) -> None:
        nonlocal pos
        out.append(re.sub(r"[^\n]", " ", text))
        pos += len(text)

    while i < n:
        c, two = sql[i], sql[i : i + 2]
        if c in " \t\r\n\f\v":
            blank(c)
            i += 1
            continue
        if two == "--":
            j = min((x for x in (sql.find("\n", i), sql.find("\r", i)) if x >= 0), default=n)
            blank(sql[i:j])
            i = j
            continue
        if two == "/*":
            depth, j = 1, i + 2
            while depth and j < n:
                if sql[j : j + 2] == "/*":
                    depth, j = depth + 1, j + 2
                elif sql[j : j + 2] == "*/":
                    depth, j = depth - 1, j + 2
                else:
                    j += 1
            if depth:
                raise Refused(f"{_at(sql, i)}의 주석(/*)이 닫히지 않았습니다.")
            blank(sql[i:j])
            i = j
            continue
        m = re.match(r"[eE]?'", sql[i:])
        if m:
            esc, j, got = len(m[0]) == 2, i + len(m[0]), []
            while True:
                if j >= n:
                    raise Refused(f"{_at(sql, i)}의 작은따옴표가 닫히지 않았습니다.")
                if sql[j] == "'":
                    if sql[j + 1 : j + 2] != "'":
                        break
                    got.append("'")
                    j += 2
                elif esc and sql[j] == "\\":
                    x, j = _escape(sql, j)
                    got.append(x)
                else:
                    got.append(sql[j])
                    j += 1
            if toks and toks[-1].k == "str":  # 'a' <line break> 'b' is one string, and an E before the first counts for both
                raise Refused(f"{_at(sql, i)}: 문자열 두 개가 이어져 있습니다. 하나로 합쳐 주세요.")
            v = "".join(got)
            put("str", v, "'" + v.replace("'", "''") + "'")
            i = j + 1
            continue
        if re.match(r"[uU]&['\"]", sql[i:]):
            raise Refused('U&"..." 처럼 코드 번호로 쓴 글자는 지원하지 않습니다. 글자를 그대로 적어 주세요.')
        m = re.match(r"([bBxX])'([0-9a-fA-F]*)'", sql[i:])
        if m:
            put("bits", m[2], m[0])
            i += len(m[0])
            continue
        if re.match(r"[nN]'", sql[i:]):
            raise Refused("N'...' 형식의 문자열은 지원하지 않습니다.")
        if c == '"':
            m = re.match(r'"((?:[^"]|"")+)"', sql[i:])
            if not m:
                raise Refused(f"{_at(sql, i)}의 큰따옴표가 닫히지 않았습니다.")
            if "\0" in m[1]:
                raise Refused("쓸 수 없는 글자가 있습니다.")
            put("quoted", m[1].replace('""', '"'), m[0])
            i += len(m[0])
            continue
        if c == "$":
            m = re.match(r"\$((?:[^\W\d]|_)\w*)?\$", sql[i:])
            if not m:
                raise Refused("$1 같은 변수 자리에는 실제 값을 넣어 주세요.")
            j = sql.find(m[0], i + len(m[0]))
            if j < 0:
                raise Refused(f"{_at(sql, i)}의 {m[0]} 가 닫히지 않았습니다.")
            v = sql[i + len(m[0]) : j]
            put("str", v, "'" + v.replace("'", "''") + "'")
            i = j + len(m[0])
            continue
        m = re.match(r"0[xXoObB][0-9a-fA-F_]+|(?:\d[\d_]*(?:\.(?!\.)[\d_]*)?|\.\d[\d_]*)(?:[eE][+-]?\d+)?", sql[i:], re.A)
        if m:
            i += len(m[0])
            if i < n and (_is_name(sql[i]) or sql[i] == "$"):
                raise Refused(f"{_at(sql, i)}: 숫자 뒤에 글자가 붙어 있습니다.")
            put("num", m[0], m[0])
            continue
        if _is_name(c):
            j = i + 1
            while j < n and (_is_name(sql[j]) or sql[j].isascii() and sql[j].isdigit() or sql[j] == "$" or not sql[j].isascii() and sql[j].isalnum()):
                j += 1
            v = _low(sql[i:j])
            put("word" if v.isascii() else "quoted", v, sql[i:j] if v.isascii() else f'"{v}"')
            i = j
            continue
        if two in ("::", ":="):
            put(two, two, two)
            i += 2
            continue
        if c in "()[],;.:":
            put(c, c, c)
            i += 1
            continue
        if c in OPS:
            j = i
            while j < n and sql[j] in OPS and sql[j : j + 2] not in ("--", "/*"):
                j += 1
            v = sql[i:j]
            while len(v) > 1 and v[-1] in "+-" and not set(v) & set("~!@#%^&|`?"):
                v = v[:-1]
            put("op", v, v)
            i += len(v)
            continue
        raise Refused(f"{_at(sql, i)}에 쓸 수 없는 글자가 있습니다: {c!r}")
    return toks, "".join(out)


def _escape(s: str, j: int) -> tuple[str, int]:
    """One backslash escape of E'...'."""
    m = re.compile(r"\\(?:([0-7]{1,3})|x([0-9a-fA-F]{1,2})|u([0-9a-fA-F]{4})|U([0-9a-fA-F]{8})|(.))", re.S).match(s, j)
    if not m:
        raise Refused("작은따옴표가 닫히지 않았습니다.")
    if m[5] is not None:
        if m[5] in "uUx":
            raise Refused("문자열의 \\ 표기를 해석하지 못했습니다.")
        return {"b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v"}.get(m[5], m[5]), m.end()
    code = int(m[1], 8) & 255 if m[1] else int(m[2] or m[3] or m[4], 16)
    if not code or code > 0x10FFFF or 0xD800 <= code < 0xE000 or (m[1] or m[2]) and code > 127:
        raise Refused("문자열의 \\ 표기를 해석하지 못했습니다. 글자를 그대로 적어 주세요.")
    return chr(code), m.end()


class _Pg:
    def __init__(self, sql: str, write: bool) -> None:
        self.write = write
        self.t, self.text = lex(sql)
        while self.t and self.t[-1].k == ";":
            self.text = self.text[: self.t.pop().a]
        if not self.t:
            raise Refused("실행할 쿼리를 입력하세요.")
        if any(x.k == ";" for x in self.t):
            raise Refused("한 번에 한 문장만 실행할 수 있습니다. 문장 사이의 ; 를 지우고 하나씩 실행하세요.")
        self.g = Gate("read", self.text.rstrip())
        self.close: dict[int, int] = {}
        self.open: dict[int, int] = {}
        st: list[int] = []
        for i, x in enumerate(self.t):
            if x.k in "([":
                st.append(i)
            elif x.k in (")", "]"):
                if not st or self.t[st[-1]].k != {")": "(", "]": "["}[x.k]:
                    raise Refused("괄호의 짝이 맞지 않습니다.")
                self.close[st[-1]], self.open[i] = i, st[-1]
                st.pop()
        if st:
            raise Refused("괄호의 짝이 맞지 않습니다.")

    def w(self, i: int) -> str:
        """The bare word at i, else ""."""
        return self.t[i].v if 0 <= i < len(self.t) and self.t[i].k == "word" else ""

    def k(self, i: int) -> str:
        return self.t[i].k if 0 <= i < len(self.t) else ""

    def ident(self, i: int) -> bool:
        return self.k(i) == "quoted" or self.k(i) == "word" and self.t[i].v not in KEYWORDS

    def names_only(self, i: int) -> bool:
        """( a, b, c )"""
        inner = self.t[i + 1 : self.close[i]]
        return len(inner) % 2 == 1 and all(x.k in ("word", "quoted") if j % 2 == 0 else x.k == "," for j, x in enumerate(inner))

    def head(self, i: int) -> int:
        """Where the dotted name that ends at i starts."""
        while self.k(i - 1) == "." and self.k(i - 2) in ("word", "quoted"):
            i -= 2
        return i

    def call(self, i: int) -> None:
        """The name at i is followed by "("."""
        x, a = self.t[i], self.head(i)
        bare, prev = x.k == "word" and a == i, a - 1
        if self.k(prev) == "::" or self.w(prev) == "as":
            return  # numeric(10, 2), or AS t(a, b)
        if bare and x.v in ("operator", "treat"):
            raise Refused(f"{x.v.upper()}(...) 는 확인할 수 없는 함수를 부를 수 있어 막혀 있습니다.")
        if bare and (x.v in KW_R or x.v in KW_C):
            return
        if bare and x.v == "varying" and self.w(i - 1) in ("bit", "char", "character"):
            return
        if bare and x.v in ("system", "bernoulli") and self.w(prev) == "tablesample":
            return
        if x.v in SAFE or bare and x.v in SYNTAX:
            self.g.calls.add(x.v)
            return
        end = self.close[i + 1]
        if self.names_only(i + 1):
            if self.write and self.w(prev) == "into":
                return  # INSERT INTO t (a, b)
            j = end + 1
            if a == i and self.w(j) == "as":  # WITH t (a, b) AS [NOT] [MATERIALIZED] (SELECT
                j += 1
                while self.w(j) in ("not", "materialized"):
                    j += 1
                if self.k(j) == "(" and (self.w(j + 1) in ("select", "with", "values", "table") or self.k(j + 1) == "("):
                    self.g.names.add(x.v)
                    return
            after = self.ident(prev) or self.k(prev) == ")" and self.w(self.open[prev] - 1) != "on"
            if a == i and after:  # FROM something t (a, b)
                self.g.names.add(x.v)
                return
        name = ".".join(self.t[j].v for j in range(a, i + 1, 2))
        raise Refused(f"{name}() 함수는 데이터를 읽기만 하는지 확인되지 않아 막혀 있습니다.")

    def scan(self) -> None:
        t, g = self.t, self.g
        for i, x in enumerate(t):
            if x.k == "op":
                g.ops.add(x.v)
            elif x.k == ":" and not any(self.t[j].k == "[" and j < i < e for j, e in self.close.items()):
                raise Refused(":id 같은 변수 자리에는 실제 값을 넣어 주세요.")
            if x.k not in ("word", "quoted"):
                continue
            nxt = self.k(i + 1)
            if nxt == "(":
                self.call(i)
            if self.k(i - 1) == ".":
                g.attrs.add(x.v)
            if nxt == "str" and (x.k == "quoted" or x.v not in KEYWORDS):
                g.types.add(x.v)  # mytype '...'
            if x.k == "word":
                if x.v == "into" and self.w(i - 1) not in (("insert", "merge") if self.write else ()):
                    if self.w(i - 1) in ("insert", "merge"):
                        raise Refused("데이터를 바꾸는 명령은 막혀 있습니다. 조회 쿼리만 실행할 수 있습니다.", True)
                    raise Refused("SELECT INTO 는 새 테이블을 만드는 명령이라 막혀 있습니다.")
                if x.v == "for" and self.w(i + 1) in ("update", "share", "no", "key"):
                    raise Refused(f"FOR {self.w(i + 1).upper()} 는 행을 잠그는 명령이라 막혀 있습니다.")
                if x.v == "as" and self._in_cast(i):
                    self.type_at(i + 1)
        for i, x in enumerate(t):
            if x.k == "::":
                self.type_at(i + 1)

    def _in_cast(self, i: int) -> bool:
        """This AS belongs to CAST( ... AS type)."""
        best = max((a for a, b in self.close.items() if a < i < b), default=-1)
        return best > 0 and self.w(best - 1) in ("cast", "xmlserialize")

    def type_at(self, i: int) -> None:
        if self.w(i) == "setof":
            i += 1
        while self.k(i + 1) == "." and self.k(i + 2) in ("word", "quoted"):
            i += 2
        if self.k(i) in ("word", "quoted"):
            self.g.types.add(self.t[i].v)

    def explain(self) -> None:
        """EXPLAIN [VERBOSE] or EXPLAIN (options), never ANALYZE; what follows is read as a query of its own."""
        i = 1
        if self.w(i) in ("analyze", "analyse"):
            raise Refused("EXPLAIN ANALYZE 는 쿼리를 실제로 실행해서 막혀 있습니다. ANALYZE 를 빼고 실행하세요.")
        if self.k(i) == "(" and self.w(i + 1) not in ("select", "with", "values"):
            for x in self.t[i + 1 : self.close[i]]:
                if x.v in ("analyze", "analyse"):
                    raise Refused("EXPLAIN ANALYZE 는 쿼리를 실제로 실행해서 막혀 있습니다. ANALYZE 를 빼고 실행하세요.")
                if x.k != "," and (x.k != "word" or x.v not in _words("verbose costs settings summary format generic_plan on off true false text json yaml xml")):
                    raise Refused("EXPLAIN 의 옵션을 해석하지 못했습니다.")
            i = self.close[i] + 1
        elif self.w(i) == "verbose":
            i += 1
        if i >= len(self.t) or self.w(i) in ("analyze", "analyse", "explain"):
            raise Refused("EXPLAIN 뒤의 쿼리를 해석하지 못했습니다.")
        try:
            inner = pg(self.text[self.t[i].a :])
        except Refused as e:
            raise Refused("EXPLAIN 은 조회 쿼리에만 쓸 수 있습니다." if e.offer else str(e)) from None
        inner.kind, inner.verb, inner.sql = "explain", "EXPLAIN", self.g.sql
        self.g = inner

    def tree(self) -> None:
        from langgraph_swagger.dbmap import _sqlglot

        lib = _sqlglot()
        if not lib:
            raise Refused("쿼리를 확인하는 부품(sqlglot)을 불러오지 못했습니다. 앱을 다시 설치해 주세요.")
        sg, exp = lib
        try:
            got = [x for x in sg.parse(self.g.sql, read="postgres") if x is not None]
        except RecursionError:
            raise Refused("쿼리가 너무 깊게 겹쳐 있어 확인하지 못했습니다.") from None
        except Exception as e:
            at = (getattr(e, "errors", None) or [{}])[0].get("line")
            raise Refused(f"쿼리를 해석하지 못해 실행하지 않았습니다.{f' {at}번째 줄을 확인하세요.' if at else ''}") from None
        if len(got) != 1:
            raise Refused("한 번에 한 문장만 실행할 수 있습니다.")
        x = got[0]
        first = self.w(0)
        dml = (exp.Insert, exp.Update, exp.Delete, exp.Merge)
        found = [n for n in x.find_all(*dml) if not (isinstance(n, dml[:3]) and n.find_ancestor(exp.Merge))]  # WHEN ... THEN UPDATE is part of its MERGE
        if isinstance(x, dml) or found:
            if not self.write:
                raise Refused("데이터를 바꾸는 명령은 막혀 있습니다. 조회 쿼리만 실행할 수 있습니다.", True)
            if not isinstance(x, dml) or len(found) != 1:
                raise Refused("데이터를 바꾸는 명령은 한 문장에 하나만 쓸 수 있습니다. 나누어 실행하세요.")
        elif not isinstance(x, (exp.Select, exp.SetOperation, exp.Values, exp.Subquery)):
            raise Refused(f"{(first or '이').upper()} 명령은 막혀 있습니다. 조회(SELECT){'와 INSERT, UPDATE, DELETE, MERGE' if self.write else ' 쿼리'}만 실행할 수 있습니다.")
        if x.find(exp.Command, exp.Into, exp.Lock, exp.Copy, exp.Create, exp.Drop, exp.Set) is not None:
            raise Refused("조회가 아닌 부분이 있어 실행하지 않았습니다.")
        if not isinstance(x, dml):
            if first not in ("select", "with", "values", "table") and self.k(0) != "(":
                raise Refused(f"{first.upper() or '이'} 명령은 막혀 있습니다.")
            return
        self.g.kind, self.g.verb = "write", type(x).__name__.upper()
        # the verb that is really written, outside every parenthesis
        depth, verb = 0, ""
        for y in self.t:
            depth += (y.k == "(") - (y.k == ")")
            if not depth and y.k == "word" and y.v in DML and not verb:
                verb = DML[y.v]
        if verb != self.g.verb or first not in (*DML, "with"):
            raise Refused("데이터를 바꾸는 부분을 해석하지 못해 실행하지 않았습니다.")
        tab = x.this.find(exp.Table) if x.this is not None else None
        if tab is None or not tab.name:
            raise Refused("어느 테이블을 바꾸는지 해석하지 못해 실행하지 않았습니다.")
        self.g.table = (tab.db + "." if tab.db else "") + tab.name
        self.g.returning = any(y.v == "returning" for y in self.t if y.k == "word")
        if self.g.verb in ("UPDATE", "DELETE"):
            wh = x.args.get("where")
            self.g.whole = wh is None or wh.find(exp.Column) is None  # WHERE true is no condition either


def pg(sql: str, write: bool = False) -> Gate:
    """The checked form of one PostgreSQL statement, or Refused."""
    if len(sql) > MAX_QUERY:
        raise Refused(f"쿼리가 너무 깁니다. {MAX_QUERY:,}자까지 실행할 수 있습니다.")
    if "\0" in sql:
        raise Refused("쓸 수 없는 글자가 있습니다.")
    p = _Pg(sql, write)
    if p.w(0) == "explain":
        p.explain()
        return p.g
    first = p.w(0)
    if first in ("begin", "commit", "rollback", "end", "start", "savepoint", "set", "reset", "do", "call", "copy", "create", "alter", "drop", "truncate", "grant", "revoke",
                 "vacuum", "analyze", "lock", "listen", "notify", "execute", "prepare", "declare", "fetch", "cluster", "reindex", "refresh", "comment", "load", "import", "security", "show"):  # fmt: skip
        why = {"create": "구조를 바꾸는", "alter": "구조를 바꾸는", "drop": "구조를 바꾸는", "truncate": "테이블을 통째로 비우는", "grant": "권한을 바꾸는", "revoke": "권한을 바꾸는"}.get(first)
        raise Refused(f"{first.upper()} 는 {why} 명령이라 막혀 있습니다." if why else f"{first.upper()} 명령은 막혀 있습니다.")
    p.scan()
    p.tree()
    return p.g


# ---------------------------------------------------------------------- MongoDB
STAGES = _words("""$match $project $group $sort $limit $skip $unwind $count $addFields $set $unset $sample $facet $lookup $sortByCount $bucket $bucketAuto $replaceRoot
 $replaceWith $unionWith $redact $graphLookup $setWindowFields $densify $fill $geoNear $search $searchMeta $vectorSearch""")
UPDATE_STAGES = _words("$set $unset $addFields $project $replaceRoot $replaceWith")
UPDATE_OPS = _words("$set $unset $inc $mul $min $max $rename $push $pull $pullAll $addToSet $pop $bit $currentDate $setOnInsert")
NEVER = _words("$out $merge $where $function $accumulator $code $scope")
READS = _words("find findOne aggregate countDocuments distinct")
WRITES = _words("insertOne insertMany updateOne updateMany replaceOne deleteOne deleteMany")
MAX_DEPTH = 80


@dataclass
class Op:
    method: str
    coll: str
    args: list
    sort: list | None = None
    skip: int = 0
    limit: int = 0
    project: dict | None = None
    write: bool = False
    whole: bool = False  # update or delete with an empty condition


class _Js:
    """db.<collection>.<method>(...) with JSON-like arguments. Reads values only: no names, no operators, no code."""

    def __init__(self, s: str) -> None:
        import bson

        self.s, self.i, self.b, self.depth = s, 0, bson, 0

    def bad(self, why: str = "") -> Refused:
        return Refused(f"{_at(self.s, min(self.i, len(self.s)))}을 해석하지 못했습니다.{' ' + why if why else ''}")

    def ws(self) -> None:
        m = re.compile(r"(?:[\s\ufeff]+|//[^\n]*|/\*.*?\*/)*", re.S).match(self.s, self.i)
        self.i = m.end() if m else self.i

    def peek(self) -> str:
        self.ws()
        return self.s[self.i : self.i + 1]

    def eat(self, c: str) -> bool:
        if self.peek() == c:
            self.i += 1
            return True
        return False

    def need(self, c: str) -> None:
        if not self.eat(c):
            raise self.bad(f"{c} 가 필요합니다.")

    def word(self) -> str:
        self.ws()
        m = re.compile(r"[^\W\d][\w$]*|\$[\w$]*", re.U).match(self.s, self.i)
        if not m:
            return ""
        self.i = m.end()
        return m[0]

    def string(self) -> str:
        q, out = self.s[self.i], []
        self.i += 1
        while True:
            c = self.s[self.i : self.i + 1]
            if not c or c == "\n":
                raise self.bad("따옴표가 닫히지 않았습니다.")
            self.i += 1
            if c == q:
                return "".join(out)
            if c != "\\":
                out.append(c)
                continue
            m = re.compile(r"u([0-9a-fA-F]{4})|x([0-9a-fA-F]{2})|u\{([0-9a-fA-F]{1,6})\}|(.)", re.S).match(self.s, self.i)
            if not m or m[4] is not None and m[4] in "ux0123456789":
                raise self.bad()
            self.i = m.end()
            if m[4] is not None:
                out.append({"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f", "v": "\v", "\n": ""}.get(m[4], m[4]))
            else:
                code = int(m[1] or m[2] or m[3], 16)
                if code > 0x10FFFF:
                    raise self.bad()
                out.append(chr(code))

    def value(self) -> Any:
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise Refused("쿼리가 너무 깊게 겹쳐 있어 확인하지 못했습니다.")
        try:
            return self._value()
        finally:
            self.depth -= 1

    def _value(self) -> Any:
        c = self.peek()
        if c == "{":
            self.i += 1
            d: dict = {}
            while not self.eat("}"):
                c = self.peek()
                num = re.compile(r"\d+").match(self.s, self.i)
                if num:
                    self.i = num.end()
                key = self.string() if c and c in "\"'" else num[0] if num else self.word()
                if not key and c not in ("'", '"'):
                    raise self.bad("필드 이름이 필요합니다.")
                if key in d:
                    raise Refused(f"같은 이름이 두 번 나옵니다: {key}")
                if "\0" in key:
                    raise Refused("쓸 수 없는 글자가 있습니다.")
                self.need(":")
                d[key] = self.value()
                if not self.eat(","):
                    self.need("}")
                    break
            return self.extended(d)
        if c == "[":
            self.i += 1
            out = []
            while not self.eat("]"):
                out.append(self.value())
                if not self.eat(","):
                    self.need("]")
                    break
            return out
        if c and c in "\"'":
            return self.string()
        if c == "/":
            m = re.compile(r"/((?:[^/\\\n\[]|\\.|\[(?:[^\]\\\n]|\\.)*\])+)/([a-z]*)").match(self.s, self.i)
            if not m or set(m[2]) - set("imsx"):
                raise self.bad()
            self.i = m.end()
            return self.b.Regex(m[1], m[2])
        m = re.compile(r"[+-]?\s*(?:Infinity|NaN|0x[0-9a-fA-F]+|(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)").match(self.s, self.i)
        if m:
            t = re.sub(r"\s", "", m[0])
            self.i = m.end()
            if re.match(r"[\w$]", self.s[self.i : self.i + 1]):
                raise self.bad()
            return self.number(t)
        if c == "`":
            raise self.bad("` 문자열은 지원하지 않습니다. 따옴표를 쓰세요.")
        return self.made()

    def number(self, t: str) -> Any:
        if re.fullmatch(r"[+-]?\d+", t):
            n = int(t)
            if not -(1 << 63) <= n < 1 << 63:
                raise Refused("정수가 너무 큽니다. NumberDecimal(\"...\") 로 적어 주세요.")
            return n if -(1 << 31) <= n < 1 << 31 else self.b.Int64(n)
        if "x" in t:
            return self.number(str(int(t, 16)))
        return float(t.replace("Infinity", "inf").replace("NaN", "nan"))

    def made(self) -> Any:
        at = self.i
        w = self.word()
        if w == "new":
            w = self.word()
        if w in ("true", "false", "null"):
            return {"true": True, "false": False, "null": None}[w]
        if w == "undefined":
            raise self.bad("undefined 는 쓸 수 없습니다.")
        if w in ("ObjectId", "ISODate", "Date", "NumberLong", "NumberInt", "NumberDecimal", "Long", "Int32", "Decimal128", "Double", "UUID") and self.eat("("):
            a = None if self.peek() == ")" else self.value()
            self.need(")")
            return self.build(w, a)
        self.i = at
        raise self.bad(f"{w or self.peek() or '끝'} 을(를) 해석하지 못했습니다. 함수나 변수는 쓸 수 없습니다.")

    def build(self, w: str, a: Any) -> Any:
        b = self.b
        try:
            if w == "ObjectId":
                return b.ObjectId(a)
            if w in ("ISODate", "Date"):
                if a is None:
                    return _dt.datetime.now(_dt.timezone.utc)
                if isinstance(a, (int, float)) and not isinstance(a, bool):
                    return _dt.datetime.fromtimestamp(0, _dt.timezone.utc) + _dt.timedelta(milliseconds=a)
                t = str(a).strip()
                t = re.sub(r"[zZ]$", "+00:00", t)
                t = re.sub(r"\.(\d+)", lambda m: "." + (m[1] + "000000")[:6], t)
                t = re.sub(r"([+-]\d\d)(\d\d)$", r"\1:\2", t)
                d = _dt.datetime.fromisoformat(t)
                return d if d.tzinfo else d.replace(tzinfo=_dt.timezone.utc)
            if w in ("NumberLong", "Long"):
                return b.Int64(int(a))
            if w in ("NumberInt", "Int32"):
                return int(a)
            if w == "Double":
                return float(a)
            if w == "UUID":
                import uuid

                return b.Binary.from_uuid(uuid.UUID(a))
            return b.Decimal128(str(a))
        except Exception:
            raise Refused(f"{w}(...) 의 값을 해석하지 못했습니다.") from None

    def extended(self, d: dict) -> Any:
        """{"$oid": "..."} and the other one-key forms of extended JSON."""
        if len(d) == 1:
            k, v = next(iter(d.items()))
            w = {"$oid": "ObjectId", "$date": "ISODate", "$numberLong": "NumberLong", "$numberInt": "NumberInt", "$numberDecimal": "NumberDecimal", "$numberDouble": "Double", "$uuid": "UUID"}.get(k)
            if w:
                return self.build(w, v)
        return d

    def statement(self) -> Op:
        if self.word() != "db":
            raise Refused('db.컬렉션.find({ ... }) 처럼 db. 로 시작하는 쿼리를 입력하세요.')
        parts: list[str] = []
        while True:
            if self.eat("["):
                c = self.peek()
                if not c or c not in "\"'":
                    raise self.bad()
                parts.append(self.string())
                self.need("]")
                self.need(".")
            elif self.eat("."):
                pass
            else:
                raise self.bad()
            w = self.word()
            if not w:
                raise self.bad()
            if self.peek() != "(":
                parts.append(w)
                continue
            if w == "getCollection" and not parts:
                self.i += 1
                c = self.peek()
                if not c or c not in "\"'":
                    raise self.bad()
                parts.append(self.string())
                self.need(")")
                continue
            break
        coll = ".".join(parts)
        if not coll or w not in READS | WRITES:
            raise Refused(f"{w}() 는 막혀 있습니다. 조회(find, findOne, aggregate, countDocuments, distinct)와 문서 추가, 수정, 삭제만 실행할 수 있습니다.")
        op = Op(w, coll, self.args(), write=w in WRITES)
        while self.eat("."):
            m = self.word()
            a = self.args()
            if m in ("toArray", "pretty") and not a:
                continue
            if op.method == "find" and m in ("sort", "limit", "skip", "project", "projection") and len(a) == 1:
                if m == "sort" and isinstance(a[0], dict):
                    op.sort = list(a[0].items())
                elif m in ("limit", "skip") and type(a[0]) is int and 0 <= a[0] < 1 << 31:
                    setattr(op, m, a[0])
                elif m.startswith("project") and isinstance(a[0], dict):
                    op.project = a[0]
                else:
                    raise Refused(f".{m}(...) 의 값을 해석하지 못했습니다.")
            elif op.method == "find" and m == "count" and not a:
                op.method = "countDocuments"
            else:
                raise Refused(f".{m or '?'}() 는 쓸 수 없습니다.")
        self.eat(";")
        if self.peek():
            raise Refused("한 번에 한 문장만 실행할 수 있습니다.")
        return op

    def args(self) -> list:
        self.need("(")
        out = []
        while not self.eat(")"):
            out.append(self.value())
            if not self.eat(","):
                self.need(")")
                break
        return out


def _walk(v: Any) -> None:
    """No server-side code and no stage that writes, wherever it is hidden."""
    if isinstance(v, list):
        for x in v:
            _walk(x)
    elif isinstance(v, dict):
        for k, x in v.items():
            if k in NEVER or k.startswith("$_"):
                raise Refused(f"{k} 는 {'컬렉션을 새로 쓰는 단계라' if k in ('$out', '$merge') else '서버에서 코드를 실행하는 기능이라'} 막혀 있습니다.")
            _walk(x)


def _pipeline(p: Any, allowed: frozenset = STAGES) -> None:
    if not isinstance(p, list) or not all(isinstance(s, dict) and len(s) == 1 for s in p):
        raise Refused("aggregate 에는 [{ $match: ... }, ...] 처럼 단계의 목록을 넣으세요. 한 단계에는 이름이 하나만 있어야 합니다.")
    for s in p:
        k, v = next(iter(s.items()))
        if k not in allowed:
            _walk(s)
            raise Refused(f"{k} 단계는 막혀 있습니다.")
        if k == "$facet" and isinstance(v, dict):
            for x in v.values():
                _pipeline(x)
        elif k in ("$lookup", "$unionWith") and isinstance(v, dict) and "pipeline" in v:
            _pipeline(v["pipeline"])


def mongo(text: str, write: bool = False) -> Op:
    """The checked form of one MongoDB call, or Refused."""
    if len(text) > MAX_QUERY:
        raise Refused(f"쿼리가 너무 깁니다. {MAX_QUERY:,}자까지 실행할 수 있습니다.")
    if not text.strip():
        raise Refused("실행할 쿼리를 입력하세요.")
    try:
        op = _Js(text).statement()
    except RecursionError:
        raise Refused("쿼리가 너무 깊게 겹쳐 있어 확인하지 못했습니다.") from None
    a, m = op.args, op.method
    _walk([a, op.project, dict(op.sort or [])])
    if op.write and not write:
        raise Refused("데이터를 바꾸는 명령은 막혀 있습니다. 조회 쿼리만 실행할 수 있습니다.", True)
    if "$" in op.coll or op.write and op.coll.startswith("system."):
        raise Refused(f"{op.coll} 컬렉션에는 실행할 수 없습니다.")
    isd = lambda i: i < len(a) and isinstance(a[i], dict)  # noqa: E731
    form = {"find": len(a) <= 2 and all(isinstance(x, dict) for x in a), "findOne": len(a) <= 2 and all(isinstance(x, dict) for x in a),
            "aggregate": len(a) == 1, "countDocuments": len(a) <= 1 and (not a or isd(0)), "distinct": len(a) in (1, 2) and isinstance(a[0], str) and (len(a) == 1 or isd(1)),
            "insertOne": len(a) == 1 and isd(0), "insertMany": len(a) == 1 and isinstance(a[0], list) and bool(a[0]) and all(isinstance(x, dict) for x in a[0]),
            "updateOne": len(a) in (2, 3) and isd(0), "updateMany": len(a) in (2, 3) and isd(0), "replaceOne": len(a) in (2, 3) and isd(0) and isd(1),
            "deleteOne": len(a) == 1 and isd(0), "deleteMany": len(a) == 1 and isd(0)}[m]  # fmt: skip
    if not form:
        raise Refused(f"{m}(...) 의 값을 해석하지 못했습니다. 옵션은 {'upsert 와 arrayFilters 만' if m in ('updateOne', 'updateMany', 'replaceOne') else '지원하지'} {'쓸 수 있습니다' if m in ('updateOne', 'updateMany', 'replaceOne') else '않습니다'}.")
    if m == "aggregate":
        _pipeline(a[0])
    if m in ("find", "findOne") and len(a) == 2:
        op.project = op.project or a[1]
    if m in ("updateOne", "updateMany"):
        if isinstance(a[1], list):
            _pipeline(a[1], UPDATE_STAGES)
        elif not isinstance(a[1], dict) or not a[1] or set(a[1]) - UPDATE_OPS:
            raise Refused(f"{m} 의 두 번째 값에는 $set 같은 수정 연산자만 쓸 수 있습니다. 문서를 통째로 바꾸려면 replaceOne 을 쓰세요.")
    if m == "replaceOne" and any(k.startswith("$") for k in a[1]):
        raise Refused("replaceOne 의 두 번째 값에는 새 문서를 넣으세요.")
    if len(a) == 3:
        o = a[2]
        if not isinstance(o, dict) or set(o) - {"upsert", "arrayFilters"} or not isinstance(o.get("upsert", False), bool) or not isinstance(o.get("arrayFilters", []), list) or m == "replaceOne" and "arrayFilters" in o:
            raise Refused("옵션은 upsert 와 arrayFilters 만 쓸 수 있습니다.")
    op.whole = op.write and not m.startswith("insert") and not a[0]
    return op


# ---------------------------------------------------------------------- self-check: python -m langgraph_swagger.db_gate
# Tried on a real PostgreSQL 16 and MongoDB 8 with an administrator's account; what must pass, and what must never.
PG_PASS = r'''select * from b
select b.id, count(*) c from bookings b join travelers t on t.id=b.t_id where b.at > now() - interval '7 days' group by b.id having count(*)>1 order by 2 desc limit 5;
with a as (select 1) select * from a
with a (x, y) as (select 1,2), c(z) as materialized (select 3) select * from a, c
select x::numeric(10,2), cast(y as varchar(10)), z::timestamp(3) with time zone, q::double precision, w::character varying(5) from t
select * from generate_series(1,3) g(x)
select * from generate_series(1,3) as g(x)
select * from (values (1,'a'),(2,'b')) v(id, name)
select distinct on (a) a, b from t order by a, b desc
select count(*) filter (where a>1) over (partition by b order by c rows between unbounded preceding and current row) from t
select data->>'x', data @> '{"a":1}', data ? 'a', data #>> '{a,b}' from t
select a[1:2], array[1,2], array(select 1) from t
select 'it''s', E'a\nb', $$x'y$$, $q$z$q$
select extract(year from d), position('a' in b), substring(b from 1 for 2), trim(both ' ' from b), d at time zone 'UTC' from t
select * from t where a in (1,2) and exists (select 1 from u) and not (b is null) or c like ('x%') and (a, b) = (1, 2)
select a from t union all select b from u except select 1
explain select * from b
explain (costs off, format json) select * from b
explain verbose with a as (select 1) select * from a
select * from app.users u, lateral (select 1) z where u.id between 1 and 2
select "Id", "이름" from "Order Items"
select 이름 from 고객
select percentile_cont(0.5) within group (order by x), string_agg(a, ',' order by a) from t
select case when a then 1 else 2 end, coalesce(a, 0), nullif(a,1), greatest(1,2) from t
values (1,2),(3,4)
(select 1) union (select 2)
select row_number() over w, sum(x) over w from t window w as (partition by a order by b)
select 1 -- comment ; drop
select /* a /* nested */ b */ 1
select a <-> '[1,2]' from t order by 1
select * from t tablesample bernoulli(10)
select * from t group by grouping sets ((a),(b)), rollup(c)
select pg_catalog.lower(a), jsonb_pretty(b) from t
with recursive r(n) as (select 1 union all select n+1 from r where n<5) select * from r
select date '2026-01-01', timestamptz '2026-01-01', a.b.c from a
select current_date, current_user, current_timestamp(3)
table b'''
PG_REFUSE = r'''insert into b(name) values('z')
update b set amount=0
delete from b
drop table b
truncate b
create table z(i int)
select f()
select nextval('s')
with x as (delete from b returning *) select * from x
commit; delete from b
select 1; delete from b
set transaction read write
select set_config('transaction_read_only','off',false)
select pg_sleep(10)
copy b to '/tmp/x'
copy (select 1) to program 'touch x'
select pg_terminate_backend(pid) from pg_stat_activity
select pg_read_file('postgresql.conf',0,10)
explain analyze delete from b
explain (analyze) select 1
explain (analyze off, verbose) select 1
explain analyse select 1
explain delete from b
do $$begin delete from b;end$$
vacuum b
lock table b
select * from b for update limit 1
select * from b for no key update
select * from b for share
select 1 into z
notify x
select PG_SLEEP(1)
select "pg_sleep"(1)
select pg_catalog.pg_sleep(1)
select pg_catalog . "pg_sleep" /* x */ (1)
select pg_sleep/**/(1)
select U&"pg\005fsleep"(1)
select 'a\', pg_sleep(1), 'b'
select E'a\'', pg_sleep(1), 'b'
select $a$ $b$ $a$, pg_sleep(1)
select operator(pg_catalog.+)(1,2)
select 1 operator(public.+) 2
select treat(1 as pg_terminate_backend)
select * from dblink('a','b') as (x int)
select * from dblink('a','b') as t(x int)
select * from t, f(a) as (x int)
select * from rows from (pg_ls_dir('.')) as t(a)
select distinct on (a) f(b) from t
select pg_ls_dir('.')
select query_to_xml('delete from b',true,true,'')
select ts_stat('select 1')
select lo_import('/etc/passwd')
select pg_advisory_lock(1)
select x from t where f(x)
select (select f(1))
select case when f(1) then 1 end
with f(a) as (select 1) select f(1)
declare c cursor for select 1
call p()
execute x
prepare x as select 1
select $1
select * from t where id = :id
begin
select 1;;select 2
merge into t using s on t.id=s.id when matched then delete
select json_populate_record(null::t, '{}')
select a from t order by f(a)
select a from t limit f(1)
select rows f(1) from t
select a, b f(c) from t
select x from t as f(a), g(1)
select /* */ /* a
select 'a
select ０, 1
select a from t fetch first f(1) rows only
select sum(x) over (order by a rows f(1) preceding) from t
select a from t where a ~ f(a)
select $$a$$ 'b'
select pg_stat_reset()
select pg_reload_conf()
select pg_switch_wal()
select pg_logical_emit_message(true,'a','b')
select currval('s'), setval('s',1)
select lastval(), pg_notify('a','b')
create temp table x as select 1
select * from pg_read_binary_file('x')
select xmltable('a' passing b columns c int)
select 1a'''
MONGO_PASS = r'''db.notes.find({ "traveler_id": 318 }).sort({ "created_at": -1 })
db.notes.find()
db.notes.find({a: {$gt: 5, $in: [1,2,],}, 'b.c': /x\/y[/]z/i, d: null}).skip(5).limit(10).project({a:1, _id:0}).toArray();
db.a.b.find({_id: ObjectId("65f0a0a0a0a0a0a0a0a0a0a0"), at: {$gte: ISODate("2026-01-01T00:00:00.123Z"), $lt: new Date("2026-02-01")}})
db["odd name"].findOne({x: NumberLong("9007199254740993"), y: NumberDecimal("1.10"), z: -1.5e3})
db.getCollection("x-y").countDocuments({})
db.n.aggregate([{ $match: {i: {$gt: 1}} }, {$group: {_id: "$t", n: {$sum: 1}}}, {$facet: {a: [{$limit: 1}]}}, {$lookup: {from: "m", let: {a: "$i"}, pipeline: [{$match: {$expr: {$eq: ["$i", "$$a"]}}}], as: "z"}}])
db.n.distinct("a", {b: 1})
db.n.find({"_id": {"$oid": "65f0a0a0a0a0a0a0a0a0a0a0"}, "d": {"$date": "2026-01-01T00:00:00Z"}}) // c
db.n.find({a:1}).count()'''
MONGO_REFUSE = r'''db.n.aggregate([{$match:{}},{$out:"c"}])
db.n.aggregate([{$merge:"c"}])
db.n.aggregate([{"$mer\u0067e":"c"}])
db.n.aggregate([{'\x24out':"c"}])
db.n.aggregate([{$facet:{a:[{$out:"c"}]}}])
db.n.aggregate([{$lookup:{from:"m",pipeline:[{$merge:"x"}],as:"z"}}])
db.n.aggregate([{$unionWith:{coll:"m",pipeline:[{$currentOp:{}}]}}])
db.n.aggregate([{$unionWith:{coll:"m",pipeline:[{$out:{db:"a",coll:"b"}}]}}])
db.n.aggregate([{$match:{$where:"while(1){}"}}])
db.n.find({$where:"1"})
db.n.find({a:{$not:{$elemMatch:{$where:"1"}}}})
db.n.find({$expr:{$function:{body:"function(){}",args:[],lang:"js"}}})
db.n.find({}, {x:{$function:{body:"f",args:[],lang:"js"}}})
db.n.find({a:1},{b:1},{c:1})
db.n.countDocuments({$where:"1"})
db.n.distinct("a",{$where:"1"})
db.n.aggregate([{$group:{_id:1,x:{$accumulator:{init:"function(){}"}}}}])
db.n.aggregate([{$currentOp:{}}])
db.n.aggregate([{$limit:1,$out:"x"}])
db.n.aggregate({$out:"x"})
db.n.aggregate([{$match:{}}],{bypassDocumentValidation:true})
db.n.aggregate([{$listSessions:{}}])
db.n.drop()
db.dropDatabase()
db.runCommand({drop:"n"})
db.adminCommand({shutdown:1})
db.n.find({}).forEach(function(d){db.n.deleteOne(d)})
db.n.find({a: process.exit()})
db.n.find({a: 1}); db.n.drop()
db.n.find({a:1,a:{$where:"1"}})
db.n.mapReduce("a","b",{out:"c"})
db.n.findOneAndDelete({})
db.n.findAndModify({})
db.n.renameCollection("x")
db.n.createIndex({a:1})
db.n.bulkWrite([])
db.n.find({a:`x`})
db.n.find({"$_internalJsEmit":1})
db.n.find({a:{"$code":"x"}})
db.system.js.insertOne({_id:"f"})
db.n.insertOne({a:1})
db.n.deleteMany({})
use admin
show dbs
db.n.find({a:Date.now()})
db.n.explain().find()
db.$cmd.find()
db.n.watch()'''


def _demo() -> None:
    import importlib.util
    import logging

    logging.disable(logging.CRITICAL)

    def refused(gate, text: str, write: bool = False) -> bool:
        try:
            gate(text, write)
            return False
        except Refused:
            return True

    if not importlib.util.find_spec("sqlglot"):
        print("db_gate skipped (no sqlglot)")
        return
    for q in PG_PASS.split("\n"):
        assert pg(q).kind != "write", q
    for q in PG_REFUSE.split("\n"):
        assert refused(pg, q), q
    for q, verb, whole in (("insert into b(name) values ('z') returning id", "INSERT", False), ("update b set a = 1", "UPDATE", True), ("delete from b where id = 1", "DELETE", False), ("with x as (select 1 as id) delete from b using x where b.id = x.id", "DELETE", False),
                           ("merge into t using s on t.id = s.id when matched then delete", "MERGE", False)):  # fmt: skip
        g = pg(q, True)
        assert (g.kind, g.verb, g.whole) == ("write", verb, whole), (q, g)
    for q in ("drop table b", "truncate b", "update b set a = 1; delete from b", "with x as (delete from b returning *) select * from x", "copy b from stdin", "grant all on b to c", "do $$ begin end $$", "update b set a = f(1)", "set role x", "alter table b add c int", "call p()"):
        assert refused(pg, q, True), q
    if not importlib.util.find_spec("bson"):  # ObjectId, ISODate, ...: the driver's own types
        print("db_gate ok (PostgreSQL; no pymongo here)")
        return
    for q in MONGO_PASS.split("\n"):
        assert not mongo(q).write, q
    for q in MONGO_REFUSE.split("\n"):
        assert refused(mongo, q), q
    assert mongo("db.n.deleteMany({})", True).whole and mongo('db.n.updateOne({a: 1}, {"$set": {b: 2}})', True).write
    for q in ("db.n.drop()", 'db.n.aggregate([{$out: "x"}])', "db.n.updateOne({a: 1}, {b: 2})", 'db.n.deleteMany({$where: "1"})', "db.dropDatabase()"):
        assert refused(mongo, q, True), q
    print("db_gate ok")


if __name__ == "__main__":
    _demo()
