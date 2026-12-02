"""Entry points: FastAPI webhook for Alertmanager, and a CLI for manual runs.

    python -m agent.app --serve                              # webhook on :8000 (Alertmanager)
    python -m agent.app --service payment --alert HTTP5xxHigh  # one investigation now
    python -m agent.app --check                              # connectivity self-check only
    python -m agent.app --resume INC-20260101-1200-payment   # continue from checkpoint

Investigations run one at a time on a background worker so the webhook answers
Alertmanager immediately, and repeated alerts for one service are de-duplicated.
"""

from __future__ import annotations

import argparse
import logging
import queue
import threading
import time
from datetime import datetime

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

from agent.connectors import Settings, self_check
from agent.investigator import ALERT_METRIC, investigate, resume, validate_alert

INVESTIGATIONS = Counter("investigations_total", "Investigations by outcome", ["outcome"])
DURATION = Histogram("investigation_seconds", "Investigation wall time", buckets=(1, 2, 5, 10, 20, 30, 60, 120))
log = logging.getLogger("agent")

cfg = Settings.load()
jobs: queue.Queue = queue.Queue()
last_seen: dict[str, float] = {}  # service -> time of last accepted alert (de-duplication)
app = FastAPI(title="AI SRE agent (read-only)")


def run_investigation(alertname: str, service: str, alert_time: float | None = None) -> dict:
    """Run one investigation, record metrics, never raise."""
    t0 = time.perf_counter()
    try:
        state = investigate(alertname, service, alert_time, cfg)
        degraded = any("unavailable" in n for n in state.get("notes", []))
        outcome = "degraded" if degraded else "success"
        log.info("report written: %s (confidence %s)", state["report_path"], state.get("confidence"))
        return state
    except Exception:
        outcome = "failed"
        log.exception("investigation failed for %s/%s", alertname, service)
        return {}
    finally:
        INVESTIGATIONS.labels(outcome).inc()
        DURATION.observe(time.perf_counter() - t0)


def worker() -> None:
    while True:
        alertname, service, alert_time = jobs.get()
        run_investigation(alertname, service, alert_time)


def parse_alertmanager_time(text: str) -> float:
    """'2026-11-01T11:30:17.123456789Z' -> epoch (Python only parses 6 fraction digits)."""
    if not text or text.startswith("0001"):
        return time.time()
    head, _, frac = text.rstrip("Z").partition(".")
    return datetime.fromisoformat(f"{head}.{(frac + '000000')[:6]}+00:00").timestamp()


@app.post("/alert")
async def alert(request: Request) -> dict:
    """Accept an Alertmanager webhook or a simple {alertname, service} body."""
    body = await request.json()
    alerts = body.get("alerts") or [{"labels": body, "status": "firing"}]
    accepted, skipped = [], []
    for a in alerts:
        labels = a.get("labels", {})
        name, service = labels.get("alertname", ""), labels.get("service", "")
        if a.get("status", "firing") != "firing":
            continue
        try:
            validate_alert(name, service)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        now = time.time()
        if now - last_seen.get(service, 0) < cfg.get_int("ALERT_DEDUP_MINUTES", 10) * 60:
            skipped.append(f"{name}/{service}")
            continue
        last_seen[service] = now
        # Prometheus startsAt is when the rule became *pending*; it fires after `for`.
        fired = min(now, parse_alertmanager_time(a.get("startsAt", "")) + 120)
        jobs.put_nowait((name, service, fired))
        accepted.append(f"{name}/{service}")
    log.info("alert webhook: accepted=%s duplicates=%s", accepted, skipped)
    return {"accepted": accepted, "deduplicated": skipped}


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "queued": jobs.qsize(), "alert_types": sorted(ALERT_METRIC)}


@app.get("/metrics")
def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


def print_self_check() -> None:
    rows = self_check(cfg)
    print(f"\n{'source':<8} {'ok':<3} {'url':<32} reason")
    for source, url, ok, reason in rows:
        print(f"{source:<8} {'✅' if ok else '❌':<3} {url[:32]:<32} {reason}")
    print()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    p = argparse.ArgumentParser(description="Read-only AI SRE agent")
    p.add_argument("--serve", action="store_true", help="run the webhook server")
    p.add_argument("--check", action="store_true", help="only run the connectivity self-check")
    p.add_argument("--service")
    p.add_argument("--alert", choices=sorted(ALERT_METRIC))
    p.add_argument("--resume", metavar="THREAD_ID")
    args = p.parse_args()

    print_self_check()
    if args.check:
        return
    if args.resume:
        print("report:", resume(args.resume, cfg).get("report_path"))
    elif args.serve:
        import uvicorn
        threading.Thread(target=worker, daemon=True).start()
        uvicorn.run(app, host="0.0.0.0", port=cfg.get_int("AGENT_PORT", 8000), log_level="warning")
    elif args.service and args.alert:
        state = run_investigation(args.alert, args.service)
        print("report:", state.get("report_path", "FAILED - see log above"))
    else:
        p.print_help()


if __name__ == "__main__":
    main()
