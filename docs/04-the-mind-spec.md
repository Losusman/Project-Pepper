# 04 — The Mind: rule & posting-template spec

The Mind is the deterministic core. This document defines how a **rule** is
modelled so it can express everything from a trivial expense to a prepayment that
amortises over a year. The actual rules are authored by the accounting owner;
this spec defines the *format* (the contract the engine relies on).

> Authoritative JSON Schema: [`the_mind/rules/_schema.json`](../the_mind/rules/_schema.json)
> Worked examples: [`the_mind/rules/`](../the_mind/rules/)

## A rule is a posting *template*, not a fixed entry

The key insight behind the vendor-wise mesh: a rule must be able to emit

1. a **primary entry** (one or more lines, posted now), and optionally
2. a **schedule** of future entries (deferral / amortisation / accrual).

### Logical shape

```
Rule
├── rule_id            stable id, e.g. "PREPAID_ANNUAL_SAAS"
├── version            bump on any change; old postings keep their version
├── vendor_type        human label, e.g. "Annual SaaS subscription"
├── direction          "debit_expense" | "credit_income" | ...  (sanity guard)
├── vat                { treatment, rate_profile }   see 07-eu-compliance
├── posting_template
│   ├── primary[]      lines posted immediately
│   │     each: { account_role, side: debit|credit, basis }
│   └── schedule?      optional deferral plan
│         ├── trigger      e.g. "on_post"
│         ├── method       "straight_line"
│         ├── periods      e.g. 12
│         ├── unit         "month"
│         └── emit[]       lines emitted PER period
│               each: { account_role, side, basis }
└── notes              authoring notes / IFRS reference
```

### account_role, not hard accounts

Lines reference a logical **`account_role`** (e.g. `prepaid_expense`,
`subscription_expense`, `vat_input`, `bank`). Each tenant maps roles → concrete
Chart-of-Accounts accounts. This lets one rule serve every customer regardless of
their account numbering. (See [05-the-mesh-spec.md](05-the-mesh-spec.md) for where
the role→account map lives.)

### basis — how a line's amount is computed

`basis` is a small, **closed** vocabulary (not a formula language — determinism!):

| basis            | meaning                                              |
|------------------|------------------------------------------------------|
| `gross`          | full transaction amount (incl. VAT)                  |
| `net`            | amount excluding VAT                                  |
| `vat`            | the VAT portion only                                 |
| `net_per_period` | `net / schedule.periods` (for amortisation legs)     |

New basis types are added deliberately, with code support — never free-form.

## Worked example — the Adobe annual subscription

Vendor: Adobe. Charge: **€1,200** paid up front, **20% VAT**, 12-month term.
Net = €1,000, VAT = €200.

**Primary entry (month 0, posted now):**

| line | account_role        | side   | basis | amount |
|------|---------------------|--------|-------|--------|
| 1    | `prepaid_expense`   | debit  | net   | 1000   |
| 2    | `vat_input`         | debit  | vat   | 200    |
| 3    | `bank`              | credit | gross | 1200   |

Balanced: debit 1200 = credit 1200. ✔

**Schedule (12 × monthly), each period emits:**

| line | account_role           | side   | basis            | amount |
|------|------------------------|--------|------------------|--------|
| 1    | `subscription_expense` | debit  | net_per_period   | 83.33  |
| 2    | `prepaid_expense`      | credit | net_per_period   | 83.33  |

After month 1: €83.33 in expense, €916.67 still in prepayment — exactly the
"1 month to expense, the rest to prepayment" behaviour. See the JSON form in
[`the_mind/rules/prepaid_annual_saas.example.json`](../the_mind/rules/prepaid_annual_saas.example.json).

Contrast with a simple rule (e.g. AWS metered usage) which has **no schedule** —
just Dr expense (net) / Dr VAT input / Cr bank. See
[`the_mind/rules/opex_saas.example.json`](../the_mind/rules/opex_saas.example.json).

## Determinism rules (non-negotiable)

- A rule must **balance** for any input amount (the engine asserts this).
- Rounding is defined once, centrally (e.g. last schedule leg absorbs the
  rounding remainder so the schedule sums exactly to `net`).
- Rules are **versioned and immutable** once used; a change is a new version.
- No conditionals/branches inside a rule beyond the closed `basis` vocabulary.
  If a vendor needs different handling in different cases, that's **different
  rules** selected by the Navigator/Mesh — not `if` statements in the Mind.

## What the Mind does NOT contain

- No vendor→rule bindings (those are per-tenant; they live in the **Mesh**).
- No customer data, balances, or transactions.
- No code. It is validated *by* code (`pepper/mind/loader.py`) but is pure data.
