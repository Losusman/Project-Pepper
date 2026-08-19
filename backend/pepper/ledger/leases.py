"""IFRS 16 LESSEE — the NPV, the schedule, and where the discount rate comes from.

TWO SCHEDULES, NOT ONE

The liability unwinds on a reducing balance (16.36/37) and the ROU asset depreciates
straight line (16.31/32). Everything surprising about IFRS 16 follows from that: total
expense is FRONT-LOADED against the flat rental it replaced, and the two sides of the
lease stop being equal the day after commencement.

TIMING IS NOT A DETAIL

Most property and vehicle leases are payable in ADVANCE, and 16.26 measures the liability
at the present value of the payments "that are not paid at that date". So the first
payment is excluded from the liability and lands in the ROU asset under 16.24(b):

    24 months, 1,200/month, 6%      liability      ROU asset
      in advance                    26,010.82      27,210.82
      in arrears                    27,075.44      27,075.44

Get the timing wrong and both numbers are wrong, in opposite directions, on day one.

THE DISCOUNT RATE IS THE WHOLE MEASUREMENT

16.26 takes the rate implicit in the lease if it is readily determinable, and a lessee
almost never can determine it — so the incremental borrowing rate is the working answer.
Its definition has four limbs (Appendix A): a similar TERM, similar SECURITY, a similar
VALUE, and a similar ECONOMIC ENVIRONMENT.

`war` below derives a rate from what the entity actually pays to borrow. Read the warning
on it before using one number for every lease.
"""
from decimal import Decimal, ROUND_HALF_UP

ZERO = Decimal("0.00")
ADVANCE, ARREARS = "advance", "arrears"


def _m(x):
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def npv(payment, annual_rate, months, timing=ARREARS):
    """PV of the lease payments — IFRS 16.26.

    In ARREARS every payment is discounted. In ADVANCE the first falls on the
    commencement date and is NOT discounted and NOT in the liability; `npv` returns the
    full present value of the stream, and `liability` returns the part 16.26 measures."""
    p, r, n = Decimal(str(payment)), Decimal(str(annual_rate)) / 12, int(months)
    if n <= 0:
        return ZERO
    if r == 0:
        return _m(p * n)
    rng = range(0, n) if timing == ADVANCE else range(1, n + 1)
    return _m(sum(p / (1 + r) ** k for k in rng))


def liability(payment, annual_rate, months, timing=ARREARS):
    """What 16.26 actually measures: the payments NOT PAID at the commencement date."""
    if timing == ADVANCE:
        return npv(payment, annual_rate, int(months) - 1, ARREARS)
    return npv(payment, annual_rate, months, ARREARS)


def rou_cost(liability_amount, paid_at_commencement="0", initial_direct_costs="0",
             incentives_received="0", restoration="0"):
    """IFRS 16.24 — the asset is NOT the liability.

    They coincide only when nothing is paid at commencement, no incentive is received, no
    direct cost is incurred and no restoration obligation exists. Assuming they are equal
    is the commonest error in lease accounting."""
    return _m(Decimal(str(liability_amount))
              + Decimal(str(paid_at_commencement or 0))
              - Decimal(str(incentives_received or 0))
              + Decimal(str(initial_direct_costs or 0))
              + Decimal(str(restoration or 0)))


def schedule(payment, annual_rate, months, timing=ARREARS):
    """[(period, opening, payment, interest, closing)] — the liability table.

    In ADVANCE the payment comes off BEFORE interest is charged, because the money has
    already gone; in ARREARS interest accrues on the whole opening balance first. That
    single ordering is the difference between the two tables, and it is why the same
    lease shows 130.05 of first-month interest one way and 135.38 the other."""
    p, r, n = Decimal(str(payment)), Decimal(str(annual_rate)) / 12, int(months)
    bal = liability(payment, annual_rate, months, timing)
    if timing == ADVANCE:
        bal = bal + p                     # present the day-0 payment inside the table
    rows = []
    for period in range(1, n + 1):
        opening = bal
        if timing == ADVANCE:
            after = opening - p
            interest = _m(after * r)
            closing = _m(after + interest)
        else:
            interest = _m(opening * r)
            closing = _m(opening + interest - p)
        if period == n:
            # THE LAST PERIOD ABSORBS THE ROUNDING. Twenty-four roundings of a penny do
            # not cancel, and the first version closed at -0.02: a lease liability that
            # never clears, a close that never balances, and a credit balance sitting in
            # the accounts forever because it was too small for anyone to chase.
            interest = _m(interest - closing)
            closing = ZERO
        rows.append((period, _m(opening), p, interest, closing))
        bal = closing
    return rows


def depreciation(rou, months, transfers_ownership=False, useful_life_months=None):
    """IFRS 16.32 — over the LEASE TERM, unless ownership transfers or a purchase option
    is reasonably certain, in which case over the asset's USEFUL LIFE."""
    period = int(useful_life_months) if (transfers_ownership and useful_life_months) \
        else int(months)
    return _m(Decimal(str(rou)) / period)


# ---------------------------------------------------------------------------
# THE DISCOUNT RATE
# ---------------------------------------------------------------------------

def war(borrowings):
    """Weighted average rate of borrowing: total interest / total principal, annualised.

    `borrowings` is [(principal, monthly_interest)] — one entry per facility, for ONE
    month. Returns the annual rate.

    WHAT THIS IS GOOD FOR. It is observable, entity-specific, auditable and derived from
    what the business actually pays, which is far better evidence than a rate somebody
    picked. IFRS 16 prescribes no method, and a lessee's own borrowing costs are a
    legitimate input to the incremental borrowing rate.

    WHAT IT IS NOT. It is not, by itself, the IBR. The definition (Appendix A) asks for
    the rate to borrow over a SIMILAR TERM, with SIMILAR SECURITY, for a SIMILAR VALUE, in
    a similar economic environment — and a portfolio average satisfies none of those by
    construction. Blending a 15-year mortgage secured on property at 5.71% with an
    unsecured overdraft at 21% produces a number no lender would quote for anything.

    So `war` deliberately returns the rate AND refuses to pretend it is term-matched.
    Use `war_by_term` where the term matters, and see `rate_risk` for when it does."""
    tot_p = sum(Decimal(str(p)) for p, _i in borrowings)
    tot_i = sum(Decimal(str(i)) for _p, i in borrowings)
    if tot_p <= 0:
        return None                       # no borrowings: WAR is undefined, not zero
    return (tot_i / tot_p) * 12


def war_by_term(borrowings, months, tolerance=0.5):
    """WAR restricted to facilities of a COMPARABLE term — the first limb of the IBR.

    `borrowings` is [(principal, monthly_interest, term_months)]. Only facilities whose
    term is within `tolerance` (as a proportion) of the lease term are included, because
    that is what "similar term" means. Returns None when nothing comparable exists, which
    is a finding: it says the entity has no evidence of what it would pay to borrow over
    this horizon, and inventing one is worse than saying so."""
    n = int(months)
    lo, hi = n * (1 - tolerance), n * (1 + tolerance)
    near = [(p, i) for p, i, t in borrowings if lo <= int(t) <= hi]
    return war(near) if near else None


def rate_risk(payment, months, low="0.04", high="0.08"):
    """How much the discount rate actually MOVES the liability, at this term.

    The answer decides how hard the rate is worth working for, and it is not intuition:

        12 months     2.1%        a blended rate is immaterial here
        24 months     4.1%
        3 years       6.0%
        5 years       9.6%
        10 years     18.2%        a blended rate is now the largest number in the
        15 years     25.8%        measurement, and it is the one nobody checked

    Returns the proportional spread between the two rates, so a policy can be set on
    evidence rather than on a feeling about materiality."""
    a = npv(payment, low, months)
    b = npv(payment, high, months)
    mid = npv(payment, (Decimal(str(low)) + Decimal(str(high))) / 2, months)
    if mid == 0:
        return ZERO
    return ((a - b) / mid).quantize(Decimal("0.0001"))


def exempt(months, low_value=False, purchase_option=False, policy_low_value=False):
    """IFRS 16.5-8 — may the lessee skip recognition?

    Short-term is 12 months or less AND no purchase option. Low value is an option the
    entity may decline, and `policy_low_value=False` means it has: the founder's election
    is to run the 12-month test only, because 'low value' has no threshold in the standard
    and every organisation reads it differently.

    Declining the low-value exemption is the CONSERVATIVE direction — more leases on the
    balance sheet, fewer judgements to defend — and it is a policy the books record."""
    if int(months) <= 12 and not purchase_option:
        return (True, "IFRS 16.5(a) short-term: 12 months or less, no purchase option")
    if low_value and policy_low_value:
        return (True, "IFRS 16.5(b) low-value underlying asset")
    if int(months) <= 12 and purchase_option:
        return (False, "IFRS 16.B3 — a purchase option disqualifies the short-term "
                       "exemption however short the term")
    return (False, "recognise a right-of-use asset and a lease liability (IFRS 16.22)")


# ---------------------------------------------------------------------------
# BUILDING THE IBR: risk-free base + the entity's own credit spread
# ---------------------------------------------------------------------------
#
# A gilt yield is what the GOVERNMENT pays. The IBR is what the LESSEE would pay
# (Appendix A), and the gap between those is credit risk. Used unadjusted, a gilt rate
# understates the discount rate for every lease of every entity, which OVERSTATES the
# liability and the right-of-use asset — 4.2% on a two-year lease and 29.2% on a fifteen-
# year one, always in the same direction. A systematic bias is worse than a noisy one:
# noise averages out and bias accumulates.
#
# But as a BASE it is exactly right, and it is what a build-up actually does:
#
#     IBR  =  risk-free rate at the LEASE'S term  +  the entity's credit spread
#
# and Pepper can observe that spread rather than assume it, because the entity's own
# borrowings show what it really pays. WAR minus the gilt at the same term IS the spread,
# measured on this business, from its own books.


def implied_spread(all_in_rate, risk_free):
    """The entity's own credit spread, observed rather than assumed.

    A business paying 5.71% on a 15-year mortgage while 15-year gilts yield 4.0% is
    telling us its secured spread is 171bps. That is a real, auditable, entity-specific
    number, and far better evidence than any table of typical spreads."""
    if all_in_rate is None or risk_free is None:
        return None
    return Decimal(str(all_in_rate)) - Decimal(str(risk_free))


def ibr(risk_free=None, spread=None, security="secured"):
    """(rate, basis, provisional) — the IBR built up, never invented.

    THREE OUTCOMES, and the middle one is the founder's call:

      rate + spread known    the IBR proper. provisional=False.
      rate only              PROVISIONAL: the risk-free rate stands in, the lease is
                             recognised, and the owner is asked what they actually pay.
      neither                (None, why, False) — nothing to recognise on.

    Recognising provisionally is the right trade. IFRS 16.22 requires the asset and the
    liability at commencement, and refusing to measure leaves a real lease off the balance
    sheet entirely — a bigger misstatement than measuring it at a rate that is too low.

    But it is too low, and knowably so: the risk-free rate is what the GOVERNMENT pays,
    every company carries its own credit risk on top, and the omission runs one way. It
    overstates the liability and the right-of-use asset by about 4% at two years and 29%
    at fifteen. So `provisional` is returned, not inferred — the caller must carry it into
    the decision record, raise the question, and remeasure when the answer arrives.

    `security` records the fourth limb. A lease is secured on the underlying asset, so an
    unsecured spread overstates the rate and a mortgage spread understates it."""
    if risk_free is None:
        return (None, "no risk-free rate for this term — supply the gilt yield or a "
                      "quoted borrowing rate", False)
    if spread is None:
        return (Decimal(str(risk_free)),
                "PROVISIONAL: risk-free %s with no credit spread — the entity's own "
                "borrowing rate is unknown, so this understates the IBR and overstates "
                "both the liability and the right-of-use asset" % risk_free,
                True)
    rate = Decimal(str(risk_free)) + Decimal(str(spread))
    return (rate, "risk-free %s + observed spread %s (%s)"
            % (risk_free, spread, security), False)


def rate_question(asset="", months=None, provisional_rate=None):
    """The question to put to the owner when the rate is provisional.

    Closed facts, never an open question, and it never asks the owner to do accounting —
    it asks what they were charged, which is the one thing they know and Pepper does not."""
    what = asset or "this lease"
    return {"topic": "lease_discount_rate",
            "asset": asset,
            "term_months": months,
            "provisional_rate": str(provisional_rate) if provisional_rate is not None else None,
            "ask": ("We have recorded %s using a provisional interest rate of %s%% because "
                    "the agreement's rate was not supplied. Do you know the interest rate "
                    "or APR on it?"
                    % (what, (Decimal(str(provisional_rate)) * 100).quantize(Decimal("0.01"))
                       if provisional_rate is not None else "?")),
            "options": ["I know the rate", "It is on the agreement — I will send it",
                        "There is no stated rate", "Not sure"]}


class GiltCurve:
    """Risk-free yields by term, each with a DATE and a SOURCE.

    Deliberately a register and not a lookup: a rate that drives a liability has to be
    reproducible. Re-running the same statement must produce the same lease liability, or
    the hash-chained ledger is chained to nothing.

    WHY THIS IS NOT A MODEL CALL. A language model cannot know today's gilt yield — its
    knowledge has a cutoff, so it would answer from training data that may be years stale
    and would answer differently on different runs. Both failures are silent and both
    produce a confident number. The model's honest job here is EXTRACTION: reading a yield
    off a page or a quote the owner supplies, with the source and date captured. That is
    the clerk pattern this codebase already uses everywhere else — the model reads, the
    engine decides."""

    def __init__(self):
        self.points = {}                  # term_months -> (rate, as_of, source)

    def put(self, term_months, rate, as_of, source):
        if not source or not as_of:
            raise ValueError("a risk-free rate needs a source and a date to be auditable")
        self.points[int(term_months)] = (Decimal(str(rate)), as_of, source)
        return self

    def get(self, term_months):
        """The yield at the NEAREST published term, or None. Never interpolated into
        existence — an empty curve returns nothing rather than a plausible number."""
        if not self.points:
            return None
        n = int(term_months)
        best = min(self.points, key=lambda t: abs(t - n))
        return self.points[best]
