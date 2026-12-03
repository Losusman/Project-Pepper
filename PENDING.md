> **Historical.** Superseded by docs/PRODUCTION-PLAN.md, kept as history. The body below
> is unchanged from August 2026 and does not describe the current state.

# Pending — updated 2026-08-17 after the part_A run

## WHERE WE STAND

Nine entities of part_A ran clean: **6,866 rows, 53.1% resolved, 41% parked, 0 wrong
direction, double entry balanced to the penny (dr = cr = £18,245,486.33)**. Two entities
(Kingsway 863 rows, Selby 795) were lost to a DNS fault in the semantic rung — now fixed
with retry + park-and-continue. Suspended deliberately at 9; the remaining 27 were not run.

Consolidated workbook: `output/testdata/part_A_20260817_210306/CONSOLIDATED_part_A.xlsx`
— P&L, balance sheet, nature note and IAS 1 compliance are the ENGINE's own output via
`presentation.py` / `ias1.py`, not recomputed.

**The statements show the real cost of the gap:** Revenue **0** across nine trading
businesses, Suspense **-£4.2m**, Administration £3.6m of £3.9m total expense. They balance
and pass IAS 1 compliance, and they are not usable accounts.

### Suspense by sector — the nightmare list

| sector | rows | parked | suspense |
|---|---|---|---|
| **ecommerce** | 1,958 | 1,268 | **64.8%** |
| **hospitality** | 981 | 577 | **58.8%** |
| logistics | 1,493 | 613 | 41.1% |
| property | 1,123 | 331 | 29.5% |
| consultancy | 1,310 | 386 | 29.5% |

### Suspense by CAUSE (from the taxonomy)

| cause | share | what it needs |
|---|---|---|
| NOT_A_MERCHANT | 53% | detectors for payroll / tax / revenue / transfer rails |
| VENDOR_ABSENT | 44% | library coverage or probe-side enrichment |
| SIGNATURE_NOISE | 2% | fixed today |
| AMBIGUOUS | 0.5% | nothing — correctly parked |

### Verified NOT broken

Vendor mesh is clean: **745 ckeys -> 745 relationships, zero split identities.** The
apparent duplicates ("2 notion, 2 ikea") were the workbook printing append-only records —
`vendor_mind.jsonl` appends one record per sighting/facet/heal. IKEA has 15 records and
one relationship. Report defect, not engine defect; the workbook's Vendor mesh sheet still
needs deduping by relationship_id.

---

## TOMORROW — the founder's plan, in order

**1. MULTI-ACCOUNT FEED STRUCTURE.** A business has more than one account: part_A averages
**3.5 accounts per entity, up to 6** (checking 62, savings 34, credit card 31). The rig
currently pools every account of an entity into ONE csv, so the engine cannot tell which
account a row came from. Needs a per-account feed with the account identity carried
through, and the entity's account list declared so the engine knows what "own account"
means.

**2. WITHIN-ACCOUNT TRANSFER.** No rules exist for it. `TRANSFER FROM CURRENT` is 50 rows,
**100% parked**. Depends on (1): a savings->current movement is only recognisable as a
transfer if both accounts are known to belong to the same entity. Both legs must net to
zero in the P&L and must not double-count cash.

**3. IAS 21 — FX GAIN AND LOSS.** `IAS21_FX_COST` exists in the labels (455 rows in the
full part). Today only `FX_TRANSACTION_FEE` is recognised — the fee, not the retranslation
gain/loss.

**4. INTEREST.** Interest EARNED on savings and interest PAID on loans. Related to the
open `bank interest` vocabulary gap in the reply clerk — the same distinction (a bank
paying interest vs the bank returning a fee) is unresolved there too.

**5. HEDGES, SWAPS and other instruments.**

**Tomorrow's goal state: the BANKING side finished.** Multi-account first, then everything
that is a property of how money moved — transfers, FX, interest, instruments. Nothing
below is touched until banking is done.

---

## DEFERRED BY DECISION — misrouted rails, not classifier faults (2026-08-17)

The cost classifier is working: **1,878 decisions in one run, 54% with NO LLM call** (623
by principle, 387 semantic), 99.4% precision, and it splits one vendor category three ways
by purpose — Software to Administration (733), Cost of sales (133) and Selling (88). The
discrimination is real.

What dilutes it is what gets ROUTED to it. Inside the Administration bucket:

| label category | rows | why it is wrong |
|---|---|---|
| PAYE and NIC | 214 | payroll tax expensed as admin overhead |
| Pension contributions | 135 | payroll cost, not admin |
| Vehicle lease | 86 | IFRS 16 — right-of-use asset + lease liability |
| VAT payment | 59 | a LIABILITY settlement, not an expense at all |

**~494 rows, 17% of Administration.** None of these should reach a cost classifier: it
answered the question it was asked, correctly, and the question was wrong. VAT is the
clearest — booking it as expense overstates expenses AND leaves the liability unsettled.

Same finding as NOT_A_MERCHANT from another angle. Fixing the upstream rails makes the
classifier's numbers better without touching the classifier. **Deliberately deferred until
the banking side is done.**

---

Then the pending items below.

---

## CARRIED OVER

**Engine**
- The cognitive kernel runs in SHADOW only. It derived complete facts for IKEA and said
  `IAS16.owns() = True`, while the posting was decided by a cosine fallback that expensed
  it. 10 CAPITALISE + 40 HALT verdicts in entity 1 alone, none of which drive a posting.
- Capitalisation rests on the semantic rung: `LENOVO` matched IAS16.07 at 0.341, `IKEA`,
  `CURRYS`, `APPLE` got NO MATCH and were expensed. PPE recall 20%, false positives 0.
- `_PROPERTY` matches by substring: `"unit"` matches `"LENOVO UNITED KINGDOM"`, which is
  why Lenovo got a 480-month (40-year) benefit period and no PURPOSE fact.
- Cost classifier writes `g_and_a` / `sales_marketing`, which are NOT in `cc.FUNCTIONS`,
  and `classify()` never validates its output against its own closed list.
- `created_by_rule` on subledger entries carries model PROSE instead of an IFRS citation
  on a large share of entries — an auditor cannot tell a cited decision from an opinion.
- Option 2 (probe calls enrichment for genuinely new vendors) — now SAFE to build, since
  the person guard no longer leaks; it was leaking 456 payroll rows before today.

**Reply clerk**
- `"legal cost"` -> PERSONAL, an adversarial wrong commit.
- `settles_existing` regressed 76.8% -> 60.7%.
- `bank interest` vocabulary gap — founder decision open (see item 4 above).
- Holdout is 22 rows authored by Claude; real owner replies would be worth more.

**Governance**
- Gate 3 coverage: `may_leave` at 2 sites against 9 model-calling modules.
- Multi-tenancy on hold. `bind_entity` now exists and binds description + capex floor per
  statement, which also makes the function cache genuinely entity-scoped.
- OCR evidence tier before adopting any OCR engine.

**Machine**
- 7.7 GB with ~1 GB free and 15.2 GB committed — it pages constantly. Two silent
  process kills traced to memory spikes. Report throttle and dropped labels reduced it;
  it remains the limiting factor on long runs.

---

# BANKING BUILD — progress log (2026-08-18)

## PHASE 0 — multi-account foundation  ✅ DONE

- `backend/pepper/ledger/accounts.py` — Account + AccountRegister. Subtypes
  current/savings/credit_card/loan/overdraft/broker/fx, each with currency, mask, aliases
  and its OWN GL control. `FAMILY` maps subtype→asset/liability so a credit card can never
  share a line with cash (IAS 1.66).
- `Txn.account_id` threaded through `normalize_file`/`normalize_row`; a dialect may declare
  an `account` column for aggregator feeds, otherwise the file's own account is used.
- `Pepper.accounts` register + chart built as `COA + per-account controls +
  "Transfers in transit"`. `Pepper.bank_gl(txn)` resolves a row to its control, defaulting
  to "Bank" so single-account installs are unchanged.
- `ingest_statement(path, account_id="")`.
- Subledger and expense-engine posting helpers take `bank="Bank"`; the pipeline passes the
  resolved control at all 5 call sites.
- REPLACES `cfg.own_accounts`, which was a global SUBSTRING list shared by every tenant
  ("vault" matched "VAULTED WINE CO"). Register aliases are whole-word and length-gated
  (min 4 chars), longest alias wins.

Proven: card spend → `Credit card ·6051` (liability), current spend → `Bank ·2111`,
shared "Bank" stays at zero.

## PHASE 1 — own-account transfers  ✅ DONE

- `backend/pepper/fer/transfers.py` — evidence ladder: PAIRED (both legs, opposite
  directions, equal magnitude, ≤3 days, both accounts registered) > NAMED (one leg whose
  description names another own account) > not a transfer. Deterministic ordering so a
  re-run reproduces the same pairing.
- Account SUBTYPES decide the event: depository→depository INTERNAL_TRANSFER,
  →credit_card CREDIT_CARD_PAYMENT, →loan LOAN_REPAYMENT, →broker INVESTMENT. All four
  already existed in the Mind; what was missing was the evidence to earn them.
- `Pepper.ingest_accounts([(path, account_id), ...])` — TWO PHASES: normalise every file
  first, then settle transfers, then process the rest in global date order. Ingesting
  account-by-account can never see a pair, because the outflow posts before the inflow is
  read.
- A settled transfer NEVER reaches the merchant resolver / cost classifier / IAS 16
  ladder — those would give an internal movement a caption, i.e. an invented expense.
- Unpaired NAMED leg → `Transfers in transit` + review flag. Transit must ZERO at close;
  a balance means legs are missing and is reported, never absorbed.
- Transfer postings call `ledger.begin(did)` — the ledger refuses unattributed entries,
  which caught the first version.

Proven: INTERNAL_TRANSFER 1, CREDIT_CARD_PAYMENT 1 (settles the liability),
TRANSFER(IN_TRANSIT) 1 (400.00 parked, flagged), real purchase still expensed.

## PHASE 2 — rail from the narrative  ✅ DONE

`normalizer.rail_from_narrative()` — nine rails read from the description when the dialect
has no Type column (aggregator feeds). Anchored at the START, so CARD FACTORY and
PAYMENTSENSE stay unknown.

**Rail evidence 0% → 53.9% of all 25,000 rows** (bacs 18.6, faster_payment 9.7, card 7.7,
direct_debit 6.9, bgc 6.6, chaps 3.0, standing_order 0.9, transfer 0.6). The FER detectors
take rail as evidence, so this upgrades every event they can earn.

## PHASE 3 — interest and amortising terms  ✅ DONE

- `backend/pepper/ledger/terms.py` — Terms + TermsRegister. `level_payment()` (annuity),
  `schedule()` with the final period absorbing rounding so the balance closes to exactly
  0.00, `split()` (interest vs principal on the OPENING balance), `accrue()` for the
  part-period at close. Verified: £30,000 @ 6% over 36 months → £912.66/month, total
  interest £2,855.65, closing balance 0.00.
- `transfers.interest_event()` — the ACCOUNT decides what interest IS. Credited to a
  depository account it is income; debited on a card, loan or overdraft it is a finance
  cost. Unknown account returns None: without knowing asset from borrowing there is no
  way to tell income from expense, and guessing puts the wrong sign in the P&L.
- This closes the `bank interest` gap the reply clerk could not close. No fifth clerk
  fact could separate "interest earned" from "interest charged" because the words are
  identical — the arrangement settles it, not the narrative. Engine-side, not a question.
- **Reducing-balance amortisation IS IFRS 16.36(b) lease unwinding** — same arithmetic,
  so the vehicle-lease rail can reuse this when the deferred rail work is picked up.

## PHASE 5 — IAS 21  ✅ DONE

`backend/pepper/ledger/fx.py` — RateRegister, `MissingRate`, `is_monetary()`,
`retranslate()`. The three moments are separated: 21.21 spot at initial recognition,
21.28 realised difference on settlement, 21.23(a) retranslation at the closing rate of
**monetary items only** — `MONETARY_PREFIXES` deliberately excludes PPE and Prepayments,
which are measured at historical cost and never move with the rate.

A missing closing rate raises rather than returning zero. "No rate" and "no movement" are
different facts and only one of them means the books are ready.

## PHASE 6 — instruments  ✅ DONE

`backend/pepper/ledger/instruments.py` — `classify_instrument()` returns INVESTMENT /
DERIVATIVE_PREMIUM / MARGIN_COLLATERAL / DERIVATIVE_SETTLEMENT. Margin is a RECEIVABLE,
not an expense — it is the single most common way a derivative is silently expensed.

**Hedge accounting is deferred by decision, not overlooked.** IFRS 9.6 needs designation
documentation at inception, an effectiveness assessment and a hedge ratio. None of that
is derivable from a bank feed, and a system that inferred hedge designation from a
payment would be inventing the one document the standard requires.

## CLOSE STEPS — the registry, wired into the actual close  ✅ DONE

`backend/pepper/ledger/close_steps.py` — `transit_zero`, `fx_retranslate`,
`interest_accrue`, `unmeasured_fv`, in that order, and the order is the accounting order:
transit first (an incomplete cash position makes every balance below it provisional),
then retranslation, then accrual on the retranslated balance, then disclosure gaps.

`Pepper.close()` now RUNS them, posts their entries through the same attributed
hash-chained ledger as everything else, and reports every step by name in `result["steps"]`
whether or not it found anything. `BLOCKING = ("transit_zero",)` — a stranded leg is a
completeness invariant in the same family as the trial balance, and it stops the close.
The others fail on missing INPUTS (no rate, no terms, no fair value), which is a gap to
report, not a broken book.

Pinned by `t_banking_multi_account`, which asks the close to run with 400.00 in transit
and requires it to refuse. A registry nothing calls is the exact failure the production
contract exists to catch.

---

# RELATED-ARCHITECTURE IMPROVEMENTS  ✅ DONE

**1. The harness stops pooling accounts.** `testdata_run.py` now writes one CSV per
account and calls `ingest_accounts([(path, account_id), ...])`, and declares the entity's
real accounts from the corpus's own `accounts.json`. Pooling is what made transfers
invisible: both halves arrived as unrelated rows with no account on them.

**2. Accounts are registerable while the books are LIVE.** `Pepper.register_account()` +
`Ledger.open_account()`. The chart was built once at construction, so an account added
later died on `account not in chart` at its first posting — and a business connects a new
feed in month seven. Registration is recorded as its own hash-chained decision
(`ACCOUNT_REGISTERED`), because it changes what "my own money" means and therefore which
movements are transfers rather than expenses.

**3. Books that will not reopen now say why.** A journal line naming an account the
register does not declare used to surface as a bare `KeyError` three frames inside a
constructor, reading like a posting bug. It names the entry, the date and the cause.

**4. Subledger carries the IAS 21 fields** — `currency`, `fx_rate`, `original_fc`. A
payable is the textbook monetary item (IAS 21.16). Partial FX is refused at construction:
all three or none, because a half-filled record LOOKS like FX is being tracked.
**Schema only — nothing populates or retranslates them yet.** Payable-level retranslation
is a feature, not wiring, and is not claimed as done.

---

# THREE DEFECTS THE WIRING EXPOSED (2026-08-18)

None of these were visible until the pieces were connected to each other, which is the
argument for connecting them early rather than building further in isolation.

### 1. Two businesses could transfer to each other

Every docstring in `transfers.py` said "of the same entity" and **nothing enforced it**.
Single-tenant roots made it true by construction, so the gap was invisible. But a payment
from one company to another is equal, opposite and days apart — exactly the shape the
matcher looks for. Paired, it books no expense and no income, nets to zero and balances
perfectly: a real intercompany transaction erased by a fabrication no trial balance can
see. `_same_entity()` now enforces it, `match_alias(text, entity_id=...)` is scoped, and
undeclared entity means undeclared rather than "matches everything".

### 2. An ordinary overdraft blocked the close

`NB_EXEMPT = ("Suspense", "Bank")` was an exact-name list written when there was one
control called "Bank". Phase 0 gave every account its own — `Bank ·2111`,
`Credit card ·6051` — so an overdrawn current account or a card in credit after a refund
tripped the abnormal-balance invariant and **stopped the close in every multi-account
install**. The exemption now follows the account register, not a hardcoded string.

### 3. An alias must DISTINGUISH, not merely be long enough  ← the expensive one

Measured on real part_A rows: **76 ordinary expenses parked in transit as halves of
transfers that never happened.**

```
COUNCIL BUSINESS RATES DD ...      names own account
CARD PAYMENT TO NANDOS GLASGOW     names own account
COSTA COFFEE NEWCASTLE GB CARD     names own account
AMAZON BUSINESS 0193 MANCHESTER    names own account
```

`MIN_ALIAS = 4` was a LENGTH rule and length was the wrong axis. "card" is four characters
and appears in every `CARD PAYMENT TO` row a bank ever wrote; "business" is eight and sits
inside COUNCIL BUSINESS RATES. An account named "Monzo Business Card" claimed all of them.

This is the `vault` / `VAULTED WINE CO` bug wearing a different hat — the register fixed
the substring half and never the generic-word half. `GENERIC_ALIAS` + `distinctive()` now
refuse any alias whose every word is banking's own vocabulary, and refused aliases stay
visible on `Account.dropped_aliases` rather than being silently ignored.

**The rig was also at fault and is fixed separately**: it split account names into words
(`"TSB Business Current"` -> `business`, `current`), which is INVENTING evidence. It now
transcribes the declared name and mask and nothing else.

---

# STILL OPEN AFTER BANKING

- **Payable-level IAS 21** — fields exist, nothing populates them (above).
- **The 494 misrouted rails**, deferred by decision: PAYE 214, pension 135, vehicle lease
  86, VAT 59. The vehicle lease can now reuse `terms.py` — same arithmetic as IFRS 16.36(b).
- **Gate 3 coverage** — `may_leave` at 2 sites against 9 model-calling modules.
- `"legal cost"` -> PERSONAL in the reply clerk; `settles_existing` at 60.7%.
- The consolidated workbook still needs the Vendor mesh sheet deduped by relationship_id.

---

# MORTGAGE / FINANCING — 2026-08-18 (end of day)

## Pepper builds its own schedule

A schedule is OVER-DETERMINED: principal, rate, term and payment are four numbers bound
by one equation, so **any three give the fourth** — and a bank feed hands one of them
over free, every month, on the dot. That is what lets Pepper build the table when nobody
has the agreement.

- `terms.rate_from_split()` — GBP700 interest on a GBP120,000 balance IS 7%. Exact, no
  iteration. The cheapest way Pepper ever learns a rate.
- `terms.solve_rate()` / `solve_months()` — bisection, and a payment that cannot clear
  the debt at ANY rate raises rather than returning some large rate and putting a
  fabricated finance cost in the P&L.
- `terms.derive()` — returns `(Terms, missing)`. Knowing that exactly ONE fact is
  outstanding is what lets Pepper ask one question instead of sending the owner a form.
- `loans.principal_from_purchase()` — first payment matched to the asset purchase, less
  the deposit. Leave the deposit in and the schedule overstates the debt for its whole
  life, and the error COMPOUNDS: every period's interest sits on a balance that was wrong
  from the start.

Verified against the founder's own figures: GBP135,000 asset less GBP15,000 deposit ->
GBP120,000 financed, 7%, GBP1,250/month -> 142 periods, period 1 = **GBP700 interest +
GBP550 principal**, closing at exactly zero.

    Dr  Interest expense      700.00
    Dr  Mortgage payable      550.00
        Cr  Bank                      1,250.00

## THE DEFECT THE MORTGAGE EXAMPLE EXPOSED

`MORTGAGE REPAYMENT CAPSTONE CONSULTING` was being read as an **own-account transfer**.

The self-name rung was built hours earlier and was right about the signal — banks write
the counterparty, and on an own transfer that is you. What it missed is that a bank also
stamps the **payer's** name on a direct debit. There the client's own name is a payer
reference and the lender is not in the line at all. Read as a transfer it nets to zero,
books no interest, settles no liability and balances perfectly.

Fixed with an ALLOWLIST of transfer verbs (`TRANSFER_SHAPE`), never a blocklist of
mortgage/loan/insurance: a blocklist is always missing the next arrangement someone
invents, and every gap in it fails in the silent direction.

## STILL OPEN — the financing-payment gate (designed, not built)

Brainstormed and agreed, not yet code:

1. A financing row parks in **`Financing — unallocated`**, not generic Suspense. Pepper
   knows it is not an expense; generic suspense discards that.
2. **Search the books before asking a human.** A mortgage is a standing order — if this is
   month 7, six identical rows exist. The series gives inception date, period count, and
   WHERE THE SIBLINGS WENT (suspense = arrears; expense = an error found for free).
3. Four closed facts on WhatsApp — whose obligation / what it finances / deposit? /
   agreement? — and the real ask is **send the agreement**: the answer ROUTES, only the
   agreement MEASURES.
4. **Three worlds, not two**: asset+liability (routine) | asset, no liability (the
   ORIGINAL recognition was wrong — surface it) | neither (the payment is not the
   transaction, it is a symptom of an unrecorded contract; the books are missing the
   asset, the liability at inception, and every prior accrual and depreciation charge —
   IAS 8.41 if it crosses a reporting date).

---

# TOMORROW — 2026-08-20

## The founder's plan

1. Lease schedule + entries (worked by hand), then **close IFRS 16**
2. Run the **4 new synthetic companies** and see where suspense goes

## THE NEW CORPUS — checked, and the harness will NOT run it as-is

`Testing Data/` now holds **meedee, nctech, nehby, smartwear** — 5,185 transactions,
26 accounts, 139 distinct categories. `part_A` is gone.

**Verified good:** the sign convention is unchanged — negative == credit/inflow, checked
against the labels' own `direction` field on all 5,185 rows, **0 disagreements**. The
existing `plaid_synth_v1` dialect still reads it.

**The harness breaks on shape, not content.** `tools/testdata_run.py` reads
`entities.json` + `manifest.json` inside a single `part_X` directory. The new corpus has
a top-level `INDEX.json` and one directory PER COMPANY, with renamed fields:

| harness expects | corpus has |
|---|---|
| `entities.json`, `manifest.json` | `INDEX.json` (with a `companies` array) |
| one `part_X/` dir | one dir per company |
| `entity_id` | `company_id` |
| account `subtype` | account `kind` |
| account `name` | account `label` |
| synthesised entity description | **`INTRO.md`** — the real thing, per company |

**Two gifts in the new shape:**

* Accounts carry `bank` AND a label naming the company — "Barclays Nehby Co", "Wise
  Business Mee Dee Co". That is exactly what the per-bank sub-GLs consume, and exactly the
  signal the SELF-NAMED transfer rung was built for. `legal_name` should be bound from
  `company_name` per entity.
* `INTRO.md` is a real business description, far better than the string that was
  synthesised for part_A. It goes straight into `bind_entity`.

## WHAT THE CORPUS IS ABOUT TO TEST

The top categories land directly on this week's work and this week's gap:

| category | rows | state |
|---|---|---|
| **Net wages** | **888** | **the #1 category and still 100% unresolved — the payroll rail** |
| Software | 500 | cost classifier, working |
| Bank charges | 300 | working |
| Supplier settlement | 285 | working |
| Interest received | 192 | built (phase 3 interest routing) |
| **Internal transfer** | **162** | **built today — paired + self-named** |
| **Mortgage interest / principal** | **112 + 112** | **built today — and the corpus splits them exactly as `loans.settle` does** |

Net wages being the largest single category means the payroll rail is now the highest-value
unbuilt thing in the system, ahead of everything else. Sales income (`meedee`'s INTRO
describes deferred income and constrained variable consideration under IFRS 15) remains the
open founder decision.

Capex thresholds differ per company (500 / 5000 / 5000 / 500) — `bind_entity` already
carries that.

---

# NEHBY — resolved, and one thing for the corpus generator (2026-08-19)

## The IAS 40 question is now answered from the books

`kernel.assess_ancillary_services()` derives the fact the switchboard needs, rather than
asking for it. Measured on nehby's own ledger: **69.2% of property income is spent
servicing the occupier** -> `significant` -> IAS 40.12 -> **IAS 16 PPE, not investment
property**.

The credibility is entirely in which costs count:

  COUNT     cleaning, linen, laundry, housekeeping, guest supplies, furnishings, the
            utilities provided to the occupier, property management, and — because they
            are IAS 40.11's own example — security and maintenance
  EXCLUDE   insurance, repairs, ground rent, mortgage interest, property taxes, head
            lease. These are what ANY passive landlord pays; counting them would make
            every investment property look like a hotel

On nehby the excluded costs (insurance 538,953 + mortgage interest 547,366 + head lease
715,053) are more than double the service costs, so without the split the ratio is
meaningless. A passive office landlord with security and maintenance comes to 7% and lands
on `insignificant`, which is what 40.11 describes.

**The middle band returns None.** IAS 40 draws no line, so neither does this — between 10%
and 30% it is a question. A number invented for that band would decide fair value through
P&L against cost and depreciation on a threshold nobody could defend.

## THE CORPUS CONTRADICTS ITSELF — for the generator, not the engine

nehby is given a **mortgage advance and a deposit on all four properties**, and ALSO a
monthly **head lease of 9,438.56** on Fenwick Quay, Bramble Court and Ashcroft Mews.

You cannot buy a property with a mortgage and also pay rack rent on it. At that amount it
is not ground rent on a leasehold either. It reads as a mortgage portfolio and a
rent-to-rent portfolio sharing one set of property names.

Per property, what the data actually says:

| property | evidence | position |
|---|---|---|
| Mercia House | deposit, mortgage, Insurance, **Rental income x25** | owned, let on a tenancy |
| Fenwick Quay | **head lease OUT x25**, plus a mortgage advance | contradictory |
| Ashcroft Mews | **head lease OUT x25**, plus a mortgage advance | contradictory |
| Bramble Court | head lease OUT, one asset acquisition, plus a mortgage advance | contradictory |

Decide which nehby is. If it OWNS them, drop the head lease rows. If it LEASES them, drop
the mortgages and the properties become IFRS 16 right-of-use assets — which is a better
test anyway, since IAS 40.5 covers a ROU asset held to earn rentals and that path is
untested.

## STILL UNRESOLVABLE FROM THE FEED

Short-stay income cannot be attributed to a property. The descriptions are
`BOOKING.COM PAYOUT`, `AIRBNB PAYOUT`, `VRBO PAYOUT` — 73 rows, 1,044,636, never a
property name. So a per-property classification cannot be evidenced by income stream, only
a portfolio-level one.

Structurally identical to the Stripe/IFRS 15 problem: the platform statement is the
missing evidence, and the bank feed alone cannot supply it.

---

# NEXT SESSION — the founder's priority order (set 2026-08-19)

## 1. DISPOSAL ENGINE  ← start here

There is no disposal path at all. `grep DISPOSE|disposal` finds nothing in the pipeline.
The corpus has **35 `Asset disposal proceeds` rows** across the four companies, so this
fires on the next run.

What exists and is NOT wired: `backend/pepper/mind/areas/ias16_ppe.py` — a full fixed-asset
skeleton (ACQUIRE, CWIP_ADD, TRANSFER, DEPRECIATE, REVALUE_UP/DOWN, IMPAIR,
IMPAIR_REVERSE, DISPOSE, DERECOGNISE, disclosure classes, `asset_register()`). Written
against a different data model (tenant_id/entity_id), never imported.

What the live engine does instead: every capitalised item posts into ONE `PPE` balance,
with depreciation scheduled by `bank_id`. No per-asset record.

    1  per-asset register     asset_id, class, cost, acquired, life, accum dep, status
                              GL control = roll-up of the register (assert, never plug) —
                              the same discipline as the counterparty subledger
    2  depreciation keyed to the ASSET, not the bank row, so it can be STOPPED.
                              TemporalRegister has no cancel(), so a disposed asset
                              depreciates forever
    3  disposal entry, IAS 16.67-71:
                                  Dr Bank                     proceeds
                                  Dr Accumulated depreciation  that asset's
                                      Cr PPE                    cost
                                      Cr/Dr Gain or loss        balancing
                              **IAS 16.68: gains are NOT revenue.** A disposal inflow
                              must never reach the revenue path
    4  the IAS 16.73 note, generated from the register — gross carrying amount and
                              accumulated depreciation per class, reconciled for
                              additions, disposals and depreciation

## 2. NEHBY — the corpus contradiction

The IAS 40 question is RESOLVED (69.2% service ratio -> significant -> IAS 16 PPE, derived
from the books). What remains is the founder's decision on the data: nehby holds a mortgage
AND pays a 9,438.56 monthly head lease on the same three properties. Owns or leases?
Leasing is the better test — IAS 40.5 covers a right-of-use asset held to earn rentals and
that path is untested.

Also unresolvable from the feed: short-stay income names a platform, never a property.

## 3. LEASES — what is left

Recognition, unwinding and payment settlement are DONE and proven to zero over a full life.
Remaining, all lower:

  * gilt curve has no source wired — needs the BoE-vs-DMO call and a refresh policy.
    `recognise_lease` currently needs `risk_free=` passed in
  * remeasurement when a provisional rate is answered (flagged, no path to apply it)
  * modification / reassessment, IFRS 16.39-46 — principles in the Mind, no code
  * `capture_contracts` does not route to `recognise_lease`

## 4. RUN THE LIVE SYSTEM TEST

    py tools/testdata_run.py

Harness reads the new corpus. Smoke-tested on meedee at 200 rows: 3 internal transfers,
4 capitalised, 8 interest earned, 4 overdraft interest, 1 parked lender row.

Run this AFTER the disposal engine, or 35 disposal rows land wrong.

## ALSO OWED

The repository index and transaction-flow document for the frontend developer — asked for,
started (repo mapped, flow traced), not yet written up.

---

# STATE AT 2026-08-19 CLOSE

Everything committed, 95/95, working tree clean apart from stale books/ logs from Aug 15-17.

## BUILT TODAY

  disposal engine       ledger/assets.py — per-asset register, IAS 16.67-71 entry, gains
                        to Other income and losses to Other expense (16.68: NOT revenue).
                        Verified across gain, loss, sale at carrying value and scrapping
  disposal DETECTED     a feed never says "sale of asset". Auction houses, liquidators,
                        remarketers, vehicle buyers and scrap merchants are heard; the row
                        still PARKS and the question carries a shortlist off the register
  T-account ledger      ledger/movements.py — opening -> typed movements -> closing for
                        every control, typed by decision ROUTE not narrative, unclassified
                        shown rather than bucketed, tied to the GL
  lease termination     16.46(a), from a per-lease subledger; both schedules stop
  gateway               gateway.py + gateway.bat at the root — the suspense queue asked in
                        a terminal, 30s per answer, 5 silences ends it
  ancillary services    derived from the ledger (nehby 69.2% -> IAS 16, not IAS 40)
  harness               reads `Companies Updated.xlsx`; 11 of 22 columns whitelisted, the
                        strip asserted against the withheld VALUES

## TOMORROW — the founder is fixing the data first

  1. LABELS. There is no answer key in the new corpus. A run can show what the engine
     decided and cannot score whether it was right.
  2. COUNTERPARTY. Disagrees with description on 524 of nehby's 1,607 rows.
     APPLEGREEN 7668 MANCHESTER -> "British Gas" with pattern_id `nehby_fuel`. Harmless
     while the harness withholds the column, but fatal if it becomes the answer key.

Then: run the engine, and resolve what parks through `gateway.bat`.

Smaller, still open: INTRO.md is gone so bind_entity falls back to a synthesised sentence;
INDEX.json is stale and now ignored; nehby's owns-vs-leases contradiction; the gilt source
for lease IBRs; the repo index for the frontend developer.
