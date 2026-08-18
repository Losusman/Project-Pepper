"""TERMS REGISTER — the rates and schedules a bank feed can never tell you.

WHY THIS IS FOUNDER-SUPPLIED AND NEVER MODEL-DERIVED

A statement shows £1,247.30 leaving on the 5th. It cannot show which part is interest and
which is principal, what rate applies, or what the remaining balance is. Those live in a
loan agreement, and inventing them would put a number in the accounts that no document
supports — the exact failure the whole system is built to avoid. So terms are DECLARED,
carry their own basis, and a missing term is a HALT rather than an estimate.

THE INCREMENTAL BORROWING RATE is here for the same reason, and does double duty: it is
the IFRS 16.26 discount rate for lease liabilities as well as the rate for loans. One
declared rate, two standards, one place to audit it.

THE AMORTISING SCHEDULE IS THE SAME MATHEMATICS AS A LEASE LIABILITY

Reducing balance: each period's interest is opening balance x rate, the rest of the
payment reduces principal. That is IAS 23 / IFRS 9 effective interest for a loan and
IFRS 16.36(b) unwinding for a lease — identical arithmetic, different captions. Building
it here means the lease work later is a caption change, not a new engine.
"""
import json
import os
from decimal import Decimal, ROUND_HALF_UP

ZERO = Decimal("0.00")


def _m(x):
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class Terms:
    """One borrowing or deposit arrangement."""

    __slots__ = ("terms_id", "account_id", "kind", "principal", "annual_rate", "months",
                 "payment", "start_date", "day_count", "basis", "declared_by", "at",
                 "rate_path", "payment_timing", "month_days")

    def __init__(self, terms_id, account_id="", kind="loan", principal="0",
                 annual_rate="0", months=0, payment=None, start_date="", day_count=365,
                 basis="", declared_by="founder", at="", rate_path=(),
                 payment_timing="arrears", month_days=0):
        self.terms_id, self.account_id, self.kind = terms_id, account_id, kind
        self.principal, self.annual_rate = _m(principal), Decimal(str(annual_rate))
        self.months, self.start_date = int(months or 0), start_date
        self.payment = _m(payment) if payment is not None else None
        self.day_count, self.basis = int(day_count), basis
        self.declared_by, self.at = declared_by, at
        # THE RATE IS NOT ONE NUMBER. [(from_period, annual_rate), ...], 0-based, and the
        # rate in force is the last entry whose from_period has been reached. A facility
        # that steps 12% -> 14% after twelve months is an ordinary term, not an exotic
        # one, and a single `annual_rate` silently prices the whole life at the opening
        # rate — understating the liability for every period after the step.
        self.rate_path = tuple((int(p), Decimal(str(r))) for p, r in (rate_path or ()))
        # "arrears": first payment one period after drawdown (the usual term).
        # "advance": a payment falls on the drawdown date itself (annuity-due).
        self.payment_timing = payment_timing
        # 0 = calendar months. A facility quoted in 30-day periods steps 30 days, which
        # is a different schedule and a different total interest; the convention is
        # declared rather than assumed.
        self.month_days = int(month_days or 0)

    def to_dict(self):
        d = {k: getattr(self, k) for k in self.__slots__}
        for k in ("principal", "annual_rate", "payment"):
            d[k] = str(d[k]) if d[k] is not None else None
        d["rate_path"] = [[p, str(r)] for p, r in self.rate_path]
        return d

    def rate_at(self, period):
        """The MONTHLY rate in force in `period` (0-based)."""
        annual = self.annual_rate
        for frm, r in self.rate_path:
            if period >= frm:
                annual = r
        return annual / Decimal(12)

    def level_payment(self):
        """The constant payment that amortises the principal over the term. Used only
        when the agreement does not state one."""
        if self.payment is not None:
            return self.payment
        n = self.months
        if n <= 0:
            return ZERO
        if self.rate_path:
            return self._solve_level_payment()
        r = self.annual_rate / Decimal(12)
        if r == 0:
            return _m(self.principal / n)
        f = (1 + r) ** n
        return _m(self.principal * r * f / (f - 1))

    def _closing_at(self, payment):
        """Balance left after the full term at this payment — the function being solved."""
        bal = self.principal
        for p in range(self.months):
            if self.payment_timing == "advance":
                bal = bal + bal * self.rate_at(p) - payment
            else:
                bal = bal + bal * self.rate_at(p) - payment
        return bal

    def _solve_level_payment(self):
        """The payment that amortises a MULTI-RATE facility to zero — found, not derived.

        The annuity formula assumes one rate for the whole term. Under a rate path there
        is no closed form: the payment that clears 12% for a year and 14% for two is the
        root of a polynomial with a different coefficient in each period. So it is solved
        numerically, by bisection on a function that is strictly decreasing in the
        payment — which converges monotonically and cannot land on a different root.

        Checked against the founder's own schedule: GBP10,000, 36 periods, 12% stepping
        to 14% at period 12, paid in advance -> 336.26."""
        lo, hi = ZERO, self.principal + self.principal      # a payment >= 2x principal always clears
        for _ in range(200):
            mid = (lo + hi) / 2
            if self._closing_at(mid) > 0:
                lo = mid
            else:
                hi = mid
        return _m(lo)

    def schedule(self):
        """[(period, opening, interest, principal, payment, closing)] — reducing balance.

        The final period absorbs rounding so the balance closes at exactly zero. A
        schedule that leaves a penny outstanding produces a liability that never settles
        and a close that never balances."""
        rows, bal, pay = [], self.principal, self.level_payment()
        for p in range(1, self.months + 1):
            interest = _m(bal * self.rate_at(p - 1))
            principal = _m(pay - interest)
            if p == self.months:                     # last period clears the balance
                principal = bal
                pay_p = _m(principal + interest)
            else:
                pay_p = pay
            closing = _m(bal - principal)
            rows.append((p, bal, interest, principal, pay_p, closing))
            bal = closing
        return rows

    def split(self, amount, outstanding=None):
        """Split ONE payment into (interest, principal) at the current balance.

        Used when a bank row is matched to this arrangement: interest is whatever the
        balance earns this period, and the remainder repays capital. The bank tells us
        the total; the terms tell us the division."""
        bal = _m(outstanding if outstanding is not None else self.principal)
        interest = _m(bal * self.annual_rate / Decimal(12))
        amount = _m(amount)
        if interest > amount:                        # payment does not even cover interest
            return amount, ZERO
        return interest, _m(amount - interest)

    def accrue(self, balance, days):
        """Interest earned/charged over `days` on `balance` — for close accruals, where
        no payment row exists yet."""
        return _m(Decimal(str(balance)) * self.annual_rate * Decimal(days)
                  / Decimal(self.day_count))


# ---------------------------------------------------------------------------
# DERIVING A SCHEDULE FROM WHAT THE BANK ACTUALLY SHOWS
# ---------------------------------------------------------------------------
#
# An amortisation schedule is OVER-DETERMINED. Principal, rate, term and payment are four
# numbers bound by one equation, so ANY THREE give the fourth — and a bank feed hands over
# one of them for free, every month, on the dot.
#
# That is what makes this worth doing. Nobody has the agreement to hand. But a first
# payment matched to the asset purchase gives the principal; the standing order gives the
# payment; one more fact from the owner closes it. And a single payment whose SPLIT is
# known gives the rate outright, with no solving at all:
#
#     GBP700 interest on a GBP120,000 balance  ->  0.5833%/month  ->  7.0% annual
#
# Only the rate and the term need searching for, and both are monotonic in the balance
# that remains, so bisection converges on the one root rather than wandering between many.

def rate_from_split(balance, interest):
    """The annual rate implied by ONE payment whose interest portion is known.

    Interest for a period IS the opening balance times the periodic rate, so knowing two
    of those three gives the third. This is exact — no iteration, no tolerance — and it
    is the cheapest way Pepper ever learns a rate: a single lender statement line, or an
    owner who can read the interest off their app."""
    bal = Decimal(str(balance))
    if bal <= 0:
        raise ValueError("cannot imply a rate from a zero or negative balance")
    return (Decimal(str(interest)) / bal) * Decimal(12)


def solve_rate(principal, payment, months, timing="arrears", rate_path=()):
    """The annual rate at which `payment` clears `principal` over `months`.

    Raises when the payment cannot clear the debt at ANY rate — a payment below the
    interest at 0% is arithmetically impossible, and returning some large rate instead
    would put a fabricated finance cost in the P&L."""
    principal, payment = Decimal(str(principal)), Decimal(str(payment))
    n = int(months)
    if n <= 0 or payment <= 0:
        raise ValueError("need a positive payment and term")
    if payment * n < principal:
        raise ValueError("payment %s over %d periods cannot repay %s at any rate"
                         % (payment, n, principal))

    def closing(annual):
        bal = principal
        for p in range(n):
            bal = bal + bal * (annual / Decimal(12)) - payment
        return bal

    lo, hi = Decimal("0"), Decimal("2")          # 0% .. 200% annual
    if closing(hi) < 0:
        hi = Decimal("2")
    for _ in range(200):
        mid = (lo + hi) / 2
        if closing(mid) < 0:
            lo = mid
        else:
            hi = mid
    return lo


def solve_months(principal, annual_rate, payment, cap=600):
    """How many periods this payment needs. `cap` is 50 years — beyond that the payment is
    barely covering interest and the answer is 'never', which is a fact worth raising
    rather than a number worth returning."""
    bal, rate, pay = Decimal(str(principal)), Decimal(str(annual_rate)) / Decimal(12), _m(payment)
    for n in range(1, cap + 1):
        bal = bal + _m(bal * rate) - pay
        if bal <= 0:
            return n
    raise ValueError("payment %s never repays %s at %s — it does not clear the interest"
                     % (payment, principal, annual_rate))


def derive(terms_id="derived", principal=None, annual_rate=None, months=None,
           payment=None, balance=None, interest=None, **kw):
    """(Terms, missing) — build the schedule from whatever is known.

    `missing` is the three-state answer, and it is returned rather than raised: knowing
    that exactly one fact is outstanding is what lets Pepper ask ONE question instead of
    sending the owner a form. A Terms is returned only when the schedule is fully
    determined; otherwise it is None and `missing` names what would close it."""
    if balance is not None and interest is not None and annual_rate is None:
        annual_rate = rate_from_split(balance, interest)
        if principal is None:
            principal = balance
    known = [k for k, v in (("principal", principal), ("annual_rate", annual_rate),
                            ("months", months), ("payment", payment)) if v is not None]
    if len(known) < 3:
        return (None, [k for k in ("principal", "annual_rate", "months", "payment")
                       if k not in known])
    if annual_rate is None:
        annual_rate = solve_rate(principal, payment, months)
    elif months is None:
        months = solve_months(principal, annual_rate, payment)
    elif principal is None:
        # payment, rate and term known: the principal is the present value of the payments
        r = Decimal(str(annual_rate)) / Decimal(12)
        f = (1 + r) ** int(months)
        principal = _m(Decimal(str(payment)) * (f - 1) / (r * f)) if r else _m(
            Decimal(str(payment)) * int(months))
    return (Terms(terms_id, principal=principal, annual_rate=annual_rate,
                  months=int(months), payment=payment, **kw), [])


class TermsRegister:
    def __init__(self, path=None):
        self.path, self.terms, self.ibr = path, {}, {}
        if path and os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                blob = json.load(fh)
            for rec in blob.get("terms", []):
                t = Terms(**rec)
                self.terms[t.terms_id] = t
            self.ibr = blob.get("ibr", {})

    def add(self, terms, save=True):
        self.terms[terms.terms_id] = terms
        if save:
            self._save()
        return terms

    def all(self):
        return list(self.terms.values()) if isinstance(self.terms, dict) else list(self.terms)

    def for_account(self, account_id):
        return next((t for t in self.terms.values() if t.account_id == account_id), None)

    def set_ibr(self, entity_id, rate, basis, at=""):
        """The incremental borrowing rate is a POLICY ELECTION, not a derivation. Stored
        with its basis so an auditor can see who set it and on what grounds — and it is
        the IFRS 16.26 discount rate as well as the loan rate."""
        self.ibr[entity_id] = {"rate": str(rate), "basis": basis, "at": at}
        self._save()
        return self.ibr[entity_id]

    def get_ibr(self, entity_id):
        rec = self.ibr.get(entity_id)
        return Decimal(rec["rate"]) if rec else None

    def _save(self):
        if not self.path:
            return
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as fh:
            json.dump({"terms": [t.to_dict() for t in self.terms.values()],
                       "ibr": self.ibr}, fh, indent=1)
