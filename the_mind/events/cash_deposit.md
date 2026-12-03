---
id: EV-CASH-IN
name: CASH_DEPOSIT
description: Physical cash or cheque deposited into the account.
rule: {"priority": 74, "archetype": "CASH_MOVE", "enabled": true, "handler": "simple", "min_status": "INFERRED", "posting": {"inflow": ["Bank", "Petty cash"]}, "ask": "Cash deposited \u2014 from the till/petty cash, or a new source?", "cost_scope": "NOT_COST", "cost_scope_why": "cash into the entity's own account"}
---
Mirror of the ATM withdrawal: asset relocation from Petty cash into Bank. A deposit that cannot have come from petty cash is a question, not a guess.

min_status INFERRED: a single unambiguous lexicon hit is enough for this event: the word is not a substring of anything else a bank writes, and the posting is a reversible expense or an asset relocation. Interest, loan, credit-card and overdraft keep CORROBORATED — that is where the substring collisions and the interest-sign defect lived.
