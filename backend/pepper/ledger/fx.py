"""IAS 21 — foreign currency. Rates are DECLARED; a missing rate is a halt.

THREE MOMENTS, THREE DIFFERENT RULES

  transaction date   IAS 21.21  record at the spot rate on the day
  settlement         IAS 21.28  the difference between then and now is REALISED -> P&L
  reporting date     IAS 21.23  MONETARY items retranslate at closing rate -> P&L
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
"""
import json
import os
from decimal import Decimal, ROUND_HALF_UP

# Accounts whose balances retranslate (IAS 21.23(a)). Everything else is left alone.
MONETARY_PREFIXES = ("Bank", "Trade receivables", "Trade payables", "Loan",
                     "Credit card", "Accruals", "Other receivables", "Other payables")


def _m(x):
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class MissingRate(LookupError):
    """No declared rate for this pair and date. Deliberately its own type so a caller
    cannot mistake it for 'the rate is 1.0' — which is what a plain None invites."""


class RateRegister:
    """Declared FX rates: (pair, date) -> rate, each with a source."""

    def __init__(self, path=None):
        self.path, self.rates = path, {}
        if path and os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                for rec in json.load(fh):
                    self.rates[(rec["pair"].upper(), rec["date"][:10])] = rec

    def put(self, pair, date, rate, source, save=True):
        rec = {"pair": pair.upper(), "date": date[:10], "rate": str(rate),
               "source": source}
        self.rates[(rec["pair"], rec["date"])] = rec
        if save:
            self._save()
        return rec

    def get(self, pair, date, on_or_before=True):
        """The declared rate, or MissingRate. Falls back to the most recent EARLIER
        declaration when `on_or_before` — a rate published on Friday still governs
        Saturday — but never invents one and never extrapolates forward."""
        pair, date = pair.upper(), str(date)[:10]
        hit = self.rates.get((pair, date))
        if hit:
            return Decimal(hit["rate"]), hit["source"]
        if on_or_before:
            earlier = [r for (p, d), r in self.rates.items() if p == pair and d <= date]
            if earlier:
                best = max(earlier, key=lambda r: r["date"])
                return Decimal(best["rate"]), best["source"] + " (as at %s)" % best["date"]
        raise MissingRate("no declared rate for %s on %s — declare one; it will not be "
                          "estimated" % (pair, date))

    def convert(self, amount, pair, date):
        """(amount_in_presentation_currency, rate, source)."""
        rate, source = self.get(pair, date)
        return _m(Decimal(str(amount)) * rate), rate, source

    def _save(self):
        if not self.path:
            return
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as fh:
            json.dump(list(self.rates.values()), fh, indent=1)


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


def retranslate(ledger, register, accounts, as_of, presentation="GBP"):
    """IAS 21.23(a) close step: re-measure MONETARY balances held in a foreign currency.

    Returns [(gl, native_balance, old_carrying, new_carrying, delta, rate, source)] —
    the caller posts the deltas. Non-monetary accounts are skipped by construction, so
    PPE bought at last year's rate stays at last year's rate.

    A missing rate raises rather than returning zero: 'no movement' and 'we could not
    look' are different facts, and only one of them is an accounting answer."""
    from . import ias21
    out, refused = [], []
    for acc in accounts.accounts.values():
        bal = ledger.balance(acc.gl) if acc.gl in ledger.coa else ZERO
        if bal == 0:
            continue
        # THE GATE DECIDES, not this function's own prefix list.
        #
        # `is_monetary` is a string test on an account name and it was the only thing
        # standing between PPE and a retranslation. IAS 21 is a judgement — foreign,
        # monetary, and outstanding across two rate moments — so it is asked, per balance,
        # and its refusals are returned rather than dropped. A balance silently skipped
        # cannot be told from one that was never looked at.
        v = ias21.assess(account=acc, as_of=as_of, functional=presentation,
                         recognised_on=getattr(acc, "opened_on", "") or "1900-01-01",
                         monetary=account_is_monetary(acc))
        if v.state != ias21.APPLIES:
            refused.append((acc.gl, v.state, v.why, v.cite))
            continue
        pair = "%s%s" % (acc.currency, presentation)
        new_carrying, rate, source = register.convert(bal, pair, as_of)
        delta = _m(new_carrying - bal)
        if delta:
            out.append((acc.gl, bal, bal, new_carrying, delta, rate, source))
    return out, refused
