---
status: approved
service: frontend
alert: HTTP5xxHigh
symptom: frontend 5xx while frontend itself was not changed
root_cause: almost always propagation from checkout or its dependencies
fix: follow the failing child spans to the deepest failing service
preconditions: none
---
# Runbook: frontend errors

frontend only forwards to checkout. If frontend's failing spans all have failing checkout
children, investigate checkout -> payment/inventory instead.
