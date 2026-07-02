"""Database schema (skeleton).

Intended SQLAlchemy models for the tables described in docs/06-data-model.md.
Listed here as a checklist; concrete table classes + Alembic migrations come once
the data model is agreed.

Ingestion:    bank_connections, bank_accounts, raw_transactions
Normalization:vendors, vendor_aliases, normalized_transactions
Mesh:         mesh_bindings, account_role_map
Mind mirror:  rules, chart_of_accounts
Ledger:       journal_entries, journal_lines        (Σdebit == Σcredit per entry)
Deferrals:    schedules, schedule_legs
Governance:   audit_log (append-only), review_queue, corrections
(Later):      accounting_periods (open|closed) for month/year-end locking

Conventions: uuid PKs, tenant_id on every row, created_at/updated_at, money as
integer minor units + currency code (never floats).
"""

# Table classes are defined once ADR 0001 (stack) is confirmed.
