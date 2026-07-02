"""The transaction lifecycle — the spine that wires every module together.

This is the one flow that matters (see docs/01-architecture.md). It does NOT
contain accounting logic itself; it orchestrates the modules in order and
defers the decision to the Resolver.

    ingest -> dedupe -> normalize -> resolve -> post | review -> verify -> audit

`resolve` is the deterministic Resolver (resolver.py): it walks the precedence
chain (override -> vendor library -> Mind -> cross-tenant -> Navigator) and
applies the materiality gate. AUTO/EXPENSE post; ASK parks the transaction in
Suspense + the review queue (nothing else is posted).
"""

# from ..normalization import cleaner, vendor_resolver, dedupe
# from .. import resolver
# from ..ledger import posting, balance_check
# from ..governance import audit_log


def handle_incoming_transaction(raw_event) -> None:
    """Drive a single raw bank event through the full lifecycle.

    Steps:
      1. persist raw (immutable) + dedupe
      2. normalize -> vendor
      3. resolver.resolve(vendor, amount) -> Decision
      4. AUTO/EXPENSE -> post; ASK -> Suspense + review queue, STOP
      5. post via ledger (balanced, VAT split, schedule legs)
      6. verify debits == credits
      7. write the audit trail
    """
    raise NotImplementedError("skeleton: lifecycle not implemented yet")
