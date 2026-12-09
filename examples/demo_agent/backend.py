"""HTTP client for the business backend (pattern: endpoint behind a helper)."""

from typing import Any

import httpx

BASE_URL = "https://backend.example.com"
QUOTE_PATH = "/api/quote"


def call_backend(path: str, payload: dict[str, Any]) -> dict[str, Any]:
    """POST to the backend."""
    response = httpx.post(f"{BASE_URL}{path}", json=payload, timeout=10)
    return response.json()


async def search_index(query: str) -> list[float]:
    """Embed then search (pattern: raw SDK embedding call is detected by name)."""
    from examples_fake_sdk import client  # never executed in tests

    return client.embeddings.create(model="emb", input=query)
