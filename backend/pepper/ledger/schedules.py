"""The Temporal Register — one mechanism for everything that happens ACROSS time.

Every time-spanning consequence of a decision registers dated, idempotent legs here:
prepayment releases, monthly depreciation, (later) IAS 40 rental accruals, IFRS 16
interest unwind, deferred revenue. `tick(as_of)` posts every leg due on or before
`as_of` that is not yet posted — run it daily, monthly, or twice by accident: the books
never double-post. This is what makes the balance sheet correct for TODAY, not just for
the month-end run, and it is the rail IAS 40 rental income lands on.

Straight-line legs use the no-penny-leak rule: the FINAL leg absorbs the rounding
remainder so the legs sum exactly to the total.
"""
import json
import os
from decimal import Decimal, ROUND_HALF_UP

ZERO = Decimal("0.00")


def _money(x):
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class TemporalRegister:
    def __init__(self, path=None):
        self.path = path
        self.legs = []
        if path and os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                self.legs = json.load(fh)

    # ---- registration (idempotent per source id) ----
    def has_source(self, source):
        return any(l["source"] == source for l in self.legs)

    def add_monthly(self, source, start_date, months, total, dr, cr, memo=""):
        """Register `months` straight-line legs from start_date's month. Re-registering
        the same source is a no-op (idempotent), so re-ingesting a feed is safe."""
        if self.has_source(source) or months <= 0:
            return 0
        total = _money(total)
        per = _money(total / months)
        y, m = int(start_date[:4]), int(start_date[5:7])
        running = ZERO
        for i in range(months):
            amt = per if i < months - 1 else _money(total - running)
            running += amt
            self.legs.append({"source": source, "date": "%04d-%02d-28" % (y, m),
                              "dr": dr, "cr": cr, "amount": str(amt),
                              "memo": memo, "posted": False})
            m += 1
            if m > 12:
                m, y = 1, y + 1
        self._save()
        return months

    # ---- the heartbeat ----
    def tick(self, ledger, as_of):
        """Post every unposted leg with date <= as_of. Idempotent. Returns posted legs."""
        as_of = str(as_of)[:10]
        posted = []
        for leg in self.legs:
            if not leg["posted"] and leg["date"] <= as_of:
                amt = _money(leg["amount"])
                ledger.post(leg["date"], "[tick:%s] %s" % (leg["source"], leg["memo"][:40]),
                            (leg["dr"], amt, "dr"), (leg["cr"], amt, "cr"))
                leg["posted"] = True
                posted.append(leg)
        if posted:
            self._save()
        return posted

    # ---- introspection / invariants ----
    def outstanding(self, cr=None):
        """Sum of unposted legs (optionally only those crediting a given account) —
        e.g. outstanding(cr='Prepayments') must equal the Prepayments GL balance."""
        return sum((_money(l["amount"]) for l in self.legs
                    if not l["posted"] and (cr is None or l["cr"] == cr)), ZERO)

    def due(self, as_of):
        as_of = str(as_of)[:10]
        return [l for l in self.legs if not l["posted"] and l["date"] <= as_of]

    def _save(self):
        if self.path:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(self.path, "w", encoding="utf-8") as fh:
                json.dump(self.legs, fh, indent=1)
