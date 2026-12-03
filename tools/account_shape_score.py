# -*- coding: utf-8 -*-
"""Score the account-shape clerk against the corpus's declared `kind`.

    py tools/account_shape_score.py                 # newest corpus present
    py tools/account_shape_score.py --corpus pro2
    py tools/account_shape_score.py --detail        # one line per account

WHY THE SCORING LIVES HERE AND NOT IN THE ENGINE

`kind` is the answer. The engine must never see it — the same rule that keeps
`bank_txn_uid` out of the payout matcher — so the comparison happens in the rig, which is
the only place that holds the answer key and the engine's own output at once.

WHAT THE CLERK IS ALLOWED TO SEE

Exactly what a bank feed carries: date, signed amount, description, currency. Plus the
opening balance, which is an onboarding fact in the same sense the capitalisation threshold
is — every real onboarding hands over a balance. Nothing the engine classified, because the
things that would classify these rows need the subtype to do it.

WHAT A GOOD RESULT LOOKS LIKE

Not coverage. AGREEMENT among the accounts it holds a view on, with no contradiction of a
correct declaration — because this clerk's job is to catch a wrong subtype, and a check that
raises false questions about accounts that were declared correctly is worse than one that
stays quiet. An earlier version reached 45 accounts of 60 by adding a payment-rail signal
and fell to 80% agreement, including calling a client account a current account. It was
removed; 35 of 60 at 100% is the better instrument.
"""
import argparse
import collections
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from tools.testdata_run import CORPORA, DATA, _SUBTYPE          # noqa: E402
from backend.pepper.recognition import account_shape as sh      # noqa: E402


def _open(path):
    """openpyxl on a COPY. The corpus workbooks are routinely open in Excel while this is
    run, and a locked file is not a reason to report nothing."""
    import openpyxl
    try:
        return openpyxl.load_workbook(path, data_only=True, read_only=True)
    except PermissionError:
        tmp = os.path.join(tempfile.mkdtemp(), os.path.basename(path))
        shutil.copy(path, tmp)
        return openpyxl.load_workbook(tmp, data_only=True, read_only=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", default="", choices=[""] + sorted(CORPORA))
    ap.add_argument("--detail", action="store_true")
    args = ap.parse_args()

    for name in ([args.corpus] if args.corpus else ["pro2", "part_a", "bank_only"]):
        feed, labels, _docs = CORPORA[name]
        feed, labels = os.path.join(DATA, feed), os.path.join(DATA, labels)
        if os.path.exists(feed) and os.path.exists(labels):
            break
    else:
        raise SystemExit("no corpus found under %s" % DATA)
    print("corpus: %s" % os.path.basename(feed))

    acc = {}
    wb = _open(labels)
    it = wb["Accounts"].iter_rows(values_only=True)
    head = [str(h) for h in next(it)]
    col = dict((h, i) for i, h in enumerate(head))
    for r in it:
        if not r or not r[0]:
            continue
        acc[r[0]] = {
            "kind": _SUBTYPE.get(str(r[col["kind"]]).strip().lower(),
                                 str(r[col["kind"]]).strip().lower()),
            "opening": r[col["opening_balance"]] if "opening_balance" in col else 0,
            "ccy": (r[col["currency"]] if "currency" in col else "GBP") or "GBP",
            "name": (r[col["internal_ref"]] if "internal_ref" in col else r[0]) or r[0]}
    wb.close()

    # THE FEED'S SIGN CONVENTION, applied once and declared. The corpus writes money OUT as
    # positive — the dialect carries debit/credit columns and the engine derives
    # `credit - debit` — and the clerk has to see the same signs the ledger will.
    rows = collections.defaultdict(list)
    wb = _open(feed)
    for sheet in wb.sheetnames:
        if not sheet.upper().endswith("BANK"):
            continue
        it = wb[sheet].iter_rows(values_only=True)
        h = dict((str(x), i) for i, x in enumerate(next(it)))
        for r in it:
            if not r or not r[h["account_id"]]:
                continue
            rows[r[h["account_id"]]].append({
                "date": str(r[h.get("date_posted", h["date_transacted"])] or "")[:10],
                "amount": -float(r[h["amount"]] or 0),
                "description": r[h["description"]] or ""})
    wb.close()

    tally = collections.Counter()
    by_kind = collections.defaultdict(collections.Counter)
    wrong = []
    for aid, a in sorted(acc.items(), key=lambda kv: str(kv[1]["name"])):
        claim = sh.observe(rows.get(aid, []), opening_balance=a["opening"],
                           currency=a["ccy"])
        verdict, _atoms, note = sh.check(a["kind"], claim)
        tally[verdict] += 1
        by_kind[a["kind"]][verdict] += 1
        if verdict == "conflicts":
            wrong.append((a["name"], a["kind"], claim.get("shape"), note))
        if args.detail:
            print("  %-26s %-10s %-10s %-13s %-9s %5s %3s" %
                  (str(a["name"])[:26], a["kind"], claim.get("shape") or "-",
                   claim.get("tier"), verdict, claim.get("rows"), claim.get("months")))

    n = sum(tally.values())
    held = tally["agrees"] + tally["conflicts"]
    print("\naccounts %d | %s" % (n, "  ".join("%s %d" % kv for kv in tally.most_common())))
    if held:
        print("held a view on %d: %d agreed, %d contradicted a declaration -> %.1f%%"
              % (held, tally["agrees"], tally["conflicts"],
                 100.0 * tally["agrees"] / held))
    for k in sorted(by_kind):
        print("  %-10s %s" % (k, "  ".join("%s %d" % kv for kv in by_kind[k].most_common())))
    # A CONTRADICTION IS THE ONLY REAL FAILURE. Declining to judge is the instrument working.
    for w in wrong:
        print("  CONTRADICTED  %-24s declared %-10s observed %-10s  %s" % w)
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
