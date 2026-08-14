---
id: EV-FEE
name: BANK_FEE
description: A charge levied by the bank itself for operating the account or processing a payment.
rule: {"priority": 80, "enabled": true, "handler": "simple", "min_status": "CORROBORATED", "posting": {"outflow": ["Bank charges", "Bank"]}, "cost_scope": "KNOWN_COST", "cost_scope_why": "finance cost \u2014 the event names the caption"}
---
The rail's own fee code is PROVEN (the bank is the counterparty and says so itself); a fee/charge/non-GBP wording pattern is CORROBORATED. Never a vendor; never touches the mesh.
