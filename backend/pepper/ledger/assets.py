"""THE FIXED ASSET REGISTER — what the entity owns, item by item.

WHY A SINGLE "PPE" BALANCE IS NOT ENOUGH

Before this, every capitalised item landed in one GL line and depreciation was scheduled
against the BANK ROW that bought it. That works right up to the moment anything happens to
an asset, and then four things are impossible at once:

  * a disposal cannot be posted, because IAS 16.71 needs THAT asset's cost and
    accumulated depreciation to compute the gain or loss
  * a disposed asset keeps depreciating, because the schedule is keyed to a bank row and
    nothing knows the asset is gone
  * the IAS 16.73 note cannot be produced — it wants gross carrying amount and
    accumulated depreciation PER CLASS, reconciled for additions, disposals and charge
  * nobody can tell whether the depreciation charge relates to assets that still exist

THE CONTROL IS A ROLL-UP, NEVER A PLUG

`PPE` in the general ledger must equal the sum of the register's costs, and
`Accumulated depreciation` must equal the sum of the register's charges. Those are
asserted at close, exactly as the counterparty subledger is. A control account that is
adjusted to agree is not a control account — it is a place where errors go to be hidden.

THE DISPOSAL ENTRY

    Dr  Accumulated depreciation      everything charged on this asset to date
    Dr  Bank                          the proceeds
        Cr  PPE                       the original cost
        Cr  Gain on disposal          the balance, when proceeds beat carrying value

and a loss simply lands on the other side. The balancing figure is the gain or loss
BECAUSE the first three numbers are all facts: what it cost, what has been charged, and
what somebody paid. Nothing here is estimated.

GAINS ARE NOT REVENUE — IAS 16.68

The proceeds of selling a van are not turnover, however much the bank row looks like a
customer receipt. 16.68 says gains "shall not be classified as revenue", so the credit is
OTHER INCOME. Booking it as revenue overstates the top line, flatters every margin
computed from it, and makes a business look like it grew when it actually sold a van.
"""
from decimal import Decimal, ROUND_HALF_UP

ZERO = Decimal("0.00")
HELD, DISPOSED = "held", "disposed"

# IAS 16.73 disclosure classes. An asset belongs to exactly one, and the note is
# presented class by class.
CLASSES = ("land_and_buildings", "plant_and_equipment", "fixtures_and_fittings",
           "motor_vehicles", "office_equipment", "under_construction")


def _m(x):
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class Asset:
    __slots__ = ("asset_id", "description", "asset_class", "cost", "acquired",
                 "life_months", "accumulated_depreciation", "impairment", "status",
                 "disposed_on", "proceeds", "bank_id", "basis")

    def __init__(self, asset_id, description="", asset_class="plant_and_equipment",
                 cost="0", acquired="", life_months=36, accumulated_depreciation="0",
                 impairment="0", status=HELD, disposed_on="", proceeds="0",
                 bank_id="", basis=""):
        if asset_class not in CLASSES:
            raise ValueError("unknown asset class %r (known: %s)"
                             % (asset_class, ", ".join(CLASSES)))
        self.asset_id, self.description = asset_id, description
        self.asset_class, self.cost = asset_class, _m(cost)
        self.acquired, self.life_months = acquired, int(life_months or 0)
        self.accumulated_depreciation = _m(accumulated_depreciation)
        self.impairment = _m(impairment)
        self.status, self.disposed_on = status, disposed_on
        self.proceeds, self.bank_id, self.basis = _m(proceeds), bank_id, basis

    @property
    def carrying_value(self):
        """IAS 16.6 — cost less accumulated depreciation AND accumulated impairment.

        Forgetting impairment here overstates the carrying amount, which then overstates
        the loss on disposal by the same amount and hides the impairment that already
        happened."""
        return _m(self.cost - self.accumulated_depreciation - self.impairment)

    @property
    def monthly_charge(self):
        return _m(self.cost / self.life_months) if self.life_months else ZERO

    def to_dict(self):
        d = {k: getattr(self, k) for k in self.__slots__}
        for k in ("cost", "accumulated_depreciation", "impairment", "proceeds"):
            d[k] = str(d[k])
        return d


class AssetRegister:
    """Every asset the entity holds or has disposed of. Disposed assets are KEPT — the
    IAS 16.73 reconciliation has to show what left during the period, and an asset deleted
    on disposal takes its own history with it."""

    def __init__(self, path=None):
        self.path = path
        self.assets = {}
        if path:
            import json, os
            if os.path.exists(path):
                with open(path, encoding="utf-8") as fh:
                    for rec in json.load(fh):
                        a = Asset(**rec)
                        self.assets[a.asset_id] = a

    def add(self, asset, save=True):
        self.assets[asset.asset_id] = asset
        if save:
            self._save()
        return asset

    def get(self, asset_id):
        return self.assets.get(asset_id)

    def held(self):
        return [a for a in self.assets.values() if a.status == HELD]

    def charge(self, asset_id, amount, save=True):
        """Record depreciation against ONE asset. Refuses to depreciate past cost, and
        refuses a disposed asset outright — a charge on something already sold is the
        symptom that the schedule was never stopped."""
        a = self.assets.get(asset_id)
        if a is None or a.status == DISPOSED:
            return ZERO
        room = a.cost - a.accumulated_depreciation - a.impairment
        booked = min(_m(amount), room) if room > 0 else ZERO
        a.accumulated_depreciation = _m(a.accumulated_depreciation + booked)
        if save:
            self._save()
        return booked

    def dispose(self, asset_id, proceeds, when, save=True):
        """Mark an asset sold and return (carrying_value, gain_or_loss).

        A positive result is a GAIN. The register does not post — the caller does, so
        every entry stays attributed and hash-chained."""
        a = self.assets[asset_id]
        if a.status == DISPOSED:
            raise ValueError("%s was already disposed on %s" % (asset_id, a.disposed_on))
        cv = a.carrying_value
        gain = _m(Decimal(str(proceeds)) - cv)
        a.status, a.disposed_on, a.proceeds = DISPOSED, str(when)[:10], _m(proceeds)
        if save:
            self._save()
        return (cv, gain)

    # ---- the control accounts, as roll-ups ----
    def total_cost(self, held_only=True):
        return _m(sum((a.cost for a in self.assets.values()
                       if a.status == HELD or not held_only), ZERO))

    def total_depreciation(self, held_only=True):
        return _m(sum((a.accumulated_depreciation for a in self.assets.values()
                       if a.status == HELD or not held_only), ZERO))

    def note(self, since="", until=""):
        """IAS 16.73(d)/(e) — the movement note, per class.

        {class: {opening_cost, additions, disposals_cost, closing_cost,
                 depreciation, disposals_depreciation, closing_depreciation, nbv}}"""
        out = {}
        for a in self.assets.values():
            row = out.setdefault(a.asset_class, {
                "additions": ZERO, "disposals_cost": ZERO, "closing_cost": ZERO,
                "depreciation": ZERO, "closing_depreciation": ZERO, "nbv": ZERO})
            in_window = (not since or a.acquired >= since) and (not until or a.acquired <= until)
            if in_window:
                row["additions"] = _m(row["additions"] + a.cost)
            if a.status == DISPOSED:
                row["disposals_cost"] = _m(row["disposals_cost"] + a.cost)
            else:
                row["closing_cost"] = _m(row["closing_cost"] + a.cost)
                row["closing_depreciation"] = _m(row["closing_depreciation"]
                                                 + a.accumulated_depreciation)
                row["nbv"] = _m(row["nbv"] + a.carrying_value)
            row["depreciation"] = _m(row["depreciation"] + a.accumulated_depreciation)
        return out

    def _save(self):
        if not self.path:
            return
        import json
        with open(self.path, "w", encoding="utf-8") as fh:
            json.dump([a.to_dict() for a in self.assets.values()], fh, indent=1)


def disposal_legs(asset, proceeds, bank="Bank", ppe="PPE",
                  accum="Accumulated depreciation",
                  gain="Other income — gain on disposal",
                  loss="Other expense — loss on disposal"):
    """The founder's entry, with the balancing figure computed rather than assumed.

        Dr  Accumulated depreciation   everything charged on this asset
        Dr  Bank                       proceeds
            Cr  PPE                    original cost
            Cr  Other income           the balance, if it is a gain

    THE GAIN GOES TO OTHER INCOME, NOT REVENUE (IAS 16.68). Selling a van is not turnover,
    however much the bank row resembles a customer receipt — booked as revenue it inflates
    the top line and every margin derived from it.

    A zero-proceeds scrapping still posts: the asset leaves and its remaining carrying
    value becomes the loss (IAS 16.67 — derecognised on disposal OR when no future
    economic benefits are expected)."""
    proceeds = _m(proceeds)
    cv = asset.carrying_value
    result = _m(proceeds - cv)
    legs = []
    if asset.accumulated_depreciation + asset.impairment > 0:
        legs.append((accum, _m(asset.accumulated_depreciation + asset.impairment), "dr"))
    if proceeds > 0:
        legs.append((bank, proceeds, "dr"))
    legs.append((ppe, asset.cost, "cr"))
    if result > 0:
        legs.append((gain, result, "cr"))
    elif result < 0:
        legs.append((loss, -result, "dr"))
    return legs, cv, result


# ---------------------------------------------------------------------------
# HEARING A DISPOSAL IN A BANK FEED
# ---------------------------------------------------------------------------
#
# A bank feed never says "sale of asset". It says:
#
#     FASTER PAYMENT FROM MR ADMIN                          1,500.00
#     BCA AUTOMOTIVE REMARKETING                            8,750.00
#     JOHN PYE & SONS LIQUIDATION SALE                     12,400.00
#
# The first is an unknown individual and belongs in suspense, where a human can say what
# it was. The others are not unknown at all — an auctioneer, a remarketer or an insolvency
# house paying money IN is one of the strongest disposal signals a feed produces, because
# almost nobody receives money from an auction house for any other reason.
#
# WHY THIS MATTERS MORE THAN IT LOOKS. An unrecognised disposal receipt does not sit
# quietly: it is an unexplained inflow, and unexplained inflows drift toward revenue. That
# turns a sold van into turnover (IAS 16.68 forbids exactly this), leaves the asset on the
# balance sheet, and keeps depreciating it. Three errors, one silence.

DISPOSAL_CHANNELS = (
    ("auction", ("auction", "auctioneer", "bca ", "british car auctions", "john pye",
                 "wilsons auction", "ritchie bros", "euro auctions", "bonhams",
                 "aston barclay", "manheim", "copart")),
    ("remarketing", ("remarketing", "asset disposal", "asset sale", "ex-fleet",
                     "de-fleet", "fleet disposal")),
    ("insolvency", ("liquidation", "liquidator", "receivership", "receivers",
                    "administrators", "insolvency", "winding up")),
    ("vehicle_buyer", ("webuyanycar", "we buy any car", "motorway.co", "cinch",
                       "cazoo", "arnold clark", "carwow", "motorpoint")),
    ("scrap", ("scrap", "salvage", "metal recycling", "weighbridge", "end of life")),
    ("trade_in", ("part exchange", "part-exchange", "trade in", "trade-in")),
)


def disposal_channel(description):
    """(channel, matched) when a counterparty is a place assets are SOLD, else (None, "").

    This is evidence that a disposal happened — never evidence of WHICH asset. The amount
    cannot identify one either: 8,750 could be any of a dozen things on the register, and
    picking the closest carrying value would be inventing a fact to avoid asking a
    question."""
    text = str(description or "").lower()
    for channel, needles in DISPOSAL_CHANNELS:
        for n in needles:
            if n in text:
                return (channel, n.strip())
    return (None, "")


# Which asset classes a channel plausibly sells — used to ORDER the candidates put to the
# owner, never to choose among them.
CHANNEL_CLASSES = {
    "vehicle_buyer": ("motor_vehicles",),
    "auction": ("motor_vehicles", "plant_and_equipment", "fixtures_and_fittings"),
    "scrap": ("motor_vehicles", "plant_and_equipment"),
    "remarketing": ("motor_vehicles", "plant_and_equipment", "office_equipment"),
}


def candidates(register, proceeds, channel=None, limit=6):
    """Assets this receipt COULD be, best-ordered — a shortlist for the owner, not a pick.

    Ordered by how close the carrying value is to the proceeds, with assets of a class the
    channel actually sells brought forward. Everything still held is eligible: an asset can
    sell for far more or far less than its carrying value, and that gap is the whole point
    of the gain-or-loss calculation, so a tight filter on amount would hide the disposals
    worth looking at."""
    p = Decimal(str(proceeds))
    classes = CHANNEL_CLASSES.get(channel or "", ())

    def rank(a):
        near = abs(a.carrying_value - p)
        return (0 if (classes and a.asset_class in classes) else 1, near)

    return sorted(register.held(), key=rank)[:limit]
