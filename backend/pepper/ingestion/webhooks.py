"""Webhook listener (skeleton) — POST /webhooks/transactions.

Receives real-time transaction notifications from the aggregator. Responsibility
is narrow and safe:
  1. verify signature (provider.verify_webhook)
  2. persist the payload verbatim via raw_store (immutable)
  3. enqueue for the orchestrator pipeline
  4. return 2xx fast (do processing async)

It must be idempotent — providers retry and may deliver duplicates.
"""


def handle_transaction_webhook(request):
    """Verify, persist raw, enqueue. Returns a fast 2xx ack."""
    raise NotImplementedError("skeleton: webhook handling not implemented yet")
