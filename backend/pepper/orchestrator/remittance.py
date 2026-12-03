"""REMITTANCE ADVICE — income a processor earns for the entity and pays NET, in arrears.

A card programme's interchange, an affiliate network's commission, a marketplace's sales
proceeds: the processor works out what the entity earned in a month, deducts its own fees
and pays the balance weeks later. The bank shows one line - VANTIV CARD SERVICES
SETTLEMENT STMT-202501-68448 352,826.58 - and nothing else. Read alone, that is either
suspense (645k of Pablo's income in one quarter) or revenue booked NET, in the wrong month,
with the fees hidden inside it.

The remittance advice is the document that explains it, read by its COLUMNS:

  income   every amount the entity EARNED: columns named gross_* or *_income
  fees     every amount the processor KEPT: numeric columns naming a fee or charge
  net      what was paid: net_settled / net_paid / net_amount
  earned   the period the income belongs to: earned_month / period / earned

and it must add up - income less fees equals the net, or nothing is posted and the owner
is asked. Then:

  at the end of the month EARNED   Dr Trade receivables (the processor) / Cr Revenue, gross
                                   (IFRS 15: earned as the transactions happen; the
                                   amount the processor owes is a receivable, 15.108)
                                   Dr Payment processing fees / Cr Trade receivables
                                   (a cost of the entity, never netted off revenue)
  when the cash arrives           Dr Bank / Cr Trade receivables - the bank line that
                                   quotes the advice and pays exactly its net

So a period end always shows the income earned but not yet paid. Idempotent by advice; one
in another currency is held and asked about, never translated by guess."""
import calendar
import json
import os
import re
import uuid
from decimal import Decimal, InvalidOperation

from ..ledger.posting import source_of
from .money import money

REMITTANCES_FILE = "remittances.json"
FEES_ACCOUNT = "Payment processing fees"
_REF = ("remittance", "remittance_id", "advice", "statement", "settlement_reference")
_NET = ("net_settled", "net_paid", "net_amount")
_EARNED = ("earned_month", "earned", "period", "earned_period")
_PAID = ("paid_date", "settlement_date", "paid")
TOLERANCE = Decimal("0.02")


def _cols(columns):
    return [str(c or "").strip().lower() for c in columns]


def _income_cols(cols):
    return [c for c in cols if c.startswith("gross_") or c.endswith("_income")]


def _fee_cols(cols):
    return [c for c in cols if ("fee" in c or "charge" in c) and not c.startswith("gross_")]


def is_remittance(columns):
    """Does a header read as a remittance advice (reference, earned, income, net)?"""
    c = _cols(columns)
    return (any(k in c for k in _REF) and any(k in c for k in _NET)
            and any(k in c for k in _EARNED) and bool(_income_cols(c))
            and not any(k.startswith("net_due_to") for k in c))   # a principal's statement


def _num(v):
    if isinstance(v, bool) or v in (None, ""):
        return None
    try:
        return Decimal(str(v))
    except InvalidOperation:
        return None


def remittance_fields(r):
    """Any remittance advice row -> the canonical keys this module reads."""
    low = dict((str(k or "").strip().lower(), v) for k, v in r.items())
    cols = list(low)

    def first(keys):
        return next((low[k] for k in keys if low.get(k) not in (None, "")), None)
    income = dict((c, str(_num(low[c]))) for c in _income_cols(cols) if _num(low[c]))
    fees = dict((c, str(_num(low[c]))) for c in _fee_cols(cols) if _num(low[c]))
    return {"ref": str(first(_REF) or ""), "processor": str(first(("processor", "payer",
                                                                    "network")) or ""),
            "earned": str(first(_EARNED) or "")[:10], "paid": str(first(_PAID) or "")[:10],
            "income": income, "fees": fees, "net": str(_num(first(_NET)) or "0"),
            "currency": str(first(("currency",)) or "").upper()}


def _period_end(earned):
    """'2025-01' or '2025-01-15' -> '2025-01-31'."""
    y, m = int(earned[:4]), int(earned[5:7])
    return "%04d-%02d-%02d" % (y, m, calendar.monthrange(y, m)[1])


class RemittanceMixin:

    def _remittances_path(self):
        return os.path.join(self._paths["books"], REMITTANCES_FILE)

    def _remittances(self):
        if getattr(self, "_remittance_book", None) is None:
            p = self._remittances_path()
            self._remittance_book = (json.load(open(p, encoding="utf-8"))
                                     if os.path.exists(p) else {})
        return self._remittance_book

    def _save_remittances(self):
        from ..serial import write_json
        write_json(self._remittances_path(), self._remittances(), indent=1, default=str)

    def capture_remittances(self, rows, as_of=""):
        """Advices for months earned on or before `as_of` -> gross income, fees and the
        net owed. -> {"advices": n, "income": str, "fees": str, "held": n}."""
        book, fc = self._remittances(), self._functional()
        out = {"advices": 0, "income": Decimal("0"), "fees": Decimal("0"), "held": 0}
        for r in rows:
            r = remittance_fields(r) if "income" not in r else r
            ref = r["ref"]
            if not ref or ref in book or len(r["earned"]) < 7:
                continue
            day = _period_end(r["earned"])
            if as_of and day > as_of:
                continue                              # not earned yet in these books
            income = money(sum((Decimal(v) for v in r["income"].values()), Decimal("0")))
            fees = money(sum((Decimal(v) for v in r["fees"].values()), Decimal("0")))
            net = money(Decimal(r["net"]))
            if r["currency"] and r["currency"] != fc:
                self._todo("remittance_fx", r["currency"],
                           "Remittance advices in %s are held: which account do they pay "
                           "into, and at what rate (IAS 21.21)?" % r["currency"], net, day)
                out["held"] += 1
                continue
            if abs(income - fees - net) > TOLERANCE:
                self._todo("remittance", ref,
                           "Remittance %s does not add up: income %s less fees %s is not "
                           "the %s paid. Which figure is wrong?" % (ref, income, fees, net),
                           net, day)
                out["held"] += 1
                continue
            who = re.sub(r"[^a-z0-9]+", " ", (r["processor"] or "processor").lower()).strip()
            did = uuid.uuid4().hex[:12]
            self.ledger.begin(did)
            item = self.sub.open_receivable(
                self.ledger, counterparty_id=who, account="Revenue", gross=income,
                ifrs_classification="IFRS_15", created_by_rule="IFRS 15.108 remittance",
                invoice_no=ref, invoice_date=day)
            if fees:
                # kept by the processor at source: a cost, and less to be paid
                self.ledger.post(day, "Fees deducted at source %s" % ref,
                                 (FEES_ACCOUNT, fees, "dr"), ("Trade receivables", fees, "cr"))
                item.outstanding_amount = str(item.out() - fees)
                item.settlement_history.append({"bank_id": "deducted:%s" % ref, "date": day,
                                                "amount": str(fees)})
                self.sub._save()
            self._log(decision_id=did, ref=ref, route="remittance_earned", standard="IFRS 15",
                      paragraph="IFRS 15.108 - income earned in %s, owed by %s; fees "
                                "deducted at source are a cost, never netted off revenue"
                                % (r["earned"][:7], who),
                      detail="%s: %s (%s) less fees %s (%s) = %s owed"
                             % (ref, income, ", ".join("%s %s" % kv for kv in
                                                       sorted(r["income"].items())),
                                fees, ", ".join(sorted(r["fees"])), net))
            book[ref] = {"item": item.item_id, "processor": who, "earned": r["earned"][:7],
                         "net": str(net), "settled_by": None}
            out["advices"] += 1
            out["income"] += income
            out["fees"] += fees
        if out["advices"] or out["held"]:
            self._save_remittances()
        out["income"], out["fees"] = str(money(out["income"])), str(money(out["fees"]))
        return out

    def _settle_remittances(self, allrows, summary, already):
        """The bank line that pays an advice: quotes its reference, pays exactly its net.
        -> the bank_ids consumed."""
        book = self._remittances()
        open_ = dict((k, v) for k, v in book.items() if not v.get("settled_by"))
        if not open_:
            return set()
        used = set()
        for t in sorted(allrows, key=lambda x: (x.date, x.bank_id)):
            if t.bank_id in already or t.bank_id in self.processed or t.direction != "inflow":
                continue
            text = (t.description + " " + (t.reference or "")).upper()
            ref = next((k for k in open_ if k.upper() in text and k not in used), None)
            if ref is None or t.magnitude != Decimal(open_[ref]["net"]):
                continue                              # the reference alone is not enough
            item = next((i for i in self.sub.items if i.item_id == open_[ref]["item"]), None)
            if item is None or item.out() <= 0:
                continue
            did = uuid.uuid4().hex[:12]
            self.ledger.begin(did, source_of(t))
            self.sub.settle_receivable(self.ledger, item, t.magnitude, t.date, t.bank_id,
                                       bank=self.bank_gl(t))
            self._log(decision_id=did, ref=t.bank_id, route="remittance_settled",
                      standard="IFRS 15", paragraph="IFRS 15.108 - the processor pays what "
                      "it owed; the income was recognised when earned",
                      detail="%s settles %s (%s)" % (t.description[:50], ref,
                                                     open_[ref]["earned"]))
            book[ref]["settled_by"] = t.bank_id
            used.add(ref)
            self.processed.add(t.bank_id)
            self.suspense.pop(t.bank_id, None)
            summary["REMITTANCE_SETTLED"] = summary.get("REMITTANCE_SETTLED", 0) + 1
        if used:
            self._save_remittances()
        return {book[r]["settled_by"] for r in used}
