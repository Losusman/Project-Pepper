---
id: EV-CUST-RCPT
name: CUSTOMER_RECEIPT
description: A bank receipt that settles an open customer receivable (invoice issued earlier).
rule: {"priority": 62, "archetype": "CUSTOMER_CASH", "enabled": true, "handler": "settle_receivable", "min_status": "PROVEN", "cost_scope": "NOT_COST", "cost_scope_why": "revenue or a receivable settlement"}
---
The open-receivable match IS the evidence (customer + amount + tolerance, or the
invoice number in the reference). Extinguishes the receivable recognised under
IFRS 15.108 when the invoice was issued: Dr Bank / Cr Trade receivables. Cash is a
settlement fact — the REVENUE was recognised when the performance obligation was
satisfied, never when the money arrived.
