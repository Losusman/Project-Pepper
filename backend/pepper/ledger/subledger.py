"""Counterparty subledger — an Open Item Register hosted on the vendor mesh.

NOT a SQL subledger with foreign keys: every counterparty hosts a deterministic list of
un-settled obligations (Open Items). The GL "Trade payables" control account is NEVER
posted from outside — it is a live roll-up SUM(outstanding) of OPEN items, and the
pipeline ASSERTS the GL equals the roll-up to the penny (hard exception if not). The books
are audit-proof by construction, never by a plug.

DUAL-PATH INCEPTION (UK/EU mid-market reality):

  PATH 1  INVOICE-FIRST (primary; B2B rent / utilities / software): a captured invoice
          OPENS an item (Dr Expense/Asset, Cr Trade payables) days or weeks before the
          bank pays. The open period IS the creditors balance and the aging report.

  PATH 2  BANK SETTLEMENT (secondary): a bank line runs the MATCHING LADDER
          (invoice-no -> amount+date +/-3d -> description) against the open items:
            match    -> settle (Dr Trade payables, Cr Bank); partials via outstanding_amount.
            no match -> CASH-TO-GHOST (card/instant: Amazon, Uber): book Dr Expense/Cr Bank
                        directly (bypassing payables) and log a CLOSED ghost so the bank
                        reconciliation is complete. outstanding = 0; never hits the control.

GUARDS (beyond the base spec, required for correctness):
  * REVERSE MATCH: a captured invoice also checks recently-booked GHOSTs (Amazon emails the
    receipt AFTER the card charge) and ENRICHES the ghost instead of re-posting — otherwise
    the expense double-counts.
  * IDEMPOTENT DEDUP on invoice_no / bank_id, so re-delivered feeds never double-post.

Stdlib only: a dataclass per Open Item, stored as JSON per counterparty.
"""
from .. import serial as sz
import json
import re
import os
import uuid
from dataclasses import dataclass, field, asdict
from datetime import date, timedelta
from decimal import Decimal

ZERO = Decimal("0.00")


def money(x):
    return Decimal(str(x)).quantize(Decimal("0.01"))


def _d(s):
    return date.fromisoformat(s[:10])


@dataclass
class OpenItem:
    counterparty_id: str
    entry_type: str                       # "PAYABLE" (v1)  ["RECEIVABLE" later]
    original_amount: str
    outstanding_amount: str               # crucial for partial settlements
    account: str                          # the Dr side (expense/asset) the Mind chose
    ifrs_classification: str              # inherits from the Mind, e.g. "IAS_16_PPE"
    created_by_rule: str                  # cites the IFRS paragraph that created the item
    # BASIS IS MACHINE-CHECKABLE. RATIONALE IS PROSE. THEY ARE NOT THE SAME FIELD.
    #
    # created_by_rule was carrying both, and a live run showed what that costs: 121
    # entries reading "Pension contributions are employee benefits, ..." and 92 reading
    # "Google Workspace is a general productivity suite ..." sat alongside
    # "[ADM-finance] IAS 1.103 | Administrative expense". Every one of them stamped
    # ifrs_classification IAS_1_103, so from the audit trail a cited decision and a
    # model's opinion were indistinguishable.
    #
    # basis answers "on whose authority" in a form a machine can count — a rule id, an
    # IFRS paragraph, or honestly "llm:deepseek-v4". rationale is the sentence a human
    # reads. A model may write the rationale; it may never write the basis.
    basis: str = ""                       # rule id | IFRS para | llm:<model> | derived
    rationale: str = ""                   # the prose explanation, model-written or not
    invoice_no: str = ""
    invoice_date: str = ""
    due_date: str = ""
    status: str = "OPEN"                  # OPEN | PARTIALLY_SETTLED | CLOSED | GHOST
    inception_type: str = "INVOICE"       # INVOICE | BANK_INFERRED
    # WHAT CURRENCY THIS DEBT IS IN, and what it was worth when it arose.
    #
    # A payable is the textbook MONETARY item (IAS 21.16): a fixed number of foreign
    # currency units, so its value in the functional currency moves with the rate even
    # though nothing about the invoice changes. Without these three fields the item is a
    # bare functional-currency number and the retranslation at 21.23(a) has nothing to
    # retranslate — and the difference on settlement at 21.28 has no original rate to
    # measure against. Blank currency means "functional", so nothing changes for the
    # single-currency case.
    currency: str = ""                    # ISO code; blank = functional currency
    fx_rate: str = ""                     # the 21.21 spot rate at initial recognition
    original_fc: str = ""                 # the amount in that currency, never restated
    outstanding_fc: str = ""              # what is still owed IN THAT CURRENCY
    item_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])

    def __post_init__(self):
        """Split created_by_rule into basis + rationale ONCE, at construction.

        Doing it here rather than at each of the five call sites means every item —
        invoice, ghost, receivable, and anything added later — is classified the same
        way, and an old record loaded from disk is classified too. A CITED basis looks
        like "[ADM-finance] IAS 1.103 | ..." or names a standard; anything else is a
        model's sentence and is recorded as such rather than allowed to pass as a rule."""
        if self.basis or self.rationale:
            return                                   # already split; respect it
        text = str(self.created_by_rule or "")
        cited = re.match(r"^\s*(\[[^\]]+\]|IAS\s?\d+[\d.]*|IFRS\s?\d+[\d.]*)", text)
        if cited:
            self.basis = cited.group(1).strip()
            self.rationale = text[cited.end():].lstrip(" |-").strip()
        elif text:
            self.basis = "llm:unattributed"          # prose with no citation — say so
            self.rationale = text
        # ALL THREE OR NONE. A foreign-currency payable carrying a currency but no rate
        # cannot be retranslated and cannot be settled at a measurable difference, and
        # the half-filled record is worse than the empty one: it LOOKS like FX is being
        # tracked. Refuse at construction, where the caller is still on the stack.
        fx = [bool(self.currency), bool(self.fx_rate), bool(self.original_fc)]
        if any(fx) and not all(fx):
            raise ValueError(
                "PARTIAL FX ON AN OPEN ITEM: currency=%r rate=%r original=%r — a monetary "
                "item in a foreign currency needs all three (IAS 21.21) or none"
                % (self.currency, self.fx_rate, self.original_fc))
    settlement_history: list = field(default_factory=list)

    def out(self):
        return money(self.outstanding_amount)


#: IAS 21.28 / IFRS for SMEs 30.10 - where exchange differences go
FX_ACCOUNT = "Foreign exchange gains/(losses)"

class CounterpartySubledger:
    def __init__(self, path=None):
        self.path = path
        self.items = []
        if path and os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                self.items = [OpenItem(**r) for r in json.load(fh)]

    # ---------------- Path 1: invoice-first inception ----------------
    def open_invoice(self, ledger, *, counterparty_id, account, gross, ifrs_classification,
                     created_by_rule, invoice_no="", invoice_date="", due_date="",
                     currency="", fx_rate="", original_fc=""):
        """A captured invoice OPENS a payable (or ENRICHES a matching ghost). Returns the item."""
        gross = money(gross)
        if invoice_no and any(i.invoice_no == invoice_no and i.counterparty_id == counterparty_id
                              for i in self.items):
            return self._find(counterparty_id, invoice_no)            # dedup: already captured
        ghost = self._match_ghost(counterparty_id, gross)
        if ghost:                                                     # receipt arrived AFTER the card charge
            ghost.invoice_no = invoice_no or ghost.invoice_no
            ghost.invoice_date = invoice_date or ghost.invoice_date
            ghost.due_date = due_date or ghost.due_date
            ghost.ifrs_classification = ifrs_classification
            ghost.created_by_rule = created_by_rule
            ghost.inception_type = "BANK_INFERRED+INVOICE"
            self._save()
            return ghost                                             # NO new journal — already booked
        item = OpenItem(counterparty_id=counterparty_id, entry_type="PAYABLE",
                        original_amount=str(gross), outstanding_amount=str(gross), account=account,
                        ifrs_classification=ifrs_classification, created_by_rule=created_by_rule,
                        invoice_no=invoice_no, invoice_date=invoice_date,
                        due_date=due_date or self._default_due(invoice_date), status="OPEN",
                        currency=currency, fx_rate=str(fx_rate or ""),
                        original_fc=str(original_fc or ""),
                        outstanding_fc=str(original_fc or ""))
        self.items.append(item)
        ledger.post(invoice_date or due_date, "Invoice %s %s" % (invoice_no, counterparty_id),
                    (account, gross, "dr"), ("Trade payables", gross, "cr"))
        self._save()
        return item

    # ---------------- Path 2: bank settlement (matching ladder) ----------------
    def settle_from_bank(self, ledger, *, counterparty_id, amount, when, desc, bank_id,
                         account, ifrs_classification, created_by_rule, matcher=None):
        """A bank line settles an open item, or falls back to Cash-to-Ghost. Returns (mode, item)."""
        amount = money(amount)
        if self.already_applied(bank_id):
            return "duplicate", None
        item = self._match(counterparty_id, amount, when, desc, matcher)
        if item:
            self.settle(ledger, item, amount, when, bank_id)
            return "settled", item
        return "ghost", self.book_ghost(ledger, counterparty_id=counterparty_id, amount=amount,
                                        when=when, desc=desc, bank_id=bank_id, account=account,
                                        ifrs_classification=ifrs_classification, created_by_rule=created_by_rule)

    def already_applied(self, bank_id):
        return any(bank_id in [h.get("bank_id") for h in i.settlement_history] for i in self.items)

    def match_open(self, counterparty_id, amount, when, desc, matcher=None):
        """Return the open item this bank line would settle (or None) WITHOUT posting."""
        return self._match(counterparty_id, money(amount), when, desc, matcher)

    def settle(self, ledger, item, amount, when, bank_id, bank="Bank", native=None):
        """Settle (or partially settle) a specific open item against a bank payment."""
        if item.currency:
            return self._settle_foreign(ledger, item, amount, when, bank_id, bank, native)
        amount = money(amount)
        pay = min(amount, item.out())
        item.outstanding_amount = str(item.out() - pay)
        item.settlement_history.append({"bank_id": bank_id, "date": when, "amount": str(pay)})
        item.status = "CLOSED" if item.out() == ZERO else "PARTIALLY_SETTLED"
        ledger.post(when, "Settle %s %s" % (item.invoice_no or item.item_id, item.counterparty_id),
                    ("Trade payables", pay, "dr"), (bank, pay, "cr"))
        self._save()
        return pay

    # ---------------- foreign currency: IAS 21.21 / 21.23(a) / 21.28 ----------------
    def _settle_foreign(self, ledger, item, paid, when, bank_id, bank, native):
        """A payable or receivable owed in a FOREIGN currency is settled.

        It is cleared at its CARRYING amount (the rate it was recognised at, or the last
        reporting-date rate); what was actually paid or received differs by the change in
        the rate since - the exchange difference, recognised in profit or loss (IAS 21.28 /
        IFRS for SMEs 30.10). A supplier invoice of USD 100 carried at EUR 800 and paid
        with EUR 840: Dr Trade payables 800, Dr exchange loss 40, Cr Bank 840.

        `native` is the foreign amount the payment covers - known when it left an account
        in that currency. Paid in the functional currency against the invoice number, it
        settles the whole foreign amount still owed."""
        paid = money(paid)
        owed_fc = Decimal(item.outstanding_fc or item.original_fc or "0")
        native_paid = Decimal(str(native)) if native else owed_fc
        if native_paid >= owed_fc or owed_fc - native_paid <= Decimal("0.01"):
            native_paid, carrying = owed_fc, item.out()
        else:
            carrying = money(item.out() * native_paid / owed_fc) if owed_fc else item.out()
        diff = money(paid - carrying)
        payable = item.entry_type == "PAYABLE"
        ctrl = "Trade payables" if payable else "Trade receivables"
        legs = [(ctrl, carrying, "dr" if payable else "cr"),
                (bank, paid, "cr" if payable else "dr")]
        if diff:
            # paying MORE for a payable is a loss; receiving MORE for a receivable a gain
            loss = diff > 0 if payable else diff < 0
            legs.append(("%s" % FX_ACCOUNT, abs(diff), "dr" if loss else "cr"))
        ledger.post(when, "Settle %s %s (%s %s)" % (item.invoice_no or item.item_id,
                                                     item.counterparty_id, item.currency,
                                                     native_paid), *legs)
        item.outstanding_amount = str(money(item.out() - carrying))
        item.outstanding_fc = str(owed_fc - native_paid)
        item.settlement_history.append({"bank_id": bank_id, "date": when, "amount": str(paid),
                                        "native": str(native_paid), "exchange": str(diff)})
        item.status = "CLOSED" if Decimal(item.outstanding_fc) <= 0 else "PARTIALLY_SETTLED"
        if item.status == "CLOSED":
            item.outstanding_amount = "0.00"
        self._save()
        return min(paid, carrying) if payable else paid

    def retranslate(self, ledger, rate_for, as_of):
        """IAS 21.23(a) at a REPORTING date: every open foreign payable and receivable is a
        monetary item, carried at its outstanding foreign amount x the closing rate.
        rate_for(currency) -> rate (functional per one unit). -> [row]."""
        rows = []
        for it in self.items:
            if not it.currency or it.status not in ("OPEN", "PARTIALLY_SETTLED"):
                continue
            owed_fc = Decimal(it.outstanding_fc or it.original_fc or "0")
            if owed_fc <= 0:
                continue
            rate = rate_for(it.currency)
            new = money(owed_fc * Decimal(str(rate)))
            delta = money(new - it.out())
            if not delta:
                continue
            payable = it.entry_type == "PAYABLE"
            ctrl = "Trade payables" if payable else "Trade receivables"
            grows = delta > 0                          # the item is now worth MORE
            loss = grows if payable else not grows
            ledger.post(as_of, "IAS 21.23 retranslation %s %s %s @ %s"
                        % (it.invoice_no or it.item_id, it.currency, owed_fc, rate),
                        (ctrl, abs(delta), "cr" if payable == grows else "dr"),
                        (FX_ACCOUNT, abs(delta), "dr" if loss else "cr"))
            it.outstanding_amount = str(new)
            it.fx_rate = str(rate)
            rows.append({"item": it.item_id, "invoice": it.invoice_no, "currency": it.currency,
                         "native": str(owed_fc), "new": str(new), "delta": str(delta)})
        if rows:
            self._save()
        return rows

    def book_ghost(self, ledger, *, counterparty_id, amount, when, desc, bank_id, account,
                   ifrs_classification, created_by_rule, bank="Bank"):
        """Cash-to-Ghost: a purchase whose obligation was NEVER observably outstanding
        (the bank line already shows it settled). Obligation Engine ruling: an
        economic obligation that lives for a moment is not a recognisable liability,
        and a payable the evidence never showed must not be invented — so the posting
        is direct: Dr account / Cr Bank. Trade payables moves ONLY when an obligation
        is observed outstanding (a captured invoice) and later settled.

        The ghost item still lands in the counterparty register (outstanding 0), so
        the relationship history is complete and reverse-matching (the invoice that
        arrives AFTER the card payment) still works."""
        amount = money(amount)
        ghost = OpenItem(counterparty_id=counterparty_id, entry_type="PAYABLE",
                         original_amount=str(amount), outstanding_amount="0.00", account=account,
                         ifrs_classification=ifrs_classification, created_by_rule=created_by_rule,
                         due_date=when, status="GHOST", inception_type="BANK_INFERRED",
                         settlement_history=[{"bank_id": bank_id, "date": when, "amount": str(amount)}])
        self.items.append(ghost)
        ledger.post(when, "Cash purchase %s" % desc[:40],
                    (account, amount, "dr"), (bank, amount, "cr"))
        self._save()
        return ghost

    # ---------------- the RECEIVABLE side (IFRS 15: performance before cash) ----------------
    def open_receivable(self, ledger, *, counterparty_id, account, gross, ifrs_classification,
                        created_by_rule, invoice_no="", invoice_date="", due_date="",
                        currency="", fx_rate="", original_fc=""):
        """An issued customer invoice OPENS a receivable — the unconditional right to
        consideration (IFRS 15.108): Dr Trade receivables / Cr `account` (Revenue when
        the obligation is satisfied; Deferred revenue when payment is due before
        performance, IFRS 15.106)."""
        gross = money(gross)
        if invoice_no and any(i.invoice_no == invoice_no and i.counterparty_id == counterparty_id
                              and i.entry_type == "RECEIVABLE" for i in self.items):
            return next(i for i in self.items if i.invoice_no == invoice_no
                        and i.counterparty_id == counterparty_id and i.entry_type == "RECEIVABLE")
        item = OpenItem(counterparty_id=counterparty_id, entry_type="RECEIVABLE",
                        original_amount=str(gross), outstanding_amount=str(gross), account=account,
                        ifrs_classification=ifrs_classification, created_by_rule=created_by_rule,
                        invoice_no=invoice_no, invoice_date=invoice_date,
                        due_date=due_date or self._default_due(invoice_date), status="OPEN",
                        currency=currency, fx_rate=str(fx_rate or ""),
                        original_fc=str(original_fc or ""),
                        outstanding_fc=str(original_fc or ""))
        self.items.append(item)
        ledger.post(invoice_date or due_date, "Customer invoice %s %s" % (invoice_no, counterparty_id),
                    ("Trade receivables", gross, "dr"), (account, gross, "cr"))
        self._save()
        return item

    def match_open_receivable(self, counterparty_id, amount, when, desc):
        """The open receivable this bank RECEIPT would settle (or None) — no posting."""
        return self._match(counterparty_id, money(amount), when, desc, None, kind="RECEIVABLE")

    def settle_receivable(self, ledger, item, amount, when, bank_id, bank="Bank", native=None):
        """Customer cash extinguishes the receivable: Dr Bank / Cr Trade receivables."""
        if item.currency:
            return self._settle_foreign(ledger, item, amount, when, bank_id, bank, native)
        amount = money(amount)
        pay = min(amount, item.out())
        item.outstanding_amount = str(item.out() - pay)
        item.settlement_history.append({"bank_id": bank_id, "date": when, "amount": str(pay)})
        item.status = "CLOSED" if item.out() == ZERO else "PARTIALLY_SETTLED"
        ledger.post(when, "Receipt %s %s" % (item.invoice_no or item.item_id, item.counterparty_id),
                    (bank, pay, "dr"), ("Trade receivables", pay, "cr"))
        self._save()
        return pay

    def book_ghost_receivable(self, ledger, *, counterparty_id, amount, when, desc, bank_id,
                              account, ifrs_classification, created_by_rule, bank="Bank"):
        """RECEIVABLE mirror of cash-to-ghost — a receipt whose receivable was never
        observably outstanding posts DIRECT (Dr Bank / Cr income); the register keeps
        the counterparty item. Trade receivables will move only when the IFRS 15
        invoice module makes a receivable OBSERVABLY outstanding before settlement."""
        amount = money(amount)
        ghost = OpenItem(counterparty_id=counterparty_id, entry_type="RECEIVABLE",
                         original_amount=str(amount), outstanding_amount="0.00", account=account,
                         ifrs_classification=ifrs_classification, created_by_rule=created_by_rule,
                         due_date=when, status="GHOST", inception_type="BANK_INFERRED",
                         settlement_history=[{"bank_id": bank_id, "date": when, "amount": str(amount)}])
        self.items.append(ghost)
        ledger.post(when, "Receipt %s" % desc[:40],
                    (bank, amount, "dr"), (account, amount, "cr"))
        self._save()
        return ghost

    # ---------------- matching ----------------
    def _open(self, cp, kind="PAYABLE"):
        return [i for i in self.items if i.counterparty_id == cp and i.entry_type == kind
                and i.status in ("OPEN", "PARTIALLY_SETTLED")]

    def _match(self, cp, amount, when, desc, matcher, kind="PAYABLE"):
        low = (desc or "").lower()
        for it in self.items:                                        # 1. invoice number anywhere (globally unique)
            if it.entry_type == kind and it.status in ("OPEN", "PARTIALLY_SETTLED") \
                    and it.invoice_no and it.invoice_no.lower() in low:
                return it
        cands = self._open(cp, kind)                                  # 2. amount (+ date) within this counterparty
        # a FOREIGN item's carrying amount moves with the rate: what arrives is near it,
        # not equal to it (the invoice number, step 1, is the strong evidence)
        exact = [it for it in cands
                 if abs(it.out() - amount) <= (max(Decimal("0.05"), it.out() * Decimal("0.05"))
                                               if it.currency else Decimal("0.05"))]
        if len(exact) == 1:
            return exact[0]
        if len(exact) > 1:                                           # 3. disambiguate same-amount by date proximity
            return min(exact, key=lambda it: abs((_d(when) - _d(it.due_date or when)).days))
        return None

    def _match_ghost(self, cp, amount):
        for it in self.items:
            if it.counterparty_id == cp and it.status == "GHOST" and not it.invoice_no \
                    and abs(money(it.original_amount) - amount) <= Decimal("0.05"):
                return it
        return None

    def _find(self, cp, invoice_no):
        return next((i for i in self.items if i.counterparty_id == cp and i.invoice_no == invoice_no), None)

    @staticmethod
    def _default_due(invoice_date):
        if not invoice_date:
            return ""
        d = _d(invoice_date)
        eom = (d.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)  # end of month
        return str(eom + timedelta(days=30))                        # EOM + 30 (standard UK terms)

    # ---------------- the control invariant ----------------
    def void(self, item_id, reason):
        """An open item whose INVOICE was reversed. Not a settlement — nobody paid it —
        so it must not join settlement_history as if money moved. The item stays in the
        register (nothing is ever deleted) with outstanding zeroed, which is what makes
        control_balance() agree with the reversed GL again.

        Pepper's rule is that the GL control is a live roll-up asserted against the
        register, never plugged; so when reverse_entry() unwinds an invoice_open, the
        item it created has to be voided in the same breath or the invariant fails —
        which is exactly how this gap was found."""
        item = next((i for i in self.items if i.item_id == item_id), None)
        if item is None:
            raise KeyError("no open item %s" % item_id)
        if item.status == "VOID":
            return item
        item.settlement_history.append({"type": "VOID", "reason": str(reason)[:160],
                                        "was_outstanding": item.outstanding_amount})
        item.outstanding_amount = "0.00"
        item.status = "VOID"
        self._save()
        return item

    def control_balance(self):
        return sum((i.out() for i in self.items
                    if i.status in ("OPEN", "PARTIALLY_SETTLED")
                    and i.entry_type == "PAYABLE"), ZERO)

    def receivables_control(self):
        return sum((i.out() for i in self.items
                    if i.status in ("OPEN", "PARTIALLY_SETTLED")
                    and i.entry_type == "RECEIVABLE"), ZERO)

    def assert_ties(self, ledger, account="Trade payables"):
        gl = -ledger.balance(account)                               # liability: credit balance -> positive owed
        roll = self.control_balance()
        if gl != roll:
            raise AssertionError("CONTROL OUT OF SYNC: subledger %s != GL %s" % (roll, gl))
        return roll

    def aging(self, as_of):
        buckets = {"0-30": ZERO, "31-60": ZERO, "61-90": ZERO, "90+": ZERO}
        for i in self.items:
            if i.status in ("OPEN", "PARTIALLY_SETTLED"):
                days = (_d(as_of) - _d(i.due_date or as_of)).days
                k = "0-30" if days <= 30 else "31-60" if days <= 60 else "61-90" if days <= 90 else "90+"
                buckets[k] += i.out()
        return buckets

    def rollforward(self):
        raised = sum((money(i.original_amount) for i in self.items
                      if i.inception_type.startswith("INVOICE") and i.status != "VOID"), ZERO)
        # A VOID is not a payment — nobody paid it — so it must not land in `payments`
        # or the roll-forward would report money moving that never did. It leaves via
        # `raised` instead: the invoice is treated as never validly raised.
        paid = sum((money(h["amount"]) for i in self.items for h in i.settlement_history
                    if i.status != "GHOST" and h.get("type") != "VOID"), ZERO)
        ghosts = sum((money(i.original_amount) for i in self.items if i.status == "GHOST"), ZERO)
        voided = sum((money(h["was_outstanding"]) for i in self.items
                      for h in i.settlement_history if h.get("type") == "VOID"), ZERO)
        return {"invoices_raised": raised, "payments": paid, "closing": self.control_balance(),
                "direct_purchases_memo": ghosts, "voided_memo": voided}

    def _save(self):
        if self.path:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            sz.write_json(self.path, [asdict(i) for i in self.items], indent=1)
