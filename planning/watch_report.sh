#!/usr/bin/env bash
# Wait for the next payment RCA report and open it in Chrome (gives up after 90 min).
cd "$(dirname "$0")/.." || exit 1
for _ in $(seq 1 1080); do
  f=$(ls -t reports/INC-*-payment.md 2>/dev/null | head -1)
  if [ -n "$f" ]; then
    sleep 2
    python3 planning/rca_view.py "$PWD/$f"
    echo "opened $f at $(date +%H:%M:%S)"
    exit 0
  fi
  sleep 5
done
echo "no report within 90 min"
