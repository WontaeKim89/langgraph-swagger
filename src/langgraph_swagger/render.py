"""Render the model into one self-contained HTML file."""

from __future__ import annotations

import json
from importlib import resources

MERMAID_CDN = "https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.min.js"


def render_html(model: dict, mermaid_js: str | None = None, bridge: dict | None = None) -> str:
    """Return the HTML page.

    ``mermaid_js`` inlines a local mermaid build (offline use). ``bridge`` is set
    by ``serve`` and turns on "Ask Claude" / "Re-analyze" on the page.
    """
    template = resources.files("langgraph_swagger").joinpath("template.html").read_text("utf-8")
    data = json.dumps(model, ensure_ascii=False, default=str).replace("</", "<\\/")
    if mermaid_js:
        with open(mermaid_js, encoding="utf-8") as fh:
            script = "<script>" + fh.read().replace("</script", "<\\/script") + "</script>"
    else:
        script = f'<script src="{MERMAID_CDN}"></script>'
    title = f"{model['meta'].get('root', 'agent')} · LangGraph Swagger"
    return (
        template.replace("/*__LGS_DATA__*/null", data)
        .replace("<!--__MERMAID__-->", script)
        .replace("__LGS_TITLE__", title)
        .replace("/*__BRIDGE__*/null", json.dumps(bridge or {"enabled": False}))
    )
