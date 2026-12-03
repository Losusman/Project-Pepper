"""Per-variant report: event accuracy, abstention, AND fact-level accuracy per field.

WHY THE FIELD COLUMNS EXIST. The event score cannot see most of what the clerk does.
to_event() never reads whose_money on an outflow and never reads settles_existing at
all there, so the clerk can answer those two with confident nonsense and still score
full marks on the row. The baseline did exactly that: whose_money disagreed with the
careful-reader key on 45 of 56 rows while the headline read 58.3%. A field column is
how that stops being invisible.

Also reports the three outcomes that clean() would otherwise collapse into one
"unknown" — LEAKED accounting vocabulary, UNPARSEABLE output, and honest ABSTENTION —
because a leaking model and a cautious model score identically once clean() has
whitelisted the illegal value away.

Runs entirely off stored results/*.json. No model is called, so it is free and it can
be re-run over old files after any scoring change.

    py facts_table.py
"""
import glob
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from runner import bench, rf, leaks                            # noqa: E402
from reference import KEY                                      # noqa: E402
from analyse import base_reply                                 # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
ORDER = ["baseline", "v1_fewshot", "v2_rules", "v5_tight", "v8_merged",
         "v8d_merged_dirhint", "v9_replylast", "v11_nocomment", "v13_targeted",
         "v10_glossary", "v7_note"]


def analyse(d):
    """(per-field agreement, outcome tally). Recomputed from stored facts and raw, so
    old result files gain the new columns without being re-run."""
    per, out = {}, {"answered": 0, "abstained": 0, "leaked": 0, "unparseable": 0,
                    "truncated": 0, "transport_down": 0}
    for i, field in enumerate(rf.FACT_KEYS):
        ok = tot = 0
        for row in d["detail"]:
            want = KEY.get(base_reply(row["reply"]))
            if not want:
                continue
            tot += 1
            ok += (row["facts"].get(field) == want[i])
        per[field] = (ok, tot)
    for row in d["detail"]:
        raw = str(row.get("raw", ""))
        if row.get("outcome"):                    # written by a hardened run
            out[row["outcome"]] = out.get(row["outcome"], 0) + 1
            continue
        if raw.startswith("TRANSPORT_DOWN:"):
            out["transport_down"] += 1
        elif raw.startswith("EXC:"):
            out["truncated"] += 1
        elif leaks(raw):
            out["leaked"] += 1
        elif all(v == "unknown" for v in row["facts"].values()):
            out["abstained"] += 1
        else:
            out["answered"] += 1
    return per, out


def main():
    runs = []
    for p in sorted(glob.glob(os.path.join(HERE, "results", "*_f*.json"))):
        if os.path.basename(p).startswith("_"):   # _VOID_, _LEAK_, scratch logs
            continue
        d = json.load(open(p, encoding="utf-8"))
        if str(d["score"].get("variant", "")).startswith("REFERENCE"):
            continue
        runs.append((d["score"], d))
    runs.sort(key=lambda t: ORDER.index(t[0]["variant"])
              if t[0]["variant"] in ORDER else 99)

    print("| variant | accuracy | abstention | both floors | counterparty | whose_money "
          "| nature | settles | leakage |")
    print("|---|---|---|---|---|---|---|---|---|")
    for s, d in runs:
        per, out = analyse(d)
        acc, ab = s["pct"], s["abstain_pct"] or 0
        ok = acc >= bench.FLOOR and ab >= bench.ABSTAIN_FLOOR

        def cell(f):
            o, t = per[f]
            return "%.1f%% (%d/%d)" % (100.0 * o / t, o, t) if t else "-"
        print("| %s | %.1f%%%s | %.1f%%%s | %s | %s | %s | %s | %s | %s |"
              % (s["variant"], acc, "" if acc >= bench.FLOOR else " fail",
                 ab, "" if ab >= bench.ABSTAIN_FLOOR else " fail",
                 "**PASS**" if ok else "no", cell("counterparty"), cell("whose_money"),
                 cell("nature"), cell("settles_existing"),
                 "**%d**" % out["leaked"] if out["leaked"] else "0"))
    print("\nfloors: accuracy %.0f%% (commit_ok / 36 determinate), abstention %.0f%% "
          "(of 20 ambiguous)" % (bench.FLOOR, bench.ABSTAIN_FLOOR))
    print("field columns = agreement with reference.py's careful-reader key, all 56 rows")

    print("\n### outcomes — kept separate on purpose, because clean() collapses them\n")
    print("| variant | answered | abstained (honest) | LEAKED | unparseable | truncated "
          "| transport down |")
    print("|---|---|---|---|---|---|---|")
    for s, d in runs:
        _per, o = analyse(d)
        print("| %s | %d | %d | %d | %d | %d | %d |"
              % (s["variant"], o["answered"], o["abstained"], o["leaked"],
                 o["unparseable"], o["truncated"], o["transport_down"]))


if __name__ == "__main__":
    main()
