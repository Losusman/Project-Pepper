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
from . import accounts as acct
from . import movements as mv
from ..recognition import account_shape as ashape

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
    # INVARIANTS is no longer waived. The waiver said "the ledger IS the register", and
    # that is exactly the problem it caused: a ledger that is its own register agrees with
    # itself however many rows went missing on the way in.
    waives = (LIVENESS,)              # nothing here is scheduled and awaited

    def chart(self):
        return {"Transfers in transit": "asset",
                acct.OPENING_EQUITY: "equity"}

    def invariants(self, ctx):
        """THE OTHER PARTY'S ARITHMETIC, against ours.

        Every other invariant in this file ties one part of the ledger to another part of
        the ledger — control to subledger, control to register — and all of them passed on
        four corpus files whose balance sheets were between 45% and 93% unexplained. They
        can: a book that dropped a thousand rows still ties to itself perfectly.

        These are the only checks whose right-hand side comes from OUTSIDE the ledger.

        WHAT IS CLAIMED, EXACTLY: every feed row reached the books, once, with the sign the
        dialect derived. NOT "only feed rows touched this control" — that is a different and
        false claim, because a bank control legitimately moves on a correcting journal, and
        asserting it would block honest bookkeeping. So the movement is measured on the
        decisions the FEED caused, and postings from anywhere else are simply not this
        check's business."""
        out = []
        fc = getattr(ctx, "feed_control", None) or {}
        mine = [a for a in sorted(ctx.accounts.accounts.values(), key=lambda x: x.account_id)
                if not (getattr(ctx, "entity_id", "") and a.entity_id
                        and a.entity_id != ctx.entity_id)]

        # THE BROUGHT-FORWARD POSITION. `Account.opening_balance` was a field the register
        # stored, serialised and NEVER POSTED — £48.3m across the four corpus companies,
        # every entity opening at zero on the day its feed began.
        owed = [a.account_id for a in mine if _m(a.opening_balance or 0) != ZERO]
        if owed:
            posted = any(d.get("route") == "opening_balance" for d in ctx._decisions())
            out.append(("the opening position is on the books", posted,
                        "%d account(s) brought forward%s"
                        % (len(owed), "" if posted else
                           " and never posted: " + ", ".join(owed[:6]))))

        if not fc:
            return out

        # EVERY ROW THE ENGINE PROCESSED, not only the ones that reached the event chain.
        # Transfers, lender statements and lease payments are settled before `_decide` runs
        # and never appear in the event log at all — so keying on events tied nothing on
        # precisely the accounts whose rows are hardest to place.
        by_row = getattr(ctx, "processed", None) or set()
        controls = dict((a.gl, a.account_id) for a in mine)
        moved = {}
        for d in ctx._decisions():
            if d.get("ref") not in by_row:
                continue                      # not a decision the feed caused
            for name, amt, side in (d.get("journal") or []):
                if name not in controls:
                    continue
                v = _m(amt)
                moved[name] = moved.get(name, ZERO) + (v if side == "dr" else -v)

        for a in mine:
            seen = fc.get(a.account_id)
            if not seen:
                continue                      # no feed for this account; nothing to tie
            if a.statement_is_the_lenders:
                # A lender's statement is DECOMPOSED on the way in — a repayment splits
                # principal to the facility and interest to the P&L — so the control
                # deliberately does not move by the row amount. Named rather than skipped
                # quietly: a control that omits its hard cases in silence reads exactly
                # like one that passed.
                out.append(("%s is a lender statement" % a.account_id, True,
                            "%d row(s) decomposed on posting — not tied to the row amount"
                            % seen.get("rows", 0)))
                continue
            fcy = str(getattr(getattr(ctx, "cfg", None), "functional_currency", "")
                      or "GBP").upper()
            acy = str(a.currency or fcy).upper()
            if acy != fcy:
                # A FOREIGN ACCOUNT TIES TWICE. The GL carries the rows TRANSLATED (IAS
                # 21.21), so it is tied to the translated sum; and every row must actually
                # have been translated - a row held for want of a rate is outstanding, and
                # a translated-only sum would tie around it and hide it.
                out.append(_tie("%s — every feed row reached the books (%s -> %s)"
                                % (a.account_id, acy, fcy),
                                moved.get(a.gl, ZERO), _m(seen.get("sum_functional", 0)),
                                "%d row(s) translated at IAS 21.21 rates"
                                % int(seen.get("rows_translated") or 0)))
                held = (ctx.fx_held_count(a.account_id) if hasattr(ctx, "fx_held_count")
                        else seen.get("rows", 0) - int(seen.get("rows_translated") or 0))
                out.append(("%s — every %s row translated" % (a.account_id, acy), held <= 0,
                            "all %d translated" % seen.get("rows", 0) if held <= 0 else
                            "%d row(s) held for want of an exchange rate (IAS 21.21)" % held))
                if seen.get("closing_stated") is not None:
                    # the bank prints its balance in ITS currency: tie the native walk
                    series = ctx.balances.series(a.account_id)
                    out.append(_tie("%s ties to the printed balance (%s)" % (a.account_id, acy),
                                    _m(series[-1][1]) if series else ZERO,
                                    _m(seen["closing_stated"]),
                                    "as printed on %s" % seen.get("last", "?")))
                continue
            out.append(_tie("%s — every feed row reached the books" % a.account_id,
                            moved.get(a.gl, ZERO), _m(seen.get("sum", 0)),
                            "%d row(s) on the statement" % seen.get("rows", 0)))
            # THE BANK'S OWN CLOSING FIGURE, when the dialect carried one. Stronger than the
            # sum above, because it also catches a row that never reached the engine at all:
            # a sum can only speak for the rows it saw. `balance_after` was already being
            # parsed and consumed by nothing.
            if seen.get("closing_stated") is not None:
                out.append(_tie("%s ties to the printed balance" % a.account_id,
                                ctx.ledger.balance(a.gl), _m(seen["closing_stated"]),
                                "as printed on %s" % seen.get("last", "?")))

        # WHAT THE ACCOUNT BEHAVES LIKE, AGAINST WHAT IT WAS DECLARED TO BE.
        #
        # `subtype` decides asset or liability, which control a row posts to, and whether
        # interest credited is income or a reduction of debt. It arrives as a string at
        # onboarding and nothing has ever checked it, so a stale aggregator subtype — or an
        # overdraft facility presenting as a current account — moves millions across the
        # balance sheet in silence.
        #
        # The clerk never re-tags. It holds a view or it does not, and a view that
        # contradicts the declaration is a QUESTION. Measured on the corpus it held a view on
        # 35 of 60 accounts and contradicted a correct declaration on none of them, which is
        # the property that makes it safe to fail a close on: the cost of a false alarm here
        # is a founder answering about an account that was right all along.
        for aid, claim in sorted((getattr(ctx, "account_shape", None) or {}).items()):
            verdict, _atoms, note = ashape.check(claim.get("declared"), claim)
            if verdict in ("conflicts", "proposes"):
                out.append(("%s: declared subtype and behaviour" % aid, False, note))
        return out

    def noted(self, ctx):
        # H5. The notes used to list static chart names, so a registered control called
        # "Citi Checking .4021" was silently absent from its own movement note. What the
        # entity actually banks with is in the register, not in a constant.
        return tuple(ctx.accounts.gl_accounts())

    def routes(self):
        return {"transfer": mv.TRANSFER, "transfer_in_transit": mv.TRANSFER,
                "opening_balance": mv.OPENING}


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


from .controls import Controls          # the zero-model arithmetic checks

ALL = (Banking(), FixedAssets(), Leases(), Mortgages(), Presentation(), Controls())
