"""HTTP entry point (pattern: API -> graph input mapping)."""

from fastapi import APIRouter
from pydantic import BaseModel

from travel_agent.graph import create_graph
from travel_agent.state import MainState

router = APIRouter()
_graph = None


def get_graph():
    """Return the graph set up at startup."""
    return _graph


class ChatRequest(BaseModel):
    """Request body."""

    chat_id: str
    message: str


@router.post("/chat")
async def chat(request: ChatRequest) -> dict:
    """Run one turn."""
    graph = get_graph() or create_graph()
    initial_state = MainState(user_query=request.message)
    async for _mode, _data in graph.astream(initial_state, stream_mode=["values"]):
        pass
    return {"chat_id": request.chat_id}


@router.get("/health")
async def health() -> dict:
    """Liveness probe."""
    return {"ok": True}
