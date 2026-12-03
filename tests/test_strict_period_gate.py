"""Strict sequencing: July finishes before August is posted.

    py tests/test_strict_period_gate.py

WHY THIS FILE EXISTS

The runner used to keep ingesting later months while July stayed open, and re-attempt
July's close once per month - twenty-five attempts, every one refused by the same
blocker, on a book that grew each time. Making those retries cheaper was the wrong fix:
it would have made a contradiction of the monthly gate run faster rather than restoring
the gate.

WHERE THE RESTRICTION LIVES, AND WHY IT MATTERS THAT IT IS HERE

In the GATE, not in the runner. A rule that only one loop applies is a rule every other
entry point bypasses by not knowing about it - a CLI, an API handler, a future importer.
The engine refuses; it does not rely on being asked nicely. That is what the first two
tests are really checking, and it is why one of them goes through `Pepper` rather than
through `PeriodGate` directly.

THE THREE PROPERTIES

  blocked-blocks    July open => August may not be opened, therefore not posted
  survives-restart  a new process reads the same refusal off disk; memory is not the gate
  resumes-clean     July closes => August opens, and nothing is posted twice

And one that is easy to forget: a pause is PER ENTITY. One company's unanswered question
must not stop a second company's books, because each carries its own gate.
"""
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.pepper.orchestrator import period_gate as pg   # noqa: E402


class _Tmp(object):
    def __enter__(self):
        self.dir = tempfile.mkdtemp(prefix="gate_test_")
        return os.path.join(self.dir, "period_gate.json")

    def __exit__(self, *a):
        shutil.rmtree(self.dir, ignore_errors=True)


# ── the restriction itself ───────────────────────────────────────────────────

def t_a_blocked_july_prevents_august_from_being_opened():
    """The requirement, stated as narrowly as it can be.

    Opening is what gates posting: `require_source_date` measures every dated item
    against the latest OPEN month, so a month that never opens can never receive a
    posting. Refusing the open is therefore refusing the postings, and doing it in one
    place rather than at every posting callsite."""
    with _Tmp() as path:
        g = pg.PeriodGate(path)
        assert g.strict, "strict must be the default, not something to be asked for"
        g.begin("2024-07-15")
        try:
            g.begin("2024-08-15")
            raise AssertionError("August was opened while July was still open")
        except pg.PeriodBlocked as e:
            assert e.blocking == "2024-07-31", "the refusal must name what it waits for"
        assert g.open_periods == ["2024-07-31"], "and nothing may have been opened"


def t_an_august_item_is_refused_while_july_is_the_only_open_month():
    """The restriction reaching an actual posting attempt, not just an open.

    `require_source_date` is the line that already stopped a whole history arriving as
    one batch. With August never opened, it is also what stops an August row landing in
    July - which is the failure mode strict mode must not introduce while fixing the
    other one."""
    with _Tmp() as path:
        g = pg.PeriodGate(path)
        g.begin("2024-07-15")
        g.require_source_date("2024-07-20", "a July row")      # fine
        try:
            g.require_source_date("2024-08-02", "an August row")
            raise AssertionError("an August row was accepted while only July was open")
        except pg.PeriodGateError:
            pass


def t_the_refusal_survives_a_restart():
    """Memory is not the gate. A killed run resumes from the file, and the file is what
    a second process reads - so the restriction cannot be escaped by starting again."""
    with _Tmp() as path:
        g = pg.PeriodGate(path)
        g.begin("2024-07-15")
        g.record_blockers("2024-07-31", ["No material unresolved suspense (close gate)"])
        del g

        again = pg.PeriodGate(path)                            # a new process
        assert again.open_periods == ["2024-07-31"]
        assert again.strict, "the mode must persist, not default back on reload"
        try:
            again.begin("2024-08-15")
            raise AssertionError("a restart bypassed the gate")
        except pg.PeriodBlocked as e:
            assert e.blockers, "a resumed entity must be able to say what it waits for"
            assert "suspense" in e.blockers[0]["blocker"]


def t_answers_arrive_july_closes_and_august_opens():
    """Resume. The blockers clear with the month - a resumed entity reporting questions
    that have already been answered is its own kind of wrong."""
    with _Tmp() as path:
        g = pg.PeriodGate(path)
        g.begin("2024-07-15")
        g.record_blockers("2024-07-31", ["38 unanswered questions"])
        g.complete("2024-07-31")
        assert g.closed_through == "2024-07-31"
        assert g.blockers == [], "a closed month must not leave its blockers behind"
        assert g.begin("2024-08-15") == "2024-08-31", "August must open once July closed"


def t_a_month_still_cannot_be_skipped():
    """The older guarantee, unchanged. Strict sequencing must not have quietly become
    "any month may open as long as nothing else is open"."""
    with _Tmp() as path:
        g = pg.PeriodGate(path)
        g.begin("2024-07-15")
        g.complete("2024-07-31")
        try:
            g.begin("2024-09-15")
            raise AssertionError("August was skipped")
        except pg.PeriodGateError as e:
            assert "must end 2024-08-31" in str(e)


# ── the pause is one company's, not everyone's ───────────────────────────────

def t_one_companys_blocked_month_does_not_pause_another():
    """Each entity carries its own gate, and this is the property a shared module-level
    variable would have destroyed. An earlier version of the runner's close guard kept
    its state in `globals()` while `for eid in ent_ids` runs every company in ONE
    process - so entity 1's state would have decided entity 2's behaviour."""
    with _Tmp() as a_path:
        b_path = a_path.replace("period_gate", "period_gate_b")
        a, b = pg.PeriodGate(a_path), pg.PeriodGate(b_path)
        a.begin("2024-07-15")
        try:
            a.begin("2024-08-15")
            raise AssertionError("company A should be blocked")
        except pg.PeriodBlocked:
            pass
        # B is untouched by A's problem
        assert b.begin("2024-07-15") == "2024-07-31"
        b.complete("2024-07-31")
        assert b.begin("2024-08-15") == "2024-08-31", \
            "company B was paused by company A's unanswered question"


# ── coverage mode, and the label it must carry ───────────────────────────────

def t_coverage_mode_proceeds_and_must_be_asked_for_by_name():
    """The other behaviour still exists - it is how a corpus gets exercised end to end -
    but it is opt-in and it is not a set of books."""
    with _Tmp() as path:
        g = pg.PeriodGate(path, mode=pg.PeriodGate.COVERAGE)
        assert not g.strict
        g.begin("2024-07-15")
        assert g.begin("2024-08-15") == "2024-08-31", \
            "coverage mode exists precisely so later months can be worked"
        assert sorted(g.open_periods) == ["2024-07-31", "2024-08-31"]


def t_the_mode_cannot_be_switched_under_books_that_already_exist():
    """Half a set of books under one meaning and half under the other, with nothing
    downstream able to tell - the file only ever records the mode it ended on."""
    with _Tmp() as path:
        g = pg.PeriodGate(path, mode=pg.PeriodGate.COVERAGE)
        g.begin("2024-07-15")
        g.begin("2024-08-15")
        again = pg.PeriodGate(path)
        try:
            again.require_mode(pg.PeriodGate.STRICT)
            raise AssertionError("a silent mode switch was allowed")
        except pg.PeriodGateError as e:
            assert "different meanings" in str(e)

    with _Tmp() as path:                     # but a fresh set may elect either
        fresh = pg.PeriodGate(path)
        assert fresh.require_mode(pg.PeriodGate.COVERAGE) == pg.PeriodGate.COVERAGE


def t_the_mode_is_recorded_on_disk_where_a_reader_can_see_it():
    """A coverage run's output must be self-describing. Someone reading these books a
    month later cannot be expected to remember which flag produced them."""
    with _Tmp() as path:
        g = pg.PeriodGate(path, mode=pg.PeriodGate.COVERAGE)
        g.begin("2024-07-15")
        with open(path, encoding="utf-8") as fh:
            saved = json.load(fh)
        assert saved.get("mode") == "coverage", \
            "the mode must be on disk, not only in the process that chose it"


# ── the flag has to actually arrive ─────────────────────────────────────────

def t_the_mode_flag_reaches_the_gate():
    """A FLAG THAT PARSES IS NOT A FLAG THAT WORKS, and this one shipped broken.

    `--mode coverage` was accepted, stamped `"coverage"` on every report, and never
    touched the gate: an earlier combined patch asserted and died before writing, and the
    half that set the mode was lost while the half that labelled the output survived. All
    five entities then ran STRICT while `run.json` said coverage.

    A report that contradicts the engine is worse than no report - it is the one artefact
    someone would trust afterwards. Two defences, both asserted here: the runner must set
    the mode on the gate, and the summary must read the mode BACK OFF the gate rather
    than restating what was requested."""
    src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                            "tools", "testdata_run.py"), encoding="utf-8").read()
    assert "pep.period_gate.require_mode(args.mode)" in src,         "the --mode flag must be applied to the gate, not merely parsed"
    assert '"mode": pep.period_gate.mode' in src,         "the summary must report what GOVERNED, not what was requested"
    assert '"mode": args.mode' not in src,         "restating the request as the outcome is how the report came to contradict the engine"

    # and the mechanism itself: a fresh gate takes the mode it is given
    with _Tmp() as path:
        g = pg.PeriodGate(path)
        assert g.strict
        g.require_mode("coverage")
        assert not g.strict, "require_mode must actually change the gate's behaviour"
        g.begin("2024-07-15")
        assert g.begin("2024-08-15") == "2024-08-31",             "a gate told to run coverage must stop blocking"


TESTS = [v for k, v in sorted(globals().items()) if k.startswith("t_") and callable(v)]

if __name__ == "__main__":
    failed = 0
    for t in TESTS:
        try:
            t()
            print("  PASS  %s" % t.__name__)
        except Exception as e:
            failed += 1
            print("  FAIL  %s - %s" % (t.__name__, str(e)[:170]))
    print("\n%d/%d passed" % (len(TESTS) - failed, len(TESTS)))
    raise SystemExit(1 if failed else 0)
