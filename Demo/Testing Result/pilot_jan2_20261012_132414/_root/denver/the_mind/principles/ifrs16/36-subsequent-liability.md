---
id: IFRS16.36
name: subsequent-liability
description: After commencement the liability is increased by interest, reduced by payments made, and remeasured for reassessments and modifications. Interest is the amount producing a CONSTANT PERIODIC RATE on the remaining balance.
rule: {"triggers": [], "effect": "UNWIND_LIABILITY", "priority": 65}
---
After the commencement date, a lessee shall measure the lease liability by:
(a) increasing the carrying amount to reflect interest on the lease liability;
(b) reducing the carrying amount to reflect the lease payments made; and
(c) remeasuring the carrying amount to reflect any reassessment or lease
modifications, or to reflect revised in-substance fixed lease payments.
[IFRS 16 para 36]

Interest on the lease liability in each period shall be the amount that produces a
CONSTANT PERIODIC RATE OF INTEREST on the remaining balance of the lease liability.
[IFRS 16 para 37]

THIS IS THE SAME ARITHMETIC AS A REDUCING-BALANCE LOAN: opening + interest - payment
= closing. The liability unwinds on a reducing balance while the asset depreciates
straight line, which is why total lease expense is FRONT-LOADED against a rental.
