---
status: approved
service: any
alert: LatencyP90High
symptom: P90 latency above 500 ms on one or more services
root_cause: a downstream dependency became slow (N+1 queries, lock contention, CPU saturation)
fix: find the deepest slow span in Jaeger; fix or roll back the change there
preconditions: none
---
# Runbook: P90 latency high

Look at the service map; the deepest service whose own (self) time grew is the origin.
Callers only wait for it.
