"""The pattern clerk - suspense that clears itself once the pattern is known.

A bank statement never says what a payment is. It says the same thing on the same day of
every month for the same money, and that repetition is information: a standing order to
a landlord is rent; twenty-five identical direct debits are one arrangement, not
twenty-five mysteries. The founder's rule (2026-09-29): the engine has to read those
patterns, and a row that parked before the pattern was clear must be put right
RETROSPECTIVELY - suspense is a waiting room, not a destination.

WHAT A SERIES IS. The same charge on the same account: account + narrative with the
digits flattened (`_charge_key`). Every row is filed under its series as it arrives,
before any decision is taken, so no classification can feed back into the grouping.

WHEN A PARKED ROW IS CLEARED. When the OTHER members of its series have been posted -
by a detector, by the cost classifier, or by a person answering one of them - and they
all went to the same account. Then the parked member follows them, by a correcting entry
out of Suspense, dated in its own month if that month is still open.

WHEN IT IS NOT, and says nothing:
    * no sibling has been posted yet - there is nothing to follow
    * siblings disagree - the series is not one thing
    * the parked amount is far from what the series pays (a deposit, an arrears
      catch-up, a one-off) - same narrative, different substance

AND ONE POLICY CHANGE IS APPLIED RETROSPECTIVELY. Under the entry product's lease model
(IFRS for SMEs, Section 20.15) a payment for use is an expense as it falls due. Rows that
parked asking for lease TERMS - a question only full IFRS 16 needs - no longer have
anything to wait for, so they are expensed too.
"""
import uuid
from decimal import Decimal

from .money import ZERO, money

#: how far a parked amount may sit from its series' typical payment and still be the same
#: arrangement. Rent reviews and indexation move a payment by a few percent; a deposit or
#: an arrears catch-up is a multiple of it.
SERIES_TOLERANCE = Decimal("0.25")
LEASE_ACCOUNT = "Lease and rental costs"
_NOT_A_TREATMENT = ("Suspense", "Transfers in transit")


class PatternMixin:

    # ------------------------------------------------------------ the series index
    def _file_in_series(self, txns, charge_key):
        """Record which series every arriving row belongs to. Called on the normalised
        feed before any decision, beside the recurrence count it complements."""
        for t in txns:
            k = charge_key(t)
            if not k:
                continue
            members = self.series.setdefault(k, [])
            if t.bank_id not in members:
                members.append(t.bank_id)
        self._save("series", self.series)

    def _series_of(self):
        out = {}
        for k, members in (self.series or {}).items():
            for b in members:
                out[b] = k
        return out

    # ------------------------------------------------------------ what a row became
    def _treatment_index(self):
        """bank_id -> the account its decision actually posted the substance to.

        Read from the decision records, which carry each posting's own lines. The cash
        side (a statement account), Suspense and transit are never a treatment."""
        cash = set(getattr(self.ledger, "cash_gls", {}) or {})
        out = {}
        for d in self._decisions():
            ref, lines = d.get("ref"), d.get("journal") or []
            if not ref or not lines or d.get("route") in ("suspense",):
                continue
            accts = [a for a, _x, _s in lines
                     if a not in cash and a not in _NOT_A_TREATMENT
                     and self.ledger.coa.get(a) in ("expense", "income", "asset",
                                                    "liability")]
            if accts:
                # the latest decision on a row wins; its size travels with it, so the
                # series' typical payment never needs a second pass over the journal
                size = max(abs(Decimal(str(x))) for _a, x, _s in lines)
                out[ref] = (accts[0], money(size))
        return out

    # ------------------------------------------------------------ the sweep
    def clear_by_pattern(self):
        """Clear every parked row the pattern now explains. -> summary dict."""
        open_items = [(b, i) for b, i in (self.suspense or {}).items()
                      if (i or {}).get("state") == "open"]
        if not open_items:
            return {}
        series_of = self._series_of()
        treated = self._treatment_index()
        cleared = {"by_series": 0, "by_lease_policy": 0, "value": ZERO}
        for bank_id, item in open_items:
            amt = money(abs(Decimal(str(item.get("amount") or 0))))
            if amt <= ZERO:
                continue
            # 1. THE LEASE POLICY, retrospectively. The question was full IFRS 16's.
            if getattr(self.cfg, "lease_model", "sme_expense") == "sme_expense" and \
                    (item.get("needs") == "lease_terms" or "lease_terms" in
                     (item.get("missing") or [])):
                self._clear_one(bank_id, item, amt, LEASE_ACCOUNT,
                                standard="IFRS for SMEs",
                                paragraph="Section 20.15 - an operating lease payment is "
                                          "an expense as it falls due; the lease terms "
                                          "full IFRS 16 needed are not required",
                                why="lease policy: expensed under IFRS for SMEs")
                cleared["by_lease_policy"] += 1
                cleared["value"] += amt
                continue
            # 2. THE SERIES.
            key = series_of.get(bank_id)
            if not key:
                continue
            siblings = [b for b in self.series.get(key, []) if b != bank_id]
            by_acct = {}
            for b in siblings:
                t = treated.get(b)
                if t:
                    by_acct.setdefault(t[0], []).append(t[1])
            if len(by_acct) != 1:
                continue                    # nothing to follow, or the series disagrees
            acct, sizes = next(iter(by_acct.items()))
            members = sizes
            typical = sorted(sizes)[len(sizes) // 2]
            if typical is None or typical <= ZERO:
                continue
            if abs(amt - typical) > money(typical * SERIES_TOLERANCE):
                continue                    # same narrative, different substance
            self._clear_one(bank_id, item, amt, acct, standard="-",
                            paragraph="resolved by pattern: %d other payment(s) in the same "
                                      "series were posted to %s" % (len(members), acct),
                            why="pattern: %d sibling(s) -> %s" % (len(members), acct))
            cleared["by_series"] += 1
            cleared["value"] += amt
        if cleared["by_series"] or cleared["by_lease_policy"]:
            self._save("suspense", self.suspense)
            self._save("halts", self.halts)
        cleared["value"] = str(cleared["value"])
        return cleared

    def _clear_one(self, bank_id, item, amt, acct, *, standard, paragraph, why):
        """One correcting entry out of Suspense, attributed and dated in the open."""
        outflow = Decimal(str(item.get("amount") or 0)) < 0
        if acct not in self.ledger.coa:
            self.ledger.open_account(acct, "expense")
        day = self._open_date_for(item.get("date") or "")
        did = uuid.uuid4().hex[:12]
        self.ledger.begin(did, {"kind": "pattern",
                                "legs": [{"account_id": "", "ref": bank_id}]})
        if outflow:
            self.ledger.post(day, "RESOLVED BY PATTERN " + str(item.get("desc", ""))[:30],
                             (acct, amt, "dr"), ("Suspense", amt, "cr"))
        else:
            self.ledger.post(day, "RESOLVED BY PATTERN " + str(item.get("desc", ""))[:30],
                             ("Suspense", amt, "dr"), (acct, amt, "cr"))
        item["state"], item["resolved_as"] = "resolved", why
        self.halts.pop(bank_id, None)
        self._log(decision_id=did, ref=bank_id, route="suspense_resolved",
                  standard=standard, paragraph=paragraph[:160],
                  detail="%s -> %s (%s)" % (str(item.get("desc", ""))[:40], acct, why))
