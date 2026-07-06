---
id: EV-REVENUE
name: REVENUE_PAYOUT
description: A settlement payout from a declared payment provider (Stripe et al).
rule: {"priority": 60, "enabled": true, "handler": "simple", "min_status": "CORROBORATED", "posting": {"inflow": ["Bank", "Revenue"]}}
---
IFRS 15 cash-settled v1 (Stripe-first). Evidence: inflow + a provider named in the config payout_providers registry. Gross-up of provider fees is a later refinement.
