"""Deduplication (skeleton).

Guarantees a single economic event is recorded once even if the aggregator sends
it via both webhook and poller, or retries. Computes/checks the idempotency key
(e.g. provider_txn_id, or a hash of account+amount+date+descriptor when no stable
id exists).
"""


def is_duplicate(tenant_id, idempotency_key) -> bool:
    """True if this event has already been ingested."""
    raise NotImplementedError("skeleton: dedupe not implemented yet")
