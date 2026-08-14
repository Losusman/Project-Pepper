---
id: EV-INT-OUT
name: INTEREST_CHARGED
description: Interest debited by the bank (overdraft or borrowing cost).
rule: {"priority": 77, "enabled": true, "handler": "simple", "min_status": "CORROBORATED", "posting": {"outflow": ["Finance costs", "Bank"]}, "cost_scope": "KNOWN_COST", "cost_scope_why": "finance cost"}
---
IFRS 9 / IAS 23 borrowing cost, cash-settled v1. Evidence: interest wording + outflow.
