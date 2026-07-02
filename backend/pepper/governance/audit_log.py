"""Audit log (skeleton) — append-only "why was this booked this way?".

Every meaningful event writes one immutable row capturing the chain:
  raw_transaction -> normalized vendor -> rule decision (and actor:
  system | navigator vX | user:<id>) -> resulting journal entry.

This trail is read-only and is the backbone of auditability and trust.
"""


def record(tenant_id, event, subject_type, subject_id, actor, detail) -> None:
    """Append one immutable audit event."""
    raise NotImplementedError("skeleton: audit logging not implemented yet")
