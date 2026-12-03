"""DYNAMIC PAYOUT MATCHING — a payout and a bank row, joined on what they share.

WHY THERE IS NO JOIN KEY

A Stripe customer statement and a bank statement do not share a reference. The processor
writes `po_1QxK…` and the bank writes `STRIPE PAYOUT 8823`, and neither carries the other's
id. Worse, the bank line is a NET BUNDLE: one row for six charges across six customers, so
the bank cannot tell you who paid even in principle.

So the join has to be made from what the two records DO share — a date and an amount — and
that is a matching problem, not a lookup.

WHAT THE CORPUS'S `bank_txn_uid` IS FOR, AND WHAT IT IS NOT

The corpus states which bank row each payout landed on. That is a luxury production will
never have, so it must not be the matching path: a matcher built on it would pass every
test and fail on the first live connection. It is used here for exactly one thing — as the
ANSWER KEY that scores the dynamic matcher. `score()` below reports how often date-and-
amount reached the same answer the corpus knew, which is the only honest way to find out
whether this works before a customer does.

THE RULES THIS OBEYS

  ONE-TO-ONE.        A bank row is consumed when it is matched. The predecessor took the
                     first row of the right amount within three days and never consumed it,
                     so two payouts of £4,000 in one week both matched the SAME bank row and
                     the success count read two. A matcher that can use one row twice is
                     not measuring anything.

  EVERY BANK ROW.    The predecessor searched only rows already classified REVENUE_PAYOUT or
                     UNKNOWN. A payout misrouted to Selling and distribution was therefore
                     not in the candidate set at all, and reported as in-transit forever —
                     so a CLASSIFICATION error became an invisible RECONCILIATION miss.
                     Matching is about money and dates; what the engine currently believes a
                     row to be is not evidence about that and must not narrow the search.

  AMBIGUITY IS NOT A MATCH. When two candidates score identically the pair is reported
                     AMBIGUOUS, never picked. Half the failures in this project came from a
                     tie broken silently in favour of whatever came first.

  THREE STATES, NOT TWO. matched / in_transit / unmatched. `in_transit` is a legitimate
                     business condition — money genuinely on its way — and the predecessor
                     used it for "I could not find this", so the engine losing a payout was
                     indistinguishable from a payout that had simply not landed yet. A
                     payout older than the arrival window that still has no bank row is
                     UNMATCHED, and that is a question, not a state of the world.
"""
from datetime import datetime
from decimal import Decimal

ZERO = Decimal("0.00")

#: A payout lands ON or AFTER the day it is initiated — never before. The asymmetry is
#: real and it halves the candidate set, so it is stated rather than absorbed into a
#: symmetric window that would let yesterday's bank row claim tomorrow's payout.
EARLIEST_DAYS = -1
LATEST_DAYS = 5
#: Beyond this a payout with no bank row has stopped being in transit and become a question.
IN_TRANSIT_DAYS = 5
#: Pass two: what a bank may shave off a payout — an inbound charge, an FX spread. Relative,
#: because a fixed tolerance that is generous for £200 is meaningless for £200,000.
NEAR_RELATIVE = Decimal("0.005")        # 0.5%
NEAR_ABSOLUTE = Decimal("25.00")        # ...or this, whichever is larger


def _days(a, b):
    try:
        return (datetime.fromisoformat(str(a)[:10])
                - datetime.fromisoformat(str(b)[:10])).days
    except (ValueError, TypeError):
        return None


def _tolerance(amount):
    rel = abs(Decimal(str(amount))) * NEAR_RELATIVE
    return rel if rel > NEAR_ABSOLUTE else NEAR_ABSOLUTE


def _candidates(po, rows, used, exact):
    """Bank rows this payout could be, with the evidence for each. Never narrowed by what
    the engine currently thinks a row is."""
    want = Decimal(str(po.get("amount") or 0))
    when = po.get("arrival_date")
    if not when or want == 0:
        return []
    tol = ZERO if exact else _tolerance(want)
    out = []
    for r in rows:
        if r["id"] in used:
            continue
        gap = _days(r["date"], when)
        if gap is None or gap < EARLIEST_DAYS or gap > LATEST_DAYS:
            continue
        diff = abs(Decimal(str(r["amount"])) - want)
        if diff > tol:
            continue
        evidence = ["amount:exact" if diff == 0 else "amount:within %s" % diff,
                    "date:%+dd" % gap]
        # LOWER IS BETTER, and the amount dominates: a penny-perfect row four days out is a
        # better candidate than a row that is £20 short on the same day, because banks are
        # reliably slow and reliably exact.
        out.append({"row": r, "score": (diff, abs(gap)), "evidence": evidence})
    out.sort(key=lambda c: c["score"])
    return out


def _reference_hit(po, row):
    """Does the bank's own narrative quote this payout's reference?

    `PAYPAL PPWDL 6958988273` against a payout whose reference is `6958988273`. When it is
    there it is the strongest evidence available — the processor's identifier, written into
    the bank record by the bank — and it beats any inference from a date and an amount.

    It is NOT always there, which is why it cannot be the mechanism. A Stripe customer
    statement and a bank statement share no reference at all, and the bank line is a net
    bundle of many customers' charges, so the amount-and-date passes below still have to
    carry the general case. This is a shortcut for the rows that offer one, not a join key."""
    ref = str(po.get("bank_reference") or "").strip()
    if len(ref) < 6:
        return False                       # short references collide with amounts and dates
    return ref.lower() in str(row.get("description") or "").lower()


def match(payouts, bank_rows, as_of=""):
    """-> [result] for every payout, in the order given.

    `bank_rows`: [{id, date, amount}] — every inflow the feed carried, whatever the engine
    made of it. `as_of` is the book's own horizon; a payout is only "in transit" relative to
    a date, and reading the wall clock would make yesterday's answer differ from today's."""
    rows = [r for r in bank_rows if Decimal(str(r.get("amount") or 0)) > 0]
    used, results = set(), []
    # PASS ZERO: the bank quoted the reference. Ahead of every amount-and-date pass and
    # across ALL payouts first, so a row whose reference is written down is never consumed
    # by another payout's inference.
    for po in payouts:
        hits = [r for r in rows if r["id"] not in used and _reference_hit(po, r)]
        if len(hits) == 1:
            used.add(hits[0]["id"])
            results.append({"payout_id": po.get("id"), "status": "matched",
                            "matched_bank_id": hits[0]["id"],
                            "evidence": ["reference:quoted", "unique:yes"]})
        elif len(hits) > 1:
            results.append({"payout_id": po.get("id"), "status": "ambiguous",
                            "matched_bank_id": None,
                            "candidates": [h["id"] for h in hits[:4]],
                            "evidence": ["reference:quoted", "unique:no"],
                            "ask": "%d bank rows quote reference %s"
                                   % (len(hits), po.get("bank_reference"))})
    # EXACT FIRST, ACROSS ALL PAYOUTS, before any tolerance is allowed. Otherwise a payout
    # processed early takes a near-match on the very row that another payout matches to the
    # penny, and the second one — the certain one — is left unmatched.
    for exact in (True, False):
        for po in payouts:
            if any(r["payout_id"] == po.get("id") for r in results):
                continue
            cands = _candidates(po, rows, used, exact)
            if not cands:
                continue
            # A TIE IS NOT A MATCH. Two bank rows of the same amount on the same day are
            # genuinely indistinguishable, and picking the first is how a wrong answer
            # becomes a confident one.
            if len(cands) > 1 and cands[0]["score"] == cands[1]["score"]:
                results.append({
                    "payout_id": po.get("id"), "status": "ambiguous",
                    "matched_bank_id": None,
                    "candidates": [c["row"]["id"] for c in cands[:4]],
                    "evidence": cands[0]["evidence"] + ["unique:no"],
                    "ask": "which bank row is payout %s? %d rows match on date and amount"
                           % (po.get("id"), len(cands))})
                continue
            best = cands[0]
            used.add(best["row"]["id"])
            results.append({"payout_id": po.get("id"), "status": "matched",
                            "matched_bank_id": best["row"]["id"],
                            "evidence": best["evidence"] + ["unique:yes"]})
    # WHAT IS LEFT, AND WHY — the third state the predecessor did not have.
    seen = set(r["payout_id"] for r in results)
    for po in payouts:
        if po.get("id") in seen:
            continue
        age = _days(as_of, po.get("arrival_date")) if as_of else None
        in_transit = age is not None and age <= IN_TRANSIT_DAYS
        results.append({
            "payout_id": po.get("id"),
            "status": "in_transit" if in_transit else "unmatched",
            "matched_bank_id": None,
            "evidence": ["age:%sd" % (age if age is not None else "?")],
            "ask": None if in_transit else
                   "payout %s (%s on %s) has no bank row — was it received?"
                   % (po.get("id"), po.get("amount"), po.get("arrival_date"))})
    order = dict((p.get("id"), i) for i, p in enumerate(payouts))
    results.sort(key=lambda r: order.get(r["payout_id"], 0))
    return results


def score(results, payouts):
    """How often the dynamic matcher agreed with a stated join — the corpus only.

    This is the measurement the founder's point demands: `bank_txn_uid` exists in the test
    data and will not exist in production, so the question that matters is not "did we join
    them" but "would date and amount alone have got there". Reported, never used to match."""
    truth = dict((p.get("id"), p.get("bank_txn_uid") or "") for p in payouts)
    out = {"scored": 0, "agreed": 0, "disagreed": 0, "missed": 0, "no_truth": 0}
    for r in results:
        want = truth.get(r["payout_id"], "")
        if not want:
            out["no_truth"] += 1
            continue
        out["scored"] += 1
        if r["status"] != "matched":
            out["missed"] += 1
        elif r["matched_bank_id"] == want:
            out["agreed"] += 1
        else:
            out["disagreed"] += 1
    if out["scored"]:
        out["accuracy"] = round(out["agreed"] / float(out["scored"]), 4)
    return out
