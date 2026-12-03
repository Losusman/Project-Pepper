"""THE SHADOW CURRENCY — Pepper's internal note of what a balance is in its own currency.

The books are kept in the functional currency (IAS 21.20 / s30.2), and the chart, the
statements and every screen show only that. But a monetary balance owed in euros IS a
number of euros: "we owe the creator EUR 9,000" is the fact, and "GBP 7,650" is only what
that fact is carried at. Lose the euros and two things break:

  * SETTLEMENT. A EUR 9,000 wire is matched against GBP 9,000 (the euro figure read as
    pounds) or against GBP 7,650 (the carrying amount), and the wire, worth GBP 7,600 on
    its day, matches neither. Oslo's 25 euro creator statements sat open, their wires in
    suspense, for exactly this reason.
  * RETRANSLATION. At a reporting date the balance is units x the closing rate
    (21.23(a) / s30.9(a)); without the units there is nothing to multiply.

So beside a GL line, per currency, Pepper keeps two numbers: the UNITS and their CARRYING
amount in the functional currency (both signed as the GL is: debit positive). Every
posting that moves a foreign monetary balance moves its shadow by the same ref; a
settlement takes units out at their share of the carrying amount, and the cash against
that share is the exchange difference (21.28 / s30.10); a reporting date resets the
carrying amount to units x closing rate.

INTERNAL ONLY. Nothing here is a GL account, nothing is presented, and no report reads
it: a reader sees "Due to principals" and "Foreign exchange gains/(losses)", never the
machinery. Monetary items only - an asset bought in euros (PPE, a prepayment) stays at
its historical rate (21.23(b)) and has no shadow."""
import json
import os
import uuid
from decimal import Decimal

from ..ledger import fx
from .money import money

SHADOW_FILE = "shadow_fx.json"
FX_ACCOUNT = "Foreign exchange gains/(losses)"
ZERO = Decimal("0.00")


class ShadowCurrencyMixin:

    def _fx_shadow_path(self):
        return os.path.join(self._paths["books"], SHADOW_FILE)

    def _fx_shadow(self):
        if getattr(self, "_fx_shadow_book", None) is None:
            p = self._fx_shadow_path()
            self._fx_shadow_book = json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}
        return self._fx_shadow_book

    def _save_fx_shadow(self):
        from ..serial import write_json
        write_json(self._fx_shadow_path(), self._fx_shadow(), indent=1, default=str)

    @staticmethod
    def _fx_shadow_key(gl, ccy):
        return "%s|%s" % (gl, str(ccy).upper())

    def shadow_slot(self, gl, ccy):
        """(units, carrying) a GL line holds in `ccy` - (0, 0) when it holds none."""
        s = self._fx_shadow().get(self._fx_shadow_key(gl, ccy))
        return (Decimal(s["units"]), Decimal(s["carrying"])) if s else (ZERO, ZERO)

    def shadow_foreign_carrying(self, gl):
        """How much of a GL line's balance is foreign currency carried in the functional."""
        return sum((Decimal(s["carrying"]) for s in self._fx_shadow().values() if s["gl"] == gl),
                   ZERO)

    def shadow_move(self, gl, ccy, ref, units, carrying):
        """Move `units` (carried at `carrying`) into GL line `gl`, once per ref. Signed as
        the posting is: debit positive. A functional-currency move has no shadow."""
        ccy = str(ccy or "").upper()
        if not ccy or ccy == self._functional() or not ref:
            return False
        book = self._fx_shadow()
        key = self._fx_shadow_key(gl, ccy)
        s = book.setdefault(key, {"gl": gl, "currency": ccy, "units": "0", "carrying": "0",
                                  "moves": {}})
        if ref in s["moves"]:
            return False
        units, carrying = Decimal(str(units)), money(Decimal(str(carrying)))
        s["moves"][ref] = [str(units), str(carrying)]
        s["units"] = str(Decimal(s["units"]) + units)
        s["carrying"] = str(money(Decimal(s["carrying"]) + carrying))
        self._save_fx_shadow()
        return True

    def shadow_settle(self, gl, ccy, units, ref):
        """Take `units` (a positive amount, toward zero) out of the slot at their share of
        its carrying amount. -> (units_taken, carrying_taken), both signed as the slot, or
        None when the slot holds nothing on that side to settle."""
        u, c = self.shadow_slot(gl, ccy)
        units = abs(Decimal(str(units)))
        if not u or not units:
            return None
        take = min(units, abs(u))
        part_u = take if u > 0 else -take
        part_c = c if take == abs(u) else money(c * take / abs(u))
        self.shadow_move(gl, ccy, ref, -part_u, -part_c)
        return part_u, part_c

    def processor_conversion(self, conv, clr):
        """A processor turning one currency it holds into another, BEFORE paying out.

        Stripe holds no euro balance for a company without a euro account, so it converts
        the euros it collected into sterling (or an app store into dollars) and pays the
        result. Nothing reaches the bank for the conversion itself, so without this the
        euro units sit in the processor's shadow forever while the sterling payout finds
        too much in clearing.

        conv = {id, date, from_ccy, units, to_ccy, amount, rate?, fee_pct?}

          the units leave at their CARRYING amount (what the sales were booked at);
          what arrived is `amount` of `to_ccy` - in the functional currency at face, in
          another currency at the day's rate, and then carried in that currency's shadow;
          the processor's stated fee (units x rate - amount) is a processing cost, never
          an exchange loss; what is left over is the exchange difference (21.28 / s30.10).

        Idempotent by id. -> None when nothing was held to convert (the sale may still be
        waiting for its rate) - the conversion is then left for a later sync."""
        cid = "conversion:%s" % conv.get("id")
        done_path = os.path.join(self._paths["books"], "processor_conversions.json")
        done = {}
        if os.path.exists(done_path):
            with open(done_path, encoding="utf-8") as fh:
                done = json.load(fh)
        if cid in done:
            return None
        fc = self._functional()
        src, dst = str(conv["from_ccy"]).upper(), str(conv["to_ccy"]).upper()
        units = Decimal(str(conv["units"]))
        amount = Decimal(str(conv["amount"]))
        day = str(conv.get("date") or "")[:10]
        # the date is checked BEFORE the shadow moves: a refused date must leave nothing half done
        self.period_gate.require_source_date(day, "processor conversion %s" % conv.get("id"))
        took = self.shadow_settle(clr, src, units, cid)
        if took is None:
            return None
        took_u, carrying = took
        share = abs(took_u) / units if units else Decimal(1)
        arrived = money(amount * share)               # in the destination currency
        if dst == fc:
            value = arrived
        else:
            value, _r, _s = self.rates.convert(arrived, dst + fc, day)
            value = money(value)
            self.shadow_move(clr, dst, cid, arrived, value)
        # the fee the processor states, in the functional currency
        fee = Decimal("0")
        if conv.get("rate") and conv.get("fee_pct"):
            before_fee = money(abs(took_u) * Decimal(str(conv["rate"])))
            fee_dst = before_fee - arrived
            fee = fee_dst if dst == fc else money(fee_dst * value / arrived) if arrived else fee_dst
            fee = max(Decimal("0"), money(fee))
        diff = value + fee - carrying                  # >0: received more than carried
        legs = []
        if fee:
            legs.append(("Payment processing fees", fee, "dr"))
        if value - carrying:
            legs.append((clr, abs(value - carrying), "dr" if value > carrying else "cr"))
        if diff:
            legs.append((FX_ACCOUNT, abs(diff), "cr" if diff > 0 else "dr"))
        did = None
        if legs:
            did = uuid.uuid4().hex[:12]
            self.ledger.begin(did)
            self.ledger.post(day, "Processor conversion %s %s -> %s %s" % (src, abs(took_u), dst,
                                                                           arrived), *legs)
            self._log(decision_id=did, ref=cid, route="processor_conversion",
                      standard="IAS 21",
                      paragraph="IAS 21.28 / IFRS for SMEs 30.10 - units settled at their "
                                "carrying amount, the difference to profit or loss; the "
                                "processor's conversion fee is a cost of the sale",
                      detail="%s %s carried at %s converted to %s %s (%s); fee %s; "
                             "exchange %s" % (src, abs(took_u), carrying, dst, arrived,
                                              value, fee, diff))
        done[cid] = {"date": day, "decision": did}
        with open(done_path, "w", encoding="utf-8") as fh:
            json.dump(done, fh, indent=1)
        return {"units": str(abs(took_u)), "carrying": str(carrying), "value": str(value),
                "fee": str(fee), "exchange": str(diff)}

    def retranslate_shadow(self, as_of):
        """IAS 21.23(a) / s30.9(a) for every foreign monetary balance Pepper holds a shadow
        of: units at the closing rate, the difference to profit or loss. Idempotent.
        -> missing-rate messages (empty when every rate was known)."""
        fc, missing, rows = self._functional(), [], []
        for key, s in sorted(self._fx_shadow().items()):
            u, c = Decimal(s["units"]), Decimal(s["carrying"])
            if not u and not c:
                continue
            try:
                new, rate, source = self.rates.convert(abs(u), s["currency"] + fc, as_of)
            except fx.MissingRate as exc:
                missing.append(str(exc)[:160])
                continue
            new = new if u >= 0 else -new
            if new != c:
                rows.append((s, u, c, new, rate, source))
        if not rows:
            return missing
        did = uuid.uuid4().hex[:12]
        self.ledger.begin(did)
        for s, u, c, new, rate, source in rows:
            delta = new - c
            self.ledger.post(as_of, "IAS 21.23 retranslation %s @ %s" % (s["gl"], rate),
                             (s["gl"], abs(delta), "dr" if delta > 0 else "cr"),
                             (FX_ACCOUNT, abs(delta), "cr" if delta > 0 else "dr"))
            self.shadow_move(s["gl"], s["currency"], "retranslate:%s:%s" % (as_of, did), 0, delta)
        self._log(decision_id=did, ref=as_of, route="fx_retranslation", standard="IAS 21",
                  paragraph="IAS 21.23(a) / IFRS for SMEs 30.9(a) - foreign monetary balances "
                            "at the closing rate; the difference to profit or loss "
                            "(21.28 / 30.10)",
                  detail="; ".join("%s %s %s: %s -> %s @ %s (%s)"
                                   % (s["gl"], s["currency"], u, c, new, rate, source)
                                   for s, u, c, new, rate, source in rows)[:400])
        return missing
