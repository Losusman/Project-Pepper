"""The Obligation Engine — FER's settlement model (founder's ruling, 2026-07-07).

The accounting follows the ECONOMIC LIFECYCLE of the obligation, never the payment
instrument. Every payment method is just a different path through three states:

    No Obligation -> Obligation Created -> Obligation Settled

For each reconstructed event, four deterministic questions are answered:

    1. Was an obligation created?
    2. Was it OUTSTANDING at any point observable to the system?
    3. How was it settled? (immediate | automatic | deferred)
    4. Should a liability/receivable be recognised from the available evidence?

The recognition rule is Q4 == Q2: a liability exists in the books only if the
obligation was observably outstanding. A card tap at Starbucks creates and settles an
obligation almost simultaneously — Dr Expense / Cr Bank, no payable. A captured
invoice on 30-day terms is observably outstanding — Dr Expense / Cr Trade payables,
settled later. A direct debit seen ONLY from the bank feed posts direct: the payable
was never observable, and the engine must not invent missing history.

The model is recorded on every event record (the event chain), so the audit trail
shows the reasoning: {"created", "outstanding", "settlement", "instrument", "side",
"recognize"} — and future observers (the invoice module, credit-card statements)
plug in by making obligations OBSERVABLE, not by adding rails.
"""

_AUTOMATIC = ("direct_debit", "standing_order")   # the counterparty pulls; consume-then-pay


def assess(event_name, rail, *, settles_open_item=False):
    """The four questions, answered deterministically per event kind + rail.
    Returns the settlement model dict recorded on the event chain."""
    m = {"created": False, "outstanding": False, "settlement": "immediate",
         "instrument": rail, "side": None, "recognize": False}
    if settles_open_item or event_name in ("SUPPLIER_SETTLEMENT", "CUSTOMER_RECEIPT"):
        # the obligation was OBSERVED outstanding (a captured invoice opened it);
        # this bank line extinguishes the recognised liability / receivable
        m.update(created=True, outstanding=True, settlement="deferred",
                 side="receivable" if event_name == "CUSTOMER_RECEIPT" else "payable",
                 recognize=True)
    elif event_name == "MERCHANT_PURCHASE":
        # obligation created (on pull rails the service even preceded the charge) but
        # settled at the moment it became observable -> no recognisable liability
        m.update(created=True, side="payable",
                 settlement="automatic" if rail in _AUTOMATIC else "immediate")
    elif event_name in ("BANK_FEE", "INTEREST_CHARGED", "SALARY_PAYMENT"):
        m.update(created=True, side="payable",
                 settlement="automatic" if rail in _AUTOMATIC else "immediate")
    elif event_name in ("REVENUE_PAYOUT", "REFUND_IN", "INTEREST_EARNED"):
        # money owed TO us, settled by the very receipt that made it observable
        m.update(created=True, side="receivable", settlement="immediate")
    # transfers, ATM, FX, owner funding, person events, UNKNOWN: asset relocations,
    # equity, or unproven — no obligation model beyond the defaults
    return m
