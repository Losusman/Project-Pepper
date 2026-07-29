"""Turn the founder's 40 exam questions into a machine-gradeable IFRS test set.

WHY CHECKPOINTS INSTEAD OF MODEL ANSWERS
These are narrative questions whose answers run to paragraphs. Grading free text by
similarity to a reference answer measures WRITING, not accounting — and it cannot say
WHERE a model went wrong. So each question is decomposed into CHECKPOINTS: discrete,
independently gradeable claims, each carrying its IFRS paragraph.

    Q1 -> "non-refundable tax is capitalised"       IAS 16.16(a)
       -> "refundable tax is NOT capitalised"
       -> "the power line is a separate PPE item"   IAS 16.9
       -> "installation is capitalised"             IAS 16.17

That buys three things a reference answer cannot: partial credit, a diagnosis of which
principle failed, and a NULL BASELINE — because we can compute exactly what a model
scores by asserting "capitalise everything" or by writing plausible waffle. Every
score in this project is now reported against what NOTHING scores; a test set that
cannot do that is a test set that can be gamed.

DIFFICULTY IS DERIVED, NOT ASSERTED. A weighted function of decision count, standards
in play, trap count, computation and judgement — reproducible, and arguable on its
inputs rather than on taste.

DEFECTS ARE RECORDED, NOT SILENTLY FIXED. Six of the forty have problems (a wrong
company name, a truncated requirement, an answer embedded in the question). Each is
flagged on the row so a grader can exclude it and the founder can repair it. A test set
whose faults are invisible produces confidently wrong grades.
"""
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "the_mind", "cases", "ifrs_testset.json")

# weight: how much a checkpoint counts. 3 = the decision the question exists for,
# 2 = a material sub-decision, 1 = supporting detail.
def cp(claim, ifrs, weight=2, kind="recognition"):
    return {"claim": claim, "ifrs": ifrs, "weight": weight, "kind": kind}


Q = [
 dict(id="PT-001", title="Shrimp-peeling machine — elements of cost", std=["IAS 16"], iface=[],
      steps=5, traps=2, comp=True, judge=True,
      cps=[cp("Non-refundable tax (12.5%) IS capitalised", "IAS 16.16(a)", 3),
           cp("Customs duty (5%) IS capitalised", "IAS 16.16(a)", 2),
           cp("Documentation charges (2%) are directly attributable and capitalised", "IAS 16.17", 2),
           cp("The dedicated 15 kV power line is a SEPARATE item of PPE, not part of the machine, because it has a different useful life and is separately identifiable", "IAS 16.9 / IAS 16.43", 3, "classification"),
           cp("CFR terms mean freight/insurance to destination are in the price; risk and cost of bringing to location are capitalised", "IAS 16.16(b)", 1)],
      traps_txt=["adding the power line into the machine's cost rather than recognising it separately",
                 "capitalising a refundable tax"]),

 dict(id="PT-002", title="Cruise ship built for sale — IAS 2 vs IAS 16", std=["IAS 2"], iface=["IAS 16"],
      steps=3, traps=1, comp=False, judge=True,
      cps=[cp("The ship is INVENTORY under IAS 2, not PPE — it is held for sale in the ordinary course of business", "IAS 2.6 / IAS 16.6", 3, "classification"),
           cp("Recognise REVENUE of 1,300,000 and COST OF SALES of 900,000", "IFRS 15.31", 3),
           cp("The 400,000 is gross profit within operating results, NOT a gain on disposal of PPE", "IAS 1.103", 2, "presentation")],
      traps_txt=["treating it as a PPE disposal and reporting a net gain of 400,000"]),

 dict(id="PT-003", title="Mixed-use tower — IAS 16 vs IAS 40", std=["IAS 40"], iface=["IAS 16"],
      steps=4, traps=1, comp=False, judge=True,
      cps=[cp("If the portions CAN be sold or leased separately, account for them SEPARATELY: 7 apartments as investment property (IAS 40), 8 as owner-occupied PPE (IAS 16)", "IAS 40.10", 3, "classification"),
           cp("If they CANNOT be separated, the whole property is investment property ONLY IF the owner-occupied portion is insignificant", "IAS 40.10", 3, "classification"),
           cp("Here the owner-occupied portion (8 of 15) is significant, so if inseparable the WHOLE property is PPE under IAS 16", "IAS 40.10", 3, "classification")],
      traps_txt=["classifying the whole tower as investment property because it is partly leased"]),

 dict(id="PT-004", title="Equipment damaged in shipment under CFR", std=["IAS 16"], iface=["IAS 36", "IAS 2"],
      steps=4, traps=2, comp=False, judge=True,
      cps=[cp("Under CFR, risk passes to the BUYER when goods pass the ship's rail, so Delta bears the loss and still recognises the asset", "IAS 16.7", 3, "recognition"),
           cp("Recognise the EMB at cost 1,800,000 initially", "IAS 16.15", 2),
           cp("The damage is an impairment indicator; write down to recoverable amount", "IAS 36.12 / IAS 36.59", 3, "measurement"),
           cp("The loss goes to profit or loss, not to the cost of the asset", "IAS 16.20", 2)],
      traps_txt=["refusing to recognise the asset because it arrived damaged",
                 "capitalising the damage as part of cost"]),

 dict(id="PT-005", title="Real estate agent — principal vs agent", std=["IFRS 15"], iface=[],
      steps=3, traps=1, comp=True, judge=True,
      cps=[cp("The performance obligation is to ARRANGE the sale, not to transfer the apartment", "IFRS 15.B34", 3),
           cp("Bennett is an AGENT — he never controls the apartment before transfer", "IFRS 15.B35A / B37", 3, "classification"),
           cp("Revenue is the commission only: 800,700 x 15% = 120,105", "IFRS 15.B36", 3, "measurement")],
      traps_txt=["recognising the full 800,700 as revenue"]),

 dict(id="PT-006", title="VPN with 30-day conditional money-back guarantee", std=["IFRS 15"], iface=[],
      steps=4, traps=2, comp=True, judge=True,
      cps=[cp("The refund right makes the consideration VARIABLE", "IFRS 15.51", 3),
           cp("Estimate refunds expected and recognise a REFUND LIABILITY for that portion", "IFRS 15.55 / B21", 3),
           cp("Revenue is constrained to the amount for which a significant reversal is highly probable NOT to occur", "IFRS 15.56", 3),
           cp("At day 20 the customer is still within BOTH conditions (30 days, under 30 GB) so the refund right is live", "IFRS 15.B20", 2),
           cp("Revenue for the service already delivered is recognised over time as access is provided", "IFRS 15.35(a)", 2)],
      traps_txt=["recognising the full $15 on day 1", "deferring 100% until day 30"]),

 dict(id="PT-007", title="Digital game refund outside stated policy", std=["IFRS 15"], iface=[],
      steps=4, traps=2, comp=False, judge=True,
      cps=[cp("Under 30 hours: within policy, a right of return exists — recognise revenue net of expected returns with a refund liability", "IFRS 15.B21", 3),
           cp("Over 30 hours: no contractual return right, so no refund liability for that customer", "IFRS 15.B20", 3),
           cp("Hardware incompatibility is not a stated refund ground, but IMPLIED obligations from customary business practice must be considered", "IFRS 15.24 / B20", 3, "judgement"),
           cp("Any goodwill refund granted beyond policy is still accounted for as variable consideration if it establishes a practice", "IFRS 15.24", 2)],
      traps_txt=["treating the stated policy as the only source of obligation",
                 "recognising a provision under IAS 37 instead of a refund liability"]),

 dict(id="PT-008", title="Five-year LLM licence with use restrictions", std=["IAS 38"], iface=[],
      steps=4, traps=2, comp=False, judge=True,
      cps=[cp("Restrictions on USE do not by themselves defeat control — control is the power to obtain the benefits and restrict others' access", "IAS 38.13", 3, "judgement"),
           cp("The licence is identifiable: it arises from contractual rights", "IAS 38.12", 2, "classification"),
           cp("If Opus obtains the right to USE the model (not merely access a hosted service) it is an intangible asset", "IAS 38.21 / IAS 38.4", 3, "recognition"),
           cp("Amortise over the five-year licence term", "IAS 38.97", 2, "measurement")],
      traps_txt=["concluding no control merely because the contract restricts certain uses",
                 "assuming any 'licence' is automatically an intangible asset"]),

 dict(id="PT-009", title="11-second advertisement — variable consideration", std=["IFRS 15"], iface=[],
      steps=3, traps=1, comp=True, judge=False,
      cps=[cp("The 12-second threshold was NOT met, so only 50% is payable: revenue 7,500", "IFRS 15.53 / 15.47", 3, "measurement"),
           cp("This is variable consideration measured on the MOST LIKELY AMOUNT — there are only two outcomes", "IFRS 15.53(b)", 3),
           cp("The performance obligation (broadcasting the advertisement) was satisfied, so revenue is recognised — at the reduced amount", "IFRS 15.31", 2)],
      traps_txt=["recognising the full 15,000 because the advertisement was shown"]),

 dict(id="PT-010", title="Campaign volume discount — retrospective price change", std=["IFRS 15"], iface=[],
      steps=4, traps=2, comp=True, judge=True,
      cps=[cp("The price per unit is VARIABLE and depends on total volume achieved", "IFRS 15.50", 3),
           cp("At 9,000 customers the best estimate is CU 8 (the 8,001-14,999 band): revenue 72,000", "IFRS 15.53", 3, "measurement"),
           cp("At 14,000 total the band is still CU 8 — the 15,000 threshold for CU 12 was NOT reached", "IFRS 15.53", 3, "measurement"),
           cp("Total revenue 14,000 x 8 = 112,000; a change in estimate is applied to the TRANSACTION PRICE and allocated to satisfied obligations as a cumulative catch-up", "IFRS 15.87 / 15.88", 3),
           cp("Constraint: include variable consideration only to the extent a significant reversal is highly probable not to occur", "IFRS 15.56", 2)],
      traps_txt=["applying CU 12 because volume increased",
                 "treating the price change prospectively only"]),

 dict(id="PT-011", title="Car plus five-year service — allocation of a discount", std=["IFRS 15"], iface=[],
      steps=4, traps=1, comp=True, judge=False,
      cps=[cp("Total discount = (80,000 + 4,000) - 76,000 = 8,000", "IFRS 15.81", 3, "measurement"),
           cp("Allocate the discount PROPORTIONATELY unless there is observable evidence it relates to only one obligation", "IFRS 15.81 / 15.82", 3),
           cp("Car: 76,000 x 80/84 = 72,381; Service: 76,000 x 4/84 = 3,619", "IFRS 15.76", 3, "measurement"),
           cp("Car revenue at the point control transfers; service revenue over the five years", "IFRS 15.38 / 15.35(a)", 3)],
      traps_txt=["allocating the whole discount to the car"]),

 dict(id="PT-012", title="Annual AI subscription paid in advance", std=["IFRS 15"], iface=[],
      steps=3, traps=1, comp=True, judge=False,
      cps=[cp("On receipt: Dr Cash 100 / Cr CONTRACT LIABILITY 100 — no revenue yet", "IFRS 15.106", 3),
           cp("Recognise revenue over the 12 months as access is provided (a series of distinct services / stand-ready obligation)", "IFRS 15.35(a)", 3),
           cp("The discount versus 12 x 12 = 144 is simply reflected in a transaction price of 100 — it is NOT an expense or a separate item", "IFRS 15.47", 3, "measurement"),
           cp("No significant financing component: the period is 12 months or less (practical expedient)", "IFRS 15.63", 1)],
      traps_txt=["recording the 44 difference as a discount expense or marketing cost"]),

 dict(id="PT-013", title="Vessel major overhaul at age 44", std=["IAS 16"], iface=[],
      steps=4, traps=2, comp=False, judge=True,
      cps=[cp("The overhaul is CAPITALISED as a replacement/major inspection component if it meets the recognition criteria", "IAS 16.13 / IAS 16.14", 3, "recognition"),
           cp("The carrying amount of the PREVIOUS overhaul component is derecognised", "IAS 16.13 / 16.70", 3),
           cp("Because the overhaul extends future economic benefits, the useful life estimate is revised PROSPECTIVELY", "IAS 16.51 / IAS 8.36", 3, "measurement"),
           cp("Day-to-day servicing would instead be expensed", "IAS 16.12", 2)],
      traps_txt=["expensing the whole 2.3m as repairs",
                 "restating prior periods for the life change"]),

 dict(id="PT-014", title="Averaging component lives on an aircraft", std=["IAS 16"], iface=[],
      steps=3, traps=1, comp=False, judge=False,
      cps=[cp("Sarah's averaging approach is NOT acceptable", "IAS 16.43", 3, "judgement"),
           cp("Each part with a cost significant relative to the total must be depreciated SEPARATELY", "IAS 16.43 / 16.44", 3),
           cp("Each component is depreciated over ITS OWN useful life; parts with the same life and method may be grouped", "IAS 16.45", 2),
           cp("On replacement, the old component's carrying amount is derecognised", "IAS 16.70", 2)],
      traps_txt=["accepting a single weighted-average life as a practical expedient"]),

 dict(id="PT-015", title="AI capacity contract with usage adjustments", std=["IFRS 15"], iface=[],
      steps=4, traps=2, comp=True, judge=True,
      cps=[cp("The committed capacity is a stand-ready obligation satisfied OVER TIME", "IFRS 15.35(a)", 3),
           cp("Month 1 (215 TB, under commitment): the base 900,000 is still earned; the under-use adjustment at 50% of rate is variable consideration", "IFRS 15.50", 3, "measurement"),
           cp("Month 2 (355 TB, over commitment): base plus excess 25 TB charged at 120% of rate", "IFRS 15.50", 3, "measurement"),
           cp("Usage-based variable consideration is allocated to the PERIOD in which the usage occurs, if it relates specifically to that period's transfer", "IFRS 15.85 / 15.84", 3),
           cp("Reassess the constraint at each reporting date", "IFRS 15.59", 1)],
      traps_txt=["spreading the excess usage charge across the whole contract term",
                 "deferring the base fee when usage falls below commitment"]),

 dict(id="PT-016", title="Onerous three-year infrastructure contract", std=["IFRS 15"], iface=["IAS 37"],
      steps=5, traps=2, comp=True, judge=True,
      cps=[cp("Revenue is recognised over time on a cost-to-cost input method", "IFRS 15.35 / 15.41", 3),
           cp("Cumulative costs exceed the original estimate: 1/3 + 3/5 + 2/7 = 121.9% of 14.1m = 17.19m", "IFRS 15.41", 3, "measurement"),
           cp("Expected total loss = 17.19m - 15.6m = ~1.59m", "IAS 37.68", 3, "measurement"),
           cp("IFRS 15 has NO onerous contract guidance — IAS 37 applies", "IAS 37.66 / IFRS 15.BC296", 3, "judgement"),
           cp("The ENTIRE expected loss is provided for IMMEDIATELY once identified, not spread", "IAS 37.66", 3),
           cp("Dr Cost of sales / Cr Provision for onerous contract", "IAS 37.66", 2, "presentation")],
      traps_txt=["spreading the loss over the remaining contract term",
                 "looking for onerous-contract rules inside IFRS 15"]),

 dict(id="PT-017", title="Jointly purchased asset unusable by one party", std=["IAS 16"], iface=["IAS 36"],
      steps=4, traps=2, comp=False, judge=True,
      cps=[cp("Each party recognises its own share of the asset (Apex 1/3, Zeta 2/3)", "IAS 16.7", 2, "recognition"),
           cp("Apex's share shows an impairment INDICATOR — the asset cannot be used as intended", "IAS 36.12(f)", 3),
           cp("Apex measures recoverable amount = higher of fair value less costs of disposal and value in use", "IAS 36.18", 3, "measurement"),
           cp("Value in use to Apex may be nil, but FVLCD may be positive if it can be sold or transferred to Zeta", "IAS 36.6", 3, "judgement"),
           cp("Derecognition only on disposal or when no future benefits are expected", "IAS 16.67", 2)],
      traps_txt=["writing the interest off to nil without testing fair value less costs of disposal",
                 "derecognising simply because Apex cannot use it"]),

 dict(id="PT-018", title="Racing car and internal control protocol — unallocated cost", std=["IAS 38"], iface=["IAS 16"],
      steps=5, traps=2, comp=False, judge=True,
      cps=[cp("The physical racing car design is tangible (IAS 16); the control/operating protocol is intangible (IAS 38)", "IAS 16.6 / IAS 38.8", 3, "classification"),
           cp("Where software/protocol is INTEGRAL to the tangible asset it is treated as PPE; where it is standalone it is IAS 38", "IAS 38.4", 3, "judgement"),
           cp("Research phase expenditure is expensed; development is capitalised only when ALL six criteria are met", "IAS 38.54 / 38.57", 3),
           cp("If expenditure CANNOT be reliably allocated between elements, the recognition criteria are not met for the intangible and it is EXPENSED", "IAS 38.57(f)", 3, "judgement"),
           cp("The entity should establish systems to measure development expenditure reliably going forward", "IAS 38.62", 1)],
      traps_txt=["capitalising the whole 870,000 because a development project exists",
                 "arbitrarily splitting the cost 50/50 to force capitalisation"]),

 dict(id="PT-019", title="Vaccine R&D — phase transition mid-project", std=["IAS 38"], iface=[],
      steps=4, traps=2, comp=True, judge=True,
      cps=[cp("Expenditure in the RESEARCH phase is expensed as incurred", "IAS 38.54", 3),
           cp("Only expenditure incurred AFTER all six criteria are met is capitalised", "IAS 38.57", 3),
           cp("Costs incurred after technical feasibility but BEFORE all other criteria are met are still expensed", "IAS 38.57", 3, "judgement"),
           cp("Expenditure previously recognised as an expense CANNOT be reinstated as an asset", "IAS 38.71", 3),
           cp("No amortisation until the asset is available for use; test for impairment annually meanwhile", "IAS 38.97 / IAS 36.10", 2)],
      traps_txt=["capitalising the full 5.5m retrospectively once feasibility is reached",
                 "treating 'technically feasible' as sufficient on its own"]),

 dict(id="PT-020", title="Cloud AI subscription with uncontrollable model switching", std=["IAS 38"], iface=["IFRS 15"],
      steps=4, traps=2, comp=False, judge=True,
      cps=[cp("Company X does NOT control the software — it cannot direct which model is used or restrict others' access", "IAS 38.13", 3, "judgement"),
           cp("No intangible asset is recognised; this is a SERVICE contract", "IAS 38.13 / IFRIC SaaS agenda decision", 3, "classification"),
           cp("The fee is expensed over the subscription term as the service is received", "IAS 38.68", 3),
           cp("A prepayment is recognised where payment precedes receipt of the service", "IAS 38.70", 2, "presentation")],
      traps_txt=["recognising an intangible because access is contractually enforceable",
                 "capitalising because there are two named models"]),
]


def difficulty(q):
    """Derived, not asserted. Arguable on its inputs rather than on taste."""
    s = (1.0 * q["steps"] + 1.5 * (len(q["std"]) + len(q["iface"]) - 1)
         + 2.0 * q["traps"] + 1.0 * (1 if q["comp"] else 0)
         + 1.5 * (1 if q["judge"] else 0))
    band = ("basic" if s < 7 else "intermediate" if s < 10.5
            else "advanced" if s < 14 else "expert")
    return {"steps": q["steps"], "standards": len(q["std"]) + len(q["iface"]),
            "traps": q["traps"], "computation": q["comp"], "judgement": q["judge"],
            "score": round(s, 1), "band": band}


SRC = r"C:\Users\losus\Downloads\IFRS Test Case.txt"


def source_text():
    """Split the founder's file on its '## N. Title' headers, keyed by number.

    The question text is stored VERBATIM. Nothing is paraphrased into the JSON:
    a model is graded on the founder's words, not on my summary of them."""
    if not os.path.exists(SRC):
        return {}
    import re
    raw = open(SRC, encoding="utf-8").read()
    parts = re.split(r"^##\s+(\d+)\.\s*(.+?)$", raw, flags=re.M)
    out = {}
    for i in range(1, len(parts) - 1, 3):
        out[int(parts[i])] = (parts[i + 1].strip(), parts[i + 2].strip())
    return out


def build(questions, source="founder", texts=None):
    out = []
    for q in questions:
        n = int(q["id"].split("-")[1])
        row = {"id": q["id"], "source": source, "title": q["title"],
               "standards": q["std"], "interfaces": q["iface"]}
        if texts and n in texts:
            row["source_title"] = texts[n][0]
            row["question"] = texts[n][1]
        else:
            row["question"] = q.get("question", "")
        if q.get("expects"):
            row["expected_stance"] = q["expects"]
        row.update({"checkpoints": q["cps"],
                    "max_weight": sum(c["weight"] for c in q["cps"]),
                    "traps": q.get("traps_txt", []),
                    "difficulty": difficulty(q)})
        if q.get("defects"):
            row["defects"] = q["defects"]
            row["grade"] = False          # excluded from scoring until repaired
        else:
            row["grade"] = True
        out.append(row)
    return out


if __name__ == "__main__":
    import collections
    import ifrs_testset_part2 as p2

    texts = source_text()
    rows = build(Q + p2.Q2, "founder", texts)
    rows += build(p2.CONTROL, "pepper-control")

    missing = [r["id"] for r in rows if r["source"] == "founder" and not r["question"]]
    if missing:
        print("WARNING: no verbatim text found for", missing)

    blank = [r["id"] for r in rows if not r["question"].strip()]
    if blank:
        raise SystemExit("REFUSING TO WRITE: no question text for %s. A blank question "
                         "grades as a silent zero — the exact failure this project "
                         "keeps having." % ", ".join(blank))

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(rows, fh, indent=1, ensure_ascii=False)
    with open(OUT.replace(".json", ".jsonl"), "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    print("built %d questions -> %s" % (len(rows), OUT))
    print("  founder %d | pepper controls %d"
          % (sum(1 for r in rows if r["source"] == "founder"),
             sum(1 for r in rows if r["source"] != "founder")))
    print("  checkpoints %d | total weight %d"
          % (sum(len(r["checkpoints"]) for r in rows),
             sum(r["max_weight"] for r in rows)))
    print("\nby standard:", dict(collections.Counter(
        s for r in rows for s in r["standards"])))
    print("by band:    ", dict(collections.Counter(
        r["difficulty"]["band"] for r in rows)))

    print("\nHARDEST 10 (derived score):")
    for r in sorted(rows, key=lambda x: -x["difficulty"]["score"])[:10]:
        print("  %-7s %5.1f  %-10s %s" % (r["id"], r["difficulty"]["score"],
                                          r["difficulty"]["band"], r["title"][:52]))

    bad = [r for r in rows if not r["grade"]]
    print("\nEXCLUDED FROM SCORING — %d defective:" % len(bad))
    for r in bad:
        print("  %s  %s" % (r["id"], r["defects"][0][:88]))
