"""Main graph: check the question, search in parallel, answer."""

from typing import Any

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from travel_desk.llm import answer_model
from travel_desk.state import TripState


def check_question(state: TripState) -> dict:
    """Stop questions that are not about travel."""
    writer = get_stream_writer()
    writer({"event": "progress", "body": {"step": "check", "state": "running"}})
    blocked = "주식" in state.user_query
    if blocked:
        writer({"event": "blocked", "body": {"code": "OUT_OF_SCOPE", "message": "여행 관련 질문에만 답변합니다."}})
    return {"blocked": blocked}


def after_check(state: TripState) -> Any:
    """Blocked questions end here; a missing date goes to the user."""
    if state.blocked:
        return END
    if not state.travel_date and "일정" in state.user_query:
        return "ask_date"
    return ["search_flights", "search_hotels"]


def ask_date(state: TripState) -> dict:
    """Ask the user for the travel date (human in the loop)."""
    date = interrupt({"question": "출발 날짜를 선택해 주세요.", "options": ["이번 주말", "다음 주말"]})
    return {"travel_date": date}


def search_flights(state: TripState) -> dict:
    """Flight offers."""
    writer = get_stream_writer()
    found = [{"id": "offer-1", "title": "제주 왕복 1"}, {"id": "offer-2", "title": "제주 왕복 2"}]
    writer({"event": "progress", "body": {"step": "flights", "state": "done", "count": len(found)}})
    return {"offers": found}


def search_hotels(state: TripState) -> dict:
    """Hotel offers."""
    writer = get_stream_writer()
    writer({"event": "progress", "body": {"step": "hotels", "state": "done", "count": 0}})
    return {"offers": []}


async def write_answer(state: TripState) -> dict:
    """Compose the answer from the offers."""
    if "점검" in state.user_query:
        raise RuntimeError("model is down")
    writer = get_stream_writer()
    if state.offers:
        writer({"event": "sources", "body": {"items": state.offers}})
    reply = await answer_model().ainvoke(state.user_query)
    return {"answer": reply.content}


def create_graph(checkpointer: Any = None) -> Any:
    """Build the main graph."""
    workflow = StateGraph(TripState)
    workflow.add_node("check_question", check_question)
    workflow.add_node("ask_date", ask_date)
    workflow.add_node("search_flights", search_flights)
    workflow.add_node("search_hotels", search_hotels)
    workflow.add_node("write_answer", write_answer)
    workflow.add_edge(START, "check_question")
    workflow.add_conditional_edges("check_question", after_check, ["ask_date", "search_flights", "search_hotels", END])
    workflow.add_edge("ask_date", "search_flights")
    workflow.add_edge("ask_date", "search_hotels")
    workflow.add_edge(["search_flights", "search_hotels"], "write_answer")
    workflow.add_edge("write_answer", END)
    return workflow.compile(checkpointer=checkpointer)
