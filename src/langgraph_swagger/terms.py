"""The words the page, GUIDE.md, ``lgs mcp`` and Copy for Claude use for a value: one list (terms.json).

``en`` is the meaning for the GUIDE and for agents; ``say`` is what the page's hover card says, per place (``api``,
``in`` = inside another value, ``tool``, ``out``, ``state``, ``env``; ``*`` = everywhere)."""

from __future__ import annotations

import json
from importlib import resources
from typing import Any

TERMS: dict[str, dict] = json.loads(resources.files("langgraph_swagger").joinpath("terms.json").read_text("utf-8"))


def need(v: dict, key: str = "required") -> str:
    """``Optional = "ko", Unused``: the tags and the default of one value, as text."""
    must, shown = v.get(key), v.get("value", v.get("default"))
    shown = None if isinstance(shown, bool) else shown
    known = shown is not None or v.get("empty") or v.get("runtime")
    if v.get("injected"):
        out = "Injected"
    else:
        out = "Required" if must else "Optional" if must is False or known else "required or not is not in the code"
    if not must and (v.get("runtime") or isinstance(shown, str) and shown.startswith("lambda")):
        out += " = (set when it runs)"
    elif not must and shown is not None:
        out += f" = {shown}"
    if v.get("never"):
        out += ", Never set (always the default)"
    return out + (", Unused (the API code does not read it)" if v.get("unused") else "")


def fill(f: dict) -> str:
    """Who fills a tool argument, as text."""
    out = {"llm": "LLM", "code": "Code", "both": "LLM → Code"}[f["who"]]
    if f.get("expr"):
        out += f" `{f['expr']}`"
    if f.get("cond"):
        out += " (only when " + (f"`{f['cond']}`" if isinstance(f["cond"], str) else "a condition holds") + ")"
    if f.get("site"):
        out += f" at {f['site'][0]}:{f['site'][1]}"
    return out


def legend(*keys: str) -> str:
    return "; ".join(f"{TERMS[k]['tag'].replace(' {v}', ' value')}: {TERMS[k]['en'].rstrip('.')}" for k in keys)


def guide() -> str:
    """The table in GUIDE.md."""
    rows = [f"| {'`= value`' if k == 'def' else '**' + t['tag'] + '**'} | {t['en']} |" for k, t in TERMS.items()]
    return "\n".join(["| On the page | Meaning |", "|---|---|", *rows])


def _demo() -> None:
    from pathlib import Path

    v: Any = {"required": False, "default": '"ko"', "unused": True}
    assert need(v) == 'Optional = "ko", Unused (the API code does not read it)'
    assert need({"required": True, "default": None}) == "Required" and need({"required": False, "empty": True}) == "Optional"
    assert need({"required": None}) == "required or not is not in the code"
    assert fill({"who": "both", "expr": "state.x", "cond": "state.x", "site": ["a.py", 3]}) == "LLM → Code `state.x` (only when `state.x`) at a.py:3"
    for t in TERMS.values():
        assert t["tag"] and t["en"] and all(len(x) == 2 for x in t["say"].values())
    md = Path(__file__).parents[2] / "GUIDE.md"
    if md.is_file() and "LangGraph Swagger guide" in (text := md.read_text("utf-8")):
        assert guide() in text, "GUIDE.md: put the table of `python -m langgraph_swagger.terms` in it"
    print("terms ok")


if __name__ == "__main__":
    import sys

    if "--guide" in sys.argv:
        print(guide())
    else:
        _demo()
