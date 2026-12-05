"""Payment runtime settings (committed to git so changes are traceable)."""

# Max time we wait for the card gateway before failing the charge.
PAYMENT_TIMEOUT_S = 0.1

# Rounds of PBKDF2 used to tokenise the card before sending it to the gateway.
CPU_HASH_ROUNDS = 1000
