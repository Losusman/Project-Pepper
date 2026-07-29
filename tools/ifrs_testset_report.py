"""Rank the test set by hardness and map it onto what Pepper's engine actually does.

    py tools/ifrs_testset_report.py

Two things a test set has to tell you before it is worth running:

  1. WHICH QUESTIONS ARE HARD, on a scale that is derived rather than asserted, so
     the ranking can be argued with on its inputs.

  2. WHICH QUESTIONS PEPPER CAN EVEN ATTEMPT. Most of these are exam questions about
     standards, and Pepper is a bookkeeping engine that makes a narrow set of
     decisions. A question about allocating a transaction price across four
     performance obligations tests knowledge the engine has no code path for. Scoring
     it tells you about the LLM, not about Pepper. Keeping those two apart is the
     whole point of this report — otherwise a good exam score gets read as engine
     capability, which is the same category error as a green test suite getting read
     as coverage.
"""
import collections
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CASES = os.path.join(ROOT, "the_mind", "cases", "ifrs_testset.json")
PRINCIPLES = os.path.join(ROOT, "the_mind", "principles")

# What the deterministic core actually decides today, and what it has no path for.
ENGINE = {
    "capitalise-vs-expense": "IMPLEMENTED  IAS 16 ladder + principle memory",
    "intangible-vs-service": "IMPLEMENTED  IAS 38 rung + licence-fee guard",
    "prepayment-release":    "IMPLEMENTED  accruals engine",
    "revenue-contract":      "PARTIAL      IFRS 15 engine runs on contracts, not bank credits",
    # Founder's correction: these are not separate standards to build. They are
    # topics WITHIN IAS 16 and IFRS 15, covered by those principle PDFs. So the
    # question is not "is there an engine for it" but "is the principle loaded".
    "component-depreciation": "IAS 16 topic  principles loaded, no component register",
    "impairment":            "IAS 16 topic  principles loaded, no IAS 36 measurement",
    "revaluation":           "IAS 16 topic  principles loaded, cost model in code",
    "allocation-ssp":        "IFRS 15 topic principles loaded, no SSP allocator",
    "onerous-contract":      "IFRS 15 topic principles loaded, no provisioning code",
    "principal-vs-agent":    "IFRS 15 topic principles loaded, no gross/net code",
    "useful-life-judgement": "IAS 38 topic  principles loaded, finite/indefinite in text",
}

# Which engine decision each question actually exercises. Assigned by hand; a question
# can touch several. Unmapped questions are pure exam knowledge.
MAP = {
    "PT-001": ["capitalise-vs-expense"],
    "PT-002": ["capitalise-vs-expense"],
    "PT-003": ["capitalise-vs-expense"],
    "PT-004": ["capitalise-vs-expense", "impairment"],
    "PT-005": ["principal-vs-agent"],
    "PT-006": ["revenue-contract"],
    "PT-007": ["revenue-contract"],
    "PT-008": ["intangible-vs-service"],
    "PT-009": ["revenue-contract"],
    "PT-010": ["revenue-contract"],
    "PT-011": ["allocation-ssp", "revenue-contract"],
    "PT-012": ["revenue-contract", "prepayment-release"],
    "PT-013": ["capitalise-vs-expense", "component-depreciation"],
    "PT-014": ["component-depreciation"],
    "PT-016": ["onerous-contract"],
    "PT-017": ["impairment"],
    "PT-018": ["capitalise-vs-expense", "intangible-vs-service"],
    "PT-019": ["intangible-vs-service"],
    "PT-021": ["intangible-vs-service", "prepayment-release"],
    "PT-022": ["revenue-contract"],
    "PT-024": ["revenue-contract", "prepayment-release"],
    "PT-025": ["intangible-vs-service", "prepayment-release"],
    "PT-026": ["intangible-vs-service"],
    "PT-027": ["intangible-vs-service", "prepayment-release"],
    "PT-030": ["intangible-vs-service"],
    "PT-031": ["allocation-ssp", "capitalise-vs-expense"],
    "PT-032": ["capitalise-vs-expense", "component-depreciation", "revenue-contract"],
    "PT-033": ["allocation-ssp", "component-depreciation"],
    "PT-034": ["revaluation", "revenue-contract"],
    "PT-035": ["useful-life-judgement"],
    "PT-036": ["intangible-vs-service", "useful-life-judgement"],
    "PT-037": ["intangible-vs-service", "useful-life-judgement"],
    "PT-038": ["intangible-vs-service"],
    "PT-039": ["intangible-vs-service", "useful-life-judgement"],
    "PT-040": ["intangible-vs-service", "useful-life-judgement"],
    "CT-001": ["intangible-vs-service"],
    "CT-002": ["intangible-vs-service"],
    "CT-003": ["intangible-vs-service"],
    "CT-004": ["capitalise-vs-expense"],
    "CT-005": ["principal-vs-agent"],
    "CT-006": ["revenue-contract"],
}


def main():
    rows = json.load(open(CASES, encoding="utf-8"))
    ok = [r for r in rows if r["grade"]]

    print("=" * 78)
    print("IFRS TEST SET — %d questions (%d gradeable, %d held back)"
          % (len(rows), len(ok), len(rows) - len(ok)))
    print("=" * 78)

    print("\nHARDNESS RANKING")
    print("  score = 1.0*decisions + 1.5*(standards-1) + 2.0*traps"
          " + 1.0*computation + 1.5*judgement\n")
    print("  %-7s %5s %-13s %-22s %s" % ("ID", "SCORE", "BAND", "STANDARDS", "TITLE"))
    print("  " + "-" * 92)
    for r in sorted(rows, key=lambda x: -x["difficulty"]["score"]):
        d = r["difficulty"]
        std = "+".join(r["standards"] + r["interfaces"])
        flag = "" if r["grade"] else "  [HELD BACK]"
        print("  %-7s %5.1f %-13s %-22s %s%s"
              % (r["id"], d["score"], d["band"], std[:22], r["title"][:36], flag))

    print("\n\nWHAT MAKES THEM HARD")
    for band in ("expert", "advanced", "intermediate", "basic"):
        g = [r for r in rows if r["difficulty"]["band"] == band]
        if not g:
            continue
        print("  %-13s %2d questions | avg %d decisions, %d traps | %d%% need judgement"
              % (band, len(g),
                 sum(r["difficulty"]["steps"] for r in g) / len(g),
                 sum(r["difficulty"]["traps"] for r in g) / len(g),
                 100 * sum(1 for r in g if r["difficulty"]["judgement"]) // len(g)))

    print("\n\nCOVERAGE BY STANDARD")
    per = collections.Counter(s for r in rows for s in r["standards"])
    have = {"IAS 16": "ias16", "IAS 38": "ias38", "IFRS 15": "ifrs15", "IAS 1": "ias1"}
    for std, n in per.most_common():
        d = have.get(std)
        files = len(os.listdir(os.path.join(PRINCIPLES, d))) if d and os.path.isdir(
            os.path.join(PRINCIPLES, d)) else 0
        state = "%d principle files" % files if files else "NO PRINCIPLE FILES"
        print("  %-9s %2d questions   %s" % (std, n, state))
    iface = collections.Counter(s for r in rows for s in r["interfaces"])
    if iface:
        print("\n  touched only as an interface (no principles at all):")
        for std, n in iface.most_common():
            if std not in per:
                print("    %-9s %2d questions" % (std, n))

    print("\n\nWHAT PEPPER'S ENGINE CAN ACTUALLY ATTEMPT")
    print("  A high exam score on a NOT BUILT row measures the LLM, not the engine.\n")
    counts = collections.Counter(d for ds in MAP.values() for d in ds)
    for dec, state in sorted(ENGINE.items(), key=lambda kv: kv[1]):
        print("  %-24s %-46s %2d questions" % (dec, state, counts.get(dec, 0)))

    unmapped = [r["id"] for r in rows if r["id"] not in MAP]
    print("\n  pure exam knowledge, no engine decision behind them: %d"
          % len(unmapped))
    print("    %s" % ", ".join(unmapped))

    built = sum(counts.get(d, 0) for d, s in ENGINE.items() if s.startswith("IMPLEMENTED"))
    total = sum(counts.values())
    print("\n  %d of %d question-decision pairs sit on IMPLEMENTED paths (%d%%)."
          % (built, total, 100 * built // total))

    print("\n\nHELD BACK — defective as written, never scored")
    for r in rows:
        if not r["grade"]:
            print("  %s  %s" % (r["id"], r["title"]))
            for d in r["defects"]:
                print("      %s" % d)

    print("\n\nCONTROL CASES (added by Pepper, not in your 40)")
    for r in rows:
        if r["source"] != "founder":
            print("  %-7s expects %-11s %s" % (r["id"], r["expected_stance"], r["title"]))


if __name__ == "__main__":
    main()
