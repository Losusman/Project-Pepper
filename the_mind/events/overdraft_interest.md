---
id: EV-OD-INT
name: OVERDRAFT_INTEREST
description: Interest charged on overdrawn balances.
rule: {"priority": 79, "enabled": true, "handler": "simple", "min_status": "CORROBORATED", "posting": {"outflow": ["Finance costs", "Bank"]}}
---
IFRS 9 / IAS 23 borrowing cost -> Finance costs. Detected by strong interest wording plus overdraft context; never by the word 'savings'.
