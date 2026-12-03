"""Why did each parked row park? A taxonomy of failure, so fixes can be prioritised.

    py tools/testdata_suspense.py               # newest run
    py tools/testdata_suspense.py <run_dir>

Writes SUSPENSE_ANALYSIS.xlsx.

Every parked row is assigned ONE cause, tested against the engine's own components rather
than guessed from the text:

  NOT_A_MERCHANT      the label class is payroll, tax, an internal transfer or revenue.
                      _handle_purchase is the only path into the vendor mesh and the
                      IAS 16 ladder, so these were never going to resolve through it —
                      they need their own detectors, not a better merchant lookup.
  VENDOR_ABSENT       the signature is clean and a human would name the merchant, but
                      the global library does not hold it. Coverage, not parsing.
  SIGNATURE_NOISE     the library WOULD hit on a cleaned signature but not on the one
                      the engine built — rail tokens, REF codes or amount/date tails
                      still riding along.
  AMBIGUOUS           no merchant token survives at all; a person could not name the
                      counterparty either.

The point of separating them: only two are worth engineering. NOT_A_MERCHANT needs new
detectors, VENDOR_ABSENT needs library or enrichment coverage, and those two decide
whether the resolution rate moves 5 points or 40.
"""
import collections
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))
OUTDIR = (os.environ.get("PEPPER_RESULTS") or os.path.join(ROOT, "Demo", "Testing Result"))  # backend/pepper/results.py

from testdata_score import PARKED                       # noqa: E402

NON_MERCHANT = {"PAYROLL", "TAX_PAYE_NIC", "TAX_VAT", "INTERNAL_TRANSFER",
                "IFRS15_REVENUE", "IAS40_RENTAL_INCOME"}
# tokens that are rail plumbing or reference noise wherever they appear
_TRAILING = re.compile(
    r"\b(ddr|dd|ref|fp|fps|bgc|chaps|bacs|so|tfr|gbp|eur|usd|on|card|pos|atm|"
    r"payment|transfer|order|standing|direct|debit|credit|faster|giro)\b", re.I)
_CODE = re.compile(r"\b[a-z0-9]*\d[a-z0-9]*\b", re.I)


def newest_run():
    runs = sorted(d for d in os.listdir(OUTDIR)
                  if d.startswith("part_") and os.path.isdir(os.path.join(OUTDIR, d)))
    return os.path.join(OUTDIR, runs[-1]) if runs else None


def main():
    run_dir = sys.argv[1] if len(sys.argv) > 1 else newest_run()
    if not run_dir or not os.path.isdir(run_dir):
        print("no run in %s" % OUTDIR)
        return 2
    run = json.load(open(os.path.join(run_dir, "run.json"), encoding="utf-8"))
    decisions = json.load(open(os.path.join(run_dir, "decisions.json"), encoding="utf-8"))
    part = os.path.join(ROOT, "Testing Data", run["part"])
    feed, labels = {}, {}
    for fname, sink in (("feed.jsonl", feed), ("labels.jsonl", labels)):
        with open(os.path.join(part, fname), encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    d = json.loads(line)
                    sink[d["txn_uid"]] = d

    from backend.pepper.orchestrator.pipeline import Pepper
    from backend.pepper.mesh import vendor_mind as vm
    pep = Pepper(ROOT)

    def cleaned(desc):
        """What the signature WOULD be with rail/ref noise removed. Used only to tell a
        coverage gap from a parsing gap — never fed to the engine."""
        s = vm.raw_signature(desc)
        s = _TRAILING.sub(" ", s)
        s = _CODE.sub(" ", s)
        return " ".join(s.split())

    rows = []
    cause = collections.Counter()
    by_cause_class = collections.defaultdict(collections.Counter)
    vendor_gap = collections.Counter()

    for ent in decisions:
        for uid, got in (ent.get("decided") or {}).items():
            if got.get("event") not in PARKED:
                continue
            f, lab = feed.get(uid, {}), labels.get(uid, {})
            desc = f.get("description", "")
            cls = lab.get("ifrs_hint")
            sig = vm.raw_signature(desc)
            cl = cleaned(desc)
            lib_now = pep._lib_lookup(desc)
            lib_clean = pep.lib.get(cl) or (pep.lib.get(cl.split(" ")[0]) if cl else None)

            if cls in NON_MERCHANT:
                c = "NOT_A_MERCHANT"
            elif lib_clean and not lib_now:
                c = "SIGNATURE_NOISE"
            elif not cl:
                c = "AMBIGUOUS"
            else:
                c = "VENDOR_ABSENT"
                vendor_gap[(cl.split(" ")[0], lab.get("counterparty"))] += 1
            cause[c] += 1
            by_cause_class[c][cls] += 1
            rows.append((c, uid, cls, lab.get("category"), lab.get("counterparty"),
                         lab.get("magnitude"), desc, sig, cl,
                         "yes" if lib_now else "no", "yes" if lib_clean else "no"))

    total = sum(cause.values()) or 1
    print("=" * 76)
    print("SUSPENSE TAXONOMY — %d parked rows" % total)
    print("=" * 76)
    for c, n in cause.most_common():
        print("  %-18s %6d  %5.1f%%" % (c, n, 100.0 * n / total))
    print()
    for c, _n in cause.most_common():
        top = by_cause_class[c].most_common(5)
        print("  %-18s %s" % (c, ", ".join("%s=%d" % kv for kv in top)))
    print()
    print("TOP MISSING VENDORS (VENDOR_ABSENT, by first token):")
    for (tok, cp), n in vendor_gap.most_common(20):
        print("   %-22s %-30s x%d" % (tok, str(cp)[:30], n))

    import openpyxl
    from openpyxl.styles import Font, PatternFill
    wb = openpyxl.Workbook()
    wb.remove(wb.active)

    def sheet(name, headers, data):
        ws = wb.create_sheet(name[:31])
        ws.append(headers)
        for c in ws[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="404040")
        for r in data:
            ws.append(["" if v is None else v for v in r])
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        for i, h in enumerate(headers, 1):
            w = max([len(str(h)) + 2] +
                    [len(str(r[i - 1])[:55]) + 2 for r in data[:300]]) if data else 16
            ws.column_dimensions[ws.cell(1, i).column_letter].width = min(w, 55)

    sheet("Cause summary", ["cause", "rows", "% of parked", "what fixing it needs"],
          [(c, n, round(100.0 * n / total, 1),
            {"NOT_A_MERCHANT": "detectors for payroll / tax / transfer / revenue rails",
             "VENDOR_ABSENT": "global library coverage, or enrichment firing on unknowns",
             "SIGNATURE_NOISE": "strip trailing rail tokens and ref codes from the signature",
             "AMBIGUOUS": "nothing — a person could not name the counterparty either"}[c])
           for c, n in cause.most_common()])
    sheet("Cause x label class",
          ["cause", "label class", "rows"],
          [(c, k, v) for c in cause for k, v in by_cause_class[c].most_common()])
    sheet("Missing vendors", ["signature token", "true counterparty", "rows"],
          [(t, cp, n) for (t, cp), n in vendor_gap.most_common(500)])
    sheet("All parked", ["cause", "txn_uid", "label class", "label category",
                         "counterparty", "amount", "description", "engine signature",
                         "cleaned signature", "library hit now", "would hit if cleaned"],
          rows[:20000])
    out = os.path.join(run_dir, "SUSPENSE_ANALYSIS.xlsx")
    wb.save(out)
    print("\n-> %s" % out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
