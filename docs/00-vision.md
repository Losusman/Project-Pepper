# 00 — Vision

## What Pepper is

Pepper is a SaaS that connects to a business's bank account and keeps its books
**continuously and in real time**, compliant with **IFRS**. It targets the work
people currently do manually in tools like QuickBooks: categorising transactions,
maintaining a ledger, and producing financial statements.

The wedge: be **faster and more reliable** than manual bookkeeping by making the
common case fully automatic, while never sacrificing correctness.

## The core bet: deterministic accounting, AI as navigator

In accounting, "95% accurate" is failure. A hallucinated journal entry is worse
than no entry. So Pepper separates two things that most AI bookkeeping tools blur:

- **The decision of *what is correct*** is deterministic and human-authored. It
  lives in **the Mind** — a library of IFRS posting rules. The Mind does not
  think; it simply *is*.
- **The decision of *which rule applies*** is the only place AI is used. The
  **Navigator** reads a cleaned vendor name and selects a rule from the Mind.
  It classifies; it never creates.

If the Navigator cannot confidently match a rule, the transaction is routed to a
human — it is **never** guessed. This is how we kill "AI slop": the model has a
narrow, checkable job (pick from a known list), and its output is gated.

## The differentiator: vendor-wise, not transaction-wise

Pepper builds its automation **per vendor and relationship**, not per
transaction. Once a vendor is understood (e.g. "Adobe = annual SaaS prepayment"),
**every** future transaction from that vendor is handled automatically and
identically. Categorisation effort trends toward zero as the vendor graph fills
in. This graph is **the Mesh**.

Because relationships — not single rows — are the unit, Pepper can express
sophisticated treatments that single-line categorisers cannot, e.g. prepayment
amortisation, deferred revenue, and recurring accruals. See
[04-the-mind-spec.md](04-the-mind-spec.md).

## Who it's for / where

- **Market:** EU first (comparable in spirit to Puzzle.io, but EU-native).
- **Users:** agencies and small businesses; the primary view is the
  "Founder's View" — a real-time P&L and Balance Sheet.
- **Scope now:** backend-first.

## Why now / why this shape wins

- Real-time bank feeds (PSD2 / open banking) make continuous bookkeeping possible.
- LLMs are finally good enough at the *narrow* task of classification.
- The deterministic core means we get the LLM's coverage **without** its risk.

## Non-goals (see [03-boundaries.md](03-boundaries.md))

- Pepper does **not** move money.
- Pepper does **not** file taxes (initially).
- The AI does **not** invent entries.
