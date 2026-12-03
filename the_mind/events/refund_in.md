---
id: EV-REFUND
name: REFUND_IN
description: A merchant returning money for an earlier purchase.
rule: {"priority": 50, "archetype": "COST_REVERSAL", "enabled": true, "handler": "refund", "min_status": "CORROBORATED", "ask": "Refund received \u2014 which original purchase does it reverse?", "cost_scope": "NOT_COST", "cost_scope_why": "a contra to a cost already posted"}
---
Credits the SAME function account the original expense used (from the learned function cache); no history match -> Suspense and ask. Evidence: card-rail inflow + merchant known + an amount matching that counterparty's recent outflows.
