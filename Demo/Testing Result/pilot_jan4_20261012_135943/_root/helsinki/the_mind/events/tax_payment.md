---
id: EV-TAX
name: TAX_PAYMENT
description: A payment to the tax authority settling a liability already recognised. Not an expense at the moment of payment.
rule: {"priority": 93, "archetype": "SETTLE_LIABILITY", "enabled": true, "handler": "simple", "min_status": "CORROBORATED", "cost_scope": "NOT_COST", "cost_scope_why": "settles a liability; the charge was recognised when it arose", "posting": {"outflow": ["Tax payable", "Bank"], "inflow": ["Bank", "Tax payable"]}, "ask": "Which tax was this \u2014 VAT, PAYE, corporation tax, or something else?"}
---
The payment is a LIABILITY SETTLEMENT, not a cost. The charge was recognised when the
obligation arose — corporation tax under IAS 12 as the profit was earned, PAYE and VAT as
the underlying transactions happened. Treating the cash payment as an expense would
recognise the same amount twice: once when it accrued and again when it was paid.

WHY THIS IS THE EASIEST ONE TO GET WRONG

An HMRC payment looks exactly like a supplier payment on a bank feed — a name, an amount,
money going out. The cost classifier will happily caption it "administrative", which is
wrong twice: it doubles the charge, and it puts a tax settlement in an operating caption
where no reader expects to find one.

WHICH TAX MATTERS, AND THE ENGINE MUST NOT GUESS

VAT settles a control account that is not an expense at all. PAYE splits between employee
and employer components. Corporation tax settles an IAS 12 liability. They post to
different places, and a bank description of "HMRC" does not say which — so the event
establishes that this is a tax settlement, and the ASK establishes which one. Deciding
that from the amount or the month would be inference dressed as fact.

A PENALTY OR INTEREST charged by the authority IS an expense, and is a different event —
it was never accrued, so nothing is being settled.
