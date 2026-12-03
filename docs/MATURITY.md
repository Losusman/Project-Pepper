# Maturity of the code

Which parts of `backend/pepper` are real and which are only outlines. Determined on
3 December 2026 by reading the code and following its imports, not from the design
docs. When this file and the code disagree, the code is the truth: update this file.

**implemented** - working code, used by the engine, covered by tests.
**partial** - working code with a known gap (needs hosting, single-tenant only, or part
of the module is still an outline).
**skeleton** - an outline: a docstring and functions that raise `NotImplementedError`.
Nothing calls it.
**planned** - named in the design but no code yet.

"pipeline" below means `orchestrator/pipeline.py`, the engine's main entry point.
"test_core" means `tests/test_core.py`.

## Packages

| Package | Status | Evidence |
|---|---|---|
| `orchestrator/` | implemented | 25 modules, ~10,500 lines; `pipeline.py` is the engine (4,341 lines); the most-referenced package in test_core |
| `ledger/` | implemented | 31 modules, ~6,700 lines; double entry, posting, subledger, schedules, presentation, IAS 1, fixed assets, leases, FX, inventory; most-tested package. Exceptions below |
| `ledger/vat.py` | skeleton | `NotImplementedError` only; nothing imports it (tax/VAT is on hold) |
| `ledger/balance_check.py` | skeleton | `NotImplementedError` only; nothing imports it. Balancing is enforced elsewhere (`double_entry`, `posting`) |
| `fer/` | implemented | bank-line normalizer, 30 event definitions loaded from `the_mind/events/`, detectors, transfers, obligation, reconciliation; imported by pipeline; tested in test_core, `test_bank_events.py`, `test_balance_history.py` |
| `recognition/` | implemented | evidence tiers, park reasons, cold start, account shape; imported by pipeline; tested in five suites |
| `mind/` | implemented | cost classifier, principle memory, router, prepayment, semantic matcher; imported by pipeline; tested in test_core and `test_cost_review.py`. Exceptions below |
| `mind/loader.py`, `mind/models.py`, `mind/areas/` | skeleton | outlines only; referenced only in a commented-out import in `resolver.py` |
| `navigator/` | implemented | LLM client, switchboard (model routing), budget, guard, predictive learner; imported by pipeline; tested in test_core and `test_provider_budget.py`. Exception below |
| `navigator/navigator.py` | skeleton | provider-agnostic adapter outline, raises `NotImplementedError`; the real model calls go through `llm_client.py` and `switchboard.py` |
| `mesh/vendor_mind.py` | implemented | the vendor mesh (identity, enrichment, facets); imported by pipeline; tested in test_core |
| `mesh/graph.py`, `mesh/collaborative.py` | skeleton | `NotImplementedError` only; nothing imports them |
| `governance/` | implemented | HMAC-chained audit log, crypto (DPAPI key store, token sealing), anchoring (git, RFC 3161), access roles, liveness; imported by pipeline and the web API; tested in test_core. The crypto boundary is being reworked (Stage A of `PRODUCTION-PLAN.md`) |
| `governance/corrections.py` | skeleton | `NotImplementedError` only; nothing imports it. Corrections today are chained reversals in the orchestrator |
| `cognitive/kernel.py` | implemented | fact-based scope routing that halts on missing facts; imported by pipeline; tested in test_core |
| `revenue/` | implemented | IFRS 15 contract engine and the corroboration triangle; imported by pipeline; tested in test_core |
| `processors/` | implemented | processor clearing and matching, the PayPal driver, the payout-statement workbook reader (used by the January pilot); tested in test_core. The workbook reader needs `openpyxl` |
| `ingestion/` | partial | `email_in.py`, `documents.py`, `mail_formats.py`, `pdf_text.py` are real and tested. `providers.py` is an interface with no adapter; `poller.py` and `raw_store.py` are skeletons nothing imports; `webhooks.py` is partly real (Stripe signature check, used) and partly an outline |
| `integrations/stripe/` | partial | sync, Connect OAuth, webhooks and online payment collection are written and tested with fakes in test_core; Connect and webhooks need a public HTTPS endpoint, which Pepper does not have (not hosted) |
| `messaging/` | partial | WhatsApp question-and-answer loop with signature checks, reply-fact parsing, evidence; tested with fakes in test_core; needs a public HTTPS endpoint for inbound replies |
| `assistant/` | implemented | "Ask Pepper" read-only reports (planner, catalogue, tasks, Excel export); served by the web API; tested in test_core. The Excel export needs `openpyxl` |
| `web/` | implemented | local read API and app server (`api.py`, 2,325 lines), binds 127.0.0.1 only; tested in test_core through a live local server. No real authentication (a declared user name in a header). `invoice_pdf.py` needs `reportlab` |
| `agents/immune_system.py` | implemented | imported by pipeline and dashboard; tested in test_core |
| `agents/materiality_learner.py` | skeleton | `NotImplementedError` only; nothing imports it |
| `db/` | skeleton | a docstring listing intended tables; no code; nothing imports it. Storage today is JSON/JSONL files per company |
| `memory_bus/` | skeleton | `NotImplementedError` only; nothing imports it |
| `normalization/` | skeleton | `dedupe.py` is `NotImplementedError` only; nothing imports it. De-duplication today lives in `fer/` and the pipeline |
| `reporting/` | skeleton | `NotImplementedError` only; nothing imports it. Statements today come from `ledger/presentation.py` and `ledger/ias1.py` |

## Top-level modules

| Module | Status | Evidence |
|---|---|---|
| `main.py` | implemented | the command-line entry point (`ingest`, `close`, `api`, `serve`, ...) |
| `config.py` | implemented | reads `pepper.config.json`; imported widely; tested in test_core |
| `entities.py`, `domains.py`, `serial.py`, `unknown.py`, `results.py`, `measurement.py`, `dashboard.py` | implemented | imported by the pipeline, web API or tests |
| `resolver.py` | skeleton | `NotImplementedError`; its imports are commented out; nothing imports it. The decision logic lives in the orchestrator |

## Integrations

| Integration | Status | What is real today |
|---|---|---|
| Bank statements (file upload) | implemented | CSV, TSV and XLSX statements through dialect packs (`the_mind/bank_dialects/`); this is how every pilot runs |
| Stripe | partial | `stripe-sync` with a restricted read-only key; Connect OAuth, webhooks and "Pay Now" invoice collection written and tested with fakes. Webhooks and Connect need a hosted HTTPS endpoint (Stage D). Not verified here against a live Stripe account |
| PayPal | partial | `paypal-sync`, read-only, using the merchant's own REST credentials; single company only, no partner onboarding; tested with fakes |
| Email-in | partial | address minting, invoice scraping, drafts and confirmation are real and tested. Inbound mail arrives through a signed webhook that needs a hosted endpoint; today a message is fed by hand with `email-in <msg.json>` |
| WhatsApp | partial | outbound questions and the signed inbound webhook are written and tested with fakes; inbound needs a hosted endpoint. Photographing a receipt into Pepper is not built |
| Open Banking (live bank feeds) | planned | `ingestion/providers.py` defines an interface only; no aggregator is chosen (TrueLayer, Tink, GoCardless or Salt Edge are the candidates named) |
| LLM providers | implemented | DeepSeek primary, OpenRouter and local models through the switchboard; OpenAI embeddings for the semantic matcher. All need the founder's API keys; the test suites use fakes and need none |

## Third-party packages the code uses

The engine core is Python standard library. These features import outside packages:

| Package | Used by | If it is missing |
|---|---|---|
| `openpyxl` | `processors/workbook.py` (payout statements), `assistant/excel.py` (Excel export) | those features fail; three test_core tests fail |
| `reportlab` | `web/invoice_pdf.py` (invoice PDFs) | invoice PDFs fail; three test_core tests return early and are counted as passed, so CI installs it |
| `pypdf` | `ingestion/pdf_text.py` (fallback PDF text reader) | optional by design; the fallback is skipped |
| `pywebview` | `Demo/launch_pepper.py` (desktop window) | the app opens in Edge app mode instead |
