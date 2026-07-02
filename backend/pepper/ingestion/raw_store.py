"""Raw transaction storage (skeleton).

Writes incoming events to `raw_transactions` EXACTLY as received (payload_json),
before any processing. This table is immutable and is the ground truth we can
always replay from. Computes the idempotency key used for dedupe.
"""


def store_raw(tenant_id, bank_account_id, payload) -> str:
    """Persist a raw event immutably; return its idempotency_key.

    If the key already exists, this is a no-op (provider re-delivery).
    """
    raise NotImplementedError("skeleton: raw store not implemented yet")
