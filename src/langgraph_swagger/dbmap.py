# ruff: noqa: E501
"""Which database, table and field the code touches, and who: node, tool, API (``model["data"]``).

Read from the source text only: no connection, no address, no password. A connection is shown by the *names* of the
environment variables it is built from. SQL is parsed by sqlglot, which lives in the app's own Python: the build
runs in the project's Python and borrows it for this step (``_sqlglot``); without it only ORM models and client calls
are read, and the page says so. What cannot be read (SQL received at run time, a table name built from a variable)
becomes an ``unknown`` row with its place, never a guess.

``growth`` is the checkpoint side: which State fields the nodes save, which nodes hand the whole State back
(every field is then saved again), and the one combination that doubles a list at each such node.
"""

from __future__ import annotations

import ast
import collections
import functools
import logging
import os
import re
import sys

from langgraph_swagger import ddl, resources
from langgraph_swagger.static import Project
from langgraph_swagger.uses import _link, _ups

VERSION = 2
STEPS = 10_000_000  # how much is read before it stops and every tab says so: counted, not timed, so a busy or slow computer gives the same result (200 files, 65,000 lines: 0.6 million, 3 seconds)
HOLE = "x__hole"
FN = (ast.FunctionDef, ast.AsyncFunctionDef)
SIDE = re.compile(r"(^|/)(tests?|testing|docs?|examples?|fixtures|benchmarks?)/|(^|/)(test_[^/]*|[^/]*_test|conftest)\.py$")

SQL_CTORS = {
    "psycopg": "postgres", "psycopg2": "postgres", "psycopg_pool": "postgres", "asyncpg": "postgres", "pg8000": "postgres",
    "pymysql": "mysql", "aiomysql": "mysql", "asyncmy": "mysql", "MySQLdb": "mysql", "mysql": "mysql",
    "sqlite3": "sqlite", "aiosqlite": "sqlite", "pyodbc": "mssql", "pymssql": "mssql", "oracledb": "oracle", "duckdb": "duckdb",
    "snowflake": "snowflake", "clickhouse_driver": "clickhouse", "sqlalchemy": "", "sqlmodel": "", "databases": "",
}  # fmt: skip
CONNECT = {"connect", "create_pool", "create_engine", "create_async_engine", "Connection", "AsyncConnection", "ConnectionPool", "AsyncConnectionPool",
           "Session", "AsyncSession", "sessionmaker", "async_sessionmaker", "scoped_session", "Database", "SimpleConnectionPool",
           "ThreadedConnectionPool", "Pool", "Cursor", "AsyncCursor", "Engine", "AsyncEngine"}  # fmt: skip
CLIENTS = {  # last part of the dotted name -> kind, for these top modules
    "pymongo": {"MongoClient": "mongo.client", "AsyncMongoClient": "mongo.client", "Database": "mongo.db", "AsyncDatabase": "mongo.db", "Collection": "mongo.any", "AsyncCollection": "mongo.any"},
    "motor": {"AsyncIOMotorClient": "mongo.client", "MotorClient": "mongo.client", "AsyncIOMotorDatabase": "mongo.db", "AsyncIOMotorCollection": "mongo.any"},
    "mem0": {"Memory": "mem0", "AsyncMemory": "mem0", "MemoryClient": "mem0", "AsyncMemoryClient": "mem0"},
    "redis": {"Redis": "redis", "StrictRedis": "redis", "RedisCluster": "redis", "from_url": "redis"},
    "valkey": {"Valkey": "redis", "from_url": "redis", "StrictValkey": "redis"},
    "aioredis": {"Redis": "redis", "from_url": "redis", "create_redis_pool": "redis"},
    "azure.cosmos": {"CosmosClient": "cosmos.client", "ContainerProxy": "cosmos.any", "DatabaseProxy": "cosmos.db"},
    "azure.storage": {"BlobServiceClient": "blob.svc", "ContainerClient": "blob.any"},
    "azure.search": {"SearchClient": "search"},
    "qdrant_client": {"QdrantClient": "qdrant", "AsyncQdrantClient": "qdrant"},
    "elasticsearch": {"Elasticsearch": "elastic", "AsyncElasticsearch": "elastic"},
    "opensearchpy": {"OpenSearch": "elastic", "AsyncOpenSearch": "elastic"},
    "supabase": {"create_client": "supa", "acreate_client": "supa", "create_async_client": "supa", "Client": "supa", "AsyncClient": "supa"},
}
MONGO_R = {"find", "find_one", "aggregate", "count_documents", "distinct", "estimated_document_count", "watch"}
MONGO_W = {"insert_one", "insert_many", "update_one", "update_many", "delete_one", "delete_many", "replace_one", "bulk_write"}
MONGO_RW = {"find_one_and_update", "find_one_and_delete", "find_one_and_replace"}
REDIS_R = {"get", "mget", "hget", "hmget", "hgetall", "hkeys", "hvals", "lrange", "lindex", "llen", "smembers", "sismember", "scard", "zrange", "zrevrange", "zscore", "zcard",
           "xread", "xrange", "xreadgroup", "exists", "ttl", "getrange", "json_get"}  # fmt: skip
REDIS_W = {"set", "setex", "psetex", "setnx", "mset", "hset", "hmset", "hsetnx", "hdel", "lpush", "rpush", "ltrim", "lrem", "sadd", "srem", "zadd", "zrem", "xadd", "xack", "delete",
           "unlink", "expire", "expireat", "incr", "incrby", "decr", "hincrby", "append", "publish"}  # fmt: skip
REDIS_RW = {"lpop", "rpop", "blpop", "brpop", "getdel", "getset", "spop"}
COSMOS_R = {"read_item", "query_items", "read_all_items", "read_many_items", "query_items_change_feed"}
COSMOS_W = {"create_item", "upsert_item", "replace_item", "delete_item", "patch_item"}
BLOB_R = {"download_blob", "list_blobs", "walk_blobs", "list_blob_names", "get_blob_properties", "readall"}
BLOB_W = {"upload_blob", "delete_blob", "delete_blobs", "start_copy_from_url", "append_block"}
SEARCH_R = {"search", "get_document", "get_document_count", "suggest", "autocomplete"}
SEARCH_W = {"upload_documents", "merge_documents", "merge_or_upload_documents", "delete_documents", "index_documents"}
QDRANT_R = {"search", "query_points", "scroll", "retrieve", "count", "search_batch", "recommend", "query", "get_collection"}
QDRANT_W = {"upsert", "delete", "upload_points", "upload_collection", "create_collection", "recreate_collection", "set_payload", "delete_collection", "add"}
ELASTIC_R = {"search", "get", "mget", "count", "msearch", "exists", "get_source", "scan"}
ELASTIC_W = {"index", "create", "update", "delete", "bulk", "delete_by_query", "update_by_query"}
SUPA_W = {"insert", "upsert", "update", "delete"}
EXECUTE = {"execute", "executemany", "executescript", "exec", "scalar", "scalars", "fetch", "fetchrow", "fetchval", "fetch_all", "fetch_one", "fetch_val", "read_sql", "read_sql_query", "stream", "exec_driver_sql", "sql"}
SQL_WORD = {"alter", "select", "insert", "update", "delete", "with", "truncate", "create", "merge", "alter", "drop", "replace", "copy", "call"}
VECTORS = {"Chroma": "chroma", "PGVector": "postgres", "PGVectorStore": "postgres", "Qdrant": "qdrant", "QdrantVectorStore": "qdrant", "PineconeVectorStore": "pinecone", "Pinecone": "pinecone",
           "AzureSearch": "search", "MongoDBAtlasVectorSearch": "mongo", "Milvus": "milvus", "ElasticsearchStore": "elastic", "OpenSearchVectorSearch": "elastic", "WeaviateVectorStore": "weaviate",
           "Redis": "redis", "RedisVectorStore": "redis", "AzureCosmosDBVectorSearch": "cosmos", "AzureCosmosDBNoSqlVectorSearch": "cosmos"}  # fmt: skip
VEC_READ = {"similarity_search", "asimilarity_search", "similarity_search_with_score", "asimilarity_search_with_score", "similarity_search_with_relevance_scores", "max_marginal_relevance_search", "as_retriever", "search", "get_all", "query", "semantic_hybrid_search", "hybrid_search"}
VEC_WRITE = {"add_documents", "aadd_documents", "add_texts", "aadd_texts", "from_documents", "afrom_documents", "from_texts", "afrom_texts", "delete", "adelete", "add", "update", "delete_all"}
SAVERS = {  # class -> (kind, tables, how the State is laid out)
    "PostgresSaver": ("postgres", ("checkpoints", "checkpoint_blobs", "checkpoint_writes"), "split"),
    "ShallowPostgresSaver": ("postgres", ("checkpoints", "checkpoint_blobs", "checkpoint_writes"), "last"),
    "PyMySQLSaver": ("mysql", ("checkpoints", "checkpoint_blobs", "checkpoint_writes"), "split"),
    "AIOMySQLSaver": ("mysql", ("checkpoints", "checkpoint_blobs", "checkpoint_writes"), "split"),
    "AsyncMySaver": ("mysql", ("checkpoints", "checkpoint_blobs", "checkpoint_writes"), "split"),
    "ShallowPyMySQLSaver": ("mysql", ("checkpoints", "checkpoint_blobs", "checkpoint_writes"), "last"),
    "ShallowAIOMySQLSaver": ("mysql", ("checkpoints", "checkpoint_blobs", "checkpoint_writes"), "last"),
    "ShallowAsyncMySaver": ("mysql", ("checkpoints", "checkpoint_blobs", "checkpoint_writes"), "last"),
    "SqliteSaver": ("sqlite", ("checkpoints", "writes"), "whole"),
    "MongoDBSaver": ("mongo", ("checkpoints", "checkpoint_writes"), "whole"),
    "RedisSaver": ("redis", ("checkpoint:*", "checkpoint_write:*"), "whole"),
    "ShallowRedisSaver": ("redis", ("checkpoint:*", "checkpoint_write:*"), "last"),
    "CosmosDBSaver": ("cosmos", ("checkpoints",), "whole"),
}
STORES = {"PostgresStore": ("postgres", ("store",)), "SqliteStore": ("sqlite", ("store",)), "MongoDBStore": ("mongo", ("store",)), "RedisStore": ("redis", ("store:*",)),
          "PyMySQLStore": ("mysql", ("store",)), "AIOMySQLStore": ("mysql", ("store",)), "AsyncMyStore": ("mysql", ("store",))}  # fmt: skip
MEMORY = {"MemorySaver", "InMemorySaver", "PickleCheckpointSaver"}
# The tables those classes create, copied from the published packages (langgraph-checkpoint-postgres 3.3.1, -sqlite 3.2.0, -mysql 3.0.0,
# -mongodb 0.5.1, -redis 0.7.0, -cosmosdb 0.4.0, langgraph-store-mongodb 0.5.0): "name type" with * on the primary key.
# A document store has no types, so only the field names are given; what was not found there has no entry and stays empty.
_CK = "thread_id text*,checkpoint_ns text*,"
_MY = "thread_id varchar(150)*,checkpoint_ns varchar(2000),"
_STORE = "prefix text*,key text*,value jsonb,created_at timestamptz,updated_at timestamptz"
LIB_COLS = {
    ("postgres", "checkpoints"): _CK + "checkpoint_id text*,parent_checkpoint_id text,type text,checkpoint jsonb,metadata jsonb",
    ("postgres", "blobs"): _CK + "channel text*,version text*,type text,blob bytea",
    ("postgres", "writes"): _CK + "checkpoint_id text*,task_id text*,idx integer*,channel text,type text,blob bytea,task_path text",
    ("postgres", "store"): _STORE + ",expires_at timestamptz,ttl_minutes integer",
    ("postgres", "vectors"): "prefix text*,key text*,field_name text*,embedding vector,created_at timestamptz,updated_at timestamptz",
    ("postgres", "checkpoints", "last"): _CK + "type text,checkpoint jsonb,metadata jsonb",
    ("postgres", "blobs", "last"): _CK + "channel text*,type text,blob bytea",
    ("mysql", "checkpoints"): _MY + "checkpoint_ns_hash binary(16)*,checkpoint_id varchar(150)*,parent_checkpoint_id varchar(150),type varchar(150),checkpoint json,metadata json",
    ("mysql", "blobs"): _MY + "checkpoint_ns_hash binary(16)*,channel varchar(150)*,version varchar(150)*,type varchar(150),blob longblob",
    ("mysql", "writes"): _MY + "checkpoint_ns_hash binary(16)*,checkpoint_id varchar(150)*,task_id varchar(150)*,idx integer*,channel varchar(150),type varchar(150),blob longblob,task_path varchar(2000)",
    ("mysql", "store"): "prefix varchar(500)*,key varchar(150)*,value json,created_at timestamp,updated_at timestamp",
    ("sqlite", "checkpoints"): _CK + "checkpoint_id text*,parent_checkpoint_id text,type text,checkpoint blob,metadata blob",
    ("sqlite", "writes"): _CK + "checkpoint_id text*,task_id text*,task_path text,idx integer*,channel text,type text,value blob",
    ("sqlite", "store"): "prefix text*,key text*,value text,created_at timestamp,updated_at timestamp,expires_at timestamp,ttl_minutes real",
    ("sqlite", "vectors"): "prefix text*,key text*,field_name text*,embedding blob,created_at timestamp,updated_at timestamp",
    ("mongo", "checkpoints"): "thread_id,checkpoint_ns,checkpoint_id,parent_checkpoint_id,type,checkpoint,metadata",
    ("mongo", "writes"): "thread_id,checkpoint_ns,checkpoint_id,task_id,task_path,idx,channel,type,value",
    ("mongo", "store"): "namespace,namespace_str,key,value,created_at,updated_at",
    ("redis", "checkpoints"): "thread_id,run_id,checkpoint_ns,checkpoint_id,parent_checkpoint_id,checkpoint_ts,source,step,has_writes",
    ("redis", "writes"): "thread_id,checkpoint_ns,checkpoint_id,task_id,idx,channel,type,blob",
    ("cosmos", "checkpoints"): "partition_key,id,checkpoint,type,metadata,parent_checkpoint_id,run_id,channel,value",
    **{(k, m): "v integer*" for k in ("postgres", "mysql", "sqlite") for m in ("migrations", "store_migrations", "vector_migrations")},
}
MIGRATED = {"postgres", "mysql"}  # its checkpointer keeps checkpoint_migrations; sqlite's does not
LG_STORE = {"put": "write", "aput": "write", "delete": "drop", "adelete": "drop", "get": "read", "aget": "read", "search": "read", "asearch": "read", "list_namespaces": "read", "alist_namespaces": "read",
            "batch": "both", "abatch": "both", "setup": "setup"}  # fmt: skip
LG_CK = {"setup": "setup", "delete_thread": "drop", "adelete_thread": "drop", "prune": "drop", "aprune": "drop", "get": "read", "aget": "read", "get_tuple": "read", "aget_tuple": "read", "list": "read", "alist": "read",
         "put": "write", "aput": "write"}  # fmt: skip
LG_GRAPH = {"get_state": "read", "aget_state": "read", "get_state_history": "read", "aget_state_history": "read", "update_state": "write", "aupdate_state": "write"}


def _lib_cols(kind: str, part: str, how: str) -> list[dict]:
    text = LIB_COLS.get((kind, part, how)) or LIB_COLS.get((kind, part)) or ""
    out = []
    for c in re.split(r",(?![^(]*\))", text) if text else ():
        n, _, t = c.rstrip("*").partition(" ")
        out.append({"name": n, "type": t, "pk": c.endswith("*"), "fk": None, "null": None})
    return out


SQL_KINDS = {"postgres", "mysql", "sqlite", "mssql", "oracle", "duckdb", "snowflake", "clickhouse", "sql"}
DIALECT = {"postgres": "postgres", "mysql": "mysql", "sqlite": "sqlite", "mssql": "tsql", "oracle": "oracle", "duckdb": "duckdb", "snowflake": "snowflake", "clickhouse": "clickhouse"}
KNOWN = {*SQL_CTORS, *(k.split(".")[0] for k in CLIENTS), "langchain", "langgraph", "fastapi", "pydantic"}  # never a folder of the project
DELETES = {"delete_thread", "adelete_thread", "prune", "aprune"}
ROUTES = {"get", "post", "put", "patch", "delete", "websocket", "route", "api_route"}


def _sqlglot():
    """sqlglot from this Python, or from beside this package (the app's own Python), or None. Any failure is None."""
    import importlib

    def load():
        import sqlglot
        from sqlglot import exp

        logging.getLogger("sqlglot").setLevel(logging.CRITICAL)  # what it cannot read is shown on the page
        if int(sqlglot.__version__.split(".")[0]) < 26:
            raise ImportError("sqlglot: the project's own copy is too old")
        sqlglot.parse_one("SELECT 1", read="postgres")
        return sqlglot, exp

    try:
        return load()
    except Exception:
        for k in [k for k in sys.modules if k == "sqlglot" or k.startswith("sqlglot.")]:
            del sys.modules[k]
    beside = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if not os.path.isdir(os.path.join(beside, "sqlglot")):
        return None
    sys.path.insert(0, beside)
    importlib.invalidate_caches()
    try:
        return load()
    except Exception:
        return None
    finally:
        sys.path.remove(beside)


def _attr(n: ast.AST) -> str:
    f = n.func if isinstance(n, ast.Call) else n
    return f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""


def _bare(n: ast.AST | None) -> ast.AST | None:
    while isinstance(n, ast.Await):
        n = n.value
    return n


def _kw(c: ast.Call, *names: str) -> ast.AST | None:
    return next((k.value for k in c.keywords if k.arg in names), None)


class Fn:
    __slots__ = ("calls", "cls", "id", "line", "mod", "name", "node", "outer", "qual", "role")

    def __init__(self, mod, qual, node, cls, outer):
        self.mod, self.qual, self.node, self.cls, self.outer = mod, qual, node, cls, outer
        self.name = qual.rsplit(".", 1)[-1] or "<module>"
        self.id = f"{mod}::{qual}"
        self.line = getattr(node, "lineno", 1)
        self.calls: set[str] = set()
        self.role: tuple | None = None


class Scope:
    def __init__(self, fn: Fn, vars_: dict, strs: dict):
        self.fn, self.vars, self.strs = fn, vars_, strs


class Reader:
    def __init__(self, p: Project) -> None:
        self.p = p
        self.steps = self.hops = 0
        self.path: set = set()
        self.also: dict[str, dict] = {}  # variable -> the others the same value can come from
        self.sent: list[tuple] = []  # HTTP calls that ask a model or a search index
        self._impl: dict[tuple, list] = {}
        self._inner: dict[tuple, tuple | None] = {}
        self.partial = False
        self.left: list[str] = []  # files not read when it stopped
        self.lib = _sqlglot()
        self.fns: dict[str, Fn] = {}
        self.byname: dict[str, list[Fn]] = collections.defaultdict(list)
        self.classes: dict[tuple[str, str], ast.ClassDef] = {}
        self.subs: dict[tuple[str, str], list] = collections.defaultdict(list)
        self.models: dict[tuple[str, str], dict] = {}
        self.acc: list[dict] = []
        self.unknown: list[dict] = []
        self.conn: list[dict] = []
        self.sch = ""  # the schema the query that is being read names its table with
        self.within: dict[str, set[str]] = {}  # table -> the schemas a query names it with
        self.savers: list[dict] = []
        self.notes: list[str] = []
        self.sinks: dict[str, tuple[str, str]] = {}  # function id -> (parameter that is SQL, db kind)
        self._made: dict[tuple, dict] = {}
        self._set: dict[tuple, dict] = {}
        self._madet: dict = {}
        self._calls: dict[str, list] = collections.defaultdict(list)
        self._globals: dict[tuple, list] = collections.defaultdict(list)
        self._deep = 0
        self._each = False
        self._texty: dict[str, bool] = {}
        self._sure: set[str] = set()
        self.soft: set[str] = set()  # names that are only a default (an environment variable can change them)
        self._ret: dict[str, tuple | None] = {}
        self._cattr: dict[tuple, tuple | None] = {}
        self._mvars: dict[str, dict] = {}
        self._consts: dict[str, set] = collections.defaultdict(set)
        self._lists: dict[str, list] = collections.defaultdict(list)
        self.llm: dict[tuple, dict] = {}  # models, web calls, tracing, agents, embeddings of a vector store (resources.py)
        self.web: list[dict] = []
        self.watch: list[dict] = []
        self.agents: list[dict] = []
        self.embeds: list[dict] = []
        self.lg: list[dict] = []  # LangGraph's own tables: store.put(...), saver.setup(), graph.get_state(...)
        self._given: dict[tuple, tuple | None] = {}
        self._site: dict[tuple, list] = {}
        p.lookup = functools.lru_cache(None)(p.lookup)  # type: ignore[method-assign]
        self.mods = [m for m in p.trees if not SIDE.search(p.rel(m))]
        self._rebase()
        for m in self.mods:
            _pairs(p.trees[m])
            _link(p.trees[m])
            self._index(m)
        for k, c in self.classes.items():
            for b in c.bases:
                t = self.cls_of(k[0], b)
                if t:
                    self.subs[t].append(k)
        for k in self.classes:
            self._model(k)
        for f in self.fns.values():
            glob = {x for n in _own(f.node) if isinstance(n, ast.Global) for x in n.names}
            for n in _own(f.node):
                if isinstance(n, ast.Call):
                    self._calls[_attr(n)].append((f, n))
                elif glob and isinstance(n, ast.Assign):
                    for t in n.targets:
                        if isinstance(t, ast.Name) and t.id in glob and not (isinstance(n.value, ast.Constant) and n.value.value is None):
                            self._globals[(f.mod, t.id)].append((f, n))
        self.drivers = self._drivers()

    # ------------------------------------------------------------------ index
    def _rebase(self) -> None:
        """``backend/app/x.py`` says ``from app.y import z``: the import root is a folder of the repo, not its top."""
        known = set(self.p.trees)
        packs = {".".join(m.split(".")[:i]) for m in known for i in range(1, m.count(".") + 1)} | known
        for m in self.mods:
            imp, parts = self.p._imports(m), m.split(".")
            for name, (base, attr) in list(imp.items()):
                if not base or base in packs or base.split(".")[0] in KNOWN:
                    continue
                if base.startswith("src.") and base[4:] in packs:  # the project's file list leaves src/ out
                    imp[name] = (base[4:], attr)
                    continue
                for i in range(len(parts) - 1, 0, -1):
                    if ".".join([*parts[:i], base]) in packs:
                        imp[name] = (".".join([*parts[:i], base]), attr)
                        break

    def _index(self, mod: str) -> None:
        tree = self.p.trees[mod]

        def walk(body, qual, cls, outer):
            for n in body:
                if isinstance(n, FN):
                    f = Fn(mod, f"{qual}.{n.name}" if qual else n.name, n, cls, outer)
                    self.fns[f.id] = f
                    self.byname[n.name].append(f)
                    walk(n.body, f.qual, None if cls is None or outer else cls, f)
                elif isinstance(n, ast.ClassDef):
                    q = f"{qual}.{n.name}" if qual else n.name
                    self.classes[(mod, q)] = n
                    walk(n.body, q, (mod, q), None)
                elif isinstance(n, (ast.If, ast.Try, ast.With, ast.AsyncWith, ast.For, ast.AsyncFor, ast.While)):
                    for part in ("body", "orelse", "finalbody"):
                        walk(getattr(n, part, []) or [], qual, cls, outer)
                    for h in getattr(n, "handlers", []):
                        walk(h.body, qual, cls, outer)

        walk(tree.body, "", None, None)
        f = Fn(mod, "", tree, None, None)
        self.fns[f.id] = f
        for n in _all(tree):
            if isinstance(n, (ast.Assign, ast.AnnAssign)) and isinstance(n.value, (ast.List, ast.Tuple, ast.Set)):
                for t in n.targets if isinstance(n, ast.Assign) else [n.target]:
                    if isinstance(t, (ast.Name, ast.Attribute)):
                        self._lists[t.id if isinstance(t, ast.Name) else t.attr].append(n.value)
            if isinstance(n, (ast.Assign, ast.AnnAssign)) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str):
                for t in n.targets if isinstance(n, ast.Assign) else [n.target]:
                    nm = t.id if isinstance(t, ast.Name) else t.attr if isinstance(t, ast.Attribute) else None
                    if nm:
                        self._consts[nm].add(n.value.value)

    def _sets(self, k: tuple[str, str]) -> dict[str, set]:
        """name -> the constants (None: something else) a class gives it anywhere inside."""
        if k not in self._set:
            out = self._set[k] = collections.defaultdict(set)
            for n in ast.walk(self.classes[k]):
                if isinstance(n, (ast.Assign, ast.AnnAssign)) and n.value is not None:
                    for t in n.targets if isinstance(n, ast.Assign) else [n.target]:
                        nm = getattr(t, "attr", None) or getattr(t, "id", None)
                        if nm:
                            out[nm].add(n.value.value if isinstance(n.value, ast.Constant) else None)
        return self._set[k]

    def _selfs(self, s: ast.AST) -> dict[str, list]:
        """name -> the statements of a method that assign ``self.name``."""
        got = getattr(s, "selfs", None)
        if got is None:
            got = s.selfs = collections.defaultdict(list)  # type: ignore[attr-defined]
            for n in ast.walk(s):
                if isinstance(n, (ast.Assign, ast.AnnAssign)):
                    for t in n.targets if isinstance(n, ast.Assign) else [n.target]:
                        if isinstance(t, ast.Attribute) and getattr(t.value, "id", "") in ("self", "cls") and n not in got[t.attr]:
                            got[t.attr].append(n)
        return got

    def _drivers(self) -> set[str]:
        out = set()
        for m in self.mods:
            for base, _ in self.p._imports(m).values():
                k = SQL_CTORS.get(base.split(".")[0])
                if k:
                    out.add(k)
        return out

    def dotted(self, mod: str, e: ast.AST) -> str:
        """``aioredis.from_url`` -> ``redis.asyncio.from_url`` as imported; '' when it is not an imported name."""
        parts = []
        while isinstance(e, ast.Attribute):
            parts.append(e.attr)
            e = e.value
        if not isinstance(e, ast.Name):
            return ""
        src = self.p._imports(mod).get(e.id)
        if not src:
            return ""
        return ".".join([x for x in (src[0], src[1]) if x] + parts[::-1])

    def cls_of(self, mod: str, e: ast.AST | None) -> tuple[str, str] | None:
        if isinstance(e, ast.Constant) and isinstance(e.value, str) and e.value.isidentifier():
            e = ast.Name(e.value)
        if isinstance(e, ast.Name) and (mod, e.id) in self.classes:
            return mod, e.id
        if isinstance(e, (ast.Name, ast.Attribute)):
            got = self.p.resolve(mod, e)
            if got and isinstance(got[1], ast.ClassDef) and (got[0], got[1].name) in self.classes:
                return got[0], got[1].name
        return None

    def mro(self, k: tuple[str, str], seen=()) -> list:
        if k in seen or k not in self.classes:
            return []
        out = [k]
        for b in self.classes[k].bases:
            t = self.cls_of(k[0], b)
            if t:
                out += self.mro(t, (*seen, k))
        return out

    def method(self, k: tuple[str, str], name: str) -> Fn | None:
        for m, q in self.mro(k):
            f = self.fns.get(f"{m}::{q}.{name}")
            if f:
                return f
        return None

    def _model(self, k: tuple[str, str]) -> None:
        """A class that is a table: its table name and attribute -> column."""
        name, cols, table = None, {}, False
        for m, q in self.mro(k)[::-1]:
            c = self.classes[(m, q)]
            for s in c.body:
                val = getattr(s, "value", None)
                t = s.targets[0] if isinstance(s, ast.Assign) else s.target if isinstance(s, ast.AnnAssign) else None
                if not isinstance(t, ast.Name):
                    continue
                if t.id == "__tablename__":
                    if (m, q) == k:
                        name = val.value if isinstance(val, ast.Constant) else self._const(val) or name
                    continue
                call = _attr(val) if isinstance(val, ast.Call) else ""
                if call in ("Relationship", "relationship") or t.id.startswith("_") or t.id == "model_config":
                    continue
                if isinstance(s, ast.AnnAssign) or call in ("Column", "mapped_column"):
                    given = val.args[0].value if call in ("Column", "mapped_column") and val.args and isinstance(val.args[0], ast.Constant) and isinstance(val.args[0].value, str) else None
                    cols[t.id] = given or t.id
            if (m, q) == k:
                table = any(x.arg == "table" and getattr(x.value, "value", None) is True for x in c.keywords)
        if table and not name:
            name = k[1].split(".")[-1].lower()
        if name:
            self.models[k] = {"table": name.split(".")[-1], "cols": cols}

    def _const(self, e: ast.AST | None) -> str | None:
        nm = getattr(e, "id", None) or getattr(e, "attr", None)
        v = self._consts.get(nm) if nm else None
        return next(iter(v)) if v and len(v) == 1 else None

    # ------------------------------------------------------------------ what an expression is
    def ctor(self, mod: str, e: ast.AST) -> tuple | None:
        e = e.value if isinstance(e, ast.Subscript) else e  # MongoClient[dict[str, Any]](...)
        d = self.dotted(mod, e)
        if not d:
            return None
        if d.startswith(("langgraph.store.", "langgraph.checkpoint.", "langgraph.config.get_store", "langgraph.runtime.Runtime", "langgraph_checkpoint")):
            nm = next((x for x in d.split(".")[::-1][:2] if x[:1].isupper() or x == "get_store"), "")
            return ("rt",) if nm == "Runtime" else ("saver", "store") if nm.endswith("Store") or nm == "get_store" else ("saver", "ck") if nm.endswith("Saver") else None
        top, last = d.split(".")[0], d.rsplit(".", 1)[-1]
        for base, names in CLIENTS.items():
            if d == base or d.startswith(base + "."):
                for part in d.split(".")[::-1][:2]:
                    if part in names:
                        k = names[part]
                        return ("coll", "mem0", "memories", "vec") if k == "mem0" else ("coll", k[:-4], None) if k.endswith(".any") and k != "blob.any" else (k,)
        if top in SQL_CTORS and (last in CONNECT or any(x in CONNECT for x in d.split("."))):
            return "sql", SQL_CTORS[top]
        if top.startswith("langchain"):  # Chroma(...), Chroma.from_documents(...)
            v = next((x for x in d.split(".")[::-1][:2] if x in VECTORS), None)
            return ("vec", v) if v else None
        return None

    def ann(self, mod: str, a: ast.AST | None, depth: int = 0) -> tuple | None:
        """The type an annotation names (``Annotated[Session, Depends(get_db)]``, ``Redis | None``)."""
        if a is None or depth > 4:
            return None
        if isinstance(a, ast.Constant) and isinstance(a.value, str):
            try:
                a = ast.parse(a.value, mode="eval").body
            except SyntaxError:
                return None
        if isinstance(a, ast.BinOp):
            return self.ann(mod, a.left, depth + 1) or self.ann(mod, a.right, depth + 1)
        if isinstance(a, ast.Subscript):
            head = _attr(a.value)
            items = a.slice.elts if isinstance(a.slice, ast.Tuple) else [a.slice]
            if head in ("list", "List", "Sequence", "Iterable", "dict", "Dict", "set", "type", "Type", "Callable"):
                return None
            if head not in ("Annotated", "Optional", "Union", "Final", "ClassVar"):  # Collection[dict[str, Any]]
                return self.ann(mod, a.value, depth + 1) or next((t for x in items if (t := self.ann(mod, x, depth + 1))), None)
            for x in items:
                got = self.typ_of_depends(mod, x) or self.ann(mod, x, depth + 1)
                if got:
                    return got
            return None
        if isinstance(a, ast.Name):
            st = self.p.lookup(mod, a.id)
            if st and isinstance(st[1], ast.Assign):  # SessionDep = Annotated[Session, Depends(get_db)]
                return self.ann(st[0], st[1].value, depth + 1)
        k = self.cls_of(mod, a)
        if k:
            return ("row", k) if k in self.models else ("inst", k)
        return self.ctor(mod, a)

    def typ_of_depends(self, mod: str, e: ast.AST) -> tuple | None:
        if isinstance(e, ast.Call) and _attr(e) == "Depends" and e.args:
            f = self.fn_of(mod, e.args[0])
            return self.returns(f) if f else None
        return None

    def fn_of(self, mod: str, e: ast.AST) -> Fn | None:
        got = self.p.resolve(mod, e) if isinstance(e, (ast.Name, ast.Attribute)) else None
        if got and isinstance(got[1], FN):
            for f in self.byname.get(got[1].name, ()):
                if f.mod == got[0] and f.node is got[1]:
                    return f
        return None

    def returns(self, f: Fn, depth: int = 0) -> tuple | None:
        if f.id in self._ret:
            return self._ret[f.id]
        self._ret[f.id] = None
        r = f.node.returns
        if isinstance(r, ast.Subscript) and _attr(r.value) in ("AsyncGenerator", "Generator", "AsyncIterator", "Iterator"):
            r = r.slice.elts[0] if isinstance(r.slice, ast.Tuple) else r.slice
        got = self.ann(f.mod, r)
        if not got:
            sc = self.scope(f)
            for n in _own(f.node):
                self.bind(sc, n)
                if isinstance(n, (ast.Return, ast.Yield)) and n.value is not None:
                    got = resources.both(got, self.typ(sc, n.value)) if not got or got[0] == "model" else got
        self._ret[f.id] = got
        return got

    def returns_at(self, sc: Scope, f: Fn, e: ast.Call) -> tuple | None:
        """What a call gives back. ``get_collection("orders")``: the name comes from the arguments of this call."""
        got = self.returns(f)
        if got and got[0] == "model" and self._deep < 3 and _every(f):  # get_llm("gpt-4o"): the name is the caller's
            to, a, ty = self.bound(sc, f, e) or self.scope(f), f.node.args, None
            dflt = dict(zip([x.arg for x in [*a.posonlyargs, *a.args]][::-1], a.defaults[::-1])) | {x.arg: d for x, d in zip(a.kwonlyargs, a.kw_defaults) if d is not None}
            ps = _params(f)
            told = {*ps[: len(e.args)], *(k.arg for k in e.keywords)}
            for nm, d in dflt.items():
                if nm not in told:
                    to.strs[nm] = self.text(self.scope(self.fns[f"{f.mod}::"]), d) or ("param", nm)
            self._deep += 1
            try:
                for n in _own(f.node):
                    self.bind(to, n)
                    if isinstance(n, (ast.Return, ast.Yield)) and n.value is not None:
                        ty = resources.both(ty, self.typ(to, n.value))
            finally:
                self._deep -= 1
            return ty or got
        if self._deep > 3 or (got and not (got[0] in ("coll", "supa.q") and got[1 if got[0] == "supa.q" else 2] is None)):
            return got
        if not got and not any(isinstance(v, (ast.Name, ast.Attribute)) and (self.typ(sc, v) or ("inst",))[0] not in ("inst", "row") for v in [*e.args, *(k.value for k in e.keywords)]):
            return None  # no client goes in: none comes out
        to = self.bound(sc, f, e)
        if not to:
            return got
        self._deep += 1
        try:
            for n in _own(f.node):
                self.bind(to, n)
                if isinstance(n, (ast.Return, ast.Yield)) and n.value is not None:
                    t = self.typ(to, n.value)
                    if t:
                        return t
        finally:
            self._deep -= 1
        return got

    def bound(self, sc: Scope, f: Fn, e: ast.Call) -> Scope | None:
        """The scope of ``f`` with the texts and clients this call passes; None when it passes none."""
        a = f.node.args
        names = [x.arg for x in [*a.posonlyargs, *a.args]]
        if f.cls and names[:1] in (["self"], ["cls"]):
            names = names[1:]
        given = dict(zip(names, e.args)) | {k.arg: k.value for k in e.keywords if k.arg}
        to, hit = self.scope(f), False
        for nm, v in given.items():
            s, t = self.text(sc, v), self.typ(sc, v)
            if isinstance(s, str) or (isinstance(s, tuple) and s[0] == "any"):
                to.strs[nm], hit = s, True
            if t:
                to.vars[nm], hit = t, True
        return to if hit else None

    def said(self, sc: Scope, e: ast.Call, depth: int):
        """The text a project function returns for this call (``cache_key("user", id)`` -> ``user:*``)."""
        f = [x for x in self.callee(sc, e.func) if x.name != "__init__"]
        if len(f) != 1 or self._deep > 2 or f[0].node.args.vararg or not self.texty(f[0]):
            return None
        self._deep += 1
        try:
            to = self.bound(sc, f[0], e) or self.scope(f[0])
            out: list[str] = []
            for n in _own(f[0].node):
                self.bind(to, n)
                if isinstance(n, ast.Return) and n.value is not None:
                    s = self.text(to, n.value, depth + 1)
                    if s is None and isinstance(n.value, ast.IfExp):
                        w = self.words(to, n.value)
                        s = ("any", w) if w else None
                    if isinstance(s, str):
                        out.append(s)
                    elif isinstance(s, tuple) and s[0] == "any":
                        out += s[1]
                    else:
                        return None
        finally:
            self._deep -= 1
        out = list(dict.fromkeys(out))
        return out[0] if len(out) == 1 else ("any", out) if 1 < len(out) < 9 else None

    def texty(self, f: Fn) -> bool:
        """A small function that can give back a text the code spells out."""
        if f.id not in self._texty:
            r = [n.value for n in _own(f.node) if isinstance(n, ast.Return)]
            self._texty[f.id] = len(f.node.body) < 12 and bool(r) and all(
                isinstance(v, (ast.Constant, ast.JoinedStr, ast.Name, ast.IfExp, ast.BinOp, ast.Attribute)) and not (isinstance(v, ast.Constant) and not isinstance(v.value, str)) for v in r)
        return self._texty[f.id]

    def made(self, k: tuple[str, str]) -> dict[str, object]:
        """What the constructor's arguments are, when every place that makes the class gives the same text."""
        if k in self._made:
            return self._made[k]
        self._made[k] = {}
        init = self.method(k, "__init__")
        if not init:
            return {}
        a = init.node.args
        names = [x.arg for x in [*a.posonlyargs, *a.args]][1:]
        dflt = dict(zip(names[::-1], a.defaults[::-1])) | {x.arg: d for x, d in zip(a.kwonlyargs, a.kw_defaults) if d is not None}
        seen: dict[str, list] = collections.defaultdict(list)
        kinds: dict[str, list] = collections.defaultdict(list)
        sites = [(f, c) for f, c in self._calls.get(k[1].split(".")[-1], ()) if self.cls_of(f.mod, c.func) == k]
        for f, c in sites:
            sc = self.at(f, c)
            given = dict(zip(names, c.args)) | {x.arg: x.value for x in c.keywords if x.arg}
            for nm in given:
                kinds[nm].append(self.typ(sc, given[nm]))
            for nm in {*names, *(x.arg for x in a.kwonlyargs)}:
                seen[nm].append(self.text(sc, given[nm]) if nm in given else self.text(self.scope(self.fns[f"{init.mod}::"]), dflt.get(nm)))
        self._made[k] = {nm: v[0] for nm, v in seen.items() if len({str(x) for x in v}) == 1 and isinstance(v[0], str)}
        self._madet[k] = {nm: v[0] for nm, v in kinds.items() if v[0] and v[0][0] in ("coll", "mongo.db", "sdk", "web", "saver") and all(x == v[0] for x in v)}
        for nm, v in kinds.items():  # Agent(llm): any of the models it is made with
            if any(x and x[0] == "model" for x in v):
                self._madet[k][nm] = functools.reduce(resources.both, [x for x in v if x and x[0] == "model"])
        return self._made[k]

    def sites(self, f: Fn, name: str | None, raw: bool = False) -> list:
        """What the callers give a parameter: [(scope of the caller, expression)]; ``raw`` keeps the call: (scope, (call, expression))."""
        key = (f.id, name, raw)
        if key in self._site:
            return self._site[key]
        out = self._site[key] = []
        if not isinstance(f.node, FN):
            return out
        a = f.node.args
        names = _params(f)
        i = names.index(name) if name in names else -1
        said = f.cls[1].split(".")[-1] if f.cls and f.name == "__init__" else f.name
        for g, c in self._calls.get(said, ())[:60]:
            if g is f:
                continue
            sc = self.at(g, c)
            if f not in self.callee(sc, c.func):
                continue
            e = _kw(c, name) or (c.args[i] if 0 <= i < len(c.args) and not isinstance(c.args[i], ast.Starred) else None) if name else None
            if e is not None or name is None:
                out.append((sc, (c, e) if raw else e))
        for g, c in self._calls.get("partial", ()) if name else ():  # partial(node, llm=llm)
            if c.args and self.fn_of(g.mod, c.args[0]) is f and _kw(c, name) is not None:
                out.append((self.at(g, c), (c, _kw(c, name)) if raw else _kw(c, name)))
        if not raw and name:
            d = dict(zip([x.arg for x in [*a.posonlyargs, *a.args]][::-1], a.defaults[::-1])) | {x.arg: d for x, d in zip(a.kwonlyargs, a.kw_defaults) if d is not None}
            if name in d and not (isinstance(d[name], ast.Constant) and d[name].value is None):
                out.append((self.scope(self.fns[f"{f.mod}::"]), d[name]))
        return out

    def given(self, f: Fn, name: str) -> tuple | None:
        """The model (web client, saver) the callers hand to a parameter."""
        key = (f.id, name)
        if key not in self._given:
            self._given[key] = got = None
            made = set()
            for sc, e in self.sites(f, name) if isinstance(f.node, FN) else ():
                t = self.typ(sc, e) if isinstance(e, (ast.Name, ast.Attribute, ast.Call, ast.BinOp)) else None
                got = resources.both(got, t) if t and t[0] in ("model", "sdk", "web", "saver") else got
                made |= {t} if t and t[0] == "inst" else set()
            self._given[key] = got or (made.pop() if len(made) == 1 else None)  # an object of the project, when every caller gives the same kind
        return self._given[key]

    def at(self, f: Fn, stop: ast.AST) -> Scope:
        """The scope of ``f`` as it is when ``stop`` runs."""
        sc = self.scope(f)
        i = _places(f.node).get(id(stop), 1 << 60)
        for j, n in _binds(f.node):
            if j >= i:
                break
            self.bind(sc, n)
        return sc

    def cattr(self, k: tuple[str, str], name: str) -> tuple | None:
        """``self.name``: from what any method (or the class body) assigns to it."""
        key = (k, name)
        if key in self._cattr:
            return self._cattr[key]
        self._cattr[key] = None
        got = None
        for m, q in self.mro(k):
            c = self.classes[(m, q)]
            for s in c.body:
                if isinstance(s, (ast.Assign, ast.AnnAssign)) and any(getattr(t, "id", None) == name for t in (s.targets if isinstance(s, ast.Assign) else [s.target])):
                    got = got or (self.typ(self.scope(self.fns[f"{m}::"]), s.value) if s.value else None) or self.ann(m, getattr(s, "annotation", None))
                if isinstance(s, FN):
                    if s.name == name and any(_attr(d) in ("property", "cached_property") for d in s.decorator_list):
                        got = got or self.returns(self.fns[f"{m}::{q}.{name}"])
                    hits = self._selfs(s).get(name)
                    if hits and not got and f"{m}::{q}.{s.name}" in self.fns:
                        sc = self.scope(self.fns[f"{m}::{q}.{s.name}"])
                        if s.name == "__init__":
                            sc.strs.update(self.made(k))
                            sc.vars.update(self._madet.get(k, {}))
                        for _j, n in _binds(s):
                            self.bind(sc, n)
                            if n in hits:
                                got = got or (self.typ(sc, n.value) if n.value is not None else None) or self.ann(m, getattr(n, "annotation", None))
            if got:
                break
        self._cattr[key] = got
        return got

    def scope(self, f: Fn) -> Scope:
        if f.qual == "":
            if f.mod not in self._mvars:
                self._mvars[f.mod] = {}
                sc = Scope(f, self._mvars[f.mod], {})
                for _j, n in _binds(f.node):
                    self.bind(sc, n)
            return Scope(f, dict(self._mvars[f.mod]), {})
        base = self.scope(f.outer) if f.outer else self.scope(self.fns[f"{f.mod}::"])
        sc = Scope(f, base.vars, base.strs)
        if f.outer:
            for _j, n in _binds(f.outer.node):
                self.bind(sc, n)
        a = f.node.args
        every = [*a.posonlyargs, *a.args, *a.kwonlyargs]
        dflt = dict(zip([x.arg for x in [*a.posonlyargs, *a.args]][::-1], a.defaults[::-1])) | {x.arg: d for x, d in zip(a.kwonlyargs, a.kw_defaults) if d is not None}
        for x in every:
            sc.vars.pop(x.arg, None)
            sc.strs[x.arg] = ("param", x.arg)
            t = self.ann(f.mod, x.annotation) or (self.typ_of_depends(f.mod, dflt[x.arg]) if x.arg in dflt else None)
            if t:
                sc.vars[x.arg] = t
        return sc

    def bind(self, sc: Scope, n: ast.AST) -> None:
        """What a statement gives a name: its type, its text, the rows it loops over."""
        self.steps += 1
        if isinstance(n, (ast.With, ast.AsyncWith)):
            for it in n.items:
                if isinstance(it.optional_vars, ast.Name):
                    t = self.typ(sc, it.context_expr)
                    if t:
                        sc.vars[it.optional_vars.id] = t
            return
        if isinstance(n, (ast.For, ast.AsyncFor, ast.comprehension)):
            if isinstance(n.target, ast.Name):
                sc.vars.pop(n.target.id, None)
                words = self.words(sc, n.iter)
                sc.strs[n.target.id] = ("any", words) if words else None
                k = self.row_of(sc, n.iter)
                if k:
                    sc.vars[n.target.id] = ("row", k)
            return
        if isinstance(n, ast.AugAssign) and isinstance(n.target, ast.Name) and isinstance(n.op, ast.Add):
            a, b = sc.strs.get(n.target.id), self.text(sc, n.value)
            if isinstance(a, str):
                sc.strs[n.target.id] = a + "\x02" + (b if isinstance(b, str) else f" {HOLE} ")
            return
        if isinstance(n, ast.NamedExpr):
            tg, val = [n.target], n.value
        elif isinstance(n, (ast.Assign, ast.AnnAssign)) and n.value is not None:
            tg, val = n.targets if isinstance(n, ast.Assign) else [n.target], n.value
        else:
            return
        for t in tg:
            if not isinstance(t, ast.Name):
                continue
            old = sc.strs.get(t.id)
            s = self.text(sc, val)
            sc.strs[t.id] = s
            if s is None and isinstance(val, (ast.IfExp, ast.BoolOp)):
                w = self.words(sc, val)
                sc.strs[t.id] = ("any", w) if w else None
            ty = self.typ(sc, val) or self.ann(sc.fn.mod, getattr(n, "annotation", None))
            if not ty and sc.strs[t.id] is None:
                k = self.row_of(sc, val)
                ty = ("row", k) if k else None
            if ty:
                sc.vars[t.id] = ty
            elif not (isinstance(val, ast.Constant) and val.value is None):
                sc.vars.pop(t.id, None)
            else:
                sc.strs[t.id] = old if isinstance(old, str) else None

    def words(self, sc: Scope, e: ast.AST) -> list[str]:
        """Every text a name can be when it comes from a list / dict / either side written in the code."""
        if isinstance(e, (ast.List, ast.Tuple, ast.Set)):
            got = [self.text(sc, x) for x in e.elts]
            return got if got and all(isinstance(x, str) and HOLE not in x for x in got) else []
        if isinstance(e, ast.BinOp) and isinstance(e.op, ast.Add):
            a, b = self.words(sc, e.left), self.words(sc, e.right)
            return a + b if a and b else []
        if isinstance(e, ast.Call) and _attr(e) in ("scan_iter", "keys") and (_kw(e, "match") or e.args):  # for key in r.scan_iter(match="x:*")
            s = self.text(sc, _kw(e, "match") or e.args[0])
            return [s] if isinstance(s, str) else []
        if isinstance(e, ast.Dict):
            got = [self.text(sc, x) for x in e.keys if x is not None]
            return got if got and all(isinstance(x, str) for x in got) else []
        if isinstance(e, ast.IfExp):
            return self.words(sc, ast.List([e.body, e.orelse]))
        if isinstance(e, ast.Attribute):  # settings.TABLES, given once in the project
            got = self.p.resolve(sc.fn.mod, e)
            if got and isinstance(getattr(got[1], "value", None), (ast.List, ast.Tuple, ast.Set, ast.Dict)) and f"{got[0]}::" in self.fns:
                return self.words(self.scope(self.fns[f"{got[0]}::"]), got[1].value)
            v = self._lists.get(e.attr, [])
            return self.words(sc, v[0]) if len(v) == 1 else []
        if isinstance(e, ast.Name):
            st = self.p.lookup(sc.fn.mod, e.id)
            if st and isinstance(st[1], (ast.Assign, ast.AnnAssign)) and isinstance(st[1].value, (ast.List, ast.Tuple, ast.Set, ast.Dict)):
                return self.words(self.scope(self.fns[f"{st[0]}::"]) if f"{st[0]}::" in self.fns else sc, st[1].value)
        return []

    def kls(self, sc: Scope, e: ast.AST) -> tuple[str, str] | None:
        """The class an expression names; ``cls`` in a class method is the class it is in."""
        return self.own_cls(sc.fn) if isinstance(e, ast.Name) and e.id == "cls" else self.cls_of(sc.fn.mod, e)

    def row_of(self, sc: Scope, e: ast.AST) -> tuple | None:
        """The one table class an expression speaks of (``session.query(User).first()``, ``result`` of ``select(User)``)."""
        found = set()
        for n in _all(e):
            if isinstance(n, ast.Name):
                t = sc.vars.get(n.id)
                if t and t[0] == "row":
                    found.add(t[1])
                    continue
                k = self.kls(sc, n)
                if k in self.models:
                    found.add(k)
            elif isinstance(n, ast.Attribute):
                k = self.kls(sc, n)
                if k in self.models:
                    found.add(k)
            elif isinstance(n, ast.Call) and not isinstance(n.func, ast.Name) and not found:
                f = self.callee(sc, n.func)
                r = self.returns(f[0]) if len(f) == 1 else None
                if r and r[0] == "row":
                    found.add(r[1])
        return found.pop() if len(found) == 1 else None

    def typ(self, sc: Scope, e: ast.AST | None, depth: int = 0) -> tuple | None:
        e = _bare(e)
        if e is None or depth > 8:
            return None
        mod = sc.fn.mod
        if isinstance(e, ast.Name):
            if e.id in sc.vars:
                return sc.vars[e.id]
            if e.id in ("self", "cls"):
                k = self.own_cls(sc.fn)
                return ("inst", k) if k else None
            if sc.strs.get(e.id) == ("param", e.id):
                o = sc.fn
                while o and o.qual and e.id not in _every(o):
                    o = o.outer
                return self.given(o, e.id) if o and o.qual else None
            if (mod, e.id) in self._globals and self._deep < 4:  # _engine = None, filled by a function
                self._deep += 1
                try:
                    f, n = self._globals[(mod, e.id)][0]
                    return self.typ(self.at(f, n), n.value, depth + 1)
                finally:
                    self._deep -= 1
            st = self.p.lookup(mod, e.id)
            if st and isinstance(st[1], (ast.Assign, ast.AnnAssign)) and st[0] != mod and f"{st[0]}::" in self.fns:
                nm = next((t.id for t in (st[1].targets if isinstance(st[1], ast.Assign) else [st[1].target]) if isinstance(t, ast.Name)), None)
                return self.scope(self.fns[f"{st[0]}::"]).vars.get(nm)
            return None
        if isinstance(e, ast.BoolOp):
            return next((t for t in (self.typ(sc, v, depth + 1) for v in e.values) if t), None)
        if isinstance(e, ast.IfExp):
            return resources.both(self.typ(sc, e.body, depth + 1), self.typ(sc, e.orelse, depth + 1))
        if isinstance(e, ast.BinOp) and isinstance(e.op, ast.BitOr):  # prompt | llm | parser
            t = [x for x in (self.typ(sc, e.left, depth + 1), self.typ(sc, e.right, depth + 1)) if x and x[0] == "model"]
            return functools.reduce(resources.both, t) if t else None
        if isinstance(e, ast.Dict):  # MODELS = {"fast": ChatOpenAI(...), "smart": ...}
            t = [x for v in e.values[:12] if isinstance(v, (ast.Call, ast.Name)) and (x := self.typ(sc, v, depth + 1)) and x[0] == "model"]
            return functools.reduce(resources.both, t) if t else None
        if isinstance(e, ast.Attribute):
            src = self.p._imports(mod).get(e.value.id) if isinstance(e.value, ast.Name) else None
            if src:
                tm = f"{src[0]}.{src[1]}" if src[1] else src[0]
                if f"{tm}::" in self.fns:
                    return self.scope(self.fns[f"{tm}::"]).vars.get(e.attr)
            b = self.typ(sc, e.value, depth + 1)
            if not b:
                return None
            if b[0] == "inst":
                return self.cattr(b[1], e.attr)
            if b[0] == "sdk":
                return (*b[:6], (*b[6], e.attr))
            if b[0] == "rt":
                return ("saver", "store") if e.attr == "store" else None
            if b[0] == "mongo.client":
                return ("mongo.db",)
            if b[0] == "mongo.db":
                return "coll", "mongo", e.attr
            if b[0] == "coll" and b[1] == "mongo" and e.attr == "database":
                return ("mongo.db",)
            if b[0] == "sql":
                return b
            return None
        if isinstance(e, ast.Subscript):
            b = self.typ(sc, e.value, depth + 1)
            if b and b[0] == "mongo.client":
                return ("mongo.db",)
            if b and b[0] == "mongo.db":
                return "coll", "mongo", self.name(sc, e.slice)
            return b if b and b[0] == "model" else None
        if not isinstance(e, ast.Call):
            return None
        got = self.ctor(mod, e.func)
        if got:
            if got[0] == "search":
                return "coll", "search", self.name(sc, _kw(e, "index_name") or (e.args[1] if len(e.args) > 1 else None))
            if got[0] == "blob.any":
                return "coll", "blob", self.name(sc, _kw(e, "container_name"))
            if got[0] == "vec":
                v = self.vector(sc, e, got[1])
                self.embedding(sc, e, v)
                return v
            return got
        got = resources.made(self, sc, e, depth)
        if got:
            if got[0] == "model" and got[4]:
                for key in got[1]:
                    row = {"key": key, "via": got[4], "fnid": sc.fn.id, "tools": list(got[2]), "out": got[3]}
                    if row not in self.agents:
                        self.agents.append(row)
            return got
        k = self.kls(sc, e.func)
        if k:
            return ("row", k) if k in self.models else ("inst", k)
        if isinstance(e.func, ast.Attribute):
            a = e.func.attr
            b = self.inner(self.typ(sc, e.func.value, depth + 1), a)
            if b and b[0] in ("model", "sdk"):
                return resources.chained(self, sc, e, b)
            if b and b[0] in ("web", "saver", "rt"):
                return b if b[0] == "saver" and a in ("from_conn_string", "__enter__", "__aenter__", "enter_context") else None
            if b:
                arg = e.args[0] if e.args else None
                if b[0] == "mongo.client" and a in ("get_database", "get_default_database"):
                    return ("mongo.db",)
                if b[0] == "mongo.db" and a in ("get_collection", "create_collection"):
                    return "coll", "mongo", self.name(sc, arg or _kw(e, "name"))
                if b[0] == "cosmos.client" and a.startswith(("get_database", "create_database")):
                    return ("cosmos.db",)
                if b[0] == "cosmos.db" and a.startswith(("get_container", "create_container")):
                    return "coll", "cosmos", self.name(sc, arg or _kw(e, "container", "id"))
                if b[0] == "blob.svc" and a in ("get_container_client", "get_blob_client", "create_container"):
                    return "coll", "blob", self.name(sc, _kw(e, "container", "name") or arg)
                if b[0] == "coll" and b[1] == "blob" and a == "get_blob_client":
                    return b
                if b[0] == "coll" and b[1] == "vec" and a == "as_retriever":
                    return b
                if b[0] == "supa" and a in ("table", "from_"):
                    return "supa.q", self.name(sc, arg)
                if a == "with_options" and b[0] in ("coll", "mongo.db", "mongo.client") or b[0] == "redis" and a in ("pipeline", "client"):
                    return b
                if b[0] == "redis":
                    return None  # an answer, not the client
                if b[0] in ("supa.q", "supa", "sql") and a not in ("get", "hget", "fetchone", "fetchall", "fetch", "fetchrow", "fetchval"):
                    return b
                if b[0] == "sql":
                    return None
        f = self.callee(sc, e.func)
        if len(f) == 1:
            return self.returns_at(sc, f[0], e)
        if isinstance(e.func, ast.Name) and e.func.id in sc.vars and sc.vars[e.func.id][0] == "sql":  # SessionLocal()
            return sc.vars[e.func.id]
        t = self.typ(sc, e.func, depth + 1) if isinstance(e.func, (ast.Name, ast.Attribute)) else None
        return t if t and t[0] == "sql" else None

    def vector(self, sc: Scope, e: ast.Call, cls: str) -> tuple:
        kind = VECTORS[cls]
        coll = _kw(e, "collection")
        t = self.typ(sc, coll) if coll is not None else None
        if t and t[0] == "coll":
            return t[0], t[1], t[2], "vec"
        nm = self.name(sc, _kw(e, "collection_name", "index_name", "table_name", "index", "namespace"))
        nm = nm.rsplit(".", 1)[-1] if isinstance(nm, str) and _kw(e, "namespace") is not None and cls.startswith("Mongo") else nm
        return "coll", kind, nm, "vec"

    def embedding(self, sc: Scope, e: ast.Call, v: tuple) -> None:
        """The embedding model a vector store is made with: it runs at each search and each add."""
        x = _kw(e, "embedding", "embeddings", "embedding_function", "embed") or next((a for a in e.args[:3] if (self.typ(sc, a) or ("",))[0] == "model"), None)
        t = self.typ(sc, x) if x is not None else None
        for key in t[1] if t and t[0] == "model" else ():
            row = {"key": key, "kind": v[1], "table": v[2]}
            if row not in self.embeds:
                self.embeds.append(row)

    def own_cls(self, f: Fn | None) -> tuple | None:
        while f:
            if f.cls:
                return f.cls
            f = f.outer
        return None

    def name(self, sc: Scope, e: ast.AST | None):
        """The text of a name argument (a tuple when it is one of several), None when it is decided at run time."""
        s = self.text(sc, e) if e is not None else None
        if isinstance(s, tuple) and s[0] == "any" and len(s[1]) < 40:
            return tuple(x.strip("./") for x in s[1])
        return s.strip("./") or None if isinstance(s, str) and HOLE not in s and "\x00" not in s else None

    def text(self, sc: Scope, e: ast.AST | None, depth: int = 0):
        """The text an expression is: str (with HOLE where a part is not known), ("param", name), or None."""
        e = _bare(e)
        if e is None or depth > 8:
            return None
        if isinstance(e, ast.Constant):
            return e.value if isinstance(e.value, str) else None
        if isinstance(e, ast.Name):
            if e.id in sc.strs:
                return sc.strs[e.id]
            st = self.p.lookup(sc.fn.mod, e.id)
            if st and isinstance(st[1], (ast.Assign, ast.AnnAssign)) and st[1].value is not e:
                home = self.fns.get(f"{st[0]}::")
                return self.text(Scope(home, {}, {}), st[1].value, depth + 1) if home else None
            return None
        if isinstance(e, ast.Attribute):
            got = self.p.resolve(sc.fn.mod, e)
            if got and isinstance(got[1], ast.Constant) and isinstance(got[1].value, str):
                return got[1].value
            if isinstance(getattr(got and got[1], "value", None), ast.Constant):
                v = got[1].value.value
                return v if isinstance(v, str) else None
            me = isinstance(e.value, ast.Name) and e.value.id in ("self", "cls")
            t = None if me else self.typ(sc, e.value)
            k = self.own_cls(sc.fn) if me else t[1] if t and t[0] == "inst" else None
            if k:
                for m, q in self.mro(k):  # settings.COLLECTION: str = "orders", an environment variable can change it
                    for st in self.classes[(m, q)].body:
                        if isinstance(st, ast.AnnAssign) and getattr(st.target, "id", None) == e.attr and any("Settings" in _attr(b) for b in self.classes[(m, q)].bases):
                            v = st.value
                            v = (_kw(v, "default") or (v.args[0] if v.args else None)) if isinstance(v, ast.Call) and _attr(v) == "Field" else v
                            s = self.text(self.scope(self.fns[f"{m}::"]), v, depth + 1) if v is not None else None
                            if isinstance(s, str):
                                self.soft.add(s)
                            return s
                if me and isinstance(self.made(k).get(e.attr), str):
                    return self.made(k)[e.attr]
                for m, q in self.mro(k) if k else ():
                    vals = set(self._sets((m, q)).get(e.attr, ()))
                    if vals:
                        v = vals.pop() if len(vals) == 1 else None
                        return v if isinstance(v, str) else None
            return None
        if isinstance(e, ast.JoinedStr):
            out = ""
            for v in e.values:
                if isinstance(v, ast.Constant):
                    out += str(v.value)
                    continue
                s = self.text(sc, v.value, depth + 1)
                if isinstance(s, tuple) and s[0] == "any":
                    s = "\x00" + "\x01".join(s[1]) + "\x00"
                out += s if isinstance(s, str) else HOLE
            return out
        if isinstance(e, ast.BinOp) and isinstance(e.op, ast.Add):
            a, b = self.text(sc, e.left, depth + 1), self.text(sc, e.right, depth + 1)
            return a + (b if isinstance(b, str) else f" {HOLE} ") if isinstance(a, str) else None
        if isinstance(e, ast.BoolOp) and isinstance(e.op, ast.Or) and len(e.values) == 2:  # os.getenv("X") or "x"
            a, b = self.text(sc, e.values[0], depth + 1), self.text(sc, e.values[1], depth + 1)
            return a if a is not None else b
        if isinstance(e, ast.BinOp) and isinstance(e.op, ast.Mod):
            return self.text(sc, e.left, depth + 1)
        if isinstance(e, ast.Call):
            a = _attr(e)
            if re.fullmatch(r"(os\.)?getenv|(os\.)?environ\.get", ast.unparse(e.func)):
                s = self.text(sc, e.args[1], depth + 1) if len(e.args) > 1 else None
                if isinstance(s, str):
                    self.soft.add(s)
                return s
            if a in ("text", "SQL", "dedent", "cleandoc", "literal_column", "TextClause") and e.args:
                return self.text(sc, e.args[0], depth + 1)
            if isinstance(e.func, ast.Attribute):
                if a in ("strip", "bindparams", "lstrip", "rstrip"):
                    return self.text(sc, e.func.value, depth + 1)
                if a == "join" and e.args and isinstance(e.args[0], (ast.List, ast.Tuple)):
                    sep, parts = self.text(sc, e.func.value), [self.text(sc, x, depth + 1) for x in e.args[0].elts]
                    return sep.join(x if isinstance(x, str) else HOLE for x in parts) if isinstance(sep, str) else None
                if a == "format":
                    base = self.text(sc, e.func.value, depth + 1)
                    if not isinstance(base, str):
                        return None

                    def arg(x):
                        x = x.args[0] if isinstance(x, ast.Call) and _attr(x) in ("Identifier", "SQL", "Literal") and x.args else x
                        s = self.text(sc, x, depth + 1)
                        s = "\x00" + "\x01".join(s[1]) + "\x00" if isinstance(s, tuple) and s[0] == "any" else s
                        return s if isinstance(s, str) else HOLE

                    for x in e.args:
                        base = re.sub(r"\{\d*\}", lambda _m, v=arg(x): v, base, count=1)
                    for k in e.keywords:
                        if k.arg:
                            base = base.replace("{" + k.arg + "}", arg(k.value))
                    return re.sub(r"\{\w*\}", HOLE, base)
            return self.said(sc, e, depth)
        return None

    # ------------------------------------------------------------------ which function a reference is
    def callee(self, sc: Scope, f: ast.AST) -> list[Fn]:
        mod = sc.fn.mod
        if isinstance(f, ast.Name):
            o = sc.fn
            while o:  # a function defined inside this one or around it
                g = self.fns.get(f"{mod}::{o.qual}.{f.id}") if o.qual else None
                if g:
                    return [g]
                o = o.outer
            g = self.fn_of(mod, f)
            if g:
                return [g]
            k = self.cls_of(mod, f)
            if k:
                return [m for m in (self.method(k, "__init__"), self.method(k, "__call__")) if m]
            return []
        if not isinstance(f, ast.Attribute):
            return []
        g = self.fn_of(mod, f)
        if g and not g.cls:
            return [g]
        b = f.value
        k = None
        if isinstance(b, ast.Name) and b.id in ("self", "cls"):
            k = self.own_cls(sc.fn)
        elif isinstance(b, ast.Call) and getattr(b.func, "id", "") == "super":
            me = self.own_cls(sc.fn)
            for m in self.mro(me)[1:] if me else ():
                h = self.fns.get(f"{m[0]}::{m[1]}.{f.attr}")
                if h:
                    return [h]
            return []
        else:
            k = self.cls_of(mod, b)
            if not k:
                t = self.typ(sc, b)
                k = t[1] if t and t[0] == "inst" else None
                if t and t[0] != "inst":
                    return []  # a client's own method
        if k:
            got = [m for m in [self.method(k, f.attr)] if m]
            got += [m for c in self.behind(k) if (m := self.method(c, f.attr)) and m not in got]
            todo, seen = [k], set()
            while todo:  # a base class calling what its subclasses define
                for s in self.subs.get(todo.pop(), ()):
                    if s not in seen:
                        seen.add(s)
                        todo.append(s)
                        m = self.fns.get(f"{s[0]}::{s[1]}.{f.attr}")
                        if m:
                            got.append(m)
            return got
        # an object nothing types: only a method name that exists once in the project, long enough to be its own
        same = self.byname.get(f.attr, ())
        return list(same) if len(same) == 1 and same[0].cls and "_" in f.attr.strip("_") else []

    def inner(self, t: tuple | None, name: str) -> tuple | None:
        """An object that hands what it does not know to the one inside (``def __getattr__(self, n): return getattr(self._llm, n)``) is that one."""
        if not t or t[0] != "inst" or self.method(t[1], name):
            return t
        if t[1] not in self._inner:
            self._inner[t[1]] = None
            f = self.method(t[1], "__getattr__")
            c = next((n for n in _own(f.node) if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "getattr" and len(n.args) > 1 and isinstance(n.args[0], ast.Attribute)), None) if f else None
            got = self.typ(self.scope(f), c.args[0]) if c else None
            self._inner[t[1]] = got if got and got[0] in ("model", "sdk", "web") else None
        return self._inner[t[1]] or t

    def behind(self, k: tuple[str, str]) -> list:
        """The classes a Protocol stands for: what the functions declared to return it make."""
        if k not in self._impl:
            self._impl[k] = got = []
            if any(_attr(b.value if isinstance(b, ast.Subscript) else b) == "Protocol" for b in self.classes[k].bases):
                for f in self.fns.values():
                    if isinstance(f.node, FN) and f.node.returns is not None and self.cls_of(f.mod, f.node.returns) == k:
                        for n in _own(f.node):
                            c = self.cls_of(f.mod, n.value.func) if isinstance(n, ast.Return) and isinstance(n.value, ast.Call) else None
                            if c and c != k and c not in got:
                                got.append(c)
        return self._impl[k]

    # ------------------------------------------------------------------ reading
    def run(self) -> None:
        todo = sorted(self.fns.values(), key=lambda f: not self.near(f.mod))  # what speaks to a database, a model or the web comes first
        for i, f in enumerate(todo):
            if self.steps > STEPS:
                self.partial = True
                self.left = sorted({self.p.rel(g.mod) for g in todo[i:]})
                break
            try:
                self.read(f)
            except RecursionError:
                self.unknown.append({"why": "parse", "file": self.p.rel(f.mod), "line": f.line})
        for _ in range(3):  # a helper that runs the SQL it is given: read its callers' SQL
            new = {k: v for k, v in self.sinks.items() if k not in getattr(self, "_done", {})}
            if not new:
                break
            self._done = dict(self.sinks)
            self._called = getattr(self, "_called", set())
            for f in todo:
                if self.steps > 2 * STEPS:
                    self.partial = True
                    break
                if any(isinstance(n, ast.Call) and _attr(n) in {self.fns[k].name for k in new} for n in _own(f.node)):
                    self.through(f, new)
        self.dynamic_savers()
        for k in self.sinks:
            if k in self._sure and k not in getattr(self, "_called", set()):
                f = self.fns[k]
                self.unknown.append({"why": "sql", "file": self.p.rel(f.mod), "line": f.line})

    def near(self, mod: str) -> bool:
        """The file itself imports a database, model or web library."""
        return any((b or a or "").split(".")[0] in FIRST or (b or "").startswith(("langgraph.checkpoint", "langgraph.store")) for b, a in self.p._imports(mod).values())

    def dynamic_savers(self) -> None:
        """``getattr(import_module(...), "AsyncPostgresSaver")``: the class is only named as text."""
        have = {s["cls"].removeprefix("Async") for s in self.savers}
        for m in self.mods:
            for n in _all(self.p.trees[m]):
                v = n.value if isinstance(n, ast.Constant) and isinstance(n.value, str) else ""
                k = v.removeprefix("Async")
                if k in SAVERS and k not in have and not isinstance(getattr(n, "up", None), ast.Expr):
                    have.add(k)
                    sv = SAVERS[k]
                    self.savers.append({"cls": v, "file": self.p.rel(m), "line": n.lineno, "fn": f"{m}::", "kind": sv[0], "tables": list(sv[1]), "how": sv[2], "guess": True})

    def through(self, f: Fn, sinks: dict) -> None:
        sc = self.scope(f)
        for n in _own(f.node):
            self.bind(sc, n)
            if not isinstance(n, ast.Call):
                continue
            for g in self.callee(sc, n.func):
                if g.id not in sinks:
                    continue
                par, kind = sinks[g.id]
                names = [a.arg for a in [*g.node.args.posonlyargs, *g.node.args.args]]
                if g.cls and names[:1] in (["self"], ["cls"]):
                    names = names[1:]
                i = names.index(par) if par in names else -1
                e = _kw(n, par) or (n.args[i] if 0 <= i < len(n.args) else None)
                self._called.add(g.id)
                if e is not None:
                    self.sql_arg(sc, e, n, kind, sure=g.id in self._sure)

    def add(self, sc: Scope, kind: str, table: str | None, rw: str, n: ast.AST, cols=(), some: bool = False, drop: bool = False, cond=()) -> None:
        if isinstance(table, tuple):
            self.soft |= set(table) if len(table) > 1 and not self._each else set()
            for x in table:
                self.add(sc, kind, x, rw, n, cols, some, drop, cond)
            return
        if table is None and kind in SQL_KINDS:
            self.unknown.append({"why": "name", "kind": kind, "file": self.p.rel(sc.fn.mod), "line": n.lineno})
            return
        for one in ("read", "write") if rw == "both" else (rw,):
            self.acc.append({"kind": kind, "table": table, "sch": self.sch, "rw": one, "cols": sorted({c for c in cols if c and HOLE not in c}), "some": some, "drop": drop, "op": _attr(n) if isinstance(n, ast.Call) else "",
                             "cond": sorted({c for c in cond if c and HOLE not in c and c != "*"}),
                             "fn": sc.fn.id, "file": self.p.rel(sc.fn.mod), "line": n.lineno})  # fmt: skip

    def sql_kind(self, sc: Scope, t: tuple | None) -> str:
        if t and t[0] == "sql" and t[1]:
            return t[1]
        here = {SQL_CTORS.get(b.split(".")[0]) for b, _ in self.p._imports(sc.fn.mod).values()} - {None, ""}
        if len(here) == 1:
            return here.pop()
        return next(iter(self.drivers)) if len(self.drivers) == 1 else "sql"

    def read(self, f: Fn) -> None:
        sc = self.scope(f)
        for n in _own(f.node):
            self.bind(sc, n)
            if isinstance(n, (ast.Name, ast.Attribute)) and isinstance(n.ctx, ast.Load):
                for g in self.callee(sc, n):
                    if g is not f:
                        f.calls.add(g.id)
            if isinstance(n, (ast.Assign, ast.AugAssign)):  # row.status = "done"
                for t in n.targets if isinstance(n, ast.Assign) else [n.target]:
                    if isinstance(t, ast.Attribute):
                        v = self.typ(sc, t.value) if isinstance(t.value, ast.Name) else None
                        if v and v[0] == "row" and t.attr in self.models[v[1]]["cols"]:
                            m = self.models[v[1]]
                            self.add(sc, self.sql_kind(sc, None), m["table"], "write", n, [m["cols"][t.attr]])
            if isinstance(n, ast.Call):
                self.call(sc, n)

    def sql_arg(self, sc: Scope, e: ast.AST, n: ast.Call, kind: str, sure: bool) -> None:
        q = self.text(sc, e)
        if isinstance(q, tuple) and q[0] == "param":
            o = sc.fn
            while o and o.qual and q[1] not in {a.arg for a in [*o.node.args.posonlyargs, *o.node.args.args, *o.node.args.kwonlyargs]}:
                o = o.outer
            if o and o.qual and (sc.vars.get(q[1]) or (None,))[0] != "row":
                self.sinks.setdefault(o.id, (q[1], kind))
                if sure:
                    self._sure.add(o.id)
            return
        if isinstance(q, tuple):
            for x in q[1]:
                self.sql(sc, x, n, kind)
        elif isinstance(q, str):
            self.sql(sc, q, n, kind)
        elif sure and not self.speaks_orm(sc, e):
            self.unknown.append({"why": "sql", "file": self.p.rel(sc.fn.mod), "line": n.lineno})

    def speaks_orm(self, sc: Scope, e: ast.AST, depth: int = 0) -> bool:
        if isinstance(e, ast.Name) and (sc.vars.get(e.id) or (None,))[0] == "row":
            return True
        if any(isinstance(x, ast.Call) and _attr(x) in ("select", "insert", "update", "delete", "exists", "func") for x in ast.walk(e)) or self.row_of(sc, e) is not None:
            return True
        if depth > 2:
            return False
        if isinstance(e, ast.Name):  # statement = select(A.id, B.id).join(B): written a few lines above
            return any(isinstance(n, ast.Assign) and any(getattr(t, "id", None) == e.id for t in n.targets) and self.speaks_orm(sc, n.value, depth + 1) for n in _own(sc.fn.node))
        return isinstance(e, ast.Call) and any(isinstance(n, ast.Return) and n.value is not None and self.speaks_orm(Scope(g, {}, {}), n.value, depth + 1) for g in self.callee(sc, e.func) for n in _own(g.node))

    def call(self, sc: Scope, n: ast.Call) -> None:
        a, mod = _attr(n), sc.fn.mod
        base = n.func.value if isinstance(n.func, ast.Attribute) else None
        t = self.inner(self.typ(sc, base), a) if base is not None else None
        self.connection(sc, n)
        resources.call(self, sc, n, a, t)
        if t and t[0] == "saver" and a in (LG_CK if t[1] == "ck" else LG_STORE):
            self.lg.append({"what": t[1], "rw": (LG_CK if t[1] == "ck" else LG_STORE)[a], "op": a, "fn": sc.fn.id, "file": self.p.rel(mod), "line": n.lineno})
        elif base is not None and t is None and n.args and a in LG_GRAPH and not self.callee(sc, n.func):
            self.lg.append({"what": "ck", "rw": LG_GRAPH[a], "op": a, "fn": sc.fn.id, "file": self.p.rel(mod), "line": n.lineno})
        elif base is not None and t is None and a in DELETES:
            self.lg.append({"what": "ck", "rw": "drop", "op": a, "fn": sc.fn.id, "file": self.p.rel(mod), "line": n.lineno})
        if a in EXECUTE and n.args and (base is not None or a.startswith("read_sql")):
            sure = bool(t and t[0] == "sql")
            self.sql_arg(sc, n.args[0], n, self.sql_kind(sc, t), sure)
        if a in ("select", "insert", "update", "delete", "query", "get", "exists"):
            self.orm(sc, n, a, t)
        if a in ("add", "delete", "merge", "add_all", "bulk_save_objects") and n.args and base is not None and (t is None or t[0] == "sql"):
            k = self.typ(sc, n.args[0]) if isinstance(n.args[0], (ast.Name, ast.Call)) else None
            k = k[1] if k and k[0] == "row" else self.row_of(sc, n.args[0]) if a in ("add_all", "bulk_save_objects") else None
            local = isinstance(base, ast.Name) and base.id in sc.strs and t is None and not isinstance(sc.strs[base.id], tuple)
            if k in self.models and not local:  # seen.add(row): a set of this function, not a session
                m = self.models[k]
                self.add(sc, self.sql_kind(sc, t), m["table"], "write", n, m["cols"].values() if a != "delete" else (), drop=a == "delete")
        if t and t[0] == "mongo.db" and a == "drop_collection" and n.args:
            self.add(sc, "mongo", self.name(sc, n.args[0]), "write", n, drop=True)
        elif t and t[0] == "coll":
            self.coll(sc, n, a, t)
        elif t and t[0] == "redis" and a in REDIS_R | REDIS_W | REDIS_RW and (n.args or _kw(n, "name", "key")):
            key = self.text(sc, n.args[0] if n.args else _kw(n, "name", "key"))
            keys = key[1] if isinstance(key, tuple) and key[0] == "any" else [key] if isinstance(key, str) else [None]
            for k in keys:
                k = re.sub(r"\x00[^\x00]*\x00", "*", k).replace(HOLE, "*") if k else None
                k = k if k and k.strip("*:") else None
                if k and len(keys) > 1 and not self._each:
                    self.soft.add(k)
                self.add(sc, "redis", k, "read" if a in REDIS_R else "write" if a in REDIS_W else "both", n, drop=a in ("delete", "unlink"))
        elif t and t[0] == "elastic" and a in ELASTIC_R | ELASTIC_W:
            at = _kw(n, "index")
            self.add(sc, "elastic", self.name(sc, at) if at is not None else None, "read" if a in ELASTIC_R else "write", n, drop=a.startswith("delete"))
        elif t and t[0] == "qdrant" and a in QDRANT_R | QDRANT_W:
            self.add(sc, "qdrant", self.name(sc, _kw(n, "collection_name") or (n.args[0] if n.args else None)), "read" if a in QDRANT_R else "write", n)
        elif t and t[0] == "supa.q" and a in SUPA_W | {"select"}:
            cols, some = _keys(n.args[0]) if n.args else ([], False)
            if a == "select":
                s = self.text(sc, n.args[0]) if n.args else "*"
                cols, some = ([c.strip().split(":")[-1] for c in s.split(",")], False) if isinstance(s, str) and "(" not in s else ([], True)
            self.add(sc, "postgres", t[1], "read" if a == "select" else "write", n, cols, some, a == "delete")
        if a in VEC_WRITE and base is not None and _attr(base) in VECTORS and self.ctor(mod, base):  # Chroma.from_documents(...)
            v = self.vector(sc, n, _attr(base))
            self.add(sc, v[1], v[2], "write", n)
        if a in ("create_sql_agent", "SQLDatabaseToolkit", "QuerySQLDataBaseTool", "QuerySQLDatabaseTool", "create_sql_query_chain", "SQLDatabaseChain"):
            self.unknown.append({"why": "llm", "file": self.p.rel(mod), "line": n.lineno})

    def coll(self, sc: Scope, n: ast.Call, a: str, t: tuple) -> None:
        kind, name = t[1], t[2]
        vec = len(t) > 3
        if vec:
            if a in VEC_READ | VEC_WRITE or (kind == "chroma" and a == "get"):
                self.add(sc, kind, name, "write" if a in VEC_WRITE else "read", n, drop=a in ("delete", "adelete", "delete_all"))
            return
        R, W, RW = {"mongo": (MONGO_R, MONGO_W, MONGO_RW), "cosmos": (COSMOS_R, COSMOS_W, ()), "blob": (BLOB_R, BLOB_W, ()), "search": (SEARCH_R, SEARCH_W, ())}[kind]
        if a not in R and a not in W and a not in RW:
            return
        cols: list = []
        some, cond = False, []
        if kind == "mongo" and a != "aggregate":
            for i, x in enumerate(n.args[:2]):
                c, s = _keys(x, self, sc)
                if not i and a.startswith(("update", "replace", "delete", "find_one_and")):  # the filter picks rows, it does not write
                    cond = c
                    continue
                cols, some = cols + c, some or s
        elif kind == "cosmos" and a in ("create_item", "upsert_item") and n.args:
            cols, some = _keys(n.args[0], self, sc)
        elif kind == "cosmos" and a == "query_items":
            q = self.text(sc, _kw(n, "query") or (n.args[0] if n.args else None))
            cols = re.findall(r"\bc\.(\w+)", q) if isinstance(q, str) else []
        elif kind == "search" and a == "search":
            sel = _kw(n, "select")
            cols = self.words(sc, sel) if sel is not None else []
        self.add(sc, kind, name, "read" if a in R else "write" if a in W else "both", n, cols, some, "delete" in a, cond)

    def orm(self, sc: Scope, n: ast.Call, a: str, t: tuple | None) -> None:
        """``select(User.id)``, ``session.get(User, 1)``, ``update(User).values(name=...)``."""
        hit: dict = collections.defaultdict(set)
        whole = set()
        for x in n.args:
            for e in [x, *(x.args if isinstance(x, ast.Call) and _attr(x) in ("count", "max", "min", "sum", "distinct", "coalesce", "avg") else [])]:
                k = self.kls(sc, e)
                if k in self.models:
                    whole.add(k)
                elif isinstance(e, ast.Attribute):
                    k = self.kls(sc, e.value)
                    if k in self.models:
                        hit[k].add(e.attr)
        if not whole and not hit:
            return
        if a == "get" and not (whole and n.args and self.kls(sc, n.args[0]) in self.models):
            return
        top: ast.AST = n
        chain = []
        while isinstance(getattr(top, "up", None), (ast.Attribute, ast.Call)):  # .where(...).values(...)
            up = top.up  # type: ignore[attr-defined]
            if isinstance(up, ast.Call) and up.func is not top:
                break
            top = up
            if isinstance(top, ast.Call):
                chain.append(top)
        write, sets, some, joined = a in ("insert", "update", "delete"), set(), False, set()
        for c in chain:
            m = _attr(c)
            if m == "values" or (m == "update" and a == "query"):
                write = True
                sets |= {k.arg for k in c.keywords if k.arg}
                some = some or any(k.arg is None for k in c.keywords) or any(not isinstance(x, ast.Dict) for x in c.args)
                for x in c.args:
                    sets |= set(_keys(x)[0])
            elif m == "delete" and a == "query":
                write = True
            for x in [*c.args, *(k.value for k in c.keywords)]:
                for y in ast.walk(x):
                    if isinstance(y, ast.Attribute):
                        k = self.kls(sc, y.value)
                        if k in self.models:
                            hit[k].add(y.attr)
                    if isinstance(y, ast.Name) and m in ("join", "outerjoin", "select_from") and self.kls(sc, y) in self.models:
                        joined.add(self.kls(sc, y))
        kind = self.sql_kind(sc, t)
        main = next(iter(whole)) if write and len(whole) == 1 else None
        for k in {*whole, *hit, *joined}:
            m = self.models[k]
            cols = [m["cols"][c] for c in hit.get(k, ()) if c in m["cols"]]
            if k == main:
                self.add(sc, kind, m["table"], "write", n, [m["cols"].get(c, c) for c in sets], some or (a == "insert" and not sets), a == "delete" or any(_attr(c) == "delete" for c in chain), cols)
            else:
                self.add(sc, kind, m["table"], "read", n, cols + (["*"] if k in whole else []))

    def sql(self, sc: Scope, q: str, n: ast.AST, kind: str) -> None:
        m = re.search("\x00([^\x00]*)\x00", q)
        if m:
            for w in m.group(1).split("\x01"):
                self.sql(sc, q.replace(m.group(0), w), n, kind)
            return
        base, q = q.split("\x02")[0], q.replace("\x02", " ")
        first = re.match(r"(?:\s|--[^\n]*\n|/\*.*?\*/|\()*([a-zA-Z]+)", q, re.S)
        if not first or first.group(1).lower() not in SQL_WORD:
            if HOLE in q[:40] and (not first or HOLE.startswith(first.group(1))):  # "grep {pattern}" is not SQL
                self.unknown.append({"why": "sql", "file": self.p.rel(sc.fn.mod), "line": n.lineno})
            return
        if not self.lib:
            return
        sg, exp = self.lib

        def plain(t: str) -> str:
            t = re.sub(r"%s", ":p", re.sub(r"%\((\w+)\)s", r":\1", t)).replace("%%", "%")
            return re.sub(r"\$" + HOLE, ":p", t)

        t = plain(q)
        trees = None
        if re.search(r"\bcreate\s+(unlogged\s+)?table\b", q, re.I):  # one statement at a time: an odd index or trigger beside it does not hide a table
            made: dict = {}
            ddl.statements(made, t, self.p.rel(sc.fn.mod), self.lib, [DIALECT.get(kind, "postgres"), "postgres", "mysql", "sqlite", "tsql"])
            self.defs = getattr(self, "defs", {})
            for low, d in made.items():
                old = self.defs.get((kind, low))
                if HOLE not in d["name"] and (not old or len(old["cols"]) < len(d["cols"])):
                    self.defs[(kind, low)] = {**d, "note": (d["why"] or {}).get("t"), "file": self.p.rel(sc.fn.mod), "line": n.lineno}
            if made and len([x for x in ddl._split(t)]) > 1:
                return
        order = [DIALECT.get(kind, "postgres"), "postgres", "mysql", "sqlite"]
        # as it is; without the parts decided at run time; without what an if / else added after the first part
        for text in dict.fromkeys((t, re.sub(rf"['\"]?{HOLE}['\"]?", " ", t), plain(base))):
            for d in dict.fromkeys(order):
                try:
                    trees = [x for x in sg.parse(text, read=d) if x is not None]
                    break
                except Exception:
                    continue
            if trees is not None:
                break
        if trees is None and first.group(1).lower() == "alter":
            return
        if trees is None:
            self.unknown.append({"why": "parse", "file": self.p.rel(sc.fn.mod), "line": n.lineno})
            return
        for x in trees:
            self.statement(sc, x, n, kind, exp, HOLE in q)

    def statement(self, sc: Scope, x, n: ast.AST, kind: str, exp, holes: bool) -> None:
        def put(table, rw, cols=(), some=False, drop=False, cond=()):
            nm = table.name
            if not nm or not isinstance(table.this, exp.Identifier):
                return
            if nm.lower().startswith(("pg_", "sqlite_")) or (table.db or "").lower() in ("information_schema", "pg_catalog"):
                return
            if HOLE not in nm + (table.db or ""):
                self.within.setdefault(nm.lower(), set()).add(table.db or "")
            self.sch = table.db or ""
            self.add(sc, kind, None if HOLE in nm else nm, rw, n, cols, some, drop, cond)
            self.sch = ""

        if isinstance(x, exp.Alter) and x.this is not None and (t := x.this.find(exp.Table)) is not None:
            self.adds = getattr(self, "adds", [])  # ALTER TABLE … ADD COLUMN in the code
            self.adds += [(t.name.lower(), ddl._col(c, exp, None)) for a in x.args.get("actions") or [] for c in ([a] if isinstance(a, exp.ColumnDef) else a.find_all(exp.ColumnDef))]
        if isinstance(x, (exp.Drop, exp.Alter, exp.Command, exp.Set, exp.Use, exp.Transaction, exp.Commit, exp.Rollback, exp.Pragma)):
            return
        for y in list(x.find_all(exp.Lock)):  # FOR UPDATE OF t: a name used in the query, not a table
            y.pop()
        if isinstance(x, exp.TruncateTable):
            for t in x.expressions:
                if isinstance(t, exp.Table):
                    put(t, "write", drop=True)
            return
        if isinstance(x, exp.Create):
            t = x.this.find(exp.Table) if x.this else None
            if x.kind == "TABLE" and t is not None and HOLE not in t.name:
                self.defs = getattr(self, "defs", {})
                self.defs.setdefault((kind, t.name.lower()), {**ddl.table(x, exp, DIALECT.get(kind)), "file": self.p.rel(sc.fn.mod), "line": n.lineno})
            if not x.expression:
                return
            x = x.expression
        ctes = {c.alias_or_name.lower() for c in x.find_all(exp.CTE)}
        targets = {}
        for w in x.find_all(exp.Insert, exp.Update, exp.Delete, exp.Merge):
            t = w.this.find(exp.Table) if w.this is not None else None
            if t is None:
                continue
            cols, some = [], False
            if isinstance(w, exp.Insert):
                cols = [i.name for i in w.this.expressions] if isinstance(w.this, exp.Schema) else []
                some = not cols or any(HOLE in c for c in cols)
                up = w.args.get("conflict")
                for e in (up.expressions if up else None) or []:
                    if isinstance(e, exp.EQ):
                        cols.append(e.this.name)
            elif isinstance(w, exp.Update):
                cols = [e.this.name for e in w.expressions if isinstance(e, exp.EQ)]
                some = any(not isinstance(e, exp.EQ) or HOLE in e.this.name for e in w.expressions) or not w.expressions
            targets[id(t)] = t
            me, wh = {t.name.lower(), (t.alias or t.name).lower()}, w.args.get("where")
            alone = not w.args.get("from_") and not w.args.get("from") and not w.args.get("using")
            cond = {c.name for c in (wh.find_all(exp.Column) if wh else ()) if c.find_ancestor(exp.Select) is w.find_ancestor(exp.Select) and (c.table.lower() in me if c.table else alone)}
            put(t, "write", cols, some, isinstance(w, exp.Delete), cond)
        tables = [t for t in x.find_all(exp.Table) if id(t) not in targets and not (t.name.lower() in ctes and not t.db)]
        alias = {(t.alias_or_name or "").lower(): t for t in tables}
        real = {t.name.lower() for t in tables}
        for t in tables:
            cols, some = set(), False
            sel = t.find_ancestor(exp.Select)
            near = [y for y in sel.find_all(exp.Table) if y.find_ancestor(exp.Select) is sel and id(y) not in targets] if sel is not None else tables
            near = near + [y for y in sel.find_all(exp.Subquery) if y.find_ancestor(exp.Select) is sel and isinstance(y.parent, (exp.From, exp.Join))] if sel is not None else near
            named = {e.alias.lower() for e in sel.expressions if isinstance(e, exp.Alias)} if sel is not None else set()  # SELECT a AS x ... ORDER BY x: x is no column
            free = False
            for c in (sel or x).find_all(exp.Column):
                if c.table:
                    if alias.get(c.table.lower()) is t:
                        cols.add("*" if isinstance(c.this, exp.Star) else c.name)
                elif c.name.lower() in named and c.find_ancestor(exp.Order, exp.Group, exp.Having, exp.Select) is not sel:
                    continue
                elif c.find_ancestor(exp.Select) is sel and c.name.lower() not in real:
                    if len(near) == 1:
                        cols.add(c.name)
                    else:
                        free = free or c.name  # of which of the joined tables is not written
            if sel is not None and any(isinstance(e, exp.Star) for e in sel.expressions):
                cols.add("*")
            some = bool(free) or any(HOLE in c for c in cols) or (holes and not cols)
            put(t, "read", cols, some)

    def connection(self, sc: Scope, n: ast.Call) -> None:
        """Where a client is made, and the names of the environment variables it is made from. Never a value."""
        a, mod = _attr(n) or _attr(getattr(n.func, "value", n)), sc.fn.mod
        base = n.func.value if isinstance(n.func, ast.Attribute) else None
        lib = a if a in SAVERS or a.removeprefix("Async") in SAVERS or a.removeprefix("Async") in STORES or a in MEMORY else None
        if not lib and base is not None and a.startswith("from_") and (_attr(base) in SAVERS or _attr(base).removeprefix("Async") in {*SAVERS, *STORES}):
            lib = _attr(base)
        where = {"file": self.p.rel(mod), "line": n.lineno, "fn": sc.fn.id}
        if lib and (self.dotted(mod, n.func) or "").startswith("langgraph"):
            key = lib if lib in SAVERS else lib.removeprefix("Async")
            sv = SAVERS.get(key)
            st = STORES.get(key)
            row = {"cls": lib, **where, "kind": (sv or st or ("memory",))[0], "tables": list((sv or st or ("", ()))[1]), "how": sv[2] if sv else "store" if st else "memory"}
            for old, new in (("collection_name", 0), ("checkpoint_collection_name", 0), ("writes_collection_name", 1), ("container_name", 0)):
                nm = self.name(sc, _kw(n, old))
                if isinstance(nm, str) and len(row["tables"]) > new:
                    row["tables"][new] = nm
            if st and _kw(n, "index", "index_config") is not None and getattr(_kw(n, "index", "index_config"), "value", 1) is not None:
                row["index"] = True  # semantic search: it also makes store_vectors
            self.savers.append(row)
            if row["how"] != "memory":
                self.conn.append({"kind": row["kind"], "what": lib, "env": self.names(sc, n), **where})
            return
        t = self.ctor(mod, n.func)
        if not t or {a, self.dotted(mod, n.func).split(".")[-1]} & {"Session", "AsyncSession", "sessionmaker", "async_sessionmaker", "scoped_session", "Cursor", "AsyncCursor"}:
            return
        kind = {"mongo.client": "mongo", "cosmos.client": "cosmos", "blob.svc": "blob", "blob.any": "blob", "supa": "postgres"}.get(t[0], t[0])
        if t[0] == "vec":
            kind = VECTORS[t[1]]
        if t[0] == "coll":
            kind = t[1]
        if t[0] in ("saver", "rt", "model", "sdk", "web"):
            return  # kept in memory, or not a database
        if t[0] == "sql":
            kind = t[1] or self.url_kind(sc, n) or "sql"
        self.conn.append({"kind": kind, "what": a if base is None or a.startswith(("from_", "connect")) is False else f"{_attr(base)}.{a}", "env": self.names(sc, n), **where})

    def names(self, sc: Scope, n: ast.Call) -> list[str]:
        got = [x for e in [*n.args, *(k.value for k in n.keywords)] for x in resources.env_of(self, sc, e)]
        return list(dict.fromkeys([*got, *self.envs(sc, n)]))

    def url_kind(self, sc: Scope, n: ast.Call) -> str | None:
        """postgresql+asyncpg://... written as text in the code names the database (only the scheme is looked at)."""
        s = self.text(sc, n.args[0]) if n.args else None
        m = re.match(r"([a-z]+)(\+\w+)?:", s) if isinstance(s, str) else None
        return {"postgresql": "postgres", "postgres": "postgres", "mysql": "mysql", "mariadb": "mysql", "sqlite": "sqlite", "mssql": "mssql", "oracle": "oracle"}.get(m.group(1)) if m else None

    def envs(self, sc: Scope, n: ast.AST, depth: int = 0) -> list[str]:
        out: set[str] = set()
        for x in ast.walk(n):
            if isinstance(x, ast.Call) and re.fullmatch(r"(os\.)?getenv|(os\.)?environ\.get", ast.unparse(x.func)) and x.args:
                s = self.text(sc, x.args[0])
                out |= {s} if isinstance(s, str) and HOLE not in s else set()
            elif isinstance(x, ast.Subscript) and re.fullmatch(r"(os\.)?environ", ast.unparse(x.value)):
                s = self.text(sc, x.slice)
                out |= {s} if isinstance(s, str) and HOLE not in s else set()
            elif isinstance(x, ast.Attribute):
                out |= self.via.get(x.attr, set()) if len(self.via.get(x.attr, ())) == 1 else set()
            elif isinstance(x, ast.Name) and depth < 3 and isinstance(x.ctx, ast.Load):
                for y in _own(sc.fn.node):  # url = os.getenv("DATABASE_URL"); create_engine(url)
                    if isinstance(y, (ast.Assign, ast.AnnAssign)) and y.value is not None and any(getattr(t, "id", None) == x.id for t in (y.targets if isinstance(y, ast.Assign) else [y.target])):
                        out |= {*self.envs(sc, y.value, depth + 1)}
                st = self.p.lookup(sc.fn.mod, x.id) if not out else None
                if st and isinstance(st[1], (ast.Assign, ast.AnnAssign)) and f"{st[0]}::" in self.fns:
                    out |= {*self.envs(Scope(self.fns[f"{st[0]}::"], {}, {}), st[1].value, depth + 1)}
        return sorted(out)

    via: dict[str, set] = {}

    # ------------------------------------------------------------------ who
    def roles(self, model: dict) -> None:
        at = collections.defaultdict(list)
        for f in self.fns.values():
            at[(self.p.rel(f.mod), f.name)].append(f)

        def find(file, name, line):
            c = at.get((file, (name or "").replace(".<locals>", "").split(".")[-1]), [])
            return min(c, key=lambda f: abs(f.line - (line or 0)), default=None)

        for g in model.get("graphs", []):
            for n in g.get("nodes", []):
                fn = n.get("func") or {}
                f = find(fn.get("file"), fn.get("qualname"), fn.get("line"))
                if f:
                    f.role = ("node", *({*(f.role or ("node",))[1:]} | {f"{g['id']} › {n['name']}"}))
        for t in model.get("tools", []):
            f = find(t.get("file"), t.get("function") or t.get("name"), t.get("line"))
            if f and not f.role:
                f.role = ("tool", t["name"])
        for e in model.get("entrypoints", []):
            f = find(e.get("file"), e.get("function"), e.get("line"))
            if f and not f.role and e.get("routes"):
                f.role = ("api", *e["routes"])
        for f in self.fns.values():
            if f.role or not isinstance(f.node, FN):
                continue
            for d in f.node.decorator_list:
                a = _attr(d)
                if a == "tool":
                    f.role = ("tool", f.name)
                elif a in ROUTES and isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.args:
                    path = d.args[0].value if isinstance(d.args[0], ast.Constant) else f.name
                    f.role = ("api", f"{'ALL' if a in ('route', 'api_route') else 'WS' if a == 'websocket' else a.upper()} {path or '/'}")

        for g, c in [x for v in self._calls.values() for x in v]:  # FastAPI(lifespan=...), add_event_handler("startup", ...)
            e = _kw(c, "lifespan") or (c.args[1] if _attr(c) == "add_event_handler" and len(c.args) > 1 else None)
            f = self.fn_of(g.mod, e) if e is not None else None
            if f and not f.role:
                f.role = ("start", f.name)
        for f in self.fns.values():
            if not f.role and isinstance(f.node, FN) and any(_attr(d) == "on_event" for d in f.node.decorator_list):
                f.role = ("start", f.name)

    def owners(self) -> dict[str, list]:
        up = collections.defaultdict(set)
        for f in self.fns.values():
            for g in f.calls:
                up[g].add(f.id)
        def who(q: str) -> list:
            seen, todo, got = {q}, [q], set()
            while todo:
                x = todo.pop()
                r = self.fns[x].role
                if r:
                    got |= {(r[0], nm) for nm in r[1:]}
                    continue
                for y in up[x]:
                    if y not in seen:
                        seen.add(y)
                        todo.append(y)
            return sorted(got)

        self.who = who
        return {q: who(q) for q in {a["fn"] for a in self.acc} | {s["fn"] for s in self.savers} | {x["fn"] for x in self.lg} | resources.ids(self)}


def _every(f: Fn) -> set[str]:
    a = f.node.args
    return {x.arg for x in [*a.posonlyargs, *a.args, *a.kwonlyargs]}


def _pairs(tree: ast.AST) -> None:
    """``a, b = x, y`` read as two statements, so that each name has its own value."""
    for n in ast.walk(tree):
        for part in ("body", "orelse", "finalbody"):
            b = getattr(n, part, None)
            if not isinstance(b, list) or not any(isinstance(s, ast.Assign) and isinstance(s.targets[0], ast.Tuple) and isinstance(s.value, ast.Tuple) for s in b):
                continue
            out = []
            for s in b:
                t, v = (s.targets[0], s.value) if isinstance(s, ast.Assign) and len(s.targets) == 1 else (None, None)
                if isinstance(t, ast.Tuple) and isinstance(v, ast.Tuple) and len(t.elts) == len(v.elts) and not any(isinstance(x, ast.Starred) for x in [*t.elts, *v.elts]):
                    out += [ast.copy_location(ast.Assign(targets=[x], value=y), s) for x, y in zip(t.elts, v.elts)]
                else:
                    out.append(s)
            setattr(n, part, out)


def _own(node: ast.AST) -> list:
    got = getattr(node, "own", None)
    if got is None:
        got = node.own = list(_walk(node))  # type: ignore[attr-defined]
    return got


BINDS = (ast.With, ast.AsyncWith, ast.For, ast.AsyncFor, ast.comprehension, ast.AugAssign, ast.NamedExpr, ast.Assign, ast.AnnAssign)


def _binds(node: ast.AST) -> list:
    """The part of ``_own`` that gives a name something, each with its place in it."""
    got = getattr(node, "binds", None)
    if got is None:
        got = node.binds = [(i, n) for i, n in enumerate(_own(node)) if isinstance(n, BINDS)]  # type: ignore[attr-defined]
    return got


def _places(node: ast.AST) -> dict[int, int]:
    got = getattr(node, "places", None)
    if got is None:
        got = node.places = {id(n): i for i, n in reversed(list(enumerate(_own(node))))}  # type: ignore[attr-defined]
    return got


def _all(node: ast.AST) -> list:
    """``ast.walk``, kept: the same classes and expressions are asked many times."""
    got = getattr(node, "every", None)
    if got is None:
        got = node.every = list(ast.walk(node))  # type: ignore[attr-defined]
    return got


def _walk(node: ast.AST):
    """Every node of a function (or module) in source order, without the functions and classes defined inside it."""
    todo = list(node.body)[::-1]
    while todo:
        n = todo.pop()
        if isinstance(n, (*FN, ast.ClassDef)):
            todo += list(n.decorator_list)[::-1]
            continue
        kids = list(ast.iter_child_nodes(n))
        if isinstance(n, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.NamedExpr)):
            # the value is read before the name is given: yield it first
            yield from _sub(n.value) if n.value is not None else ()
            yield n
            kids = [k for k in kids if k is not n.value]
        elif isinstance(n, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            yield from n.generators
            yield n
        else:
            yield n
        todo += kids[::-1]


def _sub(n: ast.AST):
    if isinstance(n, (*FN, ast.ClassDef)):
        return
    if isinstance(n, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
        yield from n.generators
    yield n
    for c in ast.iter_child_nodes(n):
        yield from _sub(c)


def _keys(x: ast.AST, r: Reader | None = None, sc: Scope | None = None) -> tuple[list[str], bool]:
    """Field names of a dict written in the code (``{"$set": {"a": 1}}`` -> a); True when some are not known."""
    if isinstance(x, ast.List):
        got = [_keys(e, r, sc) for e in x.elts]
        return sorted({k for g in got for k in g[0]}), any(g[1] for g in got)
    if isinstance(x, ast.Name) and r and sc:
        for y in _own(sc.fn.node):
            if isinstance(y, (ast.Assign, ast.AnnAssign)) and isinstance(y.value, ast.Dict) and any(getattr(t, "id", None) == x.id for t in (y.targets if isinstance(y, ast.Assign) else [y.target])):
                return _keys(y.value)
        return [], True
    if isinstance(x, ast.Call) and r and sc:  # insert_one(_doc("USER", text)): the dict that function returns
        f = r.callee(sc, x.func)
        got = [_keys(n.value) for n in _own(f[0].node) if isinstance(n, ast.Return) and n.value is not None] if len(f) == 1 and f[0].name != "__init__" else []
        return sorted({k for g in got for k in g[0]}), not got or any(g[1] for g in got)
    if not isinstance(x, ast.Dict):
        return [], True
    out, some = [], False
    for k, v in zip(x.keys, x.values):
        if isinstance(k, ast.Constant) and isinstance(k.value, str):
            if k.value.startswith("$"):
                a, b = _keys(v, r, sc) if isinstance(v, (ast.Dict, ast.List, ast.Name)) else ([], False)
                out, some = out + a, some or b
            else:
                out.append(k.value.split(".")[0])
        else:
            some = True
    return out, some


# ---------------------------------------------------------------------------- checkpoints: what fills them
BIG = {"BaseMessage": "messages", "AnyMessage": "messages", "MessagesState": "messages", "Document": "docs", "DataFrame": "table", "bytes": "bytes"}
APPEND = {"add", "operator.add", "operator.concat", "concat", "operator.iadd", "iadd"}


def _params(f: Fn) -> list[str]:
    a = f.node.args
    names = [x.arg for x in [*a.posonlyargs, *a.args]]
    return names[1:] if f.cls and names[:1] in (["self"], ["cls"]) else names


def whole_returns(r: Reader, f: Fn, param: str | None = None, depth: int = 0) -> list[int]:
    """Lines where a node hands back the State it was given (``return state``, a copy of it, ``{**state, ...}``)."""
    ps = _params(f)
    if not ps or depth > 2:
        return []
    names, out, sc = {param or ps[0]}, [], None

    def is_whole(e: ast.AST | None) -> bool:
        nonlocal sc
        e = _bare(e)
        if isinstance(e, ast.Name):
            return e.id in names
        if isinstance(e, ast.IfExp):
            return is_whole(e.body) or is_whole(e.orelse)
        if isinstance(e, ast.Dict):
            return any(k is None and is_whole(v) for k, v in zip(e.keys, e.values))
        if isinstance(e, ast.BinOp) and isinstance(e.op, ast.BitOr):
            return is_whole(e.left) or is_whole(e.right)
        if not isinstance(e, ast.Call):
            return False
        a = _attr(e)
        if isinstance(e.func, ast.Attribute) and a in ("model_copy", "copy", "model_dump", "dict") and is_whole(e.func.value):
            return True
        if isinstance(e.func, ast.Name) and a in ("dict", "copy", "deepcopy", "replace") and e.args and is_whole(e.args[0]):
            return True
        if a == "deepcopy" and e.args:
            return is_whole(e.args[0])
        if a == "Command":
            return is_whole(_kw(e, "update"))
        i = next((i for i, x in enumerate(e.args) if is_whole(x)), None)
        if i is None:
            return False
        sc = sc or r.scope(f)
        g = [x for x in r.callee(sc, e.func) if x.name != "__init__"]
        return len(g) == 1 and g[0] is not f and i < len(_params(g[0])) and bool(whole_returns(r, g[0], _params(g[0])[i], depth + 1))

    for n in _own(f.node):
        if isinstance(n, (ast.Assign, ast.AnnAssign)) and n.value is not None:
            for t in n.targets if isinstance(n, ast.Assign) else [n.target]:
                if isinstance(t, ast.Name):
                    if is_whole(n.value):
                        names.add(t.id)
                    elif t.id in names:
                        names.discard(t.id)
        if isinstance(n, ast.Return) and is_whole(n.value):
            out.append(n.lineno)
    return out


def appends(r: Reader, name: str, home: str) -> tuple[bool, list | None]:
    """Does this reducer put the new list after the old one, whatever is in it? -> (yes, where it is written)."""
    if name in APPEND:
        return True, None
    f = next((x for x in r.byname.get(name.split(".")[-1], ()) if not x.cls), None)
    if not f:
        return False, None
    at = [r.p.rel(f.mod), f.line]
    ps = _params(f)[:2]
    if len(ps) < 2:
        return False, at

    def of(e) -> set:
        return {n.id for n in ast.walk(e) if isinstance(n, ast.Name)} & set(ps)

    names = {p: {p} for p in ps}  # left = left or []
    joined, other, grown = False, False, set()
    for n in _own(f.node):
        if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name) and len(of(n.value)) == 1:
            names.setdefault(n.targets[0].id, set()).update(of(n.value))
        if isinstance(n, (ast.SetComp, ast.DictComp, ast.Set)) or (isinstance(n, ast.Call) and _attr(n) in ("set", "dict", "update", "setdefault")) \
                or (isinstance(n, ast.Compare) and any(isinstance(o, (ast.In, ast.NotIn)) for o in n.ops)):
            other = True  # it compares the items: may drop the ones it already has
        if isinstance(n, (ast.ListComp, ast.GeneratorExp)) and any(g.ifs for g in n.generators) and not any(isinstance(u, ast.If) for u in _ups(n)):
            other = True  # it always leaves some out (a filter under an ``if`` is a special case, such as a clear mark)
        if isinstance(n, ast.Subscript) and isinstance(n.slice, ast.Slice):
            other = True  # keeps only the last N
        more = n.value.args[0] if isinstance(n, ast.Expr) and isinstance(n.value, ast.Call) and _attr(n.value) == "extend" and n.value.args else n.value if isinstance(n, ast.AugAssign) and isinstance(n.op, ast.Add) else None
        if more is not None:  # out = list(left); out.extend(right); return out
            to = n.target if isinstance(n, ast.AugAssign) else n.value.func.value
            if isinstance(to, ast.Name) and to.id in names and of(more) - names[to.id]:
                names[to.id], grown = names[to.id] | of(more), grown | {to.id}
        if isinstance(n, ast.Return) and n.value is not None:
            v = n.value
            joined = joined or isinstance(v, ast.Name) and v.id in grown
            sides = [v.left, v.right] if isinstance(v, ast.BinOp) and isinstance(v.op, ast.Add) else [x.value for x in v.elts if isinstance(x, ast.Starred)] if isinstance(v, ast.List) else []
            got = [set().union(*(names.get(x.id, set()) for x in ast.walk(e) if isinstance(x, ast.Name))) for e in sides]
            joined = joined or (len(sides) == 2 and got[0] != got[1] and all(got))
    return joined and not other, at


def _given(f: Fn, lines: list[int]) -> set[str]:
    """Fields every whole-State return writes anew (``{**state, "messages": [x]}``): those are not saved again unchanged."""
    out = None
    for n in _own(f.node):
        if isinstance(n, ast.Return) and n.lineno in lines:
            v = _bare(n.value)
            ks = {k.value for k in v.keys if isinstance(k, ast.Constant)} if isinstance(v, ast.Dict) else set()
            out = ks if out is None else out & ks
    return out or set()


def _paths(g: dict) -> tuple[dict[str, set], set[str]]:
    """What can run after each node, and the nodes on a cycle."""
    nx = collections.defaultdict(set)
    for e in g.get("edges", []):
        a, b = e.get("source"), e.get("target")
        if a and b:
            nx[a].add(b)
    after = {}
    for n in list(nx):
        seen, todo = set(), list(nx[n])
        while todo:
            x = todo.pop()
            if x not in seen:
                seen.add(x)
                todo += nx.get(x, ())
        after[n] = seen
    return after, {n for n in nx if n in after[n]}


def _longest(g: dict, start: str, want: set[str], loop: set[str]) -> int:
    """How many of ``want`` one run can pass after ``start`` (each node once)."""
    nx = collections.defaultdict(set)
    for e in g.get("edges", []):
        nx[e.get("source")].add(e.get("target"))
    memo: dict[str, int] = {}

    def go(n, seen):
        if n in memo:
            return memo[n]
        best = max((go(x, seen | {n}) + (x in want) for x in nx.get(n, ()) if x not in seen and x != n), default=0)
        if not loop:
            memo[n] = best
        return best

    return go(start, frozenset()) if len(nx) < 60 or not loop else len(want)


def growth(model: dict, r: Reader) -> dict:
    """State fields as the checkpointer saves them: who writes, who saves them again unchanged, and why to look."""
    by_role: dict[str, Fn] = {}
    for f in r.fns.values():
        if f.role and f.role[0] == "node":
            for nm in f.role[1:]:
                by_role[nm] = f
    whole = {nm: w for nm, f in by_role.items() if (w := whole_returns(r, f))}
    given = {nm: _given(by_role[nm], w) for nm, w in whole.items()}
    fields: dict[tuple, dict] = {}
    for g in model.get("graphs", []):
        sch = model.get("schemas", {}).get(g.get("state_schema") or "")
        if not sch:
            continue
        ids = {n["name"]: f"{g['id']} › {n['name']}" for n in g.get("nodes", [])}
        after, loop = _paths(g)
        for f in sch.get("fields", []):
            key = (tuple(f.get("site") or ()) or (sch["name"],), f["name"])
            row = fields.setdefault(key, {"n": f["name"], "t": f.get("type") or "", "red": f.get("reducer"), "site": f.get("site"), "w": {}, "again": {}, "r": {}, "why": [], "graphs": []})
            if f.get("api_input"):
                row["api"] = True
            row["graphs"].append(g["id"])
            writers = []
            for n in g.get("nodes", []):
                nm, who = n["name"], ids[n["name"]]
                full = who in whole and f["name"] not in given[who] and _has(model, by_role[who], f["name"], r)
                sites = (n.get("write_sites") or {}).get(f["name"]) or (n.get("mutation_sites") or {}).get(f["name"]) or []
                changes = f["name"] in (n.get("writes") or []) and (sites or not full) or f["name"] in str(n.get("mutations") or "") and bool((n.get("mutation_sites") or {}).get(f["name"]))
                if changes:
                    row["w"][who] = _place(n, sites)
                    writers.append(nm)
                if full:
                    row["again"][who] = [by_role[who] and r.p.rel(by_role[who].mod), whole[who][0]]
                if f["name"] in (n.get("reads") or []):
                    row["r"][who] = _place(n, (n.get("read_sites") or {}).get(f["name"]) or [])
            if f.get("reducer") and row["again"]:
                yes, at = appends(r, f["reducer"], sch["file"])
                again = {nm for nm in ids if ids[nm] in row["again"]}
                if yes and again and (writers or f.get("api_input")):
                    starts = writers or [e["target"] for e in g.get("edges", []) if e.get("source") in ("__start__", "START")]
                    best, looped = 0, False
                    for w in starts:
                        reach = after.get(w, set()) & again
                        looped = looped or bool(reach & loop)
                        best = max(best, _longest(g, w, again, loop) + (w in again and w in writers))
                    if best >= 4 or looped:
                        row["why"].append({"k": "double", "n": best, "loop": looped, "at": at or f.get("site")})
                    elif best:
                        row["why"].append({"k": "append", "n": best, "at": at or f.get("site")})
    for row in fields.values():
        for word, k in BIG.items():
            if re.search(rf"\b{word}\b", row["t"]):
                row["why"].append({"k": k, "at": row["site"]})
                break
        else:
            api = _from_api(r, row)
            if (row["red"] or "").endswith("add_messages"):
                row["why"].append({"k": "messages", "at": row["site"]})
            elif api:
                row["why"].append({"k": "api", "at": api})
        best: dict[tuple, dict] = {}
        for w in row["why"]:  # the same reason from a graph that is drawn twice is one reason
            k = (w["k"], str(w["at"]))
            if k not in best or (w.get("n") or 0) > (best[k].get("n") or 0):
                best[k] = w
        row["why"] = sorted(best.values(), key=lambda w: w["k"] != "double")
        row["lv"] = 2 if any(w["k"] == "double" for w in row["why"]) else 1 if row["why"] else 0
        for k in ("w", "again", "r"):
            row[k] = [{"who": a, "at": b} for a, b in sorted(row[k].items())]
    exits = [[r.p.rel(m), n.lineno] for m in r.mods for n in _all(r.p.trees[m]) if isinstance(n, ast.Call) and getattr(_kw(n, "durability"), "value", None) == "exit"]
    dele = []
    for f in r.fns.values():
        for n in _own(f.node):
            if isinstance(n, ast.Call) and _attr(n) in DELETES and isinstance(n.func, ast.Attribute):
                dele.append({"file": r.p.rel(f.mod), "line": n.lineno, "what": _attr(n)})
    names = {t.lower() for s in r.savers for t in s["tables"]}
    dele += [{"file": a["file"], "line": a["line"], "what": "DELETE"} for a in r.acc if a["drop"] and (a["table"] or "").lower() in names]
    out = sorted(fields.values(), key=lambda x: (-x["lv"], -len(x["again"]) if x["lv"] else 0, x["n"]))
    return {"fields": out, "exit": exits, "deletes": [dict(t) for t in dict.fromkeys(tuple(d.items()) for d in dele)], "whole": len(whole), "nodes": len(by_role)}


def _has(model: dict, f: Fn, field: str, r: Reader) -> bool:
    """A node typed with a smaller State hands back only that State's fields."""
    a = f.node.args
    first = next((x for x in [*a.posonlyargs, *a.args] if x.arg == _params(f)[0]), None)
    k = r.cls_of(f.mod, first.annotation) if first is not None and first.annotation is not None else None
    if not k:
        return True
    s = next((s for s in model["schemas"].values() if s["name"] == k[1].split(".")[-1] and s.get("file") == r.p.rel(k[0])), None)
    return not s or any(x["name"] == field for x in s["fields"])


def _place(n: dict, sites: list) -> list:
    fn = n.get("func") or {}
    s = sites[0] if sites else fn.get("line")
    return list(s) if isinstance(s, (list, tuple)) else [fn.get("file"), s]


def _from_api(r: Reader, row: dict) -> list | None:
    """The value a node gives this field is a whole HTTP response (``resp.json()``), followed through one variable or function."""
    for x in row["w"].items():
        file, line = x[1]
        f = next((g for g in r.fns.values() if g.qual and r.p.rel(g.mod) == file and g.line <= (line or 0) <= (g.node.end_lineno or 0)), None)
        if not f:
            continue
        for n in _own(f.node):
            vals = [v for k, v in zip(n.keys, n.values) if isinstance(k, ast.Constant) and k.value == row["n"]] if isinstance(n, ast.Dict) else \
                [n.value] if isinstance(n, ast.Assign) and any(isinstance(t, ast.Attribute) and t.attr == row["n"] for t in n.targets) else []
            for v in vals:
                at = _json_call(r, f, v)
                if at:
                    return at
    return None


def _json_call(r: Reader, f: Fn, e: ast.AST, depth: int = 0) -> list | None:
    e = _bare(e)
    if depth > 3 or e is None:
        return None
    if isinstance(e, ast.Call):
        if _attr(e) == "json" and not e.args and isinstance(e.func, ast.Attribute):
            return [r.p.rel(f.mod), e.lineno]
        for g in r.callee(r.scope(f), e.func):
            for n in _own(g.node):
                if isinstance(n, ast.Return) and n.value is not None:
                    got = _json_call(r, g, n.value, depth + 1)
                    if got:
                        return got
    if isinstance(e, ast.Name):
        for n in _own(f.node):
            if isinstance(n, ast.Assign) and any(getattr(t, "id", None) == e.id for t in n.targets) and n.value is not e:
                got = _json_call(r, f, n.value, depth + 1)
                if got:
                    return got
    return None


# ---------------------------------------------------------------------------- model["data"]
LABEL = {"postgres": "PostgreSQL", "mysql": "MySQL", "sqlite": "SQLite", "mssql": "SQL Server", "oracle": "Oracle", "duckdb": "DuckDB", "snowflake": "Snowflake", "clickhouse": "ClickHouse",
         "sql": "SQL", "mongo": "MongoDB", "redis": "Redis", "cosmos": "Cosmos DB", "blob": "Blob Storage", "search": "AI Search", "qdrant": "Qdrant", "chroma": "Chroma", "pinecone": "Pinecone",
         "milvus": "Milvus", "elastic": "Elasticsearch", "weaviate": "Weaviate", "mem0": "mem0"}  # fmt: skip


LIBS = {"pymilvus": "milvus", "neo4j": "neo4j", "elasticsearch": "elastic", "opensearchpy": "elastic", "weaviate": "weaviate", "pinecone": "pinecone", "chromadb": "chroma", "qdrant_client": "qdrant",
        "cassandra": "cassandra", "lancedb": "lancedb", "pymongo": "mongo", "motor": "mongo", "redis": "redis"}  # fmt: skip
FIRST = {*LIBS, *KNOWN, *SQL_CTORS, *resources.WEB, *(k.split(".")[0] for k in resources.SDK), "azure", "boto3", "aioboto3", "google", "langchain_openai", "sqlalchemy", "sqlmodel", "supabase", "urllib"} - {"fastapi", "pydantic", "langchain", "langgraph"}


def attach(model: dict, root: str, exclude: tuple[str, ...] = (), p: Project | None = None) -> None:
    r = Reader(p or Project(root, exclude))
    r.root, r.exclude = root, exclude
    inf = model.get("infra") or {}
    via: dict[str, set] = collections.defaultdict(set)
    for e in inf.get("env", []):
        for x in e.get("read_by", []):
            if "." in (x.get("via") or ""):
                via[x["via"].split(".")[-1]].add(x.get("name") or e["name"])
    r.via = via
    r.run()
    r.roles(model)
    model["data"] = result(model, r)
    model["data"].update(models=[], apis=[], off=[])
    resources.attach(model, r, r.own, model["data"])


TYPE = {"mongo": "Document", "cosmos": "Document", "redis": "Key-value", "blob": "Object"}  # the rest: Relational for SQL, else Vector


def _stores(r: Reader, inf: dict, out: dict, home: str) -> list[dict]:
    """One row per database. The one LangGraph saves to is its own row when the code connects it with another variable."""
    kinds = {e["name"]: e["kind"] for e in inf.get("env", [])}
    libs = {s["cls"] for s in r.savers}
    rows: dict[str, list] = {}
    for t in out.values():
        rows.setdefault(t["db"], [])
        t["acc"].sort(key=lambda a: (a["rw"] == "read", ["lib"] != [w[0] for w in a["who"]], not a["who"], a["at"][0] or "", a["at"][1] or 0))
    for c in r.conn:
        row = {"what": c["what"], "env": sorted((n for n in c["env"] if resources.addressy(n) or kinds.get(n) != "secret" and (n in kinds or not any(x in n.lower() for x in resources.SECRET))), key=lambda n: 0 if kinds.get(n) == "address" or resources.addressy(n) else 1), "at": [c["file"], c["line"]]}
        l = rows.setdefault(home if c["kind"] == "sql" else c["kind"], [])
        if row not in l:
            l.append(row)
    done: list[dict] = []
    r.uses = resources.uses(r)
    for kind, conn in rows.items():
        ts = [t for t in out.values() if t["db"] == kind]
        lib, own = [t for t in ts if t.get("lib")], [t for t in ts if not t.get("lib")]
        mine, other = [c for c in conn if c["what"] in libs], [c for c in conn if c["what"] not in libs]
        a, b = {c["env"][0] for c in mine if c["env"] and resources.addressy(c["env"][0])}, {c["env"][0] for c in other if c["env"]}
        busy = {x["file"] for x in r.acc if x["kind"] == kind}
        if a and b - a and not any(c["at"][0] in busy for c in other if c["env"][:1] and c["env"][0] in a):  # a pool made only to be given to the checkpointer
            mine, other = [c for c in conn if c in mine or c["env"][:1] and c["env"][0] in a], [c for c in other if not (c["env"][:1] and c["env"][0] in a)]
            b -= a
        base = {"kind": kind, "label": LABEL.get(kind, kind), "type": TYPE.get(kind) or ("Relational" if kind in SQL_KINDS else "Vector")}
        split = lib and a and b and not a & b
        for sid, l, c in [(kind, own, other), (kind + ".lg", lib, mine)] if split else [(kind, ts, conn)]:
            s = {"id": sid, **base, "conn": c}
            if lib and (l is lib or not own):
                s["lib"] = True
            else:
                at = {tuple(x["at"]) for x in c if x["what"] not in libs}
                s["why"] = resources.store_doc(r, kind, [x for x in r.conn if (home if x["kind"] == "sql" else x["kind"]) == kind and (x["file"], x["line"]) in at])
            for t in l:
                t["s"] = sid
            if l or c:
                done.append(s)
    return done


SYSTEM = re.compile(r"(sqlite_(master|schema|sequence|temp_\w+)|information_schema|pg_\w+|sys)$", re.I)  # the database's own


def result(model: dict, r: Reader) -> dict:
    inf = model.get("infra") or {}
    known = {t["name"].lower(): t for t in inf.get("tables", []) if t["columns"] or not SYSTEM.match(t["name"])}
    own = r.own = r.owners()
    out: dict[tuple, dict] = {}

    def table(kind: str, name: str) -> dict:
        if name is None:  # the store is known, which table or container is decided when it runs
            return out.setdefault((kind, "\0"), {"db": kind, "n": "", "unk": True, "cols": [], "acc": []})
        return out.setdefault((kind, name.lower()), {"db": kind, "n": name, "cols": [], "acc": []})

    defs = getattr(r, "defs", {})
    sql_home: dict[str, set] = collections.defaultdict(set)
    for a in r.acc:
        if a["kind"] in SQL_KINDS:
            sql_home[(a["table"] or "").lower()].add(a["kind"])
    for a in r.acc:
        kind = a["kind"]
        if kind == "sql" and len(sql_home[(a["table"] or "").lower()] - {"sql"}) == 1:
            kind = next(iter(sql_home[(a["table"] or "").lower()] - {"sql"}))
        t = table(kind, a["table"])
        if a["table"] in r.soft:
            t["soft"] = True  # a default an environment variable can change, or one of several names
        x = {"rw": a["rw"], "cols": a["cols"], "at": [a["file"], a["line"]], "fn": a["fn"].split("::")[1] or None, "who": [list(w) for w in own[a["fn"]]]}
        for k in ("some", "drop"):
            if a[k]:
                x[k] = True
        if a["sch"] and HOLE not in a["sch"]:
            x["sch"] = a["sch"]
        if a["cond"]:
            x["cond"] = a["cond"]
        t["acc"].append(x)
    # SQLAlchemy alone does not say which database it is: the only one the code or the infra files name, else "SQL"
    orm = {c["kind"] for c in r.conn if c["what"].endswith(("create_engine", "create_async_engine"))}
    one = orm - {"sql"} if len(orm) == 1 else set()
    one = one or ({k for (k, _n) in out} | {c["kind"] for c in r.conn}) & SQL_KINDS - {"sql"}
    one = one or {x["kind"] for x in inf.get("resources", []) if x["kind"] in ("postgres", "mysql")}
    home = next(iter(one)) if len(one) == 1 else "sql"
    for k, low in [k for k in out if k[0] == "sql" and home != "sql"]:
        t = out.pop((k, low))
        if (home, low) in out:
            out[(home, low)]["acc"] += t["acc"]
        else:
            out[(home, low)] = {**t, "db": home}
    for (kind, low), d in defs.items():  # CREATE TABLE in the code
        k = next((k for k in out if k[1] == low and k[0] in SQL_KINDS), (kind, low))
        t = table(k[0], d["name"])
        t["def"] = {"file": d["file"], "line": d["line"]}
        t["cols"] = [dict(c) for c in d["cols"]]
        if d.get("note"):
            t["why"] = {"t": d["note"][:200], "at": [d["file"], d["line"]]}
    sqlf, bad = ddl.read(r.root, r.lib, list(dict.fromkeys([DIALECT.get(home, "postgres"), "postgres", "mysql", "sqlite", "tsql"])), r.exclude) if r.lib and getattr(r, "root", None) else ({}, [])
    r.unknown += bad
    libs = {(s["kind"], t.lower()) for s in r.savers for t in s["tables"]}
    for low, d in sqlf.items():  # the repo's .sql files
        ks = [k for k in out if k[1] == low and k[0] in SQL_KINDS] or [(home, low)]
        for k in ks:
            if k in libs:
                continue
            t = table(k[0], d["name"])
            t["def"] = {"file": d["at"][0], "line": d["at"][1]}
            t["cols"], t["file"] = [dict(c) for c in d["cols"]], True
            if d["why"]:
                t["why"] = d["why"]
        src = {"kind": "sqlfile", "file": d["at"][0], "line": d["at"][1]}
        if low in known and not known[low]["columns"]:  # seen in a query only: now it is defined
            known[low].update(conf="confirmed", columns=[{**c, "added_in": None} for c in d["cols"]], sources=[src, *known[low]["sources"]])
        if low not in known and ks[0] not in libs and inf:  # the relation view draws them too
            inf.setdefault("tables", []).append({"name": d["name"], "schema": d["schema"], "conf": "confirmed", "columns": [{**c, "added_in": None} for c in d["cols"]],
                                                 "sources": [src]})  # fmt: skip
    for low, c in getattr(r, "adds", []):
        for t in [t for (kind, n), t in out.items() if n == low and kind in SQL_KINDS and t["cols"]]:
            if c["name"].lower() not in {y["name"].lower() for y in t["cols"]}:
                t["cols"].append(dict(c))
    for low, t0 in known.items():  # what the Infra scan found (migrations, models): columns and types; none is lost
        ks = [k for k in out if k[1] == low and k[0] in SQL_KINDS] or [(home, low)]
        for k in ks:
            t = table(k[0], t0["name"])
            t["infra"] = True
            was = t["cols"]
            if len(t0["columns"]) >= sum(not c.get("seen") for c in t["cols"]):
                t["cols"] = [{"name": c["name"], "type": (c.get("type") or "").replace("?", ""), "pk": bool(c.get("pk")), "fk": c.get("fk"), "null": c.get("null"), **({"doc": c["doc"]} if c.get("doc") else {})} for c in t0["columns"]] or t["cols"]
            have = {c["name"].lower() for c in t["cols"]}  # a later migration adds a column
            t["cols"] += [{"name": c["name"], "type": (c.get("type") or "").replace("?", ""), "pk": bool(c.get("pk")), "fk": c.get("fk"), "null": c.get("null"), **({"doc": c["doc"]} if c.get("doc") else {})} for c in t0["columns"] if c["name"].lower() not in have]
            ddl.carry(t["cols"], was)
            src = next((s for s in t0.get("sources", []) if s["kind"] in ("orm", "table", "alembic")), None)
            if src and not t.get("def"):
                t["def"] = {"file": src["file"], "line": src["line"]}
    for k, m in r.models.items():  # what the model class says it is comes before a comment in the SQL
        d = resources.class_doc(r, k)
        for t in [t for (kind, low), t in out.items() if low == m["table"].lower() and kind in SQL_KINDS] if d else ():
            t["why"] = d
    for t in out.values():
        have = {c["name"].lower() for c in t["cols"]}
        for a in t["acc"]:
            for c in [*a["cols"], *a.get("cond", ())]:
                if c != "*" and c.lower() not in have:
                    have.add(c.lower())
                    t["cols"].append({"name": c, "type": "", "pk": False, "fk": None, "null": None, "seen": True})
    live = {}
    by_tool = {(f"{g['id']} › {n['name']}", (e.get("extra") or {}).get("tool") or e["label"]) for g in model.get("graphs", []) for n in g.get("nodes", []) for e in n.get("events", []) if e["kind"] == "tool"}
    for l in inf.get("links", []):  # what the live analysis followed and the text did not show
        if l["to"].startswith("table."):
            low, who = l["to"][6:], ["node", f"{l['graph']} › {l['node']}"]
            for t in [t for k, t in out.items() if k[1] == low and k[0] in SQL_KINDS]:
                for rw in ("read", "write") if l["rw"] == "read+write" else ("write",) if l["rw"] == "write" else ("read",):
                    if l["rw"] != "use" and not any(a["rw"] == rw and (who in a["who"] or any(k == "tool" and (who[1], w) in by_tool for k, w in a["who"])) for a in t["acc"]) and (low, who[1], rw) not in live:
                        live[(low, who[1], rw)] = 1
                        t["acc"].append({"rw": rw, "cols": [], "at": [l.get("file"), l.get("line")], "fn": None, "who": [who], "conf": l["conf"]})
    savers = [{**{k: s[k] for k in ("cls", "kind", "tables", "how", "file", "line")}, **({"guess": True} if s.get("guess") else {})} for s in r.savers]
    ways = {"ck": {}, "store": {}}  # what the code itself does with them, by place
    for x in r.lg:
        ways[x["what"]].setdefault((x["file"], x["line"], x["op"]), x)
    graphs = [e for e in model.get("entrypoints", []) if e.get("invokes_graph") and e.get("routes")]
    for s in r.savers:
        if s["how"] == "memory":
            continue
        store = s["how"] == "store"
        parts = ["store"] if store else ["checkpoints", "blobs", "writes"] if len(s["tables"]) == 3 else ["checkpoints", "writes"][: len(s["tables"])]
        names = list(zip(parts, s["tables"]))
        if store and s.get("index") and s["kind"] in ("postgres", "sqlite"):
            names.append(("vectors", "store_vectors"))
        if s["kind"] in MIGRATED and not store:
            names.append(("migrations", "checkpoint_migrations"))
        if store and s["kind"] in (*MIGRATED, "sqlite"):
            names += [("store_migrations", "store_migrations")] + ([("vector_migrations", "vector_migrations")] if s.get("index") else [])
        for part, n in names:
            t = table(s["kind"], n)
            if not t.get("lib"):
                t["acc"], t["cols"] = [a for a in t["acc"] if a["who"] or a["fn"]], []
            t["lib"], t["how"] = part, s["how"]
            if s.get("guess"):
                t["guess"] = True
            t["cols"] = t["cols"] or _lib_cols(s["kind"], part, s["how"])
            t.pop("why", None)
            at = [s["file"], s["line"]]
            new = []
            if part.endswith("migrations"):
                new += [{"rw": "write", "at": [x["file"], x["line"]], "fn": x["fn"].split("::")[1] or None, "who": [list(w) for w in own[x["fn"]]], "op": "setup"} for x in ways["store" if store else "ck"].values() if x["rw"] == "setup"]
            elif not store:
                new.append({"rw": "write", "at": at, "fn": None, "who": [["lib", s["cls"]]]})
                new += [{"rw": "read", "at": [e["file"], e["line"]], "fn": e["function"], "who": [["api", q] for q in e["routes"]], "op": "graph"} for e in graphs]
            if not part.endswith("migrations"):
                for x in ways["store" if store else "ck"].values():
                    for rw in {"both": ("read", "write"), "setup": (), "drop": ("write",)}.get(x["rw"], (x["rw"],)):
                        new.append({"rw": rw, "at": [x["file"], x["line"]], "fn": x["fn"].split("::")[1] or None, "who": [list(w) for w in own[x["fn"]]], "op": x["op"], **({"drop": True} if x["rw"] == "drop" else {})})
            for a in new:
                a["cols"] = []
                if a not in t["acc"]:
                    t["acc"].append(a)
    for (kind, low), t in out.items():  # the schemas the code names it with ("" = none): a database can have one name in several
        if kind in SQL_KINDS and not t.get("lib"):
            sch = r.within.get(low, set()) | {d.get("schema") or "" for d in (known.get(low), defs.get((kind, low)), sqlf.get(low)) if d}
            if sch - {""}:
                t["sch"] = sorted(sch)
    stores = _stores(r, inf, out, home)
    seen = set()
    unknown = [u for u in r.unknown if (k := (u["why"], u.get("kind"), u["file"], u["line"])) not in seen and not seen.add(k)]
    first: dict[str, tuple] = {}
    for m in r.mods:
        for n in _all(r.p.trees[m]):
            if isinstance(n, (ast.Import, ast.ImportFrom)):
                for nm in [(getattr(n, "module", "") or "").split(".")[0], *(a.name.split(".")[0] for a in n.names if isinstance(n, ast.Import))]:
                    first.setdefault(nm, (m, n.lineno))
    for lib, kind in LIBS.items():  # a database client is imported and no read or write of it was found: say so
        at = first.get(lib) if kind not in {s["kind"] for s in stores} else None
        if at:
            unknown.append({"why": "lib", "kind": kind, "file": r.p.rel(at[0]), "line": at[1]})
    order = {k: i for i, k in enumerate(LABEL)}
    tabs = sorted(out.values(), key=lambda t: (order.get(t["db"], 99), not t.get("lib"), bool(t.get("unk")), 0 if t.get("lib") else t["n"].lower()))
    return {"v": VERSION, "parser": bool(r.lib), "partial": r.partial, **({"left": [len(r.left), r.left[:5]]} if r.left else {}), "stores": sorted(stores, key=lambda s: (order.get(s["kind"], 99), bool(s.get("lib")))), "tables": tabs,
            "unknown": unknown, "savers": savers, "ck": growth(model, r)}


SAY = {"double": "appended to a list that nodes return again with the whole State: may double at each of them", "append": "appended, and a node returns the whole State again",
       "messages": "chat messages pile up", "docs": "retrieved documents", "table": "a whole table", "bytes": "file bytes", "api": "a whole API response"}  # fmt: skip


def _use(t: dict) -> list[str]:
    out = []
    for a in t["acc"]:
        who = ", ".join(f"{k} `{n}`" for k, n in a["who"][:12]) or (f"code `{a['fn']}`" if a.get("fn") else "code")
        out.append(f"- {a['rw']}{' (deletes rows)' if a.get('drop') else ''}: {who}, {a['at'][0]}:{a['at'][1]}" + (f" [{', '.join(a['cols'][:20])}]" if a["cols"] else ""))
    return out


def summary_md(model: dict, key: str = "") -> str:
    """The data part of ``get_infra``: tables, who reads and writes them, State fields worth a look. Read from the code only."""
    d = model.get("data")
    if not d:
        return ""
    if key:
        ts = [t for t in d["tables"] if t["n"] and t["n"].lower() == key.lower().removeprefix("table.")]
        return "\n".join(line for t in ts for line in (f"# data `{t['n']}` ({LABEL.get(t['db'], t['db'])}{'; name is a guess' if t.get('soft') or t.get('guess') else ''})",
                                                       *([f"- purpose: {t['why']['t']} ({t['why']['at'][0]}:{t['why']['at'][1]})"] if t.get("why") else []),
                                                       *(f"- {c['name']}: {c['type'] or 'type unknown'}{' PK' if c['pk'] else ''}{' FK ' + c['fk'] if c['fk'] else ''}" for c in t["cols"][:60]), *_use(t)))
    lines = ["", "## Data the code reads and writes (from the source; sizes are not known here)"]
    lines += ["- SQL text was not read (sqlglot could not be loaded): tables may be missing"] if not d["parser"] else []
    if d.get("left") or d["partial"]:
        n, some = d.get("left") or (0, [])
        lines.append(f"- NOT COMPLETE: the project is too large to read to the end, so storage, tables, models, APIs and callers may be missing ({n} files not read: {', '.join(some)}{', ...' if n > len(some) else ''})")
    for t in d["tables"]:
        n = {rw: len({tuple(w) for a in t["acc"] if a["rw"] in (rw, "both") for w in a["who"]}) for rw in ("write", "read")}
        lines.append(f"- {LABEL.get(t['db'], t['db'])} `{t['n'] or 'name decided at run time'}`: written by {n['write']}, read by {n['read']}{' (LangGraph)' if t.get('lib') else ''}")
    if d["unknown"]:
        lines.append(f"- not resolved ({len(d['unknown'])}): " + ", ".join(f"{u['file']}:{u['line']} ({u['why']})" for u in d["unknown"][:20]))
    if d.get("models") or d.get("apis"):
        by = lambda x: ", ".join(dict.fromkeys(n for c in x["calls"] for _k, n in c["who"])) or "no caller found"  # noqa: E731
        at = lambda p: f" (value comes from {p[0]}:{p[1]})" if p else ""  # noqa: E731
        alt = lambda l: f" or {', '.join(l)}" if l else ""  # noqa: E731
        lines += [f"- {m['type']} model `{m['envn'] or m['n'] or 'name not found'}`{alt((m.get('also') or {}).get(m['envn']))}{'' if m['envn'] or m['n'] else at(m.get('from'))} ({m.get('cls') or 'client not found'}{', endpoint ' + m['env'][0] + alt((m.get('also') or {}).get(m['env'][0])) if m.get('env') else ''}): called by {by(m)}" for m in d["models"]]
        lines += [f"- {a['type']} `{a['n'] or 'address not found'}`{alt(a.get('also'))}{'' if a['n'] else at((a.get('from') or [None])[0])}: " + ", ".join(dict.fromkeys(c["ep"] for c in a["calls"][:12])) + f"; called by {by(a)}" for a in d["apis"]]
        lines += [f"- not connected from this code (this is not an outage): {o['label']} `{o['n']}` {o['at'][0]}:{o['at'][1]}" for o in d["off"]]
    kinds = sorted({s["cls"] for s in d["savers"]})
    lines.append("- checkpointer: " + (", ".join(kinds) if kinds else "none found in the code"))
    for f in d["ck"]["fields"]:
        lines += [f"- State field `{f['n']}` may grow (a guess from the code): {SAY.get(w['k'], w['k'])}, {w['at'][0]}:{w['at'][1]}" for w in f["why"] if w.get("at")]
    return "\n".join(lines)


def _demo() -> None:  # self-check: python -m langgraph_swagger.dbmap
    import tempfile
    import textwrap

    files = {
        "state.py": """
            from typing import Annotated, TypedDict
            def keep(left, right):
                old, new = list(left or []), list(right or [])
                if any(x.get("__clear__") for x in new):
                    new = [x for x in new if not x.get("__clear__")]
                    old = []
                return old + new
            def unique(left, right):
                have = {x["id"] for x in left}
                return left + [x for x in right if x["id"] not in have]
            def last(left, right):
                return (left + right)[-20:]
            class Trip(TypedDict):
                checks: Annotated[list[dict], keep]
                seen: Annotated[list[dict], unique]
                recent: Annotated[list[dict], last]
                city: str
            """,
        "db.py": """
            import os
            import psycopg, redis
            from pymongo import MongoClient
            from pymongo.collection import Collection
            from sqlalchemy import select, update, String
            from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
            from langgraph.checkpoint.postgres import PostgresSaver
            class Base(DeclarativeBase): ...
            class Trip(Base):
                'One planned trip.'
                __tablename__ = "trips"
                id: Mapped[int] = mapped_column(primary_key=True)
                city: Mapped[str] = mapped_column(String(80))
                @classmethod
                def by_city(cls, session, city):
                    return session.execute(select(cls).where(cls.city == city))
            conn = psycopg.connect(os.environ["TRIP_DB_URL"])
            cache = redis.Redis()
            notes = MongoClient(os.environ["NOTES_URL"])["trip"]
            def rename(session, i, city):
                session.execute(update(Trip).where(Trip.id == i).values(city=city))
            def fares(city):
                return conn.execute("SELECT f.price, r.name FROM fares f JOIN routes r ON r.id = f.route_id WHERE f.city = %s", (city,))
            def run(sql):
                return conn.execute(sql)
            def drop_old():
                run("DELETE FROM fares WHERE seen_at < now()")
            def grow():
                conn.execute("alter table fares add column if not exists seat text")
            def any_sql(text):
                return conn.execute(text)
            def key(city):
                return f"fare:{city}"
            def keep_fare(city, v):
                cache.setex(key(city), 60, v)
                return cache.info().get("run_id")
            class Notes:
                def __init__(self, coll: Collection[dict]):
                    self.coll, self.n = coll, 0
                def add(self, text):
                    self.coll.insert_one({"text": text})
            box = Notes(notes["travel_notes"])
            class Shell:
                def execute(self, cmd): ...
                def grep(self, p):
                    return self.execute(f"grep {p} .")
            def saver():
                return PostgresSaver.from_conn_string(os.environ["CHECKPOINT_URL"])
            def forget(s, t):
                s.delete_thread(t)
            """,
        "nodes.py": """
            import db
            from clients import llm, call_api
            def start(state):
                state["checks"] = [{"id": 1}]
                return state
            def again(state):
                return {**state, "city": "Seoul"}
            def look(state):
                llm.with_structured_output(Plan).invoke(state["city"])
                call_api("/fares")
                return {"city": str(db.fares(state["city"]))}
            """,
        "clients.py": """
            '''Model and weather clients.'''
            import os, httpx
            from langchain_openai import ChatOpenAI
            llm = ChatOpenAI(model="gpt-4o", base_url=os.environ["LLM_URL"], api_key="never-shown", temperature=0)
            def _base():
                return os.getenv("FARE_API_URL")
            def call_api(path):
                return httpx.get(f"{_base()}{path}", timeout=5)
            """,
        "schema.sql": """
            CREATE TABLE fares (id SERIAL PRIMARY KEY, price NUMERIC(10, 2), city TEXT, route_id INT REFERENCES routes(id), seen_at TIMESTAMP);
            COMMENT ON TABLE fares IS 'Prices we saw';
            CREATE TABLE audit_log (id INT PRIMARY KEY);
            """,
    }
    with tempfile.TemporaryDirectory() as d:
        for n, t in files.items():
            with open(os.path.join(d, n), "w", encoding="utf-8") as fh:
                fh.write(textwrap.dedent(t))
        f = lambda n, w=(), r=(), fn="": {"name": n, "func": {"file": "nodes.py", "line": 0, "qualname": fn or n}, "writes": list(w), "write_sites": {x: [["nodes.py", 4]] for x in w}, "reads": list(r)}  # noqa: E731
        cols = [("checks", "list[dict]", "keep", 14), ("seen", "list[dict]", "unique", 15), ("recent", "list[dict]", "last", 16), ("city", "str", None, 17)]
        model = {"graphs": [{"id": "main", "state_schema": "s", "nodes": [f("start", ["checks"]), *(f(f"again{i}", ["city"], fn="again") for i in range(4)), f("look", ["city"], ["city"])],
                             "edges": [{"source": a, "target": b} for a, b in zip(["__start__", "start", "again0", "again1", "again2", "again3"], ["start", "again0", "again1", "again2", "again3", "look"])]}],
                 "schemas": {"s": {"id": "s", "name": "Trip", "file": "state.py", "line": 13, "fields": [{"name": n, "type": t, "reducer": r, "site": ["state.py", at]} for n, t, r, at in cols]}},
                 "infra": {"tables": [{"name": "trips", "columns": [{"name": "id", "type": "Integer", "pk": True}], "sources": []}, {"name": "only_sql", "columns": [], "sources": []}]},
                 "entrypoints": [], "tools": []}  # fmt: skip
        attach(model, d)
        got = model["data"]
        by = {t["n"]: t for t in got["tables"]}
        rw = lambda n: {(a["rw"], *a["cols"]) for a in by[n]["acc"]}  # noqa: E731
        assert got["parser"] and not got["partial"], got
        assert {"trips", "only_sql", "fares", "routes", "travel_notes", "fare:*", "checkpoints", "checkpoint_blobs", "checkpoint_writes", "checkpoint_migrations", "audit_log"} == set(by), sorted(by)
        assert by["fares"]["why"]["t"] == "Prices we saw" and by["trips"]["why"]["t"] == "One planned trip." and not by["audit_log"]["acc"]
        assert {c["name"]: c["type"] for c in by["fares"]["cols"]}["price"] == "decimal(10,2)" and "seat" in str(by["fares"]["cols"]) and not any(c.get("seen") for c in by["fares"]["cols"]), by["fares"]["cols"]
        m, api = got["models"][0], got["apis"][0]
        assert (m["n"], m["env"], m["calls"][0]["out"], m["calls"][0]["who"]) == ("gpt-4o", ["LLM_URL"], "Plan", [["node", "main › look"]]) and "never-shown" not in str(got), m
        assert (api["n"], api["calls"][0]["ep"], api["calls"][0]["who"]) == ("FARE_API_URL", "GET /fares", [["node", "main › look"]]), api
        assert ("read", "*", "city") in rw("trips") and ("write", "city") in rw("trips"), rw("trips")
        assert ("read", "city", "price", "route_id") in rw("fares") and any(a.get("drop") for a in by["fares"]["acc"]), rw("fares")
        assert rw("travel_notes") == {("write", "text")} and {a["rw"] for a in by["fare:*"]["acc"]} == {"write"}
        assert ["node", "main › look"] in by["routes"]["acc"][0]["who"], by["routes"]
        assert [(u["why"], u["file"]) for u in got["unknown"]] == [("sql", "db.py")], got["unknown"]  # any_sql(text); the shell's grep is not SQL
        assert "TRIP_DB_URL" in str(got["stores"]) and "CHECKPOINT_URL" in str(got["stores"])
        ck = {c["n"]: c for c in got["ck"]["fields"]}
        assert [w["k"] for w in ck["checks"]["why"]] == ["double"] and ck["checks"]["why"][0]["at"] == ["state.py", 3], ck["checks"]
        assert all(ck[n]["lv"] == 0 for n in ("seen", "recent", "city")), {n: c["why"] for n, c in ck.items()}  # they drop or replace
        assert len(ck["checks"]["again"]) == 5 and not ck["city"]["again"][1:] and got["ck"]["deletes"][0]["what"] == "delete_thread"

        said = summary_md(model)
        assert "`fares`: written by" in said and "`checks` may grow" in said and "db.py:" in summary_md(model, "fares"), said

        # without sqlglot, or with a broken one: the rest is read, and the page is told
        keep = {k: m for k, m in sys.modules.items() if k.split(".")[0] == "sqlglot"}
        for broken in (None, type(sys)("sqlglot")):
            for k in keep:
                sys.modules.pop(k, None)
            sys.modules["sqlglot"] = broken  # type: ignore[assignment]
            path, sys.path[:] = list(sys.path), [p for p in sys.path if not os.path.isdir(os.path.join(p or ".", "sqlglot"))]
            try:
                attach(model, d)
            finally:
                sys.path[:] = path
            assert model["data"]["parser"] is False and {"trips", "travel_notes", "fare:*"} <= {t["n"] for t in model["data"]["tables"]}
        sys.modules.pop("sqlglot", None)
        sys.modules.update(keep)
    print("dbmap ok")


def _demo_names() -> None:
    """Where a name, an address and a purpose come from; and a reading that stops says what it did not read."""
    import tempfile
    import textwrap

    files = {
        "conf.py": """
            '''Settings of the service.'''
            import os
            class Conf:
                def __init__(self): self.d = dict(os.environ)
                def get(self, name, default=None):
                    return os.environ.get(name, default)
            conf = Conf()
            """,
        "login.py": """
            '''Token helper for the database.'''
            import asyncpg
            async def open_with_token(dsn):
                return await asyncpg.connect(dsn)
            """,
        "chats.py": """
            '''Chats of every trip.'''
            import os, asyncpg
            async def pool():
                global P
                P = await asyncpg.create_pool(os.environ["CHATS_DB_URL"])
                return P
            async def last(c):
                return await (await asyncpg.create_pool(os.environ["CHATS_DB_URL"])).fetch("SELECT id FROM chats WHERE c = $1", c)
            """,
        "saver.py": """
            import os
            from psycopg_pool import AsyncConnectionPool
            from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
            async def saver():
                pool = AsyncConnectionPool(conninfo=os.environ["STEPS_DB_URL"])
                return AsyncPostgresSaver(pool)
            """,
        "ask.py": """
            '''Plans and vectors.'''
            import json, httpx, urllib.request
            from conf import conf
            from langchain_openai import ChatOpenAI
            def plan_settings():
                return conf.get("trip-plan-url"), conf.get("trip-plan-model")
            def planner():
                '''The model that plans a trip.'''
                url, name = plan_settings()
                return ChatOpenAI(model=name, base_url=url)
            MODES = {"search": {"model": conf.get("trip-vector-model"), "url": conf.get("trip-vector-url")}}
            class Vectors:
                '''Vectors from the model server.'''
                def __init__(self, mode):
                    self.base = MODES[mode]["url"]
                    self.model = MODES[mode]["model"]
                def make(self, text):
                    return httpx.post(f"{self.base}/v1/embeddings", json={"model": self.model, "input": text}).json()
            vectors = Vectors("search")
            def look(q):
                req = urllib.request.Request(conf.get("trip-index-url") + "/indexes/trips/docs/search?api-version=1", data=json.dumps({"search": q}).encode(), method="POST")
                return urllib.request.urlopen(req).read()
            def _fare_base():
                return conf.get("trip-fare-url") or conf.get("trip-old-fare-url")
            def fare(path):
                return httpx.get(_fare_base() + path)
            def other(where):
                return httpx.get(where.address + "/seats")
            """,
        "log.py": """
            import os
            from pymongo import MongoClient
            logs = MongoClient(os.environ["LOGS_URL"])["trip"]["logs"]
            def _row(role, text):
                return {"role": role, "text": text}
            def keep(text):
                logs.insert_one(_row("user", text))
            """,
        "nodes.py": """
            import ask
            def plan(state):
                ask.vectors.make("x"); ask.look("x"); ask.fare("/fares"); ask.other(state["w"])
                return {"plan": ask.planner().invoke(state["q"])}
            """,
    }  # fmt: skip
    global STEPS
    with tempfile.TemporaryDirectory() as d:
        for n, t in files.items():
            with open(os.path.join(d, n), "w", encoding="utf-8") as fh:
                fh.write(textwrap.dedent(t))
        base = lambda: {"graphs": [{"id": "main", "nodes": [{"name": "plan", "func": {"file": "nodes.py", "line": 3, "qualname": "plan"}}], "edges": []}], "schemas": {}, "entrypoints": [], "tools": []}  # noqa: E731
        attach(m := base(), d)
        got = m["data"]
        md = {x["type"]: x for x in got["models"]}
        assert (md["LLM"]["envn"], md["LLM"]["env"], md["LLM"]["why"]["t"]) == ("trip-plan-model", ["trip-plan-url"], "The model that plans a trip."), md["LLM"]
        assert (md["Embedding"]["envn"], md["Embedding"]["env"], md["Embedding"]["why"]["t"]) == ("trip-vector-model", ["trip-vector-url"], "Vectors from the model server."), md["Embedding"]
        assert md["Embedding"]["calls"][0]["who"] == [["node", "main › plan"]], md["Embedding"]
        ap = {a["n"]: a for a in got["apis"]}
        assert set(ap) == {"trip-fare-url", None} and ap["trip-fare-url"]["also"] == ["trip-old-fare-url"] and not ap["trip-fare-url"]["why"], ap  # ask.py does several things: its first line is not about this API
        assert ap[None]["from"][0][0] == "ask.py", ap[None]
        st = {(s["kind"], bool(s.get("lib"))): s for s in got["stores"]}
        assert st[("postgres", False)]["why"]["t"] == "Chats of every trip.", got["stores"]  # not the token helper's
        assert "STEPS_DB_URL" in str(st[("postgres", True)]) and "STEPS_DB_URL" not in str(st[("postgres", False)]), got["stores"]
        assert "trip-index-url" in str(st[("search", False)]) and not st[("search", False)]["why"], got["stores"]
        assert [c["name"] for t in got["tables"] if t["n"] == "logs" for c in t["cols"]] == ["role", "text"], got["tables"]
        said = summary_md(m)
        assert "trip-fare-url` or trip-old-fare-url" in said and "value comes from ask.py:" in said and "NOT COMPLETE" not in said, said
        attach(m2 := base(), d)
        assert m2["data"] == got  # the same code, the same page
        keep, STEPS = STEPS, 40
        try:
            attach(m3 := base(), d)
        finally:
            STEPS = keep
        assert m3["data"]["partial"] and m3["data"]["left"][0] and "NOT COMPLETE" in summary_md(m3), m3["data"]


if __name__ == "__main__":
    _demo_names()
    _demo()
