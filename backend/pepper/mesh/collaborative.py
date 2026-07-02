"""Cross-tenant collaborative suggestion service (skeleton).

Learns the *nature* of a vendor from how it has been profiled across many
tenants, so that when one tenant meets an unfamiliar counterparty Pepper can
offer a hint instead of starting cold. This is precedence level 4 in the Logic
Resolver: it NARROWS an unknown vendor toward a profile and routes to human
review (ASK). It can never auto-post — the Mind and a human still decide the
entry. See docs/05-the-mesh-spec.md.

Keyed by canonical (global) vendor identity, not a tenant-scoped vendor_id.

Hard boundaries (privacy + correctness — we are EU/GDPR):
  - Shares vendor *nature* only (e.g. "Adobe -> software vendor"), never a
    tenant's own accounting choice, amounts, or ledger data. The signal is an
    aggregate fact about a third party (the vendor), not data about a tenant.
  - k-anonymous: a suggestion is emitted only when >= MIN_SUPPORT distinct
    tenants independently agree, so no single tenant's behaviour is exposed.
  - Advisory only: a suggestion is a *question narrower*, not an answer. Another
    tenant's "desk = asset" may be your "desk = inventory", so the resolver
    always sends a cross-tenant hit to ASK, never to AUTO.
"""


# k-anonymity floor: the minimum number of distinct tenants that must agree on a
# vendor's nature before it becomes shareable as a suggestion.
MIN_SUPPORT = 5


def suggest_profile(vendor_key):
    """Return a cross-tenant vendor-nature suggestion, or None.

    Returns None when fewer than MIN_SUPPORT distinct tenants have profiled this
    vendor the same way (k-anonymity), or when the vendor is unseen. The result
    is a vendor *nature* only (no account, no treatment); the caller (the
    resolver) must route it to human review, never auto-post.
    """
    raise NotImplementedError("skeleton: cross-tenant suggestion not implemented yet")


def contribute(vendor_key, profile, tenant_id) -> None:
    """Record one tenant's vendor-nature profiling into the shared aggregate.

    Only the vendor *nature* (profile) is retained; tenant_id is used solely to
    count distinct support for k-anonymity and is never exposed in a suggestion.
    """
    raise NotImplementedError("skeleton: cross-tenant contribution not implemented yet")


def support_count(vendor_key, profile) -> int:
    """Distinct tenants that independently gave this vendor the same nature.

    Used by suggest_profile to enforce the MIN_SUPPORT k-anonymity floor.
    """
    raise NotImplementedError("skeleton: support count not implemented yet")
