"""The ACCOUNT REGISTER — which accounts the entity owns, and what each one IS.

WHY THIS EXISTS

A business has more than one account. The test corpus averages 3.5 per entity and runs to
6 — current, savings, credit card — and the engine could not tell them apart, because a
statement arrived as a bare list of rows with no account on them. Three consequences, all
measured:

  * `TRANSFER FROM CURRENT` parked at 100% (50 rows). An own-account movement is only
    recognisable if both accounts are known to belong to the same entity, and nothing
    knew that.
  * "own account" was decided by SUBSTRING against a config list of three strings
    ("savings pot", "vault", "reserve") shared by every tenant — the same bug class as
    `unit` matching `LENOVO UNITED KINGDOM`.
  * Every posting went to one hard-coded "Bank". A credit card is a LIABILITY, not
    negative cash, and IAS 1.66 will not let them be the same line.

So an account is a first-class object with a type, a currency and its own GL control.
Everything the banking work needs — transfers, overdraft presentation, interest,
retranslation — is a property of the ACCOUNT, not of the description text.

WHAT IT REFUSES

An alias that is not a whole word, and an alias short enough to match half a merchant.
The register decides what "my own account" means, and a loose match here silently turns a
supplier payment into a transfer, which is a misstatement that balances.
"""
from .. import serial as sz
import json
import os
import re

#: Where the OTHER half of an opening position goes when only the bank side is known.
#: Every bookkeeping system has this account under this name. It says "the composition of
#: what was brought forward has not been given to us yet" — which is the truth at
#: onboarding — and it must be cleared when the rest of the opening trial balance arrives.
#: Retained earnings would assert a composition nobody supplied; Suspense would corrupt the
#: one number that measures how much of the book is unexplained.
OPENING_EQUITY = "Opening balance equity"

DEPOSITORY = ("current", "savings")
# Accounts whose statement is a DEBT SCHEDULE rather than a record of spending.
LENDER_STATEMENT = ("mortgage", "loan")
SUBTYPES = ("current", "savings", "credit_card", "loan", "overdraft", "broker", "fx",
            "clearing", "mortgage",
            # money held FOR clients in segregated accounts: every movement is the
            # liability to them - see orchestrator/client_money.py
            "client_money",
            # a loan FROM / TO a director, employee or other related person: no lender
            # sends a statement, so the bank line naming it is the whole evidence
            "related_loan", "related_advance")
# Loans whose only evidence is the entity's own bank line: they post DIRECTLY, never
# through transit waiting for a statement that will not come (orchestrator/settlement.py)
NO_STATEMENT = ("related_loan", "related_advance")

# Which GL family each account subtype posts to. A credit card in credit is not cash, and
# a loan is never an asset — this mapping is why per-account controls exist at all.
FAMILY = {"current": "asset", "savings": "asset", "fx": "asset", "broker": "asset",
          "clearing": "asset", "client_money": "asset",
          "credit_card": "liability", "loan": "liability", "overdraft": "liability",
          "mortgage": "liability",
          # money a related person lent the entity is owed back (IAS 32.11 liability);
          # money the entity lent them is owed to it (a financial asset, IFRS 9 / s11)
          "related_loan": "liability", "related_advance": "asset"}


# WORDS THAT CANNOT IDENTIFY AN ACCOUNT, however long they are.
#
# MIN_ALIAS was a LENGTH rule, and length was the wrong axis. "card" is four characters
# and appears in every `CARD PAYMENT TO ...` row a bank ever wrote; "business" is eight
# and sits inside COUNCIL BUSINESS RATES and AMAZON BUSINESS. An account named "Monzo
# Business Card" therefore claimed 76 ordinary expenses as its own — Nandos, Costa, Xero,
# council rates — and each one parked in transit as half of a transfer that never existed.
#
# What matters is not how long the word is but whether it DISTINGUISHES. These are the
# vocabulary of banking itself: they describe what kind of thing an account is, which
# every other account and half the narrative text shares.
GENERIC_ALIAS = frozenset((
    "account", "accounts", "bank", "banking", "business", "card", "cards", "cash",
    "checking", "credit", "current", "debit", "deposit", "direct", "gbp", "limited",
    "ltd", "main", "money", "payment", "payments", "personal", "plus", "reserve",
    "saver", "savings", "standard", "sterling", "transfer", "transfers"))


def distinctive(alias):
    """Can this alias identify ONE account? False if every word in it is banking's own
    vocabulary — "business card" names a category, "savings pot" names a thing."""
    words = [w for w in re.split(r"[^a-z0-9]+", str(alias).lower()) if w]
    return bool(words) and not all(w in GENERIC_ALIAS for w in words)


class Account:
    __slots__ = ("account_id", "subtype", "currency", "mask", "name", "aliases",
                 "opening_balance", "limit", "rate_ref", "entity_id", "dropped_aliases",
                 "bank")

    def __init__(self, account_id, subtype="current", currency="GBP", mask="", name="",
                 aliases=(), opening_balance="0", limit=None, rate_ref="", entity_id="",
                 bank=""):
        if subtype not in SUBTYPES:
            raise ValueError("unknown account subtype %r (known: %s)"
                             % (subtype, ", ".join(SUBTYPES)))
        self.account_id, self.subtype, self.currency = account_id, subtype, currency
        self.mask, self.name, self.entity_id = mask, name or account_id, entity_id
        self.bank = bank
        # Aliases that cannot distinguish are DROPPED, not silently honoured. Kept
        # visible so the register can say what it refused rather than appearing to have
        # accepted a name the owner gave it.
        given = [a.strip().lower() for a in aliases if str(a).strip()]
        self.aliases = tuple(a for a in given if distinctive(a))
        self.dropped_aliases = tuple(a for a in given if not distinctive(a))
        self.opening_balance, self.limit, self.rate_ref = opening_balance, limit, rate_ref

    @property
    def family(self):
        return FAMILY[self.subtype]

    @property
    def statement_is_the_lenders(self):
        """Does a POSITIVE amount on this account mean the holder owes MORE?

        A bank statement and a mortgage statement use the same columns for opposite
        meanings. On a bank account a debit is money leaving. On a lender's statement a
        debit is the debt GROWING — an advance drawn, interest charged — and a credit is
        the debt shrinking as a repayment arrives.

        Fed through the asset-shaped derivation, a mortgage account reads inside out:
        every interest charge looks like cash leaving a bank that never moved, and every
        repayment looks like income.

        NOT EVERY LIABILITY ACCOUNT IS ONE. An overdraft and a credit card are SPENDING
        accounts that happen to be in credit: their statements carry ordinary purchases
        from ordinary merchants, and those rows belong on the merchant path like any
        other. Only a facility whose statement IS a debt schedule qualifies.

        The first version tested family == liability and quarantined every overdraft
        transaction from the resolver: 7 of the 8 parked rows in the first real run
        were an overdraft doing nothing more exotic than paying a supplier."""
        return self.subtype in LENDER_STATEMENT

    @property
    def has_no_statement(self):
        """A loan to or from a related person: nobody sends a statement for it."""
        return self.subtype in NO_STATEMENT

    @property
    def is_depository(self):
        return self.subtype in DEPOSITORY

    @property
    def gl(self):
        """The account's OWN control. Named so a human reading the trial balance can tell
        which real-world account a balance belongs to."""
        base = {"current": "Bank", "savings": "Bank savings", "fx": "Bank FX",
                "credit_card": "Credit card", "loan": "Loan", "overdraft": "Bank overdraft",
                "broker": "Broker account", "clearing": "Bank clearing",
                "mortgage": "Mortgage payable",
                "client_money": "Client money", "related_loan": "Loan from related party",
                "related_advance": "Loan to related party"}[self.subtype]
        # THE BANK'S OWN WORDS, when they are known.
        #
        # "Citi Checking", "Citi Savings", "Wells Fargo Checking", "Wells Fargo Clearing" —
        # a person reading a trial balance has to see WHICH real account a balance belongs
        # to, and "Bank ·2111" next to "Bank ·9410" makes them count masks. The account
        # already carries the name its bank prints; that name is the sub-GL.
        if self.name and self.name != self.account_id:
            base = str(self.name).strip()
        elif self.bank:
            base = "%s %s" % (self.bank, {"current": "Checking", "savings": "Savings",
                                          "credit_card": "Credit card", "loan": "Loan",
                                          "overdraft": "Overdraft", "broker": "Broker",
                                          "fx": "FX", "clearing": "Clearing",
                                          "mortgage": "Mortgage",
                                          "client_money": "Client money",
                                          "related_loan": "Loan from",
                                          "related_advance": "Loan to"}[self.subtype])
        tail = (" ·%s" % self.mask) if self.mask else ""
        cur = (" (%s)" % self.currency) if self.currency and self.currency != "GBP" else ""
        return base + tail + cur

    def to_dict(self):
        return {"account_id": self.account_id, "subtype": self.subtype,
                "currency": self.currency, "mask": self.mask, "name": self.name,
                "aliases": list(self.aliases), "opening_balance": self.opening_balance,
                "limit": self.limit, "rate_ref": self.rate_ref, "entity_id": self.entity_id}


class AccountRegister:
    """Every account the entity owns. Replaces cfg.own_accounts, which was a global
    substring list shared across tenants."""

    MIN_ALIAS = 4          # shorter than this matches inside merchant names

    def __init__(self, path=None):
        self.path = path
        self.accounts = {}
        if path and os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                for rec in json.load(fh):
                    a = Account(**rec)
                    self.accounts[a.account_id] = a

    def add(self, account, save=True):
        self.accounts[account.account_id] = account
        if save:
            self._save()
        return account

    def get(self, account_id):
        return self.accounts.get(account_id)

    def gl_accounts(self):
        """{gl_name: family} for every registered account — the chart additions."""
        return {a.gl: a.family for a in self.accounts.values()}

    def cash_gls(self):
        """The registered controls that are the ENTITY'S cash. Client money is held for
        clients and is not available to the firm (IAS 7.48), so it is not cash here."""
        return [a.gl for a in self.accounts.values() if a.subtype != "client_money"]

    def match_alias(self, text, entity_id=""):
        """The account a description NAMES, or None.

        WHOLE WORDS ONLY, and never an alias shorter than MIN_ALIAS. The predecessor
        tested `alias in description.lower()`, so "vault" matched "VAULTED WINE CO" and
        every tenant shared one list. A false positive here reclassifies a supplier
        payment as an internal transfer: the books still balance and the P&L is wrong,
        which is the worst shape of error this system can make."""
        if not text:
            return None
        low = str(text).lower()
        best = None
        for a in self.accounts.values():
            # SCOPED. An alias only means "my own account" to the business that owns it;
            # matched across entities it turns one company's payment to another into an
            # internal transfer.
            if entity_id and a.entity_id and a.entity_id != entity_id:
                continue
            for al in a.aliases:
                if len(al) < self.MIN_ALIAS:
                    continue
                if re.search(r"\b" + re.escape(al) + r"\b", low):
                    # longest alias wins: "savings pot" beats "savings"
                    if best is None or len(al) > best[1]:
                        best = (a, len(al))
        return best[0] if best else None

    def _save(self):
        if not self.path:
            return
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        sz.write_json(self.path, [a.to_dict() for a in self.accounts.values()], indent=1)
