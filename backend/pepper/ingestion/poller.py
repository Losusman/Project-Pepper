"""Backfill poller (skeleton).

A scheduled worker that pulls transactions the webhook may have missed (downtime,
provider hiccups). Walks each account from its last cursor via
provider.fetch_transactions and feeds anything new into the same raw_store +
pipeline path. Dedup makes overlap with the webhook harmless.
"""


def run_backfill(tenant_id=None) -> None:
    """Pull-and-reconcile recent transactions for one or all tenants."""
    raise NotImplementedError("skeleton: poller not implemented yet")
