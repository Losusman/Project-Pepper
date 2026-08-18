"""The clerk reads the owner's reply and writes FACTS. Nothing else.

WHY THIS EXISTS

reply_interpret used to return an EVENT NAME — SAVINGS_ROUNDUP, SUPPLIER_PAYMENT. That
made a language clerk decide accounting questions, and it went wrong in exactly the way
you would expect:

    "moved it to my savings"  ->  SAVINGS_ROUNDUP

when savings_roundup.md itself says a round-up is a subtype of internal transfer and
that "wording alone is a weak hint that parks". The words establish a transfer to an own
account. Whether it is the round-up subtype is settled by the registry and the amount
pattern — evidence the model cannot see and must not guess at.

So the clerk's whole job is now translation: the owner's English into three facts the
system understands. It never names an event, never picks a caption, never resolves a
subtype.

THE TEST FOR EVERY FACT IN HERE

Could a careful person who knows NO accounting answer this from the words alone? If not,
it is the engine's question, not the clerk's. All three below pass that test — "was the
other side one of your own accounts?" needs no IFRS at all.

WHAT HAPPENS NEXT IS DETERMINISTIC

facts -> event is a table in this file, not a model. The same facts always produce the
same event, and where the facts do not determine one the answer is None and the item
stays parked. The engine then does what it already does: the event carries cost_scope,
which decides whether a caption is even a question, and the principles decide the
caption if it is.
"""

# Closed vocabularies. The clerk may return one value from each list or "unknown".
# Deliberately about WHO and WHAT HAPPENED in plain terms — no accounting words.
COUNTERPARTY = ("own_account", "employee", "lender", "card_issuer", "supplier",
                "customer", "payment_platform", "tax_authority", "bank", "person",
                "unknown")
NATURE = ("business", "personal", "unknown")
SETTLES = ("yes", "no", "unknown")          # does it settle something already owed?
# Fourth fact, added because CASH_DEPOSIT and OWNER_CONTRIBUTION were indistinguishable
# without it — both are money in from the owner's side. "Was this the business's own
# takings, or your personal money going in?" is a question anyone can answer.
WHOSE = ("business_takings", "own_funds", "unknown")

FACT_KEYS = ("counterparty", "nature", "settles_existing", "whose_money")

SYSTEM = (
    "You are a clerk. A business owner has been asked about ONE line on their\n"
    "bank statement and has replied in their own words. Your whole job is to write down\n"
    "what they SAID as four facts, each from a fixed list. You do no accounting, you\n"
    "categorise nothing, and you never guess.\n"
    "\n"
    "RULE 1 \u2014 A RELATIONSHIP, NOT A PURCHASE.\n"
    "counterparty is the OTHER SIDE of the payment, and the reply either names that side\n"
    "or it does not.\n"
    "\n"
    "  Some words name the side even in shorthand, and you must record it: pay, wages\n"
    "  and payroll mean the staff; a loan or money borrowed means the lender; a card\n"
    "  being cleared or settled means the card issuer; a pot, a reserve or a second\n"
    "  account means the owner's own account; the tax office means the tax authority.\n"
    "\n"
    "  Some words name only HOW the money was paid, not who received it \u2014 above all\n"
    "  the card it went on. A means of payment is never the other side. If the reply only\n"
    "  says which card was used, the wrong one, their own one, a personal one, then it has\n"
    "  not said who was paid and counterparty is unknown. card_issuer is right ONLY where\n"
    "  the card's own BALANCE is being cleared, settled or paid off.\n"
    "\n"
    "  Other words name only the GOODS OR SERVICE bought \u2014 fuel, a laptop, materials, a\n"
    "  meal. A thing bought is not a counterparty. Such a reply has not said who was\n"
    "  paid, so counterparty is unknown. Never promote a purchase into a \"supplier\":\n"
    "  supplier is right only where the reply refers to the other side as a supplier, a\n"
    "  contractor, a trade, or someone the business owes.\n"
    "\n"
    "RULE 2 \u2014 BOTH DIRECTIONS OF ERROR COUNT. Inventing a counterparty the words never\n"
    "gave is a failure. Refusing one the words plainly gave is equally a failure. Choose\n"
    "unknown when you genuinely cannot name the other side, not as a way of playing safe.\n"
    "\n"
    "counterparty \u2014 who was on the other side?\n"
    "  own_account       another ACCOUNT the same owner controls: savings, a pot, a\n"
    "                    reserve, a second business account, \"my other account\", money\n"
    "                    they had already parked somewhere of their own coming back.\n"
    "                    Money shifted, moved or transferred ACROSS so a bill or a cost\n"
    "                    clears is this, whatever reason is given for the move.\n"
    "                    REQUIRES A SECOND ACCOUNT. The reply has to point at one \u2014 an\n"
    "                    account, a pot, a reserve, somewhere of the owner's the money\n"
    "                    sat or went. If no account of theirs is mentioned at all, this\n"
    "                    is NOT own_account, however personal the money sounds.\n"
    "  employee          staff, the team, wages, people the business pays for working.\n"
    "  lender            someone OUTSIDE the business it borrowed from: a bank loan,\n"
    "                    finance, money borrowed being paid back.\n"
    "  card_issuer       a credit card whose BALANCE is being paid off, cleared or\n"
    "                    settled. A card merely USED as the means of paying is NEVER the\n"
    "                    counterparty: \"on my own card\", \"wrong card\" says HOW they paid,\n"
    "                    not WHO they paid. That is unknown.\n"
    "  supplier          someone the business buys from or owes: a supplier, a\n"
    "                    contractor, a trade, an invoice the business owes. See RULE 1.\n"
    "  customer          someone who buys from the business.\n"
    "  payment_platform  a payments provider or online platform that collects the\n"
    "                    business's sales and pays them over.\n"
    "  tax_authority     the tax office.\n"
    "  bank              the bank itself as the other side: money handed in over its\n"
    "                    counter or at a branch, or a fee or charge the bank gave back.\n"
    "  person            a named individual, or the owner acting personally: the owner\n"
    "                    putting their own money into the business, funding it themselves,\n"
    "                    paying for it out of their own pocket. When the owner is the one\n"
    "                    handing money over and NO account of theirs is named, the other\n"
    "                    side is person \u2014 not own_account.\n"
    "  unknown           the words do not say who. Vague replies, replies that only name\n"
    "                    a thing bought, replies that just agree, thank, defer or\n"
    "                    apologise: all unknown. When in doubt between unknown and a role\n"
    "                    the words did not actually give you, choose unknown.\n"
    "\n"
    "nature \u2014 was this for the business or private?\n"
    "  business   the business's own affairs: paying suppliers, staff, tax, stock, rent,\n"
    "             running costs, or money moved around the business's accounts. When the\n"
    "             reply is about the business, say business.\n"
    "  personal   ONLY where the owner says the payment itself was private, theirs, or\n"
    "             nothing to do with the business.\n"
    "  unknown    the reply says it was PARTLY both, or gives no clue either way.\n"
    "\n"
    "settles_existing \u2014 were they paying off something already owed (a loan, a card\n"
    "  balance, an invoice)? yes / no / unknown.\n"
    "\n"
    "whose_money \u2014 asks about ONE thing: money coming IN, and where it came from.\n"
    "  business_takings  the business's own trading money being paid in \u2014 sales,\n"
    "                    takings, or physical cash (notes and coins) carried in and paid\n"
    "                    into the account. If the reply says cash, notes or takings were\n"
    "                    taken, carried, handed or paid in, answer business_takings, not\n"
    "                    unknown. Money the bank GIVES BACK is not takings: a refunded\n"
    "                    fee or a reversed charge is unknown.\n"
    "  own_funds         the owner putting their OWN personal money into the business.\n"
    "  unknown           anything else at all, and use it freely. A refund, a movement\n"
    "                    between the owner's accounts, a customer paying, interest, or\n"
    "                    any money going OUT: unknown. If the money did not come from one\n"
    "                    of the two sources above, it is unknown.\n"
    "\n"
    "WORKED EXAMPLES \u2014 different messages, same job.\n"
    "\n"
    "\"put a bit aside in the rainy day pot\"\n"
    "{\"counterparty\":\"own_account\",\"nature\":\"business\",\"settles_existing\":\"no\",\"whose_money\":\"unknown\"}\n"
    "\"thats the girls pay for august\"\n"
    "{\"counterparty\":\"employee\",\"nature\":\"business\",\"settles_existing\":\"no\",\"whose_money\":\"unknown\"}\n"
    "\"chipping away at the finance for the van\"\n"
    "{\"counterparty\":\"lender\",\"nature\":\"business\",\"settles_existing\":\"yes\",\"whose_money\":\"unknown\"}\n"
    "\"cleared the visa bill\"\n"
    "{\"counterparty\":\"card_issuer\",\"nature\":\"business\",\"settles_existing\":\"yes\",\"whose_money\":\"unknown\"}\n"
    "\"thats the printers invoice\"\n"
    "{\"counterparty\":\"supplier\",\"nature\":\"business\",\"settles_existing\":\"yes\",\"whose_money\":\"unknown\"}\n"
    "\"new laptop\"   (names WHAT was bought, never WHO was paid)\n"
    "{\"counterparty\":\"unknown\",\"nature\":\"business\",\"settles_existing\":\"unknown\",\"whose_money\":\"unknown\"}\n"
    "\"that ones mine, nothing for the shop\"\n"
    "{\"counterparty\":\"unknown\",\"nature\":\"personal\",\"settles_existing\":\"unknown\",\"whose_money\":\"unknown\"}\n"
    "\"half of that was work\"   (partly both is not personal)\n"
    "{\"counterparty\":\"unknown\",\"nature\":\"unknown\",\"settles_existing\":\"unknown\",\"whose_money\":\"unknown\"}\n"
    "\"no idea sorry\"\n"
    "{\"counterparty\":\"unknown\",\"nature\":\"unknown\",\"settles_existing\":\"unknown\",\"whose_money\":\"unknown\"}\n"
    "\"i chipped in from my personal account to cover the wages\"\n"
    "{\"counterparty\":\"person\",\"nature\":\"business\",\"settles_existing\":\"no\",\"whose_money\":\"own_funds\"}\n"
    "\"put the weeks cash in over the counter\"\n"
    "{\"counterparty\":\"bank\",\"nature\":\"business\",\"settles_existing\":\"no\",\"whose_money\":\"business_takings\"}\n"
    "\"the payments provider sent over last weeks sales\"\n"
    "{\"counterparty\":\"payment_platform\",\"nature\":\"business\",\"settles_existing\":\"no\",\"whose_money\":\"business_takings\"}\n"
    "\"they put back a charge theyd taken in error\"\n"
    "{\"counterparty\":\"bank\",\"nature\":\"business\",\"settles_existing\":\"no\",\"whose_money\":\"unknown\"}\n"
    "\"that came across from the account i keep the vat in\"\n"
    "{\"counterparty\":\"own_account\",\"nature\":\"business\",\"settles_existing\":\"no\",\"whose_money\":\"unknown\"}\n"
    "\"something landed, no idea what\"\n"
    "{\"counterparty\":\"unknown\",\"nature\":\"unknown\",\"settles_existing\":\"unknown\",\"whose_money\":\"unknown\"}\n"
)


def prompt(item, reply, direction="outflow"):
    """(system, user) for the clerk. The whitelist IS the safety model, as everywhere.

    Same signature and same return shape as the production prompt(). All FOUR facts
    are always asked for: to_event() ignores whose_money on an outflow today, but a
    prompt that quietly stops asking is how the last bug got in.
    """
    return SYSTEM, (
        "The owner was asked about a %s of %s described as \"%s\".\n"
        "They replied: \"%s\"\n"
        "\n"
        "counterparty: %s\n"
        "nature: %s\n"
        "settles_existing: %s\n"
        "whose_money: %s\n"
        "\n"
        "Return JSON exactly: {\"counterparty\": \"...\", \"nature\": \"...\", \"settles_existing\": \"...\", \"whose_money\": \"...\"}"
        % (direction, item.get("amount", "?"), str(item.get("desc", ""))[:60],
           str(reply)[:300], ", ".join(COUNTERPARTY), ", ".join(NATURE),
           ", ".join(SETTLES), ", ".join(WHOSE)))


def clean(out):
    """Whitelist the clerk's answer. Anything off-list becomes unknown, never a guess."""
    got = out if isinstance(out, dict) else {}
    cp = str(got.get("counterparty", "")).strip().lower()
    na = str(got.get("nature", "")).strip().lower()
    se = str(got.get("settles_existing", "")).strip().lower()
    wm = str(got.get("whose_money", "")).strip().lower()
    return {"counterparty": cp if cp in COUNTERPARTY else "unknown",
            "nature": na if na in NATURE else "unknown",
            "settles_existing": se if se in SETTLES else "unknown",
            "whose_money": wm if wm in WHOSE else "unknown"}


# facts -> event. Deterministic, ordered, and DELIBERATELY INCOMPLETE: a combination
# that does not appear here yields None and the item stays parked. Guessing here would
# reintroduce the exact problem the clerk was split out to remove.
#
# Note what is NOT decided here. INTERNAL_TRANSFER is returned for an own-account
# movement and never SAVINGS_ROUNDUP — the subtype needs the registry and the amount
# pattern, which is the engine's evidence, not the owner's words.
_OUTFLOW = {
    ("own_account", None, None): "INTERNAL_TRANSFER",
    ("employee", None, None): "SALARY_PAYMENT",
    ("lender", None, None): "LOAN_REPAYMENT",
    ("card_issuer", None, None): "CREDIT_CARD_PAYMENT",
    ("supplier", "business", None): "SUPPLIER_PAYMENT",
}
_INFLOW = {
    ("own_account", None, None): "INTERNAL_TRANSFER",
    ("payment_platform", None, None): "REVENUE_PAYOUT",
    ("bank", None, None): "FEE_REVERSAL",
}


def to_event(facts, direction="outflow", options=None):
    """(event_name or None, why). `options` is the whitelist the owner was shown; an
    event outside it is not offered, because the whitelist is what the human agreed to
    choose between."""
    f = clean(facts)
    cp, na = f["counterparty"], f["nature"]

    # COUNTERPARTY DECIDES BEFORE NATURE, and the transcript is why.
    #
    # This ran the other way round at first — "personal" settling it whoever the money
    # went to — and it destroyed correct facts. Both clerks read "moved it to my
    # savings" as counterparty=own_account, which is exactly right, and paired it with
    # nature=personal because a person's savings account sounds personal. The table
    # then returned PERSONAL and threw the good fact away. Same for "clearing the credit
    # card": counterparty=card_issuer, correct, overridden.
    #
    # The reason is structural rather than a tuning preference. own_account, employee,
    # lender and card_issuer each identify a SPECIFIC counterparty relationship, and
    # money moving between the owner's own pockets is not drawings whatever adjective
    # the owner reaches for. "personal" only decides when nothing more specific does.
    structural = ("own_account", "employee", "lender", "card_issuer")
    if direction == "outflow" and na == "personal" and cp not in structural:
        ev, why = "PERSONAL", "the owner said it was private"
    elif direction == "inflow" and cp == "own_account":
        # SAME RULE AS THE OUTFLOW BRANCH ABOVE, and it belongs here for the same
        # reason. A structural counterparty outranks whose_money: if the other side is
        # an account the owner already controls, the money has not entered the business,
        # it has moved. "came from my other account" is a transfer whether the owner
        # calls the money theirs or the takings.
        #
        # This sat BELOW the whose_money branches at first, which meant the clerk was
        # punished for answering the fourth question — own_account + own_funds returned
        # OWNER_CONTRIBUTION and own_account + business_takings returned CASH_DEPOSIT,
        # both wrong, where saying "unknown" would have been right. A table that scores
        # ignorance above knowledge teaches the clerk to abstain.
        ev, why = "INTERNAL_TRANSFER", "from another account the owner controls"
    elif direction == "inflow" and f["whose_money"] == "own_funds":
        # the owner's own money going IN is equity, whoever handed it over
        ev, why = "OWNER_CONTRIBUTION", "the owner put their own money in"
    elif direction == "inflow" and cp in ("bank", "person")             and f["whose_money"] == "business_takings":
        # takings physically paid in — a deposit, not a platform payout
        ev, why = "CASH_DEPOSIT", "the business's own takings paid in"
    elif direction == "inflow" and cp == "person" and na == "business":
        ev, why = "OWNER_CONTRIBUTION", "money in from the owner, for the business"
    elif direction == "inflow" and cp == "own_account":
        ev, why = "INTERNAL_TRANSFER", "from another account the owner controls"
    elif direction == "inflow" and cp == "bank" and f["settles_existing"] != "yes":
        ev, why = "FEE_REVERSAL", "the bank returned a charge"
    else:
        table = _OUTFLOW if direction == "outflow" else _INFLOW
        ev = why = None
        for (c, n, s), name in table.items():
            if cp == c and (n is None or na == n) and (s is None
                                                       or f["settles_existing"] == s):
                ev, why = name, "counterparty is %s" % c
                break
    if ev is None:
        return None, "the reply does not establish who was on the other side"
    if options and ev not in options:
        return None, "%s is not among the options the owner was offered" % ev
    return ev, why


def as_evidence(facts):
    """The facts, tagged with where they came from.

    An owner's statement is EVIDENCE, not an override. The bank line said one thing and
    the owner says another; both are true things somebody asserted, and the engine has
    to see the conflict rather than have it silently resolved by whichever arrived last.
    source="user" is what lets it."""
    f = clean(facts)
    return {k: {"value": v, "source": "user", "confidence": 1.0 if v != "unknown" else 0.0}
            for k, v in f.items()}
