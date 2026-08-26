"""Score an engine run against the labels. Reports where it breaks, not why.

    py tools/testdata_score.py                      # newest run
    py tools/testdata_score.py <run_dir>

WHAT IT SCORES

The engine sees a bank feed and nothing else — description, amount, dates, account. The
labels carry what the transaction actually was. So every number here answers one question:
how much of the truth can be recovered from the rail alone?

    RESOLUTION   did the engine reach an event at all, or park it in suspense?
    DIRECTION    is money in/out right? A dialect that inverts scores ~0 here and it is
                 worth catching before anything else is believed.
    CLASS        the engine's event against the label's ifrs_hint, per class, so the
                 report says WHICH standards it handles and which it does not.
    EFFICIENCY   seconds and model calls per row, and how both move as the vendor mesh
                 warms up across entities.

WHAT IT DOES NOT DO

It does not map an engine event onto an ifrs_hint by hand. Where a mapping is needed it
is declared in EQUIV below, in one place, visible, and every unmapped pair is REPORTED
rather than silently scored wrong — a rig that quietly invents equivalences is measuring
its author's opinion of the engine, not the engine.

Parked rows are not counted as errors against class accuracy. Parking is a legitimate
engine answer — it means "not enough evidence", which is the behaviour the whole design
is built around — so resolution and correctness-when-resolved are reported separately.
Blending them would let a system that answers nothing look careful, and one that guesses
everything look strong.
"""
import collections
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
OUTDIR = os.path.join(ROOT, "output", "testdata")

# Engine event -> the label class it satisfies. DECLARED, not inferred, and deliberately
# narrow: anything not listed shows up in the "unmapped" report instead of being scored.
EQUIV = {
    "MERCHANT_PURCHASE": {"OPEX", "IAS16_PPE", "IFRS16_LEASE", "PREPAYMENT"},
    "BANK_FEE": {"BANK_CHARGE"},
    "FX_TRANSACTION_FEE": {"IAS21_FX_COST", "BANK_CHARGE"},
    "INTERNAL_TRANSFER": {"INTERNAL_TRANSFER"},
    "SALARY_PAYMENT": {"PAYROLL"},
    "TAX_PAYMENT": {"TAX_VAT", "TAX_PAYE_NIC"},
    "REVENUE_PAYOUT": {"IFRS15_REVENUE"},
    "CUSTOMER_RECEIPT": {"IFRS15_REVENUE"},
    "RENTAL_INCOME": {"IAS40_RENTAL_INCOME"},

    # Added 2026-08-20 for the banking/mortgage/disposal work. Each of these is a
    # DEFINITIONAL match, not a judgement — the engine's event and the label's class name
    # the same economic fact. Anything requiring an argument is deliberately left out, so
    # it reports as unmapped instead of quietly flattering the score.
    "MORTGAGE_INTEREST": {"IFRS9_BORROWING_INTEREST"},
    "MORTGAGE_REPAYMENT": {"IFRS9_BORROWING_REPAYMENT", "IFRS9_BORROWING_PRINCIPAL"},
    "LOAN_REPAYMENT": {"IFRS9_BORROWING_REPAYMENT", "IFRS9_BORROWING_PRINCIPAL"},
    "INTEREST_EARNED": {"INTEREST_INCOME"},
    "INTEREST_CHARGED": {"IFRS9_INTEREST_EXPENSE"},
    "OVERDRAFT_INTEREST": {"IFRS9_INTEREST_EXPENSE"},
    "LEASE_PAYMENT": {"IFRS16_LEASE"},
    "DISPOSAL": {"GAIN_ON_DISPOSAL", "IFRS9_DISPOSAL"},
    "INVESTMENT": {"IFRS9_INVESTMENT"},
    "CASH_DEPOSIT": {"INTERNAL_TRANSFER"},
}
PARKED = ("UNKNOWN", None, "")


def newest_run():
    runs = sorted(d for d in os.listdir(OUTDIR)
                  if d.startswith("part_") and os.path.isdir(os.path.join(OUTDIR, d)))
    return os.path.join(OUTDIR, runs[-1]) if runs else None


def main():
    run_dir = sys.argv[1] if len(sys.argv) > 1 else newest_run()
    if not run_dir or not os.path.isdir(run_dir):
        print("no run found in %s" % OUTDIR)
        return 2
    run = json.load(open(os.path.join(run_dir, "run.json"), encoding="utf-8"))
    decisions = json.load(open(os.path.join(run_dir, "decisions.json"), encoding="utf-8"))
    # THE ANSWER KEY IS ITS OWN WORKBOOK NOW, and that separation is the point: the
    # engine reads `Companies dataset.xlsx` (seven columns, a bank statement) and the
    # truth lives here, joined on txn_uid. Nothing in this file is ever handed to the
    # engine — it is opened after the run, to mark it.
    import openpyxl
    key_path = os.path.join(ROOT, "Testing Data", "Dataset answer key.xlsx")
    wk = openpyxl.load_workbook(key_path, data_only=True, read_only=True)
    labels = {}
    for sheet in wk.sheetnames:
        if sheet in ("Summary", "Accounts", "Label counts", "Accounting treatment"):
            continue
        rows = wk[sheet].iter_rows(values_only=True)
        hdr = {str(h): i for i, h in enumerate(next(rows)) if h}
        if "txn_uid" not in hdr:
            continue
        for r in rows:
            if not r or not r[hdr["txn_uid"]]:
                continue
            labels[r[hdr["txn_uid"]]] = {k: r[i] for k, i in hdr.items() if i < len(r)}
    print("answer key: %d labelled rows across %d sheets"
          % (len(labels), len(wk.sheetnames) - 4))

    tot = collections.Counter()
    by_class = collections.defaultdict(collections.Counter)
    unmapped = collections.Counter()
    dir_wrong = []
    per_entity = []

    for ent in decisions:
        e = collections.Counter()
        for uid, got in (ent.get("decided") or {}).items():
            lab = labels.get(uid)
            if not lab:
                tot["no_label"] += 1
                continue
            cls = lab.get("ifrs_hint")
            ev = got.get("event")
            tot["rows"] += 1
            e["rows"] += 1

            # DIRECTION — engine amount is signed, label says debit/credit
            try:
                amt = float(got.get("amount") or 0)
                want_out = lab.get("direction") == "debit"
                if (amt < 0) == want_out:
                    tot["dir_ok"] += 1
                else:
                    tot["dir_bad"] += 1
                    if len(dir_wrong) < 5:
                        dir_wrong.append((uid, amt, lab.get("direction")))
            except Exception:
                tot["dir_unknown"] += 1

            if ev in PARKED:
                tot["parked"] += 1
                e["parked"] += 1
                by_class[cls]["parked"] += 1
                continue
            tot["resolved"] += 1
            e["resolved"] += 1
            by_class[cls]["resolved"] += 1
            if ev not in EQUIV:
                unmapped[(ev, cls)] += 1
                by_class[cls]["unmapped"] += 1
                continue
            if cls in EQUIV[ev]:
                tot["class_ok"] += 1
                by_class[cls]["ok"] += 1
            else:
                tot["class_bad"] += 1
                by_class[cls]["wrong"] += 1
        per_entity.append((ent["entity_id"], e))

    n = tot["rows"] or 1
    scored = tot["class_ok"] + tot["class_bad"]
    print("=" * 78)
    print("ENGINE vs LABELS — %s" % os.path.basename(run_dir))
    print("=" * 78)
    # an in-progress run has no wall_secs yet; report what exists rather than crash
    print("rows scored %d | entities %d | wall %.1fs | live root unchanged: %s"
          % (tot["rows"], run.get("entities_run") or 0,
             run.get("wall_secs") or sum(p.get("secs") or 0
                                         for p in run.get("per_entity", [])),
             run.get("live_root_unchanged")))
    print()
    print("DIRECTION   %d ok / %d wrong   %s"
          % (tot["dir_ok"], tot["dir_bad"],
             "<-- DIALECT INVERTED" if tot["dir_bad"] > tot["dir_ok"] else ""))
    for uid, amt, d in dir_wrong:
        print("   %s engine %.2f but label says %s" % (uid, amt, d))
    print()
    print("RESOLUTION  %d resolved / %d parked  (%.1f%% reached an event)"
          % (tot["resolved"], tot["parked"], 100.0 * tot["resolved"] / n))
    if scored:
        print("CORRECT WHEN RESOLVED AND MAPPED  %d/%d = %.1f%%"
              % (tot["class_ok"], scored, 100.0 * tot["class_ok"] / scored))
    print("UNMAPPED EVENTS (not scored, reported)  %d" % sum(unmapped.values()))
    print()
    print("%-22s %7s %7s %7s %7s %7s" % ("label class", "n", "parked", "ok", "wrong", "unmap"))
    print("-" * 62)
    for cls, c in sorted(by_class.items(), key=lambda kv: -sum(kv[1].values())):
        tot_c = c["parked"] + c["resolved"]
        print("%-22s %7d %7d %7d %7d %7d"
              % (str(cls)[:22], tot_c, c["parked"], c["ok"], c["wrong"], c["unmapped"]))
    if unmapped:
        print()
        print("engine events with no declared label equivalent:")
        for (ev, cls), k in unmapped.most_common(12):
            print("   %-26s seen on label %-22s x%d" % (ev, cls, k))
    print()
    print("EFFICIENCY")
    for p in run.get("per_entity", []):
        if p.get("secs"):
            print("   %-30s %5d rows  %7.1fs  %5.2fs/row"
                  % (str(p.get("name"))[:30], p["rows"], p["secs"],
                     p["secs"] / max(p["rows"], 1)))
    err = os.path.join(run_dir, "errors.log")
    if os.path.exists(err) and os.path.getsize(err):
        print("\nERRORS LOGGED: %d bytes -> %s" % (os.path.getsize(err), err))
    else:
        print("\nno engine errors logged")
    return 0


if __name__ == "__main__":
    sys.exit(main())
