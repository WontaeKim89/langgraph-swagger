"""What's new: the changelog shipped inside the package (changelog.json), read offline.

One entry per version: date, a short title and the sections 새 기능 / 개선 / 수정, in Korean (the
app) and English (CHANGELOG.md, the GitHub Release notes). The release workflow refuses a tag
without an entry and uses the same entry as the release notes.

    python -m langgraph_swagger.changelog                      # self-check
    python -m langgraph_swagger.changelog release v1.38.0 notes.md   # notes file, prints the title
    python -m langgraph_swagger.changelog md CHANGELOG.md      # write the English CHANGELOG.md
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

FILE = Path(__file__).with_name("changelog.json")
SECTIONS = [("new", "새 기능", "New"), ("improved", "개선", "Improved"), ("fixed", "수정", "Fixed")]


def load() -> dict:
    try:
        return json.loads(FILE.read_text("utf-8"))
    except (OSError, ValueError):
        return {"versions": [], "earlier": {}}


def entry(version: str) -> dict | None:
    v = version.lstrip("v")
    return next((e for e in load()["versions"] if e["version"] == v), None)


def _bullets(e: dict, lang: str) -> list[str]:
    out = []
    for key, ko, en in SECTIONS:
        items = (e.get(lang) or {}).get(key) or []
        if items:
            out += ["", f"### {ko if lang == 'ko' else en}", ""] + [f"- {x}" for x in items]
    return out


def release_notes(version: str) -> str | None:
    """The GitHub Release body (above the install notes the workflow appends)."""
    e = entry(version)
    if not e:
        return None
    lines = ["## 변경 사항", *_bullets(e, "ko"), "", "## What's new", *_bullets(e, "en"), ""]
    return "\n".join(lines)


def markdown() -> str:
    """CHANGELOG.md (English), generated from changelog.json."""
    d = load()
    lines = ["# Changelog", "",
             "What changed in each release. Generated from `src/langgraph_swagger/changelog.json`",
             "(`python -m langgraph_swagger.changelog md CHANGELOG.md`); the app shows the same",
             "entries in Korean (click the version at the bottom of the sidebar)."]  # fmt: skip
    for e in d["versions"]:
        lines += ["", f"## v{e['version']} · {e['date']}", "", f"**{e['title']['en']}**"]
        lines += _bullets(e, "en")
    if d.get("earlier", {}).get("en"):
        lines += ["", "## Earlier versions", ""] + [f"- {x}" for x in d["earlier"]["en"]]
    return "\n".join(lines) + "\n"


def _check() -> None:
    from langgraph_swagger import __version__

    d = load()
    vs = [e["version"] for e in d["versions"]]
    assert vs, "changelog.json has no versions"
    key = [tuple(int(x) for x in v.split(".")) for v in vs]
    assert key == sorted(key, reverse=True) and len(set(vs)) == len(vs), f"newest first, once: {vs}"
    for e in d["versions"]:
        assert e.get("date") and e["title"].get("ko") and e["title"].get("en"), e["version"]
        for lang in ("ko", "en"):
            assert any((e.get(lang) or {}).get(k) for k, _, _ in SECTIONS), (e["version"], lang)
            assert set(e.get(lang) or {}) <= {k for k, _, _ in SECTIONS}, (e["version"], lang)
    if __version__ not in ("dev", "0.0.0"):
        assert entry(__version__), f"no changelog entry for v{__version__} (changelog.json)"
    notes = release_notes(vs[0]) or ""
    assert notes.startswith("## 변경 사항") and "## What's new" in notes, notes
    assert release_notes("0.0.1") is None and entry("v" + vs[0])
    md = Path(__file__).resolve().parents[2] / "CHANGELOG.md"  # a source checkout only
    if md.exists():
        assert md.read_text("utf-8") == markdown(), (
            "CHANGELOG.md is out of date: python -m langgraph_swagger.changelog md CHANGELOG.md"
        )


def main(argv: list[str]) -> int:
    if argv[:1] == ["release"] and len(argv) == 3:
        notes = release_notes(argv[1])
        if not notes:
            print(f"{argv[1]} has no entry in src/langgraph_swagger/changelog.json", file=sys.stderr)
            return 1
        Path(argv[2]).write_text(notes, "utf-8")
        print(entry(argv[1])["title"]["ko"])
        return 0
    if argv[:1] == ["md"] and len(argv) == 2:
        Path(argv[1]).write_text(markdown(), "utf-8")
        return 0
    if not argv:
        _check()
        print("changelog ok")
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
