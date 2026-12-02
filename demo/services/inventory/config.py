"""Inventory runtime settings (committed to git so changes are traceable)."""

# How many stock look-ups are issued per item (1 = one batched query).
INVENTORY_QUERY_LOOP = 1
QUERY_COST_S = 0.005
