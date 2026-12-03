"""Invoicing - the sales invoices a business ISSUES, and what issuing one does to the books.

Until now Pepper could capture an invoice it received and hold a receipt it could not yet
explain, but it could not raise one. A founder billing a customer did it elsewhere, and
the bank receipt that followed arrived with nothing to settle.

A DRAFT IS NOT A POSTING. Drafts are saved, edited and deleted freely; they touch no
account and consume no number.

ISSUING IS. It fixes the next number in the sequence (numbers are never reused - a gap
or a duplicate in an invoice sequence is the first thing a VAT inspector looks for),
and opens a receivable for the total: Dr Trade receivables / Cr Revenue (IFRS for SMEs
Section 23 - revenue from a service rendered or goods delivered; IFRS 15.108 - an
unconditional right to consideration is a receivable). From then on the customer's
payment settles it automatically: a bank receipt quoting the invoice number matches the
open receivable at PROVEN, and a receipt that arrived EARLIER and is being held is
applied the moment the invoice exists.

WHAT IT REFUSES
    * an invoice in a currency other than the books' own - IAS 21 translation is a gate
      the engine does not guess through
    * tax on an invoice when the books have no output-tax account - crediting the whole
      gross to Revenue would overstate revenue by the tax
    * an issue date outside an open period
    * deleting or editing an issued invoice - it is a document the customer holds
"""
import io
import re
import json
import os
import uuid
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from .money import ZERO, money
from .accountability import governed

INVOICE_PREFIX = "INV-"
REVENUE = "Revenue"
OUTPUT_TAX = "VAT payable"


def _d(x):
    try:
        return Decimal(str(x if x not in (None, "") else "0"))
    except Exception:
        raise ValueError("not a number: %r" % (x,))


class InvoicingMixin:

    # ------------------------------------------------------------ storage
    def _invoice_book(self):
        if getattr(self, "_invoices", None) is None:
            path = os.path.join(self._paths["books"], "invoices.json")
            book = {"seq": 0, "invoices": {}, "customers": {}, "seller": {},
                    "recurring": {}}
            if os.path.exists(path):
                try:
                    with io.open(path, encoding="utf-8") as fh:
                        book.update(json.load(fh))
                except (IOError, ValueError):
                    pass
            self._invoices = book
        return self._invoices

    def _save_invoice_book(self):
        from .. import serial as sz
        sz.write_json(os.path.join(self._paths["books"], "invoices.json"),
                      self._invoice_book(), indent=1, default=str)

    # ------------------------------------------------------------ arithmetic
    @staticmethod
    def invoice_totals(lines):
        """Totals computed HERE, never trusted from the browser."""
        subtotal = tax = ZERO
        out = []
        for ln in lines or []:
            qty = _d(ln.get("qty") or 0)
            price = _d(ln.get("unit_price") or 0)
            rate = _d(ln.get("tax_rate") or 0)
            amount = money(qty * price)
            line_tax = money(amount * rate / Decimal("100"))
            subtotal += amount
            tax += line_tax
            out.append(dict(ln, amount=str(amount), tax=str(line_tax)))
        total = money(subtotal + tax)
        return out, {"subtotal": str(money(subtotal)), "tax": str(money(tax)),
                     "total": str(total)}

    # ------------------------------------------------------------ reading
    def invoice_state(self):
        """Everything the invoice screen needs: invoices, customers, the seller block
        last used, the next number, and the books' own currency."""
        book = self._invoice_book()
        seller = dict(book.get("seller") or {})
        seller.setdefault("name", getattr(self.cfg, "legal_name", "") or "")
        return {"invoices": sorted(book["invoices"].values(),
                                   key=lambda r: (r.get("issue_date") or "",
                                                  r.get("number") or ""), reverse=True),
                "customers": sorted(book["customers"].values(),
                                    key=lambda c: c.get("name", "").lower()),
                "seller": seller,
                "next_number": "%s%04d" % (INVOICE_PREFIX, int(book["seq"]) + 1),
                "currency": getattr(self.cfg, "functional_currency", "GBP") or "GBP",
                "output_tax_account": OUTPUT_TAX in self.ledger.coa,
                "recurring": sorted(book.get("recurring", {}).values(),
                                    key=lambda r: r.get("next_date") or ""),
                "revenue_basis": "on_settlement" if self._settlement_basis() else "on_issue",
                # is "Accept online payment" possible yet? (online_payments.py)
                "stripe": self.stripe_status() if hasattr(self, "stripe_status") else {}}

    # ------------------------------------------------------------ drafts
    @governed("draft_invoice", target=lambda a, k: (a[0] or {}).get("number") or (a[0] or {}).get("id") or "new draft")
    def save_invoice(self, rec):
        """Create or update a DRAFT. -> the stored draft. Touches no account."""
        book = self._invoice_book()
        inv_id = str(rec.get("id") or "") or "inv_" + uuid.uuid4().hex[:10]
        old = book["invoices"].get(inv_id)
        if old and old.get("status") != "draft":
            raise ValueError("invoice %s is %s - an issued invoice cannot be edited"
                             % (old.get("number"), old.get("status")))
        lines, totals = self.invoice_totals(rec.get("lines"))
        draft = {
            "id": inv_id, "status": "draft", "number": "",
            "seller": dict(rec.get("seller") or {}),
            "bill_to": dict(rec.get("bill_to") or {}),
            "issue_date": str(rec.get("issue_date") or date.today())[:10],
            "due_date": str(rec.get("due_date") or rec.get("issue_date") or date.today())[:10],
            "currency": str(rec.get("currency") or self.invoice_state()["currency"]).upper(),
            "lines": lines, "totals": totals,
            "notes": str(rec.get("notes") or "")[:2000],
            "pay_link": str(rec.get("pay_link") or "")[:500],
            # "Accept online payment" - Pepper's own Stripe Checkout (online_payments.py)
            "accept_online_payment": bool(rec.get("accept_online_payment")),
            "logo": rec.get("logo") if (rec.get("logo") or "").startswith("data:image/")
                    and len(rec.get("logo")) < 1_400_000 else (old or {}).get("logo", ""),
            # FOREIGN CURRENCY: units of the books' currency per ONE unit of the invoice's
            # (IFRS for SMEs 30.8 - the spot rate on the transaction date). Stated by the
            # person issuing it, never fetched or assumed.
            "fx_rate": str(rec.get("fx_rate") or "") if str(rec.get("currency") or "")
                       .upper() not in ("", self.invoice_state()["currency"]) else "",
            "repeat": self._clean_repeat(rec.get("repeat")),
            "recurring_id": str(rec.get("recurring_id") or (old or {}).get("recurring_id") or ""),
        }
        book["invoices"][inv_id] = draft
        if draft["seller"]:
            book["seller"] = {k: v for k, v in draft["seller"].items()}
        self._save_invoice_book()
        return draft

    @governed("draft_invoice")
    def delete_invoice(self, inv_id):
        book = self._invoice_book()
        rec = book["invoices"].get(inv_id)
        if rec is None:
            raise KeyError("no invoice %s" % inv_id)
        if rec.get("status") != "draft":
            raise ValueError("invoice %s is issued - it is a document the customer holds, "
                             "and is corrected by a credit note, not deleted"
                             % rec.get("number"))
        del book["invoices"][inv_id]
        self._save_invoice_book()
        return True

    # ------------------------------------------------------------ issuing
    @governed("issue_invoice")
    def issue_invoice(self, inv_id):
        """Fix the number, open the receivable, apply any receipt already waiting."""
        book = self._invoice_book()
        rec = book["invoices"].get(inv_id)
        if rec is None:
            raise KeyError("no invoice %s" % inv_id)
        if rec.get("status") != "draft":
            raise ValueError("invoice %s is already %s" % (rec.get("number"), rec["status"]))
        customer = str((rec.get("bill_to") or {}).get("name") or "").strip()
        if not customer:
            raise ValueError("an invoice needs the customer it is billed to")
        lines, totals = self.invoice_totals(rec.get("lines"))
        if not lines or _d(totals["total"]) <= ZERO:
            raise ValueError("an invoice needs at least one line with an amount")
        fc = (getattr(self.cfg, "functional_currency", "GBP") or "GBP").upper()
        foreign = rec.get("currency", fc).upper() != fc
        if foreign and not self._settlement_basis() and _d(rec.get("fx_rate") or 0) <= ZERO \
                and hasattr(self, "rates"):
            # ACCRUAL IN A FOREIGN CURRENCY (IAS 21.21 / SMEs 30.7): the receivable is
            # recorded at the spot rate on the issue date - the one stated, else the
            # published rate - and kept in its own currency, so the year end retranslates
            # it (30.9) and the payment settles it with an exchange difference (30.10)
            from ..ledger import fx as _fx
            try:
                rec["fx_rate"] = str(self.rates.get(rec.get("currency", fc).upper() + fc,
                                                    rec["issue_date"])[0])
            except _fx.MissingRate:
                pass                                   # asked for below, never assumed
        if foreign:
            if _d(rec.get("fx_rate") or 0) <= ZERO:
                raise ValueError("a %s invoice needs the exchange rate you are using - how "
                                 "many %s is one %s (IFRS for SMEs 30.8)"
                                 % (rec.get("currency"), fc, rec.get("currency")))
        tax = _d(totals["tax"])
        if tax > ZERO and OUTPUT_TAX not in self.ledger.coa:
            raise ValueError("this invoice charges %s of tax and the books have no '%s' "
                             "account - issue it without tax, or add the account first"
                             % (tax, OUTPUT_TAX))
        self.period_gate.require_source_date(rec["issue_date"], "invoice")
        if rec.get("accept_online_payment") and hasattr(self, "stripe_state"):
            st = self.stripe_state()
            if not (st.get("stripe_account_id") and st.get("stripe_payments_enabled")):
                raise ValueError("online payment is switched on but Stripe is not connected "
                                 "and ready to take payments - connect Stripe in Settings, "
                                 "or untick 'Accept online payment'")

        book["seq"] = int(book.get("seq") or 0) + 1
        number = "%s%04d" % (INVOICE_PREFIX, book["seq"])
        total = money(_d(totals["total"]))
        cp = self._cp(customer)
        if self._settlement_basis():
            # ON SETTLEMENT (the entity's policy): the invoice is a document in the
            # register, owed but not yet revenue. Nothing posts until the customer pays.
            did = uuid.uuid4().hex[:12]
            self._log(decision_id=did, ref="invoice:" + number, route="answer",
                      standard="entity policy",
                      paragraph="invoice revenue on settlement - recorded in the invoice "
                                "register; revenue is recognised when it is paid",
                      detail="%s to %s: %s issued, awaiting payment" % (number, customer, total))
            rec.update({"status": "issued", "number": number, "lines": lines,
                        "totals": totals, "issued_decision": did, "basis": "on_settlement",
                        "paid": "0.00", "balance": str(total), "payments": []})
            if foreign:
                rec["functional_total"] = str(money(total * _d(rec["fx_rate"])))
            book["customers"][cp] = dict(rec.get("bill_to") or {}, key=cp)
            self._start_recurring(rec)
            self._attach_online_payment(rec)
            self._save_invoice_book()
            applied = self._apply_waiting_receipts(number)
            return dict(book["invoices"][inv_id], applied_receipts=applied)
        did = uuid.uuid4().hex[:12]
        self.ledger.begin(did, {"kind": "declaration",
                                "legs": [{"account_id": "", "ref": "invoice:" + number}]})
        rate = _d(rec.get("fx_rate") or 1) if foreign else Decimal("1")
        fx_kw = ({"currency": rec.get("currency").upper(), "fx_rate": str(rate),
                  "original_fc": str(total)} if foreign else {})
        f_total, f_tax = money(total * rate), money(tax * rate)
        item = self.sub.open_receivable(
            self.ledger, counterparty_id=cp, account=REVENUE,
            gross=f_total if not tax else money(f_total - f_tax),
            ifrs_classification="IFRS_15",
            created_by_rule="IFRS for SMEs 23 / IFRS 15.108 - invoice issued",
            invoice_no=number, invoice_date=rec["issue_date"], due_date=rec["due_date"],
            **fx_kw)
        if tax:
            # the tax is owed to the authority, not earned: same receivable, own credit
            self.ledger.post(rec["issue_date"], "Output tax %s" % number,
                             ("Trade receivables", f_tax, "dr"), (OUTPUT_TAX, f_tax, "cr"))
            item.original_amount = str(f_total)
            item.outstanding_amount = str(f_total)
            self.sub._save()
        if foreign:
            rec["functional_total"] = str(f_total)
        self._log(decision_id=did, ref="invoice:" + number, route="customer_invoice",
                  standard="IFRS for SMEs",
                  paragraph="Section 23 - revenue for goods delivered or a service "
                            "rendered; the invoice is an unconditional right to "
                            "consideration (IFRS 15.108)",
                  detail="%s to %s: %s (%d line(s))" % (number, customer, total, len(lines)))
        rec.update({"status": "issued", "number": number, "lines": lines,
                    "totals": totals, "issued_decision": did, "basis": "on_issue",
                    "paid": "0.00", "balance": str(total), "payments": []})
        book["customers"][cp] = dict(rec.get("bill_to") or {}, key=cp)
        self._start_recurring(rec)
        self._attach_online_payment(rec)
        self._save_invoice_book()
        applied = self._apply_waiting_receipts(number)
        return dict(book["invoices"][inv_id], applied_receipts=applied)

    def _attach_online_payment(self, rec):
        """An issued invoice that accepts online payment carries Pepper's signed PAY NOW
        link - for the PDF and the email. The Stripe session is made when it is clicked."""
        if rec.get("accept_online_payment") and hasattr(self, "pay_link"):
            rec["payment_status"] = "unpaid"
            rec["pay_now_url"] = self.pay_link(rec["id"])

    def _settlement_basis(self):
        return (getattr(self.cfg, "invoice_revenue", "on_settlement") or
                "on_settlement") == "on_settlement"

    def _invoice_by_number(self, number):
        for rec in self._invoice_book()["invoices"].values():
            if (rec.get("number") or "").upper() == str(number or "").upper():
                return rec
        return None

    def _record_payment(self, rec, bank_id, when, amount):
        """What the customer has paid against the invoice, and what is left."""
        paid = money(_d(rec.get("paid")) + amount)
        total = money(_d(rec["totals"]["total"]))
        rec["paid"] = str(paid)
        rec["balance"] = str(money(max(total - paid, ZERO)))
        rec.setdefault("payments", []).append(
            {"bank_id": bank_id, "date": str(when)[:10], "amount": str(money(amount))})
        rec["status"] = "paid" if paid >= total else "part-paid"
        self._save_invoice_book()

    def _apply_waiting_receipts(self, number):
        """A customer who paid BEFORE the invoice existed: the receipt was held against
        them, quoting this number. It is applied now, not left to be noticed."""
        done = []
        rec = self._invoice_by_number(number)
        for bank_id, held in list((getattr(self, "unapplied", None) or {}).items()):
            if held.get("state") != "open":
                continue
            if str(held.get("invoice_ref") or "").upper() != number.upper():
                continue
            try:
                if rec is not None and rec.get("basis") == "on_settlement":
                    # the payment IS the settlement: the held cash becomes revenue now
                    out = self.apply_receipt(bank_id, "REVENUE")
                    self._record_payment(rec, bank_id, held.get("date"),
                                         money(_d(out["applied"])))
                else:
                    out = self.apply_receipt(bank_id, "INVOICE", invoice_no=number)
                    if rec is not None:
                        self._record_payment(rec, bank_id, held.get("date"),
                                             money(_d(out["applied"])))
                done.append(dict(out, bank_id=bank_id))
            except (KeyError, ValueError):
                continue
        return done

    # ------------------------------------------------------------ recurring
    FREQUENCIES = {"weekly": (0, 7), "monthly": (1, 0), "quarterly": (3, 0),
                   "yearly": (12, 0)}

    def _clean_repeat(self, rep):
        """{every, until, auto_issue} or None. Anything else is not a schedule."""
        if not isinstance(rep, dict) or rep.get("every") not in self.FREQUENCIES:
            return None
        until = str(rep.get("until") or "")[:10]
        return {"every": rep["every"], "until": until,
                "auto_issue": bool(rep.get("auto_issue"))}

    @classmethod
    def _next_date(cls, day, every):
        months, days = cls.FREQUENCIES[every]
        d = date(int(day[:4]), int(day[5:7]), int(day[8:10]))
        if days:
            from datetime import timedelta
            return (d + timedelta(days=days)).isoformat()
        m = d.month - 1 + months
        y, m = d.year + m // 12, m % 12 + 1
        import calendar
        return date(y, m, min(d.day, calendar.monthrange(y, m)[1])).isoformat()

    def _start_recurring(self, rec):
        """An issued invoice marked to repeat becomes the template of a profile; the
        next occurrence is one period after its issue date."""
        rep = rec.get("repeat")
        if not rep or rec.get("recurring_id"):
            return None
        book = self._invoice_book()
        rid = "rec_" + uuid.uuid4().hex[:8]
        from datetime import date as _date
        due_gap = (_date.fromisoformat(rec["due_date"]) -
                   _date.fromisoformat(rec["issue_date"])).days
        tmpl = {k: rec.get(k) for k in ("seller", "bill_to", "currency", "lines", "notes",
                                        "pay_link", "logo", "fx_rate")}
        book.setdefault("recurring", {})[rid] = {
            "id": rid, "template": tmpl, "every": rep["every"], "until": rep["until"],
            "auto_issue": rep["auto_issue"], "due_days": max(due_gap, 0),
            "next_date": self._next_date(rec["issue_date"], rep["every"]),
            "customer": (rec.get("bill_to") or {}).get("name", ""),
            "total": rec["totals"]["total"], "active": True,
            "generated": [rec["id"]], "started_from": rec.get("number")}
        rec["recurring_id"] = rid
        return rid

    @governed("issue_invoice")
    def stop_recurring(self, rid):
        book = self._invoice_book()
        prof = book.get("recurring", {}).get(rid)
        if prof is None:
            raise KeyError("no recurring invoice %s" % rid)
        prof["active"] = False
        self._save_invoice_book()
        return prof

    def run_recurring(self, as_of=None, allow_issue=True):
        """Raise every occurrence that has fallen due. -> [(profile, invoice, outcome)].

        Idempotent: an occurrence is keyed by its date, so running twice raises nothing
        twice. An occurrence is ISSUED only where the profile says so and issuing is
        allowed; otherwise - or when its month is not open - it is left as a draft for a
        person to look at, which is never a wrong outcome."""
        as_of = str(as_of or date.today())[:10]
        book = self._invoice_book()
        out, changed = [], False
        for prof in list(book.get("recurring", {}).values()):
            while prof.get("active") and prof["next_date"] <= as_of and \
                    (not prof.get("until") or prof["next_date"] <= prof["until"]):
                day = prof["next_date"]
                key = "%s@%s" % (prof["id"], day)
                if any(r.get("occurrence") == key for r in book["invoices"].values()):
                    prof["next_date"] = self._next_date(day, prof["every"])
                    continue
                from datetime import timedelta, date as _date
                draft = self.save_invoice(dict(
                    prof["template"], id="", issue_date=day,
                    due_date=(_date.fromisoformat(day) +
                              timedelta(days=prof.get("due_days", 0))).isoformat(),
                    recurring_id=prof["id"]))
                book["invoices"][draft["id"]]["occurrence"] = key
                prof["generated"].append(draft["id"])
                outcome = "draft"
                if prof.get("auto_issue") and allow_issue:
                    try:
                        self.issue_invoice(draft["id"])
                        outcome = "issued"
                    except Exception as exc:
                        outcome = "draft (not issued: %s)" % str(exc)[:80]
                out.append((prof["id"], draft["id"], outcome))
                prof["next_date"] = self._next_date(day, prof["every"])
                changed = True
            if prof.get("active") and prof.get("until") and prof["next_date"] > prof["until"]:
                prof["active"] = False
                changed = True
        # ONLY WHEN SOMETHING WAS RAISED. This runs whenever the screen opens; a write
        # on every look would mark the books changed and rebuild the engine each time.
        if changed:
            self._save_invoice_book()
        return out

    # ------------------------------------------------------ settlement basis
    class _RegisterMatch:
        """A receipt quoting an invoice WE issued on the settlement basis. The detector
        treats it like an open receivable - the invoice is our own document, which is
        structural evidence - and the handler posts the revenue."""
        register_only = True

        def __init__(self, rec):
            self.invoice_no = rec["number"]
            self.item_id = rec["id"]
            self.counterparty_id = (rec.get("bill_to") or {}).get("name", "")

    def match_issued_invoice(self, txn):
        """The issued, unpaid settlement-basis invoice this receipt quotes, or None."""
        if getattr(txn, "direction", "") != "inflow":
            return None
        acct = self.accounts.get(getattr(txn, "account_id", "") or "")
        fc = (getattr(self.cfg, "functional_currency", "GBP") or "GBP").upper()
        if acct is not None and (acct.currency or fc).upper() != fc:
            return None       # money landing in a foreign account is translated elsewhere
        text = ("%s %s" % (getattr(txn, "description", "") or "",
                           getattr(txn, "reference", "") or "")).upper()
        for rec in self._invoice_book()["invoices"].values():
            if rec.get("basis") != "on_settlement" or \
                    rec.get("status") not in ("issued", "part-paid"):
                continue
            num = (rec.get("number") or "").upper()
            if num and re.search(r"(?<![A-Z0-9])%s(?![0-9])" % re.escape(num), text):
                return self._RegisterMatch(rec)
        return None

    def settle_invoice_on_receipt(self, txn, did, match, e, erec):
        """The customer paid: the settled amount becomes revenue now.

        Dr the account the money landed in / Cr Revenue for what the invoice still owed.
        A payment larger than the balance is not revenue from nobody: the excess is held
        against the customer as an unapplied receipt, with the usual question."""
        rec = self._invoice_by_number(match.invoice_no)
        amt = txn.magnitude                                  # what arrived, in the books'
        rate = _d(rec.get("fx_rate") or 1) or Decimal("1")   # currency
        owed = money(_d(rec.get("balance") or rec["totals"]["total"]))   # invoice currency
        got = money(amt / rate)
        # A FOREIGN INVOICE IS NEVER PAID TO THE PENNY IN STERLING - the rate on the day
        # the customer paid differs from the one on the invoice. Within 5% it is the same
        # payment; the revenue is the cash that actually arrived (settlement basis).
        tol = money(owed * Decimal("0.05")) if rate != Decimal("1") else ZERO
        if abs(got - owed) <= tol:
            settle, excess = owed, ZERO
        elif got < owed:
            settle, excess = got, ZERO
        else:
            settle, excess = owed, money(amt - owed * rate)
        revenue = money(amt - excess)
        legs = [(self.bank_gl(txn), amt, "dr"), (REVENUE, revenue, "cr")]
        if excess > ZERO:
            legs.append((self.UNAPPLIED, excess, "cr"))
        self.ledger.post(txn.date, "Receipt %s %s" % (rec["number"], match.counterparty_id)[:60],
                         *legs)
        self._record_payment(rec, txn.bank_id, txn.date, settle)
        if excess > ZERO:
            self.unapplied[txn.bank_id] = {
                "date": txn.date, "counterparty": match.counterparty_id,
                "amount": str(excess), "invoice_ref": rec["number"],
                "desc": (txn.description or "")[:60],
                "account_id": getattr(txn, "account_id", "") or "", "state": "open",
                "ask": "%s paid %s more than invoice %s - is it for another invoice, or "
                       "payment on account?" % (match.counterparty_id, excess, rec["number"])}
            self._save("unapplied", self.unapplied)
        self._log(decision_id=did, ref=txn.bank_id, route="customer_receipt",
                  standard="entity policy",
                  paragraph="invoice revenue on settlement - recognised when the customer "
                            "pays the invoice it quotes",
                  event=e.name, event_hash=erec["hash"],
                  detail="%s settles %s of %s (%s)%s"
                         % (amt, settle, rec["number"], match.counterparty_id,
                            (" - %s held as overpayment" % excess) if excess else ""))
        return e.name
