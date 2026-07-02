"""The Mesh (skeleton) — the per-tenant Vendor -> Rule graph.

Source of truth for "which rule does THIS tenant use for THIS vendor". Backed by
the `mesh_bindings` table; the Memory Bus caches reads. See
docs/05-the-mesh-spec.md.

Responsibilities:
  - look up the active binding for a vendor,
  - create bindings (from Navigator proposals or human confirmation),
  - supersede a binding on override (old -> superseded, new -> active),
  - resolve a rule's account_roles to this tenant's concrete accounts
    (account_role_map).
"""


def get_active_binding(tenant_id, vendor_id):
    """Return the active (vendor -> rule) binding, or None if vendor is unknown."""
    raise NotImplementedError("skeleton: mesh lookup not implemented yet")


def bind_vendor(tenant_id, vendor_id, rule_id, source, confidence=None):
    """Create/activate a binding. source in {'navigator', 'human'}."""
    raise NotImplementedError("skeleton: mesh binding not implemented yet")


def resolve_account(tenant_id, rule_id, account_role):
    """Map a rule's logical account_role to this tenant's concrete account_id."""
    raise NotImplementedError("skeleton: role->account mapping not implemented yet")
