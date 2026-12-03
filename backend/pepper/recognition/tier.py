"""THE TIER IS A FUNCTION OF THE EVIDENCE. It is never declared.

THE ONE LINE THAT EXPLAINS THE LAST FOUR RUNS

    event BANK_FEE  |  tier CORROBORATED  |  evidence: pattern:fee; merchant:none

The record says "I did not identify the merchant" and posts anyway at the second-highest
confidence tier. It is not a lie — every field is accurate — it is a CATEGORY ERROR: the
tier was typed in by whoever wrote the detector, next to the evidence, as though it were
another piece of evidence. Nothing ever checked that the one followed from the other.

Every guard in Pepper protects against the model being wrong, and the model was not wrong.
None of the ~£16m of misstatement came from an LLM. It came from deterministic detectors
asserting confidence they had not earned: `reserve` inside `RESERVED`, `fee` inside
`ADVISORY FEE`, 107 of 107 Bank charges rows citing `merchant:none`. Deterministic is not
the same as correct, and the rules were trusted in a way the model never was.

So detectors lose the right to name a tier. They emit ATOMS — statements about what was
found — and this module, the only one permitted to, works out what that is worth.

THE FAMILIES

    STRUCTURAL   the bank or a register ASSERTED THE EVENT. Not read out of prose:
                 rail:fee · payable:<invoice> · receivable:<invoice> · paired:<leg>
    TRANSPORT    the bank named how money MOVED, not what it was:  rail:card_payment
    IDENTITY     a party is known:   merchant:<name> · role:<r> · registry:<own account>
    PATTERN      words matched words:         pattern:<name>
    HISTORY      this has happened before:    recurrence:<n> · history:<what>
    ABSENCE      the engine LOOKED AND FOUND NOTHING:      merchant:none · registry:none
    CONFLICT     two sources disagree:        conflict:direction · conflict:amount

THE ABSENCE RULE IS THE POINT

`merchant:none` is a GOOD atom. It is the engine being honest about what it does not know,
and the audit trail was full of it — 199 times in one run. Honesty has to COST confidence,
never buy it. So any absence atom caps the tier at INFERRED however much else is present,
and absence stops being a permission because it can no longer set a tier.

A CONFLICT IS WORSE THAN AN ABSENCE

Ten rows, £18.5m, 324 direction errors: the feed's sign said money in and the narrative
said money out, and the engine quietly preferred the prose. Disagreement between two
sources is not weak evidence, it is a reason to stop — so it floors the tier at UNKNOWN and
the row parks with both readings shown.

WHAT IS NOT DECIDED HERE

Whether a tier is high enough to post. That belongs to the RULE being cited — a £40 bank
charge and a £6.5m capitalisation are not the same decision and must not face one global
threshold. This module answers "how good is this evidence"; the rule answers "is that good
enough for what I am about to do".
"""

NOT_APPLICABLE = "not_applicable"
STRUCTURAL = "structural"
TRANSPORT = "transport"
IDENTITY = "identity"
PATTERN = "pattern"
HISTORY = "history"
ABSENCE = "absence"
CONFLICT = "conflict"
UNRECOGNISED = "unrecognised"

#: atom prefix -> family. The vocabulary is CLOSED and declared in one place; an atom whose
#: prefix is not here is UNRECOGNISED and earns nothing, and `unclassified()` names it so a
#: new atom cannot be introduced that silently contributes to a tier.
FAMILY = {
    "rail": TRANSPORT,          # ...unless the code names the event: see EVENT_RAILS
    "registry": IDENTITY,       # names a party — our own account — not the event
    # A PERSON ASSERTED IT. The strongest evidence obtainable — stronger than the bank's
    # own code, because a human who knows the business answered the question directly. It
    # is also the only atom that can be WRONG in a way no arithmetic will catch, which is
    # why the deck quarantines a card its contradictions have discredited.
    "answered": STRUCTURAL,
    "payable": STRUCTURAL,
    "receivable": STRUCTURAL,
    "paired": STRUCTURAL,
    "statement": STRUCTURAL,
    # THE INSTRUMENT THE EVENT HAPPENED TO, as ONBOARDING declared it — never as the
    # engine inferred it. `account_shape.json` holds a subtype derived from behaviour and
    # that one must never be used here: a type read out of the same rows it is being used
    # to corroborate is one source agreeing with itself.
    #
    # IDENTITY, not STRUCTURAL. The register asserts what the ACCOUNT is, not that this
    # event occurred — so with the lexicon it earns CORROBORATED, which is the bar these
    # events ask for, and never PROVEN on its own.
    "account": IDENTITY,
    "merchant": IDENTITY,
    "sig": IDENTITY,            # the vendor signature matched a known counterparty
    "role": IDENTITY,
    "customer": IDENTITY,
    "provider": IDENTITY,
    "card": IDENTITY,
    # ARITHMETIC. The bank stated a rate and printed the balances; the charge either
    # follows from them or it does not. That is the bank asserting the event and the
    # engine checking the assertion — structural, and the only atom here that can be
    # RE-DERIVED by anyone who doubts it. See fer/interest_check.py.
    "arith": STRUCTURAL,
    # THE SAME ARITHMETIC, AGAINST BALANCES WE WALKED RATHER THAN BALANCES THE BANK
    # PRINTED — and that is a different kind of fact, so it gets a different prefix.
    #
    # `arith:` is the bank's stated rate meeting the bank's own printed position: two
    # sources, STRUCTURAL. `consistency:` is the bank's stated rate meeting a balance
    # history Pepper reconstructed from the very feed the charge arrived on. It is real
    # evidence — a charge at twice the rate or on an account never drawn still fails it,
    # and anyone may re-derive it — but it is ONE source checked against itself, and
    # filing it as a second family would let a feed corroborate a feed.
    #
    # PATTERN, therefore: it lands in the same family as the interest lexicon it is
    # agreeing with, adds no family of its own, and cannot lift a row's tier alone. The
    # part_A corpus carries no printed balance in any of its seven columns, so in
    # practice today this is the one that fires and `arith:` never does.
    "consistency": PATTERN,
    "pattern": PATTERN,
    # the description has the SHAPE of a human name. A pattern like any other — it is the
    # text matching a form, not a person being identified — and it was unrecognised here,
    # so `PERSON_PAYMENT` was scoring on its rail alone.
    "person": PATTERN,
    # THE ROW QUOTES ONE OF OUR DOCUMENT NUMBERS. Text matching a form, exactly like
    # `person:` - it says a document with that number exists somewhere, never what the
    # document says. So it is a PATTERN: with a named counterparty it makes two
    # independent families (a customer receipt), and on its own it makes nothing.
    "invoice": PATTERN,
    "recurrence": HISTORY,
    "history": HISTORY,
    "conflict": CONFLICT,
}

#: RAILS THAT NAME THE EVENT, not merely how the money travelled.
#:
#: `rail:fee` is the bank saying "this is a fee" — the counterparty's own classification of
#: what happened, which is the strongest evidence obtainable and is why BANK_FEE on a fee
#: rail is PROVEN. `rail:card_payment` says a card was used; it is silent about what was
#: bought, and treating the two alike promoted every merchant purchase to PROVEN on the rail
#: alone — the precise failure `_merchant_purchase` had already been written to avoid, its
#: comment reading "the rail stays admissible as weak evidence, at INFERRED".
#:
#: So the prefix is not enough. A rail earns STRUCTURAL only when the bank's code IS an
#: economic classification; every other rail is TRANSPORT — real evidence, weak evidence.
EVENT_RAILS = ("fee", "atm", "fx", "deposit", "topup", "interest", "card-credit",
               "chargeback", "reversal")

#: The value that turns any atom into its own negation. `merchant:none` is an ABSENCE
#: whatever family `merchant` belongs to — the family says what was looked for, this says
#: it was not found.
NOTHING = ("none", "", "unknown", "null")

#: THREE STATES, NOT TWO — and the middle one is the whole fix.
#:
#: `merchant:none` on a bank fee was honest and wrong-headed. A bank charging its own
#: customer HAS no merchant, so looking for one and reporting its absence answers a
#: question that should never have been asked — and because absence caps the tier, it
#: capped every bank-originated event at INFERRED permanently, against events that
#: demand CORROBORATED. 228 rows and 4.01m in one corpus, every one correctly identified
#: and none of them able to clear a bar no evidence it could produce would ever reach.
#:
#:   required and missing   -> ABSENCE. Blocks. That rule was earned and stays.
#:   not applicable         -> NOT_APPLICABLE. Contributes nothing, blocks nothing.
#:   present                -> its family, as before.
#:
#: The distinction is the EVENT's to make, not this module's: a merchant is required for
#: a purchase and meaningless for a bank charge. The event declares it (see
#: `fer/events.py` evidence spec) and the detector marks the atom accordingly.
INAPPLICABLE = ("n/a", "na", "not-applicable", "inapplicable")

TIERS = ("UNKNOWN", "INFERRED", "CORROBORATED", "PROVEN")


def _split(atom):
    head, _, tail = str(atom or "").partition(":")
    return head.strip().lower(), tail.strip().lower()


def family(atom):
    """Which family an atom belongs to — ABSENCE overriding whatever it names."""
    head, tail = _split(atom)
    if head not in FAMILY:
        return UNRECOGNISED
    # NOT APPLICABLE IS NOT A MISSING ANSWER. It is the statement that the question does
    # not arise, and a question that does not arise cannot cost confidence.
    if FAMILY[head] != CONFLICT and tail in INAPPLICABLE:
        return NOT_APPLICABLE
    if FAMILY[head] != CONFLICT and tail in NOTHING:
        return ABSENCE
    if head == "rail":
        return STRUCTURAL if tail in EVENT_RAILS else TRANSPORT
    return FAMILY[head]


def unclassified(atoms):
    """Atoms this module does not recognise. Reported rather than ignored: an atom that
    contributes nothing AND says nothing about itself is how a detector quietly stops
    earning what its author believed it earned."""
    return sorted(set(a for a in atoms if family(a) == UNRECOGNISED))


def tier_of(atoms):
    """The tier these atoms earn. The only function in the codebase permitted to say."""
    fams = set(family(a) for a in atoms)
    if CONFLICT in fams:
        return "UNKNOWN"
    # NOT_APPLICABLE is deliberately absent from this set AND from the absence check
    # below: it neither earns nor costs. It exists so that "there is no merchant here"
    # can be said without being heard as "I could not find the merchant".
    earning = fams & {STRUCTURAL, TRANSPORT, IDENTITY, PATTERN, HISTORY}
    if not earning:
        return "UNKNOWN"
    # A DIRECT ASSERTION OUTRANKS THE ABSENCE OF SOMETHING ELSE.
    #
    # The absence rule exists because `pattern:fee; merchant:none` was posting at
    # CORROBORATED — honesty about what was not found was BUYING confidence, and it must
    # cost it instead. That is still true and still enforced below.
    #
    # But it was written when no atom could outrank a pattern. `arith:interest-ties` can:
    # it is the bank's own stated rate reproducing the bank's own printed balances, and
    # not knowing the TRANSPORT CODE of a row whose amount has been re-derived from first
    # principles says nothing against it. `OVERDRAFT INTEREST 21% APR` carried
    # `rail:unknown`, so a proof would have been capped at INFERRED by an absence of
    # something irrelevant to it.
    #
    # Measured before changing: across 2,820 event records in a full corpus run, ZERO
    # carried a structural atom and an absence together. This reorders nothing that
    # exists — it only stops the new proof being thrown away.
    if STRUCTURAL in fams:
        return "PROVEN"
    if ABSENCE in fams:
        return "INFERRED"
    # two INDEPENDENT kinds of evidence, or one. A pattern plus a merchant is a different
    # thing from a pattern twice: the second is one lexicon agreeing with itself.
    return "CORROBORATED" if len(earning) > 1 else "INFERRED"


def rank(t):
    return TIERS.index(t) if t in TIERS else 0


def explain(atoms):
    """The tier and WHY, for the decision record. A tier without its grounds is exactly the
    string that caused this — a number next to some evidence, with nothing joining them."""
    t = tier_of(atoms)
    fams = {}
    for a in atoms:
        fams.setdefault(family(a), []).append(a)
    why = "; ".join("%s: %s" % (f, ", ".join(sorted(v)))
                    for f, v in sorted(fams.items()))
    return {"tier": t, "atoms": list(atoms), "families": why,
            "capped_by": (CONFLICT if CONFLICT in fams else
                          ABSENCE if ABSENCE in fams else None),
            "unrecognised": unclassified(atoms)}
