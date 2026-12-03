"""FER stage 2.5 — the ROLE DECK. What is this counterparty FOR?

THE BUG THIS EXISTS TO KILL

The mesh already knew HMRC. It knew Stripe. Both sit in the global vendor library, and
that is exactly what broke: the merchant probe answered "yes, I know this name", the
purchase path took the answer as a licence to caption a cost, and a PAYE settlement was
booked as administrative expense — wrong twice, once by doubling a charge already accrued
and once by putting a tax settlement in an operating caption.

The library knows WHO a counterparty is. Nothing knew WHAT IT IS FOR. That missing column
is this file.

    mesh    identity   "this signature is Stripe"
    deck    role       "Stripe is a PAYMENT PROCESSOR"        <- here
    events  treatment  "a processor fee is a cost; a payout is revenue"

WHY A DECK AND NOT MORE DETECTORS

One hand-written Python detector per category is a treadmill: every new spelling of every
new counterparty needs code, and the row that arrives before the code does falls through
to the merchant catch-all and is confidently wrong. Recognition is an OPEN world — it
grows forever. Treatment is a CLOSED one, because IFRS does not grow weekly.

So recognition becomes DATA (cards in `the_mind/role_deck.json`, editable by the founder,
mintable by the engine) and treatment stays AUTHORED (the event files, and the archetype
vocabulary below). A card can only ever point at an event that already exists. The engine
can learn that a new name is a tax authority; it can never invent what a tax authority
payment does to the books.

DIRECTION IS THE WHOLE TRICK

One PAYMENT_PROCESSOR card routes Stripe's fee OUT to a cost and Stripe's payout IN to
revenue. Without direction a role would need two cards that could drift apart; with it,
the same fact about the world answers both questions.

WHAT A CARD MAY NOT DO

It may not claim a row a Phase-1 bank detector already proved (a bank event is decided
before the deck is consulted, unchanged). It may not point at an event that is disabled or
absent — `unreachable()` is asserted in the test suite, which is what makes the
TAX_PAYMENT/INVESTMENT/FX_FEE class of bug impossible rather than merely fixed. And it may
not carry a person: names are matched by SHAPE, never looked up, never sent anywhere.
"""
import json
import os
import re

from ..mesh import vendor_mind as vm

# ---------------------------------------------------------------------------
# THE CLOSED VOCABULARY. Eighteen archetypes, derived from the event files rather
# than invented, and only the founder may grow this list. A role's archetype is what
# makes it legible — "SETTLE_LIABILITY" says the same thing about a tax payment, a
# supplier settlement and a card bill, which is why they are one shape and not three.
#
# The engine PROPOSES; it never appends here.
# ---------------------------------------------------------------------------
ARCHETYPES = (
    # money out
    "SETTLE_LIABILITY", "BANK_COST", "FINANCE_COST", "STAFF_COST", "OPERATING_COST",
    "ASSET_PURCHASE", "INVESTMENT_OUT", "OWNER_OUT", "PERSON_OUT",
    # money in
    "CUSTOMER_CASH", "FINANCE_INCOME", "COST_REVERSAL", "OWNER_IN", "BORROWING_IN",
    "DISPOSAL_PROCEEDS", "PERSON_IN",
    # either
    "OWN_TRANSFER", "CASH_MOVE",
)

DECK_FILE = "role_deck.json"
TIERS = ("PROVEN", "CORROBORATED")


class Card(object):
    """One learned fact about the world: this signature plays this role.

    `sig` matches the canonical signature (so 'HMRC PAYE NI 4G22MLGA' and 'HMRC VAT
    SU7SSZQ1' are both 'hmrc'); `pattern` matches the raw description for the cases where
    the shape rather than the name carries the meaning ('BACS SALES COMMISSION RUN' names
    no counterparty at all). A card needs one or the other."""

    __slots__ = ("role", "sig", "pattern", "tier", "minted_by", "hits", "contradictions",
                 "quarantined", "_rx")

    def __init__(self, d):
        self.role = d["role"]
        self.sig = (d.get("sig") or "").lower().strip()
        self.pattern = d.get("pattern") or ""
        self.tier = d.get("tier", "CORROBORATED")
        self.minted_by = d.get("minted_by", "unknown")
        self.hits = int(d.get("hits", 0))
        self.contradictions = int(d.get("contradictions", 0))
        self.quarantined = bool(d.get("quarantined", False))
        self._rx = re.compile(self.pattern, re.I) if self.pattern else None

    def matches(self, desc, sig):
        if self.quarantined:
            return None
        if self._rx is not None and self._rx.search(desc or ""):
            return "pattern:" + self.pattern[:28]
        if self.sig and (self.sig == sig or self.sig in (sig or "").split()):
            return "sig:" + self.sig
        return None

    def asdict(self):
        d = {"role": self.role, "tier": self.tier, "minted_by": self.minted_by,
             "hits": self.hits, "contradictions": self.contradictions}
        if self.sig:
            d["sig"] = self.sig
        if self.pattern:
            d["pattern"] = self.pattern
        if self.quarantined:
            d["quarantined"] = True
        return d


#: WHO COUNTS AS TESTIMONY — a whitelist, because this decides whether an atom earns the
#: highest tier there is. Excluding what is known to be machine-minted would fail open: the
#: next `minted_by` value anyone invents would be read as a person having answered, and in
#: this codebase a card marked `minted_by: "test"` did exactly that.
#: Matched against the FIRST token of `minted_by`, so "founder-seed" and "founder:answer"
#: both count and "engine:recurrence+clerk" does not.
HUMAN_MINT = ("founder", "human", "user", "owner", "accountant")


class Deck(object):
    """The role deck: roles (authored) + cards (learned). Loaded from the Mind."""

    def __init__(self, roles=None, cards=(), path=None):
        self.roles = roles or {}
        self.cards = [c if isinstance(c, Card) else Card(c) for c in cards]
        self.path = path
        self.problems = []
        self._validate()

    # ---- loading -------------------------------------------------------
    @classmethod
    def load(cls, mind_dir):
        path = os.path.join(mind_dir, DECK_FILE)
        if not os.path.exists(path):
            return cls(path=path)
        try:
            with open(path, encoding="utf-8") as fh:
                raw = json.load(fh)
        except Exception as e:
            d = cls(path=path)
            d.problems.append("unreadable deck (%s)" % type(e).__name__)
            return d
        return cls(roles=raw.get("roles") or {}, cards=raw.get("cards") or (), path=path)

    def save(self):
        """Persist. The deck is knowledge, so it is written whole and read whole —
        no partial merge that could half-apply a demotion."""
        if not self.path:
            return
        body = {"roles": self.roles,
                "cards": [c.asdict() for c in self.cards]}
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(body, fh, indent=1, sort_keys=True)
        if os.path.exists(self.path):
            os.remove(self.path)
        os.rename(tmp, self.path)

    def _validate(self):
        for name, r in self.roles.items():
            for d in ("outflow", "inflow"):
                a = (r.get("archetype") or {}).get(d)
                if a and a not in ARCHETYPES:
                    self.problems.append("role %s: unknown archetype %r for %s"
                                         % (name, a, d))
        for c in self.cards:
            if c.role not in self.roles:
                self.problems.append("card %r names role %r which is not declared"
                                     % (c.sig or c.pattern, c.role))
            if not c.sig and not c.pattern:
                self.problems.append("card for role %s matches nothing" % c.role)
            if c.tier not in TIERS:
                self.problems.append("card %r has unknown tier %r"
                                     % (c.sig or c.pattern, c.tier))

    # ---- the walk ------------------------------------------------------
    def match(self, desc, direction):
        """-> (event_name, status, [evidence]) or None.

        A card that matches but whose role declines to route this DIRECTION returns
        None: a role that only means something on the way out must not claim an
        inflow just because the name is familiar."""
        sig = vm.raw_signature(desc or "")
        for c in self.cards:
            how = c.matches(desc, sig)
            if not how:
                continue
            role = self.roles.get(c.role) or {}
            event = (role.get("event") or {}).get(direction)
            if not event:
                continue
            status = c.tier if c.tier in TIERS else "CORROBORATED"
            # THE EVIDENCE BEHIND THE CARD, not the card's own conclusion.
            #
            # This used to emit `deck:<tier>` — the card restating its confidence as though
            # that were a fact about the transaction. It is the same category error the
            # detectors made, one level down, and `recognition/tier.py` now prices atoms
            # rather than reading declarations, so a re-declared tier earns nothing at all.
            #
            # What the card actually knows is WHO said so and HOW OFTEN it has held: a card
            # a person answered is testimony, and one the engine minted from recurrence is
            # history. Both are real; neither is a tier.
            evd = ["role:" + c.role, how]
            who = re.split(r"[:\-_/ ]", str(c.minted_by or ""))[0].lower()
            if who in HUMAN_MINT:
                evd.append("answered:" + who)
            if c.hits >= 2:
                evd.append("recurrence:%dx" % c.hits)
            return event, status, evd
        return None

    def role_of(self, desc):
        c = self.card_matching(desc)
        return c.role if c else None

    def card_matching(self, desc):
        sig = vm.raw_signature(desc or "")
        for c in self.cards:
            if c.matches(desc, sig):
                return c
        return None

    def card_for(self, sig):
        sig = (sig or "").lower().strip()
        return next((c for c in self.cards if c.sig == sig), None)

    # ---- the contract --------------------------------------------------
    def targets(self):
        """Every event name any role can route to."""
        out = set()
        for r in self.roles.values():
            for d in ("outflow", "inflow"):
                e = (r.get("event") or {}).get(d)
                if e:
                    out.add(e)
        return out

    def unreachable(self, registry, structural):
        """THE ASSERTION THAT KILLS THE BUG CLASS.

        An event the Mind declares and nothing can fire is a rule that exists only as
        prose — TAX_PAYMENT sat enabled at priority 93 for months while every HMRC row
        booked as an expense, because no detector anywhere looked for it. Reachability
        stops being something to remember and becomes something checked.

        `structural` is the set of events Phase-1/Phase-2 Python detectors can raise;
        the deck covers the rest. An enabled event in neither is unreachable."""
        can = set(structural) | self.targets()
        return sorted(e.name for e in registry
                      if e.enabled and e.name != "UNKNOWN" and e.name not in can)


# ---------------------------------------------------------------------------
# THE MINTER — how the deck grows without anyone writing code.
# ---------------------------------------------------------------------------
ROLE_QUESTION = (
    "You are a bookkeeping clerk. Given a bank narrative, name the ROLE the counterparty "
    "plays. Choose EXACTLY ONE value from this list and nothing else:\n"
    "%s\n"
    "If the narrative does not clearly indicate one of these, answer UNKNOWN. "
    'Reply as JSON: {"role": "<value>"}'
)


class Minter(object):
    """Turns a repeatedly-unexplained signature into a card.

    THE RULES IT OBEYS, AND WHY EACH ONE IS THERE

    RECURRENCE FIRST, MODEL SECOND. A signature must be seen `threshold` times before a
    model is asked anything at all. One-off strings are the ones most likely to be
    mis-read, and they are also the ones where a wrong card would do the most damage —
    it would sit in the Mind claiming rows forever on the strength of a single sighting.

    THE MODEL PICKS FROM A CLOSED LIST. It is asked which of the founder's declared roles
    this is, or UNKNOWN. It cannot name a role that does not exist, and it never sees an
    account, a caption or an IFRS question — so the worst it can do is misfile a
    counterparty into an existing, already-authored treatment, which the contradiction
    counter then catches.

    UNKNOWN IS AN ANSWER, AND IT IS NOT SUCCESS. A clerk that declines mints nothing and
    the row stays parked. That is the whole point of the tier system; a minter that
    treated silence as agreement would manufacture the exact failure this work exists to
    remove.

    A PERSON IS NEVER MINTED. The signature is checked against the person guard before it
    is used or sent anywhere. A card keyed to a human name would put that name into the
    Mind permanently, and the guard exists precisely so that never happens.

    NOTHING IS MINTED PROVEN. Only the founder or the gateway can mint proof. The engine's
    own cards are CORROBORATED, flagged to review, and demotable."""

    def __init__(self, deck, ask_role=None, threshold=3, review=None, log=None):
        self.deck = deck
        self.ask_role = ask_role          # callable(desc) -> role name or None
        self.threshold = int(threshold)
        self.review = review              # callable(sig, role, detail)
        self.log = log
        self.sightings = {}
        self.minted = []

    def observe(self, desc, direction="outflow"):
        """A row nothing could explain. -> the minted Card, or None."""
        sig = vm.raw_signature(desc or "")
        if not sig or vm.looks_personal(desc or ""):
            return None
        if self.deck.card_for(sig) is not None:
            return None
        n = self.sightings.get(sig, 0) + 1
        self.sightings[sig] = n
        if n < self.threshold or self.ask_role is None:
            return None
        try:
            role = self.ask_role(desc)
        except Exception:
            # A TRANSPORT FAILURE IS NOT A DECLINE. It mints nothing either way, but the
            # sighting count is left intact so the next encounter can try again rather
            # than the signature being quietly written off as unanswerable.
            return None
        if not role or role == "UNKNOWN" or role not in self.deck.roles:
            return None
        card = Card({"role": role, "sig": sig, "tier": "CORROBORATED",
                     "minted_by": "engine:recurrence+clerk", "hits": n,
                     "contradictions": 0})
        self.deck.cards.append(card)
        self.deck.save()
        self.minted.append(card)
        if self.review:
            self.review(sig, role, "minted after %d sightings; clerk named the role" % n)
        return card

    def contradict(self, sig, why=""):
        """Evidence disagreed with a card. Two strikes and it stops claiming rows.

        A card that is wrong must be wrong OUT LOUD. Quarantine does not delete it — the
        row returns to suspense and is asked about, which is the honest state — and the
        card stays visible in the deck carrying the count that condemned it."""
        card = self.deck.card_for(sig)
        if card is None or card.tier == "PROVEN":
            return None
        card.contradictions += 1
        if card.contradictions >= 2 and not card.quarantined:
            card.quarantined = True
            if self.review:
                self.review(sig, card.role, "QUARANTINED after 2 contradictions: " + why)
        self.deck.save()
        return card


def clerk_asker(lane, roles):
    """Bind a switchboard lane to the closed-world role question.

    The lane is what makes this legal: `counterparty_role` is registered CLOSED_WORLD, so
    a clerk-class local model may hold it, and the payload is a scrubbed signature rather
    than a narrative. Nothing about accounting leaves the machine — the question is
    'what kind of business is this', which is world knowledge, not judgment."""
    names = sorted(roles)

    def ask(desc):
        sig = vm.raw_signature(desc or "")
        if not sig or vm.looks_personal(desc or ""):
            return None
        out = lane.chat_json(ROLE_QUESTION % ", ".join(names + ["UNKNOWN"]), sig,
                             max_tokens=40)
        if not isinstance(out, dict):
            return None
        role = str(out.get("role") or "").strip().upper()
        # AN OFF-SCHEMA ANSWER IS NOT A NEAR MISS. Anything outside the closed list is
        # discarded rather than fuzzily matched onto the nearest role.
        return role if role in names else None

    return ask
