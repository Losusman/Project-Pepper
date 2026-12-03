# the_mind/

The **deterministic IFRS knowledge base**. This is *data*, authored by the
accounting owner — not code. The engine in `backend/pepper/mind/` loads and
validates these files; it never invents their content.

```
the_mind/
├── rules/
│   ├── _schema.json                     # JSON Schema every rule must satisfy
│   ├── opex_saas.example.json           # simple expense (no schedule)
│   └── prepaid_annual_saas.example.json # prepayment that amortises over 12 months
├── chart_of_accounts/
│   └── ifrs_coa.example.json            # example IFRS-tagged chart of accounts
└── vat/
    └── vat_profiles.example.json        # VAT treatments + rate profiles
```

> Files ending in `.example.json` illustrate the **format**. The real Mind
> (rules + CoA) is owned and authored by the founder. The format is the contract
> the engine depends on; see [../docs/04-the-mind-spec.md](../docs/04-the-mind-spec.md).

## Rules of the Mind

- A rule must **balance** for any amount.
- Lines reference logical **`account_role`s**, mapped to real accounts per tenant.
- `basis` is a **closed** vocabulary (`gross`, `net`, `vat`, `net_per_period`) —
  no free-form formulas (determinism).
- Rules are **versioned and immutable** once used; changes create a new version.
- Vendor-specific behaviour lives in *which rule is chosen* (Mesh/Navigator), not
  in conditionals inside a rule.
