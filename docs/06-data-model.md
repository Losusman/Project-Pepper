# 06 — Data model (draft)

Postgres is the Ledger's source of truth. This is the **intended** schema, drawn
as tables + key columns. It is a draft to react to, not a migration. The actual
`CREATE TABLE`s will live in `backend/pepper/db/` once we agree on this.

Conventions: every table has `id` (uuid), `tenant_id` (uuid, FK), `created_at`,
`updated_at`. Money is stored as **integer minor units** (cents) + a currency
code — never floats.

## Ingestion

**bank_connections** — one per linked bank, via the aggregator.
`provider`, `provider_connection_id`, `status`, `access_token_encrypted`,
`consent_expires_at`.

**bank_accounts** — accounts under a connection.
`connection_id`, `iban_masked`, `currency`, `provider_account_id`.

**raw_transactions** — *immutable*, exactly as received.
`bank_account_id`, `provider_txn_id`, `payload_json`, `received_at`,
`idempotency_key` (unique per tenant). Nothing downstream mutates this.

## Normalization

**vendors** — normalised counterparties (see mesh spec for global-vs-tenant Q).
`display_name`, `canonical_key`, `kind` (e.g. saas, payroll, bank_fee).

**vendor_aliases** — messy strings → vendor.
`vendor_id`, `raw_pattern`, `match_type` (exact|prefix|regex).

**normalized_transactions** — cleaned view of a raw txn.
`raw_transaction_id`, `vendor_id`, `amount_minor`, `currency`, `booked_at`,
`description_clean`, `dedupe_key`.

## The Mesh

**mesh_bindings** — Vendor → Rule (the relationship).
`vendor_id`, `rule_id`, `rule_version`, `status` (active|proposed|superseded),
`source` (navigator|human), `confidence`, `created_by`, `superseded_by`.

**account_role_map** — per tenant: rule role → concrete account.
`rule_id`, `account_role`, `account_id`.

## The Mind (mirror)

The Mind lives as files in `the_mind/`. We keep a **read-only mirror** in the DB
for joins/integrity:

**rules** — `rule_id`, `version`, `vendor_type`, `definition_json`, `is_active`.
**chart_of_accounts** — `code`, `name`, `type` (asset|liability|equity|income|
expense), `ifrs_tag`, `parent_id`.

## The Ledger (double-entry, header + lines)

**journal_entries** — the header.
`entry_no`, `booked_at`, `description`, `source_kind`
(bank|schedule|correction), `source_ref`, `rule_id`, `rule_version`, `status`
(posted|reversed), `reverses_entry_id`.

**journal_lines** — the legs (≥2 per entry; can be >2 for VAT etc.).
`entry_id`, `account_id`, `debit_minor`, `credit_minor`, `currency`.
Invariant: `Σ debit_minor == Σ credit_minor` per `entry_id`.

> Header+lines (not a flat `txn_id, account, debit, credit`) is deliberate: a
> single economic event can need 3+ lines (expense + VAT input + bank).

## Deferrals / schedules

**schedules** — created when a rule has a schedule block.
`origin_entry_id`, `rule_id`, `method`, `periods`, `unit`, `start_on`,
`net_minor`, `status`.

**schedule_legs** — one row per future period.
`schedule_id`, `period_index`, `due_on`, `amount_minor`, `status`
(pending|posted), `posted_entry_id`. A worker posts these as periods arrive; the
final leg absorbs rounding so legs sum exactly to `net_minor`.

## Governance

**audit_log** — *append-only*. `event`, `subject_type`, `subject_id`,
`actor` (system|navigator|user:<id>), `detail_json`, `at`. Captures
raw → vendor → rule decision → entry for every transaction.

**review_queue** — transactions awaiting a human.
`normalized_transaction_id`, `reason` (no_match|low_confidence|new_vendor),
`status`, `resolved_by`, `resolution`.

**corrections** — links original → reversal → replacement.
`original_entry_id`, `reversal_entry_id`, `replacement_entry_id`, `reason`,
`retroactive` (bool), `actor`.

## Open modelling questions

- Multi-currency: store FX rate per line? functional-currency revaluation table?
- Are `vendors` global or per-tenant? (affects unique keys) — see mesh spec.
- Period locking: a `accounting_periods` table with `open|closed` for month/year
  end closes (so closed periods reject new postings).
