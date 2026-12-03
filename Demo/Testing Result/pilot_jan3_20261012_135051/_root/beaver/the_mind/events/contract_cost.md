---
id: EV-CONTRACTCOST
name: CONTRACT_COST
description: Commission or fee paid to win a customer contract. Recognised, then parked — IFRS 15.91 asks whether it capitalises, and the feed cannot answer.
rule: {"priority": 84, "archetype": "OPERATING_COST", "enabled": true, "handler": "suspense", "min_status": "CORROBORATED", "cost_scope": "ASK", "ask": "Sales commission is a cost of obtaining a contract (IFRS 15.91). Does the contract it won run more than a year \u2014 capitalise and amortise over the contract term \u2014 or is it a short contract that expenses now (IFRS 15.94)?"}
---
THIS EVENT EXISTS TO STOP A CONFIDENT WRONG ANSWER, NOT TO GIVE A RIGHT ONE.

'BACS SALES COMMISSION RUN' contains the word "commission", and the bank-fee lexicon
treats commission as a bank charge — so twenty-four of these booked as bank charges,
silently, and the books showed a financing cost where a contract asset should have been.
The word is the same. The economics are not remotely.

WHAT IT ACTUALLY IS

IFRS 15.91: an incremental cost of obtaining a contract — a cost the entity would not have
incurred had it not won the contract — is CAPITALISED as an asset if it is expected to be
recovered. Sales commission is the textbook case, named in the standard. It is then
amortised on the same basis as the revenue the contract produces.

IFRS 15.94 gives the practical expedient: if the amortisation period would be one year or
less, expense it as incurred.

WHY THE ENGINE MUST NOT DECIDE

The answer turns on the TERM OF THE CONTRACT THE COMMISSION WON, and that fact is nowhere
on a bank feed. A payment of GBP 4,000 to a sales team tells you nothing about whether the
customer signed for three months or three years. Choosing from the amount would be
inference dressed as fact; choosing "expense" because it is easier would understate assets
in exactly the way the standard was written to prevent.

So the event's job is finished when it has established WHAT THIS IS and refused the wrong
answer. It recognises the commission, parks it, and asks. Once the founder answers, the
answer is the contract term — a fact that applies to every commission on that contract,
not a per-row ruling.

WHAT THIS EVENT IS NOT

An introducer or broker commission on a LOAN is a transaction cost of borrowing under
IFRS 9 and is netted against the liability, not capitalised as a contract asset. A
commission the entity RECEIVES is revenue. Both are different events; this one is the
outflow that wins a customer.
