"""Tiny traffic generator: ~8 orders/second against the frontend, forever."""

import os
import random
import time
import uuid

import httpx

URL = os.getenv("TARGET", "http://frontend:8000") + "/buy"
RPS = float(os.getenv("RPS", "8"))
CARDS = ["4111111111111111", "5500000000000004", "340000000000009", "4012888888881881"]  # one 15-digit Amex
ITEMS = ["book", "lamp", "mug", "pen", "desk"]


def main() -> None:
    client = httpx.Client(timeout=10)
    while True:
        order = {"order_id": str(uuid.uuid4()), "card": random.choice(CARDS),
                 "items": random.sample(ITEMS, k=random.randint(1, 3)), "amount": round(random.uniform(5, 200), 2)}
        try:
            client.post(URL, json=order)
        except httpx.HTTPError:
            pass
        time.sleep(1 / RPS)


if __name__ == "__main__":
    main()
