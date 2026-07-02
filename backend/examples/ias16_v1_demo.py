"""IAS 16 v1 — runnable proof of the deterministic core (standalone).

No database, no AI, no bank — just the deterministic IAS 16 logic from
the_mind/principles/ias16-ppe.md, run on a small bank stream so you can watch the
Mind do the right thing. The Navigator is faked by passing `facts` inline.

    python backend/examples/ias16_v1_demo.py

v1 policy: cost model, straight-line, residual 0, full month in the acquisition
month / none in the disposal month, GBP, VAT recoverable (capitalise net at
20/120), random asset tags, delivery/installation auto-attached to the asset.
"""

from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from datetime import date
import random

random.seed(16)  # reproducible asset tags for the demo

TWO = Decimal("0.01")
VAT_RATE = Decimal("0.20")

# Placeholder useful lives (months) — REPLACE with the founder's category table.
USEFUL_LIFE_MONTHS = {"land_and_buildings": 600, "equipment": 36, "fixtures_and_fittings": 120}

PPE_NATURES = {"computer_hardware", "office_equipment", "furniture", "fixtures", "building", "land", "machinery"}
ATTRIBUTABLE_NATURES = {"delivery", "installation", "integral_software"}
NATURE_TO_CLASS = {
    "computer_hardware": "equipment", "office_equipment": "equipment", "machinery": "equipment",
    "furniture": "fixtures_and_fittings", "fixtures": "fixtures_and_fittings",
    "building": "land_and_buildings", "land": "land_and_buildings",
}


def money(x):
    return Decimal(x).quantize(TWO, rounding=ROUND_HALF_UP)


def split_vat(gross):
    """Extract recoverable VAT from a VAT-inclusive bank amount.
    VAT = 20/120 of gross (NOT 20% of gross); net = gross - VAT. Returns (net, vat)."""
    gross = money(gross)
    vat = money(gross * VAT_RATE / (Decimal(1) + VAT_RATE))
    return gross - vat, vat


def add_months(d, n):
    m = d.month - 1 + n
    return date(d.year + m // 12, m % 12 + 1, 1)


def random_tag(asset_class):
    prefix = {"equipment": "EQUIP", "fixtures_and_fittings": "FIXT", "land_and_buildings": "LAND"}[asset_class]
    return f"{prefix}-{random.randint(0, 0xFFFFFF):06X}"


def claims(facts):
    """Scope gate: is this transaction IAS 16's concern?"""
    return facts.get("nature") in PPE_NATURES or facts.get("nature") in ATTRIBUTABLE_NATURES


@dataclass
class Asset:
    tag: str
    asset_class: str
    acquired_on: date
    cost_net: Decimal = Decimal("0.00")
    vat_input: Decimal = Decimal("0.00")
    components: list = field(default_factory=list)

    @property
    def life(self):
        return USEFUL_LIFE_MONTHS[self.asset_class]


def depreciation_schedule(asset):
    """Straight-line, residual 0, full month in the acquisition month. The final
    leg absorbs the rounding remainder so legs sum exactly to cost."""
    monthly = money(asset.cost_net / asset.life)
    legs, running = [], Decimal("0.00")
    for i in range(asset.life):
        amt = monthly if i < asset.life - 1 else asset.cost_net - running
        legs.append((add_months(asset.acquired_on, i), amt))
        running += amt
    return legs


def accumulated_depreciation(asset, as_at):
    return sum((amt for p, amt in depreciation_schedule(asset) if p <= as_at), Decimal("0.00"))


def main():
    stream = [
        dict(id="TX1", date=date(2026, 6, 15), vendor="LENOVO TECHNOLOGY UK", gross="999.00", facts={"nature": "computer_hardware"}),
        dict(id="TX2", date=date(2026, 6, 16), vendor="DPD COURIER",          gross="30.00",  facts={"nature": "delivery"}),
        dict(id="TX3", date=date(2026, 6, 16), vendor="MICROSOFT WINDOWS",    gross="120.00", facts={"nature": "integral_software"}),
        dict(id="TX4", date=date(2026, 6, 17), vendor="STARBUCKS",            gross="4.50",   facts={"nature": "food_and_drink"}),
        dict(id="TX5", date=date(2026, 6, 18), vendor="ADOBE",                gross="30.00",  facts={"nature": "saas"}),
    ]

    print("=== Scope gate: what IAS 16 records vs ignores ===")
    register, open_asset = [], None
    for tx in stream:
        if not claims(tx["facts"]):
            print(f"  {tx['id']} {tx['vendor']:<20} £{tx['gross']:>7}  IGNORED  (not IAS 16: {tx['facts']['nature']})")
            continue
        net, vat = split_vat(tx["gross"])
        nature = tx["facts"]["nature"]
        if nature in ATTRIBUTABLE_NATURES and open_asset is not None:
            open_asset.cost_net += net
            open_asset.vat_input += vat
            open_asset.components.append((tx["vendor"], net))
            print(f"  {tx['id']} {tx['vendor']:<20} £{tx['gross']:>7}  AUTO-ATTACHED to {open_asset.tag} (+£{net} net)")
        else:
            cls = NATURE_TO_CLASS[nature]
            open_asset = Asset(tag=random_tag(cls), asset_class=cls, acquired_on=tx["date"])
            open_asset.cost_net += net
            open_asset.vat_input += vat
            open_asset.components.append((tx["vendor"], net))
            register.append(open_asset)
            print(f"  {tx['id']} {tx['vendor']:<20} £{tx['gross']:>7}  CLAIMED  -> new asset {open_asset.tag} ({cls})")

    a = register[0]
    gross_total = a.cost_net + a.vat_input
    print("\n=== Acquisition journal entry (auto-posted, net of recoverable VAT) ===")
    print(f"  Dr  Equipment (PPE cost)      £{a.cost_net:>8}")
    print(f"  Dr  VAT input (recoverable)   £{a.vat_input:>8}")
    print(f"  Cr  Bank                      £{gross_total:>8}")
    print(f"  balanced: {a.cost_net + a.vat_input == gross_total}")

    print("\n=== Asset register ===")
    print(f"  {a.tag}  class={a.asset_class}  acquired={a.acquired_on}  cost(net)=£{a.cost_net}  life={a.life}m  method=straight_line  residual=0")
    for label, net in a.components:
        print(f"     component: {label:<20} £{net}")

    sched = depreciation_schedule(a)
    print(f"\n=== Depreciation schedule (£{a.cost_net} / {a.life}m = £{sched[0][1]}/m) ===")
    for p, amt in sched[:3]:
        print(f"  {p:%Y-%m}  Dr Depreciation £{amt}   Cr Accumulated depreciation £{amt}")
    print(f"  ... {a.life} legs; final {sched[-1][0]:%Y-%m} = £{sched[-1][1]} (absorbs rounding)")

    as_at = date(2026, 12, 31)
    accdep = accumulated_depreciation(a, as_at)
    nbv = a.cost_net - accdep
    print(f"\n=== Carrying amount as at {as_at} ===")
    print(f"  cost £{a.cost_net} - accumulated depreciation £{accdep} = NBV £{nbv}")

    print(f"\n=== Disclosure: reconciliation note — Equipment, FY2026 (£) ===")
    print(f"  Cost:               Opening 0.00  + Additions {a.cost_net}  - Disposals 0.00  = Closing {a.cost_net}")
    print(f"  Acc. depreciation:  Opening 0.00  + Charge {accdep}  - Disposals 0.00  = Closing {accdep}")
    print(f"  Carrying amount:    £{nbv}")


if __name__ == "__main__":
    main()
