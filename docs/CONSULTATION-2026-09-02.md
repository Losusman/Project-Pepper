# Pepper — from-scratch consultation, 2026-09-02

Written after four corpus runs (Mee Dee, NCTech, Nehby, Smart Wear) and the defect register
that came out of them. Three parts: controls so this class of failure cannot recur, how I
would structure the same capability from scratch, and the dashboard / exports review.
Brainstorm only. Nothing here is implemented.

---

## The one-sentence diagnosis

**The engine has an immune system against the model and none against its own rules.**

Every guard in Pepper — the person guard, the licence, the closed-world lanes, the hash
chains, the refusal to post an unattributed entry — protects against the *LLM* being wrong.
And the LLM was not wrong. Not one of the ~£16m of misstatements came from a model. They came
from deterministic detectors: `reserve` inside `RESERVED`, `fee` inside `ADVISORY FEE`,
`Google` routed to marketing, an interest lexicon reading a sign off a feed. Deterministic
is not the same as correct, and the rules were trusted in a way the model never was.

The mechanism, in one line from the audit trail:

    event BANK_FEE  |  tier CORROBORATED  |  evidence: pattern:fee; merchant:none

The record says "I did not identify the merchant" *and posts anyway at the second-highest
tier*. The tier was declared by the detector's author, not derived from the evidence.

Stated as a data-structure problem, which is what makes it controllable: a posting needs
six things —

    1  a claim            "this is a bank fee"
    2  evidence           atoms: pattern:fee, merchant:none
    3  a tier             that FOLLOWS FROM the atoms
    4  a treatment rule   BANK_FEE -> Dr Bank charges / Cr Bank, cited
    5  the rule's         preconditions, satisfied by the facts
    6  a tier             at or above the rule's minimum

Pepper has 1, 2, 4 and 6. **It does not have 3 or 5.** The tier is asserted by whoever
wrote the detector, and a citation is a string attached after the choice. Everything in
Part 1 is about making 3 and 5 exist.

---

# Part 1 — Controls, not fixes

Each names the failure it makes impossible, the mechanism, and the saboteur that proves the
mechanism is alive. A control without a saboteur is a comment.

## 1.1 The tier is a function of the atoms — never declared

**Prevents:** a detector asserting CORROBORATED while citing `merchant:none`. Every future
detector doing the same thing, before it is written.

**Mechanism.** Detectors lose the right to name a tier. They emit *atoms only*. Atoms are
typed, and the typing lives in the Mind (`the_mind/evidence.md`), authored like the events:

    STRUCTURAL   the bank or a register asserted it:
                 rail:fee · registry:<own account> · payable:<invoice> · paired:<counter-leg>
    IDENTITY     a known party: merchant:<name> · role:<role> · customer:<id>
    PATTERN      a lexicon hit: pattern:<name>
    HISTORY      recurrence:<n>x · history:amount-match
    ABSENCE      the engine looked and found nothing:
                 merchant:none · registry:none · history:none

One function, the only one in the codebase, maps a set of atoms to a tier:

    PROVEN         >= 1 STRUCTURAL, and no ABSENCE
    CORROBORATED   >= 1 PATTERN and >= 1 atom that is neither PATTERN nor ABSENCE
    INFERRED       PATTERN only  — or ANY ABSENCE atom present, whatever else is there
    UNKNOWN        nothing earned

The ABSENCE cap is the whole point. `merchant:none` is a *good* atom — it is the engine
being honest — and honesty must cost confidence, not buy it.

**Saboteur.** `["pattern:fee", "merchant:none"]` must tier as INFERRED. `["pattern:fee",
"registry:citi-savings"]` must tier as CORROBORATED. `["rail:fee"]` must tier as PROVEN.
Three assertions, permanent.

**What it subsumes.** This makes the "no gate may pass on absence" lint mostly unnecessary:
a detector may still test `if merchant is None`, but the worst it can do is emit
`merchant:none`, and the tier function caps it. Absence stops being a permission because
absence can no longer set a tier.

**What it changes in the code.** Every `return "CORROBORATED", [...]` in `detectors.py`
becomes `return [...]`. The 20-odd hardcoded tier strings disappear. `_pick()` sorts by
computed tier. About 40 lines net.

## 1.2 A citation is a predicate the facts must satisfy

**Prevents:** `IAS 1.103` — a presentation paragraph — attached to 284 recognition decisions
as decoration. And, more generally, any posting whose cited rule did not actually apply.

**Mechanism.** Every principle in the Mind that can justify a *posting* declares what it
requires:

    id: IAS16.7
    kind: recognition
    requires:
      - tangible == true
      - control_obtained == true
      - benefit_months > 12
      - cost >= capitalisation_floor
    posts: capitalise

    id: EV-FEE
    kind: recognition
    requires:
      - any_of: [rail == fee, counterparty_role == BANK]
    posts: BANK_FEE

    id: IAS1.103
    kind: presentation          # cannot be the sole citation on a posting

At posting time the engine evaluates `requires` against the fact base. Every predicate true:
the citation is valid and the entry posts. Any predicate unresolvable: the entry **parks with
that predicate as the question** — which is a far better question than "what economic event
was this?". Any predicate false: the rule does not apply, next candidate.

McKinsey under this: `rail == fee` false, `counterparty_role == BANK` unknown → parks with
"is McKinsey & Company a bank?" — which nobody will answer yes to.

**Saboteur.** Post a cost citing IAS 16.7 with `tangible=False`. Must not post. Post citing
IAS 1.103 alone. Must fail lint.

**What already exists.** The cognitive kernel does exactly this for IAS 16 vs IAS 40
(`FactBase`, `reason()`, HALT on missing facts). The control is: *every* posting path goes
through a `requires` check, not only the capital ladder. The kernel was built as the
exception; it should be the rule.

## 1.3 Citation kinds — a posting cites recognition, not presentation

**Prevents:** the specific `IAS 1.103` failure, mechanically, without waiting for 1.2.

**Mechanism.** Every `rule:` block in the Mind carries `kind: recognition | measurement |
presentation | disclosure`. Lint: a decision record whose only citation is `presentation`
or `disclosure` is invalid. This is a one-line addition to each principle file and a
five-line lint. It would have flagged 284 rows on the first run.

**Saboteur.** A decision citing only IAS 1.103 fails the suite.

## 1.4 Conflicting evidence parks — it never picks

**Prevents:** the transfer legs where the feed's sign said *in* and the narrative said *out*,
and the engine silently followed the narrative. Ten rows, £18.5m, 324 direction errors.

**Mechanism.** When two evidence sources disagree on a *direction* or an *amount*, the row
parks with both readings shown. Direction is bank fact; narrative is bank prose; a system
that quietly prefers prose to fact will be wrong exactly when it matters. The general rule:
**disagreement between atoms is itself an atom** — `conflict:direction` — and it caps the
tier at UNKNOWN.

**Saboteur.** A row with `amount > 0` and narrative "TO <own account>" must park, not post.

## 1.5 One lexicon, word-bounded, registered, each pattern with its negative

**Prevents:** `reserve` ⊂ `RESERVED`, and every substring collision to come.

**Mechanism.** `lexicon.py` is the only module permitted to compare narrative text to a
pattern. Tokenised, word-bounded. Every pattern lives in a registry row with the atom it
emits and the string it must *not* match:

    RESERVE_ACCOUNT   "TRANSFER TO RESERVE"   not "RESERVED CAPACITY"   -> registry:reserve
    BANK_FEE_WORD     "MONTHLY ACCOUNT FEE"   not "ADVISORY FEE"        -> pattern:fee
    INTEREST          "CREDIT INTEREST"        not "INTEREST-FREE"       -> pattern:interest

A lint fails the suite on any `re.search` / `in` against a narrative outside the lexicon.

**Saboteur.** The negative example in every row. The registry *is* the test file.

**Corollary.** `cfg.own_accounts = ['savings pot','vault','reserve']` is deleted. The
AccountRegister exists, holds `Metro Bank NCTech Reserve` as an object with a subtype, and
was being bypassed by a three-word substring list. When a structured source exists, the
unstructured fallback is removed, not kept alongside — two mechanisms for one question and
the weaker one wins.

## 1.6 Reachability over every declared thing

**Prevents:** IAS 38 and IFRS 16 accounts with zero lines across four companies;
`bank_txn_uid` emitted and never consumed; the three events nothing could fire.

**Mechanism.** The M1 contract, extended from events to everything the Mind declares:

    every enabled event        has a detector or a deck route            (done, M1)
    every chart account        is the target of >= 1 posting rule
    every posting rule         targets an account that is in the chart
    every emitted field        has a consumer
    every declared standard    fired >= 1 posting in the corpus run,
                               else the run reports "IFRS 16: 17 principles, 0 postings"

The last is liveness for *capabilities*. It would have said, on the first run: "IAS 38:
declared, never exercised."

**Saboteur.** Disable a detector; the suite names the orphaned event. Remove a posting
rule; the suite names the orphaned account.

## 1.7 A repeated decision is reviewed before it is repeated

**Prevents:** the same wrong answer 107 times on the same signature. The engine had 107
chances to notice it was doing the same uncertain thing and took none of them.

**Mechanism.** The immune system watches *amounts* per counterparty. Turn it on *decisions*:
when the same signature produces the same event at INFERRED (or with any ABSENCE atom) more
than N times, the (N+1)th row surfaces for review *before* it posts — "McKinsey & Company:
posted to Bank charges 5 times on `pattern:fee` alone. Confirm the role?" One answer governs
the rest.

This is the per-counterparty idea (Part 2.2) as a control rather than a redesign. It can
ship without the graph.

**Saboteur.** Six identical INFERRED rows for one signature; the sixth must park.

## 1.8 The harness runs the lifecycle and the score is gross

**Prevents:** months of "81.3% correct" over books with zero depreciation. Nehby looking
filable at a £223k loss because four errors cancelled.

**Mechanism.**

- The corpus run is `ingest → processor sync → close → statements → controls`. Not ingest.
- Two numbers per change, both must not worsen: **gross absolute misclassification** (never
  net) and **suspense as a share of gross assets**. A change that lowers suspense by raising
  misclassification is a regression. The cheapest way to clear suspense is to post more of
  it wrongly.
- The five zero-model controls are part of the score.
- The four files are CI. Every commit runs them.

**Saboteur.** A commit that deletes the close step must fail, not lower a number.

## 1.9 The corpus never teaches the Mind

**Prevents:** a registry that learns `10PEARL` and `HALEWOOD JOINERY` from generated data
and looks better on these files and no better on a client.

**Mechanism.** A test run never writes to the shared Mind — mesh, deck, learned caches. Seed
knowledge is world facts; corpus-derived knowledge is quarantined to the run root.
Asserted: `git status the_mind/` empty after every run.

## 1.10 The audit trail is a queue, not a log

The trail said `merchant:none` 199 times and `IAS 1.103` 284 times. It was telling the
truth in its own field, and it is 957 KB of JSONL. Anything the engine records about its own
uncertainty becomes a queue with an owner — "posted on absence", "presentation-only
citation", "conflicting evidence" — or it will be ignored exactly as it was.

---

# Part 2 — How I would structure it from scratch

Everything the engine achieves today is worth keeping, and the deterministic core — ledger,
chains, attribution, subledger, temporal register, invariants — held under fire in all four
files. Don't touch it. The **shape** around it is what I would change.

The current shape is **row-centric**: walk the bank feed, decide each line from its own
string. That is why the failures look the way they do. Twenty-eight payments to Halewood
Joinery produced twenty-eight identical questions, and each was decided — or parked — alone.
A bookkeeper does not work that way. A bookkeeper asks "who is Halewood Joinery?" once.

## 2.1 The layers

    0  FACTS         bank rows, processor rows, invoices, contracts, documents.
                     Immutable, provenanced, never interpreted at this layer.

    1  THE GRAPH     counterparties, own accounts, contracts, assets, leases — NODES.
                     A transaction is an EDGE: counterparty -> own account, amount, date.
                     Halewood Joinery is one node with 28 edges.

    2  RECOGNITION   CLAIMS about nodes, with atoms and a computed tier (1.1):
                       node   cp:halewood-joinery
                       claim  ROLE = CONSTRUCTION_CONTRACTOR
                       atoms  pattern:contractor · recurrence:28x · role:answered:founder
                       tier   PROVEN (a human answered)
                     One claim. One question if it parks. Mesh, deck, lexicon, clerk all
                     live here. Nothing here posts.

    3  TREATMENT     pure functions, one per standard:
                       treat(edge, claims(node), facts) -> legs + citation
                     The citation's `requires` were evaluated (1.2). This is where the
                     standards live, each a module with one contract (2.3). Nothing here
                     reads a narrative string.

    4  THE BOOKS     append-only, hash-chained, attributed. Unchanged.

    5  THE PERIOD    close, controls, statements, seal. Lifecycle mandatory (1.8).

Two boundaries carry the design. **Recognition is separate from treatment** — today
`_fee_family` recognises "fee" *and* decides the posting in one function, which is exactly
why it could post on nothing. **Recognition is per node, not per row.**

## 2.2 Decide per counterparty

The single largest change, and it is both accuracy and product.

Today: 294 UNKNOWN rows at Mee Dee → 294 inbox cards. Per node: 24 `THE TRADE DESK` rows
→ one card — *"The Trade Desk, 24 payments, £5.9m, monthly. Media platform. Client
pass-through or your own spend?"* — and the answer classifies all 24 and every future one.
Halewood becomes one card. Equinix becomes one card. Suspense collapses by roughly an
order of magnitude with no new rule, and it collapses the way a human would collapse it.

The mechanics:

- **Posting stays per row.** A claim is about the node; treatment runs per edge. Twenty-eight
  payments still produce twenty-eight journal entries. One recognition, twenty-eight
  treatments.
- **Facets exist.** The mesh already has `facet_of` — AWS-the-infrastructure vs
  Amazon-the-retailer, Stripe-fee vs Stripe-payout. A node can carry several claims keyed
  by facet and direction. The deck's direction-aware routing was the first instance.
- **Cold start is cheaper, not harder.** Day one every node is unknown, as today — but the
  founder answers ~40 questions instead of ~600, and each answer is durable.

## 2.3 Every standard is a module with one contract

The Domain contract built this month (`chart · invariants · noted · routes · liveness`) is
the seed. Make it the whole shape:

    standards/ias16/
      chart.md         accounts this standard needs
      events.md        economic events it owns
      treat.py         claim + facts -> legs + citation     (the ONLY place it posts)
      requires.md      the predicates each citation needs   (1.2)
      invariants.py    what must tie at close
      liveness.py      what must have HAPPENED by close     (depreciation ran)
      examples/        worked cases that ARE the tests

Then "which standards exist" is a directory listing, and the fourth analysis's finding —
*the industry variation is entirely in which standard is missing* — becomes a build list
with a shape per item:

    IAS 2     chart: Inventory, COGS · events: STOCK_IN, STOCK_OUT · liveness: a manufacturer
              with component purchases must show inventory movement
    IAS 21    a close STEP (retranslate monetary balances at closing rate) and an account pair
              (FX gain / FX loss) — today it is a gate that almost never opens and no account
    IFRS 9    a measurement category per instrument (listed equity -> FVTPL), a close step
              (mark to market), realised gain on disposal — today cost only
    IAS 38    the accounts exist; the live path is a CLAIM per node: Cambridge Consultants
              = research (38.54, expense), Made Tech = development (38.57, capitalise).
              Per-row it cannot be decided; per-node it is one question.
    IFRS 16   `recognise_lease` exists; the missing piece is recognising the lease FROM a
              recurring rent to a lessor node — again per node

Every one of those is per node. That is the thread running through the whole redesign.

## 2.4 The inbox asks the kernel's question, not the detector's

Today the card says *"What economic event was this? (No detector earned enough evidence.)"*
That is the engine describing its own failure. The cognitive kernel already halts with the
*accounting* question — "is this refurbishment on a property you own (IAS 16) or lease
(IFRS 16 leasehold improvement)?" — and that halt never reaches the inbox.

Route the kernel's halt to the card. Halewood becomes a question a founder can answer in
one word. The whitelist stays the safety model: the answers are the kernel's branches.

## 2.5 The clerk answers per node, with the node's whole history

The LLM stays a clerk in closed-world lanes; the design held and should. One change: it is
asked about a **node**, with all of that node's edges as context — "28 payments to Halewood
Joinery over 22 months, £8.05m, references say REFURBISHMENT CONTRACTOR; pick a role from
this list" — instead of one row's string. A 7B model will get that right; it cannot get a
single truncated narrative right, and we should stop asking it to.

## 2.6 The Mind stays authored; recognition stays learned

Keep the split exactly. Treatment (2.3 modules, principle files, event files) is written by
you and versioned. Recognition (mesh, deck, lexicon registry) is data the engine may extend
under the tier discipline (1.1) and the corpus quarantine (1.9). The line is the line
between "what a tax authority payment does to the books" — authored, never learned — and
"HMRC is a tax authority" — learned, demotable.

## 2.7 The chart comes first, per entity, from a template

Started this week (`chart.py`, archetype targets, your structures library). From scratch it
is the *first* onboarding step: template → chart → **opening balances imported as a trial
balance**, not left in a config field → every posting rule resolves through the archetype.
Opening balances as a first-class step would have made all four balance sheets readable.

## 2.8 State and knowledge never share a directory

Per-entity state in `books/`, shared knowledge in `the_mind/`, nothing in between. The
subledger-in-the-Mind mistake cost two invariant failures and a multi-tenancy leak.
Asserted by the suite: no writer under `the_mind/` during an entity run.

## 2.9 Module layout, if it were mine

    pepper/
      facts/          dialects, processor drivers, document readers -> Fact records
      graph/          nodes, edges, facets; the register of who-is-who
      recognition/    lexicon.py (1.5) · tier.py (1.1, THE function) · deck · mesh · clerk
      standards/      ias1 ias2 ias7 ias16 ias21 ias38 ifrs9 ifrs15 ifrs16 vat — one contract
      books/          ledger, decisions, journal, subledger, registers, temporal
      period/         close, controls, statements, cashflow, seal
      inbox/          questions per node, whitelist, answers, minting
      api/            read + gated writes, entity resolver, serial
      harness/        four-file CI, gross score, suspense share

    flow:  fact -> edge -> claim(+atoms, tier) -> treat() -> legs + valid citation
           -> post -> close -> controls -> statements

The names that are new are `graph/`, `recognition/tier.py`, `standards/<x>/requires.md`
and `harness/`. Everything else exists today under a different name.

## 2.10 How I would run the work

- **Every rule ships with its worked example and its saboteur.** Already the discipline for
  the Mind. Extend it to the lexicon and the detectors, which is where it was missing.
- **The four files are CI.** Two numbers per commit, both must hold. Publish them on the
  dashboard.
- **Build in the order the corpus fails on it:** the tier function and the citation
  predicates (they close today's failure) → the lifecycle in the harness (one call, three
  symptoms per company) → per-node recognition (the biggest win) → IAS 2 and IAS 21 (no
  accounts at all) → IAS 38 and IFRS 16 as live paths → IFRS 9 measurement.
- **Nothing lands on a percentage.** A change lands when its saboteur is caught and the
  four-file harness holds.

---

# Part 3 — Dashboard, front end, exports

Grounded in `frontend-display/index.html` (Dashboard · Inbox · Downloads · Financial
statement setup · P&L · Balance Sheet · Cash & Activity), today's screenshots, and the
exports the engine currently produces.

## 3.1 The inbox: one card per counterparty, buttons not a text box

The inbox is the product. Today it works against itself in two ways.

- **Row-by-row.** 635 cards at NCTech, 33 of them `EQUINIX`. One card: *"Equinix — 33
  payments, £8.58m, monthly. What is this?"* This is 2.2 on screen.
- **"What was this?" is a free-text box.** `/api/inbox` already returns the exact options
  the engine will accept. Render them as buttons. Free text only behind "something else →
  escalate". A text box invites the answer the engine will refuse.

Add to each card the evidence the engine *did* earn, so the person sees why it is asking.

## 3.2 The dashboard leads with the controls

Today the third tile says **"healthy · Not burning"** on a balance sheet that is 93%
suspense. The Spotlight tile says **"clear · 0 items"** and the detector does not exist.
Those are the absence-as-success bug rendered in green.

- **Top row: the five controls and the suspense share**, red/green with the number.
  *"93% of this balance sheet is unexplained"* belongs above *"Cash £215m"*.
- **No reassuring word while a control fails.** "healthy", "clear", "Not burning" are
  computed labels; gate them.
- Spotlight reads "not yet running" until it is.

## 3.3 The "looks filable" defence

Next to any net figure, the **misstatement meter**: unexplained (suspense), due-but-unposted
(depreciation from the register, deferred not released), posted-on-absence (1.10). Nehby:
*"Net loss £223k — with £9.6m unexplained, £2.3m depreciation not charged, £2.1m posted on
absent evidence."*

## 3.4 Period alignment

Annual P&L over 25 months; monthly grid over 12; £105k in neither, unlabelled. One selector
drives every panel; every figure carries its period in the payload (the Dashboard service
already does); the front end refuses to render a figure without one.

## 3.5 Presentation defects (backend, surfacing here)

Operating profit struck after finance costs; interest in two captions; "Other income" only
visible as a gap between subtotals. IAS 1 by-function order: revenue → cost of sales →
gross → operating costs by function → **operating profit** → finance costs → PBT.

## 3.6 Screens the API already supports

- **Close cockpit** — `CloseBlocked.blockers` + the five controls + `verify()`.
- **Journal drill-down** — `/api/journal`: entry → decision → citation → evidence → actor →
  hash. The audit story; Rillet's Aura cannot show it. Build early.
- **Counterparties** — the graph made visible: who, what role, how many rows, what tier.
  Where "what is Halewood?" is answered once. Same feature as the per-node inbox, other side.
- **Registers** — assets with depreciation *due vs charged* (the control made visible),
  leases, schedules, AR/AP aging with controls beside them.
- **Cash flow** — with the articulation check shown.

## 3.7 Downloads — what belongs there

    Trial balance                 xlsx   opening / movement / closing per account
    P&L, SOFP, Cash flow          xlsx   the IAS 1 pack + IAS 7, one workbook
    Transaction register          xlsx   every row: event, tier, atoms, citation — filterable
    Suspense / inbox              xlsx   what is open, why, the options — answerable offline
    Audit pack                    zip    human index first, raw jsonl as appendix
    Close pack                    zip    invariants + controls + seal + chain verification
    Registers                     xlsx   assets, leases, AR/AP aging

## 3.8 Export formatting — specific findings

**`transaction_register.csv`** — starts with a UTF-8 BOM (`ï»¿date` in some readers);
`evidence`, `obligation` and `postings` are packed dicts in single cells
(`created=yes outstanding=no settlement=imme…`). A register with four packed cells cannot
be filtered, and filtering is the point. Columns, or xlsx.

**`statements.txt`** — fixed-width text; debits and credits in different columns; sub-GL
names overflow so numbers shift. A debug print, not a deliverable. `ias1.pack()` returns
the data now — render it to xlsx.

**`audit_pack/`** — eight files, three raw JSONL (957 KB, 565 KB, 567 KB). An auditor
cannot open that. Human index first (what is in the pack, chain result, invariants and
controls pass/fail, the seal), raw files as appendix, zipped.

**`REPORT_part_A.xlsx`** — every number `General` (no separators, no 2dp, no currency);
no totals; "Wrong commits" (829 rows) and "Parked" (1,860 rows) are flat dumps. `#,##0.00`
on money, totals rows, group by cause with subtotals, Summary sheet first carrying the two
headline numbers.

**Missing entirely** — a printable statements layout. Nothing today can be handed to a
bank or an accountant as-is.

---

## What I would do first, if it were mine

1. **Tier computed from atoms (1.1) and citation predicates (1.2).** They close the exact
   failure that caused today, and they close it for every detector not yet written.
2. **The lifecycle in the harness and the gross score (1.8).** One call and one metric.
3. **Per-counterparty recognition (2.2) and the per-node inbox (3.1).** The largest single
   win on both accuracy and product — and 1.7 is the version that ships without the graph.
4. **Controls on the dashboard, gating the reassuring words (3.2).**
5. **Then the standards, in the order the corpus fails on them (2.10).**

None of this makes the model smarter. All of it makes the rules accountable — the half of
the design that was missing.
