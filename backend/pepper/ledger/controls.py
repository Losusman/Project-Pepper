"""THE ZERO-MODEL CONTROLS — arithmetic that needs no classifier and no labels.

WHY THESE, AND WHY NOW

Three corpus files were read by hand before anyone noticed that a 6.5m fixed-asset
register carried zero depreciation, that deferred revenue had 185 credits and no debits,
and that a rent-to-rent operator's balance sheet had no right-of-use assets at all. Every
one of those is ARITHMETIC. None needs a model, a label set, or an opinion about IFRS.

The existing invariants check that things TIE — control equals roll-up, debits equal
credits, chains intact. All of them passed on all three files, because a book can be
perfectly self-consistent and still say nothing happened after the first entry. These
checks are the other half: not "do the numbers agree" but "did the things that must
happen, happen".

THE DANGEROUS CASE IS THE ONE THAT LOOKS FILABLE

Nehby reported a net loss of 223,229 on revenue of 195,170 — a number a founder would
wince at and accept. It is the residue of four large errors running in opposite
directions: 6.5m capitalised with no depreciation, 3.5m of implausible credit interest,
9.6m in suspense, 4.3m of deferred revenue never released. A check on the bottom line
would rate that file BETTER than the one reporting a 19m loss on 254k of revenue, because
the second announces itself and the first does not.

So none of these look at the result. Each asks a question whose answer cannot be netted
away by another error somewhere else.
"""
from decimal import Decimal

from .. import domains as dom

ZERO = Decimal("0.00")


def _m(x):
    return Decimal(str(x)).quantize(Decimal("0.01"))


def _horizon(ctx):
    """THE BOOK'S OWN LATEST DATE, not the wall clock.

    Reading `today` made these controls depend on WHEN they were run: a fixture written
    in July passed in July and failed in September, with nothing about the books having
    changed. A control whose answer moves on its own is not a control. The last date in
    the journal is the book's horizon, and judging a book against its own timeline is
    both correct and deterministic."""
    latest = ""
    for e in _entries(ctx):
        d = str(e.get("date") or "")[:10]
        if d > latest:
            latest = d
    if latest:
        return latest
    import datetime
    return datetime.date.today().isoformat()


def _sig(text):
    """Vendor signature - the mesh's own normaliser, so one vendor is one key."""
    try:
        from ..mesh import vendor_mind as vm
        return vm.raw_signature(text or "")
    except Exception:
        return ""


def _entries(ctx):
    """The chained journal. `ctx` is the Pepper instance the registry passes in."""
    try:
        return ctx.journal_records()
    except Exception:
        return []


def _months_between(a, b):
    try:
        ya, ma = int(str(a)[:4]), int(str(a)[5:7])
        yb, mb = int(str(b)[:4]), int(str(b)[5:7])
        return (yb - ya) * 12 + (mb - ma)
    except (ValueError, IndexError):
        return 0


class Controls(dom.Domain):
    """Five questions with arithmetic answers. Each fired on all three corpus files."""

    name = "controls"
    waives = (dom.CHART, dom.ROUTES, dom.NOTED, dom.LIVENESS)

    #: suspense above this share of total assets stops being a queue and starts being
    #: the balance sheet. NCTech reached 74%.
    SUSPENSE_LIMIT = Decimal("0.10")
    #: a caption whose whole balance is one repeating vendor is a mis-route, not a caption
    CONCENTRATION_LIMIT = Decimal("0.95")
    CONCENTRATION_MIN_LINES = 5
    #: Captions that are single-purpose BY DEFINITION. Finance costs being 100% overdraft
    #: interest is what finance costs are; flagging it is noise that would train someone
    #: to ignore this check. The list is short and declared, not inferred.
    #: months a contract liability may sit before its release is overdue
    RELEASE_GRACE_MONTHS = 2
    #: a proportion needs a population - one parked row in a five-entry book is not one
    SUSPENSE_MIN_ITEMS = 10
    SINGLE_PURPOSE = ("Finance costs", "Interest expense", "Bank charges",
                      "Payment processing fees", "Depreciation", "Amortisation",
                      "Accrued interest", "Property taxes")

    def invariants(self, ctx):
        return [self._depreciation_ran(ctx),
                self._deferred_released(ctx),
                self._tax_payable_not_debit(ctx),
                self._no_single_vendor_caption(ctx),
                self._suspense_in_proportion(ctx),
                self._clearing_never_negative(ctx),
                self._postings_cite_a_recognition_basis(ctx)]

    # 1 ------------------------------------------------------------------
    def _depreciation_ran(self, ctx):
        """An asset older than one period must have been depreciated.

        Pure arithmetic off the register's OWN acquisition dates and lives — no judgement
        about whether the asset should have been capitalised, only that once it was, time
        passed. Nehby: 57 assets, 6,542,867 cost, 0.00 charged, 2,326,682 due."""
        held = list(ctx.assets.held()) if hasattr(ctx.assets, "held") else []
        as_of = getattr(ctx, "as_of", "") or __import__("datetime").date.today().isoformat()
        due, aged = ZERO, 0
        for a in held:
            life = int(getattr(a, "life_months", 0) or 0)
            n = _months_between(getattr(a, "acquired", ""), as_of) if as_of else 0
            if life > 0 and n > 0:
                aged += 1
                due += (Decimal(str(a.cost)) / life) * min(n, life)
        charged = _m(ctx.assets.total_depreciation(held_only=True)) \
            if hasattr(ctx.assets, "total_depreciation") else ZERO
        if not aged:
            return ("controls: depreciation has run", True, "no aged assets")
        ok = charged > 0
        return ("controls: depreciation has run", ok,
                "%d aged asset(s), %s charged, ~%s due on the register's own lives"
                % (aged, charged, _m(due)))

    # 2 ------------------------------------------------------------------
    def _deferred_released(self, ctx):
        """A contract liability with no debits was recognised and never satisfied.

        Deferring is half of IFRS 15. All three files credited it hundreds of times and
        debited it never — which is not a revenue engine, it is a parking engine."""
        as_of = getattr(ctx, "as_of", "") or _horizon(ctx)
        dr = cr = ZERO
        oldest = ""
        for e in _entries(ctx):
            for acct, amt, side in (e.get("lines") or []):
                if acct != "Deferred revenue":
                    continue
                v = Decimal(str(amt))
                if side == "dr":
                    dr += v
                else:
                    cr += v
                    day = str(e.get("date") or "")[:10]
                    if day and (not oldest or day < oldest):
                        oldest = day
        if cr == 0:
            return ("controls: deferred revenue releases", True, "none recognised")
        # AGE-GATED, exactly like the depreciation check. A liability recognised this
        # month is not overdue for release; one recognised eight months ago and never
        # touched is the defect. Without the gate this fires the instant anything
        # defers, which makes it noise rather than a control.
        if _months_between(oldest, as_of) < self.RELEASE_GRACE_MONTHS:
            return ("controls: deferred revenue releases", True,
                    "%s credited, oldest %s - within grace" % (_m(cr), oldest or "?"))
        return ("controls: deferred revenue releases", dr > 0,
                "%s credited since %s, %s released" % (_m(cr), oldest, _m(dr)))

    # 3 ------------------------------------------------------------------
    def _tax_payable_not_debit(self, ctx):
        """Paying tax that was never accrued leaves a liability in debit.

        A negative liability on the face of a balance sheet is not a small presentation
        problem: it says the entity is owed money by HMRC. All three files carried one,
        because settlements post and nothing ever raises the charge."""
        bal = _m(ctx.ledger.balance("Tax payable")) if "Tax payable" in ctx.ledger.coa \
            else ZERO
        # liabilities are credit-normal, so a POSITIVE balance here is the abnormal side
        return ("controls: tax payable is not in debit", bal <= 0,
                "%s%s" % (bal, " — settled without ever being accrued" if bal > 0 else ""))

    # 4 ------------------------------------------------------------------
    def _no_single_vendor_caption(self, ctx):
        """A caption that is one repeating vendor is a mis-route wearing a caption.

        Nehby's entire Research and development balance was Microsoft 365 subscriptions,
        21 lines, one vendor. The number is small; the signal is not — it says the caption
        was chosen by a lexical match on a single name."""
        # THE VENDOR, NOT THE ENGINE'S OWN WORDS. Keying on the narrative reported
        # "Interest expense is 100% MORTGAGE_INTEREST" - the engine quoting itself back.
        # The decision's `detail` carries the original bank description, which is the
        # only field here that a vendor actually wrote.
        detail = {}
        try:
            for d in ctx._decisions():
                if d.get("decision_id"):
                    detail.setdefault(d["decision_id"], d.get("detail") or "")
        except Exception:
            pass
        by_caption = {}
        for e in _entries(ctx):
            nar = (detail.get(e.get("did")) or e.get("narrative") or "").upper()
            for acct, amt, side in (e.get("lines") or []):
                if ctx.ledger.coa.get(acct) != "expense" or side != "dr":
                    continue
                slot = by_caption.setdefault(acct, {"total": ZERO, "by": {}, "n": 0})
                v = Decimal(str(amt))
                slot["total"] += v
                slot["n"] += 1
                # THE VENDOR SIGNATURE, not the first three words. "MICROSOFT*365
                # BC35LJ" and "MICROSOFT*365 KP81QR" are one vendor and 21 different
                # keys, which diluted the concentration to nothing and lost the true
                # positive this check was written for. `raw_signature` exists to strip
                # exactly these references.
                key = _sig(nar) or nar[:28]
                slot["by"][key] = slot["by"].get(key, ZERO) + v
        bad = []
        for acct, s in by_caption.items():
            if acct in self.SINGLE_PURPOSE:
                continue
            if s["n"] < self.CONCENTRATION_MIN_LINES or s["total"] <= 0:
                continue
            top, amt = max(s["by"].items(), key=lambda kv: kv[1])
            if amt / s["total"] >= self.CONCENTRATION_LIMIT:
                bad.append("%s is %.0f%% %s" % (acct, 100 * amt / s["total"], top))
        return ("controls: no caption is one vendor", not bad,
                "; ".join(bad[:3]) if bad else "clean")

    # 5 ------------------------------------------------------------------
    def _suspense_in_proportion(self, ctx):
        """Suspense is a queue. Past a point it is the balance sheet.

        NCTech: 22,999,555 of suspense against 31,216,053 of total assets — 74% of the
        position is "we do not know". The books tie perfectly and mean almost nothing."""
        susp = abs(_m(ctx.ledger.balance("Suspense"))) \
            if "Suspense" in ctx.ledger.coa else ZERO
        n_open = sum(1 for v in (getattr(ctx, "suspense", {}) or {}).values()
                     if isinstance(v, dict) and v.get("state") == "open")
        if n_open < self.SUSPENSE_MIN_ITEMS:
            return ("controls: suspense in proportion", True,
                    "%d open item(s) - too few to be a proportion" % n_open)
        # GROSS positive assets. Summing signed balances gave a NEGATIVE total on every
        # file - the bank controls carry credit balances - so the check reported "no
        # assets" on exactly the books it exists to judge. A denominator that vanishes
        # when things are worst is not a denominator.
        assets = sum((Decimal(str(ctx.ledger.balance(a)))
                      for a, k in ctx.ledger.coa.items()
                      if k == "asset" and Decimal(str(ctx.ledger.balance(a))) > 0), ZERO)
        if assets <= 0:
            return ("controls: suspense in proportion", susp == 0,
                    "%s in suspense, no positive assets to measure against" % susp)
        share = susp / assets
        return ("controls: suspense in proportion", share < self.SUSPENSE_LIMIT,
                "%s of %s total assets = %.1f%%" % (susp, _m(assets), 100 * share))

    # 6 ------------------------------------------------------------------
    def _clearing_never_negative(self, ctx):
        """A processor cannot pay out money it never took in.

        `Processor clearing` is what the processor still holds: gross charges in, fees and
        payouts out. A POSITIVE balance is ordinary — charges captured that have not been
        paid out yet, and payouts on their way. A NEGATIVE balance is not ordinary in any
        state of the world: it says more was settled out of clearing than ever entered it,
        which means a bank payout was recognised against charges the engine never saw.
        That is the exact shape of "the payout reconciliation is broken and the payouts are
        in suspense" — one defect, seen from two ends.

        `processors/base.py` already COMPUTES this balance and returns it as a string in a
        dict that nothing reads. The arithmetic existed; the assertion did not.

        The unmatched payouts are reported beside it, because the number a person needs in
        order to act on a negative clearing balance is which payouts are unaccounted for —
        and `in_transit` currently hides two different things: money genuinely on its way,
        and money the engine failed to match. They look identical, which is why the failure
        was invisible."""
        import io as _io
        import json as _json
        import os as _os
        accs = [a for a in ctx.ledger.coa if a.startswith("Processor clearing")
                or a.endswith("clearing")]
        bal = sum((Decimal(str(ctx.ledger.balance(a))) for a in accs), ZERO)
        unmatched, n = ZERO, 0
        try:
            path = _os.path.join(ctx._paths["books"], "processor_payouts.jsonl")
            with _io.open(path, encoding="utf-8") as fh:
                for line in fh:
                    if not line.strip():
                        continue
                    r = _json.loads(line)
                    if r.get("reconciliation_status") != "matched":
                        unmatched += Decimal(str(r.get("amount") or 0))
                        n += 1
        except (OSError, ValueError):
            pass
        note = "%s held" % _m(bal)
        if n:
            note += ", %d payout(s) unmatched totalling %s" % (n, _m(unmatched))
        if bal < 0:
            note += " — more settled out of clearing than ever entered it"
        return ("controls: processor clearing is never negative", bal >= 0, note)

    # 7 ------------------------------------------------------------------
    def _postings_cite_a_recognition_basis(self, ctx):
        """A posting justified only by a presentation paragraph has not been justified.

        920 decisions across four corpus companies cited IAS 1.103 — a rule about how to
        present expenses analysed by function — as their whole authority for recognising a
        cost. It came from a default argument, `(rec or {}).get("reason", "IAS 1.103")`, and
        it reads perfectly: an auditor scanning the column sees a real paragraph of a real
        standard beside every row.

        That is what makes it worth a control rather than a fix. The wrong citation was
        invisible precisely because it was well-formed, and the next placeholder anybody
        defaults will be too."""
        from ..recognition import citations as cit
        bad = {}
        for d in ctx._decisions():
            if not d.get("decision_id") or not d.get("journal"):
                continue                       # nothing posted under this decision
            ok, why = cit.justifies_a_posting(d.get("paragraph"))
            if not ok:
                bad[why] = bad.get(why, 0) + 1
        if not bad:
            return ("controls: postings cite a recognition basis", True, "clean")
        top = sorted(bad.items(), key=lambda kv: -kv[1])
        return ("controls: postings cite a recognition basis", False,
                "; ".join("%d x %s" % (n, w) for w, n in top[:3]))
