"""Which LAYER failed — the clerk, or the resolver?

    py tools/layer_attribution.py <run_f1.json> <reference_f1.json>

WHY

Today a Python precedence bug in to_event() produced OWNER_CONTRIBUTION where
INTERNAL_TRANSFER was right, and the obvious reading of that failure — "the model got it
wrong" — was wrong. The model had extracted the correct facts. A deterministic table then
mishandled them. An outside reader looking at the same output concluded the LLM was doing
the accounting, and prescribed a stricter prompt, which would have been days spent
tightening a prompt to compensate for a bug in a dictionary.

So every failure gets an owner before anyone touches a prompt:

    clerk facts == oracle facts, event wrong   ->  RESOLVER. Do not touch the prompt.
    clerk facts != oracle facts                ->  CLERK. A legitimate prompt problem.

The oracle facts are hand-written answers to the module's own test — "could a careful
person who knows NO accounting answer this from the words alone?" — so "the clerk differs
from the oracle" means the clerk misread a sentence a careful person would have read
correctly. That is the only thing a prompt can fix, and it is therefore the only thing
worth measuring the prompt against.

Fact-level accuracy is reported per field for the same reason: an event-level score
cannot tell you WHICH question the clerk is answering badly, and the answer turned out to
be one field carrying almost all the damage.
"""
import collections
import json
import sys

FIELDS = ("counterparty", "nature", "settles_existing", "whose_money")


def load(path):
    d = json.load(open(path, encoding="utf-8"))
    return {r["reply"]: r for r in d["detail"]}, d.get("score", {})


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    run, s = load(sys.argv[1])
    ref, _ = load(sys.argv[2])

    owner = collections.Counter()
    field_wrong = collections.Counter()
    rows = []
    for reply, r in run.items():
        o = ref.get(reply)
        if not o:
            continue
        got, exp = (r.get("got") or "NOT_SURE"), r["expected"]
        differs = [f for f in FIELDS if r["facts"].get(f) != o["facts"].get(f)]
        for f in differs:
            field_wrong[f] += 1
        if got == exp:
            owner["correct"] += 1
            continue
        # the oracle's own event for these facts tells us whether the table could have
        # got it right at all
        ref_ok = (o.get("got") or "NOT_SURE") == exp
        if not differs and not ref_ok:
            who = "RESOLVER"
        elif not differs:
            who = "RESOLVER"          # same facts as oracle, yet a different event
        elif not ref_ok:
            who = "BOTH"
        else:
            who = "CLERK"
        owner[who] += 1
        rows.append((who, reply, got, exp, differs))

    n = sum(owner.values())
    print("=" * 92)
    print("LAYER ATTRIBUTION  %s" % sys.argv[1].split("\\")[-1].split("/")[-1])
    print("=" * 92)
    print("rows %d | scored accuracy %s%% | abstention %s%%"
          % (n, s.get("pct"), s.get("abstain_pct")))
    print()
    for k in ("correct", "CLERK", "RESOLVER", "BOTH"):
        if owner[k]:
            print("  %-9s %3d  (%.1f%%)" % (k, owner[k], 100.0 * owner[k] / n))
    print()
    print("FACT-LEVEL disagreement with the oracle, per field:")
    for f in FIELDS:
        print("  %-18s %3d / %d rows wrong" % (f, field_wrong[f], n))
    print()
    print("Failures the PROMPT can fix (CLERK only):")
    for who, reply, got, exp, differs in rows:
        if who == "CLERK":
            print("  %-44s %-18s exp %-18s misread: %s"
                  % (reply[:42], got, exp, ",".join(differs)))
    other = [r for r in rows if r[0] != "CLERK"]
    if other:
        print()
        print("Failures the prompt CANNOT fix — do not engineer around these:")
        for who, reply, got, exp, _d in other:
            print("  %-9s %-44s %-18s exp %s" % (who, reply[:42], got, exp))
    return 0


if __name__ == "__main__":
    sys.exit(main())
