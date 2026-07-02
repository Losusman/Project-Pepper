"""Deferral / amortisation engine (skeleton) — the vendor-wise showcase.

When a rule carries a `schedule` (e.g. PREPAID_ANNUAL_SAAS), this:
  - creates a `schedules` row + N pending `schedule_legs` (straight-line),
  - splits `net` across periods so the legs sum EXACTLY to net (final leg absorbs
    the rounding remainder),
  - is walked by a worker that posts each leg as its period arrives, emitting the
    schedule's per-period lines (e.g. Dr subscription_expense / Cr prepaid_expense).

This is what makes "1 month to expense, the rest to prepayment" automatic.
"""


def create_schedule(tenant_id, origin_entry_id, rule, net_minor, start_on) -> str:
    """Create a schedule + its pending legs. Returns schedule id."""
    raise NotImplementedError("skeleton: schedule creation not implemented yet")


def post_due_legs(as_of_date) -> int:
    """Post every pending leg whose period has arrived. Returns count posted."""
    raise NotImplementedError("skeleton: schedule posting not implemented yet")
