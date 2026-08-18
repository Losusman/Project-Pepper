"""Derivatives: what a bank feed CAN see, and the much larger part it cannot.

THE SCOPE DECISION, STATED RATHER THAN IMPLIED

Full IFRS 9 hedge accounting needs formal designation at inception, documented hedge
relationships, and effectiveness testing. None of that is derivable from a payment rail,
and none of it should be guessed. So hedge accounting is DEFERRED, deliberately, and the
default for an undesignated derivative is fair value through profit or loss (IFRS 9.4.1.4)
— which is both the compliant treatment and the simplest.

WHAT THE FEED ACTUALLY SHOWS

    broker funding      money moving to your own broker account — an own-account
                        TRANSFER, not an expense. This alone fixes a live misroute:
                        Trading212 funding was being classified as a cost.
    premium paid        a derivative asset at cost. WHICH instrument, and its terms,
                        the feed does not say.
    margin call         collateral movement, not a gain or loss
    settlement          realised — the P&L number is here, at last

WHAT IT CANNOT SHOW, EVER

    fair value at the reporting date. There is no rail event when a position moves; the
    value changes because the market did. It arrives as a DOCUMENT — a broker statement —
    and enters as a fact with source="document", which outranks anything derived. If no
    statement is supplied, the position is carried at cost and the gap is REPORTED, never
    filled with an estimate.
"""
from decimal import Decimal, ROUND_HALF_UP

DERIVATIVE_WORDS = ("option premium", "futures", "future contract", "cfd", "swap",
                    "forward contract", "margin call", "derivative", "spread bet")
BROKER_WORDS = ("trading212", "trading 212", "interactive brokers", "ibkr", "etoro",
                "hargreaves", "saxo", "degiro", "broker")


def _m(x):
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def looks_derivative(desc):
    low = (desc or "").lower()
    return any(w in low for w in DERIVATIVE_WORDS)


def looks_broker(desc):
    low = (desc or "").lower()
    return any(w in low for w in BROKER_WORDS)


def classify_instrument(txn, account, register):
    """(event, why) for an instrument-related row, or None.

    Deliberately narrow. It recognises the four things a rail genuinely evidences and
    HALTS on everything else — a derivative whose type and terms are unknown cannot be
    measured, and measuring it anyway is how a plausible number reaches the accounts."""
    desc = getattr(txn, "description", "")
    dest = register.match_alias(desc) if register else None

    # money into your OWN broker account is a transfer between your own pockets
    if (dest is not None and dest.subtype == "broker") or \
            (account is not None and account.subtype == "broker" and not looks_derivative(desc)):
        return ("INVESTMENT",
                "funding an own broker account — a transfer, not an expense")

    if not looks_derivative(desc):
        return None

    if "margin" in desc.lower():
        return ("MARGIN_COLLATERAL",
                "collateral movement, not a gain or loss (IFRS 9 — no P&L on posting "
                "margin)")
    if txn.direction == "outflow":
        return ("DERIVATIVE_PREMIUM",
                "premium paid — recognised at cost as a derivative asset; fair value "
                "needs a broker statement (IFRS 9.4.1.4, FVTPL by default)")
    return ("DERIVATIVE_SETTLEMENT",
            "realised on settlement — the only derivative P&L a bank feed can evidence")


def unmeasured_positions(ledger, account_name="Derivative assets"):
    """Positions carried at cost because no fair value was supplied.

    Reported at close as a DISCLOSURE GAP rather than silently left at cost, because a
    derivative at cost is only correct on the day it was bought."""
    bal = ledger.balance(account_name) if account_name in ledger.coa else Decimal("0.00")
    if bal:
        return [(account_name, bal,
                 "carried at cost — no fair value supplied; IFRS 9.4.1.4 requires FVTPL "
                 "and IFRS 13 a measurement at the reporting date")]
    return []
