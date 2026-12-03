"""The first occurrence of a standing charge, and reopening without rewriting.

    py tests/test_cold_start.py

WHY THIS FILE EXISTS

Making recurrence cumulative fixed a real bug and created a rule collision:

    a charge needs three sightings to count as standing
    January cannot close until January's items resolve
    January's third sighting is in March

Those three cannot all hold. A backward-looking counter may SUPPORT a later decision; it
may never be the only route to the first one, or every set of books stalls in its own
first month waiting for a future it is not permitted to wait for.

The second half is the other end of the same thread. When March does arrive, January's
row becomes decidable - and if January is sealed, decidable is still not postable.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.pepper.recognition import cold_start as cold    # noqa: E402
from backend.pepper.recognition import park_reason as prz    # noqa: E402
from backend.pepper.recognition import tier as tr            # noqa: E402


def _item(date, reason="recurrence_insufficient", key="acct|MONTHLY ACCOUNT FEE",
          event="BANK_FEE", state="open"):
    return {"date": date, "desc": "MONTHLY ACCOUNT FEE", "event": event,
            "reason": reason, "series_key": key, "state": state}


def _plan(items, recurrence, closed_through="", need=3):
    return cold.reopen_plan(items, recurrence, lambda i: i.get("series_key"),
                            closed_through, lambda i: need)


# ── the first occurrence ─────────────────────────────────────────────────────

def t_the_first_month_has_a_route_that_does_not_require_a_future():
    """The collision, stated as a test. A route that only opens in March is not a route
    January can take, so there must be one that closes on evidence available now."""
    q = cold.series_question("MONTHLY ACCOUNT FEE", "Wise Business", seen=1, need=3)
    assert q["answer_is_durable"], \
        "a confirmation that must be given again next month has not solved anything"
    assert "every occurrence" in q["scope"], \
        "the answer must cover the series, or January is answered and February is not"


def t_ten_identical_rows_are_one_question_not_ten():
    """Ten MONTHLY ACCOUNT FEE rows produced ten identical unanswerable questions. They
    are one question about a charge, keyed on the charge - never on the row."""
    assert cold.KIND == "charge_series"
    a = cold.series_question("MONTHLY ACCOUNT FEE", "Wise Business", 1, 3)
    b = cold.series_question("MONTHLY ACCOUNT FEE", "Wise Business", 2, 3)
    assert a["ask"] == b["ask"], \
        "the question is about the charge, so the occurrence count must not change it"


def t_the_question_is_one_a_person_can_actually_answer():
    """"What economic event was this?", asked of a line reading MONTHLY ACCOUNT FEE, is
    not a question - it is the engine describing its own uncertainty."""
    q = cold.series_question("MONTHLY ACCOUNT FEE", "Wise Business", 2, 3)
    assert "standing charge" in q["ask"] and "bank" in q["ask"]
    assert "What economic event" not in q["ask"]
    assert "2" in q["why"] and "3" in q["why"], \
        "and it must show its working, so the answer is an informed one"


def t_a_persons_answer_clears_the_bar_on_its_own():
    """The route has to actually work. A human assertion is STRUCTURAL, so with the
    narrative it reaches CORROBORATED - which is what these events ask for - without any
    recurrence at all."""
    assert tr.tier_of(["pattern:fee", "merchant:n/a"]) == "INFERRED", \
        "the words alone are one family and must stay short of the bar"
    # PROVEN rather than CORROBORATED, and the difference is the point: a person who
    # knows the business answering directly is the strongest evidence obtainable, so it
    # clears the bar with room rather than exactly. Asserted as "at least", because what
    # matters here is that the first occurrence is released, not by how much.
    got = tr.tier_of(["pattern:fee", "merchant:n/a", "answered:founder"])
    assert tr.rank(got) >= tr.rank("CORROBORATED"), \
        "a confirmation must release the first occurrence (reached %s)" % got


def t_a_young_charge_is_never_told_it_is_a_mystery():
    """It is not unidentified. It is identified and young, and those want different
    words - one of them sends a person looking for an answer that does not exist."""
    r = prz.derive("BANK_FEE", "INFERRED", "CORROBORATED", ["pattern:fee"], [], tr,
                   recurrence=1, recurrence_min=3)
    assert r["reason"] == "recurrence_insufficient"
    assert not r["asks_person"], "waiting is not a question"
    assert "1 time" in r["says"] and "3" in r["says"]


# ── reopening ────────────────────────────────────────────────────────────────

def t_a_later_sighting_makes_an_open_period_decidable():
    items = {"b1": _item("2025-03-05")}
    plan = _plan(items, {"acct|MONTHLY ACCOUNT FEE": 5}, closed_through="2025-01")
    assert [b for b, _i, _n in plan["decide"]] == ["b1"]
    assert "now seen 5 times" in plan["decide"][0][2]


def t_a_sealed_period_is_reported_never_rewritten():
    """The line this must not cross. January is decidable once March arrives; posting
    into January afterwards makes every closed number provisional."""
    items = {"jan": _item("2025-01-15")}
    plan = _plan(items, {"acct|MONTHLY ACCOUNT FEE": 5}, closed_through="2025-01")
    assert not plan["decide"], "a closed month must never land in the automatic pile"
    assert [b for b, _i, _n in plan["disclose"]] == ["jan"]
    assert "closed through 2025-01" in plan["disclose"][0][2], \
        "and it must say why it is being disclosed rather than posted"


def t_nothing_moves_until_the_evidence_actually_changed():
    """A sweep that re-runs everything hopefully is a sweep that hides which evidence
    did the work."""
    items = {"b1": _item("2025-03-05")}
    plan = _plan(items, {"acct|MONTHLY ACCOUNT FEE": 2}, closed_through="")
    assert not plan["decide"] and [b for b, _i, _n in plan["leave"]] == ["b1"]
    assert "still seen 2 of 3" in plan["leave"][0][2]


def t_a_contradiction_is_not_resolved_by_waiting():
    """`sources_conflict` is the one reason time makes no difference to. Sweeping it in
    would silently settle a disagreement by re-running it."""
    items = {"c1": _item("2025-03-05", reason="sources_conflict")}
    plan = _plan(items, {"acct|MONTHLY ACCOUNT FEE": 99}, closed_through="")
    assert not plan["decide"] and not plan["disclose"]
    assert "not settled by waiting" in plan["leave"][0][2]


def t_an_outage_row_is_retried_and_a_mystery_is_not():
    """Rows nothing was learned about belong in the retry pile whatever the counters
    say; a row we genuinely could not identify does not."""
    items = {"down": _item("2025-03-05", reason="provider_unavailable", state="retry"),
             "huh": _item("2025-03-05", reason="unidentified")}
    plan = _plan(items, {}, closed_through="")
    assert [b for b, _i, _n in plan["decide"]] == ["down"]
    assert [b for b, _i, _n in plan["leave"]] == ["huh"]


def t_an_already_resolved_row_is_left_alone():
    items = {"done": _item("2025-03-05", state="resolved")}
    plan = _plan(items, {"acct|MONTHLY ACCOUNT FEE": 9}, closed_through="")
    assert not any(plan.values()), "a settled row must not be reopened by a sweep"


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
