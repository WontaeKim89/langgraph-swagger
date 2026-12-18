"""Tools."""

import os
from typing import Annotated

import httpx
from langchain_core.tools import tool

from travel_agent.backend import FARE_PATH, call_backend
from travel_agent.db import repository as repo


@tool
def get_fare(route: str, travellers: int) -> dict:
    """Return a fare quote for a flight route.

    Args:
        route: Route code as shown on the screen, e.g. "ICN-NRT".
        travellers: Number of people on the booking.
    """
    hit = repo.cached_fare(route)
    if hit:
        return {"price": hit.price}
    quote = call_backend(FARE_PATH, {"route": route, "travellers": travellers})
    repo.save_fare(route, "economy", quote["price"])
    return quote


@tool
def get_baggage_rules(fare_class: str) -> dict:
    """Return the baggage allowance for a fare class."""
    return call_backend("/api/baggage", {"fare_class": fare_class})


@tool
def search_hotels(city: str, nights: int = 1) -> dict:
    """Search hotels in a city for a number of nights."""
    endpoint = os.environ["SEARCH_ENDPOINT"]
    r = httpx.post(
        f"{endpoint}/indexes/hotels/docs/search?api-version=2024-07-01",
        headers={"api-key": os.getenv("SEARCH_API_KEY", "")},
        json={"search": city, "top": 5},
    )
    return r.json()


@tool
def get_refund_status(booking_id: Annotated[str, "Booking reference, six letters"]) -> dict:
    """Return the refund status of a booking."""
    rid = repo.create_refund(int(booking_id), "user request")
    return {"refund_id": rid, "status": "pending"}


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
