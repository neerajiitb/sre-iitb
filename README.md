# On-Call Copilot

On-Call Copilot investigates service alerts by correlating metrics, logs, traces and GitHub changes. It ranks likely causes and writes a report with supporting evidence and suggested recovery steps. The agent reads from connected services and leaves remediation to the on-call engineer.

[Sample reports](reports/sample/) · [Evaluation results](eval/results.md) · [Contributing](CONTRIBUTING.md)

## Try an offline investigation

From the repository root with Python 3.12 and Make installed, run these commands.

```bash
make setup
make eval
```

Setup downloads dependencies. The evaluation uses synthetic fixtures and requires no Docker services or API keys. Open `eval/results.md` to compare predictions with the expected service and commit.

## Run the live demo with Docker Desktop

> **Use an isolated fork.** The fault injection script commits and pushes a deliberate regression. Check your Git remote and working tree before running it. Leave the agent running and use a second terminal for fault injection and reset.

```bash
make setup                      # venv + deps, creates properties.env from the template
# edit properties.env: paste LLM_API_KEY (optional) and GITHUB_TOKEN (read-only: Contents, Actions, Metadata)
make demo                       # shop + Prometheus/Alertmanager/Loki/Jaeger/Grafana  (~1.5 GB RAM)
make agent                      # self-check table, then webhook on :8000   (leave running)
make fault F=payment-5xx        # in another terminal: bad commit -> push -> CI -> deploy
# ~2 minutes later: reports/INC-<date>-<service>.md   (open it in VS Code, Mermaid renders)
make reset                      # revert the fault
```

Other faults: `checkout-4xx`, `inventory-latency`, `payment-cpu`. Manual run without Alertmanager:
`.venv/bin/python -m agent.app --service payment --alert HTTP5xxHigh`.

| UI | URL |
|---|---|
| Grafana ("Shop overview", "AI SRE agent") | http://localhost:3000 |
| Prometheus / Alertmanager | http://localhost:9090 / http://localhost:9093 |
| Jaeger | http://localhost:16686 |
| Shop | http://localhost:8080 |

A real report from the live demo is in [reports/sample/](reports/sample/).

## Architecture

```mermaid
flowchart LR
  subgraph Demo["demo/ (Docker)"]
    LG[loadgen] --> FE[frontend] --> CO[checkout] --> PA[payment]
    CO --> IN[inventory]
    PROM[Prometheus] --> AM[Alertmanager]
  end
  AM -- "POST /alert" --> APP
  subgraph Agent["agent/ (read-only)"]
    APP[app.py] --> V[validate] --> SM[service_map] --> TEL[collect_telemetry] --> COR[correlate] --> CH[changes] --> KB[knowledge]
    KB -- "weak evidence, once" --> W[widen_window] --> SM
    KB --> REP["report.py: bundle → LLM ×1 → guardrails"]
  end
  SM & TEL -. GET .-> JAE[(Jaeger)] & PROM & LOKI[(Loki)]
  CH -. GET .-> GH[(GitHub commits + Actions)]
  KB -. read .-> KBF[(knowledge_base/ approved)]
  REP --> R[(reports/INC-*.md)]
  REP --> D[(knowledge_base/incidents/ draft)]
```

Details and design trade-offs: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) ·
[docs/THREAT_MODEL.md](docs/THREAT_MODEL.md) · [docs/MEMORY_POLICY.md](docs/MEMORY_POLICY.md)

## One alert, step by step

1. **Alert in.** Prometheus evaluates `HTTP5xxHigh` (5xx ratio > 5% for 1 min). Alertmanager calls `POST /alert`.
   The agent de-duplicates per service (10 min) and queues the investigation.
2. **validate.** The alert type must be one of the four and the service must match `^[a-z0-9-]+$`. The window is `[alert − 30 min, alert]`.
3. **service_map.** Jaeger's dependency API gives the edges, or the agent derives them from parent/child spans. Per-edge error counts come
   from spans, and the map is cut to 1 hop each side (`SERVICE_MAP_DEPTH`).
4. **collect_telemetry.** For every service in the map: 4 PromQL series (templates from `properties.env`, plus 60 min of
   baseline) and ERROR/WARN lines from Loki. Every fetched string is redacted and treated as data.
5. **correlate (code).** Onset is the first point above baseline mean + 3σ. Logs are grouped into signatures, the
   worst spans are summarised, and services are ranked by *who broke first*: earliest onset plus *origin share*. A
   service whose failing spans all have a failing child is propagating someone else's failure, not causing it.
6. **changes (code).** Commits and Actions runs from `[onset − 24 h, alert]` for each service path are scored: deployed
   before onset, minutes before onset, touches the suspect, diff tokens match log/span evidence, CI failed.
   The agent fetches diffs for the top 3.
7. **knowledge.** BM25 over approved runbooks/postmortems, fused (RRF) with a service/alert metadata filter. Top 3.
8. **Re-plan.** With no onset or no suspect, the agent doubles the window and repeats steps 3-7 **once**.
9. **report.** One LLM call over a compact JSON bundle where every item has an ID (`M1`, `L2`, `T1`, `C1`, `K1`).
   An output guard drops RCA sentences without a valid citation and strips unknown IDs. The diagram, timeline,
   suspects and changes are generated in code, so a full report exists even with no LLM.
10. **memory.** A draft record goes to `knowledge_base/incidents/` with `status: draft`. Once a human sets it to `approved`, it
    becomes searchable.

## Plug into another organisation

Edit **only `properties.env`**:

* point `PROMETHEUS_URL`, `LOKI_URL`, `JAEGER_URL` and the tokens at your read-only endpoints;
* change the `PROMQL_*` templates to your metric names (`{service}` is substituted);
* set `LOKI_SERVICE_LABEL` to your service label;
* set `GITHUB_DEFAULT_REPO` and `SERVICE_REPO_MAP` (`service=owner/repo:path,...`);
* paste an LLM key: `sk-or-…` is detected as OpenRouter, `sk-ant-…` as Anthropic and `sk-…` as OpenAI, or set `LLM_BASE_URL`/`LLM_MODEL`.

Then run `python -m agent.app --check`. A ✅/❌ table shows within seconds which credential is wrong.
Other backends (Datadog, Elastic, GitLab, Confluence) are TODO stubs in `connectors.py`. Each one needs one
subclass of the matching base class.

## Evaluation

```bash
make eval        # offline: 13 recorded scenarios, no Docker, no keys, ~1 s → eval/results.md
.venv/bin/python -m eval.run_eval --live   # real faults against the demo (~5 min per fault)
```

The golden set is 12 fault scenarios (4 faults × 3 variants: different commit messages, intensities, and decoy
commits including an unrelated change to the same service right before the onset) plus 1 noisy alert with no
recent change. Metrics: root-cause top-1/top-3, culprit-commit hit rate, citation validity, report sections,
latency p50/p95 and an LLM cost estimate. Ablation **E4** compares the agent with and without CI/CD and diff correlation. See
[eval/results.md](eval/results.md).

> The full capstone bar is **60+ scenarios**. To extend, add variants to `FAULTS` in `eval/make_fixtures.py`
> (new messages, intensities, decoys, multi-fault cases), or record real incidents into `eval/fixtures/` and add a
> line to `eval/scenarios.jsonl`. `run_eval.py` picks them up unchanged.

## Tests

`make test` runs pytest with mocked HTTP (respx) and needs no network or keys. It covers connector parsing, retries and budget,
onset detection, propagation ranking, change scoring, RRF/BM25, redaction, injection detection, citation
guard, Mermaid output, LLM-failure fallback, the full pipeline on fixtures, and the **read-only** check (every request is GET and there are
no write calls in `agent/`). CI (`.github/workflows/ci.yml`) runs ruff, pytest and the offline eval. The agent also reads
those CI runs as change evidence.

## Repository layout

```
agent/connectors.py   read-only clients + self-check        agent/investigator.py  LangGraph pipeline + decisions
agent/report.py       bundle, LLM, guardrails, markdown      agent/app.py           FastAPI webhook + CLI
knowledge_base/       runbooks, postmortems, incident drafts demo/                  the shop + observability stack
eval/                 scenarios, fixtures, runner, results   tests/                 pytest suite
```

## Limitations

* **Synthetic eval.** The offline fixtures are generated to mimic the demo, so they are easier than real incidents. Treat
  the numbers as a regression check, not proof of real-world accuracy. Live mode exists for honest end-to-end runs.
* **Heuristic scoring.** Diff matching is token overlap. When a fault leaves no log text (the CPU fault), a decoy commit that lands
  closer to the onset can win (see `payment-cpu-v3` in the results).
* **1-hop map by default.** An alert on `frontend` cannot see `payment` two hops away. Set `SERVICE_MAP_DEPTH=2`
  (more tool calls) or rely on the alert that also fires on the deeper service.
* **Deploy time.** Deploy time is taken as the time the CI run for that commit finished, which is not a real deploy event. Feed real deploy events for
  accuracy.
* **Redaction is regex-based**, and trace sampling or Jaeger in-memory storage limit how far back spans go.
* **`MAX_TOOL_CALLS=60`.** One pass over a 4-service map uses about 30 read-only calls, so 60 leaves room for the single re-plan.
  The prompt's example value of 40 would starve the re-plan.
