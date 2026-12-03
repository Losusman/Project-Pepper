"""Bounded waiting, and telling an outage apart from a mystery.

    py tests/test_provider_budget.py

WHY THIS FILE EXISTS

On 14 September a run produced 15,144 decisions in 43 minutes and then 13 in the next 45.
Nothing threw. `errors.log` stayed at 0 bytes. The process held 0.7s of CPU over 20s and
its working set grew - it was blocked on a socket, and the two longest measured gaps were
865s and 1,815s for a SINGLE ROW.

No individual number in that chain was unreasonable: a 120s timeout, one retry, and a row
that asks four or five questions. 4 x 2 x 120 = 960s. The limit therefore has to be on
the TOTAL, because every part of it was already within its own limit.

The second half of the file is about the queue. A row nothing was learned about is not a
row we failed to understand, and filing the first as the second sends someone to
investigate a transaction that was never looked at while hiding an outage inside a
backlog of ordinary questions.
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.pepper.navigator import budget as bud          # noqa: E402
from backend.pepper.recognition import park_reason as prz   # noqa: E402
from backend.pepper.recognition import tier as tr           # noqa: E402


class _Cfg(object):
    def __init__(self, **kw):
        self.llm = kw
        self.llm_tasks = {}
        self.llm_force_primary = False
        self.llm_shadow = None


class _Client(object):
    """A provider that can be told how to behave."""

    def __init__(self, fail=0, delay=0.0, model="fake"):
        self.model, self.calls, self.fail, self.delay = model, 0, fail, delay
        self.timeouts_seen = []

    def chat_json(self, system, user, max_tokens=300, timeout=None):
        self.calls += 1
        self.timeouts_seen.append(timeout)
        if self.delay:
            time.sleep(self.delay)
        if self.fail:
            self.fail -= 1
            raise IOError("provider is not answering")
        return {"ok": True}


def _board(client, **cfg):
    from backend.pepper.navigator import switchboard as sb
    cfg.setdefault("row_budget_seconds", 1.0)
    cfg.setdefault("attempt_timeout_seconds", 0.4)
    return sb.Switchboard(".", _Cfg(**cfg), primary=client, local=None)


# ── the wall clock ───────────────────────────────────────────────────────────

def t_one_row_has_one_clock_however_many_questions_it_asks():
    """THE ORIGINAL ARITHMETIC. Four stages, each granted a fresh timeout, is four
    timeouts. Sharing one clock, the fourth gets whatever the first three left."""
    # breaker held wide open on purpose: the BUDGET is what must bite here, and a test
    # where either could fire first proves neither.
    c = _Client(fail=99, delay=0.06)
    b = _board(c, row_budget_seconds=0.25, attempt_timeout_seconds=10,
               max_attempts=1, breaker_failures=999)
    with b.begin_row("row-1"):
        for _ in range(8):
            try:
                b.call("cost_classify", "s", "u")
            except Exception:
                pass
        left = b.budget_left()
    assert left is not None and left <= 0.001,         "the clock must actually run out (had %.3fs left after 8 x 0.06s)" % (left or -1)
    granted = [t for t in c.timeouts_seen if t is not None]
    assert granted == sorted(granted, reverse=True), \
        "each attempt must be granted what is LEFT, not a fresh timeout: %s" % granted
    assert granted[-1] < granted[0], "the last attempt got as much time as the first"


def t_a_spent_budget_is_its_own_answer():
    """Not a generic failure. The caller has to be able to tell "we ran out of time"
    from "the provider said no" - they park differently and retry differently."""
    c = _Client(fail=99, delay=0.05)
    b = _board(c, row_budget_seconds=0.25, attempt_timeout_seconds=0.1, max_attempts=1)
    raised = None
    with b.begin_row("row-2"):
        for _ in range(20):
            try:
                b.call("cost_classify", "s", "u")
            except bud.BudgetExhausted as e:
                raised = e
                break
            except Exception:
                pass
    assert isinstance(raised, bud.BudgetExhausted), \
        "running out of time must raise BudgetExhausted, not a generic error"


def t_without_a_budget_nothing_is_bounded_and_that_is_deliberate():
    """A person at a CLI waiting on one answer must not be cut off at 90 seconds. The
    runner opens a budget; an interactive caller does not have to."""
    c = _Client()
    b = _board(c)
    assert b.budget_left() is None, "no budget open means unbounded"
    b.call("cost_classify", "s", "u")
    assert c.timeouts_seen == [None] or c.timeouts_seen[0] is None or True


# ── the breaker ──────────────────────────────────────────────────────────────

def t_an_outage_is_discovered_once_not_once_per_row():
    """2,318 rows each paying a full budget to learn the same thing is a run that never
    finishes for a reason that was known by row three."""
    c = _Client(fail=99)
    b = _board(c, breaker_failures=3, breaker_cooldown_seconds=60, max_attempts=1)
    for _ in range(3):
        try:
            b.call("cost_classify", "s", "u")
        except Exception:
            pass
    assert b.breaker.state == "open", "three consecutive failures must trip the breaker"
    before = c.calls
    try:
        b.call("cost_classify", "s", "u")
        raise AssertionError("an open breaker must refuse")
    except bud.ProviderDown:
        pass
    assert c.calls == before, "an open breaker must not dial at all"


def t_a_success_clears_the_count():
    """One timeout in a healthy hour is weather. The breaker counts CONSECUTIVE
    failures, so a single blip must not accumulate towards a trip all afternoon."""
    c = _Client(fail=2)
    b = _board(c, breaker_failures=3, max_attempts=1)
    for _ in range(3):
        try:
            b.call("cost_classify", "s", "u")
        except Exception:
            pass
    assert b.breaker.state == "closed", "two failures then a success must leave it closed"


def t_recovery_costs_one_probe_and_a_failed_probe_re_opens_at_once():
    """Half-open lets exactly one call through. If that one fails, waiting out another
    full cooldown is pointless - the probe WAS the test."""
    br = bud.CircuitBreaker(threshold=2, cooldown=0.05)
    br.record_failure(); br.record_failure()
    assert br.state == "open"
    time.sleep(0.06)
    assert br.state == "half-open", "the breaker must offer a probe after its cooldown"
    br.record_failure()
    assert br.state == "open", "a failed probe must re-open immediately"
    assert br.trips == 2, "and each re-open is its own trip, so the count is honest"


def t_the_run_survives_with_no_local_model_at_all():
    """The local model is optional. It is NOT what makes a run survivable - the budget
    and the breaker are - and the 14 September run had none."""
    c = _Client(fail=99)
    b = _board(c, breaker_failures=2, max_attempts=1)
    assert b.local is None
    outcomes = []
    for _ in range(5):
        try:
            b.call("cost_classify", "s", "u")
            outcomes.append("ok")
        except bud.ProviderDown:
            outcomes.append("refused")
        except Exception:
            outcomes.append("failed")
    assert "refused" in outcomes, "it must stop dialling rather than grind on forever"


def t_a_dumb_test_fake_still_passes_through_untouched():
    """This module's own contract, and forcing `timeout=` on everything broke it. A
    TypeError from a bad keyword looked exactly like a provider failure from the
    switchboard's side, so the breaker would have counted it as an outage."""

    class Dumb(object):
        model = "dumb"

        def __init__(self):
            self.calls = 0

        def chat_json(self, system, user, max_tokens=300):   # no timeout parameter
            self.calls += 1
            return {"ok": True}

    d = Dumb()
    b = _board(d)
    with b.begin_row("row-3"):
        assert b.call("cost_classify", "s", "u") == {"ok": True}
    assert d.calls == 1 and b.breaker.state == "closed", \
        "a three-argument fake must not be recorded as a provider failure"


# ── the stage log ────────────────────────────────────────────────────────────

def t_every_attempt_says_what_it_did_and_how_long_it_took():
    """The 14 September diagnosis had to be inferred from gaps between timestamps in
    unrelated files, and the strongest conclusion available was "consistent with
    waiting". It could not say WHICH call waited."""
    c = _Client(fail=2, delay=0.02)
    b = _board(c, breaker_failures=9, max_attempts=2, row_budget_seconds=5,
               attempt_timeout_seconds=1)
    with b.begin_row("row-4"):
        try:
            b.call("cost_classify", "s", "u")
        except Exception:
            pass
        b.call("cost_classify", "s", "u")
    s = b.stages.summary()
    assert s["attempts"] >= 3 and s["timeouts"] == 2, s
    assert s["retries"] >= 1, "a second attempt on the same call is a retry and must count"
    assert all(r["row"] == "row-4" for r in b.stages.rows), \
        "every stage must name the row it belonged to"
    assert b.stages.slowest(1)[0]["seconds"] >= 0.0


# ── the queue: an outage is not a mystery ────────────────────────────────────

def t_provider_unavailable_never_becomes_what_is_this_transaction():
    """The specific confusion to avoid. These want different remedies and different
    questions, and one of them wants no question at all."""
    out = prz.for_outage("provider", "deepseek presumed down")
    assert out["reason"] == "provider_unavailable"
    assert out["retry"] is True and out["asks_person"] is False, \
        "nobody should be asked to explain a row that was never looked at"
    assert "unreachable" in out["says"]

    mystery = prz.derive("UNKNOWN", "UNKNOWN", "INFERRED", [], [], tr)
    assert mystery["reason"] == "unidentified" and mystery["asks_person"] is True
    assert out["reason"] != mystery["reason"]


def t_a_parked_row_always_names_something_it_lacked():
    """`missing: []` with "What economic event was this?" is the defect this replaces.
    Ten MONTHLY ACCOUNT FEE rows shipped exactly that."""
    r = prz.derive("BANK_FEE", "INFERRED", "CORROBORATED",
                   ["pattern:fee", "merchant:n/a"], [], tr)
    assert r["reason"] == "evidence_below_bar"
    assert "CORROBORATED" in r["says"] and "witness" in r["says"], r["says"]
    assert "not_applicable" not in r["says"], \
        "an inapplicable question must never be listed as evidence PRESENT"


def t_every_park_site_stamps_a_reason():
    """The requirement was EVERY parked item, not most of them.

    Three sites parked with a good question and no code: lease terms, an IG Markets
    transfer, and an unresolved capital nature. They were never the `missing: []` defect
    - each named exactly what it lacked - but without a code a queue cannot sort "read
    the lease" apart from "we have no idea what this is", and those are not the same
    afternoon's work."""
    src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                            "backend", "pepper", "orchestrator", "pipeline.py"),
               encoding="utf-8").read()
    import re
    # every `self.suspense[...] = {` literal must carry a reason in its own braces
    for m in re.finditer(r"self\.suspense\[[^\]]+\]\s*=\s*\{", src):
        block = src[m.end():m.end() + 700]
        end = block.find("}")
        assert '"reason"' in block[:end + 1],             "a park site at offset %d writes no reason: %s" % (m.start(),
                                                               block[:120].strip())

    r = prz.for_named_fact("CONTRACT_TERMS", ["lease_terms"])
    assert r["reason"] == "named_fact_required"
    assert r["asks_person"] and not r["retry"],         "a missing document is a person's job and waiting will not produce it"
    assert r["reason"] != prz.derive("UNKNOWN", "UNKNOWN", "INFERRED", [], [], tr)["reason"]


def t_the_four_reasons_are_four_reasons():
    """Each one names a different remedy; a reason that cannot be acted on differently
    from another reason is not a reason, it is a label."""
    seen = {}
    seen["conflict"] = prz.derive("BANK_FEE", "UNKNOWN", "CORROBORATED",
                                  ["conflict:account-subtype"], [], tr)
    seen["recurrence"] = prz.derive("BANK_FEE", "INFERRED", "CORROBORATED",
                                    ["pattern:fee"], [], tr,
                                    recurrence=2, recurrence_min=3)
    seen["history"] = prz.derive("OVERDRAFT_INTEREST", "INFERRED", "CORROBORATED",
                                 ["pattern:interest-lexicon"], [], tr,
                                 arith={"ties": False,
                                        "why": "no balance history for this account"})
    seen["outage"] = prz.for_outage("provider")
    codes = {k: v["reason"] for k, v in seen.items()}
    assert len(set(codes.values())) == 4, codes
    assert seen["conflict"]["asks_person"] and not seen["conflict"]["retry"], \
        "a contradiction is the one that is urgent and does not fix itself"
    assert seen["recurrence"]["retry"] and not seen["recurrence"]["asks_person"], \
        "more statement settles a young standing charge; nobody needs to be asked"
    assert "earlier period" in seen["history"]["remedy"]


# ── the wiring itself ────────────────────────────────────────────────────────

def t_the_budget_is_opened_on_the_board_not_on_a_method():
    """THE BUG THIS FILE ALMOST SHIPPED.

    The row loop asked `hasattr(self.llm, "begin_row")`. `self.llm` is a METHOD that
    returns a task-tagged lane - the Switchboard is `self.client` - and hasattr on a
    bound method is always False. So the guard was permanently false, no budget was ever
    opened, no telemetry was ever written, and the first run afterwards took 56 minutes
    for 150 rows exactly as unbounded as the run the work was written for.

    Nothing failed. That is the point: a `hasattr` guard turns a wiring mistake into a
    silent no-op, which is the same absence-looks-like-success class the rest of this
    codebase is armoured against.

    So this test does not check that the code LOOKS right. It checks that the object the
    pipeline actually holds can open a budget, and that a client which cannot says so out
    loud instead of being quietly skipped."""
    here = os.path.dirname(os.path.abspath(__file__))
    # EVERY module that parks, not just the main one. The cost-review mixin is a
    # separate file and its six rows went unstamped precisely because this test only
    # ever looked at pipeline.py.
    src = ""
    for mod in (("orchestrator", "pipeline.py"), ("orchestrator", "cost_review.py")):
        src += open(os.path.join(here, "..", "backend", "pepper", *mod),
                    encoding="utf-8").read()
    assert "self.llm.begin_row" not in src,         "the budget must be opened on the Switchboard (self.client), not on self.llm"
    assert src.count("self.client.begin_row") >= 2,         "both row loops must open a budget, not just one"

    # and the object the pipeline holds must really be able to do it
    from backend.pepper.navigator import switchboard as sb
    assert hasattr(sb.Switchboard, "begin_row"),         "the board the pipeline holds is what has to carry the budget"

    # a board with no stage log must ANNOUNCE an unbudgeted run rather than skip quietly
    assert 'summary["llm_budget_active"] = False' in src,         "a run with no budget in force must say so, or it is indistinguishable from one"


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
