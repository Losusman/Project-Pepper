# Pepper

Real-time, IFRS-compliant bookkeeping that connects to a business's bank account,
payment processors and invoice mail, and keeps the books continuously — not at
month-end. The bet: **accounting must be 100% deterministic, so the AI is a
navigator, never an author.** The LLM reads facts (vendor identity, invoice
fields); human-authored rules decide; if nothing is proven, the engine parks the
item and asks. It never invents a journal entry.

> Status: **implemented prototype** — zero runtime dependencies (Python stdlib
> only), 39 regression tests, proven on a 6,567-row real bank statement end to
> end (reconciled to the penny). Not yet a hosted product: single-tenant CLI,
> deployment/UI are the next stage.

## How a bank line becomes a journal entry

```
bank feed (csv/tsv/xlsx dialect packs)
  -> normalizer (signed amounts, rails, balance walk, injection screen)
  -> Bank Protocol Router (fees/interest/transfers NEVER become vendors)
  -> FER detectors (23 founder-editable events, evidence tiers - no percentages)
  -> Obligation Engine (lifecycle over instrument; unproven -> Suspense + ask)
  -> journal engine (HMAC-chained, decision-attributed, append-only)
  -> invariants (14) -> close seal -> RFC 3161 + git anchor
```

Everything unproven parks in **Suspense** — the books stay complete and the bank
always reconciles, but a material open question **blocks the period close**.
Corrections are chained **reversals**; nothing is ever edited or deleted.

## The organs

- **the_mind/** — the knowledge, as files the founder edits: IFRS principle packs
  (IAS 16, IFRS 15 verbatim), the event taxonomy, bank dialect packs, the global
  vendor library. Editing a rule is editing a Markdown file.
- **Vendor mesh** — counterparties learned once, canonicalised across string
  variants, enriched with context (country/rail/amount), split into facets
  ("which Amazon is this?"), with an identity evidence ladder: INFERRED ->
  CORROBORATED -> PROVEN -> LOCKED.
- **IFRS 15 Revenue Contract Engine** — the five-step model on contracts, never
  on bank credits. Deferred income schedules release at close via the Temporal
  Register. Processor batches (Stripe/PayPal) itemize per customer through
  per-processor clearing accounts; the payout is never revenue.
- **Email-in** — every tenant gets an unguessable invoice address; outbound
  copies become contracts/receivables, supplier forwards become payables.
- **The corroboration triangle** — email invoice <-> processor record <-> bank
  settlement: three independent witnesses upgrade evidence deterministically;
  matched drafts capture themselves.
- **Sealed books** — journal, decisions and events are separate HMAC chains under
  a DPAPI-protected root key; a completeness invariant ties journal<->decisions
  1:1; closes are sealed and externally anchored (only a 32-byte hash ever leaves
  the machine).

## Quickstart

```
py tests/test_core.py                       # the regression suite
py backend/pepper/main.py status            # the live books
py backend/pepper/main.py ingest <bank.csv|.xlsx>
py backend/pepper/main.py suspense          # what the engine is ASKING
py backend/pepper/main.py close 2026-07-31  # blocks on material open questions
py backend/pepper/main.py register          # per-transaction CSV from the chains
py backend/pepper/main.py reconcile <stmt>  # balance PROOF with the gap explained
```

Integrations: `stripe-sync` (restricted read-only key) or `serve` (Connect OAuth
+ webhooks, behind your TLS proxy), `paypal-sync`, `email-mint`/`email-in`/
`email-confirm`, `corroborate`. Run `py backend/pepper/main.py` for the full
command table.

## Keys & portability

The root key lives DPAPI-encrypted in `.pepper.secret` (bound to this Windows
account) or in `PEPPER_HMAC_KEY`. On any other runtime the engine **fails closed**
with the recovery path: `key-export` on the original machine -> password manager
-> `PEPPER_HMAC_KEY` (or `key-import`) elsewhere. API keys live in the encrypted
store (`secure-keys`); OAuth tokens are sealed (encrypt-then-MAC) at rest.

**Security posture.** The local API accepts loopback or configured proxy Host values,
checks POST Origin, requires JSON POST bodies, and limits request bodies to 36 MB. The
root HMAC key is separate from sealing and off-Windows key-store keys; `.pepper.secret`
and `.pepper.keys` are created with mode `0600` on non-Windows systems.

## Data layout

- `books/` + `seals/` — the DEMO tenant's chained books, deliberately tracked:
  git history is part of the external anchoring design. Real client tenants use
  their own root directory outside this repo (`Pepper(root)` takes any path).
- `data/` — real bank exports and client files. **Gitignored.**
- Secrets (`.pepper.secret`, `.pepper.keys`, `*Key*.txt`, exported hex, OAuth
  connections) — gitignored; verify any time with `git check-ignore`.
- `output/` — regenerable test reports. Gitignored.

## Docs

`docs/` holds the original design specs (01-vision through 09) — the intent they
describe is now largely implemented; where old docs and code disagree, the code
and its tests are the truth. The permanent verification story lives in
`tests/test_core.py`: every scar this project has earned is a named test.
