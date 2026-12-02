---
status: approved
service: payment
alert: HTTP5xxHigh
symptom: elevated 5xx on payment /charge
root_cause: usually a gateway timeout/config change or an unhandled exception after a deploy
fix: check the last deploy of payment; revert if it changed timeouts or error handling
preconditions: none
---
# Runbook: payment 5xx

1. Grafana "Shop overview" -> 5xx ratio panel; confirm payment went first.
2. Loki: `{service="payment"} |= "error"` to get the error signature.
3. `git log -- demo/services/payment` to find the last change; revert and redeploy if correlated.
