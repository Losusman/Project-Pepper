---
id: EV-SALARY
name: SALARY_PAYMENT
description: Wages or salary paid to staff.
rule: {"priority": 55, "archetype": "STAFF_COST", "enabled": true, "handler": "simple", "min_status": "INFERRED", "posting": {"outflow": ["Staff costs", "Bank"]}, "cost_scope": "KNOWN_COST", "cost_scope_why": "employee benefits \u2014 IAS 19, not an IAS 1 function guess"}
---
IAS 19.11 short-term employee benefits. Evidence: salary/payroll/wages wording; monthly recurrence to the same payee upgrades confidence.

min_status INFERRED: a single unambiguous lexicon hit is enough for this event: the word is not a substring of anything else a bank writes, and the posting is a reversible expense or an asset relocation. Interest, loan, credit-card and overdraft keep CORROBORATED — that is where the substring collisions and the interest-sign defect lived.
