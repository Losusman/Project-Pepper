"""Refuse to ship a Mind that is thin, inert, or fitted to its own test set.

    py tools/mind_gate.py            run every gate
    py tools/mind_gate.py --report   show the numbers without failing the build

This is the PROACTIVE half of the coverage problem. tools/principle_gap.py tells you
what is missing after you go looking; this fails the build when it happens, so nobody
has to go looking. It is wired into the suite.

WHY IT COUNTS LIVE RULES, NOT FILES

The IAS 38 mind held ten .md files and abstained on almost everything, because FIVE OF
THE TEN HAD EMPTY TRIGGERS and could never fire. All twelve IFRS 15 files had no rule
line at all. A directory listing said the standard was covered; the engine said ASK.

So a paragraph counts as covered only when a principle CITES it AND carries a
non-empty trigger set AND declares an effect. Anything else is a document, not a rule,
and this gate does not credit documents.

GATE 3 IS THE ONE THAT PROTECTS AGAINST ME

Coverage and liveness can both be satisfied by writing triggers copied out of the
failing probes. That produces a perfect score and an engine that has learned nothing —
the same degenerate metric as always, wearing the Mind's clothes. It happened while
authoring this tranche: the engine went 54.5% -> 100% partly because I extended
triggers with one eye on the failures.

The defence is a HELD-OUT set, worded independently of the probes, describing the same
economic substance in the vocabulary a real bank line or invoice subject would use. A
rule that generalises fires on both. A rule fitted to the probe fires on one. The gate
demands the held-out score stay within a margin of the probe score, so buying probe
accuracy with overfitting shows up as a widening gap rather than as a better number.
"""
import argparse
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
PRINCIPLES = os.path.join(ROOT, "the_mind", "principles")

# Floors. Deliberately below today's numbers: a gate set at exactly today's value
# fails on the next honest edit and gets disabled, which is worse than no gate.
FLOORS = {"IAS 16": 0.30, "IAS 38": 0.30}
MIN_LIVE_RULES = {"IAS 16": 12, "IAS 38": 7}
MAX_OVERFIT_GAP = 25.0        # probe% - heldout%, in points

DECISION_PARAS = {
 "IAS 16": ["7", "10", "11", "12", "13", "14", "15", "16", "17", "19", "20", "20A",
            "22", "23", "43", "44", "45", "50", "51", "53", "55", "56", "58", "60",
            "61", "63", "65", "67", "68", "69", "70", "71", "72", "31", "39", "40", "41"],
 "IAS 38": ["9", "10", "11", "12", "13", "15", "17", "18", "21", "22", "23", "24",
            "25", "26", "27", "28", "29", "30", "33", "48", "51", "54", "55", "56",
            "57", "58", "59", "62", "63", "65", "66", "68", "69", "70", "71", "88",
            "90", "92", "94", "96", "97", "98", "100", "104", "107", "108", "109"],
}
DIRS = {"IAS 16": "ias16", "IAS 38": "ias38", "IFRS 15": "ifrs15"}

# HELD-OUT PROBES. Written to describe the same economic substance as the corpus in
# INDEPENDENT wording — the phrasing a bank line or an invoice subject would actually
# carry. No sentence here appears in the harness, and none was consulted while
# authoring triggers.
HELD_OUT = [
 ("IAS 16", "CAPITALISE",              "Purchase of a CNC lathe for the workshop"),
 # parent flag: a directly-attributable cost with no parent asset is CORRECTLY expensed
 # (the orphan-ATTACH rule). Held-out entries that describe a cost attaching to an asset
 # must say so, or the gate tests a situation the pipeline never produces.
 ("IAS 16", ("CAPITALISE", "ATTACH"),  "Freight and rigging to bring the press into position", True),
 ("IAS 16", "EXPENSE",                 "Annual boiler service under the maintenance contract"),
 ("IAS 16", "EXPENSE",                 "Repainting the warehouse exterior"),
 ("IAS 16", "CAPITALISE_REPLACEMENT",  "Replacement compressor unit for the chiller"),
 ("IAS 16", "NOT_IN_SCOPE",            "Warehouse unit let to a third party as investment property"),
 ("IAS 16", "NOT_IN_SCOPE",            "Vehicles built for sale and held for sale to customers"),
 ("IAS 16", "DERECOGNISE",             "Disposal of the old forklift on sale to a dealer"),
 ("IAS 16", "NO_DEPRECIATION",         "Freehold land acquired adjacent to the depot"),
 ("IAS 16", ("CAPITALISE", "ATTACH"),  "Direct labour capitalised on the self-constructed silo", True),
 ("IAS 38", "CAPITALISE",              "Acquisition of a registered design right from a third party"),
 ("IAS 38", "CAPITALISE",              "Trademark bought from a competitor on exit"),
 ("IAS 38", "EXPENSE",                 "Exploratory work evaluating candidate compounds"),
 ("IAS 38", "EXPENSE",                 "Investigating whether the process can be automated"),
 ("IAS 38", "EXPENSE",                 "Analytics suite running on the vendor's platform, annual fee"),
 ("IAS 38", "EXPENSE",                 "Seat licences for a service hosted by the provider"),
 ("IAS 38", "EXPENSE",                 "Staff training on the new laboratory equipment"),
 ("IAS 38", "NOT_IN_SCOPE",            "Internally generated goodwill on the trading name"),
 ("IAS 38", "EXPENSE",                 "Project spend incurred before board approval of completion"),
 ("IAS 38", "ASK",                     "Annual platform fee, deployment arrangement not recorded"),
]


def rules_for(dirname):
    """(id, name, triggers, effect, priority, cited paragraphs) for each .md."""
    d = os.path.join(PRINCIPLES, dirname)
    out = []
    if not os.path.isdir(d):
        return out
    for f in sorted(os.listdir(d)):
        if not f.endswith(".md") or f == "INDEX.md":
            continue
        t = open(os.path.join(d, f), encoding="utf-8").read()
        m = re.search(r"^rule:\s*(\{.*\})\s*$", t, re.M)
        rid = re.search(r"^id:\s*(\S+)", t, re.M)
        rule = {}
        if m:
            try:
                rule = json.loads(m.group(1))
            except ValueError:
                rule = {"_bad_json": True}
        cited = set()
        for mm in re.finditer(r"(?:IAS\s*\d+|IFRS\s*\d+)[\s.]*(?:para(?:graph)?s?\s*)?"
                              r"(B?\d{1,3}[A-Z]?)(?:\s*[–—-]\s*(B?\d{1,3}[A-Z]?))?", t):
            a, b = mm.group(1), mm.group(2)
            cited.add(a)
            if b and a.isdigit() and b.isdigit():
                for n in range(int(a), min(int(b), int(a) + 30) + 1):
                    cited.add(str(n))
        if rid:
            cited.add(rid.group(1).split(".")[-1])
        out.append({"file": f, "id": rid.group(1) if rid else None,
                    "triggers": rule.get("triggers") or [],
                    "effect": rule.get("effect"), "priority": rule.get("priority"),
                    "cited": cited, "bad_json": rule.get("_bad_json", False)})
    return out


def gate_coverage(report=False):
    fails = []
    print("\nGATE 1 — LIVE COVERAGE  (a paragraph counts only if a FIRING rule cites it)")
    for std, paras in DECISION_PARAS.items():
        rs = rules_for(DIRS[std])
        live = [r for r in rs if r["triggers"] and r["effect"]]
        inert = [r for r in rs if not r["triggers"] or not r["effect"]]
        covered = {p for p in paras for r in live if p in r["cited"]}
        pct = len(covered) / float(len(paras))
        ok = pct >= FLOORS[std] and len(live) >= MIN_LIVE_RULES[std]
        print("  %-9s %2d files | %2d LIVE, %2d inert | %2d/%2d paragraphs = %4.0f%% "
              "(floor %.0f%%)  %s"
              % (std, len(rs), len(live), len(inert), len(covered), len(paras),
                 pct * 100, FLOORS[std] * 100, "OK" if ok else "*** FAIL ***"))
        if inert and report:
            print("       inert (cannot fire): %s"
                  % ", ".join(r["file"] for r in inert))
        if not ok:
            fails.append("%s coverage %.0f%% with %d live rules"
                         % (std, pct * 100, len(live)))
    return fails


def gate_liveness(report=False):
    """Every rule that declares an effect must be able to fire."""
    fails = []
    print("\nGATE 2 — NO INERT RULES  (an effect with no triggers can never fire)")
    for std, d in DIRS.items():
        rs = rules_for(d)
        bad = [r for r in rs if r["effect"] and not r["triggers"]]
        broken = [r for r in rs if r["bad_json"]]
        norule = [r for r in rs if not r["effect"] and not r["triggers"]]
        print("  %-9s %2d files | %2d declare an effect with no triggers | %2d unparseable "
              "| %2d carry no rule at all" % (std, len(rs), len(bad), len(broken), len(norule)))
        if bad or broken:
            for r in bad + broken:
                print("       *** %s" % r["file"])
            fails.append("%s has %d unfireable rules" % (std, len(bad) + len(broken)))
        if norule and report:
            print("       reference-only (no rule line): %s"
                  % ", ".join(r["file"] for r in norule[:4])
                  + (" +%d" % (len(norule) - 4) if len(norule) > 4 else ""))
    return fails


def gate_generalisation(report=False):
    """Held-out wording the triggers were not authored against."""
    from backend.pepper.mind import principle_memory as pm
    print("\nGATE 3 — GENERALISATION  (held-out wording, never seen by the triggers)")
    minds = {s: pm.load_principles(os.path.join(PRINCIPLES, DIRS[s]))
             for s in ("IAS 16", "IAS 38")}
    right, wrong_committed, miss = 0, [], []
    for row in HELD_OUT:
        std, expect, probe = row[0], row[1], row[2]
        parent = row[3] if len(row) > 3 else False
        ok_set = (expect,) if isinstance(expect, str) else tuple(expect)
        got = pm.decide(probe, minds[std], cache=None, refiner=None,
                        has_parent_asset=parent)["effect"]
        if got in ok_set:
            right += 1
        elif got == "ASK":
            miss.append((std, probe, ok_set, got))
        else:
            wrong_committed.append((std, probe, ok_set, got))
    pct = 100.0 * right / len(HELD_OUT)

    probe_pct = None
    rep = os.path.join(ROOT, "books", "ifrs_engine_report.json")
    if os.path.exists(rep):
        probe_pct = json.load(open(rep, encoding="utf-8"))["summary"]["pct"]

    print("  held-out %d | correct %d (%.1f%%) | abstained %d | WRONG AND COMMITTED %d"
          % (len(HELD_OUT), right, pct, len(miss), len(wrong_committed)))
    fails = []
    if probe_pct is not None:
        gap = probe_pct - pct
        print("  probe set %.1f%% vs held-out %.1f%% -> gap %+.1f points (max %.0f)"
              % (probe_pct, pct, gap, MAX_OVERFIT_GAP))
        if gap > MAX_OVERFIT_GAP:
            print("  *** FAIL: the rules do far better on the wording they were authored")
            print("      against than on independent wording. That is overfitting, and the")
            print("      probe score is not a measure of the engine.")
            fails.append("overfit gap %+.1f points" % gap)
    if wrong_committed:
        print("  *** FAIL: confident WRONG verdicts on held-out wording:")
        for std, probe, ok, got in wrong_committed:
            print("      %-8s got %-22s expected %-24s %s"
                  % (std, got, "|".join(ok), probe[:44]))
        fails.append("%d wrong-committed on held-out" % len(wrong_committed))
    if miss and report:
        print("  abstained (safe, but not covered):")
        for std, probe, ok, got in miss:
            print("      %-8s expected %-24s %s" % (std, "|".join(ok), probe[:48]))
    return fails


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", action="store_true",
                    help="print the numbers, always exit 0")
    args = ap.parse_args()

    print("=" * 82)
    print("MIND GATE — the Mind must be thick, live, and not fitted to its own tests")
    print("=" * 82)
    fails = gate_coverage(args.report) + gate_liveness(args.report) \
        + gate_generalisation(args.report)

    print("\n" + "=" * 82)
    if fails and not args.report:
        print("REFUSING: %d gate(s) failed" % len(fails))
        for f in fails:
            print("  - %s" % f)
        return 1
    print("all gates passed" if not fails else "REPORT MODE — %d would fail" % len(fails))
    return 0


if __name__ == "__main__":
    sys.exit(main())
