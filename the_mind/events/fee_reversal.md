---
id: EV-FEE-REV
name: FEE_REVERSAL
description: The bank refunding its own fee or charge.
rule: {"priority": 82, "archetype": "COST_REVERSAL", "enabled": true, "handler": "simple", "min_status": "CORROBORATED", "posting": {"inflow": ["Bank", "Bank charges"]}, "cost_scope": "NOT_COST", "cost_scope_why": "a contra to a fee already posted"}
---
NOT income — a recovery of a cost: Dr Bank / Cr Bank charges (founder's fee taxonomy: fees are not one bucket, and reversals must not inflate income).
