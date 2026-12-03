---
id: IAS38.25
name: separately-acquired-capitalise
description: A separately acquired intangible (licence, patent, trademark, domain, franchise, operating or exclusive right) is capitalised — the probability criterion is always met on separate acquisition.
rule: {"triggers": ["licence", "license", "patent", "trademark", "copyright", "domain", "franchise", "perpetual licence", "perpetual license", "intellectual property", "operating right", "exclusive right", "exclusive rights", "genetic rights", "breeding rights", "purchased outright", "acquired outright", "bought outright", "perpetual copy", "installed on our own", "installed on its own", "on our own servers", "on its own servers"], "effect": "CAPITALISE", "priority": 80}
---
IAS 38.25 (verbatim): "the price an entity pays to acquire separately an intangible asset will reflect expectations about the probability that the expected future economic benefits embodied in the asset will flow to the entity. In other words, the entity expects there to be an inflow of economic benefits, even if there is uncertainty about the timing or the amount of the inflow." The probability criterion is therefore always considered satisfied for separately acquired intangibles; cost is the purchase price (38.26-27).

IAS 38.27: the cost of a separately acquired intangible comprises its purchase price
(including import duties and non-refundable purchase taxes, after discounts and rebates) and
any directly attributable cost of preparing the asset for its intended use. IAS 38.29
excludes advertising and promotional costs, costs of operating in a new location or with a
new class of customer (including staff training), and administration and general overheads.

THE ACQUISITION-SHAPE TRIGGERS, AND THE ONE DELIBERATELY ABSENT

"purchased outright", "acquired outright", "installed on our own servers", "perpetual copy"
are here because each names the fact that establishes IAS 38.13 control: the entity holds
the resource itself and can restrict others' access to its copy. They are the counterweight
to [control-hosted-service], which outranks this rule at priority 88 whenever the supplier
does the hosting.

"software plan", "subscription" and "annual plan" are NOT triggers, and must not become
triggers. Those words describe a commercial package and say nothing about who controls the
resource. A five-year software plan bought outright is an intangible; the same plan accessed
on the vendor's servers is a service; and a five-year software plan whose hosting
arrangement is simply not stated is neither yet — it is a question, and the engine must
return ASK rather than pick. Making the package name a trigger would answer all three
identically and the middle one would be a wrong posting.

