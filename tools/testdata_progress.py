"""Entity-by-entity progress timeline for a running part. Read-only; never touches the run.

    py tools/testdata_progress.py            # one snapshot
    py tools/testdata_progress.py --watch    # append a line every 2 min to _progress.csv

Reports what has FINISHED, not what has started, because a started entity that never
finishes is the failure mode this run has already hit three times. Rate is computed from
entity 2 onward: entity 1 runs on a cold vendor mesh and is not representative of the
remaining 35.
"""
import argparse
import csv
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTDIR = os.path.join(ROOT, "output", "testdata")
TOTAL_ROWS, TOTAL_ENTS = 25000, 36


def newest():
    runs = sorted(d for d in os.listdir(OUTDIR)
                  if d.startswith("part_") and os.path.isdir(os.path.join(OUTDIR, d)))
    return os.path.join(OUTDIR, runs[-1]) if runs else None


def snapshot(run_dir):
    p = os.path.join(run_dir, "run.json")
    if not os.path.exists(p):
        return None
    try:
        d = json.load(open(p, encoding="utf-8"))
    except Exception:
        return None                      # mid-write; try again next tick
    pe = d.get("per_entity", [])
    done = [x for x in pe if x.get("secs")]
    errs = [x for x in pe if x.get("error")]
    rows = sum(x["rows"] for x in done)
    secs = sum(x["secs"] for x in done)
    warm = done[1:]
    wrows = sum(x["rows"] for x in warm)
    wsecs = sum(x["secs"] for x in warm)
    rate = (wsecs / wrows) if wrows else (secs / rows if rows else 0)
    # SUB-ENTITY PROGRESS. run.json only updates when an entity FINISHES, so a 25-minute
    # entity is indistinguishable from a dead process — the row count sat at 1,251 for
    # seventeen minutes and looked exactly like a hang. The engine's journal grows per
    # posted row, so its line count is the live signal between checkpoints.
    live = 0
    j = os.path.join(run_dir, "_root", "books", "journal.jsonl")
    if os.path.exists(j):
        try:
            with open(j, encoding="utf-8", errors="replace") as fh:
                live = sum(1 for ln in fh if ln.strip())
        except Exception:
            live = 0
    in_flight = max(0, live - rows)
    return {"entities_done": len(done), "entities_seen": len(pe), "errors": len(errs),
            "journal_lines": live, "rows_in_flight": in_flight,
            "rows": rows, "secs": round(secs, 1),
            "rate_s_per_row": round(rate, 3),
            "eta_min": round(rate * (TOTAL_ROWS - rows) / 60.0, 1) if rate else None,
            "last": done[-1].get("name") if done else None}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--watch", action="store_true")
    ap.add_argument("--every", type=int, default=120)
    args = ap.parse_args()
    run_dir = newest()
    out = os.path.join(OUTDIR, "_progress.csv")
    first = not os.path.exists(out)
    while True:
        s = snapshot(run_dir)
        if s:
            line = ("%s  %2d/%d entities | %5d/%d rows (%.1f%%) | +%d in flight | "
                    "%.2fs/row | ETA %s min | errors %d | last: %s"
                    % (time.strftime("%H:%M:%S"), s["entities_done"], TOTAL_ENTS,
                       s["rows"], TOTAL_ROWS, 100.0 * s["rows"] / TOTAL_ROWS,
                       s["rows_in_flight"], s["rate_s_per_row"], s["eta_min"],
                       s["errors"], str(s["last"])[:30]))
            print(line, flush=True)
            with open(out, "a", encoding="utf-8", newline="") as fh:
                w = csv.writer(fh)
                if first:
                    w.writerow(["at", "entities_done", "entities_seen", "rows",
                                "rows_in_flight", "journal_lines",
                                "secs", "rate_s_per_row", "eta_min", "errors", "last"])
                    first = False
                w.writerow([time.strftime("%Y-%m-%d %H:%M:%S"), s["entities_done"],
                            s["entities_seen"], s["rows"], s["rows_in_flight"],
                            s["journal_lines"], s["secs"],
                            s["rate_s_per_row"], s["eta_min"], s["errors"], s["last"]])
            if s["entities_done"] >= TOTAL_ENTS:
                print("PART COMPLETE", flush=True)
                return 0
        else:
            print("%s  entity 1 still in flight" % time.strftime("%H:%M:%S"), flush=True)
        if not args.watch:
            return 0
        time.sleep(args.every)


if __name__ == "__main__":
    sys.exit(main())
