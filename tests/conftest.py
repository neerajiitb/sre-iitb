"""Shared test settings: no network, no keys, temp dirs for reports/KB."""

import pytest

from agent.connectors import Settings


@pytest.fixture
def cfg(tmp_path):
    return Settings({
        "PROMETHEUS_URL": "http://prom.test", "LOKI_URL": "http://loki.test", "JAEGER_URL": "http://jaeger.test",
        "GITHUB_API_URL": "http://gh.test", "GITHUB_TOKEN": "t0ken", "GITHUB_DEFAULT_REPO": "acme/shop",
        "SERVICE_REPO_MAP": "frontend=acme/shop:demo/services/frontend,checkout=acme/shop:demo/services/checkout,payment=acme/shop:demo/services/payment,inventory=acme/shop:demo/services/inventory",
        "KB_PATH": str(tmp_path / "kb"), "REPORT_DIR": str(tmp_path / "reports"),
        "LLM_API_KEY": "<paste-your-key-here>", "MAX_TOOL_CALLS": "60", "HTTP_TIMEOUT_S": "2",
        "PROMQL_5XX_RATE": 'err5{service="{service}"}', "PROMQL_4XX_RATE": 'err4{service="{service}"}',
        "PROMQL_P90_LATENCY": 'p90{service="{service}"}', "PROMQL_CPU": 'cpu{service="{service}"}',
        "DEPLOY_COMMAND": "deploy {service}",
    })
