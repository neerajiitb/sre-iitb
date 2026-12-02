"""Checkout: validates the card, reserves stock (inventory), charges (payment)."""

import re

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from common.telemetry import setup
from svc import config

app = FastAPI(title="checkout")
log = setup(app, "checkout")
client = httpx.AsyncClient(timeout=config.DOWNSTREAM_TIMEOUT_S)


def card_is_valid(card: str) -> bool:
    """Accept 13-19 digit cards; strict mode accepts only 16 digits."""
    pattern = r"\d{16}" if config.CARD_VALIDATION_STRICT else r"\d{13,19}"
    return re.fullmatch(pattern, card or "") is not None


@app.post("/checkout")
async def checkout(request: Request) -> JSONResponse:
    order = await request.json()
    if not card_is_valid(order.get("card", "")):
        log.warning("card validation failed for order %s: invalid card format", order.get("order_id"))
        return JSONResponse({"error": "invalid card"}, status_code=422)
    try:
        stock = await client.get(f"{config.INVENTORY_URL}/stock", params={"items": ",".join(order.get("items", []))})
        if stock.status_code >= 400:
            log.error("inventory call failed status=%s", stock.status_code)
            return JSONResponse({"error": "inventory failed"}, status_code=502)
        pay = await client.post(f"{config.PAYMENT_URL}/charge", json={"amount": order.get("amount", 0), "card": order["card"]})
    except httpx.HTTPError as exc:
        log.error("downstream call error: %s", type(exc).__name__)
        return JSONResponse({"error": "downstream error"}, status_code=504)
    if pay.status_code >= 500:
        log.error("payment call failed status=%s for order %s", pay.status_code, order.get("order_id"))
        return JSONResponse({"error": "payment failed"}, status_code=502)
    log.info("order %s completed", order.get("order_id"))
    return JSONResponse({"status": "ok", "order_id": order.get("order_id")})
