"""The period gate — a month's events land in that month, and the year closes in order.

TWO GUARANTEES, AND THEY ARE NOT THE SAME ONE. Welding them together is what made this
gate stop a corpus dead at month one.

  ATTRIBUTION   an August charge is recognised in August, never swept into an earlier
                batch. This is the guarantee that matters: without it the engine read a
                whole history at once and recognised every point-in-time contract on day
                one, overstating month-one revenue by the entire remaining year.
                ``begin`` + ``require_source_date`` deliver it, and they are unchanged.

  SEQUENCING    a month is not CLOSED until it is right, and months close in order.
                Nothing is sealed out of turn, and the annual accounts need every period
                closed.

The first version enforced a third thing nobody asked for: that no month could be WORKED
until the previous one had CLOSED. That is not bookkeeping. A real business keeps booking
August while July's queries are outstanding — what it does not do is close July, and it
certainly does not sign off the year. Enforced as written, one unanswered question froze
every later month, and five companies produced a single month of books each.

So opening is no longer gated on closing. Periods open in strict order, several may be
open at once, and ``closed_through`` advances only across a contiguous closed prefix —
July still has to close before August can. What changed is only this: an unfinished close
no longer stops the next month being posted.

STRICT MODE PUTS THE THIRD GUARANTEE BACK, BY ELECTION

The paragraph above argues that gating work on closing "is not bookkeeping", and as a
description of how a business behaves day to day that is true. It is not the only thing
these books are for. A set of books that keeps posting into later months while July's
questions are outstanding produces a July that can still change after August has been
reported on, and for an engine whose whole claim is that a closed period is final, that
is the wrong default.

  SEQUENCING (strict)   no month may be OPENED while an earlier one is still open. July
                        finishes before August is posted. A blocked July pauses THIS
                        entity and nothing else — other companies are untouched, because
                        each carries its own gate.

  SEQUENCING (coverage) the behaviour described above: later months proceed while July
                        stays open. It exists so a test corpus can be exercised end to
                        end, it writes disposable books, and every report it produces
                        must say so. A coverage run is not a set of books.

THE MODE LIVES IN THE GATE, NOT IN THE CALLER. It is persisted with the rest of the
gate's state and enforced in ``begin``, because a restriction that only a runner applies
is one that any other entry point — a CLI, an API handler, a future importer — bypasses
by simply not knowing about it. The engine refuses; it does not rely on being asked
nicely.
"""
import calendar
from datetime import date

from .. import serial as sz


class PeriodGateError(ValueError):
    """A source event or close attempted to cross the active accounting period."""


class PeriodBlocked(PeriodGateError):
    """Strict mode: an earlier period is still open, so this one may not be opened.

    A DISTINCT TYPE because the caller must be able to tell it apart. This is not a
    malformed request and not a failure — it is the gate working, and the correct
    response is to checkpoint, report the blockers and move to another entity, never to
    retry harder or to fall back to opening the month anyway."""

    def __init__(self, message, blocking="", blockers=()):
        super(PeriodBlocked, self).__init__(message)
        self.blocking = blocking
        self.blockers = list(blockers)


def _day(value):
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        raise PeriodGateError("period dates must be ISO dates, got %r" % value)


def month_end(value):
    """Normalise an ISO date to the end of its calendar month."""
    d = _day(value)
    return date(d.year, d.month, calendar.monthrange(d.year, d.month)[1]).isoformat()


def _next_month_end(value):
    d = _day(value)
    year, month = (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
    return date(year, month, calendar.monthrange(year, month)[1]).isoformat()


class PeriodGate:
    """Persist the OPEN calendar months and the last one closed.

    ``open_periods`` is the change. It was a single ``active_through``, which could hold
    one month and therefore had to be emptied by a close before another could be opened.
    """

    #: Modes. `strict` is the default everywhere; `coverage` must be asked for by name,
    #: and anything produced under it carries the label.
    STRICT, COVERAGE = "strict", "coverage"

    def __init__(self, path, mode=None):
        self.path = path
        self.state = {"open_periods": [], "closed_through": "",
                      "mode": mode or self.STRICT, "blockers": []}
        try:
            import json
            with open(path, encoding="utf-8") as fh:
                saved = json.load(fh)
            if isinstance(saved, dict):
                self.state["closed_through"] = str(saved.get("closed_through") or "")
                # THE MODE SURVIVES A RESTART, and an explicit argument still wins - a
                # run relaunched without saying `coverage` must not silently inherit it
                # from a file, and a run that says `strict` must not be overridden by
                # one. What is refused is a SILENT change: see `require_mode`.
                self.state["mode"] = mode or str(saved.get("mode") or self.STRICT)
                self.state["blockers"] = list(saved.get("blockers") or [])
                periods = saved.get("open_periods")
                if isinstance(periods, list):
                    self.state["open_periods"] = [str(p) for p in periods if p]
                elif saved.get("active_through"):
                    # MIGRATION. A gate written by the previous version carries its one
                    # open month under the old key: the same fact in the older shape.
                    self.state["open_periods"] = [str(saved["active_through"])]
        except FileNotFoundError:
            pass

    @property
    def open_periods(self):
        return sorted(self.state["open_periods"])

    @property
    def active_through(self):
        """The LATEST open month, or "". What a source event is measured against, and the
        name every existing caller already uses."""
        periods = self.state["open_periods"]
        return max(periods) if periods else ""

    @property
    def earliest_open(self):
        """The next month that may be closed. Closes still go in order even though opens
        no longer wait for them."""
        periods = self.state["open_periods"]
        return min(periods) if periods else ""

    @property
    def closed_through(self):
        return self.state["closed_through"]

    @property
    def mode(self):
        return self.state.get("mode") or self.STRICT

    @property
    def strict(self):
        return self.mode == self.STRICT

    @property
    def blockers(self):
        """Why the earliest open period did not close, as the last close attempt found
        them. Recorded so a paused entity can say what it is waiting for without anyone
        re-running a close to find out."""
        return list(self.state.get("blockers") or [])

    def record_blockers(self, period, blockers):
        """What stopped `period` closing. Overwrites: only the latest attempt matters."""
        self.state["blockers"] = [{"period": str(period)[:10], "blocker": str(b)[:300]}
                                  for b in (blockers or [])]
        self._save()
        return self.state["blockers"]

    def _save(self):
        self.state["open_periods"] = sorted(set(self.state["open_periods"]))
        sz.write_json(self.path, self.state, indent=1)

    def begin(self, as_of):
        """Open the next calendar month. Does NOT require the previous one to have closed.

        Strictly sequential all the same: the month must follow the highest month this
        gate has ever opened or closed, so a period can never be skipped and then
        back-filled once later months already hold postings."""
        end = month_end(as_of)
        if end in self.state["open_periods"]:
            return end                      # retries stay in the same period
        # STRICT: ONE OPEN MONTH AT A TIME.
        #
        # Enforced HERE rather than in whichever loop happens to be driving, because a
        # restriction a runner applies is one every other entry point bypasses for free.
        # A caller that wants the other behaviour has to say `coverage` out loud and
        # carry the label on everything it produces.
        if self.strict and self.state["open_periods"]:
            earliest = self.earliest_open
            raise PeriodBlocked(
                "%s is still open and must be closed before %s may be posted"
                % (earliest, end),
                blocking=earliest, blockers=self.blockers)
        highest = max([self.active_through, self.closed_through])
        if highest:
            required = _next_month_end(highest)
            if end != required:
                raise PeriodGateError("next period must end %s, not %s" % (required, end))
        self.state["open_periods"].append(end)
        self._save()
        return end

    def require_source_date(self, when, source):
        """Reject a dated source item after the latest open month.

        UNCHANGED IN MEANING, and this is the line that fixes the revenue bug. While July
        is the month being fed, nothing dated in August is accepted — which is what stops
        a whole history arriving as one undifferentiated batch. An item dated INTO an
        earlier still-open month is fine and always was: a late invoice for June posts to
        June until June is sealed."""
        active = self.active_through
        if active and _day(when) > _day(active):
            raise PeriodGateError("%s dated %s is after the active close %s"
                                  % (source, str(when)[:10], active))

    def require_close(self, as_of):
        """The month must be open, and must be the EARLIEST open one.

        Closing August while July is unfinished would leave a hole no later work could
        fill, because August's seal chains from July's."""
        end = month_end(as_of)
        if not self.state["open_periods"]:
            return end
        if end not in self.state["open_periods"]:
            raise PeriodGateError("period %s is not open; open periods are %s"
                                  % (end, ", ".join(self.open_periods) or "none"))
        first = self.earliest_open
        if end != first:
            raise PeriodGateError("%s is still open; close it before %s" % (first, end))
        return end

    def complete(self, as_of):
        """Record a successful close and advance the closed prefix."""
        end = self.require_close(as_of)
        if end in self.state["open_periods"]:
            self.state["open_periods"].remove(end)
            self.state["closed_through"] = end
            # THE MONTH CLOSED, so whatever was blocking it no longer is. Leaving stale
            # blockers behind would have a resumed entity report questions that have
            # already been answered.
            self.state["blockers"] = [b for b in self.state.get("blockers") or []
                                      if b.get("period") != end]
            self._save()
        return end

    def require_mode(self, wanted):
        """Refuse a SILENT mode change on books that already exist.

        Switching a half-built set of books from coverage to strict, or the other way,
        makes the periods already posted mean something different from the ones still to
        come - and nothing downstream could tell, because the file only ever records the
        mode it ended on. Changing it is allowed; changing it by accident is not."""
        wanted = wanted or self.STRICT
        current = self.mode
        started = bool(self.state["open_periods"] or self.state["closed_through"])
        if started and wanted != current:
            raise PeriodGateError(
                "these books were opened in %s mode and %d period(s) already exist; "
                "re-running them as %s would give the two halves different meanings"
                % (current, len(self.state["open_periods"]) +
                   (1 if self.state["closed_through"] else 0), wanted))
        self.state["mode"] = wanted
        self._save()
        return wanted

    def require_all_closed(self, what="the annual accounts"):
        """Nothing final may be produced while any month is still open.

        A year is the sum of its months, and a year assembled over an open period is a
        number that will change after it has been reported."""
        if self.state["open_periods"]:
            raise PeriodGateError(
                "%s cannot be produced: %d period(s) still open (%s)"
                % (what, len(self.state["open_periods"]), ", ".join(self.open_periods)))
        return True
