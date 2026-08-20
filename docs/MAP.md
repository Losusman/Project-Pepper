# Pepper - directory and data flow

Two things: what every file is, and how a transaction moves through them.

Generated from the repository. Line counts and descriptions are read from the
files themselves - each module's first docstring line is its own statement of
purpose.


---

## 1. DATA FLOW


```
                        ┌───────────────────────────────────────┐
   WHAT COMES IN        │  bank CSV / OFX        email + PDF     │
                        │  Stripe · PayPal       owner's reply   │
                        └───────────────────┬───────────────────┘
                                            │
                              ingestion/  normalization/
                                            │
                                            ▼
                        ╔═══════════════════════════════════════╗
                        ║  normalizer.py   dialect -> Txn       ║
                        ║  date · description · amount          ║
                        ║  direction · rail · account_id        ║
                        ╚═══════════════════╤═══════════════════╝
                                            │
                                  governance/  injection screen
                                            │
        ════════════════════════════════════▼════════════════════════════════════
         PASS 1  -  THE WHOLE BATCH AT ONCE
         a transfer is only visible when BOTH legs are in view, so these run
         across every row before any single row is judged
        ═════════════════════════════════════════════════════════════════════════
             │                        │                         │
             ▼                        ▼                         ▼
      transfers.py            mortgage.py                leases.py
      own-account             lender statement           lease payment
      movement                advance/interest/          settles the
      ONE posting             repayment                  liability
             │                        │                         │
             └────────────┬───────────┴─────────────────────────┘
                          │   rows consumed here NEVER reach the resolver
                          │   (a caption on an internal movement = invented expense)
                          ▼
        ═════════════════════════════════════════════════════════════════════════
         PASS 2  -  ROW BY ROW, in global date order
        ═════════════════════════════════════════════════════════════════════════
                          │
                          ▼
              ┌───────────────────────┐
              │  fer/detectors.py     │   what economic event was this?
              │  weighs: rail, name,  │   returns EVENT + evidence tier
              │  amount, history      │   UNKNOWN is the default
              └───────────┬───────────┘
                          │
                          ▼
              ┌───────────────────────┐
              │   handler routing     │
              └─┬────┬────┬────┬──────┘
                │    │    │    │
      settle ◄──┘    │    │    └──► below tier ──────────────┐
      clears an      │    └──► simple: fixed posting pair    │
      open item      │                                       │
                     ▼                                       │
        ┌─────────────────────────────┐                      │
        │  cognitive/kernel.py        │  PURCHASES ONLY      │
        │  scope router on FACTS      │                      │
        │                             │                      │
        │  own use     -> IAS 16      │                      │
        │  rentals     -> IAS 40      │                      │
        │  a lease     -> IFRS 16     │                      │
        │  for resale  -> IAS  2      │                      │
        │  intangible  -> IAS 38      │                      │
        │                             │                      │
        │  OWNS · NOT_OWNS ·          │                      │
        │  INSUFFICIENT ──────────────┼──────────────────────┤
        └──────────────┬──────────────┘   missing facts      │
                       │                                     │
                       ▼                                     ▼
        ╔══════════════════════════╗            ╔═══════════════════════╗
        ║  ledger/posting.py       ║            ║   S U S P E N S E     ║
        ║  ChainedLedger           ║            ║   parked + a question ║
        ║                          ║            ║   books still balance ║
        ║  REFUSES any entry       ║            ╚═══════════╤═══════════╝
        ║  without a decision id   ║                        │
        ╚═══════╤══════════════════╝                        │  gateway.py
                │                                           │  WhatsApp
                │  every posting hash-chained               ▼
                │  every decision hash-chained      ┌────────────────┐
                │                                   │ owner answers  │
                ▼                                   │ clerk extracts │
        ┌───────────────────────────┐               │ FACTS only     │
        │  books/                   │◄──────────────┤ core decides   │
        │                           │  resolve      └────────────────┘
        │  journal.jsonl            │
        │  decisions.jsonl          │
        │  suspense.json            │
        │  events.jsonl             │
        │  asset_register.json      │
        │  leases.json              │
        └───────────┬───────────────┘
                    │
                    │   schedules registered for FUTURE periods
                    │   (depreciation · lease interest · prepayment release)
                    ▼
        ┌───────────────────────────────────────────────┐
        │  close(as_of)                                 │
        │                                               │
        │  1. tick due schedule legs                    │
        │  2. close steps: FX retranslate, transit=0    │
        │  3. invariants - a material suspense item     │
        │     BLOCKS the close                          │
        │  4. seal, anchored externally (RFC 3161)      │
        └───────────────────┬───────────────────────────┘
                            ▼
                   statements() · t_account() · audit_pack()
```


---

## 2. DIRECTORY

### Top level

```
Project Pepper/
  gateway.py / .bat      the suspense queue, asked in a terminal
  frontview.html         53-line static read-only sketch
  pepper.config.json     per-tenant settings: entity, floors, LLM lanes

  backend/pepper/        THE ENGINE          19 packages, ~14k lines
  the_mind/              KNOWLEDGE           principles, dialects, events, mesh
  books/                 STATE               journal, decisions, suspense, registers
  seals/                 period-close seals, externally anchored
  tests/test_core.py     95 tests, one file
  tools/                 34 harnesses and benchmarks - not runtime
  docs/                  vision, architecture, glossary, data model
  Testing Data/          synthetic corpus: 4 companies, 5,634 transactions
```


### `backend/pepper/orchestrator/`  -  THE SPINE - everything is coordinated here

| file | lines | what it is |
|---|---:|---|
| `pipeline.py` | 2234 | The transaction lifecycle - IMPLEMENTED. Pepper as a system, not a demo. |

*2234 lines across 1 files.*

### `backend/pepper/fer/`  -  EVENT RECONSTRUCTION - bank rows become proven events

| file | lines | what it is |
|---|---:|---|
| `detectors.py` | 293 | FER stage 3 - event reconstruction. "What financial event best explains this line?" |
| `events.py` | 178 | FER stage 2 - the event registry. Financial events as founder-editable files. |
| `normalizer.py` | 265 | FER stage 1 - the bank normalizer. Rail data in, NormalizedTransaction out. |
| `obligation.py` | 56 | The Obligation Engine - FER's settlement model (founder's ruling, 2026-07-07). |
| `reconciliation.py` | 63 | FER stage 5 - the Reconciliation Prover. Not matching: PROOF, with the gap explained. |
| `transfers.py` | 281 | OWN-ACCOUNT TRANSFERS - money that moved without leaving the business. |

*1136 lines across 6 files.*

### `backend/pepper/cognitive/`  -  THE KERNEL - which standard owns this?

| file | lines | what it is |
|---|---:|---|
| `kernel.py` | 663 | The Cognitive CA Kernel (renovation increment 1) - reasoning over FACTS, not text. |

*663 lines across 1 files.*

### `backend/pepper/ledger/`  -  THE BOOKS - double entry and every standard's mechanics

| file | lines | what it is |
|---|---:|---|
| `accounts.py` | 219 | The ACCOUNT REGISTER - which accounts the entity owns, and what each one IS. |
| `assets.py` | 304 | THE FIXED ASSET REGISTER - what the entity owns, item by item. |
| `balance_check.py` | 12 | Balance guard (skeleton). |
| `close_steps.py` | 127 | CLOSE STEPS - the postings the calendar triggers, not the bank feed. |
| `cwip.py` | 359 | Capital work in progress - an Open Item Register for assets that do not exist yet. |
| `double_entry.py` | 110 | Double-entry ledger - the bookkeeping core. |
| `expense_engine.py` | 71 | General expense posting - Cost of Sales, Sales & Marketing, G&A (and R&D). |
| `fx.py` | 141 | IAS 21 - foreign currency. Rates are DECLARED; a missing rate is a halt. |
| `ias1.py` | 171 | IAS 1 Presentation of Financial Statements - the presentation Mind. |
| `ias21.py` | 215 | IAS 21 - THE EFFECTS OF CHANGES IN FOREIGN EXCHANGE RATES, as a gate. |
| `instruments.py` | 92 | Derivatives: what a bank feed CAN see, and the much larger part it cannot. |
| `leases.py` | 323 | IFRS 16 LESSEE - the NPV, the schedule, and where the discount rate comes from. |
| `loans.py` | 165 | LOANS - a borrowing is a CONTRACT that emits transactions, not a transaction. |
| `mortgage.py` | 289 | MORTGAGE STATEMENTS - reading the lender's account, not the bank's. |
| `movements.py` | 225 | T-ACCOUNTS - opening, what moved and why, closing. |
| `posting.py` | 130 | The ChainedLedger - the production posting engine. IMPLEMENTED. |
| `presentation.py` | 83 | IAS 1 / IFRS 18 presentation - roll the granular management functions up to the |
| `schedules.py` | 160 | The Temporal Register - one mechanism for everything that happens ACROSS time. |
| `subledger.py` | 382 | Counterparty subledger - an Open Item Register hosted on the vendor mesh. |
| `terms.py` | 314 | TERMS REGISTER - the rates and schedules a bank feed can never tell you. |
| `vat.py` | 18 | VAT computation (skeleton). |

*3910 lines across 21 files.*

### `backend/pepper/mind/`  -  KNOWLEDGE - principles, classification, matching

| file | lines | what it is |
|---|---:|---|
| `cost_classifier.py` | 452 | Function-of-expense classifier (IAS 1.103 / IFRS 18) - DETERMINISTIC, no API. |
| `loader.py` | 25 | Mind loader & validator (skeleton). |
| `models.py` | 19 | Typed representations of the Mind (skeleton). |
| `prepayment.py` | 193 | Prepayment Identification Module - accruals for multi-period payments. |
| `principle_memory.py` | 312 | Principle-memory engine - Pepper's "memory orchestra" for IFRS standards. |
| `router.py` | 213 | Which standard owns this transaction - decided by what the minds CLAIM. |
| `semantic_matcher.py` | 239 | Semantic rule matching (Level 2) - fuzzy retrieval, deterministic execution. |
| `semantic_shadow.py` | 154 | Dual-run semantic rung - the incumbent decides, the candidate is only ever logged. |

*1607 lines across 8 files.*

### `backend/pepper/mesh/`  -  IDENTITY - who is this counterparty?

| file | lines | what it is |
|---|---:|---|
| `collaborative.py` | 55 | Cross-tenant collaborative suggestion service (skeleton). |
| `graph.py` | 29 | The Mesh (skeleton) - the per-tenant Vendor -> Rule graph. |
| `vendor_mind.py` | 548 | Vendor mind - the counterparty mesh with canonicalisation (live). |

*632 lines across 3 files.*

### `backend/pepper/messaging/`  -  THE HUMAN - questions out, answers in

| file | lines | what it is |
|---|---:|---|
| `evidence.py` | 259 | Human Evidence Capture - the channel-agnostic core (founder's framing). |
| `reply_facts.py` | 303 | The clerk reads the owner's reply and writes FACTS. Nothing else. |
| `whatsapp.py` | 374 | WhatsApp suspense loop - the accountant in your pocket (founder's design). |

*936 lines across 3 files.*

### `backend/pepper/navigator/`  -  MODELS - which model, and may it see this?

| file | lines | what it is |
|---|---:|---|
| `guard.py` | 68 | The input gate - everything crossing the LLM boundary is screened and sanitised. |
| `llm_client.py` | 149 | DeepSeek client - the live Navigator's LLM. |
| `model_eval.py` | 216 | Step 0 of the open-model plan - freeze the judge before any candidate speaks. |
| `navigator.py` | 35 | The Navigator - the only AI in Pepper (skeleton). |
| `predictive_learner.py` | 236 | Predictive Learning - Pepper's self-built extraction dataset and local Navigator. |
| `switchboard.py` | 358 | The LLM Switchboard - one strict router; models earn narrow, revocable licenses. |

*1062 lines across 6 files.*

### `backend/pepper/governance/`  -  INTEGRITY - hashing, sealing, corrections

| file | lines | what it is |
|---|---:|---|
| `anchor.py` | 58 | External anchoring - the witness a local tamperer cannot rewrite. |
| `audit_log.py` | 108 | The Decision Record - a hash-chained, append-only log of every accounting decision. |
| `corrections.py` | 19 | Corrections (skeleton) - human-in-the-loop, history-preserving. |
| `crypto.py` | 238 | Encryption at rest - IMPLEMENTED, zero-dependency. |
| `data_class.py` | 154 | What kind of data is this, and is it allowed to leave the machine? |
| `liveness.py` | 146 | Has each component ever actually DONE anything? |

*723 lines across 6 files.*

### `backend/pepper/ingestion/`  -  INPUT - email, PDF, webhooks

| file | lines | what it is |
|---|---:|---|
| `email_in.py` | 581 | Email-in - every tenant gets an unguessable invoice address (founder's idea). |
| `mail_formats.py` | 134 | Every saved-mail format we can read with the STDLIB - and honesty about the one we can't. |
| `pdf_text.py` | 188 | PDF -> text for invoice attachments. Layout-preserving, dependency-light, loud on failure. |
| `poller.py` | 13 | Backfill poller (skeleton). |
| `providers.py` | 32 | Bank aggregator adapters (skeleton) - Layer 1, the Senses. |
| `raw_store.py` | 15 | Raw transaction storage (skeleton). |
| `webhooks.py` | 55 | Webhook + OAuth surface (Stage 2 - needs a deployed HTTPS endpoint). |

*1018 lines across 7 files.*

### `backend/pepper/normalization/`  -  CLEANING

| file | lines | what it is |
|---|---:|---|
| `cleaner.py` | 14 | String cleaner (skeleton) - Layer 2, the Cleaner. |
| `dedupe.py` | 13 | Deduplication (skeleton). |
| `vendor_resolver.py` | 15 | Vendor resolver (skeleton). |

*42 lines across 3 files.*

### `backend/pepper/processors/`  -  PAYMENT PROCESSORS

| file | lines | what it is |
|---|---:|---|
| `base.py` | 128 | The processor abstraction - a new payment processor is a DRIVER, not a rewrite. |
| `paypal.py` | 146 | PayPal driver - client + normalization for the generic processor engine. |
| `stripe_client.py` | 84 | Stripe API client - stdlib urllib, READ-ONLY BY CONSTRUCTION. |
| `stripe_oauth.py` | 198 | Stripe Connect OAuth - Pepper's side of the handshake (multi-tenant, OAuth-first). |
| `stripe_sync.py` | 121 | Stripe driver - normalizes Stripe objects for the generic processor engine. |

*677 lines across 5 files.*

### `backend/pepper/revenue/`  -  IFRS 15

| file | lines | what it is |
|---|---:|---|
| `corroborate.py` | 159 | The corroboration triangle - three independent witnesses to one revenue event. |
| `ifrs15.py` | 157 | IFRS 15 - the Revenue Contract Engine (word-for-word knowledge in |

*316 lines across 2 files.*

### `backend/pepper/agents/`  -  BACKGROUND WATCHERS

| file | lines | what it is |
|---|---:|---|
| `immune_system.py` | 78 | The Learning Immune System - the auditor's nose, learned from the entity's own books. |
| `materiality_learner.py` | 56 | Offline pattern-learning materiality agent (skeleton). |

*134 lines across 2 files.*

### `backend/pepper/reporting/`  -  REPORTS

| file | lines | what it is |
|---|---:|---|
| `reports.py` | 23 | Reporting (skeleton) - Layer 3 output, the Founder's View. |

*23 lines across 1 files.*

### `backend/pepper/web/`  -  HTTP - Stripe OAuth only

| file | lines | what it is |
|---|---:|---|
| `oauth_server.py` | 156 | The Connect surface - stdlib HTTP server for the OAuth + webhook endpoints. |

*156 lines across 1 files.*

### `backend/pepper/db/`  -  MODELS

| file | lines | what it is |
|---|---:|---|
| `models.py` | 21 | Database schema (skeleton). |

*21 lines across 1 files.*

### `backend/pepper/memory_bus/`  -  BUS

| file | lines | what it is |
|---|---:|---|
| `bus.py` | 24 | The Memory Bus - hot cache over the Mesh (skeleton). |

*24 lines across 1 files.*

---

## 3. THE MIND

Knowledge, not code. Principles are markdown with frontmatter; the engine reads
them at runtime, so accounting behaviour often changes by editing a file here
rather than any Python.

```
  the_mind/principles/ias1/      23 principles
  the_mind/principles/ias16/     20 principles
  the_mind/principles/ias1_function/ 24 principles
  the_mind/principles/ias38/     17 principles
  the_mind/principles/ifrs15/    12 principles
  the_mind/principles/ifrs16/    17 principles  + examples.jsonl (53 worked examples, 23 executable)
  the_mind/events/            26 event definitions, one file each
  the_mind/bank_dialects/     statement formats per bank
  the_mind/vendor_mind.jsonl  the vendor mesh, append-only
```


---

## 4. BOOKS - the state a frontend reads

There is no REST API. These files are the interface until someone writes one.

| file | contains |
|---|---|
| `books/journal.jsonl` | every posting, hash-chained: `{date, narrative, lines, did, hash, prev}` |
| `books/decisions.jsonl` | why each entry exists: route, standard, paragraph, detail |
| `books/suspense.json` | open questions, each with its `ask` - **the main screen** |
| `books/review.jsonl` | flags that do not block posting |
| `books/events.jsonl` | the reconstructed event chain |
| `books/asset_register.json` | fixed assets: cost, depreciation, status |
| `books/leases.json` | per-lease liability and right-of-use balances |
| `books/accounts.json` | bank accounts and their GL controls |
| `books/halts.json` | blocked items - these stop the period closing |
| `books/processed.json` | bank rows already seen (idempotency) |

---

## 5. THE FOUR OUTCOMES

Every transaction ends in exactly one. The middle two are the ones a UI usually
gets wrong.

| outcome | means | the interface must |
|---|---|---|
| **POSTED** | evidence sufficient, entry in the books | show it, and let a user reach the reason |
| **PARKED** | in suspense with a question; books still balance | **ask the question** - this is the product |
| **FLAGGED** | posted, but wants a human eye; never blocks | a secondary queue |
| **HALTED** | a material fact is missing | surface urgently - it blocks the close |

About half a real feed lands parked on a first pass. That is the engine working
as designed. The product is the quality of the questions and how fast a person
can answer them.

