"""Double-entry ledger — the bookkeeping core.

Posts BALANCED journal entries (debits must equal credits — enforced on every
entry), accumulates a general ledger, and derives the Trial Balance, P&L and
Balance Sheet FROM the posted entries. This is what turns Pepper from a
categoriser into a bookkeeping system: nothing is "a number in a bucket", every
figure is the consequence of a balanced double entry.

Balances are held debit-positive: assets & expenses sit positive, liabilities,
equity & income sit negative (a credit balance). Because every entry balances,
the sum of all balances is always zero — which is exactly why the Trial Balance
ties and the Balance Sheet balances.
"""
from decimal import Decimal

ZERO = Decimal("0.00")

# THE NORMAL BALANCE (founder's bookkeeping rulebook): assets & expenses live in
# debit; liabilities, equity & income live in credit. Increases post ON the normal
# side, decreases against it — and an account whose BALANCE sits against its normal
# side is a bookkeeping smell unless it is a declared CONTRA account (Accumulated
# depreciation, Sales returns, Discounts allowed, Drawings...), whose whole job is
# to run against its family's side.
NORMAL = {"asset": "dr", "expense": "dr", "liability": "cr", "equity": "cr", "income": "cr"}


class Ledger:
    def __init__(self, coa, contra=()):
        self.coa = coa                                  # account -> type (asset/liability/equity/income/expense)
        self.contra = set(contra)                       # accounts that run AGAINST their family
        self.journal = []
        self.bal = {a: ZERO for a in coa}

    def post(self, date, narrative, *lines):
        """lines: (account, amount, "dr"|"cr"). Rejected unless Dr == Cr."""
        dr = sum((amt for _, amt, side in lines if side == "dr"), ZERO)
        cr = sum((amt for _, amt, side in lines if side == "cr"), ZERO)
        if dr != cr:
            raise ValueError("UNBALANCED '%s': Dr %s != Cr %s" % (narrative, dr, cr))
        self.journal.append((date, narrative, lines))
        for acc, amt, side in lines:
            if acc not in self.bal:
                raise KeyError("account not in chart: %s" % acc)
            self.bal[acc] += amt if side == "dr" else -amt
        return lines

    def balance(self, account):
        return self.bal[account]

    def normal_side(self, account):
        side = NORMAL[self.coa[account]]
        if account in self.contra:
            side = "cr" if side == "dr" else "dr"
        return side

    def abnormal_balances(self, exempt=()):
        """Accounts whose BALANCE sits against their normal side — a net-CREDIT expense
        (refunds exceeding the cost?), a net-DEBIT income. Contra accounts are judged
        against their FLIPPED side; `exempt` covers legitimate swingers (Suspense; Bank,
        which may overdraw)."""
        out = []
        for acc, b in self.bal.items():
            if b == 0 or acc in exempt:
                continue
            side = self.normal_side(acc)
            if (side == "dr" and b < 0) or (side == "cr" and b > 0):
                out.append((acc, b))
        return out

    def total(self, *types):
        return sum((b for a, b in self.bal.items() if self.coa[a] in types), ZERO)

    def trial_balance(self):
        rows, tot_dr, tot_cr = [], ZERO, ZERO
        for acc in self.coa:
            b = self.bal[acc]
            if b == 0:
                continue
            if b > 0:
                rows.append((acc, b, ZERO))
                tot_dr += b
            else:
                rows.append((acc, ZERO, -b))
                tot_cr += -b
        return rows, tot_dr, tot_cr

    def accounts_of(self, *types):
        """(account, signed_amount) for the given types — income/liability/equity
        flipped to positive (their natural credit sense)."""
        out = []
        for acc, t in self.coa.items():
            if t in types and self.bal[acc] != 0:
                amt = self.bal[acc] if t in ("asset", "expense") else -self.bal[acc]
                out.append((acc, amt))
        return out
