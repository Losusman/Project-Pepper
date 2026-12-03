"""IAS 21 — THE EFFECTS OF CHANGES IN FOREIGN EXCHANGE RATES, as a gate.

WHY THIS IS A GATE AND NOT A CALCULATOR

The mechanics of retranslation are five lines of arithmetic and they live in `fx.py`.
What is hard, and what this module is for, is knowing WHEN they are allowed to run —
because for a business paid through a bank feed the honest answer is almost never.

Consider the ordinary case: a card payment of USD 45.00 that arrives on the statement as
GBP 36.00. Two things happened at one instant — the expense was incurred and the money
left. There is no interval. IAS 21.29 is explicit that a difference arises when the rate
changes "between the transaction date and the date of settlement", and here those are the
same date. So there is no exchange difference to compute. Not zero — ABSENT. Nothing
outstanding was ever denominated in dollars.

A system that reached for a rate table here would invent a second rate for a transaction
the bank had already translated, and book the gap between its rate and the bank's as a
gain or loss. That number would be pure noise, and it would be noise on every foreign
card payment the business ever made.

THE TWO QUESTIONS

  Q1  IAS 21.20   Is this denominated in, or settled in, a foreign currency?
  Q2  IAS 21.28   Does a MONETARY item span two rate moments?

Both, or nothing. Q1 alone is the trap: it is satisfied by every foreign card payment and
satisfies nothing on its own. Q2 is what actually creates an exchange difference, and it
has exactly three sources:

  * an unsettled foreign payable or receivable at the reporting date       21.23(a)
  * a foreign-currency BANK BALANCE at the reporting date  (cash is a
    monetary item — "units of currency held", 21.16)                       21.23(a)
  * settlement on a date later than recognition                            21.28

WHAT NEVER RETRANSLATES

Non-monetary items at historical cost: PPE, prepayments, inventories, intangibles,
goodwill (21.23(b), and the examples in 21.16). They are translated once, at the rate on
the day, and never again. Retranslating PPE is a common and expensive error — it moves an
asset's carrying amount for a reason IAS 16 does not recognise.

THE ANSWER "NO" IS AN ANSWER

Every assessment returns a verdict with a reason and a citation, including
DOES_NOT_APPLY. A module that stays silent when it decides nothing is indistinguishable
from a module that never ran — which is the failure this codebase keeps meeting, and the
reason the normal case here is recorded rather than skipped.
"""
from decimal import Decimal

ZERO = Decimal("0.00")

APPLIES, DOES_NOT_APPLY, INSUFFICIENT = "APPLIES", "DOES_NOT_APPLY", "INSUFFICIENT"

# Q1 evidence. PROVEN is a declared currency somewhere in the record; INDICATIVE is text
# that merely smells foreign and can never fire this module alone — "PARIS" in a merchant
# name is a place, not a currency, and a GBP card used abroad is still a GBP transaction.
PROVEN, INDICATIVE, ABSENT = "PROVEN", "INDICATIVE", "ABSENT"

CURRENCY_CODES = ("USD", "EUR", "JPY", "CHF", "AUD", "CAD", "NZD", "SEK", "NOK", "DKK",
                  "PLN", "CZK", "HUF", "AED", "SAR", "INR", "CNY", "HKD", "SGD", "ZAR",
                  "TRY", "MXN", "BRL", "ILS", "THB", "KRW", "RUB", "NGN", "PKR")


class Verdict:
    """Three-state, like the cognitive kernel. Only APPLIES is truthy — INSUFFICIENT must
    never be read as "no", which is the bug that collapses a missing fact into a decision."""

    __slots__ = ("state", "why", "cite", "missing", "detail")

    def __init__(self, state, why, cite="", missing=(), detail=None):
        self.state, self.why, self.cite = state, why, cite
        self.missing, self.detail = tuple(missing), detail or {}

    def __bool__(self):
        return self.state == APPLIES

    def __repr__(self):
        return "<IAS21 %s: %s [%s]>" % (self.state, self.why, self.cite)


# ---------------------------------------------------------------------------
# Q1 — is this a foreign currency transaction?  (IAS 21.20)
# ---------------------------------------------------------------------------

def foreign_currency(txn=None, account=None, item=None, functional="GBP"):
    """(tier, currency) — what says this is denominated in a foreign currency.

    Only a DECLARED currency counts. Three places can declare one, in descending order of
    authority: the open item (a supplier invoiced us in dollars), the account (a EUR
    account holds euros by construction), and the feed row (a statement line carrying its
    own original amount and currency).

    Text is not a declaration. A description mentioning "USD" is returned as INDICATIVE
    and is deliberately not enough on its own: merchant names contain currency codes,
    country names and city names, and a sterling card used in Madrid produces a sterling
    transaction. Acting on that text would be inventing a foreign balance."""
    for src, obj in (("item", item), ("account", account), ("txn", txn)):
        cur = getattr(obj, "currency", None) if obj is not None else None
        if cur and str(cur).upper() != str(functional).upper():
            return (PROVEN, str(cur).upper())
    desc = str(getattr(txn, "description", "") or "").upper()
    for code in CURRENCY_CODES:
        if code in desc.split() or (code + " ") in desc:
            return (INDICATIVE, code)
    return (ABSENT, functional)


# ---------------------------------------------------------------------------
# Q2 — does a monetary item span two rate moments?  (IAS 21.28/.29)
# ---------------------------------------------------------------------------

def spans_two_rates(recognised_on, settled_on, as_of=None):
    """(bool, why) — was there an INTERVAL during which the rate could move?

    This is the founder's constraint expressed as code, and it is what IAS 21.29 actually
    says: a difference results from a change in the rate "between the transaction date and
    the date of settlement". Where a bank feed both incurs and settles a cost in the same
    instant, those dates are equal, the interval is empty, and no difference exists."""
    rec = str(recognised_on or "")[:10]
    stl = str(settled_on or "")[:10]
    if rec and stl and rec == stl:
        return (False, "incurred and settled on %s — no interval for a rate to move" % rec)
    if rec and stl and stl > rec:
        return (True, "recognised %s, settled %s" % (rec, stl))
    if rec and not stl:
        end = str(as_of or "")[:10]
        if end and end > rec:
            return (True, "recognised %s, still outstanding at %s" % (rec, end))
        return (False, "recognised %s and not yet a reporting date" % rec)
    return (False, "no recognition date")


def assess(txn=None, item=None, account=None, as_of=None, functional="GBP",
           recognised_on=None, settled_on=None, monetary=None):
    """The gate. Returns a Verdict — APPLIES only when BOTH questions are answered yes.

    `monetary=None` means "not stated": for a bank row it is inferred from the account
    (cash is monetary, 21.16), and for an open item from the item itself. Where it cannot
    be inferred the verdict is INSUFFICIENT, never DOES_NOT_APPLY — an unknown item is not
    a non-monetary one, and quietly treating it as one is how a real foreign payable stops
    being retranslated."""
    # Q2 BEFORE Q1, and the order is the whole design.
    #
    # The first version asked "is this foreign?" first, and so answered the commonest row
    # in any feed — CARD PAYMENT TO ADOBE DUBLIN 45.00 USD, converted and settled by the
    # bank the same day — with INSUFFICIENT. It raised a question about the currency of a
    # transaction whose currency cannot matter, on every foreign card payment ever made.
    #
    # It cannot matter because with no interval there is nothing for a rate to move
    # BETWEEN (21.29). A same-instant transaction has no exchange difference in any
    # currency, so the currency need never be established. Asking the cheap definitive
    # question first turns the common case into a recorded "no" instead of a question.
    rec = recognised_on or getattr(item, "invoice_date", None) or getattr(txn, "date", None)
    spans, why = spans_two_rates(rec, settled_on, as_of)
    if not spans:
        return Verdict(DOES_NOT_APPLY, why, "IAS 21.29",
                       detail={"note": "the feed's own amount IS the 21.21 spot "
                                       "translation at the rate it was settled at (21.21, 21.26)"})

    # Only now does the currency matter: something is outstanding across two rate moments.
    tier, cur = foreign_currency(txn=txn, account=account, item=item, functional=functional)
    if tier == ABSENT:
        return Verdict(DOES_NOT_APPLY, "functional currency (%s) throughout" % functional,
                       "IAS 21.20", detail={"currency": cur})
    if tier == INDICATIVE:
        # Text says foreign, nothing DECLARES it, and this one really is outstanding
        # across two dates — so the answer changes the accounts. The dangerous move is a
        # confident guess, so it is a question. Rare by construction: it takes an
        # ambiguous currency AND a real interval to reach here.
        return Verdict(INSUFFICIENT,
                       "outstanding across two dates and the description suggests %s, but "
                       "no declared currency on the row, the account or the open item" % cur,
                       "IAS 21.20", missing=("transaction_currency",),
                       detail={"indicative": cur})

    if monetary is None:
        monetary = _infer_monetary(item, account)
    if monetary is None:
        return Verdict(INSUFFICIENT, "cannot tell whether this item is monetary",
                       "IAS 21.16", missing=("monetary",), detail={"currency": cur})
    if not monetary:
        return Verdict(DOES_NOT_APPLY,
                       "non-monetary at historical cost — translated once, at the rate on "
                       "the day, and never retranslated",
                       "IAS 21.23(b)", detail={"currency": cur})

    cite = "IAS 21.28" if settled_on else "IAS 21.23(a)"
    return Verdict(APPLIES, why, cite, detail={"currency": cur})


def _infer_monetary(item, account):
    """True / False / None. None means UNKNOWN and must stay unknown."""
    if item is not None:
        et = str(getattr(item, "entry_type", "") or "").upper()
        if et in ("PAYABLE", "RECEIVABLE"):
            return True                    # a fixed number of currency units — 21.16
    if account is not None:
        fam = getattr(account, "family", None)
        if fam in ("asset", "liability"):
            return True                    # a bank balance is "units of currency held"
    return None


def fee_is_not_a_difference(event):
    """A bank's FX charge is a FEE, not an exchange difference.

    Both appear on the same line of the same statement and both are caused by the currency
    conversion, which is why they get merged. They are different things: the fee is what
    the bank charged for the service (a bank charge, IAS 1.99 by nature), the difference
    is the movement in the rate between two dates (21.28). Booking the fee to Foreign
    exchange gains/(losses) hides a real, controllable cost inside a market movement the
    business cannot influence."""
    return str(event or "").upper() in ("FX_FEE", "FX_TRANSACTION_FEE", "BANK_FEE")
