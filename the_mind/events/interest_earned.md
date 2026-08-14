---
id: EV-INT-IN
name: INTEREST_EARNED
description: Interest credited by the bank on balances held.
rule: {"priority": 78, "enabled": true, "handler": "simple", "min_status": "CORROBORATED", "posting": {"inflow": ["Bank", "Other Income"]}, "cost_scope": "NOT_COST", "cost_scope_why": "finance income"}
---
IFRS 9 interest income, cash-settled v1. Evidence: interest wording + inflow + bank as counterparty.
