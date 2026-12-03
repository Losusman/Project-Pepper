"""Does every component the engine declares actually GET REACHED?

    py tools/reachability.py                  one entity, a slice of the corpus
    py tools/reachability.py --entities 2     wider
    py tools/reachability.py --rows 400 --charges 300

WHY THIS EXISTS, AND WHY THE SABOTEUR CANNOT FIND IT

`saboteur.py` breaks a component and demands the suite notice. That is the right tool for
Pepper's first recurring bug — a component that does NOTHING while looking like it works.

It cannot find the second one, and the second one shipped for two months.

The vendor enricher was never broken. It was correct, tested, live, and reachable only by
a path that could not be walked:

    enrichment lives inside the purchase ladder
    the purchase ladder runs only on an EARNED merchant purchase
    earning one requires the merchant probe to find the merchant
    the probe reads only the mesh and the library
    and the only way into the mesh was enrichment

B required A; A required B. Every component passed every test, every sabotage against
them was CAUGHT, and 53% of all parked rows in a 15,000-row corpus were household names
the engine could never learn. The whole run made ONE api call. Nothing was broken —
something was UNREACHABLE, and a green suite says nothing at all about reachability.

So this asks the opposite question. Not "does anything depend on this working" but
"during a real run, does this ever run at all".

    DEAD      the component was never entered            -> unreachable, or dead code
    BARREN    entered, but never produced its outcome    -> reachable and always failing
    LIVE      entered and effective                      -> fine

A circular dependency shows up as DEAD on the component inside the cycle, which is
exactly how the enricher would have been caught the day it was introduced.

HOW IT WORKS

The same generated-sitecustomize trick the saboteur uses, inverted: instead of replacing a
function with a no-op, it wraps the function in a counter and lets the real one run. The
engine is otherwise the live one, on the real corpus, through `testdata_run.py` — the run
IS the probe, because reachability is a property of the real path and a unit test would
answer a different question.

A count of zero is not proof of a bug. It is a question that must have an answer: either
the corpus slice does not exercise that feature, or nothing can reach it. Both are worth
knowing and only one is acceptable.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNNER = os.path.join(ROOT, "tools", "testdata_run.py")

#: (id, dotted target, what a NON-ZERO count proves, what a ZERO count means)
#:
#: `effective` is a second counter for components where being CALLED is not the same as
#: WORKING. `_lib_lookup` was called on every unknown row for months and returned None
#: every time for 44 of its 155 keys — a call count alone would have read as healthy.
PROBES = [
    ("enrich.call", "backend.pepper.orchestrator.pipeline.Pepper._enrich_fn",
     "the enricher is reachable",
     "NOTHING CAN REACH THE ENRICHER — the mesh/library/probe cycle is closed"),
    ("enrich.seed", "backend.pepper.orchestrator.pipeline.Pepper._seed_unknown_merchants",
     "unknown merchants are asked about before detection",
     "unknown merchants are never asked about"),
    ("lib.lookup", "backend.pepper.orchestrator.pipeline.Pepper._lib_lookup",
     "the library is consulted",
     "the library is never consulted"),
    ("mesh.probe", "backend.pepper.orchestrator.pipeline.Pepper._merchant_probe",
     "merchant evidence is sought",
     "no row ever asks whether it names a merchant"),
    ("resolve", "backend.pepper.orchestrator.pipeline.Pepper._resolve",
     "vendor resolution runs",
     "vendor resolution never runs"),
    ("facet", "backend.pepper.orchestrator.pipeline.Pepper._facet",
     "product-line facets are derived",
     "facets are never derived"),
    ("contract.post", "backend.pepper.orchestrator.pipeline.Pepper._post_contract",
     "IFRS 15 contracts post",
     "no contract ever posts"),
    ("suspense.catch", "backend.pepper.orchestrator.pipeline.Pepper._catch_before_suspense",
     "the payout catch layer runs before parking",
     "rows park without the processor catch ever being tried"),
    ("lease.settle",
     "backend.pepper.orchestrator.pipeline.Pepper._settle_lease_payments",
     "lease payments are matched against the register",
     "lease payments never reach the lease register"),
    ("payroll.settle",
     "backend.pepper.orchestrator.pipeline.Pepper._settle_payroll",
     "the payroll register is consulted",
     "PAYROLL REGISTER NEVER READ — every salary row parks on name shape alone"),
    ("credit.consume",
     "backend.pepper.orchestrator.pipeline.Pepper._settle_credit_consumption",
     "consumption reports release the contract liability",
     "consumption reports fall through to the bank feed as phantom cash"),
    # PREPAYMENT. This entry used to name `_catch_before_suspense` with placeholder text —
    # a copy-paste that pointed the probe at the payout catch layer, so even a run of this
    # tool would have reported the wrong function LIVE and said nothing about `identify`.
    # `identify` was in fact reachable and BARREN: called on every purchase and returning
    # prepay=False every time, because its only rung was a 1.8KB catalogue whose growth
    # path was disabled by a hardcoded None at the callsite. £3,209,315 of annual
    # contracts expensed in a single month. BARREN is the verdict that would have caught
    # it, which is why "called" and "effective" are counted separately.
    ("prepay.identify",
     "backend.pepper.mind.prepayment.PrepaymentModule.identify",
     "multi-period payments are recognised",
     "no payment is ever spread — every annual contract hits one month"),
    ("prepay.term",
     "backend.pepper.mind.prepayment.term_from_text",
     "the narrative's own stated term is read",
     "the term printed on the statement is never read"),
    ("stock.purchase",
     "backend.pepper.ledger.inventory.InventoryBook.purchase",
     "stock purchases reach the inventory book",
     "nothing is treated as inventory (correct for a business holding no stock)"),
    ("cost.assess",
     "backend.pepper.mind.cost_assessment.assess",
     "expense function assessment runs",
     "no cost is ever assessed for its business function"),
    ("cost.review",
     "backend.pepper.orchestrator.pipeline.Pepper._review_cost",
     "unclassifiable costs reach the allocation queue",
     "costs with no function silently vanish instead of queueing"),
    # MODULER. Called on every sub-cap purchase, so DEAD would mean the branch is
    # unreachable; BARREN would mean it is asked and never concludes — the shape
    # `prepay.identify` had while £3.2M of annual contracts hit one month each.
    ("moduler.identify",
     "backend.pepper.mind.moduler.identify",
     "purchases under the cap are identified",
     "nothing is ever identified — the substance path is unreachable"),
    ("moduler.decide",
     "backend.pepper.mind.moduler.decide",
     "identifications produce a treatment",
     "identifications are made and never acted on"),
    ("terms.park",
     "backend.pepper.orchestrator.pipeline.Pepper._park_for_terms",
     "contracts needing terms reach the Connections queue",
     "no contract ever asks for its terms"),
]


#: WHAT "EFFECTIVE" MEANS, where returning something is not the same as working.
#:
#: `identify` returns a dict on every single call — `{"prepay": False, ...}` when it has
#: nothing. Counting "returned a value" as effective would have reported it LIVE while it
#: answered False to £3.2M of annual contracts, which is the exact failure this tool
#: exists to name. Where a probe appears here, the named key must be TRUTHY for the call
#: to count as effective.
#: SIDE-EFFECTING PROBES, where the work IS the return of nothing.
#:
#: `_post_contract` posts a contract and returns None. `_park_for_terms` parks a row and
#: returns None. Both scored BARREN on the first real sweep — "entered 30 times, never
#: produced a result" — which was the tool being wrong, not the engine. A false BARREN is
#: as damaging as a missed one: it is exactly how a report stops being read.
#:
#: For these, being CALLED is the whole test.
VOID_OK = {
    "backend.pepper.orchestrator.pipeline.Pepper._post_contract",
    "backend.pepper.orchestrator.pipeline.Pepper._park_for_terms",
}

EFFECTIVE_KEY = {
    "backend.pepper.mind.prepayment.PrepaymentModule.identify": "prepay",
    "backend.pepper.mind.cost_assessment.assess": "function",
    # `identify` always returns a dict; only a non-empty candidate list is a result.
    "backend.pepper.mind.moduler.identify": "candidates",
    # and `decide` returns (treatment, why) - a tuple, handled by the generic test,
    # but a None treatment must not read as effective.
}


def _probe_source(names):
    """The sitecustomize that installs counters. Written rather than imported, because it
    has to run inside the child before the engine is imported by the runner."""
    lines = [
        "import atexit, json, os, sys",
        "_EFFKEY = %r" % (EFFECTIVE_KEY,),
        "_VOIDOK = %r" % (VOID_OK,),
        "sys.path.insert(0, %r)" % ROOT,
        "_COUNTS = {}",
        "def _wrap(dotted):",
        "    mod, _, attr = dotted.rpartition('.')",
        "    cls = ''",
        "    try:",
        "        import importlib",
        "        try:",
        "            m = importlib.import_module(mod)",
        "            owner = m",
        "        except ImportError:",
        "            mod2, _, cls = mod.rpartition('.')",
        "            m = importlib.import_module(mod2)",
        "            owner = getattr(m, cls)",
        "        fn = getattr(owner, attr)",
        "    except Exception as e:",
        "        _COUNTS[dotted] = {'calls': -1, 'effective': -1, 'error': str(e)[:120]}",
        "        return",
        "    _COUNTS[dotted] = {'calls': 0, 'effective': 0}",
        "    def made(f, key):",
        "        def probe(*a, **k):",
        "            _COUNTS[key]['calls'] += 1",
        "            out = f(*a, **k)",
        "            # EFFECTIVE, not merely called. A function that returns None or an",
        "            # empty result on every call is reachable and useless, and the two",
        "            # failures need different fixes.",
        "            eff = out is not None and out != {} and out != [] and out != 0",
        "            if isinstance(out, tuple) and out and out[0] is None:",
        "                eff = False",
        "            if key in _VOIDOK:",
        "                eff = True",
        "            if isinstance(out, dict) and key in _EFFKEY:",
        "                eff = bool(out.get(_EFFKEY[key]))",
        "            if eff:",
        "                _COUNTS[key]['effective'] += 1",
        "            return out",
        "        return probe",
        "    try:",
        "        setattr(owner, attr, made(fn, dotted))",
        "    except Exception as e:",
        "        _COUNTS[dotted]['error'] = str(e)[:120]",
    ]
    for dotted in names:
        lines.append("_wrap(%r)" % dotted)
    lines += [
        "def _dump():",
        "    try:",
        "        with open(os.environ['PEPPER_REACH_OUT'], 'w', encoding='utf-8') as fh:",
        "            json.dump(_COUNTS, fh, indent=1)",
        "    except Exception:",
        "        pass",
        "atexit.register(_dump)",
    ]
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--entities", type=int, default=1)
    ap.add_argument("--rows", type=int, default=600)
    ap.add_argument("--charges", type=int, default=400)
    ap.add_argument("--corpus", default="pro2")
    args = ap.parse_args(argv)

    targets = []
    for pid, dotted, _yes, _no in PROBES:
        if dotted not in targets:
            targets.append(dotted)

    tmp = tempfile.mkdtemp(prefix="pepper_reach_")
    out_path = os.path.join(tmp, "counts.json")
    try:
        with open(os.path.join(tmp, "sitecustomize.py"), "w", encoding="utf-8") as fh:
            fh.write(_probe_source(targets))
        env = dict(os.environ)
        env["PYTHONPATH"] = tmp + os.pathsep + ROOT + os.pathsep + env.get("PYTHONPATH", "")
        env["PEPPER_REACH_OUT"] = out_path
        cmd = [sys.executable, RUNNER, "--corpus", args.corpus,
               "--entities", str(args.entities), "--max-rows", str(args.rows),
               "--max-charges", str(args.charges)]
        print("probing %d components through a live run ..." % len(targets))
        print("  " + " ".join(cmd[1:]))
        proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, timeout=5400)
        tail = (proc.stdout or b"").decode("utf-8", "replace").splitlines()[-3:]
        for line in tail:
            print("  | " + line)
        if not os.path.exists(out_path):
            print("\nNO COUNTS WRITTEN — the child never reached exit. stderr tail:")
            for line in (proc.stderr or b"").decode("utf-8", "replace").splitlines()[-12:]:
                print("  ! " + line)
            return 2
        with open(out_path, encoding="utf-8") as fh:
            counts = json.load(fh)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n%-18s %8s %10s  %s" % ("COMPONENT", "CALLS", "EFFECTIVE", "VERDICT"))
    print("-" * 78)
    dead, barren = [], []
    seen = set()
    for pid, dotted, yes, no in PROBES:
        if dotted in seen:
            continue
        seen.add(dotted)
        c = counts.get(dotted) or {}
        calls, eff = c.get("calls", -1), c.get("effective", -1)
        if calls < 0:
            verdict = "NOT PROBED (%s)" % (c.get("error") or "could not wrap")
        elif calls == 0:
            verdict = "DEAD — " + no
            dead.append(pid)
        elif eff == 0:
            verdict = "BARREN — entered %d times, never produced a result" % calls
            barren.append(pid)
        else:
            verdict = "LIVE"
        print("%-18s %8s %10s  %s" % (pid, calls, eff, verdict))

    print()
    if dead:
        print("DEAD (%d): %s" % (len(dead), ", ".join(dead)))
        print("  A component nothing reaches is unreachable or dead code. If the slice")
        print("  simply does not exercise it, widen the slice and re-run — a zero that")
        print("  nobody explains is how the enrichment cycle survived two months.")
    if barren:
        print("BARREN (%d): %s" % (len(barren), ", ".join(barren)))
        print("  Reached on every row and never once effective. That is the shape the")
        print("  library lookup had while 44 of its 155 keys were unreachable.")
    if not dead and not barren:
        print("Every probed component was entered and effective in this slice.")
    return 1 if dead else 0


if __name__ == "__main__":
    sys.exit(main())
