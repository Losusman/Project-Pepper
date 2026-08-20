# Pepper → ERP: the pivot plan

*Written 2026-08-20, against the repo at `e66abd4` and Rillet's shipped product as
researched the same day. Claims about Pepper are verified against the code; claims about
Rillet come from their site and 2026 third-party reviews.*

---

## 1. The thesis

The pivot is **not a rebuild**. Rillet's core pitch — an automated general ledger that
generates audit-ready books from source systems — is the thing Pepper already is. What
Pepper lacks is everything *around* the brain: an API, a UI, users, and four accounting
capabilities an ERP cannot ship without.

What we have that Rillet does not:

| Pepper's edge | Why it matters commercially |
|---|---|
| **Deterministic core, models as clerks** | Rillet's Aura *drafts* journal entries with an LLM behind approval gates. Pepper's LLM cannot post at all — the entry comes from a rule with a paragraph citation. "The AI cannot hallucinate a journal entry" is a cleaner audit story than "a human approves the AI's entries". |
| **Hash-chained journal + decision records** | Every entry answers *why* with a standard and paragraph. Rillet's audit trail is conventional. |
| **Evidence discipline / suspense** | Pepper refuses to guess and asks. Competitors auto-categorise and let errors flow. The queue-of-questions is a feature auditors will love. |
| **IFRS-native** | Rillet is ASC 606 / US mid-market. The UK/EU SME market runs on IFRS-adjacent standards and files VAT. Almost nobody serves it above Xero-grade and below NetSuite-grade. |
| **Bank-feed-first** | Rillet assumes a CRM/billing stack feeding it. A real SME's source of truth is its bank feed. Pepper was built for exactly that. |
| **WhatsApp clerk** | Rillet's floor is ~51 employees — companies with a finance team in the product. Pepper's human loop works for a founder with *no* finance team, on their phone. That is the underserved segment. |

**Positioning in one line:** *audit-grade IFRS books for SMEs that don't have a finance
team* — under Rillet's customer floor, above Xero's accounting depth.

---

## 2. Rillet's feature set vs Pepper, categorised

Sources: [rillet.com](https://www.rillet.com/product/multi-entity-accounting-consolidation),
[ERP Research review](https://www.erpresearch.com/en-us/rillet),
[ERP Scorecard 2026 review](https://erpscorecard.com/erp-systems/rillet).
Rillet's own named gaps: no inventory, no manufacturing, no purchase orders / three-way
matching, procurement is a vendor list only, young audit track record.

### IMMEDIATE — engine has it, expose it through the API/UI

| Rillet feature | Pepper state |
|---|---|
| General ledger, FX + intercompany journals | `ChainedLedger` — stronger: refuses unattributed entries, hash-chained. (Intercompany journals themselves: Stage 8.) |
| Cash reconciliation, automated matching | `fer/reconciliation.py` — proof with the gap explained; transfer pairing; balance ties |
| Fixed assets | Asset register + depreciation + **disposal engine heard in the feed** + IAS 16.73 note |
| Prepaid expense schedules | Prepayment engine + Temporal Register release |
| Accruals | Temporal Register + close tick |
| Revenue recognition schedules | IFRS 15 contract engine + deferred income release (see NEEDS WORK for the billing link) |
| Close management | `close()` — steps, invariants, **material suspense blocks the close**, seal + RFC 3161 |
| Audit-ready drill-down | journal ↔ decisions join; T-accounts (`movements.py`) tie opening→movements→closing to the GL |
| Financial statements | P&L, SOFP, nature note, IAS 1 compliance, audit pack |
| Leases / loans / mortgages | Full lifecycle — Rillet has no lease module at all |

### MANDATORY — must be built; the ERP claim fails without them

| Gap | What it takes |
|---|---|
| **API layer** | FastAPI (or similar) over the `Pepper` class. Read endpoints are a week; write endpoints reuse `resolve_suspense`, `dispose_asset`, `recognise_lease`, `close`. Everything already refuses unattributed writes — the API just carries user identity into the decision record. |
| **Web UI** | The frontend build. `docs/MAP.md` §9 lists the screens; suspense queue first. |
| **Auth, users, roles** | Nothing exists. Needs users, sessions, role gates on write endpoints, user id stamped into every decision record. |
| **IAS 7 cash flow statement** | **Verified absent — zero references in the engine.** Indirect method is now buildable cheaply: `movements.py` already types every journal movement (addition/payment/interest/disposal…), which is exactly the classification a cash flow needs. |
| **AR invoicing** | Pepper *captures* invoices; it cannot *create/send* one. Needs customer register, invoice numbering, PDF + email out, dunning. Settlement of the resulting receivable already works. |
| **AP approvals + payment run** | Bill capture exists (email + PDF). Needs an approval chain and a **payment file export** (Bacs/SEPA). Not payment execution — see NOT-BUILD list. |
| **Live bank feeds** | CSV dialects today. UK open banking via TrueLayer/GoCardless writing the same `Txn` shape the dialects produce. The two-phase ingest (`ingest_accounts`) already handles multi-account arrival. |
| **VAT / MTD** | `vat.py` is 17 lines. UK SME table stakes: VAT computation from the ledger, MTD return filing. The corpus already carries `vat_treatment` — the engine just never consumed it. |
| **Multi-entity consolidation** | Rillet ships this in base. Pepper has per-entity roots and `bind_entity` but no eliminations and no CTA (IAS 21.39–47). Stage 8. |
| **Budget vs actuals + flux** | Reporting parity. Flux is cheap once T-accounts exist (period-on-period per movement type). Budgets need a budget object — small. |

### NEEDS MORE WORK — partial; here is exactly the work

| Area | Have | Missing |
|---|---|---|
| Multi-currency | IAS 21 gate (Q2-before-Q1), FX accounts, monetary retranslation at close, `MissingRate` halts | Presentation-currency translation for consolidation (21.39), a dated/sourced rate feed (the `GiltCurve` pattern, applied to FX), more rails |
| Multi-entity runtime | One root per entity; harness proves isolation | One *service* serving many roots; entity switcher; per-entity permissions; the transfer ladder's "two businesses never transfer" rule needs an **intercompany** event type as the sanctioned exception, with elimination pairs |
| IFRS 15 → billing | Five-step contract engine, verbatim pack, deferred release | Contracts must be *created from* invoices/Stripe subscriptions instead of declared by hand; usage-based schedules |
| Payroll | Rails detect wages; person guard keeps names off models | A payroll-provider journal import (Gusto/Rippling equivalents for UK: e.g. Staffology/PayFit) mapping gross-to-net into the ledger. **888 Net wages rows — the single largest unresolved category in the corpus — land here** |
| State store | JSON files, atomic enough for one writer | Concurrency story for a multi-user web app: file locks short-term, SQLite/Postgres behind the same interfaces after (db/ is a 20-line skeleton — greenfield) |
| Documents | Email ingestion, raw store, PDF text | Attach-to-transaction UX; retention policy |
| SaaS metrics | Revenue data once IFRS 15 contracts flow | The metrics layer itself (ARR/MRR waterfalls, churn) — compute over contracts, no engine change |

### FUTURE — nice to have, deliberately not now

- **Payment execution** — regulated territory (safeguarding, PSD2 agency). Ship payment *files*, then partner (Modulr/Wise API) when there's revenue to justify compliance.
- **Inventory / manufacturing / POs / 3-way match** — *Rillet doesn't have these either.* Not a competitive gap; skip until a customer segment demands it.
- **Hedge accounting** — already deferred by decision.
- **Multi-GAAP dual books** (IFRS + US GAAP side by side).
- **AI flux commentary** — clerk pattern: narrate the variance, never post. Cheap and flashy once flux exists.
- **Accountant/partner portal**, third-party API.

---

## 3. The stages

Tiny, testable, in the build-verify-commit rhythm. Each has an exit test.

| Stage | Build | Exit test |
|---|---|---|
| **0 — API spine** | FastAPI read-only over `Pepper`: snapshot, journal+decisions, suspense, statements, t-accounts, registers. OpenAPI schema for the frontend dev. Localhost. | `GET /api/snapshot` serves the live root; frontend dev unblocked with MAP.md + OpenAPI |
| **1 — Read-only books UI** | Dashboard, ledger with decision drill-down, statements, T-accounts, asset + lease registers | Every figure on screen traces to a journal hash; **zero client-side computation** |
| **2 — The working queue** | Suspense/review/halts screens; resolve with clerk-candidate + confirm (the `gateway.py` interaction, in the browser); disposal shortlists | An item parked by the engine is resolved from the browser and posts, attributed |
| **3 — Ingestion UX + live feeds** | Upload→dialect→run with streamed results; then TrueLayer sandbox adapter emitting the same `Txn` shape | Connect sandbox bank; rows flow; transfers pair across accounts |
| **4 — AR** | Customer register, invoice create/send, receivable aging, dunning; Stripe subscriptions → IFRS 15 contracts | Invoice out → receivable → bank receipt auto-settles → deferred income releases on schedule |
| **5 — AP** | Bill inbox (email capture exists) → approval chain → Bacs/SEPA export → feed settlement | Bill arrives by email, approved by role, exported, settled by the feed |
| **6 — Close cockpit** | Checklist UI over `close()`; **IAS 7 cash flow** (indirect, off movement types); **VAT return**; flux analysis | One click: P&L, SOFP, cash flow, VAT summary, seal — or the named blocker |
| **7 — Tenancy & controls** | Users, roles, approval gates; state behind lockable interfaces (SQLite/Postgres migration) | Two users, different roles; every write carries user + decision id |
| **8 — Multi-entity & consolidation** | Entity switcher; intercompany event + elimination pairs; CTA (IAS 21.39); group statements | Two-entity group consolidates with eliminations and CTA; drill-down reaches the source entity's journal |
| **9 — Metrics & FP&A** | ARR/MRR from contracts, budget vs actual, dashboards, AI flux commentary (narrates, never posts) | The dashboard Rillet sells, on IFRS numbers |

Stages 0–2 are the demo. Stages 0–6 are a sellable single-entity product for a UK SME.
Stage 8 is where the Rillet head-to-head begins.

---

## 4. Hard truths, so nobody discovers them later

1. **There is no API and no UI.** The entire "operating system" is greenfield. The engine
   is the moat; the wrapper is the work.
2. **No cash flow statement.** An ERP cannot ship without IAS 7. Verified absent; the
   movement typing makes it cheap now — but it's a real build.
3. **State is JSON files with one writer.** Fine for the demo, not for two concurrent
   users. The migration path exists (interfaces are narrow) but it's Stage 7 work.
4. **Payment execution is regulated.** Export files first. Anyone promising in-app
   payments before that is promising a compliance program.
5. **VAT is a skeleton.** For the UK wedge it's mandatory, not optional.
6. **Rillet's floor is our ceiling** — they start at ~51 employees; we win below it
   first. Competing head-on for mid-market before Stage 8 (consolidation) loses.
