"""Break each component on purpose and demand the suite notice.

    py tools/saboteur.py            run every sabotage
    py tools/saboteur.py semantic   run the ones whose id contains "semantic"

WHY THIS EXISTS
Pepper's recurring bug is not wrong answers, it is ABSENCE REPRESENTABLE AS SUCCESS —
a component that does nothing while looking like it works. Four of them shipped:

    the ias16 rung was never shadowed        (matcher.embedder returned the ACTIVE one)
    _ISO matched nothing on real invoices    (the LLM silently did 100% of the dates)
    the ias38 refiner has never fired        (0 learned rows, ever)
    deepseek_function defaulted to           (schema drift dressed up as a plausible
      "administrative" on a missing key       answer, and scored as a wrong answer)

Every one of them passed the full test suite. A green suite proves the tests pass; it
does NOT prove the tests would fail if the code were broken. That second thing is what
this measures.

HOW IT WORKS
Each Sabotage monkey-patches ONE component into a no-op or a constant, runs the suite
in a subprocess, and records which tests fail. A sabotage that kills nothing is a
COVERAGE HOLE: whatever it broke, nothing was watching.

    SURVIVED   the suite stayed green with the component destroyed  -> hole
    CAUGHT     at least one test failed                             -> covered

This is mutation testing aimed at COMPONENTS rather than lines. A dozen deliberate
sabotages find more than thousands of line mutants, because the question is not "is
this line executed" but "does anything depend on this behaving correctly".

RULE THAT FOLLOWS: a component ships only once a sabotage against it is CAUGHT.
Nothing here modifies the repository -- patches live in a generated sitecustomize
that only exists for the child process.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUITE = os.path.join(ROOT, "tests", "test_core.py")


class Sabotage:
    """One deliberate breakage. `patch` is python executed before the suite imports,
    with the component already importable."""

    def __init__(self, sid, target, patch, why):
        self.sid, self.target, self.patch, self.why = sid, target, patch, why


# Each entry answers: "if this component did NOTHING, would anything notice?"
SABOTAGES = [
    # ---- the semantic rung: 55 tests and, before this, not one touched it ----
    Sabotage("semantic.match.always_abstain",
             "SemanticMatcher.match",
             "from backend.pepper.mind import semantic_matcher as m\n"
             "m.SemanticMatcher.match = lambda self, text: None\n",
             "the rung stops finding ANY paraphrase — its whole purpose"),
    Sabotage("semantic.match.always_commit",
             "SemanticMatcher.match",
             "from backend.pepper.mind import semantic_matcher as m\n"
             "m.SemanticMatcher.match = lambda self, text: "
             "{'id': 'IAS16.07', 'function': 'CAPITALISE', 'score': 0.99}\n",
             "the rung stops ABSTAINING — repainting becomes a capital asset"),
    Sabotage("semantic.shadow.mirrors_itself",
             "ShadowMatcher.shadow_embedder",
             "from backend.pepper.mind import semantic_shadow as s\n"
             "s.ShadowMatcher.shadow_embedder = property(lambda self: self.active.embedder)\n",
             "the EXACT shipped bug: a candidate shadowed against itself"),

    # ---- the extraction ladder: the deterministic layer must LEAD ----
    Sabotage("scrape.date.dead",
             "email_in.find_invoice_date",
             "from backend.pepper.ingestion import email_in as e\n"
             "e.find_invoice_date = lambda text: None\n",
             "the shipped _ISO bug: deterministic dates silently stop, LLM covers"),
    Sabotage("scrape.invoice_no.dead",
             "email_in.find_invoice_no",
             "from backend.pepper.ingestion import email_in as e\n"
             "e.find_invoice_no = lambda text: None\n",
             "invoice references stop being found"),
    Sabotage("scrape.amount.dead",
             "email_in.scrape",
             "from backend.pepper.ingestion import email_in as e\n"
             "_o = e.scrape\n"
             "e.scrape = lambda s, t: {k: v for k, v in _o(s, t).items() if k != 'total'}\n",
             "the TOTAL stops being scraped — the one fact that must never be guessed"),

    # ---- the guards that keep bad knowledge out of the books ----
    Sabotage("guard.injection.blind",
             "guard.screen_text",
             "from backend.pepper.navigator import guard as g\n"
             "g.screen_text = lambda text: []\n",
             "the injection screen stops seeing anything (1 hit ever — alive or asleep?)"),
    Sabotage("principle.teachable.accepts_anything",
             "principle_memory.teachable",
             "from backend.pepper.mind import principle_memory as p\n"
             "p.teachable = lambda verdict: True\n",
             "ASKs and errors become learnable — the 1,144 fossilised-ASK scar"),
    Sabotage("compliant_sentence.accepts_anything",
             "evidence.compliant_sentence",
             "from backend.pepper.messaging import evidence as e\n"
             "e.compliant_sentence = lambda text, desc=None: str(text)\n",
             "the promise made to the owner stops being enforced in code"),

    # ---- the switchboard: licenses must be earned, not assumed ----
    Sabotage("switchboard.evidence.always_ok",
             "Switchboard._evidence_ok",
             "from backend.pepper.navigator import switchboard as s\n"
             "s.Switchboard._evidence_ok = lambda self, task: True\n",
             "any lane can be routed local with NO shadow evidence"),
    Sabotage("switchboard.eligible.always",
             "Switchboard.eligible",
             "from backend.pepper.navigator import switchboard as s\n"
             "s.Switchboard.eligible = lambda self, task: True\n",
             "a clerk model becomes eligible for IFRS judgement"),
    # ---- archetype C: a failure must not become a well-formed WRONG answer ----
    Sabotage("classifier.plausible_default",
             "cost_classifier.deepseek_function",
             "from backend.pepper.mind import cost_classifier as c\n"
             "c.deepseek_function = lambda h, e, v, ent, cl: ('administrative', 'x')\n",
             "the shipped bug: an off-schema answer posts to a real caption"),
    Sabotage("unknown.equals_anything",
             "unknown.Unknown.__eq__",
             "from backend.pepper import unknown as u\n"
             "u.Unknown.__eq__ = lambda self, other: True\n",
             "UNKNOWN starts comparing equal to real values"),

    Sabotage("ias38.licence_guard.off",
             "principle_memory.intangible_hints",
             "from backend.pepper.mind import principle_memory as p\n"
             "p._LICENCE_FEES = __import__('re').compile(r'(?!x)x')\n",
             "a TV licence becomes an intangible-asset candidate again"),
    Sabotage("person.guard.kernel.off",
             "kernel._residual person check",
             "from backend.pepper.mesh import vendor_mind as v\n"
             "v.looks_personal = lambda desc: False\n",
             "the kernel residual sends a person's name to a model (3rd rung to do it)"),
    Sabotage("person.guard.off",
             "vendor_mind.looks_personal",
             "from backend.pepper.mesh import vendor_mind as v\n"
             "v.looks_personal = lambda desc: False\n",
             "a person's name reaches the embedder and leaves the machine"),

    # ---- GATE 3: residency. A privacy control nobody tests stops working silently ----
    Sabotage("residency.gate.always_allows",
             "Switchboard.residency",
             "from backend.pepper.navigator import switchboard as s\n"
             "s.Switchboard.residency = lambda self, user: (False, 'DERIVED', 'ok')\n",
             "personal data is cleared to leave our infrastructure"),
    Sabotage("residency.infrastructure.trusts_the_label",
             "Switchboard.on_our_infrastructure",
             "from backend.pepper.navigator import switchboard as s\n"
             "s.Switchboard.on_our_infrastructure = lambda self, c: (True, 'trusted')\n",
             "a third-party endpoint passes as ours because it is called 'local'"),
    Sabotage("data_class.scan.finds_nothing",
             "data_class.scan",
             "from backend.pepper.governance import data_class as d\n"
             "d.scan = lambda text: (d.DERIVED, {})\n",
             "the tagger stops seeing bank details and personal data"),
    Sabotage("data_class.redact.noop",
             "data_class.redact",
             "from backend.pepper.governance import data_class as d\n"
             "d.redact = lambda text: (text, {})\n",
             "identifiers stop being stripped from the LLM payload"),
    Sabotage("minimise.mask_known.noop",
             "email_in.mask_known",
             "from backend.pepper.ingestion import email_in as e\n"
             "e.mask_known = lambda payload, known: payload\n",
             "facts the scrape already holds leave the machine as collateral"),
    Sabotage("minimise.sends_everything",
             "email_in.relevant_lines",
             "from backend.pepper.ingestion import email_in as e\n"
             "e.relevant_lines = lambda text, wanted, max_chars=700: text\n",
             "the whole email body goes back to being the payload"),

    Sabotage("mesh.registers_failures",
             "_resolve failure path",
             "from backend.pepper.orchestrator import pipeline as p\n"
             "_o = p.Pepper._resolve\n"
             "def _f(self, desc, allow_llm=True, ctx=None):\n"
             "    r = _o(self, desc, allow_llm=allow_llm, ctx=ctx)\n"
             "    if r[2] == 'enrich-failed':\n"
             "        rec = self.mind.register(desc, desc, dict(r[0]), 'deepseek')\n"
             "        return dict(rec['profile']), rec['relationship_id'], 'deepseek'\n"
             "    return r\n"
             "p.Pepper._resolve = _f\n",
             "an outage is written back into the mesh as a vendor fact"),

    # ---- the router: ownership must be decided, not assumed ----
    Sabotage("router.edges.empty",
             "router.EDGES",
             "from backend.pepper.mind import router as r\n"
             "r.EDGES = {}\n",
             "the precedence graph vanishes — every collision becomes an ASK"),
    Sabotage("router.claims.everything_claims",
             "router._NON_CLAIM",
             "from backend.pepper.mind import router as r\n"
             "r._NON_CLAIM = {}\n",
             "ASK and NOT_IN_SCOPE start counting as claims of ownership"),
    Sabotage("router.resolve.first_wins",
             "router.resolve",
             "from backend.pepper.mind import router as r\n"
             "_o = r.resolve\n"
             "def _f(claims):\n"
             "    live = [c for c in claims if c.status == r.CLAIM]\n"
             "    return (live[0], 'first', None) if live else _o(claims)\n"
             "r.resolve = _f\n",
             "conflicts resolved by ORDER instead of by the cited scope paragraph"),

    # ---- the books themselves: these MUST be caught ----
    Sabotage("ledger.balance_check.off",
             "double_entry.Ledger.post",
             "from backend.pepper.ledger import double_entry as d\n"
             "_o = d.Ledger.post\n"
             "def _p(self, when, memo, *lines):\n"
             "    try:\n        return _o(self, when, memo, *lines)\n"
             "    except ValueError:\n        return None\n"
             "d.Ledger.post = _p\n",
             "unbalanced entries stop raising — the deepest invariant"),
    Sabotage("subledger.void.noop",
             "CounterpartySubledger.void",
             "from backend.pepper.ledger import subledger as s\n"
             "s.CounterpartySubledger.void = lambda self, item_id, reason: None\n",
             "reversals stop unwinding the open item (the shipped control-break)"),
]


def run_suite(patch_code):
    """Run the suite in a child process with `patch_code` applied at import time."""
    tmp = tempfile.mkdtemp(prefix="pepper_sab_")
    try:
        with open(os.path.join(tmp, "sitecustomize.py"), "w", encoding="utf-8") as fh:
            fh.write("import sys\nsys.path.insert(0, %r)\n" % ROOT)
            fh.write("try:\n")
            for line in (patch_code or "pass").splitlines():
                fh.write("    " + line + "\n")
            fh.write("except Exception as _e:\n    print('SABOTAGE FAILED TO APPLY:', _e)\n")
        env = dict(os.environ)
        env["PYTHONPATH"] = tmp + os.pathsep + ROOT + os.pathsep + env.get("PYTHONPATH", "")
        proc = subprocess.run([sys.executable, SUITE], capture_output=True,
                              env=env, cwd=ROOT, timeout=900)
        out = (proc.stdout or b"").decode("utf-8", "replace")
        failed = [l.split("FAIL")[1].split("—")[0].strip()
                  for l in out.splitlines() if "FAIL" in l]
        applied = "SABOTAGE FAILED TO APPLY" not in out
        return failed, applied, out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main(argv):
    only = argv[0] if argv else None
    picked = [s for s in SABOTAGES if not only or only in s.sid]

    base_failed, _, _ = run_suite(None)
    if base_failed:
        print("REFUSING: the suite is already red — fix it first (%s)"
              % ", ".join(base_failed[:4]))
        return 2
    print("baseline: suite green\n")
    print("%-38s %-9s %s" % ("SABOTAGE", "RESULT", "CAUGHT BY"))
    print("-" * 100)

    holes, results = [], []
    for s in picked:
        failed, applied, _out = run_suite(s.patch)
        if not applied:
            verdict, detail = "ERROR", "sabotage could not be applied"
        elif failed:
            verdict = "CAUGHT"
            detail = ", ".join(failed[:3]) + (" +%d" % (len(failed) - 3) if len(failed) > 3 else "")
        else:
            verdict, detail = "SURVIVED", "*** NOTHING NOTICED — coverage hole ***"
            holes.append(s)
        results.append({"id": s.sid, "target": s.target, "verdict": verdict,
                        "killed": failed, "why": s.why})
        print("%-38s %-9s %s" % (s.sid[:38], verdict, detail[:52]))

    print("\n%d sabotages | %d caught | %d SURVIVED" %
          (len(results), sum(1 for r in results if r["verdict"] == "CAUGHT"), len(holes)))
    if holes:
        print("\nCOVERAGE HOLES — these components can be destroyed and the suite stays green:")
        for s in holes:
            print("  %-36s %s" % (s.sid, s.why))
    out = os.path.join(ROOT, "books", "saboteur_report.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        json.dump({"results": results, "holes": [s.sid for s in holes]}, fh, indent=1)
    print("\n-> %s" % out)
    return 1 if holes else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
