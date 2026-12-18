"""``/agent-docs`` for FastAPI (and plain Starlette) apps, like ``/docs`` for HTTP routes.

    from langgraph_swagger.integrations.fastapi import mount_agent_docs

    mount_agent_docs(app, graph=get_graph)          # GET /agent-docs

``graph`` is a compiled graph, or a zero-argument callable that returns one
(use the callable when the graph is built later, e.g. in a lifespan handler).
The map is built from the live graph object on the first request, then cached
for the life of the process (``--reload`` restarts it; ``?refresh=1`` rebuilds).

It is off when the environment looks like production (``ENV``/``APP_ENV``/
``ENVIRONMENT`` is ``prod``/``production``) unless ``enabled=True`` is passed.
Pass ``dependencies=[Depends(...)]`` to put it behind your existing auth.
"""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable
from typing import Any

from langgraph_swagger.model import _install_builder_recorder

# Record where StateGraph builders are created from now on: importing this module
# usually happens before the app builds its graph (module import vs. lifespan).
_install_builder_recorder()

PROD_NAMES = {"prod", "production"}
ROOT_MARKERS = ("pyproject.toml", ".git", "setup.py", "setup.cfg")


def _looks_like_production() -> bool:
    for key in ("ENV", "APP_ENV", "ENVIRONMENT", "STAGE"):
        if os.environ.get(key, "").strip().lower() in PROD_NAMES:
            return True
    return False


def _guess_root(graph: Any) -> str:
    """Project root: walk up from the first node function's file to a marker."""
    from langgraph_swagger.analyzer import unwrap_callable

    builder = getattr(graph, "builder", None)
    for spec in getattr(builder, "nodes", {}).values():
        for fn, _ in unwrap_callable(getattr(spec, "runnable", spec)):
            path = getattr(getattr(fn, "__code__", None), "co_filename", "")
            if path and "site-packages" not in path and os.path.isfile(path):
                cur = os.path.dirname(os.path.realpath(path))
                while True:
                    if any(os.path.exists(os.path.join(cur, m)) for m in ROOT_MARKERS):
                        return cur
                    parent = os.path.dirname(cur)
                    if parent == cur:
                        break
                    cur = parent
    return os.getcwd()


class AgentDocs:
    """Builds and caches the map for one graph."""

    def __init__(
        self,
        graph: Any,
        root: str | None = None,
        exclude: tuple[str, ...] = ("tests", "docs"),
        title: str | None = None,
    ) -> None:
        self._graph = graph
        self._root = root
        self._exclude = exclude
        self._title = title
        self._model: dict | None = None
        self._lock = threading.Lock()

    def _resolve_graph(self) -> Any:
        from langgraph_swagger.analyzer import is_pregel

        g = self._graph
        if not is_pregel(g) and callable(g):
            g = g()
        if not is_pregel(g):
            raise RuntimeError(
                f"mount_agent_docs: graph is not a compiled LangGraph (got {type(g).__name__}); "
                "pass the compiled graph or a function that returns it"
            )
        return g

    def model(self, refresh: bool = False) -> dict:
        with self._lock:
            if self._model is None or refresh:
                from langgraph_swagger.model import Builder

                graph = self._resolve_graph()
                root = self._root or _guess_root(graph)
                t0 = time.time()
                builder = Builder(root, graph, self._title or "in-process", "live graph (mounted)")
                builder.exclude = list(self._exclude)
                model = builder.build()
                model["meta"]["analysis_seconds"] = round(time.time() - t0, 2)
                self._model = model
            return self._model

    def html(self, refresh: bool = False, vendor: str = "vendor/") -> str:
        from langgraph_swagger.render import render_html

        return render_html(self.model(refresh), bridge={"enabled": False}, vendor=vendor)


def mount_agent_docs(
    app: Any,
    graph: Any | Callable[[], Any],
    path: str = "/agent-docs",
    enabled: bool | None = None,
    dependencies: list | None = None,
    root: str | None = None,
    exclude: tuple[str, ...] = ("tests", "docs"),
    title: str | None = None,
) -> AgentDocs | None:
    """Add ``GET {path}`` (the page), ``GET {path}/model.json`` and ``GET {path}/vendor/...``
    (bundled mermaid and fonts, so the page needs no CDN) to ``app``.

    Returns the ``AgentDocs`` instance, or None when disabled.
    """
    if enabled is None:
        enabled = not _looks_like_production()
    if not enabled:
        return None
    docs = AgentDocs(graph, root=root, exclude=exclude, title=title)
    path = "/" + path.strip("/")

    try:
        from fastapi import APIRouter
        from fastapi.responses import HTMLResponse, JSONResponse
    except ImportError:  # plain Starlette
        APIRouter = None
        from starlette.responses import HTMLResponse, JSONResponse

    # Sync handlers: the analysis is CPU-bound, so FastAPI runs them in its threadpool.
    from starlette.responses import Response

    def page(refresh: int = 0) -> HTMLResponse:
        return HTMLResponse(docs.html(bool(refresh), vendor=f"{path}/vendor/"))

    def vendor(file: str) -> Response:
        from langgraph_swagger.render import vendor_file

        got = vendor_file(file)
        return Response(got[0], media_type=got[1]) if got else Response(status_code=404)

    def model_json(refresh: int = 0) -> JSONResponse:
        return JSONResponse(docs.model(bool(refresh)))

    if APIRouter is not None:
        router = APIRouter(dependencies=dependencies or [], include_in_schema=False)
        router.add_api_route(path, page, methods=["GET"], response_class=HTMLResponse)
        router.add_api_route(f"{path}/model.json", model_json, methods=["GET"])
        router.add_api_route(f"{path}/vendor/{{file:path}}", vendor, methods=["GET"])
        app.include_router(router)
    else:
        from starlette.concurrency import run_in_threadpool
        from starlette.routing import Route

        async def _page(request):
            refresh = int(request.query_params.get("refresh", 0))
            return await run_in_threadpool(page, refresh)

        async def _model(request):
            refresh = int(request.query_params.get("refresh", 0))
            return await run_in_threadpool(model_json, refresh)

        app.router.routes.append(Route(path, _page, methods=["GET"]))
        async def _vendor(request):
            return vendor(request.path_params["file"])

        app.router.routes.append(Route(f"{path}/model.json", _model, methods=["GET"]))
        app.router.routes.append(Route(f"{path}/vendor/{{file:path}}", _vendor, methods=["GET"]))
    return docs
