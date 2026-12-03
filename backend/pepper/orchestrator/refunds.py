"""PROCESSOR REFUNDS — IFRS 15.55, not negative sales and not clearing.

A refund line on a processor statement is consideration the entity must give back: a
REFUND LIABILITY (15.55), recognised against revenue (Sales returns, a contra-revenue
account). It is not a sale with a minus sign.

Treated as one, it was derived into a negative contract and credited the processor
clearing account. The payouts - which do not carry refunds; the refund leaves the bank on
its own line, "STRIPE PAYMENTS INC REFUND ADJUSTMENT" - then found clearing short, and the
surplus was booked as deferred revenue that no schedule ever releases: $2.79m at Dune in
one quarter. The bank debit itself, meanwhile, had nothing to settle and was asked about
as a possible capital purchase.

So a refund opens a liability here, and the bank debit that pays it is settled against
it - once, on amount and date, the same evidence standard as a transfer pair."""
import json
import os
import uuid
from decimal import Decimal

from ..fer import transfers as tfr
from ..ledger.posting import source_of
from .money import money

REFUND_LIABILITY = "Refund liability"
SALES_RETURNS = "Sales returns"
#: the bank settles a refund within this many days of the statement line
SETTLE_WINDOW_DAYS = 7


class ProcessorRefundMixin:

    def _refunds_path(self):
        return os.path.join(self._paths["books"], "processor_refunds.json")

    def _refunds(self):
        if getattr(self, "_refund_book", None) is None:
            p = self._refunds_path()
            self._refund_book = (json.load(open(p, encoding="utf-8"))
                                 if os.path.exists(p) else {})
        return self._refund_book

    def _save_refunds(self):
        from ..serial import write_json
        write_json(self._refunds_path(), self._refunds(), indent=1, default=str)

    def capture_refunds(self, refunds, processor=""):
        """[{id, gross (negative), date, processor}] -> Dr Sales returns / Cr Refund
        liability. Idempotent by id. -> {"refunds": n, "value": str}."""
        book, n, total = self._refunds(), 0, Decimal("0")
        for r in refunds:
            rid = str(r.get("id") or "")
            amt = money(abs(Decimal(str(r.get("gross") or 0))))
            if not rid or not amt or rid in book:
                continue
            day = str(r.get("date") or "")[:10]
            self.period_gate.require_source_date(day, "refund %s" % rid)
            did = uuid.uuid4().hex[:12]
            self.ledger.begin(did)
            # PAID OUT OF THE PROCESSOR'S OWN BALANCE. A statement line "Refunds returned
            # to customers" is money the processor already handed back: no bank payment
            # will ever settle it, so it comes out of clearing now instead of waiting as a
            # liability forever - and out of the processor's foreign units with it.
            clr = r.get("settled_by_processor")
            if clr:
                self.ledger.post(day, "Refund paid by %s %s" % (processor or "processor", rid),
                                 (SALES_RETURNS, amt, "dr"), (clr, amt, "cr"))
                fxr = r.get("fx") or {}
                if fxr.get("currency"):
                    self.shadow_move(clr, fxr["currency"], "refund:%s" % rid,
                                     -abs(Decimal(str(fxr.get("gross") or 0))), -amt)
                self._log(decision_id=did, ref=rid, route="refund_granted", standard="IFRS 15",
                          paragraph="IFRS 15.55 - consideration returned to the customer by "
                                    "the processor, out of the balance it holds",
                          detail="%s refund %s %s, paid from %s" % (processor or "processor",
                                                                   rid, amt, clr))
                book[rid] = {"amount": str(amt), "date": day, "processor": processor,
                             "settled_by": "processor"}
                n += 1
                total += amt
                continue
            self.ledger.post(day, "Refund granted %s %s" % (processor, rid),
                             (SALES_RETURNS, amt, "dr"), (REFUND_LIABILITY, amt, "cr"))
            self._log(decision_id=did, ref=rid, route="refund_granted", standard="IFRS 15",
                      paragraph="IFRS 15.55 refund liability - consideration to be returned",
                      detail="%s refund %s %s" % (processor or "processor", rid, amt))
            book[rid] = {"amount": str(amt), "date": day, "processor": processor,
                         "settled_by": None}
            n += 1
            total += amt
        if n:
            self._save_refunds()
        return {"refunds": n, "value": str(money(total))}

    def _settle_processor_refunds(self, allrows, summary, already):
        """Bank debits that PAY an open refund liability. -> the bank_ids consumed."""
        book = self._refunds()
        open_ = {k: v for k, v in book.items() if not v.get("settled_by")}
        if not open_:
            return set()
        used = set()
        for t in sorted(allrows, key=lambda x: (x.date, x.bank_id)):
            if t.bank_id in already or t.bank_id in self.processed or \
                    t.direction != "outflow" or "REFUND" not in t.description.upper():
                continue
            best = None
            for rid, rec in open_.items():
                if rid in used or Decimal(rec["amount"]) != t.magnitude:
                    continue
                proc = str(rec.get("processor") or "").upper()
                if proc and proc.split()[0] not in t.description.upper():
                    continue
                gap = tfr._days(rec["date"], t.date)
                if gap <= SETTLE_WINDOW_DAYS and (best is None or gap < best[0]):
                    best = (gap, rid)
            if best is None:
                continue
            rid = best[1]
            used.add(rid)
            did = uuid.uuid4().hex[:12]
            self.ledger.begin(did, source_of(t))
            self.ledger.post(t.date, "Refund paid " + t.description[:40],
                             (REFUND_LIABILITY, t.magnitude, "dr"),
                             (self.bank_gl(t), t.magnitude, "cr"))
            self._log(decision_id=did, ref=t.bank_id, route="refund_settled",
                      standard="IFRS 15", paragraph="IFRS 15.55 refund liability settled",
                      detail="%s settles refund %s" % (t.description[:50], rid))
            book[rid]["settled_by"] = t.bank_id
            self.processed.add(t.bank_id)
            summary["REFUND_SETTLED"] = summary.get("REFUND_SETTLED", 0) + 1
        if used:
            self._save_refunds()
        return {book[r]["settled_by"] for r in used}
