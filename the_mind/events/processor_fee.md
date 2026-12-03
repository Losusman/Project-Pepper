---
id: EV-PROCFEE
name: PROCESSOR_FEE
description: The fee a payment processor deducts for collecting money on the entity's behalf. A cost of taking payment, not a bank charge and not a purchase.
rule: {"priority": 83, "archetype": "BANK_COST", "enabled": true, "handler": "simple", "min_status": "CORROBORATED", "cost_scope": "KNOWN_COST", "cost_scope_why": "the event itself determines the caption \u2014 a merchant service charge is the cost of collecting revenue, and asking a classifier could only make it something else", "posting": {"outflow": ["Payment processing fees", "Bank"]}}
---
A payment processor sits between the customer and the bank. It collects, it deducts its
percentage, and it remits the rest. Two different economic facts arrive from the same
name, on the same rail, often on the same day:

    money IN   the payout        -> revenue the entity earned (REVENUE_PAYOUT)
    money OUT  the processing fee -> the cost of having collected it (this event)

WHY IT IS NOT A MERCHANT PURCHASE

Nothing was bought. The entity did not acquire goods, services for consumption, or an
asset — it paid a percentage for access to a collection rail it was already using. Routing
it through the purchase ladder puts a model in front of it to pick an IAS 1 function, and
the honest answer was never in doubt, so the only thing asking can add is a chance of
being wrong.

WHY IT IS NOT A BANK CHARGE EITHER

The base chart already carried `Payment processing fees` and nothing posted to it - a
declared account with no route in, the same shape as an event no detector can fire. It
posts there now, which is what it was for. A bank charge is the cost of holding an
account. A processor fee scales with sales and behaves like a cost of revenue — for a
business selling online it is arguably cost of sales, and if the founder decides that, the
change is one account name in this file and nothing else moves. Naming it separately is
what makes that decision available; folding it into BANK_FEE would have hidden it forever.

THE FEE IS GROSS, THE PAYOUT IS NET

Where a processor remits net of fees, the fee is not a separate line on the feed at all —
it is the difference between what the customer paid and what arrived. That is a
Stripe-batch itemisation problem, handled where the batch is read, and this event covers
only the case where the fee is charged as its own visible movement.
