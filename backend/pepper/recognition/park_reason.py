"""Why a row parked, said specifically enough to act on.

WHAT WAS WRONG

Ten `MONTHLY ACCOUNT FEE` rows parked in the 14 September run carrying this:

    {"event": "BANK_FEE", "status": "INFERRED", "missing": [],
     "ask": "What economic event was this?"}

`missing` is empty. The engine declined the row and could not name one thing it lacked,
then asked a person what the transaction was - about a line that says MONTHLY ACCOUNT FEE
on a bank statement. The person cannot answer that usefully, because the question is not
the real one. The real one was "this is the second time I have seen this charge and I
want a third before I treat it as standing", which needs no human at all: it needs March.

That is the absence-looks-like-success class, in the place it does the most damage - the
queue a person actually works through.

THE REMEDIES ARE DIFFERENT, SO THE REASONS MUST BE

  provider_unavailable      a service was down. Nothing was learned about this row.
                            Retry it. Do NOT ask anyone anything.
  budget_exhausted          the row hit its wall clock. Same: retry, do not ask.
  recurrence_insufficient   we have seen this charge fewer times than the event asks.
                            Time or more statement fixes it, or one confirmation
                            scoped to this charge series does.
  balance_history_short     the arithmetic could not be priced because history does not
                            cover the period. Load the earlier statement.
  sources_conflict          two things we trust disagree. This one DOES want a person,
                            and it is the only one here that is urgent.
  evidence_below_bar        genuinely identified, genuinely short of its own bar - and
                            it must still say WHICH witness is missing, never "[]".
  unidentified              we do not know what this is. The honest mystery, and the
                            only reason entitled to ask "what economic event was this?"

CONFLATING THE FIRST TWO WITH THE LAST IS THE SPECIFIC FAILURE TO AVOID. "The provider
was down" rendered as "we don't understand this transaction" sends someone to
investigate a row that was never looked at, and hides an outage inside a backlog.
"""

#: code -> (what it says, what fixes it, is it worth a person's time, may it be retried)
REASONS = {
    "provider_unavailable": (
        "A service this row needed was unreachable, so the row was never judged.",
        "Retry once the provider is back. No answer is needed from anyone.",
        False, True),
    "budget_exhausted": (
        "This row reached its time limit before the questions it asked came back.",
        "Retry. If it recurs, the limit or the provider needs attention, not the row.",
        False, True),
    "recurrence_insufficient": (
        "This charge has been seen %(seen)s time(s); %(need)s are needed before a "
        "standing arrangement is taken as established.",
        "It resolves itself as more statement arrives. To settle it now, confirm this "
        "charge series once and every occurrence follows.",
        False, True),
    "balance_history_short": (
        "The interest could not be re-derived: balance history does not cover the "
        "charging period.",
        "Load the statement covering the earlier period, then retry.",
        False, True),
    "sources_conflict": (
        "Two sources disagree about this row: %(detail)s",
        "This needs a person. A disagreement is not resolved by waiting.",
        True, False),
    "evidence_below_bar": (
        "Identified as %(event)s at %(status)s, which needs %(needs)s. Present: "
        "%(have)s. Missing: %(short)s.",
        "Supply the missing witness, or confirm the event directly.",
        True, False),
    "named_fact_required": (
        "Identified as %(event)s. One fact is missing before it can be posted: "
        "%(short)s.",
        "Answer the question on the item, or supply the document that carries it.",
        True, False),
    "treatment_unresolved": (
        "The counterparty is identified; how to recognise the purchase is not: "
        "%(short)s.",
        "Say what was bought and over what period. One answer settles the whole "
        "cost-review group, not just this row.",
        True, False),
    "unidentified": (
        "Nothing in this row identifies what it is.",
        "A person must say what this was.",
        True, False),
}

#: An atom family, in words a person reads rather than a prefix.
_SAYS = {"structural": "a record asserting the event itself",
         "identity": "something naming a party or instrument",
         "transport": "how the money travelled",
         "pattern": "the wording of the narrative",
         "history": "how often this has happened before",
         "absence": "a missing fact",
         "conflict": "a contradiction"}

_NEED = {"UNKNOWN": 0, "INFERRED": 1, "CORROBORATED": 2, "PROVEN": 3}


#: Families that are NOT witnesses and must never be listed as evidence present.
#: NOT_APPLICABLE is the whole point of the three-absence-states work - it says a
#: question should not have been asked, which is the opposite of an answer. Reading it
#: back as "present: not_applicable" would undo that distinction in the one place a
#: person actually reads.
_NON_WITNESS = ("not_applicable", "absence", "unrecognised", "conflict")


def _families(atoms, tier_mod):
    out = []
    for a in atoms or []:
        fam = tier_mod.family(a)
        if fam and fam not in out and fam not in _NON_WITNESS:
            out.append(fam)
    return out


def derive(event_name, status, needs, atoms, missing, tier_mod,
           recurrence=None, recurrence_min=None, arith=None, conflict=None):
    """The reason this row parked, as a code plus a sentence a person can act on.

    Never returns None and never returns an empty explanation: a row that parked without
    a nameable reason is the bug this module exists to stop, so the fallback still says
    which bar was missed and by what.
    """
    # 1. A CONTRADICTION OUTRANKS EVERYTHING, because it is the only one that gets worse
    #    if it is left alone.
    if conflict or any(str(a).startswith("conflict:") for a in (atoms or [])):
        detail = conflict or ", ".join(a for a in atoms if str(a).startswith("conflict:"))
        return _build("sources_conflict", {"detail": detail}, event_name)

    # 2. THE ARITHMETIC COULD NOT BE PRICED - a gap in what we hold, not in the charge.
    if arith and not arith.get("ties") and "balance history" in (arith.get("why") or ""):
        return _build("balance_history_short", {}, event_name)

    # 3. A STANDING CHARGE WE HAVE NOT SEEN ENOUGH OF YET. This is the ten bank fees.
    if recurrence_min and (recurrence or 0) < recurrence_min:
        return _build("recurrence_insufficient",
                      {"seen": recurrence or 0, "need": recurrence_min}, event_name)

    # 4. IDENTIFIED, AND SHORT OF ITS OWN BAR - and it must say short of WHAT.
    if event_name and event_name != "UNKNOWN":
        have = _families(atoms, tier_mod)
        short = list(missing or [])
        if not short:
            # THE `missing: []` CASE. The row was refused on tier arithmetic and nobody
            # wrote down what the arithmetic wanted. Say it: how many independent
            # witnesses are present and how many the event asks for.
            gap = _NEED.get(needs, 2) - _NEED.get(status, 0)
            short = ["%d more independent witness(es) - %s only says %s"
                     % (max(1, gap), " and ".join(have) or "no evidence",
                        " and ".join(_SAYS.get(f, f) for f in have) or "nothing")]
        return _build("evidence_below_bar",
                      {"event": event_name, "status": status, "needs": needs,
                       "have": ", ".join(have) or "nothing",
                       "short": "; ".join(str(x) for x in short)}, event_name)

    return _build("unidentified", {}, event_name)


def for_named_fact(event_name, missing):
    """Identified, and waiting on ONE stated fact - lease terms, whether an account is
    ours, what a purchase was for.

    Distinct from `evidence_below_bar`, which is short of a WITNESS and may be settled by
    any of several; this is short of a specific ANSWER and only that answer will do. The
    question is already written and already good - what these items lacked was a code, so
    a queue could not sort "read the lease" apart from "we have no idea what this is"."""
    short = "; ".join(str(x) for x in (missing or [])) or "an unstated fact"
    return _build("named_fact_required", {"event": event_name or "this row",
                                          "short": short}, event_name)


def for_treatment(missing):
    """Known vendor, unknown treatment.

    BP, Halfords and Applegreen are not mysteries - the mesh named them. What is missing
    is whether the purchase is consumed now or over a period, and that is a different
    question from "what is this?" put to a different person with a different answer.
    Six rows carried no code at all until this existed, and a queue cannot sort what it
    cannot name."""
    short = "; ".join(str(x) for x in (missing or [])) or "the recognition treatment"
    return _build("treatment_unresolved", {"short": short}, "MERCHANT_PURCHASE")


def for_outage(kind, detail=""):
    """A row nothing was learned about. Kept apart from every judgement reason, on
    purpose - see the module docstring."""
    code = "budget_exhausted" if kind == "budget" else "provider_unavailable"
    r = _build(code, {}, "")
    if detail:
        r["detail"] = str(detail)[:200]
    return r


def _build(code, fields, event_name):
    says, remedy, asks_person, retry = REASONS[code]
    try:
        says = says % fields if fields else says
    except (KeyError, ValueError):
        pass
    return {"reason": code, "says": says, "remedy": remedy,
            "asks_person": asks_person, "retry": retry, "event": event_name}
