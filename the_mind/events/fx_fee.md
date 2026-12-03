---
id: EV-FX-FEE
name: FX_TRANSACTION_FEE
description: A non-sterling transaction or currency-conversion fee levied by the bank/card rail.
rule: {"priority": 81, "archetype": "BANK_COST", "enabled": true, "handler": "simple", "min_status": "CORROBORATED", "posting": {"outflow": ["Bank charges", "Bank"]}, "cost_scope": "KNOWN_COST", "cost_scope_why": "finance cost"}
---
Split from generic bank fees so FX cost is visible on its own; posting stays Bank charges until an FX-cost policy account is elected.
