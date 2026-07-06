---
id: EV-SETTLE
name: SUPPLIER_SETTLEMENT
description: Payment that extinguishes an open payable already on the subledger.
rule: {"priority": 85, "enabled": true, "handler": "settle", "min_status": "PROVEN"}
---
The open-item match IS the evidence (counterparty + amount + tolerance). Extinguishes a liability (IFRS 9.3.3.1); no recognition question, so the kernel is never consulted.
