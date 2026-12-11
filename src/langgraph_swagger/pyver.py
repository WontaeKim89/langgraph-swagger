"""Which Python to create a project's environment with, when it has none yet.

Left alone, uv takes the newest interpreter it can find. On a fresh machine that can be a
release so new that packages such as grpcio have no wheels for it yet, and uv then
compiles them from source for 10+ minutes (langchain-ai/react-agent on Python 3.15).
So: the project's own pin (``.python-version``) first, else the minor its
``requires-python`` allows with the broadest wheel coverage, 3.12 by default.
"""

from __future__ import annotations

import re
from pathlib import Path

DEFAULT = "3.12"
# broad wheel coverage first; older minors next; brand-new ones only when required
ORDER = ("3.12", "3.13", "3.11", "3.10", "3.9", "3.8", "3.14", "3.15", "3.16", "3.17")
_CLAUSE = re.compile(r"^\s*(~=|===|==|!=|<=|>=|<|>)\s*([\d.]+)(\.\*)?\s*$")


def _t(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in v.split(".") if x.isdigit())


def _ok(op: str, want: str, star: bool, have: tuple[int, ...]) -> bool:
    w = _t(want)
    if star or op == "===":  # ==3.11.* / !=3.11.*: prefix match
        hit = have[: len(w)] == w
        return not hit if op == "!=" else hit
    w3 = (w + (0, 0, 0))[:3]
    if op == "~=":  # ~=3.10 -> >=3.10,<4 ; ~=3.10.2 -> >=3.10.2,<3.11
        return have >= w3 and have[: len(w) - 1] == w[:-1]
    return {
        "==": have == w3,
        "!=": have != w3,
        "<=": have <= w3,
        ">=": have >= w3,
        "<": have < w3,
        ">": have > w3,
    }[op]


def allows(spec: str, minor: str) -> bool:
    """Does ``requires-python`` allow some release of ``minor`` (e.g. "3.12")?"""
    clauses = [c for c in spec.split(",") if c.strip()]
    parsed = [_CLAUSE.match(c) for c in clauses]
    if not all(parsed):
        return minor == DEFAULT  # ponytail: unparseable spec -> trust the default
    mj, mn = _t(minor)
    # a minor is allowed when one of its patch releases meets every clause
    return any(
        all(_ok(m[1], m[2], bool(m[3]), (mj, mn, patch)) for m in parsed) for patch in (0, 99)
    )


def requires_python(root: Path) -> str:
    try:
        text = (root / "pyproject.toml").read_text("utf-8")
    except OSError:
        return ""
    m = re.search(r'^\s*requires-python\s*=\s*["\']([^"\']+)["\']', text, re.M)
    return m.group(1).strip() if m else ""


def pinned(root: Path) -> str:
    try:
        lines = (root / ".python-version").read_text("utf-8").splitlines()
    except OSError:
        return ""
    return next((ln.strip() for ln in lines if ln.strip() and not ln.startswith("#")), "")


def choose(root: Path) -> dict:
    """``{"version", "why", "spec", "alts"}`` for ``uv ... --python <version>``."""
    pin = pinned(root)
    spec = requires_python(root)
    allowed = [v for v in ORDER if allows(spec, v)] if spec else list(ORDER[:3])
    if pin:
        alts = [v for v in allowed if not pin.startswith(v)][:2]
        return {"version": pin, "why": ".python-version 에 적힌 버전", "spec": spec, "alts": alts}
    if not allowed:
        return {
            "version": DEFAULT,
            "why": "requires-python 해석 불가 - 기본값",
            "spec": spec,
            "alts": [],
        }
    v = allowed[0]
    if not spec:
        why = f"버전 제한이 없어 wheel 이 가장 잘 갖춰진 {DEFAULT}"
    elif v in ORDER[:3]:
        why = f"requires-python {spec} 중 wheel 이 가장 잘 갖춰진 {v}"
    else:
        why = f"requires-python {spec} 이 허용하는 버전"
    return {"version": v, "why": why, "spec": spec, "alts": allowed[1:3]}


if __name__ == "__main__":  # self-check: python -m langgraph_swagger.pyver
    assert allows(">=3.11,<4.0", "3.12") and allows(">=3.11,<4.0", "3.15")
    assert not allows(">=3.11", "3.10") and not allows("<3.12", "3.12")
    assert (
        allows(">=3.11.4", "3.11") and allows("~=3.10", "3.13") and not allows("~=3.10.2", "3.11")
    )
    assert allows("==3.11.*", "3.11") and not allows("==3.11.*", "3.12")
    assert not allows("!=3.12.*,>=3.10", "3.12") and allows(">=3.14", "3.14")
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        p = Path(d)
        assert choose(p)["version"] == "3.12"
        (p / "pyproject.toml").write_text('[project]\nrequires-python = ">=3.11,<4.0"\n')
        c = choose(p)
        assert c["version"] == "3.12" and c["alts"] == ["3.13", "3.11"], c
        (p / "pyproject.toml").write_text('[project]\nrequires-python = ">=3.14"\n')
        assert choose(p)["version"] == "3.14"
        (p / "pyproject.toml").write_text('[project]\nrequires-python = "<3.12,>=3.9"\n')
        assert choose(p)["version"] == "3.11"
        (p / ".python-version").write_text("3.10\n")
        assert choose(p)["version"] == "3.10"
    print("pyver ok")
