"""Inventory: answers stock queries. Each 'query' is simulated with a sleep."""

import asyncio

from fastapi import FastAPI

from common.telemetry import setup
from svc import config

app = FastAPI(title="inventory")
log = setup(app, "inventory")


async def query_stock(item: str) -> int:
    """Simulate a DB round-trip per look-up; loops > 1 behave like an N+1 query."""
    for _ in range(config.INVENTORY_QUERY_LOOP):
        await asyncio.sleep(config.QUERY_COST_S)
    return 100


@app.get("/stock")
async def stock(items: str = "") -> dict:
    names = [i for i in items.split(",") if i]
    levels = {name: await query_stock(name) for name in names}
    if config.INVENTORY_QUERY_LOOP > 10:
        log.warning("slow stock lookup: %d queries for %d items", config.INVENTORY_QUERY_LOOP * len(names), len(names))
    return {"stock": levels}
