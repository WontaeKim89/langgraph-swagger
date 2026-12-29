"""HTTP entry point."""

import asyncio
from uuid import uuid4

from fastapi import APIRouter, FastAPI, Header
from fastapi.responses import StreamingResponse
from langchain_core.messages import AIMessageChunk
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import BaseModel, Field

from travel_desk.graph import create_graph
from travel_desk.sse import SSE_HEADERS, sse
from travel_desk.state import TripState

router = APIRouter()
graph = create_graph(InMemorySaver())
MAX_LENGTH = 500
STREAM_TIMEOUT = 60


class ChatRequest(BaseModel):
    """Request body."""

    chat_id: str = Field(description="대화 번호")
    message: str = Field(description="질문")
    locale: str = "ko"


async def stream_turn(request: ChatRequest):
    """Every line a turn sends."""
    if len(request.message) > MAX_LENGTH:
        yield sse("error", {"code": "TOO_LONG", "message": "질문이 너무 깁니다."})
        return
    message_id = uuid4().hex
    config = {"configurable": {"thread_id": request.chat_id}}
    yield sse("start", {"message_id": message_id})
    try:
        async with asyncio.timeout(STREAM_TIMEOUT):
            async for mode, data in graph.astream(
                TripState(user_query=request.message), config=config, stream_mode=["messages", "custom"]
            ):
                if mode == "custom":
                    yield sse(data["event"], data["body"])
                elif mode == "messages":
                    chunk, _meta = data
                    if isinstance(chunk, AIMessageChunk) and chunk.content:
                        yield sse("token", {"text": chunk.content})
        snapshot = await graph.aget_state(config)
        if snapshot.interrupts:
            asked = snapshot.interrupts[0].value
            yield sse("confirm", {"question": asked["question"], "options": asked["options"]})
            yield sse("done", {"message_id": message_id, "reason": "confirm"})
            return
    except TimeoutError:
        yield sse("error", {"code": "TIMEOUT", "message": "응답 시간이 초과되었습니다.", "retry_after": 5})
        return
    except Exception:
        yield sse("error", {"code": "INTERNAL", "message": "일시적인 오류가 발생했습니다."})
        return
    yield sse("done", {"message_id": message_id, "reason": "end"})


@router.post("/chat/stream")
async def chat_stream(request: ChatRequest, x_client_id: str = Header()) -> StreamingResponse:
    """Run one turn and stream it."""
    return StreamingResponse(stream_turn(request), media_type="text/event-stream", headers=SSE_HEADERS)


@router.get("/health")
async def health() -> dict:
    """Liveness probe."""
    return {"ok": True}


app = FastAPI(title="travel-desk")
app.include_router(router, prefix="/api")
