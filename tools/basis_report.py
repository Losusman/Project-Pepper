"""On whose authority was each posting made — by COUNT and by VALUE.

    py tools/basis_report.py [run_dir]

The founder's finding was that most classified VALUE was decided by model inference
rather than a cited rule, and that count-based reporting hid it: the deterministic rungs
win the many small rows, the model wins the few large ones. Counting decisions therefore
flatters the system in exactly the way that matters least.

So this reports both, and value is the headline. It is the number to drive down.

A basis is CITED when it names a rule id or an IFRS paragraph. Anything else — a model's
sentence, an empty field — is not a citation and is reported as its own line rather than
folded in anywhere flattering.
"""
import collections
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTDIR = (os.environ.get("PEPPER_RESULTS") or os.path.join(ROOT, "Demo", "Testing Result"))  # backend/pepper/results.py
CITED = re.compile(r"^\s*(\[[^\]]+\]|IAS\s?\d|IFRS\s?\d)")


def newest_run():
    runs = sorted(d for d in os.listdir(OUTDIR)
                  if d.startswith("part_") and os.path.isdir(os.path.join(OUTDIR, d)))
    return os.path.join(OUTDIR, runs[-1]) if runs else None


def classify_basis(rec):
    """(kind, basis) for one subledger record. Reads the split fields when present and
    falls back to created_by_rule for records written before the split existed."""
    basis = str(rec.get("basis") or "")
    if not basis:
        text = str(rec.get("created_by_rule") or "")
        basis = text if CITED.match(text) else ("llm:unattributed" if text else "")
    if CITED.match(basis):
        return "CITED RULE", basis.split("|")[0].strip()[:34]
    if basis.startswith("llm"):
        return "MODEL INFERENCE", basis[:34]
    return "NO BASIS", basis[:34] or "(empty)"


def main():
    run_dir = sys.argv[1] if len(sys.argv) > 1 else newest_run()
    p = os.path.join(run_dir, "_root", "the_mind", "subledger.json")
    if not os.path.exists(p):
        print("no subledger in %s" % run_dir)
        return 2
    recs = json.load(open(p, encoding="utf-8"))
    recs = recs if isinstance(recs, list) else list(recs.values())

    n = collections.Counter()
    v = collections.Counter()
    detail = collections.Counter()
    for r in recs:
        kind, basis = classify_basis(r)
        try:
            amt = float(r.get("original_amount") or 0)
        except Exception:
            amt = 0.0
        n[kind] += 1
        v[kind] += amt
        detail[(kind, basis)] += 1

    tn = sum(n.values()) or 1
    tv = sum(v.values()) or 1.0
    print("=" * 72)
    print("ON WHOSE AUTHORITY — %s" % os.path.basename(run_dir))
    print("=" * 72)
    print("{:<18} {:>7} {:>8}   {:>14} {:>8}".format(
        "basis", "items", "% items", "value", "% value"))
    print("-" * 62)
    for k in ("CITED RULE", "MODEL INFERENCE", "NO BASIS"):
        if n[k] or v[k]:
            print("{:<18} {:>7d} {:>7.1f}%   {:>14,.2f} {:>7.1f}%".format(
                k, n[k], 100.0 * n[k] / tn, v[k], 100.0 * v[k] / tv))
    print("-" * 62)
    print("{:<18} {:>7d} {:>7}    {:>14,.2f}".format("TOTAL", tn, "", tv))
    print()
    print("THE NUMBER TO DRIVE DOWN: {:.1f}% of value decided by model inference"
          .format(100.0 * v["MODEL INFERENCE"] / tv))
    print()
    print("most common bases:")
    for (kind, basis), c in detail.most_common(10):
        print("   {:<16} {:<36} x{}".format(kind, basis, c))
    return 0


if __name__ == "__main__":
    sys.exit(main())
