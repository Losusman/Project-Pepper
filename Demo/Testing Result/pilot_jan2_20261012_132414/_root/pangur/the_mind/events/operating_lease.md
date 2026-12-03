---
id: EV-LEASE-OP
name: OPERATING_LEASE
description: A payment for the USE of something - rent, a lease, a rental, a hire - expensed as it falls due under IFRS for SMEs.
rule: {"priority": 54, "archetype": "OPERATING_COST", "enabled": true, "handler": "lease_expense", "min_status": "CORROBORATED", "cost_scope": "NOT_COST", "cost_scope_why": "the lease model decides it, not the cost classifier", "posting": {"outflow": ["Lease and rental costs", "Bank"]}}
---
WHY THIS EXISTS. A bank statement never says "this is a lease". It says
`DD MANCHESTER NQ OFFICE LEASE`, or `SO KINGSWAY PROPERTY GROUP`, on the same day of every
month for the same money. At Close Router 178 such rows parked: some because the landlord
was unknown to the vendor mesh (no merchant, so no event at all), the rest because full
IFRS 16 needs the lease TERM and RATE, which no bank line carries.

THE ENTRY PRODUCT KEEPS BOOKS FOR SMEs (founder, 2026-09-29). Under IFRS for SMEs, Section
20, a lessee recognises operating lease payments as an expense on a straight-line basis
(20.15) - equal monthly payments are that basis. No right-of-use asset, no liability, no
discount rate, and no question to ask. The IFRS 16 engine stays built and is used when an
entity's lease model is `ifrs16`; this event then parks for terms exactly as before.

EVIDENCE, earned from the row:
    pattern:lease        the narrative names use - lease, leasing, rental, rent, hire
    rail:direct_debit /  a standing arrangement pulling or pushing on schedule
      standing_order
    recurrence:Nx        the same charge on the same account, month after month

Two families are needed. A single word on a card payment does not make a lease.

WHAT IT REFUSES. A lease DEPOSIT is money held by the lessor, not a cost: it is excluded
and takes the normal path. HIRE PURCHASE is a financing arrangement to BUY an asset, not a
lease - the lease vocabulary deliberately does not match it. An inflow is rent RECEIVED,
which is revenue, not this.
