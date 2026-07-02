"""IAS 16 — Property, Plant & Equipment area module (skeleton).

The first Mind module: the deterministic lifecycle engine for tangible assets
held for use (legal right + physical form, used for more than one period).
Principle spec: the_mind/principles/ias16-ppe.md.

Unlike a vendor rule (one transaction -> one entry), PPE is an AREA: each asset
carries STATE (cost, accumulated depreciation, accumulated impairment,
revaluation surplus) and moves through a closed set of lifecycle events, each a
balanced journal template. NBV = cost - accumulated depreciation - accumulated
impairment.

This module DECIDES treatment and produces entries + schedules; the ledger
(ledger/posting.py, ledger/schedules.py) executes them. It CONSUMES, never
re-implements, its neighbours: IAS 36, IFRS 13, IAS 23, IAS 37, IFRS 5, IAS 40.

v1 policy (see principle s.16-18):
  - cost model default for all classes; revaluation kept but opt-in (specialist).
  - straight-line, residual = 0, FULL month in acquisition month, NONE in
    disposal month; monthly charge = cost / useful_life_months.
  - reads the entity accounting basis: CASH suppresses depreciation (non-cash)
    and books disposal Dr Cash / Cr ppe_cost / balance to owner's equity;
    ACCRUAL depreciates and books disposal gain/loss to P&L.

Events (closed vocabulary): ACQUIRE, CWIP_ADD, TRANSFER, DEPRECIATE, REVALUE_UP,
REVALUE_DOWN, IMPAIR, IMPAIR_REVERSE, DISPOSE, DERECOGNISE.
"""

# Disclosure classes (v1, configurable per entity) — see principle s.18.
CLASSES = ("land_and_buildings", "equipment", "fixtures_and_fittings", "under_construction")

# v1: single base currency (GBP); the FX line in the reconciliation note is deferred.
BASE_CURRENCY = "GBP"


def claims(txn, facts) -> bool:
    """Scope gate (principle s.19) — does this transaction fall under IAS 16?

    The Resolver asks every area-module this and dispatches accordingly, so the
    module records only what is its concern and ignores the rest.
    Claims: a capitalisable acquisition of a tangible item held for use (durable
    hardware/furniture/property, from the Navigator's facts); a directly-
    attributable cost (delivery/installation/integral software) attaching to an
    open asset; a disposal matching a registered asset.
    Ignores: consumables, services/SaaS, repairs, payroll, intangibles (IAS 38),
    investment property (IAS 40), held-for-sale (IFRS 5), inventory.
    """
    raise NotImplementedError("skeleton: IAS 16 scope gate not implemented yet")


def recognise_asset(tenant_id, entity_id, txn, *, asset_class, useful_life_months,
                    residual_minor=0, method="straight_line", available_on=None):
    """Capitalise an item of PPE and AUTO-OPEN its asset-register row.

    Auto-tags the asset on arrival from the bank: a generated asset number, the
    acquisition date (txn date), class, cost, useful life, method, and the source
    transaction id — no manual entry. Cost = directly attributable spend
    (purchase price net of trade discounts + delivery/install/testing/integral
    operating software + dismantling provision + capitalised borrowing cost).
    Splits VAT, credits bank/payable. Returns the new asset_id.
    """
    raise NotImplementedError("skeleton: PPE recognition not implemented yet")


def capitalise_subsequent_cost(asset_id, txn):
    """Attach a later directly-attributable bank line (delivery, installation,
    integral software, a replacement part) to an EXISTING asset's cost.

    Lets one asset span multiple bank lines. v1: AUTO-ATTACH to the related open
    asset by heuristic (temporal proximity + relatedness); the grouping is audited
    and reversible, and only genuinely ambiguous lines fall back to review. A
    replacement part also derecognises the part replaced.
    """
    raise NotImplementedError("skeleton: subsequent-cost capitalisation not implemented yet")


def build_depreciation_schedule(asset_id):
    """Produce the schedule for an asset (v1: straight-line, residual 0).

    Monthly charge = cost / useful_life_months, FULL month in the acquisition
    month, NONE in the disposal month. Each leg debits depreciation_expense and
    credits accumulated_depreciation (a contra-asset) — cost stays, NBV falls.
    Suppressed entirely when the entity is on a CASH basis (non-cash expense),
    though the schedule remains derivable from the register.
    """
    raise NotImplementedError("skeleton: depreciation schedule not implemented yet")


def revalue(asset_id, fair_value_minor, *, as_at):
    """Apply the revaluation model (opt-in per class; needs an IFRS 13 input).

    Routes the movement OCI-vs-P&L per the conditional rules (principle s.5) and
    updates the asset's revaluation_surplus balance. The whole class is revalued
    together (caller enforces class scope).
    """
    raise NotImplementedError("skeleton: revaluation not implemented yet")


def impair(asset_id, recoverable_minor, *, as_at):
    """Write the asset down to recoverable amount (from the IAS 36 sub-module =
    higher of FVLCD and value-in-use).

    Hits OCI first to the extent of any revaluation surplus, then P&L, and
    re-spreads future depreciation over the remaining useful life.
    """
    raise NotImplementedError("skeleton: impairment not implemented yet")


def transfer(asset_id, *, to, as_at):
    """Reclassify: CWIP -> PPE (start depreciation), class -> class, or
    PPE <-> investment property (hand off to the IAS 40 module)."""
    raise NotImplementedError("skeleton: transfer not implemented yet")


def dispose(asset_id, *, proceeds_minor, as_at):
    """Derecognise on disposal/sale. NO depreciation in the disposal month.

    ACCRUAL: clear cost + accumulated depreciation + accumulated impairment, book
    gain/loss = proceeds - NBV to P&L (gains are NOT revenue), and transfer any
    remaining revaluation surplus to retained earnings.
    CASH: Dr Cash (proceeds) / Cr ppe_cost (original cost) / balance the
    difference to owner's equity (capital) — no P&L gain/loss.
    """
    raise NotImplementedError("skeleton: disposal not implemented yet")


def asset_register(tenant_id, entity_id, *, as_at=None, asset_class=None):
    """Pull the asset register — every asset with its number, acquisition date,
    class, cost, accumulated depreciation/impairment, and NBV as at a date."""
    raise NotImplementedError("skeleton: asset register not implemented yet")


def carrying_amount(asset_id, *, as_at):
    """NBV as at a date = cost/revalued - accumulated depreciation - accumulated
    impairment."""
    raise NotImplementedError("skeleton: carrying amount not implemented yet")


def reconciliation_note(tenant_id, entity_id, *, period, by_class=True):
    """The PPE disclosure note (principle s.18), two roll-forwards by class:

      Cost:     Opening + Additions (+ business combinations)
                +/- Reclassifications - Disposals (+/- FX) = Closing
      Acc dep & impairment:
                Opening + Depreciation + Impairment - Reversal
                +/- Reclassifications - Disposals (+/- FX) = Closing
      Carrying amount = Cost - Acc dep & impairment, at each date.
    """
    raise NotImplementedError("skeleton: reconciliation note not implemented yet")
