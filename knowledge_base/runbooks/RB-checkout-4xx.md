---
status: approved
service: checkout
alert: HTTP4xxHigh
symptom: checkout returns HTTP 422 for valid customer cards, frontend 4xx rises
root_cause: card validation made stricter than the card types customers actually use (e.g. Amex has 15 digits)
fix: relax CARD_VALIDATION_STRICT / accept 13-19 digits, redeploy checkout
preconditions: validation logic in demo/services/checkout/main.py card_is_valid()
---
# Runbook: checkout 4xx spike

422s with log `card validation failed ... invalid card format` mean real customers are being
rejected. Compare the share of rejected cards with the share of 15-digit cards in traffic.
