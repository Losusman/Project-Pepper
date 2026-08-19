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

    def add_on(self, source, on_date, amount, dr, cr, memo=""):
        """Register ONE future leg on a specific date (idempotent by source) — e.g. a
        deferred-revenue release when a money-back-guarantee window closes."""
        if self.has_source(source):
            return 0
        self.legs.append({"source": source, "date": on_date[:10], "dr": dr, "cr": cr,
                          "amount": str(_money(amount)), "memo": memo, "posted": False})
        self._save()
        return 1

    def cancel(self, source, reason=""):
        """Stop FUTURE legs for a source. Returns how many were cancelled.

        Legs already POSTED are never touched — they happened, and the ledger is
        append-only. Only the unposted future is withdrawn.

        Without this a disposed asset depreciates forever: the schedule is registered once
        at acquisition and has no idea the asset has left. Every month afterwards charges
        depreciation on something the entity no longer owns, and the charge looks perfectly
        ordinary."""
        n = 0
        for leg in self.legs:
            if leg["source"] == source or leg["source"].startswith(source + ":"):
                if not leg.get("posted"):
                    leg["cancelled"] = True
                    leg["cancel_reason"] = reason
                    n += 1
        if n:
            self._save()
        return n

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
    def add_amortising(self, source, terms, dr_interest="Interest expense",
                       cr_bank="Bank", liability="Loan", memo=""):
        """Schedule a REDUCING-BALANCE arrangement, not a straight line.

        `add_monthly` spreads a total evenly, which is right for a prepayment and wrong
        for borrowing: early payments are mostly interest and later ones mostly capital.
        Booking a loan straight-line overstates early profit and understates the
        liability, and the error reverses over the term so no year is stated correctly.

        Each period registers TWO legs — interest (P&L) and capital (balance sheet) —
        because they are different accounts, not two halves of one number. The same
        arithmetic serves IFRS 16.36(b) lease unwinding; only the captions differ, which
        is why leases become a caption change rather than a new engine.

        Idempotent by source, like its siblings: re-ingesting a feed re-registers nothing.
        """
        if self.has_source(source) or terms.months <= 0:
            return 0
        y, m = int(str(terms.start_date)[:4]), int(str(terms.start_date)[5:7])
        n = 0
        for period, opening, interest, principal, payment, closing in terms.schedule():
            mm = m + period - 1
            when = "%04d-%02d-28" % (y + mm // 12, (mm % 12) + 1)
            if interest:
                self.legs.append({"source": source, "date": when, "dr": dr_interest,
                                  "cr": cr_bank, "amount": str(interest),
                                  "memo": memo or "interest period %d" % period,
                                  "posted": False})
                n += 1
            if principal:
                self.legs.append({"source": source, "date": when, "dr": liability,
                                  "cr": cr_bank, "amount": str(principal),
                                  "memo": memo or "capital period %d" % period,
                                  "posted": False})
                n += 1
        self._save()
        return n

    def tick(self, ledger, as_of):
        """Post every unposted leg with date <= as_of. Idempotent. Returns posted legs."""
        as_of = str(as_of)[:10]
        posted = []
        for leg in self.legs:
            if leg.get("cancelled"):
                continue          # withdrawn — the asset it belonged to has gone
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
