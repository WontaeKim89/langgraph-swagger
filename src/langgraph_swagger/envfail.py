"""Why installing a project's environment (``uv sync`` / ``uv pip install``) failed.

The app installs wheels only first and, when that fails, once more with source builds
allowed (see ``app.sync_command``). The *last* attempt says why the install failed, so
only the log after the retry marker is classified. Causes:

``conflict``  the pinned versions cannot all be installed together
``build``     a package has no wheel and compiling it failed or took too long
``python``    the project (or a package) does not support the chosen Python
``disk``      no space left on the disk
``network``   the package index could not be reached (TLS, proxy, DNS, offline)
``manifest``  pyproject.toml / requirements.txt is missing or does not parse
``other``     anything else (the raw log says it)
"""

from __future__ import annotations

import re

RETRY_MARK = "lgs: wheel 만으로는"

_DISK = re.compile(r"No space left on device|os error 28\b|ENOSPC|not enough space on the disk|os error 112\b|[Dd]isk quota exceeded")
_NETWORK = re.compile(
    r"error sending request|tcp connect error|dns error|failed to lookup address|"
    r"Connection (?:refused|reset)|certificate|UnknownIssuer|invalid peer|\bSSL\b|"
    r"proxy (?:error|authentication)|tunnel|Network is unreachable|network was disabled|\b(?:401|403|407) |"
    r"Failed to download|Could not connect|operation timed out",
    re.I,
)
_PYTHON = re.compile(
    r"incompatible with the project's Python requirement|does not satisfy Python|"
    r"\bPython ?(?:>=|<=|==|~=|<|>)\s*\d|requires-python|No interpreter found|"
    r"No download found for request|Cannot install on Python version|"
    r"requires a different Python"
)
_BUILD = re.compile(
    r"Failed to build|Failed to prepare distributions|no usable wheels|"
    r"building from source is disabled|doesn't have a source distribution or wheel|"
    r"can't be installed because"
)
_MANIFEST = re.compile(
    r"TOML parse error|Failed to parse:? `[^`]*(?:pyproject\.toml|requirements[^`]*)`|Couldn't parse requirement|No `project` table|"
    r"File not found: `[^`]*requirements|does not appear to be a Python project|"
    r"No `pyproject.toml` found"
)
_CONFLICT = re.compile(r"No solution found when resolving|unsatisfiable|are incompatible")

_SPEC = r"[A-Za-z0-9][\w.-]*(?:\[[\w,.-]*\])?(?:(?:==|>=|<=|!=|~=|<|>)[^\s,]+(?:,(?:==|>=|<=|!=|<|>)[^\s,]+)*)?"
_DEPENDS = re.compile(rf"({_SPEC}) depends on ({_SPEC})")
_REQUIRE = re.compile(rf"(?:you require|your project depends on|you depend on) ({_SPEC})")
_FAILED_BUILD = re.compile(r"Failed to build `([\w.-]+)")
_NO_WHEEL = re.compile(r"Because ([\w.-]+)(?:==\S+)? has no (?:usable )?wheels")
_PY_REQ = re.compile(
    r"Python requirement: `([^`]+)`|Python((?:>=|<=|==|~=|<|>)[\d.*]+(?:,(?:>=|<=|!=|<|>)[\d.*]+)*)"
    r"|only versions ([^ ]+) are supported|not in '([^']+)'"
)


def _name(spec: str) -> str:
    return re.split(r"[\[=<>!~]", spec, maxsplit=1)[0].lower()


def _cause_text(text: str) -> str:
    """The ``cause:`` paragraph of uv's resolver error (its own wording), else the error lines."""
    m = re.search(r"cause: (.+?)(?:\n\s*\n|\nhint:|\Z)", text, re.S)
    if m:
        return re.sub(r"\s+", " ", m.group(1)).strip()
    errs = [
        ln.strip()
        for ln in text.splitlines()
        if ln.strip().startswith(("error:", "×", "Caused by"))
    ]
    return " ".join(errs[-3:])


def classify(log: list[str], timed_out: bool = False, building: list[str] | None = None) -> dict:
    """``{"cause", "detail", ...facts}`` for the install log ``log`` (its lines)."""
    text = "\n".join(log)
    last = text.split(RETRY_MARK)[-1]  # the attempt that allowed source builds, if it ran
    out: dict = {"detail": _cause_text(last)}
    builds = list(
        dict.fromkeys([*(building or []), *_FAILED_BUILD.findall(last), *_NO_WHEEL.findall(text)])
    )
    if builds:
        out["builds"] = builds
    if timed_out:
        return {**out, "cause": "build" if builds else "other", "timeout": True}
    if _DISK.search(last):  # before network: uv words a full cache disk as a failed download
        return {**out, "cause": "disk"}
    if _NETWORK.search(last):
        return {**out, "cause": "network"}
    if _MANIFEST.search(last):
        return {**out, "cause": "manifest"}
    if _PYTHON.search(last):
        req = _PY_REQ.search(last)
        return {**out, "cause": "python", "requires": req and next(g for g in req.groups() if g)}
    if _CONFLICT.search(last) and not _NO_WHEEL.search(last):
        pairs = [{"pkg": a, "needs": b} for a, b in _DEPENDS.findall(out["detail"])]
        pins = [
            x
            for x in dict.fromkeys(_REQUIRE.findall(out["detail"]))
            if x not in {p["pkg"] for p in pairs}
        ]
        names = [_name(x) for p in pairs for x in (p["pkg"], p["needs"])] + [_name(x) for x in pins]
        return {
            **out,
            "cause": "conflict",
            "pairs": pairs,
            "pins": pins,
            "packages": list(dict.fromkeys(names)),
        }
    if builds or _BUILD.search(last):
        return {**out, "cause": "build"}
    return {**out, "cause": "other"}


if __name__ == "__main__":  # self-check: python -m langgraph_swagger.envfail
    teammate = [
        "error: No solution found when resolving dependencies",
        "  cause: Because wikipedia==1.4.0 has no usable wheels and you require wikipedia==1.4.0, we can conclude that your requirements are unsatisfiable.",
        "",
        "hint: Wheels are required for `wikipedia` because building from source is disabled for all packages (i.e., with `--no-build`)",
        "lgs: wheel 만으로는 설치할 수 없습니다 — 소스 빌드를 허용하고 다시 설치합니다",
        "error: No solution found when resolving dependencies",
        "  cause: Because langchain-huggingface==0.1.2 depends on transformers>=4.39.0 and you require transformers==4.37.2, we can conclude that your requirements and langchain-huggingface==0.1.2 are incompatible.",
        "         And because you require langchain-huggingface==0.1.2, we can conclude that your requirements are unsatisfiable.",
    ]
    r = classify(teammate)
    assert r["cause"] == "conflict", r
    assert r["pairs"] == [
        {"pkg": "langchain-huggingface==0.1.2", "needs": "transformers>=4.39.0"}
    ], r
    assert r["pins"] == ["transformers==4.37.2"] and "transformers" in r["packages"], r
    assert r["builds"] == ["wikipedia"], r  # first attempt's no-wheel package is still named
    py = ["error: No solution found when resolving dependencies",
          "  cause: Because the requested Python version (>=3.13) does not satisfy Python>=3.8,<3.12 and numba==0.58.1 depends on Python>=3.8,<3.12, we can conclude that numba==0.58.1 cannot be used."]  # fmt: skip
    assert classify(py)["cause"] == "python" and classify(py)["requires"] == ">=3.8,<3.12"
    venv = ["error: The requested interpreter resolved to Python 3.13.1, which is incompatible with the project's Python requirement: `>=3.10,<3.12`"]  # fmt: skip
    assert classify(venv) == {**classify(venv), "cause": "python", "requires": ">=3.10,<3.12"}
    net = [RETRY_MARK, "error: Request failed after 3 retries", "  Caused by: Failed to fetch: `https://nexus.example/simple/httpx/`",
           "  Caused by: error sending request for url", "  Caused by: invalid peer certificate: UnknownIssuer"]  # fmt: skip
    assert classify(net)["cause"] == "network"
    numba = [RETRY_MARK, "error: Failed to build `numba==0.58.1`", "  cause: The build backend returned an error",
             "         RuntimeError: Cannot install on Python version 3.12.16; only versions >=3.8,<3.12 are supported."]  # fmt: skip
    assert classify(numba)["cause"] == "python" and classify(numba)["requires"] == ">=3.8,<3.12"
    full = [RETRY_MARK, "error: Failed to download `torch==2.9.0`", "  Caused by: No space left on device (os error 28)"]
    assert classify(full)["cause"] == "disk"
    toml = [
        "error: Failed to parse: `pyproject.toml`",
        "  Caused by: TOML parse error at line 3, column 1",
    ]
    assert classify(toml)["cause"] == "manifest"
    build = [RETRY_MARK, "   Building pyaudio==0.2.14", "  × Failed to build `pyaudio==0.2.14`", "  ╰─▶ The build backend returned an error"]  # fmt: skip
    assert classify(build) == {**classify(build), "cause": "build", "builds": ["pyaudio"]}
    assert (
        classify(["   Building grpcio==1.60"], timed_out=True, building=["grpcio"])["cause"]
        == "build"
    )
    assert classify(["something odd"])["cause"] == "other"
    print("envfail ok")
