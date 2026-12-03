"""Prepayment Identification Module — accruals for multi-period payments.

A £120 annual plan is NOT £120 of expense this month: it is £10 expense + £110
PREPAYMENT (an asset — the service is still owed to you). This module decides,
per payment, whether a multi-period term applies and over how many months the
cost is spread.

Detection — the Global Vendor System, and it decays to zero API like the vendor
library:

    resolve vendor -> its PRICING CATALOGUE -> match the bank amount to a plan
      price matches a stored plan  -> read term_months, NO API call (zero recall)
      price NOT registered         -> ONE API call pulls the vendor's plans,
                                       store them, then re-match

`term_months` is "how many months of service THIS payment buys" (the billing
frequency), NOT the contract length: a £49.94 monthly charge on a 12-month
contract is term 1 (expense it now); only a £599 upfront payment is term 12.

Posting (accrual, whole-month straight-line, full month in the month of payment):

    at payment:            Dr Prepayments (full)          / Cr Bank
    each month x term:     Dr <function expense> (1/term) / Cr Prepayments

Cash basis, single-period, or no plan match -> Dr <function expense> / Cr Bank.

NOTE: exact-amount catalogue matching is FX-fragile (a USD list price won't equal
the GBP the bank shows). Same-currency is preferred here; IAS 21 + a term-from-
reference fallback will harden it later.
"""
import json
import os
import re
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

ZERO = Decimal("0.00")
PENNY = Decimal("0.01")


def money(x):
    return Decimal(str(x)).quantize(PENNY, rounding=ROUND_HALF_UP)


class PricingCatalogue:
    """Per-vendor plan catalogue — the Global Vendor System for pricing. A seed
    JSON (deterministic, cross-tenant) is overlaid with a learned JSONL that grows
    on every API miss, so common plans never hit the API twice."""

    def __init__(self, learned_path, seed_path=None):
        self.path = learned_path
        self.vendors = {}
        if seed_path and os.path.exists(seed_path):
            with open(seed_path, encoding="utf-8") as fh:
                self.vendors.update(json.load(fh).get("vendors", {}))
        if os.path.exists(learned_path):
            with open(learned_path, encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:                       # learned knowledge: torn lines skipped
                        r = json.loads(line)   # (cloud-sync collisions); books stay strict
                        self.vendors[r["signature"]] = r
                    except Exception:
                        continue

    def plans(self, signature):
        v = self.vendors.get(signature)
        if v is None and signature:
            v = self.vendors.get(signature.split(" ")[0])
        return v.get("plans", []) if v else []

    def match(self, signature, amount, currency=None, tol="0.05"):
        """Return the plan whose price equals the bank amount (within tol), or None.
        Same-currency plans are preferred; closest price wins on ties."""
        tol, target, best, best_gap = Decimal(tol), money(amount), None, None
        for p in self.plans(signature):
            gap = abs(money(p["price"]) - target)
            if gap > tol:
                continue
            if currency and p.get("currency") and p["currency"] != currency:
                continue
            if best is None or gap < best_gap:
                best, best_gap = p, gap
        return best

    def put(self, signature, vendor, plans, source):
        rec = {"signature": signature, "vendor": vendor, "plans": plans,
               "source": source, "ts": datetime.now(timezone.utc).isoformat()}
        self.vendors[signature] = rec
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec) + "\n")
        return rec


def pull_pricing(vendor, client):
    """Ask the Navigator for the vendor's published plans. FACTS only — names,
    prices, and the months each plan's single payment covers. The spread FIGURE
    always comes from actual cash, never from these prices."""
    system = "You return a vendor's published subscription plans as STRICT JSON only."
    user = (f'Vendor: "{vendor}". List its published subscription plans.\n'
            'For each plan, "term_months" = how many months ONE payment of that plan '
            'COVERS (monthly billing = 1, quarterly = 3, annual prepaid = 12).\n'
            'Return JSON: {"plans": [{"name": str, "price": number, "currency": str, '
            '"term_months": int, "period": str}]}')
    try:
        r = client.chat_json(system, user, max_tokens=300)
        return [p for p in r.get("plans", []) if isinstance(p.get("price"), (int, float))]
    except Exception:
        return []


#: THE TERM THE STATEMENT ITSELF STATES.
#:
#: `identify` took only (signature, vendor, amount) and matched them against a price
#: catalogue, so the description never reached it. `DD HISCOX INSURANCE ANNUAL PREMIUM`
#: has the word ANNUAL printed in it and the detector was structurally incapable of
#: seeing it — £3,209,315 across 196 rows in one corpus, every annual contract expensed
#: in the month it was paid instead of spread across the twelve it covers.
#:
#: Ordered longest-phrase-first so "12 month" is read before a bare "month", and
#: monthly is listed explicitly so it resolves to 1 and NOT to a prepayment rather than
#: falling through to a guess.
TERM_WORDS = (
    (r"\b(12|twelve)[\s-]*month", 12), (r"\bannual|\byearly\b|\bper annum\b|\bp\.?a\.?\b", 12),
    (r"\b(24|twenty[\s-]?four)[\s-]*month", 24),
    (r"\b(6|six)[\s-]*month|\bsemi[\s-]?annual|\bhalf[\s-]?year", 6),
    (r"\b(3|three)[\s-]*month|\bquarterly\b|\bquarter\b", 3),
    (r"\bmonthly\b|\bper month\b|\bpcm\b", 1),
)
_TERM_RX = [(re.compile(p, re.I), n) for p, n in TERM_WORDS]


def term_from_text(text):
    """-> months the payment covers, per the narrative, or None if it does not say.

    None means the words are silent, NEVER 'assume one month'. The two are different
    answers and only the first is honest: a silent narrative sends the question on to the
    price catalogue, where a registered plan may still know the term."""
    s = str(text or "")
    if not s.strip():
        return None
    for rx, months in _TERM_RX:
        if rx.search(s):
            return months
    return None


class PrepaymentModule:
    def __init__(self, catalogue):
        self.cat = catalogue

    def identify(self, signature, vendor, amount, currency=None, client=None,
                 headline=""):
        """Return {prepay, term, plan, source}.

        THE NARRATIVE FIRST, then the catalogue, then an API pull. The catalogue was the
        only rung and it is a 1.8KB file whose growth path — the API pull below — was
        disabled by a hardcoded None at the callsite, so an unregistered vendor could
        never become a prepayment however plainly its statement line described the term.
        Reading the words costs nothing, needs no network, and answers the case the
        catalogue was least likely to hold."""
        stated = term_from_text(headline)
        if stated and stated > 1:
            return {"prepay": True, "term": stated, "plan": "stated: %s" % headline[:40],
                    "source": "narrative"}
        plan, source = self.cat.match(signature, amount, currency), "catalogue"
        if plan is None and client is not None:               # price not registered -> API once
            plans = pull_pricing(vendor, client)
            if plans:
                self.cat.put(signature, vendor, plans, "deepseek")
                plan, source = self.cat.match(signature, amount, currency), "deepseek"
        if plan and int(plan.get("term_months", 1)) > 1:
            return {"prepay": True, "term": int(plan["term_months"]),
                    "plan": plan.get("name", ""), "source": source}
        return {"prepay": False, "term": 1,
                "plan": plan.get("name", "") if plan else None, "source": source}


def schedule(total, term, start_date, account):
    """Whole-month straight-line. Equal monthly amounts; the LAST month absorbs the
    rounding remainder so the releases sum EXACTLY to the total — no penny leakage,
    which is what keeps the double entry balanced over the life of the prepayment."""
    total, per, rows, running = money(total), money(money(total) / term), [], ZERO
    y, m = int(start_date[:4]), int(start_date[5:7])
    for i in range(term):
        amt = per if i < term - 1 else (money(total) - running)
        running += amt
        rows.append({"month": "%04d-%02d" % (y, m), "amount": str(amt),
                     "account": account, "posted": False})
        m += 1
        if m > 12:
            m, y = 1, y + 1
    return rows


class PrepaymentBook:
    """The prepayment sub-ledger: every open schedule and its monthly releases.
    The monthly release run reads from here and posts deterministically — NO API."""

    def __init__(self, path):
        self.path = path
        self.schedules = []
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                self.schedules = json.load(fh)

    def open(self, date, vendor, account, total, term, plan=""):
        s = {"id": "PP-%04d" % (len(self.schedules) + 1), "date": date, "vendor": vendor,
             "plan": plan, "account": account, "total": str(money(total)), "term": term,
             "releases": schedule(total, term, date, account)}
        self.schedules.append(s)
        self._save()
        return s

    def due(self, upto_month):
        """(schedule, release) for every unposted release in a month <= upto_month."""
        for s in self.schedules:
            for r in s["releases"]:
                if not r["posted"] and r["month"] <= upto_month:
                    yield s, r

    def mark(self, release):
        release["posted"] = True
        self._save()

    def outstanding(self):
        tot = ZERO
        for s in self.schedules:
            for r in s["releases"]:
                if not r["posted"]:
                    tot += money(r["amount"])
        return tot

    def _save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as fh:
            json.dump(self.schedules, fh, indent=2)
