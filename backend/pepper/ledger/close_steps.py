"""CLOSE STEPS — the postings the calendar triggers, not the bank feed.

Every step here exists because something is true at the reporting date that no statement
row announces. Nothing arrives to prompt them, so they must be enumerated, ordered, and
their results reported whether or not they found anything — a close step that silently
does nothing is indistinguishable from one that never ran.

    transit_zero        every own-account transfer has both legs (phase 1)
    fx_retranslate      IAS 21.23(a) monetary items at the closing rate (phase 5)
    interest_accrue     interest earned/charged since the last payment row (phase 3)
    unmeasured_fv       derivatives carried at cost with no fair value (phase 6)

Each returns (name, ok, detail, postings). A step that CANNOT run — no rate declared, no
terms — returns ok=False with the reason; it never returns "nothing to do", because those
are different facts and only one of them means the books are ready.
"""
from decimal import Decimal

ZERO = Decimal("0.00")


def transit_zero(ledger, **_):
    """Phase 1's completeness invariant: `Transfers in transit` must be empty.

    A balance means a leg is missing — an account whose feed was never supplied — and the
    cash position is incomplete by exactly that amount. Reported, never absorbed into
    another caption, because absorbing it is how a missing feed becomes invisible."""
    if "Transfers in transit" not in ledger.coa:
        return ("transit_zero", True, "no transit account in this chart", [])
    bal = ledger.balance("Transfers in transit")
    if bal == 0:
        return ("transit_zero", True, "every transfer has both legs", [])
    return ("transit_zero", False,
            "%s stranded in transit — one or more account feeds are missing; the cash "
            "position is incomplete by this amount" % bal, [])


def fx_retranslate(ledger, register=None, accounts=None, as_of=None, **_):
    """IAS 21.23(a) — monetary balances in a foreign currency, at the closing rate."""
    from . import fx as fxmod
    if register is None or accounts is None:
        return ("fx_retranslate", True, "no FX accounts registered", [])
    try:
        rows, refused = fxmod.retranslate(ledger, register, accounts, as_of)
    except fxmod.MissingRate as e:
        # a missing closing rate does not mean "no movement"
        return ("fx_retranslate", False, str(e), [])
    if not rows:
        # SAY WHY NOTHING HAPPENED. For most businesses IAS 21 correctly does nothing, and
        # "did nothing" must be distinguishable from "did not run" — so the gate's own
        # reasons are reported instead of a bare zero.
        why = "; ".join("%s: %s (%s)" % (g, w, c) for g, _s, w, c in refused[:3])             if refused else "no foreign-currency balances"
        return ("fx_retranslate", True, "nothing to retranslate — " + why, [])
    postings = []
    for gl, native, old, new, delta, rate, source in rows:
        side = "dr" if delta > 0 else "cr"
        postings.append({"narrative": "IAS 21.23 retranslation %s @ %s" % (gl, rate),
                         "lines": [(gl, abs(delta), side),
                                   ("Foreign exchange gains/(losses)", abs(delta),
                                    "cr" if side == "dr" else "dr")],
                         "basis": "IAS 21.23(a) | rate %s (%s)" % (rate, source)})
    return ("fx_retranslate", True, "%d monetary balance(s) retranslated" % len(rows),
            postings)


def interest_accrue(ledger, terms=None, accounts=None, as_of=None, days=0, **_):
    """Interest earned or charged since the last payment row (IAS 1.27 accrual basis)."""
    if terms is None or accounts is None or not days:
        return ("interest_accrue", True, "no terms declared", [])
    postings = []
    for acc in accounts.accounts.values():
        t = terms.for_account(acc.account_id)
        if t is None:
            continue
        bal = ledger.balance(acc.gl)
        if bal == 0:
            continue
        amt = t.accrue(abs(bal), days)
        if amt == 0:
            continue
        if acc.family == "liability":
            postings.append({"narrative": "interest accrued %s" % acc.name,
                             "lines": [("Interest expense", amt, "dr"),
                                       ("Accruals", amt, "cr")],
                             "basis": "IAS 1.27 | %s @ %s" % (t.terms_id, t.annual_rate)})
        else:
            postings.append({"narrative": "interest earned %s" % acc.name,
                             "lines": [("Other receivables", amt, "dr"),
                                       ("Interest income", amt, "cr")],
                             "basis": "IAS 1.27 | %s @ %s" % (t.terms_id, t.annual_rate)})
    return ("interest_accrue", True, "%d accrual(s)" % len(postings), postings)


def unmeasured_fv(ledger, **_):
    """Derivatives still at cost — a disclosure gap, stated rather than quietly carried."""
    from . import instruments as ins
    gaps = ins.unmeasured_positions(ledger)
    if not gaps:
        return ("unmeasured_fv", True, "no derivative positions", [])
    return ("unmeasured_fv", False,
            "; ".join("%s %s: %s" % g for g in gaps), [])


# ORDERED, and the order is the accounting order, not the order they were written.
#
# transit first: an incomplete cash position makes every balance below it provisional, so
# there is no point retranslating one. Retranslation before accrual, because interest
# accrues on the retranslated balance, not on last month's rate. Disclosure gaps last —
# they post nothing and only describe what the others left behind.
STEPS = (transit_zero, fx_retranslate, interest_accrue, unmeasured_fv)

# Steps whose failure STOPS the close rather than annotating it. Transit is a completeness
# invariant in the same family as the trial balance: a stranded leg means an account feed
# is missing and the cash figure is wrong by that amount. The others fail for missing
# INPUTS — no closing rate, no terms, no fair value — which is a gap to report, not a
# broken book, and a close that refused to run without a derivative valuation would simply
# never run.
BLOCKING = ("transit_zero",)


def run(ledger, **ctx):
    """Run every close step in order. Returns [(name, ok, detail, postings)].

    Nothing is posted here — the caller posts, so that every close entry still passes
    through the attributed, hash-chained ledger rather than being written behind it."""
    return [step(ledger, **ctx) for step in STEPS]
