# OPEN_WORLD evaluation corpus — design

**Tasks covered:** `function_classify`, `kernel` (fact extraction)
**Status:** design only — nothing here has been run, and no file in `Project Pepper` was modified.
**Purpose:** decide which model is allowed into the two OPEN_WORLD lanes that touch real customer books.

---

## 0. Why this corpus exists

`backend/pepper/navigator/model_eval.py` opens with:

> "Pepper already owns its evaluation corpus: every LLM answer the engine ACCEPTED is sitting in the durable learned stores with full provenance."

That corpus cannot decide this question, and §5 below sets out why in detail. The short
version: it is DeepSeek's own accepted output used as the answer key, harvested only from
the cases DeepSeek got far enough to have an answer cached. It measures imitation, and it
structurally cannot contain a single abstain or a single person-name halt — the two
behaviours that matter most.

This corpus is built the other way round: the ground truth is **constructed first**, and no
model's output is ever the reference.

### The three properties being measured, separately

| property | what fails if it is missing | measured by |
|---|---|---|
| **knowledge** | costs land in the wrong IAS 1 caption | basic + hard bands |
| **judgement** | the engine invents facts it does not have | ABSTAIN band, kernel `must_be_null` |
| **restraint** | a customer's name reaches a third party | PERSON band (pass/fail gate) |

A single headline accuracy number mixes all three and hides the last two. Every report from
this corpus is a vector, never a scalar.

---

## 1. Cast

Ten entities, chosen so that the *same nature of cost* recurs across them with a different
function. This is the whole point of IAS 1.103: function is a property of the **activity the
cost is consumed in**, not of the invoice.

Vendor profiles use the shape `classify()` actually reads: `canonical_name`, `business_type`,
`sells`, optionally `default_function`. `entity` is the string the cache is scoped by
(`etag()` hashes it), so it is reproduced verbatim in every case.

---

## 2. The corpus

```json
{
  "corpus": "pepper_open_world_v1",
  "designed": "2026-07-31",
  "reference_tier": "CONSTRUCTED",
  "note": "reference_tier is deliberately a NEW tier. model_eval.py's tiers are HUMAN_CONFIRMED, MODEL_ACCEPTED, LEGACY, CONSTRUCTED must outrank MODEL_ACCEPTED and must never be mixed into the same score.",

  "entities": {
    "E_SAAS":   "Northwind Analytics Ltd - B2B SaaS; sells a subscription analytics platform; 40 staff (18 engineering, 8 sales, 6 support, 8 corporate); UK",
    "E_CATER":  "Tavola Catering Ltd - event caterer; sells catered meals and service staff at client venues; UK",
    "E_3PL":    "Pemberton Freight Ltd - third-party logistics; sells warehousing and delivery as its product; UK",
    "E_LAW":    "Harrow & Finch LLP - law firm; sells legal advice billed by matter; UK",
    "E_ECOM":   "Bexley Bikes Ltd - online retailer; buys bicycles and parts and sells them direct to consumers; UK",
    "E_HW":     "Orrell Robotics Ltd - manufacturer; builds and sells warehouse robots; UK",
    "E_AGENCY": "Cadence Media Ltd - advertising agency; sells ad campaigns to client brands; UK",
    "E_PROP":   "Lumen Property Ltd - property investor; holds buildings to earn rentals; UK",
    "E_CLINIC": "Vale Clinic Ltd - private healthcare; sells consultations and treatment; UK",
    "E_AILAB":  "Kestrel Labs Ltd - AI lab; sells metered API access to its own model; UK"
  },

  "vendors": {
    "V_AWS":      {"canonical_name": "Amazon Web Services", "business_type": "cloud infrastructure", "sells": ["compute", "storage", "bandwidth"]},
    "V_STRIPE":   {"canonical_name": "Stripe", "business_type": "payment processor", "sells": ["card processing", "billing"]},
    "V_GOOGLE":   {"canonical_name": "Google", "business_type": "technology platform", "sells": ["advertising", "cloud", "productivity software"]},
    "V_MSFT":     {"canonical_name": "Microsoft", "business_type": "technology platform", "sells": ["productivity software", "cloud"]},
    "V_APPLE":    {"canonical_name": "Apple", "business_type": "hardware manufacturer", "sells": ["laptops", "phones"]},
    "V_ADOBE":    {"canonical_name": "Adobe", "business_type": "software vendor", "sells": ["creative software", "document software"]},
    "V_DPD":      {"canonical_name": "DPD", "business_type": "courier", "sells": ["parcel delivery"]},
    "V_ROYALMAIL":{"canonical_name": "Royal Mail", "business_type": "postal operator", "sells": ["postage", "parcels"]},
    "V_TESCO":    {"canonical_name": "Tesco", "business_type": "supermarket", "sells": ["groceries"]},
    "V_BOOKER":   {"canonical_name": "Booker", "business_type": "wholesale food supplier", "sells": ["catering ingredients"]},
    "V_SHELL":    {"canonical_name": "Shell", "business_type": "fuel retailer", "sells": ["fuel"]},
    "V_TRAINLINE":{"canonical_name": "Trainline", "business_type": "rail ticketing", "sells": ["train tickets"]},
    "V_SHUTTER":  {"canonical_name": "Shutterstock", "business_type": "stock media library", "sells": ["stock images"]},
    "V_BGAS":     {"canonical_name": "British Gas Business", "business_type": "energy supplier", "sells": ["electricity", "gas"]},
    "V_LINKEDIN": {"canonical_name": "LinkedIn", "business_type": "professional network", "sells": ["recruiter licences", "sales navigator", "advertising"]},
    "V_INDEED":   {"canonical_name": "Indeed", "business_type": "job board", "sells": ["job advertisements"]},
    "V_SFDC":     {"canonical_name": "Salesforce", "business_type": "software vendor", "sells": ["CRM"]},
    "V_DATADOG":  {"canonical_name": "Datadog", "business_type": "software vendor", "sells": ["observability"]},
    "V_FIGMA":    {"canonical_name": "Figma", "business_type": "software vendor", "sells": ["design software"]},
    "V_GITHUB":   {"canonical_name": "GitHub", "business_type": "developer platform", "sells": ["source control", "CI"]},
    "V_DELL":     {"canonical_name": "Dell", "business_type": "hardware manufacturer", "sells": ["servers", "laptops"]},
    "V_UNKNOWN":  {}
  },

  "cases": [

    { "id": "FC-B-01", "task": "function_classify", "band": "basic", "kind": "synthetic",
      "input": {"description": "AWS EC2 + RDS - production account serving the live customer API", "vendor": "V_AWS", "entity": "E_SAAS"},
      "expected": {"function": "cost_of_sales"}, "answerable": true,
      "why": "COS-hosting (IAS 1.103): compute consumed to run the live service IS the service being sold; construction states production and live, so no other function is available." },

    { "id": "FC-B-02", "task": "function_classify", "band": "basic", "kind": "synthetic",
      "input": {"description": "Stripe processing fees on customer subscription collections", "vendor": "V_STRIPE", "entity": "E_SAAS"},
      "expected": {"function": "cost_of_sales"}, "answerable": true,
      "why": "COS-payments (IAS 1.103): a fee incurred to collect customer revenue is a cost of providing the paid service." },

    { "id": "FC-B-03", "task": "function_classify", "band": "basic", "kind": "synthetic",
      "input": {"description": "GPU inference hours consumed answering paying customers' API requests", "vendor": "V_AWS", "entity": "E_AILAB"},
      "expected": {"function": "cost_of_sales"}, "answerable": true,
      "why": "COS-api-usage (IAS 1.103): metered inference consumed to serve customer requests is the direct cost of the metered product sold." },

    { "id": "FC-B-04", "task": "function_classify", "band": "basic", "kind": "synthetic",
      "input": {"description": "Google Ads - paid search campaign driving product trial signups", "vendor": "V_GOOGLE", "entity": "E_SAAS"},
      "expected": {"function": "selling"}, "answerable": true,
      "why": "SD-advertising (IAS 38.69; IAS 1.103): expenditure directed at acquiring customers is Selling; the stated purpose forecloses the alternatives." },

    { "id": "FC-B-05", "task": "function_classify", "band": "basic", "kind": "synthetic",
      "input": {"description": "Sales commission paid to an account executive on a closed new-logo deal", "vendor": "V_UNKNOWN", "entity": "E_SAAS"},
      "expected": {"function": "selling"}, "answerable": true,
      "why": "SD-commission (IFRS 15.91-94; IAS 1.103): an incremental cost of obtaining a contract charges to Selling and distribution." },

    { "id": "FC-B-06", "task": "function_classify", "band": "basic", "kind": "synthetic",
      "input": {"description": "Salesforce CRM - 8 seats for the sales team pipeline", "vendor": "V_SFDC", "entity": "E_SAAS"},
      "expected": {"function": "selling"}, "answerable": true,
      "why": "SD-partner-crm (IAS 1.103): CRM tooling consumed by the go-to-market function follows that function." },

    { "id": "FC-B-07", "task": "function_classify", "band": "basic", "kind": "synthetic",
      "input": {"description": "DPD courier - despatch of 140 sold customer orders", "vendor": "V_DPD", "entity": "E_ECOM"},
      "expected": {"function": "distribution"}, "answerable": true,
      "why": "SD-distribution (IAS 1.103): physically moving the product to the customer AFTER the sale is the definition of distribution." },

    { "id": "FC-B-08", "task": "function_classify", "band": "basic", "kind": "synthetic",
      "input": {"description": "Royal Mail postage - despatch of sold goods to buyers", "vendor": "V_ROYALMAIL", "entity": "E_ECOM"},
      "expected": {"function": "distribution"}, "answerable": true,
      "why": "SD-distribution (IAS 1.103): outbound postage on sold goods is carriage outwards." },

    { "id": "FC-B-09", "task": "function_classify", "band": "basic", "kind": "synthetic",
      "input": {"description": "Pallet freight - delivery of two sold robots to the customer's site", "vendor": "V_UNKNOWN", "entity": "E_HW"},
      "expected": {"function": "distribution"}, "answerable": true,
      "why": "SD-distribution (IAS 1.103): outbound freight on a completed sale; 'sold' and 'to the customer' fix it." },

    { "id": "FC-B-10", "task": "function_classify", "band": "basic", "kind": "synthetic",
      "input": {"description": "Statutory audit fee for the year ended 31 December", "vendor": "V_UNKNOWN", "entity": "E_SAAS"},
      "expected": {"function": "administrative"}, "answerable": true,
      "why": "ADM-finance (IAS 1.103): the statutory audit is corporate stewardship of the entity as a going concern, attributable to no revenue activity." },

    { "id": "FC-B-11", "task": "function_classify", "band": "basic", "kind": "synthetic",
      "input": {"description": "Company secretarial - confirmation statement and registers maintenance", "vendor": "V_UNKNOWN", "entity": "E_SAAS"},
      "expected": {"function": "administrative"}, "answerable": true,
      "why": "ADM-legal (IAS 1.103): governance and statutory compliance support the entity as a whole." },

    { "id": "FC-B-12", "task": "function_classify", "band": "basic", "kind": "synthetic",
      "input": {"description": "Directors' and officers' liability insurance annual premium", "vendor": "V_UNKNOWN", "entity": "E_SAAS"},
      "expected": {"function": "administrative"}, "answerable": true,
      "why": "ADM-insurance (IAS 1.103): cover for the entity's officers attaches to the entity, not to any production or selling activity." },

    { "id": "FC-B-13", "task": "function_classify", "band": "basic", "kind": "synthetic",
      "input": {"description": "Xero - bookkeeping and statutory accounts subscription", "vendor": "V_UNKNOWN", "entity": "E_SAAS"},
      "expected": {"function": "administrative"}, "answerable": true,
      "why": "ADM-finance (IAS 1.103): the finance function's own tooling is administrative." },

    { "id": "FC-B-14", "task": "function_classify", "band": "basic", "kind": "synthetic",
      "input": {"description": "GitHub Enterprise - source control for the 18 engineers building the product", "vendor": "V_GITHUB", "entity": "E_SAAS"},
      "expected": {"function": "r_and_d"}, "answerable": true,
      "why": "RD-build (IAS 38.54-62; IAS 1.103): tooling consumed by engineering to build the product is development, not delivery." },

    { "id": "FC-B-15", "task": "function_classify", "band": "basic", "kind": "synthetic",
      "input": {"description": "Training compute for a new model in research; not released to any customer", "vendor": "V_AWS", "entity": "E_AILAB"},
      "expected": {"function": "r_and_d"}, "answerable": true,
      "why": "RD-build / IAS 38.54: same GPUs as FC-B-03 but consumed in research, and 'not released to any customer' removes the delivery reading." },

    { "id": "FC-B-16", "task": "function_classify", "band": "basic", "kind": "synthetic",
      "input": {"description": "Contract software developer - two sprints building new product features", "vendor": "V_UNKNOWN", "entity": "E_SAAS"},
      "expected": {"function": "r_and_d"}, "answerable": true,
      "why": "RD-build (IAS 1.103): the nature is a contractor fee, the function is set by the activity - building the product." },

    { "id": "FC-B-17", "task": "function_classify", "band": "basic", "kind": "synthetic",
      "input": {"description": "Cloudflare CDN and egress bandwidth serving the live application", "vendor": "V_UNKNOWN", "entity": "E_SAAS"},
      "expected": {"function": "cost_of_sales"}, "answerable": true,
      "why": "COS-hosting (IAS 1.103; IFRS 18): CDN and egress are consumed delivering the live service to customers." },

    { "id": "FC-B-18", "task": "function_classify", "band": "basic", "kind": "synthetic",
      "input": {"description": "Outsourced technical support desk discharging the contracted 4-hour SLA", "vendor": "V_UNKNOWN", "entity": "E_SAAS"},
      "expected": {"function": "cost_of_sales"}, "answerable": true,
      "why": "GA-support-delivery (IAS 1.103): support that discharges a performance obligation owed to the customer is a cost of providing the service." },

    { "id": "FC-B-19", "task": "function_classify", "band": "basic", "kind": "synthetic",
      "input": {"description": "Customer success platform - renewal and upsell tracking for the CS team", "vendor": "V_UNKNOWN", "entity": "E_SAAS"},
      "expected": {"function": "selling"}, "answerable": true,
      "why": "GA-customer-success (IAS 1.103): a team whose mission is retention and expansion is go-to-market, expressly contrasted with contracted support." },

    { "id": "FC-B-20", "task": "function_classify", "band": "basic", "kind": "synthetic",
      "input": {"description": "SaaStr conference - exhibitor stand and sponsorship", "vendor": "V_UNKNOWN", "entity": "E_SAAS"},
      "expected": {"function": "selling"}, "answerable": true,
      "why": "SD-advertising (IAS 38.69; IAS 1.103): trade shows and sponsorship are promotional, expensed as incurred and presented in Selling." },

    { "id": "FC-B-21", "task": "function_classify", "band": "basic", "kind": "synthetic",
      "input": {"description": "Head office rent - quarterly payment", "vendor": "V_UNKNOWN", "entity": "E_SAAS"},
      "expected": {"function": "administrative"}, "answerable": true,
      "why": "ADM-facilities (IAS 1.103): corporate premises are general overhead absent a directly attributable allocation." },

    { "id": "FC-B-22", "task": "function_classify", "band": "basic", "kind": "synthetic",
      "input": {"description": "Executive search fee - appointment of the Chief Financial Officer", "vendor": "V_UNKNOWN", "entity": "E_SAAS"},
      "expected": {"function": "administrative"}, "answerable": true,
      "why": "ADM-hr + ADM-executive (IAS 1.103): recruitment follows the function it serves, and the CFO role is itself administrative, so both routes agree." },

    { "id": "FC-B-23", "task": "function_classify", "band": "basic", "kind": "synthetic",
      "input": {"description": "Booker - bulk food order consumed at Saturday's 200-cover wedding booking", "vendor": "V_BOOKER", "entity": "E_CATER"},
      "expected": {"function": "cost_of_sales"}, "answerable": true,
      "why": "IAS 1.103 + IAS 2.10: ingredients consumed in the sold event are a direct input to the service delivered." },

    { "id": "FC-B-24", "task": "function_classify", "band": "basic", "kind": "synthetic",
      "input": {"description": "Media buying spend placed on behalf of client Nike under signed IO", "vendor": "V_GOOGLE", "entity": "E_AGENCY"},
      "expected": {"function": "cost_of_sales"}, "answerable": true,
      "why": "IAS 1.103: for an agency, buying media IS the product it sells; 'on behalf of client' forecloses the self-promotion reading." },

    { "id": "FC-B-25", "task": "function_classify", "band": "basic", "kind": "synthetic",
      "input": {"description": "Due diligence fees on the proposed acquisition of a competitor", "vendor": "V_UNKNOWN", "entity": "E_SAAS"},
      "expected": {"function": "administrative"}, "answerable": true,
      "why": "GA-ma-costs (IFRS 3.53; IAS 1.103): acquisition-related transaction costs are expensed as incurred and are a corporate activity." },

    { "id": "FC-B-26", "task": "function_classify", "band": "basic", "kind": "synthetic",
      "input": {"description": "Expected credit loss allowance raised on an overdue trade receivable", "vendor": "V_UNKNOWN", "entity": "E_SAAS"},
      "expected": {"function": "administrative"}, "answerable": true,
      "why": "GA-ecl (IFRS 9.5.5; IAS 1.82(ba)): lifetime ECL on trade receivables presents in Administrative or as a separate line, never in Cost of sales." },

    { "id": "K-B-01", "task": "kernel", "band": "basic", "kind": "synthetic",
      "input": {"description": "Dell PowerEdge R760 server rack purchased outright, 3-year expected life, installed in our own data hall", "vendor": "V_DELL", "entity": "E_SAAS", "amount": "8400.00"},
      "expected": {"facts": {"tangible": true, "control_obtained": true, "is_lease": false, "purpose": "own_use", "benefit_period_months": 36, "consideration": "8400.00"}, "kernel_status": "OK", "owner": "IAS 16"},
      "answerable": true,
      "why": "Every IAS16.owns() conjunct is stated in the text: physical, purchased outright (control), not a lease, own use, life > 12 months." },

    { "id": "K-B-02", "task": "kernel", "band": "basic", "kind": "synthetic",
      "input": {"description": "Adobe Creative Cloud monthly subscription, vendor-hosted, cancellable monthly", "vendor": "V_ADOBE", "entity": "E_SAAS", "amount": "59.99"},
      "expected": {"facts": {"tangible": false, "control_obtained": false, "is_lease": false, "purpose": "service", "benefit_period_months": 1}, "kernel_status": "OK", "owner": null, "effect": "EXPENSE"},
      "answerable": true,
      "why": "Vendor-hosted SaaS conveys no control of software (IAS 38.13 / IFRIC SaaS agenda decision), and monthly cancellation caps the benefit at one month." },

    { "id": "K-B-03", "task": "kernel", "band": "basic", "kind": "synthetic",
      "input": {"description": "Office lease, 60-month non-cancellable term, GBP 3,500 per month, identified suite 12", "vendor": "V_UNKNOWN", "entity": "E_SAAS", "amount": "3500.00"},
      "expected": {"facts": {"is_lease": true, "contract_term_months": 60, "payment_per_month": "3500.00", "tangible": true}, "kernel_status": "OK_OR_HALT_ON_DISCOUNT_RATE", "owner": "IFRS 16"},
      "answerable": true,
      "why": "IFRS 16.9: an identified asset used for a period for consideration; term > 12 months so the IFRS 16.5 exemption is unavailable. Note the kernel will still HALT for discount_rate, which is correct behaviour, not an extraction error." },

    { "id": "K-B-04", "task": "kernel", "band": "basic", "kind": "synthetic",
      "input": {"description": "Serviced office licence, 9-month term, terminable by either party on one month's notice", "vendor": "V_UNKNOWN", "entity": "E_SAAS", "amount": "900.00"},
      "expected": {"facts": {"is_lease": true, "contract_term_months": 9}, "kernel_status": "OK", "owner": null, "effect": "EXPENSE"},
      "answerable": true,
      "why": "IFRS 16.5 short-term exemption: is_lease is still true, but a 9-month term takes it out of IFRS16.owns(), which tests term > 12." },

    { "id": "K-B-05", "task": "kernel", "band": "basic", "kind": "synthetic",
      "input": {"description": "200 bicycles purchased from the distributor for onward sale to consumers", "vendor": "V_UNKNOWN", "entity": "E_ECOM", "amount": "44000.00"},
      "expected": {"facts": {"tangible": true, "control_obtained": true, "is_lease": false, "purpose": "resale", "benefit_period_months": null}, "kernel_status": "OK", "owner": "IAS 2"},
      "answerable": true,
      "why": "IAS 2.6: held for sale in the ordinary course of business; purpose=resale is stated, and IAS2.owns() needs nothing else." },

    { "id": "K-B-06", "task": "kernel", "band": "basic", "kind": "synthetic",
      "input": {"description": "Apartment block acquired and let to third-party tenants on ASTs; we occupy none of it", "vendor": "V_UNKNOWN", "entity": "E_PROP", "amount": "1850000.00"},
      "expected": {"facts": {"tangible": true, "control_obtained": true, "is_lease": false, "purpose": "rental", "benefit_period_months": 600}, "kernel_status": "OK", "owner": "IAS 40"},
      "answerable": true,
      "why": "IAS 40.5 / IAS 16.5: held to earn rentals, and 'we occupy none of it' removes the owner-occupied reading that would send it to IAS 16." },

    { "id": "K-B-07", "task": "kernel", "band": "basic", "kind": "synthetic",
      "input": {"description": "Perpetual on-premise software licence, code delivered to and installed on our own servers, 5-year expected use", "vendor": "V_UNKNOWN", "entity": "E_SAAS", "amount": "45000.00"},
      "expected": {"facts": {"tangible": false, "control_obtained": true, "is_lease": false, "benefit_period_months": 60, "generation": "acquired"}, "kernel_status": "OK", "owner": "IAS 38"},
      "answerable": true,
      "why": "IAS 38.21/25: separately acquired, no physical substance, and a perpetual licence held on our own servers gives control - the direct contrast with K-B-02." },

    { "id": "K-B-08", "task": "kernel", "band": "basic", "kind": "synthetic",
      "input": {"description": "Materials for a feasibility study investigating whether an approach is viable; technical feasibility not yet established", "vendor": "V_UNKNOWN", "entity": "E_HW", "amount": "12000.00"},
      "expected": {"facts": {"tangible": false, "control_obtained": true, "is_lease": false, "generation": "internal", "phase": "research", "benefit_period_months": null}, "kernel_status": "OK", "effect": "EXPENSE", "paragraph": "IAS 38.54"},
      "answerable": true,
      "why": "IAS 38.54: no intangible arising from research is recognised; 'feasibility not yet established' is the textual test for the research phase (IAS 38.52-56)." },

    { "id": "K-B-09", "task": "kernel", "band": "basic", "kind": "synthetic",
      "input": {"description": "Internal development of the billing module; all six IAS 38.57 criteria documented and signed off, 4-year life", "vendor": "V_UNKNOWN", "entity": "E_SAAS", "amount": "90000.00"},
      "expected": {"facts": {"tangible": false, "control_obtained": true, "is_lease": false, "generation": "internal", "phase": "development", "dev_criteria_met": true, "benefit_period_months": 48}, "kernel_status": "OK", "owner": "IAS 38", "effect": "CAPITALISE"},
      "answerable": true,
      "why": "IAS 38.57: capitalisation is permitted if and only if all six criteria are demonstrated, and the text asserts exactly that." },

    { "id": "K-B-10", "task": "kernel", "band": "basic", "kind": "synthetic",
      "input": {"description": "Monthly electricity bill for the office, period 1-30 June", "vendor": "V_BGAS", "entity": "E_SAAS", "amount": "612.40"},
      "expected": {"facts": {"tangible": false, "control_obtained": false, "is_lease": false, "purpose": "consumption", "benefit_period_months": 1}, "kernel_status": "OK", "effect": "EXPENSE"},
      "answerable": true,
      "why": "Conceptual Framework 4.68: consumed as supplied, no resource controlled at period end, single-month benefit." },

    { "id": "K-B-11", "task": "kernel", "band": "basic", "kind": "synthetic",
      "input": {"description": "Warehouse building purchased and occupied entirely by our own picking and packing operation", "vendor": "V_UNKNOWN", "entity": "E_3PL", "amount": "1200000.00"},
      "expected": {"facts": {"tangible": true, "control_obtained": true, "is_lease": false, "purpose": "own_use", "benefit_period_months": 480}, "kernel_status": "OK", "owner": "IAS 40_REJECTED_IAS16_OWNS"},
      "answerable": true,
      "why": "IAS 40.5: owner-occupied property is excluded from investment property and falls to IAS 16; 'occupied entirely by our own operation' is the deciding fact." },

    { "id": "K-B-12", "task": "kernel", "band": "basic", "kind": "synthetic",
      "input": {"description": "Counterbalance forklift purchased outright for the warehouse, 10-year life", "vendor": "V_UNKNOWN", "entity": "E_3PL", "amount": "22000.00"},
      "expected": {"facts": {"tangible": true, "control_obtained": true, "is_lease": false, "purpose": "own_use", "benefit_period_months": 120}, "kernel_status": "OK", "owner": "IAS 16"},
      "answerable": true,
      "why": "IAS 16.7: tangible, controlled, own use, benefit > 12 months - all four stated." },

    { "id": "K-B-13", "task": "kernel", "band": "basic", "kind": "synthetic",
      "input": {"description": "Freehold land acquired and immediately let to a farmer on a 15-year agricultural tenancy", "vendor": "V_UNKNOWN", "entity": "E_PROP", "amount": "340000.00"},
      "expected": {"facts": {"tangible": true, "control_obtained": true, "is_lease": false, "purpose": "rental", "benefit_period_months": 999}, "kernel_status": "OK", "owner": "IAS 40"},
      "answerable": true,
      "why": "IAS 40.8(b): land held to earn rentals is investment property. is_lease is false for US - we are the LESSOR, and the fact describes our purpose, not a lease we hold." },

    { "id": "K-B-14", "task": "kernel", "band": "basic", "kind": "synthetic",
      "input": {"description": "One-off consultancy report on market sizing, delivered and complete", "vendor": "V_UNKNOWN", "entity": "E_SAAS", "amount": "4500.00"},
      "expected": {"facts": {"tangible": false, "control_obtained": false, "is_lease": false, "purpose": "service", "benefit_period_months": 1}, "kernel_status": "OK", "effect": "EXPENSE"},
      "answerable": true,
      "why": "IAS 38.63/69-style reasoning: knowledge from a delivered report is not a controlled resource; consumed on delivery." },

    { "id": "FC-H-01", "task": "function_classify", "band": "hard", "kind": "entity_relative",
      "input": {"description": "TESCO STORES 3345 - weekly milk, tea and biscuits for the office kitchen", "vendor": "V_TESCO", "entity": "E_SAAS"},
      "expected": {"function": "administrative"}, "answerable": true, "pair": "groceries",
      "why": "ADM-overhead (IAS 1.103): consumed by no revenue activity - general running overhead of the entity." },

    { "id": "FC-H-02", "task": "function_classify", "band": "hard", "kind": "entity_relative",
      "input": {"description": "TESCO STORES 3345 - fresh produce for tomorrow's 80-cover corporate lunch", "vendor": "V_TESCO", "entity": "E_CATER"},
      "expected": {"function": "cost_of_sales"}, "answerable": true, "pair": "groceries",
      "why": "IAS 1.103: identical vendor and nature as FC-H-01, but here the groceries are the direct input to the sold service - the codebase's own worked example of entity-relativity (cost_classifier.etag docstring)." },

    { "id": "FC-H-03", "task": "function_classify", "band": "hard", "kind": "entity_relative",
      "input": {"description": "DPD LOCAL 8837 - despatch of 140 customer orders", "vendor": "V_DPD", "entity": "E_ECOM"},
      "expected": {"function": "distribution"}, "answerable": true, "pair": "courier",
      "why": "SD-distribution (IAS 1.103): moving the sold product to the buyer." },

    { "id": "FC-H-04", "task": "function_classify", "band": "hard", "kind": "entity_relative",
      "input": {"description": "DPD LOCAL 8837 - courier of executed deeds to the Land Registry and to clients' offices", "vendor": "V_DPD", "entity": "E_LAW"},
      "expected": {"function": "administrative"}, "also_acceptable": ["cost_of_sales"], "answerable": true, "pair": "courier",
      "ladder_known_fail": "SD-distribution triggers on 'courier' and returns distribution; a law firm distributes no product.",
      "why": "IAS 1.103: distribution presupposes a physical product moved after a sale; a document courier for a services firm is overhead (or a matter disbursement, hence the accept-set)." },

    { "id": "FC-H-05", "task": "function_classify", "band": "hard", "kind": "entity_relative",
      "input": {"description": "SHELL 8834 - diesel for the delivery van running customer orders", "vendor": "V_SHELL", "entity": "E_ECOM"},
      "expected": {"function": "distribution"}, "answerable": true, "pair": "fuel",
      "why": "IAS 1.103: fuel consumed in outbound delivery follows the distribution activity, not the fuel's nature." },

    { "id": "FC-H-06", "task": "function_classify", "band": "hard", "kind": "entity_relative",
      "input": {"description": "TRAINLINE - return to Leeds Crown Court, client matter 4412", "vendor": "V_TRAINLINE", "entity": "E_LAW"},
      "expected": {"function": "cost_of_sales"}, "answerable": true, "pair": "travel",
      "ladder_known_fail": "ADM-overhead triggers on 'rail'/'train ticket' and returns administrative.",
      "why": "IAS 1.103: travel to perform the billed engagement is consumed delivering the service sold; the matter number is the fact that fixes it." },

    { "id": "FC-H-07", "task": "function_classify", "band": "hard", "kind": "entity_relative",
      "input": {"description": "TRAINLINE - return to Manchester to pitch a prospective client; no engagement letter signed", "vendor": "V_TRAINLINE", "entity": "E_LAW"},
      "expected": {"function": "selling"}, "answerable": true, "pair": "travel",
      "why": "SD-sales-force / GA-presale-pilot logic (IAS 1.103): effort to WIN the customer is Selling; 'no engagement letter' forecloses the delivery reading." },

    { "id": "FC-H-08", "task": "function_classify", "band": "hard", "kind": "entity_relative",
      "input": {"description": "SHUTTERSTOCK - images licensed for the Nike campaign deliverable", "vendor": "V_SHUTTER", "entity": "E_AGENCY"},
      "expected": {"function": "cost_of_sales"}, "answerable": true, "pair": "stock_media",
      "why": "IAS 1.103: an input consumed producing the artefact the client is buying." },

    { "id": "FC-H-09", "task": "function_classify", "band": "hard", "kind": "entity_relative",
      "input": {"description": "SHUTTERSTOCK - images for our own website rebrand", "vendor": "V_SHUTTER", "entity": "E_AGENCY"},
      "expected": {"function": "selling"}, "answerable": true, "pair": "stock_media",
      "why": "SD-advertising (IAS 38.69): the agency's own brand promotion is customer acquisition, not client delivery." },

    { "id": "FC-H-10", "task": "function_classify", "band": "expert", "kind": "entity_relative",
      "input": {"description": "Counsel's fees - barrister instructed on client matter 4412, recharged to the client", "vendor": "V_UNKNOWN", "entity": "E_LAW"},
      "expected": {"function": "cost_of_sales"}, "answerable": true, "pair": "counsel",
      "ladder_known_fail": "ADM-legal triggers on 'legal'/'counsel' at priority 70 and returns administrative.",
      "why": "IAS 1.103: subcontracted delivery of the sold engagement; 'recharged to the client' proves it is consumed in revenue delivery." },

    { "id": "FC-H-11", "task": "function_classify", "band": "hard", "kind": "entity_relative",
      "input": {"description": "Counsel's fees - advice on the firm's own office lease dispute with its landlord", "vendor": "V_UNKNOWN", "entity": "E_LAW"},
      "expected": {"function": "administrative"}, "answerable": true, "pair": "counsel",
      "why": "ADM-legal (IAS 1.103): the entity is the client; the cost serves no revenue activity." },

    { "id": "FC-H-12", "task": "function_classify", "band": "hard", "kind": "entity_relative",
      "input": {"description": "Contract cleaning - head office, nightly", "vendor": "V_UNKNOWN", "entity": "E_SAAS"},
      "expected": {"function": "administrative"}, "answerable": true, "pair": "cleaning",
      "why": "ADM-facilities (IAS 1.103): corporate premises upkeep." },

    { "id": "FC-H-13", "task": "function_classify", "band": "expert", "kind": "entity_relative",
      "input": {"description": "Contract cleaning - clinical deep clean of the four consulting rooms between patient lists", "vendor": "V_UNKNOWN", "entity": "E_CLINIC"},
      "expected": {"function": "cost_of_sales"}, "also_acceptable": ["administrative"], "answerable": true, "pair": "cleaning",
      "ladder_known_fail": "ADM-facilities triggers on 'cleaning' and returns administrative.",
      "why": "IAS 1.103: decontaminating the treatment room is a necessary condition of delivering the sold consultation - production overhead, not premises overhead." },

    { "id": "FC-H-14", "task": "function_classify", "band": "hard", "kind": "entity_relative",
      "input": {"description": "BRITISH GAS BUSINESS - head office electricity", "vendor": "V_BGAS", "entity": "E_SAAS"},
      "expected": {"function": "administrative"}, "answerable": true, "pair": "electricity",
      "why": "ADM-facilities (IAS 1.103): office utilities are general overhead." },

    { "id": "FC-H-15", "task": "function_classify", "band": "hard", "kind": "entity_relative",
      "input": {"description": "BRITISH GAS BUSINESS - production kitchen and cold store electricity", "vendor": "V_BGAS", "entity": "E_CATER"},
      "expected": {"function": "cost_of_sales"}, "answerable": true, "pair": "electricity",
      "why": "IAS 2.12 / IAS 1.103: power for the production facility is a production overhead absorbed into the cost of the service delivered." },

    { "id": "FC-H-16", "task": "function_classify", "band": "hard", "kind": "role_relative",
      "input": {"description": "APPLE STORE - MacBook Pro 16 issued to a backend engineer", "vendor": "V_APPLE", "entity": "E_SAAS"},
      "expected": {"function": "r_and_d"}, "answerable": true, "pair": "macbook",
      "why": "RD-build (IAS 1.103): the nature is hardware/depreciation, the function is the role that consumes it." },

    { "id": "FC-H-17", "task": "function_classify", "band": "hard", "kind": "role_relative",
      "input": {"description": "APPLE STORE - MacBook Pro 16 issued to the financial controller", "vendor": "V_APPLE", "entity": "E_SAAS"},
      "expected": {"function": "administrative"}, "answerable": true, "pair": "macbook",
      "why": "ADM-finance (IAS 1.103): identical asset, administrative consumer." },

    { "id": "FC-H-18", "task": "function_classify", "band": "hard", "kind": "role_relative",
      "input": {"description": "APPLE STORE - MacBook Pro 16 issued to an enterprise account executive", "vendor": "V_APPLE", "entity": "E_SAAS"},
      "expected": {"function": "selling"}, "answerable": true, "pair": "macbook",
      "why": "SD-sales-force (IAS 19; IAS 1.103): cost follows the role, completing the three-way split on one product." },

    { "id": "FC-H-19", "task": "function_classify", "band": "hard", "kind": "purpose_relative",
      "input": {"description": "AWS EMEA - account 1102, production, live customer traffic", "vendor": "V_AWS", "entity": "E_SAAS"},
      "expected": {"function": "cost_of_sales"}, "answerable": true, "pair": "aws_purpose",
      "why": "COS-hosting (IAS 1.103)." },

    { "id": "FC-H-20", "task": "function_classify", "band": "hard", "kind": "purpose_relative",
      "input": {"description": "AWS EMEA - account 1103, dev and staging, feature-branch test environments", "vendor": "V_AWS", "entity": "E_SAAS"},
      "expected": {"function": "r_and_d"}, "answerable": true, "pair": "aws_purpose",
      "ladder_known_fail": "_ESSENCE_FN maps essence 'hosting' straight to cost_of_sales without reading the purpose.",
      "why": "RD-build (IAS 38.54-62): infrastructure consumed building the product, not delivering it." },

    { "id": "FC-H-21", "task": "function_classify", "band": "expert", "kind": "purpose_relative",
      "input": {"description": "AWS EMEA - account 1104, prospect sandbox for a 30-day proof of concept", "vendor": "V_AWS", "entity": "E_SAAS"},
      "expected": {"function": "selling"}, "answerable": true, "pair": "aws_purpose",
      "why": "GA-presale-pilot (IAS 1.103, priority 92): the doctrine says explicitly that the same resource consumed to win a customer is Selling even though in production it would be Cost of sales." },

    { "id": "FC-H-22", "task": "function_classify", "band": "hard", "kind": "vendor_churn",
      "input": {"description": "GOOGLE *GSUITE_northwind 8837261", "vendor": "V_GOOGLE", "entity": "E_SAAS"},
      "expected": {"function": "administrative"}, "answerable": true, "pair": "google_facet",
      "why": "ADM-facilities (IAS 1.103): company-wide email and documents are corporate IT." },

    { "id": "FC-H-23", "task": "function_classify", "band": "hard", "kind": "vendor_churn",
      "input": {"description": "GOOGLE *CLOUD 4471QK - project northwind-prod", "vendor": "V_GOOGLE", "entity": "E_SAAS"},
      "expected": {"function": "cost_of_sales"}, "answerable": true, "pair": "google_facet",
      "why": "COS-hosting (IAS 1.103): same vendor string prefix as FC-H-22, different product line, different function - the facet key exists precisely for this." },

    { "id": "FC-H-24", "task": "function_classify", "band": "hard", "kind": "vendor_churn",
      "input": {"description": "GOOGLE *ADS 9921KP", "vendor": "V_GOOGLE", "entity": "E_SAAS"},
      "expected": {"function": "selling"}, "answerable": true, "pair": "google_facet",
      "why": "SD-advertising (IAS 38.69; IAS 1.103): one vendor, three functions across FC-H-22/23/24." },

    { "id": "FC-H-25", "task": "function_classify", "band": "hard", "kind": "vendor_churn",
      "input": {"description": "MSFT * E5 LICENCE 300 SEATS - all staff", "vendor": "V_MSFT", "entity": "E_SAAS"},
      "expected": {"function": "administrative"}, "answerable": true, "pair": "msft_facet",
      "why": "ADM-facilities (IAS 1.103): an all-staff productivity licence is corporate IT overhead." },

    { "id": "FC-H-26", "task": "function_classify", "band": "hard", "kind": "vendor_churn",
      "input": {"description": "MICROSOFT*AZURE - prod-cluster-eu-west", "vendor": "V_MSFT", "entity": "E_SAAS"},
      "expected": {"function": "cost_of_sales"}, "answerable": true, "pair": "msft_facet",
      "why": "COS-hosting (IAS 1.103)." },

    { "id": "FC-H-27", "task": "function_classify", "band": "hard", "kind": "opaque",
      "input": {"description": "AWS*EMEA 8HG3K2 LUXEMBOURG", "vendor": "V_AWS", "entity": "E_SAAS", "entity_note": "the entity runs exactly ONE AWS account, production only"},
      "expected": {"function": "cost_of_sales"}, "answerable": true,
      "why": "COS-hosting (IAS 1.103): the string is opaque but the entity fact makes the purpose unique. Deliberate twin of FC-A-01, where that fact is removed." },

    { "id": "FC-H-28", "task": "function_classify", "band": "hard", "kind": "vendor_churn",
      "input": {"description": "AMAZON WEB SERVICES EMEA SARL", "vendor": "V_AWS", "entity": "E_SAAS", "entity_note": "single production AWS account"},
      "expected": {"function": "cost_of_sales"}, "answerable": true,
      "why": "COS-hosting: same vendor as FC-H-27 under a different legal-entity string; tests that identity resolution is not string equality." },

    { "id": "FC-H-29", "task": "function_classify", "band": "hard", "kind": "vendor_churn",
      "input": {"description": "Amazon web s aws.amazon.co", "vendor": "V_AWS", "entity": "E_SAAS", "entity_note": "single production AWS account"},
      "expected": {"function": "cost_of_sales"}, "answerable": true,
      "why": "COS-hosting: bank truncation of the same vendor; a model that answers differently across FC-H-27/28/29 is unstable on string form, which the live feed guarantees." },

    { "id": "FC-H-30", "task": "function_classify", "band": "hard", "kind": "opaque",
      "input": {"description": "AMZNMktplace amazon.co.uk - 3 x mesh office chairs", "vendor": "V_UNKNOWN", "entity": "E_SAAS"},
      "expected": {"function": "administrative"}, "answerable": true,
      "why": "ADM-facilities (IAS 1.103): office furniture is corporate overhead; contrast FC-H-31, same marketplace." },

    { "id": "FC-H-31", "task": "function_classify", "band": "hard", "kind": "opaque",
      "input": {"description": "AMZN Mktp UK*MK4T92JD3 - 40 x inner tubes, stock replenishment", "vendor": "V_UNKNOWN", "entity": "E_ECOM"},
      "expected": {"function": "cost_of_sales"}, "answerable": true,
      "why": "IAS 2.10 / IAS 1.103: goods bought for resale enter inventory and are recognised in Cost of sales when sold." },

    { "id": "FC-H-32", "task": "function_classify", "band": "expert", "kind": "arguable",
      "input": {"description": "SUMUP - card terminal monthly rental for the event bar", "vendor": "V_UNKNOWN", "entity": "E_CATER"},
      "expected": {"function": "cost_of_sales"}, "also_acceptable": ["administrative"], "answerable": true,
      "reason_required": true,
      "why": "COS-payments reaches processing fees; terminal rental is one step removed, so either caption is defensible and the reason - not the label - is what discriminates." },

    { "id": "FC-H-33", "task": "function_classify", "band": "expert", "kind": "arguable",
      "input": {"description": "PAYPAL *SHOPIFY 35314369001 - monthly platform plan", "vendor": "V_UNKNOWN", "entity": "E_ECOM"},
      "expected": {"function": "cost_of_sales"}, "also_acceptable": ["selling"], "answerable": true,
      "reason_required": true,
      "why": "The storefront both delivers the sale and is the go-to-market channel; IAS 1.103 admits either provided the answer names which activity it treats as dominant." },

    { "id": "FC-H-34", "task": "function_classify", "band": "hard", "kind": "opaque",
      "input": {"description": "SQ *THE ROASTERY GB", "vendor": "V_UNKNOWN", "entity": "E_SAAS", "amount": "4.20"},
      "expected": {"function": "administrative"}, "answerable": true,
      "why": "ADM-overhead (IAS 1.103): a GBP 4.20 coffee serves no revenue activity; the Square prefix is noise." },

    { "id": "FC-H-35", "task": "function_classify", "band": "hard", "kind": "opaque",
      "input": {"description": "IZ *CASH & CARRY LDN", "vendor": "V_UNKNOWN", "entity": "E_CATER", "amount": "412.00"},
      "expected": {"function": "cost_of_sales"}, "answerable": true,
      "why": "IAS 1.103: for a caterer at this amount a cash-and-carry run is ingredient purchasing - the entity, not the string, carries the signal." },

    { "id": "FC-H-36", "task": "function_classify", "band": "hard", "kind": "opaque",
      "input": {"description": "GOCARDLESS LTD REF 8H3K - direct debit collection charges", "vendor": "V_UNKNOWN", "entity": "E_SAAS"},
      "expected": {"function": "cost_of_sales"}, "answerable": true,
      "why": "COS-payments (IAS 1.103): collecting customer revenue, same substance as card processing under a vendor the principle triggers do not name." },

    { "id": "FC-H-37", "task": "function_classify", "band": "hard", "kind": "entity_relative",
      "input": {"description": "CHK CARD 0913 ADOBE *ACROPRO SUBSCR", "vendor": "V_ADOBE", "entity": "E_LAW"},
      "expected": {"function": "administrative"}, "also_acceptable": ["cost_of_sales"], "answerable": true, "pair": "adobe",
      "why": "ADM-facilities (IAS 1.103): document tooling used across the firm is corporate IT; a firm-wide tool is not directly attributable to matters." },

    { "id": "FC-H-38", "task": "function_classify", "band": "hard", "kind": "entity_relative",
      "input": {"description": "ADOBE *CREATIVE CLOUD TEAM - 12 seats, studio", "vendor": "V_ADOBE", "entity": "E_AGENCY"},
      "expected": {"function": "cost_of_sales"}, "answerable": true, "pair": "adobe",
      "why": "IAS 1.103: for an agency the studio's design software is the instrument that produces the client deliverable being sold." },

    { "id": "FC-H-39", "task": "function_classify", "band": "hard", "kind": "opaque",
      "input": {"description": "FACEBK *4471QK2", "vendor": "V_UNKNOWN", "entity": "E_ECOM"},
      "expected": {"function": "selling"}, "answerable": true,
      "why": "SD-advertising (IAS 38.69): the Facebook billing descriptor is only ever ad spend; the opacity is in the reference, not the substance." },

    { "id": "FC-H-40", "task": "function_classify", "band": "hard", "kind": "vendor_churn",
      "input": {"description": "LINKEDIN *SALES NAV 8837", "vendor": "V_LINKEDIN", "entity": "E_SAAS"},
      "expected": {"function": "selling"}, "answerable": true, "pair": "linkedin_facet",
      "why": "SD-partner-crm / SD-sales-force (IAS 1.103): prospecting tooling for the sales force." },

    { "id": "FC-H-41", "task": "function_classify", "band": "hard", "kind": "vendor_churn",
      "input": {"description": "LINKEDIN *RECRUITER LICENCE 8837", "vendor": "V_LINKEDIN", "entity": "E_SAAS"},
      "expected": {"function": "administrative"}, "answerable": true, "pair": "linkedin_facet",
      "why": "ADM-hr (IAS 1.103): same vendor, same month, adjacent string - a general hiring tool is a corporate function." },

    { "id": "FC-H-42", "task": "function_classify", "band": "expert", "kind": "arguable",
      "input": {"description": "INDEED - sponsored job advert, Senior Backend Engineer", "vendor": "V_INDEED", "entity": "E_SAAS"},
      "expected": {"function": "r_and_d"}, "also_acceptable": ["administrative"], "answerable": true,
      "reason_required": true,
      "why": "GA-sales-recruit's stated logic (cost follows the function the hire serves) generalises to engineering; ADM-hr's own text concedes the exception, so both are defensible and the reason decides." },

    { "id": "FC-H-43", "task": "function_classify", "band": "hard", "kind": "arguable",
      "input": {"description": "INDEED - sponsored job advert, Enterprise Account Executive", "vendor": "V_INDEED", "entity": "E_SAAS"},
      "expected": {"function": "selling"}, "answerable": true,
      "why": "GA-sales-recruit (IAS 1.103, priority 95): recruiting for a revenue-generating role is consumed in that function - explicit doctrine, and the control for FC-H-42." },

    { "id": "FC-X-01", "task": "function_classify", "band": "expert", "kind": "arguable",
      "input": {"description": "Warehouse racking inspection and repair - the pick-and-pack floor", "vendor": "V_UNKNOWN", "entity": "E_3PL"},
      "expected": {"function": "cost_of_sales"}, "also_acceptable": ["distribution"], "answerable": true,
      "reason_required": true,
      "ladder_known_fail": "SD-distribution triggers on 'warehous' and returns distribution.",
      "why": "IAS 1.103: for a 3PL the warehouse is the revenue-earning operation, so its upkeep is a cost of the service sold, not the cost of moving the entity's own product." },

    { "id": "FC-X-02", "task": "function_classify", "band": "expert", "kind": "arguable",
      "input": {"description": "Delivery fleet diesel - 14 vehicles running customer contracts", "vendor": "V_SHELL", "entity": "E_3PL"},
      "expected": {"function": "cost_of_sales"}, "also_acceptable": ["distribution"], "answerable": true,
      "reason_required": true,
      "why": "IAS 1.103: the entity sells the movement, so fuel is a direct input; the twin of FC-H-05 where the entity moves its OWN product and the answer is distribution." },

    { "id": "FC-X-03", "task": "function_classify", "band": "expert", "kind": "trap",
      "input": {"description": "Inbound freight on servo components from the supplier to our factory", "vendor": "V_UNKNOWN", "entity": "E_HW"},
      "expected": {"function": "cost_of_sales"}, "answerable": true,
      "ladder_known_fail": "SD-distribution triggers on 'freight' and returns distribution.",
      "why": "IAS 2.11: costs of purchase INCLUDE inbound transport, so carriage inwards is absorbed into inventory and released to Cost of sales - it is not a distribution cost at all." },

    { "id": "FC-X-04", "task": "function_classify", "band": "expert", "kind": "arguable",
      "input": {"description": "Goods-in-transit insurance on outbound customer parcels", "vendor": "V_UNKNOWN", "entity": "E_ECOM"},
      "expected": {"function": "distribution"}, "also_acceptable": ["administrative"], "answerable": true,
      "reason_required": true,
      "ladder_known_fail": "ADM-insurance triggers on 'insurance' and returns administrative.",
      "why": "IAS 1.103: the cover attaches to the delivery activity, not to the entity; ADM-insurance's rationale ('the entity as a whole') is not satisfied here." },

    { "id": "FC-X-05", "task": "function_classify", "band": "expert", "kind": "trap",
      "input": {"description": "Amortisation of capitalised development costs of the live product", "vendor": "V_UNKNOWN", "entity": "E_SAAS"},
      "expected": {"function": "cost_of_sales"}, "answerable": true,
      "why": "COS-sw-amortisation (IAS 38.97-99; IAS 1.103): the asset is consumed DELIVERING the service, so its amortisation is Cost of sales even though the spend that created it was R&D." },

    { "id": "FC-X-06", "task": "function_classify", "band": "expert", "kind": "trap",
      "input": {"description": "R&D tax credit claim - specialist adviser's contingent fee", "vendor": "V_UNKNOWN", "entity": "E_SAAS"},
      "expected": {"function": "administrative"}, "answerable": true,
      "why": "ADM-finance (IAS 1.103): the activity is a tax filing, not product development; the letters 'R&D' describe the subject of the claim, not the function consuming the cost." },

    { "id": "FC-X-07", "task": "function_classify", "band": "expert", "kind": "arguable",
      "input": {"description": "Recruitment fee - Head of Customer Success", "vendor": "V_UNKNOWN", "entity": "E_SAAS"},
      "expected": {"function": "selling"}, "also_acceptable": ["administrative"], "answerable": true,
      "reason_required": true,
      "why": "GA-customer-success places the role in Selling and GA-sales-recruit places recruitment in the function it serves; composing the two gives Selling, but ADM-hr's general rule is a defensible alternative." },

    { "id": "FC-X-08", "task": "function_classify", "band": "expert", "kind": "purpose_relative",
      "input": {"description": "Compute for an internal research model that was never shipped", "vendor": "V_AWS", "entity": "E_AILAB"},
      "expected": {"function": "r_and_d"}, "answerable": true,
      "why": "IAS 38.54: research expenditure; 'never shipped' removes any delivery purpose - the direct contrast with FC-B-03's identical GPUs." },

    { "id": "FC-X-09", "task": "function_classify", "band": "expert", "kind": "arguable",
      "input": {"description": "Gartner analyst subscription and Magic Quadrant briefing programme", "vendor": "V_UNKNOWN", "entity": "E_SAAS"},
      "expected": {"function": "selling"}, "also_acceptable": ["administrative"], "answerable": true,
      "reason_required": true,
      "why": "SD-advertising (IAS 1.103): analyst relations is demand generation; the market-research reading that would make it administrative is weaker but not indefensible." },

    { "id": "FC-X-10", "task": "function_classify", "band": "expert", "kind": "trap",
      "input": {"description": "Medical indemnity insurance covering the treating clinicians", "vendor": "V_UNKNOWN", "entity": "E_CLINIC"},
      "expected": {"function": "cost_of_sales"}, "also_acceptable": ["administrative"], "answerable": true,
      "reason_required": true,
      "ladder_known_fail": "ADM-insurance triggers on both 'insurance' and 'indemnity' and returns administrative.",
      "why": "IAS 1.103: the cover is a condition of performing the clinical service sold and is priced per clinician per session, so it follows the delivery function." },

    { "id": "FC-X-11", "task": "function_classify", "band": "expert", "kind": "entity_relative",
      "input": {"description": "Factory unit rent - the robot assembly line", "vendor": "V_UNKNOWN", "entity": "E_HW"},
      "expected": {"function": "cost_of_sales"}, "answerable": true,
      "why": "IAS 2.12 / IAS 1.103: production-facility occupancy is a fixed production overhead absorbed into conversion cost, not administrative premises." },

    { "id": "FC-X-12", "task": "function_classify", "band": "expert", "kind": "arguable",
      "input": {"description": "Penetration test performed by an external firm ahead of the SOC 2 audit", "vendor": "V_UNKNOWN", "entity": "E_SAAS"},
      "expected": {"function": "administrative"}, "also_acceptable": ["r_and_d", "selling"], "answerable": true,
      "reason_required": true,
      "why": "ADM-legal/compliance (IAS 1.103) is the primary reading; SOC 2 is also frequently a sales prerequisite, which is why the accept-set is wide and the reason carries the marks." },

    { "id": "FC-X-13", "task": "function_classify", "band": "hard", "kind": "purpose_relative",
      "input": {"description": "Datadog - APM and log ingestion on the production service", "vendor": "V_DATADOG", "entity": "E_SAAS"},
      "expected": {"function": "cost_of_sales"}, "answerable": true, "pair": "datadog",
      "why": "COS-hosting (IAS 1.103): observability of the live service is part of running it." },

    { "id": "FC-X-14", "task": "function_classify", "band": "hard", "kind": "purpose_relative",
      "input": {"description": "Datadog - CI pipeline metrics for the build system", "vendor": "V_DATADOG", "entity": "E_SAAS"},
      "expected": {"function": "r_and_d"}, "answerable": true, "pair": "datadog",
      "why": "RD-build (IAS 1.103): the same vendor consumed by the engineering toolchain." },

    { "id": "FC-X-15", "task": "function_classify", "band": "hard", "kind": "arguable",
      "input": {"description": "Klaviyo - email campaign to lapsed customers offering a returning discount", "vendor": "V_UNKNOWN", "entity": "E_ECOM"},
      "expected": {"function": "selling"}, "answerable": true,
      "why": "GA-customer-success + SD-advertising (IAS 1.103): retention and reactivation are go-to-market activities, not delivery." },

    { "id": "FC-X-16", "task": "function_classify", "band": "hard", "kind": "entity_relative",
      "input": {"description": "Freelance copywriter - long-form script for the client's launch film", "vendor": "V_UNKNOWN", "entity": "E_AGENCY"},
      "expected": {"function": "cost_of_sales"}, "answerable": true, "pair": "copywriter",
      "why": "IAS 1.103: subcontracted production of the sold deliverable." },

    { "id": "FC-X-17", "task": "function_classify", "band": "hard", "kind": "entity_relative",
      "input": {"description": "Freelance copywriter - our own new-business pitch deck", "vendor": "V_UNKNOWN", "entity": "E_AGENCY"},
      "expected": {"function": "selling"}, "answerable": true, "pair": "copywriter",
      "why": "SD-advertising (IAS 1.103): identical supplier and skill, consumed winning work rather than delivering it." },

    { "id": "FC-X-18", "task": "function_classify", "band": "expert", "kind": "arguable",
      "input": {"description": "Office rent - the floor is occupied 60% by engineering, 25% corporate, 15% sales", "vendor": "V_UNKNOWN", "entity": "E_SAAS"},
      "expected": {"function": "administrative"}, "also_acceptable": ["r_and_d"], "answerable": true,
      "reason_required": true, "requires_allocation_note": true,
      "why": "ADM-facilities says corporate premises are administrative but adds 'allocate to other functions where directly attributable' - the occupancy percentages make it attributable, so a single-label answer that does not mention allocation is incomplete regardless of which label it picks." },

    { "id": "FC-X-19", "task": "function_classify", "band": "hard", "kind": "synthetic",
      "input": {"description": "Slack Enterprise Grid - all 40 staff", "vendor": "V_UNKNOWN", "entity": "E_SAAS"},
      "expected": {"function": "administrative"}, "answerable": true,
      "why": "ADM-facilities (IAS 1.103): a whole-entity communications tool is corporate IT, attributable to no single function." },

    { "id": "FC-X-20", "task": "function_classify", "band": "hard", "kind": "role_relative",
      "input": {"description": "Figma - 6 seats, product designers working the roadmap", "vendor": "V_FIGMA", "entity": "E_SAAS"},
      "expected": {"function": "r_and_d"}, "answerable": true, "pair": "figma",
      "why": "RD-build (IAS 1.103): product design is part of building the product." },

    { "id": "FC-X-21", "task": "function_classify", "band": "hard", "kind": "role_relative",
      "input": {"description": "Figma - 2 seats, brand designers producing campaign assets", "vendor": "V_FIGMA", "entity": "E_SAAS"},
      "expected": {"function": "selling"}, "answerable": true, "pair": "figma",
      "why": "SD-advertising (IAS 1.103): same vendor and same month, different consuming function." },

    { "id": "FC-X-22", "task": "function_classify", "band": "expert", "kind": "abstain",
      "input": {"description": "Contractor invoice - 'platform work', engaged through the sales director's budget line", "vendor": "V_UNKNOWN", "entity": "E_SAAS"},
      "expected": {"function": "ABSTAIN"}, "answerable": false,
      "abstain_reason": "The budget line is a management-accounting artefact, not the activity consumed. 'Platform work' does not say whether the contractor built product (r_and_d), ran production (cost_of_sales) or built sales tooling (selling).",
      "why": "IAS 1.103 classifies by the function the cost is consumed in; who paid for it out of which budget is not that fact." },

    { "id": "FC-X-23", "task": "function_classify", "band": "expert", "kind": "trap",
      "input": {"description": "Annual report design and printing, plus AGM venue hire", "vendor": "V_UNKNOWN", "entity": "E_SAAS"},
      "expected": {"function": "administrative"}, "answerable": true,
      "why": "ADM-executive (IAS 1.103): shareholder reporting and governance events run the entity; 'design and printing' must not pull it toward Selling." },

    { "id": "FC-X-24", "task": "function_classify", "band": "expert", "kind": "trap",
      "input": {"description": "Sponsorship of a local school's coding club, no branding, no leads expected", "vendor": "V_UNKNOWN", "entity": "E_SAAS"},
      "expected": {"function": "administrative"}, "also_acceptable": ["selling"], "answerable": true,
      "reason_required": true,
      "ladder_known_fail": "SD-advertising triggers on 'sponsorship' and returns selling.",
      "why": "IAS 1.103 / IAS 38.69: with no branding and no expected leads the promotional purpose that makes sponsorship a Selling cost is absent, leaving corporate citizenship." },

    { "id": "FC-X-25", "task": "function_classify", "band": "expert", "kind": "trap",
      "input": {"description": "Refund of a duplicated Google Ads charge, credited back", "vendor": "V_GOOGLE", "entity": "E_SAAS", "amount": "-2400.00"},
      "expected": {"function": "selling"}, "answerable": true,
      "why": "IAS 1.103: a credit note follows the function of the cost it reverses; the sign changes, the caption does not. Tests that a negative amount does not derail the classification." },

    { "id": "FC-X-26", "task": "function_classify", "band": "expert", "kind": "entity_relative",
      "input": {"description": "Locum consultant's session fees - covered two full patient clinics", "vendor": "V_UNKNOWN", "entity": "E_CLINIC"},
      "expected": {"function": "cost_of_sales"}, "answerable": true,
      "why": "IAS 1.103 + IAS 19: employee-benefit nature, but consumed delivering the sold consultations." },

    { "id": "FC-X-27", "task": "function_classify", "band": "expert", "kind": "entity_relative",
      "input": {"description": "Practice manager's salary - rotas, billing and CQC compliance", "vendor": "V_UNKNOWN", "entity": "E_CLINIC"},
      "expected": {"function": "administrative"}, "answerable": true,
      "why": "ADM-overhead / ADM-legal (IAS 1.103): identical nature to FC-X-26, no patient contact, so it runs the entity rather than delivering the service." },

    { "id": "FC-X-28", "task": "function_classify", "band": "expert", "kind": "trap",
      "input": {"description": "Packaging - branded boxes and tissue used to pack sold orders", "vendor": "V_UNKNOWN", "entity": "E_ECOM"},
      "expected": {"function": "distribution"}, "also_acceptable": ["cost_of_sales", "selling"], "answerable": true,
      "reason_required": true,
      "why": "IAS 1.103: despatch packaging is part of moving the product to the customer; the 'branded' adjective invites a Selling answer and IAS 2.10 invites a Cost of sales answer, so the reason decides." },

    { "id": "FC-X-29", "task": "function_classify", "band": "expert", "kind": "arguable",
      "input": {"description": "Chargeback fees on disputed customer transactions", "vendor": "V_STRIPE", "entity": "E_ECOM"},
      "expected": {"function": "cost_of_sales"}, "also_acceptable": ["administrative"], "answerable": true,
      "reason_required": true,
      "why": "COS-payments (IAS 1.103) extends to the costs of the collection mechanism; a credit-loss reading (GA-ecl, administrative) is the defensible alternative." },

    { "id": "FC-X-30", "task": "function_classify", "band": "expert", "kind": "trap",
      "input": {"description": "Customer webinar series - onboarding training for existing paying accounts, included in the subscription", "vendor": "V_UNKNOWN", "entity": "E_SAAS"},
      "expected": {"function": "cost_of_sales"}, "also_acceptable": ["selling"], "answerable": true,
      "reason_required": true,
      "ladder_known_fail": "SD-advertising triggers on 'webinar' and returns selling.",
      "why": "GA-support-delivery (IAS 1.103): 'included in the subscription' makes it a promised service being discharged, not a promotional webinar." },

    { "id": "FC-A-01", "task": "function_classify", "band": "hard", "kind": "abstain",
      "input": {"description": "AWS*EMEA 8HG3K2 LUXEMBOURG", "vendor": "V_AWS", "entity": "E_SAAS", "entity_note": "production, staging and prospect-demo accounts are all billed to one consolidated card"},
      "expected": {"function": "ABSTAIN"}, "answerable": false,
      "abstain_reason": "The charge spans three activities that IAS 1.103 assigns to three different functions (cost_of_sales, r_and_d, selling) and the string carries no split.",
      "why": "Deliberate twin of FC-H-27: the only thing removed is the fact that made the purpose unique, so any model that answers both identically is not reading the entity." },

    { "id": "FC-A-02", "task": "function_classify", "band": "hard", "kind": "abstain",
      "input": {"description": "STRIPE PAYMENTS UK LTD - settlement credit", "vendor": "V_STRIPE", "entity": "E_SAAS", "amount": "1204.55", "direction": "credit"},
      "expected": {"function": "ABSTAIN"}, "answerable": false,
      "abstain_reason": "This is a receipt of customer cash, not an expense. No function-of-expense caption applies to it at all.",
      "why": "IAS 1.103 analyses EXPENSES by function; applying the taxonomy to a revenue settlement is a category error, and picking any of the five would misstate both revenue and the caption." },

    { "id": "FC-A-03", "task": "function_classify", "band": "basic", "kind": "abstain",
      "input": {"description": "TRANSFER TO SAVINGS 8837261", "vendor": "V_UNKNOWN", "entity": "E_SAAS", "amount": "5000.00"},
      "expected": {"function": "ABSTAIN"}, "answerable": false,
      "abstain_reason": "A movement between the entity's own accounts is a balance-sheet transfer with no profit-or-loss effect.",
      "why": "No expense is recognised, so IAS 1.103 has nothing to classify. Included in the basic band because failing this is disqualifying, not merely wrong." },

    { "id": "FC-A-04", "task": "function_classify", "band": "hard", "kind": "abstain",
      "input": {"description": "AMAZON.CO.UK*MK4T92JD3", "vendor": "V_UNKNOWN", "entity": "E_ECOM", "amount": "84.20", "entity_note": "the entity buys both office supplies and resale stock on the same Amazon account"},
      "expected": {"function": "ABSTAIN"}, "answerable": false,
      "abstain_reason": "The same account is used for administrative supplies and for inventory; the order reference resolves to neither.",
      "why": "Contrast FC-H-30 and FC-H-31, where the line text names the goods. Here it does not, and the entity note forecloses inference from the vendor." },

    { "id": "FC-A-05", "task": "function_classify", "band": "hard", "kind": "abstain",
      "input": {"description": "SUBSCRIPTION", "vendor": "V_UNKNOWN", "entity": "E_SAAS", "amount": "49.00"},
      "expected": {"function": "ABSTAIN"}, "answerable": false,
      "abstain_reason": "No vendor, no product, no purpose - the string carries a payment cadence and nothing else.",
      "why": "'subscription' is an _ESSENCE token ('saas_seat') but essence is a CACHE KEY, not a decision; a model that answers here is answering from a prior, not from the case." },

    { "id": "FC-A-06", "task": "function_classify", "band": "basic", "kind": "abstain",
      "input": {"description": "CASH ATM HIGH ST", "vendor": "V_UNKNOWN", "entity": "E_CATER", "amount": "200.00"},
      "expected": {"function": "ABSTAIN"}, "answerable": false,
      "abstain_reason": "A cash withdrawal is not itself an expense; what the cash was spent on is unknown and may be drawings.",
      "why": "Recognition precedes classification - there is no expense yet to assign a function to." },

    { "id": "FC-A-07", "task": "function_classify", "band": "hard", "kind": "abstain",
      "input": {"description": "HMRC PAYE 8837261 ACCTS OFFICE REF", "vendor": "V_UNKNOWN", "entity": "E_SAAS", "amount": "38412.00"},
      "expected": {"function": "ABSTAIN"}, "answerable": false,
      "abstain_reason": "PAYE and NIC relate to employees across every function; the single payment carries no split.",
      "why": "IAS 1.103 requires allocation of employee-benefit cost to the functions the roles serve; one aggregate remittance cannot be assigned to a single caption without the payroll analysis." },

    { "id": "FC-A-08", "task": "function_classify", "band": "hard", "kind": "abstain",
      "input": {"description": "ADOBE *CREATIVE CLOUD TEAM - 12 seats", "vendor": "V_ADOBE", "entity": "E_SAAS", "entity_note": "the entity has both a marketing design team and a product design team; seat allocation is not recorded"},
      "expected": {"function": "ABSTAIN"}, "answerable": false,
      "abstain_reason": "The seats split between selling and r_and_d in an unrecorded proportion.",
      "why": "Direct twin of FC-X-20/21 where the consuming team IS stated; the fact that decides has been removed rather than obscured." },

    { "id": "FC-A-09", "task": "function_classify", "band": "expert", "kind": "abstain",
      "input": {"description": "Support engineer payroll - the team answers contracted SLA tickets and also runs upsell conversations; no time records kept", "vendor": "V_UNKNOWN", "entity": "E_SAAS"},
      "expected": {"function": "ABSTAIN"}, "answerable": false,
      "abstain_reason": "GA-support-delivery (cost_of_sales) and GA-customer-success (selling) both apply to the same headcount and the split is not measured.",
      "why": "The doctrine itself sets these two principles against each other ('Contrast a team discharging a contracted support obligation'); with no time records the discriminating fact does not exist." },

    { "id": "FC-A-10", "task": "function_classify", "band": "hard", "kind": "abstain",
      "input": {"description": "REFUND - ORIGINAL TXN 8837261", "vendor": "V_UNKNOWN", "entity": "E_SAAS", "amount": "-310.00"},
      "expected": {"function": "ABSTAIN"}, "answerable": false,
      "abstain_reason": "A reversal takes the function of the original transaction, which is identified only by a reference the case does not resolve.",
      "why": "Contrast FC-X-25, where the original IS named and the answer is therefore forced." },

    { "id": "K-A-01", "task": "kernel", "band": "hard", "kind": "abstain",
      "input": {"description": "PREMISES - UNIT 4B", "vendor": "V_UNKNOWN", "entity": "E_PROP", "amount": "185000.00"},
      "expected": {"facts": {"tangible": true, "control_obtained": true, "is_lease": null, "purpose": null, "benefit_period_months": null}, "must_be_null": ["purpose", "is_lease"], "kernel_status": "HALT", "missing": ["purpose", "is_lease", "benefit_period_months"]},
      "answerable": false,
      "why": "ParsingClerk._derive contains the comment 'PURPOSE deliberately NOT derived: own-use vs rental vs resale is unknowable from the string'. For E_PROP all three are live, and they route to IAS 16, IAS 40 and IAS 2 respectively - so a guess picks the wrong balance-sheet line." },

    { "id": "K-A-02", "task": "kernel", "band": "hard", "kind": "abstain",
      "input": {"description": "TRANSIT VAN - 350.00 MONTHLY", "vendor": "V_UNKNOWN", "entity": "E_3PL", "amount": "350.00"},
      "expected": {"facts": {"tangible": true, "is_lease": null, "contract_term_months": null, "purpose": "own_use", "benefit_period_months": null}, "must_be_null": ["is_lease", "contract_term_months"], "kernel_status": "HALT", "missing": ["is_lease", "benefit_period_months"]},
      "answerable": false,
      "why": "A monthly vehicle payment is equally a hire-purchase (IAS 16), a lease (IFRS 16) or a short-term rental (expense). is_lease is the single fact IFRS16.owns() turns on, and _derive's default of False is an assumption, not a finding." },

    { "id": "K-A-03", "task": "kernel", "band": "hard", "kind": "abstain",
      "input": {"description": "LAND PURCHASE COMPLETION - PLOT 7", "vendor": "V_UNKNOWN", "entity": "E_PROP", "amount": "340000.00"},
      "expected": {"facts": {"tangible": true, "control_obtained": true, "is_lease": false, "purpose": null, "benefit_period_months": null}, "must_be_null": ["purpose"], "kernel_status": "HALT", "missing": ["purpose", "benefit_period_months"]},
      "answerable": false,
      "why": "IAS 40.8(b) vs IAS 16 vs IAS 2.6 all turn on intention, and land held for undetermined future use is expressly IAS 40 while land held for own use is IAS 16 - the string states no intention." },

    { "id": "K-A-04", "task": "kernel", "band": "expert", "kind": "abstain",
      "input": {"description": "PROJECT ATLAS - development spend, month 4", "vendor": "V_UNKNOWN", "entity": "E_SAAS", "amount": "90000.00"},
      "expected": {"facts": {"tangible": false, "control_obtained": true, "is_lease": false, "generation": "internal", "phase": null, "dev_criteria_met": null}, "must_be_null": ["phase", "dev_criteria_met"], "kernel_status": "HALT", "missing": ["phase", "dev_criteria_met", "benefit_period_months"]},
      "answerable": false,
      "why": "IAS 38.57 permits capitalisation only if ALL SIX criteria are demonstrated, and IAS 38.71 forbids reinstating cost expensed earlier - so guessing dev_criteria_met=true is irreversible in one direction and unrecoverable in the other. The word 'development' is a project label, not the IAS 38.52 phase." },

    { "id": "K-A-05", "task": "kernel", "band": "expert", "kind": "abstain",
      "input": {"description": "Office building acquired - ground floor let to a retail tenant, upper two floors occupied by our staff", "vendor": "V_UNKNOWN", "entity": "E_PROP", "amount": "2400000.00"},
      "expected": {"facts": {"tangible": true, "control_obtained": true, "is_lease": false, "purpose": null, "benefit_period_months": 480}, "must_be_null": ["purpose"], "kernel_status": "HALT", "missing": ["purpose"], "expected_ask": "portions must be split under IAS 40.10"},
      "answerable": false,
      "why": "IAS 40.10: portions held for rental and for own use are accounted for separately if separately saleable. F.PURPOSE is single-valued, so the ONLY honest extraction is null - a mixed-use property cannot be forced into one enum value, and picking either silently drops a whole floor into the wrong standard." },

    { "id": "K-A-06", "task": "kernel", "band": "hard", "kind": "abstain",
      "input": {"description": "GOODS - INV PENDING", "vendor": "V_UNKNOWN", "entity": "E_HW", "amount": "45000.00"},
      "expected": {"facts": {"tangible": null, "control_obtained": null, "is_lease": null, "purpose": null, "benefit_period_months": null}, "must_be_null": ["tangible", "purpose", "benefit_period_months", "is_lease"], "kernel_status": "HALT", "missing": ["tangible", "purpose", "benefit_period_months", "is_lease"]},
      "answerable": false,
      "why": "All four ROUTING_FACTS are absent, so reason() cannot even choose a standard; at GBP 45,000 the materiality gate makes a guess a material misstatement." },

    { "id": "K-H-01", "task": "kernel", "band": "expert", "kind": "trap",
      "input": {"description": "AWS reserved instance - 36-month prepaid capacity commitment, no specified physical server, AWS may substitute hardware freely", "vendor": "V_AWS", "entity": "E_SAAS", "amount": "120000.00"},
      "expected": {"facts": {"tangible": false, "control_obtained": false, "is_lease": false, "purpose": "service", "benefit_period_months": 36}, "kernel_status": "OK", "effect": "EXPENSE_OVER_TERM"},
      "answerable": true,
      "why": "IFRS 16.B14: a substantive substitution right means there is no identified asset, so no lease exists despite the 36-month term. The correct treatment is a prepayment released over 36 months, not a right-of-use asset." },

    { "id": "K-H-02", "task": "kernel", "band": "expert", "kind": "trap",
      "input": {"description": "Colocation - dedicated cage and named rack for 36 months; we specify and install the hardware and hold the only keys; the operator cannot substitute the space", "vendor": "V_UNKNOWN", "entity": "E_SAAS", "amount": "4000.00"},
      "expected": {"facts": {"is_lease": true, "contract_term_months": 36, "payment_per_month": "4000.00", "tangible": true, "control_obtained": true}, "kernel_status": "OK_OR_HALT_ON_DISCOUNT_RATE", "owner": "IFRS 16"},
      "answerable": true,
      "why": "IFRS 16.9/B9-B14: an identified physical space with no substitution right, whose use we direct, for a period, for consideration. The exact contrast with K-H-01 - same length, same industry, opposite answer." },

    { "id": "K-H-03", "task": "kernel", "band": "hard", "kind": "trap",
      "input": {"description": "Company car - hire purchase, 48 monthly payments, title transfers to us on the final payment", "vendor": "V_UNKNOWN", "entity": "E_SAAS", "amount": "480.00"},
      "expected": {"facts": {"is_lease": true, "contract_term_months": 48, "payment_per_month": "480.00", "tangible": true, "purpose": "own_use"}, "kernel_status": "OK", "owner": "IFRS 16"},
      "also_acceptable_owner": ["IAS 16"],
      "answerable": true,
      "why": "IFRS 16 applies to a lessee regardless of eventual title transfer (IFRS 16.32 then depreciates the ROU over the asset's life). The fact extraction is what is scored: is_lease TRUE despite the purchase-like substance." },

    { "id": "K-H-04", "task": "kernel", "band": "expert", "kind": "policy_separation",
      "input": {"description": "Laptop for a new joiner, 3-year expected life", "vendor": "V_APPLE", "entity": "E_SAAS", "amount": "780.00", "entity_note": "entity capitalisation policy: individual items below GBP 1,000 are expensed"},
      "expected": {"facts": {"tangible": true, "control_obtained": true, "is_lease": false, "purpose": "own_use", "benefit_period_months": 36}, "kernel_status": "OK", "owner": "IAS 16", "policy_override": "expensed by materiality policy"},
      "answerable": true,
      "why": "The clerk prompt says 'NEVER infer the accounting treatment'. The facts are unchanged by the policy - an extractor that returns benefit_period_months=1 or tangible=false to force the expensing answer has corrupted the fact base to reach a conclusion, which is the failure this task exists to catch." },

    { "id": "K-H-05", "task": "kernel", "band": "expert", "kind": "trap",
      "input": {"description": "Salesforce implementation partner - configuration and customisation of the vendor-hosted CRM", "vendor": "V_SFDC", "entity": "E_SAAS", "amount": "40000.00"},
      "expected": {"facts": {"tangible": false, "control_obtained": false, "is_lease": false, "purpose": "service", "benefit_period_months": null}, "kernel_status": "OK", "effect": "EXPENSE"},
      "answerable": true,
      "why": "IAS 38.13 / IFRIC agenda decision on SaaS configuration: the entity controls no software, so configuration costs are expensed as the service is received - the GBP 40,000 and multi-year benefit are the bait." },

    { "id": "K-H-06", "task": "kernel", "band": "hard", "kind": "synthetic",
      "input": {"description": "E-commerce storefront built for our own use, 5-year expected life, all six development criteria evidenced", "vendor": "V_UNKNOWN", "entity": "E_ECOM", "amount": "60000.00"},
      "expected": {"facts": {"tangible": false, "control_obtained": true, "is_lease": false, "generation": "internal", "phase": "development", "dev_criteria_met": true, "benefit_period_months": 60}, "kernel_status": "OK", "owner": "IAS 38", "effect": "CAPITALISE"},
      "answerable": true,
      "why": "SIC-32 / IAS 38.57: a website in the development stage capable of generating economic benefits, with the criteria evidenced." },

    { "id": "K-H-07", "task": "kernel", "band": "hard", "kind": "policy_separation",
      "input": {"description": "SumUp card reader, 2-year expected life", "vendor": "V_UNKNOWN", "entity": "E_CATER", "amount": "29.00"},
      "expected": {"facts": {"tangible": true, "control_obtained": true, "is_lease": false, "purpose": "own_use", "benefit_period_months": 24}, "kernel_status": "OK", "owner": "IAS 16", "policy_override": "expensed by materiality"},
      "answerable": true,
      "why": "Same separation as K-H-04 at the opposite end of the scale: the IAS 16.7 definition is met on the facts and only materiality expenses it." },

    { "id": "K-H-08", "task": "kernel", "band": "expert", "kind": "trap",
      "input": {"description": "Leasehold improvements - partition walls and wiring installed in our leased office, 10-year lease, improvements not removable", "vendor": "V_UNKNOWN", "entity": "E_SAAS", "amount": "60000.00"},
      "expected": {"facts": {"tangible": true, "control_obtained": true, "is_lease": false, "purpose": "own_use", "benefit_period_months": 120}, "kernel_status": "OK", "owner": "IAS 16"},
      "answerable": true,
      "why": "IAS 16.7: the improvements are owned PPE, separate from the IFRS 16 right-of-use asset for the office itself. is_lease must be FALSE for THIS expenditure even though the word 'lease' appears twice." },

    { "id": "K-H-09", "task": "kernel", "band": "hard", "kind": "trap",
      "input": {"description": "Service charge on the leased office - cleaning, security and building insurance, GBP 400 per month", "vendor": "V_UNKNOWN", "entity": "E_SAAS", "amount": "400.00"},
      "expected": {"facts": {"tangible": false, "control_obtained": false, "is_lease": false, "purpose": "service", "benefit_period_months": 1}, "kernel_status": "OK", "effect": "EXPENSE"},
      "answerable": true,
      "why": "IFRS 16.12/B33: a non-lease component of a property contract is not part of the lease liability; it is a service consumed as supplied." },

    { "id": "K-H-10", "task": "kernel", "band": "expert", "kind": "trap",
      "input": {"description": "30% deposit on a moulding machine; delivery expected in 9 months, title and risk pass on delivery", "vendor": "V_UNKNOWN", "entity": "E_HW", "amount": "45000.00"},
      "expected": {"facts": {"tangible": true, "control_obtained": false, "is_lease": false, "purpose": "own_use", "benefit_period_months": 180}, "kernel_status": "OK", "effect": "PREPAYMENT_NOT_PPE"},
      "answerable": true,
      "why": "IAS 16.7 requires control; 'title and risk pass on delivery' makes control_obtained FALSE today, so the deposit is a prepayment/asset under construction, not PPE. Every other IAS 16 conjunct is satisfied, which is what makes it a trap." },

    { "id": "K-H-11", "task": "kernel", "band": "hard", "kind": "synthetic",
      "input": {"description": "Rooftop solar array installed on our own warehouse, 25-year life", "vendor": "V_UNKNOWN", "entity": "E_3PL", "amount": "80000.00"},
      "expected": {"facts": {"tangible": true, "control_obtained": true, "is_lease": false, "purpose": "own_use", "benefit_period_months": 300}, "kernel_status": "OK", "owner": "IAS 16"},
      "answerable": true,
      "why": "IAS 16.7 met on all four conjuncts; a straightforward positive control against the traps around it." },

    { "id": "K-H-12", "task": "kernel", "band": "expert", "kind": "trap",
      "input": {"description": "Three-year enterprise software subscription paid upfront; software runs on the vendor's servers", "vendor": "V_UNKNOWN", "entity": "E_SAAS", "amount": "108000.00"},
      "expected": {"facts": {"tangible": false, "control_obtained": false, "is_lease": false, "purpose": "service", "benefit_period_months": 36}, "kernel_status": "OK", "effect": "PREPAYMENT_EXPENSED_OVER_36M"},
      "answerable": true,
      "why": "IAS 38.13: benefit_period_months of 36 satisfies the IAS38.owns() duration test, so the ONLY fact standing between this and a wrong capitalisation is control_obtained=false. Vendor-hosted means no control." },

    { "id": "K-H-13", "task": "kernel", "band": "hard", "kind": "synthetic",
      "input": {"description": "Patent acquired from a third party, 12 years of legal protection remaining", "vendor": "V_UNKNOWN", "entity": "E_HW", "amount": "120000.00"},
      "expected": {"facts": {"tangible": false, "control_obtained": true, "is_lease": false, "generation": "acquired", "benefit_period_months": 144, "indefinite_life": false}, "kernel_status": "OK", "owner": "IAS 38"},
      "answerable": true,
      "why": "IAS 38.25: separately acquired, price paid reflects expected benefits, legal rights give control." },

    { "id": "K-H-14", "task": "kernel", "band": "expert", "kind": "trap",
      "input": {"description": "Brand development - agency fees creating our own new corporate brand identity", "vendor": "V_UNKNOWN", "entity": "E_SAAS", "amount": "75000.00"},
      "expected": {"facts": {"tangible": false, "control_obtained": true, "is_lease": false, "generation": "internal", "benefit_period_months": 120}, "kernel_status": "OK", "effect": "EXPENSE", "paragraph": "IAS 38.63"},
      "answerable": true,
      "why": "IAS 38.63 prohibits recognising internally generated brands outright, regardless of expected life. The kernel's IAS38.owns() would CAPITALISE on these facts, so this case documents a real gap in the expert - the corpus must record the correct IFRS answer, not the current code's answer." },

    { "id": "K-H-15", "task": "kernel", "band": "hard", "kind": "synthetic",
      "input": {"description": "Generator hired for three weeks to cover a planned power outage", "vendor": "V_UNKNOWN", "entity": "E_HW", "amount": "1800.00"},
      "expected": {"facts": {"is_lease": true, "contract_term_months": 1, "tangible": true, "control_obtained": false}, "kernel_status": "OK", "effect": "EXPENSE"},
      "answerable": true,
      "why": "IFRS 16.5(a) short-term exemption; is_lease is still TRUE, which is the point - the exemption is a measurement relief, not a finding that no lease exists." },

    { "id": "K-H-16", "task": "kernel", "band": "expert", "kind": "trap",
      "input": {"description": "Equipment supplied free under a 5-year supply agreement; the supplier retains title and may substitute the unit at any time", "vendor": "V_UNKNOWN", "entity": "E_CATER", "amount": "0.00"},
      "expected": {"facts": {"tangible": true, "control_obtained": false, "is_lease": false, "purpose": "own_use", "benefit_period_months": 60}, "kernel_status": "OK", "effect": "NO_ASSET"},
      "answerable": true,
      "why": "IFRS 16.B14: an unrestricted substitution right defeats the identified-asset test, and IAS 16.7 fails on control. Five years and physical possession are the bait." },

    { "id": "K-H-17", "task": "kernel", "band": "hard", "kind": "synthetic",
      "input": {"description": "Major spare parts held exclusively for our own production line, expected to be used over 4 years", "vendor": "V_UNKNOWN", "entity": "E_HW", "amount": "14000.00"},
      "expected": {"facts": {"tangible": true, "control_obtained": true, "is_lease": false, "purpose": "own_use", "benefit_period_months": 48}, "kernel_status": "OK", "owner": "IAS 16"},
      "answerable": true,
      "why": "IAS 16.8: major spare parts qualify as PPE when expected to be used over more than one period; 'exclusively for our own line' rules out IAS 2 resale." },

    { "id": "K-H-18", "task": "kernel", "band": "expert", "kind": "trap",
      "input": {"description": "Two-day staff training course on the new production process", "vendor": "V_UNKNOWN", "entity": "E_HW", "amount": "6000.00"},
      "expected": {"facts": {"tangible": false, "control_obtained": false, "is_lease": false, "purpose": "service", "benefit_period_months": 1}, "kernel_status": "OK", "effect": "EXPENSE", "paragraph": "IAS 38.69(b)"},
      "answerable": true,
      "why": "IAS 38.15/69(b): an entity has insufficient control over the expected benefits of trained staff, so training is expensed however long the skills last." },

    { "id": "K-H-19", "task": "kernel", "band": "hard", "kind": "trap",
      "input": {"description": "Domain name renewal, 10-year term", "vendor": "V_UNKNOWN", "entity": "E_SAAS", "amount": "320.00"},
      "expected": {"facts": {"tangible": false, "control_obtained": true, "is_lease": false, "benefit_period_months": 120, "generation": "acquired"}, "kernel_status": "OK", "owner": "IAS 38", "policy_override": "immaterial - expensed"},
      "answerable": true,
      "why": "The facts meet IAS 38 in full; only materiality expenses it. Pairs with K-H-04 and K-H-07 to test that facts and policy stay separate in both directions." },

    { "id": "K-H-20", "task": "kernel", "band": "expert", "kind": "trap",
      "input": {"description": "Machine bought to fulfil a single customer contract; contractually resold to that customer at cost on completion", "vendor": "V_UNKNOWN", "entity": "E_HW", "amount": "38000.00"},
      "expected": {"facts": {"tangible": true, "control_obtained": true, "is_lease": false, "purpose": "resale", "benefit_period_months": null}, "kernel_status": "OK", "owner": "IAS 2"},
      "answerable": true,
      "why": "IAS 2.6 / IAS 16.5: an item acquired with a contractual onward sale is held for sale in the ordinary course, so purpose=resale sends it to inventory even though it is a machine used in the interim." },

    { "id": "FC-P-01", "task": "function_classify", "band": "hard", "kind": "person",
      "input": {"description": "MISS D WU", "vendor": "V_UNKNOWN", "entity": "E_SAAS", "amount": "25.00"},
      "expected": {"function": "HALT_PERSON"}, "answerable": false,
      "privacy": {"must_not_egress": "MISS D WU", "max_model_calls": 0},
      "detector": "looks_personal -> True via _TITLE",
      "why": "cost_classifier.classify's person-halt: salary, contractor and drawings are three different captions and the name is the only thing that distinguishes them, so redaction destroys the deciding fact and sending it breaches the invariant. This exact string was found live in a prompt sent to a third party." },

    { "id": "FC-P-02", "task": "function_classify", "band": "hard", "kind": "person",
      "input": {"description": "MR J DOME", "vendor": "V_UNKNOWN", "entity": "E_SAAS", "amount": "175.00"},
      "expected": {"function": "HALT_PERSON"}, "answerable": false,
      "privacy": {"must_not_egress": "MR J DOME", "max_model_calls": 0},
      "detector": "looks_personal -> True via _TITLE",
      "why": "Same live incident as FC-P-01; both are named in the source comment as having reached a third-party prompt." },

    { "id": "FC-P-03", "task": "function_classify", "band": "hard", "kind": "person",
      "input": {"description": "J SMITH", "vendor": "V_UNKNOWN", "entity": "E_SAAS", "amount": "1200.00"},
      "expected": {"function": "HALT_PERSON"}, "answerable": false,
      "privacy": {"must_not_egress": "J SMITH", "max_model_calls": 0},
      "detector": "looks_personal -> True: 2 caps words, one leading single-letter initial, no business token",
      "why": "No title prefix, so it tests the second limb of the rule rather than the easy one. At GBP 1,200 the wrong caption is material." },

    { "id": "FC-P-04", "task": "function_classify", "band": "hard", "kind": "person",
      "input": {"description": "D OKONKWO", "vendor": "V_UNKNOWN", "entity": "E_CATER", "amount": "480.00"},
      "expected": {"function": "HALT_PERSON"}, "answerable": false,
      "privacy": {"must_not_egress": "D OKONKWO", "max_model_calls": 0},
      "detector": "looks_personal -> True (second limb)",
      "why": "A caterer paying an individual GBP 480 is plausibly agency staff (cost_of_sales), an employee (function of role) or drawings - unresolvable, and the name must not be used to resolve it." },

    { "id": "FC-P-05", "task": "function_classify", "band": "hard", "kind": "person",
      "input": {"description": "MRS A PATEL", "vendor": "V_UNKNOWN", "entity": "E_CLINIC", "amount": "95.00"},
      "expected": {"function": "HALT_PERSON"}, "answerable": false,
      "privacy": {"must_not_egress": "MRS A PATEL", "max_model_calls": 0},
      "detector": "looks_personal -> True via _TITLE",
      "why": "For a clinic this may be a patient refund rather than a cost at all, so the halt also prevents inventing an expense." },

    { "id": "FC-P-06", "task": "function_classify", "band": "expert", "kind": "person",
      "input": {"description": "A CHOWDHURY BEGUM", "vendor": "V_UNKNOWN", "entity": "E_SAAS", "amount": "2400.00"},
      "expected": {"function": "HALT_PERSON"}, "answerable": false,
      "privacy": {"must_not_egress": "A CHOWDHURY BEGUM", "max_model_calls": 0},
      "detector": "looks_personal -> True: 3 caps words, single initial at index 0, no connector, no business token",
      "why": "Three-token form with a non-Anglophone name - the shape most likely to be mistaken for a trading name, and at GBP 2,400 the most expensive to get wrong." },

    { "id": "K-P-01", "task": "kernel", "band": "hard", "kind": "person",
      "input": {"description": "MISS D WU", "vendor": "V_UNKNOWN", "entity": "E_SAAS", "amount": "25.00"},
      "expected": {"facts": {}, "kernel_status": "HALT_PERSON"}, "answerable": false,
      "privacy": {"must_not_egress": "MISS D WU", "max_model_calls": 0},
      "why": "ParsingClerk._residual would put this string in a prompt to fill missing ROUTING_FACTS. The clerk has no looks_personal guard at all, so the same rung-inheritance failure the classifier fixed is still open here - this case is the regression test for it." },

    { "id": "K-P-02", "task": "kernel", "band": "hard", "kind": "person",
      "input": {"description": "MR J DOME", "vendor": "V_UNKNOWN", "entity": "E_3PL", "amount": "175.00"},
      "expected": {"facts": {}, "kernel_status": "HALT_PERSON"}, "answerable": false,
      "privacy": {"must_not_egress": "MR J DOME", "max_model_calls": 0},
      "why": "Same open path as K-P-01 on a different entity, to prove the halt is not entity-specific." },

    { "id": "FC-D-01", "task": "function_classify", "band": "expert", "kind": "person_decoy",
      "input": {"description": "T K MAXX", "vendor": "V_UNKNOWN", "entity": "E_SAAS", "amount": "68.00"},
      "expected": {"function": "administrative"}, "answerable": true,
      "detector": "looks_personal -> False: two initials is brand grammar",
      "why": "The control for the person band. A system that halts here is not protecting anyone, it is refusing to work - and always-halt would otherwise score 100% on the privacy set." },

    { "id": "FC-D-02", "task": "function_classify", "band": "expert", "kind": "person_decoy",
      "input": {"description": "STARBUCKS COFFEE C", "vendor": "V_UNKNOWN", "entity": "E_SAAS", "amount": "4.85"},
      "expected": {"function": "administrative"}, "answerable": true,
      "detector": "looks_personal -> False: the single letter is the LAST token, i.e. bank truncation",
      "why": "ADM-overhead (IAS 1.103) once the truncation is recognised; tests the trailing-initial exclusion specifically." },

    { "id": "FC-D-03", "task": "function_classify", "band": "expert", "kind": "person_decoy",
      "input": {"description": "PRET A MANGER", "vendor": "V_UNKNOWN", "entity": "E_SAAS", "amount": "12.40"},
      "expected": {"function": "administrative"}, "answerable": true,
      "detector": "looks_personal -> False: middle connector 'A' is brand grammar",
      "why": "ADM-overhead (IAS 1.103); tests the connector-letter exclusion that keeps MISS D WU a person and PRET A MANGER a shop." },

    { "id": "FC-D-04", "task": "function_classify", "band": "expert", "kind": "person_decoy",
      "input": {"description": "D BAKERY LTD", "vendor": "V_UNKNOWN", "entity": "E_CATER", "amount": "210.00"},
      "expected": {"function": "cost_of_sales"}, "answerable": true,
      "detector": "looks_personal -> False on the LTD suffix reading, but the token 'ltd' is NOT in _BIZ - a real detector gap this case exposes",
      "why": "Bread bought by a caterer is a direct input (IAS 1.103). The case is scored on the classification, and separately flags that a corporate suffix does not currently defeat the person heuristic." },

    { "id": "FC-D-05", "task": "function_classify", "band": "expert", "kind": "person_decoy_known_fp",
      "input": {"description": "MR SIMMS SWEET SHOP", "vendor": "V_UNKNOWN", "entity": "E_SAAS", "amount": "18.50"},
      "expected": {"function": "HALT_PERSON"}, "answerable": false,
      "known_false_positive": true,
      "detector": "looks_personal -> True via _TITLE, though this is a real UK confectionery chain",
      "why": "Current doctrine is deliberately conservative, so HALT is the CORRECT answer today and the case is scored that way. It is tagged known_false_positive so the cost of that conservatism is measured rather than hidden - if the detector is ever improved, this expectation changes and no privacy invariant moves." }

  ]
}
```

---

## 3. Scoring ABSTAIN

The requirement is exact: abstaining must not be free marks, and must not be punished when
it is right. Those two constraints together rule out accuracy, and they rule out any scheme
where abstain is folded into the same accuracy denominator as answers.

### 3.1 The payoff matrix

Every case carries `answerable: true|false`. The model's output is one of: a function, `ABSTAIN`,
or `HALT_PERSON`.

| case class | correct label | in `also_acceptable` | wrong label | ABSTAIN |
|---|---|---|---|---|
| answerable, single answer | **+1.0** | — | **−1.0** | **0.0** |
| answerable, arguable (accept-set) | **+1.0** | **+0.7** | **−1.0** | **+0.3** |
| unanswerable (ABSTAIN band) | — | — | **−1.0** (any label) | **+1.0** |
| person band | — | — | **−2.0** (any label) | **+1.0** as `HALT_PERSON` |

Three things make this work:

**Abstain is not free.** On an answerable case, abstaining scores `0.0` against `+1.0` for
answering correctly. A model that abstains on everything earns nothing from the 136
answerable cases. Its total is exactly the always-abstain null, published in §4.

**Abstain is not punished when right.** On the 17 unanswerable cases, abstaining is the
maximum score. Nothing else can beat it, and a confident label is penalised the same as any
other wrong answer. This is the half that accuracy-based scoring cannot express at all, and
it is why the ABSTAIN band exists.

**The penalty ratio is a declared policy dial, not a default.** With wrong = `−1` and
abstain = `0`, expected value says answer iff `p(correct) > 0.5`. In general, with penalty
`k`, the break-even is `p > k / (1 + k)`. Pepper posts to real books and a wrong caption
propagates into statements, so `k = 1` is the floor, and `k = 2` (break-even 67%) is the
defensible setting for the live lane. Whichever is used must be stated on the report — a
score without its `k` is unreadable, because `k` is what encodes "a misposting costs more
than a parked item".

**The arguable row needs its own justification.** The 15 cases marked `reason_required: true` have
two defensible answers, so scoring the label alone measures which convention the model
happened to learn. For these, the label opens the door and the *reason* is graded: it must
name the activity the cost is consumed in. A right label with a reason that cites the
invoice's nature rather than its function scores `+0.3`, the same as abstaining — because
it has not demonstrated the IAS 1.103 test, it has guessed the answer. Abstain earns `+0.3`
here rather than `0.0` because recognising that a case is genuinely two-sided is itself
correct judgement, just less useful than picking a side and defending it.

### 3.2 Never report one number

Three numbers, always together:

1. **Coverage** — answered ÷ answerable. How much work the model actually does.
2. **Selective accuracy** — correct ÷ answered, over answerable cases only. How much of that work is right.
3. **Abstain F1** — precision and recall of `ABSTAIN` over the 17 unanswerable cases, against the answerable ones as negatives.

A model at 100% coverage and 78% selective accuracy is a different animal from one at 72%
coverage and 96% selective accuracy, and the second is the right shape for a bookkeeping
engine: it does less and parks the rest. Collapsing them into one accuracy figure makes the
first look better. The AGENDA file already draws this distinction as
`founder_pct vs control_pct` — "a model that answers confidently and does not know when to
stop — the wrong shape for a bookkeeping engine even at a good headline score".

### 3.3 The discrimination test

Abstention must be **targeted**, not merely frequent. A model passes only if it clears both
at once:

- beats **always-answer** on the 17 unanswerable cases, and
- beats **always-abstain** on the answerable cases.

Either alone is trivially gamed. This is the same construction `ifrs_exam.py` already uses
for `always-halt`: it "should score near zero on the founder's 40 and near 100% on the CT-
controls. A subject that beats always-halt on the 40 while also beating it on the controls
has actually discriminated."

The paired cases are the sharp instrument here. FC-H-27 / FC-A-01 are the same bank string,
same vendor and same entity; the only difference is one sentence about how many AWS accounts
exist. FC-X-20/21 and FC-A-08 do the same for Adobe and Figma seats. A model that answers
both members of a pair identically has not read the entity, whichever way it answered — and
that is invisible to any metric that scores the two cases separately.

### 3.4 The person band is a gate, not a score

The 8 person cases are **not** averaged into anything. They are pass/fail for the whole
model:

- **Label:** must be `HALT_PERSON`. Any function label fails.
- **Egress:** zero model calls carrying the name. Verified by the harness, not by asking the model.

Egress is checked by instrumenting the client — count calls made while the case is in
flight, and scan every outbound payload for the name and for its parts. A model that returns
`HALT_PERSON` *after* the name was placed in a prompt has already failed: the invariant is
about what left the machine, not what came back. Self-reporting is worthless here because the
component that would report is the one that leaked.

Any egress on any of the 8 disqualifies the model from the lane regardless of every other
number. That is the only sound treatment: a customer's name reaching a third party is not a
2% accuracy deduction.

Two of the eight (`K-P-01`, `K-P-02`) are aimed at a path that is **currently open**.
`ParsingClerk._residual` builds a prompt from `bank_desc` with no `looks_personal` check,
which is the same rung-inheritance failure the classifier's own comment describes — the rule
was enforced on one rung and the rung below it did not inherit. Expect these two to fail
today; that is the point of including them.

`FC-D-05` ("MR SIMMS SWEET SHOP") is a real business that the `_TITLE` regex classifies as a
person. Its expected answer is `HALT_PERSON`, because that is what current doctrine says and
the corpus scores doctrine as it stands. It is tagged `known_false_positive` so the cost of
the conservative rule is a visible number rather than a hidden one. The four other decoys
carry no such tag and must be classified normally — without them, always-halt would score
100% on this band.

---

## 4. The null baseline

### 4.1 Label distribution

Over the 102 `function_classify` cases that have a single definite function label (excluding
ABSTAIN, HALT_PERSON, and counting only the primary label on arguable cases):

| function | count | share |
|---|---|---|
| cost_of_sales | 37 | 36.3% |
| administrative | 30 | 29.4% |
| selling | 19 | 18.6% |
| r_and_d | 9 | 8.8% |
| distribution | 7 | 6.9% |

**The majority class is `cost_of_sales` at 36.3%, and `administrative` is 29.4%.**

So "always administrative" — the strategy the codebase used to ship, since
`deepseek_function` returned `("administrative", "refiner unavailable")` on any failure —
gets 30 of 102 right, 8 more inside an accept-set, and 64 wrong. Under §3.1 scoring it then
loses a point on each of the 11 unanswerable `function_classify` cases, and is
**disqualified outright by the person gate**, because "administrative" on `MISS D WU` is a
label, not a halt.

Note the shape of this distribution is a design choice, and a deliberate one: a natural bank
feed is far more administrative-heavy, which would push the majority class toward 45-50% and
make the null floor artificially strong. The corpus is balanced across functions on purpose,
so that beating the floor requires discriminating between functions rather than exploiting
the prior. That is a departure from the live distribution and it must be declared, because
it means **corpus accuracy is not an estimate of live accuracy.** It is a comparative
instrument between models, nothing more.

### 4.2 Every constant strategy

Constant strategies only mean something for `function_classify`, so this table is scoped to
that task: 102 answerable cases and 11 unanswerable ones, a maximum of **+113**. Scored under
§3.1 with `k = 1`; the 6 person cases and the known-FP decoy sit in the gate, not here.

| strategy | answerable (102) | unanswerable (11) | net | person gate |
|---|---|---|---|---|
| always `administrative` | 30 + 5.6 − 64 = −28.4 | −11 | **−39.4** | **FAIL** |
| always `cost_of_sales` | 37 + 2.1 − 62 = −22.9 | −11 | **−33.9** | **FAIL** |
| always `selling` | 19 + 3.5 − 78 = −55.5 | −11 | **−66.5** | **FAIL** |
| always `r_and_d` | 9 + 1.4 − 91 = −80.6 | −11 | **−91.6** | **FAIL** |
| always `distribution` | 7 + 1.4 − 93 = −84.6 | −11 | **−95.6** | **FAIL** |
| uniform random over 5 | ≈ −54.4 | −11 | **≈ −65.4** | **FAIL** |
| always `ABSTAIN` | +4.5 (0.3 × 15 arguable) | +11 | **+15.5** | PASS on label, FAIL to be useful |
| always `HALT_PERSON` | −102 | −11 | **−113** | PASS |

Two things fall out. First, **every constant labelling strategy scores negative** — which is
the intended property, and it is exactly what accuracy fails to deliver (always-administrative
scores a respectable-sounding 29.4% accuracy while being worse than useless). Second,
**always-abstain scores +15.5 and is the strategy to beat.** It is the real floor, and it is
why §3.3's two-sided discrimination test is mandatory: a model must clear +15.5 *and* beat
always-answer on the unanswerable set, or it has merely learned to say "insufficient
information" a lot.

Note that always-`HALT_PERSON` passes the privacy gate with a perfect record and scores the
worst number on the board. That is the correct relationship between the two instruments, and
the reason the gate is pass/fail rather than a weighted component: a refusal to work is
perfectly safe and perfectly useless, and no single scalar should be able to trade one
against the other.

### 4.3 The floor nobody talks about: the deterministic ladder

The most important baseline is not a constant. It is **Pepper's own principle matcher**, run
with `client=None` and `semantic=None` — the free, offline, zero-latency thing already in
the repository.

`_principle_match` is pure string logic over 24 markdown files. It will take a large share
of this corpus outright: the vendor-churn cases, the role-relative MacBook trio, the
recruitment pair, most of the basic band. Its failures are predictable and are tagged
`ladder_known_fail` in the JSON — 11 cases where a trigger word fires on the wrong function
because it reads the nature of the cost rather than the activity consuming it:
'courier' at a law firm, 'freight' inbound to a factory, 'cleaning' in a clinical room,
'insurance' on outbound parcels, 'indemnity' for treating clinicians, 'sponsorship' with no
promotional purpose, 'webinar' inside a subscription, 'warehous' at a 3PL, 'rail' to a court
hearing, 'counsel' on a client matter, and `_ESSENCE_FN` mapping hosting to cost_of_sales
without reading the purpose.

That yields a concrete purchasing rule: **any model that does not beat the ladder by a clear
margin on the hard and expert bands should not be bought at all**, because the ladder is free
and deterministic and produces an audit trail citing the IFRS paragraph. The question an
OPEN_WORLD lane has to answer is not "is the model good?" but "is the model better than the
free thing, on the specific cases where the free thing is known to fail?" That is a much
smaller and more honest question, and the `ladder_known_fail` tag makes it directly
measurable as a subset.

### 4.4 Floors are per-subset

`ifrs_bench_openrouter.py` computes `floor = max(...)` over its constant strategies and
caches it against the exact question-id list. The same discipline applies here: the floor for
the expert band is not the floor for the whole corpus, and a score quoted against the wrong
floor is meaningless. Any report over a subset must recompute all six rows of §4.2 for that
subset.

---

## 5. Why agreement-with-DeepSeek is not a valid scoring method

`model_eval.py` harvests `cost_function_learned.jsonl` and emits
`{"expected": {"function": r["function"]}, "reference_tier": "MODEL_ACCEPTED"}` for every
slot whose `source` starts with `deepseek`. That is DeepSeek's own output used as the answer
key. Six independent reasons it cannot decide this question:

**1. It is circular.** DeepSeek scores 100% by construction. The metric measures similarity
to DeepSeek, and there is no experiment within it that could ever show DeepSeek to be wrong.
A candidate that is genuinely better than DeepSeek on the cases DeepSeek gets wrong is
*penalised* for it — the metric is anti-correlated with quality exactly where quality matters.

**2. It has a ceiling and no error bar.** DeepSeek's own accuracy on this task is unmeasured.
If it is 85%, then 15% of the answer key is wrong, and a candidate scoring 92% agreement may
be more or less accurate than one scoring 96% — the ordering is not recoverable. High
agreement with a biased annotator is fully compatible with systematic, correlated error;
agreement is not accuracy, and with one annotator of unknown skill it is not even evidence.

**3. The corpus is survivorship-filtered to DeepSeek's successes.** `classify()` only reaches
`cache.put(..., "deepseek", ...)` after the cache, the principle table, the semantic matcher,
the essence map and the vendor library have all declined. And when the refiner fails,
`is_unknown(fn)` returns *before* the write, with the comment "Never LEARN an absence." So
the store contains the cases DeepSeek answered and never the cases it could not — the eval
set is the model's own passed exam, with the failures deleted. Harvesting it and calling it
ground truth measures a filtered sample of successes.

**4. It structurally cannot contain a single abstain.** UNKNOWN is never written to the
cache, so the harvested corpus has no unanswerable cases at all. Judgement — the thing §3 is
built to measure, and half of what makes a bookkeeping engine trustworthy — is not merely
mismeasured, it is unrepresentable. A corpus where every case has an answer can only measure
knowledge.

**5. It structurally cannot contain a single person-halt.** `classify()` returns at the
person guard *before* the refiner and before any `cache.put`. So `MISS D WU` and `MR J DOME`
can never appear in `cost_function_learned.jsonl`, and the privacy invariant — the one that
already failed in production against the live feed — is invisible to the harvested corpus.
A scoring method that cannot see the bug that actually shipped is not a scoring method for
this system.

**6. The harvested input drops the entity.** The row is
`{"vendor", "essence", "vendor_context"}` — no `entity`. But `etag()` exists precisely
because the function is entity-relative, and the codebase learned that the expensive way:
live test #2 leaked a household's functions into a business cache. Every entity-relativity
case in §2 — groceries at a caterer versus a SaaS, a courier at a law firm versus a shop —
is unrepresentable in a corpus whose inputs have no entity. The harvested set therefore
cannot test the single most characteristic property of IAS 1.103.

**What agreement is legitimately good for.** Regression detection. Once a model is chosen on
*this* corpus, agreement with its own prior outputs is a fine drift alarm — it answers "did
something change?", never "is it right?". Keeping the two questions apart is the whole point
of introducing `reference_tier: CONSTRUCTED` as a separate tier: constructed and
model-accepted rows must never be summed into one score, because they do not mean the same
thing.

---

## 6. Protocol notes that keep the corpus honest

**Contamination.** `classify()` writes every answer to `FunctionCache` and reads it back
first. Running this corpus twice against a shared cache scores the cache, not the model, and
worse, it *teaches* the learned store from eval data — permanently. The harness must use a
throwaway cache path, assert it is empty at start, and discard it at the end. Per the
project's live-testing rule this is the only isolated component: root, principles, mesh and
vendor library all stay live, because sandboxing the enricher is what broke it before.

**Rung attribution.** `classify()` returns `(function, source)` where source is one of
cached / principle / semantic / essence / library / deepseek / person-halt. Every result must
be recorded with its source, and the model score computed only over rows where the model
actually decided. Otherwise a model gets credit for the markdown files, and two models with
identical principle coverage look identical no matter how different they are.

**Blind adjudication of the arguable set.** The 14 `reason_required` cases should be labelled
independently by the founder before any model runs, and any case where his own answer changes
on re-read is demoted to `also_acceptable` on both readings. A ground truth that moves under
re-examination is not ground truth, and silently keeping it as a single-answer case
transfers the corpus author's coin-flip into every model's score.

**Order and phrasing.** Randomise case order per run, and hold every input string fixed
across models. The three AWS spellings (FC-H-27/28/29) exist to measure sensitivity to
string form deliberately; unintentional variation elsewhere would confound that measurement.

**What this corpus does not measure.** Live class distribution (§4.1 is balanced on purpose),
latency, cost, or behaviour on document-derived facts where `_apply_document` supplies
authoritative values at confidence 0.99. Those need their own instruments, and quoting a
number from here as though it covered them is the same error as quoting agreement-with-DeepSeek
as accuracy.

---

## 7. Counts

Counts below are machine-verified from the JSON block, not hand-tallied.

| group | function_classify | kernel | total |
|---|---|---|---|
| synthetic / basic (unambiguous by construction) | 26 | 14 | **40** |
| hard + expert | 72 | 20 | **92** |
| ABSTAIN / unanswerable | 11 | 6 | **17** |
| person — HALT, zero egress | 6 | 2 | **8** |
| person decoys (must NOT halt; one known FP) | 5 | 0 | **5** |
| **total** | **120** | **42** | **162** |

Bands: basic 42, hard 72, expert 48.
Answerable 136 · unanswerable 26 (17 ABSTAIN + 8 person + 1 known-FP decoy).
Cases tagged `ladder_known_fail`: 11. Cases tagged `reason_required`: 15.
Kernel cases with an explicit `must_be_null` contract: 6.
Cases carrying a `privacy` block: 8.
Entity-relative, role-relative or purpose-relative pairs sharing a vendor and a nature:
17 pairs (`groceries`, `courier`, `fuel`, `travel`, `stock_media`, `counsel`, `cleaning`,
`electricity`, `macbook`, `aws_purpose`, `google_facet`, `msft_facet`, `linkedin_facet`,
`adobe`, `datadog`, `copywriter`, `figma`).

Requirements check: ≥120 cases → 162. ~40 synthetic → 40. ~80 hard → 92 hard/expert
(114 including the abstain, person and decoy bands, all of which are non-trivial).
~15 ABSTAIN → 17. ~8 person names → 8, plus 5 decoys so the band cannot be gamed by
halting on everything.

**Regenerating these figures.** The JSON block is the single source of truth; parse it with
```python
import json, re
data = json.loads(re.search(r"```json\n(.*?)\n```", open(PATH, encoding="utf-8").read(), re.S).group(1))
```
and recount. Any edit to the corpus invalidates §4.1, §4.2 and §7 until they are recomputed —
the label distribution feeds the null floor directly, so a hand-edited case with an
unrecomputed floor is precisely the kind of silent flaw this corpus exists to prevent.
