"""Helpers called from nodes (pattern: LLM call hidden two levels down)."""

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from travel_agent.llm import llm
from travel_agent.prompts import REWRITE_PROMPT


async def _ask_model(runnable, messages):
    return await runnable.ainvoke(messages)


class Rewrite(BaseModel):
    """The follow-up question rewritten so it stands on its own."""

    standalone_query: str = Field(description="The question with pronouns resolved against the conversation")
    changed: bool = Field(description="False when the question was already standalone")


async def rewrite_with_llm(state) -> str:
    """Reads state inside a helper (pattern: state passed down)."""
    history = state.messages[-4:]
    chain = llm.with_structured_output(Rewrite)
    result = await _ask_model(
        chain, [SystemMessage(REWRITE_PROMPT), *history, HumanMessage(state.user_query)]
    )
    return result.standalone_query


def redact(value, path: str = "$"):
    """Recursive with a different argument every level (pattern: must not hit the
    depth limit). ``path`` grows as a constant string, so no two calls look alike."""
    if isinstance(value, dict):
        return {k: redact(v, f"{path}.child") for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v, f"{path}[]") for v in value]
    return value


def build_updates(state, answer: str) -> dict:
    """Returns part of the node's state update (pattern: writes via helper)."""
    updates = {"agent_answer": answer}
    updates["selected_agent"] = state.selected_agent
    return updates
