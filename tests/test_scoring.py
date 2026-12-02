"""The decisions code makes: onset, who-broke-first, change scoring, retrieval."""

from agent.investigator import build_edges, detect_onset, follow_failures, log_signature, neighbourhood, rank_suspects, rrf, score_change, search_kb


def series(values, start=0, step=15):
    return [(start + i * step, v) for i, v in enumerate(values)]


def test_onset_after_baseline():
    s = series([0.0] * 10 + [0.0, 0.3, 0.4, 0.5])
    onset = detect_onset(s, window_start=150, kind="5xx_rate")
    assert onset["time"] == 165 and onset["value"] == 0.3


def test_no_onset_for_single_spike():
    s = series([0.0] * 10 + [0.0, 0.5, 0.0, 0.0])
    assert detect_onset(s, window_start=150, kind="5xx_rate") is None


def test_no_onset_for_tiny_wiggle():
    assert detect_onset(series([0.0] * 10 + [0.01, 0.01, 0.01]), 150, "5xx_rate") is None


def span(sid, parent, svc, error=False, status=200, trace="t1", ms=10.0):
    return {"trace_id": trace, "span_id": sid, "parent_id": parent, "service": svc, "operation": "op", "kind": "2",
            "start": 0, "duration_ms": ms, "http_status": status, "error": error, "message": ""}


def propagation_spans():
    # frontend -> checkout -> payment, payment fails, others fail because of it
    return [span("f", "", "frontend", True, 502), span("cc", "f", "checkout", True, 502), span("p", "cc", "payment", True, 500)]


def test_edges_and_neighbourhood():
    edges = build_edges(propagation_spans())
    assert {(e["parent"], e["child"], e["errors"]) for e in edges} == {("frontend", "checkout", 1), ("checkout", "payment", 1)}
    assert neighbourhood("payment", edges, 1) == ["checkout", "payment"]
    assert neighbourhood("payment", edges, 2) == ["checkout", "frontend", "payment"]


def test_downstream_failing_first_is_origin_not_caller():
    onsets = {s: {"time": 100} for s in ("frontend", "checkout", "payment")}  # same scrape step
    ranked = rank_suspects(["frontend", "checkout", "payment"], onsets, propagation_spans(), "HTTP5xxHigh")
    assert ranked[0]["service"] == "payment"
    assert ranked[0]["origin_share"] == 1.0 and ranked[1]["origin_share"] == 0.0


def test_earlier_onset_wins():
    onsets = {"a": {"time": 100}, "b": {"time": 400}}
    assert rank_suspects(["a", "b"], onsets, [], "CPUHigh")[0]["service"] == "a"


def test_change_scoring_prefers_recent_matching_suspect_change():
    suspects = [{"service": "payment"}]
    culprit = {"deploy_time": 900, "services": ["payment"], "ci": "success",
               "files": [{"filename": "svc/payment/config.py", "patch": "-PAYMENT_TIMEOUT_S = 2.0\n+PAYMENT_TIMEOUT_S = 0.1"}]}
    old = {"deploy_time": 0, "services": ["checkout"], "ci": "success", "files": []}
    after = {"deploy_time": 2000, "services": ["payment"], "ci": "success", "files": []}
    text = "payment ERROR GatewayTimeout: card gateway did not respond within <n>s"
    s1, why = score_change(culprit, 1000, suspects, text)
    assert s1 > score_change(old, 1000, suspects, text)[0]
    assert s1 > score_change(after, 1000, suspects, text)[0]
    assert any("timeout" in w for w in why)


def test_log_signature_normalises_ids():
    a = log_signature("order 3f2b9c1e-1111-2222-3333-444455556666 failed after 12.5s")
    b = log_signature("order 9e2b9c1e-aaaa-bbbb-cccc-444455556666 failed after 3s")
    assert a == b == "order <uuid> failed after <n>s"


def test_rrf_fuses_rankings():
    assert rrf([["a", "b", "c"], ["b", "c"]])[0] == "b"


def test_kb_search_uses_metadata_and_text():
    docs = [{"id": "pay", "meta": {"service": "payment", "alert": "HTTP5xxHigh", "root_cause": "gateway timeout"}, "body": "GatewayTimeout"},
            {"id": "inv", "meta": {"service": "inventory", "alert": "LatencyP90High", "root_cause": "n+1"}, "body": "slow stock"},
            {"id": "cpu", "meta": {"service": "any", "alert": "CPUHigh"}, "body": "hash"}]
    hits = search_kb(docs, "HTTP5xxHigh payment gateway timeout", ["payment", "checkout"], "HTTP5xxHigh")
    assert hits[0]["id"] == "pay" and "cpu" not in [h["id"] for h in hits]


def test_follow_failures_reaches_deep_origin():
    edges = build_edges(propagation_spans())
    assert follow_failures(neighbourhood("frontend", edges, 1), edges) == ["checkout", "frontend", "payment"]
