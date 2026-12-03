"""WORKBOOK PROCESSOR DRIVER — charge-level truth from a corpus, not a live API.

WHY THIS EXISTS

A bank statement says:

    STRIPE PAYOUT                                    146,484.94

and that is the whole of what a bank feed can ever know. Recognised on arrival it is
146,484.94 of revenue in one day. But the payout bundled six charges across six customers,
and some of them bought a TWELVE MONTH plan — so most of that money is a contract
liability, not revenue, and the difference is the entire point of IFRS 15.

The processor knows. `plan_term` is the field a bank line cannot carry, and it is what
decides whether an obligation is satisfied over time (15.35(a)) or at a point in time
(15.38). Without it every payout recognises in full on receipt and a SaaS book overstates
month-one revenue by eleven twelfths.

WHAT THIS IS NOT

Not a second accounting path. It is a DRIVER, exactly like `stripe/sync.py` — it
normalises rows into the two streams `processors/base.py` consumes, and base.py does the
accounting through the five-step engine. The corpus and a live Stripe connection reach the
books by the same road; only the source of the rows differs.

THE TERM MAPPING, AND THE ONE JUDGEMENT IT REFUSES

    monthly    charge_date .. +1 month     over time
    annual     charge_date .. +12 months   over time  <- the one that matters
    variable   no period                   point in time

`variable` is a success fee whose outcome was not known when the campaign ran. IFRS
15.56-58 constrains variable consideration until it is highly probable a significant
reversal will not occur — and that is a judgement about the contract, not a fact in this
sheet. The driver therefore supplies no period and lets the engine treat the charge as
satisfied, because the money HAS been charged and settled; whether some of it should be
constrained is a question for the contract engine, not for a row reader.
"""
import os
import re
from datetime import date
from decimal import Decimal

from .base import clearing_for

ZERO = Decimal("0.00")


def _d(v):
    try:
        return Decimal(str(v or 0))
    except Exception:
        return ZERO


def _iso(v):
    if v is None:
        return ""
    if hasattr(v, "isoformat"):
        return v.isoformat()[:10]
    return str(v)[:10]


def _add_months(iso, months):
    """Same day, N months on; clamped to the month's length so 31 Jan + 1 does not
    overflow into March."""
    if not iso:
        return ""
    try:
        y, m, d = int(iso[:4]), int(iso[5:7]), int(iso[8:10])
    except (ValueError, IndexError):
        return ""
    m += months
    y += (m - 1) // 12
    m = (m - 1) % 12 + 1
    for day in range(d, 27, -1):
        try:
            return date(y, m, day).isoformat()
        except ValueError:
            continue
    return date(y, m, 28).isoformat()


TERM_MONTHS = {"monthly": 1, "annual": 12, "quarterly": 3, "yearly": 12}

#: CASH BEFORE PERFORMANCE. A prepaid top-up buys credit; it satisfies nothing on the day it
#: is paid, and revenue arrives later as the credit is CONSUMED — the consumption events
#: come through as their own charges. IFRS 15.106: consideration received before the
#: obligation is satisfied is a contract liability.
#:
#: These fell through `TERM_MONTHS.get()` to `months = None`, which this driver reads as "no
#: period, therefore satisfied on the charge date". 26,971 top-ups worth 7,656,412 across the
#: corpus booked as revenue the moment the cash arrived, and Close Router's own answer key
#: says the opposite in as many words: "Top-ups are a contract liability, not revenue.
#: Revenue is recognised as credit is consumed. Cash received in the period is substantially
#: larger than revenue earned."
PREPAID_TERMS = ("prepaid", "credit", "credits", "topup", "top-up", "wallet")

#: Satisfied when charged, and correctly so: a one-off sale, a usage charge that IS the
#: consumption, a success fee whose outcome is already known. Listed rather than left to the
#: default, so a term nobody has thought about does not quietly join them.
REFUND_TERMS = ("refund", "refunds", "chargeback", "reversal")

POINT_IN_TIME_TERMS = ("one-off", "one_off", "oneoff", "usage", "variable", "recharge",
                       "per-seat", "overage")


class WorkbookDriver(object):
    """One company's processor charges and payouts, as the generic engine wants them."""

    clearing_account = "Processor clearing"
    calls = 0

    def __init__(self, charges, payouts, name="workbook"):
        self.name = name
        #: plan terms this driver has no rule for, counted rather than defaulted
        self.unmapped_terms = {}
        self._charges = list(charges or [])
        self._payouts = list(payouts or [])

    # ---- the two streams base.sync consumes ----------------------------
    def sales(self):
        for c in self._charges:
            charged = _iso(c.get("charge_date"))
            # Pro Test 3's Stripe statement names the same fields differently:
            # line_id / product / product_term for charge_id / plan / plan_term.
            term = str(c.get("plan_term") or c.get("product_term") or "").strip().lower()
            months = TERM_MONTHS.get(term)
            start = charged if months else None
            end = _add_months(charged, months) if months else None
            # A TERM NOBODY MAPPED IS NOT SILENTLY "SATISFIED TODAY". That default is what
            # booked every prepaid top-up as revenue on the day the cash arrived. Prepaid
            # terms defer entirely; the rest are named in POINT_IN_TIME_TERMS; anything
            # else is reported so it is fixed rather than guessed.
            satisfaction = None
            # A REFUND IS NOT A SALE WITH A MINUS SIGN (IFRS 15.55) - see refunds.py
            if term in REFUND_TERMS or _d(c.get("gross")) < 0:
                satisfaction = "refund"
            elif term in PREPAID_TERMS:
                satisfaction = "on_consumption"
            elif term and not months and term not in POINT_IN_TIME_TERMS:
                self.unmapped_terms[term] = self.unmapped_terms.get(term, 0) + 1
            yield {
                "satisfaction": satisfaction,
                # ONE SHEET, FOUR PROCESSORS. Unlike a live connection, this driver reads
                # Revolut, PayPal, Wise and Stripe charges out of the same tab, so the
                # clearing account belongs to the ROW, not to the driver. Getting this
                # from `self.clearing_account` sent PayPal charges to Processor clearing
                # while PayPal payouts settled PayPal clearing, and the two halves of the
                # same money never met.
                "clearing_account": clearing_for(c.get("processor")),
                "id": "%s:%s" % (self.name, c.get("charge_id") or c.get("line_id")),
                # the CUSTOMER, which is the thing a bank line loses. Revenue is
                # recognised per contract, and there is no contract without a counterparty.
                # an AGGREGATE statement line (Pro Test 3) has no customer: the product
                # is the portfolio the line belongs to (IFRS 15.4 practical expedient)
                "customer": str(c.get("customer") or c.get("product") or "?")[:60],
                # the PRODUCT LINE - what IFRS 15.B34 asks control of (agency.py)
                "product": str(c.get("product") or c.get("plan") or ""),
                "gross": _d(c.get("gross")),
                "fee": _d(c.get("processor_fee")),
                "currency": str(c.get("currency") or "GBP").upper(),
                "date": charged,
                "period_start": start,
                "period_end": end,
                "_raw_rows": [{
                    "id": str(c.get("charge_id") or c.get("line_id")),
                    "object_type": "charge",
                    "processor": str(c.get("processor") or ""),
                    "customer": str(c.get("customer") or ""),
                    "plan": str(c.get("plan") or c.get("product") or ""),
                    "plan_term": term,
                    "payout_id": str(c.get("payout_id") or ""),
                    "gross": str(_d(c.get("gross"))),
                    "fee": str(_d(c.get("processor_fee"))),
                    "net": str(_d(c.get("net"))),
                    "created": charged,
                    "settled": _iso(c.get("settlement_date")),
                }],
            }

    def payouts(self):
        for p in self._payouts:
            yield {
                "id": str(p.get("payout_id")),
                "amount": _d(p.get("net_settled")),
                "arrival_date": _iso(p.get("settlement_date")),
                "status": "paid",
                # `bank_txn_uid` IS DELIBERATELY NOT HERE.
                #
                # The corpus knows which bank row each payout landed on. A live Stripe
                # connection never will, so a matcher built on it would pass every test and
                # fail on the first real customer. It stays in the labels workbook, the rig
                # reads it there to SCORE what the matcher produced, and the engine is never
                # handed the answer to the question it is being asked.
                # THE PROCESSOR'S OWN IDENTIFIER FOR THE SETTLEMENT. Banks frequently write
                # it into the narrative ("PAYPAL PPWDL 6958988273"), which makes it the
                # strongest evidence a payout match can have — and unlike `bank_txn_uid` it
                # is a real field a live API returns, so the matcher may use it.
                "bank_reference": str(p.get("bank_reference") or ""),
            }


#: path -> {sheet name: [row dict]}. ONE READ PER PROCESS.
#:
#: `load()` is called once per company and opened the workbook every time. On the Pro Test 2
#: corpus that is 88,687 rows streamed from disk five times over — fourteen minutes of a run
#: spent re-reading a file that had not changed, with nothing written and no output, which
#: looks exactly like a hang and was diagnosed as one twice.
_CACHE = {}


def _read_workbook(path):
    key = (path, os.path.getmtime(path))
    if key in _CACHE:
        return _CACHE[key]
    import openpyxl
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    out = {}
    for name in wb.sheetnames:
        it = wb[name].iter_rows(values_only=True)
        try:
            head = [str(h) for h in next(it)]
        except StopIteration:
            out[name] = []
            continue
        out[name] = [dict(zip(head, r)) for r in it if r and r[0]]
    wb.close()
    # BOUNDED, NOT CLEARED. A corpus is a FEED workbook and a LABELS workbook, and the run
    # alternates between them every entity — clearing on each miss made the two evict one
    # another and turned the cache into a slower version of no cache at all.
    while len(_CACHE) >= 2:
        _CACHE.pop(next(iter(_CACHE)))
    _CACHE[key] = out
    return out


def load(path, company_sheet):
    """-> WorkbookDriver for one company, or None when the sheets are absent.

    `company_sheet` is the workbook's name for the company, e.g. "Mee Dee Co"; the
    processor sheets are "<company> PROCESSOR" and "<company> PAYOUTS"."""
    if not os.path.exists(path):
        return None
    sheets = _read_workbook(path)

    def rows(sheet):
        return sheets.get(sheet, [])

    # Excel truncates a sheet name at 31 characters, so "Smart Wear Technologies
    # PROCESSOR" arrives as "Smart Wear Technologies PROCESS". Matching on the prefix
    # rather than the exact name is what stops one company silently having no charges.
    def find(suffix):
        want = ("%s %s" % (company_sheet, suffix))[:31]
        if want in sheets:
            return want                  # exact first: "X PAYOUTS", never "X DEV PAYOUTS"
        for s in sheets:
            if s == want or s.startswith(company_sheet) and suffix[:6] in s.upper():
                return s
        return ""

    # "<company> PROCESSOR" (Pro Test 2) or "<company> STRIPE STATEMENT" (Pro Test 3)
    charges = rows(find("PROCESSOR")) or rows(find("STATEMENT"))
    pays = rows(find("PAYOUTS"))
    if not charges and not pays:
        return None
    return WorkbookDriver(charges, pays, name="workbook")


# ── PAYOUT-SOURCE STATEMENTS (Pro Test 5) ─────────────────────────────────────
#
# A separate workbook, one sheet per company, source and settlement currency -
# "Helsinki Stripe GBP", "Pangur Apple App Store USD" - in the shape of a bank
# statement: date, type, description, reference, currency, money in, money out,
# balance. A batch is several lines sharing a reference:
#
#     Charges / Sales      what customers paid, one line per PLAN with its billing period
#     Processing fee /     what the processor kept for the whole batch
#       Commission
#     Refund               money the processor handed back, out of its own balance
#     Currency conversion  euros turned into sterling (or dollars) before paying out -
#                          an out line in one currency, an in line in the other
#     Payout to bank       the only line the bank ever sees
#
# Ad earnings (with their true-up) and affiliate commission are earned as reported.
# Read into the rows WorkbookDriver already understands, so the accounting is the
# same road as every other processor; this only adds the batch fee spread across
# its lines, refunds paid from the processor's balance, and conversions.

STATEMENT_SALES = ("Charges", "Sales", "Earnings", "Adjustment", "Commission confirmed")
STATEMENT_FEES = ("Processing fee", "Commission")
#: income the source REPORTS as earned - ad impressions, a confirmed affiliate sale
EARNED_AS_REPORTED = {"Earnings": "Ad earnings", "Adjustment": "Ad earnings",
                      "Commission confirmed": "Affiliate commission"}
_RATE = re.compile(r"\bat (\d+(?:\.\d+)?)")
_PCT = re.compile(r"(\d+(?:\.\d+)?) per cent")


class StatementDriver(WorkbookDriver):
    """WorkbookDriver plus what a payout-source statement adds: refunds the processor
    paid from its own balance, and conversions between the currencies it holds."""

    def __init__(self, charges, payouts, conversions=(), name="workbook"):
        super(StatementDriver, self).__init__(charges, payouts, name=name)
        self._conversions = list(conversions or [])
        #: fee lines with no sale in their batch, counted rather than dropped quietly
        self.unattached_fees = 0

    def sales(self):
        for row, sale in zip(self._charges, super(StatementDriver, self).sales()):
            if row.get("refund_by_processor"):
                sale["settled_by_processor"] = sale.get("clearing_account") or \
                    clearing_for(row.get("processor"))
            yield sale

    def payouts(self):
        for p, po in zip(self._payouts, super(StatementDriver, self).payouts()):
            po["currency"] = str(p.get("currency") or "").upper()
            yield po

    def conversions(self):
        for c in self._conversions:
            yield dict(c)

    def window(self, start, end):
        """The same driver for one period, dates inclusive."""
        def inside(d):
            d = _iso(d)
            return bool(d) and start <= d <= end
        return StatementDriver([c for c in self._charges if inside(c.get("charge_date"))],
                               [p for p in self._payouts if inside(p.get("settlement_date"))],
                               [v for v in self._conversions if inside(v.get("date"))],
                               name=self.name)


def _num(v):
    return _d(v).quantize(Decimal("0.01"))


def load_statements(path, company_sheet):
    """-> StatementDriver for one company from a payout-source statements workbook, or
    None when the company has no sheet there. Sheets are "<company> <source> <CCY>"."""
    if not path or not os.path.exists(path):
        return None
    sheets = _read_workbook(path)
    mine = [s for s in sheets if s.startswith(company_sheet + " ")
            and len(s.split()[-1]) == 3 and s.split()[-1].isalpha()]
    if not mine:
        return None
    charges, payouts, outs, ins = [], [], {}, {}
    unattached = 0
    for sheet in sorted(mine):
        source = sheet[len(company_sheet) + 1:].rsplit(" ", 1)[0]
        ccy = sheet.split()[-1].upper()
        fee_by_ref, sales_by_ref = {}, {}
        for i, ln in enumerate(sheets[sheet]):
            kind, ref = str(ln.get("type") or ""), str(ln.get("reference") or "")
            day = _iso(ln.get("date"))
            m_in, m_out = _num(ln.get("money_in")), _num(ln.get("money_out"))
            if kind in STATEMENT_SALES and (m_in or m_out):
                term = str(ln.get("billing_period") or "").strip().lower() or \
                    ("usage" if kind in EARNED_AS_REPORTED else "")
                row = {"line_id": "%s:%s:%d" % (sheet, ref, i), "processor": source,
                       "charge_date": day, "settlement_date": day,
                       "product": str(ln.get("product") or EARNED_AS_REPORTED.get(kind) or kind),
                       "product_term": term, "gross": m_in - m_out, "processor_fee": ZERO,
                       "currency": ccy, "payout_id": ref}
                if m_out and not m_in:
                    # a true-up that took income back: handed back from what the source holds
                    row["refund_by_processor"] = True
                charges.append(row)
                if m_in:
                    sales_by_ref.setdefault(ref, []).append(row)
            elif kind in STATEMENT_FEES and m_out:
                fee_by_ref[ref] = fee_by_ref.get(ref, ZERO) + m_out
            elif kind == "Refund" and m_out:
                charges.append({"line_id": "%s:%s:%d" % (sheet, ref, i), "processor": source,
                                "charge_date": day, "settlement_date": day,
                                "product": "Refunds", "product_term": "refund",
                                "gross": -m_out, "processor_fee": ZERO, "currency": ccy,
                                "payout_id": ref, "refund_by_processor": True})
            elif kind == "Currency conversion":
                key = (source, ref, day)
                if m_out:
                    desc = str(ln.get("description") or "")
                    r, p = _RATE.search(desc), _PCT.search(desc)
                    outs[key] = {"ccy": ccy, "units": m_out,
                                 "rate": r.group(1) if r else None,
                                 "fee_pct": p.group(1) if p else None}
                elif m_in:
                    ins[key] = {"ccy": ccy, "amount": m_in}
            elif kind == "Payout to bank" and m_out:
                # `bank_txn_uid` is the answer key's and is never read here (see payouts())
                payouts.append({"payout_id": "%s:%s" % (ref, ccy), "net_settled": m_out,
                                "settlement_date": day, "currency": ccy,
                                "bank_reference": str(ln.get("bank_reference") or "")})
        # THE BATCH FEE, spread across the batch's sale lines by their share of the money,
        # the last line taking the rounding so the batch adds up to the penny
        for ref, fee in fee_by_ref.items():
            rows = sales_by_ref.get(ref) or []
            if not rows:
                unattached += 1
                continue
            total = sum((r["gross"] for r in rows), ZERO)
            left = fee
            for r in rows[:-1]:
                part = (fee * r["gross"] / total).quantize(Decimal("0.01")) if total else ZERO
                r["processor_fee"] = part
                left -= part
            rows[-1]["processor_fee"] = left
    conversions = []
    for key, o in sorted(outs.items()):
        i = ins.get(key)
        if not i:
            continue
        source, ref, day = key
        conversions.append({"id": "%s:%s:%s" % (source, ref, day), "date": day,
                            "processor": source, "from_ccy": o["ccy"], "units": o["units"],
                            "to_ccy": i["ccy"], "amount": i["amount"], "rate": o["rate"],
                            "fee_pct": o["fee_pct"]})
    drv = StatementDriver(charges, payouts, conversions, name="workbook")
    drv.unattached_fees = unattached
    return drv
