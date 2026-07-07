---
id: EV-CASH-IN
name: CASH_DEPOSIT
description: Physical cash or cheque deposited into the account.
rule: {"priority": 74, "enabled": true, "handler": "simple", "min_status": "CORROBORATED", "posting": {"inflow": ["Bank", "Petty cash"]}, "ask": "Cash deposited \u2014 from the till/petty cash, or a new source?"}
---
Mirror of the ATM withdrawal: asset relocation from Petty cash into Bank. A deposit that cannot have come from petty cash is a question, not a guess.
