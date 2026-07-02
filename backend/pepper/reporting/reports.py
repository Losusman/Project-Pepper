"""Reporting (skeleton) — Layer 3 output, the Founder's View.

Read-only aggregations over the ledger. All reconstructable from journal_lines;
no separate state. Real-time targets (materialized views / cached aggregates)
come later — correctness first.

  - trial_balance(period)      -> sum of debits/credits per account
  - profit_and_loss(range)     -> income & expense accounts over a date range
  - balance_sheet(as_of)       -> assets, liabilities, equity at a point in time
"""


def trial_balance(tenant_id, as_of):
    raise NotImplementedError("skeleton: trial balance not implemented yet")


def profit_and_loss(tenant_id, date_from, date_to):
    raise NotImplementedError("skeleton: P&L not implemented yet")


def balance_sheet(tenant_id, as_of):
    raise NotImplementedError("skeleton: balance sheet not implemented yet")
