---
id: EV-P2P-IN
name: PERSON_RECEIPT
description: Money received from a private individual over a P2P rail.
rule: {"priority": 44, "enabled": true, "handler": "suspense", "min_status": "PROVEN", "ask": "Receipt from a person \u2014 customer payment, owner funding, or a loan?"}
---
Same discipline as PERSON_PAYMENT: proven event, unproven accounting -> park and ask.
