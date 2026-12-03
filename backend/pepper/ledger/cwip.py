"""Capital work in progress — an Open Item Register for assets that do not exist yet.

The engine's PP&E path was Bank -> Capitalise -> Depreciate, which is right for a
machine that arrives working and wrong for everything that gets BUILT. A warehouse is
sand, blocks, an architect's fee and forty invoices from a builders' merchant, none of
which is an asset. They are cost accumulating toward one.

IAS 16.55 is the reason this module exists: depreciation begins when the asset is
AVAILABLE FOR USE, not when the money leaves. Cost that arrives before that date has
nowhere correct to go under the old path, so it was either capitalised and depreciated
too early, or expensed and never recovered.

MODELLED ON THE SUBLEDGER, FOR THE SAME REASON

The GL "Capital work in progress" control account is NEVER posted from outside. It is a
live roll-up of open projects, and the pipeline ASSERTS the GL equals the roll-up to the
penny. A project register that can drift from the ledger is a second set of books.

THE DANGEROUS DIRECTION IS THE CLOSE, NOT THE OPEN

Detection gets the attention; the close is what gets audited. A project left open past
the date its asset became usable means depreciation never started — understated
expense and overstated assets, every period, compounding, with nothing raising an
error and nothing failing to balance. The books simply drift.

So this module treats an open project as a LIABILITY OF ATTENTION, exactly as the
subledger treats an unsettled invoice:

    * ageing() reports every open project and its days since last activity, because
      spend that stopped weeks ago is the signal that something finished and nobody
      said so;
    * stale projects are surfaced at close, not buried in a report nobody opens;
    * CWIP is never depreciated while open — asserted, not assumed.

COMPONENTS ARE CARRIED FROM THE START

A building closes into a structure (25y), a roof (20y) and plant (10y) — IAS 16.43
requires each significant part to be depreciated separately. That breakdown has to be
captured AS COST ACCUMULATES; reconstructing it later means going back through two
hundred invoices asking which part of the building each one paid for, which nobody can
answer. So every attachment may name a component, and a project that names none simply
closes into a single one. The capability costs little now and cannot be retrofitted.
"""
import json
import os
import uuid
from dataclasses import dataclass, field, asdict
from datetime import date
from decimal import Decimal

ZERO = Decimal("0.00")


def normalise_name(s):
    """Upper case, punctuation to spaces, one space between words."""
    import re
    return " ".join(re.sub(r"[^A-Za-z0-9]+", " ", str(s or "")).upper().split())


CONTROL_ACCOUNT = "Capital work in progress"

# Effects that mean the engine already decided this is capital under IAS 16.
CAPITAL_EFFECTS = ("CAPITALISE", "ATTACH", "CAPITALISE_REPLACEMENT")

# decide() downgrades a directly-attributable cost with NO parent asset to EXPENSE and
# marks it. That marker is the single best CWIP signal the engine already produces.
ORPHAN_MARKERS = ("orphan-attach->expense", "IAS16.16/orphan")


def is_candidate(routed):
    """Should the CWIP detector look at this transaction at all? (bool, why)

    THE DETECTOR MUST NOT RUN HEADLESS OVER EVERY LINE. Coffee, payroll, a software
    subscription and a VAT payment have no CWIP question in them, and a detector that
    inspects them is not merely wasteful — it is a second classifier competing with the
    first, free to reach a different answer about spend the engine already decided.
    Every signal it could fire on (a large amount, a construction-sounding word) exists
    on transactions that are plainly not capital.

    So CWIP is a SUB-STATE OF AN IAS 16 CAPITAL DECISION, never an independent path. It
    is asked only after the router has assigned ownership to IAS 16 AND the standard has
    committed to a capital effect. One question, downstream of another, in that order.

    THE ORPHAN CASE IS THE MOST INTERESTING, and it comes free. decide() takes a
    directly-attributable cost with no parent asset and downgrades it to EXPENSE,
    because an orphan ATTACH is not capitalisable alone. But "a cost that attaches to an
    asset which does not exist" is not merely an orphan — it is the definition of
    construction in progress. The engine has been computing the strongest CWIP signal
    available and throwing it away."""
    if not routed:
        return False, "no routing decision"
    if routed.get("owner") != "IAS 16":
        return False, "IAS 16 does not own this (%s)" % (routed.get("owner") or "nobody")
    effect = routed.get("effect")
    if effect in CAPITAL_EFFECTS:
        return True, "IAS 16 capital decision (%s)" % effect
    marker = "%s %s" % (routed.get("source") or "", routed.get("driver") or "")
    if any(m in marker for m in ORPHAN_MARKERS):
        return True, "directly-attributable cost with no parent asset — the shape of " \
                     "construction in progress"
    return False, "IAS 16 decided %s — not a capital item" % effect


def money(x):
    return Decimal(str(x)).quantize(Decimal("0.01"))


def _d(s):
    return date.fromisoformat(str(s)[:10])


@dataclass
class Cost:
    """One invoice or bank line attached to a project."""
    cost_id: str
    when: str
    amount: str
    memo: str
    component: str = ""          # "" = unallocated, closes into the single default part
    source_ref: str = ""         # bank_id / invoice_no, so an attachment is traceable
    decision_id: str = ""

    @property
    def amt(self):
        return money(self.amount)


@dataclass
class Project:
    project_id: str
    name: str
    opened: str
    status: str = "OPEN"          # OPEN | CLOSED | ABANDONED
    costs: list = field(default_factory=list)
    closed_on: str = ""           # the AVAILABLE FOR USE date, not the last invoice date
    components: dict = field(default_factory=dict)   # name -> useful_life_months
    note: str = ""

    @property
    def total(self):
        return money(sum((Cost(**c).amt for c in self.costs), ZERO))

    def by_component(self):
        out = {}
        for c in self.costs:
            k = c.get("component") or ""
            out[k] = money(out.get(k, ZERO) + money(c["amount"]))
        return out

    def last_activity(self):
        if not self.costs:
            return self.opened
        return max(c["when"] for c in self.costs)


class CwipRegister:
    """Open projects, their accumulated cost, and the close that starts depreciation."""

    def __init__(self, path=None):
        self.path = path
        self.projects = {}
        if path and os.path.exists(path):
            raw = json.load(open(path, encoding="utf-8"))
            self.projects = {k: Project(**v) for k, v in raw.items()}

    # ---------------------------------------------------------------- opening
    def open_project(self, name, *, when=None, components=None, note=""):
        """Start a project. Opens no ledger entry — a project with no cost is not a
        balance, it is an intention."""
        if not (name or "").strip():
            raise ValueError("a project must be named — an unnamed project is one "
                             "nobody will recognise at close")
        pid = "CWIP-" + uuid.uuid4().hex[:8]
        self.projects[pid] = Project(
            project_id=pid, name=name.strip(),
            opened=str(when or date.today())[:10],
            components=dict(components or {}), note=note)
        self._save()
        return pid

    # ------------------------------------------------------------- attaching
    def attach(self, ledger, project_id, *, amount, when, memo, credit_account="Bank",
               component="", source_ref="", decision_id=""):
        """Accumulate cost into a project: Dr CWIP, Cr Bank/Payables.

        Posting through here is the ONLY way the control account moves, so the roll-up
        and the GL cannot disagree."""
        p = self._open_project(project_id)
        amt = money(amount)
        if amt <= ZERO:
            raise ValueError("attachment must be positive (%s)" % amt)
        if component and p.components and component not in p.components:
            raise ValueError("component %r is not declared on %s (declared: %s)"
                             % (component, project_id, ", ".join(p.components) or "none"))
        cid = "C-" + uuid.uuid4().hex[:8]
        ledger.post(str(when)[:10], "CWIP %s — %s" % (p.name, memo),
                    (CONTROL_ACCOUNT, amt, "dr"),
                    (credit_account, amt, "cr"))
        p.costs.append(asdict(Cost(cost_id=cid, when=str(when)[:10], amount=str(amt),
                                   memo=memo, component=component,
                                   source_ref=source_ref, decision_id=decision_id)))
        self._save()
        return cid

    def detach(self, ledger, project_id, cost_id, *, reason, when=None,
               debit_account="Repairs and maintenance"):
        """Take a cost back OUT of a project.

        IAS 16.20 stops capitalisation once the asset is in the location and condition
        necessary for use. An open project is a folder sitting there, and snagging,
        post-completion tweaks and ordinary repairs get swept into it precisely because
        it is open. That is repairs capitalised and never depreciated — the expensive
        direction — so removing cost has to be as easy as adding it."""
        p = self._open_project(project_id)
        row = next((c for c in p.costs if c["cost_id"] == cost_id), None)
        if row is None:
            raise KeyError("no cost %s on %s" % (cost_id, project_id))
        amt = money(row["amount"])
        ledger.post(str(when or date.today())[:10],
                    "CWIP detach %s — %s" % (p.name, reason),
                    (debit_account, amt, "dr"),
                    (CONTROL_ACCOUNT, amt, "cr"))
        p.costs = [c for c in p.costs if c["cost_id"] != cost_id]
        self._save()
        return amt

    # --------------------------------------------------------------- closing
    def close_project(self, ledger, project_id, *, available_for_use, asset_account="PPE",
                      component_lives=None, decision_id=""):
        """Move accumulated cost out of CWIP into PP&E and record the date depreciation
        starts.

        `available_for_use` is IAS 16.55's date — when the asset became capable of
        operating as management intended. It is NOT the date of the last invoice, and
        the two are usually different: snagging and final billing trail completion by
        weeks. Taking the last invoice date would start depreciation late every time,
        which is the understatement this module exists to prevent.

        Returns the per-component opening cost, so the depreciation schedule is built
        from what was actually spent on each part rather than from an allocation
        invented at close."""
        p = self._open_project(project_id)
        if not p.costs:
            raise ValueError("%s has no cost — close it as abandoned, not as an asset"
                             % project_id)
        afu = str(available_for_use)[:10]
        last = p.last_activity()
        split = p.by_component()
        lives = dict(p.components)
        lives.update(component_lives or {})

        total = p.total
        lines = [(CONTROL_ACCOUNT, total, "cr")]
        for comp, amt in sorted(split.items()):
            label = "%s — %s" % (asset_account, comp) if comp else asset_account
            lines.append((label, amt, "dr"))
        ledger.post(afu, "CWIP close %s (available for use)" % p.name, *lines)

        p.status = "CLOSED"
        p.closed_on = afu
        self._save()
        return {"project_id": p.project_id, "name": p.name, "total": str(total),
                "available_for_use": afu, "last_cost": last,
                "components": {k: str(v) for k, v in split.items()},
                "lives": lives, "decision_id": decision_id}

    def abandon(self, ledger, project_id, *, when=None, reason="",
                expense_account="Impairment of assets under construction"):
        """A project that will not produce an asset is written off, not left open.

        IAS 16.67 derecognises on disposal or when no future economic benefits are
        expected. Leaving a dead project open is how CWIP becomes a graveyard that
        overstates assets indefinitely."""
        p = self._open_project(project_id)
        total = p.total
        if total > ZERO:
            ledger.post(str(when or date.today())[:10],
                        "CWIP abandoned %s — %s" % (p.name, reason),
                        (expense_account, total, "dr"),
                        (CONTROL_ACCOUNT, total, "cr"))
        p.status = "ABANDONED"
        p.closed_on = str(when or date.today())[:10]
        p.note = (p.note + " | " if p.note else "") + ("abandoned: " + reason)
        self._save()
        return total

    # ------------------------------------------------------------ invariants
    def control_balance(self):
        """Live roll-up of OPEN projects. The GL control must equal this."""
        return money(sum((p.total for p in self.projects.values()
                          if p.status == "OPEN"), ZERO))

    def assert_ties(self, ledger, account=CONTROL_ACCOUNT):
        gl = money(ledger.balance(account))
        roll = self.control_balance()
        if gl != roll:
            raise AssertionError(
                "CWIP CONTROL BREAK: GL %s = %s but open projects roll up to %s "
                "(difference %s). The control is a roll-up, never a plug."
                % (account, gl, roll, money(gl - roll)))
        return roll

    def assert_not_depreciated(self, ledger):
        """CWIP is not depreciated while open (IAS 16.55) — an asset that is not yet
        available for use has not begun consuming its economic benefits.

        Checked rather than trusted, because the failure is silent: a depreciation
        schedule accidentally built against an open project produces a plausible charge
        every month and nothing complains."""
        for name in (CONTROL_ACCOUNT, "Accumulated depreciation — " + CONTROL_ACCOUNT):
            if "Accumulated depreciation" in name and money(ledger.balance(name)) != ZERO:
                raise AssertionError(
                    "CWIP IS BEING DEPRECIATED: %s is non-zero. Under IAS 16.55 "
                    "depreciation begins when the asset is available for use." % name)
        return True

    # --------------------------------------------------------------- ageing
    def ageing(self, as_of=None, stale_days=45):
        """Open projects, oldest activity first.

        `quiet_days` is the number that matters. A project still receiving invoices is
        alive; one that stopped six weeks ago has almost certainly finished, and the
        only thing missing is somebody saying so. That silence is the signal, not the
        project's age."""
        today = _d(as_of or date.today())
        rows = []
        for p in self.projects.values():
            if p.status != "OPEN":
                continue
            last = _d(p.last_activity())
            quiet = (today - last).days
            rows.append({"project_id": p.project_id, "name": p.name,
                         "opened": p.opened, "age_days": (today - _d(p.opened)).days,
                         "last_cost": p.last_activity(), "quiet_days": quiet,
                         "items": len(p.costs), "total": str(p.total),
                         "stale": quiet >= stale_days})
        rows.sort(key=lambda r: -r["quiet_days"])
        return rows

    def stale(self, as_of=None, stale_days=45):
        return [r for r in self.ageing(as_of, stale_days) if r["stale"]]

    # ---------------------------------------------------------------- lookup
    def get(self, project_id):
        return self.projects.get(project_id)

    def open_projects(self):
        return [p for p in self.projects.values() if p.status == "OPEN"]

    def find_open(self, name):
        """The open project a stated purpose refers to, or None.

        Bank narratives are cut at a fixed width, so the same project arrives as
        "POWER AND COOLING UPGR" on the lender's statement and "POWER AND COOLING
        UPGRADE E13L6V" on the current account. One must be a PREFIX of the other, and
        long enough (12 characters) that two unrelated projects cannot share it. Two
        candidates is an ambiguity, and returns None rather than a guess."""
        want = normalise_name(name)
        if len(want) < 12:
            return None
        hits = [p for p in self.open_projects()
                if min(len(want), len(normalise_name(p.name))) >= 12 and
                (want.startswith(normalise_name(p.name)) or
                 normalise_name(p.name).startswith(want))]
        return hits[0] if len(hits) == 1 else None

    def _open_project(self, project_id):
        p = self.projects.get(project_id)
        if p is None:
            raise KeyError("no project %s" % project_id)
        if p.status != "OPEN":
            raise ValueError("%s is %s — reopen it deliberately or start a new one"
                             % (project_id, p.status))
        return p

    def _save(self):
        if not self.path:
            return
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({k: asdict(v) for k, v in self.projects.items()}, fh, indent=1)
        os.replace(tmp, self.path)
