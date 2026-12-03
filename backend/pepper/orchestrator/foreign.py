"""FOREIGN CURRENCY AT THE BOUNDARY — IAS 21.21 / IFRS for SMEs s30.7.

A row on a sterling account in dollar books is a number of POUNDS. Every handler behind
the boundary — the transfer ladder, the resolver, the IAS 16 ladder, the stock book —
posts `txn.amount` straight into the ledger, so an untranslated row is booked as that
many dollars. Nothing downstream can notice: the entry balances, and the account it
lands on is real. It is the absence-looks-like-success failure in its purest form.

So the translation happens ONCE, here, before any decision, and nothing downstream has to
know currencies exist:

  * the feed's own arithmetic (feed control, balance history, recurrence, account
    shape) is recorded first, in the ACCOUNT'S currency — the bank's figures are the
    evidence and are never restated;
  * then each foreign row is translated at the spot rate on its date (21.21) and carries
    its native amount, currency, rate and the rate's source for the audit trail;
  * a CONVERSION — both legs of an FX purchase on two of the entity's own accounts —
    uses the rate the bank actually applied (21.26: where several rates exist, the one at
    which the cash flows were settled), so the
    two legs are equal in the functional currency and the transfer ladder pairs them
    like any other own-account movement. No gain or loss is invented on an exchange
    that happened at one instant (21.29 — see ledger/ias21.py);
  * a row with no rate is NOT posted. It is parked with a named question and the feed
    tie shows it outstanding. Booking it at 1.0, or at a model's estimate, would make
    the books balance around a number nobody declared.

At close, `fx_native_balance` supplies the units actually held, from the bank's own
balance history, and close_steps.fx_retranslate retranslates them (21.23(a))."""
import dataclasses
import json
import os
import uuid
from decimal import Decimal

from ..fer import transfers as tfr
from ..ledger import fx
from .money import money

ZERO = Decimal("0.00")
#: How far a conversion's implied rate may sit from the day's market rate. Bank retail
#: spreads run 0.5-3%; the reference rate is a daily fixing, not the bank's own. A pair
#: whose legs NAME each other gets a little more room than one only worded as an
#: exchange - but a named pair 19% off the market is not a conversion (it was 25%, and
#: a net-wage payment passed as one).
UNNAMED_BAND = Decimal("0.03")
NAMED_BAND = Decimal("0.06")
_FX_SHAPE = ("fx ", " fx", "exchange", "conversion", "convert", "currency")
FX_ACCOUNT = "Foreign exchange gains/(losses)"
#: books/<this>: written only by the first version of foreign processor clearing (2 Oct
#: 2026), which opened a visible "Processor clearing (EUR)" line. That is now the shadow
#: (shadow.py) and nothing writes this file; it is read so books made then still reopen.
CLEARING_FX_FILE = "processor_fx.json"


def clearing_accounts(books_dir):
    """{gl: "asset"} for the clearing lines a legacy processor_fx.json names. Read BEFORE
    the ledger replays its journal, which refuses a line naming an unknown account."""
    p = os.path.join(books_dir, CLEARING_FX_FILE)
    if not os.path.exists(p):
        return {}
    return dict((gl, "asset") for gl in json.load(open(p, encoding="utf-8")))


def _conversion_shaped(txn):
    """Does the narrative say money moved between accounts or currencies?"""
    low = " %s " % str(getattr(txn, "description", "") or "").lower()
    return any(w in low for w in tfr.TRANSFER_SHAPE + _FX_SHAPE)


class ForeignCurrencyMixin:

    def _functional(self):
        return str(getattr(self.cfg, "functional_currency", "") or "GBP").upper()

    def _currency_of(self, account_id):
        a = self.accounts.get(account_id) if account_id else None
        if a is None:
            return self._functional()
        return str(getattr(a, "currency", "") or self._functional()).upper()

    def _names_account(self, txn, account_id):
        """Does this row's narrative name that other account of ours?"""
        other = self.accounts.get(account_id)
        if other is None:
            return False
        hit = tfr.named_account(txn, self.accounts)
        if hit is not None and hit.account_id == account_id:
            return True
        words = [w for w in "".join(ch if ch.isalnum() else " "
                                    for ch in str(txn.description or "").lower()).split()]
        core = tfr.name_core(getattr(other, "name", "") or "")
        return len(core) >= 2 and sum(1 for t in core if tfr._token_seen(t, words)) >= 2

    # ---------- the boundary ------------------------------------------------------
    def _translate_foreign(self, rows, summary):
        """Translate every foreign-currency row into the functional currency.

        -> the rows that may proceed (parked ones removed). Rows on functional-currency
        accounts pass through untouched, so a single-currency business is unaffected."""
        fc = self._functional()
        foreign = [t for t in rows if t.account_id and self._currency_of(t.account_id) != fc]
        if not foreign:
            return rows
        home = [t for t in rows if t.account_id and self._currency_of(t.account_id) == fc]
        used, parked, n_conv = set(), set(), 0

        # 1. THE BANK'S OWN CONVERSIONS. The strongest evidence of a rate there is - and
        #    the most dangerous to get wrong, because a pair nets two rows into one
        #    movement: whatever is wrongly paired disappears from revenue or costs.
        #
        #    Three rules, each the answer to a way it went wrong (Beaver, January 2025: a
        #    Stripe payout paired with a funding leg, the funding leg's partner then taken
        #    by the next day, and that day's left with a net-wage payment at a rate 19% off
        #    the market - one bad pair cascading through a week):
        #
        #    EVERY LEG MUST LOOK LIKE ONE. A pair is a movement between two of the
        #    entity's own accounts, so BOTH rows must say so - each either names the other
        #    account or is worded as an exchange. "Named" used to be satisfied by EITHER
        #    row, so a sterling leg naming the dollar account made every dollar credit a
        #    candidate, Stripe payouts included; a payment to a person or to HMRC names
        #    neither and can never be a leg.
        #
        #    THE RATE MUST BE A RATE. The implied rate is held against the day's market
        #    rate: NAMED_BAND when both legs name each other, UNNAMED_BAND otherwise.
        #
        #    BEST PAIRS FIRST, ACROSS THE WHOLE BATCH. Every admissible pair is scored and
        #    the closest are taken first, each row once - not row by row in date order,
        #    where an early wrong pick takes a later row's true partner.
        cands, unnamed_by_f, named_seen = [], {}, set()
        for f in sorted(foreign, key=lambda t: (t.date, t.account_id, t.bank_id)):
            if not f.magnitude:
                continue
            ccy = self._currency_of(f.account_id)
            try:
                ref = self.rates.get(ccy + fc, f.date)[0]
            except fx.MissingRate:
                ref = None
            for c in home:
                if c.direction == f.direction or not c.magnitude:
                    continue
                if tfr._days(c.date, f.date) > tfr.MATCH_WINDOW_DAYS:
                    continue
                if not tfr._same_entity(self.accounts.get(c.account_id),
                                        self.accounts.get(f.account_id)):
                    continue
                f_names = self._names_account(f, c.account_id)
                c_names = self._names_account(c, f.account_id)
                if not ((f_names or _conversion_shaped(f)) and (c_names or _conversion_shaped(c))):
                    continue                 # one side is a third party's payment
                implied = c.magnitude / f.magnitude
                off = abs(implied / ref - 1) if ref else None
                named = f_names and c_names
                if named:
                    if off is not None and off > NAMED_BAND:
                        continue
                    named_seen.add(f.bank_id)
                elif off is None or off > UNNAMED_BAND:
                    # a rate-shaped coincidence is not a conversion: a dollar receipt and
                    # a sterling payment on one day would net away revenue AND a cost
                    continue
                else:
                    unnamed_by_f[f.bank_id] = unnamed_by_f.get(f.bank_id, 0) + 1
                score = (0 if named else 1, off if off is not None else ZERO,
                         tfr._days(c.date, f.date))
                cands.append((score, f.date, f.bank_id, c.bank_id, f, c, implied, named))
        cands.sort(key=lambda x: x[:4])
        done_f = set()
        for _s, _d, _fb, _cb, f, c, implied, named in cands:
            if f.bank_id in done_f or c.bank_id in used:
                continue
            if not named and f.bank_id not in named_seen and unnamed_by_f.get(f.bank_id, 0) > 1:
                continue                     # ambiguous: two candidates, neither named
            ccy = self._currency_of(f.account_id)
            used.add(c.bank_id)
            done_f.add(f.bank_id)
            n_conv += 1
            self._stamp(f, c.magnitude, ccy, implied.quantize(fx.RATE_PLACES),
                        "the bank's own conversion (paired with %s on %s%s)"
                        % (c.bank_id, c.date, ", named" if named else ""),
                        "IAS 21.21/21.26 / s30.7 - the rate at which the exchange was actually settled")

        # 2. EVERYTHING ELSE, at the spot rate on the day.
        for f in foreign:
            if getattr(f, "native_amount", None) is not None:
                continue
            ccy = self._currency_of(f.account_id)
            try:
                functional, rate, source = self.rates.convert(f.magnitude, ccy + fc, f.date)
            except fx.MissingRate as exc:
                parked.add(f.bank_id)
                self._park_for_rate(f, ccy, fc, exc)
                continue
            self._stamp(f, functional, ccy, rate, source,
                        "IAS 21.21 / s30.7 - spot rate at the date of the transaction")

        self._save("feed_control", self.feed_control)
        summary["fx_translated"] = summary.get("fx_translated", 0) + len(foreign) - len(parked)
        if n_conv:
            summary["fx_conversions"] = summary.get("fx_conversions", 0) + n_conv
        if parked:
            summary["fx_rate_missing"] = summary.get("fx_rate_missing", 0) + len(parked)
        return [t for t in rows if t.bank_id not in parked]

    def _stamp(self, t, functional_magnitude, ccy, rate, source, basis):
        native = t.amount
        t.native_amount, t.currency = native, ccy
        t.fx_rate, t.fx_source, t.fx_basis = str(rate), source, basis
        t.amount = money(functional_magnitude) * (-1 if native < 0 else 1)
        slot = self.feed_control.get(t.account_id)
        if slot is not None:
            slot["currency"] = ccy
            slot["sum_functional"] = str(money(Decimal(slot.get("sum_functional") or "0")
                                               + t.amount))
            slot["rows_translated"] = int(slot.get("rows_translated") or 0) + 1
        if t.bank_id not in self.processed:
            with open(self._fx_log_path(), "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"bank_id": t.bank_id, "account_id": t.account_id,
                                     "date": t.date, "currency": ccy,
                                     "native": str(native), "rate": str(rate),
                                     "functional": str(t.amount),
                                     "functional_currency": self._functional(),
                                     "source": source, "basis": basis}) + "\n")

    def _fx_log_path(self):
        return os.path.join(os.path.dirname(self._paths["feed_control"]),
                            "fx_translations.jsonl")

    # ---------- rows held for a rate ------------------------------------------------
    def _held_path(self):
        return os.path.join(os.path.dirname(self._paths["feed_control"]), "fx_held.json")

    @property
    def fx_held(self):
        """bank_id -> the held row, as the bank wrote it. Persisted, because the feed is
        counted once on arrival: re-ingesting the file to retry would count it twice."""
        if getattr(self, "_fx_held", None) is None:
            p = self._held_path()
            self._fx_held = json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}
        return self._fx_held

    def fx_held_count(self, account_id, as_of=""):
        return sum(1 for r in self.fx_held.values() if r.get("account_id") == account_id
                   and (not as_of or str(r.get("date"))[:10] <= str(as_of)[:10]))

    def _save_held(self):
        from ..serial import write_json
        write_json(self._held_path(), self.fx_held, indent=1, default=str)

    def retry_fx_held(self):
        """Translate and post the rows that were waiting for a rate, now that one may have
        been declared. -> {"posted": n, "still_held": n}. The same boundary, the same
        handlers: a held row is an ordinary row that arrived before its rate did."""
        from ..fer.normalizer import Txn
        posted = 0
        for bid, rec in sorted(self.fx_held.items(), key=lambda kv: kv[1].get("date", "")):
            if bid in self.processed:
                self.fx_held.pop(bid, None)
                continue
            d = dict(rec)
            d["amount"] = Decimal(str(d["amount"]))
            if d.get("balance_after") not in (None, ""):
                d["balance_after"] = Decimal(str(d["balance_after"]))
            t = Txn(**{k: v for k, v in d.items() if k in Txn.__dataclass_fields__})
            ccy, fc = self._currency_of(t.account_id), self._functional()
            try:
                functional, rate, source = self.rates.convert(t.magnitude, ccy + fc, t.date)
            except fx.MissingRate:
                continue
            self._stamp(t, functional, ccy, rate, source,
                        "IAS 21.21 / s30.7 - spot rate at the date of the transaction")
            self.fx_held.pop(bid, None)
            self._process_txn(t)
            self.processed.add(bid)
            posted += 1
        self._save("feed_control", self.feed_control)
        self._save("processed", sorted(self.processed))
        self._save_held()
        return {"posted": posted, "still_held": len(self.fx_held)}

    def _park_for_rate(self, t, ccy, fc, exc):
        """Not posted, not processed - held, with the question, until `retry_fx_held`."""
        rec = dataclasses.asdict(t)
        rec["amount"], rec["balance_after"] = str(t.amount), (
            None if t.balance_after is None else str(t.balance_after))
        self.fx_held[t.bank_id] = rec
        self._save_held()
        self._flag(t.bank_id, ccy + fc, "fx_rate_missing",
                   "%s %s on %s not translated: %s" % (ccy, t.magnitude, t.date, exc),
                   t.magnitude)
        self._todo("fx_rate", ccy + fc,
                   "Declare the %s to %s exchange rate for the dates listed. Pepper never "
                   "estimates a rate (IAS 21.21); these rows are held until it is known."
                   % (ccy, fc), amount=t.magnitude, when=t.date)

    # ---------- foreign payables and receivables ----------------------------------
    def _native_for(self, txn, item):
        """The foreign amount a bank row pays against a foreign item - only when the row
        left an account in that same currency; otherwise None (the whole amount owed)."""
        if not getattr(item, "currency", ""):
            return None
        if getattr(txn, "currency", "") and txn.currency == item.currency \
                and getattr(txn, "native_amount", None) is not None:
            return abs(Decimal(str(txn.native_amount)))
        return None

    def retranslate_open_items(self, as_of):
        """IAS 21.23(a) for open foreign payables and receivables at a reporting date.
        -> list of missing-rate messages (empty when every rate was known)."""
        fc, missing = self._functional(), []

        def rate_for(ccy):
            return self.rates.get(ccy + fc, as_of)[0]

        foreign = {i.currency for i in self.sub.items
                   if i.currency and i.status in ("OPEN", "PARTIALLY_SETTLED")}
        for ccy in sorted(foreign):
            try:
                rate_for(ccy)
            except fx.MissingRate as exc:
                missing.append(str(exc)[:160])
        if missing:
            return missing
        did = uuid.uuid4().hex[:12]
        self.ledger.begin(did)
        rows = self.sub.retranslate(self.ledger, rate_for, as_of)
        if rows:
            self._log(decision_id=did, ref=as_of, route="fx_retranslation",
                      standard="IAS 21", paragraph="IAS 21.23(a) / IFRS for SMEs 30.9(a) - "
                      "open foreign payables and receivables at the closing rate; the "
                      "difference to profit or loss (21.28 / 30.10)",
                      detail="%d open item(s) retranslated: %s" % (
                          len(rows), "; ".join("%s %s %s -> %s" % (r["invoice"] or r["item"],
                                                                   r["currency"], r["native"],
                                                                   r["new"])
                                               for r in rows[:6])))
        return []

    # ---------- the opening position and the close --------------------------------
    def _opening_in_functional(self, account, amount, as_of):
        """(functional amount, note) for a brought-forward balance, or MissingRate.

        A foreign balance brought forward is a monetary item that was retranslated at the
        previous reporting date, so its carrying amount IS the closing rate of that date —
        the rate on the day the books open."""
        fc, ccy = self._functional(), self._currency_of(account.account_id)
        if ccy == fc:
            return amount, ""
        value, rate, source = self.rates.convert(amount, ccy + fc, as_of)
        return value, "%s %s %s @ %s (%s)" % (account.account_id, ccy, amount, rate, source)

    def fx_native_balance(self, account, as_of):
        """Units of the account's own currency held at `as_of`, from the BANK'S balance
        history — never from the ledger, which holds them translated."""
        end = str(as_of or "")[:10]
        if self.fx_held_count(account.account_id, end):
            # rows the bank shows but the books do not: multiplying the bank's balance
            # by a rate would book their value as an exchange difference
            return None
        series = self.balances.series(account.account_id)
        if series:
            held = None
            for d, bal in series:
                if str(d) <= end:
                    held = bal
            return held if held is not None else ZERO
        opened = next((d.get("ref") for d in self._decisions()
                       if d.get("route") == "opening_balance"), "")
        if opened and str(opened)[:10] <= end:
            return Decimal(str(account.opening_balance or 0))
        return ZERO

    # ---------- what a processor holds in a foreign currency -----------------------
    #
    # A EUR charge taken by Stripe EU is a number of EUROS the processor owes the entity
    # until it pays them out: a monetary item (IAS 21.16 / s30.9). Parking those charges
    # "until IAS 21 is built" left their payouts with nothing to settle, and every euro
    # payout fell through to Deferred revenue that no schedule ever releases - 2.99m at
    # Oslo and 2.70m at Palermo in one quarter.
    #
    # So the charge is recorded at the spot rate on its date (21.21 / s30.7) in the
    # processor's ordinary clearing line, and its euros are noted in the shadow
    # (shadow.py); the payout settles those units at their share of the carrying amount
    # and the difference to the cash received is an exchange difference (21.28 / s30.10).

    def foreign_payout_legs(self, txn, clr):
        """-> (legs, note) for a payout that arrived in a foreign currency against what the
        processor holds in that currency, or None (not foreign, or nothing held).

        Units paid beyond what is held are money for charges the engine has not seen -
        the caller's contract-liability rule, in proportion, exactly as for a domestic
        payout."""
        ccy = str(getattr(txn, "currency", "") or "").upper()
        if not ccy or ccy == self._functional() or getattr(txn, "native_amount", None) is None:
            return None
        held_u, held_c = self.shadow_slot(clr, ccy)
        if held_u <= 0 or held_c <= 0:
            return None
        units = abs(Decimal(str(txn.native_amount)))
        took_u, carrying = self.shadow_settle(clr, ccy, units, "payout:%s" % txn.bank_id)
        cash = txn.magnitude if took_u == units else money(txn.magnitude * took_u / units)
        diff = cash - carrying
        legs = [(self.bank_gl(txn), txn.magnitude, "dr"), (clr, carrying, "cr")]
        if diff:
            legs.append((FX_ACCOUNT, abs(diff), "cr" if diff > 0 else "dr"))
        if txn.magnitude - cash:
            legs.append(("Deferred revenue", txn.magnitude - cash, "cr"))
        return legs, ("%s %s settled at carrying %s; received %s; exchange %s %s "
                      "(IAS 21.28 / s30.10)" % (ccy, took_u, carrying, cash,
                                                "gain" if diff > 0 else "loss", abs(diff)))
