---
id: EV-INT-IN
name: INTEREST_EARNED
description: Interest credited by the bank on balances held.
rule: {"priority": 78, "archetype": "FINANCE_INCOME", "enabled": true, "handler": "simple", "min_status": "CORROBORATED", "posting": {"inflow": ["Bank", "Other Income"]}, "cost_scope": "NOT_COST", "cost_scope_why": "finance income", "evidence": {"not_applicable": ["merchant", "rail"], "excluded_rails": ["faster_payment", "chaps", "bacs", "card"], "account_subtypes": ["savings", "fx"], "conflict_subtypes": ["loan", "mortgage", "credit_card"], "statement_levied": true}}
---
IFRS 9 interest income, cash-settled v1. Evidence: interest wording + inflow + bank as counterparty.
