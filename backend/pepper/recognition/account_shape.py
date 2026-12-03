"""WHAT KIND OF ACCOUNT IS THIS? — read off behaviour, never off the label.

WHY THIS EXISTS

`Account.subtype` decides whether a balance is an ASSET or a LIABILITY, which GL control it
posts to, whether interest credited is income or a reduction of debt, and whether the
statement is a record of spending or a debt schedule. It is the single most consequential
fact about an account, and today it arrives as a string at onboarding and is believed.

That is usually fine and occasionally very wrong. An aggregator's `subtype` is frequently
missing or stale; an overdraft facility almost always presents as a current account with a
negative balance; and a business will connect a "business current" it actually runs as a
savings pot. Nothing checks, so a wrong subtype moves millions across the balance sheet in
silence — a mortgage read as an asset, a client account read as the entity's own cash.

So this reads the account's BEHAVIOUR and says what it looks like. It never re-tags: a
disagreement with what onboarding declared is a `conflict:` atom, which floors the tier at
UNKNOWN and becomes a question. Checking is the job; overriding is not.

TWO RULES THAT SHAPE THE WHOLE MODULE

  RAW SIGNALS ONLY. Nothing the engine classified may be read here. `interest_event` needs
  `account.family` to tell interest income from a finance cost; overdraft-interest detection
  needs to know it is an overdraft. Feeding those back in would be a circle that always
  agrees with itself. So this sees dates, signed amounts, descriptions, currency and the
  opening balance — the things the bank wrote down — and nothing else.

  PRESENCE SCORES, ABSENCE ONLY EXCLUDES. The tempting discriminator between savings and
  current is "no direct debits" — and absence-as-evidence is the bug class this project
  keeps finding. So a missing signal can RULE A SHAPE OUT (an account running card payments
  is not a savings account) and can never rule one IN. Every atom emitted here is something
  that was actually observed.

WHAT IT CANNOT DO

  client money. Two accounts in the corpus are client accounts, and no behavioural signal
  reaches that: client money is a legal fact about whose money it is, and it looks exactly
  like an ordinary current account from the feed. It has to come from onboarding.

  mortgage vs loan. Both are regular near-equal debits to a single lender, and the CADENCE
  cannot tell them apart. What can is the lender's own word for it in the narrative, or a
  reference supplied at onboarding. With neither, the pair is reported as ambiguous rather
  than guessed.
"""
import re
from decimal import Decimal

from . import tier as tr

ZERO = Decimal("0.00")

#: Minimum evidence before any shape is proposed. A proportion needs a population: one
#: interest credit in a three-row account is not a savings account, it is three rows.
MIN_ROWS = 12
MIN_MONTHS = 3
#: Months overdrawn, as a share of months observed, before the balance says "facility"
#: rather than "a bad month".
OVERDRAWN_SHARE = Decimal("0.6")
#: How alike a lender's monthly debits have to be. A repayment schedule varies (the interest
#: split moves) but not much; a supplier does not repeat to within a few per cent for a year.
REPAYMENT_SPREAD = Decimal("0.15")
REPAYMENT_MIN_MONTHS = 6
#: This many distinct counterparties and the account is TRADING, not servicing a facility.
#:
#: The count, not a rail word, is what separates them. The first version looked for direct
#: debits and standing orders and found almost none: these businesses pay by CHAPS and FPS,
#: and an overdraft account running 300 CHAPS payments to named suppliers scored as having
#: no spending at all. A lender statement normalises to about three signatures — the advance,
#: the interest charge, the repayment — so the gap between the two is wide and the exact
#: threshold does not matter much.
TRADING_PARTIES = 8

#: Word-bounded, and each with the thing it must NOT match. A bare `\binterest\b` would
#: claim INTEREST-FREE CREDIT, and `\bdd\b` sits inside plenty of reference codes.
SIGNALS = (
    ("credit-interest", r"\b(credit interest|gross interest|interest paid|aer)\b",
     r"interest[- ]free"),
    ("direct-debit", r"\b(direct debit|\bdd\b|dd ref)\b", r"dividend"),
    ("standing-order", r"\b(standing order|\bs/?o\b)\b", None),
    ("card-payment", r"\b(card payment|contactless|chip and pin|pos |atm|cashpoint)\b", None),
    ("overdraft", r"\b(o/?d\b|overdraft)\b", None),
    ("salary-run", r"\b(salary|payroll|wages)\b", None),
    # A PAYMENT RAIL IN THE NARRATIVE — chaps, bacs, fps — WAS TRIED HERE AND REMOVED.
    # It lifted coverage from 35 accounts to 45 and dropped agreement from 100% to 80%,
    # because it is not diagnostic of anything: every account moves money, including the
    # facilities and the client account, and adding it made the clerk claim `current` for
    # a client account holding tenants' deposits. A check that raises false conflicts is
    # worse than one that stays quiet — each one is a question about an account that was
    # declared correctly in the first place.
    ("repayment", r"\b(repayment|redemption|instal?ment)\b", None),
    # WHICH KIND OF FACILITY, in the lender's own words. The cadence cannot tell a
    # mortgage from a loan — both are a near-equal debit to one counterparty every month
    # — but the narrative usually names it, and that is a fact the bank WROTE rather than
    # one inferred from a shape.
    ("mortgage-word", r"\bmortgage\b", None),
    ("loan-word", r"\bloan\b", r"\bloan account transfer\b"),
    # CLIENT MONEY. Narrow on purpose, and world knowledge rather than corpus knowledge: TDS,
    # the DPS and MyDeposits are the three statutory tenancy-deposit schemes, and money
    # lodged with one is by law not the agent's. It is the only client-money signal a feed
    # reliably carries — an ordinary client account looks exactly like a current account —
    # so this catches the regulated case and claims nothing about the rest.
    ("deposit-scheme",
     r"\b(tds|dps|mydeposits|deposit protection|tenancy deposit)\b", None),
)
_COMPILED = tuple((name, re.compile(pat, re.I),
                   re.compile(neg, re.I) if neg else None)
                  for name, pat, neg in SIGNALS)


def _month(iso):
    return str(iso or "")[:7]


def _seen(rows):
    """Which declared signals actually appear, and how often. Word-bounded, with each
    pattern's negative applied — the substring collisions that cost this project £4.79m all
    looked exactly like a signal like these."""
    hits = {}
    for r in rows:
        text = str(r.get("description") or "")
        for name, pat, neg in _COMPILED:
            if pat.search(text) and not (neg and neg.search(text)):
                hits[name] = hits.get(name, 0) + 1
    return hits


def _overdrawn_share(rows, opening):
    """Share of observed months that CLOSED below zero, from the account's own arithmetic.

    The feed carries no running balance — seven columns, none of them a balance — so this is
    reconstructed from the opening position plus the movements. Derived, and said to be."""
    bal = Decimal(str(opening or 0))
    by_month = {}
    for r in sorted(rows, key=lambda x: str(x.get("date") or "")):
        bal += Decimal(str(r.get("amount") or 0))
        by_month[_month(r.get("date"))] = bal
    if not by_month:
        return ZERO, 0
    under = sum(1 for v in by_month.values() if v < 0)
    return Decimal(under) / Decimal(len(by_month)), len(by_month)


def _repayment_cadence(rows):
    """-> (months on schedule, months observed) for the best direction.

    DIRECTION-AGNOSTIC, because the sign depends on whose statement it is and that is one of
    the things being worked out. On the borrower's own bank account the repayment leaves; on
    the LENDER's statement — which is what a mortgage account actually is — the repayment
    ARRIVES and the interest charge is the debit. The first version looked only at debits and
    so read every mortgage in the corpus backwards: the recurring 6,665.70 REPAYMENT RECEIVED
    was invisible and the monthly INTEREST CHARGED was taken for the schedule.

    MEDIAN, NOT MEAN, and a count of months IN BAND rather than the worst deviation. A
    facility opens with an advance — one row of 544,332.65 against monthly flows of 6,665 —
    and a max-deviation spread is destroyed by that single month while the schedule either
    side of it is regular to within a few pounds. What matters is that MOST months sit on a
    line, not that none departs from it."""
    best = (0, 0)
    for sign in (1, -1):
        per_month = {}
        for r in rows:
            amt = Decimal(str(r.get("amount") or 0)) * sign
            if amt > 0:
                m = _month(r.get("date"))
                per_month[m] = max(per_month.get(m, ZERO), amt)
        runs = sorted(per_month.values())
        if len(runs) < REPAYMENT_MIN_MONTHS:
            continue
        mid = runs[len(runs) // 2]
        if mid <= 0:
            continue
        on_schedule = sum(1 for x in runs if abs(x - mid) / mid <= REPAYMENT_SPREAD)
        if on_schedule > best[0]:
            best = (on_schedule, len(runs))
    return best


def _signature(text):
    try:
        from ..mesh import vendor_mind as vm
        return vm.raw_signature(text or "")
    except Exception:
        return re.sub(r"[^a-z ]+", " ", str(text).lower()).strip()[:24]


def _parties(rows, signature):
    return set(filter(None, (signature(str(r.get("description") or "")) for r in rows)))


def observe(rows, opening_balance=0, currency="GBP", functional="GBP",
            lender_reference="", signature=None):
    """-> {shape, atoms, tier, months, rows, excluded, ambiguous}

    `shape` is None whenever the evidence does not reach CORROBORATED, whenever two shapes
    are equally supported, or whenever there is simply not enough of the account to judge."""
    # THE MESH'S OWN NORMALISER, so one counterparty is one key. Stripping references is
    # exactly what `raw_signature` exists for, and counting raw narratives instead turns
    # every dated reference into a fresh party. It is text normalisation, not a
    # classification — nothing the engine decided reaches this module.
    signature = signature or _signature
    rows = list(rows or [])
    hits = _seen(rows)
    share, months = _overdrawn_share(rows, opening_balance)
    on_schedule, sched_months = _repayment_cadence(rows)
    parties = _parties(rows, signature)
    out = {"rows": len(rows), "months": months, "shape": None, "atoms": [],
           "tier": "UNKNOWN", "excluded": [], "ambiguous": []}

    # A DIFFERENT CURRENCY IS NOT A JUDGEMENT. The bank stated it, in a column, on every
    # row; there is nothing to infer and nothing that could disagree.
    if str(currency or "").upper() != str(functional or "GBP").upper():
        out.update(shape="fx", atoms=["statement:currency-" + str(currency).lower()],
                   tier="PROVEN")
        return out

    if len(rows) < MIN_ROWS or months < MIN_MONTHS:
        out["atoms"] = ["history:%d-rows-over-%d-months" % (len(rows), months)]
        out["ambiguous"] = ["too little of the account to judge"]
        return out

    # ---- what each shape can claim, from what was actually SEEN --------------------
    claims = {}

    # A NEGATIVE BALANCE IS NOT AN OVERDRAFT. Every liability account runs negative — that is
    # what a liability IS — so the balance alone cannot tell an overdraft facility from a
    # mortgage, and on the corpus it claimed all fifteen mortgages as overdrafts.
    #
    # What distinguishes them is what the account is USED for. An overdraft is a spending
    # account that happens to be in credit: ordinary purchases, many counterparties. A
    # facility being serviced has one counterparty and a monthly cadence. So the overdrawn
    # balance is necessary and not sufficient, and the account has to be TRADING as well.
    spending = [k for k in ("direct-debit", "standing-order", "card-payment", "salary-run")
                if hits.get(k)]
    trading = spending or (["history:%d-counterparties" % len(parties)]
                           if len(parties) >= TRADING_PARTIES else [])
    # ...and it has to be TRADING. A counterparty COUNT will not do the job: a lender
    # statement carries three narrative shapes — the advance, the interest charge, the
    # repayment — which normalise to three signatures and one counterparty. Spending is what
    # separates an overdraft from a facility, so spending is what is asked for.
    if share >= OVERDRAWN_SHARE and trading:
        atoms = ["history:overdrawn-%d-of-%d-months" % (int(share * months), months)]
        atoms.append(trading[0] if trading[0].startswith("history:")
                     else "pattern:" + trading[0])
        if hits.get("overdraft"):
            atoms.append("pattern:overdraft")
        claims["overdraft"] = atoms

    if on_schedule >= REPAYMENT_MIN_MONTHS and sched_months             and Decimal(on_schedule) / sched_months >= OVERDRAWN_SHARE:
        atoms = ["history:on-schedule-%d-of-%d-months" % (on_schedule, sched_months)]
        if hits.get("repayment"):
            atoms.append("pattern:repayment")
        # MORTGAGE AND LOAN ARE THE SAME BEHAVIOUR. What separates them is the lender's own
        # word for it, then a reference from onboarding. With neither, the pair STAYS a pair
        # — reported as ambiguous rather than settled by whichever the author wrote first.
        named = [k for k in ("mortgage-word", "loan-word") if hits.get(k)]
        if len(named) == 1:
            claims[named[0].split("-")[0]] = atoms + ["pattern:" + named[0]]
        elif lender_reference:
            claims["mortgage"] = atoms + ["statement:lender-reference"]
        else:
            claims["mortgage"] = list(atoms)
            claims["loan"] = list(atoms)

    # CLIENT MONEY BEFORE ANYTHING ELSE, because getting it wrong is the worst error here:
    # money that is not the entity's sitting in the entity's cash. An account lodging
    # deposits with a statutory scheme is holding client money whatever else it does.
    if hits.get("deposit-scheme"):
        claims["client"] = ["pattern:deposit-scheme",
                            "history:%d-counterparties-ever" % len(parties)]

    if hits.get("credit-interest"):
        # THE INTEREST ROWS ARE NOT COUNTERPARTIES. `CREDIT INTEREST 16% APR TO 31-08-24`
        # differs every month, so counting distinct narratives made a savings account look
        # like it dealt with thirty parties and the second atom was never added — leaving one
        # PATTERN, one family, and INFERRED. Ten savings accounts scored right and were
        # thrown away for want of a corroborating fact that was there all along.
        others = _parties([r for r in rows if not _COMPILED[0][1].search(
            str(r.get("description") or ""))], signature)
        atoms = ["pattern:credit-interest",
                 "history:%d-non-interest-counterparties" % len(others)]
        claims["savings"] = atoms

    # A PERSISTENTLY OVERDRAWN TRADING ACCOUNT IS LEFT AMBIGUOUS, DELIBERATELY.
    #
    # Excluding `current` when the balance is under water every month was tried and was
    # wrong. It reads plausibly — an account overdrawn twenty-five months of twenty-five is
    # operating as a facility — but it turned eight honest ties into false conflicts: those
    # accounts had a `current` claim and an `overdraft` claim of equal weight, which is
    # exactly what they are, and removing one let the other win alone and contradict a
    # declaration that was right.
    #
    # The feed cannot tell a current account running in overdraft from an overdraft facility.
    # Both trade, both are under water. Saying so is the correct answer.
    if trading:
        claims["current"] = ["pattern:" + k for k in spending[:2]] + [
            "history:%d-counterparties-ever" % len(parties)]

    # ---- ABSENCE ONLY EXCLUDES ----------------------------------------------------
    # An account running cards, direct debits or a payroll is being TRADED, whatever else it
    # looks like — so it is not a savings pot and not a repayment schedule. This direction is
    # safe: ruling a shape out on what was observed is not the same as ruling one in on what
    # was not, which is the failure this codebase keeps finding.
    if trading:
        for shape in ("savings", "mortgage", "loan"):
            if claims.pop(shape, None):
                out["excluded"].append("%s: the account is traded (%s)"
                                       % (shape, ", ".join(trading)))

    if not claims:
        out["atoms"] = ["history:%d-rows-over-%d-months" % (len(rows), months)]
        return out

    priced = sorted(((tr.rank(tr.tier_of(a)), s, a) for s, a in claims.items()),
                    reverse=True)
    best = priced[0]
    if len(priced) > 1 and priced[1][0] == best[0]:
        # TWO SHAPES, EQUALLY SUPPORTED. Reported, never resolved by ordering — a tie broken
        # silently in favour of whatever came first is half the failures in this project.
        out["ambiguous"] = [p[1] for p in priced if p[0] == best[0]]
        out["atoms"] = best[2]
        out["tier"] = tr.tier_of(best[2])
        return out
    out.update(shape=best[1], atoms=best[2], tier=tr.tier_of(best[2]))
    return out


def check(declared, claim):
    """Does behaviour agree with what onboarding said? -> (verdict, atoms, note).

    NEVER RETURNS A NEW SUBTYPE. Whether an account is an asset or a liability is not a
    thing to change out from under a set of books on the strength of a pattern count; a
    disagreement is a QUESTION, and `conflict:` is how this codebase asks one — `tier.py`
    floors any claim carrying it at UNKNOWN."""
    shape, tier = claim.get("shape"), claim.get("tier", "UNKNOWN")
    if not shape or tr.rank(tier) < tr.rank("CORROBORATED"):
        return ("no view", [], "; ".join(claim.get("ambiguous") or [])
                or "not enough evidence to hold a view")
    if not declared:
        return ("proposes", claim["atoms"],
                "onboarding declared nothing; behaviour says %s (%s)" % (shape, tier))
    if declared == shape:
        return ("agrees", claim["atoms"], "%s, %s" % (shape, tier))
    if declared == "client_money" and shape in ("fx", "current", "savings"):
        # a client account is a deposit account held FOR clients, in whatever currency
        # they fund it - "behaves like fx" is its currency, not a contradiction
        return ("agrees", claim["atoms"], "client money held as %s, %s" % (shape, tier))
    return ("conflicts", list(claim["atoms"]) + ["conflict:subtype"],
            "declared %s, behaves like %s (%s: %s)"
            % (declared, shape, tier, ", ".join(claim["atoms"])))
