"""LangGraph Swagger."""

import importlib.metadata as _md
import re as _re
from pathlib import Path as _Path


def _version() -> str:
    # The map build runs in the analysed project's Python with this package's parent put on
    # sys.path only while it imports, so look next to this file, not on sys.path: the wheel's
    # dist-info sits beside the package, a source checkout has pyproject.toml two levels up.
    here = _Path(__file__).resolve().parent
    for d in _md.distributions(name="langgraph-swagger", path=[str(here.parent)]):
        return d.version
    try:
        toml = (here.parents[1] / "pyproject.toml").read_text("utf-8")
        m = _re.search(r'^version\s*=\s*"([^"]+)"', toml, _re.M)
        if m:
            return m.group(1)
    except OSError:
        pass
    try:
        return _md.version("langgraph-swagger")
    except _md.PackageNotFoundError:
        return "dev"


__version__ = _version()
