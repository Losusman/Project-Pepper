"""LOANS — a borrowing is a CONTRACT that emits transactions, not a transaction.

WHAT THIS IS

A loan node is `Terms` (principal, rate path, term) plus the two questions a bank row can
ask of it: "did this inflow draw the facility down?" and "how does this outflow divide
between interest and capital?". The amortisation schedule itself lives in the Temporal
Register, which already ticks at close and already posts through the attributed,
hash-chained ledger — so the accrual clock is not a second subsystem, it is the one that
exists being given something to count.

NO SHADOW BALANCES

The outstanding principal and the accrued interest are GL balances. They are read from
the ledger, never mirrored here. A node that carried its own copy would drift from the
books the first time a payment was reversed, and the drift would be invisible: both
numbers would look reasonable and only their difference would be wrong.

WHY A DRAWDOWN NEEDS EVIDENCE

The obvious rule — "bank inflow -> Dr Bank, Cr Loan payable" — cannot be run as written.
To a bank feed, a GBP10,000 customer prepayment, a VAT refund, a director's loan and a
term facility are the same row. Booked as debt, revenue disappears into a liability; the
trial balance still balances and nothing in the accounts looks wrong.

So drawdown follows the same evidence ladder as transfers, and for the same reason:

  DECLARED   the owner declared this facility (principal, rate, term). An inflow
             matching the declared principal, on or after the declared start, draws it.
  NAMED      the description names a lender that a declared facility identifies, and the
             amount matches its principal.
  none       park it. A loan is never inferred from the SIZE of a receipt.

The asymmetry is deliberate: failing to recognise a loan leaves cash in suspense, which
is visible and fixable. Wrongly recognising one hides turnover as borrowing, which is
neither.
"""
from decimal import Decimal

ZERO = Decimal("0.00")
TOLERANCE = Decimal("0.01")          # a drawdown must match the declared principal exactly

DECLARED, NAMED, NONE = "DECLARED", "NAMED", "NONE"

# The four journal templates, held here so no model ever composes one. Each names the
# paragraph that authorises it; `basis` on a posting is machine-checkable, never prose.
TEMPLATES = {
    "LOAN_DRAWDOWN":  ("Bank", "Loans (non-current)", "IFRS 9.5.1.1 initial recognition"),
    "LOAN_ACCRUAL":   ("Interest expense", "Accrued interest", "IAS 1.27 accrual basis"),
    "LOAN_REPAYMENT": ("Loans (non-current)", "Bank", "settlement"),
    "LOAN_ADVANCE":   ("Loan receivable", "Bank", "IFRS 9.5.1.1 (lender side)"),
    "MORTGAGE_REPAYMENT": ("Mortgage payable", "Bank", "settlement"),
}


def drawdown_evidence(txn, terms_register, accounts=None):
    """(tier, terms) — is this inflow the drawdown of a DECLARED facility?

    Returns (NONE, None) unless a declared facility explains it. Amount must match the
    declared principal: a facility drawn in tranches is a different arrangement and is
    declared as such, rather than inferred from a part payment."""
    if getattr(txn, "direction", "") != "inflow":
        return (NONE, None)
    amount = Decimal(str(getattr(txn, "magnitude", 0) or 0))
    desc = str(getattr(txn, "description", "") or "").lower()
    for t in terms_register.all():
        if t.kind not in ("loan", "facility"):
            continue
        if abs(t.principal - amount) > TOLERANCE:
            continue
        if t.start_date and str(getattr(txn, "date", ""))[:10] < str(t.start_date)[:10]:
            continue                       # money cannot be drawn before the facility exists
        if t.account_id and t.account_id == getattr(txn, "account_id", ""):
            return (DECLARED, t)
        lender = str(getattr(t, "basis", "") or "").lower()
        if lender and lender in desc:
            return (NAMED, t)
        return (DECLARED, t)               # declared principal + date, no contrary evidence
    return (NONE, None)


def outstanding(ledger, control="Loans (non-current)"):
    """What is still owed, from the BOOKS. A liability is held as a credit balance."""
    return -ledger.balance(control) if control in ledger.coa else ZERO


def accrued(ledger, control="Accrued interest"):
    return -ledger.balance(control) if control in ledger.coa else ZERO


def settle(amount, ledger, terms=None, accrual_control="Accrued interest"):
    """Split ONE repayment into (interest, principal, from_accrual).

    Interest comes out of the ACCRUED BALANCE first, not out of the rate. The rate says
    what interest ought to be; the accrual says what has actually been charged to the
    P&L and is sitting on the balance sheet waiting to be paid. Paying it off against a
    freshly computed rate figure would leave the accrual permanently non-zero — interest
    expensed twice and a liability that never clears.

    Only when nothing has been accrued (the first payment, or an arrangement Pepper was
    told about after it started) does the rate stand in, and the caller is told which
    happened so the decision record can say so."""
    amount = Decimal(str(amount))
    have = accrued(ledger, accrual_control)
    if have > 0:
        interest = min(have, amount)
        return (interest, amount - interest, True)
    if terms is None:
        return (ZERO, amount, False)                # no terms: all capital, nothing invented
    interest, principal = terms.split(amount, outstanding=outstanding(ledger))
    return (interest, principal, False)


def schedule_legs(terms, control="Loans (non-current)", accrual="Accrued interest"):
    """The accrual schedule as Temporal Register legs — one interest charge per period.

    Only the INTEREST is scheduled. Capital repayment is not a scheduled event: it
    happens when money actually moves, and posting it on a calendar would create a
    repayment the bank never made."""
    legs = []
    for period, opening, interest, _principal, _pay, closing in terms.schedule():
        if interest == 0:
            continue
        legs.append({"period": period, "amount": str(interest),
                     "dr": "Interest expense", "cr": accrual,
                     "basis": "IAS 1.27 | %s @ %s" % (terms.terms_id,
                                                      terms.rate_at(period - 1) * 12),
                     "narrative": "interest accrued period %d on %s" % (period, opening)})
    return legs


# ---------------------------------------------------------------------------
# THE FIRST PAYMENT — where a schedule comes from when nobody has the agreement
# ---------------------------------------------------------------------------

def principal_from_purchase(cost, deposit="0", fees="0"):
    """What was actually FINANCED: the asset's cost, less anything paid up front.

    A first mortgage or hire-purchase payment is the one moment the principal is
    knowable without the agreement, because the asset was recognised days earlier and the
    borrowing is what was left after the deposit. Take the deposit out or the schedule
    over-states the debt for its whole life — and the error compounds, because every
    period's interest is computed on a balance that was wrong from the start.

    Fees rolled INTO the facility are added: they are borrowed too, whatever they were
    for."""
    return (Decimal(str(cost)) - Decimal(str(deposit or 0))
            + Decimal(str(fees or 0)))


def is_first_payment(txn, prior_rows):
    """Is this the FIRST of a series, or one of many?

    A recurring payment with no earlier sibling is an inception; one with siblings means
    the contract has been running and the books are missing everything before it. The two
    need different handling, and telling them apart is a lookback, not a question."""
    amt = Decimal(str(getattr(txn, "magnitude", 0) or 0))
    date = str(getattr(txn, "date", ""))[:10]
    for r in prior_rows or ():
        if str(getattr(r, "date", ""))[:10] >= date:
            continue
        if abs(Decimal(str(getattr(r, "magnitude", 0) or 0)) - amt) <= TOLERANCE:
            return False
    return True
