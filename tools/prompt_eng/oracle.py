"""What facts does each corpus row NEED? Brute-forces every fact combination through
the real to_event() so prompt design aims at the actual target rather than a guess.

Read-only: imports Project Pepper by path, writes nothing there.
"""
import itertools
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from runner import rf, bench                                # noqa: E402


def combos():
    return itertools.product(rf.COUNTERPARTY, rf.NATURE, rf.SETTLES, rf.WHOSE)


def solve(opts, exp):
    direction = "inflow" if "OWNER_CONTRIBUTION" in opts else "outflow"
    hits, all_events = [], {}
    for cp, na, se, wm in combos():
        f = {"counterparty": cp, "nature": na, "settles_existing": se,
             "whose_money": wm}
        ev, _ = rf.to_event(f, direction, options=opts)
        ev = ev or "NOT_SURE"
        all_events.setdefault(ev, 0)
        all_events[ev] += 1
        if ev == exp:
            hits.append((cp, na, se, wm))
    return direction, hits, all_events


def summarise(hits):
    """Collapse the winning combos into 'which fields matter'."""
    if not hits:
        return "IMPOSSIBLE"
    keys = ("counterparty", "nature", "settles_existing", "whose_money")
    parts = []
    for i, k in enumerate(keys):
        vals = sorted({h[i] for h in hits})
        if len(vals) == len(([rf.COUNTERPARTY, rf.NATURE, rf.SETTLES, rf.WHOSE][i])):
            continue                      # free
        parts.append("%s in {%s}" % (k, ",".join(vals)))
    return "; ".join(parts) or "anything"


def main():
    out = []
    for opts, reply, exp in bench.CASES:
        direction, hits, _ = solve(opts, exp)
        # the minimal-risk recipe: what a sensible reader would say
        out.append({"reply": reply, "expected": exp, "direction": direction,
                    "n_ok": len(hits), "rule": summarise(hits),
                    "examples": hits[:4]})
        print("%-7s %-46s -> %-20s %3d/297  %s"
              % (direction, reply[:46], exp, len(hits), summarise(hits)))
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "oracle.json"), "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=1)


if __name__ == "__main__":
    main()
