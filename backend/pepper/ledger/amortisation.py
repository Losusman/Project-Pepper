"""ONE amortisation engine — the arithmetic every schedule in the system shares.

WHY IT IS ONE THING NOW

A reducing-balance schedule was implemented three times: `Terms.schedule` for loans,
`mortgage.straight_line_schedule` for constant-principal mortgages, and `leases.schedule`
for IFRS 16. The mechanics agreed, which is exactly what made them dangerous — three
copies that agree today are three copies to keep agreeing tomorrow, and the rule they all
depend on is subtle:

    THE FINAL PERIOD ABSORBS THE ROUNDING.

Twenty-four roundings of a penny do not cancel. The lease schedule shipped closing at
-0.02 before it was caught: a liability that never clears, a close that never balances,
and a credit balance too small for anyone to chase sitting in the accounts forever. That
rule was written independently in each of the three places it applies. Now it is written
once.

AND THEY DID NOT EVEN AGREE ON THEIR OWN SHAPE

`Terms` and `mortgage` returned `(period, opening, interest, principal, payment, closing)`.
`leases` returned `(period, opening, payment, interest, closing)` — five columns, and
payment where the others put interest. Anything reading a schedule generically would take
the interest for the payment and be wrong by the capital. The engine below has one row
shape; the three public functions keep their historical tuples so no caller changes today,
and `rows()` is what new code should use.

WHAT VARIES, AND WHAT DOES NOT

    method    ANNUITY         constant payment, rising capital (a term loan)
              STRAIGHT_LINE   constant capital, falling payment (commercial mortgages —
                              measured on the founder's own corpus)
    timing    ARREARS         interest accrues on the opening balance, then payment
              ADVANCE         payment comes off first, interest on what remains
    rate      a callable of period -> monthly rate, so a rate PATH (12% stepping to 14%
              at month twelve) is the same code as a flat rate
"""
from decimal import Decimal, ROUND_HALF_UP

ZERO = Decimal("0.00")
ANNUITY, STRAIGHT_LINE = "annuity", "straight_line"
ARREARS, ADVANCE = "arrears", "advance"


def _m(x):
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class Row(tuple):
    """One period, named. A tuple so existing unpacking keeps working."""

    __slots__ = ()

    def __new__(cls, period, opening, interest, principal, payment, closing):
        return tuple.__new__(cls, (period, opening, interest, principal, payment, closing))

    period = property(lambda s: s[0])
    opening = property(lambda s: s[1])
    interest = property(lambda s: s[2])
    principal = property(lambda s: s[3])
    payment = property(lambda s: s[4])
    closing = property(lambda s: s[5])


def rows(principal, rate_at, months, payment=None, method=ANNUITY, timing=ARREARS,
         absorb=None):
    """[Row] — the schedule. `rate_at(period)` gives the MONTHLY rate, 0-based.

    The final period always closes at exactly zero. WHICH COLUMN ABSORBS THE ROUNDING
    depends on the instrument, and consolidating these three schedules is what made the
    difference visible — it had been implicit in two separate files:

        absorb="principal"   a LOAN. The final payment flexes: the borrower pays whatever
                             clears the balance, so capital takes the residue.
        absorb="interest"    a LEASE. The rent is contractual and does not flex, so the
                             interest is the balancing figure (IFRS 16.37 — a constant
                             periodic rate is the intent, and the last period reconciles).

    Defaulted from the timing, which is how the two originals behaved."""
    n = int(months)
    if n <= 0:
        return []
    bal = Decimal(str(principal))
    pay = Decimal(str(payment)) if payment is not None else None
    flat = _m(bal / n) if method == STRAIGHT_LINE else None
    take = absorb or ("interest" if timing == ADVANCE else "principal")
    out = []
    for p in range(1, n + 1):
        opening = bal
        r = rate_at(p - 1)
        if timing == ADVANCE:
            after = opening - (pay or ZERO)
            interest = _m(after * r)
            cap = _m((pay or ZERO) - ZERO)
            closing = _m(after + interest)
        elif method == STRAIGHT_LINE:
            interest = _m(opening * r)
            cap = flat
            closing = _m(opening - cap)
        else:
            interest = _m(opening * r)
            cap = _m((pay or ZERO) - interest)
            closing = _m(opening - cap)

        if p == n:
            # THE LAST PERIOD CLEARS THE BALANCE. Written once, here, instead of three
            # times in three files that happened to agree.
            if take == "interest":
                interest = _m(interest - closing)
                cap = _m((pay or ZERO) - interest) if pay is not None else cap
            else:
                cap = opening
            closing = ZERO
        pay_p = pay if (pay is not None and p < n and timing != ADVANCE) else _m(cap + interest)
        if timing == ADVANCE:
            pay_p = pay or ZERO
        out.append(Row(p, _m(opening), interest, cap, pay_p, closing))
        bal = closing
    return out


def solve_level_payment(principal, rate_at, months, timing=ARREARS):
    """The payment that amortises `principal` to zero under a rate PATH.

    The annuity formula assumes one rate for the whole term. Under a path there is no
    closed form — the payment that clears 12% for a year and 14% for two is the root of a
    polynomial with a different coefficient in each period — so it is found by bisection
    on a function strictly decreasing in the payment, which cannot land on another root."""
    principal = Decimal(str(principal))
    n = int(months)

    def closing(pmt):
        bal = principal
        for p in range(n):
            bal = bal + bal * rate_at(p) - pmt
        return bal

    lo, hi = ZERO, principal + principal
    for _ in range(200):
        mid = (lo + hi) / 2
        if closing(mid) > 0:
            lo = mid
        else:
            hi = mid
    return _m(lo)


def flat_rate(annual):
    """A rate path that never changes — the ordinary case, as a callable."""
    r = Decimal(str(annual)) / 12
    return lambda period: r
