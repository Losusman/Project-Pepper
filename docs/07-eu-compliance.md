# 07 — EU compliance notes (VAT, PSD2, audit, residency)

These are the EU-specific realities that shape the backend. Not legal advice —
flagging the surface so we design for it early instead of retrofitting.

## PSD2 / Open Banking — AISP vs PISP (a big early decision)

Accessing bank data in the EU is regulated under **PSD2**. Two roles matter:

- **AISP** (Account Information Service Provider) — *read* account data. This is
  all Pepper needs.
- **PISP** (Payment Initiation Service Provider) — *move* money. Pepper
  deliberately does **not** do this (see [03-boundaries.md](03-boundaries.md)).

Two ways to operate as an AISP:

1. **Ride an aggregator's licence** (TrueLayer, Tink, GoCardless, Salt Edge act
   as the regulated AISP; Pepper consumes their API). Fastest path; no licence of
   our own. **Recommended for beta.**
2. **Become a licensed AISP** ourselves — slow, expensive, later (if ever).

Because we never touch payment initiation, we avoid the heavier PISP regime
entirely. This is a direct payoff of the "no money movement" boundary.

Implications for the build:
- **Consent lifecycle:** PSD2 consents expire (often ~90 days) and must be
  re-confirmed. `bank_connections.consent_expires_at` + a re-consent flow.
- **SCA** (Strong Customer Authentication) is handled by the aggregator's link
  flow; we just host the redirect/callback.

## VAT — more than a simple split

The "net + VAT" split is the easy case. The EU has cases a naive splitter gets
wrong:

- **Standard domestic VAT:** Dr expense (net) / Dr VAT input (vat) / Cr bank
  (gross). The common path.
- **Reverse charge (cross-border B2B):** e.g. buying SaaS from an Irish entity
  into another member state. The buyer accounts for VAT on *both* sides — a
  notional Dr VAT input / Cr VAT output, **no cash VAT**. The bank line is the
  net. This is a *different posting shape*, so it is a **different rule / VAT
  treatment**, not a tweak.
- **Exempt / zero-rated / out-of-scope:** no VAT lines at all.
- **OSS / MOSS:** relevant for cross-border B2C sales (more a revenue-side
  concern; note for later).

Design choice: model VAT as a **`treatment`** on the rule
(`standard` | `reverse_charge` | `exempt` | `zero_rated` | `out_of_scope`) plus a
`rate_profile`. The posting template's lines differ per treatment. See
[`the_mind/vat/vat_profiles.example.json`](../the_mind/vat/vat_profiles.example.json).

VAT **registration thresholds** and rates vary by country → keep rates in data,
keyed by country + date (rates change).

## Audit & retention

- Immutable `audit_log` answering "why booked this way" for every entry.
- Bookkeeping retention obligations vary by member state (commonly 7–10 years) —
  plan for long-lived, exportable records.

## Data protection & residency (GDPR)

- Bank data is highly sensitive personal/financial data. **Encrypt at rest**
  (`PEPPER_ENCRYPTION_KEY`), encrypt in transit, minimise what we store.
- Prefer **EU-region** hosting and an EU data-residency posture from day one.
- Right to erasure vs. accounting retention obligations will conflict — design a
  policy (e.g. pseudonymisation) rather than hard-deleting ledgers.

## Open questions

- Which aggregator? (coverage of target countries, sandbox quality, pricing) —
  this gates real bank testing.
- Functional currency & FX revaluation policy under IAS 21 for multi-currency
  tenants.
- Is reverse-charge VAT in scope for the first beta, or do we restrict beta to
  domestic-VAT vendors to keep the Mind small?
