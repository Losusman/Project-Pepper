"""General expense posting — Cost of Sales, Sales & Marketing, G&A (and R&D).

One entry point posts ANY operating expense with the correct accruals treatment:

  1. FUNCTION  — the cost classifier picks the expense account
                 (cost_of_sales / r_and_d / sales_marketing / g_and_a).
  2. PREPAYMENT — the prepayment module asks whether this single payment buys
                 more than one month of service.
  3. POST (accrual) — multi-period -> Dr Prepayments / Cr Bank now, plus a monthly
                 release schedule Dr <function> / Cr Prepayments; otherwise the
                 ordinary Dr <function> / Cr Bank. Cash basis is always the latter.

Because the release lands in the SAME function account, a £120 annual G&A tool
shows £10 in G&A each month — not £120 in month one. The split is invisible to
the P&L's shape; it only fixes the timing.
"""
from decimal import Decimal, ROUND_HALF_UP

# IFRS function key -> general-ledger account (granular management view).
FN_ACCT = {"cost_of_sales": "Cost of sales", "r_and_d": "Research and development",
           "selling": "Selling and marketing", "distribution": "Distribution",
           "administrative": "Administration",
           # legacy aliases — pre-2026-06-25 learned-cache entries still resolve:
           "sales_marketing": "Selling and marketing", "g_and_a": "Administration"}


def _money(x):
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def post_expense(ledger, ppbook, *, date, vendor, signature, headline, amount,
                 currency="GBP", basis="accrual", prepay=None, client=None,
                 function=None, cc=None, rid=None, profile=None, entity=None, fcache=None,
                 semantic=None, bank="Bank"):
    """Post one expense payment. `function` may be given directly, otherwise the
    cost classifier `cc` is used (with optional `semantic` matcher). Returns a dict
    describing what was posted."""
    amount = _money(amount)
    if function is None:
        function, _src = cc.classify(rid, headline, profile or {}, entity, fcache, client, semantic=semantic)
    acct = FN_ACCT[function]

    info = {"prepay": False, "term": 1, "plan": None}
    if basis == "accrual" and prepay is not None:
        # THE HEADLINE, WHICH THIS FUNCTION ALREADY HAS AND DID NOT PASS.
        #
        # Two callers asked `identify` the same question and got different answers. The
        # pipeline asks with the narrative and reads "ANNUAL PREMIUM" as twelve months;
        # this asked without it, got prepay=False, and returned an expense dict — so the
        # pipeline entered its prepaid branch and then hit KeyError: 'schedule_id' on the
        # result. It surfaced the moment the prepayment path ran for the first time,
        # because until today it never ran at all.
        info = prepay.identify(signature, vendor, amount, currency, client,
                               headline=headline)

    if info["prepay"]:
        ledger.post(date, "%s — %s (prepaid %d mo)" % (vendor, headline, info["term"]),
                    ("Prepayments", amount, "dr"), (bank, amount, "cr"))
        sched = ppbook.open(date, vendor, acct, amount, info["term"], info.get("plan", ""))
        return {"mode": "prepaid", "function": function, "account": acct,
                "term": info["term"], "monthly": _money(amount / info["term"]),
                "plan": info.get("plan"), "schedule_id": sched["id"]}

    ledger.post(date, "%s — %s" % (vendor, headline),
                (acct, amount, "dr"), (bank, amount, "cr"))
    return {"mode": "expense", "function": function, "account": acct, "term": 1}


def run_releases(ledger, ppbook, upto_month):
    """Post every prepayment release due up to and including upto_month (YYYY-MM).
    Deterministic — reads the schedule, posts Dr <function> / Cr Prepayments, no API."""
    posted = []
    for sched, rel in list(ppbook.due(upto_month)):
        amt = _money(rel["amount"])
        ledger.post(rel["month"] + "-28", "Release %s — %s" % (sched["id"], sched["vendor"]),
                    (rel["account"], amt, "dr"), ("Prepayments", amt, "cr"))
        ppbook.mark(rel)
        posted.append((sched["vendor"], rel["month"], amt, rel["account"]))
    return posted
