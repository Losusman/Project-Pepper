"""Posting engine (skeleton) — Layer 3, the Ledger.

Turns a resolved rule + a transaction amount into a BALANCED journal entry
(header + lines). This is deterministic execution of the Mind's posting template:

  1. compute the VAT split for the rule's treatment (vat.py),
  2. for each template line, compute its amount from `basis` and resolve its
     account_role -> account (mesh),
  3. write journal_entries (header) + journal_lines (>=2 legs),
  4. if the rule has a schedule, create the schedule + pending legs (schedules.py),
  5. assert balance (balance_check.py) BEFORE commit.

No posting ever happens without a rule_id (enforced upstream by the gate).
"""


def post_from_rule(tenant_id, rule, txn) -> str:
    """Create a balanced journal entry (and any schedule) for a transaction.

    Returns the new journal_entry id. Raises if the entry does not balance.
    """
    raise NotImplementedError("skeleton: posting not implemented yet")
