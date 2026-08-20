"""The accounting domains, each answering the contract in `pepper/domains.py`.

Written against the audit of 2026-08-20, which found that every domain added in the
previous month had shipped missing at least one of its five obligations — and that two of
them documented an invariant they never wired. Each class below closes those gaps by
answering the obligation rather than by patching the symptom.

WHAT CHANGED, CONCRETELY

    H1  the asset register's roll-up to PPE was claimed in a docstring and asserted
        nowhere            -> FixedAssets.invariants
    H2  the same for the lease subledger                  -> Leases.invariants
    H4  an expected payment that never arrived was pure silence, indistinguishable from
        a quiet month      -> Leases.liveness, Mortgages.liveness
    H5  movement notes listed static chart names, so registered controls like
        "Citi Checking .4021" were skipped -> Banking.noted, Mortgages.noted
"""
from decimal import Decimal

from ..domains import Domain, CHART, LIVENESS, INVARIANTS, NOTED
from . import movements as mv

ZERO = Decimal("0.00")


def _m(x):
    return Decimal(str(x)).quantize(Decimal("0.01"))


def _tie(label, a, b, note=""):
    """One roll-up check. A control that is ADJUSTED to agree is not a control."""
    a, b = _m(a), _m(b)
    return (label, a == b, "%s vs %s%s" % (a, b, (" — " + note) if note else ""))


class Banking(Domain):
    """Bank, savings, card and overdraft accounts, and movements between them."""

    name = "banking"
    waives = (INVARIANTS, LIVENESS)   # the ledger IS the register; nothing is scheduled

    def chart(self):
        return {"Transfers in transit": "asset"}

    def noted(self, ctx):
        # H5. The notes used to list static chart names, so a registered control called
        # "Citi Checking .4021" was silently absent from its own movement note. What the
        # entity actually banks with is in the register, not in a constant.
        return tuple(ctx.accounts.gl_accounts())

    def routes(self):
        return {"transfer": mv.TRANSFER, "transfer_in_transit": mv.TRANSFER}


class FixedAssets(Domain):
    """PP&E: recognition, depreciation, disposal."""

    name = "fixed_assets"
    waives = (LIVENESS,)              # depreciation is posted, never awaited

    def chart(self):
        return {"Other income — gain on disposal": "income",
                "Other expense — loss on disposal": "expense"}

    def invariants(self, ctx):
        # H1. assets.py's own docstring said this was "asserted at close, exactly as the
        # counterparty subledger is". It was not. Drift between the register and the
        # control would have been invisible — which is the one thing a control account
        # exists to prevent.
        return [
            _tie("PPE == register cost", ctx.ledger.balance("PPE"),
                 ctx.assets.total_cost(held_only=True), "held assets only"),
            _tie("Accumulated depreciation == register charge",
                 -ctx.ledger.balance("Accumulated depreciation"),
                 ctx.assets.total_depreciation(held_only=True)),
        ]

    def noted(self, ctx):
        return ("PPE", "Accumulated depreciation")

    def routes(self):
        return {"capitalise": mv.ADDITION, "disposal": mv.DISPOSAL}


class Leases(Domain):
    """IFRS 16 lessee: recognition, unwinding, payment, termination."""

    name = "leases"

    def chart(self):
        return {"Right-of-use assets": "asset",
                "Accumulated depreciation — ROU": "asset",
                "Lease liabilities (non-current)": "liability",
                "Short-term lease expense": "expense",
                "Other income — gain on lease termination": "income",
                "Other expense — loss on lease termination": "expense"}

    def invariants(self, ctx):
        # H2. Ties today; was checked never. One missed `_lease_move` and a termination
        # derecognises the wrong amount with nothing to say so.
        active = [L for L in ctx.leases.values() if L.get("status") == "active"]
        return [
            _tie("Lease liabilities == subledger",
                 -ctx.ledger.balance("Lease liabilities (non-current)"),
                 sum((Decimal(L.get("liability", "0")) for L in active), ZERO),
                 "%d active" % len(active)),
            _tie("ROU cost == subledger",
                 ctx.ledger.balance("Right-of-use assets"),
                 sum((Decimal(L.get("rou_cost", "0")) for L in active), ZERO)),
        ]

    def noted(self, ctx):
        return ("Right-of-use assets", "Accumulated depreciation — ROU",
                "Lease liabilities (non-current)")

    def routes(self):
        return {"lease_commencement": mv.ADDITION, "lease_payment": mv.PAYMENT,
                "lease_termination": mv.DISPOSAL}

    def liveness(self, ctx, start, end):
        # H4. A lease payment that never arrives is silence: the depreciation and the
        # interest keep posting on the calendar, so the accounts look ordinary while the
        # liability stops being settled. A cancelled direct debit and a quiet month were
        # indistinguishable.
        out = []
        for lease_id, L in ctx.leases.items():
            if L.get("status") != "active":
                continue
            seen = ctx.payments_seen(lease_id, start, end)
            due = ctx.periods_between(L.get("commencement", ""), start, end)
            if due and seen < due:
                out.append(("%s payments seen" % lease_id, False,
                            "expected %d in the period, saw %d — a cancelled mandate "
                            "looks exactly like a quiet month" % (due, seen)))
            else:
                out.append(("%s payments seen" % lease_id, True,
                            "%d of %d expected" % (seen, due)))
        return out


class Mortgages(Domain):
    """Loans and mortgages, read from the lender's own statement."""

    name = "mortgages"
    waives = (INVARIANTS,)            # the lender's statement IS the register

    def chart(self):
        return {"Mortgage payable": "liability", "Accrued interest": "liability",
                "Interest expense": "expense", "Escrow account": "asset",
                "Insurance": "expense", "Property taxes": "expense",
                "Property costs": "expense"}

    def noted(self, ctx):
        # H5 again: the mortgage controls are named after real accounts
        # ("Paragon Bank Nehby Co Mortgage 1"), so a static list cannot know them.
        return tuple(gl for gl, fam in ctx.accounts.gl_accounts().items()
                     if fam == "liability") + ("Mortgage payable", "Accrued interest")

    def routes(self):
        return {"lender_statement": mv.ADDITION, "mortgage_repayment": mv.PAYMENT}

    def liveness(self, ctx, start, end):
        out = []
        for acct in ctx.accounts.accounts.values():
            if acct.subtype not in ("mortgage", "loan"):
                continue
            charged = ctx.lender_rows_seen(acct.account_id, start, end)
            out.append(("%s statement rows" % acct.account_id, charged > 0,
                        "%d rows in the period — a lender that goes quiet has either "
                        "been redeemed or stopped reporting" % charged))
        return out


class Presentation(Domain):
    """IAS 1 statements and the movement notes themselves."""

    name = "presentation"
    waives = (INVARIANTS, LIVENESS, CHART)

    def noted(self, ctx):
        return ("Revenue", "Suspense")

    def routes(self):
        return {"suspense": mv.UNCLASSIFIED, "suspense_resolved": mv.TRANSFER,
                "close_step": mv.TRANSFER, "reversal": mv.TRANSFER}


ALL = (Banking(), FixedAssets(), Leases(), Mortgages(), Presentation())
