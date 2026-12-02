---
status: approved
service: payment
alert: CPUHigh
symptom: payment CPU above 0.5 cores, latency up across checkout/frontend
root_cause: CPU_HASH_ROUNDS for card tokenisation raised by orders of magnitude in a security hardening change
fix: revert the rounds to the agreed value or move hashing to a dedicated async worker
preconditions: tokenise() in demo/services/payment/main.py uses PBKDF2 per request
---
# Postmortem: tokenisation hashing burned CPU

Security hardening is good, but per-request PBKDF2 with 600k rounds is a CPU DoS on yourself.
