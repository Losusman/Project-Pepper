---
id: EV-REVENUE
name: REVENUE_PAYOUT
description: A settlement payout from a declared payment provider (Stripe et al).
rule: {"priority": 60, "archetype": "CUSTOMER_CASH", "enabled": true, "handler": "simple", "min_status": "CORROBORATED", "via": "receivables", "posting": {"inflow": ["Bank", "Revenue"]}, "cost_scope": "NOT_COST", "cost_scope_why": "a processor releasing our own revenue"}
---
IFRS 15 cash-settled v1 (Stripe-first). Evidence: inflow + a provider named in the config
payout_providers registry. Obligation Engine: the receivable was never observably
outstanding (the payout settles it the moment it appears), so the posting is DIRECT
(Dr Bank / Cr Revenue); the counterparty item is kept in the receivables register.
Trade receivables will move once the IFRS 15 invoice module makes receivables
observable before settlement. Provider fee gross-up is a later refinement.
