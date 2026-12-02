---
status: approved
service: any
alert: CPUHigh
symptom: process CPU above 0.5 cores on a service
root_cause: hot loop, expensive crypto/hash per request, or traffic surge
fix: compare request rate vs CPU; if rate is flat, a code/config change is the likely cause
preconditions: none
---
# Runbook: CPU high

`rate(process_cpu_seconds_total[1m])` per service. If traffic is unchanged, check the last deploy.
