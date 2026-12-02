#!/usr/bin/env bash
# Make a realistic BAD COMMIT in a demo service, push it, wait for CI, redeploy.
# Usage: demo/inject_fault.sh <payment-5xx|checkout-4xx|inventory-latency|payment-cpu> ["custom commit message"]
set -euo pipefail
ROOT=$(git rev-parse --show-toplevel); cd "$ROOT"
FAULT=${1:-}; MSG=${2:-}

case "$FAULT" in
  payment-5xx)       SVC=payment;   KEY=PAYMENT_TIMEOUT_S;      VAL=0.1;    DEF="perf: tighten payment gateway timeout" ;;
  checkout-4xx)      SVC=checkout;  KEY=CARD_VALIDATION_STRICT; VAL=True;   DEF="feat: enforce strict 16-digit card validation" ;;
  inventory-latency) SVC=inventory; KEY=INVENTORY_QUERY_LOOP;   VAL=80;     DEF="refactor: look up stock per warehouse for accurate availability" ;;
  payment-cpu)       SVC=payment;   KEY=CPU_HASH_ROUNDS;        VAL=600000; DEF="security: strengthen card tokenisation hashing" ;;
  *) echo "usage: $0 <payment-5xx|checkout-4xx|inventory-latency|payment-cpu> [message]"; exit 1 ;;
esac
FILE="demo/services/$SVC/config.py"

# 1. the "developer" edits the config value
python3 - "$FILE" "$KEY" "$VAL" <<'PY'
import re, sys
path, key, val = sys.argv[1:]
src = open(path).read()
new = re.sub(rf"^{key} = .*$", f"{key} = {val}", src, flags=re.M)
if new == src: sys.exit(f"{key} already {val}?")
open(path, "w").write(new)
PY

# 2. commit + push (this is what the agent will later find via the GitHub API)
git add "$FILE"
git commit -q -m "${MSG:-$DEF}" -- "$FILE"
SHA=$(git rev-parse --short HEAD)
echo "committed $SHA: ${MSG:-$DEF}"
git push -q origin HEAD 2>/dev/null && echo "pushed" || echo "WARN: push failed (agent will not see the commit on GitHub)"

# 3. wait for CI (best effort, max ~3 min) - a real pipeline would gate the deploy
if command -v gh >/dev/null 2>&1; then
  for _ in $(seq 1 12); do
    RUN=$(gh run list --commit "$(git rev-parse HEAD)" --limit 1 --json databaseId -q '.[0].databaseId' 2>/dev/null || true)
    [ -n "$RUN" ] && break; sleep 5
  done
  if [ -n "${RUN:-}" ]; then
    for _ in $(seq 1 36); do   # poll up to 3 min
      STATE=$(gh run view "$RUN" --json status,conclusion -q '.status + " " + .conclusion' 2>/dev/null || true)
      case "$STATE" in completed*) break ;; esac; sleep 5
    done
    echo "CI: ${STATE:-unknown} (deploying anyway - the agent will see the CI result)"
  fi
fi

# 4. deploy
docker compose -f demo/docker-compose.yml up -d --build "$SVC"
echo "deployed $SVC with $KEY=$VAL at $(date -u +%H:%M:%SZ). Alert should fire in ~1-2 min."
