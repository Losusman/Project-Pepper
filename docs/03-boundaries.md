# 03 — Boundaries (the guardrails)

What Pepper **will** and **will not** do. These are product and liability
decisions as much as technical ones.

## Will (in scope)

- **Deterministic accounting.** AI identifies the vendor → system pulls a
  human-authored IFRS rule → system records the entry.
- **Vendor-centric automation.** Once a vendor is mapped (e.g. "AWS → Software
  Subscription, OpEx"), every future AWS transaction follows that mapping.
- **Sophisticated treatments.** Multi-line entries, VAT split, prepayment
  amortisation, deferred revenue, recurring accruals — expressed as rules.
- **Full audit trail.** Every entry carries: `Source: BankAPI →
  NavigatedBy: AI_vX (or Human) → Rule: <rule_id> → Entry: <id>`.
- **Real-time statements.** Trial Balance, P&L, Cash Flow, Balance Sheet.
- **Human-in-the-loop.** A review queue for unknowns; a correction path that
  reverses and re-posts (never edits history).

## Will NOT (out of scope — by design)

- **No AI guessing.** The Navigator may only choose an existing Mind rule. No
  match ⇒ flag for human review. It may **never** fabricate a journal entry.
- **No money movement.** Pepper **reads and records only**. It never initiates
  transfers or payments. (Caps liability; keeps us out of payment regulation.)
- **No tax filing (initially).** Pepper prepares books to be tax-ready but is not
  the legal filer of record.
- **No editing history.** Posted entries are immutable; mistakes are corrected by
  reversal + repost.

## Consequences of these boundaries

- We can ride a licensed aggregator's **AISP** permission (account information
  only) rather than a payment licence, because we never touch **PISP** (payment
  initiation). See [07-eu-compliance.md](07-eu-compliance.md).
- The AI's blast radius is tiny: its worst failure is "picked the wrong rule",
  which a human can catch in review and which the correction path can reverse.
- Reports can always be reconstructed from the immutable ledger.

## Open boundary questions (for discussion)

- Where exactly is the **confidence threshold** for auto-posting vs. review?
- For a *brand-new* vendor type the Mind doesn't cover yet, do we (a) always
  queue for human, or (b) let the Navigator propose a *new rule draft* for human
  approval? (Leaning (a) for beta — strictly no new rules from AI.)
- Multi-currency and reverse-charge VAT: in or out for the first beta?
