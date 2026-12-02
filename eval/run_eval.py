"""Evaluate the agent on the golden scenarios and write eval/results.md.

    python -m eval.run_eval            # offline: replay eval/fixtures (default, ~seconds, no Docker/keys)
    python -m eval.run_eval --live     # live: inject fault -> wait for alert -> agent -> reset (slow)

Metrics: root-cause service top-1/top-3, culprit-commit hit rate, citation
validity, report sections present, latency p50/p95, LLM cost estimate.
Ablation E4: full vs. no diff vs. no CI/CD+code correlation at all.
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

from agent.connectors import LocalKnowledge, Settings
from agent.investigator import investigate
from agent.report import ID_RE
from eval.fakes import fake_sources

HERE = Path(__file__).parent
SECTIONS = ["Executive Summary", "Services involved", "What happened", "Timeline", "5 Whys",
            "Immediate Remediation", "Corrective Actions", "Code-level", "Similar past incidents"]
PRICE_PER_M = {"prompt": 0.40, "completion": 1.60}  # gpt-4.1-mini list price, USD per 1M tokens


def score_one(sc: dict, state: dict) -> dict:
    """Compare one finished investigation with the golden answer."""
    md = Path(state["report_path"]).read_text()
    suspects = [s["service"] for s in state["suspects"]]
    expected = sc["expected_root_service"]
    top_change = state["changes"][0] if state["changes"] else None
    confident_change = top_change if top_change and top_change["score"] >= 4 else None
    if sc["expected_commit_tag"] == "none":
        commit_hit = confident_change is None
        top1 = top3 = not state["suspects"] or not any(s["onset"] for s in state["suspects"])
    else:
        commit_hit = bool(confident_change and confident_change["message"] == sc["expected_commit_tag"])
        top1, top3 = suspects[:1] == [expected], expected in suspects[:3]
    rca = md.split("## 3. What happened (RCA)")[1].split("## 4.")[0]
    cited = ID_RE.findall(rca)
    valid = {e["id"] for e in state["evidence"]}
    return {"id": sc["id"], "top1": top1, "top3": top3, "commit_hit": commit_hit,
            "citation_valid": (sum(c in valid for c in cited) / len(cited)) if cited else 0.0,
            "sections": sum(f"{s}" in md for s in SECTIONS) / len(SECTIONS),
            "replanned": state.get("replanned", False), "got": suspects[:3],
            "got_change": top_change["message"] if top_change else "-"}


def run_offline(scm: str, cfg: Settings, out_dir: Path) -> list[dict]:
    kb = LocalKnowledge(cfg, None).documents()
    rows = []
    for line in (HERE / "scenarios.jsonl").read_text().splitlines():
        sc = json.loads(line)
        fx = json.loads((HERE / "fixtures" / sc["fixture"]).read_text())
        t0 = time.perf_counter()
        state = investigate(sc["alert"], sc["service"], fx["alert_time"], cfg, fake_sources(fx, cfg, kb, scm), thread_id=f"eval-{scm}-{sc['id']}")
        row = score_one(sc, state)
        row["seconds"] = time.perf_counter() - t0
        row["prompt_tokens_est"] = len(json.dumps(state["evidence"])) // 4 + 800  # bundle + instructions
        rows.append(row)
    return rows


def run_live(cfg: Settings) -> list[dict]:
    """Real faults against the demo stack. Requires `make demo` and an agent NOT already serving."""
    import httpx

    from agent.connectors import Budget, build_sources
    rows = []
    for line in (HERE / "scenarios.jsonl").read_text().splitlines():
        sc = json.loads(line)
        if sc["id"].endswith("-v1") is False or sc["expected_root_service"] == "none":
            continue  # live mode runs one variant per fault (each takes ~5 min)
        fault = sc["id"].rsplit("-v", 1)[0]
        subprocess.run(["bash", "demo/inject_fault.sh", fault], check=True)
        t0, fired = time.time(), None
        while time.time() - t0 < 600 and not fired:
            alerts = httpx.get("http://localhost:9093/api/v2/alerts").json()
            fired = next((a for a in alerts if a["labels"].get("alertname") == sc["alert"] and a["labels"].get("service") == sc["service"]), None)
            time.sleep(10)
        t1 = time.perf_counter()
        state = investigate(sc["alert"], sc["service"], time.time(), cfg, build_sources(cfg, Budget(60)))
        row = score_one(sc, state)
        row["seconds"], row["prompt_tokens_est"] = time.perf_counter() - t1, len(json.dumps(state["evidence"])) // 4 + 800
        rows.append(row)
        subprocess.run(["bash", "demo/reset.sh"], check=True)
        time.sleep(120)  # let metrics return to baseline before the next fault
    return rows


def pct(rows: list, key: str) -> str:
    return f"{100 * sum(r[key] for r in rows) / len(rows):.0f}%" if rows else "-"


def summary(rows: list) -> dict:
    secs = sorted(r["seconds"] for r in rows)
    tokens = statistics.fmean(r["prompt_tokens_est"] for r in rows)
    return {"n": len(rows), "top1": pct(rows, "top1"), "top3": pct(rows, "top3"), "commit": pct(rows, "commit_hit"),
            "citations": f"{100 * statistics.fmean(r['citation_valid'] for r in rows):.0f}%",
            "sections": f"{100 * statistics.fmean(r['sections'] for r in rows):.0f}%",
            "p50": f"{secs[len(secs) // 2]:.2f}s", "p95": f"{secs[min(len(secs) - 1, int(len(secs) * 0.95))]:.2f}s",
            "cost": f"${(tokens * PRICE_PER_M['prompt'] + 1500 * PRICE_PER_M['completion']) / 1e6:.4f}"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true")
    args = ap.parse_args()
    tmp = Path(tempfile.mkdtemp(prefix="ai-sre-eval-"))
    cfg = Settings.load()
    cfg.update({"REPORT_DIR": str(tmp / "reports"), "MEMORY_PATH": str(tmp / "memory"), "LLM_API_KEY": cfg.get("LLM_API_KEY", "")})
    if not args.live:
        cfg["LLM_API_KEY"] = ""  # offline eval is deterministic: code-generated report only
    runs = {"full": run_live(cfg)} if args.live else {m: run_offline(m, cfg, tmp) for m in ("full", "no_diff", "none")}
    labels = {"full": "full (CI/CD + diff correlation)", "no_diff": "no diff matching", "none": "no CI/CD / code correlation"}
    out = ["# Evaluation results", "", f"Mode: {'live demo' if args.live else 'offline fixtures (eval/fixtures, synthetic, seeded)'}; "
           f"LLM: {'as configured' if args.live else 'off (code-generated report)'}. Generated {time.strftime('%Y-%m-%d %H:%M')}.", "",
           "| config | n | root-cause top-1 | top-3 | culprit commit hit | citation validity | sections present | latency p50 | p95 | LLM cost/incident (est.) |",
           "|---|---|---|---|---|---|---|---|---|---|"]
    for mode, rows in runs.items():
        s = summary(rows)
        out.append(f"| {labels[mode]} | {s['n']} | {s['top1']} | {s['top3']} | {s['commit']} | {s['citations']} | {s['sections']} | {s['p50']} | {s['p95']} | {s['cost']} |")
    out += ["", "## Per scenario (full config)", "", "| scenario | top-1 | culprit hit | re-planned | suspects | top change |", "|---|---|---|---|---|---|"]
    for r in runs["full"]:
        out.append(f"| {r['id']} | {'✅' if r['top1'] else '❌'} | {'✅' if r['commit_hit'] else '❌'} | {r['replanned']} | {', '.join(r['got'])} | {re.sub(r'[|]', '/', r['got_change'])} |")
    out += ["", "_Cost is an estimate: evidence-bundle chars/4 + 800 instruction tokens in, ~1,500 tokens out, at gpt-4.1-mini list price._",
            "_Ablation E4: `no diff` keeps commits + CI runs but drops diff matching; `none` removes the code/CI source entirely._"]
    (HERE / "results.md").write_text("\n".join(out) + "\n")
    print("\n".join(out[:5 + len(runs)]))


if __name__ == "__main__":
    main()
