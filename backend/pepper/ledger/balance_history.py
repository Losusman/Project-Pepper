"""What each bank account was worth, day by day, according to the FEED.

WHY THIS EXISTS AS ITS OWN THING

`interest_check` re-derives a charge from the rate the bank printed and the balance the
account stood at. It needs a balance history. The pipeline had one - and rebuilt it from
scratch on every ingest:

    self._balance_series[aid] = series          # assignment, once per PERIOD

The runner ingests one period at a time, so every month that history was thrown away and
walked again from the ORIGINAL opening balance over that month's rows alone. A facility
that opened 2,415,164.97 drawn and stayed drawn all year was presented, every single
month, as opening-plus-one-month. The arithmetic was handed a fabricated past, correctly
declined to tie against it, and emitted `arith:interest-ties` exactly ZERO times across a
29,629-entry run. Not broken - starved. The same defect `recurrence` had, in the file
next door, fixed there and walked past here.

A SECOND STATEMENT CONTINUES AN ACCOUNT. IT DOES NOT REPLACE IT.

So the history is cumulative and persisted, and it stores MOVEMENTS rather than points.
Storing the derived points would make a backdated row a repair job; storing movements
makes it a re-sort. Keyed by `bank_id`, which gives four properties at once:

  APPLIED ONCE     a row that arrives twice - a re-run, an overlapping statement, a
                   restart mid-period - overwrites its own key and moves the balance
                   once. Not "usually once": the key IS the identity.
  RESTART-SAFE     the file is the whole state. A killed run resumes from what it wrote.
  BACKDATED-SAFE   a row posted late sorts by its own date on rebuild, not by the order
                   it happened to arrive in.
  EXCLUDABLE       the caller can drop one row by id, which is how an interest charge is
                   kept out of the window it is being explained by.

RECONSTRUCTED IS NOT PRINTED

`printed` is tracked per account and is true only where a dialect actually carried
`balance_after`. It is not decoration: it decides whether a tie earns `arith:`
(STRUCTURAL - the bank's rate against the bank's own printed position) or `consistency:`
(PATTERN - the feed agreeing with the feed). Where both exist the two are RECONCILED and
any break is recorded, because a reconstruction that disagrees with the bank's own
printed figure is a fact about the books worth more than either number alone.
"""
import json
import os
from decimal import Decimal, InvalidOperation

from ..serial import write_json

ZERO = Decimal("0.00")


def _dec(v, default=ZERO):
    try:
        return Decimal(str(v))
    except (InvalidOperation, TypeError, ValueError):
        return default


def _iso(v):
    """A sortable yyyy-mm-dd, or "" when the row carries nothing usable."""
    s = str(v or "")[:10]
    return s if len(s) == 10 and s[4] == "-" and s[7] == "-" else ""


class BalanceHistory:
    """Cumulative, persisted, one file per entity."""

    def __init__(self, path):
        self.path = path
        self.state = {}
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                self.state = json.load(fh) or {}
        self._dirty = False

    # ---------- declaring the anchor ----------------------------------------------
    def declare(self, account_id, opening, opening_date):
        """The opening position, TIED TO A DATE.

        An opening balance without a date is not a position, it is a number: walking
        movements onto it silently assumes it was true before the first of them, and if a
        backdated row then lands earlier the whole series is wrong by that amount with
        nothing to notice it. The date is stored so `series` can refuse to count
        movements that precede the position they are being added to.

        The VALUE is declared once and never moved: onboarding states it, a second ingest
        must not silently restate it, and a disagreement is recorded rather than applied.

        The DATE may only ever move EARLIER. A later batch can carry a row that predates
        everything seen so far, and when it does, the opening position must predate that
        row too - otherwise `series` drops it as "before the opening" and the whole
        history is short by that amount with nothing to notice."""
        if not account_id:
            return
        rec = self.state.setdefault(account_id, {})
        rec.setdefault("moves", {})
        rec.setdefault("printed", 0)
        day = _iso(opening_date)
        if "opening" not in rec:
            rec["opening"] = str(_dec(opening))
            rec["opening_date"] = day
            self._dirty = True
            return
        if _dec(opening) != _dec(rec["opening"]):
            # NOT APPLIED. Two onboardings disagreeing about where an account started is
            # a question for a person, not a number to overwrite on the way past.
            rec.setdefault("disputed_openings", [])
            entry = str(_dec(opening))
            if entry not in rec["disputed_openings"]:
                rec["disputed_openings"].append(entry)
                self._dirty = True
        if day and (not rec.get("opening_date") or day < rec["opening_date"]):
            rec["opening_date"] = day
            self._dirty = True

    # ---------- recording what the feed said ---------------------------------------
    def apply(self, txns):
        """Record movements. Idempotent per `bank_id`.

        Called on the NORMALISED feed before any decision is taken, for the same reason
        the feed control is: the clerk may read only what the bank wrote. A balance
        series built from the ledger would be the engine checking its own homework."""
        for t in txns:
            aid = getattr(t, "account_id", "") or ""
            bid = getattr(t, "bank_id", "") or ""
            day = _iso(getattr(t, "date", ""))
            if not aid or not bid or not day:
                continue
            rec = self.state.setdefault(aid, {"opening": "0", "opening_date": "",
                                              "moves": {}, "printed": 0})
            moves = rec.setdefault("moves", {})
            bal = getattr(t, "balance_after", None)
            entry = [day, str(_dec(getattr(t, "amount", 0))),
                     (str(_dec(bal)) if bal is not None else None)]
            if moves.get(bid) != entry:
                if bid not in moves and entry[2] is not None:
                    rec["printed"] = (rec.get("printed") or 0) + 1
                moves[bid] = entry
                self._dirty = True

    # ---------- reading it back ----------------------------------------------------
    def series(self, account_id, exclude=None):
        """[(date, balance)] ascending, ledger sign convention, negative = overdrawn.

        `exclude` is a bank_id to leave out - the charge being explained, kept out of the
        window it is being explained by. The time-weighting already gives a period-end
        charge zero days of weight, but relying on that would be relying on the bank
        posting interest on the last day of the period; one that posts on the 1st of the
        following month would sit INSIDE the next window with real weight."""
        from datetime import date as _date
        rec = self.state.get(account_id or "")
        if not rec:
            return []

        def _d(s):
            y, m, dd = (int(x) for x in s.split("-"))
            return _date(y, m, dd)

        opening = _dec(rec.get("opening"))
        odate = rec.get("opening_date") or ""
        rows = [(day, _dec(amt))
                for bid, (day, amt, _p) in (rec.get("moves") or {}).items()
                if bid != exclude]
        # IN ORDER, BY THE DATE THE MOVEMENT HAPPENED. The dict is insertion-ordered by
        # arrival, which is not the same thing the moment one row is backdated.
        rows.sort(key=lambda r: r[0])
        out = []
        run = opening
        if odate:
            out.append((_d(odate), run))
        for day, amt in rows:
            # A MOVEMENT BEFORE THE DECLARED OPENING cannot be added to it: the opening
            # already includes everything up to its own date. Counting it twice is how a
            # reconstruction silently drifts.
            if odate and day <= odate:
                continue
            run += amt
            out.append((_d(day), run))
        return out

    def is_printed(self, account_id):
        """Did the bank print running balances here, or did we walk them ourselves?"""
        return bool((self.state.get(account_id or "") or {}).get("printed"))

    def reconcile(self, account_id):
        """Where the bank PRINTED a balance, does our walk agree with it?

        Returns the breaks, never a silent pass - a reconstruction that disagrees with
        the bank's own figure is a fact worth more than either number on its own. Empty
        where the bank printed nothing, which is honest: nothing to reconcile against is
        not the same as reconciled."""
        rec = self.state.get(account_id or "")
        if not rec:
            return []
        moves = rec.get("moves") or {}
        printed = sorted(((day, bid, _dec(p))
                          for bid, (day, _a, p) in moves.items() if p is not None),
                         key=lambda r: r[0])
        if not printed:
            return []
        odate = rec.get("opening_date") or ""
        run = _dec(rec.get("opening"))
        walked = {}
        for day, amt in sorted(((d, _dec(a)) for d, a, _p in moves.values()),
                               key=lambda r: r[0]):
            if odate and day <= odate:
                continue
            run += amt
            walked[day] = run
        breaks = []
        for day, bid, p in printed:
            w = walked.get(day)
            if w is not None and abs(w - p) > Decimal("0.01"):
                breaks.append({"account_id": account_id, "date": day, "bank_id": bid,
                               "printed": str(p), "reconstructed": str(w),
                               "difference": str(w - p)})
        return breaks

    def accounts(self):
        return list(self.state)

    # ---------- persistence --------------------------------------------------------
    def flush(self):
        if self._dirty:
            write_json(self.path, self.state, indent=1, default=str)
            self._dirty = False
