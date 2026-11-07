"""Graph state schemas."""

from typing import Annotated, Any

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages
from pydantic import BaseModel, Field


class BaseState(BaseModel):
    """Fields shared by every graph."""

    user_query: str = ""
    messages: Annotated[list[BaseMessage], add_messages] = Field(default_factory=list)


class MainState(BaseState):
    """Main graph state."""

    rewritten_query: str | None = None
    route: str | None = None
    selected_agent: str | None = None
    agent_answer: str | None = None
    clarification: str | None = None
    dialogue: dict[str, Any] = Field(default_factory=dict)
    final_answer: str | None = None
    audit_log: list[str] = Field(default_factory=list)
    never_used_field: int = 0  # pattern: dead state field


class SubState(BaseModel):
    """Sub-agent state."""

    query: str = ""
    tool_result: dict[str, Any] | None = None
    answer: str = ""
    retries: int = 0
