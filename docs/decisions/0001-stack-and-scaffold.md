# ADR 0001 — Initial stack & scaffold

- **Status:** Proposed (provisional — open for the founder to veto)
- **Date:** 2026-06-23

## Context

We are standing up the skeleton for Pepper before writing any logic. We need a
default stack so the scaffold is concrete, while keeping it cheap to change
(everything is stubs).

## Decision (provisional)

- **Language/runtime:** Python 3.11+.
- **API framework:** FastAPI (+ Uvicorn) — good fit for webhooks + async I/O.
- **Ledger DB:** PostgreSQL (via SQLAlchemy + Alembic migrations).
- **Memory Bus:** Redis.
- **Navigator (AI):** Anthropic Claude, classification-only, via the `anthropic`
  SDK. Default model id `claude-opus-4-8`; output gated by a confidence threshold.
- **Encryption:** `cryptography` for token encryption at rest.

## Why Python (over Node)

- First-class Anthropic SDK + the strongest data/typing ecosystem for the
  Navigator and for rule validation.
- Pydantic gives us strict, declarative validation for the rule and transaction
  schemas — directly useful for the deterministic core.
- The GAMMA design notes listed Python/FastAPI first; no strong reason to deviate.

Node/TypeScript remains a legitimate alternative (one language across a future
frontend). This ADR can be revisited before any real code is written.

## Consequences

- Backend scaffold uses Python package layout (`backend/pepper/...`).
- Nothing is installed yet; `pyproject.toml` declares intent only.
- If we switch to Node, ~30 stub files are rewritten — low cost at this stage.

## Still open (NOT decided here)

- Bank aggregator (TrueLayer / Tink / GoCardless / Salt Edge).
- Hosting / region, CI, frontend framework.
- Multi-currency & reverse-charge VAT scope for beta.
