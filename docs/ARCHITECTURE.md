# Architecture

```mermaid
flowchart LR
  AM[Alertmanager] -- "POST /alert" --> APP
  CLI[CLI] --> APP
  subgraph agent["agent/ (read-only)"]
    APP["app.py<br/>webhook, dedup, worker, /metrics"] --> G
    subgraph G["investigator.py — LangGraph"]
      V[validate] --> SM[service_map] --> TEL[collect_telemetry] --> COR[correlate] --> CH[changes] --> KN[knowledge]
      KN -- "weak evidence (once)" --> W[widen_window] --> SM
      KN --> R[report]
    end
    R --> REP["report.py<br/>bundle → LLM ×1 → guardrails → markdown"]
    G -. uses .-> CON["connectors.py<br/>GET-only clients"]
  end
  CON -. GET .-> P[(Prometheus)] & L[(Loki)] & J[(Jaeger)] & GH[(GitHub commits + Actions)] & KB[(knowledge_base/)]
  REP --> OUT[(reports/INC-*.md)]
  REP --> MEM[(knowledge_base/incidents/*.md<br/>status: draft)]
  REP -. one chat call .-> LLM[(LLM)]
```

## The four files

| file | responsibility | why it is separate |
|---|---|---|
| `connectors.py` | one small base class per source + open-source implementation; `ReadOnlyHTTP` (GET only, timeout, 2 retries, budget, cache); LLM provider auto-detect; self-check | swapping Prometheus for Datadog touches only this file and `properties.env` |
| `investigator.py` | LangGraph state machine and every *decision*: onset (mean + 3σ), service map, who-broke-first ranking, change scoring, BM25 + RRF retrieval, re-plan | decisions are plain functions → unit-tested and reproducible |
| `report.py` | evidence bundle, prompt, single LLM call, citation + secret guardrails, Mermaid diagram, markdown, draft memory | everything the reader sees; works with no LLM |
| `app.py` | FastAPI `/alert` `/health` `/metrics`, CLI, de-duplication, background worker, startup self-check | the only entry point |

## Why one pipeline, not many agents

The "specialists" (metrics, logs, traces, changes, knowledge) are **nodes** in one graph, not
autonomous agents that talk to each other. For RCA on a known set of signals the steps are always the same and
always in the same order, so a fixed graph is:

* **predictable**: the same alert and evidence always give the same ranking, which you can test;
* **cheap**: ~30 read-only API calls and **one** LLM call per incident, enforced by `MAX_TOOL_CALLS`;
* **explainable**: every node is a short function you can read in a viva;
* **safe**: no LLM decides which tool to call, so a prompt-injected log line cannot make the agent call anything.

The single conditional edge (`knowledge → widen_window → service_map`, at most once) covers the one
case where a fixed plan is not enough: the anomaly started before the look-back window.

## Code decides, the LLM explains

| decision | made by | how |
|---|---|---|
| anomaly onset | code | first point > baseline mean + max(3σ, floor), held 2 points; baseline = 60 min before window |
| suspect ranking | code | `0.5·earliness + 0.4·origin_share + 0.1·has_anomaly`; origin_share = share of a service's bad spans **without** a bad child in another service (propagation ≠ origin) |
| change scoring | code | +2 deployed before onset, +2/+1 within 30/120 min, +2/+1 touches top/other suspect, +1..2 diff tokens match log/span evidence, +1 CI failed |
| similar incidents | code | BM25 over text, fused with a service/alert metadata filter using Reciprocal Rank Fusion |
| narrative, 5 whys, remediation wording | LLM | one call over a ≤40k-char JSON bundle; output guarded (citations, secrets) |
| diagram, timeline, tables | code | from state, so they are correct even if the LLM is wrong or down |

## State, checkpoints, budget

* `State` is a `TypedDict`; it holds only JSON-like data, so LangGraph's `SqliteSaver` checkpoints it to
  `.state/checkpoints.db` after every node. `python -m agent.app --resume <incident-id>` continues an interrupted run.
* Sources live in a `Context` object (not in state): clients, the shared `Budget`, and a circuit breaker
  (`down` set) so a dead source is called once, not 20 times.
* Each node's duration is logged and stored in `state["timings"]`; it appears in the report footer.

## Agent observability

`/metrics` exposes `investigations_total{outcome}`, `investigation_seconds`, `llm_tokens_total{kind}` and
`tool_calls_total{source}`. Prometheus scrapes it (`job="ai-sre-agent"`) and the Grafana dashboard
"AI SRE agent" graphs them.
