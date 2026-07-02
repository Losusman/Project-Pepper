# 01 — Architecture

Three layers: **Senses → Brain → Ledger**. Data flows one way; corrections flow
back through a controlled path (never by editing history).

## The three layers

```
┌──────────────────────────────────────────────────────────────────────────┐
│  1. DATA / INGESTION  (the Senses)                                         │
│     bank aggregator (PSD2) → webhook + poller → raw_transactions (immutable)│
└──────────────────────────────────────────────────────────────────────────┘
                                   │
                                   ▼
┌──────────────────────────────────────────────────────────────────────────┐
│  2. COGNITIVE  (the Brain)                                                 │
│                                                                            │
│   normalize ── clean string ──► vendor                                     │
│                                   │                                        │
│                                   ▼                                        │
│            ┌── Memory Bus (Redis) ──► hit? use rule_id ──┐                 │
│            │        miss                                 │                 │
│            ▼                                             │                 │
│         Mesh (Postgres) ──► bound? use rule_id ──────────┤                 │
│            │ unknown                                     │                 │
│            ▼                                             │                 │
│        Navigator (AI) ─ classify ─► rule_id + confidence │                 │
│            │  confident?  yes ─► write back to Mesh+Bus ─┘                 │
│            │              no  ─► HUMAN REVIEW QUEUE (no posting)            │
│            ▼                                                                │
│        the Mind (rule library) ── resolves rule_id ─► posting template     │
└──────────────────────────────────────────────────────────────────────────┘
                                   │
                                   ▼
┌──────────────────────────────────────────────────────────────────────────┐
│  3. LEDGER  (the Output)                                                   │
│     posting template (+ VAT split, + schedule) → balanced journal entry    │
│     → journal_entries / journal_lines → schedules → reports (P&L, BS)      │
│     every step writes to the audit_log                                     │
└──────────────────────────────────────────────────────────────────────────┘
```

## The transaction lifecycle (the one flow that matters)

1. **Ingest** — aggregator sends a transaction (webhook); poller backfills gaps.
   Store it verbatim in `raw_transactions`. Never mutate this row.
2. **Dedupe** — compute an idempotency key; drop if already seen.
3. **Normalize** — strip noise from the bank string → resolve to a `vendor`.
4. **Resolve rule** — Memory Bus → Mesh → Navigator (in that order).
5. **Gate** — confident match → continue; otherwise → human review queue (stop).
6. **Post** — the Mind's posting template + the amount → a **balanced** journal
   entry (multi-line), with VAT split, and any **schedule** legs created.
7. **Verify** — assert Σdebits == Σcredits for the entry; else flag error.
8. **Record audit** — raw → normalized vendor → rule chosen (and by whom/what) →
   final entry. This trail is read-only.
9. **Report** — P&L / Balance Sheet / Trial Balance recompute from the ledger.

Scheduled (deferral) legs are posted later by a scheduler that walks pending
`schedule_legs` as each period arrives.

## Where each piece lives

| Concern                 | Layer      | Code                              |
|-------------------------|------------|-----------------------------------|
| Bank feed, webhook      | Senses     | `pepper/ingestion/`               |
| Clean string → vendor   | Brain      | `pepper/normalization/`           |
| Load/validate rules     | Brain      | `pepper/mind/`                    |
| Vendor→rule bindings    | Brain      | `pepper/mesh/`                    |
| Hot cache               | Brain      | `pepper/memory_bus/`              |
| AI classification       | Brain      | `pepper/navigator/`               |
| Post / VAT / schedules  | Ledger     | `pepper/ledger/`                  |
| P&L / BS / TB           | Ledger     | `pepper/reporting/`               |
| Audit, corrections, enc.| Cross-cut  | `pepper/governance/`              |
| Lifecycle wiring        | Cross-cut  | `pepper/orchestrator/pipeline.py` |

## Key invariants (enforced everywhere)

- **Immutability:** `raw_transactions` and posted journal entries are never
  edited. Corrections happen by reversal + repost (see governance).
- **Balance:** no journal entry is committed unless debits == credits.
- **No-guess:** no posting happens without a resolved `rule_id`. Unknowns wait.
- **Traceability:** every entry can answer "why was this booked this way?".
- **Tenant isolation:** every row is scoped to a tenant.
