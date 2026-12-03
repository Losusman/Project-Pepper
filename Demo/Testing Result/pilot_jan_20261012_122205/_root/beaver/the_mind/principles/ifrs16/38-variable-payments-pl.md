---
id: IFRS16.38
name: variable-payments-pl
description: Variable lease payments NOT included in the liability - those depending on usage, output or sales - go to profit or loss in the period the triggering event occurs. They never enter the liability, however predictable.
rule: {"triggers": ["percentage of sales", "% of turnover", "per machine-hour", "per unit", "usage based", "turnover rent"], "effect": "EXPENSE_WHEN_TRIGGERED", "priority": 80}
---
After the commencement date, a lessee shall recognise in profit or loss, unless the
costs are included in the carrying amount of another asset applying other Standards,
both: (a) interest on the lease liability; and (b) variable lease payments not
included in the measurement of the lease liability in the period in which the event
or condition that triggers those payments occurs. [IFRS 16 para 38]

A RENT OF '3% OF SALES' IS NOT IN THE LIABILITY, and expecting sales of a million does
not put it there. Sweeping an expected variable payment into the measurement inflates
the asset and the liability together, so the balance sheet still balances and both
sides are wrong.

Contrast IFRS16.27(b): variable payments depending on an INDEX OR RATE ARE included.
The distinction is index/rate (in) versus usage/output/sales (out).
