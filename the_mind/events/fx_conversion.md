---
id: EV-FX
name: FX_CONVERSION
description: A currency exchange between the entity's own money in two currencies.
rule: {"priority": 70, "archetype": "OWN_TRANSFER", "enabled": true, "handler": "suspense", "min_status": "PROVEN", "ask": "FX conversion parked \u2014 confirm the currency legs (IAS 21 module pending).", "cost_scope": "NOT_COST", "cost_scope_why": "the same money in another currency"}
---
Parked in Suspense BY DESIGN until the IAS 21 module lands: posting a rate-bearing event without translation logic would fake precision. The park is visible, aged, and blocks a material close — pressure to build IAS 21, not to guess.
