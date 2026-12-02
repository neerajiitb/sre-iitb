"""The investigation pipeline (LangGraph) and all of its decisions, in plain code.

validate -> service_map -> collect_telemetry -> correlate -> changes -> knowledge
         -> (weak evidence and not yet re-planned? -> widen_window -> service_map)
         -> report

Why code and not the LLM decides: onset detection, "who broke first" ranking
and change scoring must be reproducible and testable. The LLM is called once,
in report.py, only to explain the evidence these functions produce.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import statistics
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, StateGraph
from rank_bm25 import BM25Okapi

from agent import report
from agent.connectors import Budget, Settings, SourceError, build_sources

log = logging.getLogger("agent")
ALERT_METRIC = {"HTTP5xxHigh": "5xx_rate", "HTTP4xxHigh": "4xx_rate", "LatencyP90High": "p90_latency", "CPUHigh": "cpu"}
METRIC_TEMPLATES = {"5xx_rate": "PROMQL_5XX_RATE", "4xx_rate": "PROMQL_4XX_RATE", "p90_latency": "PROMQL_P90_LATENCY", "cpu": "PROMQL_CPU"}
MIN_DELTA = {"5xx_rate": 0.02, "4xx_rate": 0.02, "p90_latency": 0.1, "cpu": 0.1}  # ignore tiny wiggles
SERVICE_RE = re.compile(r"^[a-z0-9-]+$")
STOPWORDS = {"import", "return", "false", "true", "self", "from", "class", "none", "config", "demo", "services", "main"}


class State(TypedDict, total=False):
    incident_id: str
    alert: dict           # {alertname, service, time}
    window: list          # [start, end] epoch seconds
    replanned: bool
    service_map: dict     # {nodes: [...], edges: [{parent, child, calls, errors}]}
    spans: list
    metrics: dict         # {service: {metric: [[ts, value], ...]}}
    logs: dict            # {service: [[ts, line], ...]}
    evidence: list        # [{id, kind, service, time, summary, ...}]
    suspects: list
    changes: list
    kb_hits: list
    notes: list
    timings: dict
    report_path: str
    llm_note: str
    guard_flags: list
    confidence: str
    tool_calls: int


@dataclass
class Context:
    """Things nodes need that are not serialisable state (clients, budget, settings)."""
    cfg: Settings
    sources: dict
    budget: Budget
    down: set = field(default_factory=set)  # sources that failed during this run


# --------------------------------------------------------------------------- pure helpers (unit-tested)
def validate_alert(alertname: str, service: str) -> None:
    if alertname not in ALERT_METRIC:
        raise ValueError(f"unknown alert type {alertname!r}; expected one of {sorted(ALERT_METRIC)}")
    if not SERVICE_RE.match(service or ""):
        raise ValueError(f"invalid service name {service!r}")


def detect_onset(series: list, window_start: float, kind: str) -> dict | None:
    """First point in the window above baseline mean + 3 sigma, held for 2 points.

    Baseline = the 60 min before the window; if there is too little history
    (fresh demo stack) the first quarter of the window is used instead.
    """
    baseline = [v for t, v in series if t < window_start]
    inside = [(t, v) for t, v in series if t >= window_start]
    if len(baseline) < 4:
        cut = max(4, len(inside) // 4)
        baseline, inside = [v for _, v in inside[:cut]], inside[cut:]
    if len(baseline) < 2 or not inside:
        return None
    mean, sigma = statistics.fmean(baseline), statistics.pstdev(baseline)
    threshold = mean + max(3 * sigma, MIN_DELTA.get(kind, 0.0))
    for i, (t, v) in enumerate(inside):
        held = i + 1 == len(inside) or inside[i + 1][1] > threshold
        if v > threshold and held:
            return {"time": t, "value": round(v, 4), "baseline": round(mean, 4), "threshold": round(threshold, 4)}
    return None


def log_signature(message: str) -> str:
    """Normalise IDs/numbers so identical errors group together."""
    s = re.sub(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", "<uuid>", message, flags=re.I)
    s = re.sub(r"\b[0-9a-f]{12,}\b", "<id>", s, flags=re.I)
    s = re.sub(r"\d+(\.\d+)?", "<n>", s)
    return s[:200]


def group_logs(service: str, lines: list) -> list[dict]:
    groups: dict[str, dict] = {}
    for ts, raw in lines:
        try:
            rec = json.loads(raw)
            msg, level = str(rec.get("msg", raw)), str(rec.get("level", ""))
        except (ValueError, AttributeError):
            msg, level = raw, ""
        sig = log_signature(msg)
        g = groups.setdefault(sig, {"service": service, "signature": sig, "level": level, "count": 0,
                                    "first_seen": ts, "sample": report.redact(msg)[:240]})
        g["count"] += 1
        g["first_seen"] = min(g["first_seen"], ts)
    return sorted(groups.values(), key=lambda g: (-g["count"], g["first_seen"]))


def is_bad_span(span: dict, alertname: str) -> bool:
    status = span.get("http_status") or 0
    if alertname == "HTTP4xxHigh":
        return 400 <= status < 500
    if alertname == "LatencyP90High":
        return span["duration_ms"] >= 500
    return bool(span["error"])


def server_spans(spans: list) -> list:
    """Spans that represent a service handling a request (OTel kind SERVER=2)."""
    return [s for s in spans if s["kind"] in ("2", "SPAN_KIND_SERVER")]


def build_edges(spans: list) -> list[dict]:
    """Derive caller->callee edges from parent/child spans that cross services."""
    by_id = {s["span_id"]: s for s in spans}
    edges: dict[tuple, dict] = {}
    for s in server_spans(spans):
        parent = by_id.get(s["parent_id"])
        if parent and parent["service"] != s["service"]:
            e = edges.setdefault((parent["service"], s["service"]), {"parent": parent["service"], "child": s["service"], "calls": 0, "errors": 0})
            e["calls"] += 1
            e["errors"] += int(bool(s["error"]))
    return list(edges.values())


def neighbourhood(service: str, edges: list, depth: int) -> list:
    """Services within `depth` hops upstream and downstream of the alerting one."""
    nodes, frontier = {service}, {service}
    for _ in range(depth):
        nxt = {e["child"] for e in edges if e["parent"] in frontier} | {e["parent"] for e in edges if e["child"] in frontier}
        frontier = nxt - nodes
        nodes |= nxt
    return sorted(nodes)


def follow_failures(nodes: list, edges: list) -> list:
    """Also include downstream services reached by *failing* calls, however deep.

    An alert on the front door should still see the broken service 2+ hops down.
    """
    nodes, grew = set(nodes), True
    while grew:
        extra = {e["child"] for e in edges if e["parent"] in nodes and e["errors"] > 0} - nodes
        nodes |= extra
        grew = bool(extra)
    return sorted(nodes)


def origin_share(spans: list, service: str, alertname: str) -> tuple[float, int]:
    """Share of the service's bad spans NOT explained by a bad child in another service.

    1.0 = it fails on its own (origin); 0.0 = every failure comes from downstream
    (propagation). Returns (share, number of bad spans).
    """
    servers = server_spans(spans)
    bad = [s for s in servers if s["service"] == service and is_bad_span(s, alertname)]
    if not bad:
        return 0.0, 0
    by_id = {s["span_id"]: s for s in spans}
    trace_bad_children: dict[str, list] = {}
    for s in servers:
        if is_bad_span(s, alertname):
            trace_bad_children.setdefault(s["trace_id"], []).append(s)

    def has_bad_downstream(span: dict) -> bool:
        for child in trace_bad_children.get(span["trace_id"], []):
            p, hops = by_id.get(child["parent_id"]), 0
            while p and hops < 20:  # walk up to see if `span` is an ancestor
                if p["span_id"] == span["span_id"] and child["service"] != service:
                    return True
                p, hops = by_id.get(p["parent_id"]), hops + 1
        return False

    propagated = sum(1 for s in bad if has_bad_downstream(s))
    return round(1 - propagated / len(bad), 2), len(bad)


def rank_suspects(services: list, onsets: dict, spans: list, alertname: str) -> list[dict]:
    """Who broke first: 0.5 * onset earliness + 0.4 * origin share + 0.1 * has anomaly."""
    known = [o["time"] for o in onsets.values() if o]
    first = min(known) if known else None
    ranked = []
    for svc in services:
        onset = onsets.get(svc)
        early = max(0.0, 1 - (onset["time"] - first) / 300) if onset and first is not None else 0.0
        share, n_bad = origin_share(spans, svc, alertname)
        if alertname == "CPUHigh":
            share = 1.0 if onset else 0.0  # traces say little about CPU; trust the metric
        score = round(0.5 * early + 0.4 * share + 0.1 * bool(onset), 3)
        if onset or n_bad:
            ranked.append({"service": svc, "score": score, "onset": onset["time"] if onset else None,
                           "origin_share": share, "bad_spans": n_bad})
    return sorted(ranked, key=lambda r: -r["score"])


def p90(values: list[float]) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(len(ordered) * 0.9))]


def tokens(text: str) -> set[str]:
    words = re.split(r"[^a-z0-9]+", text.lower().replace("_", " "))
    return {w for w in words if len(w) >= 4 and w not in STOPWORDS and not w.isdigit()}


def score_change(change: dict, onset: float, suspects: list, evidence_text: str) -> tuple[float, list[str]]:
    """Additive, explainable score. Each reason is shown in the report."""
    score, why = 0.0, []
    if change["deploy_time"] <= onset:
        score += 2
        why.append("deployed before onset")
        gap_min = (onset - change["deploy_time"]) / 60
        if gap_min <= 120:  # the closer to the onset, the more suspicious
            score += 2 if gap_min <= 30 else 1
            why.append(f"{gap_min:.0f} min before onset")
    names = [s["service"] for s in suspects]
    hit = [s for s in change["services"] if s in names]
    if hit:
        top = names and hit[0] == names[0]
        score += 2 if top else 1
        why.append(f"touches {'top ' if top else ''}suspect {hit[0]}")
    diff_text = " ".join([f["filename"] + " " + f["patch"] for f in change.get("files", [])])
    text = evidence_text.lower()
    matched = sorted(t for t in tokens(diff_text) if t[:max(4, len(t) - 2)] in text)
    if matched:
        score += min(2, len(matched))
        why.append("diff matches evidence: " + ", ".join(matched[:4]))
    if change.get("ci") in ("failure", "timed_out"):
        score += 1
        why.append(f"CI run {change['ci']}")
    return score, why


def rrf(rankings: list[list[str]], k: int = 60) -> list[str]:
    """Reciprocal Rank Fusion: sum 1/(k+rank) over every ranking a doc appears in."""
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, doc_id in enumerate(ranking):
            scores[doc_id] = scores.get(doc_id, 0) + 1 / (k + rank + 1)
    return sorted(scores, key=lambda d: -scores[d])


def search_kb(docs: list, query: str, services: list, alertname: str, top: int = 3) -> list[dict]:
    """BM25 over the text, fused with a metadata filter (service / alert type)."""
    if not docs:
        return []
    corpus = [list(tokens(json.dumps(d["meta"]) + " " + d["body"])) or ["empty"] for d in docs]
    bm25 = BM25Okapi(corpus).get_scores(list(tokens(query)))
    text_rank = [docs[i]["id"] for i in sorted(range(len(docs)), key=lambda i: -bm25[i]) if bm25[i] > 0]
    meta_rank = [docs[i]["id"] for i in sorted(range(len(docs)), key=lambda i: -bm25[i])
                 if docs[i]["meta"].get("service") in services or docs[i]["meta"].get("alert") == alertname]
    by_id = {d["id"]: d for d in docs}
    return [by_id[i] for i in rrf([text_rank, meta_rank])[:top]]


# --------------------------------------------------------------------------- graph nodes
def build_graph(ctx: Context, checkpointer: Any = None):
    cfg = ctx.cfg

    def timed(name: str, fn):
        def run(state: State) -> dict:
            t0 = time.perf_counter()
            out = fn(state)
            secs = round(time.perf_counter() - t0, 2)
            log.info("node %-17s %5.2fs", name, secs)
            out["timings"] = {**state.get("timings", {}), name: secs}
            out["tool_calls"] = ctx.budget.used
            return out
        return run

    def call(state: State, source: str, fn, default):
        """Run one source call; a failure becomes a note, never a crash.

        Circuit breaker: after one failure the source is skipped for the rest of
        this investigation, so a dead source cannot eat the tool-call budget.
        """
        if ctx.sources.get(source) is None:
            return default, [f"{source} unavailable (not configured)"]
        if source in ctx.down:
            return default, []
        try:
            return fn(ctx.sources[source]), []
        except SourceError as exc:
            ctx.down.add(source)
            return default, [f"{source} unavailable: {exc}"]

    def validate(state: State) -> dict:
        a = state["alert"]
        validate_alert(a["alertname"], a["service"])
        end = a["time"]
        return {"window": [end - cfg.get_int("LOOKBACK_MINUTES", 30) * 60, end], "notes": [], "replanned": False}

    def service_map(state: State) -> dict:
        svc, (start, end) = state["alert"]["service"], state["window"]
        notes = list(state.get("notes", []))
        deps, n1 = call(state, "traces", lambda t: t.dependencies(start, end), [])
        spans, n2 = call(state, "traces", lambda t: t.spans(svc, start, end, 100), [])
        derived = build_edges(spans)
        edges = derived if not deps else [
            {**d, "errors": next((e["errors"] for e in derived if (e["parent"], e["child"]) == (d["parent"], d["child"])), 0)}
            for d in deps]
        nodes = follow_failures(neighbourhood(svc, edges, cfg.get_int("SERVICE_MAP_DEPTH", 1)), edges)
        edges = [e for e in edges if e["parent"] in nodes and e["child"] in nodes]
        source = "dependency API" if deps else "derived from spans"
        return {"service_map": {"nodes": nodes, "edges": edges, "source": source}, "spans": spans, "notes": notes + n1 + n2}

    def collect_telemetry(state: State) -> dict:
        start, end = state["window"]
        notes, metrics, logs = list(state["notes"]), {}, {}
        for svc in state["service_map"]["nodes"]:
            metrics[svc] = {}
            for kind, key in METRIC_TEMPLATES.items():
                promql = cfg.get_str(key).replace("{service}", svc)
                series, n = call(state, "metrics", lambda m: m.query_range(promql, start - 3600, end, 15), [])
                metrics[svc][kind], notes = series, notes + n
            logs[svc], n = call(state, "logs", lambda lg: lg.query(svc, start, end), [])
            notes += n
        return {"metrics": metrics, "logs": logs, "notes": sorted(set(notes))}

    def correlate(state: State) -> dict:
        alertname, (start, _) = state["alert"]["alertname"], state["window"]
        main_metric, evidence, onsets = ALERT_METRIC[alertname], [], {}
        for svc, series_by_kind in state["metrics"].items():
            for kind, series in series_by_kind.items():
                onset = detect_onset(series, start, kind)
                if kind == main_metric:
                    onsets[svc] = onset
                if onset:
                    evidence.append({"id": f"M{len(evidence) + 1}", "kind": "metric", "service": svc, "time": onset["time"],
                                     "summary": f"{svc} {kind} rose to {onset['value']} (baseline {onset['baseline']}, threshold {onset['threshold']})"})
        n_l = 0
        for svc, lines in state["logs"].items():
            for g in group_logs(svc, lines)[:4]:
                n_l += 1
                evidence.append({"id": f"L{n_l}", "kind": "log", "service": svc, "time": g["first_seen"], "count": g["count"],
                                 "summary": f"{svc} {g['level']} x{g['count']}: {g['sample']}",
                                 "injection_suspected": report.looks_like_injection(g["sample"])})
        groups: dict[tuple, list] = {}
        for s in server_spans(state["spans"]):
            groups.setdefault((s["service"], s["operation"]), []).append(s)
        ranked_groups = sorted(groups.items(), key=lambda kv: (-sum(is_bad_span(s, alertname) for s in kv[1]), -max(s["duration_ms"] for s in kv[1])))
        for i, ((svc, op), spans) in enumerate(ranked_groups[:6], start=1):
            bad = [s for s in spans if is_bad_span(s, alertname)]
            msg = next((s["message"] for s in bad if s["message"]), "")
            evidence.append({"id": f"T{i}", "kind": "trace", "service": svc, "time": min(s["start"] for s in spans),
                             "summary": f"{svc} '{op}': {len(bad)}/{len(spans)} bad, p90 {p90([s['duration_ms'] for s in spans])} ms"
                                        + (f", error: {report.redact(msg)[:120]}" if msg else "")})
        suspects = rank_suspects(state["service_map"]["nodes"], onsets, state["spans"], alertname)
        return {"evidence": evidence, "suspects": suspects}

    def changes(state: State) -> dict:
        start, end = state["window"]
        onset = min([s["onset"] for s in state["suspects"] if s["onset"]] or [state["alert"]["time"]])
        since = onset - cfg.get_int("CHANGE_LOOKBACK_HOURS", 24) * 3600
        notes, by_sha, runs = list(state["notes"]), {}, {}
        repo_map = parse_repo_map(cfg.get_str("SERVICE_REPO_MAP"))
        for repo in sorted({r for r, _ in repo_map.values()}):
            found, n = call(state, "scm", lambda c: c.workflow_runs(repo, since, end), [])
            notes += n
            for run in found:
                runs.setdefault(run["sha"], run)
        for svc in state["service_map"]["nodes"]:
            if svc not in repo_map:
                continue
            repo, path = repo_map[svc]
            commits, n = call(state, "scm", lambda c: c.commits(repo, path, since, end), [])
            notes += n
            for c in commits:
                run = runs.get(c["sha"])
                ch = by_sha.setdefault(c["sha"], {**c, "repo": repo, "services": [], "ci": run["conclusion"] if run else "no run",
                                                 "ci_url": run["url"] if run else "",
                                                 "deploy_time": run["time"] if run and run["conclusion"] == "success" else c["time"]})
                ch["services"].append(svc)
        evidence_text = " ".join(e["summary"] for e in state["evidence"] if e["kind"] in ("log", "trace"))
        for svc in state["service_map"]["nodes"]:  # service names are in every path; they prove nothing
            evidence_text = evidence_text.replace(svc, "")
        ranked = sorted(by_sha.values(), key=lambda c: -score_change(c, onset, state["suspects"], "")[0])
        for ch in ranked[:3]:  # diffs only for the top 3 - keeps API calls and prompt small
            files, n = call(state, "scm", lambda c: c.commit_files(ch["repo"], ch["sha"]), [])
            ch["files"], notes = truncate_diff(files, cfg.get_int("MAX_DIFF_LINES", 300)), notes + n
        for ch in ranked:
            ch["score"], ch["reasons"] = score_change(ch, onset, state["suspects"], evidence_text)
        ranked = sorted(ranked, key=lambda c: (-c["score"], -c["time"]))
        evidence = list(state["evidence"])
        for i, ch in enumerate(ranked[:5], start=1):
            ch["id"] = f"C{i}"
            evidence.append({"id": ch["id"], "kind": "change", "service": ",".join(ch["services"]), "time": ch["deploy_time"],
                             "summary": f"commit {ch['sha'][:7]} \"{report.redact(ch['message'])}\" by {ch['author']} (score {ch['score']}: {'; '.join(ch['reasons'])}; CI {ch['ci']})"})
        return {"changes": ranked[:5], "evidence": evidence, "notes": sorted(set(notes))}

    def knowledge(state: State) -> dict:
        a = state["alert"]
        query = " ".join([a["alertname"], a["service"]] + [s["service"] for s in state["suspects"][:2]]
                         + [e["summary"] for e in state["evidence"] if e["kind"] in ("log", "change")][:6])
        docs, notes = call(state, "kb", lambda kb: kb.documents(), [])
        hits = search_kb(docs, query, state["service_map"]["nodes"], a["alertname"])
        evidence = list(state["evidence"])
        for i, d in enumerate(hits, start=1):
            evidence.append({"id": f"K{i}", "kind": "kb", "service": d["meta"].get("service", ""), "time": None, "doc": d["id"],
                             "summary": f"{d['id']}: {d['meta'].get('symptom', '')} -> {d['meta'].get('root_cause', '')} (fix: {d['meta'].get('fix', '')})"})
        return {"kb_hits": [{"id": d["id"], **d["meta"]} for d in hits], "evidence": evidence, "notes": state["notes"] + notes}

    def widen_window(state: State) -> dict:
        start, end = state["window"]
        log.info("weak evidence - re-planning once with a 2x window")
        return {"window": [end - 2 * (end - start), end], "replanned": True,
                "notes": state["notes"] + ["re-planned: no onset/suspect found, window widened x2"]}

    def write_report(state: State) -> dict:
        return report.write(state, cfg)

    def is_weak(state: State) -> str:
        weak = not state["suspects"] or not any(s["onset"] for s in state["suspects"])
        return "widen_window" if weak and not state.get("replanned") else "report"

    g = StateGraph(State)
    for name, fn in [("validate", validate), ("service_map", service_map), ("collect_telemetry", collect_telemetry),
                     ("correlate", correlate), ("changes", changes), ("knowledge", knowledge),
                     ("widen_window", widen_window), ("report", write_report)]:
        g.add_node(name, timed(name, fn))
    g.set_entry_point("validate")
    for a, b in [("validate", "service_map"), ("service_map", "collect_telemetry"), ("collect_telemetry", "correlate"),
                 ("correlate", "changes"), ("changes", "knowledge"), ("widen_window", "service_map"), ("report", END)]:
        g.add_edge(a, b)
    g.add_conditional_edges("knowledge", is_weak, {"widen_window": "widen_window", "report": "report"})
    return g.compile(checkpointer=checkpointer)


def parse_repo_map(text: str) -> dict[str, tuple[str, str]]:
    """'payment=owner/repo:path,...' -> {'payment': ('owner/repo', 'path')}"""
    out = {}
    for item in filter(None, (p.strip() for p in text.split(","))):
        svc, _, rest = item.partition("=")
        repo, _, path = rest.partition(":")
        out[svc.strip()] = (repo.strip(), path.strip())
    return out


def truncate_diff(files: list, max_lines: int) -> list:
    out, budget = [], max_lines
    for f in files:
        lines = f["patch"].splitlines()[:max(budget, 0)]
        budget -= len(lines)
        out.append({"filename": f["filename"], "patch": "\n".join(lines)})
    return out


def investigate(alertname: str, service: str, alert_time: float | None = None, cfg: Settings | None = None,
                sources: dict | None = None, thread_id: str | None = None) -> State:
    """Run one investigation end to end and return the final state."""
    cfg = cfg or Settings.load()
    budget = Budget(cfg.get_int("MAX_TOOL_CALLS", 60))
    ctx = Context(cfg, sources if sources is not None else build_sources(cfg, budget), budget)
    for src in ctx.sources.values():  # share one budget across all sources
        if src is not None and hasattr(src, "http"):
            src.http.budget = budget
    alert_time = alert_time or time.time()
    incident_id = thread_id or f"INC-{time.strftime('%Y%m%d-%H%M', time.gmtime(alert_time))}-{service}"
    Path(".state").mkdir(exist_ok=True)
    with sqlite3.connect(".state/checkpoints.db", check_same_thread=False) as conn:
        graph = build_graph(ctx, SqliteSaver(conn))
        init: State = {"incident_id": incident_id, "alert": {"alertname": alertname, "service": service, "time": alert_time}}
        return graph.invoke(init, {"configurable": {"thread_id": incident_id}})


def resume(thread_id: str, cfg: Settings | None = None) -> State:
    """Continue an interrupted investigation from its last checkpoint."""
    cfg = cfg or Settings.load()
    budget = Budget(cfg.get_int("MAX_TOOL_CALLS", 60))
    with sqlite3.connect(".state/checkpoints.db", check_same_thread=False) as conn:
        graph = build_graph(Context(cfg, build_sources(cfg, budget), budget), SqliteSaver(conn))
        return graph.invoke(None, {"configurable": {"thread_id": thread_id}})
