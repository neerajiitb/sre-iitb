"""Fake read-only sources that replay a recorded/synthetic evidence fixture.

Used by the offline eval (fast, no Docker, no keys) and by the pipeline tests.
They implement the same base classes as the real connectors, so the
investigator cannot tell the difference.
"""

from __future__ import annotations

from agent.connectors import Budget, CodeSource, KnowledgeSource, LogsSource, MetricsSource, Settings, SourceError, TracesSource
from agent.investigator import METRIC_TEMPLATES


class FakeMetrics(MetricsSource):
    def __init__(self, fx: dict, cfg: Settings, budget: Budget):
        self.budget = budget
        self.by_query = {cfg.get_str(key).replace("{service}", svc): fx["metrics"].get(svc, {}).get(kind, [])
                         for svc in fx["metrics"] for kind, key in METRIC_TEMPLATES.items()}

    def query_range(self, promql, start, end, step=15):
        self.budget.take("metrics")
        return [(t, v) for t, v in self.by_query.get(promql, []) if start <= t <= end]


class FakeLogs(LogsSource):
    def __init__(self, fx: dict, budget: Budget):
        self.fx, self.budget = fx, budget

    def query(self, service, start, end, limit=500):
        self.budget.take("logs")
        return [(t, line) for t, line in self.fx["logs"].get(service, []) if start <= t <= end][:limit]


class FakeTraces(TracesSource):
    def __init__(self, fx: dict, budget: Budget):
        self.fx, self.budget = fx, budget

    def dependencies(self, start, end):
        self.budget.take("traces")
        return self.fx.get("deps", [])

    def spans(self, service, start, end, limit=100):
        self.budget.take("traces")
        return [s for s in self.fx["spans"] if start <= s["start"] <= end]


class FakeCode(CodeSource):
    def __init__(self, fx: dict, budget: Budget, with_diffs: bool = True):
        self.fx, self.budget, self.with_diffs = fx, budget, with_diffs

    def commits(self, repo, path, since, until):
        self.budget.take("scm")
        return [c for c in self.fx["commits"] if c["path"] == path and since <= c["time"] <= until]

    def commit_files(self, repo, sha):
        self.budget.take("scm")
        if not self.with_diffs:
            raise SourceError("diffs disabled (ablation)")
        return self.fx["files"].get(sha, [])

    def workflow_runs(self, repo, since, until):
        self.budget.take("scm")
        return [r for r in self.fx["runs"] if since <= r["time"] <= until]


class FakeKB(KnowledgeSource):
    def __init__(self, docs: list):
        self.docs = docs

    def documents(self):
        return self.docs


def fake_sources(fx: dict, cfg: Settings, kb_docs: list, scm: str = "full") -> dict:
    """scm: 'full' | 'no_diff' | 'none' (ablation E4)."""
    budget = Budget(10_000)
    code = None if scm == "none" else FakeCode(fx, budget, with_diffs=(scm == "full"))
    return {"metrics": FakeMetrics(fx, cfg, budget), "logs": FakeLogs(fx, budget), "traces": FakeTraces(fx, budget),
            "scm": code, "kb": FakeKB(kb_docs)}
