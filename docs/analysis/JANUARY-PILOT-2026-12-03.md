# January pilot findings - 3 December 2026

Run: `Demo/Testing Result/pilot_jan6_20261203_134510` (Pro Test 5, January 2025, 4 companies,
435 bank rows, 5.2 minutes). Read-only root-cause analysis against the answer key
(`Testing Data/Pro Test 5 LABELS.xlsx`). Nothing here is fixed yet; each fix needs the
founder's approval and must be a general rule.

**Open questions: 68 rows, £49,598.44.**

| Group | Rows | £ |
|---|---|---|
| Net wages | 20 | 27,490.40 |
| Helsinki GPU suppliers | 42 | 20,161.35 |
| Pangur Clarifai | 3 | 1,149.20 |
| Beaver bounties | 3 | 797.49 |

Separately, two problems are **wrong in the books, not parked**: Discord moderation tooling
was booked to Cost of sales, and about £3.9k of Pangur's January revenue landed in February.

## 0. The 219 "unmatched" records: a harness defect, not an engine defect
- **What they are.** All 219 (Beaver 113, Helsinki 100, Denver 5, Pangur 1) are rows on USD accounts.
- **Cause.** The engine stores the GBP `amount` and keeps the original in `native_amount`. The
  harness joins on the GBP figure against the feed's USD figure (`tools/testdata_run.py:1418-1432`).
  Joined on `native_amount`, all 219 match.
- **Why "0 orphan rows" didn't catch it.** That count only measures feed rows on unknown accounts
  (`:1077-1085`).
- **The engine itself is complete.** Bank-sourced postings equal feed rows exactly
  (183 / 177 / 41 / 34). Every non-bank posting has a decision record.
- **Also unscored.** Own-account transfers and PAYE/pension remittances are never scored
  (Beaver 38, Helsinki 16, Denver 2, Pangur 2).

## 1. Discord mod tooling (£113.59) went to Cost of sales
- **Answer key:** OPEX, community moderation.
- **Cause.** The keyword rule "hosting" matched the *supplier profile's* catalogue
  ("community hosting"), not the payment (`mind/cost_classifier.py:385-392`).
- **The necessity test never ran.** It exists only on the model rung (`cost_classifier.py:307`).
- **Rule.** A supplier's catalogue is not evidence of what this payment bought. Cost of sales
  must pass the necessity test whichever rung answers.

## 2. Contributor bounty x3 (£797.49): parked, ask badly worded
- **Cause.** The "what was bought" reading was strong on the words but the model said "low
  confidence", so it parked (`pipeline.py:1223-1276`).
- **Rule.** Code decides strength, not the model's self-reported confidence.
- **Fix the ask.** Ask once per group, with the date and amount, in plain words.

## 3. Net wages (20 rows, £27,490.40) parked in every company
- **Cause.** Person-named BACS payments need PROVEN evidence (`fer/detectors.py:667-686`). No
  payroll register ships, so each row parks. PAYE and pension did book, so staff costs exclude
  wages entirely.
- **Rule.** Ask once per pay run ("On 31 Jan you paid 5 people £6,852.14. Is this your staff's
  net pay?"). The answer is the proof; later months match by recurrence.

## 4. Helsinki GPU suppliers (42 rows, £20,161.35): identity guard
- **Cause.** `IDENTITY_MATERIALITY = Decimal("5000")` is hard-coded (`orchestrator/identity.py:87`).
  After roughly £5k per supplier on a model-only identity, every later row parks.
- **Rule.** Materiality is relative to the company's size (iron rule 2). The line's own words
  ("GPU USAGE") count as a witness. Ask one question per supplier.

## 5. Pangur app-store sales start on the 28th
- **Cause.** Monthly summary lines ("units sold for 2025-01") start their contracts on the
  statement date (`processors/workbook.py:361-367`). January recognised £1,360 instead of
  about £5,264 at mid-month. Settlement is wrongly set to the sale date.
- **Rule.** Read the stated period and apply a declared portfolio convention (IFRS 15.4).
  Settle cash only on the payout line. **The convention is the founder's decision.**

## 6. Pangur vehicle lease (£514.51) expensed
- **Verdict.** Correct under the configured `lease_model: sme_expense`. The code is not the problem.
- **The facts point the other way.** 60 months, a nominal purchase option and about £31k cash
  price make it a finance lease under IFRS for SMEs s20.5, which s20.9-20.13 capitalise.
  Classification is not an election.
- **Policy decision for the founder.**

## 7. Every Stripe payout "ambiguous" (74 payouts) in Beaver, Denver and Helsinki
- **Cause.** Each batch pays a GBP part and a USD part under one reference into two accounts. The
  reference pass sees two rows and stops (`processors/matching.py:136-148`). Candidate rows carry
  only GBP (`processors/base.py:287-292`).
- **Rule.** Narrow by currency and exact native amount before calling anything ambiguous.

## Also found: Clarifai API asked as a possible asset
- **Cause.** The goods test is substring-based: "computer" matches "computer vision"
  (`pipeline.py:323`). The cost-of-sales trigger "compute" matches "computer" the same way.
- **Rule.** Whole-word matching. The payment's own words outrank the catalogue.
