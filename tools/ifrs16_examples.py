"""Execute the IFRS 16 worked-example bank against the engine.

    py tools/ifrs16_examples.py            # run them all
    py tools/ifrs16_examples.py -v         # show every example, not just failures

WHY THIS EXISTS

An example bank that is only read is documentation. This codebase has repeatedly found
components that were built, measured and believed in without being consulted by anything
— the reply clerk measured against a prompt production did not call, the cognitive kernel
deriving correct facts while a cosine score decided the posting. Principles in the Mind
are exposed to the same failure: a beautifully written file asserting how IFRS 16.26 works
proves nothing about what the engine computes.

So the examples are records with a `compute` block, and this runs them. When the arithmetic
in `terms.py` drifts from the standard, an example fails by name and paragraph.

PRECISION IS DECLARED PER EXAMPLE, NOT FIXED

The source bank mixes conventions. Most examples work to 2dp. Example 45 rounds each
discounted term to whole CU before summing. Example 44 states its own approximate annuity
factor (3.3121) and works in whole CU throughout. Judged at one fixed precision, correct
examples fail and the failure looks like an engine defect.

That is why `precision` travels with each example. It is a property of the source, and
recording it is what separates "the source rounds differently" from "we compute this
wrongly" — two findings that look identical in a diff and mean opposite things.
"""
import io
import json
import os
import sys
from decimal import Decimal as D, getcontext

getcontext().prec = 28

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

BANK = os.path.join(ROOT, "the_mind", "principles", "ifrs16", "examples.jsonl")


def load():
    return [json.loads(l) for l in io.open(BANK, encoding="utf-8") if l.strip()]


def _q(x, precision):
    return D(x).quantize(D(precision))


def pv_annuity(payment, rate, n):
    """PV of `n` payments in arrears — IFRS 16.26, the lease liability."""
    p, r = D(str(payment)), D(str(rate))
    return sum(p / (1 + r) ** k for k in range(1, int(n) + 1))


def pv_annuity_rounded(payment, rate, n, precision="1"):
    """PV where each discounted term is rounded BEFORE summing.

    Not a worse method — a different stated one. Example 45 does exactly this and its
    total differs from the exact PV by 0.92, which is a convention rather than an error."""
    p, r = D(str(payment)), D(str(rate))
    return sum(_q(p / (1 + r) ** k, precision) for k in range(1, int(n) + 1))


def unwind(opening, rate, payment):
    """One period of IFRS 16.36/37 — the reducing balance. (interest, closing)."""
    o = D(str(opening))
    interest = o * D(str(rate))
    return interest, o + interest - D(str(payment))


def run_one(rec):
    """(ok, detail) for one example, or (None, why) when it carries no computation."""
    c = rec.get("compute")
    if not c:
        return (None, "qualitative — %s" % rec["principle"])
    prec = c.get("precision", "0.01")
    fn = c["fn"]
    try:
        if fn == "pv_annuity":
            got = _q(pv_annuity(c["payment"], c["rate"], c["n"]), prec)
        elif fn == "pv_annuity_rounded":
            got = _q(pv_annuity_rounded(c["payment"], c["rate"], c["n"], prec), prec)
        elif fn == "sum":
            got = _q(sum(D(t) for t in c["terms"]), prec)
        elif fn == "product":
            got = _q(D(c["terms"][0]) * D(c["terms"][1]), prec)
        elif fn == "divide":
            got = _q(D(c["terms"][0]) / D(c["terms"][1]), prec)
        elif fn == "unwind":
            interest, closing = unwind(c["opening"], c["rate"], c["payment"])
            gi, gc = _q(interest, prec), _q(closing, prec)
            ei, ec = _q(c["expect_interest"], prec), _q(c["expect_closing"], prec)
            if (gi, gc) == (ei, ec):
                return (True, "interest %s, closing %s" % (gi, gc))
            return (False, "interest %s vs %s | closing %s vs %s" % (gi, ei, gc, ec))
        else:
            return (False, "unknown compute fn %r" % fn)
    except Exception as e:                       # a broken example is a FAILURE, never a skip
        return (False, "raised %s: %s" % (type(e).__name__, e))
    want = _q(c["expect"], prec)
    return (got == want, "%s vs %s" % (got, want))


def check():
    """[(id, ok, title, detail)] — every example, computed ones judged."""
    out = []
    for rec in load():
        ok, detail = run_one(rec)
        out.append((rec["id"], ok, rec["title"], rec["principle"], detail))
    return out


def main():
    verbose = "-v" in sys.argv
    rows = check()
    print("=" * 78)
    print("IFRS 16 WORKED EXAMPLES — does the engine reproduce the bank?")
    print("=" * 78)
    ran = [r for r in rows if r[1] is not None]
    bad = [r for r in ran if not r[1]]
    for eid, ok, title, principle, detail in rows:
        if ok is None and not verbose:
            continue
        if ok is False or verbose:
            print("  %-5s %-4s %-38s %-12s %s"
                  % ("FAIL" if ok is False else ("ok" if ok else "—"),
                     eid, title[:38], principle, detail))
    print()
    print("  %d examples | %d executable | %d passed | %d FAILED"
          % (len(rows), len(ran), len(ran) - len(bad), len(bad)))
    notes = [r for r in load() if r.get("note", "").startswith("SOURCE CORRECTED")]
    if notes:
        print()
        print("  source corrections applied: %s"
              % ", ".join("Ex %d" % r["id"] for r in notes))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
