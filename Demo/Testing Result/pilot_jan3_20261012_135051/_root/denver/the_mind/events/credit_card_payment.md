---
id: EV-CC-PAY
name: CREDIT_CARD_PAYMENT
description: Settling the entity's own credit-card balance.
rule: {"priority": 67, "archetype": "SETTLE_LIABILITY", "enabled": true, "handler": "suspense", "min_status": "PROVEN", "ask": "Payment to your credit card \u2014 link the card statement to settle its items.", "cost_scope": "NOT_COST", "cost_scope_why": "settles a liability already recognised"}
---
The card statement is a BATCH of obligations; paying it without the statement evidence would hide what was actually bought. Parks until the card feed/statement module lands; then each statement line becomes its own reconstructed event.
