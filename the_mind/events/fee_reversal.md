---
id: EV-FEE-REV
name: FEE_REVERSAL
description: The bank refunding its own fee or charge.
rule: {"priority": 82, "enabled": true, "handler": "simple", "min_status": "CORROBORATED", "posting": {"inflow": ["Bank", "Bank charges"]}}
---
NOT income — a recovery of a cost: Dr Bank / Cr Bank charges (founder's fee taxonomy: fees are not one bucket, and reversals must not inflate income).
