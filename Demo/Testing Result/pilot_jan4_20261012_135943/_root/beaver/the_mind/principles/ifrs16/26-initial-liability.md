---
id: IFRS16.26
name: initial-liability
description: The lease liability is the present value of the lease payments NOT PAID at the commencement date, discounted at the rate implicit in the lease if readily determinable, otherwise the lessee's incremental borrowing rate.
rule: {"triggers": [], "effect": "MEASURE_LIABILITY_PV", "priority": 65}
---
At the commencement date, a lessee shall measure the lease liability at the present
value of the lease payments that are not paid at that date. The lease payments shall
be discounted using the interest rate implicit in the lease, if that rate can be
readily determined. If that rate cannot be readily determined, the lessee shall use
the lessee's incremental borrowing rate. [IFRS 16 para 26]

'NOT PAID AT THAT DATE' IS OPERATIVE. Most property and vehicle leases are payable in
ADVANCE, so the first payment falls on the commencement date and is excluded from the
liability - it lands in the ROU asset under 24(b) instead. Include it in both and the
liability is overstated and the payment is counted twice.

The implicit rate is rarely determinable by a lessee, so the IBR is the normal answer.
The IBR is a POLICY ELECTION with a basis, recorded, never a number the engine picks.
