"""Is there LangGraph in this folder? A fast static look before ``lgs app`` opens it.

No imports, no installs: the app runs this on every folder, URL clone and recent project
before showing the project screen, so a repo without LangGraph (where the map would be
empty) is stopped at the door instead of after a long ``uv sync`` and a failed build.

Counts as LangGraph, first hit wins:
  * ``langgraph.json``
  * a dependency file (pyproject.toml, requirements*.txt, setup.cfg/py, Pipfile, uv.lock,
    poetry.lock) naming ``langgraph`` on a line that is not a comment
  * a ``.py`` file that imports ``langgraph`` or calls StateGraph / MessageGraph /
    create_react_agent on a line that is not a comment

README text, comments and JavaScript (``@langchain/langgraph``) do not count: the map is
drawn from Python. The walk skips virtualenvs, ``node_modules`` and dot folders and is
bounded in time and files; when the bound is hit first the answer is ``None`` (unsure),
and callers let the folder through rather than block on a guess.
"""

from __future__ import annotations

import os
import re
import time
from pathlib import Path

SKIP = {"node_modules", "__pycache__", "site-packages", "venv", "env", "build", "dist"}
DEP_FILE = re.compile(
    r"^(pyproject\.toml|requirements[\w.-]*\.txt|setup\.cfg|setup\.py|Pipfile(\.lock)?|uv\.lock|poetry\.lock)$"
)
DEP_LINE = re.compile(r"(?m)^[^#\n]*\blanggraph\b")
PY_LINE = re.compile(
    r"(?m)^\s*(?:from\s+langgraph\b[\w.]*\s+import\b|import\s+langgraph\b)"
    r"|^[^#\n]*\b(?:StateGraph|MessageGraph|create_react_agent)\s*\("
)
MAX_BYTES = 1_000_000


def _read(p: Path) -> str:
    try:
        if p.stat().st_size > MAX_BYTES:
            return ""
        return p.read_text(errors="ignore")
    except OSError:
        return ""


def find_langgraph(root: str | Path, budget: float = 2.0, max_files: int = 6000) -> dict:
    """``{"found": True|False|None, "where": rel path, "why": ..., "checked": {...}}``."""
    root = Path(root)
    t0, seen = time.monotonic(), {"deps": 0, "py": 0}

    def hit(p: Path, why: str) -> dict:
        return {"found": True, "where": p.relative_to(root).as_posix(), "why": why, "checked": seen}

    if (root / "langgraph.json").is_file():
        return hit(root / "langgraph.json", "langgraph.json")
    n = 0
    for dirpath, dirs, files in os.walk(root):
        if "pyvenv.cfg" in files:  # a virtualenv, whatever its name
            dirs[:] = []
            continue
        dirs[:] = sorted(d for d in dirs if d not in SKIP and not d.startswith("."))
        here = Path(dirpath)
        deps = [f for f in files if DEP_FILE.match(f)]
        pys = sorted(f for f in files if f.endswith(".py"))
        if "langgraph.json" in files:
            return hit(here / "langgraph.json", "langgraph.json")
        for f in deps:  # one folder's dependency files before its code
            seen["deps"] += 1
            if DEP_LINE.search(_read(here / f)):
                return hit(here / f, "dependency")
        for f in pys:
            seen["py"] += 1
            n += 1
            if PY_LINE.search(_read(here / f)):
                return hit(here / f, "code")
            if n >= max_files or time.monotonic() - t0 > budget:
                return {"found": None, "checked": seen, "timed_out": True}
    return {"found": False, "checked": seen}


if __name__ == "__main__":  # python -m langgraph_swagger.presence FOLDER
    import json
    import sys

    print(json.dumps(find_langgraph(sys.argv[1] if len(sys.argv) > 1 else "."), ensure_ascii=False))
