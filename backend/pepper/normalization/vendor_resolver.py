"""Vendor resolver (skeleton).

Maps a cleaned descriptor to a `vendor` using the known-vendor registry and its
aliases (exact / prefix / regex). On a miss, creates a provisional vendor so the
Navigator can later be asked to classify it.

Must distinguish sub-vendors that need different rules (e.g. Amazon -> AWS vs
Marketplace vs retail).
"""


def resolve_vendor(tenant_id, cleaned_descriptor, metadata=None):
    """Return a vendor (existing or newly provisional) for a cleaned descriptor."""
    raise NotImplementedError("skeleton: vendor resolution not implemented yet")
