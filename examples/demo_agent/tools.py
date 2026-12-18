"""Tools."""

from typing import Annotated

from langchain_core.tools import tool

from demo_agent.backend import FARE_PATH, call_backend


@tool
def get_fare(route: str, travellers: int) -> dict:
    """Return a fare quote for a flight route.

    Args:
        route: Route code as shown on the screen, e.g. "ICN-NRT".
        travellers: Number of people on the booking.
    """
    return call_backend(FARE_PATH, {"route": route, "travellers": travellers})


@tool
def get_baggage_rules(fare_class: str) -> dict:
    """Return the baggage allowance for a fare class."""
    return call_backend("/api/baggage", {"fare_class": fare_class})


@tool
def search_hotels(city: str, nights: int = 1) -> dict:
    """Search hotels in a city for a number of nights."""
    return call_backend("/api/hotels", {"city": city, "nights": nights})


@tool
def get_refund_status(booking_id: Annotated[str, "Booking reference, six letters"]) -> dict:
    """Return the refund status of a booking."""
    return call_backend("/api/refunds", {"booking_id": booking_id})


@tool
def ask_user(question: Annotated[str, "One short question for the user, in plain words"]) -> str:
    """Ask the user a clarifying question (schema-only; intercepted by the graph)."""
    return question


@tool
def legacy_lookup(code: str) -> dict:
    """Old tool nobody binds any more (pattern: unbound tool)."""
    return call_backend("/api/legacy", {"code": code})


FARE_TOOLS = [get_fare]
BAGGAGE_TOOLS = [get_baggage_rules]
HOTEL_TOOLS = [search_hotels]
REFUND_TOOLS = [get_refund_status]
MASTER_TOOLS = [ask_user]
