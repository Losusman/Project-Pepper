"""Excel report for a Testing Data run: results, discoveries, efficiency, errors.

    py tools/testdata_report.py                 # newest run
    py tools/testdata_report.py <run_dir>

Sheets
    Summary            headline numbers, one screen
    By class           every label class against what the engine did with it
    Per entity         rows, seconds, resolution rate, as the mesh warms
    Vendor discovery   vendors the mesh learned DURING this run (test root minus live)
    Cost classifier    function decisions learned during the run, and their source
    Wrong commits      every row the engine committed and got wrong
    Parked             what it declined to answer, by class and description pattern
    Errors             whatever the engine raised

Discoveries are computed as the difference between the run's isolated mind and the live
one, so a "discovery" is something this data taught, not something already known.
"""
import collections
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))
OUTDIR = (os.environ.get("PEPPER_RESULTS") or os.path.join(ROOT, "Demo", "Testing Result"))  # backend/pepper/results.py

from testdata_score import EQUIV, PARKED          # noqa: E402  one source of truth


def newest_run():
    runs = sorted(d for d in os.listdir(OUTDIR)
                  if d.startswith("part_") and os.path.isdir(os.path.join(OUTDIR, d)))
    return os.path.join(OUTDIR, runs[-1]) if runs else None


def jsonl_keys(path, fields):
    """{identity: record} for a learned file, tolerant of schema drift."""
    out = {}
    if not os.path.exists(path):
        return out
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            k = next((str(d[f]) for f in fields if d.get(f)), None)
            if k:
                out[k] = d
    return out


def main():
    run_dir = sys.argv[1] if len(sys.argv) > 1 else newest_run()
    if not run_dir or not os.path.isdir(run_dir):
        print("no run in %s" % OUTDIR)
        return 2
    run = json.load(open(os.path.join(run_dir, "run.json"), encoding="utf-8"))
    decisions = json.load(open(os.path.join(run_dir, "decisions.json"), encoding="utf-8"))
    # THE DATA MOVED TO WORKBOOKS and this tool was still reading the old jsonl pair.
    # The engine reads `Companies dataset.xlsx` (seven columns, a bank statement); the
    # truth lives in `Dataset answer key.xlsx` and is opened only here, after the run.
    import openpyxl
    SKIP = ("Summary", "Accounts", "Label counts", "Accounting treatment",
            "Business context")

    def _sheets(path):
        wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
        for name in wb.sheetnames:
            if name in SKIP:
                continue
            rows = wb[name].iter_rows(values_only=True)
            try:
                hdr = {str(h): i for i, h in enumerate(next(rows)) if h}
            except StopIteration:
                continue
            if "txn_uid" in hdr:
                yield rows, hdr

    labels = {}
    for rows, hdr in _sheets(os.path.join(ROOT, "Testing Data", "Dataset answer key.xlsx")):
        for r in rows:
            if r and r[hdr["txn_uid"]]:
                labels[r[hdr["txn_uid"]]] = {k: r[i] for k, i in hdr.items() if i < len(r)}
    feed = {}
    for rows, hdr in _sheets(os.path.join(ROOT, "Testing Data", "Companies dataset.xlsx")):
        for r in rows:
            if r and r[hdr["txn_uid"]]:
                feed[r[hdr["txn_uid"]]] = {k: r[i] for k, i in hdr.items() if i < len(r)}

    tot = collections.Counter()
    by_class = collections.defaultdict(collections.Counter)
    wrong_rows, parked_rows, unmapped = [], [], collections.Counter()

    for ent in decisions:
        for uid, got in (ent.get("decided") or {}).items():
            lab = labels.get(uid)
            if not lab:
                tot["no_label"] += 1
                continue
            cls, ev = lab.get("ifrs_hint"), got.get("event")
            desc = (feed.get(uid) or {}).get("description", "")
            tot["rows"] += 1
            try:
                amt = float(got.get("amount") or 0)
                tot["dir_ok" if (amt < 0) == (lab.get("direction") == "debit")
                    else "dir_bad"] += 1
            except Exception:
                tot["dir_unknown"] += 1
            if ev in PARKED:
                tot["parked"] += 1
                by_class[cls]["parked"] += 1
                parked_rows.append((uid, cls, lab.get("category"), lab.get("counterparty"),
                                    lab.get("magnitude"), desc, got.get("missing")))
                continue
            tot["resolved"] += 1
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
                wrong_rows.append((uid, cls, ev, lab.get("category"),
                                   lab.get("counterparty"), lab.get("magnitude"), desc,
                                   got.get("evidence")))

    # DISCOVERIES: isolated mind minus live mind
    troot_mind = os.path.join(run_dir, "_root", "the_mind")
    live_mind = os.path.join(ROOT, "the_mind")
    VKEY = ("ckey", "relationship_id", "canonical_name")
    v_after = jsonl_keys(os.path.join(troot_mind, "vendor_mind.jsonl"), VKEY)
    v_before = jsonl_keys(os.path.join(live_mind, "vendor_mind.jsonl"), VKEY)
    # NEW = a ckey the live mesh has never seen. UPDATED = a ckey it knows whose record
    # this data changed. Both are discovery; reporting only the first hides most of it.
    new_vendors = {k: v for k, v in v_after.items() if k not in v_before}
    upd_vendors = {k: v for k, v in v_after.items()
                   if k in v_before and json.dumps(v, sort_keys=True)
                   != json.dumps(v_before[k], sort_keys=True)}
    c_after = jsonl_keys(os.path.join(troot_mind, "cost_function_learned.jsonl"),
                         ("key", "vendor", "rel"))
    c_before = jsonl_keys(os.path.join(live_mind, "cost_function_learned.jsonl"),
                          ("key", "vendor", "rel"))
    new_funcs = {k: v for k, v in c_after.items() if k not in c_before}

    import openpyxl
    from openpyxl.styles import Font, PatternFill
    wb = openpyxl.Workbook()
    hdr = Font(bold=True, color="FFFFFF")
    fill = PatternFill("solid", fgColor="404040")

    def sheet(name, headers, rows):
        ws = wb.create_sheet(name)
        ws.append(headers)
        for c in ws[1]:
            c.font = hdr
            c.fill = fill
        for r in rows:
            ws.append(["" if v is None else
                       (json.dumps(v) if isinstance(v, (list, dict)) else v) for v in r])
        ws.freeze_panes = "A2"
        for i, h in enumerate(headers, 1):
            width = max(len(str(h)) + 2,
                        *(len(str(r[i - 1])[:60]) + 2 for r in rows[:200])) if rows else 14
            ws.column_dimensions[ws.cell(1, i).column_letter].width = min(width, 62)
        return ws

    wb.remove(wb.active)
    n = tot["rows"] or 1
    scored = tot["class_ok"] + tot["class_bad"]
    ents = [p for p in run.get("per_entity", []) if p.get("secs")]
    secs = sum(p["secs"] for p in ents)
    rows_done = sum(p["rows"] for p in ents)
    sheet("Summary", ["metric", "value", "note"], [
        ("part", run.get("part"), ""),
        ("entities processed", len(ents), "of 36"),
        ("rows scored", tot["rows"], ""),
        ("", "", ""),
        ("DIRECTION correct", "%d / %d" % (tot["dir_ok"], tot["dir_ok"] + tot["dir_bad"]),
         "sanity: a wrong dialect scores ~0 and invalidates everything below"),
        ("", "", ""),
        ("RESOLVED", tot["resolved"], "engine reached an event"),
        ("PARKED", tot["parked"], "engine declined — a legitimate answer, not an error"),
        ("resolution rate", "%.1f%%" % (100.0 * tot["resolved"] / n), ""),
        ("", "", ""),
        ("CORRECT when resolved", "%d / %d" % (tot["class_ok"], scored), ""),
        ("precision", "%.1f%%" % (100.0 * tot["class_ok"] / scored) if scored else "n/a",
         "of the rows it committed to"),
        ("wrong commits", tot["class_bad"], "offered the owner a wrong answer"),
        ("unmapped events", sum(unmapped.values()), "reported, never silently scored"),
        ("", "", ""),
        ("seconds", round(secs, 1), ""),
        ("sec / row", round(secs / max(rows_done, 1), 3), ""),
        ("", "", ""),
        ("vendors NEW", len(new_vendors), "ckey the live mesh had never seen"),
        ("subledger entries", "see Subledger summary sheet", ""),
        ("vendors UPDATED", len(upd_vendors), "known vendor whose record this data changed"),
        ("cost functions learned", len(new_funcs), ""),
        ("live root unchanged", run.get("live_root_unchanged"),
         "hash of every file under books/, the_mind/, seals/"),
    ])

    sheet("By class", ["label class", "rows", "parked", "correct", "wrong", "unmapped",
                       "resolution %", "precision %"],
          [(c, (v["parked"] + v["resolved"]), v["parked"], v["ok"], v["wrong"],
            v["unmapped"],
            round(100.0 * v["resolved"] / max(v["parked"] + v["resolved"], 1), 1),
            round(100.0 * v["ok"] / max(v["ok"] + v["wrong"], 1), 1) if (v["ok"] + v["wrong"]) else "")
           for c, v in sorted(by_class.items(),
                              key=lambda kv: -(kv[1]["parked"] + kv[1]["resolved"]))])

    per_ent_res = {}
    for ent in decisions:
        d = ent.get("decided") or {}
        res = sum(1 for g in d.values() if g.get("event") not in PARKED)
        per_ent_res[ent["entity_id"]] = (res, len(d))
    sheet("Per entity", ["#", "entity_id", "name", "rows", "seconds", "sec/row",
                         "resolved", "resolution %"],
          [(i, p["entity_id"], p.get("name"), p["rows"], p.get("secs"),
            round((p.get("secs") or 0) / max(p["rows"], 1), 3),
            per_ent_res.get(p["entity_id"], (0, 0))[0],
            round(100.0 * per_ent_res.get(p["entity_id"], (0, 1))[0] /
                  max(per_ent_res.get(p["entity_id"], (0, 1))[1], 1), 1))
           for i, p in enumerate(run.get("per_entity", []), 1)])

    sheet("Vendor discovery", ["status", "ckey", "canonical name", "business type",
                              "sells", "source", "record"],
          [("NEW", k, v.get("canonical_name"),
            (v.get("profile") or {}).get("business_type"),
            (v.get("profile") or {}).get("sells"), v.get("source"), json.dumps(v)[:300])
           for k, v in sorted(new_vendors.items())[:3000]] +
          [("UPDATED", k, v.get("canonical_name"),
            (v.get("profile") or {}).get("business_type"),
            (v.get("profile") or {}).get("sells"), v.get("source"), json.dumps(v)[:300])
           for k, v in sorted(upd_vendors.items())[:3000]])

    sheet("Cost classifier", ["key", "vendor", "essence", "function", "source", "record"],
          [(k, v.get("vendor"), v.get("essence"), v.get("function"),
            v.get("src") or v.get("source"), json.dumps(v)[:300])
           for k, v in sorted(new_funcs.items())[:5000]])

    sheet("Wrong commits", ["txn_uid", "label class", "engine event", "label category",
                            "label counterparty", "amount", "description", "evidence"],
          wrong_rows[:5000])
    sheet("Parked", ["txn_uid", "label class", "label category", "label counterparty",
                     "amount", "description", "engine says missing"], parked_rows[:8000])
    sheet("Unmapped events", ["engine event", "label class", "count"],
          [(e, c, k) for (e, c), k in unmapped.most_common()])

    errp = os.path.join(run_dir, "errors.log")
    errs = []
    if os.path.exists(errp):
        with open(errp, encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    errs.append((line.rstrip()[:300],))
    sheet("Errors", ["engine error log"], errs or [("no engine errors logged",)])

    # ---------------- SUBLEDGER: what reached the counterparty register ----------------
    #
    # The subledger is downstream of recognition: an entry is keyed on counterparty_id, so
    # a transaction the engine parked has no identity and can never appear here. Coverage
    # is therefore reported against RESOLVED rows, not against all rows — measuring it
    # against everything would just restate the recognition gap under a second name.
    #
    # created_by_rule is the audit field. A deterministic decision writes a paragraph
    # ("[ADM-finance] IAS 1.103 | ..."); a model-assisted one has been writing its own
    # prose ("Google Workspace is a general productivity suite ..."). Both post. Only one
    # is a citation, and an auditor cannot tell them apart from the classification field,
    # so they are counted separately here.
    def sub_records(path):
        if not os.path.exists(path):
            return []
        try:
            d = json.load(open(path, encoding="utf-8"))
        except Exception:
            return []
        return d if isinstance(d, list) else list(d.values())

    sl_after = sub_records(os.path.join(troot_mind, "subledger.json"))
    sl_before = sub_records(os.path.join(live_mind, "subledger.json"))
    before_keys = {json.dumps(e, sort_keys=True) for e in sl_before}
    sl_new = [e for e in sl_after if json.dumps(e, sort_keys=True) not in before_keys]

    CITE = ("IAS", "IFRS", "IAS_", "[")          # a citation names a standard or a rule id
    cited = [e for e in sl_new
             if any(t in str(e.get("created_by_rule", "")) for t in CITE)]
    prose = [e for e in sl_new if e not in cited]
    outstanding = [e for e in sl_new
                   if str(e.get("outstanding_amount", "0")) not in ("0", "0.00", "")]
    no_cp = [e for e in sl_new if not e.get("counterparty_id")]
    cps = collections.Counter(e.get("counterparty_id") for e in sl_new)
    types = collections.Counter(e.get("entry_type") for e in sl_new)
    status = collections.Counter(e.get("status") for e in sl_new)
    incept = collections.Counter(e.get("inception_type") for e in sl_new)
    accts = collections.Counter(e.get("account") for e in sl_new)

    resolved = tot["resolved"] or 1
    sheet("Subledger summary", ["metric", "value", "note"], [
        ("entries created by this run", len(sl_new), "isolated register minus the live one"),
        ("distinct counterparties", len(cps), ""),
        ("", "", ""),
        ("resolved transactions", tot["resolved"], "only these can reach the subledger"),
        ("subledger entries per resolved txn", round(len(sl_new) / resolved, 3),
         "≈1.0 means every recognised purchase opened an item"),
        ("parked transactions", tot["parked"],
         "no counterparty identity — cannot reach the register at all"),
        ("", "", ""),
        ("-- ISSUES --", "", ""),
        ("created_by_rule WITHOUT a citation", len(prose),
         "model prose in the audit field instead of an IFRS paragraph"),
        ("created_by_rule with a citation", len(cited), ""),
        ("entries with no counterparty_id", len(no_cp), "would be unattributable"),
        ("still outstanding", len(outstanding),
         "0 means every item opened and settled in the same movement — nothing to age"),
        ("", "", ""),
        ("-- BREAKDOWN --", "", ""),
    ] + [("entry_type: %s" % k, v, "") for k, v in types.most_common()]
      + [("status: %s" % k, v, "") for k, v in status.most_common()]
      + [("inception: %s" % k, v, "") for k, v in incept.most_common()]
      + [("GL control: %s" % k, v, "") for k, v in accts.most_common()])

    sheet("Subledger entries",
          ["counterparty_id", "entry_type", "original", "outstanding", "GL control",
           "ifrs_classification", "status", "inception", "due date",
           "audit field cites a rule?", "created_by_rule", "item_id"],
          [(e.get("counterparty_id"), e.get("entry_type"), e.get("original_amount"),
            e.get("outstanding_amount"), e.get("account"), e.get("ifrs_classification"),
            e.get("status"), e.get("inception_type"), e.get("due_date"),
            "yes" if e in cited else "NO — prose",
            str(e.get("created_by_rule", ""))[:200], e.get("item_id"))
           for e in sl_new[:8000]])

    sheet("Subledger by counterparty", ["counterparty_id", "entries", "total original"],
          [(k, v, round(sum(float(e.get("original_amount") or 0) for e in sl_new
                            if e.get("counterparty_id") == k), 2))
           for k, v in cps.most_common()])

    out = os.path.join(run_dir, "REPORT_%s.xlsx" % run.get("part", "part"))
    wb.save(out)
    print("rows %d | resolved %d (%.1f%%) | precision %s | vendors +%d | functions +%d"
          % (tot["rows"], tot["resolved"], 100.0 * tot["resolved"] / n,
             ("%.1f%%" % (100.0 * tot["class_ok"] / scored)) if scored else "n/a",
             len(new_vendors) + len(upd_vendors), len(new_funcs)))
    print("-> %s" % out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
