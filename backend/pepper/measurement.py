"""The Measurement Library — pure IFRS math, zero accounting judgement (gap 3).

The kernel/Mind DECIDES (which standard, which basis); these functions only COMPUTE.
Every function is deterministic Decimal arithmetic with the no-penny-leak rule (the
final period absorbs the rounding remainder), so schedules always sum exactly and the
double entry never leaks.

  straight_line / monthly_depreciation   IAS 16 / IAS 38 amortisation
  present_value / lease_schedule         IFRS 16 lease liability + interest unwind
  fx_translate                           IAS 21 spot translation
  ecl_provision                          IFRS 9 simplified-approach matrix
                                         (built, deliberately UNWIRED — cash-first v1)
"""
from decimal import Decimal, ROUND_HALF_UP

CENT = Decimal("0.01")


def money(x):
    return Decimal(str(x)).quantize(CENT, rounding=ROUND_HALF_UP)


def straight_line(total, periods):
    """Equal periodic amounts; the FINAL period absorbs the remainder (sums exactly)."""
    total = money(total)
    per = money(total / periods)
    return [per] * (periods - 1) + [money(total - per * (periods - 1))]


def monthly_depreciation(cost, life_months):
    """(regular monthly charge, final-month charge) for a straight-line life."""
    legs = straight_line(cost, life_months)
    return legs[0], legs[-1]


def present_value(payment, periods, annual_rate, per_year=12):
    """PV of an ordinary annuity (payment at each period end) at a nominal annual rate."""
    payment = money(payment)
    i = Decimal(str(annual_rate)) / per_year
    if i == 0:
        return money(payment * periods)
    factor = (1 - (1 + i) ** -periods) / i
    return money(payment * factor)


def lease_schedule(payment, months, annual_rate):
    """IFRS 16 lease liability amortisation: returns (pv, rows) where each row is
    {month_no, opening, interest, payment, principal, closing}. The final row plugs
    the rounding drift so the liability closes at exactly zero."""
    pv = present_value(payment, months, annual_rate)
    i = Decimal(str(annual_rate)) / 12
    payment = money(payment)
    rows, opening = [], pv
    for n in range(1, months + 1):
        if n < months:
            interest = money(opening * i)
            principal = money(payment - interest)
        else:
            principal = opening                      # close to exactly zero
            interest = money(payment - principal)
        closing = money(opening - principal)
        rows.append({"month_no": n, "opening": str(opening), "interest": str(interest),
                     "payment": str(payment), "principal": str(principal),
                     "closing": str(closing)})
        opening = closing
    return pv, rows


def fx_translate(amount, rate):
    """IAS 21.21 — translate at the spot rate. Judgement (which rate, which date)
    belongs to the IAS 21 module; this only multiplies."""
    return money(Decimal(str(amount)) * Decimal(str(rate)))


def ecl_provision(aging, rates):
    """IFRS 9 simplified approach: provision = sum(bucket balance x loss rate).
    UNWIRED by design — the entity is cash-first with no trade receivables (v1)."""
    return sum((money(Decimal(str(aging[b])) * Decimal(str(rates.get(b, 0)))) for b in aging),
               Decimal("0.00"))
