"""The bank-originated events, and the lookalikes that must never be confused with them.

    py tests/test_bank_events.py

WHY THIS FILE EXISTS

A bank charging its own customer has no counterparty, no payment rail and no invoice.
Every atom family the identifier can produce is about a payment BETWEEN parties, so the
only evidence left is the words — one family, priced INFERRED, against events that demand
CORROBORATED. The whole class was structurally unable to clear its own bar: 228 rows and
4.01m parked in one corpus, every one of them correctly identified.

Widening what counts as evidence is therefore necessary, and it is also exactly how a
misstatement gets in. In the same corpus, sitting under the same BANK_FEE label:

    MONTHLY ACCOUNT FEE                 x125   a real bank charge
    FPS DELOITTE LLP ADVISORY FEE         x1   Deloitte's invoice
    FPS ALLEN & OVERY LEGAL FEES          x1   a law firm's invoice
    FPS EY UK ADVISORY FEE                x1   EY's invoice

All four are outflows containing the word "fee", with no merchant matched, on a current
account. The absence penalty is currently the ONLY thing keeping the last three from
posting as bank charges — so relaxing it without a narrower test would release them.

Every test here names a pair that must stay apart. They are written to fail before the
change and pass after it, and the point of the file is that it keeps failing if anyone
later loosens the discrimination to clear more rows.
"""
import os
import sys
from decimal import Decimal as D

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from backend.pepper.fer import detectors as fdet          # noqa: E402
from backend.pepper.fer import events as fev              # noqa: E402
from backend.pepper.fer import normalizer as norm         # noqa: E402
from backend.pepper.recognition import tier as tr         # noqa: E402

REGISTRY = fev.load_events(os.path.join(ROOT, "the_mind", "events"))


def _txn(desc, amount, rail="unknown", account_id="ACC-CURRENT"):
    return norm.Txn(bank_id="t" + desc[:8], date="2026-07-31", amount=D(str(amount)),
                    direction="inflow" if D(str(amount)) > 0 else "outflow",
                    rail=rail, rail_code="", description=desc, reference=desc,
                    merchant_hint=desc, screened=[], balance_after=None, raw={},
                    dialect="t", account_id=account_id)


#: The account register, as onboarding declared it. DECLARED, never inferred from the
#: wording of the rows — an account type derived from the same narrative it is being used
#: to corroborate would be one source agreeing with itself.
SUBTYPES = {"ACC-CURRENT": "current", "ACC-SAVINGS": "savings",
            "ACC-OVERDRAFT": "overdraft"}


def _recon(**kw):
    kw.setdefault("subtype_probe", lambda t: SUBTYPES.get(t.account_id or ""))
    kw.setdefault("merchant_probe", lambda t: None)
    # A standing monthly charge, as the pipeline would report it. Bank fees are the one
    # event here whose second witness is HISTORY rather than the instrument.
    kw.setdefault("recurrence_probe",
                  lambda t: 25 if "MONTHLY ACCOUNT FEE" in t.description else 0)
    return fdet.Reconstructor(REGISTRY, **kw)


def _detect(desc, amount, rail="unknown", account_id="ACC-CURRENT", **kw):
    return _recon(**kw).detect(_txn(desc, amount, rail, account_id))


def _posts(cand):
    """Would this candidate actually reach the ledger? The question every test here is
    really asking — an event identified but held below its own bar is not a posting."""
    if not cand or not cand.get("event"):
        return False
    return tr.rank(cand["status"]) >= tr.rank(cand["event"].min_status)


# ── the real bank charges must post ──────────────────────────────────────────

def t_a_monthly_account_fee_is_a_bank_charge_and_posts():
    c = _detect("MONTHLY ACCOUNT FEE", -119.46)
    assert c["event"].name == "BANK_FEE", "the bank's own monthly charge is a bank fee"
    assert _posts(c), ("a charge the bank debited directly, on a declared account, with "
                       "no counterparty because it HAS none, must clear its own bar — "
                       "125 of these parked for want of a merchant that cannot exist")


def t_overdraft_interest_on_an_overdraft_facility_posts():
    c = _detect("OVERDRAFT INTEREST 21% APR TO 31-07-26", -15942.21,
                account_id="ACC-OVERDRAFT")
    assert c["event"].name == "OVERDRAFT_INTEREST"
    assert _posts(c), ("the narrative says overdraft and the register independently says "
                       "this account is an overdraft facility — two sources, two authors")


def t_credit_interest_on_a_savings_account_posts():
    c = _detect("CREDIT INTEREST 16% APR TO 31-07-26", 20170.28, account_id="ACC-SAVINGS")
    assert c["event"].name == "INTEREST_EARNED"
    assert _posts(c), "interest earned on a declared savings account is corroborated"


def t_credit_interest_on_a_current_account_posts():
    """Pro Test 5, January 2025, as the bank printed it. Banks pay interest on current
    accounts too; the event listed savings and fx as where interest is TYPICAL, and the
    detector read every other kind as a contradiction - nine credits across four
    companies parked as `conflict:account-subtype`. The current account neither supports
    nor contradicts; the bank's own statement entry is the witness."""
    c = _detect("CREDIT INTEREST 1.80% AER TO 31-01-25", 15.55, account_id="ACC-CURRENT")
    assert c and c["event"].name == "INTEREST_EARNED", c
    assert "conflict:account-subtype" not in (c.get("evidence") or []), \
        "a current account is not evidence AGAINST interest - not typical is not impossible"
    assert _posts(c), "the bank crediting its own interest to our account is its own witness"


def t_credit_interest_on_a_loan_account_is_refused():
    """The contradiction still exists where it is real: a loan account owes the bank, it
    is never paid interest. Declared, so it parks LOUDLY."""
    SUBTYPES["ACC-LOAN"] = "loan"
    try:
        c = _detect("CREDIT INTEREST 1.80% AER TO 31-01-25", 15.55, account_id="ACC-LOAN")
    finally:
        del SUBTYPES["ACC-LOAN"]
    assert not _posts(c), "interest EARNED on a loan account is a contradiction"


def t_no_bank_event_reads_an_unlisted_account_kind_as_a_contradiction():
    """THE CLASS, not the instance. For EVERY event that names account kinds, a kind on
    neither of its lists must add no conflict - so the next bank event written with a
    support list cannot repeat what interest did. Every kind the register can declare is
    tried against every such event."""
    from backend.pepper.fer import detectors as d
    kinds = ("current", "savings", "fx", "overdraft", "loan", "mortgage", "credit_card",
             "deposit", "business_reserve")
    for e in REGISTRY:
        spec = getattr(e, "evidence", None) or {}
        wanted = set(spec.get("account_subtypes") or ())
        against = set(spec.get("conflict_subtypes") or ())
        if not (wanted or against):
            continue
        assert not wanted & against, "%s lists a kind as both support and contradiction" % e.name
        for kind in kinds:
            r = _recon(subtype_probe=lambda t, k=kind: k)
            atoms = r._evidence_spec(e, _txn("BANK ENTRY", -1), ["pattern:x", "merchant:none"])
            if atoms is None:
                continue
            got = "conflict:account-subtype" in atoms
            assert got == (kind in against), \
                ("%s on a %s account: conflict=%s, but the event %s that kind"
                 % (e.name, kind, got, "CONTRADICTS" if kind in against else "does not name"))


# ── the lookalikes must NOT ──────────────────────────────────────────────────

def t_an_advisory_fee_sent_by_faster_payment_is_not_a_bank_charge():
    c = _detect("FPS DELOITTE LLP ADVISORY FEE F7H8WL", -72078.74,
                rail="faster_payment_out")
    assert not (c and c.get("event") and c["event"].name == "BANK_FEE"), \
        ("a bank does not charge its customer by Faster Payment — it debits the account. "
         "A payment rail on a 'fee' is evidence AGAINST a bank charge, and Deloitte's "
         "invoice must never post as one")


def t_legal_fees_sent_by_faster_payment_are_not_a_bank_charge():
    c = _detect("FPS ALLEN & OVERY LEGAL FEES N3H2XL", -75737.36,
                rail="faster_payment_out")
    assert not (c and c.get("event") and c["event"].name == "BANK_FEE"), \
        "a law firm's invoice is not a bank charge however often it says 'fees'"


def t_an_ey_advisory_fee_is_not_a_bank_charge():
    c = _detect("FPS EY UK ADVISORY FEE W115PD", -41000, rail="faster_payment_out")
    assert not (c and c.get("event") and c["event"].name == "BANK_FEE"), \
        "same shape, third firm — the discrimination must be the rule, not a name list"


def t_a_creator_or_influencer_fee_is_not_a_bank_charge():
    """Pro Test 5: `INFLUENCER FEE TF722ZH` and `CREATOR FEE WE58ALU` booked as bank
    charges, PROVEN - the word fee, no payee on file, and a feed whose every row has
    no rail. "Not on file" is not "no payee": the narrative NAMES whose fee it is."""
    for desc in ("INFLUENCER FEE TF722ZH", "CREATOR FEE WE58ALU", "PHOTOGRAPHER FEE K2J9QX4",
                 "TRANSLATOR FEES 7HQ2MZ1"):
        c = _detect(desc, -350.00, recurrence_probe=lambda t: 12)
        assert not (c and c.get("event") and c["event"].name == "BANK_FEE"), \
            "%s names a third party's trade - it is not the bank's charge" % desc


def t_a_bank_tariff_line_is_still_a_bank_charge():
    """The other side: what a bank actually charges for, worded as banks word it,
    still posts on the words alone - references and dates are its bookkeeping."""
    for desc in ("MONTHLY ACCOUNT FEE", "SERVICE CHARGES", "CHAPS FEE",
                 "UNPAID ITEM CHARGE", "CASH HANDLING FEE JAN 25",
                 "INTL PAYMENT FEE REF 88231"):
        c = _detect(desc, -12.50, recurrence_probe=lambda t: 1)
        assert c and c["event"].name == "BANK_FEE" and _posts(c), \
            "%s is a line from a bank's own tariff" % desc


def t_overdraft_interest_on_a_savings_account_is_refused():
    c = _detect("OVERDRAFT INTEREST 21% APR TO 31-07-26", -15942.21,
                account_id="ACC-SAVINGS")
    assert not _posts(c), \
        ("the narrative says overdrawn and the register says savings. Two sources "
         "DISAGREEING is a reason to stop, not weak evidence — and today this parks "
         "silently, indistinguishable from a correct charge")


def t_a_processor_fee_is_not_a_bank_charge():
    from backend.pepper.fer import roles as rl
    # The deck's real shape: a role routes by DIRECTION, because the same name sending
    # money out and taking it in means opposite things.
    deck = rl.Deck(roles={"PAYMENT_PROCESSOR": {"event": {"outflow": "PROCESSOR_FEE",
                                                         "inflow": "REVENUE_PAYOUT"}}},
                   # PROVEN, because `_deck_says_not` lets only proof veto proof - a
                   # learned card at CORROBORATED may win a contest but may never
                   # silence the bank protocol. A processor the founder declared is
                   # exactly the proved case.
                   cards=[{"role": "PAYMENT_PROCESSOR", "sig": "stripe",
                           "tier": "PROVEN", "minted_by": "founder"}])
    c = _detect("STRIPE PAYMENTS UK PROCESSING FEE", -1.67, deck=deck)
    assert not (c and c.get("event") and c["event"].name == "BANK_FEE"),         "the lexicon proves a fee; the deck knows whose, and it is not the bank's"


def t_an_account_with_no_declared_subtype_earns_nothing_extra():
    """The corroboration must come from a DECLARATION, not from the absence of one."""
    c = _detect("OVERDRAFT INTEREST 21% APR TO 31-07-26", -15942.21,
                account_id="ACC-NOT-DECLARED")
    assert not _posts(c), \
        "an undeclared account is not a witness; silence corroborates nothing"


def t_a_current_account_does_not_corroborate_who_levied_a_fee():
    """`current` is where all the money lives, so it says almost nothing.

    The first draft of this fix was going to count the account subtype as a second
    witness for every bank event. Checked against the corpus, all 128 BANK_FEE rows sat
    on `current` accounts — the 125 real ones AND Deloitte, EY and Allen & Overy. An
    atom that cannot separate them is not evidence about who levied the charge, and
    counting it would have promoted three professional-services invoices to post as
    bank charges."""
    real = _detect("MONTHLY ACCOUNT FEE", -119.46, account_id="ACC-CURRENT")
    fake = _detect("FPS DELOITTE LLP ADVISORY FEE F7H8WL", -72078.74,
                   rail="faster_payment_out", account_id="ACC-CURRENT")
    assert _posts(real) and not (fake and fake.get("event")
                                 and fake["event"].name == "BANK_FEE"), \
        "same account type, opposite answers — the rail decides, not the account"


# ── the absence model ────────────────────────────────────────────────────────

def t_an_inapplicable_absence_does_not_cap_the_tier():
    """Three states, not two.

    `merchant:none` on a bank fee was honest and wrong-headed: a bank charge HAS no
    merchant, so looking for one and reporting its absence answers a question that
    should never have been asked - and it capped the whole class at INFERRED forever.
    Required-and-missing must still block; not-applicable must not.

    The difference only shows when a second witness is present, which is the point:
    `n/a` lets the other evidence count, `none` suppresses it."""
    assert tr.tier_of(["pattern:fee", "merchant:n/a", "recurrence:25"]) == "CORROBORATED", \
        "an absence of something inapplicable must not cost confidence"
    assert tr.tier_of(["pattern:fee", "merchant:none", "recurrence:25"]) == "INFERRED", \
        "an absence of something REQUIRED must still cap - that rule was earned"
    assert tr.tier_of(["pattern:fee", "merchant:n/a"]) == "INFERRED", \
        "and not-applicable must not INVENT a second family out of nothing"


def t_a_conflict_still_outranks_everything():
    assert tr.tier_of(["arith:interest-ties", "account:overdraft",
                       "conflict:account-subtype"]) == "UNKNOWN", \
        "two sources disagreeing is a reason to stop, whatever else is present"


# ── a vendor the mesh identified must not sit in Suspense ────────────────────

def t_an_identified_vendor_below_the_checking_level_is_an_expense():
    """The mesh does its job and a word list throws the answer away.

    `_is_service` is a substring test over two hand-kept lists. The mesh described these
    vendors exactly — "gas station", "builders merchant", "stationery retailer", "auto
    repair chain" — and not one of those words is in either list, so recognition came
    back unresolved and 68 rows from correctly identified vendors went to SUSPENSE. A
    437.65 tyre change parked because it is over a 250 floor and nobody had typed "auto
    repair".

    IAS 16.7 is an assertion: you capitalise when the criteria are MET. Below the level
    this engine already declares it will decide for itself, with an identified vendor and
    no lease, stock, deposit wording or live capital question, expense is the residual."""
    from backend.pepper.mind import cost_assessment as ca
    kwik = ca.expense_recognition("KWIK FIT 7523 BRIGHTON", {}, service=False,
                                  identified_small=True)
    assert kwik["current_expense"],         "an identified vendor's small purchase must not need a word list's permission"

    unknown = ca.expense_recognition("SOME PLACE 1234", {}, service=False,
                                     identified_small=False)
    assert not unknown["current_expense"],         "an UNidentified vendor earns nothing from this — the mesh must have worked"


def t_the_guards_survive_the_residual_expense_rule():
    """Every reason to stop still stops it."""
    from backend.pepper.mind import cost_assessment as ca
    for kw, why in (
            ({"lease": True}, "a lease is a contract question, not a caption question"),
            ({"inventory_possible": True}, "stock is IAS 2, not an expense on sight"),
            ({"capital_unresolved": True}, "a live IAS 16 question still blocks")):
        r = ca.expense_recognition("ANY VENDOR", {}, service=False,
                                   identified_small=True, **kw)
        assert not r["current_expense"], why
    for word in ("ANNUAL SUBSCRIPTION", "DEPOSIT FOR RACK", "EQUIPMENT UPGRADE",
                 "OFFICE LEASE"):
        r = ca.expense_recognition(word, {}, service=False, identified_small=True)
        assert not r["current_expense"],             "%r names a treatment that needs its own assessment" % word


# ── the statement is the bank's own record ───────────────────────────────────

def t_a_bank_fee_posts_on_its_first_occurrence():
    """No bank event may sit in suspense.

    69 corpus fees parked for months because the only second witness a fee could earn
    was a recurrence count, and a counter cannot reach three on the first two sightings.
    The bank statement IS the bank's record of its own charge: on our registered
    account, on no payment scheme, naming no payee, only the bank can have put it there."""
    c = _detect("MONTHLY ACCOUNT FEE", -32.54, recurrence_probe=lambda t: 1)
    assert c["event"].name == "BANK_FEE"
    assert "statement:bank-levied" in c["evidence"], c["evidence"]
    assert _posts(c), "a first-month bank charge must post without waiting for month three"


def t_a_named_payee_does_not_earn_the_statement_witness():
    """A fee with a payee is a third party's invoice, however it is worded and whatever
    rail it came on - the payee is exactly what a bank's own charge cannot have."""
    c = _detect("SMITH AND PARTNERS SERVICE FEE", -900.00,
                merchant_probe=lambda t: "mesh", recurrence_probe=lambda t: 1)
    assert not (c and "statement:bank-levied" in (c.get("evidence") or [])),         "a named payee must not be read as the bank levying its own charge"


def t_a_direct_debit_fee_is_not_bank_levied():
    """A direct debit is a third party PULLING money. It is not the bank's own entry,
    so it cannot carry the statement witness even with no payee identified."""
    c = _detect("DD ACCOUNTANCY FEE", -250.00, rail="direct_debit",
                recurrence_probe=lambda t: 1)
    assert not (c and "statement:bank-levied" in (c.get("evidence") or [])),         "a pull by someone else is not the bank charging us"


def t_deloitte_still_cannot_post_as_a_bank_charge():
    """The guard that made the whole class safe to release, re-asserted under the new
    witness: the rail withdraws the candidate before any evidence is counted."""
    c = _detect("FPS DELOITTE LLP ADVISORY FEE F7H8WL", -72078.74,
                rail="faster_payment_out", recurrence_probe=lambda t: 1)
    assert not (c and c.get("event") and c["event"].name == "BANK_FEE")


# ── "sweep" is a word, not an event ───────────────────────────────────────────

def t_a_commission_sweep_to_a_letting_agent_is_not_a_bank_event():
    """233 corpus rows of `FPS COMMISSION SWEEP <letting agent>` were claimed as savings
    round-ups on the word "sweep", then parked - fake bank events in suspense. With the
    round-up withdrawn they were caught as INTERNAL_TRANSFER on the same word. Both are
    wrong: it is commission paid to someone else, by Faster Payment."""
    c = _detect("FPS COMMISSION SWEEP KESTREL HOMES 464MKK", -1840.00,
                rail="faster_payment_out")
    name = c["event"].name if c and c.get("event") else None
    assert name not in ("SAVINGS_ROUNDUP", "INTERNAL_TRANSFER"),         "commission to a third party was claimed as our own money movement (%s)" % name


def t_a_treasury_sweep_to_our_own_account_is_ours():
    """The same word, naming OUR account, is our own movement - and the register says so."""
    c = _detect("FPS TREASURY SWEEP TO STARLING BANK POCKET PRO REF", -50000.00,
                rail="faster_payment_out", own_accounts=["Starling Bank Pocket Pro"])
    assert c["event"].name in ("SAVINGS_ROUNDUP", "INTERNAL_TRANSFER"), c["event"].name
    assert _posts(c), "a sweep to an account we registered must post"


TESTS = [v for k, v in sorted(globals().items()) if k.startswith("t_") and callable(v)]

if __name__ == "__main__":
    failed = 0
    for t in TESTS:
        try:
            t()
            print("  PASS  %s" % t.__name__)
        except Exception as e:
            failed += 1
            print("  FAIL  %s — %s" % (t.__name__, str(e)[:150]))
    print("\n%d/%d passed" % (len(TESTS) - failed, len(TESTS)))
    raise SystemExit(1 if failed else 0)
