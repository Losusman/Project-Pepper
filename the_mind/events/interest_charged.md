---
id: EV-INT-OUT
name: INTEREST_CHARGED
description: Interest debited by the bank (overdraft or borrowing cost).
rule: {"priority": 77, "archetype": "FINANCE_COST", "enabled": true, "handler": "simple", "min_status": "CORROBORATED", "posting": {"outflow": ["Finance costs", "Bank"]}, "cost_scope": "KNOWN_COST", "cost_scope_why": "finance cost", "evidence": {"not_applicable": ["merchant", "rail"], "excluded_rails": ["faster_payment", "chaps", "bacs", "card"], "account_subtypes": ["overdraft", "loan", "mortgage", "credit_card"], "conflict_subtypes": ["savings"], "statement_levied": true}}
---
IFRS 9 / IAS 23 borrowing cost, cash-settled v1. Evidence: interest wording + outflow.
