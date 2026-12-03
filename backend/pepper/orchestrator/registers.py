"""THE COMPANY'S OWN REGISTERS — a bank row that quotes a document is settled BY it.

A bank statement says that money moved and to whom. It cannot say whether a $69k
Autodesk payment bought a perpetual licence or a year of a service, whether a colocation
contract is a lease, whether a part fitted to INF-186 replaced a component, or which part
of a hire-purchase instalment is interest. The company's registers say exactly that, and
the bank narrative quotes the register's own reference - SUB-, LSE-, INV-, AGR-, SCH-,
PRJ-, or an asset tag. So the reference is the join, and nothing is guessed: no reference,
or a reference no register holds, and the row takes the ordinary path.

Each register supplies FACTS; the standards decide:

  LICENCES     perpetual -> IAS 38 intangible, amortised (38.97); a hosted subscription
               that stops when payment stops -> a service, expensed (no control, 38.13)
  LEASES       IFRS for SMEs 20.15: the payment is the expense (the register confirms it
               IS a lease); the full IFRS 16 engine stays untouched for `ifrs16` entities
  COLO         identified, lockable, no substantive substitution right -> a lease
               (IFRS 16.B9-B20 tests, SME 20.15 treatment); shared hosting -> a service
  MEMBERSHIPS  the purchase -> IAS 38 intangible with an INDEFINITE life: not amortised
               (38.107), tested for impairment instead (38.108); the annual fee -> expense
  CREATORS /   a supplier's invoice paid -> an expense; its business function is chosen
  ONHIRE       by the ordinary classifier from the register's own words, never a name
  FINANCE      hire purchase with title passing: an IAS 16 asset and an IFRS 9 liability
               from the schedule's start; each payment splits by the schedule itself
  DEV SCHEDULE research phase -> expense (38.54); development phase as the company's own
               schedule declares it -> intangible (38.57), amortised from available-for-use
  ASSETS       a part fitted to a registered asset: a replacement component when it clears
               the capitalisation policy (16.13), day-to-day servicing below it (16.12)

The registers arrive month by month, dated, through `capture_register`; they are stored
whole and keyed by reference, so a second delivery of the same record changes nothing."""
import json
import os
import re
import uuid
from datetime import date as _date, timedelta
from decimal import Decimal

from ..ledger import assets as fa
from ..ledger import expense_engine as ee
from ..ledger.posting import source_of
from ..mind import cost_classifier as cc
from ..config import intangible_life
from .money import money

HP_LIABILITY = "Hire purchase liability"
_REF = re.compile(r"\b([A-Z]{2,5}-(?:\d{4}-)?\d{3,6})\b")
#: what the register holds, in words the classifier can use - never a person's name
_NATURE = {"CREATORS": "user-generated content creator fee (self-employed creator)",
           "ONHIRE": "agency contract staff (workers employed by the agency)",
           "COLO": "data centre shared hosting service",
           "LICENCES": "hosted software subscription",
           "MEMBERSHIPS": "exchange membership annual fee",
           "ASSETS": "IT equipment servicing and small parts"}


def _d(x):
    try:
        return Decimal(str(x if x not in (None, "") else 0))
    except Exception:
        return Decimal("0")


def _add_months(day, n):
    d = _date.fromisoformat(str(day)[:10])
    m = d.month - 1 + int(n)
    y, m = d.year + m // 12, m % 12 + 1
    return _date(y, m, min(d.day, 28))


def _native(t):
    """What the BANK wrote - registers are in the document's currency, not translated."""
    n = getattr(t, "native_amount", None)
    return abs(Decimal(str(n))) if n is not None else t.magnitude


def _close(a, b, tol=Decimal("0.01")):
    """Equal within a cent, or within tol of the larger (FX-translated amounts)."""
    a, b = abs(a), abs(b)
    return abs(a - b) <= max(Decimal("0.01"), max(a, b) * tol)


class RegisterMixin:

    # ---------- the store -------------------------------------------------------------
    def _reg_path(self):
        return os.path.join(self._paths["books"], "registers.json")

    def _registers(self):
        if getattr(self, "_reg_book", None) is None:
            p = self._reg_path()
            self._reg_book = json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}
        return self._reg_book

    def _reg_save(self):
        from ..serial import write_json
        write_json(self._reg_path(), self._registers(), indent=1, default=str)

    def _reg_index(self):
        out = {}
        for kind, recs in self._registers().items():
            for ref in recs:
                out.setdefault(ref.upper(), kind)
        return out

    def capture_register(self, kind, rows):
        """Store a register's records, keyed by reference. FINANCE records are recognised
        as they start. -> {"kind", "new", "recognised"}."""
        key = {"ASSETS": "asset_tag", "DEV SCHEDULE": "project_reference",
               "CREATORS": "invoice", "ONHIRE": "invoice"}.get(kind, "reference")
        book = self._registers().setdefault(kind, {})
        new, recognised = 0, 0
        for r in rows:
            ref = str(r.get(key) or "").strip().upper()
            if not ref or ref in book:
                continue
            book[ref] = {k: (v if isinstance(v, (int, float, bool, list, dict)) or v is None
                             else str(v)) for k, v in r.items()}
            new += 1
            if kind == "FINANCE":
                recognised += self._recognise_hire_purchase(ref, book[ref])
        if new:
            self._reg_save()
        return {"kind": kind, "new": new, "recognised": recognised}

    # ---------- settling bank rows ------------------------------------------------------
    def _settle_by_register(self, allrows, summary, already):
        if not self._registers():
            return set()
        index, used = self._reg_index(), set()
        for t in sorted(allrows, key=lambda x: (x.date, x.bank_id)):
            if t.bank_id in already or t.bank_id in self.processed or t.direction != "outflow":
                continue
            hit = next(((index[m.group(1)], m.group(1)) for m in
                        _REF.finditer((t.description or "").upper()) if m.group(1) in index),
                       None)
            if hit is None:
                continue
            kind, ref = hit
            rec = self._registers()[kind][ref]
            handler = {"LICENCES": self._reg_licence, "LEASES": self._reg_lease,
                       "COLO": self._reg_colo, "MEMBERSHIPS": self._reg_membership,
                       "CREATORS": self._reg_invoice, "ONHIRE": self._reg_invoice,
                       "FINANCE": self._reg_finance, "DEV SCHEDULE": self._reg_project,
                       "ASSETS": self._reg_part}.get(kind)
            if handler is None:
                continue
            did = uuid.uuid4().hex[:12]
            self.ledger.begin(did, source_of(t))
            if handler(t, did, kind, ref, rec):
                used.add(t.bank_id)
                self.processed.add(t.bank_id)
                self.suspense.pop(t.bank_id, None)
                summary["REGISTER(%s)" % kind] = summary.get("REGISTER(%s)" % kind, 0) + 1
        if used:
            self.register.flush()
        return used

    # ---------- the treatments ---------------------------------------------------------
    def _reg_expense(self, t, did, kind, ref, headline, standard, paragraph):
        nature = _NATURE.get(kind, kind.lower())
        res = ee.post_expense(self.ledger, self.ppbook, date=t.date, vendor=nature,
                              signature=nature.lower(), headline=headline,
                              amount=t.magnitude, currency=self._functional(), basis="cash",
                              prepay=None, client=None, cc=cc, rid="register:" + kind.lower(),
                              profile={"canonical_name": nature, "business_type": nature},
                              entity=self.cfg.entity, fcache=self.fcache,
                              semantic=getattr(self, "matcher", None), bank=self.bank_gl(t))
        self._log(decision_id=did, ref=t.bank_id, route="expense", standard=standard,
                  paragraph=paragraph,
                  detail="%s [%s %s] -> %s" % (t.description[:50], kind.lower(), ref,
                                               res["account"]))
        return True

    def _reg_capital(self, t, did, ref, account, life_months, basis, route, label,
                     start=None, ppe=False):
        amt = t.magnitude
        self.sub.book_ghost(self.ledger, counterparty_id=self._cp(t.description), amount=amt,
                            when=t.date, desc=t.description, bank_id=t.bank_id,
                            account=account, ifrs_classification=("IAS_16_PPE" if ppe
                                                                  else "IAS_38_INTANGIBLE"),
                            created_by_rule=basis, bank=self.bank_gl(t))
        if ppe:
            self.assets.add(fa.Asset(t.bank_id, description=label[:60],
                                     asset_class=fa.CLASSES[1], cost=amt, acquired=t.date,
                                     life_months=life_months, bank_id=t.bank_id, basis=basis))
        if life_months:
            self.register.add_monthly(("dep:" if ppe else "amort:") + t.bank_id,
                                      str(start or t.date)[:10], int(life_months), amt,
                                      "Depreciation" if ppe else "Amortisation",
                                      "Accumulated depreciation" if ppe
                                      else "Accumulated amortisation",
                                      "%s %s" % ("depreciation" if ppe else "amortisation",
                                                 label[:28]))
        self._log(decision_id=did, ref=t.bank_id, route=route,
                  standard="IAS 16" if ppe else "IAS 38", paragraph=basis,
                  detail="%s [register %s]" % (t.description[:50], ref))
        return True

    def _reg_licence(self, t, did, kind, ref, rec):
        if str(rec.get("basis") or "").lower() == "perpetual":
            if t.magnitude < self.cfg.capitalisation_floor:
                return self._reg_expense(t, did, kind, ref, "software licence below policy",
                                         "IAS 38", "IAS 38.18 / capitalisation policy")
            life, basis = intangible_life(self.cfg)
            return self._reg_capital(t, did, ref, "Intangible assets", life,
                                     "IAS 38.21 - perpetual licence %s; %s" % (ref, basis),
                                     "capitalise_intangible", rec.get("product") or ref)
        hosted = rec.get("hosted_by_supplier") in (True, "True", "true")
        stops = rec.get("stops_on_non_payment") in (True, "True", "true")
        why = ("hosted by the supplier and stops on non-payment - a service, not a "
               "controlled asset" if hosted and stops else "a subscription for a period")
        return self._reg_expense(t, did, kind, ref, "software subscription (%s)" % why,
                                 "IAS 38", "IAS 38.13 - no control of the software; "
                                           "a service, expensed as received")

    def _reg_lease(self, t, did, kind, ref, rec):
        if getattr(self.cfg, "lease_model", "sme_expense") != "sme_expense":
            return False                      # the IFRS 16 engine owns it
        low = rec.get("low_value") in (True, "True", "true")
        self._post_lease_expense(t, did, "lease register %s: %s%s" % (
            ref, rec.get("description") or rec.get("kind"), ", low value" if low else ""))
        return True

    def _reg_colo(self, t, did, kind, ref, rec):
        yes = lambda k: rec.get(k) in (True, "True", "true")
        if yes("identified_asset") and yes("lockable_dedicated_space") \
                and not yes("substitution_right_of_operator"):
            if getattr(self.cfg, "lease_model", "sme_expense") != "sme_expense":
                return False
            self._post_lease_expense(t, did, "colocation %s: an identified, lockable cage "
                                     "the operator cannot substitute - a lease "
                                     "(IFRS 16.B13-B20)" % ref)
            return True
        return self._reg_expense(t, did, kind, ref, "data centre shared hosting",
                                 "IFRS 16", "IFRS 16.B14 - the operator may substitute the "
                                            "space: no identified asset, a service")

    def _reg_matches(self, t, amount, currency, tol=Decimal("0.01")):
        """Does this row pay `amount` of the register's `currency`? Same currency as the
        account: the bank's own figure, to the cent. Otherwise the register amount is
        translated at the day's rate and compared with the row in the functional
        currency, allowing a bank's conversion spread (3%). Eurex billed EUR 465k and was
        paid from a dollar account - compared raw, it read as "not the price"."""
        amount = _d(amount)
        if not amount:
            return False
        ccy = str(currency or "").upper()
        acc = self._currency_of(t.account_id)
        if not ccy or ccy == acc:
            return _close(_native(t), amount, tol)
        try:
            rate, _src = self.rates.get(ccy + self._functional(), t.date)
        except Exception:
            return False
        return _close(t.magnitude, amount * rate, Decimal("0.03"))

    def _reg_membership(self, t, did, kind, ref, rec):
        if self._reg_matches(t, rec.get("cost"), rec.get("currency")):
            # THE LIFE IS THE FRAMEWORK'S QUESTION, not the register's: "indefinite" is
            # amortised over at most ten years under IFRS for SMEs (18.19-18.20) and is
            # left unamortised only under full IFRS (38.107) - config.intangible_life
            stated = str(rec.get("useful_life") or "").strip().lower()
            years = _d(stated) if stated.replace(".", "", 1).isdigit() else Decimal("0")
            life, basis = intangible_life(self.cfg, months=int(years * 12) or None,
                                          indefinite=(stated in ("", "indefinite")))
            return self._reg_capital(t, did, ref, "Intangible assets", life,
                                     "IAS 38.25 acquired %s; %s" % (ref, basis),
                                     "capitalise_intangible", rec.get("venue") or ref)
        if not self._reg_matches(t, rec.get("annual_fee"), rec.get("currency"),
                                 Decimal("0.05")):
            return False                      # neither the price nor the fee: not this
        return self._reg_expense(t, did, kind, ref, "exchange membership annual fee",
                                 "IAS 38", "IAS 38.68 - a fee for the period, expensed")

    def _reg_invoice(self, t, did, kind, ref, rec):
        if not self._reg_matches(t, rec.get("gross") or rec.get("amount"), rec.get("currency"),
                                 Decimal("0.05")):
            return False                      # the reference alone is not enough
        head = ("%s invoice %s, %s" % ("creator" if kind == "CREATORS" else "agency staff",
                                        ref, rec.get("engagement") or rec.get("period") or ""))
        return self._reg_expense(t, did, kind, ref, head, "IAS 1",
                                 "IAS 1.27 - supplier invoice %s settled" % ref)

    def _reg_finance(self, t, did, kind, ref, rec):
        rows = rec.get("schedule") or []
        words = (t.description or "").upper()
        want = ("interest" if "INTEREST" in words else
                "principal" if "PRINCIPAL" in words else "payment")
        row = next((r for r in rows if _close(_native(t), _d(r.get(want))) and
                    abs((_date.fromisoformat(str(r.get("due"))[:10]) -
                         _date.fromisoformat(t.date[:10])).days) <= 20), None)
        if row is None:
            return False
        legs = []
        if want in ("interest", "payment"):
            legs.append(("Interest expense", money(_d(row.get("interest")) if want == "payment"
                                                   else t.magnitude), "dr"))
        if want in ("principal", "payment"):
            legs.append((HP_LIABILITY, money(_d(row.get("principal")) if want == "payment"
                                             else t.magnitude), "dr"))
        self.ledger.post(t.date, "Hire purchase %s %s" % (want, ref), *legs,
                         (self.bank_gl(t), t.magnitude, "cr"))
        self._log(decision_id=did, ref=t.bank_id,
                  route=("hire_purchase_interest" if want == "interest"
                         else "hire_purchase_payment"), standard="IFRS 9",
                  paragraph="IFRS 9.4.2.1 amortised cost - %s per schedule %s period %s"
                            % (want, ref, row.get("period")),
                  detail="%s [%s]" % (t.description[:50], ref))
        return True

    def _recognise_hire_purchase(self, ref, rec):
        start = str(rec.get("first_due") or "")[:10]
        price = money(_d(rec.get("cash_price")))
        if not start or not price or str(rec.get("title_passes_at_end")) not in ("True", "true"):
            return 0
        self.period_gate.require_source_date(start, "hire purchase %s" % ref)
        did = uuid.uuid4().hex[:12]
        self.ledger.begin(did)
        self.ledger.post(start, "Hire purchase %s %s" % (ref, rec.get("asset") or ""),
                         ("PPE", price, "dr"), (HP_LIABILITY, price, "cr"))
        self.assets.add(fa.Asset("hp:" + ref, description=str(rec.get("asset") or ref)[:60],
                                 asset_class=fa.CLASSES[1], cost=price, acquired=start,
                                 life_months=self.cfg.ppe_life_months, bank_id="hp:" + ref,
                                 basis="IAS 16.7 - hire purchase %s, title passes" % ref))
        self.register.add_monthly("dep:hp:" + ref, start, self.cfg.ppe_life_months, price,
                                  "Depreciation", "Accumulated depreciation",
                                  "depreciation %s" % str(rec.get("asset") or ref)[:28])
        self.register.flush()
        self._log(decision_id=did, ref=ref, route="hire_purchase", standard="IAS 16",
                  paragraph="IAS 16.7 asset + IFRS 9 liability - title passes at the end, so "
                            "this is a purchase on credit, not a lease",
                  detail="%s %s cash price %s from %s" % (ref, rec.get("asset"), price, start))
        return 1

    def _reg_project(self, t, did, kind, ref, rec):
        words, day = (t.description or "").upper(), t.date[:10]
        dev_from = str(rec.get("development_from") or "")[:10]
        dev_to = (str(_add_months(dev_from, rec.get("development_months") or 0))
                  if dev_from else "")
        in_dev = bool(dev_from) and dev_from <= day <= dev_to
        if "RESEARCH" in words or not in_dev:
            self.ledger.post(t.date, "Research %s %s" % (ref, t.description[:30]),
                             ("Research and development", t.magnitude, "dr"),
                             (self.bank_gl(t), t.magnitude, "cr"))
            self._log(decision_id=did, ref=t.bank_id, route="expense", standard="IAS 38",
                      paragraph="IAS 38.54 - research is expensed (%s, research phase)" % ref,
                      detail="%s [project %s]" % (t.description[:50], ref))
            return True
        life, _basis = intangible_life(self.cfg,
                                       months=int(_d(rec.get("useful_life_years")) * 12) or None)
        afu = str(rec.get("available_for_use") or "")[:10]
        self._reg_capital(t, did, ref, "Intangible assets", life if afu else 0,
                          "IAS 38.57 - development phase from %s per the company's project "
                          "schedule %s; amortised from available for use (38.97)"
                          % (dev_from, ref), "capitalise_intangible",
                          rec.get("project") or ref, start=afu or None)
        return True

    def _reg_part(self, t, did, kind, ref, rec):
        """A part fitted to a registered asset - IAS 16.12 against 16.13.

        Subsequent spend is capitalised only when it creates or enhances the asset, or
        replaces a SIGNIFICANT part of it (16.13; significance is judged "in relation to
        the total cost of the item", 16.43). Everything else - day-to-day servicing, the
        small parts of 16.12 - is an expense as incurred. The first version capitalised
        any part above the general capitalisation floor, so a $395 memory module fitted to
        a $20,000 render node became an asset with a 36-month life."""
        host = rec.get("asset") or ref
        host_cost = _d(rec.get("cost"))
        pct = Decimal(str(getattr(self.cfg, "significant_part_pct", 0.10) or 0.10))
        amt = _native(t) if self._currency_of(t.account_id) == str(
            rec.get("currency") or self._currency_of(t.account_id)).upper() else t.magnitude
        significant = bool(host_cost) and amt >= host_cost * pct
        if significant and t.magnitude >= self.cfg.capitalisation_floor:
            return self._reg_capital(
                t, did, ref, "PPE", self.cfg.ppe_life_months,
                "IAS 16.13 - replacement of a significant part of %s (%s of its %s cost, "
                "IAS 16.43)" % (host, "{:.0%}".format(float(amt / host_cost)), host_cost),
                "capitalise", "part for %s" % host, ppe=True)
        why = ("%s of the %s cost of %s - a small part" % (
                   "{:.1%}".format(float(amt / host_cost)), host_cost, host)
               if host_cost else "the asset's cost is not in the register")
        return self._reg_expense(t, did, kind, ref, "small part / servicing for %s" % host,
                                 "IAS 16", "IAS 16.12 - day-to-day servicing and small "
                                           "parts are expensed (%s)" % why)
