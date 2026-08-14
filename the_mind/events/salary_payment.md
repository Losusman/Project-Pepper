---
id: EV-SALARY
name: SALARY_PAYMENT
description: Wages or salary paid to staff.
rule: {"priority": 55, "enabled": true, "handler": "simple", "min_status": "CORROBORATED", "posting": {"outflow": ["Staff costs", "Bank"]}, "cost_scope": "KNOWN_COST", "cost_scope_why": "employee benefits \u2014 IAS 19, not an IAS 1 function guess"}
---
IAS 19.11 short-term employee benefits. Evidence: salary/payroll/wages wording; monthly recurrence to the same payee upgrades confidence.
