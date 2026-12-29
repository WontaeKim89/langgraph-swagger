"""Model used by the answer node (a fake one, so the demo runs offline)."""

from langchain_core.language_models import GenericFakeChatModel
from langchain_core.messages import AIMessage


def answer_model() -> GenericFakeChatModel:
    """A model that streams one fixed answer."""
    return GenericFakeChatModel(messages=iter([AIMessage("제주 왕복 항공권은 두 편이 있습니다.")]))
