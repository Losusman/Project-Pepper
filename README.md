# Pepper

Real-time, IFRS-compliant bookkeeping that connects directly to a business's
bank account and keeps the books continuously — not at month-end. The bet:
**accounting must be 100% deterministic, so the AI is a navigator, never an
author.** The AI reads a vendor and *chooses* a human-authored rule; it never
invents a journal entry. If it has no confident match, it asks a human.

> Status: **skeleton only.** This repository currently contains structure,
> contracts, documentation, and example data. There is **no implementation yet**
> and nothing has been installed or run. Every file is a draft open to revision.

---

## The core idea: a vendor-wise mesh (not transaction-wise)

Most tools categorise one transaction at a time. Pepper categorises **vendors and
relationships once**, then every future transaction from that vendor flows
automatically.

Example — *Adobe annual subscription, paid up front*:

- One month is recognised as **expense**
- The remaining eleven months sit in **prepayment** (an asset)
- The bank is **credited** for the full amount
- Each subsequent month, a slice moves from prepayment → expense automatically

So a Pepper "rule" is not a 2-line debit/credit map. It is a **posting template**
that can emit a multi-line opening entry *plus a schedule* of future entries. See
[docs/04-the-mind-spec.md](docs/04-the-mind-spec.md).

---

## How to read this repo (suggested order)

1. [docs/00-vision.md](docs/00-vision.md) — what Pepper is and the core bet
2. [docs/02-glossary.md](docs/02-glossary.md) — Mind, Mesh, Navigator, Memory Bus (read this early; the words are load-bearing)
3. [docs/01-architecture.md](docs/01-architecture.md) — the three layers and the transaction lifecycle
4. [docs/03-boundaries.md](docs/03-boundaries.md) — what Pepper will and will **not** do
5. [docs/04-the-mind-spec.md](docs/04-the-mind-spec.md) — how IFRS rules + schedules are modelled
6. [docs/05-the-mesh-spec.md](docs/05-the-mesh-spec.md) — the vendor-wise graph
7. [docs/06-data-model.md](docs/06-data-model.md) — database tables
8. [docs/07-eu-compliance.md](docs/07-eu-compliance.md) — VAT, PSD2/AISP, audit, residency
9. [docs/decisions/](docs/decisions/) — architecture decision records (ADRs)

---

## Repository map

```
Project Pepper/
├── docs/              # The thinking. Start here.
├── the_mind/          # Deterministic IFRS knowledge base — DATA, human-authored.
│                      #   Chart of accounts, rule templates, VAT profiles.
├── backend/           # The service (Python / FastAPI). STUBS ONLY for now.
│   └── pepper/
│       ├── ingestion/      # 1. Pull raw bank data (PSD2 aggregator, webhooks, poller)
│       ├── normalization/  # 2. Clean messy bank strings -> a vendor
│       ├── mind/           # 3a. Load + validate the_mind/ data into typed objects
│       ├── mesh/           # 3b. Vendor -> relationship -> rule bindings (per tenant)
│       ├── memory_bus/     # 3c. Hot cache over the mesh (vendor_id -> rule_id)
│       ├── navigator/      # 3d. AI classifier: unknown vendor -> proposed rule_id
│       ├── ledger/         # 4. Posting, VAT split, deferral schedules, balance check
│       ├── reporting/      # 5. Trial balance, P&L, balance sheet
│       ├── governance/     # 6. Audit log, corrections (reverse+repost), encryption
│       ├── orchestrator/   # The pipeline that wires it all together
│       └── db/             # Schema + migrations
└── infra/             # Deployment, later.
```

> Some modules are represented by a single representative stub for now; the full
> intended breakdown lives in the docs. Nothing here is wired together yet.

---

## What is intentionally NOT here yet

- No business logic (every function raises `NotImplementedError` or is `...`).
- No dependencies installed; no database; no secrets.
- No chosen bank aggregator, no chosen hosting, no CI.
- The Chart of Accounts and rule library are **examples** to show the format —
  the real Mind is authored by the founder (accounting owner).

These are open decisions. See the project conversation / ADRs.
