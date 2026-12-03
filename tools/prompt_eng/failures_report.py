"""Generate failures.md for a variant: every wrong row, facts given vs words-supported.

"Words-supported" is the hand-written careful-reader key in reference.py — the facts a
person who knows no accounting would give from the words alone. Putting the two side by
side separates the two failure kinds that matter:

  the clerk misread the words        -> reference facts differ from the clerk's
  the clerk read them fine           -> facts agree, and the row is a vocabulary gap

    py failures_report.py v8_merged_f1.json > failures.md
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from runner import rf, bench, leaks                           # noqa: E402
from reference import KEY                                     # noqa: E402
from analyse import base_reply, repairs                       # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
CONCEDED = {
    "money i lent the company coming back in":
        "CONCEDED. Reachable only via counterparty=own_account. A plain reader calls "
        "the owner the lender, or calls the money own_funds; both are honest and both "
        "miss. Coordinator is adding a settles_existing guard after delivery.",
    "bank interest":
        "CONCEDED. Its four facts are identical to the two rows where FEE_REVERSAL is "
        "correct. Same facts, different correct answers — the vocabulary does not carry "
        "the distinction, so no prompt can separate them. Needs a fifth fact.",
}


def fmt(f):
    return "/".join(str(f.get(k, "?")) for k in rf.FACT_KEYS)


def main():
    path = sys.argv[1]
    if not os.path.isabs(path):
        path = os.path.join(HERE, "results", path)
    d = json.load(open(path, encoding="utf-8"))
    s = d["score"]
    opts_by = {r: o for o, r, _e in bench.CASES}

    print("# failures — `%s`\n" % s["variant"])
    print("Measured on qwen2.5:7b, %d rows, accuracy **%.1f%%** (%d/%d determinate "
          "commits), abstention **%.1f%%** (%d ambiguous rows), missed %d, wrong "
          "commit %d.\n" % (s["n"], s["pct"], s["commit_ok"], s["n_determinate"],
                            s["abstain_pct"] or 0, s["n_ambiguous"], s["missed"],
                            s["wrong_commit"]))
    print("`facts` are `counterparty/nature/settles_existing/whose_money`.\n")
    print("| kind | reply | expected | got | facts the clerk gave | facts the words "
          "support | why it missed |")
    print("|---|---|---|---|---|---|---|")
    seen, conceded_hit = set(), []
    for row in d["detail"]:
        if row["got"] == row["expected"]:
            continue
        br = base_reply(row["reply"])
        if br in seen:
            continue
        seen.add(br)
        kind = "miss" if row["got"] == "NOT_SURE" else "**WRONG COMMIT**"
        ref = KEY.get(br)
        ref_s = "/".join(ref) if ref else "?"
        opts = opts_by.get(br, [])
        direction = "inflow" if "OWNER_CONTRIBUTION" in opts else "outflow"
        rep = repairs(row["facts"], direction, opts, row["expected"])
        note = CONCEDED.get(br) or ("; ".join(rep) if rep else
                                    "no single field repairs it — two facts wrong")
        if br in CONCEDED:
            conceded_hit.append(br)
        print("| %s | `%s` | %s | %s | `%s` | `%s` | %s |"
              % (kind, br, row["expected"], row["got"], fmt(row["facts"]), ref_s,
                 note))
    print("\n%d distinct rows wrong. %d of them are the conceded structural rows."
          % (len(seen), len(conceded_hit)))

    # FIELD-LEVEL AGREEMENT, WHICH THE ROW TABLE ABOVE CANNOT SHOW.
    # A row is right or wrong as a whole, but to_event() ignores whose_money on every
    # outflow and settles_existing everywhere on an outflow — so the clerk can be wrong
    # about them all day and still pass the row. These four numbers are the only place
    # that shows up.
    print("\n## fact-level agreement with the careful-reader key (all %d rows)\n"
          % len(d["detail"]))
    print("| field | agrees | read by to_event() |")
    print("|---|---|---|")
    reads = {"counterparty": "always — it decides almost everything",
             "nature": "outflow only (supplier needs business; personal fires PERSONAL)",
             "settles_existing": "inflow only, and only to block FEE_REVERSAL",
             "whose_money": "inflow only — never read on an outflow"}
    for i, field in enumerate(rf.FACT_KEYS):
        ok = tot = 0
        for row in d["detail"]:
            want = KEY.get(base_reply(row["reply"]))
            if not want:
                continue
            tot += 1
            ok += (row["facts"].get(field) == want[i])
        print("| %s | %.1f%% (%d/%d) | %s |"
              % (field, 100.0 * ok / tot if tot else 0, ok, tot, reads[field]))

    lk = sum(1 for row in d["detail"] if leaks(str(row.get("raw", ""))))
    print("\nAccounting leakage: **%d** rows. The clerk records four plain facts and "
          "never names an event;\nthis is a hard gate in runner.py, not a metric — a "
          "leaking run writes no score at all.\nIt needs its own counter because "
          "`clean()` whitelists an illegal value to \"unknown\",\nwhich would make a "
          "leaking model look like a cautious one." % lk)


if __name__ == "__main__":
    main()
