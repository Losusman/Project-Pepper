# Design review — the ground-zero plan vs what we built

*2026-08-20. The exercise: knowing exactly what Pepper must do — deterministic IFRS core,
models as clerks, evidence-first refusal, human loop, ERP ahead — design it from a blank
page, then diff that design against the repo at `32b4c48`. No code was changed. Numbers
below are measured, not felt.*

---

## The verdict in one sentence

**The accounting is right and the philosophy held; the architecture's weakness is that
every cross-cutting obligation is a convention someone must remember, not a contract the
system enforces — and the audit proved that memory fails at a measurable rate.**

---

## 1. The ground-zero blueprint

If I started today, the core would be organised around one idea:

### A. The Domain Module contract

Every accounting domain — transfers, mortgages, leases, disposals, prepayments, revenue —
is one object implementing one interface:

```python
class Domain:
    name: str
    def chart(self)      -> dict      # GL lines it needs, with families
    def settle(batch, ctx)            # pass-1 batch claims (transfers, lender stmts…)
    def handle(txn, ctx) -> Outcome   # pass-2 row handling, or None
    def schedules(ctx)   -> legs      # future postings for the Temporal Register
    def invariants(ctx)  -> checks    # ITS OWN roll-ups — register == control
    def noted(self)      -> accounts  # movement-note controls it owns
    def routes(self)     -> mapping   # decision route -> movement type
    def questions(item)  -> ask       # how to enrich a parked item (disposal shortlist…)
    def liveness(ctx, period)         # expected-but-absent checks (missed payments)
```

The engine *assembles* the chart, the settlement passes, the close invariants, the
T-account list, the movement mappings and the liveness sweep from whatever domains are
registered. A domain that ships without `invariants()` is visible in code review because
the method is missing — not because someone remembered a checklist.

### B. One Outcome type, one Question type

`_process_txn` returns route *strings*; ingest summaries are ad-hoc counter keys
(`"LENDER(PARKED)"`, `"SUSPENSE(UNKNOWN)"`); resolution actions travel as magic strings
(`"disposal:VAN1"`). Ground zero: a typed `Outcome(kind, domain, refs)` and
`Question(ask, options, resolution)` — which then *are* the API schema the ERP needs,
instead of a translation layer over strings.

### C. A unit of work for state

Twelve subsystems each own a file and save themselves (`def _save(self)` exists in **12
modules**). There is no transaction boundary across files: a crash between the journal
append and a register save leaves them disagreeing until an invariant notices. Ground
zero: one `commit(decision)` that flushes the journal, the decision, the events and every
dirty register together. This is also precisely the seam the Stage-7 database migration
needs — with it, the migration is a storage swap; without it, a rewrite.

### D. One amortisation engine

Annuity, straight-line, rate paths, advance/arrears, final-period-absorbs-rounding — one
`Schedule` object. Today the mechanics live in `terms.py`, `mortgage.py` and `leases.py`
as three siblings, and the rounding-absorption rule is written independently in each
place it applies.

### E. GL names as constants

`"Interest expense"` is typed in **6 files**, `"Mortgage payable"` in 4. The chart's
refusal of unknown accounts is a good backstop against typos, but names-as-constants make
refactors greppable and the em-dash in `"Accumulated depreciation — ROU"` stops being a
trap.

### F. A `Register` base class

Twelve hand-rolled load/save/add implementations, and the lease subledger is a bare dict.
One generic register with dirty-tracking and a roll-up hook kills the copy-paste and
gives C (the unit of work) something uniform to flush.

### G. Test infrastructure to match the discipline

The suite is fast (10s / 95 tests) and the saboteur habit is real — but the root-builder
is **copy-pasted 18 times** in `test_core.py`, saboteur checks are run by hand in the
terminal and then thrown away, and only IFRS 16 has an executable worked-example bank.
Ground zero: a shared fixture; a saboteur *file* (rule → mutation → test that must fail)
run by the suite itself; an example bank per standard; and **one integration test that
lives a whole company** — ingest, lease, mortgage, disposal, close, verify — because the
audit's worst finding (orphaned tick entries) sat exactly on a seam no unit test crosses.

---

## 2. The diff — where as-built diverges, with the evidence

The five domains added this month, against the five obligations each had. **✗ = shipped
missing, later found by audit, not by structure:**

| domain | chart lines | invariants (roll-up) | noted (T-accts) | liveness | attribution |
|---|---|---|---|---|---|
| banking/transfers | ✓ | ✓ (transit=0) | ✗ per-account controls | — | ✓ |
| mortgage | ✓ (after a crash) | ✗ never wired | ✗ named controls | ✗ missed DD silent | ✓ |
| leases | ✓ (after a crash) | ✗ claimed in docstring, absent | ✓ | ✗ rent-review unmatch | ✗ tick orphans |
| disposals/assets | ✓ | ✗ claimed in docstring, absent | ✓ (own note) | — | ✓ |
| T-accounts | — | ✓ (ties to GL) | static list only | — | — |

**Every domain missed at least one obligation.** Two of them carry docstrings *claiming*
the missing invariant exists. That is not carelessness — five domains were built in three
days at high quality — it is what happens when a five-point checklist lives in heads
instead of in a type. The blueprint's Domain contract makes this table structurally
all-✓: you cannot register a domain without answering each column.

Secondary diffs, same root cause:

- `chart()` obligation surfaced twice as a **runtime crash** ("account not in chart:
  Interest expense") — the mandatory GL lines were discovered by dying, because nothing
  asks a domain for its chart.
- `movements.ROUTE` completeness is enforced by a *test that greps the source* for
  `route="…"` — a good patch that exists only because routes are strings, not Outcomes.
- The gateway re-derives direction from the sign of a string amount — a second
  implementation of a convention the normalizer already owns.

---

## 3. What I would build exactly the same way

This matters as much as the diffs. The clean-sheet design keeps, unchanged:

- **The refusal philosophy** — evidence ladders, three-state verdicts, suspense-blocks-
  close, UNKNOWN as the default event. This is the product and it is right.
- **The three hash chains** (journal, decisions, events) and the completeness invariant.
  The audit leaned on them all day; they held.
- **the_mind as founder-editable markdown** with executable examples. The IFRS 16 bank
  (53 examples, 23 executed by the suite) is the best pattern in the repo — the diff is
  only that the other standards deserve the same.
- **The Temporal Register** — one mechanism for everything that happens across time.
- **The clerk boundary** — models extract facts, tables decide, the ledger refuses
  unattributed writes. Rillet cannot copy this cheaply; it is the moat.
- **The live-testing rule and the saboteur habit** — they caught real bugs this week.
- **Narrative commits** — the git history is a design document; onboarding the frontend
  developer is materially easier because of it.

---

## 4. Improvement points, ranked by when

| # | Improvement | When | Why then |
|---|---|---|---|
| 1 | **Domain contract (A)** — extract it *as* the monolith split | Stage 0, first act | The split is happening anyway; doing it as "move methods to modules" reproduces the convention problem. Doing it as "make modules answer the contract" fixes the whole ✗ table permanently. |
| 2 | **Outcome + Question types (B)** | Stage 0, with the API design | They *are* the API schema. Designing REST payloads over route-strings builds a translation layer we then keep forever. |
| 3 | **Unit-of-work commit (C)** | Seam during the split; enforce before Stage 7 | Cheap to cut the seam while everything moves anyway; mandatory before two users share a root. |
| 4 | **Saboteur file + integration life-test + shared fixture (G)** | Immediately — before the split | The split is the riskiest refactor yet; the life-test is what makes it safe. The 18 fixtures collapse into one as a by-product. |
| 5 | **One Schedule engine (D)** | Opportunistic — next time any of the three is touched | Consistent today; consolidate on contact rather than as a project. |
| 6 | **Register base (F), GL constants (E)** | During the split, mechanical | Free while files are moving. |
| 7 | **What NOT to do** | — | No DB rewrite now (files + unit-of-work carry the demo). No rewrite of the_mind. No touching the chains. No inventing an event-bus/queue architecture an SME ledger doesn't need. |

---

## 5. Process findings — how the building itself can improve

Honest ones, from this month's history:

1. **Extract the contract after the second repetition, not the fifth.** The five-domain
   table above was predictable by domain #2 (mortgage): the same five obligations, the
   same misses. The working rule "surgical changes" was read as "don't restructure",
   when the surgical move *was* the restructure.
2. **Docstring claims must be executable.** Two modules documented invariants that did
   not exist. New rule: a docstring may explain *why*; anything that says the system
   *does* something belongs in `invariants()` or a test.
3. **Stop writing Python through bash heredocs.** The `\b`-to-backspace corruption burned
   real time on at least five occasions this week, and once truncated a file to zero
   bytes while its own verification passed (`0 == 0`). File edits go through the editor
   tools; generators go in `tools/`, never inline.
4. **The checklist that keeps being re-derived should be a template.** Every "new rule"
   session ends the same way: test → saboteur → commit with the why. That rhythm is
   excellent and entirely manual; the saboteur file (G) institutionalises the half of it
   that currently evaporates.
