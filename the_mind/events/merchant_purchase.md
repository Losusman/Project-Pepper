---
id: EV-PURCHASE
name: MERCHANT_PURCHASE
description: A purchase from a business merchant on a card or pull-payment rail.
rule: {"priority": 30, "archetype": "OPERATING_COST", "enabled": true, "handler": "purchase", "min_status": "INFERRED", "cost_scope": "COST", "cost_scope_why": "a genuine purchase \u2014 the classifier's actual job"}
---
The ONLY event that enters the vendor mesh and the IAS 16/IAS 1 ladder. Evidence: a purchase rail (card/direct debit/standing order/bill payment) or a push payment to a counterparty the mesh/library already knows as a business.
