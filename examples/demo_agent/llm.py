"""LLM access through a project wrapper (pattern: wrapper around a chat model)."""

from typing import Any

from langchain_core.language_models.fake_chat_models import FakeListChatModel


class SafeLLM:
    """Delegates everything to an inner chat model, adding nothing visible."""

    def __init__(self) -> None:
        self._llm = FakeListChatModel(responses=["ok"])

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
