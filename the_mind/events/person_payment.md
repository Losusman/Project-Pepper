---
id: EV-P2P-OUT
name: PERSON_PAYMENT
description: Money sent to a private individual over a P2P rail.
rule: {"priority": 45, "archetype": "PERSON_OUT", "enabled": true, "handler": "suspense", "min_status": "PROVEN", "ask": "Payment to a person \u2014 contractor invoice, loan, owner drawing, or expense?", "cost_scope": "ASK", "cost_scope_why": "salary, contractor or drawings \u2014 cannot be told apart"}
---
The EVENT is clear; the ACCOUNTING is not (contractor? drawing? loan?) — so it parks in Suspense and asks. The person's name never goes to any LLM (GDPR).
