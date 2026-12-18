"""Short-lived session cache."""
import os

import redis

r = redis.Redis(host=os.getenv("REDIS_HOST", "localhost"), password=os.getenv("REDIS_PASSWORD"), ssl=True)


def remember_turn(thread_id: str, text: str) -> None:
    r.lpush(f"turns:{thread_id}", text)
