# IAS 16 — Principle memory (index)

One line per principle; the **description is the recall index**. The engine
(`backend/pepper/mind/principle_memory.py`) loads only the principle(s) whose
triggers match a transaction (deterministic, offline), then the highest-priority
**effect drives the decision**. All matches are cited in the audit trail.
An optional LLM refine narrows the candidates when online (hybrid).

- [IAS16.03] scope-exclusions — items outside IAS 16 (held-for-sale, investment property, intangibles/SaaS, biological) → **NOT_IN_SCOPE**
- [IAS16.07] recognition — tangible, held for use, >1 period, probable benefits + measurable → **CAPITALISE**
- [IAS16.12] subsequent-costs-repairs — repairs/maintenance/warranty/consumables → **EXPENSE**
- [IAS16.13] replacement-of-parts — replace a part / major inspection → **CAPITALISE_REPLACEMENT** (+ derecognise old)
- [IAS16.16] elements-of-cost — directly attributable (delivery, install, testing, fees) → **ATTACH**
- [IAS16.19] costs-not-capitalised — admin/overhead/training/relocation/opening costs → **EXPENSE**
- [IAS16.29] measurement-models — cost (default) vs revaluation, per class → **MEASURE_COST**
- [IAS16.31] revaluation-model — fair value (IFRS 13), OCI/P&L split → **REVALUE**
- [IAS16.50] depreciation — depreciable amount over useful life, from available-for-use → **DEPRECIATE**
- [IAS16.58] land-not-depreciated — unlimited useful life → **NO_DEPRECIATION**
- [IAS16.67] derecognition — disposal / no future benefit; gain/loss to P&L → **DERECOGNISE**
