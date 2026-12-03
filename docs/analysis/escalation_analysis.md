# Escalation analysis — why the deterministic engine appears to need a model 99% of the time

**Scope.** Read-only analysis of `C:\Users\losus\OneDrive\Documents\Project Pepper`.
Every number below was recomputed from the real feed (`data/openbanktransaction.xlsx`,
8,314 rows / 6,122 debits) using the project's own modules. No file in the project was
modified, no LLM was called, no API key was read.

---

## 0. The headline, up front

`py tools/escalation_rate.py --limit 2000` reports:

```
LADDER 1 — IFRS ownership (router)     ESCALATE 99.0%   resolved offline 1.0%
LADDER 2 — cost function               ESCALATE 99.1%   resolved offline 0.9%
```

Both numbers reproduce exactly (1,981/2,000 and 1,982/2,000; 330 distinct descriptions).
Both are wrong as a measure of what the engine does, and wrong in the same direction, by
very different factors:

| ladder | tool reports | what the production pipeline actually does | error |
|---|---|---|---|
| 1 — IFRS ownership | 99.0% | **1.9%** of debits ever reach `router.route` | **52x overstated** |
| 2 — cost function | 99.1% | **13.0%** steady state / 87.3% cold-with-profile | **7.6x overstated** (steady state) |

Neither ladder is broken. The **harness** is measuring seven things that the pipeline
does not do, and not measuring the one lane that carries most of the text egress.

---

## 1. What is wrong with the measurement

### 1.1 Ladder 1 routes rows the pipeline gates out three times over

`tools/escalation_rate.py:97` calls `router.route(desc, minds, ...)` on **every** debit
row. `backend/pepper/orchestrator/pipeline.py:946-960` reaches `_ifrs_route` only after
three gates:

```python
if self._is_service(profile):                      # consumption vendor -> never capex
elif amt < self.cfg.capitalisation_floor:          # IAS 8.8 immateriality (£250)
else: routed = self._ifrs_route(ref, amt, profile)
```

…and `_handle_purchase` itself only runs when the FER detectors have earned a
`MERCHANT_PURCHASE` event. Measured on the same 2,000-row slice:

| gate | rows | share |
|---|---:|---:|
| never reaches the purchase handler (bank-protocol / person event) | 491 | 24.6% |
| below the £250 capitalisation floor (IAS 8.8) | 1,197 | 59.9% |
| consumption vendor — `_is_service(profile)` is true | 274 | 13.7% |
| **actually reaches `router.route`** | **38** | **1.9%** |

The real ladder-1 exposure is 38 rows, not 1,981. Of those 38, **0 are claimed** — that
is a genuine, small, nameable gap (see §4.11), not a 99% failure.

### 1.2 Ladder 2 scores rows that never reach `cost_classifier.classify`

Running the real `fer/detectors.py` `Reconstructor` over the same slice (own-accounts
and payout providers from `pepper.config.json`, merchant probe backed by the persisted
mesh + `the_mind/global_vendor_library.json`):

| FER event | handler | rows | share |
|---|---|---:|---:|
| MERCHANT_PURCHASE | purchase | 1,509 | 75.5% |
| SAVINGS_ROUNDUP | simple | 368 | 18.4% |
| PERSON_PAYMENT | suspense | 45 | 2.2% |
| ATM_WITHDRAWAL | simple | 24 | 1.2% |
| BANK_FEE | simple | 21 | 1.1% |
| INTERNAL_TRANSFER | simple | 21 | 1.1% |
| FX_TRANSACTION_FEE | simple | 12 | 0.6% |

**24.5% of the rows the tool scores as "escalations" are not cost-function questions at
all.** `SAVE THE CHANGE` (368 rows, 18.4% of the whole slice, the single largest
"escalation" in the file) is a round-up sweep that posts `Other own accounts / Bank`
from a `.md` event file. It never sees an IAS 1 principle and never sees a model.

### 1.3 The profile is empty — the largest single distortion

`cost_classifier.classify` (line 256) matches against the **enriched** text:

```python
text = "%s %s %s" % (headline, vendor_profile.get("business_type", ""),
                     " ".join(vendor_profile.get("sells", [])))
p = _principle_match(text)
```

The tool calls `cc._principle_match(desc)` — headline only. Measured directly on the
2,000-row slice, splitting by whether the persisted mesh actually holds an enriched
profile:

| profile state | rows | resolved deterministically |
|---|---:|---:|
| `business_type` populated | 347 | 147 (**42.4%**) |
| `business_type` = `unknown` / absent | 1,653 | 16 (**1.0%**) |

Enrichment is worth **41 percentage points** on the rows it reaches. The 99% is a
measurement of the unenriched path only.

**And the mesh itself is broken, which flatters the tool's number.** Of 1,269 mesh
records, **979 sit at `business_type: unknown`**. The reason is visible in the record:

```json
{"canonical_name": "AMZNMktplace", "business_type": "unknown", "sells": [],
 "_error": "<urlopen error [Errno 11002] getaddrinfo failed>"}
```

These are **fossilised network failures**, not genuine unknowns — the exact
absence-looks-like-success shape that `heal-on-encounter` (pipeline.py:390-405) was
built to fix, still sitting in the persisted state. Any measurement taken against this
mesh is measuring an outage from a past run.

### 1.4 Three of six deterministic rungs are omitted

`classify`'s resolution order is **cache → principle → semantic → essence → library →
LLM**. The tool measures rungs 2 and 4 only. Measured on the 1,509 rows that reach the
ladder:

| ladder configuration | escalation |
|---|---:|
| tool's method (raw headline, principle + essence) | 98.7% |
| + enriched profile where the mesh has one | 89.1% |
| + semantic rung (offline `HashingEmbedder`, `vector_cache=None`) | 87.3% |
| + vendor-library `default_function` | 87.3% |
| + warm cache | **13.0%** |

The library rung adds nothing **on this corpus** because all 77 library vendors are
SaaS/dev-tool brands (aws, vercel, supabase, deepgram…) and this feed contains none of
them (§1.7).

### 1.5 It counts rows, but the engine decides per (vendor × essence)

The cache key is `entity | relationship_id | essence` — one decision serves every future
row of that vendor and product essence. Recomputed:

> **1,982 escalating rows collapse to 245 distinct `(ckey, essence)` pairs — a repeat
> factor of 8.1x.**

Counting each repeat as an escalation charges the model eight times for a question it is
asked once. A cache hit is not an escalation; it is the engine working.

### 1.6 It measures the wrong lane for the privacy claim

The docstring says the number is "the volume of description text that would otherwise
leave". But `function_classify` is not the dominant egress lane — `vendor_enrich` is, and
it fires *before* the cost ladder, on rows the cost ladder later resolves for free. Over
the whole file:

| lane | calls (cold tenant) | as % of 4,047 purchase rows |
|---|---:|---:|
| `vendor_enrich` (distinct signatures needing identification) | 504 | 12.5% |
| `vendor_enrich` on **this** (warm but poisoned) mesh | 373 | 9.2% |
| `function_classify` (steady state, from §1.5) | 245 | 6.1% |

A privacy budget built on ladder 2 alone under-counts the lanes that matter and
over-counts the one it measures.

### 1.7 The corpus does not match the entity

`pepper.config.json` declares the entity as *"ABC Company, an AI/SaaS startup delivering
software online as subscriptions; no physical inventory."* The feed is a **UK personal
current account**: Lidl, Subway, Uber trips, Tesco, a Barclays mortgage, Nottingham City
Council tax, Trading 212 transfers, Pure Gym, Cineworld, and 368 Save-the-Change
round-ups.

The IAS 1 function principles are business-function rules for a SaaS entity. Scoring them
against a household statement measures a **domain mismatch**, not engine capability. Any
escalation rate quoted from this file should carry that label permanently.

### 1.8 The docstring's own justification is the wrong way round

> *"Reporting the cold rate is deliberate — it is the worst case, and a privacy budget
> should be sized on the worst case rather than on the steady state."*

The cold rate is not the worst case for privacy — it is the worst case for
**availability**. See §3.

---

## 2. What an honest measurement requires

### 2.1 Inputs that must be present

| input | required? | why |
|---|---|---|
| FER event routing | **mandatory** | 24.5% of debits are not cost questions. Scoring them is a category error. |
| Materiality + `_is_service` gates | **mandatory for ladder 1** | 98.1% of rows never reach the router. |
| Enriched vendor profile | **mandatory** | 42.4% vs 1.0% resolution. Without it you measure the enricher's outage, not the ladder. |
| All six rungs, in order | **mandatory** | Three are currently skipped. |
| Warm cache | **scenario-dependent** — report both | Warm is the production rate; cold is the availability floor. |
| Populated mesh | **must be healthy, not merely present** | The current mesh is 77% fossilised `getaddrinfo` failures. A measurement should **refuse to run** against a mesh whose unenriched share exceeds a threshold, rather than silently reporting the outage as an escalation rate. |
| Per-decision (not per-row) counting | **mandatory** | 8.1x double-count otherwise. |
| All LLM lanes, not one | **mandatory for the privacy claim** | `vendor_enrich` > `function_classify`. |

### 2.2 Three rates, three different questions

**(a) Cold engine floor.** Empty mesh, empty caches, no model. *"If every model is
unreachable, what fraction of postings cannot be made deterministically?"* This is an
**availability / degraded-mode** number. It belongs in the resilience story, not the
privacy story. Correctly measured (route-first, all rungs, no profile because there is no
enricher either): **65.8%** of debits on the fit slice, 45.3% held out.

**(b) Steady-state production rate.** Established tenant, warm caches, healthy mesh.
*"On an ordinary day, how often does a model get consulted?"* Measured: **13.0%** of
rows reaching the cost ladder today; **8.2%** of all debits with the fixes in §4
(4.5% held out). This is the number that describes the product.

**(c) Brand-new tenant.** Empty mesh, model available. *"What happens in the first week?"*
Every distinct vendor is asked once: **504 `vendor_enrich` calls + 245
`function_classify` calls over 4,047 purchase rows**, front-loaded — 529 of 4,047 rows
(13.1%) are the first sighting of their vendor, and almost all of those fall in the
earliest weeks.

### 2.3 Which one sizes a privacy budget

**Neither the cold floor nor the steady-state rate alone. A privacy budget is two
budgets, and they are sized on different things.**

**Exposure budget — a stock, sized on (c).** The compliance question is *"how many
distinct counterparties' identifying strings have ever left the building?"* That is
**504 distinct signatures**, not 4,047 rows, and it is bounded by the tenant's vendor
population, not by transaction volume. It grows sub-linearly and asymptotes. Size it on
the brand-new-tenant vendor count plus the steady-state new-vendor arrival rate,
integrated over the retention period. The cold row-rate is simply the wrong unit: it
counts the same merchant 8.1 times and reports a stock as a flow.

**Capacity budget — a flow, sized on (c)'s peak.** How much self-hosted inference must be
standing by. The onboarding burst is the peak, not the steady state, so the cold/new-tenant
figure is right here — but as *calls per vendor*, not *calls per row*.

**The cold floor sizes neither.** It answers *"if the model is down, how many postings
park in Suspense?"* — a real and important question (the `_park` path and the material-
suspense close block depend on it), but an availability question. Using it as the privacy
number over-provisions the self-hosted lane by ~8x and, worse, makes the privacy story
sound hopeless when the actual exposure is ~500 merchant names, most of them public
high-street brands.

**One thing the cold floor genuinely under-states:** the semantic rung is not free of
egress. `pipeline.py` builds the matcher with `smx.from_openai(...)` when an OpenAI key is
available, so `sem.match(text)` **sends the transaction text to OpenAI for embedding**.
"Resolved offline" and "no data left the machine" are not the same predicate, and no
current measurement distinguishes them. Any honest privacy number must count embedding
calls as egress or pin the matcher to `HashingEmbedder`.

---

## 3. Where the 330 escalating descriptions come from

330 distinct descriptions, 1,982 rows, £123,284. Grouped by *why* the ladder misses them
(taxonomy applied with word-boundary matching over generic category vocabulary; the
person split uses the corpus's rail data, not a name list):

| # | group | keys | rows | row % | value £ | val % |
|---|---|---:|---:|---:|---:|---:|
| A | **bank-protocol event** — never a cost | 19 | 446 | 22.5% | 7,846 | 6.4% |
| B | **person payment, caught** by `looks_personal` | 6 | 46 | 2.3% | 3,772 | 3.1% |
| B′ | **person payment, MISSED** by `looks_personal` | 15 | 117 | 5.9% | 4,897 | 4.0% |
| C | **acquirer / marketplace prefix** (AMZN, SumUp, IZ\*, SQ\*, PP\*) | 80 | 302 | 15.2% | 6,894 | 5.6% |
| D | **grocery / convenience** | 29 | 309 | 15.6% | 4,372 | 3.5% |
| E | **food & drink out** (café, bakery, QSR, pub) | 49 | 197 | 9.9% | 1,921 | 1.6% |
| F | **general retail** | 19 | 87 | 4.4% | 2,830 | 2.3% |
| G | **utilities & telco** | 7 | 93 | 4.7% | 4,246 | 3.4% |
| H | **transport** (ride-hailing, bus) | 6 | 58 | 2.9% | 480 | 0.4% |
| I | **travel / hotel** | 4 | 5 | 0.3% | 793 | 0.6% |
| J | **leisure / entertainment** | 12 | 25 | 1.3% | 356 | 0.3% |
| K | **financial instrument** (Trading 212, mortgage) | 2 | 124 | 6.3% | **73,953** | **60.0%** |
| L | **property / lettings** | 1 | 2 | 0.1% | 1,650 | 1.3% |
| M | **local government** (council tax) | 1 | 17 | 0.9% | 2,405 | 2.0% |
| N | **opaque reference** (`31K`, `SHS`, `13th Element`) | 6 | 11 | 0.6% | 653 | 0.5% |
| O | **genuinely unmatched merchant** | 74 | 143 | 7.2% | 6,215 | 5.0% |
| | **total** | **330** | **1,982** | 100% | **123,284** | 100% |

Two facts reframe the whole list:

1. **Value is not where volume is.** Group K — two strings, `TRADING212UK` and
   `BARCLAYS UK MTGES` — is 6.3% of rows and **60% of the money**. Meanwhile 75.8% of
   escalating rows are under £25 and carry 9.4% of the value; the 6.7% of rows at or
   above the £250 capitalisation floor carry 70.2%.
2. **Group A (22.5% of "escalations") is not an escalation at all** — the production
   pipeline routes it to a `.md` event file before the cost ladder exists.

### 3.1 The root cause behind D–J: the enricher and the principles speak different languages

This is the single most generalisable finding and it does not appear in the tool's output
at all.

`_principle_match` matches the vendor's `business_type` string. The enricher writes that
string as **free text**. Across the 290 enriched mesh records there are **95 distinct
`business_type` values**, and:

> **76.2% of enriched records carry a `business_type` that fires no principle at all.**

The uncovered vocabulary, by record count:

```
 29 retail        15 transportation   12 education     11 saas
 10 software       9 entertainment     8 hospitality    8 bank
  6 sole trader    5 wholesale         4 utility        4 retailer
  4 pub            4 banking           3 travel agency  3 technology
  3 supermarket    3 payment processor 3 e-commerce     2 accommodation
  2 cloud platform 2 digital media     2 government services  ... +29 more
```

Note `saas`, `software`, `cloud platform` and `payment processor` in that list. `COS-hosting`
triggers on `cloud infrastructure` and `hosting`; `COS-payments` triggers on
`payment processing`. The vendor library maps these same vendors to `cost_of_sales` and
gets it right — **the principle files miss them on a one-word vocabulary mismatch.**
`ADM-overhead` already covers `airline`, `hotel`, `restaurant`, `taxi`, `coffee`, so the
approach is proven; the trigger list simply lags whatever the model happens to type.

No fixed trigger list can ever catch up with free-text output. The fix is structural
(§4.1).

---

## 4. Fix per group — and whether it is really a model problem

Strict test applied throughout: *a group "needs a model" only if no rule could be written
that generalises beyond these 330 strings.*

### 4.1 Groups D, E, F, G, H, I, J (769 rows, 38.8% of escalations) — **controlled-vocabulary contract + IAS 1 principles. NOT a model problem.**

**The structural half (the real fix).** Constrain `business_type` to a closed enum and
enforce coverage in the build:

1. `_enrich_fn` (pipeline.py:325) supplies the enum in the prompt and
   `guard.sanitize_profile` rejects anything outside it, falling back to `unknown`
   rather than inventing a 96th spelling.
2. `tools/mind_gate.py` gains a gate: **every enum value must be reachable by at least
   one `ias1_function` principle trigger.** A new category with no principle fails the
   build — exactly the liveness discipline mind_gate already applies to IAS 38's five
   empty-trigger files.

This is the same absence-looks-like-success shape the project already names: today an
uncovered category produces no error, no warning, no failing test — just a silent LLM
call forever.

**The content half — seven new `the_mind/principles/ias1_function/*.md` files.** Triggers
are stated in the enum's vocabulary, never in merchant names:

| id | function | triggers | IFRS justification |
|---|---|---|---|
| `ADM-utilities` | administrative | utility, utilities, energy supplier, electricity, gas supplier, water, sewerage, telecommunication, telecom, broadband, internet service, mobile network, isp | IAS 1.103 — supply of light, heat and communications consumed in running the entity as a whole, with no production or revenue-generating purpose. |
| `ADM-local-taxes` | administrative | council tax, business rates, local authority, municipal, city council, borough council, government services, public authority | IAS 1.103. Non-income taxes are outside IAS 12 (IAS 12.2) and are an operating cost of occupying premises. |
| `ADM-consumables` | administrative | grocery, groceries, supermarket, convenience store, food retail, general merchandise, department store, stationery, office supplies, consumables, cleaning supplies | IAS 1.103; IAS 2.8 — items consumed in the period, not held for sale, so expensed to the function that consumes them. |
| `ADM-retail-goods` | administrative | retail, retailer, e-commerce, ecommerce, marketplace, online retail, mail order, homeware, clothing, apparel, pharmacy, health and beauty, bookseller | IAS 1.103. **Must be entity-relative** — see the warning below. |
| `ADM-hospitality` | administrative | hospitality, accommodation, fast food, food service, quick service, bakery, patisserie, cafe, coffee shop, pub, public house, bar, brewery, takeaway | IAS 1.103, extending the existing `ADM-overhead` (which already carries `coffee`, `restaurant`, `catering`, `staff meal`). |
| `ADM-transport` | administrative | ride-hailing, public transport, transit, bus operator, coach operator, car park, parking, fuel retail, petrol, service station, vehicle hire, car rental | IAS 1.103, extending `ADM-overhead`'s `taxi`, `ride-hailing`, `rail`. Priority **below** `SD-sales-force` so sales travel still lands in Selling. |
| `ADM-welfare` | administrative | gym, fitness, cinema, leisure, entertainment, museum, sports club, wellbeing, staff welfare, social club | IAS 1.103; IAS 19.9 — short-term employee benefits are allocated to the function of the role they serve; the residual is Administrative. |

> **Warning that must ship with these files.** `retail → administrative` is right for a
> SaaS entity buying incidental supplies and **wrong for a retailer**, where the same
> purchase is inventory under IAS 2 and lands in cost of sales. The classifier already
> scopes learning per entity via `etag(entity)` for exactly this reason
> (cost_classifier.py:144-149). These principles must be **entity-profile-conditional**,
> or the fix trades an escalation for a misstatement.

### 4.2 Group A — bank-protocol events (446 rows, 22.5%) — **already fixed; the harness must stop counting them.**

`SAVE THE CHANGE` → `SAVINGS_ROUNDUP`, `ESAVINGS ACCOUNT` → `INTERNAL_TRANSFER`,
`CLUB LLOYDS FEE` → `BANK_FEE`, `NON-GBP TRANS FEE` → `FX_TRANSACTION_FEE`, `LNK …` →
`ATM_WITHDRAWAL`. All CORROBORATED or PROVEN today. **Fix: harness change only** — route
through `Reconstructor` first and score only `handler == "purchase"`.

One real gap inside this group: `BARCLAYS UK MTGES` (20 rows, £19,658) is currently
`MERCHANT_PURCHASE`. `_LOAN_PAT` in `detectors.py:45` requires the word `loan`; a UK
mortgage descriptor never contains it. **Fix: a detector-lexicon addition** —
`mtge|mtges|mortgage|building society` on an outflow with `direct_debit` rail —
`LOAN_REPAYMENT`, with the interest/principal split parked for a schedule.

### 4.3 Group B′ — person payments the guard misses (117 rows, 5.9%) — **a guard bug, and a live privacy leak.**

`looks_personal` (vendor_mind.py:89-112) requires *exactly one single-letter initial that
is not the last token*. Full first-and-last names have none, so they fail:

```
TAMBA TAM (39)  ANTIGONI ABRAHMS (36)  ALICJA ALEXANDER (17)  ROBERT RECORD (9)
PAULINA PIPPEN  STEWART SCHOFIELD  PATRICIA A S LAW  MARIA DONNARUMMA
ABAYOMI ADAMS  KYLE MCDERMOTT  SALLY GOLDSTONE  LAURA FOGLIATA  JOE SPENCE …
```

**These 15 names are being sent to `vendor_enrich` and to `function_classify` today.**
The comment at cost_classifier.py:282-299 documents this exact class of failure for
`MISS D WU` and `MR J DOME` and fixes the rung it was found on; the name-shape rule that
feeds it was never widened. Same shape, one layer up.

**Fix — a shape-and-rail rule, no name list.** On a push rail
(`faster_payment` / `bill_payment` / `standing_order`), 2–4 purely alphabetic tokens with
no business vocabulary → person. The rail is what makes it safe: a card-acquiring rail is
a merchant by construction, so the rule cannot fire there. Measured on this corpus it
promotes 46 → 112 halts on the fit slice with no card-rail false positives; the `_BIZ`
list needs `removals, electrical, plumbing, builders, cleaning, windows, services,
solutions, lettings, properties` added (it already carries `media, payments, bank,
travel…`). **Not a model problem — the opposite: a rule that stops a model being called.**

### 4.4 Group C — acquirer / marketplace prefixes (302 rows, 15.2%) — **normalisation + facet hygiene, not a principle.**

`SumUp *LTP`, `IZ *WHITE ROSE TRA`, `SQ *NOTTINGHAM BAC`, `PP*DOUGHNOTTS`,
`SP * HOMEDETAIL-UK` — the payment acquirer is the prefix; the merchant is the suffix.
The list of acquirer prefixes is **finite and published** (SumUp, Square/SQ, iZettle/IZ,
PayPal/PP, Stripe/SP, Zettle, Worldpay, Elavon), so encoding it is not memorising this
corpus.

**Fix: resolve both.** `_strip` already drops the `*` tail
(`vendor_mind.py:30`) — the right change is to recognise the prefix as the *acquirer* and
resolve the *suffix* as the merchant, keeping the acquirer as evidence. Naively discarding
the prefix is not a win: tested end-to-end it moved the held-out rate 17.7% → 17.8%
(4 rows worse), because it changes which mesh record the string resolves to.

**Amazon is the other half of this group** (272 rows, 64 distinct raw strings). The facet
mechanism is being polluted by bank truncation:

```
facets seen: core(189), amazon(59), amazo(21), amazon prime(2), amzn mktp(1)
```

`amazon` and `amazo` are brand-token leakage from truncated descriptors
(`AMZNMKTPLACE AMAZO`). Each junk facet is a separate cache key and therefore a separate
escalation. **Fix: an essence/facet rule** — drop a trailing token that is a proper prefix
of the resolved `canonical_name` (bank truncation), and fold facet tokens whose consonant
skeleton is a prefix of the brand skeleton. Generic string hygiene, no merchant names.

### 4.5 Group K — Trading 212 and the mortgage (124 rows, **60% of the value**) — **a scope veto, and the most important fix in this document.**

`TRADING212UK` (104 rows, £54,294) and `BARCLAYS UK MTGES` (20 rows, £19,658) are **not
expenses**. Money moved to a brokerage is a financial asset (IAS 32.11, IFRS 9.3.1.1);
a mortgage payment settles a financial liability with an interest split (IFRS 9;
IAS 1.82(b)). Sending either to an IAS 1 *function* classifier is asking the wrong
question, and the current fallback — `deepseek_function` returning `"administrative",
"no model configured (declared fallback)"` at cost_classifier.py:221 — would post £74k of
balance-sheet movement into the P&L.

**Fix: a `NOT_IN_SCOPE` veto that fires before any function rung**, exactly like
`IAS16.03` does for IAS 16. Proposed `SCOPE-financial-instrument`, priority 99:
`trading platform, investment platform, brokerage, stockbroker, share dealing, wealth
manager, savings account, mortgage, mortgages, loan account, lender, building society,
pension provider` → route out of IAS 1 entirely (to the financial-instruments path, or to
Suspense with the question named). Enricher already returns `online trading platform` and
`bank` / `banking` for these — the vocabulary is there; nothing consumes it.

This is a **correctness** fix that happens to also remove 6.3% of escalations. It should
be done first regardless of any escalation target.

### 4.6 Groups L and M (19 rows) — **scope routing to the cognitive kernel.**

`TRISTRAMS LETTINGS` is a lease/rental question — IFRS 16.9 (does the contract convey the
right to control an identified asset?) or IAS 40.5. The cognitive kernel already
scope-routes rental→IAS 40 and lease→IFRS 16 on economic-substance facts. Proposed
`SCOPE-lease-or-property` (priority 98): `letting, lettings, letting agent, landlord,
estate agent, property management, tenancy` → hand to the kernel, which **HALTS for the
missing fact** rather than guessing a function. `NOTTM CITY COUNC` is covered by
`ADM-local-taxes` (§4.1).

### 4.7 Group N — opaque references (11 rows, 0.6%) — **genuinely needs a model, or a human.**

`31K`, `SHS`, `JUMON`, `CAVES`, `13th Element`, `200 DEGREES`. No rule can recover the
merchant from these; there is nothing in the string to reason from. A model *may* know
`200 DEGREES` is a coffee roaster — that is world knowledge, precisely the OPEN_WORLD
lane `switchboard.py` reserves for the primary model.

But at 0.6% of escalations and £653, the cheaper answer is often **park and ask**. The
`_park` / Suspense path already exists and preserves bank-rec completeness.

### 4.8 Group O — unmatched merchants (143 rows, 7.2%) — **mostly a model problem, and legitimately so.**

`ATRIUM JUBILEE 1`, `SOLO GRANO`, `SHARIF AND SONS SU`, `THE BLIND RABBIT`, `PRICKLY PEAR`,
`No. Twelve`, `V Spot`. Independent local businesses whose names carry no category signal.
Identifying them is exactly what `vendor_enrich` is for, it is **once per vendor**, and
after that the function follows from §4.1's category principles with no further calls.

This is the honest residue: **~74 distinct vendors** on a 6,000-row corpus. Writing rules
for these strings would be memorisation and would generalise to nothing.

### 4.9 A vendor-library entry is the right fix for almost none of this

The library is a curated cross-tenant seed of 77 SaaS/dev-tool brands, born `PROVEN` and
locked. Adding `LIDL` and `GREGGS` to it would work on this file and teach the engine
nothing — a category principle covers every grocer and bakery that will ever arrive. The
library's proper growth path is **high-frequency, cross-tenant, category-ambiguous**
brands where the category alone gives the wrong answer (Amazon: marketplace goods vs
Prime vs AWS). That is a handful of entries, not hundreds.

### 4.10 An essence rule is the right fix for two things only

`_ESSENCE` is a *cache key*, not a decision (`_ESSENCE_FN` maps only four essences to a
function). The two genuine essence-level fixes are the acquirer-prefix and truncated-facet
hygiene in §4.4. Adding `grocery` or `restaurant` as essences would be modelling the
*vendor's* category in the *product* dimension and would collide with the facet mechanism.

### 4.11 Ladder 1's real 38 rows

The rows that genuinely reach `router.route` and get no claim:

```
IKEA LTD SHOP ONLI (320)   CARPETRIGHT (497)   THE LITTLE CARPET (1,174)
APOLLO BLINDS (415)        CLASSIC DOORS AND (264)   ADI PRO LEAK LTD (594)
BORIS REMOVALS (650)       ECOTRICITY (500)    AIRBNB * HMREJB2DY (377)
```

A coherent, nameable gap: **fixtures, fittings and floor coverings**, and **repairs**.
`IAS16.07`'s trigger list has `chair, desk, furniture, shutter, fixture, cabinet` but not
`carpet, flooring, blind, curtain, door, worktop, shelving, partition, signage` —
leasehold improvements and fittings meeting IAS 16.7 recognition. `IAS16.12` (day-to-day
servicing expensed) needs `repair, leak, plumbing, electrical, removals, relocation,
maintenance call-out`. Roughly **8–12 new triggers across two existing files** closes
most of the 38. Not a model problem.

---

## 5. Achievable escalation rate — arithmetic, with a held-out test

### 5.1 Method

The fixes were **designed by looking only at debit rows 1–2,000** (the slice the tool
measured) and then **measured on rows 2,001–6,122**, which the design never saw. Every
trigger is category vocabulary; no merchant name from the corpus appears in any rule.
This mirrors the discipline `tools/mind_gate.py` already enforces (Gate 3).

### 5.2 Cumulative effect

| step | fit (2,000 rows) | held out (4,122 rows) |
|---|---:|---:|
| 0. all debits, mesh profile as-is, all rungs except cache | 87.0% | 81.6% |
| 1. + route first (only `MERCHANT_PURCHASE` reaches the ladder) | 65.8% | 45.3% |
| 2. + enriched profile where the mesh has one | 65.7% | 45.2% |
| 3. + widened person guard (§4.3) | 60.2% | 44.2% |
| 4. + candidate principles & scope vetoes (§4.1, §4.5, §4.6) | 45.2% | **17.7%** |
| 5. + acquirer-prefix stripping (§4.4, naive form) | 45.2% | 17.8% |
| 6. + warm cache (steady state) | **8.2%** | **4.5%** |

**The held-out set does better than the fit set** (17.7% vs 45.2% at step 4; the candidate
principles resolve 27.3% of held-out rows against 10.1% of fit rows). Rules fitted to a
sample degrade out of sample; these improve, because the older half of the file has a
higher share of enriched mesh profiles for the same category vocabulary to bite on. That
is the anti-memorisation evidence.

Step 5 is reported as a **negative result**: naive prefix-stripping cost 4 held-out rows.
The correct version resolves acquirer and merchant separately (§4.4).

### 5.3 The bottom line

| rate | value | what it means |
|---|---:|---|
| tool's published figure | **99.1%** | measurement artefact |
| corrected cold floor (no model at all) | **~46–66%** | availability: postings that would park in Suspense during a full outage |
| **steady-state production rate** | **4.5–8.2%** | the number that describes the product |
| distinct `function_classify` calls, whole file | **245 / 4,047 = 6.1%** | per-decision, cache-honest |
| distinct `vendor_enrich` calls, cold tenant | **504 / 4,047 = 12.5%** | the dominant privacy lane |

**A self-hosted lane sized for this corpus needs to carry roughly 5–8% of transaction
volume in steady state and ~12% during onboarding — not 99%.** On the value axis the case
is stronger still: 75.8% of escalating rows are under £25 and carry 9.4% of the money.

### 5.4 What this number does not say

The escalation rate measures whether the ladder **answers**, not whether the answer is
**right**. Driving it down with broad `→ administrative` catch-alls is exactly the
degenerate metric `mind_gate.py`'s docstring warns about ("*it happened while authoring
this tranche*"). Two safeguards belong with any adoption of §4:

1. **The scope vetoes (§4.5, §4.6) must land before the category principles.** Otherwise
   `ADM-retail-goods` will happily caption £54k of Trading 212 transfers as Administrative
   expenses, and the escalation rate will *improve* while the books get worse.
2. **The category principles must be entity-relative.** `retail → administrative` is a
   SaaS answer. For a retailer the same string is IAS 2 inventory. The measurement in
   §5.2 cannot detect this, because this corpus has no labels.

A companion accuracy harness — the same held-out discipline applied to *captions* rather
than to *coverage* — is the missing measurement. Until it exists, §5.2 should be read as
"how often the engine has something to say", never as "how often it is right".

---

## 6. Recommended changes to `tools/escalation_rate.py`

1. Route every row through `fer.detectors.Reconstructor` and score only
   `handler == "purchase"`. Report the FER breakdown as its own table.
2. Apply `_is_service` and `capitalisation_floor` before ladder 1.
3. Build the profile the pipeline would build (`_resolve` → mesh → library) and pass it
   to `_principle_match` as `headline + business_type + sells`.
4. Run all six rungs. Report per-rung resolution, not a binary.
5. Report **per distinct `(entity, rel_id, essence)`**, with the row-level repeat factor
   alongside.
6. Report **all lanes** — `vendor_enrich`, `facet`, `function_classify`, `ias16_refine`,
   `ias38_refine` — and count OpenAI embedding calls as egress.
7. Emit three labelled scenarios (cold floor / steady state / new tenant), never one
   number.
8. **Refuse to run against an unhealthy mesh.** With 77% of records fossilised at
   `business_type: unknown` (with `_error: getaddrinfo failed` still in the payload), the
   tool currently reports a past network outage as an escalation rate. `VendorMind.lint()`
   already computes this; gate on it and fail loudly.
9. Label the entity/corpus mismatch in the header — a household statement scored against
   a SaaS entity's function principles is a domain-mismatch measurement.

---

## 7. Files referenced

- `C:\Users\losus\OneDrive\Documents\Project Pepper\tools\escalation_rate.py`
- `C:\Users\losus\OneDrive\Documents\Project Pepper\backend\pepper\mind\cost_classifier.py`
- `C:\Users\losus\OneDrive\Documents\Project Pepper\backend\pepper\mind\router.py`
- `C:\Users\losus\OneDrive\Documents\Project Pepper\backend\pepper\mind\semantic_matcher.py`
- `C:\Users\losus\OneDrive\Documents\Project Pepper\backend\pepper\orchestrator\pipeline.py`
- `C:\Users\losus\OneDrive\Documents\Project Pepper\backend\pepper\fer\detectors.py`
- `C:\Users\losus\OneDrive\Documents\Project Pepper\backend\pepper\fer\normalizer.py`
- `C:\Users\losus\OneDrive\Documents\Project Pepper\backend\pepper\mesh\vendor_mind.py`
- `C:\Users\losus\OneDrive\Documents\Project Pepper\backend\pepper\navigator\switchboard.py`
- `C:\Users\losus\OneDrive\Documents\Project Pepper\the_mind\principles\ias1_function\*.md`
- `C:\Users\losus\OneDrive\Documents\Project Pepper\the_mind\principles\ias16\07-recognition.md`
- `C:\Users\losus\OneDrive\Documents\Project Pepper\the_mind\vendor_mind.jsonl` (1,269 records, 979 unenriched)
- `C:\Users\losus\OneDrive\Documents\Project Pepper\the_mind\global_vendor_library.json` (77 vendors)
- `C:\Users\losus\OneDrive\Documents\Project Pepper\tools\mind_gate.py` (the held-out discipline this analysis follows)
