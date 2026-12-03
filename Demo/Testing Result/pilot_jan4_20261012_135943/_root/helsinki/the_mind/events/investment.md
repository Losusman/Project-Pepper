---
id: EV-INVESTMENT
name: INVESTMENT
description: Money moved into a brokerage, fund or investment account. An asset acquisition, never an expense.
rule: {"priority": 92, "archetype": "INVESTMENT_OUT", "enabled": true, "handler": "simple", "min_status": "CORROBORATED", "cost_scope": "NOT_COST", "cost_scope_why": "acquiring a financial asset \u2014 the money is still the entity's", "posting": {"outflow": ["Investments", "Bank"], "inflow": ["Bank", "Investments"]}, "ask": "Is this a transfer into your own investment account, or a payment to someone?"}
---
Cash exchanged for a financial asset. The entity is no poorer for it, so nothing reaches
the P&L: the balance sheet composition changes and that is all. Later gains, losses and
income are separate events measured under IFRS 9.

WHY THIS EVENT EXISTS AT ALL

Without it these payments fall to UNKNOWN and reach the cost classifier, which is asked
"which IAS 1 function is this?" about money that was never spent. There is no correct
answer to that question, so every answer is a misstatement — and the classifier will
produce one, confidently, because that is what it is for. On the founder's own feed the
exposure was £74k of Trading 212 movements.

EVIDENCE, AND WHY WORDING ALONE IS NOT ENOUGH

A recognised broker in the description is a HINT, not proof. "TRADING212UK" is almost
certainly a brokerage transfer; a payment to a private individual who happens to run an
investment firm is not. So wording alone stays INFERRED and parks in Suspense, and the
event proves itself the same way internal transfers do — by the account being declared
once in the registry, after which it is CORROBORATED thereafter.

The direction matters and is not assumed: money OUT is an acquisition, money IN is a
disposal or a distribution, and a disposal has a gain or loss the entity must recognise.
Only the outflow leg is safe to post without asking.
