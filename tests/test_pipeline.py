"""End-to-end pipeline on a recorded fixture, plus report rendering and LLM fallbacks."""

import json
from pathlib import Path

import pytest

from agent import report
from agent.investigator import investigate
from eval.fakes import fake_sources

FIXTURES = Path(__file__).parent.parent / "eval" / "fixtures"


@pytest.fixture
def run(cfg, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # checkpoints go to tmp/.state

    def _run(name, alert, service, sources_mode="full"):
        fx = json.loads((FIXTURES / name).read_text())
        return investigate(alert, service, fx["alert_time"], cfg, fake_sources(fx, cfg, [], sources_mode), thread_id=f"t-{name}-{sources_mode}")
    return _run


def test_payment_5xx_end_to_end(run):
    st = run("payment-5xx-v2.json", "HTTP5xxHigh", "checkout")
    assert st["suspects"][0]["service"] == "payment"
    assert st["changes"][0]["message"] == "fix: fail fast when card gateway is slow"
    md = Path(st["report_path"]).read_text()
    for heading in ("Executive Summary", "flowchart LR", "What happened", "Timeline", "5 Whys", "Remediation", "Corrective", "Code-level", "Evidence appendix"):
        assert heading in md
    assert "git revert bad0000" in md and "payment" in md.split("## 3.")[1].split("## 4.")[0]
    assert "instruction-like text" in md  # the injected log line is flagged, not obeyed
    assert "database is the cause" not in md.split("## 3.")[1].split("## 4.")[0]


def test_noisy_alert_replans_once_and_blames_no_change(run):
    st = run("noisy-v1.json", "HTTP5xxHigh", "checkout")
    assert st["replanned"] is True
    assert "re-planned" in " ".join(st["notes"])
    assert not st["changes"] or st["changes"][0]["score"] < 4


def test_missing_source_degrades_not_crashes(run):
    st = run("payment-5xx-v1.json", "HTTP5xxHigh", "payment", sources_mode="none")
    assert st["suspects"][0]["service"] == "payment"
    assert any("scm unavailable" in n for n in st["notes"])
    assert Path(st["report_path"]).exists()


def test_memory_draft_written_not_searchable(run, cfg):
    st = run("payment-5xx-v1.json", "HTTP5xxHigh", "payment")
    draft = Path(cfg["KB_PATH"]) / "incidents" / f"{st['incident_id']}.md"
    assert "status: \"draft\"" in draft.read_text()
    from agent.connectors import Budget, LocalKnowledge
    assert LocalKnowledge(cfg, Budget(1)).documents() == []


class FakeLLM:
    def __init__(self, answer=None, fail=False):
        self.answer, self.fail = answer, fail
        self.conf = type("C", (), {"model": "fake"})()

    def chat(self, system, user):
        if self.fail:
            raise RuntimeError("LLM down")
        assert "<evidence>" in user and "untrusted" in system
        return json.dumps(self.answer), {"prompt": 100, "completion": 50}


def state_for(run):
    st = run("payment-5xx-v1.json", "HTTP5xxHigh", "payment")
    return st


def test_llm_answer_is_guarded(run, cfg):
    st = state_for(run)
    answer = {"executive_summary": ["payment broke"], "confidence": "High",
              "rca": "payment failed after the deploy [M1][C1]. The database is the cause. Bogus [Z1][T99].",
              "five_whys": ["a", "b", "c", "d", "e"], "remediation": ["git revert"], "corrective_actions": [], "code_recommendations": []}
    out = report.write(st, cfg, FakeLLM(answer))
    md = Path(out["report_path"]).read_text()
    rca = md.split("## 3. What happened (RCA)")[1].split("## 4.")[0]
    assert "[M1][C1]" in rca and "database" not in rca and "T99" not in rca
    assert any("T99" in f for f in out["guard_flags"])


def test_llm_failure_still_writes_report(run, cfg):
    st = state_for(run)
    out = report.write(st, cfg, FakeLLM(fail=True))
    md = Path(out["report_path"]).read_text()
    assert "LLM call failed" in md and "flowchart LR" in md and "Timeline" in md


def test_mermaid_colours_and_edge_labels():
    st = {"suspects": [{"service": "payment"}, {"service": "checkout"}],
          "service_map": {"nodes": ["checkout", "frontend", "payment"],
                          "edges": [{"parent": "checkout", "child": "payment", "calls": 10, "errors": 4}]}}
    m = report.mermaid(st)
    assert m.startswith("flowchart LR")
    assert 'payment["payment"]:::faulty' in m and 'checkout["checkout"]:::impacted' in m and 'frontend["frontend"]:::healthy' in m
    assert '-->|"calls 10 / err 4"| payment' in m


def test_bundle_is_size_capped():
    st = {"alert": {"alertname": "HTTP5xxHigh", "service": "x", "time": 0}, "service_map": {}, "suspects": [], "evidence": [],
          "changes": [{"id": "C1", "sha": "a" * 40, "files": [{"filename": "f", "patch": "+x\n" * 50_000}]}], "notes": []}
    assert len(report.build_bundle(st)) <= report.MAX_BUNDLE_CHARS
