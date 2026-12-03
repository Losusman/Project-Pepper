---
id: IAS16.16C
name: insurance-is-not-asset-cost
description: Insuring an asset is not a cost of bringing it to working condition. Premiums are expensed over the period they cover, however plainly the policy names the asset.
rule: {"triggers": ["insurance", "premium", "policy renewal", "cover note", "buildings insurance", "contents insurance", "fleet insurance"], "effect": "EXPENSE", "priority": 86}
---
Insurance protects an asset that is ALREADY in the condition management intended. It
adds nothing to that condition, so it fails IAS 16.16(b) and is recognised in profit
or loss over the period of cover — a prepayment where it is paid in advance.

WHY THIS NEEDS ITS OWN PRINCIPLE AT A HIGH PRIORITY.

An insurance narrative names the thing insured, and the thing insured is an asset:
'ANNUAL PREMIUM BUILDINGS INSURANCE', 'FLEET INSURANCE - 6 VEHICLES'. The recognition
trigger list contains 'building' and 'vehicle' because those words normally announce
an asset purchase, and word boundaries do not help — 'buildings' IS a whole word here.
Measured on the live engine, 'DD AVIVA PLC ANNUAL PREMIUM BUILDINGS INSURANCE'
returned CAPITALISE under IAS16.07: a premium recognised as property, depreciated over
the life of a building it merely insures.

The fix is not a longer trigger list. It is that the PURPOSE of a cost outranks the
NOUN in its description — so this sits above recognition and says so.
