# Stage C - crash-safe storage (design)

Status: DESIGN ONLY, for the founder's review. No code has changed. Written 2026-12-03 from
the code as it stands; every claim below has a file:line you can open. Where this document
and the code disagree, the code is the truth and this document is wrong. `pipeline.py` was
being edited by other work while this was written, so its line numbers may be a few lines off;
search for the quoted name if a reference has drifted.

## 0. The problem in one paragraph

A single accounting decision writes to four or five files one after another: the event chain,
the journal, a register (subledger, suspense, halts...), the decision log, and later the
`processed` list. Each file write is safe on its own, but nothing makes the group safe. If the
process dies between two of them - a crash, a kill, a laptop lid, Windows Update - the books
reopen with a journal entry that has no decision, or a register that forgot a posting, or a
row that will be posted a second time. The invariants catch most of this at close, but they
can only report it; nothing can repair it. Stage C makes "one decision" one unit of storage:
it lands whole, or not at all.

## 1. Current state, measured

### 1.1 How things are written today

- `Pepper._save(key, value)` (`backend/pepper/orchestrator/pipeline.py:952-956`) rewrites a
  whole file through `serial.write_json` (`backend/pepper/serial.py:76-126`): temp file,
  fsync, `os.replace`. Atomic per file. 39 `_save` calls in `pipeline.py`, 58 more across 17
  other orchestrator mixins (count by `grep -c "_save("`).
- BUT `write_json` falls back to truncate-in-place when Windows refuses the rename because a
  reader holds the file (`serial.py:107-126`). That is a torn write, and it happens exactly
  when the dashboard is reading - the case the helper exists for.
- The three chains append one JSON line with `open(path, "a")` and no fsync:
  journal (`ledger/posting.py:170-171`), decisions and events (`governance/audit_log.py:81-82`,
  one `DecisionLog` class used for both, `pipeline.py:452` and `pipeline.py:530`), and the
  accountability log (`governance/access.py:89`). A power cut can tear the last line;
  `verify_books` already names that case "torn write?" (`posting.py:186`).
- Chain heads live in memory: `ChainedLedger.head` (`posting.py:52`, advanced at `:166`) and
  `DecisionLog._last` (`audit_log.py:66-76`). They are read once at construction.
- Several writers bypass `write_json` and use a plain `open(path, "w")`, which is not atomic:
  `ledger/terms.py:302`, `orchestrator/shadow.py:177` (processor_conversions.json),
  `orchestrator/collections.py:126`, `processors/base.py:227`, `mind/prepayment.py:239`.
- Two registers are deliberately written only every 500 changes because they are rewritten
  whole: `ContractRegistry.SAVE_EVERY` (`revenue/ifrs15.py:206`, 8.6 MB / 13,000 contracts
  was the measured cost, `:193-205`) and `TemporalRegister.SAVE_EVERY`
  (`ledger/schedules.py:42`). Up to 499 registrations can exist only in memory.
- There is no file lock anywhere in the backend (`grep msvcrt|fcntl` finds nothing). The API's
  `_LOCK` is a `threading.Lock` (`web/api.py:90`): it serialises threads in ONE process. Corpus
  runs are separate processes (`tools/testdata_run.py`, launched with `Start-Process`).

### 1.2 Every persisted store (per company root, `books/`)

Size class: S < 10 KB, M 10 KB-1 MB, L > 1 MB on a full-year company. Measured on the
6-company January pilot `Demo/Testing Result/pilot_jan6_20261203_134510/_root/beaver/books`
(36 files, 0.75 MB) and, for L, from figures recorded in the code comments.

| Store (file) | Writer(s) | Reader(s) | Kind | Size |
|---|---|---|---|---|
| journal.jsonl | `ChainedLedger.post` posting.py:151-173 | ledger replay posting.py:65-89; `verify_books` :176; `closing.journal_records` closing.py:60; API /api/journal api.py:1126 | append, HMAC chain | M (123 KB Jan) |
| decisions.jsonl | `Pepper._log` pipeline.py:958-980 -> audit_log.py:73 | verify(), `verify_books`, reversal/rogue checks pipeline.py:4057 | append, HMAC chain | M-L (193 KB Jan) |
| events.jsonl | `events_log.append` pipeline.py:2408, :3000, :3030 | `events_log.verify` pipeline.py:4034 | append, separate HMAC chain | M |
| activity.jsonl + access.json | governance/access.py:89, :118-120 | `_activity_check` in verify | append chain + rewrite | S |
| processed.json | `_save` pipeline.py:1953, :2378, :2380 | ingest dedupe pipeline.py:1874, :2284; 7 mixins | rewrite (set) | M |
| suspense.json | `_save` 10 sites, e.g. pipeline.py:2379, :2382, :3028 | completeness `_end_of` :882; verify :4027; API api.py:113 | rewrite (map) | M-L (1.3 MB mid-run, pipeline.py:953) |
| halts.json, retry.json, rejected.json, todos.json, answers.json, cost_reviews.json, unapplied_receipts.json, payroll_links.json, completeness.json | `_save` (`_paths`, pipeline.py:604-636) | engine; halts also API api.py:128 | rewrite (map) | S-M |
| recurrence.json, series.json, feed_control.json, account_shape.json, balance_breaks.json, period_gate.json, leases.json, deferred.json | `_save`; period gate via period_gate.py:176-178 | engine; leases also API api.py:1369 | rewrite | S-M |
| review.jsonl, shadow.jsonl | `_flag` pipeline.py:1012; `_shadow` :3828 | API review api.py:141 | append, unchained | M |
| subledger.json | ledger/subledger.py:473-475 after each post | controls at close pipeline.py:4068 | rewrite (list) | M (81 KB Jan) |
| temporal_register.json | ledger/schedules.py:186-193, batched :42 | close `tick`, prepayment control | rewrite, batched | M |
| revenue_contracts.json | revenue/ifrs15.py:225-227, batched :206 | revenue release, deferred revenue control | rewrite, batched | L (8.6 MB) |
| asset_register.json, cwip.json, inventory.json, prepayment_book.json, accounts.json, fx_rates.json, balance_history.json | ledger/assets.py:191, cwip.py:381, inventory.py:90, mind/prepayment.py:239, accounts.py:253, fx.py:245, balance_history.py:225 | construction + controls | rewrite | S-M |
| mixin registers: agency_*.json, collections.json, employee_benefits.json, share_register.json, remittances.json, processor_refunds.json, registers.json, shadow_fx.json, fx_held.json, stripe_payments.json, identity_exposure.json, policy.json, policy_state.json, invoices.json, lease_agreements.json, processor_conversions.json, processor_fx.json | the `write_json` calls in agency.py:113, collections.py:85, employee_benefits.py:111, equity.py:65, remittance.py:114, refunds.py:45, registers.py:97, shadow.py:52/177, foreign.py:247, online_payments.py:64, identity.py:152, policy.py:135/189, invoicing.py:69, assistant/intake.py:693 | the same mixins | rewrite | S-M |
| processor_txns.jsonl, processor_payouts.jsonl, fx_translations.jsonl | processors/base.py:95 (`_Jsonl.upsert`), foreign.py:224 | processor sync; controls.py:289 | append (upsert-by-append) | M |
| *_contracts_derived.json, collections_contracts.json | processors/base.py:227, collections.py:126 | `capture_contracts` input file | scratch hand-off | M |
| llm_stages.json, immune.json, moduler_cache.json, terms (TermsRegister) | pipeline.py:2783/2803, agents/immune_system.py:77, mind/moduler.py:168, ledger/terms.py:302 | diagnostics, caches, loan terms | rewrite | S-M |
| seals/*.tsr | close pipeline.py:4016-4020 | external `openssl ts` | write-once file | S |

Outside the company root, and OUT of Stage C scope: the deployment's `entities.json`
(`backend/pepper/entities.py:92-148`, deliberately a small file, its own docstring
`:27-31`); the shared Mind (`the_mind/vendor_mind.jsonl` mesh/vendor_mind.py:485,
`cost_function_learned.jsonl` mind/cost_classifier.py:255, `navigation_log.jsonl`
navigator/predictive_learner.py:72, `principles/*/_learned.jsonl`, rule vector caches). The
Mind is knowledge shared by tenants, not one company's books; losing a learned line costs a
model call, not a wrong balance. Attachments stay files on disk.

### 1.3 The crash windows (decision paths that write 2+ stores non-atomically)

Each line is the order of physical writes; a kill after any arrow but the last leaves the
stores out of step.

1. **Every ingested row** (`_process_txn`, pipeline.py:2398 onward): events.jsonl (:2408)
   -> journal.jsonl (via handler, e.g. subledger.py:202) -> subledger.json (:204) ->
   decisions.jsonl (`_log`, pipeline.py:2428) -> processed.json only every 200 rows
   (:2377-2379) or at batch end (:2380-2382). `ingest_accounts` saves `processed` only at
   batch end (:1952-1953).
   - Kill between journal and decision: an orphan entry. `verify_books` fails "journal
     entries with no decision record" (posting.py:211) and the close is blocked forever;
     there is no repair path.
   - Kill after the decision, before `processed` is saved: on restart the row is not in
     `processed`, and the main path checks only `processed` (pipeline.py:1874, :2284), not
     `ledger.posted_refs` (only consumption.py:72 does). Up to 199 rows (statement ingest) or
     a whole batch (`ingest_accounts`) are decided and posted A SECOND TIME.
2. **Answering a parked row** (`resolve_suspense`, pipeline.py:3017-3032): journal ->
   suspense.json -> halts.json -> events.jsonl -> decisions.jsonl. A kill after suspense is
   saved "resolved" leaves an orphan journal entry AND an item that can no longer be answered.
   The disposal branch (:2994-3002) writes suspense/halts/events with the decision inside
   `dispose_asset`.
3. **Unapplied receipt and receipt applied** (pipeline.py:3165-3189, :3211-3270): journal ->
   unapplied_receipts.json -> halts.json -> decisions.
4. **Schedule tick / accruals** (`tick_schedules`, closing.py:38-56): per leg journal post
   and temporal_register.json rewrite (schedules.py:169-174) -> asset_register.json ->
   leases.json -> decisions. A kill mid-loop leaves posted legs with no decision; a kill after
   the register save but before the asset save leaves depreciation in the GL that the asset
   register never heard of (the drift the docstring :23-30 says this method exists to stop).
5. **Agency capture** (orchestrator/agency.py:194-226): per sale journal -> shadow_fx ->
   decisions, but `agency_sales.json` (the idempotency list) is written once after the loop
   (:226). A kill mid-loop re-posts every sale already captured.
6. **Batched registers**: up to 499 contracts (ifrs15.py:206) or schedule registrations
   (schedules.py:42) whose postings and decisions are durable but whose register rows are
   not. Close then fails "Register prepay outstanding == GL Prepayments" (pipeline.py:4075)
   or the deferred-revenue tie (:4123).
7. **Close and seal** (pipeline.py:4009-4027): seal decision appended (:4009) ->
   period_gate.json `complete` (:4016) -> .tsr file -> git commit. A kill between the first two
   leaves a sealed chain and an open period; the next close writes a second seal for the
   same month.
8. **Two writers, no lock** (not a crash, same damage): a corpus run process and the API
   process both build a `Pepper` on the same root. Each holds its own chain head in memory.
   If the API posts an answer while the run is appending, the second writer's `prev` points
   at a stale head and the chain is "broken" at that entry - the HMAC chain detects it but the
   books are now unverifiable. `_LOCK` (api.py:90) cannot see the other process, and the
   engine cache is keyed on file mtimes (api.py:275-303), not on a commit counter.
9. **Census** (`_census`, pipeline.py:910-924): read-modify-write of completeness.json after
   the batch; a kill loses the census, which is recomputable, so this one is benign.

## 2. Proposed design

### 2.1 One interface, one rule

```
class Store:                         # backend/pepper/store/ (new package)
    def get(self, coll, key=None, default=None)    # read (inside the current snapshot)
    def items(self, coll)                          # iterate a keyed collection
    def chain(self, name)                          # iterate a chain in order
    def head(self, name)                           # current chain head hash
    def unit(self, label) -> UnitOfWork            # context manager: the decision
class UnitOfWork:
    def put(self, coll, key, value)                # upsert one item (or a whole doc: key=None)
    def delete(self, coll, key)
    def append(self, chain, record)                # chained append; returns the record
    def log(self, stream, record)                  # unchained append (review, shadow)
    # __exit__ without error = commit(); with error = nothing written
```

The rule: **nothing reaches disk except through a unit, and a unit is one decision** (or, for
bulk ingest, a declared group of decisions - see 2.4). `Pepper._save` becomes "stage this key
in the open unit"; `ChainedLedger.post` and `DecisionLog.append` become `uow.append`. The
callers keep their shape; the ~96 `_save` sites do not have to be rewritten one by one
because they already funnel through one method (pipeline.py:952).

### 2.2 First backend: SQLite, one database file per company

- stdlib `sqlite3` (SQLite 3.50.4 under Python 3.14 on this machine) - no new dependency.
- One file per company root: `books/pepper.sqlite3` (see open question Q1 about OneDrive).
  One file per company keeps tenants physically separate exactly as roots do today
  (entities.py resolves root -> database with no change), and a company is still "a folder
  you can zip" (REVIEW-2026-10-09.md:208, :218).
- `PRAGMA journal_mode=WAL` (readers never block the writer, the writer never blocks readers),
  `PRAGMA synchronous=FULL` (a committed decision survives a power cut; books are worth the
  extra fsync), `PRAGMA foreign_keys=ON`, `busy_timeout=10000` ms.
- **Single-writer discipline**: every unit starts with `BEGIN IMMEDIATE`, which takes SQLite's
  write lock across processes. A second writer waits up to the busy timeout, then gets a
  plain refusal ("the books are being written by another process") - never a forked chain.

### 2.3 Schema: generic, not one table per register - recommended

Recommendation: **five generic tables**, not 45 bespoke ones and not a single key/value blob.

```
meta(key TEXT PRIMARY KEY, value TEXT)          -- schema_version, entity_id, commit_seq, imported_from
chain(name TEXT, seq INTEGER, hash TEXT, prev TEXT, did TEXT, ref TEXT, body TEXT,
      PRIMARY KEY(name, seq))                   -- journal | decisions | events | activity
item(coll TEXT, key TEXT, body TEXT, PRIMARY KEY(coll, key))   -- every keyed register
doc(name TEXT PRIMARY KEY, body TEXT)           -- small singletons (period_gate, policy_state...)
log(stream TEXT, seq INTEGER, body TEXT, PRIMARY KEY(stream, seq))  -- review, shadow, processor_*
migration(n INTEGER PRIMARY KEY, name TEXT, applied_at TEXT)
```

Why this shape:
- **It is what the code already is.** Almost every store is a map of id -> JSON dict
  (suspense, halts, contracts `by_id`, todos...) or a list of records with an id (subledger
  items, schedule legs, assets). Those become `item` rows; the JSON body is the same dict the
  file holds today, so no accounting code changes meaning.
- **It kills the quadratic rewrite.** A unit writes only the items that changed, so
  `SAVE_EVERY` batching (ifrs15.py:206, schedules.py:42) and its 499-record loss window can
  be deleted rather than tuned.
- **Bespoke tables would be an ORM-sized rewrite** of 45 stores for no accounting gain now.
  Indexed columns (`did`, `ref`, `hash`) are pulled out only where the engine searches by
  them. A register that later needs SQL queries (aging, reporting) can be promoted to its own
  table by a numbered migration, one at a time.
- **A pure key/value blob per file** (today's files in a table) would be atomic but would
  rewrite 8.6 MB of contracts inside every unit - correct and unusable.
- Money stays a decimal **string** inside the JSON body (serial.py:1-20). No REAL columns, ever.
- No ORM. Five tables and hand-written SQL in one module are easier to audit than a
  dependency, and the Postgres port (section 5) is a dialect change of a few statements.

### 2.4 The unit of work, concretely

- `pep.unit("row %s" % bank_id)` wraps each call to `_process_txn` (pipeline.py:1889-1892,
  :2299-2302) **together with `processed.add`** (:1950, :2375). The row's posting, decision,
  event, register changes and its "processed" mark commit together. Window 1 closes; re-runs
  become idempotent by construction.
- Bulk ingest may group N rows per unit (default 1; e.g. 200 for a 43,000-charge import) for
  speed. A crash then loses the whole group and the group is simply re-processed - still never
  half. The group size is a performance knob, not a correctness one.
- Answers (`resolve_suspense`, `answer_loan`, `resolve_cost_review`, lease and receipt
  answers), `register_account`, `count_stock`, each agency/collection/refund capture: one
  unit per decision, with the mixin's idempotency list (e.g. `agency_sales`) in the same unit.
- **Close** is two units, matching today's behaviour: (1) the accruals and close steps, each
  already its own decision (pipeline.py:3902-3922), committed as they post, so a blocked close
  keeps its accruals as it does now; (2) **the seal record + `period_gate.complete` in ONE
  unit** (closes window 7). `record_blockers` is its own small unit.
- **Chain hashes are computed exactly as today** (`audit_log.chain_hash`, unchanged), against
  the in-memory head, because later code needs them before commit (the decision quotes
  `event_hash`, pipeline.py:2430; the seal quotes `ledger.head`, :4010). At commit the unit
  checks, under the write lock, that the stored head still equals the `prev` it chained to.
  If not (another process wrote), the unit aborts and the engine is rebuilt from the store -
  the API already rebuilds on an exception (api.py:2088). Window 8 becomes a refusal.
- A failed unit leaves in-memory state dirty. Rule: **after any failed unit the Pepper object
  is discarded and reopened from the store.** Simple, and the store is the only truth.
- **Side effects outside the books happen after commit**: the RFC 3161 request and the git
  anchor (pipeline.py:4017-4027), WhatsApp/email sends, model calls' learning writes into the
  shared Mind. A model call made inside a unit that then aborts is paid for and harmless.

### 2.5 Chains, attribution, completeness, seals - unchanged

- The **record format and the hash function do not change**. `chain.body` holds the exact JSON
  line today's file holds; `chain_hash`, `full_digest` and `verify()` run over the same dicts.
  The extra columns (`hash`, `prev`, `did`, `ref`) are copies for indexing, never inputs to a
  hash.
- **Attribution** stays in `ChainedLedger.post` (posting.py:151-158 refuses a post without a
  decision id) and `_log` (pipeline.py:958-980). The store adds a second guard at commit: a
  unit that appends to `journal` must also append a `decisions` record carrying each `did`
  it used - otherwise the unit refuses to commit. The completeness invariant becomes
  impossible to break by a crash, and `verify_books` still checks it independently.
- **Seals**: the seal is a decision record as now. `.tsr` tokens are still written to
  `seals/` and also kept in an `item('anchors', as_of)` row. For git anchoring see 2.8.

### 2.6 Readers: consistent snapshots while a run writes

- WAL gives every reader the last committed state for the length of its read transaction.
  The API wraps each request in one read transaction, so `/api/journal` can never show an
  entry whose decision has not landed, and suspense and halts come from the same instant.
- The API's direct file reads (`_read_json` api.py:99-105 for suspense/halts, review
  api.py:141, journal api.py:1126, leases api.py:1369) move to `Store.get`/`chain` - same
  JSON comes back, so handlers change one line each.
- The engine cache fingerprint (`_fingerprint`, api.py:275-303, an mtime walk of `books/`)
  is replaced by `meta.commit_seq`, incremented by every unit. Exact, and one query.
- The torn-read workarounds (`write_json`'s retry and its truncate fallback, serial.py:99-126)
  become dead code for the books.

### 2.7 Backups

- `sqlite3.Connection.backup()` copies a consistent snapshot while the engine runs.
- Taken: after every successful close (named `<as_of>-<sealhash8>.sqlite3`), before every
  migration, and on a schedule (daily, keep 14 - Q4). Each backup is opened and
  `verify_books` + chain verify are run on it before it counts as a backup.
- **Restore drill** (also an automated test, 4.3): restore the latest backup, run every
  invariant, confirm the last seal hash equals the `.tsr` digest in `seals/`.

### 2.8 Git anchoring and human-readable books

`books/` is tracked on purpose (CLAUDE.md "Where things live") and `git_anchor` commits
`books` and `seals` (governance/anchor.py:46). `.gitignore` already excludes `*.sqlite3` and
`*.db` ("must never sync to OneDrive"). A binary database in git would also be unreviewable.
So: **at every seal, export the chains to `books/journal.jsonl`, `decisions.jsonl`,
`events.jsonl` (byte-identical to today's format) and a canonical JSON dump of every
register to `books/export/`, then commit those**. The export is the anchored, diffable,
human-readable record; the database is the working store. The exporter is the importer's
inverse, so the round trip is itself a test (3.2).

### 2.9 Schema version and migrations

`meta.schema_version` plus a `migration` table. Migrations are numbered Python functions in
`backend/pepper/store/migrations/NNNN_name.py`, run in order inside one transaction at open,
after an automatic backup. The engine refuses to open a database newer than it knows. Never
edit a shipped migration; add the next number.

## 3. Migration: JSON -> SQLite

### 3.1 The importer (per company, read-only on the source)

`py tools/storage_import.py --root <company root>`:
1. Refuses if a run is writing (Q3) or a JSONL chain has a torn last line (it reports the line;
   it never drops one silently).
2. Builds the Pepper from files as today, captures the acceptance figures (3.2), then writes
   every store into a NEW `pepper.sqlite3.importing` in one transaction, using the existing
   loaders so the meaning of each file is the code's, not the importer's.
3. Reopens the root on the SQLite backend, recomputes the same figures, compares, and only
   then renames to `pepper.sqlite3` and sets `meta.imported_from` (file hashes of the source).
   The JSON files are left exactly where they are, untouched.

### 3.2 Acceptance (all must be identical, to the penny)

- Trial balance: every account's balance, Dr total, Cr total.
- Every check in `Pepper.verify()` (pipeline.py:4030 onward) with the same verdict AND the same
  detail text (control vs register figures included).
- `decisions.verify()`, `events_log.verify()`, the activity log verify: same ok, same count,
  same head hash. `verify_books`: same detail string.
- Completeness: same counts per end, same vanished set.
- Every register: canonical JSON (sorted keys) of the store equal to the file's.
- Round trip: export (2.8) of the new database is byte-identical to the original chain files.

### 3.3 Rollback

The JSON files are never modified by the import, and the backend is chosen per root
(`pepper.config.json` `storage: "files" | "sqlite"`). Rollback before any new writes = flip
the setting. Rollback after new writes = run the exporter (2.8) into `books/` and flip the
setting; the exported chains verify under today's code because the format never changed.

### 3.4 Shadow write: recommend NO; parallel run: YES

Writing both backends for every decision means two sources of truth and doubles exactly the
non-atomic writes this stage removes; when they disagree there is no rule for which wins.
Instead: **run the same corpus twice, once per backend, from the same inputs, and compare**
with `tools/outcome_check.py` plus the 3.2 figures. Same comparison on the founder's demo root
via import -> export round trip. That gives the confidence of a shadow period with none of the
dual-write risk.

## 4. Rollout and tests

### 4.1 Order - every step leaves all suites green

0. **Store interface with a FilesStore backend** that does exactly what the code does today
   (same files, same bytes). `_save`, the chain appends and the mixins' `write_json` calls route
   through it. Pure refactor; all suites unchanged and green. Also fixes the five plain
   `open(path, "w")` writers (1.1) by giving them the atomic path.
1. **Unit boundaries in the code** (2.4), still on FilesStore: units buffer and flush at the
   end in a fixed order (registers, then chains, decisions last). Behaviour identical;
   boundaries now explicit and tested. `processed` joins each row's unit.
2. **SqliteStore, behind the setting, default "files".** The test suites gain a backend switch
   (env var) and run both; the crash-injection tests (4.2) are added here and run against
   SQLite only - they fail against FilesStore by design, which is the saboteur proof that they
   test something.
3. **Move stores in this order** (each a separate, reviewable change; unmoved stores stay on
   files through the same interface):
   a. the chains + `processed`, `suspense`, `halts`, `rejected`, `retry`, `completeness` - what
      the completeness invariant and re-run idempotence depend on;
   b. the close-asserted registers: subledger, temporal_register, revenue_contracts (delete
      `SAVE_EVERY`), asset_register, cwip, leases, unapplied, prepayment_book, inventory,
      period_gate;
   c. the mixin registers (agency, collections, employee benefits, share register,
      remittances, refunds, registers, shadow_fx, fx_held, stripe_payments, invoices, terms,
      processor_* jsonl);
   d. diagnostics and caches: review, shadow, llm_stages, immune, moduler_cache;
   e. last: accounts.json and access.json/activity.jsonl (read at construction; identity).
4. **API reads through the Store** and the fingerprint becomes `commit_seq` (2.6).
5. **Import the demo tenant and the corpus roots**, parallel-run comparison (3.4), then flip the
   default to "sqlite". FilesStore stays one release for rollback, then becomes export-only.

### 4.2 Crash-injection tests (must fail without the fix)

- A `fault_after(n)` hook in the Store raises `SystemExit` / calls `os._exit` after the n-th
  physical write. For each decision path in 1.3 (row ingest, answer, receipt, tick, agency
  capture, close/seal), a subprocess runs the path with n = 1..k, dies, and the test reopens the
  root and asserts: `verify_books` ok; every control in `verify()` ties; the decision is either
  wholly present or wholly absent; then re-running the same input gives books identical (TB,
  chain heads, registers) to a run that never crashed - no double posting.
- A real kill: start a corpus slice in a subprocess, `kill()` it at random points 20 times,
  reopen, same assertions.
- Two-process test: a writer process ingests while a second process answers a question; the
  answer either commits on the true head or is refused - the chain never forks.
- Reader test: a thread reads journal + decisions in one snapshot in a loop during a run and
  runs `verify_books` on what it saw; it must never see an orphan.
- Against FilesStore these tests fail (that is their saboteur run, recorded in the commit).

### 4.3 Restore drill (automated and by hand once per release)

Back up after a close, keep posting, delete or truncate the live database, restore, then:
invariants pass, chain heads equal the backup's, the last seal digest matches its `.tsr`,
and the export equals the git-anchored export for that seal.

## 5. Postgres later (hosting many companies)

Unchanged: the Store/UnitOfWork interface, the record format, `chain_hash`, the completeness
guard, the export-at-seal anchoring, the importer/exporter, every accounting module.

Changes:
- One server instead of one file per company; tenancy by a `tenant_id` column on every table
  (or a schema per tenant), with row-level security so one company's query cannot see
  another's. `entities.json` becomes a `tenants` table behind the same `Registry` interface
  (entities.py:27-31 already anticipates this).
- The single-writer lock becomes `pg_advisory_xact_lock(tenant)` or `SELECT ... FOR UPDATE` on
  the tenant's chain-head row; the stale-head check at commit is identical.
- `body TEXT` may become `JSONB` for querying; money stays a string in the JSON.
- Backups become `pg_dump` + point-in-time recovery; the restore drill stays.
- It needs a driver (psycopg), which breaks "stdlib only" - a founder decision for hosting
  time, not now. The desktop app stays on SQLite.

## 6. Risks, open questions, what NOT to do

### 6.1 Risks

- **OneDrive.** The repository and the demo root live in a OneDrive folder. A sync client that
  uploads or replaces `pepper.sqlite3` and its `-wal` file separately can corrupt a live
  database, and SQLite's own guidance is not to run on synced or network folders. Mitigation in
  Q1.
- **Speed.** `synchronous=FULL` costs an fsync per unit. Per-row units on a 43,000-row import
  could add minutes; the group size (2.4) is the lever. Measure on the corpus before flipping
  the default.
- **Hidden writers.** Any write that bypasses the Store reopens a window. Step 0 adds a test
  that fails if any module under `backend/pepper/orchestrator`, `ledger`, `revenue`,
  `processors`, `governance` calls `write_json` or `open(..., "w"/"a")` on a books path.
- **In-memory drift after a failed unit.** Covered by "discard and reopen" (2.4); a caller that
  catches and continues instead would be a bug, and the two-process test exercises it.
- **Behaviour change on re-run.** Today a crash can double-post; after Stage C it cannot. A
  corpus result that was silently inflated by a past crash will differ - that is a correction.

### 6.2 Open questions for the founder

- **Q1** Where does the live database sit: inside the company root (portable, "zip the
  folder", but inside OneDrive today), or in a local non-synced folder
  (`%LOCALAPPDATA%\Pepper\<entity>\`) with backups and seal exports in the root?
  Recommendation: local folder for the live file, root for backups/exports.
- **Q2** Unit size for bulk imports: one row per unit (slowest, simplest to reason about) or
  groups (e.g. 200)? Recommendation: 1 for live feeds and answers, group for corpus imports.
- **Q3** While a run is writing, should the web app refuse answers with a plain message
  ("Pepper is posting - try again in a minute"), or queue them? Recommendation: refuse for now.
- **Q4** Backup retention: every close forever, plus 14 daily?
- **Q5** At seal, export only the chains, or the chains plus every register (2.8)?
  Recommendation: both - the register export is what makes a sealed month readable without
  Pepper.
- **Q6** Does the founder's demo tenant (`books/` tracked in git) move first or last?
  Recommendation: last, after the corpus roots have passed the parallel run.

### 6.3 What NOT to do

- No big-bang rewrite: the five steps of 4.1, each green, each reviewable.
- No ORM (`db/models.py` still describes SQLAlchemy + Alembic from ADR 0001; that plan
  predates "zero runtime dependencies" and should be retired, not revived).
- Do not touch the chains' format, the hash function, the HMAC keys or what a record
  contains. A chain that verifies today must verify, byte for byte, after import.
- Do not let the database compute or "fix" anything: no triggers that post, no default values
  for money, no cascading deletes. The engine decides; the store only stores.
- Do not dual-write as a "shadow period" (3.4).
- Do not move the shared Mind, `entities.json` or attachments into the company database.
- Do not delete or rewrite the existing JSON books, `books/` git history or `seals/`.
