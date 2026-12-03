"""T-ACCOUNTS — opening, what moved and why, closing.

A balance is not an answer. "PPE: 2,036,054.62" tells a reader nothing about whether the
business bought something, revalued it, impaired it or sold half of it, and those are the
only questions anybody actually asks of a fixed-asset balance. IAS 16.73(e),
IAS 38.118(e) and IAS 40.76 all require the same thing and all for the same reason: a
RECONCILIATION from opening to closing, with each movement shown separately.

    T-Account (Property, Plant and Equipment)
      Opening NBV      1,240,000
                          Addition        320,000
                          Depreciation    (48,000)
                          Revaluation      12,000
                          Impairment      (30,000)
                          Transfer         (9,000)
                          Disposal NBV    (24,000)
      Closing          1,461,000

THE MOVEMENTS ARE TYPED BY WHAT CAUSED THEM, NOT BY THEIR NARRATIVE

Every journal entry in this ledger is attributed to a decision (`did`), and every decision
records the ROUTE that produced it — `disposal`, `lease_payment`, `transfer`, `close_tick`.
So a movement's type is looked up, never inferred from words. Reading narrative text would
mean "DISPOSAL OF OFFICE FURNITURE" and "FURNITURE PURCHASE — DISPOSAL BIN" are the same
evidence, and one of them is an addition.

The one place that needs a second look is the close tick, because a single route posts
depreciation, lease interest, amortisation and deferred-revenue releases. Those are told
apart by the schedule SOURCE, which the tick writes into its own narrative — a format this
codebase controls.

UNCLASSIFIED IS A LINE, NOT A SILENCE

A route with no mapping lands in UNCLASSIFIED and shows on the face of the T-account. It
is tempting to bucket it as "other movements" and let the schedule balance; that hides
exactly the thing worth seeing, which is that the books are doing something nobody has
described. The reconciliation still ties — it has to — but the untyped amount is visible.

THE CHECK THAT MAKES IT REAL

    opening + every movement == closing == the general ledger balance

If those disagree the note is decorative. Nothing here re-derives a balance: the movements
are the journal, summed.
"""
from decimal import Decimal

ZERO = Decimal("0.00")

# The movement vocabulary, in the order a note presents them.
OPENING = "opening"
ADDITION = "addition"
DEPRECIATION = "depreciation"
AMORTISATION = "amortisation"
INTEREST = "interest"
PAYMENT = "payment"
SETTLEMENT = "settlement"
REVALUATION = "revaluation"
FAIR_VALUE = "fair_value"
IMPAIRMENT = "impairment"
IMPAIRMENT_REVERSAL = "impairment_reversal"
TRANSFER = "transfer"
DISPOSAL = "disposal"
RELEASE = "release"
UNCLASSIFIED = "unclassified"

ORDER = (ADDITION, DEPRECIATION, AMORTISATION, INTEREST, PAYMENT, SETTLEMENT,
         REVALUATION, FAIR_VALUE, IMPAIRMENT, IMPAIRMENT_REVERSAL, TRANSFER,
         DISPOSAL, RELEASE, UNCLASSIFIED)

# decision route -> movement. Anything absent is UNCLASSIFIED and says so.
ROUTE = {
    # the position brought forward at onboarding — a movement note that omitted it
    # would open every register at zero and show the whole balance as additions
    "opening_balance": OPENING,
    "purchase": ADDITION,
    "capitalise": ADDITION,
    "capitalise_intangible": ADDITION,
    "contract": ADDITION,
    "prepaid": ADDITION,
    "expense": SETTLEMENT,
    "lease_expense": SETTLEMENT,       # IFRS for SMEs 20.15: a lease payment, expensed
    "refund": SETTLEMENT,
    "revenue_payout": SETTLEMENT,
    "suspense": UNCLASSIFIED,          # parked ON PURPOSE — it must SHOW as unresolved
    # Parked for a CONTRACT TERM. The payment is understood and cannot be
    # recognised until somebody supplies the term, so it is unresolved in exactly
    # the way suspense is - and hiding it in a caption would state a treatment the
    # engine has explicitly declined to choose.
    "ask_contract_terms": UNCLASSIFIED,
    # Parked as an INVESTMENT question. Money to a broker either bought a financial
    # asset or paid somebody who happens to be one, and the two are an addition and an
    # expense respectively — opposite sides of the statements. Unresolved until asked,
    # and a caption here would state the treatment the engine has just declined to pick.
    "ask_investment": UNCLASSIFIED,
    "suspense_resolved": TRANSFER,
    "reversal": TRANSFER,              # unwinds a prior movement; never a new addition
    "close_step": TRANSFER,
    "invoice_open": ADDITION,
    "lease_commencement": ADDITION,
    "lender_statement": ADDITION,
    "disposal": DISPOSAL,
    "lease_termination": DISPOSAL,
    "transfer": TRANSFER,
    "transfer_in_transit": TRANSFER,
    "lease_payment": PAYMENT,
    "mortgage_repayment": PAYMENT,
    "settle": SETTLEMENT,
    "customer_receipt": SETTLEMENT,
    # an invoice we ISSUE adds to what customers owe; no cash moves until they pay
    "customer_invoice": ADDITION,
    # CASH HELD AGAINST A CUSTOMER. The money arrived, so it is a movement like any other
    # receipt; what is pending is which obligation it answers, not whether it happened.
    "unapplied_receipt": SETTLEMENT,
    # And the answer: the held cash moves to the invoice, to revenue or to an advance.
    # No cash moves a second time, so it is a transfer between captions.
    "receipt_applied": TRANSFER,
    # IAS 2. Buying stock ADDS to an asset; selling it SETTLES that asset into the P&L.
    # Both are real movements in the inventory register and neither may fall through to
    # UNCLASSIFIED — an unmapped route silently drops out of the cash flow statement, and
    # a stock purchase is one of the largest operating outflows a trading company makes.
    "inventory_purchase": ADDITION,
    "cost_of_sales": SETTLEMENT,
    # A cost recognised in the P&L whose CAPTION is still open. The money moved, so it is
    # a settlement like any other expense; only the reporting line is pending.
    "expense_review": SETTLEMENT,
    # And the answer, when it arrives: value moves from the holding account to the real
    # caption. No cash, so it is a transfer between captions, never a second expense.
    "cost_allocation": TRANSFER,
    "revaluation": REVALUATION,
    "fair_value": FAIR_VALUE,
    "impairment": IMPAIRMENT,
    "impairment_reversal": IMPAIRMENT_REVERSAL,
    # routes added with their modules (2026-09-30/10-01)
    "employee_benefit": SETTLEMENT,
    "employee_benefit_accrual": ADDITION,
    "employee_benefit_declared": ADDITION,
    "agency_sale": ADDITION,
    "agency_commission": ADDITION,
    "agency_settlement": SETTLEMENT,
    "refund_granted": ADDITION,
    "refund_settled": SETTLEMENT,
    "client_money": SETTLEMENT,
    "inventory_cost": ADDITION,
    "hire_purchase": ADDITION,                # the asset and the liability, on recognition
    "hire_purchase_payment": PAYMENT,
    "hire_purchase_interest": INTEREST,
    "fx_retranslation": REVALUATION,
    "processor_conversion": REVALUATION,     # units the processor converted: fee + exchange
    "revenue_role": TRANSFER,
}

# schedule source prefix -> movement, for legs the close tick posts. One route covers
# depreciation, interest, amortisation and revenue release, so the route alone is not
# enough to tell them apart.
TICK_SOURCE = {
    "dep": DEPRECIATION,
    "leasedep": DEPRECIATION,
    "amort": AMORTISATION,
    "leaseint": INTEREST,
    "defrev": RELEASE,
    "rev": RELEASE,
    "prepay": RELEASE,
}


# The controls a standard requires a movement note for, by name.
NOTED = ("PPE", "Accumulated depreciation", "Investment property",
         "Intangible assets", "Accumulated amortisation",
         "Right-of-use assets", "Accumulated depreciation — ROU",
         "Lease liabilities (non-current)", "CWIP", "Impairment loss",
         "Loans (non-current)", "Mortgage payable", "Revenue")


def classify(route, narrative="", extra_routes=None):
    """(movement, why) for one journal entry.

     comes from the domain registry: each domain declares the movement type
    for the routes it emits, so a new domain classifies its own postings instead of
    needing an edit to the table below."""
    n = str(narrative or "")
    if n.startswith("[tick:"):
        src = n[6:].split(":", 1)[0].split("]", 1)[0]
        if src in TICK_SOURCE:
            return (TICK_SOURCE[src], "schedule source %r" % src)
        return (UNCLASSIFIED, "tick from an unmapped schedule %r" % src)
    if extra_routes and route in extra_routes:
        return (extra_routes[route], "domain route %r" % route)
    if route in ROUTE:
        return (ROUTE[route], "route %r" % route)
    return (UNCLASSIFIED, "route %r has no movement mapping" % route)


def _signed(line, account):
    """The signed effect of one journal line on `account`, in ledger terms: a debit is
    positive. Presentation flips it later for liabilities and income; the reconciliation
    itself stays in one convention so the arithmetic cannot drift."""
    acct, amount, side = line[0], Decimal(str(line[1])), line[2]
    if acct != account:
        return ZERO
    return amount if side == "dr" else -amount


def t_account(entries, routes, account, since="", until="", extra_routes=None):
    """The reconciliation for ONE account.

    `entries` is the journal as [{date, narrative, lines, did}]; `routes` maps decision id
    to route. Returns {opening, movements, closing, order, unclassified_detail}.

    Everything before `since` is OPENING — including entries with no date sense, because a
    balance carried forward is still a balance. Movements are only what happened inside the
    window, which is what makes the note a period note rather than a running total."""
    since, until = str(since or "")[:10], str(until or "")[:10]
    opening, movements, detail = ZERO, {}, []
    for e in entries:
        d = str(e.get("date", ""))[:10]
        delta = sum((_signed(l, account) for l in e.get("lines", [])), ZERO)
        if delta == 0:
            continue
        if since and d < since:
            opening += delta
            continue
        if until and d > until:
            continue
        mv, why = classify(routes.get(e.get("did"), ""), e.get("narrative", ""),
                           extra_routes)
        movements[mv] = movements.get(mv, ZERO) + delta
        if mv == UNCLASSIFIED:
            detail.append({"date": d, "narrative": str(e.get("narrative", ""))[:60],
                           "amount": str(delta), "why": why})
    closing = opening + sum(movements.values(), ZERO)
    return {"account": account, "opening": opening, "movements": movements,
            "closing": closing,
            "order": [m for m in ORDER if m in movements],
            "unclassified_detail": detail}


def reconciles(t, ledger_balance):
    """(ok, detail) — opening + movements == closing == the GL.

    The whole point of the note. A reconciliation that does not tie to the ledger is a
    story about the books rather than a reading of them."""
    total = t["opening"] + sum(t["movements"].values(), ZERO)
    if total != t["closing"]:
        return (False, "opening + movements = %s but closing = %s"
                % (total, t["closing"]))
    if Decimal(str(ledger_balance)) != t["closing"]:
        return (False, "closing %s does not tie to the ledger balance %s"
                % (t["closing"], ledger_balance))
    return (True, "opening %s + %d movements = closing %s, tied to the ledger"
            % (t["opening"], len(t["movements"]), t["closing"]))


def present(t, family="asset"):
    """Flip a credit-natured account so the note reads the way a reader expects.

    The reconciliation is computed in ONE convention — debit positive — because mixing
    conventions inside the arithmetic is how a movement schedule silently stops adding up.
    Presentation is a separate step: a lease liability of 13,867.37 is shown as a positive
    amount owed with payments in brackets, not as a negative asset."""
    flip = -1 if family in ("liability", "equity", "income") else 1
    out = dict(t)
    out["family"] = family
    out["opening"] = t["opening"] * flip
    out["closing"] = t["closing"] * flip
    out["movements"] = {k: v * flip for k, v in t["movements"].items()}
    return out



def render(t, width=64, family=None):
    """The T-account as text, in the founder's own shape."""
    if family:
        t = present(t, family)
    out = ["T-Account (%s)" % t["account"], "-" * width]
    out.append("  %-28s %14s" % ("Opening", t["opening"]))
    for mv in t["order"]:
        amt = t["movements"][mv]
        shown = ("(%s)" % -amt) if amt < 0 else str(amt)
        out.append("  %-28s %14s" % ("    " + mv.replace("_", " ").title(), shown))
    out.append("  %-28s %14s" % ("Closing", t["closing"]))
    return "\n".join(out)
