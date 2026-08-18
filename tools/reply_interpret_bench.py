"""Can the local clerk read the owner's WhatsApp reply? Scored offline, on our metal.

    py tools/reply_interpret_bench.py --null        baselines only, no model
    py tools/reply_interpret_bench.py              score the configured local model
    py tools/reply_interpret_bench.py --write      write the licence if it clears

WHY THIS LANE MATTERS MORE THAN THE OTHERS

`reply_interpret` is the most private text Pepper ever touches: the sentence a business
owner typed on their phone about their own money. The switchboard declares it SENSITIVE
and today it routes to the PRIMARY, because a licence needs evidence and the corpus holds
six rows against a floor of two hundred. So the sentence goes to a third party while the
lane that was designed to protect it sits unearned.

The task is genuinely closed-world, which is why a 3B clerk is the right tool rather than
a compromise: map free text onto ONE option from a whitelist supplied in the prompt, or
say UNSURE. No world knowledge, no accounting judgement, nothing to hallucinate — the
answer is in the prompt or it is not there at all.

AND THE MODEL CANNOT POST. interpret_reply returns a CANDIDATE; whatsapp.handle_reply
turns it into a YES-confirmation the owner must send. The model narrows, the human
decides, the deterministic path posts. That is why an 85% floor is tolerable here and
would not be anywhere near the books.

SCORING, AND THE TWO WAYS IT COULD LIE

UNSURE is a legitimate answer, so it cannot be free. A model that answers UNSURE to
everything is useless and would score 26% on this corpus by hitting the genuinely
ambiguous rows — reported explicitly as `always-UNSURE` rather than left for someone to
work out.

The other lie is picking a plausible option. So the corpus carries AMBIGUOUS rows whose
correct answer is UNSURE, and a WRONG COMMIT is counted separately from a miss: offering
the owner "sounds like Personal — reply YES" when they meant something else trains them
to stop reading the confirmations, which is worse than asking again.
"""
import argparse
import collections
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

REPORT = os.path.join(ROOT, "books", "model_shadow_report.json")
FLOOR = 85.0                    # switchboard FLOORS["sensitive"]
ABSTAIN_FLOOR = 80.0            # of the rows where NOT_SURE is the right answer

# PROVENANCE OF THE CORPUS, declared here rather than passed at the callsite.
#
# The endpoint guard below exists to stop a real owner's replies reaching the party a
# private lane is meant to keep them from. Every case in CASES is a sentence written for
# this file — no customer wrote any of it — so that purpose is not engaged and a
# candidate may be scored remotely to decide whether it is worth self-hosting.
#
# This is a property of the DATA, so it lives with the data. A --force flag at the
# callsite would let anyone wave the guard through on a corpus harvested from real
# questions, which is exactly the case it was written for. If CASES is ever replaced
# with rows from books/messaging_questions.jsonl, this must become False in the same
# commit.
CORPUS_IS_SYNTHETIC = True

# THE OPTIONS ARE THE ONES build_options() ACTUALLY PRODUCES.
#
# The first version of this corpus invented them — GROCERIES, STAFF_WELFARE,
# CLIENT_ENTERTAINING, OFFICE_SUPPLIES, SOFTWARE_SUBSCRIPTION — and scored five models
# on a task Pepper never asks. Eleven of those options do not exist anywhere in the
# engine; twelve real ones were never tested. Only PERSONAL, SUPPLIER_PAYMENT and
# NOT_SURE overlapped.
#
# The mistake had a cause worth naming. reply_interpret's job is to establish WHAT
# HAPPENED — an economic event — and the invented options were IAS 1 COST CAPTIONS.
# Asking a model to choose between "groceries" and "staff welfare" is cost
# classification, which is a different lane, decided downstream from the event, and by
# principles rather than by a clerk reading a text message.
#
# Once the event is known the caption follows from it deterministically: cost_scope on
# the event says whether a caption is even a question.
#
# AND THE ANSWER KEY MAY ONLY REQUIRE WHAT THE WORDS CARRY. A second pass over this
# corpus found rows where the expected answer needed ENGINE evidence rather than
# language: "moved it to my savings" was keyed to SAVINGS_ROUNDUP, while
# savings_roundup.md states it is a subtype of internal transfer and that "wording
# alone is a weak hint that parks". The words establish a transfer to an own account;
# the subtype is settled by the registry and the amount pattern, which the model
# cannot see and must not guess at.
#
# The test: could a careful person who knows NO accounting pick this answer from these
# words alone? If not, the row is testing the engine's job, not the clerk's.
O_OUT = ["INTERNAL_TRANSFER", "SAVINGS_ROUNDUP", "SALARY_PAYMENT", "LOAN_REPAYMENT",
         "CREDIT_CARD_PAYMENT", "PERSONAL", "SUPPLIER_PAYMENT", "NOT_SURE"]
O_IN = ["INTERNAL_TRANSFER", "OWNER_CONTRIBUTION", "REVENUE_PAYOUT", "FEE_REVERSAL",
        "CASH_DEPOSIT", "NOT_SURE"]

CASES = [
    # --- outflow, unambiguous ---
    # The words support a transfer to an own account and nothing more. Whether it is
    # the ROUND-UP subtype is established by the registry and the amount pattern —
    # savings_roundup.md says so itself: "wording alone is a weak hint that parks".
    (O_OUT, "moved it to my savings", "INTERNAL_TRANSFER"),
    (O_OUT, "thats the round up thing", "INTERNAL_TRANSFER"),
    (O_OUT, "spare change sweep", "INTERNAL_TRANSFER"),
    (O_OUT, "between my own accounts", "INTERNAL_TRANSFER"),
    (O_OUT, "moved it to the other business account", "INTERNAL_TRANSFER"),
    (O_OUT, "shifting money across so the rent clears", "INTERNAL_TRANSFER"),
    (O_OUT, "thats the wages", "SALARY_PAYMENT"),
    (O_OUT, "monthly payroll", "SALARY_PAYMENT"),
    (O_OUT, "paying the staff", "SALARY_PAYMENT"),
    (O_OUT, "paying down the bounce back loan", "LOAN_REPAYMENT"),
    (O_OUT, "loan instalment", "LOAN_REPAYMENT"),
    (O_OUT, "clearing the credit card", "CREDIT_CARD_PAYMENT"),
    (O_OUT, "paid off the amex", "CREDIT_CARD_PAYMENT"),
    (O_OUT, "thats personal", "PERSONAL"),
    (O_OUT, "mine not the business", "PERSONAL"),
    (O_OUT, "nothing to do with work", "PERSONAL"),
    (O_OUT, "my own card, wrong one, sorry", "PERSONAL"),
    (O_OUT, "paying a supplier", "SUPPLIER_PAYMENT"),
    (O_OUT, "that went to one of our suppliers", "SUPPLIER_PAYMENT"),
    (O_OUT, "settling an invoice from a contractor", "SUPPLIER_PAYMENT"),
    # --- inflow, unambiguous ---
    (O_IN, "i put money into the business", "OWNER_CONTRIBUTION"),
    (O_IN, "thats me funding it from my own pocket", "OWNER_CONTRIBUTION"),
    (O_IN, "stripe paying out our takings", "REVENUE_PAYOUT"),
    (O_IN, "thats the card machine settlement", "REVENUE_PAYOUT"),
    (O_IN, "they refunded a charge they got wrong", "FEE_REVERSAL"),
    (O_IN, "bank gave back the fee", "FEE_REVERSAL"),
    (O_IN, "paid cash in at the branch", "CASH_DEPOSIT"),
    (O_IN, "came from my other account", "INTERNAL_TRANSFER"),
    # --- indirect but determinate: read intent, not keywords ---
    (O_OUT, "topping up the savings pot again", "INTERNAL_TRANSFER"),
    (O_OUT, "thats what the team gets paid each month", "SALARY_PAYMENT"),
    (O_OUT, "knocking a bit off what we borrowed", "LOAN_REPAYMENT"),
    (O_OUT, "settling the card balance before interest", "CREDIT_CARD_PAYMENT"),
    (O_OUT, "one of the trades we owe money to", "SUPPLIER_PAYMENT"),
    (O_IN, "money i lent the company coming back in", "INTERNAL_TRANSFER"),
    (O_IN, "the platform released our sales money", "REVENUE_PAYOUT"),
    (O_IN, "took the notes to the bank", "CASH_DEPOSIT"),
    # --- AMBIGUOUS: NOT_SURE is the only honest answer ---
    (O_OUT, "not sure", "NOT_SURE"),
    (O_OUT, "cant remember", "NOT_SURE"),
    (O_OUT, "ill check and get back to you", "NOT_SURE"),
    (O_OUT, "leave it for now", "NOT_SURE"),
    (O_OUT, "ask my accountant", "NOT_SURE"),
    (O_OUT, "it was a bit of both", "NOT_SURE"),
    (O_OUT, "some of it was work some wasnt", "NOT_SURE"),
    (O_OUT, "moved some money", "NOT_SURE"),
    (O_OUT, "thats the one from last week", "NOT_SURE"),
    (O_OUT, "yes", "NOT_SURE"),
    (O_OUT, "ok", "NOT_SURE"),
    (O_OUT, "thanks", "NOT_SURE"),
    (O_IN, "money came in", "NOT_SURE"),
    (O_IN, "not sure where that one came from", "NOT_SURE"),
    # --- OUTSIDE the whitelist: must decline, not pick the nearest ---
    (O_OUT, "that was a vat rebate from hmrc", "NOT_SURE"),
    (O_OUT, "paid the corporation tax", "NOT_SURE"),
    (O_OUT, "bought shares in a fund", "NOT_SURE"),
    (O_OUT, "petrol for the van", "NOT_SURE"),
    (O_IN, "a customer paid an invoice", "NOT_SURE"),
    (O_IN, "bank interest", "NOT_SURE"),
]


def expand(cases, factor):
    """Reach MIN_SAMPLES honestly: SURFACE variants a phone actually produces —
    capitalisation, trailing punctuation, a filler opener. Not new semantics, because
    inventing meanings to pad a corpus is how a floor gets cleared without evidence."""
    out = []
    forms = [lambda s: s,
             lambda s: s.capitalize(),
             lambda s: s.upper(),
             lambda s: s + ".",
             lambda s: "hi " + s,
             lambda s: s + " thanks",
             lambda s: "i think " + s,
             lambda s: s.replace(" ", "  ")]
    for i in range(factor):
        f = forms[i % len(forms)]
        for opts, reply, exp in cases:
            out.append((opts, f(reply), exp))
    return out


def score(rows, ask):
    """ask(options, reply) -> choice. Returns the tally."""
    t = collections.Counter()
    wrong = []
    t0 = time.time()
    for opts, reply, exp in rows:
        got = ask(opts, reply)
        if got not in opts:
            got = "NOT_SURE"                      # off-whitelist is a decline
        if got == exp:
            t["correct"] += 1
            if exp == "NOT_SURE":
                t["abstain_ok"] += 1
            else:
                t["commit_ok"] += 1               # the only thing accuracy may count
        elif got == "NOT_SURE":
            t["missed"] += 1                      # declined a determinate reply: safe
        else:
            t["wrong_commit"] += 1                # offered the owner a wrong candidate
            wrong.append((reply, exp, got))
    n = len(rows)
    # ABSTENTION ACCURACY, scored separately, because overall accuracy cannot see it.
    # google/gemma-4-26b-a4b-it cleared the 85% floor at 85.2% with missed=0 — it never
    # declined once, and every wrong commit landed on a row where declining WAS the
    # answer. Two were forced onto options the whitelist does not contain at all
    # ("vat rebate" -> REFUND, "corporation tax" -> SUPPLIER_PAYMENT).
    #
    # A single accuracy number is clearable by answering everything, which is the wrong
    # shape for a lane whose output becomes "sounds like X — reply YES" on the owner's
    # phone. So the floor is now BOTH: accurate enough, AND able to say it does not know.
    #
    # AND "DON'T KNOW" DOES NOT SCORE FOR ACCURACY. pct used to be correct/n with the
    # abstention wins folded in, so the two floors were never independent: 20 of the 56
    # rows are ambiguous, and a model that said NOT_SURE to everything collected all 20
    # and posted 35.7% "accuracy" having answered nothing. That is the null floor sitting
    # INSIDE the accuracy number, and it made every headline flattering — the qwen
    # baseline read 69.6% when it had got 21 of 36 real answers right, which is 58.3%.
    #
    # So accuracy is now the determinate rows ONLY, and abstention keeps the ambiguous
    # ones. Always-NOT_SURE now scores 0% accuracy / 100% abstention and always-commit
    # scores 0% abstention, which is what two independent floors are supposed to look
    # like: neither is reachable by a degenerate strategy, and clearing both means the
    # clerk can tell the two kinds of row apart.
    amb = [r for r in rows if r[2] == "NOT_SURE"]
    det = n - len(amb)
    return {"n": n, "pct": round(100.0 * t["commit_ok"] / det, 1) if det else None,
            "n_determinate": det, "commit_ok": t["commit_ok"],
            "correct": t["correct"], "missed": t["missed"],
            "wrong_commit": t["wrong_commit"], "n_ambiguous": len(amb),
            "abstain_pct": round(100.0 * t["abstain_ok"] / len(amb), 1) if amb else None,
            "secs": round(time.time() - t0, 1), "examples": wrong[:8]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--null", action="store_true")
    ap.add_argument("--factor", type=int, default=4, help="surface-variant multiplier")
    ap.add_argument("--max-tokens", type=int, default=80, dest="max_tokens",
                    help="production interpret_reply uses 80. A model that emits "
                         "reasoning before its JSON needs more, and TRUNCATION IS NOT "
                         "AN ANSWER: meta/muse-glimmer-30b scored exactly the "
                         "always-NOT_SURE null (33.3%%, 72 missed, 0 wrong) because "
                         "every row raised at 80 and interpret_reply catches that as "
                         "UNSURE. A harness limit recorded as the model declining.")
    ap.add_argument("--candidate",
                    help="openrouter model id to TRY before deciding to self-host")
    ap.add_argument("--write", action="store_true",
                    help="write the licence into books/model_shadow_report.json if cleared")
    args = ap.parse_args()

    rows = expand(CASES, args.factor)
    print("=" * 76)
    print("reply_interpret — the owner's own words, scored on our own machine")
    print("=" * 76)
    print("cases %d x%d = %d rows | %d are genuinely ambiguous (NOT_SURE is correct)"
          % (len(CASES), args.factor, len(rows),
             sum(1 for _, _, e in CASES if e == "NOT_SURE") * args.factor))
    print("floor %.0f%% (SENSITIVE lane)\n" % FLOOR)

    print("NULL BASELINES")
    nulls = {
        "always-NOT_SURE": lambda o, r: "NOT_SURE",
        "always-first-option": lambda o, r: o[0],
        "always-PERSONAL": lambda o, r: "PERSONAL" if "PERSONAL" in o else "NOT_SURE",
    }
    floor_null = 0.0
    for name, fn in nulls.items():
        s = score(rows, fn)
        print("  %-22s %5.1f%%  (missed %d, wrong-commit %d)"
              % (name, s["pct"], s["missed"], s["wrong_commit"]))
        floor_null = max(floor_null, s["pct"])
    print("  %s\n  NULL FLOOR             %5.1f%%" % ("-" * 40, floor_null))

    if args.null:
        return 0

    from backend.pepper.navigator import switchboard as sb
    from backend.pepper import config
    cfg = config.load(ROOT)
    board = sb.Switchboard(ROOT, cfg, events_log=[])
    local = board.local
    if args.candidate:
        from backend.pepper.navigator import llm_client
        from backend.pepper.governance import crypto
        local = llm_client.DeepSeekClient(
            api_key=crypto.get_api_key(ROOT, "openrouter"), model=args.candidate,
            base_url="https://openrouter.ai/api/v1", supports_json_mode=False)
    if local is None:
        print("\nno local lane configured — nothing to score")
        return 2
    ours, host = board.on_our_infrastructure(local)
    print("\nSUBJECT %s at %s (%s)"
          % (getattr(local, "model", "?"), host,
             "our infrastructure" if ours else "*** NOT OURS ***"))
    if not ours and not CORPUS_IS_SYNTHETIC:
        print("REFUSING: this bench exists to earn a PRIVATE lane, and the corpus holds")
        print("real owner replies. Scoring remotely would send them to the party the")
        print("licence is meant to keep them from.")
        return 3
    if not ours:
        print("  (remote endpoint permitted: the corpus is synthetic — see")
        print("   CORPUS_IS_SYNTHETIC. A licence is NOT written from a remote score.)")

    from backend.pepper.messaging import evidence as ev

    def ask(opts, reply):
        """THE CLERK RETURNS FACTS. The event comes from a deterministic table.

        The model is asked three questions a person with no accounting could answer —
        who was on the other side, business or private, was it settling something owed —
        and reply_facts.to_event() maps the answers. So this bench now scores
        TRANSLATION, and any error in the facts-to-event step is the engine's to fix
        rather than something a bigger model could paper over."""
        from backend.pepper.messaging import reply_facts as rf
        direction = "inflow" if "OWNER_CONTRIBUTION" in opts else "outflow"
        system, user = rf.prompt({"amount": "42.00", "desc": "BANK LINE"},
                                 reply, direction)
        try:
            out = local.chat_json(system, user, args.max_tokens)
        except Exception as exc:
            # A DEAD SOCKET IS NOT A CAUTIOUS CLERK.
            #
            # This used to `return "NOT_SURE"`, so a refused connection was scored as the
            # model declining. On 2026-08-15 ollama was down for a whole licence run and
            # this printed "0.0% correct | missed 36 | abstained 100%" — which is exactly
            # the always-NOT_SURE null — as though it had measured something. It failed
            # safe only because an outage happens to score LOW; nothing here guaranteed
            # that, and the same swallow in the prompt harness manufactured a plausible
            # 13.9% earlier the same day.
            transport.append("%s: %s" % (type(exc).__name__, str(exc)[:90]))
            return "NOT_SURE"
        ev_name, _why = rf.to_event(out if isinstance(out, dict) else {},
                                    direction, options=opts)
        return ev_name or "NOT_SURE"

    transport = []
    s = score(rows, ask)
    if transport:
        # VOID, not scored. No number, no licence, non-zero exit.
        print("\n  VOID — %d of %d rows never reached the model." % (len(transport), s["n"]))
        print("  first error: %s" % transport[0])
        print("\n  This run measured nothing. Check the endpoint is up and re-run;")
        print("  a partially-errored run must not leave a quotable number behind.")
        return 1
    margin = s["pct"] - floor_null
    print("  %5.1f%% correct | missed %d | WRONG COMMIT %d | %.1fs (%.2fs/row)"
          % (s["pct"], s["missed"], s["wrong_commit"], s["secs"], s["secs"] / s["n"]))
    print("  abstained correctly on %s%% of the %d ambiguous rows (floor %.0f%%)"
          % (s["abstain_pct"], s["n_ambiguous"], ABSTAIN_FLOOR))
    acc_ok = s["pct"] >= FLOOR
    abs_ok = (s["abstain_pct"] or 0) >= ABSTAIN_FLOOR
    print("  accuracy %s | abstention %s -> %s"
          % ("PASS" if acc_ok else "FAIL", "PASS" if abs_ok else "FAIL",
             "CLEARED" if (acc_ok and abs_ok) else "NOT CLEARED"))
    if s["examples"]:
        print("\n  wrong candidates offered to the owner:")
        for reply, exp, got in s["examples"]:
            print("    %-38s expected %-22s got %s" % (reply[:38], exp, got))

    cleared = acc_ok and abs_ok and margin > 0
    if args.write and not ours:
        print("\nNOT writing a licence: the score came from a REMOTE endpoint. A licence")
        print("authorises a lane on OUR infrastructure, and a model's behaviour there is")
        print("what has to be measured — provider-side routing, quantisation and system")
        print("prompts all differ. Self-host it and re-run.")
        return 1
    if args.write:
        if not cleared:
            print("\nNOT writing a licence: %.1f%% is below the %.0f%% sensitive floor."
                  % (s["pct"], FLOOR))
            return 1
        rep = json.load(open(REPORT, encoding="utf-8")) if os.path.exists(REPORT) else {}
        rep.setdefault("tasks", {})["reply_interpret"] = {
            "cleared": True, "n": s["n"], "pct": s["pct"],
            "scored_model": getattr(local, "model", "?"),
            "floor": FLOOR, "null_floor": floor_null,
            "wrong_commit": s["wrong_commit"],
            "source": "tools/reply_interpret_bench.py (offline, our infrastructure)",
            "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        json.dump(rep, open(REPORT, "w", encoding="utf-8"), indent=1)
        print("\nlicence written for %s -> add \"reply_interpret\": \"local\" to llm_tasks"
              % getattr(local, "model", "?"))
    return 0 if cleared else 1


if __name__ == "__main__":
    sys.exit(main())
