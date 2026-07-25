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

# management GL expense account -> IAS 1.103 statutory caption
STATUTORY = {
    "Cost of sales": "Cost of sales",
    "Payment processing fees": "Cost of sales",
    "Research and development": "Research and development",
    "Selling and marketing": "Selling and distribution expenses",
    "Distribution": "Selling and distribution expenses",
    "Administration": "Administrative expenses",
    "Finance costs": "Finance costs",          # IAS 1.82(b): its own face line
    # by-nature residuals, until allocated by function:
    "Staff costs": "Administrative expenses",
    "Bank charges": "Administrative expenses",
    "Depreciation": "Administrative expenses",
    "Amortisation": "Administrative expenses",
}
MGMT_ORDER = ["Cost of sales", "Research and development", "Selling and marketing",
              "Distribution", "Administration", "Staff costs", "Bank charges",
              "Finance costs", "Depreciation"]
BELOW_GROSS = ["Research and development", "Selling and distribution expenses",
               "Administrative expenses", "Finance costs"]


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


def statutory_pnl(ledger):
    """IAS 1.103 by-function face, rolled up from the same ledger. Returns (revenue,
    cost_of_sales, gross, [(caption, amount)], operating, other_income). Revenue is
    presented NET of its contra accounts (sales returns, discounts allowed)."""
    rev = (-_bal(ledger, "Revenue") - _bal(ledger, "Sales returns")
           - _bal(ledger, "Discounts allowed"))
    caps = {}
    for acc, t in ledger.coa.items():
        if t == "expense" and ledger.balance(acc) != 0:
            cap = STATUTORY.get(acc, "Administrative expenses")
            caps[cap] = caps.get(cap, ZERO) + ledger.balance(acc)
    cos = caps.get("Cost of sales", ZERO)
    gross = rev - cos
    below = [(c, caps.get(c, ZERO)) for c in BELOW_GROSS]
    other = -_bal(ledger, "Other Income")
    operating = gross - sum((v for _, v in below), ZERO)
    return rev, cos, gross, below, operating, other
