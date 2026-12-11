"""Tools."""

from typing import Annotated

from langchain_core.tools import tool

from demo_agent.backend import QUOTE_PATH, call_backend


@tool
def get_quote(product: str, age: int) -> dict:
    """Return a premium quote for a product.

    Args:
        product: Product code as shown on the screen, e.g. "CANCER-01".
        age: Insured person's age in years.
    """
    return call_backend(QUOTE_PATH, {"product": product, "age": age})


@tool
def get_coverage(product: str) -> dict:
    """Return coverage details for a product."""
    return call_backend("/api/coverage", {"product": product})


@tool
def ask_user(question: Annotated[str, "One short question for the user, in plain words"]) -> str:
    """Ask the user a clarifying question (schema-only; intercepted by the graph)."""
    return question


@tool
def legacy_lookup(code: str) -> dict:
    """Old tool nobody binds any more (pattern: unbound tool)."""
    return call_backend("/api/legacy", {"code": code})


QUOTE_TOOLS = [get_quote]
COVERAGE_TOOLS = [get_coverage]
MASTER_TOOLS = [ask_user]
