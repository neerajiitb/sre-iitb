"""Checkout runtime settings (committed to git so changes are traceable)."""

PAYMENT_URL = "http://payment:8000"
INVENTORY_URL = "http://inventory:8000"
DOWNSTREAM_TIMEOUT_S = 5.0

# When True, only 16-digit card numbers are accepted.
CARD_VALIDATION_STRICT = False
