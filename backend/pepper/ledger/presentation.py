"""IAS 1 / IFRS 18 presentation — roll the granular management functions up to the
statutory by-function captions, so ONE classification feeds BOTH views.

  management GL account        ->  IAS 1.103 statutory caption
  Cost of sales                ->  Cost of sales
  Research and development      ->  Research and development
  Selling and marketing         ->  Selling and distribution expenses
  Distribution                  ->  Selling and distribution expenses
  Administration                ->  Administrative expenses

Captions follow the IAS 1.103 function-of-expense method (the structure IFRS filers such
as SAP use): Cost of sales shown separately, then Research and development, Selling and
distribution expenses, Administrative expenses. IFRS 18 (effective 2027) keeps this and
adds a mandatory note analysing the NATURE of expenses (depreciation, amortisation,
employee benefits, impairment) within each function — which is why the granular GL detail
is preserved underneath. By-nature residuals (staff, depreciation, bank charges) sit in
Administrative expenses until they are allocated across functions by role (a later step).

Both reports read the SAME ledger balances, so they always reconcile to the same operating
profit — the split is presentation, never a second set of numbers. Edit STATUTORY to redraw
any line (e.g. give Distribution its own caption, or fold R&D into Administrative).
"""
from decimal import Decimal

ZERO = Decimal("0.00")


class PresentationError(KeyError):
    """An expense account with no caption. Presentation stops rather than guessing.

    `STATUTORY.get(acc, "Administrative expenses")` silently swept every account nobody
    had mapped into administration: £161,651.59 of MORTGAGE INTEREST was presented as an
    administrative expense because "Interest expense" was missing from this table, and the
    face still added up, so nothing complained. A missing mapping is a question for
    whoever added the account, not a default - and the default is always the same caption,
    which is the one an auditor reads as overheads."""


# management GL expense account -> IAS 1.103 statutory caption
STATUTORY = {
    "Expenses awaiting allocation": "Expenses awaiting allocation",
    "Cost of sales": "Cost of sales",
    "Payment processing fees": "Cost of sales",
    "Research and development": "Research and development",
    "Selling and marketing": "Selling and distribution expenses",
    "Distribution": "Selling and distribution expenses",
    "Administration": "Administrative expenses",
    # THE COST OF BORROWING IS NOT AN OVERHEAD (IAS 1.82(b)) — it is finance cost, on its
    # own face line, whether the lender calls it interest on a mortgage or on a facility.
    "Finance costs": "Finance costs",
    "Interest expense": "Finance costs",
    # A disposal or a lease walked away from is not the cost of running the business
    # (IAS 16.68, IFRS 16.46(a)); it sits with the gain it mirrors, not in administration.
    "Other expense — loss on disposal": "Other expenses",
    "Other expense — loss on lease termination": "Other expenses",
    # by-nature residuals, until allocated by function:
    "Staff costs": "Administrative expenses",
    "Bank charges": "Administrative expenses",
    "Depreciation": "Administrative expenses",
    "Amortisation": "Administrative expenses",
    "Insurance": "Administrative expenses",
    "Property costs": "Administrative expenses",
    "Property taxes": "Administrative expenses",
    "Short-term lease expense": "Administrative expenses",   # IFRS 16.6 election
    "Lease and rental costs": "Administrative expenses",     # IFRS for SMEs 20.15
    # IAS 21.28 / s30.10: exchange differences in P&L, not an overhead of running the
    # business; the amount is disclosed from this account (21.52(a) / s30.25(a)).
    "Foreign exchange gains/(losses)": "Other expenses",
}
MGMT_ORDER = ["Cost of sales", "Research and development", "Selling and marketing",
              "Expenses awaiting allocation",
              "Distribution", "Administration", "Staff costs", "Bank charges",
              "Finance costs", "Interest expense", "Depreciation",
              "Foreign exchange gains/(losses)"]
BELOW_GROSS = ["Research and development", "Selling and distribution expenses",
               "Expenses awaiting allocation",
               "Administrative expenses", "Other expenses", "Finance costs"]


def unmapped(coa, balances=None, captions=None):
    """Expense accounts with no caption — the mapping exception, as a list.

    `balances` limits it to accounts that actually carry a balance, which is what a close
    check wants; without it, every declared account is examined, which is what a test of
    the chart wants."""
    out = []
    for acc, t in (coa or {}).items():
        if t != "expense" or acc in STATUTORY or acc in (captions or {}):
            continue
        if balances is not None and balances.get(acc, ZERO) == 0:
            continue
        out.append(acc)
    return sorted(out)


def _bal(ledger, account):
    return ledger.balance(account) if account in ledger.coa else ZERO


def management_pnl(ledger):
    """Granular view. Returns (revenue, cost_of_sales, gross, [(account, amount)],
    operating, other_income) — every expense account shown on its own line."""
    rev = -_bal(ledger, "Revenue")
    cos = _bal(ledger, "Cost of sales")
    gross = rev - cos
    lines = [(a, _bal(ledger, a)) for a in MGMT_ORDER
             if a != "Cost of sales" and _bal(ledger, a) != 0]
    other = -_bal(ledger, "Other Income")
    operating = gross - sum((v for _, v in lines), ZERO)
    return rev, cos, gross, lines, operating, other


def caption_accounts(balances, coa, captions=None):
    """{caption: [(account, amount)]} — what each face line is actually MADE OF.

    "Administrative expenses 260,837.25" is a true number and tells a reader nothing they
    can act on. The accounts under it are the answer to the only question that line
    provokes, and the mapping already exists in STATUTORY; it was simply never inverted,
    so the face could be shown and never opened.

    Derived here and CONSUMED by `_face` below rather than computed twice. Two roll-ups of
    the same accounts is how a drill-down comes to disagree with the total it sits under —
    the reader then trusts neither, and they are right not to."""
    captions = captions or {}
    missing = unmapped(coa, balances, captions)
    if missing:
        raise PresentationError(
            "NO PRESENTATION CAPTION for %s. Add the account to presentation.STATUTORY "
            "(or to the entity's chart) — an unmapped expense must not default into "
            "Administrative expenses." % ", ".join(missing))
    out = {}
    for acc, t in coa.items():
        amount = balances.get(acc, ZERO)
        if t != "expense" or amount == 0:
            continue
        out.setdefault(captions.get(acc) or STATUTORY[acc], []).append((acc, amount))
    # biggest first: a drill-down is read top-down and the material line is the point
    return dict((cap, sorted(rows, key=lambda r: -r[1])) for cap, rows in out.items())


def _face(balances, coa, captions=None):
    """The by-function face, given a set of account balances. Cumulative and
    period P&Ls differ ONLY in where those balances come from — the captions,
    the roll-up and the arithmetic are shared, so the two can never disagree
    about what "Administrative expenses" means."""
    get = lambda a: balances.get(a, ZERO)
    rev = -get("Revenue") - get("Sales returns") - get("Discounts allowed")
    detail = caption_accounts(balances, coa, captions)
    caps = dict((cap, sum((amt for _, amt in rows), ZERO))
                for cap, rows in detail.items())
    cos = caps.get("Cost of sales", ZERO)
    gross = rev - cos
    extra = [c for c in sorted(caps) if c not in BELOW_GROSS and c != "Cost of sales"]
    below = [(c, caps.get(c, ZERO)) for c in BELOW_GROSS + extra]
    other = -get("Other Income")
    operating = gross - sum((v for _, v in below), ZERO)
    return rev, cos, gross, below, operating, other


def statutory_pnl(ledger):
    """IAS 1.103 by-function face, rolled up from the same ledger. Returns (revenue,
    cost_of_sales, gross, [(caption, amount)], operating, other_income). Revenue is
    presented NET of its contra accounts (sales returns, discounts allowed)."""
    balances = {a: ledger.balance(a) for a in ledger.coa}
    return _face(balances, ledger.coa, getattr(ledger, "captions", None))


def period_balances(entries, start="", end=""):
    """Movement per account between two dates, read off the journal.

    A P&L for a MONTH is not a balance — it is what moved in that month, and the
    ledger only holds the running total. The journal is the only place the timing
    lives, so the window is applied here and nowhere else."""
    out = {}
    for e in entries or []:
        d = str((e or {}).get("date") or "")[:10]
        if not d or (start and d < start) or (end and d > end):
            continue
        for leg in (e.get("lines") or []):
            if not leg or len(leg) < 3:
                continue
            acct, amt, side = str(leg[0]), Decimal(str(leg[1])), str(leg[2]).lower()
            out[acct] = out.get(acct, ZERO) + (amt if side == "dr" else -amt)
    return out


def statutory_pnl_period(ledger, entries, start="", end=""):
    """The same face, for one window. Same captions, same roll-up — only the
    balances are scoped."""
    return _face(period_balances(entries, start, end), ledger.coa,
                 getattr(ledger, "captions", None))
