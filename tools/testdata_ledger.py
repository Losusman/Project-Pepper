"""Every transaction, one row each: what the engine saw, decided, and posted.

    py tools/testdata_ledger.py                 # newest run
    py tools/testdata_ledger.py <run_dir>

Writes ALL_TRANSACTIONS.xlsx into the run directory.

Sheets
    All transactions   every row the engine processed, joined to its journal posting and
                       to the label — one line, nothing summarised away
    Suspense           only the rows that posted Dr Suspense, with what the engine said
                       it was missing and what the label says it actually was
    Unresolved by class the shape of the gap: which standards never reach an event
    Journal            the raw double entry the engine wrote, per transaction

The verdict column separates three different things that a single "accuracy" number would
blend: PARKED (the engine declined, which is a legitimate answer), CORRECT, and WRONG.
A fourth, UNMAPPED, marks an engine event with no declared label equivalent — reported
rather than scored, because guessing an equivalence would measure the author's opinion of
the engine rather than the engine.
"""
import collections
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))
OUTDIR = (os.environ.get("PEPPER_RESULTS") or os.path.join(ROOT, "Demo", "Testing Result"))  # backend/pepper/results.py

from testdata_score import EQUIV, PARKED          # noqa: E402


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
    accounts = {a["account_id"]: a for a in
                json.load(open(os.path.join(part, "accounts.json"), encoding="utf-8"))}
    entities = {e["entity_id"]: e for e in
                json.load(open(os.path.join(part, "entities.json"), encoding="utf-8"))}

    # journal, keyed by the txn_uid the engine put in its narrative where it has one
    journal = {}
    jpath = os.path.join(run_dir, "_root", "books", "journal.jsonl")
    jrows = []
    if os.path.exists(jpath):
        with open(jpath, encoding="utf-8") as fh:
            for line in fh:
                if not line.strip():
                    continue
                j = json.loads(line)
                jrows.append(j)
                nar = str(j.get("narrative", ""))
                for tok in nar.replace(",", " ").split():
                    if tok.startswith("txn_"):
                        journal[tok] = j
                        break

    # fall back to matching on amount+date for postings whose narrative carries no uid
    by_amt = collections.defaultdict(list)
    for j in jrows:
        for ln in (j.get("lines") or []):
            if len(ln) >= 2:
                by_amt[(str(j.get("date")), str(ln[1]))].append(j)

    rows, suspense_rows = [], []
    tally = collections.Counter()
    unresolved = collections.defaultdict(collections.Counter)

    for ent in decisions:
        eid = ent["entity_id"]
        ename = entities.get(eid, {}).get("name")
        cthr = entities.get(eid, {}).get("capex_threshold")
        for uid, got in (ent.get("decided") or {}).items():
            f = feed.get(uid, {})
            lab = labels.get(uid, {})
            ev = got.get("event")
            cls = lab.get("ifrs_hint")
            parked = ev in PARKED
            if parked:
                verdict = "PARKED"
            elif ev not in EQUIV:
                verdict = "UNMAPPED"
            elif cls in EQUIV[ev]:
                verdict = "CORRECT"
            else:
                verdict = "WRONG"
            tally[verdict] += 1
            if parked:
                unresolved[cls]["parked"] += 1
            else:
                unresolved[cls]["resolved"] += 1

            j = journal.get(uid)
            if j is None:
                cand = by_amt.get((str(f.get("date_posted")),
                                   "%.2f" % abs(float(f.get("amount") or 0))))
                j = cand[0] if cand and len(cand) == 1 else None
            jl = (j or {}).get("lines") or []
            dr = next((l[0] for l in jl if len(l) > 2 and l[2] == "dr"), "")
            cr = next((l[0] for l in jl if len(l) > 2 and l[2] == "cr"), "")
            jamt = jl[0][1] if jl else ""

            amt = float(f.get("amount") or 0)
            row = (uid, eid, ename,
                   f.get("date_posted") or f.get("date_transacted"),
                   f.get("description"), amt, -amt,
                   "out" if amt > 0 else "in",
                   ev, got.get("status"), got.get("evidence"), got.get("missing"),
                   dr, cr, jamt,
                   cls, lab.get("category"), lab.get("counterparty"),
                   lab.get("direction"), lab.get("vat_treatment"), lab.get("vat_amount"),
                   lab.get("net_amount"), lab.get("prepaid_months"), cthr,
                   verdict,
                   "YES" if dr == "Suspense" else "")
            rows.append(row)
            if dr == "Suspense" or parked:
                suspense_rows.append(row)

    hdr = ["txn_uid", "entity_id", "entity", "date", "description",
           "feed amount", "engine signed amount", "direction",
           "ENGINE event", "status", "evidence", "missing",
           "journal Dr", "journal Cr", "journal amount",
           "label ifrs_hint", "label category", "label counterparty",
           "label direction", "vat_treatment", "vat_amount", "net_amount",
           "prepaid_months", "entity capex_threshold",
           "VERDICT", "in Suspense"]

    import openpyxl
    from openpyxl.styles import Font, PatternFill
    wb = openpyxl.Workbook()
    wb.remove(wb.active)

    def sheet(name, headers, data, widths=None):
        ws = wb.create_sheet(name[:31])
        ws.append(headers)
        for c in ws[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="404040")
        for r in data:
            ws.append(["" if v is None else
                       (json.dumps(v) if isinstance(v, (list, dict)) else v) for v in r])
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        for i, h in enumerate(headers, 1):
            w = max([len(str(h)) + 2] +
                    [len(str(r[i - 1])[:55]) + 2 for r in data[:300]]) if data else 16
            ws.column_dimensions[ws.cell(1, i).column_letter].width = min(w, 55)
        return ws

    rows.sort(key=lambda r: (r[1], str(r[3])))
    suspense_rows.sort(key=lambda r: (r[1], str(r[3])))
    sheet("All transactions", hdr, rows)
    sheet("Suspense", hdr, suspense_rows)
    sheet("Unresolved by class",
          ["label class", "rows", "parked", "resolved", "resolution %"],
          [(c, v["parked"] + v["resolved"], v["parked"], v["resolved"],
            round(100.0 * v["resolved"] / max(v["parked"] + v["resolved"], 1), 1))
           for c, v in sorted(unresolved.items(),
                              key=lambda kv: -(kv[1]["parked"] + kv[1]["resolved"]))])
    sheet("Journal", ["date", "narrative", "Dr account", "Cr account", "amount", "did"],
          [(j.get("date"), j.get("narrative"),
            next((l[0] for l in (j.get("lines") or []) if len(l) > 2 and l[2] == "dr"), ""),
            next((l[0] for l in (j.get("lines") or []) if len(l) > 2 and l[2] == "cr"), ""),
            (j.get("lines") or [["", ""]])[0][1], j.get("did")) for j in jrows])

    out = os.path.join(run_dir, "ALL_TRANSACTIONS.xlsx")
    wb.save(out)
    print("rows %d | suspense %d | %s"
          % (len(rows), len(suspense_rows),
             " ".join("%s=%d" % kv for kv in sorted(tally.items()))))
    print("-> %s" % out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
