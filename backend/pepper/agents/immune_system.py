"""The Learning Immune System — the auditor's nose, learned from the entity's own books.

ML as a DETECTOR, never a decider: per-counterparty history (amounts, product essences,
recent purchases) accumulates on every posting, and each new purchase is reviewed against
it BEFORE being recorded into it. Findings FLAG to the review queue — they never block a
posting and never change an accounting treatment. Pure stdlib statistics: explainable,
zero dependencies, and it doubles as fraud/injection/error detection.

Checks (each with the minimum history to avoid noise):
  amount_anomaly   amount far outside the vendor's history (>= 3 samples; median x multiple
                   AND mean + 3 sigma) — "AWS is 9.9x its median"
  new_essence      a vendor that always sold one kind of thing sells something new
                   (>= 3 prior purchases) — "first time AWS sells recruiting"
  possible_duplicate  same vendor, same amount, within 3 days — the near-duplicate a
                   content-hash dedupe cannot see
"""
from .. import serial as sz
import json
import os
from datetime import date
from decimal import Decimal
from statistics import mean, median, pstdev

AMOUNT_MIN_N = 3
ESSENCE_MIN_N = 3
AMOUNT_MULTIPLE = 4          # at least 4x the median, and
SIGMA = 3                    # beyond mean + 3 sigma
DUP_WINDOW_DAYS = 3
KEEP_LAST = 60


def _d(s):
    return date.fromisoformat(str(s)[:10])


class ImmuneSystem:
    def __init__(self, path=None):
        self.path = path
        self.state = {}
        if path and os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                self.state = json.load(fh)

    def review(self, counterparty, amount, essence, when):
        """Findings for this purchase against the vendor's history (call BEFORE update)."""
        h = self.state.get(counterparty)
        findings = []
        amount = float(amount)
        if h:
            amounts = [a for _, a in h["recent"]]
            if len(amounts) >= AMOUNT_MIN_N:
                med, mu, sd = median(amounts), mean(amounts), pstdev(amounts)
                if amount >= AMOUNT_MULTIPLE * med and amount > mu + SIGMA * sd:
                    findings.append(("amount_anomaly",
                                     "%.0fx this vendor's median (%.2f vs median %.2f, n=%d)"
                                     % (amount / med if med else 0, amount, med, len(amounts))))
            if sum(h["essences"].values()) >= ESSENCE_MIN_N and essence not in h["essences"]:
                findings.append(("new_essence",
                                 "first time this vendor sells '%s' (history: %s)"
                                 % (essence, ", ".join(sorted(h["essences"])))))
            for d0, a0 in h["recent"]:
                if abs(a0 - amount) < 0.005 and abs((_d(when) - _d(d0)).days) <= DUP_WINDOW_DAYS:
                    findings.append(("possible_duplicate",
                                     "same amount %.2f also on %s (within %d days)"
                                     % (amount, d0, DUP_WINDOW_DAYS)))
                    break
        return findings

    def record(self, counterparty, amount, essence, when):
        h = self.state.setdefault(counterparty, {"essences": {}, "recent": []})
        h["essences"][essence] = h["essences"].get(essence, 0) + 1
        h["recent"] = (h["recent"] + [[str(when)[:10], float(amount)]])[-KEEP_LAST:]
        self._save()

    def _save(self):
        if self.path:
            sz.write_json(self.path, self.state, indent=1)
