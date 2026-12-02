"""Shared observability setup for the demo services.

One call, `setup(app, service)`, gives every service the three signals the
agent later reads:
  * traces  -> OpenTelemetry auto-instrumentation, OTLP/HTTP to Jaeger
  * metrics -> prometheus_client counters/histogram on /metrics
  * logs    -> JSON lines on stdout AND pushed straight to Loki's HTTP API
               (no Promtail/agent needed), labelled service=<name>, with trace_id
"""

import json
import logging
import os
import queue
import threading
import time

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from prometheus_client import Counter, Histogram, make_asgi_app

REQUESTS = Counter("http_requests_total", "HTTP requests", ["service", "route", "status"])
LATENCY = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency",
    ["service", "route"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.2, 0.3, 0.5, 0.75, 1, 2, 5),
)
SKIP_PATHS = {"/metrics", "/health"}


class LokiHandler(logging.Handler):
    """Batch log records and push them to Loki every second from a thread."""

    def __init__(self, url: str, service: str):
        super().__init__()
        self.url = url.rstrip("/") + "/loki/api/v1/push"
        self.service = service
        self.q: queue.Queue = queue.Queue(maxsize=10000)
        threading.Thread(target=self._loop, daemon=True).start()

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.q.put_nowait((record.levelname.lower(), str(time.time_ns()), self.format(record)))
        except queue.Full:
            pass  # never block the request path because logging is slow

    def _loop(self) -> None:
        client = httpx.Client(timeout=3)
        while True:
            time.sleep(1)
            batch = []
            while not self.q.empty() and len(batch) < 1000:
                batch.append(self.q.get_nowait())
            if not batch:
                continue
            streams: dict[str, list] = {}
            for level, ts, line in batch:
                streams.setdefault(level, []).append([ts, line])
            body = {"streams": [
                {"stream": {"service": self.service, "level": lvl}, "values": vals}
                for lvl, vals in streams.items()
            ]}
            try:
                client.post(self.url, json=body)
            except httpx.HTTPError:
                pass  # Loki down: drop logs, keep serving


class JsonFormatter(logging.Formatter):
    """One JSON object per line, carrying the current trace_id for correlation."""

    def __init__(self, service: str):
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        ctx = trace.get_current_span().get_span_context()
        return json.dumps({
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created)),
            "level": record.levelname,
            "service": self.service,
            "msg": record.getMessage(),
            "trace_id": format(ctx.trace_id, "032x") if ctx.is_valid else "",
        })


def setup(app: FastAPI, service: str) -> logging.Logger:
    """Wire traces, metrics and logs for one service; returns its logger."""
    provider = TracerProvider(resource=Resource.create({"service.name": service}))
    endpoint = os.getenv("OTLP_ENDPOINT", "http://jaeger:4318/v1/traces")
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
    trace.set_tracer_provider(provider)
    FastAPIInstrumentor.instrument_app(app, excluded_urls="metrics,health", exclude_spans=["receive", "send"])
    HTTPXClientInstrumentor().instrument()

    log = logging.getLogger(service)
    log.setLevel(logging.INFO)
    fmt = JsonFormatter(service)
    for handler in (logging.StreamHandler(), LokiHandler(os.getenv("LOKI_URL", "http://loki:3100"), service)):
        handler.setFormatter(fmt)
        log.addHandler(handler)

    @app.middleware("http")
    async def record_metrics(request: Request, call_next):
        path = request.url.path
        start = time.perf_counter()
        try:
            response = await call_next(request)
            status = response.status_code
        except Exception as exc:  # a bug in a handler -> HTTP 500, logged with the reason
            log.error("unhandled exception on %s: %s: %s", path, type(exc).__name__, exc)
            response, status = JSONResponse({"error": "internal error"}, status_code=500), 500
        if path not in SKIP_PATHS:
            REQUESTS.labels(service, path, str(status)).inc()
            LATENCY.labels(service, path).observe(time.perf_counter() - start)
        return response

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok", "service": service}

    app.mount("/metrics", make_asgi_app())
    return log
