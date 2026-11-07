"""Prompt constants."""

REWRITE_PROMPT = (
    "You rewrite follow-up questions into standalone questions. Keep every entity the "
    "user mentioned, resolve pronouns against the conversation, and never answer the "
    "question yourself. Output only the rewritten question."
)

ROUTER_PROMPT = (
    "You are the supervisor. Pick exactly one specialist tool for the question, or answer "
    "directly when no specialist applies. Never call more than one tool per turn."
)


def build_answer_prompt(question: str, facts: str) -> str:
    """Compose the final answer prompt."""
    return f"Answer '{question}' using only these facts:\n{facts}"
