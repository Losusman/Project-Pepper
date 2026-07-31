"""How often does the deterministic engine actually need a model?

    py tools/escalation_rate.py                 the whole file
    py tools/escalation_rate.py --limit 200     a sample
    py tools/escalation_rate.py --show 20       list the escalations

The model-selection question was being asked before the sizing question, and the sizing
question is free. If the deterministic ladder resolves 95% of real traffic, the choice
between qwen and gemma-4 governs 5% of postings and the privacy exposure is 5% of
volume. If it resolves 40%, the model IS the engine and everything above depends on it.

Nothing here calls an API. Every rung runs with `client=None` and `refiner=None`, which
is exactly the state the engine is in when it is offline — so this measures the floor,
not an average. Real bank data never leaves the machine to produce this number, which is
also why it can be run on the full 8,314 rows without a second thought.

TWO LADDERS ARE MEASURED, because they escalate for different reasons:

    IFRS ROUTER      does any standard CLAIM the transaction (router.route)? An
                     unclaimed transaction falls to the semantic rung and then to the
                     refiner — this is the IAS 16/38 exposure.
    COST FUNCTION    does the ladder reach a caption before deepseek_function
                     (principle -> semantic -> essence -> library)? This is the
                     cost_classifier exposure the founder flagged: descriptions carry
                     project names and locations.

WHAT THE NUMBER IS NOT. This is the escalation rate on a COLD engine: no learned cache,
no vendor library populated by prior runs. In production both fill up and the rate
falls. Reporting the cold rate is deliberate — it is the worst case, and a privacy
budget should be sized on the worst case rather than on the steady state.
"""
import argparse
import collections
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

XLSX = os.path.join(ROOT, "data", "openbanktransaction.xlsx")
PRINCIPLES = os.path.join(ROOT, "the_mind", "principles")


def load_real(limit=None):
    """(description, amount) from the real feed. Debits only — a credit is not a cost."""
    import openpyxl
    wb = openpyxl.load_workbook(XLSX, read_only=True)
    ws = wb[wb.sheetnames[0]]
    rows = ws.iter_rows(values_only=True)
    hdr = list(next(rows))
    di = hdr.index("Transaction Description")
    ai = hdr.index("Debit Amount")
    out = []
    for r in rows:
        desc = (r[di] or "").strip()
        amt = r[ai]
        if not desc or not amt:
            continue
        try:
            out.append((desc, float(amt)))
        except (TypeError, ValueError):
            continue
        if limit and len(out) >= limit:
            break
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int)
    ap.add_argument("--show", type=int, default=0)
    args = ap.parse_args()

    from backend.pepper.mind import principle_memory as pm, router
    from backend.pepper.mind import cost_classifier as cc

    rows = load_real(args.limit)
    minds = {"IAS 16": pm.load_principles(os.path.join(PRINCIPLES, "ias16")),
             "IAS 38": pm.load_principles(os.path.join(PRINCIPLES, "ias38"))}
    principles = cc.load_principles()

    print("=" * 78)
    print("ESCALATION RATE — how often the deterministic engine needs a model")
    print("=" * 78)
    print("source: %s" % os.path.basename(XLSX))
    print("rows:   %d debit transactions | offline, no API calls, cold caches\n"
          % len(rows))

    ifrs_src = collections.Counter()
    fn_src = collections.Counter()
    escalations = []
    t0 = time.time()

    for desc, amt in rows:
        # ---- ladder 1: which standard claims it ----
        routed = router.route(desc, minds, cache=None, refiner=None)
        if routed["owner"]:
            ifrs_src["claimed:" + routed["owner"]] += 1
        elif router.needs_fact(routed):
            ifrs_src["needs_fact"] += 1
        else:
            ifrs_src["ESCALATE"] += 1

        # ---- ladder 2: cost function, deterministic rungs only ----
        ess = cc.essence(desc)
        if cc._principle_match(desc):
            fn_src["principle"] += 1
        elif cc._ESSENCE_FN.get(ess):
            fn_src["essence"] += 1
        else:
            fn_src["ESCALATE"] += 1
            escalations.append((desc, amt, ess))

    secs = time.time() - t0
    n = float(len(rows))

    def table(name, counter, total):
        print("-" * 78)
        print(name)
        print("-" * 78)
        for k, v in counter.most_common():
            mark = "  <-- needs a model" if k == "ESCALATE" else ""
            print("  %-22s %6d  %5.1f%%%s" % (k, v, 100 * v / total, mark))
        esc = counter.get("ESCALATE", 0)
        print("  %s" % ("-" * 40))
        print("  RESOLVED OFFLINE       %6d  %5.1f%%" % (total - esc, 100 * (total - esc) / total))
        print("  ESCALATION RATE        %6d  %5.1f%%" % (esc, 100 * esc / total))
        return 100.0 * esc / total

    r1 = table("LADDER 1 — IFRS ownership (router: does a standard claim it?)",
               ifrs_src, n)
    print()
    r2 = table("LADDER 2 — cost function (principle -> essence, before the LLM)",
               fn_src, n)

    print("\n" + "=" * 78)
    print("OPERATION RATE")
    print("=" * 78)
    print("  IFRS decisions resolved offline    %5.1f%%" % (100 - r1))
    print("  Cost functions resolved offline    %5.1f%%" % (100 - r2))
    print("  %d rows scored in %.1fs, entirely on this machine" % (len(rows), secs))
    print()
    print("  A model is consulted on roughly %.0f of every 100 transactions for the"
          % max(r1, r2))
    print("  worse of the two ladders. That is the volume a self-hosted lane has to")
    print("  carry, and the volume of description text that would otherwise leave.")

    if args.show and escalations:
        print("\n" + "-" * 78)
        print("COST-FUNCTION ESCALATIONS — the descriptions that would reach a model")
        print("-" * 78)
        seen = set()
        shown = 0
        for desc, amt, ess in escalations:
            k = desc[:34].upper()
            if k in seen:
                continue
            seen.add(k)
            print("  %-46s %10.2f  essence=%s" % (desc[:46], amt, ess))
            shown += 1
            if shown >= args.show:
                break
        print("\n  (%d escalations, %d distinct descriptions)"
              % (len(escalations), len({d[:34].upper() for d, _, _ in escalations})))
    return 0


if __name__ == "__main__":
    sys.exit(main())
