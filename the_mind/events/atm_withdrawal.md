---
id: EV-ATM
name: ATM_WITHDRAWAL
description: Cash taken from the account at a machine.
rule: {"priority": 75, "enabled": true, "handler": "simple", "min_status": "CORROBORATED", "posting": {"outflow": ["Petty cash", "Bank"]}, "ask": "What was the cash withdrawn for?", "cost_scope": "NOT_COST", "cost_scope_why": "cash relocated, not yet spent"}
---
Asset relocation to Petty cash — spending the cash is a LATER event needing its own evidence. Evidence: the ATM rail code (PROVEN) or LNK/cashpoint wording (CORROBORATED).
