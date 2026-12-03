---
id: EV-LOAN
name: LOAN_REPAYMENT
description: A repayment against a borrowing facility.
rule: {"priority": 68, "archetype": "SETTLE_LIABILITY", "enabled": true, "handler": "suspense", "min_status": "PROVEN", "ask": "Loan repayment \u2014 provide the loan schedule (principal/interest split) to post it.", "cost_scope": "NOT_COST", "cost_scope_why": "principal reduces a liability; interest is separate"}
---
Parks BY DESIGN until the loan schedule is known: splitting principal from interest without one would be a guess. Designed for IFRS 9 amortised-cost / effective-interest later: the schedule slots in as evidence, the split becomes deterministic (Dr Loan liability + Dr Finance costs / Cr Bank).
