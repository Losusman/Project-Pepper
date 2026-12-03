"""Does the interest charged FOLLOW from the rate the bank printed on it?

WHY THIS EXISTS

`OVERDRAFT INTEREST 21% APR TO 31-07-26` earned two atoms — `pattern:interest-lexicon`
and `pattern:overdraft` — and `recognition/tier.py` priced them correctly at INFERRED:
two patterns are one lexicon agreeing with itself, not two witnesses. `overdraft_interest`
requires CORROBORATED, so the row parked. Correctly, by every rule in the system.

And yet the engine was holding a proof it never looked at. The narrative states the RATE.
The account register states the OPENING BALANCE. The feed prints `balance_after` on every
row. Average drawn balance x 21% x days/365 either reproduces the charge or it does not,
and that is not an inference — it is arithmetic over two independent sources, the bank's
own stated rate and the bank's own printed balances.

On Close Router's real books this reproduces 22 of 25 overdraft charges inside +/-15% and
every one of the 25 inside +/-21%, using balances reconstructed from the ledger. The live
path reads the bank's printed `balance_after`, which is exact rather than reconstructed.

RECONSTRUCTED IS NOT PRINTED, AND THE ATOM MUST SAY WHICH

This module was written believing it read the bank's printed running balance. On the
part_A corpus it never does: the bank sheet is seven columns — txn_uid, account_id,
date_transacted, date_posted, amount, currency, description — and a running balance is
not one of them. Every balance there is RECONSTRUCTED from the opening position
onboarding declared plus the feed's own movements.

That difference decides what the result is worth. A charge re-derived from balances the
BANK PRINTED is two independent sources meeting, and earns `arith:` — STRUCTURAL, a
witness in its own right. A charge re-derived from balances WE walked is the feed
agreeing with the feed: real, checkable, worth recording, and not a second witness. It
earns `consistency:`, which `recognition/tier.py` files under PATTERN alongside the
lexicon it is agreeing with, so it cannot manufacture a family out of one source.

INTEREST ACCRUES ON THE DAYS THE ACCOUNT WAS ACTUALLY DRAWN

The first version averaged the balance across the WHOLE period, which let days in credit
net off days overdrawn. No facility works that way: a bank charges on what you owe on
the days you owe it and pays you nothing for the fortnight you were in funds. Close
Router's October 2024 charge is the case that showed it — the account sat at +75,672.30
until the 15th, then six CHAPS payments took it to -1,142,550.70. Averaged across the
month it reproduced 79.6% of the charge; accrued over the sixteen drawn days it
reproduces 87.2%, and the other six charges are unmoved or better.

A BAND IS NOT A RECONCILIATION

Say what this is, because the phrase "reproduces the charge" flatters it. TOLERANCE is
0.20 and the seven Close Router overdraft charges land at 96.4, 99.2, 103.1, 87.2, 97.4,
102.9 and 88.3 per cent of what was charged. Two of those are more than ten per cent out.
That is a PLAUSIBILITY CHECK on identity - a charge at twice the rate, on the wrong
account, or on an account never drawn all fail it comfortably - and it is not a
reconciliation, will not tie to the penny, and must never be reported as though it had.
Combined with balances we reconstructed from the same feed, it is the feed checked for
internal consistency against a rate the narrative states.

WHAT IT PROVES, AND WHAT IT DOES NOT

It proves the row IS interest on THIS account at the stated rate. It is a check on
IDENTITY, not on measurement: the amount posted is always the bank's, never this
module's, and a 20% band is wide for a measurement and very tight for an identification —
a charge at twice the rate, on the wrong account, or on an account that was never
overdrawn all fail it comfortably.

THE SIGN TEST IS HALF THE VALUE

Overdraft interest requires the account to have been DRAWN over the period; credit
interest requires it to have been IN CREDIT. The narrative asserts one and the balances
assert the other, independently. An `OVERDRAFT INTEREST` line on an account that never
went below zero does not tie here and must not be believed.

WHEN IT DOES NOT TIE, IT SAYS NOTHING

A miss is not evidence of a wrong charge — it is far more likely that the charging period
is not one this module guessed. So a failure emits NO atom and the row parks exactly as it
does today. Claiming a CONFLICT on a window this module chose would be inventing a
disagreement between the bank and itself.
"""
import re
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

ZERO = Decimal("0.00")

#: How far the reproduction may sit from the charge and still corroborate the identity.
#: Day-count conventions (365 vs 360), compounding, and charging on cleared rather than
#: booked balances all move this a few points; nothing legitimate moves it 20.
TOLERANCE = Decimal("0.20")

#: Charging periods to try, in order. A bank states the period END on the line and almost
#: never the start, so the start is inferred — and getting it wrong is the likeliest
#: reason a genuine charge fails to tie, which is why several are tried before giving up.
WINDOWS = ("month", "quarter", "year")

_RATE = re.compile(r"(\d+(?:\.\d+)?)\s*%")
#: `TO 31-07-26` / `TO 31/07/2026` — the period end, as banks write it.
_TO = re.compile(r"\bTO\s+(\d{1,2})[-/](\d{1,2})[-/](\d{2,4})\b", re.I)


def stated_rate(description):
    """The annual rate the bank printed, as a fraction. None when it printed none."""
    m = _RATE.search(str(description or ""))
    if not m:
        return None
    try:
        r = Decimal(m.group(1)) / Decimal(100)
    except InvalidOperation:
        return None
    # A "rate" outside this band is not a rate — it is a reference number with a percent
    # sign near it, or a promotional string. Refusing is cheaper than a false proof.
    return r if Decimal("0.0001") < r < Decimal("1") else None


def stated_period_end(description, fallback=None):
    """The period end the narrative names, else the row's own date."""
    m = _TO.search(str(description or ""))
    if not m:
        return fallback
    d, mo, y = (int(x) for x in m.groups())
    if y < 100:
        y += 2000
    try:
        return date(y, mo, d)
    except ValueError:
        return fallback


def _start_of(end, window):
    if window == "month":
        first = end.replace(day=1)
        return first - timedelta(days=1)
    if window == "quarter":
        return end - timedelta(days=91)
    return end - timedelta(days=365)


def accrual_days(series, start, end, expect="drawn"):
    """Balance-days on which interest could actually accrue, over (start, end].

    Returns (balance_days, days_counted) with `balance_days` always POSITIVE — the
    magnitude owed (or held) summed over the days it stood.

    A balance persists until the next movement, so each observation is weighted by the
    days it stood — not a mean of the observations, which would let a dozen transfers on
    one afternoon outvote three weeks of being overdrawn.

    ONLY QUALIFYING DAYS COUNT. `expect="drawn"` counts days the account was overdrawn
    and ignores days in credit; `expect="credit"` does the reverse. Counting both and
    letting them cancel is what made October 2024 miss — see the module docstring.

    A point dated exactly `end` is weighted zero days, which is why the charge being
    explained cannot lift its own average. That is a real property of the arithmetic and
    not the guard: the caller excludes the charge by id, because a bank that posts
    interest on the 1st of the following month would land it INSIDE the next window."""
    if not series or end <= start:
        return ZERO, 0

    def _counts(bal):
        return bal < 0 if expect == "drawn" else bal > 0

    # WHERE PRICING CAN HONESTLY BEGIN.
    #
    # Seeding at `start` with a zero balance treats days we know nothing about as days
    # the account was flat, and flat days are FREE days: July 2024 opened three weeks
    # before this facility's first statement row, those weeks priced at nil, and a
    # perfectly good charge reproduced at 32% of itself. Unknown is not nil.
    #
    # So when the window opens before anything we hold, pricing starts where the history
    # does and `days` says so. No history is invented and no threshold is guessed - if
    # the missing stretch was material the day count falls with it and the charge simply
    # fails to reproduce, which is the correct outcome for a period we cannot price.
    first_known = series[0][0]
    prev = start if first_known <= start else first_known
    cur = ZERO
    if prev >= end:
        return ZERO, 0

    total, days = ZERO, 0
    for when, bal in series:
        if when <= prev:
            cur = bal
            continue
        if when > end:
            break
        step = (min(when, end) - prev).days
        if step > 0 and _counts(cur):
            total += abs(cur) * step
            days += step
        prev = min(when, end)
        cur = bal
    step = (end - prev).days
    if step > 0 and _counts(cur):
        total += abs(cur) * step
        days += step
    return total, days


def average_balance(series, start, end):
    """Time-weighted average over (start, end], every day counted, signed.

    Kept because `Banking.invariants` and the account-shape observer want the plain
    average of a period. The interest arithmetic does NOT use it — see `accrual_days`."""
    if not series or end <= start:
        return ZERO, 0
    total, days, cur, prev = ZERO, 0, ZERO, start
    for when, bal in series:
        if when <= start:
            cur = bal
            continue
        if when > end:
            break
        step = (min(when, end) - prev).days
        if step > 0:
            total += cur * step
            days += step
        prev = min(when, end)
        cur = bal
    step = (end - prev).days
    if step > 0:
        total += cur * step
        days += step
    return ((total / days) if days else ZERO), days


def check(description, amount, series, when=None, expect="drawn", printed=False):
    """Does `amount` follow from the rate in `description` over `series`?

    `series` is [(date, balance)] for the charged account, ascending, in the ledger's own
    sign convention: positive is in credit, negative is overdrawn. It MUST already have
    the charge being explained removed from it — the caller holds the ids, this module
    only holds dates and numbers. `expect` is "drawn" for interest charged, "credit" for
    interest earned. `printed` says whether those balances were printed by the bank or
    walked by us, and decides which atom the result earns; it changes nothing about the
    arithmetic itself.

    Returns a record that always explains itself — `ties` is the answer, the rest is why,
    and the why is what goes in the decision record so a person can check the engine's
    arithmetic rather than take it on trust."""
    out = {"ties": False, "rate": None, "expected": None, "actual": None,
           "ratio": None, "window": None, "days": 0, "average_balance": None,
           "basis": "printed" if printed else "reconstructed", "why": ""}
    rate = stated_rate(description)
    if rate is None:
        out["why"] = "no annual rate printed on the line"
        return out
    out["rate"] = rate
    try:
        actual = abs(Decimal(str(amount or 0)))
    except InvalidOperation:
        out["why"] = "amount is not a number"
        return out
    if actual == 0:
        out["why"] = "a nil charge proves nothing"
        return out
    out["actual"] = actual
    end = stated_period_end(description, when)
    if end is None:
        out["why"] = "no period end on the line and no row date to fall back on"
        return out
    if not series:
        out["why"] = "no balance history for this account"
        return out

    # WHERE THE HISTORY ACTUALLY BEGINS. A window that opens before the first thing we
    # know about this account is not a window with a low balance in it - it is a window
    # we cannot price, and treating the unknown stretch as zero is how July 2024 lost
    # three weeks of a drawn facility and reproduced at 32%. Unknown is not nil.
    known_from = series[0][0]

    best = None
    for window in WINDOWS:
        start = _start_of(end, window)
        # THE SIGN IS EVIDENCE IN ITS OWN RIGHT, and it is applied per DAY rather than to
        # the period average. Interest charged needs the account to have been drawn;
        # interest earned needs it in credit. `accrual_days` counts only the qualifying
        # days, so a month that was half in credit is charged on its drawn half and an
        # account that was never drawn at all yields no days and cannot tie.
        bal_days, days = accrual_days(series, start, end, expect)
        if not days or bal_days <= 0:
            continue
        expected = bal_days * rate / Decimal(365)
        if expected == 0:
            continue
        ratio = expected / actual
        gap = abs(ratio - 1)
        if best is None or gap < best[0]:
            best = (gap, ratio, expected, window, days, bal_days / Decimal(days))

    if best is None:
        # TWO DIFFERENT SILENCES, NAMED APART. "We have no history covering this period"
        # is a gap in what we hold and is fixed by loading more statement; "the account
        # was never drawn" is a statement about the account and makes the charge look
        # wrong. Reporting the first as the second sends someone to query a charge that
        # is fine.
        if _start_of(end, WINDOWS[0]) < known_from:
            out["why"] = ("balance history for this account starts %s, after the "
                          "charging period ending %s opens - not enough history to "
                          "price it" % (known_from, end))
        else:
            out["why"] = ("the account was never %s over any charging period ending %s"
                          % ("overdrawn" if expect == "drawn" else "in credit", end))
        return out

    gap, ratio, expected, window, days, avg = best
    out.update({"expected": expected.quantize(Decimal("0.01")), "ratio": ratio,
                "window": window, "days": days,
                "average_balance": avg.quantize(Decimal("0.01"))})
    out["ties"] = gap <= TOLERANCE
    out["why"] = ("%s: %s balance %s over %d %s days at %s%% reproduces %s against %s "
                  "charged (%.1f%%)"
                  % (out["basis"], window, out["average_balance"], days,
                     "drawn" if expect == "drawn" else "credit",
                     (rate * 100).normalize(), out["expected"], actual,
                     float(ratio) * 100))
    return out


def atoms(result):
    """The evidence atoms this check earns, and they are not the same atom.

    A tie against balances the BANK PRINTED is the bank's stated rate meeting the bank's
    own printed position — two sources, and `arith:` is STRUCTURAL. A tie against
    balances WE RECONSTRUCTED from the movements is the feed agreeing with the feed:
    worth recording and worth a person's time, but not a second witness, so it earns
    `consistency:` which tier.py files under PATTERN beside the lexicon.

    Empty when it does not tie — a miss is a window this module guessed wrong far more
    often than it is a wrong charge, and an atom claiming otherwise would be
    manufacturing a disagreement."""
    if not result.get("ties"):
        return []
    return ["arith:interest-ties"] if result.get("basis") == "printed"         else ["consistency:interest-ties"]
