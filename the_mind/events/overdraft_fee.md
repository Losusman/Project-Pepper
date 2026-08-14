---
id: EV-OD-FEE
name: OVERDRAFT_FEE
description: Overdraft usage or arrangement fee.
rule: {"priority": 76, "enabled": true, "handler": "simple", "min_status": "CORROBORATED", "posting": {"outflow": ["Finance costs", "Bank"]}, "cost_scope": "KNOWN_COST", "cost_scope_why": "finance cost"}
---
A cost of borrowing, not an admin charge: Finance costs (IAS 1.82(b)); the posting pair is a policy election editable here.
