---
id: EV-FEE
name: BANK_FEE
description: A charge levied by the bank itself for operating the account or processing a payment.
rule: {"priority": 80, "enabled": true, "handler": "simple", "min_status": "CORROBORATED", "posting": {"outflow": ["Bank charges", "Bank"]}}
---
The rail's own fee code is PROVEN (the bank is the counterparty and says so itself); a fee/charge/non-GBP wording pattern is CORROBORATED. Never a vendor; never touches the mesh.
