"""DASHBOARD DATA SERVICE — the numbers behind the tiles.

    cash()        what is in the bank now, and the line behind it
    cash_flow()   IAS 7, and the net burn the tile shows
    forecast()    runway, from measured burn — never from a target
    opex()        spend, accrual or cash basis
    revenue()     earned or collected, and they are DIFFERENT numbers

ONE SELECTOR RUNS THROUGH ALL OF THEM: basis.

    ACCRUAL   what was EARNED and INCURRED in the period. The books.
    CASH      what was RECEIVED and PAID in the period.

For a SaaS business selling annual plans these differ enormously and both are correct
answers to different questions. Twelve thousand collected in January is 12,000 of cash
basis revenue and 1,000 of accrual revenue, and a dashboard that shows one while labelling
it the other will get a funding round wrong. So the basis is never implicit: every figure
this module returns carries the basis that produced it.

WHY CASH-BASIS REVENUE IS NOT "REVENUE MINUS DEFERRALS"

It is money received from customers, read off the cash flow classification — the same
`CUSTOMER_CASH` rows IAS 7 uses. Deriving it by adjusting the accrual figure would mean
maintaining a second definition that has to keep agreeing with the first.

WHAT THIS MODULE DOES NOT DO

It does not post, and it does not decide anything. Every number is read from the ledger,
the journal or the IAS 7 classification. A dashboard that computes its own version of a
balance is a second set of books with a nicer font.
"""
from decimal import Decimal

from .agents import immune_system as imm
from .ledger import cashflow as cf
from .ledger import expense_nature as xn

ZERO = Decimal("0.00")
ACCRUAL, CASH = "accrual", "cash"


def _months(start, end):
    """Whole months spanned, at least one — the denominator for a monthly average."""
    try:
        ys, ms = int(start[:4]), int(start[5:7])
        ye, me = int(end[:4]), int(end[5:7])
        return max(1, (ye - ys) * 12 + (me - ms) + 1)
    except Exception:
        return 1


def _baseline(vals, multiple=None, sigma=None, min_n=None):
    """What is normal for a series. SAME MATHS AS THE IMMUNE SYSTEM, DIFFERENT DIAL.

    The statistic is shared on purpose - median, mean, population sigma, and a minimum
    sample count so a short history cannot manufacture an outlier. One definition of the
    arithmetic, not two that agree until they do not.

    THE THRESHOLDS ARE NOT SHARED, AND THAT IS THE POINT.

    The immune system guards a SINGLE TRANSACTION against a vendor's history, so it is
    deliberately blunt: 4x the median AND mean + 3 sigma. That is right for catching a
    25-pound supplier billing 2,500, and useless for a series. Measured on a real flow -
    PAYE running 10,000 a month, then 15,000 - the immune floor lands at 40,200 and the
    spike passes as normal.

    A period series is a different question. 15,000 against a 10,000 flow is a 50 per cent
    shift, which is exactly the thing a founder wants pointed at, and it is nowhere near
    4x. So the dial belongs to the caller, defaults are the immune system's, and the
    series-level numbers are a judgement the founder makes rather than one this function
    smuggles in.

    -> {n, median, mean, sigma, floor, ceiling} or None when the history is too short."""
    from statistics import mean, median, pstdev
    multiple = imm.AMOUNT_MULTIPLE if multiple is None else multiple
    sigma = imm.SIGMA if sigma is None else sigma
    min_n = imm.AMOUNT_MIN_N if min_n is None else min_n
    if len(vals) < min_n:
        return None
    med, mu = median(vals), mean(vals)
    sd = pstdev(vals)
    return {"n": len(vals), "median": med, "mean": mu, "sigma": sd,
            # BOTH gates, as the immune system requires - either alone fires on noise
            "floor": max(multiple * med, mu + sigma * sd),
            # a series can also be unusually LOW, which a per-transaction check never
            # needed to care about: revenue that stops is the most important spotlight
            # there is, and it is invisible to any rule that only looks upward
            "ceiling": min(med / multiple if multiple else med, mu - sigma * sd)}


class Dashboard(object):
    """Reads one entity. Construct per request; it holds no state of its own."""

    def __init__(self, pepper, policy=None, registered=None):
        self.p = pepper
        self.policy = policy or cf.DEFAULT_POLICY
        self.registered = registered if registered is not None \
            else list(getattr(pepper, "accounts", None).cash_gls()
                      if getattr(pepper, "accounts", None) else [])

    # ---- the shared spine ----------------------------------------------
    def _decisions(self):
        return list(self.p._decisions()) if hasattr(self.p, "_decisions") else []

    def _entries(self):
        return self.p.journal_records() if hasattr(self.p, "journal_records") else []

    def _rows(self, start, end):
        """Cash movements, IAS 7-classified. Every cash-basis figure comes from here, so
        the dashboard and the statement of cash flows cannot disagree."""
        cash = cf.cash_accounts(getattr(self.p.ledger, "coa", {}), self.registered)
        return cf.classify(self._entries(), self._decisions(),
                           self.p.registry, cash, self.policy, start, end)

    # ---- 1. cash --------------------------------------------------------
    def cash(self, as_of=""):
        """Cash and cash equivalents, per account and total (IAS 7.45)."""
        cash = cf.cash_accounts(getattr(self.p.ledger, "coa", {}), self.registered)
        per = {a: Decimal(str(self.p.ledger.balance(a))) for a in sorted(cash)}
        return {"as_of": as_of, "basis": CASH, "accounts": per,
                "total": sum(per.values(), ZERO)}

    # ---- 2. cash flow ---------------------------------------------------
    def cash_flow(self, start, end):
        """The IAS 7 statement, plus the two figures a dashboard tile wants."""
        stmt = cf.statement(self.p.ledger, self._entries(), self._decisions(),
                            self.p.registry,
                            start, end, self.policy, self.registered)
        rows = self._rows(start, end)
        inflow = sum((r["amount"] for r in rows
                      if r["amount"] > 0 and r["activity"] != cf.NOT_A_FLOW), ZERO)
        outflow = sum((r["amount"] for r in rows
                       if r["amount"] < 0 and r["activity"] != cf.NOT_A_FLOW), ZERO)
        return {"statement": stmt,
                "gross_in": inflow, "gross_out": outflow,
                "net": stmt["net_increase"],
                # GROSS burn is money out; NET burn is money out less money in. The tiles
                # show both because they answer different questions, and a single "burn"
                # that quietly means one of them is how a runway gets misread.
                "gross_burn": -outflow,
                "net_burn": -(inflow + outflow)}

    # ---- 3. forecast ----------------------------------------------------
    def forecast(self, start, end, horizon_months=12):
        """Runway from MEASURED burn.

        Deliberately arithmetic and dull: average net burn over the period, projected flat.
        No growth curve, because a projection that bends is a forecast about the business
        and this module is not entitled to one — the founder's plan is, and it is not in
        the ledger.

        `runway_months` is None when the entity is cash-generative. Reporting a large
        number there would be answering a question nobody asked; None means 'not burning'."""
        flow = self.cash_flow(start, end)
        months = _months(start, end)
        burn = flow["net_burn"] / months
        held = self.cash()["total"]
        runway = None
        if burn > 0:
            runway = (held / burn).quantize(Decimal("0.1"))
        proj, bal = [], held
        for i in range(1, int(horizon_months) + 1):
            bal = bal - burn
            proj.append({"month": i, "cash": bal.quantize(Decimal("0.01"))})
        return {"basis": CASH, "months_measured": months,
                "monthly_net_burn": burn.quantize(Decimal("0.01")),
                "cash_now": held, "runway_months": runway,
                "projection": proj,
                "caveat": "flat projection of measured burn; contains no growth assumption"}

    # ---- 4. operating expense -------------------------------------------
    def opex(self, start, end, basis=ACCRUAL):
        """Spend. ACCRUAL reads the P&L; CASH reads what actually left the bank."""
        if basis == CASH:
            rows = [r for r in self._rows(start, end)
                    if r["activity"] == cf.OPERATING and r["amount"] < 0]
            by = {}
            for r in rows:
                by[r["event"] or "UNKNOWN"] = by.get(r["event"] or "UNKNOWN", ZERO) \
                    + (-r["amount"])
            # BY NATURE, NOT BY ACCOUNT NAME (IAS 1.104). A bar reading "Cost of sales
            # 367,933.06" restates the caption it sits under; "Hosting and
            # infrastructure" and "Travel and accommodation" are what the money was
            # actually spent on, which is the question a spend chart is asked.
            cats = xn.group([(-r["amount"], "", r.get("archetype") or "",
                              r.get("desc") or r.get("event") or "")
                             for r in rows])
            return {"basis": CASH, "period": {"start": start, "end": end},
                    "total": sum(by.values(), ZERO),
                    "by_caption": dict(sorted(by.items())),
                    "by_category": cats}
        by = {}
        for acct, kind in (getattr(self.p.ledger, "coa", {}) or {}).items():
            if kind != "expense":
                continue
            bal = Decimal(str(self.p.ledger.balance(acct)))
            if bal != 0:
                by[acct] = bal
        # On the accrual basis the account IS the strongest signal and there is no
        # narrative to read — `categorise` takes the account and stops at the first rung.
        cats = xn.group([(bal, acct, "", "") for acct, bal in by.items()])
        return {"basis": ACCRUAL, "period": {"start": start, "end": end},
                "total": sum(by.values(), ZERO), "by_caption": dict(sorted(by.items())),
                "by_category": cats}

    # ---- 5. revenue ------------------------------------------------------
    def revenue(self, start, end, basis=ACCRUAL):
        """Earned (accrual) or collected (cash). They are different numbers and the
        difference is the whole point of deferred revenue.

        The cash figure is read from the same CUSTOMER_CASH rows IAS 7 classifies, not by
        adjusting the accrual figure — one definition, not two that must agree."""
        if basis == CASH:
            rows = [r for r in self._rows(start, end)
                    if r["activity"] == cf.OPERATING and r["amount"] > 0
                    and r["archetype"] == "CUSTOMER_CASH"]
            return {"basis": CASH, "period": {"start": start, "end": end},
                    "total": sum((r["amount"] for r in rows), ZERO),
                    "rows": len(rows)}
        earned = -Decimal(str(self.p.ledger.balance("Revenue")))   # income: credit balance
        coa = getattr(self.p.ledger, "coa", {})

        def liability(name):
            return -Decimal(str(self.p.ledger.balance(name))) if name in coa else ZERO

        # BOTH CONTRACT LIABILITIES, because the tile answers "how much have customers
        # paid for that we have not earned yet" and prepaid credit is exactly that. It
        # lives in its own account only so the temporal register can still be checked
        # against the time-based half; a reader of this tile does not care which is which.
        deferred = liability("Deferred revenue") + liability("Contract liability — credits")
        return {"basis": ACCRUAL, "period": {"start": start, "end": end},
                "total": earned,
                # shown beside it because a reader comparing the two tiles will otherwise
                # assume the gap is an error
                "deferred_balance": deferred}

    # ---- FOUNDATION FOR SPOTLIGHT ----------------------------------------
    def series(self, start, end, dimension="event"):
        """Monthly buckets for any dimension. -> {key: [{month, amount, n}]}

        TWO THINGS NEED THIS, WHICH IS WHY IT IS ONE THING.

        The dashboard tiles are sparklines - cash, spend and revenue all draw a bar per
        month. And spotlight compares a period against what is normal for that series,
        which is the same buckets read a different way.

        WHAT SPOTLIGHT IS, IN LEVELS

          1. per counterparty, per transaction   EXISTS - agents/immune_system.py already
             flags "this is 9.9x this vendor's median", which is the 25-dollar supplier
             billing 2,500.
          2. per series, per period              THIS. "Transfers run at 10k a month and
             this one is 15k" is not a fact about a counterparty; it is a fact about a
             flow over time, and no per-transaction history can see it.
          3. cross-series                        later. "Spend rose while headcount did
             not", which needs a second dimension to hold against.

        `dimension` is what makes the levels composable: event, archetype or activity
        today, counterparty when the mesh is warm."""
        rows = self._rows(start, end)
        keyfn = {"event": lambda r: r["event"] or r["route"] or "UNKNOWN",
                 "archetype": lambda r: r["archetype"] or "UNCLASSIFIED",
                 "activity": lambda r: r["activity"]}.get(dimension)
        if keyfn is None:
            raise ValueError("unknown dimension %r" % dimension)
        out = {}
        for r in rows:
            month = (r["date"] or "")[:7]
            slot = out.setdefault(keyfn(r), {})
            cell = slot.setdefault(month, {"month": month, "amount": ZERO, "n": 0})
            cell["amount"] += r["amount"]
            cell["n"] += 1
        return {k: [v[m] for m in sorted(v)] for k, v in sorted(out.items())}

    def baseline(self, values, multiple=None, sigma=None, min_n=None):
        """What is normal for a series, using the SAME statistic the immune system uses.

        Deliberately not a second definition. The immune system already decides what
        "unusual" means for a counterparty - median x multiple AND mean + n sigma, with a
        minimum sample count so a short history cannot manufacture an outlier. Spotlight
        must answer to the same rule or the product will tell a user two different stories
        about the same number, and this codebase has already paid once for three
        implementations of an idea that agreed until they did not.

        -> {n, median, mean, sigma, floor} or None when there is not enough history."""
        return _baseline([float(v) for v in values], multiple, sigma, min_n)

    # ---- the whole panel -------------------------------------------------
    def snapshot(self, start, end, basis=ACCRUAL, horizon_months=12):
        """Everything the dashboard renders, in one read."""
        return {"period": {"start": start, "end": end}, "basis": basis,
                "cash": self.cash(end),
                "cash_flow": self.cash_flow(start, end),
                "forecast": self.forecast(start, end, horizon_months),
                "opex": self.opex(start, end, basis),
                "revenue": self.revenue(start, end, basis)}
