"""Graph state."""

import operator
from typing import Annotated

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages
from pydantic import BaseModel, Field


class TripState(BaseModel):
    """One turn of the travel assistant."""

    user_query: str = ""
    messages: Annotated[list[AnyMessage], add_messages] = Field(default_factory=list)
    blocked: bool = False
    travel_date: str | None = None
    offers: Annotated[list[dict], operator.add] = Field(default_factory=list)
    answer: str = ""
