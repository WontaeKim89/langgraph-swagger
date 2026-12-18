"""A graph that is defined but never imported (pattern: dormant code).

The audit must surface both the StateGraph and the LLM call site here as
"not reachable from the analyzed graph".
"""

from langgraph.graph import StateGraph

from travel_agent.llm import llm
from travel_agent.state import SubState


async def _draft(state: SubState) -> dict:
    return {"answer": await llm.ainvoke_text([state.query])}


def build() -> object:
    workflow = StateGraph(SubState)
    workflow.add_node("draft", _draft)
    workflow.set_entry_point("draft")
    return workflow.compile()
