"""Which FACT broke each failing row?

For every wrong row it holds three of the clerk's four answers fixed and sweeps the
fourth through its whole vocabulary. If some value of that one field would have
produced the expected event, the field is a MINIMAL REPAIR — that is the thing the
prompt has to teach. If no single field repairs the row, two facts are wrong at
once and the row needs a rule, not a nudge.

    py analyse.py v3_rules_fewshot_f1.json
"""
import collections
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from runner import rf                                        # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
VOCAB = {"counterparty": rf.COUNTERPARTY, "nature": rf.NATURE,
         "settles_existing": rf.SETTLES, "whose_money": rf.WHOSE}
OPTS = json.load(open(os.path.join(HERE, "oracle.json"), encoding="utf-8"))
BY_REPLY = {}
for r in OPTS:
    BY_REPLY[r["reply"]] = r


def base_reply(reply):
    """Undo expand()'s surface forms so a factor>1 row still finds its oracle entry."""
    s = reply.strip()
    for pre in ("hi ", "i think "):
        if s.lower().startswith(pre):
            s = s[len(pre):]
    for suf in (" thanks", "."):
        if s.lower().endswith(suf):
            s = s[: -len(suf)]
    s = " ".join(s.split())
    if s in BY_REPLY:
        return s
    low = s.lower()
    return low if low in BY_REPLY else s


def repairs(facts, direction, opts, expected):
    out = []
    for field, vocab in VOCAB.items():
        good = []
        for v in vocab:
            f = dict(facts)
            f[field] = v
            ev, _ = rf.to_event(f, direction, options=opts)
            if (ev or "NOT_SURE") == expected:
                good.append(v)
        if good and facts.get(field) not in good:
            out.append("%s=%s -> needs %s" % (field, facts.get(field), "|".join(good)))
    return out


def main():
    path = sys.argv[1]
    if not os.path.isabs(path):
        path = os.path.join(HERE, "results", path)
    d = json.load(open(path, encoding="utf-8"))
    print(json.dumps(d["score"], indent=1))
    tally = collections.Counter()
    print("\n%-5s %-40s %-20s %-20s" % ("KIND", "REPLY", "EXPECTED", "GOT"))
    print("-" * 116)
    for row in d["detail"]:
        if row["got"] == row["expected"]:
            continue
        kind = "MISS" if row["got"] == "NOT_SURE" else "WRONG"
        br = base_reply(row["reply"])
        o = BY_REPLY.get(br, {})
        direction = o.get("direction", "outflow")
        opts = (["INTERNAL_TRANSFER", "OWNER_CONTRIBUTION", "REVENUE_PAYOUT",
                 "FEE_REVERSAL", "CASH_DEPOSIT", "NOT_SURE"] if direction == "inflow"
                else ["INTERNAL_TRANSFER", "SAVINGS_ROUNDUP", "SALARY_PAYMENT",
                      "LOAN_REPAYMENT", "CREDIT_CARD_PAYMENT", "PERSONAL",
                      "SUPPLIER_PAYMENT", "NOT_SURE"])
        rep = repairs(row["facts"], direction, opts, row["expected"])
        print("%-5s %-40s %-20s %-20s" % (kind, row["reply"][:40], row["expected"],
                                          row["got"]))
        print("      facts %s" % json.dumps(row["facts"]))
        print("      fix   %s" % ("; ".join(rep) if rep else
                                  "NO SINGLE FIELD REPAIRS IT (two facts wrong)"))
        for r in rep:
            tally[r.split("=")[0]] += 1
        if not rep:
            tally["multi"] += 1
    print("\nminimal-repair field counts:", dict(tally))


if __name__ == "__main__":
    main()
