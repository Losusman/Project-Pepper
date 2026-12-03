---
id: EV-OD-INT
name: OVERDRAFT_INTEREST
description: Interest charged on overdrawn balances.
rule: {"priority": 79, "archetype": "FINANCE_COST", "enabled": true, "handler": "simple", "min_status": "CORROBORATED", "posting": {"outflow": ["Finance costs", "Bank"]}, "cost_scope": "KNOWN_COST", "cost_scope_why": "finance cost", "evidence": {"not_applicable": ["merchant", "rail"], "excluded_rails": ["faster_payment", "chaps", "bacs", "card"], "account_subtypes": ["overdraft"], "conflict_subtypes": ["savings"], "statement_levied": true}}
---
IFRS 9 / IAS 23 borrowing cost -> Finance costs. Detected by strong interest wording plus overdraft context; never by the word 'savings'.
