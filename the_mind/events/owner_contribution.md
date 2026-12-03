---
id: EV-OWNER
name: OWNER_CONTRIBUTION
description: The founder/owner putting their own money into the entity.
rule: {"priority": 65, "archetype": "OWNER_IN", "enabled": true, "handler": "simple", "min_status": "CORROBORATED", "posting": {"inflow": ["Bank", "Owner's funding"]}, "cost_scope": "NOT_COST", "cost_scope_why": "equity, never P&L"}
---
IAS 32.11 equity contribution. Evidence: top-up rail (PROVEN with wording), owner/founder/capital wording.
