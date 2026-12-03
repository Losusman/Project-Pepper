"""The balance history, and the ways a reconstructed one goes quietly wrong.

    py tests/test_balance_history.py

WHY THIS FILE EXISTS

`interest_check` was verified at 24 of 25 charges reproducing and then emitted its atom
ZERO times across a 29,629-entry production run. Nothing was wrong with the arithmetic.
It was being handed a balance history that the pipeline rebuilt from scratch on every
ingest - and the runner ingests one period at a time, so every month the past was thrown
away and walked again from the original opening balance over that month's rows alone.

That is the failure this file exists to keep out: not a wrong answer, but a right answer
computed over invented inputs. Every test here names a way the history can be silently
falsified while still looking like a list of balances.

THE PROPERTIES BEING DEFENDED

  NOTE ON WHAT A TIE MEANS: `interest_check` answers within a +/-20% band, against
  balances reconstructed from the same feed. That is an identification check and it is
  internal consistency - not a reconciliation, and not an independent source. Do not let
  a passing test here be read as "the charge was verified to the penny".

  cumulative      a second statement CONTINUES an account; it does not replace it
  applied once    a row that arrives twice moves the balance once
  restart-safe    the file is the whole state, so a killed run resumes from it
  backdate-safe   a late row sorts by its own date, not by when it turned up
  dated anchor    an opening balance is a position at a MOMENT, not a number
  unknown != nil  days before the history starts are not free days
  drawn days only credit days do not net off overdrawn days
  not circular    a charge may not sit in the window that explains it
  honest label    reconstructed balances never claim to be the bank's printed ones
"""
import os
import shutil
import sys
import tempfile
from datetime import date
from decimal import Decimal as D

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.pepper.fer import interest_check as ic           # noqa: E402
from backend.pepper.fer import normalizer as norm             # noqa: E402
from backend.pepper.ledger.balance_history import BalanceHistory   # noqa: E402
from backend.pepper.recognition import tier as tr             # noqa: E402

ACCT = "GB00TEST00000001"


def _txn(bank_id, day, amount, desc="MOVEMENT", balance_after=None, account=ACCT):
    return norm.Txn(bank_id=bank_id, date=day, amount=D(str(amount)),
                    direction="inflow" if D(str(amount)) > 0 else "outflow",
                    rail="unknown", rail_code="", description=desc, reference="",
                    merchant_hint="", screened=[], balance_after=balance_after,
                    raw={}, dialect="test", account_id=account)


class _Tmp(object):
    def __enter__(self):
        self.dir = tempfile.mkdtemp(prefix="bhist_test_")
        return os.path.join(self.dir, "balance_history.json")

    def __exit__(self, *a):
        shutil.rmtree(self.dir, ignore_errors=True)


# ── the bug that started it ──────────────────────────────────────────────────

def t_a_second_statement_continues_the_account():
    """THE ORIGINAL DEFECT, in nine lines.

    Two months ingested separately. If the history is rebuilt per batch, the second
    month's series starts again from the opening balance and the account appears to have
    recovered everything it spent in the first. That is what produced a facility showing
    as opening-plus-one-month every month for a year."""
    with _Tmp() as path:
        b = BalanceHistory(path)
        b.declare(ACCT, "-1000.00", "2024-06-30")
        b.apply([_txn("a1", "2024-07-10", "-500.00")])
        b.apply([_txn("a2", "2024-08-10", "-300.00")])
        closing = b.series(ACCT)[-1][1]
        assert closing == D("-1800.00"), \
            "the second batch must continue from -1500, not restart from -1000 (got %s)" % closing


def t_a_row_that_arrives_twice_moves_the_balance_once():
    """Re-runs, overlapping statements and a restart mid-period all deliver the same row
    again. `bank_id` IS the identity, so the second delivery overwrites rather than adds."""
    with _Tmp() as path:
        b = BalanceHistory(path)
        b.declare(ACCT, "0", "2024-06-30")
        row = _txn("dup", "2024-07-10", "-250.00")
        b.apply([row])
        b.apply([row])
        b.apply([_txn("dup", "2024-07-10", "-250.00")])   # a fresh object, same identity
        assert b.series(ACCT)[-1][1] == D("-250.00"), "a duplicated row was counted twice"
        assert len(b.series(ACCT)) == 2, "and it must not add a second point either"


def t_the_file_is_the_whole_state():
    """A killed run resumes from what it wrote. The 14 September run died mid-entity;
    everything it had learned about balances lived in memory and went with it."""
    with _Tmp() as path:
        b = BalanceHistory(path)
        b.declare(ACCT, "-1000.00", "2024-06-30")
        b.apply([_txn("a1", "2024-07-10", "-500.00")])
        b.flush()
        again = BalanceHistory(path)                      # a new process
        again.apply([_txn("a2", "2024-08-10", "-300.00")])
        assert again.series(ACCT)[-1][1] == D("-1800.00"), \
            "reloading from disk lost the first batch"


def t_a_backdated_row_sorts_by_its_own_date():
    """A row posted late belongs where it happened, not where it arrived. Storing
    MOVEMENTS rather than derived points is what makes this a re-sort instead of a
    repair job."""
    with _Tmp() as path:
        b = BalanceHistory(path)
        b.declare(ACCT, "0", "2024-06-30")
        b.apply([_txn("late", "2024-08-10", "-300.00")])
        b.apply([_txn("early", "2024-07-10", "-500.00")])   # arrives second, happened first
        pts = b.series(ACCT)
        assert [p[0] for p in pts] == [date(2024, 6, 30), date(2024, 7, 10),
                                       date(2024, 8, 10)], "points are out of order"
        assert [p[1] for p in pts] == [D("0"), D("-500.00"), D("-800.00")], \
            "the running balance was computed in arrival order, not date order"


# ── the anchor ───────────────────────────────────────────────────────────────

def t_the_opening_is_a_position_at_a_moment():
    """An opening balance already includes everything up to its own date. Adding a
    movement from before it counts that movement twice, and nothing downstream can tell:
    the series still looks like a plausible list of balances."""
    with _Tmp() as path:
        b = BalanceHistory(path)
        b.declare(ACCT, "-1000.00", "2024-06-30")
        b.apply([_txn("before", "2024-06-15", "-400.00")])
        assert b.series(ACCT)[-1][1] == D("-1000.00"), \
            "a movement predating the opening position was added to it"


def t_the_anchor_may_move_earlier_but_the_figure_may_not_move_at_all():
    """A later batch can carry a row that predates everything seen so far, and when it
    does the opening must predate that row too or `series` silently drops it. The VALUE
    is a different matter: two onboardings disagreeing about where an account started is
    a question for a person, never a number to overwrite on the way past."""
    with _Tmp() as path:
        b = BalanceHistory(path)
        b.declare(ACCT, "-1000.00", "2024-07-01")
        b.declare(ACCT, "-1000.00", "2024-06-01")
        assert b.state[ACCT]["opening_date"] == "2024-06-01", "the anchor must move earlier"
        b.declare(ACCT, "-1000.00", "2024-09-01")
        assert b.state[ACCT]["opening_date"] == "2024-06-01", "and must never move later"
        b.declare(ACCT, "-9999.00", "2024-06-01")
        assert b.state[ACCT]["opening"] == "-1000.00", "a declared opening was overwritten"
        assert "-9999.00" in b.state[ACCT]["disputed_openings"], \
            "and the disagreement must be recorded rather than dropped"


# ── reconciliation, and the label on the result ──────────────────────────────

def t_where_the_bank_printed_a_balance_the_walk_is_checked_against_it():
    """Nothing to reconcile against is not the same as reconciled. Where the bank DID
    print, a disagreement is the most valuable fact available about the account."""
    with _Tmp() as path:
        b = BalanceHistory(path)
        b.declare(ACCT, "0", "2024-06-30")
        b.apply([_txn("p1", "2024-07-10", "-500.00", balance_after=D("-500.00")),
                 _txn("p2", "2024-07-20", "-300.00", balance_after=D("-850.00"))])
        breaks = b.reconcile(ACCT)
        assert len(breaks) == 1, "one printed balance disagrees and must be reported"
        assert breaks[0]["date"] == "2024-07-20"
        assert breaks[0]["difference"] == "50.00", \
            "the break must say by how much, not merely that there is one"

    with _Tmp() as path:
        b = BalanceHistory(path)
        b.declare(ACCT, "0", "2024-06-30")
        b.apply([_txn("n1", "2024-07-10", "-500.00")])
        assert b.reconcile(ACCT) == [], "nothing printed, so nothing to reconcile"
        assert not b.is_printed(ACCT), "a walked history must never claim to be printed"


def t_a_reconstructed_tie_is_not_a_second_witness():
    """The distinction the whole repair turns on.

    A charge re-derived from balances the BANK PRINTED is two sources meeting: `arith:`,
    STRUCTURAL. A charge re-derived from balances WE walked is the feed agreeing with the
    feed: `consistency:`, filed under PATTERN beside the lexicon it agrees with, so it
    cannot manufacture a family out of one source and lift a row on its own."""
    printed = ic.atoms({"ties": True, "basis": "printed"})
    walked = ic.atoms({"ties": True, "basis": "reconstructed"})
    assert printed == ["arith:interest-ties"]
    assert walked == ["consistency:interest-ties"]
    assert ic.atoms({"ties": False, "basis": "printed"}) == [], \
        "a miss earns nothing - it is a window we guessed wrong far more often than a bad charge"

    lex = ["pattern:interest-lexicon"]
    assert tr.tier_of(lex + walked) == "INFERRED", \
        "the feed agreeing with itself must not reach the bar on its own"
    assert tr.tier_of(lex + walked + ["account:overdraft"]) == "CORROBORATED", \
        "with the account register there are two families and it posts"
    assert tr.unclassified(walked) == [], "the atom must be declared, not silently ignored"


# ── the arithmetic's own traps ───────────────────────────────────────────────

def t_days_in_credit_do_not_pay_for_days_overdrawn():
    """October 2024, in miniature. The account sat in credit for half the month and was
    heavily drawn for the rest. Averaged across the whole window the credit days net off
    the drawn ones and the charge reproduces at a fraction of itself; charged on the days
    actually drawn, it reproduces."""
    series = [(date(2024, 9, 30), D("100000.00")),
              (date(2024, 10, 16), D("-1000000.00"))]
    both, days_both = ic.accrual_days(series, date(2024, 9, 30), date(2024, 10, 31), "drawn")
    assert days_both == 15, "only the drawn fortnight may be counted (got %d)" % days_both
    assert both == D("15000000.00"), \
        "the credit fortnight must contribute nothing at all, not a negative offset"

    credit, days_credit = ic.accrual_days(series, date(2024, 9, 30), date(2024, 10, 31),
                                          "credit")
    assert days_credit == 16 and credit == D("1600000.00"), \
        "and the mirror case must hold for interest EARNED"


def t_days_before_the_history_starts_are_not_free_days():
    """Unknown is not nil, and this one cost a real charge.

    Close Router's facility opened 2,415,164.97 drawn three weeks before its first
    statement row. Seeded at zero for those weeks they priced as flat - flat days are
    free days - and a plainly correct July charge reproduced at 32% of itself. Pricing
    must start where the history does, and `days` must say so."""
    series = [(date(2024, 7, 23), D("-1000000.00"))]
    total, days = ic.accrual_days(series, date(2024, 6, 30), date(2024, 7, 31), "drawn")
    assert days == 8, \
        "pricing must begin at the first known balance, not at the window edge (got %d)" % days
    assert total == D("8000000.00"), "and the unknown stretch must contribute nothing"


def t_a_charge_may_not_help_explain_itself():
    """Excluded by id, not by luck.

    A charge posted on the period end carries zero days of time-weight, so today this
    changes no number - which is exactly why it must be tested. A bank that posts
    interest on the 1st of the following month would put the charge INSIDE the next
    window with real weight, and nothing else in the system would notice."""
    with _Tmp() as path:
        b = BalanceHistory(path)
        b.declare(ACCT, "-1000000.00", "2024-06-30")
        b.apply([_txn("chg", "2024-08-01", "-500000.00", "OVERDRAFT INTEREST 21% APR")])
        with_it = b.series(ACCT)
        without = b.series(ACCT, exclude="chg")
        assert len(with_it) == 2 and len(without) == 1, "exclude must drop the row entirely"
        a, _ = ic.accrual_days(with_it, date(2024, 7, 31), date(2024, 8, 31), "drawn")
        c, _ = ic.accrual_days(without, date(2024, 7, 31), date(2024, 8, 31), "drawn")
        assert a > c, "the charge inflates its own window when left in - that is the point"


def t_an_overdraft_charge_on_an_account_never_drawn_cannot_tie():
    """The sign test is half the value and it must survive every other change."""
    series = [(date(2024, 6, 30), D("500000.00")), (date(2024, 7, 15), D("750000.00"))]
    r = ic.check("OVERDRAFT INTEREST 21% APR TO 31-07-24", "-8000.00", series,
                 date(2024, 7, 31), expect="drawn")
    assert not r["ties"], "an account in credit all period cannot owe overdraft interest"
    assert "never overdrawn" in r["why"], \
        "and the reason must name the account's state, not a missing window"


def t_no_history_and_never_drawn_are_different_answers():
    """Two silences that need different remedies. One is fixed by loading more statement;
    the other means the charge itself deserves a question. Reporting the first as the
    second sends someone to query a charge that is fine."""
    r = ic.check("OVERDRAFT INTEREST 21% APR TO 31-07-24", "-8000.00", [],
                 date(2024, 7, 31), expect="drawn")
    assert not r["ties"] and "no balance history" in r["why"]


TESTS = [v for k, v in sorted(globals().items()) if k.startswith("t_") and callable(v)]

if __name__ == "__main__":
    failed = 0
    for t in TESTS:
        try:
            t()
            print("  PASS  %s" % t.__name__)
        except Exception as e:
            failed += 1
            print("  FAIL  %s - %s" % (t.__name__, str(e)[:160]))
    print("\n%d/%d passed" % (len(TESTS) - failed, len(TESTS)))
    raise SystemExit(1 if failed else 0)
