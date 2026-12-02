"""Read-only clients for every data source the agent uses.

Why this file exists: the investigator must not care *which* Prometheus/Loki/
Jaeger/GitHub an organisation runs. Each source has a tiny base class; the
`*_PROVIDER` value in properties.env picks the implementation. Everything here
is READ-ONLY by construction: `ReadOnlyHTTP` only exposes `get()`, so no code
path can POST/PUT/DELETE to a source (a unit test enforces this). The only
non-GET call in the agent is the LLM chat request, which is not a data source.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import yaml
from dotenv import dotenv_values
from prometheus_client import Counter

TOOL_CALLS = Counter("tool_calls_total", "Read-only calls made to data sources", ["source"])
PLACEHOLDER = "<paste-your-key-here>"


# --------------------------------------------------------------------------- config
class Settings(dict):
    """properties.env as a dict with typed getters. Empty values mean 'not set'."""

    @classmethod
    def load(cls, path: str = "properties.env") -> "Settings":
        values = dotenv_values(path) if Path(path).exists() else dotenv_values("properties.env.example")
        return cls({k: (v or "").strip() for k, v in values.items()})

    def get_str(self, key: str, default: str = "") -> str:
        return self.get(key) or default

    def get_int(self, key: str, default: int) -> int:
        return int(self.get(key) or default)

    def get_float(self, key: str, default: float) -> float:
        return float(self.get(key) or default)


class Budget:
    """MAX_TOOL_CALLS guard: once spent, sources return nothing instead of calling."""

    def __init__(self, limit: int):
        self.limit, self.used = limit, 0

    def take(self, source: str) -> bool:
        if self.used >= self.limit:
            return False
        self.used += 1
        TOOL_CALLS.labels(source).inc()
        return True


class ReadOnlyHTTP:
    """httpx wrapper exposing GET only, with timeout, 2 retries and a call budget."""

    def __init__(self, source: str, base_url: str, token: str, budget: Budget, timeout: float = 10.0):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        self.source, self.base_url, self.budget = source, base_url.rstrip("/"), budget
        self.client = httpx.Client(base_url=self.base_url, headers=headers, timeout=timeout)
        self.cache: dict = {}

    def get(self, path: str, params: dict | None = None, headers: dict | None = None) -> Any:
        """GET and return parsed JSON; raise SourceError after 3 failed attempts.

        Identical requests within one investigation are served from a cache and
        do not count against the budget (the re-plan repeats some queries).
        """
        key = (path, tuple(sorted((params or {}).items())))
        if key in self.cache:
            return self.cache[key]
        if not self.budget.take(self.source):
            raise SourceError(f"{self.source}: tool-call budget exhausted")
        last = ""
        for attempt in range(3):
            try:
                resp = self.client.get(path, params=params, headers=headers)
                if resp.status_code < 500:
                    resp.raise_for_status()
                    self.cache[key] = resp.json()
                    return self.cache[key]
                last = f"HTTP {resp.status_code}"
            except httpx.HTTPStatusError as exc:
                raise SourceError(f"{self.source}: HTTP {exc.response.status_code} on {path}") from exc
            except (httpx.HTTPError, ValueError) as exc:
                last = type(exc).__name__
            time.sleep(0.3 * (attempt + 1))
        raise SourceError(f"{self.source}: {last} on {path}")


class SourceError(Exception):
    """A source is down or misconfigured. Callers degrade instead of crashing."""


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_ts(text: str) -> float:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()


# --------------------------------------------------------------------------- metrics
class MetricsSource:
    def query_range(self, promql: str, start: float, end: float, step: int = 15) -> list[tuple[float, float]]:
        raise NotImplementedError

    def check(self) -> str:
        raise NotImplementedError


class PrometheusMetrics(MetricsSource):
    def __init__(self, cfg: Settings, budget: Budget):
        self.url = cfg.get_str("PROMETHEUS_URL")
        self.http = ReadOnlyHTTP("metrics", self.url, cfg.get_str("PROMETHEUS_BEARER_TOKEN"), budget, cfg.get_float("HTTP_TIMEOUT_S", 10))

    def query_range(self, promql, start, end, step=15):
        data = self.http.get("/api/v1/query_range", {"query": promql, "start": start, "end": end, "step": step})
        result = data.get("data", {}).get("result", [])
        if not result:
            return []
        return [(float(t), float(v)) for t, v in result[0]["values"] if v not in ("NaN", "+Inf", "-Inf")]

    def check(self):
        self.http.get("/api/v1/query", {"query": "up"})
        return "ok"


# --------------------------------------------------------------------------- logs
class LogsSource:
    def query(self, service: str, start: float, end: float, limit: int = 500) -> list[tuple[float, str]]:
        raise NotImplementedError

    def check(self) -> str:
        raise NotImplementedError


class LokiLogs(LogsSource):
    def __init__(self, cfg: Settings, budget: Budget):
        self.url, self.label = cfg.get_str("LOKI_URL"), cfg.get_str("LOKI_SERVICE_LABEL", "service")
        self.http = ReadOnlyHTTP("logs", self.url, cfg.get_str("LOKI_BEARER_TOKEN"), budget, cfg.get_float("HTTP_TIMEOUT_S", 10))

    def query(self, service, start, end, limit=500):
        """Only ERROR/WARN lines: that is where failure signatures live."""
        logql = f'{{{self.label}="{service}"}} |~ "(?i)(error|warn|exception|timeout|fail)"'
        data = self.http.get("/loki/api/v1/query_range", {
            "query": logql, "start": int(start * 1e9), "end": int(end * 1e9), "limit": limit, "direction": "forward"})
        lines = [(int(ts) / 1e9, line) for s in data.get("data", {}).get("result", []) for ts, line in s["values"]]
        return sorted(lines)

    def check(self):
        self.http.get("/loki/api/v1/labels")
        return "ok"


# --------------------------------------------------------------------------- traces
class TracesSource:
    def dependencies(self, start: float, end: float) -> list[dict]:
        raise NotImplementedError

    def spans(self, service: str, start: float, end: float, limit: int = 100) -> list[dict]:
        raise NotImplementedError

    def check(self) -> str:
        raise NotImplementedError


class JaegerTraces(TracesSource):
    """Jaeger v2: dependency API (/api/dependencies) + OTLP-JSON query API (/api/v3)."""

    def __init__(self, cfg: Settings, budget: Budget):
        self.url = cfg.get_str("JAEGER_URL")
        self.http = ReadOnlyHTTP("traces", self.url, cfg.get_str("JAEGER_BEARER_TOKEN"), budget, cfg.get_float("HTTP_TIMEOUT_S", 10))

    def dependencies(self, start, end):
        data = self.http.get("/api/dependencies", {"endTs": int(end * 1000), "lookback": int((end - start) * 1000)})
        return [{"parent": d["parent"], "child": d["child"], "calls": d.get("callCount", 0)} for d in data.get("data") or []]

    def spans(self, service, start, end, limit=100):
        data = self.http.get("/api/v3/traces", {
            "query.service_name": service, "query.start_time_min": iso(start),
            "query.start_time_max": iso(end), "query.num_traces": limit})
        return parse_otlp(data.get("result", {}).get("resourceSpans", []))

    def check(self):
        self.http.get("/api/v3/services")
        return "ok"


def _attr(attrs: list[dict], key: str) -> Any:
    for a in attrs or []:
        if a["key"] == key:
            return next(iter(a["value"].values()), None)
    return None


def parse_otlp(resource_spans: list[dict]) -> list[dict]:
    """Flatten OTLP JSON into simple span dicts the investigator can reason about."""
    out = []
    for rs in resource_spans:
        service = _attr(rs.get("resource", {}).get("attributes"), "service.name") or "unknown"
        for ss in rs.get("scopeSpans", []):
            for sp in ss.get("spans", []):
                status = sp.get("status", {})
                http_status = _attr(sp.get("attributes"), "http.status_code") or _attr(sp.get("attributes"), "http.response.status_code")
                events = [_attr(e.get("attributes"), "exception.message") for e in sp.get("events", [])]
                start_ns, end_ns = int(sp["startTimeUnixNano"]), int(sp["endTimeUnixNano"])
                out.append({
                    "trace_id": sp["traceId"], "span_id": sp["spanId"], "parent_id": sp.get("parentSpanId", ""),
                    "service": service, "operation": sp["name"], "kind": str(sp.get("kind", "")),
                    "start": start_ns / 1e9, "duration_ms": round((end_ns - start_ns) / 1e6, 1),
                    "http_status": int(http_status) if http_status else None,
                    "error": status.get("code") in (2, "STATUS_CODE_ERROR") or (int(http_status or 0) >= 500),
                    "message": status.get("message") or next((e for e in events if e), ""),
                })
    return out


# --------------------------------------------------------------------------- code + CI/CD
class CodeSource:
    def commits(self, repo: str, path: str, since: float, until: float) -> list[dict]:
        raise NotImplementedError

    def commit_files(self, repo: str, sha: str) -> list[dict]:
        raise NotImplementedError

    def workflow_runs(self, repo: str, since: float, until: float) -> list[dict]:
        raise NotImplementedError

    def check(self) -> str:
        raise NotImplementedError


class GitHubCode(CodeSource):
    def __init__(self, cfg: Settings, budget: Budget):
        self.url, self.repo = cfg.get_str("GITHUB_API_URL", "https://api.github.com"), cfg.get_str("GITHUB_DEFAULT_REPO")
        token = cfg.get_str("GITHUB_TOKEN")
        token = "" if token.startswith("<") else token
        self.http = ReadOnlyHTTP("scm", self.url, token, budget, cfg.get_float("HTTP_TIMEOUT_S", 10))
        self.headers = {"Accept": "application/vnd.github+json"}

    def commits(self, repo, path, since, until):
        data = self.http.get(f"/repos/{repo}/commits", {"path": path, "since": iso(since), "until": iso(until), "per_page": 30}, self.headers)
        return [{"sha": c["sha"], "message": c["commit"]["message"].splitlines()[0], "author": c["commit"]["author"]["name"],
                 "time": parse_ts(c["commit"]["committer"]["date"]), "url": c.get("html_url", "")} for c in data]

    def commit_files(self, repo, sha):
        data = self.http.get(f"/repos/{repo}/commits/{sha}", headers=self.headers)
        return [{"filename": f["filename"], "patch": f.get("patch", "")} for f in data.get("files", [])]

    def workflow_runs(self, repo, since, until):
        data = self.http.get(f"/repos/{repo}/actions/runs", {"created": f"{iso(since)}..{iso(until)}", "per_page": 30}, self.headers)
        return [{"id": r["id"], "name": r["name"], "sha": r["head_sha"], "conclusion": r.get("conclusion") or r["status"],
                 "time": parse_ts(r["updated_at"]), "url": r.get("html_url", "")} for r in data.get("workflow_runs", [])]

    def check(self):
        if not self.repo:
            raise SourceError("GITHUB_DEFAULT_REPO not set")
        try:
            self.http.get(f"/repos/{self.repo}", headers=self.headers)
        except SourceError as exc:
            if "404" in str(exc) or "401" in str(exc):
                raise SourceError(f"{exc} - repo private? set a read-only GITHUB_TOKEN") from exc
            raise
        return "ok"


# --------------------------------------------------------------------------- knowledge base
class KnowledgeSource:
    def documents(self) -> list[dict]:
        raise NotImplementedError

    def check(self) -> str:
        raise NotImplementedError


class LocalKnowledge(KnowledgeSource):
    """Markdown files with YAML front-matter. Only status: approved is searchable."""

    def __init__(self, cfg: Settings, budget: Budget):
        self.path = Path(cfg.get_str("KB_PATH", "./knowledge_base"))

    def documents(self):
        docs = []
        for f in sorted(self.path.rglob("*.md")):
            text = f.read_text()
            if not text.startswith("---"):
                continue
            _, front, body = text.split("---", 2)
            meta = yaml.safe_load(front) or {}
            if meta.get("status", "approved") == "approved":
                docs.append({"id": f.stem, "meta": meta, "body": body.strip()})
        return docs

    def check(self):
        return f"{len(self.documents())} approved docs"


# --------------------------------------------------------------------------- LLM
@dataclass
class LLMConfig:
    api_key: str
    base_url: str
    model: str
    temperature: float

    @classmethod
    def from_settings(cls, cfg: Settings) -> "LLMConfig | None":
        """Auto-detect provider from the key prefix; None means no-LLM mode."""
        key = cfg.get_str("LLM_API_KEY")
        if not key or key == PLACEHOLDER or key.startswith("<"):
            return None
        if key.startswith("sk-or-"):
            url, model = "https://openrouter.ai/api/v1", "openai/gpt-4.1-mini"
        elif key.startswith("sk-ant-"):
            url, model = "https://api.anthropic.com/v1/", "claude-sonnet-5-5"
        else:
            url, model = "https://api.openai.com/v1", "gpt-4.1-mini"
        return cls(key, cfg.get_str("LLM_BASE_URL", url), cfg.get_str("LLM_MODEL", model), cfg.get_float("LLM_TEMPERATURE", 0.2))


class LLM:
    """One chat completion via the openai SDK (works for OpenAI, OpenRouter, Anthropic)."""

    def __init__(self, conf: LLMConfig):
        from openai import OpenAI
        self.conf = conf
        self.client = OpenAI(api_key=conf.api_key, base_url=conf.base_url, timeout=90, max_retries=2)

    def chat(self, system: str, user: str) -> tuple[str, dict]:
        resp = self.client.chat.completions.create(
            model=self.conf.model, temperature=self.conf.temperature,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}])
        usage = {"prompt": resp.usage.prompt_tokens, "completion": resp.usage.completion_tokens} if resp.usage else {}
        return resp.choices[0].message.content or "", usage


# --------------------------------------------------------------------------- registry + self-check
def _todo(name: str):
    def stub(cfg: Settings, budget: Budget):
        raise SourceError(f"provider '{name}' is a TODO stub - implement a subclass in connectors.py")
    return stub


PROVIDERS = {
    "metrics": {"prometheus": PrometheusMetrics, "datadog": _todo("datadog")},
    "logs": {"loki": LokiLogs, "elastic": _todo("elastic")},
    "traces": {"jaeger": JaegerTraces},
    "scm": {"github": GitHubCode, "gitlab": _todo("gitlab")},
    "kb": {"local": LocalKnowledge, "confluence": _todo("confluence")},
}
PROVIDER_KEYS = {"metrics": "METRICS_PROVIDER", "logs": "LOGS_PROVIDER", "traces": "TRACES_PROVIDER",
                 "scm": "SCM_PROVIDER", "kb": "KB_PROVIDER"}
DEFAULTS = {"metrics": "prometheus", "logs": "loki", "traces": "jaeger", "scm": "github", "kb": "local"}


def build_sources(cfg: Settings, budget: Budget) -> dict[str, Any]:
    """Instantiate every configured source; a broken one becomes None (degraded)."""
    sources: dict[str, Any] = {}
    for kind, key in PROVIDER_KEYS.items():
        name = cfg.get_str(key, DEFAULTS[kind])
        try:
            sources[kind] = PROVIDERS[kind][name](cfg, budget)
        except (KeyError, SourceError):
            sources[kind] = None
    return sources


def self_check(cfg: Settings) -> list[tuple[str, str, bool, str]]:
    """Return (source, url, ok, reason) rows so misconfiguration is obvious in seconds."""
    sources = build_sources(cfg, Budget(100))
    rows = []
    for kind, src in sources.items():
        url = getattr(src, "url", "") or getattr(src, "path", "")
        if src is None:
            rows.append((kind, "", False, f"unknown/unsupported provider '{cfg.get_str(PROVIDER_KEYS[kind])}'"))
            continue
        try:
            rows.append((kind, str(url), True, src.check()))
        except SourceError as exc:
            rows.append((kind, str(url), False, str(exc)))
    llm = LLMConfig.from_settings(cfg)
    rows.append(("llm", llm.base_url if llm else "", llm is not None,
                 f"model {llm.model}" if llm else "no key - running in no-LLM mode"))
    return rows
