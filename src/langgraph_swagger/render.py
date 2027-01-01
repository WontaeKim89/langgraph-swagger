"""Render the model into one self-contained HTML file."""

from __future__ import annotations

import json
import mimetypes
import shutil
from importlib import resources
from pathlib import Path

from langgraph_swagger import inspection
from langgraph_swagger.terms import TERMS

# mermaid and the two web fonts ship in the package (vendor/) and load from next to the page:
# no page ever asks a CDN, so maps work in a closed network. See vendor/README.md.
VENDOR_VERSION = "mermaid-11.17.2+pretendard-1.3.9+jbmono-5.3.1"
MERMAID_CDN = "https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.min.js"  # what maps before v1.19 loaded
MERMAID_LOCAL = "vendor/mermaid.min.js"
VENDOR = Path(str(resources.files("langgraph_swagger").joinpath("vendor")))


def vendor_file(rel: str) -> tuple[bytes, str] | None:
    """(bytes, content type) of ``vendor/<rel>`` in the package; None outside it or missing."""
    p = (VENDOR / rel).resolve()
    if VENDOR.resolve() not in p.parents or not p.is_file():
        return None
    ctype = {".woff2": "font/woff2", ".js": "text/javascript; charset=utf-8",
             ".css": "text/css; charset=utf-8"}.get(p.suffix) or mimetypes.guess_type(p.name)[0]  # fmt: skip
    return p.read_bytes(), ctype or "application/octet-stream"


def copy_vendor(out_dir: Path) -> None:
    """Put vendor/ next to a written page (once per version), so file:// pages load it too."""
    dst = Path(out_dir) / "vendor"
    stamp = dst / "VERSION"
    try:
        if stamp.read_text("utf-8").strip() == VENDOR_VERSION:
            return
    except OSError:
        pass
    shutil.rmtree(dst, ignore_errors=True)
    shutil.copytree(VENDOR, dst, ignore=shutil.ignore_patterns("*.md"))
    stamp.write_text(VENDOR_VERSION + "\n", "utf-8")


def render_html(
    model: dict, mermaid_js: str | None = None, bridge: dict | None = None, vendor: str = "vendor/"
) -> str:
    """Return the HTML page.

    ``mermaid_js`` inlines a local mermaid build into the page. ``bridge`` is set
    by ``serve`` and turns on "Ask Claude" / "Re-analyze" on the page. ``vendor`` is the URL
    prefix of the bundled files (relative to the page by default).
    """
    template = resources.files("langgraph_swagger").joinpath("template.html").read_text("utf-8")
    data = json.dumps(model, ensure_ascii=False, default=str).replace("</", "<\\/")
    if mermaid_js:
        with open(mermaid_js, encoding="utf-8") as fh:
            script = "<script>" + fh.read().replace("</script", "<\\/script") + "</script>"
    else:
        script = f'<script src="{vendor}mermaid.min.js"></script>'
    title = f"{model['meta'].get('root', 'agent')} · LangGraph Swagger"
    pkg = resources.files("langgraph_swagger")
    infra_js = "\n".join(pkg.joinpath(n).read_text("utf-8") for n in ("infra_view.js", "db_view.js", "data_view.js")).replace(
        "/*__SI__*/{}", pkg.joinpath("infra_icons.json").read_text("utf-8").strip()
    )
    for name, sql in (("SIZE", "data_size.sql"), ("BIG", "data_big.sql")):  # the queries the size dialog offers
        infra_js = infra_js.replace(f'/*__DV_{name}__*/""', json.dumps(pkg.joinpath(sql).read_text("utf-8"), ensure_ascii=False))

    def both(*names: str) -> str:  # the shared diff view rides with the Inspection view
        return "\n".join(pkg.joinpath(n).read_text("utf-8") for n in names)

    return (
        template.replace("/*__INFRA_CSS__*/", both("infra_view.css", "data_view.css", "db_view.css"))
        .replace("/*__INFRA_JS__*/", infra_js)
        .replace("/*__INSPECTION_CSS__*/", both("diffview.css", "inspection_view.css"))
        .replace("/*__INSPECTION_JS__*/", both("diffview.js", "inspection_view.js"))
        .replace("/*__INSPECTION_TEXT__*/{}", json.dumps(inspection.page(), ensure_ascii=False).replace("</", "<\\/"))
        .replace("/*__TIPS_JS__*/", both("tips.js"))
        .replace("/*__SSE_CSS__*/", both("entry_view.css", "sse_view.css"))
        .replace("/*__SSE_JS__*/", both("entry_view.js", "sse_view.js"))
        .replace("/*__TERMS__*/{}", json.dumps(TERMS, ensure_ascii=False))
        .replace("/*__LGS_DATA__*/null", data)
        .replace("<!--__MERMAID__-->", script)
        .replace("__LGS_TITLE__", title)
        .replace("__LGS_VENDOR__", vendor)
        .replace("/*__BRIDGE__*/null", json.dumps(bridge or {"enabled": False}))
    )
