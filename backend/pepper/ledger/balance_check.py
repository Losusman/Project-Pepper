"""Balance guard (skeleton).

The non-negotiable invariant: for every journal entry, sum(debit) == sum(credit).
Called before any entry is committed. A failure is a hard error (never silently
posted) and is surfaced for investigation.
"""


def assert_balanced(lines) -> None:
    """Raise if sum(debit_minor) != sum(credit_minor) across the entry's lines."""
    raise NotImplementedError("skeleton: balance check not implemented yet")
