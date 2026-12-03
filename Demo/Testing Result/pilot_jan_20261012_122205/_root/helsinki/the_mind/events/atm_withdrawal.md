---
id: EV-ATM
name: ATM_WITHDRAWAL
description: Cash taken from the account at a machine.
rule: {"priority": 75, "archetype": "CASH_MOVE", "enabled": true, "handler": "simple", "min_status": "INFERRED", "posting": {"outflow": ["Petty cash", "Bank"]}, "ask": "What was the cash withdrawn for?", "cost_scope": "NOT_COST", "cost_scope_why": "cash relocated, not yet spent"}
---
Asset relocation to Petty cash — spending the cash is a LATER event needing its own evidence. Evidence: the ATM rail code (PROVEN) or LNK/cashpoint wording (CORROBORATED).

min_status INFERRED: a single unambiguous lexicon hit is enough for this event: the word is not a substring of anything else a bank writes, and the posting is a reversible expense or an asset relocation. Interest, loan, credit-card and overdraft keep CORROBORATED — that is where the substring collisions and the interest-sign defect lived.
