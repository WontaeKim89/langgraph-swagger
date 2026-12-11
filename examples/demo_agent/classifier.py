"""Decision-model client (pattern: a classifier that scores choices instead of writing text,
like d3's ``POST /v1/systemone``). Shown under Model calls → Decision, not as plain HTTP."""

import httpx

DECISION_URL = "https://decision.example.com/v1/systemone"

FOLLOWUP_CRITERIA = {
    "followup": "The question only makes sense with the previous turns",
    "standalone": "The question can be answered on its own",
}


def choose(state: str, criteria: dict[str, str]) -> str:
    """Return the key of the criterion that best fits ``state``."""
    response = httpx.post(DECISION_URL, json={"state": state, "questions": {"q": {"type": "choice", "criteria": criteria}}})
    return response.json()["answers"]["q"]["choice"]
