"""IAS 21 / IFRS for SMEs Section 30 — foreign currency. Rates are DECLARED; a missing
rate is a halt.

THREE MOMENTS, THREE DIFFERENT RULES

  transaction date   IAS 21.21 / s30.7   record at the spot rate on the day
  settlement         IAS 21.28 / s30.10  the difference between then and now -> P&L
  reporting date     IAS 21.23 / s30.9   MONETARY items retranslate at closing rate -> P&L
                                         non-monetary at historical cost do NOT move

The third is the one a bank feed can never prompt you for: nothing arrives on the
statement to trigger it. It happens because the calendar moved, so it belongs to close.

WHAT IS MONETARY, AND WHY IT MATTERS

Monetary = a fixed or determinable number of currency units — cash, receivables,
payables, loans. Those retranslate. Non-monetary items measured at historical cost — PPE,
prepayments, inventory — stay at the rate on the day they were recognised (IAS 21.23(b)).
Retranslating PPE is a common and material error: it silently revalues the asset every
period with no revaluation policy behind it.

RATES ARE NEVER INFERRED

No rate for a date is a HALT. A model asked to estimate one would produce a plausible
number, and a plausible FX rate is indistinguishable from a real one in the accounts —
the reason every posting here carries the rate AND its source in its basis.

WHERE A RATE MAY COME FROM, strongest first:

  * the bank's own conversion — both legs of an FX purchase are on the statements, so
    the rate the business actually got is a fact, not a lookup (21.26: of several rates,
    the one the cash flows were settled at). Applied to THAT conversion only; see
    orchestrator/foreign.py.
  * a rate a person declared for that day (`put`).
  * the ECB euro foreign exchange reference rates, published every TARGET business day
    and crossed through the euro (tools/fx_rates.py downloads the history once).

A rate carries forward over a weekend or a holiday, and no further: MAX_AGE_DAYS - a rate
that approximates the actual one (21.22), never the stale average 21.22 warns against when
rates move significantly. The
first version rolled any earlier declaration forward without limit, so a single rate
declared in 2019 would have governed every transaction since.

A CURRENCY THAT CANNOT BE EXCHANGED (IAS 21.8A, 19A, A2-A17)

When a currency is not exchangeable, published rates for it stop being spot rates an
entity could actually transact at. The standard then requires an ESTIMATED spot rate and
disclosure of how it was made (21.57A). That estimate is a judgement for a person, so a
currency declared not exchangeable refuses every rate except one a person declared as an
estimate — never the published one, and never a guess.
"""
from .. import serial as sz
import csv
import json
import os
from datetime import date as _date, timedelta
from decimal import Decimal, ROUND_HALF_UP, InvalidOperation

ZERO = Decimal("0.00")
MAX_AGE_DAYS = 7          # Friday's rate governs the weekend; Easter is four days
RATE_PLACES = Decimal("0.00000001")

# Accounts whose balances retranslate (IAS 21.23(a)). Everything else is left alone.
MONETARY_PREFIXES = ("Bank", "Trade receivables", "Trade payables", "Loan",
                     "Credit card", "Accruals", "Other receivables", "Other payables")

#: Where tools/fx_rates.py leaves the ECB history, relative to a root's `the_mind`.
ECB_FILE = os.path.join("fx", "eurofxref-hist.csv")
ECB_SOURCE = "ECB euro reference rate"


def _m(x):
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _day(s):
    return _date.fromisoformat(str(s)[:10])


class MissingRate(LookupError):
    """No declared rate for this pair and date. Deliberately its own type so a caller
    cannot mistake it for 'the rate is 1.0' — which is what a plain None invites."""


class NotExchangeable(MissingRate):
    """The currency was declared not exchangeable (IAS 21.19A). Only a person's estimate
    of the spot rate, with its approach disclosed (21.57A), may be used."""


def load_ecb_csv(path):
    """{date: {ccy: units per ONE euro}} from the ECB's eurofxref-hist.csv."""
    table = {}
    if not path or not os.path.exists(path):
        return table
    with open(path, encoding="utf-8", newline="") as fh:
        rows = csv.reader(fh)
        head = next(rows, [])
        cols = [h.strip().upper() for h in head]
        for r in rows:
            if not r or not r[0].strip():
                continue
            day = r[0].strip()[:10]
            quotes = {"EUR": Decimal(1)}
            for c, v in zip(cols[1:], r[1:]):
                v = v.strip()
                if c and v and v.upper() != "N/A":
                    try:
                        quotes[c] = Decimal(v)
                    except InvalidOperation:
                        continue
            table[day] = quotes
    return table


class RateRegister:
    """Declared FX rates: (pair, date) -> rate, each with a source; plus, optionally, the
    ECB reference table. A pair "USDGBP" is GBP per ONE USD: amount_in_USD * rate."""

    def __init__(self, path=None, reference=None, max_age_days=MAX_AGE_DAYS):
        self.path, self.rates, self.max_age = path, {}, int(max_age_days)
        self.blocked = {}                    # ccy -> {"since", "why"} (IAS 21.19A)
        self._ref_path, self._ref = reference, None
        if path and os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                raw = json.load(fh)
            recs = raw.get("rates", []) if isinstance(raw, dict) else raw
            for rec in recs:
                self.rates[(rec["pair"].upper(), rec["date"][:10])] = rec
            for rec in (raw.get("not_exchangeable", []) if isinstance(raw, dict) else []):
                self.blocked[rec["currency"].upper()] = rec

    # ---------- declaring ----------------------------------------------------------
    def put(self, pair, date, rate, source, save=True, estimate=False):
        rec = {"pair": pair.upper(), "date": str(date)[:10], "rate": str(rate),
               "source": source}
        if estimate:
            rec["estimate"] = True
        self.rates[(rec["pair"], rec["date"])] = rec
        if save:
            self._save()
        return rec

    def declare_not_exchangeable(self, currency, since, why, save=True):
        """IAS 21.8A: the entity cannot obtain this currency for the purpose in question.
        From `since`, only a person's estimate of the spot rate is usable (21.19A)."""
        rec = {"currency": currency.upper(), "since": str(since)[:10], "why": why}
        self.blocked[rec["currency"]] = rec
        if save:
            self._save()
        return rec

    # ---------- reading ------------------------------------------------------------
    @property
    def reference(self):
        if self._ref is None:
            self._ref = load_ecb_csv(self._ref_path)
        return self._ref

    def has_reference(self):
        return bool(self.reference)

    def _blocked_for(self, pair, day):
        for ccy in (pair[:3], pair[3:]):
            b = self.blocked.get(ccy)
            if b and b["since"] <= day:
                return b
        return None

    def _declared(self, pair, day, estimates_only):
        """Latest declared rate for pair (or its inverse) on or before `day`, within the
        age limit. -> (date, rate, source) or None."""
        lo = str(_day(day) - timedelta(days=self.max_age))
        best = None
        inv = pair[3:] + pair[:3]
        for (p, d), rec in self.rates.items():
            if p not in (pair, inv) or not (lo <= d <= day):
                continue
            if estimates_only and not rec.get("estimate"):
                continue
            r = Decimal(rec["rate"])
            if r <= 0:
                continue
            if p == inv:
                r = (Decimal(1) / r).quantize(RATE_PLACES)
            if best is None or d > best[0]:
                best = (d, r, rec["source"])
        return best

    def _published(self, pair, day):
        """ECB cross through the euro, on or before `day` within the age limit."""
        ref = self.reference
        if not ref:
            return None
        base, quote = pair[:3], pair[3:]
        d = _day(day)
        for back in range(self.max_age + 1):
            q = ref.get(str(d - timedelta(days=back)))
            if q and base in q and quote in q and q[base] > 0:
                r = (q[quote] / q[base]).quantize(RATE_PLACES)
                return (str(d - timedelta(days=back)), r, ECB_SOURCE)
        return None

    def get(self, pair, date, on_or_before=True):
        """(rate, source), or MissingRate. A rate declared by a person for the exact day
        wins; otherwise the most recent of declared and published within MAX_AGE_DAYS
        (the declared one on a tie). Never invented and never extrapolated forward."""
        pair, day = pair.upper(), str(date)[:10]
        if pair[:3] == pair[3:]:
            return Decimal(1), "same currency"
        blocked = self._blocked_for(pair, day)
        if blocked:
            hit = self._declared(pair, day, estimates_only=True)
            if hit:
                return hit[1], "%s (estimated spot rate, IAS 21.19A)" % hit[2]
            raise NotExchangeable(
                "%s is declared not exchangeable since %s (%s) — IAS 21.19A requires an "
                "ESTIMATED spot rate for %s on %s, declared by a person with the approach "
                "used (21.57A); published rates are not used"
                % (blocked["currency"], blocked["since"], blocked["why"], pair, day))
        cands = []
        exact = self.rates.get((pair, day))
        if exact:
            return Decimal(exact["rate"]), exact["source"]
        if on_or_before:
            dec = self._declared(pair, day, estimates_only=False)
            pub = self._published(pair, day)
            cands = [c for c in (dec, pub) if c]
        if cands:
            # latest date wins; on a tie the person's declaration beats the table
            d, r, src = max(cands, key=lambda c: (c[0], c is dec))
            return r, (src if d == day else "%s (as at %s)" % (src, d))
        raise MissingRate("no declared rate for %s on %s (or in the %d days before) — "
                          "declare one; it will not be estimated"
                          % (pair, day, self.max_age))

    def convert(self, amount, pair, date):
        """(amount_in_quote_currency, rate, source)."""
        rate, source = self.get(pair, date)
        return _m(Decimal(str(amount)) * rate), rate, source

    def _save(self):
        if not self.path:
            return
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        sz.write_json(self.path, {"rates": list(self.rates.values()),
                                  "not_exchangeable": list(self.blocked.values())},
                      indent=1)


def is_monetary(account):
    """Prefix test — for CHART accounts only.

    Never for a registered bank account: once the sub-GL is the bank's own name ("Citi
    Checking"), no prefix identifies it, and a string test would quietly answer "not
    monetary" for cash. A registered account's answer comes from what it IS — units of
    currency held, IAS 21.16 — which `account_is_monetary` reads off the register."""
    return str(account).startswith(MONETARY_PREFIXES)


def account_is_monetary(account):
    """A registered bank/loan/card account is ALWAYS monetary — 21.16."""
    return getattr(account, "family", None) in ("asset", "liability")


def balance_as_of(ledger, gl, as_of):
    """The GL balance (dr positive) from entries dated on or before `as_of`.

    `ledger.balance` is the balance after EVERY entry, and a close for September run after
    October's rows are in would retranslate October's movements at September's rate."""
    end = str(as_of or "")[:10]
    tot = ZERO
    for d, _n, lines in ledger.journal:
        if end and str(d)[:10] > end:
            continue
        for acc, amt, side in lines:
            if acc == gl:
                v = Decimal(str(amt))
                tot += v if side == "dr" else -v
    return tot


def retranslate(ledger, register, accounts, as_of, functional="GBP", native=None):
    """IAS 21.23(a) / s30.9(a) close step: re-measure MONETARY balances held in a foreign
    currency at the closing rate.

    THE NATIVE BALANCE IS THE BANK'S, NOT THE LEDGER'S. The ledger holds each account in
    the FUNCTIONAL currency — every row was translated on the day it happened. What the
    closing rate multiplies is the number of foreign units actually held, and only the
    bank's own arithmetic knows that: `native(account) -> Decimal | None`, read from the
    balance history the feed built before any decision. The first version multiplied the
    GL balance — pounds already translated — by the rate a second time.

    Returns ([row dict], refused) — the caller posts the deltas. Non-monetary accounts
    are skipped by construction, so PPE bought at last year's rate stays at last year's
    rate. A missing rate raises: 'no movement' and 'we could not look' are different
    facts, and only one of them is an accounting answer."""
    from . import ias21
    functional = str(functional or "GBP").upper()
    out, refused = [], []
    for acc in sorted(accounts.accounts.values(), key=lambda a: a.account_id):
        ccy = str(getattr(acc, "currency", "") or functional).upper()
        carrying = balance_as_of(ledger, acc.gl, as_of) if acc.gl in ledger.coa else ZERO
        held = native(acc) if (native is not None and ccy != functional) else None
        # NOTHING HELD is skipped; UNKNOWN (None) is not - "cannot tell" must reach the
        # gate and block, never pass as zero
        if carrying == 0 and (ccy == functional or held == 0):
            continue
        # THE GATE DECIDES, not a prefix list. Foreign, monetary, and outstanding across
        # two rate moments — asked per balance, and its refusals returned rather than
        # dropped: a balance silently skipped cannot be told from one never looked at.
        v = ias21.assess(account=acc, as_of=as_of, functional=functional,
                         recognised_on=getattr(acc, "opened_on", "") or "1900-01-01",
                         monetary=account_is_monetary(acc))
        if v.state != ias21.APPLIES:
            refused.append((acc.gl, v.state, v.why, v.cite))
            continue
        if held is None:
            refused.append((acc.gl, ias21.INSUFFICIENT,
                            "the %s units held cannot be established — rows on this "
                            "account are held for want of a rate, so the books and the "
                            "bank disagree about what it holds" % ccy, "IAS 21.23(a)"))
            continue
        new, rate, source = register.convert(held, "%s%s" % (ccy, functional), as_of)
        delta = _m(new - carrying)
        if delta:
            out.append({"account_id": acc.account_id, "gl": acc.gl, "currency": ccy,
                        # money held FOR clients: the liability to them moves with it and
                        # the firm's P&L does not (orchestrator/client_money.py)
                        "contra": ("Client money payable"
                                   if getattr(acc, "subtype", "") == "client_money" else ""),
                        "native": _m(held), "carrying": carrying, "new": new,
                        "delta": delta, "rate": rate, "source": source})
    return out, refused
