"""PRINCIPAL OR AGENT — IFRS 15.B34-B38, decided by control, evidenced by the statements.

A marketplace collects the whole price a player pays for a studio's game. If it does not
control the game before it transfers - the studio owns it, prices it and can withdraw it
- it is an AGENT (B35-B36): its revenue is the share it keeps, and the rest is owed to the
studio from the moment of sale. Booking the gross is the largest single misstatement a
marketplace can make: at Dune (Steam) it put $92m of third-party player spend into
revenue in one quarter and left the $70m paid to studios in suspense.

WHICH LINES ARE AGENCY is a fact the processor statement cannot state - it aggregates by
product - but the developer statements can. Each one states the gross player spend it
settles, and for every month those statements account EXACTLY for a set of product lines
and for nothing else. Pepper looks for the one set of lines whose gross matches every
month's statements; a unique match is the evidence, recorded with the numbers. No match,
or two, and it asks - it never assumes "agent" because a register exists, and never
"principal" because it could not tell. A declared `agency_products` in settings wins.

THE ENTRIES
  sale (agency line)       Dr processor clearing   / Cr Due to principals   (gross)
  developer statement      Dr Due to principals    / Cr Revenue             (share kept, B36)
                           Dr Due to principals    / Cr Sales returns       (refunds recharged)
  the wire to the studio   Dr Due to principals    / Cr bank                (net due, settled)
The processor fee stays the entity's own cost, as for any sale."""
import itertools
import json
import os
import uuid
from decimal import Decimal

from ..ledger import fx
from ..ledger.posting import source_of
from .money import money

DUE_TO_PRINCIPALS = "Due to principals (agency)"
WITHHOLDING = "Withholding tax payable"
TOLERANCE = Decimal("0.002")          # statements are rounded per studio; 0.2% of a month
ZERO_M = Decimal("0.00")
MAX_PRODUCTS = 12                     # 4,095 subsets: beyond this, ask


def _month(day):
    return str(day or "")[:7]


def _num(v):
    try:
        return Decimal(str(v)) if v not in (None, "") else None
    except Exception:
        return None


def statement_fields(r):
    """Any principal's statement -> the one shape the entries read.

    Marketplaces word the same document differently - a studio's "palermo_commission",
    a creator's "oslo_commission", a "platform_share" - but it always states who the
    principal is, the gross collected for it, the share kept, what was recharged, the net
    due and (when paid) the date and amount. Read by MEANING of the column, never by the
    marketplace's name. Its date is the payment's, or, unpaid, the end of its period."""
    k = {str(a).lower(): v for a, v in r.items()}

    def first(*names, prefix=None, suffix=None):
        for n in names:
            if k.get(n) not in (None, ""):
                return k[n]
        for a, v in k.items():
            if v not in (None, "") and ((prefix and a.startswith(prefix))
                                        or (suffix and a.endswith(suffix))):
                return v
        return None

    out = dict(r)
    out["studio"] = first("studio", "creator", "developer", "seller", "principal")
    out["gross_player_spend"] = first("gross_player_spend", "gross_sales", "gross")
    out["platform_share"] = first("platform_share", "commission", suffix="_commission")
    out["platform_share_pct"] = first("platform_share_pct", "commission_rate")
    rech = sum((_num(k.get(c)) or Decimal("0")) for c in
               ("refunds_recharged", "chargebacks_recharged"))
    out["refunds_recharged"] = str(rech)
    out["net_due_to_studio"] = first("net_due_to_studio", prefix="net_due_to")
    out["withholding_tax"] = first("withholding_tax", "withheld_tax")
    amt = next((v for a, v in k.items() if a.startswith("paid_to_") and _num(v) is not None),
               None)
    out["paid_amount"] = amt
    day = str(first("paid", "paid_date") or "")[:10]
    if not day and k.get("period"):
        import calendar
        y, m = (int(x) for x in str(k["period"])[:7].split("-"))
        day = "%04d-%02d-%02d" % (y, m, calendar.monthrange(y, m)[1])
    out["paid"] = day
    return out


def is_statement(columns):
    """A principal's statement: a reference, a gross and a net due to someone else."""
    cols = {str(c).lower() for c in columns if c}
    return ("statement" in cols and any(c.startswith("net_due_to") for c in cols)
            and any(c.startswith("gross") for c in cols))


class AgencyMixin:

    # ---------- state ---------------------------------------------------------------
    def _agency_path(self, name):
        return os.path.join(self._paths["books"], name)

    def _agency_load(self, name, default):
        p = self._agency_path(name)
        return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else default

    def _agency_save(self, name, obj):
        from ..serial import write_json
        write_json(self._agency_path(name), obj, indent=1, default=str)

    # ---------- which lines are agency -----------------------------------------------
    def agency_products(self, sales=()):
        """-> set of lower-case product names sold as AGENT, or empty (principal).

        Declared beats learned; learned is persisted with its evidence and decided once."""
        declared = getattr(self.cfg, "agency_products", None) or []
        if declared:
            return {str(p).lower() for p in declared}
        pol = self._agency_load("agency_policy.json", {})
        if pol.get("products") is not None:
            return set(pol["products"])
        return self._learn_agency(sales, pol)

    def _learn_agency(self, sales, pol):
        stmts = self._agency_load("agency_statements.json", {})
        if not stmts:
            return set()
        # LIKE WITH LIKE: a EUR statement accounts for EUR sales, in euros. A month is keyed
        # by its currency too, and a translated line is compared on its ORIGINAL amount -
        # a rate never decides whether a product is sold as agent.
        fc = self._functional()
        want = {}
        for s in stmts.values():
            m = (str(s.get("period") or _month(s.get("paid"))),
                 str(s.get("currency") or fc).upper())
            want[m] = want.get(m, Decimal("0")) + Decimal(str(s.get("gross_player_spend") or 0))
        have = {}
        for s in sales:
            fxs = s.get("fx") or {}
            g = Decimal(str(fxs.get("gross") or s.get("gross") or 0))
            if g <= 0:
                continue
            key = ((_month(s.get("date")), str(fxs.get("currency") or s.get("currency")
                                               or fc).upper()),
                   str(s.get("product") or "").lower())
            have[key] = have.get(key, Decimal("0")) + g
        months = sorted(m for m in want if any(k[0] == m for k in have))
        if not months:
            return set()                          # nothing to compare yet - no decision
        products = sorted({p for (m, p) in have if m in months})
        if len(products) > MAX_PRODUCTS:
            return self._ask_agency("%d product lines - too many to test against the "
                                    "developer statements" % len(products))
        hits = []
        for r in range(1, len(products) + 1):
            for combo in itertools.combinations(products, r):
                if all(abs(sum((have.get((m, p), Decimal("0")) for p in combo),
                               Decimal("0")) - want[m]) <= want[m] * TOLERANCE
                       for m in months):
                    hits.append(combo)
        if len(hits) != 1:
            return self._ask_agency("%s of the product lines match the developer "
                                    "statements' gross" % ("none" if not hits else
                                                           "%d different sets" % len(hits)))
        combo = sorted(hits[0])
        evidence = "; ".join("%s %s: statements %s, lines %s" % (
            m[0], m[1], money(want[m]),
            money(sum((have.get((m, p), Decimal("0")) for p in combo), Decimal("0"))))
            for m in months)
        pol = {"products": combo, "evidence": evidence,
               "months": ["%s %s" % m for m in months]}
        self._agency_save("agency_policy.json", pol)
        did = uuid.uuid4().hex[:12]
        self._log(decision_id=did, ref="agency_policy", route="revenue_role",
                  standard="IFRS 15", paragraph="IFRS 15.B34-B38 - agent: another party "
                  "provides the good; the entity's revenue is the fee it retains (B36)",
                  detail="agency lines: %s | the developer statements account exactly for "
                         "their gross - %s" % (", ".join(combo), evidence))
        return set(combo)

    def _ask_agency(self, why):
        self._todo("agency", "products",
                   "Which products do you sell ON BEHALF of someone else (you pass the "
                   "price on and keep a share)? Pepper could not tell from the developer "
                   "statements: %s. Until answered they are booked as your own sales "
                   "(gross) - IFRS 15.B34-B38." % why)
        return set()

    # ---------- the three entries ------------------------------------------------------
    def capture_agency_sales(self, sales, processor="", clearing="Processor clearing"):
        """Agency lines: the gross is owed to the principal, never revenue."""
        seen = set(self._agency_load("agency_sales.json", []))
        n, total = 0, Decimal("0")
        for s in sales:
            sid = str(s.get("id") or "")
            gross = money(Decimal(str(s.get("gross") or 0)))
            if not sid or sid in seen or gross <= 0:
                continue
            day = str(s.get("date") or "")[:10]
            clr = s.get("clearing_account") or clearing
            did = uuid.uuid4().hex[:12]
            self.ledger.begin(did)
            self.ledger.post(day, "Agency sale %s %s" % (processor, sid),
                             (clr, gross, "dr"), (DUE_TO_PRINCIPALS, gross, "cr"))
            fee = money(Decimal(str(s.get("fee") or 0)))
            if fee:
                self.ledger.post(day, "Processor fee %s" % sid,
                                 ("Payment processing fees", fee, "dr"), (clr, fee, "cr"))
            fxs = s.get("fx") or {}
            if fxs:                 # the units the processor owes, and the principal is owed
                self.shadow_move(clr, fxs["currency"], "sale:%s" % sid,
                                 Decimal(fxs["gross"]) - Decimal(fxs["fee"]), gross - fee)
                self.shadow_move(DUE_TO_PRINCIPALS, fxs["currency"], "sale:%s" % sid,
                                 -Decimal(fxs["gross"]), -gross)
            self._log(decision_id=did, ref=sid, route="agency_sale", standard="IFRS 15",
                      paragraph="IFRS 15.B36 - collected for the principal, owed to it",
                      detail="%s %s gross %s fee %s" % (processor, s.get("product") or "",
                                                        gross, fee))
            seen.add(sid)
            n += 1
            total += gross
        if n:
            self._agency_save("agency_sales.json", sorted(seen))
        return {"agency_sales": n, "gross": str(money(total))}

    def capture_agency_statements(self, rows):
        """Developer statements: the share kept becomes revenue, the refunds recharged
        reduce the debt, and the net due waits for its wire. Idempotent by statement."""
        book = self._agency_load("agency_statements.json", {})
        n = 0
        for r in rows:
            r = statement_fields(r)
            ref = str(r.get("statement") or "")
            if not ref or ref in book:
                continue
            day = str(r.get("paid") or "")[:10]
            self.period_gate.require_source_date(day, "developer statement %s" % ref)
            # A STATEMENT IN ANOTHER CURRENCY is translated at the rate on its date
            # (IAS 21.21 / s30.7) and its units noted in the shadow, so the wire that pays
            # it is matched in that currency - never its euros read as pounds.
            ccy = str(r.get("currency") or "").upper() or self._functional()
            rate, source = Decimal("1"), ""
            if ccy != self._functional():
                try:
                    rate, source = self.rates.get(ccy + self._functional(), day)
                except fx.MissingRate as exc:
                    self._todo("fx_rate", ccy + self._functional(),
                               "Declare the %s to %s rate: the principals' statements in %s "
                               "are held until it is known (IAS 21.21): %s"
                               % (ccy, self._functional(), ccy, str(exc)[:120]),
                               when=day)
                    continue                      # not recorded: retried with its rate
            rec = {k: (str(v) if v is not None else None) for k, v in r.items()}
            rec["settled_by"] = None
            rec["currency"], rec["fx_rate"], rec["fx_source"] = ccy, str(rate), source
            book[ref] = rec
            share_u = money(Decimal(str(r.get("platform_share") or 0)))
            recharge_u = money(Decimal(str(r.get("refunds_recharged") or 0)))
            share, recharge = money(share_u * rate), money(recharge_u * rate)
            self.shadow_move(DUE_TO_PRINCIPALS, ccy, "stmt-share:%s" % ref, share_u, share)
            self.shadow_move(DUE_TO_PRINCIPALS, ccy, "stmt-recharge:%s" % ref, recharge_u,
                             recharge)
            did = uuid.uuid4().hex[:12]
            self.ledger.begin(did)
            if share:
                self.ledger.post(day, "Agency commission %s %s" % (r.get("studio"), ref),
                                 (DUE_TO_PRINCIPALS, share, "dr"), ("Revenue", share, "cr"))
            if recharge:
                self.ledger.post(day, "Refunds recharged %s %s" % (r.get("studio"), ref),
                                 (DUE_TO_PRINCIPALS, recharge, "dr"),
                                 ("Sales returns", recharge, "cr"))
            self._log(decision_id=did, ref=ref, route="agency_commission", standard="IFRS 15",
                      paragraph="IFRS 15.B36 - the agent's revenue is the share it retains",
                      detail="%s %s: gross %s, share %s (%s), refunds recharged %s, net due %s"
                             % (r.get("studio"), ref, r.get("gross_player_spend"), share,
                                r.get("platform_share_pct"), recharge,
                                r.get("net_due_to_studio")))
            n += 1
        if n:
            self._agency_save("agency_statements.json", book)
        return {"statements": n}

    def _foreign_statement(self, st):
        return str(st.get("currency") or "").upper() not in ("", self._functional())

    def _principal_wire_legs(self, t, st, ref, net, wht):
        """The posting for a wire that pays statement `st`, or None when the wire is not
        the net due (less any tax withheld at source) in the statement's own currency.

        Domestic: Dr Due to principals net / Cr Bank / Cr Withholding.
        Foreign: the units are matched, never the pounds. The net due leaves the shadow at
        its share of the carrying amount (shadow.py); the cash paid and the withholding
        (at the bank's own rate for the wire) against that amount is the exchange
        difference (IAS 21.28 / s30.10)."""
        if not self._foreign_statement(st):
            if t.magnitude not in (net, net - wht):
                return None
            legs = [(DUE_TO_PRINCIPALS, net, "dr"), (self.bank_gl(t), t.magnitude, "cr")]
            if net - t.magnitude:
                # deducted from the principal's money and owed to its tax authority
                legs.append((WITHHOLDING, net - t.magnitude, "cr"))
            return legs
        ccy = str(st["currency"]).upper()
        if str(getattr(t, "currency", "") or "").upper() != ccy or                 getattr(t, "native_amount", None) is None:
            return None                           # paid in another currency: units unknown
        units = abs(Decimal(str(t.native_amount)))
        if units not in (net, net - wht):
            return None
        wht_u = net - units
        rate = Decimal(str(st.get("fx_rate") or "1"))
        held_u, _c = self.shadow_slot(DUE_TO_PRINCIPALS, ccy)
        owed, left = ZERO_M, net
        if held_u < 0:                            # the liability the sales built up
            took_u, took_c = self.shadow_settle(DUE_TO_PRINCIPALS, ccy, net, "paid:%s" % ref)
            owed, left = -took_c, net - abs(took_u)
        if left:                                  # owed beyond what the shadow holds
            owed += money(left * rate)
        cash = t.magnitude
        wht_f = money(wht_u * cash / units) if wht_u else ZERO_M
        diff = owed - cash - wht_f
        legs = [(DUE_TO_PRINCIPALS, owed, "dr"), (self.bank_gl(t), cash, "cr")]
        if wht_f:
            legs.append((WITHHOLDING, wht_f, "cr"))
        if diff:
            legs.append(("Foreign exchange gains/(losses)", abs(diff),
                         "cr" if diff > 0 else "dr"))
        return legs

    def _settle_agency_payouts(self, allrows, summary, already):
        """The wire that pays a studio its statement: quotes the reference, pays the net."""
        book = self._agency_load("agency_statements.json", {})
        open_ = {k: v for k, v in book.items() if not v.get("settled_by")}
        if not open_:
            return set()
        used = set()
        for t in sorted(allrows, key=lambda x: (x.date, x.bank_id)):
            if t.bank_id in already or t.bank_id in self.processed or t.direction != "outflow":
                continue
            desc = t.description.upper()
            ref = next((k for k in open_ if k.upper() in desc and k not in used), None)
            if ref is None:
                continue
            st = open_[ref]
            net = money(Decimal(str(st.get("net_due_to_studio") or 0)))
            wht = money(_num(st.get("withholding_tax")) or Decimal("0"))
            legs = self._principal_wire_legs(t, st, ref, net, wht)
            if legs is None:
                continue                          # the reference alone is not enough
            wht = net - (abs(Decimal(str(t.native_amount)))
                         if self._foreign_statement(st) else t.magnitude)
            used.add(ref)
            did = uuid.uuid4().hex[:12]
            self.ledger.begin(did, source_of(t))
            self.ledger.post(t.date, "Paid to principal " + t.description[:40], *legs)
            self._log(decision_id=did, ref=t.bank_id, route="agency_settlement",
                      standard="IFRS 15", paragraph="IFRS 15.B36 - settles the amount "
                      "collected for the principal; not a cost",
                      detail="%s settles %s (%s)%s" % (
                          t.description[:50], ref, st.get("studio"),
                          ", %s withheld at source - owed to the tax authority, not the "
                          "principal" % wht if wht else ""))
            book[ref]["settled_by"] = t.bank_id
            self.processed.add(t.bank_id)
            self.suspense.pop(t.bank_id, None)
            summary["AGENCY_SETTLED"] = summary.get("AGENCY_SETTLED", 0) + 1
        if used:
            self._agency_save("agency_statements.json", book)
        return {book[r]["settled_by"] for r in used}
