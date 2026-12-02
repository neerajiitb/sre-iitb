---
status: approved
service: observability
alert: HTTP5xxHigh
symptom: alert fired but no matching log lines were found
root_cause: Loki ingestion rate limit dropped logs during the incident
fix: raise ingestion limits; rely on traces and metrics when logs are missing
preconditions: Loki single binary with default limits
---
# Postmortem: missing logs during an incident

Absence of logs is not absence of errors. Cross-check with spans before concluding.
