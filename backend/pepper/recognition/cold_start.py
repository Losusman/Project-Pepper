"""The first occurrence of a standing charge, and what may be done about it later.

THE CONTRADICTION THIS RESOLVES

Recurrence was made cumulative so a monthly charge could earn a HISTORY witness: seen
three times, it is a standing arrangement rather than a word in a narrative. That works,
and it releases the charge from the fourth month on.

It cannot release the first. And the books have a second rule that makes that fatal
rather than merely untidy:

    January cannot close until January's items resolve.
    January's items cannot resolve on evidence that only exists in March.

So a backward-looking counter can support a later decision but must never be the ONLY
route to the first one, or every set of books stalls in its own first month waiting for
a future it is not allowed to wait for.

THE OTHER ROUTES, IN THE ORDER THEY SHOULD BE TRIED

  1. WHAT THE BANK ALREADY SAID. A fee rail is the bank classifying its own charge, and
     `EVENT_RAILS` already treats that as structural. Nothing to add - it simply has to
     be tried before anyone is asked anything.
  2. WHAT THE ACCOUNT AGREEMENT SAYS. An account whose terms name a monthly fee is an
     arrangement already declared. Onboarding is where that belongs.
  3. ONE CONFIRMATION, SCOPED TO THE SERIES. Not to the row - to the charge: this
     description, on this account. Answered once, it covers the occurrence that prompted
     it and every later one, and the deck already turns a person's answer into
     `answered:<who>`, which is STRUCTURAL and clears the bar on its own.

The distinction between a row question and a SERIES question is the whole of the user
experience here. Ten identical MONTHLY ACCOUNT FEE rows produced ten identical
unanswerable questions in the 14 September run. The same ten rows are one question, asked
once, about a charge - and the answer is durable, so it is never asked again.

REOPENING, AND THE LINE IT MUST NOT CROSS

When March's counter finally crosses the threshold, January's parked row CAN now be
decided. Whether it MAY be is a different question: if January is closed, a set of books
that quietly posts into it is a set of books nobody can rely on. So `reopen_plan` sorts
parked rows into three piles - decide now, hold as a disclosed prior-period item, or
leave alone - and never silently rewrites a closed period.
"""

#: What a series question is keyed on. NOT the bank_id: a row is one occurrence and the
#: question is about the charge, so ten rows must collapse to one ask.
KIND = "charge_series"

#: Reasons that a later fact can genuinely settle. A row that parked because two sources
#: CONFLICT is not waiting for time to pass - it is waiting for a person - and sweeping
#: it into a reopen pass would silently resolve a contradiction by re-running it.
SETTLES_WITH_TIME = ("recurrence_insufficient", "balance_history_short",
                     "provider_unavailable", "budget_exhausted")


def series_question(description, account_label, seen, need):
    """One question about a charge, not `seen` questions about rows.

    Phrased as something a person can actually answer from what they know, which
    "What economic event was this?" was not."""
    return {
        "kind": KIND,
        "ask": ("Is %r on %s a standing charge levied by the bank itself?"
                % (description[:60], account_label or "this account")),
        "why": ("Seen %d time(s) so far; %d establish it as recurring on their own. "
                "Confirming it once settles this occurrence and every later one."
                % (seen, need)),
        "scope": "every occurrence of this charge on this account",
        "answer_is_durable": True,
    }


def reopen_plan(items, recurrence, charge_key_of, closed_through, threshold_of):
    """Which parked rows a new fact has actually changed, and what may be done about them.

    `items`     bank_id -> the parked record
    `recurrence` charge key -> how many times it has now been seen
    `closed_through` the last period sealed, "YYYY-MM" or "" - rows on or before it may
                 be RE-DECIDED but never re-posted in place

    Returns three lists. Nothing is written here: deciding and doing are separate, which
    is what lets the caller refuse the third pile without having already acted on it.
    """
    decide, disclose, leave = [], [], []
    for bank_id, item in (items or {}).items():
        if (item or {}).get("state") not in ("open", "retry"):
            continue
        reason = (item or {}).get("reason") or ""
        if reason and reason not in SETTLES_WITH_TIME:
            leave.append((bank_id, item, "reason %r is not settled by waiting" % reason))
            continue
        # HAS THE FACT ACTUALLY CHANGED? A sweep that re-runs everything hopefully is a
        # sweep that hides which evidence did the work.
        if reason == "recurrence_insufficient":
            key = charge_key_of(item)
            seen = (recurrence or {}).get(key or "", 0)
            need = threshold_of(item)
            if not need or seen < need:
                leave.append((bank_id, item,
                              "still seen %d of %d" % (seen, need or 0)))
                continue
            note = "now seen %d times (needed %d)" % (seen, need)
        else:
            note = "retryable: %s" % reason

        period = str(item.get("date") or "")[:7]
        if closed_through and period and period <= closed_through:
            # THE PERIOD IS SEALED. The row can be decided; it may not be posted back
            # into a closed month. Somebody has to choose between a disclosed
            # prior-period item and leaving it, and that choice is not the engine's.
            disclose.append((bank_id, item,
                             "%s, but %s is closed through %s"
                             % (note, period, closed_through)))
        else:
            decide.append((bank_id, item, note))
    return {"decide": decide, "disclose": disclose, "leave": leave}
