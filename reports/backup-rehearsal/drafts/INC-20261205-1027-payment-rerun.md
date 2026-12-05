---
status: "draft"
service: "payment"
alert: "HTTP5xxHigh"
symptom: "HTTP5xxHigh on payment"
root_cause: "commit f92b745 perf: tighten payment gateway timeout"
fix: "revert the commit and redeploy"
preconditions: ""
confidence: "High"
---

Auto-drafted by the agent from INC-20261205-1027-payment-rerun. Review, edit, set status: approved.

Payment /charge 5xx errors rose at 10:26:35Z, and payment logs show GatewayTimeout after 0.1s on the card gateway call [M2][L3][L5]. Commit f92b745 changed PAYMENT_TIMEOUT_S from 2.0 to 0.1 at 10:24:55Z, about two minutes before onset, and the same timeout pattern appears in the known-good runbook and postmortem [C1][K1][K3]. The checkout and frontend 5xx rates and the payment-call errors are consistent with downstream propagation from payment [M1][L1][T1].
