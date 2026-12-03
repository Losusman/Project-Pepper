---
id: EV-ROUNDUP
name: SAVINGS_ROUNDUP
description: A micro round-up sweep into the entity's own savings (SAVE THE CHANGE and kin).
rule: {"priority": 91, "archetype": "OWN_TRANSFER", "enabled": true, "handler": "simple", "min_status": "CORROBORATED", "posting": {"outflow": ["Other own accounts", "Bank"], "inflow": ["Bank", "Other own accounts"]}, "ask": "Round-up sweep to which of your own accounts?", "cost_scope": "NOT_COST", "cost_scope_why": "a sweep into the entity's own savings"}
---
A subtype of internal transfer, split out for report clarity: thousands of tiny sweeps deserve their own line. Asset relocation, never P&L. Registry-backed round-up wording is CORROBORATED; wording alone is a weak hint that parks.
