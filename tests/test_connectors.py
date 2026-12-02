"""Connectors parse each backend's real response shape; retries and budget work."""

import httpx
import pytest
import respx

from agent.connectors import Budget, GitHubCode, JaegerTraces, LLMConfig, LokiLogs, PrometheusMetrics, Settings, SourceError, parse_otlp


@respx.mock
def test_prometheus_query_range(cfg):
    respx.get("http://prom.test/api/v1/query_range").respond(json={"data": {"result": [{"values": [[1, "0.5"], [2, "NaN"], [3, "1"]]}]}})
    assert PrometheusMetrics(cfg, Budget(5)).query_range("up", 0, 10) == [(1.0, 0.5), (3.0, 1.0)]


@respx.mock
def test_loki_query_sorted(cfg):
    respx.get("http://loki.test/loki/api/v1/query_range").respond(json={"data": {"result": [
        {"values": [["2000000000", "b"], ["1000000000", "a"]]}]}})
    assert [line for _, line in LokiLogs(cfg, Budget(5)).query("payment", 0, 10)] == ["a", "b"]


@respx.mock
def test_retry_then_success(cfg, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    route = respx.get("http://prom.test/api/v1/query").mock(side_effect=[httpx.Response(503), httpx.Response(200, json={})])
    assert PrometheusMetrics(cfg, Budget(5)).check() == "ok"
    assert route.call_count == 2


@respx.mock
def test_source_down_raises_source_error(cfg, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    respx.get("http://prom.test/api/v1/query").mock(side_effect=httpx.ConnectError("down"))
    with pytest.raises(SourceError):
        PrometheusMetrics(cfg, Budget(5)).check()


@respx.mock
def test_budget_exhausted(cfg):
    respx.get("http://prom.test/api/v1/query_range").respond(json={"data": {"result": []}})
    prom = PrometheusMetrics(cfg, Budget(1))
    prom.query_range("a", 0, 1)
    with pytest.raises(SourceError, match="budget"):
        prom.query_range("b", 0, 1)


def test_parse_otlp_error_span():
    spans = parse_otlp([{"resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "payment"}}]},
                         "scopeSpans": [{"spans": [{"traceId": "t", "spanId": "s", "parentSpanId": "p", "name": "POST /charge", "kind": 2,
                                                    "startTimeUnixNano": "1000000000", "endTimeUnixNano": "1500000000", "status": {"code": 2},
                                                    "attributes": [{"key": "http.status_code", "value": {"intValue": "500"}}]}]}]}])
    assert spans[0]["service"] == "payment" and spans[0]["error"] and spans[0]["duration_ms"] == 500.0 and spans[0]["http_status"] == 500


@respx.mock
def test_jaeger_dependencies(cfg):
    respx.get("http://jaeger.test/api/dependencies").respond(json={"data": [{"parent": "a", "child": "b", "callCount": 3}]})
    assert JaegerTraces(cfg, Budget(5)).dependencies(0, 60) == [{"parent": "a", "child": "b", "calls": 3}]


@respx.mock
def test_github_commits_and_auth_header(cfg):
    route = respx.get("http://gh.test/repos/acme/shop/commits").respond(json=[{"sha": "abc123", "html_url": "u", "commit": {
        "message": "perf: x\n\nbody", "author": {"name": "dev"}, "committer": {"date": "2026-01-01T00:00:00Z"}}}])
    commits = GitHubCode(cfg, Budget(5)).commits("acme/shop", "svc/payment", 0, 1)
    assert commits[0]["message"] == "perf: x" and route.calls[0].request.headers["Authorization"] == "Bearer t0ken"


@pytest.mark.parametrize("key,url,model", [
    ("sk-or-abc", "https://openrouter.ai/api/v1", "openai/gpt-4.1-mini"),
    ("sk-ant-abc", "https://api.anthropic.com/v1/", "claude-sonnet-5-5"),
    ("sk-abc", "https://api.openai.com/v1", "gpt-4.1-mini"),
])
def test_llm_autodetect(key, url, model):
    conf = LLMConfig.from_settings(Settings({"LLM_API_KEY": key}))
    assert (conf.base_url, conf.model) == (url, model)


def test_llm_placeholder_means_no_llm():
    assert LLMConfig.from_settings(Settings({"LLM_API_KEY": "<paste-your-key-here>"})) is None
