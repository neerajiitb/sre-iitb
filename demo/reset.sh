#!/usr/bin/env bash
# Restore every demo service to its known-good config, commit, push, redeploy.
set -euo pipefail
ROOT=$(git rev-parse --show-toplevel); cd "$ROOT"

python3 - <<'PY'
import re
GOOD = {
    "demo/services/payment/config.py": {"PAYMENT_TIMEOUT_S": "2.0", "CPU_HASH_ROUNDS": "1000"},
    "demo/services/checkout/config.py": {"CARD_VALIDATION_STRICT": "False"},
    "demo/services/inventory/config.py": {"INVENTORY_QUERY_LOOP": "1"},
}
for path, values in GOOD.items():
    src = open(path).read()
    for key, val in values.items():
        src = re.sub(rf"^{key} = .*$", f"{key} = {val}", src, flags=re.M)
    open(path, "w").write(src)
PY

CHANGED=$(git status --porcelain demo/services | awk '{print $2}' | cut -d/ -f3 | sort -u | tr '\n' ' ')
if [ -z "$CHANGED" ]; then echo "already healthy - nothing to revert"; exit 0; fi
git add demo/services
git commit -q -m "revert: restore known-good service config" -- demo/services
git push -q origin HEAD 2>/dev/null || echo "WARN: push failed"
docker compose -f demo/docker-compose.yml up -d --build $CHANGED
echo "reset done: $CHANGED"
