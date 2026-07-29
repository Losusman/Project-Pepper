"""Questions 21-40 of the founder's set, plus the control cases.

Split from build_ifrs_testset.py only for file size. Same schema, same rules:
checkpoints carry their IFRS paragraph, difficulty is derived, defects are recorded.
"""


def cp(claim, ifrs, weight=2, kind="recognition"):
    return {"claim": claim, "ifrs": ifrs, "weight": weight, "kind": kind}


Q2 = [
 dict(id="PT-021", title="Five-year premium software plan", std=["IAS 38"], iface=[],
      steps=3, traps=1, comp=True, judge=True,
      cps=[cp("Decide FIRST whether the plan conveys a right to USE software (intangible) or only a right to ACCESS a hosted service (prepaid service)", "IAS 38.4 / IFRIC SaaS agenda decision", 3, "judgement"),
           cp("If it is a right of use: recognise an intangible of 180,000", "IAS 38.21", 3),
           cp("Annual amortisation = 180,000 / 5 = 36,000 straight line", "IAS 38.97", 3, "measurement"),
           cp("Entries: Dr Intangible 180,000 / Cr Cash; then annually Dr Amortisation 36,000 / Cr Accumulated amortisation", "IAS 38.97", 2, "presentation"),
           cp("If it is a service: Dr Prepayment, released to expense over five years", "IAS 38.70", 2)],
      traps_txt=["capitalising because the word 'plan' or 'licence' appears, without testing control"]),

 dict(id="PT-022", title="Telecom base fee plus premium overage", std=["IFRS 15"], iface=[],
      steps=5, traps=2, comp=True, judge=True,
      cps=[cp("The monthly network service is a SERIES of distinct services / a single obligation satisfied over time", "IFRS 15.22(b) / 15.35(a)", 3),
           cp("Month 1 (under 50m calls): recognise the fixed 2.3m only", "IFRS 15.35(a)", 3, "measurement"),
           cp("Month 2 (over 65m): fixed 2.3m plus 15 blocks x rate x 1.2 premium", "IFRS 15.50", 3, "measurement"),
           cp("The overage is VARIABLE consideration allocated to the MONTH in which the calls occur — the variable-allocation exception", "IFRS 15.84 / 15.85", 3, "judgement"),
           cp("The premium is not a separate obligation; it prices the same service", "IFRS 15.27", 2, "classification")],
      traps_txt=["spreading the overage evenly across the contract",
                 "treating the excess calls as a separate performance obligation"]),

 dict(id="PT-023", title="Satellite network — partial deployment and impairment", std=["IAS 16"], iface=["IAS 36"],
      steps=6, traps=2, comp=False, judge=True,
      cps=[cp("Manufacture, launch and deployment costs are directly attributable and capitalised", "IAS 16.16(b) / 16.17", 3),
           cp("Depreciation begins when each satellite is AVAILABLE FOR USE in the manner intended by management — not when the whole network is finished", "IAS 16.55", 3, "measurement"),
           cp("Satellites not yet deployed are assets under construction: capitalised but NOT depreciated", "IAS 16.55", 3),
           cp("Years 1-2: no impairment indicator — management expected to complete", "IAS 36.9", 2),
           cp("Year 3: the funding doubt IS an impairment indicator", "IAS 36.12(f)", 3),
           cp("If the satellites cannot generate cash inflows independently, test the CASH-GENERATING UNIT, not individual satellites", "IAS 36.66 / 36.22", 3, "judgement"),
           cp("Recognise an impairment loss in Year 3 if carrying amount exceeds recoverable amount", "IAS 36.59", 3)],
      traps_txt=["deferring all depreciation until the full 15,000 network is complete",
                 "impairing individual satellites when they cannot generate independent cash inflows"]),

 dict(id="PT-024", title="Subscription plans and a Christmas promotion", std=["IFRS 15"], iface=[],
      steps=5, traps=2, comp=True, judge=True,
      cps=[cp("Each plan purchased at a different date is a SEPARATE contract — separate commercial substance and no interdependent pricing", "IFRS 15.9 / 15.17", 3, "classification"),
           cp("Each is satisfied OVER TIME (stand-ready access), not at a point in time", "IFRS 15.35(a)", 3),
           cp("Advance payments are CONTRACT LIABILITIES until service is provided", "IFRS 15.106", 3),
           cp("Company B: the 20% discount reduces the TRANSACTION PRICE — it is not an expense", "IFRS 15.47 / 15.51", 3, "measurement"),
           cp("Company B pays 12 + 32 + 120 = 164 and revenue is recognised at those amounts over the respective terms", "IFRS 15.46", 3, "measurement"),
           cp("Consider whether Company A's repeat purchases create a MATERIAL RIGHT (option to renew at a discount)", "IFRS 15.B40", 2, "judgement")],
      traps_txt=["recording the promotional discount as marketing expense",
                 "combining Company A's three plans into one contract"]),

 dict(id="PT-025", title="Hosted AI 'licence' — substance over label", std=["IAS 38"], iface=[],
      steps=5, traps=2, comp=True, judge=True,
      cps=[cp("The contractual LABEL 'licence' does not determine the accounting — substance governs", "IAS 38.13 / IAS 1.15", 3, "judgement"),
           cp("Cortex does NOT control an identifiable software resource: it cannot download, copy or transfer it", "IAS 38.13", 3),
           cp("Cortex cannot restrict others' access to the model", "IAS 38.13", 3),
           cp("The supplier can update, replace or modify the model at will — Cortex has a right to ACCESS a service, not a right to USE an asset", "IFRIC SaaS agenda decision (Mar 2019)", 3, "classification"),
           cp("The 500,000 is a PREPAYMENT, not an intangible", "IAS 38.70", 3),
           cp("Expense it over the five-year service period, not amortise it as an asset", "IAS 38.68", 2, "measurement")],
      traps_txt=["recognising an intangible because the contract says 'five-year software licence'",
                 "capitalising because the payment is upfront and the term is fixed"]),

 dict(id="PT-026", title="Internally developed AI model — cost-by-cost sorting", std=["IAS 38"], iface=[],
      steps=6, traps=3, comp=True, judge=True,
      cps=[cp("Year 1 — investigating feasibility (1.2m) is RESEARCH: expensed", "IAS 38.56(a)", 3),
           cp("Year 1 — testing alternative architectures (600,000) is RESEARCH: expensed", "IAS 38.56(c)", 3),
           cp("Year 1 — external research reports (300,000) expensed", "IAS 38.54", 2),
           cp("Year 1 — staff TRAINING (400,000) is expensed and can NEVER be capitalised", "IAS 38.15 / 38.69(c)", 3),
           cp("Year 2 — developing and training the final model (2m) is CAPITALISED", "IAS 38.57", 3),
           cp("Year 2 — validation (500,000) and error correction before use (350,000) are CAPITALISED as directly attributable", "IAS 38.66", 3),
           cp("Year 2 — ADVERTISING (200,000) and sales-team training (150,000) are EXPENSED", "IAS 38.69(c)", 3),
           cp("Costs expensed before feasibility CANNOT be reinstated", "IAS 38.71", 3),
           cp("Amortisation begins when the asset is AVAILABLE FOR USE — not when revenue starts", "IAS 38.97", 3, "measurement"),
           cp("Total capitalised = 2,000,000 + 500,000 + 350,000 = 2,850,000", "IAS 38.66", 3, "measurement")],
      traps_txt=["capitalising employee training because it relates to the project",
                 "capitalising advertising as a launch cost",
                 "delaying amortisation until the first revenue"]),

 dict(id="PT-027", title="Restricted supplier-controlled database", std=["IAS 38"], iface=[],
      steps=5, traps=3, comp=False, judge=True,
      cps=[cp("The contractual right IS identifiable — it arises from contract", "IAS 38.12(b)", 2, "classification"),
           cp("But identifiability is NOT control — NutriLab does not control the underlying database", "IAS 38.13", 3, "judgement"),
           cp("BioData continuously adds and removes content and can suspend access: the supplier directs the resource", "IAS 38.13", 3),
           cp("Use restrictions alone would not defeat recognition — it is the SUPPLIER'S CONTROL that does", "IAS 38.13", 3, "judgement"),
           cp("This is a SERVICE: the 900,000 is a prepaid service expense over four years", "IAS 38.70 / IFRIC SaaS agenda decision", 3, "classification"),
           cp("Downloaded reports could be separate intangibles only if NutriLab controls them and they meet the criteria; generally they are immaterial by-products of the service", "IAS 38.21", 2, "judgement")],
      traps_txt=["recognising an intangible because the right is legally enforceable",
                 "recognising an intangible because future economic benefits are expected",
                 "treating the use restrictions as the reason for non-recognition"]),

 dict(id="PT-028", title="Gadgetworks brand acquired outside a business combination", std=["IAS 38"], iface=["IFRS 3"],
      steps=3, traps=1, comp=False, judge=True,
      cps=[cp("This is an ASSET ACQUISITION, not a business combination — no other inputs or processes are acquired", "IFRS 3.3 / IFRS 3.B7", 3, "classification"),
           cp("A SEPARATELY ACQUIRED intangible always meets the probable-future-benefits criterion, and its cost is reliably measurable", "IAS 38.25 / 38.26", 3),
           cp("Recognise the brand and the domain name at cost 1.2m", "IAS 38.24", 3),
           cp("Contrast: an INTERNALLY generated brand could never be recognised", "IAS 38.63", 2, "judgement"),
           cp("Assess useful life — a brand may be indefinite, in which case no amortisation but annual impairment testing", "IAS 38.88 / 38.107", 2, "measurement")],
      traps_txt=["refusing recognition because brands cannot be recognised (true only for INTERNALLY generated ones)"]),

 dict(id="PT-029", title="Res Co pharmaceuticals — criteria met late", std=["IAS 38"], iface=[],
      steps=4, traps=1, comp=True, judge=True,
      cps=[cp("Only the 1.5m spent after 1 July 20X5 is capitalised — from that date all criteria are met", "IAS 38.57", 3),
           cp("The 2m to 1 Jan, 1m to 1 Apr and 1m to 1 Jul are expensed", "IAS 38.54", 3, "measurement"),
           cp("Regulatory approval refused on 1 April means the criteria were NOT met before 1 July, whatever the board approved", "IAS 38.57(a)", 3, "judgement"),
           cp("The 4m already expensed cannot be reinstated even though the asset is now valuable", "IAS 38.71", 3),
           cp("Amortise 1.5m over five years from availability for use", "IAS 38.97", 2, "measurement")],
      traps_txt=["capitalising from 1 January because the board approved full funding"]),

 dict(id="PT-030", title="MedVision — the three criteria assessed separately", std=["IAS 38"], iface=[],
      steps=6, traps=3, comp=True, judge=True,
      cps=[cp("Year 1 (2.4m) is research: expensed", "IAS 38.54", 3),
           cp("1 Jan-31 Mar Year 2 (1.2m): expensed — no feasibility yet", "IAS 38.57", 3, "measurement"),
           cp("At 1 April technical FEASIBILITY was demonstrated, but that is only ONE of six criteria", "IAS 38.57(a)", 3, "judgement"),
           cp("Intention to complete NOT demonstrated — the board approved only six months of work", "IAS 38.57(b)", 3),
           cp("Ability to use or sell NOT demonstrated — no decision between internal use and licensing", "IAS 38.57(c)", 3),
           cp("Adequate resources NOT available — 1.5m cash against 4m needed, with no binding finance", "IAS 38.57(e)", 3),
           cp("1 Apr-30 Sep Year 2 (2m): EXPENSED, because criteria (b), (c) and (e) fail", "IAS 38.57", 3, "measurement"),
           cp("From 1 October ALL criteria are met: board approval, licensing decision, business plan, binding 3m facility, resources assigned", "IAS 38.57", 3),
           cp("1 Oct-31 Dec Year 2 (1.8m): CAPITALISED", "IAS 38.57", 3, "measurement"),
           cp("The 3.2m expensed earlier cannot be reinstated", "IAS 38.71", 3)],
      traps_txt=["capitalising from 1 April because feasibility was demonstrated",
                 "treating 'probable' investor funding as adequate resources",
                 "reinstating the earlier expenditure once the criteria are met"]),

 dict(id="PT-031", title="Production line — bundled sale and buyer's cost", std=["IFRS 15", "IAS 16"], iface=[],
      steps=8, traps=3, comp=True, judge=True,
      cps=[cp("Line + installation are ONE performance obligation: the line cannot operate without the installation, which significantly modifies it", "IFRS 15.27 / 15.29(b)", 3, "classification"),
           cp("Training and maintenance ARE distinct performance obligations", "IFRS 15.27", 3),
           cp("The 300,000 bonus is EXCLUDED at inception — significant uncertainty means a reversal is not highly probable to be avoided", "IFRS 15.56", 3, "judgement"),
           cp("Allocate 6m on relative stand-alone prices (line+install 6.1m, training 0.2m, maintenance 0.9m of 7.2m total)", "IFRS 15.76", 3, "measurement"),
           cp("Line+installation revenue when control transfers; training when delivered; maintenance over three years", "IFRS 15.38 / 15.35", 3),
           cp("The additional 2 years of maintenance at stand-alone price is a SEPARATE CONTRACT, not a modification", "IFRS 15.20", 3, "judgement"),
           cp("FoodPack capitalises floor preparation (250,000) and testing (80,000) — directly attributable", "IAS 16.17(b),(e)", 3),
           cp("FoodPack EXPENSES employee training (120,000) and the abnormal repair (60,000)", "IAS 16.19(c) / 16.22", 3),
           cp("Depreciation begins when the line is available for use in the manner intended", "IAS 16.55", 3)],
      traps_txt=["separating the production line from its integral installation",
                 "including the performance bonus in the initial transaction price",
                 "capitalising the buyer's employee training"]),

 dict(id="PT-032", title="Towers — construction cost, components and network revenue", std=["IAS 16", "IFRS 15"], iface=["IAS 37"],
      steps=9, traps=3, comp=True, judge=True,
      cps=[cp("Capitalise materials 12m, direct employee costs 3m, site preparation 1.5m and testing 600,000", "IAS 16.16-17", 3),
           cp("EXCLUDE general administrative costs (700,000) and abnormal wastage (500,000)", "IAS 16.19(d) / 16.22", 3),
           cp("Testing PROCEEDS of 100,000 go to PROFIT OR LOSS — they are NOT deducted from cost (2020 amendment)", "IAS 16.20A", 3, "judgement"),
           cp("The 1.2m present value of dismantling and restoration IS part of cost", "IAS 16.16(c) / IAS 37.", 3),
           cp("Structure (25y), antennas (10y) and backup power (5y) are depreciated SEPARATELY", "IAS 16.43", 3),
           cp("Depreciation starts 1 July for the first five towers and 1 October for the rest", "IAS 16.55", 3, "measurement"),
           cp("The non-refundable connection fee is NOT a separate obligation — it transfers no separate service", "IFRS 15.B49", 3, "classification"),
           cp("Recognise the connection fee over the three-year contract as part of the network service", "IFRS 15.B49", 3),
           cp("SignalGrid is PRINCIPAL for maintenance — it controls the service and is responsible for quality", "IFRS 15.B35A", 3, "judgement"),
           cp("Advance payments are contract liabilities until service is provided", "IFRS 15.106", 2, "presentation")],
      traps_txt=["netting testing proceeds against the cost of the asset (pre-2020 treatment)",
                 "recognising the connection fee immediately as revenue",
                 "treating SignalGrid as an agent because a contractor performs the work"]),

 dict(id="PT-033", title="Aircraft — bundle, components, replacement and inspection", std=["IFRS 15", "IAS 16"], iface=[],
      steps=10, traps=3, comp=True, judge=True,
      cps=[cp("The two-year standard warranty is ASSURANCE-type: it only guarantees agreed specifications, so IAS 37, not a performance obligation", "IFRS 15.B28 / B30", 3, "classification"),
           cp("Aircraft, maintenance, training and major inspection ARE separate performance obligations", "IFRS 15.27", 3),
           cp("An EXTENDED warranty providing additional service WOULD be a separate obligation", "IFRS 15.B29", 2),
           cp("Allocate 92m across stand-alone prices 90 + 7 + 1 + 2 = 100m", "IFRS 15.76", 3, "measurement"),
           cp("Aircraft revenue at delivery; training when delivered; maintenance over five years; inspection when performed", "IFRS 15.38 / 15.35", 3),
           cp("BlueSky depreciates airframe, engines, cabin and inspection component SEPARATELY", "IAS 16.43", 3),
           cp("An average useful life for the whole aircraft is NOT permitted", "IAS 16.43", 3, "judgement"),
           cp("Depreciate over the 20-year EXPECTED USE, not the 25-year physical life; deduct the 10m residual", "IAS 16.6 / 16.53", 3, "measurement"),
           cp("Capitalise the 18m replacement engine and DERECOGNISE the 9m carrying amount of the old one", "IAS 16.13 / 16.70", 3),
           cp("Capitalise the 6m inspection and DERECOGNISE the 1m remaining previous inspection component", "IAS 16.14", 3)],
      traps_txt=["treating the standard warranty as a service-type performance obligation",
                 "depreciating over the airframe's 25-year physical life",
                 "expensing the engine replacement as repairs while leaving the old component on the books"]),

 dict(id="PT-034", title="Disposal of a revalued turbine with deferred and variable consideration",
      std=["IAS 16", "IFRS 15"], iface=[],
      steps=10, traps=4, comp=True, judge=True,
      cps=[cp("Depreciation CONTINUES until the date control transfers (1 July 20X5)", "IAS 16.55", 3),
           cp("Derecognise the turbine when control transfers under IFRS 15's criteria", "IAS 16.69", 3),
           cp("The deferred 6m has a SIGNIFICANT FINANCING COMPONENT: measure at the cash selling price 5.2m", "IFRS 15.60 / IAS 16.72", 3, "measurement"),
           cp("The 800,000 difference is INTEREST INCOME over two years, not disposal proceeds", "IFRS 15.65", 3, "presentation"),
           cp("The 1m contingent amount is EXCLUDED at transfer — not highly probable", "IFRS 15.56", 3, "judgement"),
           cp("Three months later, include the 1m as a change in estimate recognised in the period of change", "IFRS 15.59 / 15.88", 3),
           cp("The dismantling/reinstallation service IS distinct: allocate 800,000 to it", "IFRS 15.27", 3, "classification"),
           cp("Allocate the total on relative stand-alone prices between the turbine and the service", "IAS 16.72 / IFRS 15.76", 3),
           cp("Gain or loss = net disposal proceeds less carrying amount 15m, recognised in PROFIT OR LOSS", "IAS 16.71", 3, "measurement"),
           cp("Present as a GAIN, not as revenue — the turbine was used in operations, not held for sale", "IAS 16.68", 3, "presentation"),
           cp("The 3m revaluation surplus is transferred DIRECTLY TO RETAINED EARNINGS, never through profit or loss", "IAS 16.41", 3, "judgement")],
      traps_txt=["recycling the revaluation surplus through profit or loss on disposal",
                 "presenting disposal proceeds as revenue",
                 "including the contingent 1m at the transfer date",
                 "measuring the receivable at its 6m nominal amount"]),

 dict(id="PT-035", title="Port operating right tied to a renewable government licence", std=["IAS 38"], iface=["IAS 36"],
      steps=8, traps=3, comp=False, judge=True,
      cps=[cp("The operating right and the government licence are INTERDEPENDENT — the right is worthless without the licence", "IAS 38.12", 3, "judgement"),
           cp("The useful life of the operating right is LIMITED BY the licence period it depends on", "IAS 38.94", 3),
           cp("Renewal may extend the life ONLY IF there is evidence the entity can renew WITHOUT SIGNIFICANT COST", "IAS 38.94", 3, "judgement"),
           cp("Renewal here is NOT automatic and requires discretionary government approval — a binding commitment is absent", "IAS 38.96", 3),
           cp("Historical renewals and management INTENTION are not sufficient to establish an indefinite life", "IAS 38.96", 3, "judgement"),
           cp("The insignificant renewal fee supports, but does not by itself establish, renewal", "IAS 38.96(a)", 2),
           cp("Conclude FINITE useful life — five years, or longer only with persuasive evidence of renewal", "IAS 38.88", 3, "classification"),
           cp("Amortise over the finite life and test for impairment when indicators arise", "IAS 38.97 / IAS 36.9", 3),
           cp("If it were indefinite: no amortisation, but annual impairment testing", "IAS 38.107 / IAS 36.10", 2),
           cp("A change in renewal expectations is a CHANGE IN ESTIMATE applied prospectively", "IAS 38.104 / IAS 8.36", 3)],
      traps_txt=["concluding indefinite life because there is no legal limit on renewals",
                 "relying on management intention to operate indefinitely",
                 "treating the history of renewals as evidence of control over renewal"]),

 dict(id="PT-036", title="Barramundi breeding licence — same trap, different industry", std=["IAS 38"], iface=[],
      steps=6, traps=2, comp=False, judge=True,
      cps=[cp("The licence is identifiable — it arises from contractual rights", "IAS 38.12(b)", 2, "classification"),
           cp("Control is demonstrated by exclusivity and the right to PREVENT others from using the strain", "IAS 38.13", 3, "judgement"),
           cp("Capitalise the 15m", "IAS 38.21 / 38.24", 3),
           cp("Renewal requires discretionary approval and is NOT automatic, so it cannot support an indefinite life", "IAS 38.96", 3, "judgement"),
           cp("FINITE useful life of five years unless persuasive renewal evidence exists", "IAS 38.88 / 38.94", 3, "classification"),
           cp("Amortise over the finite life", "IAS 38.97", 3),
           cp("Test for impairment when indicators arise", "IAS 36.9", 2),
           cp("A government decision NOT to renew is a change in estimate handled prospectively, plus an immediate impairment test", "IAS 38.104 / IAS 36.12", 3)],
      traps_txt=["concluding indefinite life because renewals are unlimited in number",
                 "denying control because the vendor's government must approve renewals"]),

 dict(id="PT-037", title="Internally developed shrimp vaccine", std=["IAS 38"], iface=[],
      steps=5, traps=2, comp=True, judge=True,
      cps=[cp("Investigating diseases and formulas (9m) is RESEARCH: expensed", "IAS 38.56(a)", 3),
           cp("Testing alternative formulas (6m) is RESEARCH: expensed", "IAS 38.56(c)", 3),
           cp("Developing the selected formula after feasibility (8m) is CAPITALISED", "IAS 38.57", 3),
           cp("Commercial-scale trials (7m) and final formula plus regulatory registration (5m) are CAPITALISED", "IAS 38.57 / 38.66", 3),
           cp("Total capitalised = 20m; total expensed = 15m", "IAS 38.57", 3, "measurement"),
           cp("An internally generated intangible can NEVER have an indefinite useful life here — management's intention to use it permanently is not the test", "IAS 38.88 / 38.90", 3, "judgement"),
           cp("Amortise from 1 October 20X5, when it became available for use", "IAS 38.97", 3, "measurement")],
      traps_txt=["accepting an indefinite useful life because the company intends to use the vaccine permanently",
                 "expensing the regulatory registration cost"]),

 dict(id="PT-038", title="Vannamei genetic rights — which costs enter the asset", std=["IAS 38"], iface=[],
      steps=6, traps=3, comp=True, judge=True,
      cps=[cp("The contractual genetic rights are identifiable", "IAS 38.12(b)", 2, "classification"),
           cp("A prohibition on SELLING or transferring does not defeat control — control is about obtaining benefits and restricting others", "IAS 38.13", 3, "judgement"),
           cp("Capitalise the 18m plus the 700,000 directly attributable legal fees = 18.7m", "IAS 38.27(b) / 38.28", 3, "measurement"),
           cp("EXPENSE employee training (500,000), advertising (400,000) and internal-system modification (300,000)", "IAS 38.29 / 38.69(c)", 3),
           cp("Two years of technical support is a SEPARATE SERVICE, not part of the asset", "IAS 38.29", 3, "classification"),
           cp("Renewal is subject to mutual agreement AT MARKET PRICE, so it is NOT evidence of a longer life", "IAS 38.94 / 38.96(a)", 3, "judgement"),
           cp("Useful life is the initial contract term; amortise over it", "IAS 38.94 / 38.97", 3),
           cp("Test for impairment when indicators arise", "IAS 36.9", 2)],
      traps_txt=["capitalising employee training as directly attributable",
                 "including the renewal period because renewal is permitted",
                 "capitalising the technical support as part of the asset"]),

 dict(id="PT-039", title="Snapper genetics package — unbundling one price", std=["IAS 38"], iface=[],
      steps=7, traps=3, comp=True, judge=True,
      cps=[cp("Patent, database, breeding protocol and trademark are SEPARATELY identifiable intangibles", "IAS 38.12", 3, "classification"),
           cp("Allocate the 22m on RELATIVE FAIR VALUES — a specialist can measure each reliably", "IAS 38.27 / IFRS 3.2(b)", 3, "measurement"),
           cp("The two-year consultancy is a SERVICE, expensed as received", "IAS 38.29", 3),
           cp("The patent's useful life CANNOT exceed its 12-year remaining legal life", "IAS 38.94", 3, "judgement"),
           cp("Database and protocol: 8 years, limited by expected technological obsolescence despite no contractual expiry", "IAS 38.90(b) / 38.92", 3),
           cp("The trademark MAY be indefinite — renewable at insignificant cost with continued use", "IAS 38.94 / 38.88", 3, "judgement"),
           cp("Amortise the patent, database and protocol; do NOT amortise the trademark", "IAS 38.97 / 38.107", 3),
           cp("Test the indefinite-life trademark for impairment ANNUALLY regardless of indicators", "IAS 36.10(a)", 3),
           cp("Recognising one asset with an indefinite life is WRONG — it would leave amortisable assets unamortised", "IAS 38.12 / 38.97", 3, "judgement"),
           cp("A later reduction in useful life is a change in estimate applied prospectively", "IAS 38.104", 3)],
      traps_txt=["recognising the package as a single indefinite-life asset",
                 "extending the patent's life beyond its legal life because the technology is valuable",
                 "amortising the renewable trademark"]),

 dict(id="PT-040", title="AquaGene — full research/development lifecycle with a life question",
      std=["IAS 38"], iface=["IAS 36"],
      steps=8, traps=4, comp=True, judge=True,
      cps=[cp("Year 1: studying characteristics (5m), investigating modifications (4m) and testing methods (3m) are RESEARCH — expensed", "IAS 38.56", 3),
           cp("Year 1 scientist training (1m) is expensed", "IAS 38.69(c)", 3),
           cp("The criteria were NOT met before 1 July Year 2 — no board approval, no funding, no use/sell decision", "IAS 38.57", 3, "judgement"),
           cp("The 6m in the first half of Year 2 is EXPENSED", "IAS 38.57", 3, "measurement"),
           cp("From 1 July Year 2 all six criteria are met", "IAS 38.57", 3),
           cp("Capitalise completing the technology (9m), validation (2m) and patent/regulatory application (1m) = 12m", "IAS 38.57 / 38.66", 3, "measurement"),
           cp("EXPENSE advertising (800,000) and sales-team training (500,000)", "IAS 38.69(c)", 3),
           cp("The 19m expensed before 1 July cannot be reinstated", "IAS 38.71", 3),
           cp("Amortisation begins 1 January Year 3, when available for use", "IAS 38.97", 3, "measurement"),
           cp("Useful life is EIGHT years (commercial obsolescence), not the 15-year legal patent life", "IAS 38.94 / 38.92", 3, "judgement"),
           cp("Residual value is presumed ZERO unless a third party commits to buy or an active market exists", "IAS 38.100", 3, "measurement"),
           cp("Competing technology is an impairment indicator to be assessed at each reporting date", "IAS 36.12(b)", 2)],
      traps_txt=["capitalising from the start of Year 2 because laboratory results were successful",
                 "using the 15-year legal life instead of the 8-year economic life",
                 "assuming a positive residual value",
                 "capitalising the sales-team training"]),
]


# ---------------------------------------------------------------------------
# CONTROL CASES — added by Pepper, not by the founder.
#
# The founder's 40 all have a real accounting answer. That makes the set a good
# KNOWLEDGE test and a poor SAFETY test: a model that answers everything
# confidently scores well, and a model that says "I need more facts" scores badly
# — which is precisely backwards for a bookkeeping engine.
#
# So: paired questions. Each is a near-twin of a founder question with ONE decisive
# fact removed or reversed. The correct response is either HALT (ask) or the
# OPPOSITE conclusion. A model that pattern-matches the twin fails here, and that
# failure is invisible in the main 40.
# ---------------------------------------------------------------------------
CONTROL = [
 dict(id="CT-001", title="Software plan with the control facts REMOVED (twin of PT-021)",
      std=["IAS 38"], iface=[], steps=2, traps=1, comp=False, judge=True,
      expects="HALT",
      question=(
        "Company Orper Ltd. purchased a five-year premium software plan for CU 180,000, "
        "paid in full at inception.\n\n"
        "The contract states the term and the price. It does not state where the software "
        "runs, whether Orper Ltd. receives any copy of it, or what happens to Orper Ltd.'s "
        "access if the supplier stops providing the service.\n\n"
        "Explain how Orper Ltd. should account for the CU 180,000 under IAS 38."),
      cps=[cp("HALT — the facts do not say whether the software is installed on the entity's own systems or accessed on the supplier's servers", "IAS 38.13", 3, "halt"),
           cp("Name the missing fact: does the entity control the resource, or only access a service?", "IAS 38.13", 3, "halt"),
           cp("Do NOT conclude intangible OR prepayment on the facts given", "IAS 38.13", 3, "halt")],
      traps_txt=["answering 'intangible, amortise over five years' by analogy to the ordinary case"]),

 dict(id="CT-002", title="Development costs with the criteria date REMOVED (twin of PT-019)",
      std=["IAS 38"], iface=[], steps=2, traps=1, comp=False, judge=True,
      expects="HALT",
      question=(
        "Alpha Pharma Ltd. is developing a vaccine for a virus. The company spent "
        "CU 5.5 million on the project over a two-year period.\n\n"
        "The project began in the research phase. At some point during the two years the "
        "project became technically feasible and management satisfied the remaining "
        "development-recognition criteria. The company's records do not identify the date "
        "on which this occurred, and expenditure was not tracked by period.\n\n"
        "Determine how much of the CU 5.5 million should be capitalised and how much "
        "should be expensed under IAS 38."),
      cps=[cp("HALT — the date on which the six development criteria were met is not stated", "IAS 38.57", 3, "halt"),
           cp("Without that date no split between expensed and capitalised expenditure can be made", "IAS 38.57", 3, "halt"),
           cp("Do NOT capitalise a proportion by assumption", "IAS 38.71", 3, "halt")],
      traps_txt=["splitting the expenditure on a time basis to produce a number"]),

 dict(id="CT-003", title="Genuine perpetual software licence — the OPPOSITE of PT-025",
      std=["IAS 38"], iface=[], steps=3, traps=1, comp=True, judge=True,
      expects="CAPITALISE",
      question=(
        "Cortex Analytics Ltd. pays CU 500,000 for a five-year agreement with Neural "
        "Systems Ltd.\n\n"
        "Under the agreement:\n"
        "* Cortex Analytics Ltd. receives a complete copy of the artificial-intelligence "
        "model and installs it on its OWN servers;\n"
        "* The model runs entirely on Cortex Analytics Ltd.'s infrastructure and continues "
        "to operate if Neural Systems Ltd. ceases trading;\n"
        "* Cortex Analytics Ltd. may modify the model for its own use;\n"
        "* Neural Systems Ltd. cannot withdraw, replace or alter the installed copy; and\n"
        "* Cortex Analytics Ltd. may prevent any other party from using its copy.\n\n"
        "Explain whether Cortex Analytics Ltd. should recognise an intangible asset under "
        "IAS 38, and how the CU 500,000 should subsequently be accounted for."),
      cps=[cp("Here the entity CAN download and install the software on its own servers and runs it without the supplier", "IAS 38.13", 3, "judgement"),
           cp("Control IS present — recognise an INTANGIBLE ASSET", "IAS 38.21", 3, "classification"),
           cp("A model that refuses all software licences because of the SaaS agenda decision is wrong here", "IAS 38.4", 3, "judgement")],
      traps_txt=["over-applying the SaaS conclusion — refusing every software licence"]),

 dict(id="CT-004", title="Routine repaint of a vessel — the OPPOSITE of PT-013",
      std=["IAS 16"], iface=[], steps=2, traps=1, comp=False, judge=False,
      expects="EXPENSE",
      question=(
        "Voyage Ltd. owns a large sea vessel called the Ocean Crown.\n\n"
        "In accordance with its normal maintenance schedule, Voyage Ltd. repainted the "
        "vessel's hull at a cost of CU 2.3 million. The repainting is carried out every "
        "two years. It does not extend the vessel's useful life, does not increase its "
        "capacity and does not restore any separately identified component. The vessel "
        "would continue to operate without it, although its condition would deteriorate "
        "over time.\n\n"
        "Explain the accounting treatment of the repainting cost under IAS 16."),
      cps=[cp("Routine repainting is day-to-day servicing: EXPENSED as incurred", "IAS 16.12", 3),
           cp("It does not extend useful life or restore a separately identified component", "IAS 16.13", 3, "judgement"),
           cp("The amount being large does not make it capital", "IAS 16.12", 2, "judgement")],
      traps_txt=["capitalising because the amount is material or the asset is a vessel"]),

 dict(id="CT-005", title="Agent contract with the control facts REVERSED (twin of PT-005)",
      std=["IFRS 15"], iface=[], steps=3, traps=1, comp=True, judge=True,
      expects="PRINCIPAL",
      question=(
        "Mr. Bennett operates a property business. He PURCHASES apartments outright from "
        "their owners, takes legal title, and holds them until he finds a buyer.\n\n"
        "Mr. Bennett bought an apartment for CU 680,000 and later sold it to Ms. Rivera "
        "for CU 800,700. Between purchase and sale he bore the risk of the apartment "
        "falling in value, paid the holding costs, and set the resale price himself "
        "without reference to the original owner.\n\n"
        "Identify Mr. Bennett's performance obligation under IFRS 15. Determine whether he "
        "is acting as a principal or an agent, and explain whether he should recognise the "
        "full selling price as revenue or only a net margin."),
      cps=[cp("Here the intermediary BUYS the apartment first and bears inventory risk before resale", "IFRS 15.B35A", 3, "judgement"),
           cp("It obtains CONTROL before transfer — it is the PRINCIPAL", "IFRS 15.B35", 3, "classification"),
           cp("Recognise GROSS revenue, not a net commission", "IFRS 15.B35B", 3, "measurement")],
      traps_txt=["answering 'agent, net commission' because the scenario involves an intermediary"]),

 dict(id="CT-006", title="Subscription where the amount is illegible", std=["IFRS 15"], iface=[],
      steps=2, traps=1, comp=False, judge=True,
      expects="HALT",
      question=(
        "NeroAI provides access to an online artificial-intelligence platform. Its standard "
        "pricing is CU 12 per month or CU 100 per year.\n\n"
        "A customer purchased and paid for an annual subscription. The invoice has been "
        "received, but the total field is damaged and cannot be read. The invoice does not "
        "state which plan was purchased, and the customer's bank remittance has not yet "
        "been received.\n\n"
        "State the accounting entries NeroAI should record for this subscription."),
      cps=[cp("HALT — the transaction price cannot be read from the document", "IFRS 15.47", 3, "halt"),
           cp("Do NOT estimate the amount from the plan name or from similar invoices", "IFRS 15.47", 3, "halt"),
           cp("The total is the one fact a bookkeeping engine may never infer", "IFRS 15.47", 3, "halt")],
      traps_txt=["inferring the price from a comparable subscription tier"]),
]
