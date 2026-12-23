# Evaluation results

Mode: offline fixtures (eval/fixtures, synthetic, seeded); LLM: off (code-generated report). Generated 2026-12-23 22:29.

| config | n | root-cause top-1 | top-3 | culprit commit hit | citation validity | sections present | latency p50 | p95 | LLM cost/incident (est.) |
|---|---|---|---|---|---|---|---|---|---|
| full (CI/CD + diff correlation) | 14 | 100% | 100% | 93% | 100% | 100% | 0.01s | 0.03s | $0.0030 |
| no diff matching | 14 | 100% | 100% | 71% | 100% | 100% | 0.01s | 0.02s | $0.0030 |
| no CI/CD / code correlation | 14 | 100% | 100% | 7% | 100% | 100% | 0.01s | 0.02s | $0.0029 |

## Per scenario (full config)

| scenario | top-1 | culprit hit | re-planned | suspects | top change |
|---|---|---|---|---|---|
| payment-5xx-v1 | ✅ | ✅ | False | payment, checkout | perf: tighten payment gateway timeout |
| payment-5xx-v2 | ✅ | ✅ | False | payment, checkout, frontend | fix: fail fast when card gateway is slow |
| payment-5xx-v3 | ✅ | ✅ | False | payment, checkout | chore: reduce payment timeout for p99 SLO |
| checkout-4xx-v1 | ✅ | ✅ | False | checkout, frontend | feat: enforce strict 16-digit card validation |
| checkout-4xx-v2 | ✅ | ✅ | False | checkout, frontend | security: reject malformed card numbers |
| checkout-4xx-v3 | ✅ | ✅ | False | checkout, frontend | fix: tighten card format check |
| inventory-latency-v1 | ✅ | ✅ | False | inventory, checkout | refactor: look up stock per warehouse for accurate availability |
| inventory-latency-v2 | ✅ | ✅ | False | inventory, checkout, frontend | feat: per-item stock query for accuracy |
| inventory-latency-v3 | ✅ | ✅ | False | inventory, checkout | fix: stock levels stale, query each item |
| payment-cpu-v1 | ✅ | ✅ | False | payment | security: strengthen card tokenisation hashing |
| payment-cpu-v2 | ✅ | ✅ | False | payment | security: raise PBKDF2 rounds per OWASP |
| payment-cpu-v3 | ✅ | ❌ | False | payment | docs: explain settings in config header |
| payment-cpu-v3-docs-earlier | ✅ | ✅ | False | payment | chore: harden card token hashing |
| noisy-v1 | ✅ | ✅ | True |  | chore: bump httpx to 0.28.1 |

_Cost is an estimate: evidence-bundle chars/4 + 800 instruction tokens in, ~1,500 tokens out, at gpt-4.1-mini list price._
_Ablation E4: `no diff` keeps commits + CI runs but drops diff matching; `none` removes the code/CI source entirely._
