"""Two standalone workbooks: what the VENDOR MESH and the COST CLASSIFIER learned.

    py tools/testdata_discovery.py                 # newest run
    py tools/testdata_discovery.py <run_dir>

Writes VENDOR_MESH_DISCOVERY.xlsx and COST_CLASSIFIER_DISCOVERY.xlsx into the run
directory.

A "discovery" is the run's isolated mind MINUS the live mind, so it is what this data
taught and not what the engine already knew. NEW means a key the live mesh has never
held; UPDATED means a key it holds whose record this data changed. Reporting only NEW
hides most of the learning, because the mesh mostly refines what it already has.
"""
import collections
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTDIR = (os.environ.get("PEPPER_RESULTS") or os.path.join(ROOT, "Demo", "Testing Result"))  # backend/pepper/results.py


def newest_run():
    runs = sorted(d for d in os.listdir(OUTDIR)
                  if d.startswith("part_") and os.path.isdir(os.path.join(OUTDIR, d)))
    return os.path.join(OUTDIR, runs[-1]) if runs else None


def records(path, fields):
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


def split(after, before):
    new = {k: v for k, v in after.items() if k not in before}
    upd = {k: v for k, v in after.items()
           if k in before and json.dumps(v, sort_keys=True)
           != json.dumps(before[k], sort_keys=True)}
    return new, upd


def book(path, sheets):
    import openpyxl
    from openpyxl.styles import Font, PatternFill
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, headers, rows in sheets:
        ws = wb.create_sheet(name[:31])
        ws.append(headers)
        for c in ws[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="404040")
        for r in rows:
            ws.append(["" if v is None else
                       (json.dumps(v) if isinstance(v, (list, dict)) else v) for v in r])
        ws.freeze_panes = "A2"
        for i, h in enumerate(headers, 1):
            w = max([len(str(h)) + 2] +
                    [len(str(r[i - 1])[:60]) + 2 for r in rows[:300]]) if rows else 16
            ws.column_dimensions[ws.cell(1, i).column_letter].width = min(w, 60)
    wb.save(path)
    return path


def main():
    run_dir = sys.argv[1] if len(sys.argv) > 1 else newest_run()
    if not run_dir or not os.path.isdir(run_dir):
        print("no run in %s" % OUTDIR)
        return 2
    tm = os.path.join(run_dir, "_root", "the_mind")
    lm = os.path.join(ROOT, "the_mind")

    v_new, v_upd = split(records(os.path.join(tm, "vendor_mind.jsonl"),
                                 ("ckey", "relationship_id", "canonical_name")),
                         records(os.path.join(lm, "vendor_mind.jsonl"),
                                 ("ckey", "relationship_id", "canonical_name")))
    c_new, c_upd = split(records(os.path.join(tm, "cost_function_learned.jsonl"),
                                 ("key", "vendor", "rel")),
                         records(os.path.join(lm, "cost_function_learned.jsonl"),
                                 ("key", "vendor", "rel")))

    def vrow(status, k, v):
        p = v.get("profile") or {}
        return (status, k, v.get("canonical_name"), p.get("business_type"),
                p.get("sells"), p.get("is_platform"), p.get("likely_ifrs"),
                v.get("relationship_id"), v.get("source"), v.get("ts"),
                json.dumps(v)[:400])
    vhdr = ["status", "ckey", "canonical name", "business type", "sells", "is_platform",
            "likely_ifrs", "relationship_id", "source", "learned at", "full record"]
    vrows = ([vrow("NEW", k, v) for k, v in sorted(v_new.items())] +
             [vrow("UPDATED", k, v) for k, v in sorted(v_upd.items())])

    by_type = collections.Counter((v.get("profile") or {}).get("business_type")
                                  for v in list(v_new.values()) + list(v_upd.values()))
    by_src = collections.Counter(v.get("source")
                                 for v in list(v_new.values()) + list(v_upd.values()))
    vsum = ([("vendors NEW", len(v_new)), ("vendors UPDATED", len(v_upd)),
             ("", ""), ("-- by business type --", "")] +
            sorted(by_type.items(), key=lambda kv: -kv[1]) +
            [("", ""), ("-- by source --", "")] +
            sorted(by_src.items(), key=lambda kv: -kv[1]))
    p1 = book(os.path.join(run_dir, "VENDOR_MESH_DISCOVERY.xlsx"),
              [("Summary", ["metric", "value"], vsum),
               ("Vendors", vhdr, vrows)])

    def crow(status, k, v):
        return (status, k, v.get("vendor"), v.get("essence"), v.get("function"),
                v.get("src") or v.get("source"), v.get("rel"), v.get("ts"),
                json.dumps(v)[:400])
    chdr = ["status", "key", "vendor", "essence", "function", "source", "rel",
            "learned at", "full record"]
    crows = ([crow("NEW", k, v) for k, v in sorted(c_new.items())] +
             [crow("UPDATED", k, v) for k, v in sorted(c_upd.items())])
    allc = list(c_new.values()) + list(c_upd.values())
    fn = collections.Counter(v.get("function") for v in allc)
    src = collections.Counter(v.get("src") or v.get("source") for v in allc)
    ess = collections.Counter(v.get("essence") for v in allc)
    # a function outside the declared vocabulary is a whitelist breach, not a category
    try:
        sys.path.insert(0, ROOT)
        from backend.pepper.mind import cost_classifier as cc
        vocab = set(cc.FUNCTIONS)
    except Exception:
        vocab = set()
    off = [(f, n) for f, n in fn.items() if vocab and f not in vocab]
    csum = ([("functions NEW", len(c_new)), ("functions UPDATED", len(c_upd)),
             ("", ""), ("-- by function --", "")] +
            sorted(fn.items(), key=lambda kv: -kv[1]) +
            [("", ""), ("-- by decision source --", "")] +
            sorted(src.items(), key=lambda kv: -kv[1]) +
            [("", ""), ("-- top essences --", "")] +
            ess.most_common(20) +
            [("", ""), ("OUTSIDE declared FUNCTIONS vocabulary", len(off))] +
            [("  " + str(f), n) for f, n in off])
    p2 = book(os.path.join(run_dir, "COST_CLASSIFIER_DISCOVERY.xlsx"),
              [("Summary", ["metric", "value"], csum),
               ("Functions", chdr, crows)])

    print("vendor mesh    : %d new + %d updated -> %s" % (len(v_new), len(v_upd), p1))
    print("cost classifier: %d new + %d updated -> %s" % (len(c_new), len(c_upd), p2))
    if off:
        print("WARNING: %d learned function(s) outside cc.FUNCTIONS: %s"
              % (len(off), [f for f, _ in off]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
