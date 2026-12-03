"""EMPLOYEE BENEFITS — IFRS for SMEs Section 28, short-term and other long-term only.

THE PRINCIPLE (28.3). The cost of every employee benefit is recognised in the period the
SERVICE is rendered - as an expense, and as a liability for whatever is not yet paid.
Not when the bank happens to post the payment.

SHORT-TERM BENEFITS (28.4-28.8)
  28.4(a) wages, salaries and social security contributions. The module's own Example 4:
          the expense is the GROSS - what is paid to employees PLUS what is withheld from
          them and paid to the tax authority on their behalf - and the remittance later
          SETTLES the liability; it is not a second cost. A payroll tax levied on the
          employer is recognised as an expense of the same month.
  28.5    measured at the UNDISCOUNTED amount expected to be paid for the service.
  28.6-7  accumulating compensated absences: the expected cost of the unused entitlement
          at the reporting date (a current liability); non-accumulating ones as they occur.
  28.8    profit-sharing and bonuses: only with a present obligation and a reliable
          estimate.

OTHER LONG-TERM BENEFITS (28.29-28.30). Long-service leave, sabbaticals, long-term
disability, bonuses and deferred pay due twelve months or more after the service: a
liability at the present value of the obligation less the fair value of any plan assets,
and the net change in it is the cost of the period, in profit or loss.

WHAT WENT WRONG WITHOUT THIS
  * a PAYE/NIC payment debited "Tax payable" as if PAYE had been accrued - nothing ever
    accrued it, so staff costs were short by every remittance (Studierendenwerk, GBP 281k
    in one quarter) and Tax payable sat in debit;
  * IRS 941 deposits and 401(k) remittances were unidentified and parked;
  * a March payroll transacted on 31 March and POSTED by the bank on 1-2 April fell into
    April - March carried no wages for those people (International Brokers, $1.86m).

THE MECHANICS
  Every payroll payment - net pay to a named employee, a consolidated batch, a plain
  salary row, a payroll-tax remittance, a pension remittance - is booked through ONE
  routine, `_book_employee_cost`, against a STREAM (one per employee, per batch, per
  remittance kind). At each month-end close a recurring stream with no payment covering
  that month is ACCRUED at its last amount (28.5: the amount expected to be paid; the
  bank's own last figure is the evidence). The payment that follows within the bank's
  posting lag SETTLES that accrual, and any difference is the true-up. Nothing is
  estimated from a rate table, and an accrual is always settled by a real payment.

  Declared benefits (bonuses, accumulating absences, long-term obligations) are measured
  from what the company states - `declare_employee_benefit` - never computed here.

  Out of scope by the founder's instruction (2026-10-01): post-employment defined benefit
  plans and termination benefits. Defined-contribution remittances are payroll costs
  of the month like any other contribution."""
import json
import os
import re
import uuid
from datetime import date, timedelta
from decimal import Decimal

from .money import money

STAFF = "Staff costs"
ACCRUED = "Accrued employee benefits"
LONG_TERM = "Long-term employee benefit obligations"
#: a payment posted this many days into a month may still be LAST month's payroll
SETTLE_LAG_DAYS = 7

# A REMITTANCE OF PAYROLL DEDUCTIONS OR CONTRIBUTIONS, in any of the words banks use for
# them across jurisdictions. Never VAT, corporation tax, duty or a penalty - those are not
# consideration for an employee's service (Section 28 Example 4 makes the same cut).
_REMIT = re.compile(
    r"\b(PAYE|NIC|EFTPS|941|FICA|PAYROLL\s+TAX(?:ES)?|WITHHOLDING|401\s?\(?K\)?|"
    r"403\s?\(?B\)?|PENSIONS?|SUPERANNUATION|PROVIDENT\s+FUND|KIWISAVER|NEST)\b", re.I)
_NOT_PAYROLL = re.compile(
    r"\b(VAT|CORPORATION|SALES\s+TAX|DUTY|CUSTOMS|PENALT\w*|SURCHARGE)\b", re.I)


def _month(day):
    return str(day or "")[:7]


def _prev_month(ym):
    y, m = int(ym[:4]), int(ym[5:7])
    return "%04d-%02d" % (y - (m == 1), 12 if m == 1 else m - 1)


def _month_end(ym):
    y, m = int(ym[:4]), int(ym[5:7])
    return str(date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1))


def remittance_kind(text):
    """'payroll_tax' | 'pension' | None for a bank narrative."""
    t = text or ""
    if not _REMIT.search(t) or _NOT_PAYROLL.search(t):
        return None
    return ("pension" if re.search(r"401|403|PENSION|SUPERANNUATION|PROVIDENT|KIWISAVER|"
                                   r"NEST", t, re.I) else "payroll_tax")


class EmployeeBenefitsMixin:

    # ---------- the book ---------------------------------------------------------------
    def _eb_path(self):
        return os.path.join(self._paths["books"], "employee_benefits.json")

    def _eb(self):
        if getattr(self, "_eb_book", None) is None:
            p = self._eb_path()
            self._eb_book = (json.load(open(p, encoding="utf-8")) if os.path.exists(p)
                             else {"streams": {}, "accruals": {}, "declared": {}})
        return self._eb_book

    def _eb_save(self):
        from ..serial import write_json
        write_json(self._eb_path(), self._eb(), indent=1, default=str)

    # ---------- every payroll payment goes through here -----------------------------------
    def _book_employee_cost(self, t, did, stream, kind, label, paragraph, log=True):
        """Post one payroll payment (the ledger context is already open on `did`).

        A payment in the first days of a month that a LAST-month accrual is waiting for
        settles it; otherwise the payment is the cost of its own month. `log=False` when
        the caller writes the decision itself - ONE decision per posting, or the books-
        complete invariant (journal <-> decisions 1:1) fails. -> {"covers", "why"}"""
        book = self._eb()
        amt = t.magnitude
        st = book["streams"].setdefault(stream, {"kind": kind, "covered": [],
                                                 "last_amount": None})
        month = _month(t.date)
        prev = _prev_month(month)
        acc = book["accruals"].get("%s|%s" % (stream, prev))
        legs, covers, why = [], month, ""
        if acc and not acc.get("settled_by") and int(t.date[8:10]) <= SETTLE_LAG_DAYS:
            accrued = money(Decimal(acc["amount"]))
            legs.append((ACCRUED, accrued, "dr"))
            diff = money(amt - accrued)
            if diff > 0:
                legs.append((STAFF, diff, "dr"))
            elif diff < 0:
                legs.append((STAFF, -diff, "cr"))
            acc["settled_by"] = t.bank_id
            covers = prev
            why = "settles the %s accrual of %s (true-up %s)" % (prev, accrued, diff)
        else:
            legs.append((STAFF, amt, "dr"))
        # THE LABEL, NEVER THE NARRATIVE: a net-pay row's narrative is a person's name, and
        # a name never reaches the books (the payroll rail's own rule)
        self.ledger.post(t.date, label, *legs, (self.bank_gl(t), amt, "cr"))
        if covers not in st["covered"]:
            st["covered"].append(covers)
        st["last_amount"] = str(amt)
        st["last_date"] = t.date
        self._eb_save()
        if log:
            self._log(decision_id=did, ref=t.bank_id, route="employee_benefit",
                      standard="IFRS for SMEs 28", paragraph=paragraph,
                      detail="%s %s %s for %s%s" % (label, kind, amt, covers,
                                                    ("; " + why) if why else ""))
        return {"covers": covers, "why": why}

    # ---------- payroll-tax and pension remittances ------------------------------------
    def _settle_payroll_remittances(self, allrows, summary, already):
        """Remittances of payroll deductions and contributions - part of the month's
        employee-benefit cost (28.4(a), Example 4), never a tax settlement of something
        that was never accrued, and never a mystery payment."""
        from ..ledger.posting import source_of
        used = set()
        for t in sorted(allrows, key=lambda x: (x.date, x.bank_id)):
            if t.bank_id in already or t.bank_id in self.processed or t.direction != "outflow":
                continue
            kind = remittance_kind(t.description)
            if kind is None:
                continue
            did = uuid.uuid4().hex[:12]
            self.ledger.begin(did, source_of(t))
            stream = "%s:%s" % (kind, self._cp(t.description))
            self._book_employee_cost(
                t, did, stream, kind,
                "PAYROLL TAX" if kind == "payroll_tax" else "PENSION",
                "IFRS for SMEs 28.3/28.4(a) - %s remitted for employees' service is part "
                "of the cost of their short-term benefits (Example 4)"
                % ("payroll tax and social security withheld or levied"
                   if kind == "payroll_tax" else "contributions"))
            used.add(t.bank_id)
            self.processed.add(t.bank_id)
            self.suspense.pop(t.bank_id, None)
            summary["PAYROLL_REMITTANCE"] = summary.get("PAYROLL_REMITTANCE", 0) + 1
        return used

    # ---------- the month-end accrual (28.3) -------------------------------------------
    def accrue_employee_benefits(self, month_end):
        """Accrue every recurring payroll stream that has no payment covering this month.
        -> number of accruals posted. Idempotent per (stream, month)."""
        book, ym, n = self._eb(), _month(month_end), 0
        prev = _prev_month(ym)
        for stream, st in sorted(book["streams"].items()):
            key = "%s|%s" % (stream, ym)
            if key in book["accruals"] or ym in st["covered"] or prev not in st["covered"]:
                continue                       # paid, already accrued, or not recurring
            if not st.get("last_amount"):
                continue
            amt = money(Decimal(st["last_amount"]))
            did = uuid.uuid4().hex[:12]
            self.ledger.begin(did)
            self.ledger.post(month_end, "Accrued %s %s" % (st["kind"], ym),
                             (STAFF, amt, "dr"), (ACCRUED, amt, "cr"))
            book["accruals"][key] = {"amount": str(amt), "date": month_end,
                                     "settled_by": None}
            self._log(decision_id=did, ref=month_end, route="employee_benefit_accrual",
                      standard="IFRS for SMEs 28",
                      paragraph="IFRS for SMEs 28.3/28.5 - service rendered in %s, not yet "
                                "paid: accrued at the undiscounted amount expected (the "
                                "stream's last payment)" % ym,
                      detail="%s %s accrued %s" % (st["kind"], stream[:40], amt))
            n += 1
        if n:
            self._eb_save()
        return n

    # ---------- declared benefits (28.6, 28.8, 28.30) ----------------------------------
    def declare_employee_benefit(self, name, as_of, kind, obligation, plan_assets=0,
                                 basis=""):
        """Measure a benefit the company states. kind:
             "bonus"        28.8 - present obligation + reliable estimate (undiscounted)
             "absence"      28.6 - accumulating absences: expected cost of the unused
                            entitlement at the reporting date (undiscounted, current)
             "long_term"    28.30 - present value of the obligation less plan assets
           The liability moves to the declared measure; the change is the period's cost
           (28.30) - an increase debits Staff costs, a release credits it."""
        if kind not in ("bonus", "absence", "long_term"):
            raise ValueError("kind must be bonus, absence or long_term")
        book = self._eb()["declared"]
        account = LONG_TERM if kind == "long_term" else ACCRUED
        new = money(Decimal(str(obligation)) - Decimal(str(plan_assets or 0)))
        rec = book.get(name) or {"carried": "0.00", "kind": kind, "account": account}
        delta = money(new - Decimal(rec["carried"]))
        did = uuid.uuid4().hex[:12]
        self.ledger.begin(did)
        if delta:
            side = ("dr", "cr") if delta > 0 else ("cr", "dr")
            self.ledger.post(str(as_of)[:10], "Employee benefit %s (%s)" % (name, kind),
                             (STAFF, abs(delta), side[0]), (account, abs(delta), side[1]))
        rec.update({"carried": str(new), "as_of": str(as_of)[:10], "basis": basis})
        book[name] = rec
        self._eb_save()
        para = {"bonus": "IFRS for SMEs 28.8 - profit-sharing and bonus: present obligation, "
                         "reliable estimate, undiscounted (28.5)",
                "absence": "IFRS for SMEs 28.6 - accumulating compensated absences: "
                           "expected cost of the unused entitlement, a current liability",
                "long_term": "IFRS for SMEs 28.30 - other long-term benefits: present value "
                             "of the obligation less plan assets; the change is the cost"}[kind]
        self._log(decision_id=did, ref=str(as_of)[:10], route="employee_benefit_declared",
                  standard="IFRS for SMEs 28", paragraph=para,
                  detail="%s: measured %s (obligation %s, plan assets %s), change %s; %s"
                         % (name, new, obligation, plan_assets or 0, delta, basis))
        return {"carried": str(new), "change": str(delta)}
