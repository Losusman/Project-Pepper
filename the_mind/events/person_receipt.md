---
id: EV-P2P-IN
name: PERSON_RECEIPT
description: Money received from a private individual over a P2P rail.
rule: {"priority": 44, "archetype": "PERSON_IN", "enabled": true, "handler": "suspense", "min_status": "PROVEN", "ask": "Receipt from a person \u2014 customer payment, owner funding, or a loan?", "cost_scope": "NOT_COST", "cost_scope_why": "money in from a person \u2014 never an expense"}
---
Same discipline as PERSON_PAYMENT: proven event, unproven accounting -> park and ask.
