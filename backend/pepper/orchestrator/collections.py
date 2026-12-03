"""DIRECT DEBIT COLLECTIONS — the collector's own record, read as IFRS 15 billing.

A Direct Debit provider (GoCardless, Stripe Bacs, a bank's own collection service) pays
the entity one lump a month. The bank line says GOCARDLESS PAYOUT and nothing else, so
on its own it can only be held as a contract liability nobody releases: 42,343 at Pablo
in one quarter, every pound of its subscription revenue.

The collector's register is the missing half. Each row is one collection - a customer,
an amount, the date it fell due, whether it was collected, and if it failed whether the
retry worked. Read by its COLUMNS, never by the sheet's name, so any collector's export
with that shape is read the same way:

  collected            the collector holds the money until its payout:
                       Dr Processor clearing / Cr Deferred revenue, released over the
                       month the subscription covers (IFRS 15.35(a), by days elapsed)
  failed               the service was still given, so revenue is NOT reversed: the
                       customer owes it - Dr Trade receivables / Cr Deferred revenue
  failed, retry paid   on the retry date the collector holds it:
                       Dr Processor clearing / Cr Trade receivables
  failed, still unpaid the receivable stays open, aged, and the owner is asked - a
                       write-off is a judgement (IFRS 9 / s11), never negative revenue

The payout then settles clearing exactly as any processor payout does (pipeline.py), so
the bank lump recognises nothing itself. Idempotent by collection id; a row in another
currency is held and asked about, never translated by guess."""
import json
import os
import uuid
from decimal import Decimal

from .money import money

COLLECTIONS_FILE = "collections.json"
CLEARING = "Processor clearing"
_ID = ("collection", "collection_id", "payment_id", "mandate_payment")
_DUE = ("due_date", "charge_date", "collection_date")


def _cols(columns):
    return {str(c or "").strip().lower() for c in columns}


def is_collections(columns):
    """Does a sheet's header read as a collector's register (id, amount, due, status)?"""
    c = _cols(columns)
    return bool(c & set(_ID)) and "amount" in c and bool(c & set(_DUE)) and "status" in c


def collection_fields(r):
    """Any collector's row -> the canonical keys this module reads."""
    low = dict((str(k or "").strip().lower(), v) for k, v in r.items())

    def first(keys):
        return next((low[k] for k in keys if low.get(k) not in (None, "")), None)
    return {"id": str(first(_ID) or ""),
            "customer": str(first(("customer", "customer_name", "payer")) or ""),
            "product": str(first(("tier", "plan", "product")) or ""),
            "amount": str(first(("amount",)) or "0"),
            "due": str(first(_DUE) or "")[:10],
            "status": str(first(("status",)) or "").strip().lower(),
            "retry_outcome": str(first(("retry_outcome", "retry_status")) or "").strip().lower(),
            "retry_date": str(first(("retry_date",)) or "")[:10],
            "currency": str(first(("currency",)) or "").upper()}


def _add_month(iso):
    from ..processors.workbook import _add_months
    return _add_months(iso, 1)


class CollectionsMixin:

    def _collections_path(self):
        return os.path.join(self._paths["books"], COLLECTIONS_FILE)

    def _collections(self):
        if getattr(self, "_collections_book", None) is None:
            p = self._collections_path()
            self._collections_book = (json.load(open(p, encoding="utf-8"))
                                      if os.path.exists(p) else {})
        return self._collections_book

    def _save_collections(self):
        from ..serial import write_json
        write_json(self._collections_path(), self._collections(), indent=1, default=str)

    def capture_collections(self, rows, as_of=""):
        """Collections due on or before `as_of` -> contracts, receivables and retries.
        -> {"collected": n, "failed": n, "retried": n, "unpaid": n, "held": n}."""
        from ..processors.base import derive_contract
        book, fc = self._collections(), self._functional()
        out = {"collected": 0, "failed": 0, "retried": 0, "unpaid": 0, "held": 0}
        contracts, failed = [], []
        for r in rows:
            r = collection_fields(r) if "due" not in r else r
            cid = "dd:" + r["id"]
            if not r["id"] or r["id"] in book or not r["due"] or (as_of and r["due"] > as_of):
                continue
            amount = money(Decimal(r["amount"] or 0))
            if amount <= 0:
                continue
            if r["currency"] and r["currency"] != fc:
                self._todo("collections_fx", r["currency"],
                           "Direct Debit collections in %s are held: say which account they "
                           "settle to and the rate used (IAS 21.21)" % r["currency"],
                           amount, r["due"])
                out["held"] += 1
                continue
            who = r["customer"]
            if not who or who.startswith("("):
                who = "Direct debit collection batch"     # the collector's aggregate line
            c = derive_contract({"id": cid, "customer": who, "gross": amount, "fee": 0,
                                 "date": r["due"], "period_start": r["due"],
                                 "period_end": _add_month(r["due"]), "currency": fc},
                                "direct debit", CLEARING)
            if r["status"] != "collected":
                c["settlement"] = "invoice"             # owed by the customer (15.108)
                failed.append(r)
            contracts.append(c)
            book[r["id"]] = {"contract": cid, "status": r["status"], "customer": who,
                             "amount": str(amount), "retry_outcome": r["retry_outcome"],
                             "retry_date": r["retry_date"], "retried_by": None}
            out["collected" if r["status"] == "collected" else "failed"] += 1
        if contracts:
            path = os.path.join(self._paths["books"], "collections_contracts.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(contracts, fh, indent=1, default=str)
            self.capture_contracts(path)
        out.update(self._settle_retries(as_of))
        self._save_collections()
        return out

    def _settle_retries(self, as_of):
        """A failed collection the retry recovered: the collector now holds it."""
        book, n, unpaid, owed = self._collections(), 0, 0, Decimal("0")
        for key, rec in sorted(book.items()):
            if rec["status"] == "collected" or rec.get("retried_by"):
                continue
            if rec.get("retry_outcome") != "collected":
                unpaid += 1
                owed += Decimal(rec["amount"])
                continue
            if not rec.get("retry_date") or (as_of and rec["retry_date"] > as_of):
                continue                                # recovered later, not yet
            inv = rec["contract"] + "-PERIOD"
            item = next((i for i in self.sub.items if i.entry_type == "RECEIVABLE"
                         and i.invoice_no == inv and i.out() > 0), None)
            if item is None:
                continue
            did = uuid.uuid4().hex[:12]
            self.ledger.begin(did)
            self.sub.settle_receivable(self.ledger, item, item.out(), rec["retry_date"],
                                       "retry:" + key, bank=CLEARING)
            self._log(decision_id=did, ref=key, route="collection_retry", standard="IFRS 15",
                      paragraph="IFRS 15.108 - the retried collection settles the receivable; "
                                "the collector holds the cash until its payout",
                      detail="%s %s recovered on %s" % (rec["customer"], rec["amount"],
                                                       rec["retry_date"]))
            rec["retried_by"] = did
            n += 1
        if unpaid:
            ask = ("%d Direct Debit collections failed and the retry did not recover "
                   "them. The revenue stands - the customers still owe it. Keep "
                   "pursuing, or write off (an expense, never negative revenue)?" % unpaid)
            t = self._todo("collections", "unpaid", ask)
            # the CURRENT position, not a running sum of every capture that saw it
            t.update(ask=ask, rows=unpaid, amount=str(money(owed)))
            self._save("todos", self.todos)
        return {"retried": n, "unpaid": unpaid}
