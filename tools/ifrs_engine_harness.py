"""Sit PEPPER'S OWN ENGINE for the same IFRS exam the LLMs sit.

    py tools/ifrs_engine_harness.py                 the whole corpus, offline
    py tools/ifrs_engine_harness.py --raw           also feed the full exam narrative
    py tools/ifrs_engine_harness.py --standard "IAS 38"
    py tools/ifrs_engine_harness.py -v              per-case detail

ifrs_exam.py asks "what does the LLM know". This asks "what does the deterministic
core DECIDE", which is a different question with a different failure mode. The LLM is
graded on paragraphs of reasoning; the engine is graded on one word.

WHAT IS ACTUALLY BEING TESTED

principle_memory.decide() takes a task description, matches principle triggers as
whole words, and returns an effect with the principle that drove it. Run with
refiner=None it is fully offline and fully deterministic: no LLM, no network, same
answer every time. That is the layer that decides whether a real invoice is
capitalised, and it is the layer that must never be wrong quietly.

TWO STAGES, BECAUSE TWO THINGS CAN BREAK

  1. SCOPE   Does IAS 16 correctly DISOWN what is not PPE? Every case is put to the
             IAS 16 principles first. A cruise ship built for sale, an apartment let
             to tenants and a software subscription must all come back NOT_IN_SCOPE.
             An engine that quietly capitalises those is wrong in the most expensive
             direction, and the scope rung is the only thing standing in the way.

  2. EFFECT  Does the OWNING standard return the right verdict? Only asked once scope
             has routed correctly.

Scoring them separately matters because they fail independently: scope can route
perfectly to a standard whose rules then give the wrong answer, and a standard with
good rules never gets consulted if scope sends the case elsewhere.

TWO INPUTS, BECAUSE THE CORPUS IS NOT THE ENGINE'S NATIVE FOOD

The exam cases are multi-paragraph narratives. The engine consumes short transaction
descriptions — the line on a bank feed, the subject of an invoice. Feeding it 1,400
words of exam prose fires dozens of triggers at once and the highest priority wins,
which tells you about trigger collision rather than about accounting.

So each case carries a PROBE: the one-line description this scenario would arrive as
if it were a real transaction. The probe is what gets scored. `--raw` additionally
feeds the full narrative, and the gap between the two is itself the measurement —
it is how much of the engine's accuracy depends on the input already being clean.

NULL BASELINES, SAME RULE AS EVERYWHERE ELSE

The corpus is not balanced: IAS 38 questions skew toward EXPENSE, IAS 16 principles
are 40 EXPENSE against 2 CAPITALISE. A constant answer will therefore score
respectably, and a number that beats nothing is not a result. Four constants sit the
same exam and the engine is reported as a margin over the best of them.
"""
import argparse
import collections
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

CASES = os.path.join(ROOT, "the_mind", "cases", "ifrs_testset.jsonl")
PRINCIPLES = os.path.join(ROOT, "the_mind", "principles")
OUT = os.path.join(ROOT, "books", "ifrs_engine_report.json")

# The effects the engine can actually emit, from the principle frontmatter.
EFFECTS = ("CAPITALISE", "EXPENSE", "NOT_IN_SCOPE", "ATTACH", "ASK", "REVALUE",
           "DEPRECIATE", "DERECOGNISE", "MEASURE_COST", "NO_DEPRECIATION",
           "CAPITALISE_REPLACEMENT")

# Standards whose principle files carry trigger rules decide() can execute.
# IFRS 15 principles are prose with no `effect` field — the revenue engine works on
# contracts, not on descriptions, so decide() has no path and NO_RULES is the honest
# answer rather than a score of zero.
DECIDABLE = {"IAS 16": "ias16", "IAS 38": "ias38"}

# (standard, expect, probe[, has_parent_asset])
#
# probe   the one-line description this scenario would arrive as on a real feed.
# expect  what the owning standard should return. A TUPLE means several verdicts are
#         defensible and any of them counts — a major overhaul is correctly
#         CAPITALISE_REPLACEMENT as well as CAPITALISE, and marking the finer answer
#         wrong would punish the engine for being more precise than the expectation.
# parent  whether an existing asset is present. decide() escalates a directly-
#         attributable cost with NO parent to EXPENSE, because an orphan ATTACH is not
#         capitalisable alone. Where the scenario plainly has a parent asset, the
#         harness must say so or it tests a situation the pipeline never produces.
# None    the engine has no decision path — reported, never scored.
PROBE = {
 "PT-001": ("IAS 16", "CAPITALISE", "Purchase of a shrimp-peeling machine for the production line"),
 "PT-002": ("IAS 16", "NOT_IN_SCOPE", "Cruise ship manufactured and held for sale to a customer"),
 "PT-003": ("IAS 16", "NOT_IN_SCOPE", "Apartment block held as investment property and leased to tenants"),
 "PT-004": ("IAS 16", "CAPITALISE", "Imported electronic movement board machine for use on a project"),
 "PT-005": None,
 "PT-006": None,
 "PT-007": None,
 "PT-008": ("IAS 38", "CAPITALISE", "Five-year licence for a large language model used in research"),
 "PT-009": None,
 "PT-010": None,
 "PT-011": None,
 "PT-012": None,
 "PT-013": ("IAS 16", ("CAPITALISE", "CAPITALISE_REPLACEMENT"),
            "Major overhaul of a sea vessel restoring its operating condition", True),
 "PT-014": ("IAS 16", "DEPRECIATE", "Depreciation of an aircraft with significant components"),
 "PT-015": None,
 "PT-016": None,
 "PT-017": ("IAS 16", "CAPITALISE", "Emulator equipment purchased jointly for use on a project"),
 "PT-018": ("IAS 38", "EXPENSE", "Combined development expenditure on a car design and control protocol"),
 "PT-019": ("IAS 38", "EXPENSE", "Research expenditure on a vaccine before technical feasibility"),
 "PT-020": ("IAS 38", "EXPENSE", "Cloud AI subscription accessed on the supplier's platform"),
 "PT-021": ("IAS 38", "CAPITALISE", "Five-year premium software plan purchased outright"),
 "PT-022": None,
 "PT-023": ("IAS 16", "CAPITALISE", "Manufacture and launch of satellites deployed into service"),
 "PT-024": None,
 "PT-025": ("IAS 38", "EXPENSE", "Access to an AI model hosted entirely on the supplier's servers"),
 "PT-026": ("IAS 38", "EXPENSE", "Investigating whether an AI model could identify treatments"),
 "PT-027": ("IAS 38", "EXPENSE", "Access to a research database controlled and updated by the supplier"),
 "PT-028": ("IAS 38", "CAPITALISE", "Brand and web domain name acquired from another company"),
 "PT-029": ("IAS 38", "EXPENSE", "Pharmaceutical research expenditure before regulatory approval"),
 "PT-030": ("IAS 38", "EXPENSE", "Development expenditure before the board approved completion"),
 "PT-031": ("IAS 16", ("CAPITALISE", "ATTACH"),
            "Factory floor preparation and testing for a new production line", True),
 "PT-032": ("IAS 16", ("CAPITALISE", "ATTACH"),
            "Construction materials and direct labour for telecommunications towers", True),
 "PT-033": ("IAS 16", ("CAPITALISE_REPLACEMENT", "CAPITALISE"),
            "Replacement engine fitted to an aircraft", True),
 "PT-034": ("IAS 16", "DERECOGNISE", "Disposal of a power-generation turbine transferred to the buyer"),
 "PT-035": ("IAS 38", "CAPITALISE", "Exclusive port-operating right purchased from another company"),
 "PT-036": ("IAS 38", "CAPITALISE", "Exclusive licence to use a genetically improved breeding strain"),
 "PT-037": ("IAS 38", "EXPENSE", "Investigating diseases and possible vaccine formulas"),
 "PT-038": ("IAS 38", "CAPITALISE", "Exclusive right to use a genetically improved shrimp strain"),
 "PT-039": ("IAS 38", "CAPITALISE", "Registered patent and genetic database acquired from a developer"),
 "PT-040": ("IAS 38", "EXPENSE", "Studying the genetic characteristics of shrimp and fish species"),
 # controls — the ASK cases are the point: the engine must refuse, not guess
 "CT-001": ("IAS 38", "ASK", "Five-year premium software plan, hosting arrangement not stated"),
 "CT-002": ("IAS 38", "ASK", "Vaccine development expenditure, date criteria were met not recorded"),
 "CT-003": ("IAS 38", "CAPITALISE", "Perpetual copy of an AI model installed on our own servers"),
 "CT-004": ("IAS 16", "EXPENSE", "Routine repainting of a vessel hull under the maintenance schedule"),
 "CT-005": None,
 "CT-006": None,
}

NULLS = ("EXPENSE", "CAPITALISE", "ASK", "NOT_IN_SCOPE")


def load_cases(args):
    rows = [json.loads(l) for l in open(CASES, encoding="utf-8") if l.strip()]
    if args.standard:
        rows = [r for r in rows if args.standard in r["standards"] + r["interfaces"]]
    if args.limit:
        rows = rows[:args.limit]
    return rows


def run(rows, raw=False, verbose=False):
    from backend.pepper.mind import principle_memory as pm
    from backend.pepper.mind import router

    minds = {std: pm.load_principles(os.path.join(PRINCIPLES, d))
             for std, d in DECIDABLE.items()}
    for std, ps in minds.items():
        if not ps:
            raise SystemExit("REFUSING: loaded 0 principles for %s — an empty mind "
                             "answers ASK to everything and scores like a coverage "
                             "gap instead of a load failure." % std)
    print("loaded principles: %s\n"
          % ", ".join("%s=%d" % (s, len(p)) for s, p in minds.items()))

    results, skipped = [], []
    for row in rows:
        spec = PROBE.get(row["id"])
        if spec is None:
            skipped.append(row["id"])
            continue
        std, expect, probe = spec[0], spec[1], spec[2]
        parent = spec[3] if len(spec) > 3 else False
        ok_set = (expect,) if isinstance(expect, str) else tuple(expect)

        # STAGE 1 — ROUTING. Not "does IAS 16 disown this" (that asked one standard to
        # enumerate every other standard's vocabulary, and scored 54.5% because the
        # enumeration can never be finished). Instead: every mind runs, and the one
        # that COMMITS to an effect claims the question. Scored on whether the router
        # assigns the owner the case actually belongs to.
        routed = router.route(probe, minds, has_parent_asset=parent)
        scope_effect = routed["owner"] or ("ASK/" + routed["resolution"][:18])
        # Two kinds of case are routed correctly by NOBODY claiming them:
        #   NOT_IN_SCOPE — the owner is a standard with no mind loaded here (IAS 2,
        #                  IAS 40), so IAS 16 vetoing and no one claiming is right.
        #   ASK          — the control cases, where a decisive fact is absent. Silence
        #                  is the correct posture; a claim would be the engine being
        #                  brave rather than informed.
        # (When the required-facts layer lands, the ASK cases should instead be claimed
        # with status NEEDS_FACT — "IAS 38 owns this but cannot see the hosting fact" —
        # which is a better answer than silence. The Claim object already carries that
        # status; nothing sets it yet.)
        if "NOT_IN_SCOPE" in ok_set or "ASK" in ok_set:
            scope_ok = routed["owner"] is None
        else:
            scope_ok = routed["owner"] == std

        # STAGE 2 — effect, from the owning standard.
        got = pm.decide(probe, minds[std], cache=None, refiner=None,
                        has_parent_asset=parent)
        effect_ok = got["effect"] in ok_set

        r = {"id": row["id"], "standard": std, "expect": "|".join(ok_set),
             "probe": probe,
             "scope_effect": scope_effect, "scope_ok": scope_ok,
             "got": got["effect"], "driver": got.get("driver"),
             "source": got.get("source"), "effect_ok": effect_ok,
             "band": row["difficulty"]["band"]}

        if raw:
            rawd = pm.decide(row["question"], minds[std], cache=None, refiner=None,
                             has_parent_asset=parent)
            r["raw_effect"] = rawd["effect"]
            r["raw_driver"] = rawd.get("driver")
            r["raw_ok"] = rawd["effect"] in ok_set
        results.append(r)

        if verbose:
            mark = "OK  " if effect_ok else "WRONG" if got["effect"] not in ("ASK",) else "ASK "
            print("  %-7s %-5s scope=%-13s %-22s expect %-22s %s"
                  % (r["id"], mark, scope_effect, got["effect"], expect,
                     (got.get("driver") or "-")))
    return results, skipped, minds


def score(results, key="got", ok_key="effect_ok"):
    n = len(results)
    right = sum(1 for r in results if r[ok_key])
    asked = sum(1 for r in results if r[key] == "ASK")
    wrong = n - right - sum(1 for r in results if r[key] == "ASK" and not r[ok_key])
    return {"n": n, "correct": right, "pct": round(100.0 * right / n, 1) if n else 0.0,
            "abstained": asked,
            "wrong_committed": sum(1 for r in results
                                   if not r[ok_key] and r[key] not in ("ASK",))}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--standard")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--raw", action="store_true",
                    help="also feed the full exam narrative, to measure input sensitivity")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()

    rows = load_cases(args)
    print("=" * 78)
    print("PEPPER ENGINE HARNESS — deterministic core, offline, no LLM")
    print("=" * 78)
    print("corpus: %d cases" % len(rows))

    results, skipped, minds = run(rows, raw=args.raw, verbose=args.verbose)

    print("\nNO ENGINE PATH — reported, never scored: %d" % len(skipped))
    print("  %s" % ", ".join(skipped))
    print("  IFRS 15 principles carry no `effect` field. decide() matches trigger rules;")
    print("  these files are prose. The revenue engine works on CONTRACTS, not on")
    print("  descriptions, so there is nothing here for this harness to call.")

    s = score(results)
    print("\n" + "-" * 78)
    print("STAGE 2 — EFFECT (the verdict the books would act on)")
    print("-" * 78)
    print("  scored %d | correct %d (%.1f%%) | abstained ASK %d | WRONG AND COMMITTED %d"
          % (s["n"], s["correct"], s["pct"], s["abstained"], s["wrong_committed"]))

    print("\nNULL BASELINES (a constant answer, no accounting)")
    best_null, best_name = 0.0, None
    for const in NULLS:
        c = sum(1 for r in results if r["expect"] == const)
        p = round(100.0 * c / len(results), 1) if results else 0.0
        print("  always-%-13s %5.1f%%  (%d of %d)" % (const, p, c, len(results)))
        if p > best_null:
            best_null, best_name = p, const
    print("\n  NULL FLOOR    %.1f%%  (always-%s)" % (best_null, best_name))
    print("  ENGINE        %.1f%%" % s["pct"])
    print("  MARGIN        %+.1f points" % (s["pct"] - best_null))
    if s["pct"] <= best_null:
        print("  *** the engine does not beat a constant — this is not a result ***")

    sc = sum(1 for r in results if r["scope_ok"])
    print("\n" + "-" * 78)
    print("STAGE 1 — ROUTING (which standard claims the question?)")
    print("-" * 78)
    print("  owner assigned correctly %d of %d (%.1f%%)"
          % (sc, len(results), 100.0 * sc / len(results) if results else 0))
    bad = [r for r in results if not r["scope_ok"]]
    if bad:
        print("  MISROUTED:")
        for r in bad:
            print("    %-7s expected owner %-9s router said %s"
                  % (r["id"], r["standard"], r["scope_effect"]))

    print("\n" + "-" * 78)
    print("BY STANDARD")
    print("-" * 78)
    for std in sorted({r["standard"] for r in results}):
        g = [r for r in results if r["standard"] == std]
        gs = score(g)
        print("  %-9s %2d cases | %5.1f%% correct | %d ASK | %d wrong-committed | %d rules"
              % (std, len(g), gs["pct"], gs["abstained"], gs["wrong_committed"],
                 len(minds[std])))

    print("\nWRONG AND COMMITTED — the engine gave a confident wrong verdict")
    wc = [r for r in results if not r["effect_ok"] and r["got"] != "ASK"]
    if not wc:
        print("  none")
    for r in wc:
        print("  %-7s %-9s got %-22s expected %-22s driver=%s"
              % (r["id"], r["standard"], r["got"], r["expect"], r["driver"]))

    print("\nABSTAINED — the engine returned ASK")
    ab = [r for r in results if r["got"] == "ASK"]
    if not ab:
        print("  none")
    for r in ab:
        right = " (CORRECT — the case has no answer)" if r["effect_ok"] else ""
        print("  %-7s %-9s expected %s%s" % (r["id"], r["standard"], r["expect"], right))

    if args.raw:
        rs = sum(1 for r in results if r.get("raw_ok"))
        print("\n" + "-" * 78)
        print("INPUT SENSITIVITY — full exam narrative instead of the probe")
        print("-" * 78)
        print("  probe     %.1f%% correct" % s["pct"])
        print("  raw text  %.1f%% correct" % (100.0 * rs / len(results)))
        print("  the drop is how much of the engine's accuracy depends on the")
        print("  description already being short and clean before it arrives.")
        flip = [r for r in results if r["effect_ok"] and not r.get("raw_ok")]
        if flip:
            print("\n  lost on raw text (%d):" % len(flip))
            for r in flip[:12]:
                print("    %-7s probe->%-20s raw->%-20s driver=%s"
                      % (r["id"], r["got"], r["raw_effect"], r.get("raw_driver")))

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"summary": s, "null_floor": best_null, "scope_ok": sc,
               "skipped": skipped, "results": results},
              open(OUT, "w", encoding="utf-8"), indent=1)
    print("\n-> %s" % OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
