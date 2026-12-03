---
id: EV-UNAPPLIED
name: UNAPPLIED_RECEIPT
description: Money received from a business, with no invoice or contract yet matched to it.
rule: {"priority": 20, "archetype": "CUSTOMER_CASH", "enabled": true, "handler": "unapplied_receipt", "min_status": "CORROBORATED", "cost_scope": "NOT_COST", "cost_scope_why": "cash received from a counterparty, never a cost", "posting": {"inflow": ["Bank", "Unapplied customer receipts"]}}
---
A COMPANY'S IDENTITY IS PERMANENT; ITS ROLE IS PER TRANSACTION. Phoenix Software sells
software to one business and buys capacity from another. The mesh knowing it as a
"software reseller" must not force every row naming it down the supplier path — which is
why 28 wholesale receipts worth 8.85m at Close Router earned no evidence at all and were
called unidentified.

WHAT THIS EVENT CLAIMS, AND WHAT IT REFUSES TO CLAIM. Money arrived, from a business we
can identify, quoting something shaped like our invoice number. That is enough to know the
cash is a CUSTOMER receipt and not a purchase, a refund or an owner's funding. It is NOT
enough to know that revenue was earned, when it was earned, or what VAT it carries: those
come from the invoice or the contract, and a bank line carries neither.

So the cash is held: Dr the account it landed in / Cr Unapplied customer receipts, a
liability (IFRS 15.106 — consideration received before the obligation behind it is
identified). No revenue. No VAT. And NO RECEIVABLE — being paid does not create something
owed to us; a receipt that opens a receivable is a debt invented out of a payment.

The question is specific, because a specific question can be answered:
"Please send invoice INV-2024-8184 from Phoenix Software Ltd, or say what this 128,870.71
receipt covers." Answering it applies the receipt — to the invoice (IFRS 15.108), to
revenue where delivery is evidenced, or to a customer advance where it is payment on
account.

Ranked BELOW customer settlement and the processor payout on purpose: where an open
receivable matches, that is the stronger claim and settles the receivable instead
(EV-CUST-RCPT, PROVEN). This is the route for everything that arrives before its paperwork.
