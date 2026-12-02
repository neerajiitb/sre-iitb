"""Safety rule: the agent never writes to any source. Enforced in code and checked here."""

import json
import re
from pathlib import Path

import respx

from agent.connectors import ReadOnlyHTTP
from agent.investigator import investigate

AGENT = Path(__file__).parent.parent / "agent"


def test_readonly_http_has_no_write_methods():
    for name in ("post", "put", "patch", "delete", "request", "send"):
        assert not hasattr(ReadOnlyHTTP, name)


def test_no_write_http_calls_in_agent_code():
    src = "\n".join(p.read_text() for p in AGENT.glob("*.py"))
    calls = re.findall(r"(@?\w+)\.(post|put|patch|delete)\(", src)
    assert [c for c in calls if c[0] != "@app"] == [], "agent code must not issue write HTTP calls (only receives the /alert webhook)"
    assert "subprocess" not in src and "os.system" not in src, "agent must not run commands"


@respx.mock
def test_full_investigation_issues_only_get(cfg, tmp_path, monkeypatch):
    """Run the real connectors against a mocked network and inspect every request."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("time.sleep", lambda s: None)
    respx.route(host="prom.test").respond(json={"data": {"result": [{"values": [[1, "0"], [2, "0"]]}]}})
    respx.route(host="loki.test").respond(json={"data": {"result": [{"values": [["1000000000", json.dumps({"level": "ERROR", "msg": "boom"})]]}]}})
    respx.route(host="jaeger.test").respond(json={"data": [], "result": {"resourceSpans": []}})
    respx.route(host="gh.test", path__regex=r".*/actions/runs").respond(json={"workflow_runs": []})
    respx.route(host="gh.test").respond(json=[])
    st = investigate("HTTP5xxHigh", "payment", 1_800_000_000, cfg)
    assert Path(st["report_path"]).exists()
    assert respx.calls.call_count > 0
    assert {c.request.method for c in respx.calls} == {"GET"}
