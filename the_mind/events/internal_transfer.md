---
id: EV-TRANSFER
name: INTERNAL_TRANSFER
description: Money moved between two accounts owned by the same entity.
rule: {"priority": 90, "archetype": "OWN_TRANSFER", "enabled": true, "handler": "simple", "min_status": "CORROBORATED", "posting": {"outflow": ["Other own accounts", "Bank"], "inflow": ["Bank", "Other own accounts"]}, "ask": "Which of your own accounts did this money move to or from?", "cost_scope": "NOT_COST", "cost_scope_why": "asset relocation between own accounts"}
---
Asset relocation, never P&L. Evidence: a declared own-account pattern (config registry) or, in future, the matched counter-leg from the other account's feed. A generic savings/round-up pattern WITHOUT a registry declaration stays INFERRED and parks in Suspense — declare the account once and it proves itself thereafter.
