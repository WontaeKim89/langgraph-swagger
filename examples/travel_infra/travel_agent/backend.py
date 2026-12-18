"""HTTP client for the business backend (pattern: endpoint behind a helper)."""

import os
from typing import Any

import httpx

BASE_URL = os.getenv("BOOKING_API_URL", "https://backend.example.com")
FARE_PATH = "/api/fares"


def call_backend(path: str, payload: dict[str, Any]) -> dict[str, Any]:
    """POST to the backend."""
    timeout = float(os.getenv("BOOKING_API_TIMEOUT", "10"))
    response = httpx.post(f"{BASE_URL}{path}", json=payload, timeout=timeout)
    return response.json()


async def search_index(query: str) -> list[float]:
    """Embed then search (pattern: raw SDK embedding call is detected by name)."""
    from examples_fake_sdk import client  # never executed in tests

    return client.embeddings.create(model="emb", input=query)
