# ruff: noqa: E501
"""Keep secrets out of everything the map shows or hands to an AI.

Two layers:

* ``denied(rel)``: files never opened at all (real ``.env``, keys, tfvars/tfstate, ...).
  The code view, the chat's ``read_source`` tool and any later reader refuse them.
* ``text(s)``: masks secret-looking *values* in whatever is shown or sent (code view,
  ``read_source``, ``show``/Copy for Claude, model.json and the HTML built from it).

Both are heuristics on purpose: a false positive only hides a value from view.
"""

from __future__ import annotations

import fnmatch
import re

# fmt: off
MASK = "«redacted»"

# basename globs (lower-cased); a ``.env`` template is fine, the real one is not
DENY = (
    ".env", ".env.*", "*.env", ".envrc",
    "*.pem", "*.key", "*.p12", "*.pfx", "*.jks", "*.keystore", "*.kdbx",
    "id_rsa*", "id_dsa*", "id_ecdsa*", "id_ed25519*",
    "credentials", "credentials.*", "*credentials*.json", ".git-credentials",
    ".netrc", ".pgpass", ".pypirc", ".npmrc",
    "*.tfvars", "*.tfvars.json", "*.tfstate", "*.tfstate.*",
    "secrets.yaml", "secrets.yml", "secrets.json", "secrets.toml",
)  # fmt: skip
ALLOW = re.compile(r"\.(example|sample|template|dist|tmpl|tpl)$|\.pub$", re.I)


def denied(rel: str) -> bool:
    """True when ``rel`` (any path) names a file that may hold secrets."""
    parts = rel.replace("\\", "/").lower().split("/")
    base = parts[-1]
    if ALLOW.search(base):
        return False
    if any(p in {".ssh", ".aws", ".azure", ".kube", ".gnupg"} for p in parts[:-1]):
        return True
    return any(fnmatch.fnmatchcase(base, g) for g in DENY)


# ---------------------------------------------------------------- value masking
TOKENS = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)"
    r"|\b(?:sk-(?:ant-|proj-)?[A-Za-z0-9_\-]{16,}"
    r"|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}"
    r"|AKIA[0-9A-Z]{16}|ASIA[0-9A-Z]{16}"
    r"|xox[abposr]-[A-Za-z0-9\-]{10,}"
    r"|AIza[0-9A-Za-z_\-]{30,}"
    r"|hf_[A-Za-z0-9]{24,}"
    r"|glpat-[A-Za-z0-9_\-]{20,}"
    r"|eyJ[A-Za-z0-9_\-]{8,}\.eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,})",
    re.S,
)
URL_CRED = re.compile(r"(\b[a-zA-Z][\w+.\-]*://[^\s:/@\"'`]+:)([^\s@/\"'`]+)(@)")
CONN_KEY = re.compile(
    r"((?<![\w(,.\s])(?:AccountKey|SharedAccessKey|SharedAccessSignature|Password|Pwd|sig)=)([^;&\s\"'`]+)"
)  # connection strings / SAS urls: ...;AccountKey=...;  ?sig=...
SECRET_WORDS = {"secret", "secrets", "token", "password", "passwd", "pwd", "passphrase",
                "credential", "credentials", "apikey", "privatekey", "accesskey", "signature"}  # fmt: skip
NOT_A_VALUE = {"name", "names", "id", "ref", "env", "var", "path", "file", "header", "type",
               "field", "len", "length", "count", "prefix", "kind", "url", "uri", "endpoint",
               "scope", "version", "ttl", "expiry", "expires", "limit", "size", "mount", "key"}  # fmt: skip
# KEY = "value" / key: value / KEY=value / "key": "value" (one line)
ASSIGN = re.compile(
    r"""(?P<head>(?P<q>["']?)(?P<key>[A-Za-z_][\w.\-]*)(?P=q)(?P<sep>\s*(?::|=|:=)\s*))"""
    r"""(?P<val>"[^"\n]*"|'[^'\n]*'|[^\s#,;}\]\)]+)"""
)
REFERENCE = re.compile(r"^\$|\$\{|\{\{|<|^(os\.|var\.|local\.|data\.|module\.|secrets\.|env\.|settings\.)|\(|^(true|false|null|none|yes|no)$", re.I)


def _secret_key(key: str) -> bool:
    parts = [p for p in re.split(r"[_.\-]|(?<=[a-z])(?=[A-Z])", key) if p]
    low = [p.lower() for p in parts]
    if not low or low[-1] in NOT_A_VALUE - {"key"}:
        return False
    if any(p in SECRET_WORDS for p in low):
        return True
    # API_KEY, access_key, accountKey: "key" after another word (but not cache_key / primary_key)
    return len(low) > 1 and low[-1] == "key" and low[-2] in {
        "api", "access", "account", "private", "secret", "master", "subscription", "client",
        "auth", "signing", "encryption", "service", "admin", "storage", "openai", "azure", "primary_access",
    }


def _assign(m: re.Match) -> str:
    val = m.group("val")
    inner = val[1:-1] if val[:1] in "\"'" and val[-1:] == val[:1] and len(val) > 1 else val
    if not _secret_key(m.group("key")) or len(inner) < 4 or REFERENCE.search(inner):
        return m.group(0)
    if re.fullmatch(r"[\d.]+", inner):  # a port or a number, not a secret
        return m.group(0)
    sep = m.group("sep").strip()
    if inner == val and sep != ":":
        # bare after "=": only KEY=value at the start of a line (.env style); in code it is a name
        line_start = m.string.rfind("\n", 0, m.start()) + 1
        if sep != "=" or m.group("sep") != "=" or m.string[line_start : m.start()].strip():
            return m.group(0)
    q = val[0] if val[:1] in "\"'" else ""
    return m.group("head") + q + MASK + q


def _k8s_secret(s: str) -> str:
    """In ``kind: Secret`` YAML documents keep the keys under data/stringData, mask the values."""
    if not re.search(r"^kind:\s*[\"']?Secret\b", s, re.M):
        return s
    out = []
    for doc in re.split(r"(^---.*$)", s, flags=re.M):
        if not re.search(r"^kind:\s*[\"']?Secret\b", doc, re.M):
            out.append(doc)
            continue
        lines, block, block_ind, cont = doc.split("\n"), False, -1, -1
        for i, ln in enumerate(lines):
            ind = len(ln) - len(ln.lstrip(" "))
            if re.match(r"^\s*(data|stringData)\s*:\s*$", ln):
                block, block_ind, cont = True, ind, -1
                continue
            if not block or not ln.strip():
                continue
            if ind <= block_ind:
                block = False
                continue
            if cont >= 0 and ind > cont:  # continuation of a | or > value
                lines[i] = " " * ind + MASK
                continue
            m = re.match(r"^(\s*[\"']?[\w.\-]+[\"']?\s*:)\s*(.*)$", ln)
            if m:
                cont = ind if m.group(2).strip() in {"|", ">", "|-", ">-", "|+", ">+"} else -1
                if m.group(2).strip() and cont < 0:
                    lines[i] = f"{m.group(1)} {MASK}"
        out.append("\n".join(lines))
    return "".join(out)


def text(s: str) -> str:
    """``s`` with secret-looking values masked (keys, names and structure stay)."""
    if not s or not isinstance(s, str):
        return s
    s = TOKENS.sub(lambda m: "\n".join([MASK] * (m.group(0).count("\n") + 1)), s)  # keep line numbers
    s = URL_CRED.sub(lambda m: m.group(1) + MASK + m.group(3), s)
    s = CONN_KEY.sub(lambda m: m.group(1) + MASK, s)
    s = ASSIGN.sub(_assign, s)
    return _k8s_secret(s)


def scrub(obj):
    """``obj`` (a model: dicts, lists, strings) with every string passed through ``text``."""
    if isinstance(obj, str):
        return text(obj)
    if isinstance(obj, dict):
        return {k: scrub(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [scrub(v) for v in obj]
    return obj


# fmt: on
if __name__ == "__main__":  # self-check: python -m langgraph_swagger.redact
    assert denied(".env") and denied("app/.env.local") and denied("prod.env") and denied("k/id_rsa")
    assert denied("infra/prod.tfvars") and denied("tls.key") and denied("home/.aws/config")
    assert not denied(".env.example") and not denied("id_rsa.pub") and not denied("main.tf")
    assert not denied("keys.py") and not denied("README.md")
    fake = "sk-" + "A1b2C3d4E5f6G7h8I9j0K1l2"
    assert fake not in text(f'client = OpenAI(api_key="{fake}")')
    assert text('password = "hunter22"') == f'password = "{MASK}"'
    assert text("DB_PASSWORD=hunter22") == f"DB_PASSWORD={MASK}"
    assert text('api_key = os.getenv("OPENAI_API_KEY")') == 'api_key = os.getenv("OPENAI_API_KEY")'
    assert text("    db(password=pw_var)") == "    db(password=pw_var)"
    assert text('password = request.form["pw"]') == 'password = request.form["pw"]'
    assert text("password: hunter22") == f"password: {MASK}"
    assert text("max_tokens: 1000") == "max_tokens: 1000"
    assert text('secret_name: "db-password"') == 'secret_name: "db-password"'
    assert text("cache_key = 'user:1'") == "cache_key = 'user:1'"
    assert text("postgresql://app:pa55word@db:5432/x") == f"postgresql://app:{MASK}@db:5432/x"
    assert "Zm9v" not in text("AccountName=a;AccountKey=Zm9vYmFyYmF6;EndpointSuffix=x")
    sec = "apiVersion: v1\nkind: Secret\nmetadata:\n  name: s\ndata:\n  token: c2VjcmV0dmFsdWU=\n  cert: |\n    QUJDREVG\nother: 1\n"
    out = text(sec)
    assert (
        "c2VjcmV0dmFsdWU" not in out
        and "QUJDREVG" not in out
        and "token:" in out
        and "name: s" in out
    )
    pem = "-----BEGIN RSA PRIVATE KEY-----\nMIIEow\n-----END RSA PRIVATE KEY-----"
    assert "MIIEow" not in text(pem)
    print("ok")
