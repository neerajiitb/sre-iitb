"""Frontend: the public entry point. POST /buy forwards an order to checkout."""

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from common.telemetry import setup
from svc import config

app = FastAPI(title="frontend")
log = setup(app, "frontend")
client = httpx.AsyncClient(timeout=config.CHECKOUT_TIMEOUT_S)


@app.get("/")
def home() -> dict:
    return {"shop": "demo", "try": "POST /buy"}


@app.post("/buy")
async def buy(request: Request) -> JSONResponse:
    order = await request.json()
    try:
        resp = await client.post(f"{config.CHECKOUT_URL}/checkout", json=order)
    except httpx.HTTPError as exc:
        log.error("checkout unreachable: %s", type(exc).__name__)
        return JSONResponse({"error": "checkout unreachable"}, status_code=503)
    if resp.status_code >= 500:
        log.error("checkout failed status=%s", resp.status_code)
    elif resp.status_code >= 400:
        log.warning("order rejected by checkout status=%s", resp.status_code)
    return JSONResponse(resp.json(), status_code=resp.status_code)
