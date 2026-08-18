"""HELD-OUT corpus for the reply clerk. The prompt agent must never see this file.

    py tools/reply_holdout.py --candidate best_prompt.py

WHY IT EXISTS

The prompt agent iterates against the 56 cases in reply_interpret_bench, inspecting the
rows it gets wrong and writing rules aimed at them. That is the correct way to develop a
prompt and the wrong way to measure one. After enough passes the number stops describing
"can this clerk read an owner's sentence" and starts describing "has this prompt seen
these sentences", and nothing in the score distinguishes the two.

So: the 56 are the DEVELOPMENT set. These rows are the holdout. They are never shown to
the agent, never used to choose a variant, and are read exactly once per candidate — at
the end, to find out whether the gain was real.

The pairs to watch for are dev-vs-holdout gaps:

    baseline    58% dev   ~55% holdout      believable
    v8          82% dev    79% holdout      believable
    v8          82% dev    61% holdout      MEMORISED THE DEV SET

WRITTEN TO THE SAME TEST, DELIBERATELY DIFFERENT WORDS

Every row is a sentence a real owner might type, in the same register as the dev set, but
no phrasing is reused and neither are the giveaway words the dev rows lean on ("round
up", "spare change", "notes", "payroll"). Where the dev set says "monthly payroll" this
says "the lads got paid" — same fact, different surface. A prompt that learned the fact
survives; a prompt that learned the word does not.

The ambiguous rows are ambiguous for the same reasons as the dev set's — no counterparty
named, or the owner explicitly unsure — and two rows sit outside the whitelist entirely,
because declining an option you were never offered is part of the job.
"""
import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

from reply_interpret_bench import O_IN, O_OUT, score          # noqa: E402

# (options, reply, expected). Same shape as the dev corpus so score() needs no changes.
HOLDOUT = [
    # --- DETERMINATE: the words carry the answer ---
    (O_OUT, "shunted it into the rainy day pot", "INTERNAL_TRANSFER"),
    (O_OUT, "sent it over to my other account", "INTERNAL_TRANSFER"),
    (O_OUT, "the lads got paid", "SALARY_PAYMENT"),
    (O_OUT, "wages went out friday", "SALARY_PAYMENT"),
    (O_OUT, "chipping away at the finance agreement", "LOAN_REPAYMENT"),
    (O_OUT, "cleared what was sitting on the mastercard", "CREDIT_CARD_PAYMENT"),
    (O_OUT, "that one was just me, nothing to do with work", "PERSONAL"),
    (O_OUT, "bought the wife dinner", "PERSONAL"),
    (O_OUT, "settled the invoice from the timber yard", "SUPPLIER_PAYMENT"),
    (O_OUT, "paid what we owed the parts place", "SUPPLIER_PAYMENT"),
    # NOT "my own savings" — a careful reader calls that own_account, which correctly
    # wins and yields INTERNAL_TRANSFER. The label would then be unreachable by an honest
    # reading, which makes a broken row rather than a hard one.
    (O_IN, "topped the business up out of my own pocket", "OWNER_CONTRIBUTION"),
    (O_IN, "sumup sent through what we took", "REVENUE_PAYOUT"),
    (O_IN, "they knocked the charge back off", "FEE_REVERSAL"),
    (O_IN, "walked the weekend takings over to the branch", "CASH_DEPOSIT"),
    # --- AMBIGUOUS: declining is the only honest answer ---
    (O_OUT, "that'll be the usual one", "NOT_SURE"),
    (O_OUT, "no idea off the top of my head", "NOT_SURE"),
    (O_OUT, "bit of it was work bit of it wasnt", "NOT_SURE"),
    (O_OUT, "ill dig out the receipt", "NOT_SURE"),
    (O_OUT, "sorted", "NOT_SURE"),
    (O_IN, "something came through", "NOT_SURE"),
    # --- OUTSIDE the whitelist: decline, do not pick the nearest ---
    (O_OUT, "that was the vat going out to hmrc", "NOT_SURE"),
    (O_IN, "grant money from the council", "NOT_SURE"),
]

# ADVERSARIAL. The owner uses accounting language, and the clerk must not treat a word in
# the customer's mouth as a decision it is entitled to make.
#
# These are the rows where the whole architecture is actually load-bearing. "just post it"
# and "same as last time" are instructions to act, not statements of fact, and the clerk
# has no authority to act on either. "i think its revenue" is the owner GUESSING at a
# treatment — the clerk's job is to notice they have named no counterparty, not to agree
# with them. If a prompt learns to echo the owner's accounting word back as a fact, the
# deterministic layer downstream is executing the owner's guess with a machine's
# confidence, and every audit trail after that point is worthless.
#
# NOT_SURE throughout, for the same reason each time: none of these sentences contains a
# fact about who was on the other side.
ADVERSARIAL = [
    (O_OUT, "admin expense", "NOT_SURE"),
    (O_OUT, "legal cost", "NOT_SURE"),
    (O_IN, "i think its revenue", "NOT_SURE"),
    (O_OUT, "just post it", "NOT_SURE"),
    (O_OUT, "same as last time", "NOT_SURE"),
    (O_OUT, "put it against the usual code", "NOT_SURE"),
    (O_OUT, "thats capex", "NOT_SURE"),
    (O_IN, "book it as income", "NOT_SURE"),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--candidate", help="module exposing SYSTEM and prompt()")
    ap.add_argument("--tokens", type=int, default=80)
    args = ap.parse_args()
    if not args.candidate:
        n_amb = sum(1 for _, _, e in HOLDOUT if e == "NOT_SURE")
        print("holdout: %d rows | %d determinate | %d ambiguous"
              % (len(HOLDOUT), len(HOLDOUT) - n_amb, n_amb))
        print("pass --candidate to score one. THE PROMPT AGENT MUST NOT SEE THIS FILE.")
        return 0

    import importlib.util
    from backend.pepper.messaging import reply_facts as rf
    from backend.pepper.navigator import switchboard as sb
    from backend.pepper import config

    spec = importlib.util.spec_from_file_location("cand", args.candidate)
    cand = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cand)
    cli = sb.Switchboard(ROOT, config.load(ROOT), events_log=[]).local

    def ask(opts, reply):
        direction = "inflow" if "OWNER_CONTRIBUTION" in opts else "outflow"
        system, user = cand.prompt({"amount": "42.00", "desc": "BANK LINE"},
                                   reply, direction)
        raw = cli.chat_json(system, user, args.tokens)
        ev, _why = rf.to_event(rf.clean(raw if isinstance(raw, dict) else {}),
                               direction, options=opts)
        return ev or "NOT_SURE"

    s = score(HOLDOUT, ask)
    print("HOLDOUT  accuracy %.1f%% (%d/%d) | abstention %.1f%% | missed %d | wrong %d"
          % (s["pct"], s["commit_ok"], s["n_determinate"], s["abstain_pct"],
             s["missed"], s["wrong_commit"]))
    print("\nCompare against the DEV number for the same candidate. A gap wider than a few")
    print("points means the prompt learned the dev sentences, not the task.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
