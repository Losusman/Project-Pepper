"""IAS 2 — buying stock is not a cost.

THE ERROR THIS EXISTS TO FIX

Every purchase the classifier called `cost_of_sales` was posted straight to the P&L on the
day the money left the bank. So Close Router showed £658,477 of revenue against £5,575,281
of "goods and materials", and carried no inventory on the balance sheet at all. That
figure was never cost of sales. It was PURCHASES, which is a different number in every
period where the stock level moves.

WHAT IS ACTUALLY TRUE (founder, verbatim)

Buying inventory is a balance-sheet movement:

    Dr  Inventory              (asset)
        Cr  Cash / Payables    (asset / liability)

Nothing reaches profit or loss. One asset became another. The cost arises only when the
goods are CONSUMED OR SOLD, and the amount is DERIVED rather than observed:

        Opening inventory
    +   Purchases
    -   Closing inventory
    =   cost of materials sold      ->  Dr Cost of sales / Cr Inventory

That is IAS 2.34: the carrying amount is recognised as an expense in the period in which
the related revenue is recognised. Not when it was paid for.

THE ONE FACT AN ENGINE CANNOT DERIVE

Closing inventory is a COUNT. No bank feed, no invoice and no model can produce it — it is
observed by a person in a stockroom, and IAS 2.36(b) requires it disclosed. So the engine
does not estimate it, infer it, or carry last period's figure forward. It ASKS, and until
it is answered a period with inventory movement does not close.

This is the same discipline as the lease rate and for the same reason: a derived cost of
sales computed from a guessed closing figure would be wrong in the P&L, wrong in the
balance sheet, and wrong invisibly — the accounts would balance perfectly either way.

WHAT IS AND IS NOT INVENTORY HERE

Only a purchase whose vendor sells GOODS. A service consumed on receipt is never
inventory: cloud compute, an audit fee, a flight. The engine already distinguishes the two
by the enriched vendor profile (`GOODS` / `SERVICE` in the orchestrator), and this module
takes that answer rather than inventing a second opinion about the same vendor.

Prepaid SERVICE capacity — a GPU reservation bought in advance — is a prepayment, not
inventory. It has its own module and its own standard, and conflating the two would put a
service in a stock count.
"""
import os
from decimal import Decimal

from .. import serial as sz

ZERO = Decimal("0.00")


def _m(x):
    return Decimal(str(x or 0)).quantize(Decimal("0.01"))


class InventoryBook:
    """Purchases per period, the counts a person supplied, and what was expensed.

    Per period, keyed by the close date (month end):

        {"2024-07-31": {"purchases": "12345.67", "closing": "8000.00" | null,
                        "expensed": "9345.67" | null, "opening": "5000.00"}}

    `closing` is null until somebody counts. `expensed` is null until the close derives
    it. Both are recorded rather than recomputed on demand, because a stock count is
    EVIDENCE — it is what a person asserted on a date, and a later re-derivation that
    silently disagreed with it would be unauditable."""

    def __init__(self, path):
        self.path = path
        self.periods = {}
        if os.path.exists(path):
            try:
                import json
                with open(path, encoding="utf-8") as fh:
                    saved = json.load(fh)
                if isinstance(saved, dict):
                    self.periods = saved
            except (ValueError, OSError):
                self.periods = {}

    def _save(self):
        sz.write_json(self.path, self.periods, indent=1)

    def _slot(self, period):
        return self.periods.setdefault(
            period, {"purchases": "0.00", "closing": None, "expensed": None})

    # ---- movement ------------------------------------------------------
    def purchase(self, period, amount):
        """Record stock bought into a period. The LEDGER holds the asset; this holds the
        movement, because opening + purchases - closing needs the purchases figure for the
        period and a balance cannot answer that."""
        slot = self._slot(period)
        slot["purchases"] = str(_m(Decimal(slot["purchases"]) + _m(amount)))
        self._save()
        return _m(slot["purchases"])

    def count(self, period, closing):
        """A person counted the stock. IAS 2.36(b)."""
        slot = self._slot(period)
        slot["closing"] = str(_m(closing))
        self._save()
        return _m(slot["closing"])

    # ---- the IAS 2 arithmetic -----------------------------------------
    def opening(self, period):
        """Last closed period's closing figure. Zero for the first period — a business
        with no prior close has no opening stock, and inventing one would manufacture a
        cost of sales out of nothing."""
        earlier = sorted(p for p in self.periods if p < period)
        for p in reversed(earlier):
            closing = self.periods[p].get("closing")
            if closing is not None:
                return _m(closing)
        return ZERO

    def purchases(self, period):
        return _m(self._slot(period)["purchases"])

    def closing(self, period):
        c = self.periods.get(period, {}).get("closing")
        return None if c is None else _m(c)

    def cost_of_sales(self, period):
        """opening + purchases - closing, or None while the count is missing.

        None is the honest answer and the caller must treat it as a question. Returning
        `opening + purchases` instead — pretending closing is zero — would expense the
        entire stockroom every month and balance perfectly while doing it."""
        closing = self.closing(period)
        if closing is None:
            return None
        return _m(self.opening(period) + self.purchases(period) - closing)

    def needs_count(self, period):
        """Is a stock count outstanding for a period that actually moved?

        A period with no purchases and no opening stock needs no count — the SaaS case,
        and asking a software company to count its inventory every month is how a
        question queue gets ignored."""
        if self.periods.get(period, {}).get("closing") is not None:
            return False
        return (self.purchases(period) > 0) or (self.opening(period) > 0)

    def mark_expensed(self, period, amount):
        self._slot(period)["expensed"] = str(_m(amount))
        self._save()
        return _m(amount)
