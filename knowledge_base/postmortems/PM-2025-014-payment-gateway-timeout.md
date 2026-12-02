---
status: approved
service: payment
alert: HTTP5xxHigh
symptom: payment /charge returns HTTP 500, checkout and frontend 502/500
root_cause: PAYMENT_TIMEOUT_S lowered below the card gateway's p99 latency, every slow gateway reply raised GatewayTimeout
fix: revert the timeout change (keep >= 2x gateway p99) and redeploy payment
preconditions: gateway latency 50-150 ms; timeout configured in demo/services/payment/config.py
---
# Postmortem: payment gateway timeout too tight

Logs showed `GatewayTimeout: card gateway did not respond within 0.1s`. checkout errors were
propagation (failing payment child spans). Lesson: timeouts must be derived from measured
dependency latency, and changes to them need a load test.
