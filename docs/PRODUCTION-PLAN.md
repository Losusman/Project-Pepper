# Production plan

What has to be true before Pepper keeps a paying customer's books, in the order the
founder approved it (December 2026). Each stage is a gate: the next one does not start
until the founder has seen the last one land.

Pepper today is a **local, single-machine prototype**. It runs on one Windows PC, binds
to 127.0.0.1 only, and is not hosted anywhere. Nothing in this plan changes that until
Stage D is done.

Status words: **not started**, **in progress**, **done**. A stage is done only when its
tests pass and the founder has signed it off.

## Stage A - the crypto boundary

The root key and API keys are protected with Windows DPAPI. Until commit `e0d9119`
(3 December 2026) the key-store encryption was a pass-through off Windows and API keys
fell back to plaintext `.txt` files. That commit makes encryption fail closed off
Windows and stops reading plaintext key files. OAuth tokens are still sealed with a
home-made HMAC keystream.

| Item | Status |
|---|---|
| Fail closed off Windows: no platform may store or read a credential unprotected | in progress (code landed in `e0d9119`, awaiting founder sign-off) |
| Remove the plaintext credential fallback, with a migration that is verified (every key moved, readable, and the old file gone) before the fallback is deleted | in progress (the fallback is no longer read; `tools/preflight.py` fails while plaintext key files exist) |
| The test runner stops copying key files into test roots | in progress (test roots now get `pepper.config.json` and the encrypted `.pepper.keys` only) |
| Standard authenticated encryption (AES-256-GCM via the `cryptography` package) replaces the home-made token sealing. `cryptography` would be Pepper's first required dependency, so it waits for the founder's approval | in progress (pending approval) |
| A written threat model (`docs/THREAT-MODEL.md`) | in progress (first version written, awaiting founder sign-off) |

## Stage B - honesty and CI

Every claim in the README and project files is true today, and every change is tested
by a machine that is not the founder's PC.

| Item | Status |
|---|---|
| README, `infra/README.md` and `pyproject.toml` say only what is true today | in progress |
| GitHub Actions CI (`.github/workflows/ci.yml`): every test suite, a compile check, lint (non-blocking at first), a secret scan | in progress |
| `docs/MATURITY.md`: which parts of the code are real, partial, skeleton or planned | in progress |
| Lint (ruff) made blocking once the existing warnings are cleared | not started |
| Dependency scanning (for example `pip-audit`) once Pepper has a required dependency | not started |

## Stage C - crash-safe storage

Today one decision (a bank line becoming a journal entry) writes several JSON and JSONL
files one after another - about 96 separate `_save` calls across the orchestrator. If the
process dies between two of them, the journal, the decision record and the registers can
disagree. The HMAC chains detect this, but detecting it is not the same as preventing it.

| Item | Status |
|---|---|
| Design document first: how the storage layer will work. Founder approval before any code | not started |
| One `commit(decision)` unit of work: a decision's journal, decision and register writes land together or not at all | not started |
| SQLite, one database file per company (Python's built-in `sqlite3`): transactions, WAL mode, the online backup API, tenant isolation by file | not started |
| The HMAC chains and sealed closes carry over unchanged in meaning | not started |
| Migration from today's JSON files to SQLite, verified to the penny (every balance, every chain head, every open item) before the JSON path is retired | not started |
| Postgres later, behind the same interface, only when hosting needs it | not started |

## Stage D - before anything leaves 127.0.0.1

None of this is needed while Pepper runs on one PC for one person. All of it is needed
before Pepper is reachable from anywhere else.

| Item | Status |
|---|---|
| Real authentication (today the web API trusts a declared user name in a header) and authorisation per role | not started |
| Tenant-isolation tests: one company can never read or write another's books | not started |
| Request limits (size, rate, time) on every endpoint | not started |
| CSRF protection on every write | not started |
| TLS terminated at a reverse proxy | not started |
| Backup and restore drills, run and timed, not just written down | not started |
| Monitoring and alerting | not started |
| A real secret manager replacing Windows-only DPAPI | not started |
| Schema versioning and migrations for stored data | not started |
| Break up `orchestrator/pipeline.py` (4,341 lines) and `web/api.py` (2,325 lines) domain by domain, when each domain is next touched, not as a big-bang rewrite | not started |

## External reviews

| Item | Status |
|---|---|
| Independent IFRS for SMEs review of the accounting rules and outputs, before the first paying customer | not started |
| Security review and penetration test, before hosting | not started |

## What this plan does not cover

Tax and VAT (on hold by the founder's decision), full IFRS for large companies (out of
scope: Pepper is IFRS for SMEs only), and the choice of bank-data aggregator for Open
Banking (undecided; see `docs/MATURITY.md`).
