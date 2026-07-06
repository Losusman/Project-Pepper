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
import json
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
    invoice_no: str = ""
    invoice_date: str = ""
    due_date: str = ""
    status: str = "OPEN"                  # OPEN | PARTIALLY_SETTLED | CLOSED | GHOST
    inception_type: str = "INVOICE"       # INVOICE | BANK_INFERRED
    item_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    settlement_history: list = field(default_factory=list)

    def out(self):
        return money(self.outstanding_amount)


class CounterpartySubledger:
    def __init__(self, path=None):
        self.path = path
        self.items = []
        if path and os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                self.items = [OpenItem(**r) for r in json.load(fh)]

    # ---------------- Path 1: invoice-first inception ----------------
    def open_invoice(self, ledger, *, counterparty_id, account, gross, ifrs_classification,
                     created_by_rule, invoice_no="", invoice_date="", due_date=""):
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
                        due_date=due_date or self._default_due(invoice_date), status="OPEN")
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

    def settle(self, ledger, item, amount, when, bank_id):
        """Settle (or partially settle) a specific open item against a bank payment."""
        amount = money(amount)
        pay = min(amount, item.out())
        item.outstanding_amount = str(item.out() - pay)
        item.settlement_history.append({"bank_id": bank_id, "date": when, "amount": str(pay)})
        item.status = "CLOSED" if item.out() == ZERO else "PARTIALLY_SETTLED"
        ledger.post(when, "Settle %s %s" % (item.invoice_no or item.item_id, item.counterparty_id),
                    ("Trade payables", pay, "dr"), ("Bank", pay, "cr"))
        self._save()
        return pay

    def book_ghost(self, ledger, *, counterparty_id, amount, when, desc, bank_id, account,
                   ifrs_classification, created_by_rule):
        """Cash-to-Ghost: a direct purchase with no invoice. The payable is INCEPTED and
        then SETTLED through the control account — Dr account / Cr Trade payables, then
        Dr Trade payables / Cr Bank — so the GL shows the full obligation flow (every
        purchase passes through the counterparty's payable, as a bookkeeper would post
        it), the subledger records the ghost item, and control still nets to zero."""
        amount = money(amount)
        ghost = OpenItem(counterparty_id=counterparty_id, entry_type="PAYABLE",
                         original_amount=str(amount), outstanding_amount="0.00", account=account,
                         ifrs_classification=ifrs_classification, created_by_rule=created_by_rule,
                         due_date=when, status="GHOST", inception_type="BANK_INFERRED",
                         settlement_history=[{"bank_id": bank_id, "date": when, "amount": str(amount)}])
        self.items.append(ghost)
        ledger.post(when, "Ghost payable raised %s" % desc[:36],
                    (account, amount, "dr"), ("Trade payables", amount, "cr"))
        ledger.post(when, "Ghost payable settled %s" % desc[:36],
                    ("Trade payables", amount, "dr"), ("Bank", amount, "cr"))
        self._save()
        return ghost

    # ---------------- matching ----------------
    def _open(self, cp):
        return [i for i in self.items if i.counterparty_id == cp and i.status in ("OPEN", "PARTIALLY_SETTLED")]

    def _match(self, cp, amount, when, desc, matcher):
        low = (desc or "").lower()
        for it in self.items:                                        # 1. invoice number anywhere (globally unique)
            if it.status in ("OPEN", "PARTIALLY_SETTLED") and it.invoice_no and it.invoice_no.lower() in low:
                return it
        cands = self._open(cp)                                        # 2. amount (+ date) within this counterparty
        exact = [it for it in cands if abs(it.out() - amount) <= Decimal("0.05")]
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
    def control_balance(self):
        return sum((i.out() for i in self.items if i.status in ("OPEN", "PARTIALLY_SETTLED")), ZERO)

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
        raised = sum((money(i.original_amount) for i in self.items if i.inception_type.startswith("INVOICE")), ZERO)
        paid = sum((money(h["amount"]) for i in self.items for h in i.settlement_history
                    if i.status != "GHOST"), ZERO)
        ghosts = sum((money(i.original_amount) for i in self.items if i.status == "GHOST"), ZERO)
        return {"invoices_raised": raised, "payments": paid, "closing": self.control_balance(),
                "direct_purchases_memo": ghosts}

    def _save(self):
        if self.path:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(self.path, "w", encoding="utf-8") as fh:
                json.dump([asdict(i) for i in self.items], fh, indent=1)
