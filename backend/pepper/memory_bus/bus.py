"""The Memory Bus — hot cache over the Mesh (skeleton).

Redis-backed `vendor_id -> rule_id` lookup so known vendors skip the Navigator.
The Mesh (Postgres) is the source of truth; the Bus is rebuildable from it.

Bus-first flow lives in orchestrator/pipeline.py. This module only does fast
get/set/invalidate.
"""


def get_rule_id(tenant_id, vendor_id):
    """Return cached rule_id for a vendor, or None on a miss."""
    raise NotImplementedError("skeleton: bus get not implemented yet")


def set_rule_id(tenant_id, vendor_id, rule_id) -> None:
    """Cache a vendor -> rule binding after the Mesh has been updated."""
    raise NotImplementedError("skeleton: bus set not implemented yet")


def invalidate(tenant_id, vendor_id) -> None:
    """Drop a cached binding (e.g. after a human override)."""
    raise NotImplementedError("skeleton: bus invalidate not implemented yet")
