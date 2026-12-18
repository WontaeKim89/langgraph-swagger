# ruff: noqa: E501
"""Open-source vulnerabilities (SCA) without a network: lock files + an imported OSV dump.

The OSV PyPI dump (``https://osv-vulnerabilities.storage.googleapis.com/PyPI/all.zip``) is
downloaded on any machine with internet and imported as a file (USB / internal share), so a
closed network works the same. ``import_zip`` turns it into a small gzip index in the app
folder; each PyPI record lists its affected versions as strings, so a pinned version is an
exact match (no PEP 440 range math). Aliases (GHSA / PYSEC / CVE) of one flaw count once.

Lock files read: ``uv.lock``, ``poetry.lock``, ``Pipfile.lock``, ``requirements*.txt`` (``==``).
"""

from __future__ import annotations

import gzip
import json
import os
import re
import time
import zipfile

DB_NAME = "osv-pypi.json.gz"
STALE_DAYS = 30
LOCKS = ("uv.lock", "poetry.lock", "Pipfile.lock")


def norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


# --------------------------------------------------------------------------- lock files
def _toml_packages(text: str) -> list[dict]:
    """``[[package]]`` tables of uv.lock / poetry.lock: name, version, and the dev-dependency
    names the root package lists (uv). A line reader: tomllib is 3.11+ and these are flat."""
    out, cur, sect = [], None, ""
    for ln in text.splitlines():
        s = ln.strip()
        if s == "[[package]]":
            cur = {"name": "", "version": "", "dev": []}
            out.append(cur)
            sect = ""
            continue
        if s.startswith("["):
            sect = s
            continue
        if cur is None:
            continue
        m = re.match(r'(name|version|category)\s*=\s*"([^"]*)"', s)
        if m and sect == "":
            cur[m.group(1)] = m.group(2)
        elif sect.startswith("[package.dev-dependencies") or sect.startswith("[package.optional-dependencies"):
            cur["dev"] += re.findall(r'name\s*=\s*"([^"]+)"', s)
    return out


def pins(root: str) -> tuple[dict, str]:
    """{normalized name: (version, lock file, dev)} and the lock file used ("" = none)."""
    out: dict = {}
    for fn in LOCKS:
        p = os.path.join(root, fn)
        if not os.path.isfile(p):
            continue
        with open(p, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        if fn == "Pipfile.lock":
            try:
                d = json.loads(text)
            except ValueError:
                continue
            for grp, dev in (("default", False), ("develop", True)):
                for name, v in (d.get(grp) or {}).items():
                    ver = str((v or {}).get("version") or "").lstrip("=")
                    if ver:
                        out.setdefault(norm(name), (ver, fn, dev))
            return out, fn
        pk = _toml_packages(text)
        dev = {norm(n) for p in pk for n in p["dev"]}
        for p in pk:
            if p["name"] and p["version"]:
                out[norm(p["name"])] = (p["version"], fn, norm(p["name"]) in dev or p.get("category") == "dev")
        return out, fn
    for fn in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        if re.match(r"requirements.*\.txt$", fn):
            with open(os.path.join(root, fn), encoding="utf-8", errors="replace") as fh:
                for ln in fh:
                    m = re.match(r"\s*([A-Za-z0-9_.\-]+)(?:\[[^\]]*\])?\s*==\s*([^\s;#\\]+)", ln)
                    if m:
                        out.setdefault(norm(m.group(1)), (m.group(2), fn, "dev" in fn))
    return out, ("requirements" if out else "")


def unpinned(root: str) -> list[tuple[str, int, str]]:
    """Requirement lines without an exact version, when no lock file exists: (file, line, text)."""
    if any(os.path.isfile(os.path.join(root, f)) for f in LOCKS):
        return []
    out = []
    for fn in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        if not re.match(r"requirements.*\.txt$", fn):
            continue
        with open(os.path.join(root, fn), encoding="utf-8", errors="replace") as fh:
            for i, ln in enumerate(fh, 1):
                s = ln.split("#")[0].strip()
                if not s or s.startswith(("-", "git+", "http")) or "==" in s or "@" in s:
                    continue
                if re.match(r"[A-Za-z0-9_.\-]+", s):
                    out.append((fn, i, s))
    if not out and os.path.isfile(os.path.join(root, "pyproject.toml")) and not any(
        re.match(r"requirements.*\.txt$", f) for f in os.listdir(root)
    ):
        with open(os.path.join(root, "pyproject.toml"), encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        m = re.search(r"^dependencies\s*=\s*\[", text, re.M)
        if m and re.search(r'^dependencies\s*=\s*\[\s*"', text[m.start():], re.M | re.S):
            out.append(("pyproject.toml", text[: m.start()].count("\n") + 1, "dependencies (잠금 파일 없음)"))
    return out


# --------------------------------------------------------------------------- the OSV index
def _fixed(aff: dict) -> list[str]:
    return [e["fixed"] for r in aff.get("ranges") or [] for e in r.get("events") or [] if "fixed" in e]


def _severity(d: dict) -> str:
    sev = str((d.get("database_specific") or {}).get("severity") or "").lower()
    return {"critical": "high", "high": "high", "moderate": "medium", "medium": "medium", "low": "low"}.get(sev, "")


def import_zip(zpath: str, dest_dir: str) -> dict:
    """Read the OSV PyPI ``all.zip`` and write the index; returns its header."""
    pkgs: dict = {}
    vulns: dict = {}
    latest = ""
    with zipfile.ZipFile(zpath) as z:
        for name in z.namelist():
            if not name.endswith(".json"):
                continue
            try:
                d = json.loads(z.read(name))
            except ValueError:
                continue
            if d.get("withdrawn"):
                continue
            latest = max(latest, str(d.get("modified") or ""))
            hit = False
            for a in d.get("affected") or []:
                pk = a.get("package") or {}
                if pk.get("ecosystem") != "PyPI" or not a.get("versions"):
                    continue
                n = norm(pk.get("name") or "")
                for v in a["versions"]:
                    pkgs.setdefault(n, {}).setdefault(v, []).append(d["id"])
                hit = True
                vulns.setdefault(d["id"], {"fixed": {}})["fixed"].setdefault(n, []).extend(_fixed(a))
            if hit:
                vulns[d["id"]].update(aliases=d.get("aliases") or [], summary=(d.get("summary") or d.get("details") or "")[:300],
                                      severity=_severity(d))  # fmt: skip
    if not pkgs:
        raise ValueError("OSV PyPI 레코드가 없습니다. PyPI/all.zip 파일이 맞는지 확인하세요.")
    head = {"date": latest[:10], "imported": time.strftime("%Y-%m-%d"), "source": os.path.basename(zpath),
            "records": len(vulns), "pairs": sum(len(v) for v in pkgs.values())}  # fmt: skip
    os.makedirs(dest_dir, exist_ok=True)
    tmp = os.path.join(dest_dir, DB_NAME + ".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8") as fh:
        json.dump({**head, "pkgs": pkgs, "vulns": vulns}, fh, separators=(",", ":"))
    os.replace(tmp, os.path.join(dest_dir, DB_NAME))
    return head


def db_path(app_dir: str | None = None) -> str:
    """The index the build uses: $LGS_OSV_DB (a .json.gz index or an all.zip), else the app folder."""
    env = os.environ.get("LGS_OSV_DB")
    if env:
        return env
    if app_dir is None:
        from langgraph_swagger.secretstore import app_dir as _app

        app_dir = str(_app())
    return os.path.join(app_dir, "osv", DB_NAME)


def load(path: str) -> dict | None:
    if not path or not os.path.isfile(path):
        return None
    if path.endswith(".zip"):  # an all.zip given directly: index it in memory
        import tempfile

        with tempfile.TemporaryDirectory() as d:
            import_zip(path, d)
            return load(os.path.join(d, DB_NAME))
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        return json.load(fh)


def header(path: str) -> dict | None:
    """Date and counts without the full index (settings screen)."""
    try:
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            raw = fh.read(400)
        return {k: v for k, v in json.loads(raw[: raw.index(',"pkgs"')] + "}").items()}
    except (OSError, ValueError):
        return None


def age_days(date: str) -> int | None:
    try:
        return int((time.time() - time.mktime(time.strptime(date, "%Y-%m-%d"))) // 86400)
    except (TypeError, ValueError):
        return None


def match(db: dict, pinned: dict) -> list[dict]:
    """One finding per (package, flaw): aliases of one flaw are merged, CVE id preferred."""
    out = []
    for name, (ver, fn, dev) in sorted(pinned.items()):
        ids = db["pkgs"].get(name, {}).get(ver) or []
        seen: set = set()
        for vid in ids:
            v = db["vulns"].get(vid) or {}
            group = {vid, *v.get("aliases", [])}
            if group & seen:
                continue
            seen |= group
            for other in ids:  # its aliases may be separate records too
                seen |= set((db["vulns"].get(other) or {}).get("aliases", [])) if other in group else set()
            cve = sorted(a for a in group if a.startswith("CVE-"))
            fixed = sorted({f for x in group for f in (db["vulns"].get(x) or {}).get("fixed", {}).get(name, [])}, key=_vkey)
            later = [f for f in fixed if _vkey(f) > _vkey(ver)]
            out.append({"package": name, "version": ver, "file": fn, "dev": dev, "id": cve[0] if cve else vid,
                        "aliases": sorted(group - {cve[0] if cve else vid}), "summary": v.get("summary", ""),
                        "fixed": later[0] if later else (fixed[-1] if fixed else ""), "severity": v.get("severity", "")})  # fmt: skip
    return out


def _vkey(v: str) -> tuple:
    """Rough ordering for picking the first fixed release (display only)."""
    return tuple(int(x) if x.isdigit() else -1 for x in re.split(r"[.\-+]", re.sub(r"[a-z]+\d*", "", v.lower())) if x != "")


def sbom(root: str, pinned: dict, name: str = "") -> dict:
    """CycloneDX 1.5 JSON of the pinned packages (an output, not a finding)."""
    return {
        "bomFormat": "CycloneDX", "specVersion": "1.5", "version": 1,
        "metadata": {"timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                     "tools": [{"name": "langgraph-swagger"}],
                     "component": {"type": "application", "name": name or os.path.basename(os.path.abspath(root))}},
        "components": [{"type": "library", "name": n, "version": v, "purl": f"pkg:pypi/{n}@{v}",
                        **({"scope": "optional"} if dev else {})} for n, (v, _f, dev) in sorted(pinned.items())],
    }  # fmt: skip


if __name__ == "__main__":  # self-check, no network
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        with zipfile.ZipFile(os.path.join(d, "all.zip"), "w") as z:
            rec = {"id": "GHSA-aaaa", "aliases": ["CVE-2024-1"], "modified": "2026-12-01T00:00:00Z", "summary": "s",
                   "affected": [{"package": {"ecosystem": "PyPI", "name": "Fast_API"}, "versions": ["0.95.0"],
                                 "ranges": [{"type": "ECOSYSTEM", "events": [{"introduced": "0"}, {"fixed": "0.109.1"}]}]}]}
            z.writestr("GHSA-aaaa.json", json.dumps(rec))
            z.writestr("PYSEC-1.json", json.dumps({**rec, "id": "PYSEC-1", "aliases": ["CVE-2024-1", "GHSA-aaaa"]}))
        h = import_zip(os.path.join(d, "all.zip"), d)
        assert h["date"] == "2026-12-01" and h["pairs"] == 1, h
        assert header(os.path.join(d, DB_NAME))["records"] == 2
        db = load(os.path.join(d, DB_NAME))
        m = match(db, {"fast-api": ("0.95.0", "uv.lock", False), "x": ("1", "uv.lock", False)})
        assert len(m) == 1 and m[0]["id"] == "CVE-2024-1" and m[0]["fixed"] == "0.109.1", m
        with open(os.path.join(d, "uv.lock"), "w") as fh:
            fh.write('version = 1\n[[package]]\nname = "app"\nversion = "0.1.0"\n[package.dev-dependencies]\ndev = [\n    { name = "pytest" },\n]\n\n'
                     '[[package]]\nname = "pytest"\nversion = "8.0.0"\n\n[[package]]\nname = "fastapi"\nversion = "0.95.0"\n')
        p, fn = pins(d)
        assert fn == "uv.lock" and p["pytest"][2] and not p["fastapi"][2], p
        assert sbom(d, p)["components"][1]["purl"] == "pkg:pypi/fastapi@0.95.0"
    print("osv ok")
