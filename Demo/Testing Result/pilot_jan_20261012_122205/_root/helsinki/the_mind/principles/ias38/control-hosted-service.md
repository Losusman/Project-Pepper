---
id: IAS38.13
name: control-hosted-service
description: A right to ACCESS a resource the supplier controls is a service, not an intangible. Control means power to obtain the benefits AND to restrict others' access.
rule: {"triggers": ["hosted", "hosted service", "cloud service", "cloud subscription", "cloud-based", "software as a service", "saas", "supplier's servers", "vendor's servers", "provider's servers", "right to access", "access to the platform", "access to the database", "cannot download", "may not download", "unable to download", "platform access", "online platform", "web-based service", "supplier's platform", "vendor's platform", "controlled and updated by the supplier", "controlled by the supplier", "updated by the supplier", "cloud", "hosted entirely"], "effect": "EXPENSE", "priority": 88}
---
IAS 38.13 (verbatim): "An entity controls an asset if the entity has the power to obtain the
future economic benefits flowing from the underlying resource and to restrict the access of
others to those benefits. The capacity of an entity to control the future economic benefits
from an intangible asset would normally stem from legal rights that are enforceable in a
court of law. In the absence of legal rights, it is more difficult to demonstrate control.
However, legal enforceability of a right is not a necessary condition for control because an
entity may be able to control the future economic benefits in some other way."

WHY THIS OUTRANKS `separately-acquired` (priority 80)

Because the contract will say "licence", and `separately-acquired` fires on that word. The
label is not the test. Where the supplier hosts the resource, can modify or replace it, and
can suspend access, the customer holds a right to ACCESS a service — it never obtains the
power to restrict others, so IAS 38.13 control is absent and no intangible arises. The
payment is a service cost, with IAS 38.70 permitting a prepayment where it runs ahead of
delivery.

This is the IFRIC agenda decision on cloud computing arrangements (March 2019) reasoning
from 38.13 rather than from the word on the invoice.

WHAT MUST STILL CAPITALISE

A licence the entity can install, run and retain independently of the supplier is a
different arrangement: the entity obtains the resource and can restrict others' access to
its copy. `separately-acquired` continues to own that case, and this rule must not reach it —
which is why every trigger here names the HOSTING, not the licence.
