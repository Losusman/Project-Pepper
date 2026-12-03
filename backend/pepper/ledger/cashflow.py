"""IAS 7 STATEMENT OF CASH FLOWS — derived from the journal, never re-keyed.

HOW A CASH FLOW IS CLASSIFIED HERE

Not by guessing from account names. Every journal entry carries a decision id; every
decision names the EVENT that caused it; every event declares an ARCHETYPE. So the chain
is evidence, end to end:

    journal entry -> decision -> event -> archetype -> IAS 7 activity

That is what the archetype vocabulary was for. A cash flow statement built by matching
account-name substrings is a second opinion about the books; this one is the books.

THE RULES THAT ARE EASY TO GET WRONG, AND ARE THEREFORE EXPLICIT

  para 9   MOVEMENTS BETWEEN CASH AND CASH EQUIVALENTS ARE NOT CASH FLOWS. Moving 50,000
           from current to savings is not an investing outflow — it is the same cash in a
           different pocket. This is the single easiest way to produce a statement that
           looks detailed and is nonsense, and Pepper sees a lot of internal transfers, so
           OWN_TRANSFER and CASH_MOVE are excluded by construction.

  para 21  INVESTING AND FINANCING ARE REPORTED GROSS. Buying a 350 machine and selling a
           20 one is two lines, not a net 330.

  para 31-34  INTEREST AND DIVIDENDS may sit in operating, investing or financing — the
           standard permits a choice and requires CONSISTENCY. So it is an entity POLICY
           here, declared once, not decided per transaction.

  para 35  TAXES ON INCOME are operating unless a specific flow can be identified with
           financing or investing.

  para 43  NON-CASH TRANSACTIONS ARE EXCLUDED. Recognising a lease creates a right-of-use
           asset and a liability and moves no money; the IAS 7 example makes the point
           precisely — 1,250 of assets acquired, 900 of it right-of-use, and only the 350
           actually paid appears in the statement. They are disclosed instead.

  para 45  THE STATEMENT MUST RECONCILE to the cash on the balance sheet.

THE INVARIANT THAT MAKES IT TRUSTWORTHY

`articulates()`. The net movement the statement reports must equal the actual movement in
the cash accounts over the same dates. A misclassified entry still nets to the same total,
but a DROPPED or DOUBLE-COUNTED one does not — and dropping is the likely failure, because
an entry whose event has no archetype mapping would otherwise vanish silently. Any entry
this module cannot classify goes to UNCLASSIFIED and is reported, never discarded.
"""
from decimal import Decimal

OPERATING, INVESTING, FINANCING = "operating", "investing", "financing"
NOT_A_FLOW = "not_a_flow"          # para 9 — inside cash and cash equivalents
# para 28 / SME s7.13: UNREALISED exchange differences on cash held in a foreign currency
# are not cash flows. Reported separately so the statement still reconciles to cash.
FX_EFFECT = "fx_effect"
UNCLASSIFIED = "unclassified"      # reported, never silently dropped

ZERO = Decimal("0.00")

# ARCHETYPE -> ACTIVITY. The unambiguous ones. Anything whose classification IAS 7 leaves
# to the entity is resolved by `Policy` below rather than being fixed here.
ACTIVITY = {
    "OPERATING_COST": OPERATING,
    "STAFF_COST": OPERATING,
    "BANK_COST": OPERATING,
    "CUSTOMER_CASH": OPERATING,
    "COST_REVERSAL": OPERATING,
    "PERSON_OUT": OPERATING,
    "PERSON_IN": OPERATING,
    "ASSET_PURCHASE": INVESTING,
    "INVESTMENT_OUT": INVESTING,
    "DISPOSAL_PROCEEDS": INVESTING,
    "BORROWING_IN": FINANCING,
    "OWNER_IN": FINANCING,
    "OWNER_OUT": FINANCING,
    # para 9: not cash flows at all
    "OWN_TRANSFER": NOT_A_FLOW,
    "CASH_MOVE": NOT_A_FLOW,
}


class Policy(object):
    """The choices IAS 7 gives an entity, made once and applied consistently (para 31).

    Defaults follow the standard's own illustrative example: interest and dividends PAID
    in operating and financing respectively, interest and dividends RECEIVED in investing.
    A different set is legitimate; changing it every period is not, which is why this is a
    declared object rather than an argument threaded through the calculation."""

    def __init__(self, interest_paid=OPERATING, interest_received=INVESTING,
                 dividends_paid=FINANCING, dividends_received=INVESTING,
                 taxes=OPERATING):
        self.interest_paid = interest_paid
        self.interest_received = interest_received
        self.dividends_paid = dividends_paid
        self.dividends_received = dividends_received
        self.taxes = taxes                      # para 35

    def asdict(self):
        return {"interest_paid": self.interest_paid,
                "interest_received": self.interest_received,
                "dividends_paid": self.dividends_paid,
                "dividends_received": self.dividends_received,
                "taxes": self.taxes}


DEFAULT_POLICY = Policy()


# ROUTE -> ACTIVITY. THE SECOND RUNG OF THE LADDER.
#
# The event is the precise answer, and sixteen decision routes do not carry one: the
# purchase path logs `route="expense"` with no event at all, and it is the commonest path
# in the system. So classification is a ladder, exactly like the evidence ladder the rest
# of the engine uses - the event where it exists, the route where it does not, and
# UNCLASSIFIED reported rather than guessed when neither answers.
#
# Declared here in full so that a route added later shows up as unclassified, loudly,
# instead of being absorbed into operating because that is the commonest bucket.
ROUTE_ACTIVITY = {
    "expense": OPERATING,
    "lease_expense": OPERATING,
    "customer_invoice": OPERATING,     # non-cash itself; the receipt that settles it is        # IFRS for SMEs 20.15 - an operating payment
    "prepaid": OPERATING,                 # cash out now, cost spread later
    "lease_exempt": OPERATING,            # IFRS 16.6 short-term/low-value: an expense
    "close_step": OPERATING,              # accruals and retranslation at close
    "lender_statement": OPERATING,        # interest and charges on a lender's statement
    "capitalise": INVESTING,              # PPE bought
    "capitalise_intangible": INVESTING,
    "purchase": INVESTING,
    "disposal": INVESTING,
    # IAS 7's own example lists "payment of lease liabilities" under FINANCING - a lease
    # is borrowing to use an asset, and the capital element repays that borrowing.
    "lease_payment": FINANCING,
    "lease_commencement": FINANCING,
    "mortgage": FINANCING,
    "loan": FINANCING,
    # a director's or other related person's loan TO the entity is borrowing (IAS 7.17(c)
    # and (d)); a loan the entity MAKES to one is an advance to another party (7.16(e))
    "related_party_loan": FINANCING,
    "related_party_advance": INVESTING,
    # para 9 - a leg still in transit is cash that has left one own-account and not yet
    # arrived in another. It is not a flow, it is a timing gap inside cash.
    "transfer_in_transit": NOT_A_FLOW,
    # These move no cash at all; they are here so that if one ever does, the mapping is
    # a decision someone made rather than a silent default.
    # IAS 7.14(a) — cash paid to suppliers for goods is OPERATING. Buying stock is one of
    # the largest operating outflows a trading company has, and leaving it unmapped would
    # drop it out of the statement entirely.
    "inventory_purchase": OPERATING,
    # The cash left for an ordinary operating cost; only its caption is unresolved. It
    # must NOT sit in unclassified — an unanswered reporting question is not the same
    # thing as money nobody can explain, and the cash flow statement should not blur them.
    "expense_review": OPERATING,
    "cost_allocation": NOT_A_FLOW,        # caption to caption; no cash
    # The IAS 2 expense moves no cash at all: Dr Cost of sales / Cr Inventory, derived at
    # close from opening + purchases - closing. The cash left when the stock was BOUGHT.
    "cost_of_sales": NOT_A_FLOW,
    "stock_count": NOT_A_FLOW,            # a person counting; nothing posts
    "invoice_open": NOT_A_FLOW,
    "contract": NOT_A_FLOW,
    "answer": NOT_A_FLOW,
    "seal": NOT_A_FLOW,
    "ask_capital_nature": NOT_A_FLOW,
    # A lease payment is FINANCING once recognised (principal) plus OPERATING
    # (interest); a 16.5-exempt one is OPERATING outright. Which it is depends on
    # the term nobody has supplied yet, so it stays unclassified rather than being
    # assigned to an activity on a guess.
    "ask_contract_terms": UNCLASSIFIED,
    # INVESTING if it bought a financial asset, OPERATING if it paid for a service.
    # Nobody has said which, so it is not assigned to an activity on a guess.
    "ask_investment": UNCLASSIFIED,
    "close_tick": NOT_A_FLOW,
    "fx_retranslation": FX_EFFECT,
    "processor_conversion": NOT_A_FLOW,       # inside the processor; the payout is the cash
    # ROUTES ADDED WITH THEIR MODULES (2026-09-30/10-01). Declared in full, because an
    # unlisted route lands in UNCLASSIFIED - visible, but a statement nobody can read.
    "employee_benefit": OPERATING,            # 7.14(d) payments to and for employees
    "employee_benefit_accrual": OPERATING,    # no cash moves; listed so it is not "unknown"
    "employee_benefit_declared": OPERATING,   # no cash moves
    "agency_sale": OPERATING,                 # no cash (clearing); the payout settles it
    "agency_commission": OPERATING,           # no cash
    "agency_settlement": OPERATING,           # remitting what was collected for principals
    "refund_granted": OPERATING,              # no cash
    "refund_settled": OPERATING,              # 7.14 - cash returned to customers
    "client_money": OPERATING,                # the firm's own leg of a client crossing
    "inventory_cost": OPERATING,              # 7.14(c) - payments to suppliers for goods
    "hire_purchase": FINANCING,               # recognition moves no cash
    "hire_purchase_payment": FINANCING,       # 7.17(e) - repayment of borrowing
    "hire_purchase_interest": OPERATING,      # interest paid, entity policy (7.31-33)
    "revenue_role": NOT_A_FLOW,               # a recorded judgement, no posting
}


def activity_of(archetype, event="", policy=None, route=""):
    """-> operating | investing | financing | not_a_flow | unclassified."""
    policy = policy or DEFAULT_POLICY
    ev = (event or "").upper()
    arche = (archetype or "").upper()

    # A PARKED ROW'S EVENT IS A CANDIDATE, NOT EVIDENCE.
    #
    # When a row parks, the engine writes the best event it could not prove - and the cash
    # HAS already moved (Dr Suspense / Cr Bank). Reading the archetype off that candidate
    # produced a real error: an unproven INTERNAL_TRANSFER classified as OWN_TRANSFER, so
    # para 9 excluded 20,000 that had genuinely left the bank and the statement stopped
    # tying to cash. The route wins here, and `suspense` is deliberately absent from
    # ROUTE_ACTIVITY so it lands in UNCLASSIFIED - which is the honest answer: money left,
    # and nobody yet knows what for. A dashboard should show that, not hide it.
    if (route or "").lower() == "suspense":
        return UNCLASSIFIED

    # The policy-dependent families first, because they are the ones the standard leaves
    # open and the archetype alone cannot settle.
    if arche == "FINANCE_COST":
        return policy.interest_paid
    if arche == "FINANCE_INCOME":
        return policy.interest_received
    if arche == "SETTLE_LIABILITY":
        # para 35: tax is operating. Repaying borrowing is financing — the same archetype,
        # two different activities, which is exactly why the EVENT is the join key and the
        # archetype is only the grouping.
        if ev in ("TAX_PAYMENT",):
            return policy.taxes
        if ev in ("LOAN_REPAYMENT", "MORTGAGE_REPAYMENT", "CREDIT_CARD_PAYMENT"):
            return FINANCING
        return OPERATING                        # a supplier settlement is operating
    hit = ACTIVITY.get(arche)
    if hit:
        return hit
    # RUNG TWO: no event, or an event with no archetype. `suspense` is deliberately absent
    # from ROUTE_ACTIVITY - parked cash HAS moved and nobody yet knows what for, so it
    # belongs in `unclassified` where a dashboard can show it as exactly that.
    return ROUTE_ACTIVITY.get((route or "").lower(), UNCLASSIFIED)


def cash_accounts(coa, registered=()):
    """Which accounts ARE cash and cash equivalents (para 6-9).

    Overdrafts repayable on demand form part of cash where they are an integral part of
    cash management (para 8), so a registered bank control counts whichever side it sits."""
    names = set(registered or ())
    for acc, kind in (coa or {}).items():
        if acc in names:
            continue
        if kind == "asset" and (acc in ("Bank", "Other own accounts",
                                        "Transfers in transit")
                                or acc.startswith(("Bank", "Petty cash"))):
            # "Other own accounts" and "Transfers in transit" are the entity's OWN money
            # by definition. Leaving them out made a transfer to savings look like 20,000
            # of cash leaving the business - para 9 exists precisely to stop that.
            names.add(acc)
    return names


def _cash_delta(entry, cash):
    """The signed movement in CASH caused by one journal entry."""
    total = ZERO
    for acct, amt, side in entry.get("lines") or []:
        if acct in cash:
            v = Decimal(str(amt))
            total += v if side == "dr" else -v
    return total


def classify(entries, decisions, registry, cash, policy=None, start="", end=""):
    """Every cash-touching entry, tagged with its IAS 7 activity.

    -> [{date, narrative, amount, activity, event, archetype, decision_id}]

    An entry with no decision, or an event with no archetype, lands in UNCLASSIFIED. It is
    never dropped: a statement that silently omits what it did not understand would still
    foot, and would be wrong in a way nothing could see."""
    policy = policy or DEFAULT_POLICY
    by_did = {}
    for d in decisions or []:
        did = d.get("decision_id")
        if did:
            by_did.setdefault(did, d)
    events = {e.name: e for e in (registry or [])}

    out = []
    for e in entries or []:
        day = str(e.get("date") or "")[:10]
        if start and day < start:
            continue
        if end and day > end:
            continue
        delta = _cash_delta(e, cash)
        if delta == 0:
            continue                            # para 43 — no cash moved
        dec = by_did.get(e.get("did")) or {}
        ev_name = (dec.get("event") or "").upper()
        ev = events.get(ev_name)
        arche = getattr(ev, "archetype", "") if ev else ""
        act = activity_of(arche, ev_name, policy, dec.get("route", ""))
        out.append({"date": day, "narrative": e.get("narrative", ""),
                    "amount": delta, "activity": act, "event": ev_name,
                    "archetype": arche, "decision_id": e.get("did"),
                    "route": dec.get("route", "")})
    return out


def statement(ledger, entries, decisions, registry, start, end, policy=None,
              registered=(), opening_cash=None):
    """The IAS 7 statement, direct-method shape, derived from the journal.

    Direct rather than indirect on purpose: para 19 encourages it, and Pepper has the one
    thing that makes it easy and most systems lack — every cash movement already carries
    the event that caused it, so gross receipts and payments need no reconstruction."""
    policy = policy or DEFAULT_POLICY
    cash = cash_accounts(getattr(ledger, "coa", {}), registered)
    entries = list(entries or [])
    rows = classify(entries, decisions, registry, cash, policy, start, end)

    buckets = {OPERATING: [], INVESTING: [], FINANCING: [],
               NOT_A_FLOW: [], UNCLASSIFIED: [], FX_EFFECT: []}
    for r in rows:
        buckets[r["activity"]].append(r)

    def total(act):
        return sum((r["amount"] for r in buckets[act]), ZERO)

    def lines(act):
        """Gross, grouped by event (para 21 — investing and financing are not netted)."""
        agg = {}
        for r in buckets[act]:
            k = r["event"] or r["route"] or "UNKNOWN"
            slot = agg.setdefault(k, {"caption": k, "inflow": ZERO, "outflow": ZERO})
            if r["amount"] >= 0:
                slot["inflow"] += r["amount"]
            else:
                slot["outflow"] += r["amount"]
        return [dict(v, net=v["inflow"] + v["outflow"])
                for v in sorted(agg.values(), key=lambda x: x["caption"])]

    op, inv, fin = total(OPERATING), total(INVESTING), total(FINANCING)
    unc = total(UNCLASSIFIED)
    # UNEXPLAINED CASH IS STILL CASH.
    #
    # Leaving it out of the net was a real bug: the statement closed 20,000 above the
    # bank because a parked transfer had genuinely left and was reported nowhere. IAS 7.45
    # requires the statement to reconcile to the cash on the balance sheet, and it cannot
    # do that while quietly omitting what it did not understand.
    #
    # So it is IN the net and ON the face, the same call as showing Suspense on the
    # balance sheet: unexplained money is a number the owner should see, not one tucked
    # into a note. It shrinks to zero as the inbox questions get answered.
    fxe = total(FX_EFFECT)
    net = op + inv + fin + unc + fxe

    if opening_cash is None:
        opening_cash = _cash_at(entries, cash, before=start)
    closing_cash = opening_cash + net

    return {
        "period": {"start": start, "end": end},
        "policy": policy.asdict(),
        "cash_accounts": sorted(cash),
        "operating": {"lines": lines(OPERATING), "total": op},
        "investing": {"lines": lines(INVESTING), "total": inv},
        "financing": {"lines": lines(FINANCING), "total": fin},
        "net_increase": net,
        # para 28: not a cash flow, but part of the change in cash - shown on its own line
        "fx_effect": fxe,
        "cash_at_start": opening_cash,
        "cash_at_end": closing_cash,
        # para 9 — shown so a reader can see they were considered and excluded, rather
        # than wondering where the internal transfers went.
        "excluded_internal": {"count": len(buckets[NOT_A_FLOW]),
                              "gross": sum((abs(r["amount"])
                                            for r in buckets[NOT_A_FLOW]), ZERO)},
        # never silently dropped
        "unclassified": {"count": len(buckets[UNCLASSIFIED]),
                         "total": unc,
                         "lines": lines(UNCLASSIFIED),
                         "rows": buckets[UNCLASSIFIED][:50],
                         "note": "cash that moved before its reason was established - "
                                 "included in the net movement, resolved through the inbox"},
    }


def _cash_at(entries, cash, before=""):
    """Cash balance immediately before `before` — the opening figure (para 45)."""
    bal = ZERO
    for e in entries or []:
        if before and str(e.get("date") or "")[:10] >= before:
            continue
        bal += _cash_delta(e, cash)
    return bal


def articulates(stmt, ledger, registered=()):
    """THE INVARIANT. The statement's net movement must equal the real movement in cash.

    A misclassification still foots — moving a row from investing to operating changes
    neither total. A DROPPED row does not, and dropping is the likely failure: an event
    with no archetype would otherwise vanish and the statement would look complete.

    -> (ok, detail)"""
    cash = cash_accounts(getattr(ledger, "coa", {}), registered)
    actual = sum((Decimal(str(ledger.balance(a))) for a in cash), ZERO)
    expected = stmt["cash_at_end"]
    ok = actual == expected
    return ok, "statement closes at %s, cash accounts hold %s" % (expected, actual)


def non_cash(ledger, entries, decisions, registry, start, end, registered=()):
    """Para 43 — transactions that changed the books and moved no money.

    Recognising a lease is the case that matters for Pepper: a right-of-use asset and a
    liability appear, cash does not move, and the statement must EXCLUDE it and disclose
    it. The IAS 7 example makes the same point — 1,250 acquired, 900 of it right-of-use,
    and only the 350 paid in cash appears."""
    cash = cash_accounts(getattr(ledger, "coa", {}), registered)
    by_did = {d.get("decision_id"): d for d in (decisions or []) if d.get("decision_id")}
    out = []
    for e in entries or []:
        day = str(e.get("date") or "")[:10]
        if (start and day < start) or (end and day > end):
            continue
        if _cash_delta(e, cash) != 0:
            continue
        dec = by_did.get(e.get("did")) or {}
        if dec.get("route") in ("seal", "answer"):
            continue
        gross = sum((Decimal(str(a)) for _, a, sd in (e.get("lines") or [])
                     if sd == "dr"), ZERO)
        out.append({"date": day, "narrative": e.get("narrative", ""),
                    "amount": gross, "event": dec.get("event", ""),
                    "route": dec.get("route", "")})
    return out
