"""One workbook for a whole part: statements, subledger, mesh, entity-by-entity.

    py tools/testdata_consolidated.py [run_dir]

Writes CONSOLIDATED_<part>.xlsx.

THE STATEMENTS ARE THE ENGINE'S, NOT THIS FILE'S

The P&L, the balance sheet, the nature note and the IAS 1 compliance check are produced by
calling `presentation.management_pnl`, `presentation.statutory_pnl`, `ias1.sofp`,
`ias1.nature_note` and `ias1.compliance` on the ledger the run left behind. This file adds
no arithmetic of its own to any of them — if a caption is wrong or a total does not foot,
that is the engine's answer and it is reported as such. A rig that recomputed the P&L
would be grading its author's spreadsheet against the engine's ledger.

Sheets
    Summary            rows, routes, resolution, timings for the part
    Per entity         each business: rows, routes, suspense rate, seconds
    P&L (management)   engine: presentation.management_pnl
    P&L (statutory)    engine: presentation.statutory_pnl — IAS 1.103 by function
    Balance sheet      engine: ias1.sofp, with its own balance check
    Nature note        engine: ias1.nature_note (IAS 1.104)
    IAS 1 compliance   engine: ias1.compliance
    Trial balance      every account and balance the engine holds
    Double entry       every journal line, both sides, with its decision id
    Sub GL             the counterparty subledger (open item register)
    Self movements     own-account transfers: money that moved without leaving the business
    Vendor mesh        every identity the run learned or refined
    Suspense           what parked, with the engine's own "missing" reason
    Errors             the run's error log
"""
import collections
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))
OUTDIR = (os.environ.get("PEPPER_RESULTS") or os.path.join(ROOT, "Demo", "Testing Result"))  # backend/pepper/results.py

from testdata_score import PARKED                      # noqa: E402


def newest_run():
    runs = sorted(d for d in os.listdir(OUTDIR)
                  if d.startswith("part_") and os.path.isdir(os.path.join(OUTDIR, d)))
    return os.path.join(OUTDIR, runs[-1]) if runs else None


def jsonl(path):
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if line:
                try:
                    yield json.loads(line)
                except Exception:
                    continue


def main():
    run_dir = sys.argv[1] if len(sys.argv) > 1 else newest_run()
    run = json.load(open(os.path.join(run_dir, "run.json"), encoding="utf-8"))
    decisions = json.load(open(os.path.join(run_dir, "decisions.json"), encoding="utf-8"))
    troot = os.path.join(run_dir, "_root")
    part = os.path.join(ROOT, "Testing Data", run["part"])

    feed, labels = {}, {}
    for fname, sink in (("feed.jsonl", feed), ("labels.jsonl", labels)):
        for d in jsonl(os.path.join(part, fname)):
            sink[d["txn_uid"]] = d
    entities = {e["entity_id"]: e for e in
                json.load(open(os.path.join(part, "entities.json"), encoding="utf-8"))}

    # ---- the ENGINE's own ledger and statements -------------------------------------
    from backend.pepper.orchestrator.pipeline import Pepper
    from backend.pepper.ledger import presentation as pres
    from backend.pepper.ledger import ias1
    pep = Pepper(troot)
    ledger = pep.ledger
    engine_err = []

    def engine(fn, *a, **k):
        """Call an engine statement builder. A failure is REPORTED, never substituted —
        an empty sheet says the engine could not produce it, which is the finding."""
        try:
            return fn(*a, **k)
        except Exception as exc:
            engine_err.append("%s: %s: %s" % (getattr(fn, "__name__", fn),
                                              type(exc).__name__, str(exc)[:200]))
            return None

    mgmt = engine(pres.management_pnl, ledger)
    stat = engine(pres.statutory_pnl, ledger)
    sofp = engine(ias1.sofp, ledger)
    note = engine(ias1.nature_note, ledger)
    comp = engine(ias1.compliance, ledger, pep.sub if hasattr(pep, "sub") else None)

    # ---- routes and suspense from the run ------------------------------------------
    routes = collections.Counter()
    per_ent = []
    parked_rows, self_moves = [], []
    for ent in decisions:
        eid = ent["entity_id"]
        e = entities.get(eid, {})
        s = {k: v for k, v in (ent.get("summary") or {}).items()
             if k not in ("dialect", "review_flags")}
        for k, v in s.items():
            routes[k] += v
        d = ent.get("decided") or {}
        park = [u for u, g in d.items() if g.get("event") in PARKED]
        per_ent.append((eid, e.get("name"), e.get("sector"), sum(s.values()),
                        len(park), round(100.0 * len(park) / max(len(d), 1), 1),
                        json.dumps(s)))
        for u, g in d.items():
            f, lab = feed.get(u, {}), labels.get(u, {})
            if g.get("event") in PARKED:
                parked_rows.append((e.get("name"), u, lab.get("ifrs_hint"),
                                    lab.get("category"), lab.get("counterparty"),
                                    lab.get("magnitude"), f.get("description"),
                                    json.dumps(g.get("missing"))))
            elif "TRANSFER" in str(g.get("event")):
                self_moves.append((e.get("name"), u, g.get("event"), f.get("date_posted"),
                                   f.get("amount"), f.get("description"),
                                   lab.get("ifrs_hint")))

    # ---- ledger detail --------------------------------------------------------------
    tb = []
    try:
        for acc, t in ledger.coa.items():
            b = ledger.balance(acc)
            if b != 0:
                tb.append((acc, t, float(b)))
    except Exception as exc:
        engine_err.append("trial balance: %s" % exc)

    journal, dr_tot, cr_tot = [], 0.0, 0.0
    for j in jsonl(os.path.join(troot, "books", "journal.jsonl")):
        for ln in (j.get("lines") or []):
            if len(ln) >= 3:
                amt = float(ln[1])
                journal.append((j.get("date"), j.get("narrative"), ln[0], ln[2],
                                amt, j.get("did")))
                if ln[2] == "dr":
                    dr_tot += amt
                else:
                    cr_tot += amt

    sub = []
    p = os.path.join(troot, "the_mind", "subledger.json")
    if os.path.exists(p):
        try:
            recs = json.load(open(p, encoding="utf-8"))
            recs = recs if isinstance(recs, list) else list(recs.values())
            for r in recs:
                sub.append((r.get("counterparty_id"), r.get("entry_type"),
                            r.get("original_amount"), r.get("outstanding_amount"),
                            r.get("account"), r.get("ifrs_classification"),
                            r.get("status"), r.get("inception_type"),
                            str(r.get("created_by_rule", ""))[:160]))
        except Exception as exc:
            engine_err.append("subledger: %s" % exc)

    mesh, live_keys = [], set()
    for d in jsonl(os.path.join(ROOT, "the_mind", "vendor_mind.jsonl")):
        if d.get("ckey"):
            live_keys.add(d["ckey"])
    for d in jsonl(os.path.join(troot, "the_mind", "vendor_mind.jsonl")):
        if not d.get("ckey"):
            continue
        pr = d.get("profile") or {}
        mesh.append(("NEW" if d["ckey"] not in live_keys else "known",
                     d.get("ckey"), d.get("canonical_name"), pr.get("business_type"),
                     json.dumps(pr.get("sells") or []), d.get("source"),
                     d.get("relationship_id"), d.get("ts")))

    # ---- workbook -------------------------------------------------------------------
    import openpyxl
    from openpyxl.styles import Font, PatternFill
    wb = openpyxl.Workbook()
    wb.remove(wb.active)

    def sheet(name, headers, rows):
        ws = wb.create_sheet(name[:31])
        ws.append(headers)
        for c in ws[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="404040")
        for r in rows:
            ws.append(["" if v is None else v for v in r])
        ws.freeze_panes = "A2"
        if rows:
            ws.auto_filter.ref = ws.dimensions
        for i, h in enumerate(headers, 1):
            w = max([len(str(h)) + 2] +
                    [len(str(r[i - 1])[:55]) + 2 for r in rows[:200]]) if rows else 16
            ws.column_dimensions[ws.cell(1, i).column_letter].width = min(w, 58)

    done = [x for x in run.get("per_entity", []) if x.get("secs")]
    rows_done = sum(x["rows"] for x in done)
    secs = sum(x["secs"] for x in done)
    n_routes = sum(routes.values()) or 1
    susp = routes.get("SUSPENSE(UNKNOWN)", 0) + routes.get("SUSPENSE(INTERNAL_TRANSFER)", 0)
    sheet("Summary", ["metric", "value", "note"], [
        ("part", run.get("part"), ""),
        ("entities", len(done), "of 36 — run suspended deliberately"),
        ("rows processed", rows_done, "of 25,000"),
        ("wall seconds", round(secs, 1), "%.2fs/row" % (secs / max(rows_done, 1))),
        ("", "", ""),
        ("resolved", n_routes - susp, "%.1f%%" % (100.0 * (n_routes - susp) / n_routes)),
        ("parked in suspense", susp, "%.1f%%" % (100.0 * susp / n_routes)),
        ("", "", ""),
    ] + [("route: %s" % k, v, "%.1f%%" % (100.0 * v / n_routes))
         for k, v in routes.most_common()] + [
        ("", "", ""),
        ("journal lines", len(journal), ""),
        ("total debits", round(dr_tot, 2), ""),
        ("total credits", round(cr_tot, 2), ""),
        ("DOUBLE ENTRY BALANCED", "YES" if abs(dr_tot - cr_tot) < 0.01 else
         "NO — out by %.2f" % (dr_tot - cr_tot), "engine's own postings"),
        ("subledger entries", len(sub), ""),
        ("vendor identities", len(mesh), ""),
        ("live root unchanged", run.get("live_root_unchanged"), ""),
        ("engine statement errors", len(engine_err), "see Errors sheet"),
    ])

    sheet("Per entity", ["entity_id", "name", "sector", "rows", "parked",
                         "suspense %", "routes"], per_ent)

    if mgmt:
        rev, cos, gross, lines, operating, other = mgmt
        sheet("P&L (management)", ["line", "amount"],
              [("Revenue", float(rev)), ("Cost of sales", float(cos)),
               ("GROSS PROFIT", float(gross))] +
              [(a, float(v)) for a, v in lines] +
              [("Other income", float(other)), ("OPERATING PROFIT", float(operating))])
    else:
        sheet("P&L (management)", ["line", "amount"], [])

    if stat:
        rev, cos, gross, caps, operating, other = stat
        sheet("P&L (statutory)", ["IAS 1.103 caption", "amount"],
              [("Revenue", float(rev)), ("Cost of sales", float(cos)),
               ("GROSS PROFIT", float(gross))] +
              [(c, float(v)) for c, v in caps] +
              [("Other income", float(other)), ("OPERATING PROFIT", float(operating))])
    else:
        sheet("P&L (statutory)", ["IAS 1.103 caption", "amount"], [])

    if sofp:
        sections, ta, te, tl = sofp
        rows = []
        for sec, items in sections.items():
            for acc, amt, para in items:
                rows.append((sec, acc, float(amt), para))
        rows += [("", "TOTAL ASSETS", float(ta), ""),
                 ("", "TOTAL EQUITY", float(te), ""),
                 ("", "TOTAL LIABILITIES", float(tl), ""),
                 ("", "BALANCES?", "YES" if abs(float(ta) - float(te) - float(tl)) < 0.01
                  else "NO — out by %.2f" % (float(ta) - float(te) - float(tl)), "")]
        sheet("Balance sheet", ["section", "account", "amount", "IAS 1 para"], rows)
    else:
        sheet("Balance sheet", ["section", "account", "amount", "IAS 1 para"], [])

    sheet("Nature note", ["item", "amount"],
          [(a, float(b)) for a, b in (note or [])] if note else [])
    sheet("IAS 1 compliance", ["check", "result"],
          [(str(k), str(v)) for k, v in (comp.items() if isinstance(comp, dict)
                                         else enumerate(comp or []))])
    sheet("Trial balance", ["account", "type", "balance"], sorted(tb))
    sheet("Double entry", ["date", "narrative", "account", "dr/cr", "amount", "decision id"],
          journal[:60000])
    sheet("Sub GL", ["counterparty", "entry type", "original", "outstanding",
                     "GL control", "ifrs class", "status", "inception", "created_by_rule"],
          sub)
    sheet("Self movements", ["entity", "txn_uid", "event", "date", "amount",
                             "description", "label class"], self_moves)
    sheet("Vendor mesh", ["status", "ckey", "canonical name", "business type", "sells",
                          "source", "relationship_id", "learned at"], mesh)
    sheet("Suspense", ["entity", "txn_uid", "label class", "label category",
                       "counterparty", "amount", "description", "engine says missing"],
          parked_rows[:60000])

    errs = [(l.rstrip()[:300],) for l in
            open(os.path.join(run_dir, "errors.log"), encoding="utf-8", errors="replace")
            if l.strip()] if os.path.exists(os.path.join(run_dir, "errors.log")) else []
    sheet("Errors", ["error"],
          [("ENGINE STATEMENT: " + e,) for e in engine_err] + errs
          or [("no errors logged",)])

    out = os.path.join(run_dir, "CONSOLIDATED_%s.xlsx" % run.get("part", "part"))
    wb.save(out)
    print("entities %d | rows %d | resolved %.1f%% | journal %d lines | dr %.2f cr %.2f | "
          "balanced %s" % (len(done), rows_done, 100.0 * (n_routes - susp) / n_routes,
                           len(journal), dr_tot, cr_tot,
                           abs(dr_tot - cr_tot) < 0.01))
    if engine_err:
        print("ENGINE STATEMENT ERRORS: %s" % engine_err[:3])
    print("-> %s" % out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
