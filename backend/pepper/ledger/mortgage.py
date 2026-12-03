"""MORTGAGE STATEMENTS — reading the lender's account, not the bank's.

A mortgage has its own statement and its own purpose. It is the AUTHORITY for what is
owed: it shows the advance drawn and paid straight to the vendor, the interest charged
each month, the repayment arriving from the current account, and whatever else the lender
decides to put on it. The bank statement only ever shows the money that actually moved.

Three of those rows are the spine, and only ONE of them is cash:

    ADVANCE      the debt is created and the money goes to the vendor. The business bank
                 account never sees it.
    INTEREST     the lender charges it. No cash moves; the debt simply grows.
    REPAYMENT    the only cash event, and the other half of a payment leaving the bank.

WHY THE NON-CASH ROWS MATTER MOST

An engine watching only the bank feed sees a monthly payment and nothing else. It cannot
know how much of it was interest, it never sees the debt, and it never sees the asset that
the advance bought. The books balance and the business appears to own nothing and owe
nothing while paying a lender every month.

THE FEES ARE WHERE IT GOES WRONG

Lenders put everything on these statements: arrangement and product fees, valuation fees,
escrow funding and disbursements, arrears charges, early repayment charges. They arrive
next to an asset purchase and in a narrative that names the property, so a system that
capitalises by proximity attaches them to the asset. IAS 16.16(b) admits only costs of
bringing THE ASSET to working condition, and a fee paid to borrow money does nothing to
the asset — the building is in the same condition however it was funded.

So the default here is EXPENSE, never ATTACH, and anything unrecognised is parked as a
question rather than defaulted into either.

ESCROW IS NOT AN EXPENSE

Money in an escrow or impound account is still the entity's money, held by a third party
against future property tax and insurance. Funding it is a PREPAYMENT — an asset — and it
becomes an expense only when the lender disburses it and the underlying cost is actually
incurred. Expensing it on funding overstates costs in one period, understates them in
another, and hides an asset the entity owns the whole time.
"""
import re
from decimal import Decimal

ZERO = Decimal("0.00")

# event -> (what it means, is it cash?)
ADVANCE = "MORTGAGE_ADVANCE"
INTEREST = "MORTGAGE_INTEREST"
REPAYMENT = "MORTGAGE_REPAYMENT"
FEE = "MORTGAGE_FEE"
ESCROW_IN = "ESCROW_FUNDED"
ESCROW_OUT = "ESCROW_DISBURSED"
INSURANCE = "MORTGAGE_INSURANCE"
CHARGE = "ARREARS_CHARGE"
REDEMPTION = "MORTGAGE_REDEEMED"
UNKNOWN = "UNKNOWN"

# Narrative patterns, most specific first. Deterministic and ordered, so the same
# statement always reads the same way — a lender's wording is stable, and where it is not,
# UNKNOWN is the honest answer rather than the nearest guess.
PATTERNS = (
    (ADVANCE,     r"\b(advance drawn|advance paid|drawdown|funds released|initial advance)\b"),
    (REDEMPTION,  r"\b(redemption|redeemed|final settlement|account closed|loan repaid in full)\b"),
    (ESCROW_OUT,  r"\b(escrow|impound)\b.{0,24}\b(disburs\w*|paid|payment out|released|withdrawal)\b"),
    (ESCROW_IN,   r"\b(escrow|impound)\b.{0,24}\b(funding|funded|deposit|contribution|collected)\b"),
    (ESCROW_IN,   r"\b(escrow|impound)\b"),
    (INSURANCE,   r"\b(buildings insurance|property insurance|mortgage protection|"
                  r"lender.?placed insurance|insurance premium)\b"),
    (INTEREST,    r"\b(interest charged|interest accrued|interest due|interest to)\b"),
    (CHARGE,      r"\b(arrears|late payment|missed payment|default charge|"
                  r"early repayment charge|erc)\b"),
    (FEE,         r"\b(arrangement fee|product fee|booking fee|facility fee|"
                  r"valuation fee|survey fee|admin(istration)? fee|exit fee|"
                  r"broker fee|statement fee|telegraphic transfer fee)\b"),
    (REPAYMENT,   r"\b(repayment received|payment received|direct debit received|"
                  r"monthly payment|instal?ment received|overpayment)\b"),
    (INTEREST,    r"\binterest\b"),
    (FEE,         r"\bfee\b"),
)

# Dr, Cr, and the paragraph that authorises it. No model composes an entry.
#
# The credit is the MORTGAGE CONTROL for everything the lender charges to the account,
# because that is what happened: the debt grew. Only REPAYMENT credits the bank.
TEMPLATES = {
    ADVANCE:    (None,                  "control", "IFRS 9.5.1.1 initial recognition"),
    INTEREST:   ("Interest expense",    "control", "IAS 23.8 (not a qualifying asset)"),
    REPAYMENT:  ("control",             "bank",    "settlement"),
    FEE:        ("Finance costs",       "control", "IAS 16.16(b) — not a cost of the asset"),
    INSURANCE:  ("Insurance",           "control", "IAS 16.16(b) — insuring is not preparing"),
    CHARGE:     ("Finance costs",       "control", "IAS 16.16(b) — not a cost of the asset"),
    ESCROW_IN:  ("Escrow account",      "control", "prepayment — still the entity's money"),
    ESCROW_OUT: (None,                  "Escrow account", "release as the cost is incurred"),
    REDEMPTION: ("control",             "bank",    "derecognition"),
}


def classify(description, direction=None):
    """(event, matched) — what this row on a lender's statement IS.

    `direction` is accepted but never decides: a lender's statement uses debit and credit
    for the opposite of a bank's, and reading the sign as if it were a bank account is
    exactly how an interest charge becomes cash leaving an account that never moved."""
    text = str(description or "").lower()
    if not text.strip():
        return (UNKNOWN, "")
    for event, pattern in PATTERNS:
        m = re.search(pattern, text)
        if m:
            return (event, m.group(0))
    return (UNKNOWN, "")


_PURPOSE = re.compile(r"\bpaid (?:direct(?:ly)? )?to (?:the )?vendor\b\s*[-:]?\s*(?P<p>.+)$", re.I)


def purpose(description):
    """What an advance paid for, in the lender's own words — or "".

    "MORTGAGE ADVANCE DRAWN - PAID TO VENDOR POWER AND COOLING UPGR" names the
    project; a bare "ADVANCE DRAWN" does not, and then the asset is a question."""
    m = _PURPOSE.search(str(description or ""))
    out = m.group("p").strip(" -:") if m else ""
    return out if len(out.split()) >= 2 else ""


def is_cash(event):
    """Does this row correspond to money actually moving in the BANK?

    Only two do. Everything else is the lender adjusting a balance, and treating any of it
    as cash invents a bank movement that never happened."""
    return event in (REPAYMENT, REDEMPTION)


def increases_debt(event):
    """Does the amount owed go UP? Advance, interest and every charge the lender adds."""
    return event in (ADVANCE, INTEREST, FEE, INSURANCE, CHARGE, ESCROW_IN)


def legs(event, amount, control, bank="Bank", asset=None):
    """[(account, amount, side)] for one statement row, or [] when it cannot be posted.

    `asset` is required for an ADVANCE: the money went to a vendor to buy something, and
    until that something is identified there is nothing to debit. Returning [] rather than
    guessing is the point — an advance posted to a placeholder becomes an asset nobody can
    name, and it will never be found again."""
    amount = Decimal(str(amount))
    if amount <= 0:
        return []
    tmpl = TEMPLATES.get(event)
    if tmpl is None:
        return []
    dr, cr, _basis = tmpl
    if event == ADVANCE:
        if not asset:
            return []
        dr = asset
    if event == ESCROW_OUT:
        return []                     # needs the underlying cost — see `release_escrow`
    resolve = {"control": control, "bank": bank}
    dr = resolve.get(dr, dr)
    cr = resolve.get(cr, cr)
    if not dr or not cr:
        return []
    return [(dr, amount, "dr"), (cr, amount, "cr")]


def release_escrow(amount, purpose, escrow="Escrow account"):
    """Escrow leaving the account pays something REAL — and that is what it is charged to.

    A disbursement is not itself a cost; it is the moment a cost the entity had already
    funded becomes incurred. So the expense account comes from the PURPOSE the lender
    states, and an unstated purpose is a question, not a default to a general expense."""
    amount = Decimal(str(amount))
    text = str(purpose or "").lower()
    if re.search(r"\b(insurance|premium|cover)\b", text):
        account = "Insurance"
    elif re.search(r"\b(council tax|property tax|rates|land tax)\b", text):
        account = "Property taxes"
    elif re.search(r"\b(ground rent|service charge)\b", text):
        account = "Property costs"
    else:
        return []                     # unstated purpose — park it, never guess
    return [(account, amount, "dr"), (escrow, amount, "cr")]


def asset_cost(deposit, advance, attributable="0"):
    """What the asset is actually recognised at.

    The deposit is NOT the asset. An engine watching only the bank sees the deposit leave
    and books an asset that size — understating it by the whole advance and omitting the
    liability, while the books still balance.

        Dr  Asset            deposit + advance + directly attributable costs
            Cr  Bank         deposit
            Cr  Mortgage     advance
    """
    return (Decimal(str(deposit)) + Decimal(str(advance))
            + Decimal(str(attributable or 0)))


# ---------------------------------------------------------------------------
# THE SCHEDULE — same machinery as a loan, because it is the same arithmetic
# ---------------------------------------------------------------------------

_RATE = re.compile(r"@?\s*([0-9]+(?:\.[0-9]+)?)\s*%\s*(?:pa|p\.a\.|per annum|apr)?", re.I)
_ON = re.compile(r"\bon\s+([0-9][0-9,]*(?:\.[0-9]{2})?)", re.I)


def parse_interest_narrative(description):
    """(annual_rate, balance) the LENDER declared, or (None, None).

    "INTEREST CHARGED @ 5.71% PA ON 1,655,268.87" states both, and a stated rate beats a
    derived one every time: it is the lender's own number, on the lender's own statement,
    for the balance the lender actually charged. Deriving a rate from the payment is a
    fallback for when nobody tells us — not a substitute for being told."""
    text = str(description or "")
    r = _RATE.search(text)
    b = _ON.search(text)
    rate = (Decimal(r.group(1)) / 100) if r else None
    bal = Decimal(b.group(1).replace(",", "")) if b else None
    return (rate, bal)


ANNUITY, STRAIGHT_LINE = "annuity", "straight_line"


def straight_line_schedule(principal, annual_rate, months, rate_path=()):
    """CONSTANT PRINCIPAL: the same capital every period, so the payment FALLS as the
    interest falls. [(period, opening, interest, principal, payment, closing)].

    This is not the annuity every textbook shows, and commercial mortgages use it
    constantly — the founder's own corpus does. Measured on it: capital of 9,195.94 every
    month while the payment declines 17,075.45, 17,031.67, 16,987.90, the interest falling
    by exactly 43.78 each time.

    Fitting an annuity to that schedule reproduces neither number. The total payment is
    wrong in every period, the split is wrong in every period, and both errors shrink
    towards the end — so a check on the final balance passes while every month in between
    is misstated. The METHOD has to be a declared property of the arrangement, never
    inferred from the first payment."""
    from .terms import Terms
    from . import amortisation as am
    t = Terms("mortgage", principal=principal, annual_rate=annual_rate,
              months=int(months), rate_path=rate_path, kind="mortgage")
    rows = [tuple(r) for r in am.rows(t.principal, t.rate_at, int(months),
                                      method=am.STRAIGHT_LINE, timing=am.ARREARS)]
    return rows, t


def _m(x):
    from decimal import ROUND_HALF_UP
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def schedule(principal, annual_rate, months, payment=None, timing="arrears",
             rate_path=(), method=ANNUITY):
    """The mortgage repayment table: [(period, opening, interest, principal, payment,
    closing)].

    `method` is DECLARED, never guessed — see straight_line_schedule for why.

    Delegates to `Terms` for the annuity, because a mortgage and a term loan amortise
    identically there — the
    difference between them is what secures the debt and which statement it arrives on,
    neither of which changes the arithmetic. Writing a second implementation would give
    two tables that agree until the day they do not."""
    if method == STRAIGHT_LINE:
        return straight_line_schedule(principal, annual_rate, months, rate_path)
    from .terms import Terms
    t = Terms("mortgage", principal=principal, annual_rate=annual_rate,
              months=int(months), payment=payment, payment_timing=timing,
              rate_path=rate_path, kind="mortgage")
    return t.schedule(), t


def schedule_from_statement(rows):
    """Rebuild the schedule from the LENDER'S OWN LINES, when they are available.

    `rows` is [(date, description, amount)] off the mortgage statement. Where the lender
    states the rate and the balance it charged on, no estimation is needed at all — the
    schedule is transcribed, not modelled, and any drift between the two is a finding
    rather than a rounding difference to absorb."""
    out = []
    for date, desc, amount in rows:
        event, _m = classify(desc)
        if event != INTEREST:
            continue
        rate, bal = parse_interest_narrative(desc)
        implied = (Decimal(str(amount)) / bal * 12) if bal else None
        out.append({"date": date, "interest": Decimal(str(amount)),
                    "stated_rate": rate, "balance": bal,
                    "implied_annual_rate": implied})
    return out
