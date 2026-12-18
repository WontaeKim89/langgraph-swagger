"""LLM access through a project wrapper (pattern: wrapper around a chat model)."""

import os
from typing import Any

from langchain_core.language_models.fake_chat_models import FakeListChatModel


class GatewayModel(FakeListChatModel):
    """Stands in for ChatOpenAI pointed at the LiteLLM gateway (no network in the demo)."""

    model_name: str = "travel-chat"


class SafeLLM:
    """Delegates everything to an inner chat model, adding nothing visible."""

    def __init__(self) -> None:
        # real deployments: ChatOpenAI(base_url=os.environ["LLM_GATEWAY_URL"], api_key=os.environ["LLM_GATEWAY_KEY"], model="travel-chat")
        self.base_url = os.environ.get("LLM_GATEWAY_URL")
        self._llm = GatewayModel(responses=["ok"])

    def __getattr__(self, name: str) -> Any:
        return getattr(self._llm, name)

    async def ainvoke_text(self, messages: list) -> str:
        """Project-specific convenience call."""
        result = await self._llm.ainvoke(messages)
        return str(result.content)


def get_llm() -> SafeLLM:
    """Factory used at import time."""
    return SafeLLM()


llm = get_llm()
