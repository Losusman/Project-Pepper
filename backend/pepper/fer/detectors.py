"""FER stage 3 — event reconstruction. "What financial event best explains this line?"

TWO-PHASE ROUTER (founder's ruling): the engine never asks "which GL account is
this?" — it asks "what BANK-SIDE event happened?", and it asks that FIRST.

  Phase 1 — BANK PROTOCOL ROUTER: bank/system events (fees, interest, transfers,
      round-ups, ATM, deposits, FX, loan legs) are decided before the vendor mesh is
      consulted at all. 'ESAVINGS ACCOUNT' can never become a vendor, an expense or
      an investment — it is routed as a bank event or it parks.
  Phase 2 — COUNTERPARTY EVENTS: settlements, payouts, salary, refunds, people and
      merchant purchases, with mesh/library/subledger probes allowed.

One small detector per problem, each emitting EVIDENCE ATOMS (auditable strings like
`rail:fee`, `registry:own-account`, `payable:INV-104`) and a tier — never a
percentage. The winner is the candidate with the highest (tier, event priority).
Nothing earned -> UNKNOWN. The rail code is evidence, not truth; the LLM is not
consulted here at all — event TYPE is always proven deterministically.

The detectors READ the engine's organs through injected probes and never mutate
anything: detector, never decider of the books.
"""
import re
from decimal import Decimal

from . import events as ev
from . import interest_check as ic
from . import roles as rl
from ..recognition import tier as tr
from ..ledger import accounts as acct
from ..mesh import vendor_mind as vm


def _as_date(v):
    """`YYYY-MM-DD` -> date, or None. The normaliser hands dates around as strings and
    the interest arithmetic needs to subtract them."""
    from datetime import date as _d
    try:
        y, m, d = (int(x) for x in str(v)[:10].split("-"))
        return _d(y, m, d)
    except Exception:
        return None

_FEE_PAT = re.compile(r"\b(fee|fees|charge|charges|commission|maintenance|penalt\w*)\b", re.I)
_FX_FEE_PAT = re.compile(r"\b(non[- ]?(gbp|stg|sterling)|fx fee|currency (conversion|fee)|"
                         r"foreign exchange fee)\b", re.I)
_OD_PAT = re.compile(r"\b(o/?d|overdraft)\b", re.I)
_FEE_REV_PAT = re.compile(r"\b(fee[s]? (refund\w*|revers\w*)|charge[s]? refund\w*|"
                          r"refund of (fee|charge)s?)\b", re.I)
# strong interest lexicon (founder: 'savings' is NEVER an interest word — banks
# abbreviate, so the bare word-boundary 'interest' is not enough either)
_INT_PAT = re.compile(r"\b(interest|(credit|debit|gross|net) int|"
                      r"int(erest)? (paid|charged|earned|net))\b", re.I)
_SAVE_PAT = re.compile(r"\b(save the change|round[- ]?up|sweep|e?savings|vault|reserve|pot)\b", re.I)
#: Rails a bank uses for its OWN entries. Every other rail is a payment between parties
#: - including a direct debit, which is a third party pulling money - and cannot carry a
#: charge the bank levied on its own statement.
BANK_LEVIED_RAILS = ("unknown", "", "n/a", "none", "fee", "interest", "internal")
#: Rails that carry a payment to a NAMED third party, used to stop "sweep" claiming a
#: commission payment. The same four the bank events exclude. NOT standing orders or
#: direct debits: a standing order is how people move money into their own savings, and
#: `TRANSFER TO ESAVINGS ACCOUNT` by standing order is an internal transfer. (A direct
#: debit still cannot carry the statement witness - that is decided by the allow-list
#: BANK_LEVIED_RAILS above, not by this.)
INTER_PARTY_RAILS = ("faster_payment", "chaps", "bacs", "card")
_ROUNDUP_PAT = re.compile(r"\b(save the change|round[- ]?up|sweep)\b", re.I)
_ATM_PAT = re.compile(r"\b(atm|cashpoint|cash (wdl|withdrawal)|lnk)\b", re.I)
_DEP_PAT = re.compile(r"\b(cash|chq|cheque)\s+(dep\w*|paid in)\b", re.I)
_SAL_PAT = re.compile(r"\b(salary|payroll|wages|stipend)\b", re.I)

# WHICH WAY THE NARRATIVE SAYS THE MONEY WENT — deliberately narrow.
#
# Only "TRANSFER TO" and "TRANSFER FROM" count. A refund keeps the original purchase
# wording — "CARD PAYMENT TO NANDOS" arriving as an inflow is a refund, not a contradiction
# — and a broad reading of "to" and "from" flagged every refund in the feed. A control that
# fires on ordinary rows is switched off within a week, so it is worth less than none.
_DIR_OUT_PAT = re.compile(r"\btransfer\s+(out\s+)?to\b", re.I)
_DIR_IN_PAT = re.compile(r"\btransfer\s+(in\s+)?from\b", re.I)
# NOT A BANK FEE, however much it looks like one. `_FEE_PAT` carries the word
# "commission" because banks charge commission — and 'BACS SALES COMMISSION RUN' booked
# twenty-four contract-acquisition costs as bank charges before anyone noticed. The word
# is shared; the economics are not. A sales commission is IFRS 15.91, so the fee family
# must decline it and let the deck route it to the event that ASKS.
_NOT_BANK_FEE_PAT = re.compile(r"\b(sales|introducer|agent|broker) commission\b|\bcommission run\b", re.I)

# A BANK'S TARIFF IS A CLOSED VOCABULARY. A bank names its own charges after the service
# it charged for - the account, the month, the CHAPS payment, the unpaid item, the cash
# handled, the statement copy - and nothing else. Any other word names whose fee it is:
# `INFLUENCER FEE TF722ZH`, `CREATOR FEE`, `ADVISORY FEE`, `SALES COMMISSION`.
#
# The fee rule used to be the reverse - any fee word, unless the payee was already
# known - and "not known" is not "none": sixty influencer and creator payments a year
# booked as bank charges, PROVEN, in Pro Test 5, where the feed carries no real bank
# charge at all. A list of what is NOT a bank fee (the `_NOT_BANK_FEE_PAT` above) never
# ends; the list of what a bank charges for does. So when the WORDS alone must carry a
# bank charge, every word must be the bank's. A miss parks the row; a false hit
# misstates it - the list is kept tight on purpose.
_BANK_TARIFF = frozenset((
    "fee fees charge charges commission maintenance penalty penalties tariff "
    "account accounts acct ac monthly quarterly annual yearly service services servicing "
    "transaction transactions txn trans item items payment payments pmt "
    "chaps bacs fps faster swift sepa international intl telegraphic tt transfer "
    "transfers wire unpaid returned return rejected bounced dishonoured dishonored "
    "referral referred cheque cheques chq cash deposit deposits handling counter "
    "withdrawal atm statement statements copy duplicate card replacement debit "
    "business banking bank package plan standing order direct arrangement arranged "
    "unarranged excess limit usage late admin administration lodgement "
    "to for of on per and the in at from by period month quarter year ref").split())
_DATE_TOKEN = re.compile(r"^(\d+|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}|jan|feb|mar|apr|may|jun|"
                         r"jul|aug|sep|sept|oct|nov|dec|[a-z]{3}\d{2,4})$")


def _reads_as_bank_tariff(desc):
    """Does this narrative read as a line from a bank's own tariff - every word the
    bank's? Reference codes, numbers and dates are the bank's bookkeeping, not words."""
    toks = re.findall(r"[a-z0-9/.\-]+", str(desc or "").lower())
    words = []
    for t in toks:
        t = t.strip(".-")
        if not t or _DATE_TOKEN.match(t) or re.fullmatch(r"[\d.,]+", t):
            continue
        # a reference: six or more characters mixing letters and digits (`TF722ZH`)
        if len(t) >= 6 and t.isalnum() and re.search(r"\d", t) and re.search(r"[a-z]", t):
            continue
        words.append(t.replace("/", ""))
    return bool(words) and all(w in _BANK_TARIFF for w in words)
_OWN_PAT = re.compile(r"\b(owner|founder|capital|director)('s)?\b.*\b(fund\w*|loan|invest\w*|contribut\w*)\b"
                      r"|\bowner funding\b", re.I)
_LOAN_PAT = re.compile(r"\bloan\b.*\b(repay\w*|payment|pymt|instal\w*)\b|\b(repay\w*|pymt) loan\b", re.I)
_CC_PAT = re.compile(r"\bcredit card\b", re.I)

#: A reference shaped like an invoice number - "INV-2024-8184", "INVOICE 40192",
#: "REF SI-88231". It says a document EXISTS somewhere with that number on it; it says
#: nothing about what the document is for, which is exactly the limit of this evidence.
_INV_REF = re.compile(r"\b(?:inv(?:oice)?|si|sinv)[-_ ]?\d{2,}(?:[-_/]\d+)*\b", re.I)
PURCHASE_RAILS = ("card", "direct_debit", "standing_order", "bill_payment")

#: A payment for USE. Kept identical to `mind/moduler.LEASE_PAT` in meaning: `hire
#: purchase` is a purchase on finance, not a lease, and never matches.
_LEASE_PAT = re.compile(
    r"\blease\b|\bleasing\b|\bleased\b|\brental\b|\brent\b|\bhire\b(?!\s*purchase)|\b\w+(?<!re)(?<!p)lease\b", re.I)
#: money HELD by the lessor, not consumed - never a lease cost
_LEASE_DEPOSIT_PAT = re.compile(r"\bdeposit\b|\bbond\b|\bsecurity\b", re.I)
#: rails that carry a standing arrangement
_STANDING_RAILS = ("direct_debit", "standing_order")

# EVERY EVENT A PYTHON DETECTOR IN THIS FILE CAN RAISE — declared, not inferred.
#
# The deck covers the rest. Together the two sets must cover every enabled event in the
# Mind, and `t_no_event_is_declared_and_unreachable` asserts exactly that: an event the
# founder writes and nothing can fire is prose, not a rule. TAX_PAYMENT sat at priority
# 93 for months in that state.
#
# A test also checks this tuple against the `add("NAME"` literals in this file, so a new
# detector that forgets to declare itself fails the suite rather than going quiet.
STRUCTURAL = (
    "SAVINGS_ROUNDUP", "INTERNAL_TRANSFER", "FX_TRANSACTION_FEE",
    "OVERDRAFT_FEE", "BANK_FEE",
    "FEE_REVERSAL", "INTEREST_EARNED", "OVERDRAFT_INTEREST", "INTEREST_CHARGED",
    "ATM_WITHDRAWAL", "CASH_DEPOSIT", "FX_CONVERSION", "LOAN_REPAYMENT",
    "CREDIT_CARD_PAYMENT", "CUSTOMER_RECEIPT", "SUPPLIER_SETTLEMENT",
    "OWNER_CONTRIBUTION", "REVENUE_PAYOUT", "SALARY_PAYMENT", "REFUND_IN",
    "PERSON_PAYMENT", "PERSON_RECEIPT", "MERCHANT_PURCHASE",
    "UNAPPLIED_RECEIPT", "OPERATING_LEASE",
)


class Reconstructor:
    """Binds the event registry to the engine's probes. detect(txn) -> candidate dict:
    {event, status, evidence, missing, detail} where `event` is the Event object."""

    def __init__(self, registry, *, own_accounts=(), payout_providers=(),
                 account_probe=None,
                 settle_probe=None, merchant_probe=None, history_probe=None,
                 receivable_probe=None, deck=None, purchase_probe=None,
                 balance_probe=None, subtype_probe=None, recurrence_probe=None,
                 printed_probe=None):
        self.by_name = {e.name: e for e in registry if e.enabled}
        # THE ROLE DECK sits between the two phases. Empty is a legal state: with no
        # deck the router behaves exactly as it did before, which is what lets the deck
        # be added without a flag day.
        self.deck = deck if deck is not None else rl.Deck()
        self.misrouted = set()
        #: every time a detector's declared tier was higher than its evidence earned.
        #: Kept so the cost of the old convention can be COUNTED rather than argued about.
        self.overclaimed = []
        #: atoms emitted by a detector that `recognition/tier.py` does not classify
        self.unknown_atoms = set()
        self.own_accounts = [a.lower() for a in own_accounts]
        # THE ACCOUNT REGISTER'S OWN MATCHER, when there is one. It exists, it is correct,
        # and nothing was passing it in — so the detectors fell back on a substring list.
        self.account_probe = account_probe or (lambda txn: None)
        self.providers = [p.lower() for p in payout_providers]
        self.settle_probe = settle_probe or (lambda txn: None)      # -> open-item match
        self.merchant_probe = merchant_probe or (lambda txn: None)  # -> "mesh"|"library"|None
        self.purchase_probe = purchase_probe or (lambda txn: None)
        # THE ACCOUNT'S OWN BALANCE HISTORY -> [(date, balance)], ascending, ledger sign
        # (positive is in credit). Absent, the interest arithmetic simply does not run and
        # interest keeps the tier its words alone earn.
        self.balance_probe = balance_probe or (lambda txn: [])
        # DID THE BANK PRINT THE BALANCES, OR DID WE WALK THEM? Default False: a
        # caller that does not say must get the weaker claim, never the stronger.
        self.printed_probe = printed_probe or (lambda txn: False)
        # WHAT ONBOARDING DECLARED THIS ACCOUNT TO BE -> "overdraft" | "savings" | ... or
        # None. Never the shape the engine inferred from behaviour: that is read out of
        # the same rows it would be corroborating.
        self.subtype_probe = subtype_probe or (lambda txn: None)
        # HOW MANY TIMES THIS EXACT CHARGE HAS APPEARED ON THIS ACCOUNT -> int. A single
        # 'MONTHLY ACCOUNT FEE' is a word; the same charge on the same account twenty-five
        # months running is a standing arrangement, and that is a witness independent of
        # the lexicon that read it.
        self.recurrence_probe = recurrence_probe or (lambda txn: 0)
        self.history_probe = history_probe or (lambda cp: [])       # -> [(date, amount)]
        self.receivable_probe = receivable_probe or (lambda txn: None)  # -> open receivable

    # ---------- phase 1: bank-protocol detectors (NO mesh, NO probes*) ----------
    # (*) the single exception: a pattern-only fee consults the merchant probe as a
    #     GUARD (a real shop named "Fee's" must not become a bank charge) — read-only,
    #     never a registration, never an LLM call.
    def _registry_hit(self, txn):
        """Does this row name one of the entity's OWN accounts?

        THE REGISTER FIRST, because the register is the thing that knows. It holds
        `Metro Bank NCTech Reserve` as an object with a subtype and matches it whole-word,
        refusing aliases that cannot distinguish — "business", "card", "reserve" — because
        each of those sits inside ordinary merchant names.

        `a in low` was doing the same job with an unbounded substring test over a
        three-word config list, and it is where £4.79m went: `reserve` matched `RESERVED`,
        and a supplier payment became an internal transfer. That is the worst shape of
        error this system makes — the books still balance and the P&L is wrong.

        The config list survives as a seed for installs with no register, but it is held to
        the register's own discipline now: whole words, and never a word that names a
        category rather than an account."""
        hit = self.account_probe(txn)
        if hit:
            return hit
        low = txn.description.lower() + " " + txn.reference.lower()
        for a in self.own_accounts:
            if a and acct.distinctive(a) and re.search(
                    r"\b%s\b" % re.escape(a), low):
                return a
        return None

    def _savings_roundup(self, txn):
        if not _ROUNDUP_PAT.search(txn.description):
            return None
        reg = self._registry_hit(txn)
        if reg:
            return "CORROBORATED", ["pattern:round-up", "registry:" + reg], []
        # A ROUND-UP NEVER GOES TO SOMEONE ELSE. `FPS COMMISSION SWEEP KESTREL HOMES`
        # matched the word "sweep" and 233 corpus rows of commission paid to letting
        # agents were claimed as savings round-ups - then parked, a fake bank event in
        # suspense. On a rail that carries payments between parties, and naming none of
        # our accounts, the word describes the payment, not an internal movement: let
        # the row be identified as what it is.
        rail = str(getattr(txn, "rail", "") or "")
        if any(rail == r or rail.startswith(r + "_") for r in INTER_PARTY_RAILS):
            return None
        return "INFERRED", ["pattern:round-up"], ["own-account registry entry"]

    def _internal_transfer(self, txn):
        low = txn.description.lower() + " " + txn.reference.lower()
        reg = self._registry_hit(txn)
        if reg:
            return "CORROBORATED", ["registry:" + reg, "rail:" + txn.rail], []
        rail = str(getattr(txn, "rail", "") or "")
        if _SAVE_PAT.search(low) and not any(
                rail == r or rail.startswith(r + "_") for r in INTER_PARTY_RAILS):
            # NOT ON A RAIL THAT PAYS SOMEONE ELSE. `FPS COMMISSION SWEEP KESTREL HOMES`
            # says "sweep" and is commission paid to a letting agent: 111 corpus rows
            # that the round-up fix released were caught here instead and would have sat
            # in suspense labelled INTERNAL_TRANSFER. A sweep to our own account names
            # that account and is answered by the registry hit above.
            #
            # A SAVINGS-SHAPED NARRATIVE, and nothing else. Parks, and should: the row says
            # savings but no registered account answers to it.
            return "INFERRED", ["pattern:savings"], ["own-account registry entry",
                                                     "counter-leg"]
        # `or txn.rail == "transfer"` used to sit on the line above, claiming
        # INTERNAL_TRANSFER for EVERY row that travelled by transfer rail on the strength of
        # `rail:transfer` alone. Most transfers go to third parties — that is what the rail
        # is for — so the atom says how the money moved and nothing about whose account it
        # reached. Carrying priority 90 the claim then won the contest against real
        # candidates and parked, because its own min_status is CORROBORATED and one
        # transport atom never reaches it: `PAYROLL JULY` went to suspense with a question
        # nobody needed to answer, and the SALARY_PAYMENT that would have posted it was
        # discarded on the way. An own-account transfer needs an own account: a registry hit
        # above, a savings-shaped narrative here, or the matched counter-leg in settlement.
        return None
        return None

    def _deck_says_not(self, txn, event_name):
        """True when the deck holds a role for this counterparty that routes SOMEWHERE
        ELSE. Knowing WHO is not knowing WHAT FOR — the single lesson of the corpus run,
        and it applies to the bank-protocol phase exactly as it applies to the merchant
        path. Used as a veto only: it can stop a claim, never make one."""
        card = self.deck.card_matching(txn.description)
        # ONLY PROOF MAY VETO PROOF.
        #
        # A structural detector that PROVED its event is a bank fact. An engine-minted
        # card is a learned guess at CORROBORATED, and letting one suppress the other
        # would mean a single mis-minted card could silence the bank protocol — the deck
        # would stop being a source of knowledge and become a way to lose it. So a
        # learned card may still WIN on priority in the ordinary contest; it may not
        # veto. Only a card the founder or the gateway proved carries that authority.
        if card is None or card.tier != "PROVEN":
            return False
        routed = (self.deck.roles.get(card.role) or {}).get("event") or {}
        target = routed.get(txn.direction)
        return bool(target) and target != event_name

    def _fee_family(self, txn):
        """One family, four events (founder's fee taxonomy): FX fee, overdraft fee,
        generic service fee — reversals are detected separately on the inflow side."""
        if txn.direction != "outflow":
            return None
        if _NOT_BANK_FEE_PAT.search(txn.description):
            return None
        if _FX_FEE_PAT.search(txn.description):
            base = "PROVEN" if txn.rail == "fee" else "CORROBORATED"
            # The Mind's declared name is FX_TRANSACTION_FEE while the FILE is fx_fee.md, and
            # a scan that compared filenames rather than declared names reported this event
            # as unreachable when it never was. `misrouted` below is the honest check: it
            # records a name the registry does not answer to, at the moment it is fired.
            return "FX_TRANSACTION_FEE", (base, ["pattern:fx-fee", "rail:" + txn.rail], [])
        if _OD_PAT.search(txn.description) and _FEE_PAT.search(txn.description):
            return "OVERDRAFT_FEE", ("CORROBORATED", ["pattern:overdraft-fee"], [])
        if txn.rail == "fee":
            # THE RAIL PROVES A FEE. IT DOES NOT PROVE WHOSE.
            #
            # This returns PROVEN, which ends Phase 1 before the deck is ever consulted —
            # so a processor's fee on the fee rail was booked as a bank charge and the
            # role that knew better never got a turn. The rail is excellent evidence that
            # money was a fee and says nothing about who levied it.
            if self._deck_says_not(txn, "BANK_FEE"):
                return None
            return "BANK_FEE", ("PROVEN", ["rail:fee"], [])
        if _FEE_PAT.search(txn.description):
            # 'WISE PROCESSING FEE' contains the word fee, is not on the fee rail, and is
            # not a bank charge. The lexicon proves a fee; the deck knows whose.
            if self._deck_says_not(txn, "BANK_FEE"):
                return None
            # WHOSE FEE, BY THE WORDS. With no fee rail, the words are the whole case,
            # so every one must be the bank's (see _BANK_TARIFF). "No payee on file" is
            # not "no payee": `INFLUENCER FEE` names one.
            if not _reads_as_bank_tariff(txn.description):
                return None
            src = self.merchant_probe(txn)
            if src is None or src == "mesh-unenriched":
                return "BANK_FEE", ("CORROBORATED",
                                    ["pattern:fee", "merchant:" + (src or "none")], [])
        return None

    def _fee_reversal(self, txn):
        if txn.direction == "inflow" and _FEE_REV_PAT.search(txn.description):
            return "CORROBORATED", ["pattern:fee-reversal", "rail:" + txn.rail], []
        return None

    def _evidence_spec(self, e, txn, atoms):
        """Apply what THIS event says it needs. Returns the atoms, or None to withdraw
        the candidate entirely.

        `min_status` asks one question of all twenty-eight events — how many independent
        evidence families? — and the bank-originated ones can never answer it, having
        neither counterparty nor payment rail to make a second family from. So the event
        declares what evidence means for it, and this is where that declaration lands."""
        spec = getattr(e, "evidence", None) or {}
        if not spec:
            return atoms

        # 1. A PRESENT RAIL CAN ARGUE AGAINST AN EVENT, not merely fail to support it.
        #    A bank debits its own charges; it does not send them by Faster Payment.
        rail = str(getattr(txn, "rail", "") or "")
        for bad in spec.get("excluded_rails", ()):
            if rail == bad or rail.startswith(bad + "_"):
                return None

        # 2. ABSENCE OF SOMETHING INAPPLICABLE IS NOT ABSENCE. Rewritten rather than
        #    dropped, so the record still shows the question was considered.
        na = set(spec.get("not_applicable", ()))
        if na:
            out = []
            for a in atoms:
                head, _, tail = str(a).partition(":")
                if head in na and tail.strip().lower() in tr.NOTHING:
                    out.append(head + ":n/a")
                else:
                    out.append(a)
            atoms = out

        # 3. THE INSTRUMENT AS A WITNESS — or as a contradiction. Only subtypes the event
        #    NAMES corroborate it: `current` is where all the money lives and would
        #    corroborate a bank charge and a law firm's invoice equally.
        #
        #    SUPPORTS, CONTRADICTS, OR NEITHER - three answers, not two. `account_subtypes`
        #    lists the kinds that SUPPORT the event; `conflict_subtypes` the kinds that
        #    CONTRADICT it. Anything else is neutral and says nothing. It used to be two
        #    answers: every kind not on the support list was a contradiction, so credit
        #    interest on a CURRENT account parked as "conflict" - the event's list said
        #    savings and fx, and "not listed" was read as "impossible" (Pro Test 5,
        #    January 2025: nine bank interest credits parked across four companies). A
        #    list of where something is typical is not a list of where it can happen.
        wanted = spec.get("account_subtypes") or ()
        against = spec.get("conflict_subtypes") or ()
        if wanted or against:
            try:
                declared = self.subtype_probe(txn)
            except Exception:
                declared = None
            if declared:
                if declared in wanted:
                    atoms = atoms + ["account:" + declared]
                elif declared in against:
                    # Two sources disagreeing is a reason to stop. Overdraft interest on
                    # a savings account parks LOUDLY, naming the contradiction, instead
                    # of parking silently like every other unanswered row.
                    atoms = atoms + ["conflict:account-subtype"]

        # 4. THE STATEMENT IS THE BANK'S OWN RECORD OF ITS OWN CHARGE.
        #
        #    A charge the bank levies appears on the bank's statement, on our registered
        #    account, with no payment scheme and no payee: nobody else can put an entry
        #    there without one. That is the bank asserting the event, and it is a witness
        #    from the first occurrence - a fee must not wait three months to be believed
        #    because a counter had not caught up.
        #
        #    All three conditions, because each is what separates the real charge from a
        #    lookalike: the RAIL (Deloitte's fee arrived by Faster Payment and was
        #    withdrawn in step 1 - "the rail decides, not the account"), our OWN account
        #    (not a feed we cannot place), and NO PAYEE (a named merchant is a third
        #    party's invoice, however it is worded).
        #
        #    NO PAYEE, BY THE DETECTOR'S ANSWER OR THE EVENT'S DECLARATION. The condition
        #    used to be "the detector left a `merchant:n/a` atom" - which only the fee
        #    detector ever does. The interest detector emits no merchant atom at all, so
        #    interest on a current account could NEVER earn this witness, whatever the
        #    statement said (Pro Test 5: every current-account interest credit parked).
        #    A detector that looked and found a payee still withdraws the witness; one
        #    that never asked is answered by the event, which declares `merchant` not
        #    applicable. Never by asking the mesh here: bank events are decided BEFORE
        #    the vendor mesh, and that order is the Bank Protocol Router's whole point.
        if spec.get("statement_levied"):
            try:
                ours = bool(txn.account_id) and self.subtype_probe(txn) is not None
            except Exception:
                ours = False
            said = [a for a in atoms if str(a).startswith("merchant:")]
            no_payee = (all(a == "merchant:n/a" for a in said) if said
                        else "merchant" in (spec.get("not_applicable") or ()))
            if ours and rail in BANK_LEVIED_RAILS and no_payee:
                atoms = atoms + ["statement:bank-levied"]

        # 5. A STANDING ARRANGEMENT IS ITS OWN WITNESS. One `MONTHLY ACCOUNT FEE` is a
        #    word; the same charge on the same account twenty-five months running is a
        #    fact about the world, independent of the lexicon that read it.
        if spec.get("recurrence"):
            try:
                n = int(self.recurrence_probe(txn) or 0)
            except Exception:
                n = 0
            if n >= int(spec.get("recurrence_min", 3)):
                atoms = atoms + ["recurrence:%d" % n]
        return atoms

    def _arith(self, txn, expect):
        """The interest arithmetic, as evidence atoms.

        WORDS ALONE COULD NEVER EARN THIS EVENT ITS OWN BAR. `interest_earned` and
        `overdraft_interest` both require CORROBORATED and both were emitting one
        lexicon agreeing with itself, so every interest row in a full corpus run parked:
        99 rows, 3.70m of a 4.01m identified-but-refused pile. The proof was sitting in
        the narrative and the account register the whole time — see interest_check."""
        try:
            series = self.balance_probe(txn) or []
            res = ic.check(txn.description, txn.amount, series, _as_date(txn.date),
                           expect=expect, printed=bool(self.printed_probe(txn)))
        except Exception:
            return []           # evidence that cannot be computed is simply absent
        # THE WORKING IS KEPT WHETHER OR NOT IT TIED. `atoms` is what the tier may use;
        # `last_arith` is what a person reads in the decision record when they want to
        # check the engine's sums rather than take them on trust - and a MISS is the case
        # where they most want to see them.
        self.last_arith = res
        return ic.atoms(res)

    def _interest(self, txn):
        if not _INT_PAT.search(txn.description):
            return None
        if txn.direction == "inflow":
            return "INTEREST_EARNED", ("CORROBORATED",
                                       ["pattern:interest-lexicon", "rail:" + txn.rail]
                                       + self._arith(txn, "credit"), [])
        if _OD_PAT.search(txn.description):
            return "OVERDRAFT_INTEREST", ("CORROBORATED",
                                          ["pattern:interest-lexicon", "pattern:overdraft"]
                                          + self._arith(txn, "drawn"), [])
        return "INTEREST_CHARGED", ("CORROBORATED",
                                    ["pattern:interest-lexicon"]
                                    + self._arith(txn, "drawn"), [])

    def _atm(self, txn):
        if txn.direction != "outflow":
            return None
        if txn.rail == "atm":
            return "PROVEN", ["rail:atm"], []
        if _ATM_PAT.search(txn.description):
            return "CORROBORATED", ["pattern:atm"], []
        return None

    def _cash_deposit(self, txn):
        """A deposit RAIL alone proves only that a credit arrived — not that it was
        CASH (interest and giro credits ride the same codes). The cash/cheque wording
        is required; the rail merely upgrades it."""
        if txn.direction != "inflow" or not _DEP_PAT.search(txn.description):
            return None
        if txn.rail == "deposit":
            return "PROVEN", ["pattern:cash-deposit", "rail:deposit"], []
        return "CORROBORATED", ["pattern:cash-deposit"], []

    def _fx(self, txn):
        if txn.rail == "fx":
            return "PROVEN", ["rail:fx"], ["IAS 21 translation module"]
        return None

    def _loan(self, txn):
        if txn.direction == "outflow" and _LOAN_PAT.search(txn.description):
            return "CORROBORATED", ["pattern:loan-repayment"], ["loan schedule"]
        return None

    def _credit_card(self, txn):
        if txn.direction == "outflow" and _CC_PAT.search(txn.description):
            return "CORROBORATED", ["pattern:credit-card"], ["card statement"]
        return None

    # ---------- phase 2: counterparty detectors (probes allowed) ----------
    def _customer_settlement(self, txn):
        if txn.direction != "inflow":
            return None
        m = self.receivable_probe(txn)
        if m is not None:
            return "PROVEN", ["receivable:%s" % (getattr(m, "invoice_no", "") or
                                                 getattr(m, "item_id", "open-item"))], [], m
        return None

    def _unapplied_receipt(self, txn):
        """Money IN from a business we can name, with no receivable to settle.

        The gap this fills: identity is permanent, role is per transaction. The mesh knew
        Phoenix Software, Softcat, Bytes and the rest perfectly well - it had them at
        CORROBORATED and PROVEN - but a known name only ever fed the OUTFLOW events
        (purchase, refund), so 28 wholesale receipts arrived with literally no evidence
        and were called unidentified.

        Two atoms, both from the row itself: WHO paid (the mesh or the library) and a
        reference shaped like one of our invoice numbers. Both together are enough to say
        this is a customer receipt; neither says revenue was earned, so the event's
        handler holds the cash rather than recognising anything.

        `receivable_probe` has already run above: if an open receivable matched, that is
        CUSTOMER_RECEIPT at PROVEN and this never gets the row."""
        if txn.direction != "inflow":
            return None
        if txn.rail == "topup":
            return None                      # owner funding has its own event
        atoms, unearned = [], []
        who = None
        try:
            who = self.merchant_probe(txn)
        except Exception:
            who = None
        if who:
            atoms.append("merchant:%s" % who)
        else:
            unearned.append("nobody the mesh or the library can name")
        m = _INV_REF.search("%s %s" % (txn.description or "", txn.reference or ""))
        if m:
            atoms.append("invoice:%s" % m.group(0).upper())
        else:
            unearned.append("no invoice reference on the row")
        if not atoms:
            return None
        return ("CORROBORATED" if len(atoms) > 1 else "INFERRED"), atoms, unearned

    def _operating_lease(self, txn):
        """A payment for the USE of something, read from the row's own shape.

        The bank never says "lease". It names use (LEASE, RENT, RENTAL, HIRE) and it
        repeats on schedule. Two witnesses are needed from different families: the word
        (pattern) with either the standing rail (transport) or a monthly history
        (history). The word alone on a card payment is not enough."""
        if txn.direction != "outflow":
            return None                  # rent RECEIVED is revenue, not this
        text = "%s %s" % (txn.description or "", txn.reference or "")
        if not _LEASE_PAT.search(text) or _LEASE_DEPOSIT_PAT.search(text):
            return None
        atoms = ["pattern:lease"]
        if txn.rail in _STANDING_RAILS:
            atoms.append("rail:%s" % txn.rail)
        seen = 0
        try:
            seen = int(self.recurrence_probe(txn) or 0)
        except Exception:
            seen = 0
        if seen >= 2:
            atoms.append("recurrence:%dx" % seen)
        return ("CORROBORATED" if len(atoms) > 1 else "INFERRED"), atoms,             ([] if len(atoms) > 1 else ["a standing rail or a repeating history"])

    def _supplier_settlement(self, txn):
        if txn.direction != "outflow":
            return None
        m = self.settle_probe(txn)
        if m is not None:
            return "PROVEN", ["payable:%s" % (getattr(m, "invoice_no", "") or
                                              getattr(m, "item_id", "open-item"))], [], m
        return None

    def _owner(self, txn):
        if txn.direction != "inflow":
            return None
        if txn.rail == "topup" and _OWN_PAT.search(txn.description):
            return "PROVEN", ["rail:topup", "pattern:owner"], []
        if txn.rail == "topup" or _OWN_PAT.search(txn.description):
            return "CORROBORATED", ["rail:topup" if txn.rail == "topup" else "pattern:owner"], []
        return None

    def _revenue_payout(self, txn):
        low = txn.description.lower()
        if txn.direction == "inflow" and any(p in low for p in self.providers):
            return "CORROBORATED", ["provider:" + next(p for p in self.providers if p in low),
                                    "rail:" + txn.rail], []
        return None

    def _salary(self, txn):
        if txn.direction == "outflow" and _SAL_PAT.search(txn.description):
            evd = ["pattern:salary"]
            # THE EVIDENCE IT ALREADY HAD AND DID NOT DECLARE. "BACS EMILY SINCLAIR SALARY"
            # is a salary lexicon hit AND a person-shaped payee — two independent witnesses
            # — and this detector cited only the first, then asserted CORROBORATED for both.
            # Once the tier is computed rather than declared, evidence a detector holds back
            # is evidence it does not get: the claim has to be paid for in atoms.
            #
            # The name never leaves this list. `looks_personal` reports a SHAPE, not an
            # identity, and no person's name reaches a prompt from here or anywhere.
            if vm.looks_personal(txn.description):
                evd.append("person:name-shape")
            cp = (vm.raw_signature(txn.description).split(" ") or ["?"])[0]
            hist = self.history_probe(cp)
            if len(hist) >= 2:
                evd.append("recurrence:%dx" % len(hist))
            return "CORROBORATED", evd, []
        return None

    def _refund(self, txn):
        if txn.direction != "inflow" or txn.rail != "card":
            return None
        src = self.merchant_probe(txn)
        if src is None:
            return None
        cp = (vm.raw_signature(txn.description).split(" ") or ["?"])[0]
        amts = {Decimal(str(a)) for _, a in self.history_probe(cp)}
        if txn.magnitude in amts:
            return "CORROBORATED", ["rail:card-credit", "merchant:" + src,
                                    "history:amount-match"], []
        return "INFERRED", ["rail:card-credit", "merchant:" + src], ["matching original purchase"]

    def _person(self, txn):
        """A PERSON IS A PERSON ON ANY RAIL.

        This used to fire only on `faster_payment`, so 'BACS EMILY SINCLAIR WFSVKS' — the
        commonest payroll shape in the corpus, 216 rows in one company — matched the person
        guard, failed the rail test, and parked as "no detector earned any evidence". Safe,
        and uninformative: the engine had in fact recognised something quite specific and
        threw it away because the money arrived by the wrong pipe.

        The name shape is the evidence. The rail only says how strong it is, and on a
        PURCHASE rail it is a reason to stay quiet — a card payment to a person-shaped name
        is usually a person-named brand (TED BAKER, LAURA ASHLEY), which is the merchant
        path's problem and not this one."""
        if not vm.looks_personal(txn.description):
            return None
        if txn.rail in PURCHASE_RAILS:
            return None
        which = "PERSON_PAYMENT" if txn.direction == "outflow" else "PERSON_RECEIPT"
        tier = "CORROBORATED" if txn.rail.startswith("faster_payment") else "INFERRED"
        return which, (tier, ["rail:" + txn.rail, "person:name-shape"], [])

    def _merchant_purchase(self, txn):
        if txn.direction != "outflow":
            return None
        # THE DECK VETO — the lesson of the corpus run, in one branch.
        #
        # The mesh knew HMRC. It knew Stripe. That is precisely what went wrong: the probe
        # answered "yes, I recognise this name", and recognition was taken as licence to
        # caption a cost. A tax settlement became administrative expense; a processor fee
        # became a purchase. Every one of the 119 wrong answers came through here, holding
        # a positive merchant identity.
        #
        # Knowing WHO a counterparty is says nothing about WHAT IT IS FOR. If the deck
        # holds a role for this one and that role does not lead to a purchase, the merchant
        # path has no business claiming it — not at any tier.
        if self._deck_says_not(txn, "MERCHANT_PURCHASE"):
            return None
        purchase = self.purchase_probe(txn)
        if purchase:
            return "PROVEN", ["statement:purchase:" + str(purchase)], []
        src = self.merchant_probe(txn)
        if txn.rail in PURCHASE_RAILS:
            if src:
                return "CORROBORATED", ["rail:" + txn.rail, "merchant:" + src], []
            # This branch was closed on the theory that every wrong answer in the corpus
            # run fell through it. MEASURED, THE THEORY WAS FALSE: all 119 were claimed by
            # POSITIVE merchant identity (the library knew HMRC and Stripe by name), and
            # exactly zero arrived here. Closing it fixed nothing and parked every genuine
            # purchase from a merchant not yet in the mesh — which is most of OPEX.
            #
            # So the rail stays admissible as weak evidence, at INFERRED, where it always
            # was. The real defect was never "we know too little about this counterparty";
            # it was "we know its NAME and mistook that for knowing its PURPOSE" — and that
            # is what the deck veto above fixes.
            return "INFERRED", ["rail:" + txn.rail], ["merchant identity"]
        if src and not vm.looks_personal(txn.description):     # push payment to a KNOWN business
            return "CORROBORATED", ["rail:" + txn.rail, "merchant:" + src], []
        return None

    # ---------- the reconstruction ----------
    @staticmethod
    def _pick(cands):
        """Highest tier wins; priority ranks claims the evidence supports equally.

        Nothing here compensates for weak evidence — that job moved to
        `recognition/tier.py`, where a claim resting on transport alone now scores UNKNOWN
        and never reaches this contest. Ranking by "can it post" was tried and was worse:
        MERCHANT_PURCHASE declares the lowest bar in the Mind, so it met its own minimum
        while every specific bank event fell just short, and the catch-all won everything."""
        return max(cands, key=lambda c: (tr.rank(c["status"]), c["event"].priority))             if cands else None

    def detect(self, txn):
        cands = []
        # DOES THE FEED'S SIGN AGREE WITH THE BANK'S OWN PROSE?
        #
        # Ten rows, £18.5m, 324 direction errors: the amount column said money came IN and
        # the narrative said "TRANSFER TO", and the engine silently preferred the prose.
        # Direction is bank FACT; the narrative is bank PROSE, and a system that quietly
        # prefers prose to fact is wrong exactly where it matters most.
        #
        # Disagreement is not weak evidence — it is a reason to stop. The atom is attached
        # to every claim made about this row, `recognition/tier.py` floors the tier at
        # UNKNOWN, and the row parks with both readings visible for someone to settle.
        conflict = None
        if txn.direction == "inflow" and _DIR_OUT_PAT.search(txn.description):
            conflict = "conflict:direction"
        elif txn.direction == "outflow" and _DIR_IN_PAT.search(txn.description):
            conflict = "conflict:direction"

        def add(name, res):
            e = self.by_name.get(name)
            if e is None and res is not None:
                # A DETECTOR THAT FIRES AT A NAME NOTHING ANSWERS TO IS SILENCE.
                # This lookup used to miss and return, so a detector could be working
                # perfectly and contribute nothing — which is how FX_FEE stayed
                # unreachable while its detector matched. Recorded, and asserted empty
                # by the reachability contract.
                self.misrouted.add(name)
            if e is None or res is None:
                return
            declared, evidence, missing = res[0], res[1], res[2]
            detail = res[3] if len(res) > 3 else None
            # THE TIER IS COMPUTED FROM THE EVIDENCE, NEVER ACCEPTED FROM THE DETECTOR.
            #
            # `return "CORROBORATED", ["pattern:fee", "merchant:none"]` was a detector
            # asserting confidence next to the reason it should not have it, and nothing
            # checked that the one followed from the other. 107 of 107 Bank charges rows at
            # NCTech posted at the second-highest tier while citing `merchant:none`.
            #
            # The declared value is kept only to COUNT what the old convention cost. Where
            # the two disagree the computed one wins, always — including when it is higher,
            # because a detector under-claiming is the same category error facing the other
            # way and would hide evidence the engine actually had.
            if conflict:
                evidence = list(evidence) + [conflict]
            # THE EVENT'S OWN EVIDENCE RULES, applied before the tier is priced. An event
            # that declares nothing is untouched.
            evidence = self._evidence_spec(e, txn, list(evidence))
            if evidence is None:
                return                  # a rail the event excludes: it did not happen
            status = tr.tier_of(evidence)
            if status != declared:
                self.overclaimed.append({"event": name, "declared": declared,
                                         "computed": status, "atoms": list(evidence)})
            # An atom no family recognises earns nothing — and says so, rather than quietly
            # contributing the confidence its author assumed it would. Its OWN set:
            # `misrouted` means "an event name the Mind cannot answer to", and overloading
            # it made the reachability contract report an atom as a missing event.
            self.unknown_atoms.update(tr.unclassified(evidence))
            # TWO DETECTORS FINDING EVIDENCE FOR THE SAME CLAIM IS CORROBORATION, NOT A
            # CONTEST.
            #
            # The lexicon says `pattern:tax` and the role deck says `role:tax_authority`.
            # Those are two independent witnesses to ONE claim — exactly what CORROBORATED
            # means — and the phased structure kept them apart: each was filed as a rival
            # candidate and judged alone on its own single atom, so the pair that would have
            # earned the tier never met. Merging them is what the recognition layer is for:
            # gather everything known about a claim, THEN price it.
            prior = next((c for c in cands if c["event"] is e), None)
            if prior is not None:
                for a in evidence:
                    if a not in prior["evidence"]:
                        prior["evidence"].append(a)
                prior["missing"] = [m for m in (prior["missing"] or [])
                                    if m in (missing or [])]
                prior["detail"] = prior["detail"] if prior["detail"] is not None else detail
                prior["status"] = tr.tier_of(prior["evidence"])
                return
            cands.append({"event": e, "status": status, "declared": declared,
                          "evidence": list(evidence), "missing": missing, "detail": detail})

        def add2(res):
            if res:
                add(res[0], res[1])

        # PHASE 1 — the Bank Protocol Router: a corroborated bank/system event is
        # FINAL here; the vendor mesh is never consulted for it
        add("SAVINGS_ROUNDUP", self._savings_roundup(txn))
        add("INTERNAL_TRANSFER", self._internal_transfer(txn))
        add2(self._fee_family(txn))
        add("FEE_REVERSAL", self._fee_reversal(txn))
        add2(self._interest(txn))
        add("ATM_WITHDRAWAL", self._atm(txn))
        add("CASH_DEPOSIT", self._cash_deposit(txn))
        add("FX_CONVERSION", self._fx(txn))
        add("LOAN_REPAYMENT", self._loan(txn))
        add("CREDIT_CARD_PAYMENT", self._credit_card(txn))
        # EACH EVENT'S OWN BAR, not one constant for all of them.
        #
        # A blanket ">= CORROBORATED" here was a SECOND threshold competing with the
        # `min_status` every event file in the Mind already declares — two mechanisms
        # answering one question, and the weaker one winning. It also made the bar a
        # property of the phase rather than of the decision, so a £40 bank charge and a
        # credit-card settlement faced the same test.
        #
        # Now the tier is computed from evidence (recognition/tier.py) and the bar is
        # authored per event in the Mind. Whether a lone lexical match is enough to post a
        # salary payment is an accounting judgement, and it belongs in the file the founder
        # writes — not in a constant in a detector module.
        # THE DECK BEFORE THE CONTEST. Its atoms are about the same claims the detectors
        # above just made, and evidence that arrives after the verdict is not evidence.
        deck_hit = self.deck.match(txn.description, txn.direction)
        if deck_hit is not None:
            add(deck_hit[0], (deck_hit[1], deck_hit[2], []))

        bank_best = self._pick([c for c in cands
                                if tr.rank(c["status"]) >= tr.rank(c["event"].min_status)])
        if bank_best is not None:
            return bank_best
        # A RECOGNISED BANK EVENT NEVER REACHES THE VENDOR MESH — not even when its evidence
        # falls short of its own bar.
        #
        # `O/D USAGE FEE` earns INFERRED against a CORROBORATED minimum, so it cannot post.
        # What it must NOT do is fall through to the counterparty probes and come back as a
        # purchase from a supplier called O/D: the row is already known to be an overdraft
        # fee, and a caption invented for it by the merchant path is the exact
        # misclassification this phase exists to prevent. It parks under its own name, with
        # its own question, and `_process_txn` refuses the posting on the tier.
        held = [c for c in cands if c["event"].name in STRUCTURAL]
        if held:
            return self._pick(held)

        # PHASE 1.5 — THE ROLE DECK. What is this counterparty FOR?
        #
        # The mesh already knew HMRC and Stripe; knowing the NAME is what made the merchant
        # path confident. The deck supplies the missing column — the role — and it must be
        # consulted before the counterparty probes, because those probes are exactly what
        # turn a recognised name into a purchase.
        #
        # A card does not short-circuit: it adds a candidate and lets the ordinary
        # (tier, priority) contest settle it, so a PROVEN structural detector still wins
        # over a CORROBORATED card, and the deck can never overrule proof. It is consulted
        # ABOVE, before the bank contest, so its atoms can corroborate a lexicon hit rather
        # than arriving after that claim has already been judged and discarded.

        # PHASE 2 — counterparty events (mesh/library/subledger probes allowed)
        add("CUSTOMER_RECEIPT", self._customer_settlement(txn))
        add("UNAPPLIED_RECEIPT", self._unapplied_receipt(txn))
        add("OPERATING_LEASE", self._operating_lease(txn))
        add("SUPPLIER_SETTLEMENT", self._supplier_settlement(txn))
        add("OWNER_CONTRIBUTION", self._owner(txn))
        add("REVENUE_PAYOUT", self._revenue_payout(txn))
        add("SALARY_PAYMENT", self._salary(txn))
        add("REFUND_IN", self._refund(txn))
        p = self._person(txn)
        if p:
            add(p[0], p[1])
        add("MERCHANT_PURCHASE", self._merchant_purchase(txn))

        best = self._pick([c for c in cands if ev.tier_rank(c["status"]) > 0])
        if best is not None:
            return best
        unknown = self.by_name.get("UNKNOWN")
        # A CONTRADICTION IS A BETTER QUESTION THAN A SHRUG. When nothing claimed the row at
        # all, "no detector earned any evidence" is what the inbox card says — and if the
        # reason is that the feed's sign and the bank's own prose point opposite ways, that
        # is a specific, answerable question and belongs on the card instead.
        return {"event": unknown, "status": "UNKNOWN",
                "evidence": [conflict] if conflict else [],
                "missing": (["which direction is right: the feed's sign or the narrative"]
                            if conflict else ["any earned evidence"]),
                "detail": None}
