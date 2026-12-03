# Pepper

Real-time bookkeeping under **IFRS for SMEs** for small businesses: bank statements,
payment processors and invoice mail go in, and the books are kept continuously, not at
month-end. The bet: **accounting must be 100% deterministic, so the AI is a
navigator, never an author.** The LLM reads facts (vendor identity, invoice
fields); human-authored rules decide; if nothing is proven, the engine parks the
item and asks. It never invents a journal entry.

> Status: **local prototype.** It runs on one Windows PC, its web API binds to
> 127.0.0.1 only, and it is not hosted anywhere. The engine core is Python standard
> library; a few features use outside packages (see `pyproject.toml`). Every test
> suite in `tests/` passes on the development machine (3 December 2026): 223 tests in
> the main suite, over 300 in all. CI on GitHub Actions is written
> (`.github/workflows/ci.yml`) and has not yet run. What has to happen before hosting is
> in `docs/PRODUCTION-PLAN.md`.

## Project map (current)

- **How to launch it.** Two supported ways:
  - The desktop app: `Demo/Pepper.lnk` (or `py Demo/launch_pepper.py`). It serves the
    newest run under `Demo/Testing Result/` on port 8790 and shows it in its own window.
  - The engine's web API over the books in this folder:
    `py backend/pepper/main.py api 8790` (read-only unless `--writes` is given), then
    open http://127.0.0.1:8790.
- **The app's screens:** `frontend-display/` is the active frontend. `pepper-demo/` is an
  unused earlier prototype with its own repository; it is not part of this one.
- **Latest pilot:** `Demo/Testing Result/pilot_jan6_20261203_134510` - Pro Test 5,
  January 2025, four companies, 435 bank rows. Every bank account tied. None of the four
  closed January: three stopped on material open questions in Suspense, one on money
  stranded in transit because an account feed was missing. The live books in this folder
  were not touched by the run.
- **What is verified** (each has named tests in `tests/`, and the pilot exercised the
  first four):
  - double entry that refuses unbalanced entries, in HMAC-chained journal and decision
    records whose tampering is detected;
  - bank events (fees, interest, transfers) kept apart from supplier payments;
  - unproven rows parked in Suspense, and a close that refuses while material questions
    are open;
  - strict period order: a month cannot be posted while the one before is open, and the
    refusal survives a restart;
  - the IFRS 15 five-step contract engine, fixed assets, leases under IFRS for SMEs,
    foreign currency translation and retranslation;
  - cost-function classification (cost of sales, selling, admin) and its review;
  - bounded waiting on model providers, and the app's structure (one stylesheet, scripts
    that parse);
  - Stripe, PayPal, email-in and WhatsApp flows, against fakes only (none is hosted).
- **What is not finished:** see `docs/PRODUCTION-PLAN.md` (crypto boundary, CI,
  crash-safe storage, everything needed before hosting) and `docs/MATURITY.md` (which
  packages are real, partial or still skeletons).
- **January pilot findings:** `docs/analysis/JANUARY-PILOT-2026-12-03.md` (root causes for
  the 68 open rows and the two wrong postings; fixes await approval).

## How a bank line becomes a journal entry

```
bank statement (csv/tsv/xlsx dialect packs)
  -> normalizer (signed amounts, rails, balance walk, injection screen)
  -> Bank Protocol Router (fees/interest/transfers NEVER become vendors)
  -> FER detectors (30 founder-editable events, evidence tiers - no percentages)
  -> Obligation Engine (lifecycle over instrument; unproven -> Suspense + ask)
  -> journal engine (HMAC-chained, decision-attributed, append-only)
  -> close invariants -> close seal -> RFC 3161 + git anchor
```

Everything unproven parks in **Suspense** — the books stay complete and the bank
always reconciles, but a material open question **blocks the period close**.
Corrections are chained **reversals**; nothing is ever edited or deleted.

## The organs

- **the_mind/** — the knowledge, as files the founder edits: IFRS principle packs
  (IAS 1, IAS 2, IAS 16, IAS 38, IFRS 15, IFRS 16), the event taxonomy, bank dialect
  packs, the global vendor library. Editing a rule is editing a Markdown file.
- **Vendor mesh** — counterparties learned once, canonicalised across string
  variants, enriched with context (country/rail/amount), split into facets
  ("which Amazon is this?"), with an identity evidence ladder: INFERRED ->
  CORROBORATED -> PROVEN -> LOCKED.
- **IFRS 15 Revenue Contract Engine** — the five-step model on contracts, never
  on bank credits. Deferred income schedules release at close via the Temporal
  Register. Processor batches (Stripe/PayPal) itemize per customer through
  per-processor clearing accounts; the payout is never revenue.
- **Email-in** — every tenant gets an unguessable invoice address; outbound
  copies become contracts/receivables, supplier forwards become payables. Mail
  arrives through a signed webhook that needs a hosted endpoint; today a message is
  fed by hand (`email-in <msg.json>`).
- **The corroboration triangle** — email invoice <-> processor record <-> bank
  settlement: three independent witnesses upgrade evidence deterministically;
  matched drafts capture themselves.
- **Sealed books** — journal, decisions and events are separate HMAC chains under
  a DPAPI-protected root key (Windows); a completeness invariant ties
  journal<->decisions 1:1; closes are sealed and externally anchored (only a 32-byte
  hash ever leaves the machine).

## Quickstart

```
py tests/test_core.py                       # the main suite (223 tests)
py tests/test_bank_events.py                # and the other suites: test_ui,
                                            #   test_balance_history, test_cold_start,
                                            #   test_provider_budget, test_strict_period_gate,
                                            #   test_cost_review (unittest), and the crypto suite
py backend/pepper/main.py status            # the live books
py backend/pepper/main.py ingest <bank.csv|.xlsx>
py backend/pepper/main.py suspense          # what the engine is ASKING
py backend/pepper/main.py close 2026-07-31  # blocks on material open questions
py backend/pepper/main.py register          # per-transaction CSV from the chains
py backend/pepper/main.py reconcile <stmt>  # balance PROOF with the gap explained
py backend/pepper/main.py api 8790          # the web app over these books
```

Each suite is a plain script: it prints PASS or FAIL per test and exits 0 only if every
test passed. Save the full output and read the exit code; `py tools/preflight.py` runs
them all before a corpus run.

Integrations: `stripe-sync` (restricted read-only key) or `serve` (Connect OAuth
+ webhooks, behind your TLS proxy — not deployed anywhere today), `paypal-sync`,
`email-mint`/`email-in`/`email-confirm`, `corroborate`. Run
`py backend/pepper/main.py` for the full command table.

## Keys & portability

The root key lives DPAPI-encrypted in `.pepper.secret` (bound to this Windows
account) or in `PEPPER_HMAC_KEY`. A runtime that cannot decrypt `.pepper.secret`
**fails closed** with the recovery path: `key-export` on the original machine ->
password manager -> `PEPPER_HMAC_KEY` (or `key-import`) elsewhere. API keys live in
the DPAPI store (`secure-keys`) and are read only from there; a plaintext key `.txt`
is no longer read. Off Windows there is no encryption backend, so storing or reading a
secret fails closed instead of falling back to plaintext. OAuth tokens are sealed
(encrypt-then-MAC) at rest.

Still open, in Stage A of `docs/PRODUCTION-PLAN.md`: the token sealing is a home-made
construction, to be replaced by standard AES-256-GCM (pending the founder's approval of
the `cryptography` package), and DPAPI ties every secret to one Windows account. See
`docs/THREAT-MODEL.md`.

## Data layout

- `books/` + `seals/` — the DEMO tenant's chained books, deliberately tracked:
  git history is part of the external anchoring design. Real client tenants use
  their own root directory outside this repo (`Pepper(root)` takes any path).
- `data/` — real bank exports and client files. **Gitignored.**
- Secrets (`.pepper.secret`, `.pepper.keys`, `*Key*.txt`, exported hex, OAuth
  connections) — gitignored; verify any time with `git check-ignore`.
- `output/` — regenerable test reports. Gitignored.

## Docs

- `docs/PRODUCTION-PLAN.md` — the approved plan to production, with a status per item.
- `docs/MATURITY.md` — which parts of the code are implemented, partial, skeleton or
  planned, with the evidence.
- `docs/THREAT-MODEL.md` — what the security design defends against.
- `docs/00-vision.md` through `docs/07-eu-compliance.md` — the original design specs.
  Much of their intent is implemented, some is not (see `docs/MATURITY.md`); where old
  docs and code disagree, the code and its tests are the truth.
- The permanent verification story lives in `tests/`: every scar this project has
  earned is a named test.
