# Pepper: actual engine versus the proposed architecture

Review and brainstorming document · 6 September 2026

## 1. Assessment

Pepper already has a substantial accounting prototype. My earlier plan underestimated its implementation depth and should not be used as a greenfield rebuild instruction.

Preserve the event reconstruction, obligation model, accounting domain modules, schedules, counterparty subledger, reconciliation controls, evidence tiers and decision history. The urgent work is to make their authority and persistence boundaries consistent across every entry point.

The most important distinction uncovered in this review is that **a reproducible, balanced, correctly chained posting can still be a duplicate or apply the wrong treatment**. Neither deterministic code nor cryptographic chaining proves that the economic interpretation was correct or that the financial effect occurred only once.

There are two separate priorities:

1. Protect the existing books against crashes, repeated commands, cross-account collisions, invalid postings and late writes to closed periods.
2. Ensure bank feeds, invoices, processor records and human answers all use the same evidence-to-treatment contract, with explicit limits on what memory can authorise.

## 2. Review scope and evidence

Reviewed the current working tree, including its uncommitted changes, against the three earlier Pepper architecture reports. Git HEAD was `c1844dc`; the reviewed implementation includes modifications beyond that commit. File references below identify the reviewed snapshot and can move as the project changes.

Inspected the runtime orchestrator, ledger, subledger, memory stores, evidence parser, period gate, processor integration, entity routing, API, working frontend, existing design reviews, test harness and available output artifacts.

Ran the existing regression runner using the bundled Python runtime and a synthetic test key: **142/142 tests passed**. The runner printed an expected no-reply skip within its gateway scenario. External network connections were blocked in the review process. This was not a live-provider integration test.

Ran additional synthetic probes against the actual classes and methods, using temporary roots and fabricated data. Their observed outcomes are recorded below. No engine fixes were applied and no live banking or customer-account ingestion was initiated.

Evidence labels:

- **Reproduced:** the behaviour was exercised against the current implementation.
- **Code-confirmed:** the relevant path is explicit in current code, but the full deployment scenario was not executed.
- **Design gap:** an absent control or proposed improvement, not a claim that a customer incident occurred.

This is an engineering review. It does not reassess regulatory requirements or audit every accounting treatment implemented in the repository.

## 3. Comparison with my original plan

| Area | Original proposal | Actual implementation | Revised judgment |
| --- | --- | --- | --- |
| Main pipeline | Evidence → economic event → relationship → rule → ledger | FER detectors and an obligation model precede the purchase classifier | Keep this. The actual event-first split is a strong foundation |
| Ledger | PostgreSQL transaction and immutable journals | In-memory balances plus appended journal/decision/event chains and separate JSON state | Preserve journal semantics; replace the fragmented commit mechanism |
| Memory | Approved, versioned commercial relationships | VendorMind, facets, FunctionCache, learned principles, role deck and saved answers | Reuse the machinery, but separate identity, inferred interpretation and authority |
| Named memory bus | Durable policy lookup, cache optional | `memory_bus/bus.py` is a skeleton; real memory is elsewhere | Do not implement the stale skeleton as written |
| Recognition | Rule predicates over verified facts | Tri-state kernel plus derived facts, keywords, semantics and fallback routes | Keep tri-state ownership; strengthen fact verification and unify routes |
| Scheduling | A deterministic schedule service | TemporalRegister, assets, leases and close ticks already exist | Harden occurrence commits and changes; no scheduling rewrite needed |
| Reconciliation | Bank and subledger controls | Multiple arithmetic and liveness controls already exist | Extend independent completeness and retry checks |
| Multi-entity | Tenant/entity/book scope throughout | Entity registry and per-root engine cache exist; frontend and integration routing are incomplete | Routing exists; end-to-end authorisation and write scope do not yet follow it consistently |
| Frontend | TypeScript/React application | A working vanilla-JavaScript app with live endpoints and exports | Fix correctness before choosing whether to migrate frameworks |
| Delivery plan | Build ledger, treatments, connectors, then AI | Much of this capability is already implemented | Replace the first-build roadmap with a hardening and migration roadmap |

The useful core of my earlier plan remains the posting transaction, evidence requirements, versioned memory and lifecycle model. Its schedule, initial scope and infrastructure choices need to be reset around the existing engine.

## 4. Immediate correctness findings

### F1. A crash can duplicate a financial effect while both chains verify

**Priority: P1 · Reproduced.**

`ingest_statement()` posts and records decisions before saving `processed`. That set is checkpointed every 200 rows and at completion. A process failure between those operations leaves a valid journal and decision without durable duplicate protection. Retrying creates a fresh decision ID and posts again.

Synthetic result: a 5-unit fee produced bank balance `-5.00`; an injected failure before saving `processed`, followed by reopening and reingestion, produced `-10.00`. `verify_books()` still returned true because both financial effects had internally consistent decision records.

Two live `ChainedLedger` objects opened on the same empty file also produced a broken chain after each appended one entry. Both held the same old chain head; even sequential calls through those already-open objects were enough. This did not require a difficult thread timing race.

Sources: [ingestion checkpointing](../backend/pepper/orchestrator/pipeline.py:1334), [posting](../backend/pepper/ledger/posting.py:66), [decision append](../backend/pepper/governance/audit_log.py:76).

**Change:** create a transaction boundary containing the economic-effect identity, journal, decision receipt, allocation/schedule updates and dispatch record. Use a uniqueness constraint on the stable economic effect. A fresh decision ID must not permit the same bank event to be recognised again.

A process lock is useful containment but does not solve a crash between several persisted files. Individual atomic file replacement also does not make a multi-file accounting command atomic.

### F2. Source duplicate detection is not scoped to the bank account

**Priority: P1 · Reproduced.**

The normalizer derives `bank_id` from a truncated hash of the raw row. The separately supplied `account_id` is not included. The processed set is shared by the entity's accounts.

Synthetic result: importing the same 5-unit fee row for account A and account B accepted A and returned `duplicate_skipped` for B. The two imports explicitly named different accounts. The probe used the default bank control to isolate duplicate detection; the collision happens before selection of a registered account's GL control.

Source: [source identity construction](../backend/pepper/fer/normalizer.py:99).

**Change:** separate source identity from content identity. Use connection/account/provider-object identity, source revision and a distinct economic-event identity. Where a source has no stable IDs, use an explicit import reconciliation policy that preserves legitimate identical rows and can distinguish overlapping exports. A content hash alone cannot distinguish a repeated import from two legitimate identical purchases.

### F3. The ledger mutates before validating the entire entry

**Priority: P1 · Reproduced.**

The base ledger checks the sums for literal `dr` and `cr`, appends the journal, then checks accounts while applying balances. It treats every non-`dr` direction as a credit when updating balances.

Synthetic results:

| Input | Observed result |
| --- | --- |
| One 10-unit line with direction `invalid` | Accepted; comparison saw debit 0 and credit 0, but balance moved by -10 |
| Valid 10-unit debit followed by a credit to an unknown account | Raised an error after the journal and first balance had already changed |
| Balanced debit/credit using Decimal Infinity | Accepted infinite balances |

Source: [base ledger posting](../backend/pepper/ledger/double_entry.py:48).

**Change:** validate every line, account, type, finite amount, direction, precision and total before mutating anything. Failed commands must leave both memory and persistent state unchanged. The posted kernel should also own period and authority validation rather than trusting every upstream caller to remember them.

These are low-level boundary failures. They are not evidence that normal bank imports currently produce Infinity; they show that the kernel's stated guarantees are broader than its checks.

### F4. The period gate blocks future input but allows backdated posting after close

**Priority: P1 · Reproduced.**

`require_source_date()` only compares against `active_through`. After completion it is cleared, and `closed_through` is not used to reject old accounting dates. Posting itself has no period check.

Synthetic result: opened June, successfully closed 30 June, then imported a previously unseen 20 June fee. The fee posted into June while `closed_through` remained `2026-06-30`.

Sources: [period gate](../backend/pepper/orchestrator/period_gate.py:87), [close](../backend/pepper/orchestrator/pipeline.py:2081).

**Change:** distinguish receiving evidence from posting into a period. Receive late or future evidence durably; resolve the permitted accounting date at the posting boundary. Require an explicit controlled reopening or adjustment workflow for closed periods. All channels—including suspense resolution, schedules and reversals—must pass it.

This also improves the architecture: an unfinished June close should not prevent Pepper from receiving July evidence. Receipt and posting eligibility are separate states.

### F5. The same original decision can be reversed more than once

**Priority: P1 · Reproduced.**

`reverse_entry()` rejects reversing a reversal, but it does not establish that an original decision has already been reversed. Calling it twice with the original decision ID remains possible.

Synthetic result: a 100-unit bank debit followed by two reversals of the original ID left the bank at `-100.00`, rather than zero.

Source: [reversal command](../backend/pepper/orchestrator/pipeline.py:2202).

**Change:** give correction commands stable identities; prevent more than one active full reversal of an original effect; model partial corrections separately. Include subledger, payment allocations and schedule consequences in the same transaction. Reclassifying a settled bill or depreciating asset needs its dependency history, not only mirrored journal lines.

### F6. “Seen” is being used as “successfully completed”

**Priority: P1 · Reproduced in two paths.**

**Temporary interpretation failure:** when `EmbedderUnavailable` is caught, the ingestion code adds a suspense dictionary and still marks the source processed. This branch does not post the cash movement and omits the `state: open` used by normal suspense processing.

An injected outage left bank balance at zero for a 5-unit outflow; reopening and retrying returned `duplicate_skipped`. This reproduces the exception handler's recovery behaviour, not a claim that a normal bank-fee route requires embeddings.

**Contract capture:** `capture_contracts()` saves a new contract before its eligibility checks, while `ContractRegistry.add()` rejects any future capture with the same ID as a duplicate. Correcting a halted contract did not retry recognition. Updating an already captured contract from 40 to 100 also left its clearing effect at 40.

Sources: [outage handler](../backend/pepper/orchestrator/pipeline.py:1350), [contract capture](../backend/pepper/orchestrator/pipeline.py:985), [contract registry](../backend/pepper/revenue/ifrs15.py:164).

**Change:** separate received, validated, waiting, eligible, committed and superseded states. Store revisions of source objects. A repeated committed version is a no-op; a corrected halted version is eligible for re-evaluation; a changed posted version goes through a controlled delta/correction workflow.

For bank movements awaiting interpretation, choose consistently between an approved suspense posting and an explicitly unposted source. Never label an unposted, non-retryable record as ordinary handled suspense.

## 5. Accounting authority findings

### F7. Derived assumptions can satisfy the “complete facts” gate

**Priority: P1 · Reproduced.**

The parser derives control, own-use purpose, a 36-month benefit period and `is_lease=False` for recognised hardware. `FactBase.has()` treats any non-null value as present; it does not distinguish a verified fact from a default assumption. `_coerce()` also maps an unrecognised boolean string such as `unknown` to false.

Synthetic result: `Laptops purchased for resale`, with a hardware vendor profile, produced `purpose=own_use`, `benefit_period_months=36` and an IAS 16 kernel participant. The explicit resale wording was not preserved as a competing fact.

Sources: [fact presence](../backend/pepper/cognitive/kernel.py:60), [coercion and derivation](../backend/pepper/cognitive/kernel.py:547), [use of the complete-facts verdict](../backend/pepper/orchestrator/pipeline.py:1826).

**Change:** give facts separate value, provenance, verification state and authority scope. Keep inferred defaults as candidates. Required recognition predicates must specify the permitted evidence level. Conflicting explicit text and a default should trigger resolution, and unknown booleans must remain unknown or be rejected.

The issue extends beyond AI: a deterministic parser can invent a decision-driving assumption just as a model can. Both need the same validation boundary.

### F8. The accounting outcome depends on the ingestion channel

**Priority: P1 · Reproduced for invoice capture.**

`capture_invoices()` chooses an expense function and opens the invoice directly against its expense account. It does not run the asset/prepayment recognition path used for purchases from bank feeds.

Synthetic result: an invoice for `office furniture desk for own use`, amount 2,500, posted debit Administration and credit Trade payables. The path did not request or evaluate asset-recognition facts. Whether that actual purchase qualifies for capitalisation depends on its evidence and policy; the architectural failure is bypassing that decision entirely.

Source: [supplier invoice capture](../backend/pepper/orchestrator/pipeline.py:947).

Processor ingestion has a related shortcut. `derive_contract()` supplies approval and contract-criteria booleans and treats a sale without periods or an explicit prepaid marker as satisfied on the sale date. Those values are supplied by an adapter, not independently established evidence of performance.

Sources: [processor contract derivation](../backend/pepper/processors/base.py:56), [Stripe invoice conversion](../backend/pepper/integrations/stripe/sync.py:91).

**Change:** each source adapter produces observations. A common event assembler joins observations into the relevant recognition or settlement event. The same treatment engine then evaluates evidence and policy regardless of whether the first observation came from a bank, invoice, processor or user.

A processor capture proves collection under the source's semantics; it must not automatically fill all recognition predicates. Split contract, obligation, bill, payment and performance occurrence into distinct objects.

### F9. Existing memory is more than vendor lookup, but less than approved relationship policy

**Priority: P1 for unattended reuse · Code-confirmed.**

The current implementation already improves on a blanket vendor lock: it has canonical identities, facets and an entity/relationship/essence function cache. That work should be retained.

The remaining gaps are material:

- Cached functions sourced from principles return without checking current policy, source revision or approval. Rechecking exists for some model-origin entries, but not all cache sources.
- An opaque `general` essence still collapses reuse to something close to vendor-level. The code flags it but continues posting.
- Material model-derived function choices generate review flags after selecting an outcome; they do not require approval before posting.
- Saved answers are keyed by a short counterparty key, derived from the first signature token. They have no contract/event/effective-date scope and are supplied as document facts on later purchases.
- Vendor identity can become PROVEN and locked through repeated sightings plus enrichment. Repetition validates recurrence; it does not independently validate all facts in an enriched business profile.

Sources: [function cache](../backend/pepper/mind/cost_classifier.py:326), [non-blocking materiality flags](../backend/pepper/orchestrator/pipeline.py:2011), [answer persistence](../backend/pepper/orchestrator/pipeline.py:2071), [counterparty key](../backend/pepper/orchestrator/pipeline.py:1079), [vendor evidence ladder](../backend/pepper/mesh/vendor_mind.py:441).

**Change:** preserve identity memory, but add a separate approved interpretation record: entity/book, counterparty, contract/product/event role, evidence requirements, effective interval, version manifest, limits, approver and suspension state. Name automatic-posting permission separately from confidence. Old model guesses and human answers should not acquire unlimited recurring scope implicitly.

The named `memory_bus/bus.py` is not the missing engine. Implementing its current `vendor_id -> rule_id` contract would reintroduce the very scope problem the current facets and essence cache partly address.

## 6. SaaS and artifact findings

### F10. The frontend drops the selected entity when asking for options and posting an answer

**Priority: P1 · Code-confirmed across frontend and API.**

Most reads include the selected entity. `liveOptions()` omits it, and `sendAnswer()` submits only `bank_id` and `target`. The API accepts a blank entity and `_Scoped` resolves it through the default context. The comment saying a write must name its tenant is not enforced.

Resulting risk: a user looking at entity B can receive a not-found result from entity A, or resolve an item in default entity A if the same bank ID exists there. F2 makes identical IDs across contexts a concrete concern.

Sources: [frontend options and answer](../frontend-display/index.html:923), [API write scope](../backend/pepper/web/api.py:1093).

**Change:** capture entity and evidence/decision version when opening the review card; submit them on every related request. Require a nonempty valid write scope on the server and authorise it against the signed-in user's membership. Bind the result back to the original card even if the picker changes mid-request.

### F11. Stripe connection scope and ledger scope can diverge

**Priority: P1 before more than one connected tenant · Code-confirmed.**

`_run_sync()` selects credentials with `client_for(tenant)`, then constructs the engine using `pepper_factory()` without that tenant. The CLI wires the factory as `lambda: Pepper(ROOT)`. A signed webhook can trigger a loop over all connected tenants while each uses that same ledger factory.

Sources: [sync factory](../backend/pepper/integrations/stripe/routes.py:26), [webhook fan-out](../backend/pepper/integrations/stripe/routes.py:100), [CLI wiring](../backend/pepper/main.py:212).

**Change:** use one server-owned mapping from authenticated provider account to connection, entity and book. Construct the engine from that mapping. Signature verification proves the sender; it does not select the correct customer's books. Use durable queued jobs instead of daemon threads and store the last error alongside sync progress.

### F12. Auth and actor propagation are deployment gaps

**Priority: P1 before hosted customer access · Design gap confirmed in code.**

The current app intentionally binds to localhost and documents absent auth. Entity routing does not check user membership, and the answer route does not propagate an authenticated actor into `as_actor()`.

Sources: [documented local posture](../frontend-display/README.md), [answer execution](../backend/pepper/web/api.py:1104), [actor support](../backend/pepper/orchestrator/pipeline.py:630).

This is not a claim that the current server is publicly exposed. It means the existing multi-entity tests prove separation for supplied IDs, not that one customer cannot request another customer's ID. A reverse proxy authenticating a person is only part of the solution; book-level action authorisation must also occur on the server.

### F13. Processor lifecycle and currency handling need narrower declared scope

**Priority: P1 for supported live processing · Partly reproduced, partly code-confirmed.**

The Stripe adapter multiplies every minor-unit amount by 0.01. Calling that converter with JPY 1,000 returns 10.00. This is harmless only if the adapter rejects unsupported currencies before interpreting their amounts; it currently constructs those values first. Stripe explicitly documents zero-decimal currencies and operation-specific currency exceptions. [Stripe currency documentation](https://docs.stripe.com/currencies?locale=en-GB)

It also selects invoices based on nonzero `amount_paid`, uses that amount as contract value, and takes the service period from only the first line. Combined with F6's immutable-ID capture, a partial payment can freeze the initial recognised amount and a later payment can be treated as a duplicate. Stripe supports partial invoice payments, so this is an input lifecycle the adapter must explicitly handle or refuse. [Stripe partial payments](https://docs.stripe.com/invoicing/partial-payments?locale=en-GB)

Source: [Stripe normalization](../backend/pepper/integrations/stripe/sync.py:27).

**Change:** validate supported currency and unit metadata at the adapter boundary. Import invoice totals, lines, payment allocations, credits/refunds and revisions separately. An unsupported bundle, currency or payment lifecycle should generate a specific exception, not a plausible simplified contract.

### F14. The export can look complete while containing partial or mismatched detail

**Priority: P2 · Code-confirmed.**

The workbook export requests only `limit=5000` journal entries and does not paginate. Statement requests carry the selected date range, while journal and several detail requests do not. Each endpoint failure is converted to null and omitted, then the export can still report success. After awaiting data, the filename uses the then-current selected company, without preserving the original entity selection.

Sources: [workbook export](../frontend-display/index.html:1965), [journal pagination](../backend/pepper/web/api.py:727).

**Change:** generate exports from a pinned entity/book/period/ledger-cutoff manifest. Fetch all required pages, reconcile detail totals to the statement snapshot, and surface failed sections explicitly. Prefer one server-side export operation when delivering a financial record; preserve the existing workbook presentation if useful.

### F15. A pack hash does not yet identify everything that made the decision

**Priority: P2 · Code-confirmed.**

`knowledge_pack_version()` hashes principle Markdown at engine construction. Actual outcomes also depend on event definitions, the role deck, chart/configuration, learned caches, parser/calculator code and evidence. Some function principles load through a module-global source-tree directory instead of the tenant's pack. Therefore the decision's pack stamp does not fully pin its executed meaning.

Sources: [pack hash](../backend/pepper/governance/audit_log.py:28), [pack assignment](../backend/pepper/orchestrator/pipeline.py:306), [global function principles](../backend/pepper/mind/cost_classifier.py:137).

**Change:** retain a release manifest and the relevant input snapshot: code artifact, rule/predicate versions, chart, book policy, relationship version, fact provenance and rates. Reproducing an old calculation must use those retained versions. Hashing documents without retaining all executed dependencies is an incomplete replay contract.

## 7. What the existing artifacts actually establish

The repository's initial architecture/data-model documents describe a Redis/PostgreSQL design that is not the active storage implementation. `db/models.py`, `mesh/graph.py`, `memory_bus/bus.py` and `ingestion/raw_store.py` are scaffolds; their existence should not count as runtime coverage.

The README mentions 39 tests, the generated map mentions 95, and the current runner contains 142. The frontend README also lists features as unwired that now have implementation. Documentation has drifted in both directions: some implemented work is understated, and some intended guarantees are overstated.

The saved `books/ifrs_engine_report.json` reports 33 evaluated cases with 100% correctness, including two abstentions, and lists 13 skipped cases. That is useful targeted evidence, not proof of complete accounting lifecycles or production readiness. The semantic candidate report is dated 26 July and measures candidate/baseline behaviour; it is not a current end-to-end acceptance result.

The latest visible full-run log announced 15,000 input rows, five companies and 60 accounts, but the inspected log ended after starting the first company. The inspected run folder did not contain a completed close/score report. This review does not treat an incomplete artifact as a failed accounting run or as successful validation.

**Improvement:** make each run emit a manifest with code revision plus working-tree digest, source hash, pack/config versions, executed stages, excluded cases, model configuration, completion status, reconciliation results and score denominator. Separate semantic classification, financial correctness, operational recovery and UI scope tests.

## 8. Architecture I would now recommend

Keep the current engine behind a narrow accounting-command interface. Source adapters and UI actions should enter through that interface rather than directly mutating registers and journals.

```mermaid
flowchart TD
    S[Bank, invoice, processor and user evidence] --> I[Durable receipt and source revisions]
    I --> F[Typed facts with provenance and verification]
    F --> E[Economic event and obligation matching]
    E --> M[Identity memory and approved relationship context]
    M --> R[Existing rules and accounting domains]
    R --> P[Validated posting proposal]
    P --> C[One accounting transaction]
    C --> J[Journal and decision receipt]
    C --> A[Allocations and schedule occurrences]
    C --> D[Stable effect identity and dispatch record]
    J --> V[Reconciliation and closed snapshots]
    V --> U[UI and exports with pinned scope]
```

The critical shared object is a posting proposal containing: book/entity, economic event and effect ID, evidence snapshot, rule/policy/relationship versions, lines, allocation changes, schedule changes, accounting date, authority and expected state versions. Only the commit boundary can turn it into posted state.

### Storage choice

For the intended hosted SaaS, PostgreSQL remains my recommended destination. Migrate state through narrow interfaces while retaining the existing Python accounting functions.

For an explicitly local, operator-run pilot, SQLite is a credible intermediate option and is available through Python's standard library. It offers real transaction semantics, unlike coordinated JSON writes. SQLite documents its atomic-commit design and locking constraints. [Atomic commit](https://www.sqlite.org/atomiccommit.html), [transactions](https://www.sqlite.org/lang_transaction.html)

Choose the bridge only if the local deployment will remain useful long enough to justify it. A database does not solve these issues unless all financial state participating in one command is actually inside the same transaction.

The repository is currently inside OneDrive. My operational recommendation is to keep active transactional books in dedicated local/server storage and sync verified backups or exports. This is a precaution about concurrent file synchronisation, not a finding that OneDrive caused the reproduced failures. SQLite also explicitly limits WAL use to processes on the same host, not network filesystems. [SQLite WAL constraints](https://www.sqlite.org/wal.html)

### Language and framework choice

Retain Python. No observed defect suggests a language-performance problem. Keep the existing frontend while fixing entity scope and export correctness; a later TypeScript migration can make request/response contracts easier to enforce but is not itself a financial control.

Do not prioritise Redis, Kafka, a graph database, Temporal the workflow product, extra agents or a larger model. Pepper's existing `TemporalRegister` is its own scheduling module; it is not the Temporal platform mentioned as an optional future tool in my earlier plan.

## 9. Brainstorming: changes with the greatest payoff

| Idea | Why it fits this engine | Small experiment |
| --- | --- | --- |
| Treat interpretation as a reusable, approved policy | Existing facets/cache can become candidates for explicit relationships | Convert one recurring supplier to a versioned relationship with required evidence and a suspend action |
| Make every source tell the same story | Current invoice and bank routes diverge | Present the same purchase invoice-first, bank-first and processor-first; compare final books and schedules |
| Separate cash completeness from recognition completeness | Suspense is already central to Pepper | Show bank movement captured, treatment unresolved and close impact as separate states |
| Challenge deterministic rules as aggressively as models | The evidence parser can supply incorrect defaults | For each positive fixture, add a similar event with a changed purpose, term, ownership or counterparty |
| Make correction a lifecycle operation | Assets, open items and schedules already have dependencies | Reverse a partially settled invoice and a partly depreciated asset; check every linked balance |
| Make uncertainty visible and resumable | Current halts and retries conflate several states | Correct one missing fact and resume only the affected event revision |
| Use independent totals to judge automation | Existing controls already look beyond balance equality | Check cash completeness, gross classification differences and schedule releases separately |
| Pin the financial view | Current UI reads several moving files/endpoints | Generate one report using an explicit cutoff and prove its details reconcile |
| Keep promotion evidence independent | Role and vendor memory learn from repeated observations | Require separate evidence/approval for increased authority; evaluate on unseen relationship changes |

A useful product distinction would be **relationship-level explanation with event-level validation**. The founder should answer a stable question once where appropriate, while Pepper checks that the next event really falls under that answer. That preserves the original vision without allowing a broad vendor answer to become permanent accounting authority.

## 10. Revised work order

| Order | Work package | Exit condition |
| --- | --- | --- |
| 1 | Add regression cases for reproduced failures | Current suite visibly exposes duplicate replay, invalid posts, closed-period writes, repeated reversal and swallowed retries |
| 2 | Stabilise the financial commit boundary and identity model | Crash injection at every persistence step produces one complete effect or a safely retryable command |
| 3 | Enforce period, correction and revision lifecycles | All mutation paths obey the same date and version rules |
| 4 | Fix entity propagation across frontend/API/Stripe | A selected book cannot be changed by missing scope, default routing or provider credential mismatch |
| 5 | Unify facts and treatment eligibility across channels | Equivalent evidence produces equivalent financial outcomes independent of arrival order |
| 6 | Add approved relationship versions and invalidation | No cached decision bypasses changed facts, policy or approval |
| 7 | Make exports and acceptance runs complete and reproducible | Scope, cutoff, exclusions, pagination and failed sections are explicit |
| 8 | Add hosted identity, action authorisation and operations | Customer access is isolated and recovery is tested before unattended customer use |

Use the existing 142 tests as the baseline and add failure cases at these boundaries. Do not expand the accounting catalogue or restart the interface as the first response to these findings. The most valuable next milestone is one existing accounting lifecycle that survives interruption, correction, source changes and entity switching without changing its financial meaning.
