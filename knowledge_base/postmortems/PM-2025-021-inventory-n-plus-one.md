---
status: approved
service: inventory
alert: LatencyP90High
symptom: P90 latency of inventory /stock and checkout above 500 ms
root_cause: N+1 query pattern - INVENTORY_QUERY_LOOP raised so each item issued many DB round-trips
fix: batch the stock look-up (one query per request), set INVENTORY_QUERY_LOOP back to 1
preconditions: per-item query loop in demo/services/inventory/main.py query_stock()
---
# Postmortem: inventory N+1

Slow spans were all `GET /stock` in inventory with self-time dominating; checkout and frontend
latency were propagation. Add a latency budget test per endpoint.
