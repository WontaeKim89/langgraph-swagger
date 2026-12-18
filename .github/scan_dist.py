"""Fail when a release artifact (or folder) holds customer traces or secrets.

    python .github/scan_dist.py dist/*.whl dist/*.tar.gz [folder ...]

Checks every text member of wheels/zips/tarballs and every file under folders:
- deny words (any word that contains one, case-insensitive). The list is never in this repo:
  one word per line or comma-separated in the ``SCAN_DENY`` environment variable (a GitHub
  Actions secret in CI) and/or in ``~/.config/langgraph-swagger/scan-deny.txt`` locally.
- private / tailnet IPv4 addresses (10/8, 172.16/12, 192.168/16, 100.64/10),
- e-mail addresses other than the allowed public ones,
- secret-looking tokens (API keys, private keys, PyPI tokens).
Prints ``file: kind: value`` per hit and exits 1 if there is any.
"""

from __future__ import annotations

import ipaddress
import os
import re
import sys
import tarfile
import zipfile
from pathlib import Path

DENY_FILE = Path.home() / ".config" / "langgraph-swagger" / "scan-deny.txt"


def load_deny() -> set[str]:
    raw = os.environ.get("SCAN_DENY", "")
    if DENY_FILE.is_file():
        raw += "\n" + DENY_FILE.read_text(encoding="utf-8")
    return {w.strip().lower() for w in re.split(r"[,\n]", raw) if w.strip() and not w.startswith("#")}


DENY = load_deny()
WORD = re.compile(r"[a-z0-9]+|[가-힣]+")
IPV4 = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
NETS = [
    ipaddress.ip_network(n)
    for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10")
]
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
EMAIL_OK = re.compile(
    r"@(?:users\.noreply\.github\.com|example\.(?:com|org|net)|[\w.-]+\.example|example"
    r"|localhost|test|invalid)$|^(?:git|noreply|no-reply)@",
    re.I,
)
SECRET = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----\s*\n[A-Za-z0-9+/=]{40,}"
    r"|\bpypi-AgE[A-Za-z0-9_-]{40,}"
    r"|\b(?:gh[pousr]_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{60,})\b"
    r"|\bsk-(?:ant-|proj-)[A-Za-z0-9_-]{40,}"
    r"|\bAKIA[0-9A-Z]{16}\b"
)
# planted look-alikes of the Inspection self-test corpus and docs (not real values)
ALLOW_FILES = re.compile(r"fixtures/selftest\.json$")


def deny_hits(text: str) -> set[str]:
    hits = set()
    for w in WORD.findall(text.lower()):
        if any(d in w for d in DENY):
            hits.add(w)
    return hits


def scan(name: str, text: str) -> list[str]:
    out = [f"{name}: deny word: {w}" for w in sorted(deny_hits(text))]
    for m in IPV4.findall(text):
        try:
            if any(ipaddress.ip_address(m) in n for n in NETS):
                out.append(f"{name}: private IP: {m}")
        except ValueError:
            pass
    out += [f"{name}: e-mail: {m}" for m in set(EMAIL.findall(text)) if not EMAIL_OK.search(m)]
    if not ALLOW_FILES.search(name):
        out += [f"{name}: secret: {m[:12]}…" for m in SECRET.findall(text)]
    return out


def members(path: Path):
    if path.is_dir():
        for p in sorted(path.rglob("*")):
            if p.is_file() and not ({".git", ".venv", "node_modules"} & set(p.parts)):
                yield str(p), p.read_bytes()
    elif path.suffix in (".whl", ".zip"):
        with zipfile.ZipFile(path) as z:
            for i in z.infolist():
                if not i.is_dir():
                    yield f"{path.name}:{i.filename}", z.read(i)
    elif path.name.endswith((".tar.gz", ".tgz")):
        with tarfile.open(path) as t:
            for i in t.getmembers():
                if i.isfile():
                    yield f"{path.name}:{i.name}", t.extractfile(i).read()
    else:
        yield str(path), path.read_bytes()


def main(argv: list[str]) -> int:
    hits = []
    for a in argv:
        for name, data in members(Path(a)):
            if b"\0" in data[:4096]:  # binary (fonts, images, icons)
                continue
            hits += scan(name, data.decode("utf-8", "replace"))
    print("\n".join(hits) or f"clean: {' '.join(argv)}")
    return 1 if hits else 0


if __name__ == "__main__":
    saved = set(DENY)
    DENY.clear()
    DENY.add("qqzz")  # self-check with a made-up word
    got = scan("t", "x aQqzzb y a@b.example me@corp.io 10.1.2.3 8.8.8.8")
    assert got == [
        "t: deny word: aqqzzb",
        "t: private IP: 10.1.2.3",
        "t: e-mail: me@corp.io",
    ], got
    DENY.clear()
    DENY.update(saved)
    print(f"deny words: {len(DENY)}", file=sys.stderr)
    sys.exit(main(sys.argv[1:]))
