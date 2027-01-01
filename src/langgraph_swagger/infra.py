# ruff: noqa: E501
"""Infra view: what the agent runs on, read from the repo's own files (no network, no cloud login).

``scan(root)`` reads Terraform (.tf / .tf.json), Dockerfiles, docker compose, plain k8s manifests
(Kustomize detected), GitHub Actions deploy steps, LiteLLM gateway configs, ``.env`` templates,
Alembic migrations, SQLAlchemy / SQLModel models and SQL strings in Python, and returns the
``model["infra"]`` block. ``link(model)`` then joins it to the graph: the analyzer's ``resource``
events and each node's env reads (live mode only) become ``links``.

Values are never kept. Only an allow-list of attributes survives (name, sku, version, replicas,
port, image, kind, model); env entries keep names and where they are read / set; a secret keeps
the resource it points to, never its text. YAML needs PyYAML, which every LangGraph venv has
(langchain-core depends on it); without it YAML files are skipped and reported.
"""

from __future__ import annotations

import ast
import json
import os
import re
import time
from pathlib import Path

from langgraph_swagger import envnames, miniyaml
from langgraph_swagger.uses import _link, _ups

try:
    import yaml
except ImportError:  # the app's own Python (a map drawn without the project's environment)
    yaml = None

VERSION = 1
MAX_BYTES = 1_000_000
LIMIT = 100_000_000  # characters read (YAML and Terraform count ten times: slow to parse). Counted, not timed: a busy computer must not change the result
MAX_RESOURCES = 200
SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".terraform", "dist", "build",
             ".langgraph-swagger", ".mypy_cache", ".pytest_cache", ".ruff_cache", ".tox", "site-packages"}  # fmt: skip
SECRETY = re.compile(r"KEY|SECRET|PASSWORD|PASSWD|PWD|TOKEN|CONN(ECTION)?_?STR|CREDENTIAL|DSN|DATABASE_URL|PRIVATE", re.I)
# read by SDKs without any line of the agent's code: never "unused"
SDK_ENV = re.compile(r"^(OPENAI_|AZURE_OPENAI_|ANTHROPIC_|LANGCHAIN_|LANGSMITH_|LANGFUSE_|GOOGLE_|GEMINI_|COHERE_|MISTRAL_|GROQ_|"
                     r"AWS_|AZURE_CLIENT_|AZURE_TENANT_|AZURE_SUBSCRIPTION_|AZURE_FEDERATED_|OTEL_|HF_|HUGGINGFACE)")
ADDRESSY = re.compile(r"URL|URI|HOST|ENDPOINT|BASE|ADDR|SERVER", re.I)

# (pattern on a terraform type, image or service name) -> kind, category, label. First match wins.
KINDS = [
    (r"container_app_environment", "platform", "ops", "Container Apps 환경"),
    (r"kubernetes_cluster", "platform", "ops", "AKS"),
    (r"app_service_plan|service_plan", "platform", "ops", "App Service plan"),
    (r"container_app\b|container_app$|kubernetes_deployment|linux_web_app|windows_web_app|app_service\b|function_app|container_group", "container", "agent", "Container App"),
    (r"cognitive_deployment", "llm", "llm", "Model deployment"),
    (r"cognitive_account|openai", "openai", "llm", "Azure OpenAI"),
    (r"litellm", "gateway", "llm", "LiteLLM"),
    (r"langfuse|langsmith|otel|jaeger|phoenix", "observability", "ops", "Tracing"),
    (r"_server_database$|sql_database$|_sql_container$|mongo_database$|cosmosdb_.*_(database|container|collection)$|_firewall_rule$|_configuration$", "database", "data", "Database"),
    (r"postgres|pgvector|postgis|timescale", "postgres", "data", "PostgreSQL"),
    (r"mysql|mariadb", "mysql", "data", "MySQL"),
    (r"cosmosdb|cosmos", "cosmos", "data", "Cosmos DB"),
    (r"redis|valkey|dragonfly|keydb", "redis", "data", "Redis"),
    (r"search_service|cognitive_search", "search", "data", "AI Search"),
    (r"elasticsearch|opensearch", "search", "data", "Elasticsearch"),
    (r"qdrant", "vector", "data", "Qdrant"),
    (r"weaviate|milvus|chroma|pinecone", "vector", "data", "Vector DB"),
    (r"mongo", "mongo", "data", "MongoDB"),
    (r"storage_account|storage_container|blob|minio|azurite|\bs3", "storage", "data", "Storage"),
    (r"servicebus|eventhub|kafka|rabbitmq|nats", "queue", "data", "Queue"),
    (r"key_vault_secret", "secret", "ops", "Key Vault secret"),
    (r"key_vault", "keyvault", "ops", "Key Vault"),
    (r"log_analytics", "monitoring", "ops", "Log Analytics"),
    (r"application_insights", "monitoring", "ops", "App Insights"),
    (r"monitor", "monitoring", "ops", "Monitoring"),
    (r"container_registry|\bacr\b", "registry", "ops", "Container Registry"),
    (r"resource_group", "rg", "ops", "Resource group"),
    (r"virtual_network", "network", "ops", "VNet"),
    (r"subnet|private_endpoint|private_dns|network_security|public_ip|application_gateway|front_door", "network", "ops", "Network"),
]


def _yaml_docs(text: str) -> list:
    return list(yaml.safe_load_all(text)) if yaml else miniyaml.load_all(text)


def kind_of(text: str) -> tuple[str, str, str]:
    for pat, kind, cat, label in KINDS:
        if re.search(pat, text, re.I):
            return kind, cat, label
    return "other", "ops", "Other"


def _line(text: str, idx: int) -> int:
    return text.count("\n", 0, idx) + 1


class _Scan:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.t0 = time.process_time()
        self.res: list[dict] = []
        self.env_def: list[dict] = []  # {name, source, file, line, resource, ref, conf}
        self.env_set: dict[str, list] = {}  # NAME -> where the code sets it itself (os.environ["X"] = ...)
        self.env_read: list[dict] = []  # {name, file, line, default, via, dynamic, secret}
        self.tables: dict[str, dict] = {}
        self.revs: dict[str, dict] = {}
        self.counts: dict[str, int] = {}
        self.skipped: list[dict] = []
        self.partial = self.spent = 0
        self.stopped = False
        self.notes: list[str] = []
        self.kustomize: list[str] = []
        self.variants: set[str] = set()
        self.tf: dict[str, dict] = {}  # dir -> {"blocks": [...], "vars": {}, "locals": {}, "tfvars": {variant: {var: value}}}
        self.secret_like: set[str] = set()  # SecretStr fields
        self.confs: set[str] = set()  # files with a settings class
        self.envy: set[str] = set()  # those that speak of the environment
        self.py: dict[str, str | ast.Module] = {}  # every Python file: its text, or its tree when it was read already

    # ------------------------------------------------------------------ walk
    def files(self):
        for dp, dn, fn in os.walk(self.root):
            dn[:] = sorted(d for d in dn if d not in SKIP_DIRS and not d.endswith(".egg-info"))
            for f in sorted(fn):
                yield Path(dp) / f

    def run(self) -> None:
        for p in self.files():
            if self.spent > LIMIT and not self.stopped:
                self.stopped = True
                self.skipped.append({"file": p.relative_to(self.root).as_posix(), "reason": "limit"})
                self.partial += 1
            if self.stopped:  # the environment is still looked for: a wrong list of variables is worse than a slow map
                if p.suffix == ".py":
                    try:
                        text = p.read_text("utf-8", errors="replace") if p.stat().st_size <= MAX_BYTES else ""
                    except OSError:
                        continue
                    self.keep_py(p.relative_to(self.root).as_posix(), text)
                continue
            rel = p.relative_to(self.root).as_posix()
            low = p.name.lower()
            kind = self.kind_of_file(rel, low)
            if not kind:
                continue
            try:
                if p.stat().st_size > MAX_BYTES:
                    self.skipped.append({"file": rel, "reason": "size"})
                    continue
                text = p.read_text("utf-8", errors="replace")
            except OSError:
                continue
            try:
                got = getattr(self, "f_" + kind)(rel, text)
            except Exception:  # one odd file never breaks the map
                self.skipped.append({"file": rel, "reason": "parse"})
                continue
            finally:
                self.spent += len(text) * (1 if kind == "python" else 10)
            if got is not False:
                self.counts[kind if kind != "yaml" else got or "yaml"] = self.counts.get(kind if kind != "yaml" else got or "yaml", 0) + 1
        self.finish_tf()
        self.finish_alembic()

    @staticmethod
    def kind_of_file(rel: str, low: str) -> str | None:
        if low.endswith((".tf", ".tf.json")):
            return "terraform"
        if low.endswith((".tfvars", ".tfvars.json")) and not low.endswith(".json"):
            return "tfvars"
        if low == "dockerfile" or low.startswith("dockerfile.") or low.endswith(".dockerfile"):
            return "docker"
        if low.endswith((".yml", ".yaml")):
            return "yaml"
        if low.startswith(".env") and re.search(r"\.(example|sample|template|dist|tmpl|tpl)$", low) or low in {"env.example", "example.env", "sample.env"}:
            return "envtpl"
        if low.endswith(".py"):
            return "python"
        return None

    @staticmethod
    def yaml_relevant(rel: str, text: str) -> bool:
        return bool(re.search(r"^(services|kind|model_list|jobs|resources)\s*:", text, re.M)) or "compose" in rel.lower()

    def add(self, r: dict) -> dict:
        r.setdefault("names", {})
        r.setdefault("attrs", {})
        r.setdefault("refs", [])
        r.setdefault("conf", "confirmed")
        r.setdefault("multi", None)
        r["attrs"] = {k: v for k, v in r["attrs"].items() if v not in (None, "", [])}
        self.res.append(r)
        return r

    # ------------------------------------------------------------------ terraform
    def f_terraform(self, rel: str, text: str):
        d = self.tf.setdefault(os.path.dirname(rel), {"blocks": [], "vars": {}, "locals": {}, "tfvars": {}})
        if rel.endswith(".json"):
            j = json.loads(text)
            for typ, insts in (j.get("resource") or {}).items():
                for nm, body in (insts or {}).items():
                    body = body[0] if isinstance(body, list) and body else body
                    d["blocks"].append({"kw": "resource", "a": typ, "b": nm, "body": json.dumps(body), "json": body, "file": rel, "line": 1})
            for nm, body in (j.get("module") or {}).items():
                d["blocks"].append({"kw": "module", "a": nm, "b": None, "body": json.dumps(body), "json": body, "file": rel, "line": 1})
            for nm, body in (j.get("variable") or {}).items():
                dv = (body or {}).get("default")
                d["vars"][nm] = {"default": dv if isinstance(dv, (str, int, float, bool)) else None, "sensitive": bool((body or {}).get("sensitive"))}
            return None
        s = _strip_hcl(text)
        for m in re.finditer(r'^[ \t]*(resource|module|data|variable|locals|output)\b[^{\n]*\{', s, re.M):
            kw = m.group(1)
            labels = re.findall(r'"([^"]*)"', text[m.start() : m.end()])
            end = _block_end(s, m.end() - 1)
            blk, sblk = text[m.start() : end], s[m.start() : end]
            ln = _line(text, m.start())
            if kw == "variable" and labels:
                dv = _attr(blk, sblk, "default")
                d["vars"][labels[0]] = {"default": _literal(dv), "sensitive": bool(re.search(r"^\s*sensitive\s*=\s*true", sblk, re.M))}
            elif kw == "locals":
                for lm in re.finditer(r"^\s{1,8}(\w+)\s*=\s*(.+)$", blk, re.M):
                    if _depth(sblk, lm.start()) == 1:
                        d["locals"][lm.group(1)] = lm.group(2).strip()
            elif kw in ("resource", "module", "data") and labels:
                d["blocks"].append({"kw": kw, "a": labels[0], "b": labels[1] if len(labels) > 1 else None,
                                    "body": blk, "sbody": sblk, "file": rel, "line": ln})  # fmt: skip
        return None

    def f_tfvars(self, rel: str, text: str):
        # tfvars may hold secrets: only "name = <literal>" lines of non-sensitive, non-secret-looking
        # variables are kept, and only to fill resource names (finish_tf drops the rest)
        variant = re.sub(r"(\.auto)?\.tfvars$", "", os.path.basename(rel))
        d = self.tf.setdefault(os.path.dirname(rel), {"blocks": [], "vars": {}, "locals": {}, "tfvars": {}})
        vals = d["tfvars"].setdefault(variant, {})
        for m in re.finditer(r'^\s*(\w+)\s*=\s*"([^"\n$]*)"\s*$', text, re.M):
            if not SECRETY.search(m.group(1)):
                vals[m.group(1)] = m.group(2)
        self.variants.add(variant)
        return None

    def finish_tf(self) -> None:
        if not self.tf:
            return
        # local modules: a dir used as `source = "./x"` is read with the caller's arguments (1 level)
        mod_of: dict[str, tuple[str, str, dict]] = {}
        for dir_, d in self.tf.items():
            for b in d["blocks"]:
                if b["kw"] != "module":
                    continue
                src = b["json"].get("source") if b.get("json") else _literal(_attr(b["body"], b["sbody"], "source"))
                if isinstance(src, str) and src.startswith("."):
                    tgt = os.path.normpath(os.path.join(dir_, src)).replace(os.sep, "/")
                    tgt = "" if tgt == "." else tgt
                    args = {} if b.get("json") else {k: v.strip() for k, v in re.findall(r"^\s{1,8}(\w+)\s*=\s*(.+)$", b["body"], re.M) if k not in ("source", "version")}
                    mod_of[tgt] = (b["a"], dir_, args)
        variants = sorted(self.variants)
        for dir_, d in self.tf.items():
            prefix, ctx = "", None
            if dir_ in mod_of:
                mname, caller, args = mod_of[dir_]
                prefix, ctx = f"module.{mname}.", (self.tf.get(caller), args)
            for b in d["blocks"]:
                if b["kw"] == "module":
                    self.tf_module(d, b, prefix)
                elif b["kw"] == "resource":
                    self.tf_resource(d, b, prefix, ctx, variants)
        self.tf_secret_hop()

    def _resolve(self, d: dict, expr: str, variant: str, ctx=None, depth: int = 0) -> tuple[str, bool]:
        """Fill var./local. references from defaults (or a tfvars variant); -> (text, fully resolved)."""
        if expr is None:
            return "", False
        ok = True
        expr = expr.strip()

        def var(name: str) -> str | None:
            nonlocal ok
            if ctx and name in ctx[1]:  # module argument, resolved in the caller
                t, good = self._resolve(ctx[0] or {}, ctx[1][name], variant, None, depth + 1)
                ok = ok and good
                return t
            v = d.get("vars", {}).get(name)
            if v is None or v.get("sensitive") or SECRETY.search(name):
                ok = False
                return None
            got = d.get("tfvars", {}).get(variant, {}).get(name) if variant != "default" else None
            if got is None:
                for tv in d.get("tfvars", {}).values() if variant == "default" else []:
                    pass
                got = v.get("default")
            if got is None:
                ok = False
                return None
            return str(got).lower() if isinstance(got, bool) else str(got)

        def one(ref: str) -> str | None:
            nonlocal ok
            kind, _, name = ref.partition(".")
            if kind == "var":
                return var(name)
            if kind == "local" and depth < 6 and name in d.get("locals", {}):
                t, good = self._resolve(d, d["locals"][name], variant, ctx, depth + 1)
                ok = ok and good
                return t
            ok = False
            return None

        if re.fullmatch(r"(var|local)\.\w+", expr):
            v = one(expr)
            return (v if v is not None else expr), ok
        if expr.startswith('"') and expr.endswith('"'):
            body = expr[1:-1]

            def sub(m):
                v = one(m.group(1)) if re.fullmatch(r"(var|local)\.\w+", m.group(1)) else None
                if v is None:
                    nonlocal ok
                    ok = False
                    return m.group(0)
                return v

            return re.sub(r"\$\{([^}]+)\}", sub, body), ok
        return expr, False

    def tf_module(self, d: dict, b: dict, prefix: str) -> None:
        src = b["json"].get("source") if b.get("json") else _literal(_attr(b["body"], b["sbody"], "source"))
        local = isinstance(src, str) and src.startswith(".")
        self.add({"id": f"{prefix}module.{b['a']}", "kind": "module", "category": "ops", "label": f"module {b['a']}",
                  "source": "terraform", "file": b["file"], "line": b["line"],
                  "conf": "confirmed" if local else "unknown",
                  "attrs": {"source": src if isinstance(src, str) and not re.search(r"://|@", src) else None,
                            "version": _literal(_attr(b["body"], b.get("sbody", b["body"]), "version")) if not b.get("json") else None}})  # fmt: skip

    def tf_resource(self, d: dict, b: dict, prefix: str, ctx, variants: list[str]) -> None:
        typ, nm = b["a"], b["b"]
        rid = f"{prefix}{typ}.{nm}"
        body, sbody = b["body"], b.get("sbody", b["body"])
        js = b.get("json")
        get = (lambda k: js.get(k) if isinstance(js.get(k), (str, int, float)) else None) if js else (lambda k: _attr(body, sbody, k, top=True))
        ckind = _literal(get("kind")) if typ.endswith("cognitive_account") else None
        kind, cat, label = kind_of(typ if not ckind or ckind == "OpenAI" else f"{typ} ai")
        if kind == "other":  # a resource with no icon of its own: its type in words (aws_iam_role_policy -> iam role policy)
            label = typ.partition("_")[2].replace("_", " ") or label
        if typ.endswith("cognitive_account") and ckind and ckind != "OpenAI":
            kind, cat, label = "ai", "llm", f"AI Services ({ckind})"
        name_expr = get("name")
        names, conf = {}, "confirmed"
        if name_expr is not None:
            for v in ["default", *variants]:
                t, ok = self._resolve(d, json.dumps(name_expr) if js else str(name_expr), v, ctx)
                names[v] = t
                if not ok:
                    conf = "inferred"
            if all(names[v] == names["default"] for v in names):
                names = {"default": names["default"]}
        multi = None
        if re.search(r"^\s*for_each\s*=", sbody, re.M) and not js:
            multi = "for_each" if _depth(sbody, re.search(r"^\s*for_each\s*=", sbody, re.M).start()) == 1 else None
        if (js and "count" in js) or (not js and re.search(r"^\s*count\s*=", sbody, re.M) and _depth(sbody, re.search(r"^\s*count\s*=", sbody, re.M).start()) == 1):
            multi = "count"
        if js and "for_each" in js:
            multi = "for_each"
        attrs = {
            "sku": _literal(get("sku_name") or get("sku") or _nested(body, sbody, "sku", "name")),
            "version": _literal(get("version") or _nested(body, sbody, "model", "version")),
            "replicas": _literal(_attr(body, sbody, "min_replicas") or _attr(body, sbody, "replicas")) if not js else None,
            "port": _literal(_attr(body, sbody, "target_port")) if not js else None,
            "image": _literal(_attr(body, sbody, "image")) if not js else None,
            "kind": ckind,
            "model": _literal(_nested(body, sbody, "model", "name")) if typ.endswith("cognitive_deployment") else None,
        }
        if attrs["image"] and "${" in str(attrs["image"]):
            t, _ = self._resolve(d, json.dumps(attrs["image"]), "default", ctx)
            attrs["image"] = t
        refs = sorted(set(re.findall(r"\b((?:azurerm|azapi|aws|google|kubernetes|helm)_[a-z0-9_]+\.[a-zA-Z0-9_-]+|module\.[a-zA-Z0-9_-]+)", body)) - {f"{typ}.{nm}"})
        refs = [prefix + x if prefix and not x.startswith("module.") else x for x in refs]
        if kind == "container" and attrs["image"]:  # a container app that runs LiteLLM, Redis, ...
            k2 = kind_of(str(attrs["image"]))
            if k2[0] not in ("other", "container", "registry"):
                kind, cat, label = k2
        r = self.add({"id": rid, "kind": kind, "category": cat, "label": label, "names": names, "source": "terraform",
                      "file": b["file"], "line": b["line"], "conf": conf, "multi": multi, "attrs": attrs, "refs": refs})  # fmt: skip
        if typ.endswith("key_vault_secret"):  # the value is never kept: only what it points to
            val = _attr(body, sbody, "value") if not js else None
            r["_value_refs"] = [prefix + x for x in re.findall(r"\b((?:azurerm|azapi)_[a-z0-9_]+\.[a-zA-Z0-9_-]+)", val or "")]
        if js:
            return
        if re.search(r'dynamic\s+"env"', body):
            r["attrs"]["dynamic_env"] = True
        # secrets{} of a container app: name -> what the value points to
        secrets = {}
        for sm in re.finditer(r"\bsecret\s*\{", sbody):
            e = _block_end(sbody, sm.end() - 1)
            sb, ssb = body[sm.start() : e], sbody[sm.start() : e]
            sname = _literal(_attr(sb, ssb, "name"))
            refsv = re.findall(r"\b((?:azurerm|azapi)_[a-z0-9_]+\.[a-zA-Z0-9_-]+)", (_attr(sb, ssb, "value") or "") + " " + (_attr(sb, ssb, "key_vault_secret_id") or ""))
            secrets[sname] = [prefix + x for x in refsv]
        for em in re.finditer(r'(?<![\w"])env\s*\{', sbody):
            e = _block_end(sbody, em.end() - 1)
            eb, seb = body[em.start() : e], sbody[em.start() : e]
            n = _literal(_attr(eb, seb, "name"))
            if not n or not isinstance(n, str) or not re.fullmatch(r"[A-Za-z_][\w.-]*", n):
                continue
            sn = _literal(_attr(eb, seb, "secret_name"))
            val = _attr(eb, seb, "value") or ""
            target = secrets.get(sn, []) if sn else [prefix + x for x in re.findall(r"\b((?:azurerm|azapi)_[a-z0-9_]+\.[a-zA-Z0-9_-]+)", val)]
            self.env_def.append({"name": n, "source": "terraform", "file": b["file"], "line": b["line"] + body[: em.start()].count("\n"),
                                 "resource": rid, "_targets": target, "secret": bool(sn)})  # fmt: skip
        am = re.search(r"\b(app_settings|environment_variables)\s*=\s*\{", sbody)
        if am:
            e = _block_end(sbody, am.end() - 1)
            for km in re.finditer(r'^\s*"?([A-Za-z_][\w.-]*)"?\s*=\s*(.+)$', body[am.end() : e - 1], re.M):
                target = [prefix + x for x in re.findall(r"\b((?:azurerm|azapi)_[a-z0-9_]+\.[a-zA-Z0-9_-]+)", km.group(2))]
                self.env_def.append({"name": km.group(1), "source": "terraform", "file": b["file"],
                                     "line": b["line"] + body[: am.end() + km.start()].count("\n"), "resource": rid, "_targets": target})  # fmt: skip

    def tf_secret_hop(self) -> None:
        R = {r["id"]: r for r in self.res}
        for e in self.env_def:
            if "_targets" not in e:
                continue
            out = []
            for t in e.pop("_targets"):
                r = R.get(t)
                if r is not None and r["kind"] == "secret":  # one hop: the vault secret -> what it was made from
                    out += [x for x in r.get("_value_refs", []) if x in R and R[x]["kind"] not in ("keyvault", "secret")] or [t]
                else:
                    out.append(t)
            ref = next((x for x in out if x in R and R[x]["kind"] not in ("rg", "platform")), None)
            e["ref"] = ref
            e["conf"] = "confirmed" if ref else "inferred"
        for r in self.res:
            r.pop("_value_refs", None)

    # ------------------------------------------------------------------ docker
    def f_docker(self, rel: str, text: str):
        joined = re.sub(r"\\\n", " ", text)
        args = {m.group(1): m.group(2) for m in re.finditer(r"^ARG\s+(\w+)=(\S+)", joined, re.M)}
        froms = re.findall(r"^FROM\s+(?:--\S+\s+)?(\S+)", joined, re.M | re.I)
        image = re.sub(r"\$\{?(\w+)\}?", lambda m: args.get(m.group(1), m.group(0)), froms[-1]) if froms else None
        expose = re.findall(r"^EXPOSE\s+(\d+)", joined, re.M | re.I)
        rid = f"docker.{rel}"
        name = os.path.basename(os.path.dirname(rel)) or os.path.basename(str(self.root))
        kind = re.sub(r"(?i)^dockerfile\.?|\.?dockerfile$", "", os.path.basename(rel))  # Dockerfile.dev -> dev
        name += f" ({kind})" if kind else ""
        self.add({"id": rid, "kind": "container", "category": "agent", "label": "Docker image", "source": "docker",
                  "file": rel, "line": 1, "names": {"default": name},
                  "attrs": {"image": image, "port": expose[-1] if expose else None}})  # fmt: skip
        for m in re.finditer(r"^ENV\s+(.+)$", joined, re.M | re.I):
            body = m.group(1).strip()
            names = re.findall(r"(?:^|\s)([A-Za-z_]\w*)=", body) or [body.split()[0]]
            for n in names:
                self.env_def.append({"name": n, "source": "docker", "file": rel, "line": _line(joined, m.start()), "resource": rid, "ref": None, "conf": "confirmed"})
        return None

    # ------------------------------------------------------------------ yaml
    def f_yaml(self, rel: str, text: str):
        low = os.path.basename(rel).lower()
        if low in ("kustomization.yaml", "kustomization.yml"):
            self.kustomize.append(os.path.dirname(rel) or ".")
            return "k8s"
        if not self.yaml_relevant(rel, text):
            return False
        helm = "{{" in text
        docs = [d for d in _yaml_docs(re.sub(r"\{\{[^}]*\}\}", "templated", text)) if isinstance(d, dict)]
        got = False
        for d in docs:
            if isinstance(d.get("services"), dict) and not d.get("kind"):
                self.compose(rel, text, d)
                got = "compose"
            elif d.get("kind") and d.get("apiVersion"):
                self.k8s(rel, text, d, helm)
                got = "k8s"
            elif isinstance(d.get("model_list"), list):
                self.litellm(rel, text, d)
                got = "litellm"
            elif isinstance(d.get("jobs"), dict) and (True in d or "on" in d) and ".github" in rel:
                self.actions(rel, text, d)
                got = "ci"
        return got

    def compose(self, rel: str, text: str, d: dict) -> None:
        svcs = d["services"]
        names = set(svcs)
        override = "override" in os.path.basename(rel).lower()
        R = {r["id"]: r for r in self.res}
        for s, spec in svcs.items():
            spec = spec if isinstance(spec, dict) else {}
            ext = spec.get("extends")
            ext_svc = ext.get("service") if isinstance(ext, dict) else ext if isinstance(ext, str) else None
            rid = f"compose.{s}"
            ln = _find_line(text, rf"^\s{{2,4}}{re.escape(str(s))}\s*:")
            img = spec.get("image")
            img = img if isinstance(img, str) else None
            built = bool(spec.get("build"))
            if built and not img:
                kind, cat, label = "container", "agent", "App"
            else:
                kind, cat, label = kind_of(f"{img or ''} {s}")
                if kind == "other":
                    kind, cat, label = "container", "agent" if not img else "ops", "Service"
            if override and rid in R:
                r = R[rid]
            else:
                ports = spec.get("ports") or []
                port = str(ports[0]).split(":")[-1].split("/")[0] if ports else None
                r = self.add({"id": rid, "kind": kind, "category": cat, "label": label, "names": {"default": str(s)},
                              "source": "compose", "file": rel, "line": ln,
                              "attrs": {"image": _image(img), "port": port,
                                        "profiles": [str(x) for x in spec.get("profiles") or []] or None,
                                        "env_file": [os.path.basename(str(x)) for x in (spec.get("env_file") if isinstance(spec.get("env_file"), list) else [spec.get("env_file")] if spec.get("env_file") else [])] or None},
                              "refs": [f"compose.{x}" for x in (spec.get("depends_on") or [])]})  # fmt: skip
                R[rid] = r
            if ext_svc:
                r["refs"] = sorted(set(r["refs"]) | {f"compose.{ext_svc}"})
                r["attrs"]["extends"] = str(ext_svc)
            env = _env_items(spec.get("environment"))
            if ext_svc and isinstance(svcs.get(ext_svc), dict):
                env = {**_env_items(svcs[ext_svc].get("environment")), **env}
            for k, v in env.items():
                host = _host_of(v)
                ref = f"compose.{host}" if host in names else None
                self.env_def.append({"name": k, "source": "compose", "file": rel, "line": _find_line(text, rf"\b{re.escape(k)}\b", ln),
                                     "resource": rid, "ref": ref, "conf": "confirmed"})  # fmt: skip

    def k8s(self, rel: str, text: str, d: dict, helm: bool) -> None:
        kind = str(d["kind"])
        md = d.get("metadata") or {}
        name = str(md.get("name") or "?")
        rid = f"k8s.{kind}/{name}"
        ln = _find_line(text, rf"^\s*name:\s*['\"]?{re.escape(name)}\b")
        in_kustomize = any(rel.startswith(k + "/") or k == "." for k in self.kustomize)
        conf = "inferred" if helm or in_kustomize else "confirmed"
        if kind == "ConfigMap":
            self.add({"id": rid, "kind": "config", "category": "ops", "label": "ConfigMap", "names": {"default": name}, "source": "k8s",
                      "file": rel, "line": ln, "conf": conf, "attrs": {"keys": sorted(map(str, (d.get("data") or {})))}})  # fmt: skip
            return
        if kind == "Secret":  # key names only; values never read
            keys = sorted(map(str, {**(d.get("data") or {}), **(d.get("stringData") or {})}))
            self.add({"id": rid, "kind": "secret", "category": "ops", "label": "Secret", "names": {"default": name}, "source": "k8s",
                      "file": rel, "line": ln, "conf": conf, "attrs": {"keys": keys}})  # fmt: skip
            return
        if kind in ("Service", "Ingress", "NetworkPolicy", "HorizontalPodAutoscaler", "ServiceAccount", "Namespace",
                    "Role", "RoleBinding", "ClusterRole", "ClusterRoleBinding", "PersistentVolumeClaim", "PodDisruptionBudget"):  # fmt: skip
            self.add({"id": rid, "kind": "network" if kind in ("Service", "Ingress") else "k8s", "category": "ops", "label": kind,
                      "names": {"default": name}, "source": "k8s", "file": rel, "line": ln, "conf": conf})  # fmt: skip
            return
        spec = d.get("spec") or {}
        pod = _find_pod(spec)
        conts = [c for c in (pod.get("containers") or []) + (pod.get("initContainers") or []) if isinstance(c, dict)]
        if not conts:
            return
        imgs = [str(c.get("image") or "") for c in conts]
        rk, cat, label = kind_of(" ".join(imgs[: len(pod.get("containers") or [])]) + " " + name)
        if rk in ("other", "container"):
            rk, cat, label = "container", "agent", kind
        ports = [p.get("containerPort") for c in conts for p in (c.get("ports") or []) if isinstance(p, dict)]
        r = self.add({"id": rid, "kind": rk, "category": cat, "label": label, "names": {"default": name}, "source": "k8s",
                      "file": rel, "line": ln, "conf": conf,
                      "attrs": {"image": _image(imgs[0]) if imgs else None, "replicas": spec.get("replicas"), "port": ports[0] if ports else None,
                                "schedule": spec.get("schedule") if kind == "CronJob" else None}})  # fmt: skip
        unknown = []
        for c in conts:
            for e in c.get("env") or []:
                if not isinstance(e, dict) or "name" not in e:
                    continue
                vf = e.get("valueFrom") or {}
                ref, econf = None, conf
                if "secretKeyRef" in vf:
                    ref, econf = f"k8s.Secret/{(vf['secretKeyRef'] or {}).get('name')}", "unknown"
                elif "configMapKeyRef" in vf:
                    ref = f"k8s.ConfigMap/{(vf['configMapKeyRef'] or {}).get('name')}"
                else:
                    host = _host_of(e.get("value"))
                    ref = f"k8s.Service/{host.split('.')[0]}" if host else None
                self.env_def.append({"name": str(e["name"]), "source": "k8s", "file": rel, "line": _find_line(text, rf"name:\s*['\"]?{re.escape(str(e['name']))}\b", ln),
                                     "resource": rid, "ref": ref, "conf": econf, "secret": "secretKeyRef" in vf})  # fmt: skip
            for ef in c.get("envFrom") or []:
                if isinstance(ef, dict) and "configMapRef" in ef:
                    r.setdefault("_cm", []).append((ef["configMapRef"] or {}).get("name"))
                elif isinstance(ef, dict) and "secretRef" in ef:
                    unknown.append(f"Secret/{(ef['secretRef'] or {}).get('name')}")
        if unknown:
            r["attrs"]["env_from_unknown"] = unknown

    def litellm(self, rel: str, text: str, d: dict) -> None:
        for m in d["model_list"]:
            if not isinstance(m, dict) or not m.get("model_name"):
                continue
            alias = str(m["model_name"])
            p = m.get("litellm_params") or {}
            rid = f"litellm.{alias}"
            self.add({"id": rid, "kind": "llm", "category": "llm", "label": "LLM alias", "names": {"default": alias},
                      "source": "litellm", "file": rel, "line": _find_line(text, rf"model_name:\s*['\"]?{re.escape(alias)}\b"),
                      "attrs": {"model": p.get("model") if isinstance(p.get("model"), str) else None}})  # fmt: skip
            for v in p.values():
                if isinstance(v, str) and v.startswith("os.environ/"):
                    n = v.split("/", 1)[1]
                    self.env_def.append({"name": n, "source": "litellm", "file": rel, "line": _find_line(text, re.escape(v)), "resource": rid, "ref": None, "conf": "confirmed"})
        for sect in ("general_settings", "litellm_settings", "router_settings"):
            for v in (d.get(sect) or {}).values() if isinstance(d.get(sect), dict) else []:
                if isinstance(v, str) and v.startswith("os.environ/"):
                    self.env_def.append({"name": v.split("/", 1)[1], "source": "litellm", "file": rel, "line": _find_line(text, re.escape(v)), "resource": None, "ref": None, "conf": "confirmed"})

    DEPLOY = [
        (r"\baz\s+containerapp\s+(?:update|create|up)\b", "Container App deploy"),
        (r"\baz\s+webapp\s+(?:deploy|up|config\s+container\s+set)\b", "App Service deploy"),
        (r"\baz\s+functionapp\s+deploy\b", "Functions deploy"),
        (r"\baz\s+acr\s+build\b", "Image build (ACR)"),
        (r"\bdocker\s+push\b", "Image push"),
        (r"\bkubectl\s+(?:apply|set\s+image|rollout)\b", "kubectl"),
        (r"\bhelm\s+(?:upgrade|install)\b", "Helm release"),
        (r"\bterraform\s+apply\b", "Terraform apply"),
        (r"\balembic\s+upgrade\b", "DB migration"),
        (r"\bazd\s+(?:up|deploy|provision)\b", "azd"),
    ]

    def actions(self, rel: str, text: str, d: dict) -> None:
        n = 0
        for job, spec in d["jobs"].items():
            for st in (spec or {}).get("steps") or [] if isinstance(spec, dict) else []:
                if not isinstance(st, dict):
                    continue
                run = re.sub(r"\\\n\s*", " ", str(st.get("run") or ""))
                uses = str(st.get("uses") or "")
                hits = [(m, lab) for pat, lab in self.DEPLOY for m in [re.search(pat, run)] if m]
                target = None
                if "container-apps-deploy-action" in uses or "webapps-deploy" in uses:
                    w = st.get("with") or {}
                    target = w.get("containerAppName") or w.get("app-name")
                    hits.append((None, "Container App deploy" if "container-apps" in uses else "App Service deploy"))
                for m, lab in hits:
                    n += 1
                    tail = run[m.start() :].split("\n")[0] if m else ""
                    t = target or _flag(tail, ("--name", "-n")) or _flag(tail, ("--registry", "-r")) if m else target
                    if m and lab == "Helm release":
                        w = tail.split()
                        t = next((x for x in w[2:] if not x.startswith("-")), None)
                    if t and ("${{" in str(t) or "$" in str(t)):
                        t = None
                    self.add({"id": f"ci.{os.path.basename(rel)}#{job}.{n}", "kind": "deploy", "category": "ops", "label": lab,
                              "names": {"default": str(t)} if t else {}, "source": "ci", "file": rel,
                              "line": _find_line(text, re.escape((st.get("name") or tail.split()[0] if tail else uses) or job)),
                              "attrs": {"job": str(job), "step": str(st.get("name") or "")[:60]}})  # fmt: skip

    # ------------------------------------------------------------------ env templates
    def f_envtpl(self, rel: str, text: str):
        for i, ln in enumerate(text.splitlines(), 1):
            m = re.match(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=", ln)
            if m:  # the value never leaves this line
                self.env_def.append({"name": m.group(1), "source": "template", "file": rel, "line": i, "resource": None, "ref": None, "conf": "confirmed"})
        return None

    # ------------------------------------------------------------------ python
    def keep_py(self, rel: str, text: str) -> None:
        self.py[rel] = text
        if re.search(r"getenv|environ", text):
            self.envy.add(rel)
        if "BaseSettings" in text:
            self.confs.add(rel)

    def f_python(self, rel: str, text: str):
        self.keep_py(rel, text)
        if not re.search(r"getenv|environ|BaseSettings|__tablename__|Table\(|op\.|SELECT|INSERT|UPDATE|DELETE|select|insert|update|delete|revision", text):
            return False
        try:
            tree = ast.parse(text)
        except SyntaxError:
            self.skipped.append({"file": rel, "reason": "parse"})
            return False
        self.py[rel] = tree
        if re.search(r"^revision\s*(?::[^=]+)?=", text, re.M) and re.search(r"^def upgrade\(", text, re.M):
            self.alembic(tree, rel)
        self.orm(tree, rel)
        self.code(tree, rel)
        return None

    def table(self, name: str, schema: str | None = None) -> dict:
        if "." in name and not schema:
            schema, name = name.split(".", 1)
        key = name.lower()
        t = self.tables.setdefault(key, {"name": name, "schema": None, "conf": "confirmed", "partial": False, "columns": {}, "sources": [], "_schemas": set()})
        if schema:
            t["schema"] = schema
        t["_schemas"].add(schema)
        return t

    def rename(self, old: str, new: str) -> None:
        t = self.tables.pop(old.lower())
        t["name"] = new
        was = self.tables.get(new.lower())  # already seen in SQL strings / models: keep those sources
        if was:
            t["sources"] += was["sources"]
            t["_schemas"] |= was["_schemas"]
            for k, v in was["columns"].items():
                t["columns"].setdefault(k, v)
        self.tables[new.lower()] = t

    def alembic(self, tree: ast.Module, rel: str) -> None:
        g = {}
        for n in tree.body:
            tgt = n.targets[0] if isinstance(n, ast.Assign) and n.targets else n.target if isinstance(n, ast.AnnAssign) else None
            if isinstance(tgt, ast.Name) and getattr(n, "value", None) is not None:
                g[tgt.id] = n.value
        rv = g.get("revision")
        rev = rv.value if isinstance(rv, ast.Constant) else rel
        dv = g.get("down_revision")
        downs = [x.value for x in (dv.elts if isinstance(dv, (ast.Tuple, ast.List)) else [dv]) if isinstance(x, ast.Constant) and x.value]
        up = next((n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == "upgrade"), None)
        ops: list = []

        def walk(body, batch=None):
            for st in body:
                if isinstance(st, ast.With):
                    for it in st.items:
                        ce = it.context_expr
                        if isinstance(ce, ast.Call) and _callee(ce) == "batch_alter_table" and ce.args and isinstance(ce.args[0], ast.Constant):
                            walk(st.body, (ce.args[0].value, it.optional_vars.id if isinstance(it.optional_vars, ast.Name) else None))
                    continue
                for n in ast.walk(st):
                    if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name)):
                        continue
                    who, fn = n.func.value.id, n.func.attr
                    a = [x.value if isinstance(x, ast.Constant) else x for x in n.args]
                    if batch and who == batch[1]:
                        a = [batch[0], *a]
                    elif who != "op":
                        continue
                    kw = {k.arg: k.value for k in n.keywords}
                    ops.append((fn, a, kw, n.lineno))

        if up:
            walk(up.body)
        self.revs[rev] = {"down": downs, "ops": ops, "file": rel}

    def finish_alembic(self) -> None:
        if not self.revs:
            return
        downs = {d for r in self.revs.values() for d in r["down"]}
        heads = sorted(r for r in self.revs if r not in downs)
        order, seen = [], set()

        def visit(r):
            if r in seen or r not in self.revs:
                return
            seen.add(r)
            for d in self.revs[r]["down"]:
                visit(d)
            order.append(r)

        for h in heads:
            visit(h)
        self.alembic_heads = heads
        T = self.tables
        for r in order:
            rel = self.revs[r]["file"]
            for fn, a, kw, ln in self.revs[r]["ops"]:
                name = a[0] if a and isinstance(a[0], str) else None
                schema = _const(kw.get("schema"))
                if fn == "create_table" and name:
                    t = self.table(name, schema)
                    t["sources"].append({"kind": "alembic", "file": rel, "line": ln, "rev": r})
                    for c in a[1:]:
                        if isinstance(c, ast.Call) and _callee(c) == "Column" and c.args and isinstance(c.args[0], ast.Constant):
                            t["columns"][c.args[0].value] = _column(c)
                elif fn == "add_column" and name and len(a) > 1 and isinstance(a[1], ast.Call) and a[1].args and isinstance(a[1].args[0], ast.Constant):
                    self.table(name, schema)["columns"][a[1].args[0].value] = {**_column(a[1]), "added_in": r}
                elif fn == "drop_column" and name and len(a) > 1:
                    T.get(name.lower(), {}).get("columns", {}).pop(a[1], None)
                elif fn == "drop_table" and name:
                    T.pop(name.split(".")[-1].lower(), None)
                elif fn == "rename_table" and name and len(a) > 1 and name.lower() in T:
                    self.rename(name, a[1])
                elif fn == "alter_column" and name and len(a) > 1:
                    col = T.get(name.lower(), {}).get("columns", {}).get(a[1])
                    if col is not None and kw.get("type_") is not None:
                        col["type"] = _type(kw["type_"])
                    if col is not None and (doc := _const(kw.get("comment"))):
                        col["doc"] = str(doc)[:200]
                    if col is not None and isinstance(kw.get("new_column_name"), ast.Constant):
                        T[name.lower()]["columns"][kw["new_column_name"].value] = T[name.lower()]["columns"].pop(a[1])
                elif fn == "execute" and name:
                    self.ddl(name, rel, ln, r)

    DDL = [
        (re.compile(r"COMMENT\s+ON\s+COLUMN\s+([\w.\"]+)\s+IS\s+'((?:[^']|'')+)'", re.I), "comment"),
        (re.compile(r"CREATE\s+(?:UNLOGGED\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?([\w.\"]+)\s*\((.*)\)", re.I | re.S), "create"),
        (re.compile(r"DROP\s+TABLE\s+(?:IF\s+EXISTS\s+)?([\w.\"]+)", re.I), "drop"),
        (re.compile(r"ALTER\s+TABLE\s+([\w.\"]+)\s+ADD\s+(?:COLUMN\s+)?(?:IF\s+NOT\s+EXISTS\s+)?(\w+)\s+(\w+)", re.I), "add"),
        (re.compile(r"ALTER\s+TABLE\s+([\w.\"]+)\s+RENAME\s+TO\s+([\w.\"]+)", re.I), "rename"),
    ]

    def ddl(self, sql: str, rel: str, ln: int, rev: str) -> None:
        for rx, kind in self.DDL:
            m = rx.search(sql)
            if not m:
                continue
            name = m.group(1).replace('"', "")
            if kind == "comment":
                *_, tab, col = ["", *name.split(".")]
                if (c := self.tables.get(tab.lower(), {}).get("columns", {}).get(col)) is not None:
                    c["doc"] = m.group(2).replace("''", "'")[:200]
            elif kind == "create":
                t = self.table(name)
                t["sources"].append({"kind": "alembic", "file": rel, "line": ln, "rev": rev})
                t["partial"] = True
                for part in re.split(r",(?![^(]*\))", m.group(2)):
                    w = part.split()
                    if w and w[0].upper() not in ("PRIMARY", "FOREIGN", "CONSTRAINT", "UNIQUE", "CHECK", "INDEX"):
                        t["columns"][w[0].strip('"')] = {"name": w[0].strip('"'), "type": w[1] if len(w) > 1 else "?", "pk": "PRIMARY" in part.upper(),
                                                          "fk": None, "null": "NOT NULL" not in part.upper()}  # fmt: skip
            elif kind == "drop":
                self.tables.pop(name.split(".")[-1].lower(), None)
            elif kind == "add":
                self.table(name)["columns"][m.group(2)] = {"type": m.group(3), "pk": False, "fk": None, "null": True, "added_in": rev}
            elif kind == "rename" and name.split(".")[-1].lower() in self.tables:
                self.rename(name.split(".")[-1], m.group(2).replace('"', "").split(".")[-1])
            return
        self.partial += 1

    def orm(self, tree: ast.Module, rel: str) -> None:
        classes = {c.name: c for c in tree.body if isinstance(c, ast.ClassDef)}

        def cols_of(cls, seen=()):
            res = {}
            for b in cls.bases:  # mixins in the same file
                if isinstance(b, ast.Name) and b.id in classes and b.id not in seen:
                    res |= cols_of(classes[b.id], (*seen, cls.name))
            for s in cls.body:
                if isinstance(s, ast.Assign) and isinstance(s.value, ast.Call) and _callee(s.value) in ("Column", "mapped_column"):
                    for t in s.targets:
                        if isinstance(t, ast.Name):
                            c = _column(s.value)
                            if s.value.args and isinstance(s.value.args[0], ast.Constant) and isinstance(s.value.args[0].value, str):
                                res[s.value.args[0].value] = c
                            else:
                                res[t.id] = c
                elif isinstance(s, ast.AnnAssign) and isinstance(s.target, ast.Name) and not s.target.id.startswith("_"):
                    src = ast.unparse(s)
                    if re.search(r"relationship|Relationship|ClassVar", src) or s.target.id == "model_config":
                        continue
                    ann = ast.unparse(s.annotation)
                    m = re.match(r"Mapped\[(.+)\]$", ann)
                    if not m and not any(k.arg == "table" for k in cls.keywords) and not _sqlmodel_like(cls):
                        continue  # a plain annotation on a 1.x model is not a column
                    inner = m.group(1) if m else ann
                    fk = re.search(r"ForeignKey\(\s*['\"]([^'\"]+)", src)
                    c = {"type": inner.replace("Optional[", "").rstrip("]").split(" | ")[0], "pk": "primary_key=True" in src.replace(" ", ""),
                         "fk": fk.group(1) if fk else None, "null": "None" in inner or "Optional" in inner}  # fmt: skip
                    if isinstance(s.value, ast.Call) and _callee(s.value) in ("mapped_column", "Column") and (real := _column(s.value)["type"]) != "?":
                        c["type"] = real  # mapped_column(String(255)): what the database gets
                    if isinstance(s.value, ast.Call) and (doc := _doc(s.value)):
                        c["doc"] = doc
                    if isinstance(s.value, ast.Call) and _callee(s.value) in ("mapped_column", "Column") and s.value.args and isinstance(s.value.args[0], ast.Constant) and isinstance(s.value.args[0].value, str):
                        res[s.value.args[0].value] = c
                    else:
                        res[s.target.id] = c
            return res

        for cls in classes.values():
            tn, dyn = None, False
            for s in cls.body:
                if isinstance(s, ast.Assign) and any(getattr(t, "id", "") == "__tablename__" for t in s.targets):
                    tn = s.value.value if isinstance(s.value, ast.Constant) else None
                    dyn = tn is None
                if isinstance(s, ast.FunctionDef) and s.name == "__tablename__":
                    dyn = True
            sqlmodel_table = any(k.arg == "table" and isinstance(k.value, ast.Constant) and k.value.value is True for k in cls.keywords)
            if sqlmodel_table:
                tn = tn or cls.name.lower()
            if dyn and not tn:
                self.notes.append(f"dynamic table name: {cls.name} ({rel}:{cls.lineno})")
                continue
            if not tn:
                continue
            schema = None
            ta = next((s.value for s in cls.body if isinstance(s, ast.Assign) and any(getattr(x, "id", "") == "__table_args__" for x in s.targets)), None)
            for dct in [ta] + (list(ta.elts) if isinstance(ta, ast.Tuple) else []):
                if isinstance(dct, ast.Dict):
                    for k, v in zip(dct.keys, dct.values):
                        if isinstance(k, ast.Constant) and k.value == "schema" and isinstance(v, ast.Constant):
                            schema = v.value
            t = self.table(tn, schema)
            t["sources"].append({"kind": "orm", "file": rel, "line": cls.lineno, "class": cls.name})
            for k, v in cols_of(cls).items():
                t["columns"].setdefault(k, v)
        for n in ast.walk(tree):  # Core: Table("name", metadata, Column(...))
            if isinstance(n, ast.Call) and _callee(n) == "Table" and n.args and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str):
                t = self.table(n.args[0].value, _const(next((k.value for k in n.keywords if k.arg == "schema"), None)))
                t["sources"].append({"kind": "table", "file": rel, "line": n.lineno})
                for c in n.args[2:]:
                    if isinstance(c, ast.Call) and _callee(c) == "Column" and c.args and isinstance(c.args[0], ast.Constant):
                        t["columns"].setdefault(c.args[0].value, _column(c))

    def code(self, tree: ast.Module, rel: str) -> None:
        consts = {}
        for n in tree.body:
            if isinstance(n, (ast.Assign, ast.AnnAssign)) and isinstance(getattr(n, "value", None), ast.Constant) and isinstance(n.value.value, str):
                for t in n.targets if isinstance(n, ast.Assign) else [n.target]:
                    if isinstance(t, ast.Name):
                        consts[t.id] = n.value.value
        # SQL strings (call args, module constants); a string that stands alone, a docstring, is text
        seen = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr) and isinstance(n.value, (ast.Constant, ast.JoinedStr))}
        for n in ast.walk(tree):
            if isinstance(n, (ast.Constant, ast.JoinedStr, ast.BinOp)) and id(n) not in seen:
                s = _str_value(n, consts)
                if s is None:
                    continue
                for sub in ast.walk(n):
                    seen.add(id(sub))
                for t in _sql_tables(s):
                    self.table(t)["sources"].append({"kind": "sql", "file": rel, "line": n.lineno, "verb": _sql_verb(s)})

    # ------------------------------------------------------------------ settings classes
    def settings(self, N: envnames.Names, rel: str, cls: ast.ClassDef, depth: int = 0) -> tuple[str, list] | None:
        """(prefix, [(file, class, field)]) of a settings class: its own fields and those of the project's classes it is made from."""
        prefix, fields, found = "", [], False
        for b in cls.bases if depth < 6 else ():
            up = N._class(rel, b)
            got = self.settings(N, *up, depth + 1) if up and up[1] is not cls else None
            if got:
                prefix, fields, found = got[0] or prefix, [*fields, *got[1]], True
            elif not up:
                was = N.imports(rel).get(ast.unparse(b), ("", ""))[1] or ""  # from pydantic_settings import BaseSettings as Base
                found = found or "BaseSettings" in ast.unparse(b) + was
        if not found:
            return None
        text = lambda e: next((str(x) for x in N.ev(rel, e, {}) if isinstance(x, str)), None)  # noqa: E731
        for s in cls.body:
            if isinstance(s, (ast.Assign, ast.AnnAssign)) and any(getattr(t, "id", "") == "model_config" for t in (s.targets if isinstance(s, ast.Assign) else [s.target])):
                v = s.value
                kv = [(k.arg, k.value) for k in v.keywords] if isinstance(v, ast.Call) else [(getattr(k, "value", None), x) for k, x in zip(v.keys, v.values)] if isinstance(v, ast.Dict) else []
                prefix = next((p for k, x in kv if k == "env_prefix" and (p := text(x)) is not None), prefix)
            if isinstance(s, ast.ClassDef) and s.name == "Config":
                for x in s.body:
                    if isinstance(x, ast.Assign) and any(getattr(t, "id", "") == "env_prefix" for t in x.targets):
                        prefix = text(x.value) if text(x.value) is not None else prefix
        mine = [s for s in cls.body if isinstance(s, ast.AnnAssign) and isinstance(s.target, ast.Name) and s.target.id != "model_config" and not s.target.id.startswith("_") and "ClassVar" not in ast.unparse(s.annotation)]
        over = {s.target.id for s in mine}
        return prefix, [*(x for x in fields if x[2].target.id not in over), *((rel, cls, s) for s in mine)]

    def setting(self, N: envnames.Names, rel: str, cls: ast.ClassDef, s: ast.AnnAssign, prefix: str) -> list[dict]:
        names = [(prefix + s.target.id).upper()]
        default, val, made = s.value is not None, s.value, None
        kws = [k for c in ast.walk(s.annotation) if isinstance(c, ast.Call) and _callee(c) == "Field" for k in c.keywords]  # Annotated[int, Field(alias="X")]
        if isinstance(s.value, ast.Call) and _callee(s.value) == "Field":
            kws += s.value.keywords
            kw = {k.arg: k.value for k in s.value.keywords}
            val, made = kw.get("default", s.value.args[0] if s.value.args else None), kw.get("default_factory")
            default = bool(s.value.args and not (isinstance(s.value.args[0], ast.Constant) and s.value.args[0].value is Ellipsis)) or any(k.arg in ("default", "default_factory") for k in s.value.keywords)
        for k in kws:
            if k.arg in ("alias", "validation_alias", "env"):
                vals = k.value.args if isinstance(k.value, ast.Call) else k.value.elts if isinstance(k.value, (ast.List, ast.Tuple)) else [k.value]
                names = [str(x) for v in vals for x in N.ev(rel, v, {}) if isinstance(x, str)] or names
        secret = "SecretStr" in ast.unparse(s.annotation)
        # several names for one setting: any of them will do, so none of them is needed by itself
        return [{"name": nm, "file": rel, "line": s.lineno, "default": default, "via": f"{cls.name}.{s.target.id}", "secret": secret,
                 "required": False if default else True if len(names) == 1 else None, **(_env_default(nm, val, made) if default else {})} for nm in names]  # fmt: skip

    # ------------------------------------------------------------------ os.getenv / os.environ
    def environ(self, model: dict, exclude: tuple = (), imports: tuple = ()) -> None:
        """Every read of the environment: which names it can be, whether it stops without them, and whether a run gets there."""
        spent, whole = 0, True
        trees: dict[str, ast.Module] = {}
        for rel in sorted(self.py, key=lambda f: f not in self.envy and f not in self.confs):
            x = self.py[rel]
            spent += len(x) if isinstance(x, str) else 0
            if spent > LIMIT:
                if "limit" not in {y["reason"] for y in self.skipped}:
                    self.skipped.append({"file": rel, "reason": "limit"})
                whole = False
                break
            try:
                tree = ast.parse(x) if isinstance(x, str) else x
                envnames.prepare(tree)
                trees[rel] = tree
            except (SyntaxError, ValueError, RecursionError):
                continue
        if not whole:  # not every file was seen: then nothing is said about what a run reaches
            model = {}
        start = {*(model.get("meta") or {}).get("ran", []), *envnames.roots_of(self.root)} if model else ()
        N = envnames.Names(trees, model, exclude, start, imports if model else (), not whole)

        def where(rel: str, n: ast.AST | None = None) -> dict:
            if rel not in N.files:
                return {"side": True} if N.side(rel) else {"off": True}
            return {} if n is None or N.reached(rel, n) else {"idle": True}

        rows: dict[tuple, dict] = {}
        for rel in N.T:
            for cls in N.nodes(rel, ast.ClassDef):
                got = self.settings(N, rel, cls) if cls.bases else None
                for at, owner, s in got[1] if got else ():
                    for r in self.setting(N, at, owner, s, got[0]):
                        rows.setdefault((r["name"], at, r["line"]), r | where(at))
        self.env_read += rows.values()
        for rel in N.T:
            for n in sorted(N.nodes(rel, ast.Subscript, ast.Call, ast.Compare), key=lambda n: (n.lineno, n.col_offset)):
                try:
                    self._env_at(N, rel, n, where)
                except RecursionError:
                    self.skipped.append({"file": rel, "reason": "parse"})

    def _env_at(self, N: envnames.Names, rel: str, n: ast.expr, where) -> None:
        node = val = None
        has = named = False  # named: os.environ or os.getenv under another name
        if isinstance(n, ast.Subscript) and re.fullmatch(r"(os\.)?environ", ast.unparse(n.value)):
            if isinstance(n.ctx, ast.Store):
                at = where(rel, n)
                for k in N.names(rel, n.slice)[0] if "side" not in at else ():
                    old = self.env_set.get(k.upper())
                    if not old or len(old) > 2 and not at:  # what a run sets itself says more
                        self.env_set[k.upper()] = [rel, n.lineno, *(["off"] if at else [])]
            node = n.slice if isinstance(n.ctx, ast.Load) else None
        elif isinstance(n, ast.Compare) and len(n.ops) == 1 and isinstance(n.ops[0], (ast.In, ast.NotIn)) and re.fullmatch(r"(os\.)?environ", ast.unparse(n.comparators[0])):
            node, has = n.left, True
        elif isinstance(n, ast.Call) and n.args and re.fullmatch(r"(os\.)?getenv|(os\.)?environ\.(get|setdefault)", ast.unparse(n.func)):
            node = n.args[0]
            val = n.args[1] if len(n.args) > 1 else next((k.value for k in n.keywords if k.arg == "default"), None)
        elif isinstance(n, ast.Subscript) and isinstance(n.ctx, ast.Load) and _maybe_name(n.slice) and N.is_os(rel, n.value):
            node, named = n.slice, True
        elif isinstance(n, ast.Compare) and len(n.ops) == 1 and isinstance(n.ops[0], (ast.In, ast.NotIn)) and _maybe_name(n.left) and N.is_os(rel, n.comparators[0]):
            node, has, named = n.left, True, True
        elif isinstance(n, ast.Call) and (n.args or n.keywords):
            key = n.args[0] if n.args else next((k.value for k in n.keywords if k.arg == "key"), None)
            f = n.func
            if _maybe_name(key) and (isinstance(f, ast.Attribute) and (f.attr in ("get", "setdefault") or f.attr == "pop" and not isinstance(getattr(n, "up", None), ast.Expr)) and N.is_os(rel, f.value)
                                     or isinstance(f, (ast.Name, ast.Attribute)) and N.is_os(rel, f, "getenv")):  # fmt: skip
                node, named = key, True
                val = n.args[1] if len(n.args) > 1 else next((k.value for k in n.keywords if k.arg == "default"), None)
        if node is None:
            return
        at = {"file": rel, "line": n.lineno, **where(rel, n)}
        rows: dict[str, dict] = {}
        whole = True
        branch = N.maybe(rel, n)
        for env, caught in N.sites(rel, n):
            names, all_ = N.names(rel, node, env)
            whole &= all_
            given = val
            if val is not None and not isinstance(val, ast.Constant):
                got = N.ev(rel, val, env)
                given = ast.Constant(None if got[0] is None else got[0]) if len(got) == 1 and not got.open and (got[0] is None or isinstance(got[0], (str, int, float))) and env else val
            if isinstance(n, ast.Subscript):
                extra = {"required": _env_must(n)}
            elif has:
                extra = _env_lacks(n) or {"required": False}
            else:
                extra = _env_lacks(n) if given is None or isinstance(given, ast.Constant) and given.value is None else None
                extra = extra or _env_optional(n, given)
            raw = extra.pop("raw", None)
            if env and isinstance(raw, ast.expr) and any(isinstance(x, ast.Name) and x.id in env for x in ast.walk(raw)):
                raw = None  # the helper's own argument says nothing about the default
            literal = isinstance(node, ast.Constant)
            if extra["required"] and branch:
                extra["required"] = None
            if extra["required"] and not literal:
                loop = N.every(rel, n, node, env)
                if len(names) > 1 and not (loop and _within(extra.get("check"), loop, n)) or caught or not all_:
                    extra["required"] = None  # one of several, or the caller goes on without it
            for k in names:
                new = {"name": str(k), **at, "default": given is not None and not (isinstance(given, ast.Constant) and given.value is None), **extra, **(_env_default(k, raw) if raw is not None else {}),
                       **({} if literal or not k.at or k.at == (rel, n.lineno) else {"named": list(k.at)})}  # fmt: skip
                old = rows.get(k)
                rows[k] = new if old is None or (old["required"] is not True and new["required"] is not False) else old
        self.env_read += rows.values()
        if not whole and not has and not named:
            pat = _fstring_pattern(node, {}) if not rows else None
            self.env_read.append({"name": pat or "{" + ast.unparse(node)[:40] + "}", **at, "default": val is not None, "dynamic": True})

    # ------------------------------------------------------------------ result
    def result(self) -> dict:
        res = self.res[:MAX_RESOURCES]
        if len(self.res) > MAX_RESOURCES:
            self.skipped.append({"file": "…", "reason": f"over {MAX_RESOURCES} resources"})
        R = {r["id"]: r for r in res}
        for r in res:  # a kustomize base may be patched by an overlay: what the files say is a guess
            if r["source"] == "k8s" and any(k == "." or r["file"].startswith(k + "/") for k in self.kustomize):
                r["conf"] = "inferred"
        # k8s envFrom configMapRef -> the ConfigMap's keys become env of the workload
        for r in res:
            for cm in r.pop("_cm", []) or []:
                c = R.get(f"k8s.ConfigMap/{cm}")
                if c:
                    for k in c["attrs"].get("keys", []):
                        self.env_def.append({"name": k, "source": "k8s", "file": r["file"], "line": r["line"], "resource": r["id"], "ref": c["id"], "conf": r["conf"]})
                else:
                    r["attrs"].setdefault("env_from_unknown", []).append(f"ConfigMap/{cm}")
        # ci steps that deploy a terraform resource by its name
        for r in res:
            if r["source"] == "ci" and r["names"].get("default"):
                n = r["names"]["default"]
                r["refs"] = sorted({x["id"] for x in res if x["source"] in ("terraform", "k8s", "compose") and n in x["names"].values()})
        # env: group by name, flags
        env: dict[str, dict] = {}

        def entry(name):
            key = name.upper().replace("-", "_")
            e = env.setdefault(key, {"name": name, "kind": "config", "read_by": [], "defined_in": [], "flags": []})
            return e

        for d in self.env_def:
            e = entry(d["name"])
            ref = d.get("ref") if d.get("ref") in R else None
            conf = d.get("conf") or "confirmed"
            if d["name"] != e["name"]:
                conf = "inferred"
            e["defined_in"].append({"source": d["source"], "file": d["file"], "line": d["line"], "resource": d.get("resource"), "ref": ref,
                                    "conf": conf, **({"secret": True} if d.get("secret") else {})})  # fmt: skip
        for rd in self.env_read:
            e = entry(rd["name"])
            e["read_by"].append({k: rd[k] for k in ("file", "line", "default", "via", "required", "value", "empty", "runtime", "check", "named", "side", "off", "idle") if k in rd}
                                | ({"name": rd["name"]} if rd["name"] != e["name"] else {}))  # app-llm-key under APP_LLM_KEY: the name to set
            if rd.get("dynamic") and "dynamic" not in e["flags"]:
                e["flags"].append("dynamic")
            if rd.get("secret"):
                e["kind"] = "secret"
        deploys = {"terraform", "compose", "k8s", "docker"} & {d["source"] for d in self.env_def}
        code_read = bool(self.env_read)
        for key, e in env.items():
            e["read_by"].sort(key=lambda r: bool(r.get("side")) * 2 + bool(r.get("off")))
            _env_need(e, self.env_set.get(key))
            if e["kind"] != "secret":
                e["kind"] = "secret" if SECRETY.search(e["name"]) or any(d.get("secret") for d in e["defined_in"]) else "address" if ADDRESSY.search(e["name"]) else "config"
            if SDK_ENV.match(e["name"]):
                e["flags"].append("sdk")
            elif code_read and not e["read_by"] and "dynamic" not in e["flags"] and any(
                d["source"] == "template" or (R.get(d.get("resource") or "", {}).get("category") == "agent" and d["source"] != "docker")
                for d in e["defined_in"]
            ):  # set for the agent (a template, its container app / service), never read: other containers' env is theirs
                e["flags"].append("unused")
            ours = [r for r in e["read_by"] if not r.get("side")]
            if deploys and ours and not any(r.get("default") or r.get("named") and r.get("required") is False for r in ours) and "dynamic" not in e["flags"] \
                    and not any(d["source"] in deploys for d in e["defined_in"]):  # fmt: skip
                e["flags"].append("missing_in_deploy")
        tables = []
        for t in self.tables.values():
            schemas = t.pop("_schemas")
            kinds = {s["kind"] for s in t["sources"]}
            if not kinds & {"alembic", "orm", "table"}:
                t["conf"] = "inferred"  # only seen in SQL strings
                t["partial"] = True
            elif len(schemas) > 1:
                t["conf"] = "inferred"
            t["columns"] = [{"name": k, **{kk: v.get(kk) for kk in ("type", "pk", "fk", "null", "added_in")}, **({"doc": v["doc"]} if v.get("doc") else {})} for k, v in t["columns"].items()]
            tables.append(t)
        tables.sort(key=lambda t: t["name"].lower())
        cov = {"files": sum(self.counts.values()), "by_kind": dict(sorted(self.counts.items())), "partial": self.partial,
               "seconds": round(time.process_time() - self.t0, 3), "skipped": self.skipped[:50],
               "kustomize": self.kustomize, "notes": self.notes[:20]}  # fmt: skip
        if getattr(self, "alembic_heads", None):
            cov["alembic_heads"] = self.alembic_heads
        return {"version": VERSION, "coverage": cov, "variants": ["default", *sorted(self.variants)], "resources": res,
                "tables": tables, "env": sorted(env.values(), key=lambda e: e["name"]), "links": []}  # fmt: skip


# ---------------------------------------------------------------------------- helpers
def _strip_hcl(t: str) -> str:
    """Blank comments, heredoc bodies and string contents (same length) so braces count right."""
    out, i, n = list(t), 0, len(t)

    def blank(a, b):
        for k in range(a, b):
            if out[k] != "\n":
                out[k] = " "

    while i < n:
        c = t[i]
        if c == "#" or t.startswith("//", i):
            j = t.find("\n", i)
            j = n if j < 0 else j
            blank(i, j)
            i = j
        elif t.startswith("/*", i):
            j = t.find("*/", i + 2)
            j = n if j < 0 else j + 2
            blank(i, j)
            i = j
        elif t.startswith("<<", i) and re.match(r"<<-?([A-Z_]+)\n", t[i:]):
            m = re.match(r"<<-?([A-Z_]+)\n", t[i:])
            end = re.compile(r"^\s*" + m.group(1) + r"\s*$", re.M).search(t, i + m.end())
            j = end.end() if end else n
            blank(i, j)
            i = j
        elif c == '"':
            j, depth = i + 1, 0
            while j < n and (t[j] != '"' or depth):
                if t.startswith("${", j):
                    depth += 1
                elif t[j] == "}" and depth:
                    depth -= 1
                j += 2 if t[j] == "\\" else 1
            blank(i + 1, min(j, n))
            i = j + 1
        else:
            i += 1
    return "".join(out)


def _block_end(s: str, start: int) -> int:
    depth = 0
    for i in range(start, len(s)):
        if s[i] == "{":
            depth += 1
        elif s[i] == "}":
            depth -= 1
            if depth == 0:
                return i + 1
    return len(s)


def _depth(s: str, idx: int) -> int:
    return s.count("{", 0, idx) - s.count("}", 0, idx)


def _attr(blk: str, sblk: str, key: str, top: bool = False) -> str | None:
    """Text of ``key = ...`` in a block (first one; ``top``: only at the block's own level)."""
    for m in re.finditer(r"(?:^|(?<=[{;]))[ \t]*" + re.escape(key) + r"[ \t]*=[ \t]*", sblk, re.M):
        if top and _depth(sblk, m.start()) != 1:
            continue
        rest = blk[m.end() :]
        if rest.startswith('"'):
            j, depth = 1, 0
            while j < len(rest) and (rest[j] != '"' or depth):
                if rest.startswith("${", j):
                    depth += 1
                elif rest[j] == "}" and depth:
                    depth -= 1
                j += 2 if rest[j] == "\\" else 1
            return rest[: j + 1]
        one = rest.split("\n", 1)[0]
        if blk.count("\n") == 0 or one.rstrip().endswith("}") and one.count("{") < one.count("}"):
            one = one[: one.rfind("}")]  # one-line block: `variable "x" { default = 3 }`
        return one.strip()
    return None


def _nested(blk: str, sblk: str, block: str, key: str) -> str | None:
    m = re.search(r"^\s*" + block + r"\s*\{", sblk, re.M)
    if not m:
        return None
    e = _block_end(sblk, m.end() - 1)
    return _attr(blk[m.start() : e], sblk[m.start() : e], key)


def _literal(v):
    if v is None:
        return None
    if not isinstance(v, str):
        return v
    v = v.strip()
    if v.startswith('"') and v.endswith('"') and "${" not in v:
        return v[1:-1]
    if re.fullmatch(r"-?\d+(\.\d+)?", v):
        return v
    if v in ("true", "false"):
        return v == "true"
    return None


def _find_line(text: str, pattern: str, after: int = 0) -> int:
    lines = text.split("\n")
    rx = re.compile(pattern)
    for i in range(max(0, after - 1), len(lines)):
        if rx.search(lines[i]):
            return i + 1
    return after or 1


def _env_default(name: str, val: ast.AST | None, made: ast.AST | None = None) -> dict:
    """The default a reader gives, as code; masked when it looks like a secret. ``None`` is no value: ``empty``."""
    from langgraph_swagger.api_request import EMPTY, _shown

    if made is not None:
        got = EMPTY.get(getattr(made, "id", ""))
        return {"value": got} if got else {"value": _shown(name, ast.unparse(made)[:80]), "runtime": True}
    if val is None or isinstance(val, ast.Constant) and val.value is None:
        return {"empty": True}
    text = json.dumps(val.value, ensure_ascii=False) if isinstance(val, ast.Constant) and isinstance(val.value, str) else ast.unparse(val)[:80]
    return {"value": _shown(name, text), **({"runtime": True} if any(isinstance(x, ast.Call) for x in ast.walk(val)) else {})}


def _maybe_name(e: ast.AST | None) -> bool:
    """Can it be the name of a variable: everything but other constants (``row[0]``, ``d.get("a b")``)."""
    return e is not None and not isinstance(e, ast.Slice) and (not isinstance(e, ast.Constant) or isinstance(e.value, str) and bool(envnames.NAME.fullmatch(e.value)))


def _env_must(n: ast.expr) -> bool | None:
    """``os.environ["X"]`` stops the program without X. None: the code around it may see to that first."""
    key = ast.unparse(n.slice if isinstance(n, ast.Subscript) else n.args[0])
    for p in _ups(n):
        if isinstance(p, ast.Try) and any(n in ast.walk(st) for st in p.body) and any(
                h.type is None or re.search(r"KeyError|Exception|LookupError", ast.unparse(h.type)) for h in p.handlers):  # fmt: skip
            return None
        if isinstance(p, (ast.If, ast.IfExp, ast.BoolOp)) and key in ast.unparse(p.values[0] if isinstance(p, ast.BoolOp) else p.test) and n not in ast.walk(p.test if not isinstance(p, ast.BoolOp) else p.values[0]):  # fmt: skip
            return None
        if isinstance(p, ast.comprehension) or isinstance(p, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            tests = [ast.unparse(i) for g in (p.generators if not isinstance(p, ast.comprehension) else [p]) for i in g.ifs if n not in ast.walk(i)]
            if any(re.fullmatch(re.escape(key) + r" in (os\.)?environ", i) for i in tests):
                return False  # only those that are there
            if any(key in i for i in tests):
                return None
        if isinstance(p, (ast.FunctionDef, ast.AsyncFunctionDef)):
            break
    return True


def _env_optional(n: ast.Call, val: ast.AST | None) -> dict:
    """``getenv("X")`` goes on without X, unless the code then checks and raises. ``getenv("X") or "d"``: d is the default."""
    up = n.up
    if isinstance(up, ast.BoolOp) and isinstance(up.op, ast.Or) and up.values[0] is n:
        last = up.values[-1]
        if len(up.values) == 2 and isinstance(last, ast.Constant):
            return {"required": False, "raw": last}
        return {"required": False if not any(isinstance(x, ast.Call) and getattr(x.func, "id", "") not in ("str", "int", "float", "bool") for x in ast.walk(last)) else None}
    if val is not None and not (isinstance(val, ast.Constant) and val.value is None):
        return {"required": False, "raw": val}
    if isinstance(up, ast.Attribute) or isinstance(up, ast.Call) and getattr(up.func, "id", "") in ("int", "float"):
        return {"required": _env_must(n)}  # None has no .split(), and int(None) fails
    if isinstance(up, ast.UnaryOp) and isinstance(up.up, ast.If) and any(isinstance(b, ast.Raise) for b in up.up.body):
        return {"required": True, "check": up.up.lineno}  # if not os.getenv("X"): raise
    name = up.targets[0] if isinstance(up, ast.Assign) and len(up.targets) == 1 else up.target if isinstance(up, (ast.AnnAssign, ast.NamedExpr)) else None
    if name is not None:
        want = ast.unparse(name)
        here = next(p for p in _ups(n) if isinstance(p, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Module)))
        for st in ast.walk(here):
            test = getattr(st, "test", None)
            stops = isinstance(st, ast.If) and any(isinstance(x, ast.Raise) or isinstance(x, ast.Call) and ast.unparse(x.func) in ("sys.exit", "exit", "quit") for b in st.body for x in ast.walk(b))  # fmt: skip
            if (stops or isinstance(st, ast.Assert)) and st.lineno >= n.lineno and re.search(r"(?<![\w.])" + re.escape(want) + r"(?!\w)", ast.unparse(test)):
                alone = ast.unparse(test) in ({want, f"{want} is not None"} if isinstance(st, ast.Assert) else {f"not {want}", f"{want} is None"})
                return {"required": True if alone else None, "check": st.lineno}
    return {"required": False, "empty": True}


def _env_lacks(n: ast.expr) -> dict | None:
    """The names without a value are collected and the program stops: ``missing = [k for k in KEYS if not getenv(k)]``,
    ``missing.append(k)``, ``if not all(...)``, then ``raise``."""
    test: ast.AST = n
    no = isinstance(n, ast.Compare) and isinstance(n.ops[0], ast.NotIn)
    if isinstance(test.up, ast.UnaryOp) and isinstance(test.up.op, ast.Not):  # type: ignore[attr-defined]
        test, no = test.up, not no  # type: ignore[attr-defined]
    up = test.up  # type: ignore[attr-defined]
    want = None
    if no and isinstance(up, ast.If) and test is up.test:
        if _stops(up.body):
            return {"required": True, "check": up.lineno}
        want = next((ast.unparse(b.value.func.value) for b in up.body if isinstance(b, ast.Expr) and isinstance(b.value, ast.Call) and isinstance(b.value.func, ast.Attribute) and b.value.func.attr in ("append", "add")), None)
    elif isinstance(up, ast.comprehension) and no and test in up.ifs and len(up.ifs) == 1 or isinstance(up, ast.GeneratorExp) and test is up.elt:
        comp = up.up if isinstance(up, ast.comprehension) else up  # type: ignore[attr-defined]
        to = comp.up  # type: ignore[attr-defined]
        fn = getattr(getattr(to, "func", None), "id", "")
        if isinstance(comp, ast.GeneratorExp) and isinstance(up, ast.GeneratorExp):
            whole = to.up if fn == "any" and no else to.up.up if fn == "all" and not no and isinstance(to.up, ast.UnaryOp) else None
            return {"required": True, "check": whole.lineno} if isinstance(whole, ast.If) and _stops(whole.body) else None
        if fn in ("list", "tuple", "set", "sorted"):
            to = to.up
        want = ast.unparse(to.targets[0]) if isinstance(to, ast.Assign) else ast.unparse(to.target) if isinstance(to, (ast.AnnAssign, ast.NamedExpr)) else None
        if isinstance(to, ast.NamedExpr) and isinstance(to.up, ast.If) and _stops(to.up.body):  # type: ignore[attr-defined]
            return {"required": True, "check": to.up.lineno}  # type: ignore[attr-defined]
    if want is None:
        return None
    here = next(p for p in _ups(n) if isinstance(p, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Module)))
    for st in ast.walk(here):
        if isinstance(st, ast.If) and st.lineno >= n.lineno and _stops(st.body) and ast.unparse(st.test) in (want, f"len({want}) > 0", f"len({want})"):
            return {"required": True if st in here.body else None, "check": st.lineno, "all": True}
    return None


def _stops(body: list[ast.stmt]) -> bool:
    return any(isinstance(x, ast.Raise) or isinstance(x, ast.Call) and ast.unparse(x.func) in ("sys.exit", "exit", "quit") for b in body for x in ast.walk(b))


def _within(check: int | None, loop: ast.AST, n: ast.AST) -> bool:
    """The check that stops the program looks at every name, not at the last one of the loop."""
    return check is None or not isinstance(loop, (ast.For, ast.AsyncFor)) or loop.lineno <= check <= (loop.end_lineno or 0) or _env_lacks(n) is not None


def _env_need(e: dict, put: list | None) -> None:
    """One answer for a name read in several places: the strictest of those that count. Tests and left-out folders do
    not, and code nothing calls only when there is no other. No answer for a name made at run time."""
    reads = [r for r in e["read_by"] if "required" in r and not r.get("side")]
    reads = [r for r in reads if not r.get("idle")] or [{**r, "required": None} if r["required"] else r for r in reads]
    if not reads:
        return
    needs = {r["required"] for r in reads}
    e["required"] = True if True in needs else None if None in needs else False
    if put and e["required"]:  # the program sets it itself somewhere: whoever starts it may not have to
        e["required"], e["set_at"] = None, put
    shown = {(r.get("value"), r.get("empty"), r.get("runtime")) for r in reads if r["required"] is False}
    if e["required"] is False and len(shown) == 1:
        e |= {k: v for k, v in zip(("value", "empty", "runtime"), next(iter(shown))) if v}
    elif len(reads) > 1 and (len(needs) > 1 or len(shown) > 1):
        e["differ"] = True


def _env_items(env) -> dict:
    if isinstance(env, dict):
        return {str(k): "" if v is None else str(v) for k, v in env.items()}
    if isinstance(env, list):
        out = {}
        for e in env:
            if isinstance(e, str):
                k, _, v = e.partition("=")
                out[k.strip()] = v
            elif isinstance(e, dict) and "name" in e:
                out[str(e["name"])] = str(e.get("value", ""))
        return out
    return {}


def _host_of(v) -> str | None:
    """The host in a URL-ish value (``redis://cache:6379/0`` -> ``cache``), never the rest."""
    if not isinstance(v, str):
        return None
    m = re.search(r"://(?:[^@/\s]*@)?([A-Za-z0-9_.\-]+)(?::\d+|/|$)", v)
    if m and "$" not in m.group(1):
        return m.group(1)
    m = re.fullmatch(r"([a-z][a-z0-9\-]*)(?::\d+)?", v.strip())
    return m.group(1) if m and v.strip() not in ("true", "false") else None


def _image(img):
    if not isinstance(img, str):
        return None
    return re.sub(r"\$\{[^}]*\}", "*", img)[:120]


def _find_pod(spec: dict) -> dict:
    if not isinstance(spec, dict):
        return {}
    if isinstance(spec.get("containers"), list):
        return spec
    for k in ("template", "jobTemplate", "spec"):
        if isinstance(spec.get(k), dict):
            got = _find_pod(spec[k])
            if got:
                return got
    return {}


def _flag(cmd: str, names: tuple[str, ...]) -> str | None:
    w = cmd.split()
    for i, x in enumerate(w[:-1]):
        if x in names:
            return w[i + 1].strip("'\"")
        for n in names:
            if x.startswith(n + "="):
                return x.split("=", 1)[1].strip("'\"")
    return None


def _callee(n) -> str:
    if isinstance(n, ast.Call):
        n = n.func
    if isinstance(n, ast.Attribute):
        return n.attr
    if isinstance(n, ast.Name):
        return n.id
    return "?"


def _type(n) -> str:
    """``sa.String(16)`` -> ``String(16)``, ``sa.Numeric(10, 2)`` -> ``Numeric(10,2)``."""
    name = _callee(n)
    if isinstance(n, ast.Call):
        lit = [str(a.value) for a in n.args if isinstance(a, ast.Constant) and isinstance(a.value, (int, float))]
        if lit:
            return f"{name}({','.join(lit)})"
    return name


def _const(n):
    return n.value if isinstance(n, ast.Constant) else None


def _sqlmodel_like(cls: ast.ClassDef) -> bool:
    return any("SQLModel" in ast.unparse(b) for b in cls.bases)


def _doc(c: ast.Call) -> str:
    """What the code says a column is: ``comment=`` / ``doc=`` of a column, ``description=`` / ``sa_column_kwargs`` of a SQLModel field."""
    kw = {k.arg: k.value for k in c.keywords}
    more = kw.get("sa_column_kwargs")
    if isinstance(more, ast.Dict):
        kw |= {k.value: v for k, v in zip(more.keys, more.values) if isinstance(k, ast.Constant)}
    inner = kw.get("sa_column")
    got = [_const(kw.get(k)) for k in ("comment", "doc", "description")] + ([_doc(inner)] if isinstance(inner, ast.Call) else [])
    return next((" ".join(x.split())[:200] for x in got if isinstance(x, str) and x.strip()), "")


def _column(c: ast.Call) -> dict:
    kw = {k.arg: k.value for k in c.keywords}
    args = list(c.args)
    if args and isinstance(args[0], ast.Constant) and isinstance(args[0].value, str):
        args = args[1:]
    fk = next((a.args[0].value for a in args if isinstance(a, ast.Call) and _callee(a) == "ForeignKey" and a.args and isinstance(a.args[0], ast.Constant)), None)
    ty = next((_type(a) for a in args if _callee(a) not in ("ForeignKey", "?", "Identity", "Sequence", "Computed")), None)
    if "type_" in kw:
        ty = _type(kw["type_"])

    def flag(k):
        return isinstance(kw.get(k), ast.Constant) and kw[k].value is True

    return {"type": ty or "?", "pk": flag("primary_key"), "fk": fk,
            "null": not (isinstance(kw.get("nullable"), ast.Constant) and kw["nullable"].value is False) and not flag("primary_key"), **({"doc": d} if (d := _doc(c)) else {})}  # fmt: skip


SQL_START = re.compile(r"^\s*(SELECT|INSERT|UPDATE|DELETE|WITH|MERGE)\b(?!:)", re.I)
SQL_PART = r"""(?:"(?:[^"]|"")+"|`[^`]+`|\[[A-Za-z_][\w ]*\]|(?:\{\?\}|[A-Za-z_]|(?<=\})\w)(?:\{\?\}|[\w$])*)"""
SQL_TOK = re.compile(rf"""(?P<skip>'(?:[^']|'')*'|--[^\n]*|/\*.*?\*/|\$(\w*)\$.*?\$\2\$)|(?P<name>{SQL_PART}(?:\s*\.\s*{SQL_PART})*)|\S""", re.S)
SQL_WORDS = {"select", "where", "set", "values", "lateral", "unnest", "only", "the", "a", "an", "your", "this", "that", "our"}


def _str_value(n, consts):
    if isinstance(n, ast.Constant) and isinstance(n.value, str):
        return n.value
    if isinstance(n, ast.JoinedStr):
        parts = []
        for v in n.values:
            if isinstance(v, ast.Constant):
                parts.append(str(v.value))
            elif isinstance(v, ast.FormattedValue) and isinstance(v.value, ast.Name) and v.value.id in consts:
                parts.append(consts[v.value.id])
            else:
                parts.append("{?}")
        return "".join(parts)
    if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
        a, b = _str_value(n.left, consts), _str_value(n.right, consts)
        return a + b if a is not None and b is not None else None
    return None


def _fstring_pattern(n, consts) -> str | None:
    s = _str_value(n, consts)
    if s and re.search(r"[A-Z_]{2,}", s):
        return s.replace("{?}", "*")
    return None


def _sql_tables(text: str) -> set[str]:
    """The tables a statement names, where SQL puts a table: after FROM and JOIN of a query, INSERT / MERGE INTO, UPDATE … SET."""
    first = SQL_START.search(text)
    if not first:
        return set()
    # prose guard: real SQL has an upper-case verb or SQL punctuation
    if not (re.search(r"\b(SELECT|INSERT|UPDATE|DELETE|MERGE)\b", text) or re.search(r"[*=(;]|%s|:\w+|\?", text)):
        return set()
    ctes = {m.lower() for m in re.findall(r"""\b(\w+)["`]?\s*(?:\([\w\s,"`]*\)\s*)?\bAS\s*(?:NOT\s+)?(?:MATERIALIZED\s+)?\(""", text, re.I)}
    toks = [(m.group("name") or m.group(), bool(m.group("name"))) for m in SQL_TOK.finditer(text) if not m.group("skip")]
    word = lambda i: toks[i][0].upper() if 0 <= i < len(toks) and toks[i][1] else toks[i][0] if 0 <= i < len(toks) else ""  # noqa: E731
    out: set[str] = set()
    query = [False]  # per open bracket: a SELECT or DELETE whose FROM names tables (EXTRACT(x FROM y), TRIM(… FROM y) have none)
    title = first.group(1).istitle()  # "Select the best one from both" is a sentence: who writes Select writes From
    for i, (tok, name) in enumerate(toks):
        w, prev = word(i), word(i - 1)
        if tok == "(":
            query.append(False)
        elif tok == ")":
            query = query[:-1] or [False]
        elif tok == ";":
            query = [False]
        if not name:
            continue
        at = 0
        if w == "SELECT" or w == "DELETE" and "FROM" in (word(i + 1), word(i + 2)):
            query[-1] = True
        elif w == "FROM" and query[-1] and prev != "DISTINCT" or w == "JOIN":
            at = i + 1
        elif w == "INTO" and (query[-1] or prev in ("INSERT", "MERGE", "IGNORE") or word(i - 2) == "OR"):
            at = i + 1
        elif w == "UPDATE" and prev not in ("FOR", "KEY", "DO", "ON"):
            at = i + 3 if word(i + 1) == "OR" else i + 1  # SQLite: UPDATE OR IGNORE t SET
            at += word(at) == "ONLY"
            if "SET" not in (word(at + 1), word(at + 2), word(at + 3)):
                at = 0
            else:
                query[-1] = True  # UPDATE a SET … FROM b
        if not at or title and tok.islower():
            continue
        at += word(at) in ("ONLY", "LATERAL")
        if at >= len(toks) or not toks[at][1] or w in ("FROM", "JOIN") and word(at + 1) == "(":  # a query in brackets, a parameter, a function
            continue
        parts = [p.strip("\"`[]").replace('""', '"') for p in re.findall(SQL_PART, toks[at][0])]
        if "{?}" in parts[-1] or parts[0].lower() in ("information_schema", "pg_catalog") and len(parts) > 1:  # named at run time; the database's own
            continue
        full = ".".join(p for p in parts if "{?}" not in p)
        if full.lower() not in ctes and full.lower() not in SQL_WORDS:
            out.add(full)
    return out


def _sql_verb(text: str) -> str:
    v = {x.upper() for x in re.findall(r"\b(SELECT|INSERT|UPDATE|DELETE|MERGE)\b", text, re.I)}
    if v & {"INSERT", "UPDATE", "DELETE", "MERGE"}:
        return "read+write" if "SELECT" in v else "write"
    return "read"


def scan(root: str | os.PathLike, model: dict | None = None, exclude: tuple = (), imports: tuple = ()) -> dict:
    s = _Scan(Path(root))
    s.run()
    s.environ(model or {}, exclude, imports)
    return s.result()


# ---------------------------------------------------------------------------- node -> resource links
SERVICE_KINDS = {
    "redis": ("redis",), "valkey": ("redis",),
    "sqlalchemy": ("postgres", "mysql"), "sqlmodel": ("postgres", "mysql"), "psycopg": ("postgres",), "psycopg2": ("postgres",),
    "psycopg_pool": ("postgres",), "asyncpg": ("postgres",), "pymysql": ("mysql",), "aiomysql": ("mysql",),
    "pymongo": ("mongo", "cosmos"), "motor": ("mongo", "cosmos"), "azure.cosmos": ("cosmos",), "azure.search": ("search",),
    "azure.storage": ("storage",), "azure.keyvault": ("keyvault",), "azure.servicebus": ("queue",), "azure.eventhub": ("queue",),
    "qdrant_client": ("vector",), "elasticsearch": ("search",), "opensearchpy": ("search",), "chromadb": ("vector",),
    "pinecone": ("vector",), "weaviate": ("vector",), "sqlite3": (), "aiosqlite": (),
}  # fmt: skip
RW_ORDER = {"use": 0, "read": 1, "write": 2, "read+write": 3}


def _rw(a: str, b: str) -> str:
    if {a, b} == {"read", "write"} or "read+write" in (a, b):
        return "read+write"
    return a if RW_ORDER.get(a, 0) >= RW_ORDER.get(b, 0) else b


def link(model: dict) -> None:
    """``model["infra"]["links"]``: which node uses which resource / table, from the analyzer's
    resource events, the node's env reads and its LLM / HTTP calls. Live mode only."""
    inf = model.get("infra")
    if not inf:
        return
    if model.get("meta", {}).get("static"):
        inf["links"] = []
        inf["static"] = True  # the page says why there are no node links
        return
    R = {r["id"]: r for r in inf["resources"]}
    E = {e["name"]: e for e in inf["env"]}
    TAB = {t["name"].lower(): t for t in inf["tables"]}
    by_kind: dict[str, list[str]] = {}
    for r in inf["resources"]:
        by_kind.setdefault(r["kind"], []).append(r["id"])
    alias = {r["names"].get("default"): r["id"] for r in inf["resources"] if r["source"] == "litellm"}
    deploys = {(r.get("attrs") or {}).get("model") or r["names"].get("default"): r["id"] for r in inf["resources"] if r["kind"] == "llm" and r["source"] == "terraform"}
    hosts = {}
    for r in inf["resources"]:
        if r["source"] == "compose" or (r["source"] == "k8s" and r["label"] == "Service"):
            hosts[r["names"].get("default")] = r["id"]
    out: dict[tuple, dict] = {}

    def add(g, n, to, rw, via, e, conf, chain=(), env=()):
        k = (g, n, to)
        x = out.get(k)
        if x:
            x["env"] = sorted(set(x["env"]) | set(env))
            x["rw"] = _rw(x["rw"], rw)
            if {"confirmed": 2, "inferred": 1, "unknown": 0}[conf] > {"confirmed": 2, "inferred": 1, "unknown": 0}[x["conf"]]:
                x["conf"], x["via"], x["file"], x["line"], x["chain"] = conf, via, e.get("file"), e.get("line"), list(chain)
            return
        out[k] = {"graph": g, "node": n, "to": to, "rw": rw, "via": via, "chain": list(chain), "file": e.get("file"), "line": e.get("line"), "conf": conf, "env": sorted(set(env))}

    def env_targets(name: str, kinds=None):
        e = E.get(name)
        if not e:
            return []
        got = []
        for d in e["defined_in"]:
            ref = d.get("ref")
            if ref in R and (kinds is None or R[ref]["kind"] in kinds) and R[ref]["kind"] not in ("secret", "config"):
                got.append((ref, d.get("conf", "confirmed")))
        return got

    for g in model.get("graphs", []):
        for n in g.get("nodes", []):
            gid, nn = g["id"], n["name"]
            node_env = {x["name"] for x in n.get("env", [])}
            for ev in n.get("events", []):
                x = ev.get("extra") or {}
                ch = ev.get("chain") or []
                if ev["kind"] == "resource":
                    rw = x.get("rw") or "use"
                    for t in x.get("tables") or []:
                        add(gid, nn, f"table.{t.split('.')[-1].lower()}", rw, "event", ev, "confirmed" if t.split(".")[-1].lower() in TAB else "inferred", ch)
                    kinds = SERVICE_KINDS.get(x.get("service"), ())
                    hit = False
                    menv = x.get("module_env") or []
                    for name in menv:
                        for ref, _c in env_targets(name, kinds):
                            add(gid, nn, ref, rw, "module_env", ev, "inferred", ch, menv)
                            hit = True
                    for name in node_env:
                        for ref, c in env_targets(name, kinds):
                            add(gid, nn, ref, rw, "event", ev, c, ch, [name])
                            hit = True
                    if not hit:
                        cands = [r for k in kinds for r in by_kind.get(k, [])]
                        for ref in cands:  # the right kind, nothing names it: a guess
                            add(gid, nn, ref, rw, "event", ev, "inferred", ch, menv)
                        if not cands:
                            add(gid, nn, f"code.{x.get('service')}", rw, "event", ev, "unknown", ch, menv)
                elif ev["kind"] in ("llm", "embedding") and x.get("model"):
                    m = str(x["model"]).split(":")[-1]  # "ChatOpenAI:gpt-4o" -> "gpt-4o"
                    to = alias.get(m) or deploys.get(m)
                    if to:
                        add(gid, nn, to, "use", "llm", ev, "confirmed", ch)
                elif ev["kind"] in ("http", "decision"):
                    host = re.sub(r"^\w+://", "", str(x.get("url") or ev.get("label", "").split(" ")[-1])).split("/")[0].split(":")[0]
                    if host in hosts:
                        add(gid, nn, hosts[host], "use", "http", ev, "inferred", ch)
            for env in n.get("env", []):  # an env read on the call path that names a resource
                for ref, c in env_targets(env["name"]):
                    if not any(k[0] == gid and k[1] == nn and k[2] == ref for k in out):
                        add(gid, nn, ref, "use", "env", env, c, env.get("chain") or (), [env["name"]])
    inf["links"] = sorted(out.values(), key=lambda x: (x["graph"], x["node"], x["to"]))


def summary_md(model: dict) -> str:
    """The value-free Infra summary handed to the AI chat (kinds, names, links; never a value)."""
    inf = model.get("infra")
    if not inf:
        return "No infra files were read for this map."
    lines = ["# Infra (from the repo's own files; values never read)"]
    cov = inf["coverage"]
    lines.append(f"- files read: {cov['files']} ({', '.join(f'{k} {v}' for k, v in cov['by_kind'].items())})")
    if cov.get("skipped"):
        lines.append(f"- skipped: {len(cov['skipped'])} ({', '.join(sorted({s['reason'] for s in cov['skipped']}))})")
    if inf.get("static"):
        lines.append("- static analysis mode: node -> resource links are not available")
    for r in inf["resources"]:
        nm = r["names"].get("default") or ""
        lines.append(f"- resource `{r['id']}`: {r['label']} ({r['kind']}, {r['source']}, {r['conf']}){' name ' + nm if nm else ''}")
    for t in inf["tables"]:
        lines.append(f"- table `{(t['schema'] + '.') if t['schema'] else ''}{t['name']}`: {len(t['columns'])} columns ({t['conf']})")
    for lk in inf["links"]:
        lines.append(f"- node `{lk['node']}` ({lk['graph']}) -> `{lk['to']}` {lk['rw']} ({lk['conf']}, via {lk['via']})")
    names = [e["name"] for e in inf["env"]]
    if names:
        lines.append(f"- env names ({len(names)}): " + ", ".join(names[:80]))
    return "\n".join(lines)


def _demo() -> None:
    """Does an environment variable have to be set: each way of reading it."""
    import tempfile

    src = """
import os
from pydantic_settings import BaseSettings
a = os.environ["A_MUST"]
b = os.getenv("B_OPT")
c = os.getenv("C_DEF", "30")
d = os.getenv("D_CHECKED")
if not d:
    raise RuntimeError("D")
e = os.getenv("E_SIGNING_KEY", "demo-signing-0000")
f1 = os.getenv("F_TWO", "x")
f2 = os.environ["F_TWO"]
g = os.getenv("G_PART").split(",")
try:
    h = os.environ["H_TRY"]
except KeyError:
    h = ""
class Settings(BaseSettings):
    need_url: str
    port: int = 80
"""
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "conf.py"), "w") as fh:
            fh.write(src)
        with open(os.path.join(d, ".env"), "w") as fh:
            fh.write("A_MUST=never-shown\n")
        got = scan(d)
    env = {e["name"]: (e.get("required"), e.get("value")) for e in got["env"]}
    assert "never-shown" not in str(got)
    assert env == {
        "A_MUST": (True, None), "B_OPT": (False, None), "C_DEF": (False, '"30"'), "D_CHECKED": (True, None),
        "E_SIGNING_KEY": (False, "«redacted»"), "F_TWO": (True, None), "G_PART": (True, None), "H_TRY": (None, None),
        "NEED_URL": (True, None), "PORT": (False, "80"),
    }, env  # fmt: skip
    _demo_names()
    _demo_sql()
    print("infra ok")


def _demo_names() -> None:
    """The environment under another name, settings classes made from the project's own, one file each."""
    import tempfile

    base = "from pydantic_settings import BaseSettings, SettingsConfigDict\nclass Base(BaseSettings):\n    model_config = SettingsConfigDict(env_prefix='TRIP_')\n    region: str = 'kr'\n"
    for want, files in [
        ("A B C", {"a.py": "import os as o\nfrom os import getenv as ge, environ as E\nx = o.getenv('A'), ge('B'), E['C']\n"}),
        ("A B", {"a.py": "import os\nenv = dict(os.environ)\nx = env['A'], os.environ.copy().get('B')\nrow = {'N': 1}\nrow.get('N')\n"}),
        ("A B C", {"a.py": "import os\nclass S:\n    def __init__(self, env=os.environ):\n        self.env = env\n        self.a = env.get('A')\n    def b(self):\n        return 'B' in self.env and self.env['C']\n"}),
        ("A", {"a.py": "import os\nfrom b import load\nload(os.environ)\n", "b.py": "def load(src):\n    return src.get('A')\ndef other(src):\n    return src.get('Z')\n"}),
        ("", {"a.py": "def load(environ=None):\n    env = dict(environ or {})\n    return env.get('A')\nload({'A': '1'})\n"}),  # not the process's
        ("TRIP_REGION TRIP_KEY SHOP_URL SHOP_REGION", {"base.py": base, "a.py": "from base import Base\nclass S(Base):\n    key: str\nclass T(Base):\n    model_config = {'env_prefix': 'SHOP_'}\n    url: str\n"}),
    ]:
        with tempfile.TemporaryDirectory() as d:
            for name, text in files.items():
                with open(os.path.join(d, name), "w") as fh:
                    fh.write(text)
            got = {e["name"] for e in scan(d)["env"] if e["read_by"]}
        assert got == set(want.split()), (files, got)


def _demo_sql() -> None:
    for q, want in [
        ("SELECT * FROM users u JOIN shop.orders o ON o.uid = u.id", "users shop.orders"), ('INSERT INTO "{?}"."graphs" (id) VALUES ($1)', "graphs"), ("SELECT * FROM {?}", ""),
        ("WITH RECURSIVE up(id, p) AS (SELECT id, p FROM folders UNION ALL SELECT f.id, f.p FROM folders f JOIN up ON f.id = up.p) SELECT max(p) FROM up", "folders"),
        ("SELECT value FROM json_each(:ids)", ""), ("SELECT EXTRACT(epoch FROM made), TRIM(BOTH ' ' FROM name) FROM trips", "trips"), ("SELECT a IS DISTINCT FROM b FROM fares", "fares"),
        ("UPDATE fares AS f SET price = r.p FROM rates r WHERE r.id = f.id", "fares rates"), ("UPDATE OR IGNORE seats SET n = 1", "seats"), ("INSERT OR REPLACE INTO cache (k) VALUES (?)", "cache"),
        ("INSERT INTO log(a) SELECT b FROM src ON CONFLICT (a) DO UPDATE SET b = 1", "log src"), ("SELECT * FROM jobs WHERE s = 'taken from it' FOR UPDATE", "jobs"), ("MERGE INTO stock t USING new n ON (t.id = n.id) WHEN MATCHED THEN UPDATE SET n = 1", "stock"),
        ("DELETE FROM sessions -- from nothing", "sessions"), ("select id from users where id = ?", "users"), ("Select * From users Where id = 1", "users"), ("SELECT * FROM `shop.sales` x, [Old_Items] y", "shop.sales"),
        ("Update one fact by id (or more), then read it from memory", ""), ("Select the best of both from the list (max 3)", ""), ("Merge keys from body (x) into both parts", ""), ("update to v{?} was a loop", ""), ("Delete a file (x) from local disks", ""),
    ]:  # fmt: skip
        assert _sql_tables(q) == set(want.split()), (q, _sql_tables(q))
    assert _sql_tables('SELECT * FROM "sales-2026" a JOIN "a ""b"" c" d ON 1 = 1') == {"sales-2026", 'a "b" c'}


if __name__ == "__main__":
    _demo()
