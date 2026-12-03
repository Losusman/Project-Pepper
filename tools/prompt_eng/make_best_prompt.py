"""Emit best_prompt.py from a measured variant, so the deliverable cannot drift from
what was actually scored.

    py make_best_prompt.py v8_merged            uses results/v8_merged_f1.json if present

Regenerating after every improvement is one command, which is the point: a winner must
never live only in someone's head.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import variants as V                                          # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))

HEADER = '''"""reply_interpret clerk prompt — DROP-IN replacement for the SYSTEM constant and
prompt() in backend/pepper/messaging/reply_facts.py.

Nothing else changes. The four vocabularies, clean(), to_event() and the corpus are
untouched; this file is only the wording the clerk is given.

    from best_prompt import SYSTEM, prompt      # same signature, same return shape

SUBJECT AND SCORE
{score_block}

MEASURED ON: qwen2.5:7b at http://127.0.0.1:11434/v1, temperature=0, seed=7,
max_tokens=80, NO response_format — matching production, whose llm_shadow block omits
supports_json_mode. Scored by tools/reply_interpret_bench.py's own score() through the
real to_event(), so these numbers cannot drift from the bench.

ACCURACY IS COMMITTAL ACCURACY: commit_ok / 36 determinate rows. "Don't know" does not
score. Abstention is scored separately over the 20 ambiguous rows. Floors 85% / 80%.

================================ DESIGN DECISIONS ================================

Each is here because the oracle (oracle.py, which brute-forces all 297 fact
combinations through the real table for every row) or an observed failure demanded it.

1. THE "UNKNOWN IS USUALLY RIGHT" LINE WAS REMOVED, AND ITS PRESSURE RE-AIMED.
   Production said unknown "is the correct answer far more often than not". Measured
   effect: the clerk answered counterparty=unknown to "between my own accounts" and
   "monthly payroll". 14 of the baseline's 17 wrong rows were repairable by changing
   counterparty alone, and 12 of them were misses, not wrong commits.
   The oracle also shows that on OUTFLOW rows the abstain rows are protected by
   counterparty=unknown and NOT by nature — nature in {{business, unknown}} both
   abstain. So the "say unknown" pressure belongs on counterparty only, where it is
   load-bearing, and is pure loss on nature, where it costs the three SUPPLIER_PAYMENT
   rows (supplier + nature=unknown parks).

2. RULE 1 SPLITS ON RELATIONSHIP vs COMMODITY, NOT ON DIRECTNESS OF WORDING.
   An earlier draft carried two rules that contradicted each other — "what the money
   was spent on does NOT tell you who received it" (so "petrol for the van" is not a
   supplier) alongside "what the money was for DOES tell you who received it" (so
   "monthly payroll" is the staff). Both are true of different replies and a 7B has no
   way to resolve the pair. What actually separates them is the KIND OF NOUN: wages,
   loan, card, my other account name a RELATIONSHIP; petrol, laptop, lunch name a
   COMMODITY. Merging the two rules on that discriminator is the single largest
   structural change in this prompt.

3. BOTH DIRECTIONS OF ERROR ARE NAMED (RULE 2).
   A prompt that only warns against inventing a counterparty produces a clerk that
   refuses to record one. Since accuracy now counts only committal answers, and
   abstention had ~10 points of slack above its floor, the prompt says explicitly that
   refusing an answer the words gave is as much a failure as inventing one.

4. whose_money GOT AN EXIT.
   Production asked "the business's own takings, or the owner's personal money?" —
   two doors and no exit. Measured effect: the baseline answered business_takings on
   nearly every row INCLUDING outflows, which turned "bank gave back the fee" into
   CASH_DEPOSIT. The rewrite makes unknown an explicit, encouraged third answer and
   says outright that any money going OUT is unknown.

5. WORKED EXAMPLES ARE ASSERTED AGAINST THE REAL TABLE.
   to_event() changed during this work and silently invalidated two examples — "cash
   in over the counter" as own_account returns INTERNAL_TRANSFER under the new
   precedence, not CASH_DEPOSIT. Examples now declare the event they claim to produce
   and _build_examples() raises at import if the table disagrees. No example is a
   corpus sentence; they are paraphrases that teach a rule.

6. TWO ROWS ARE CONCEDED ON PURPOSE.
   "bank interest" expects NOT_SURE but its four facts are identical to the two rows
   where FEE_REVERSAL is correct — same facts, different correct answers, so no prompt
   can separate them. An earlier draft won it by telling the clerk to answer unknown
   for interest; that was REMOVED, because it buys a row by teaching the clerk to
   withhold a fact it knows, which is exactly what this module was split out to stop.
   "money i lent the company coming back in" is reachable only via own_account, which
   no plain reading gives. Effective ceiling is therefore 35/36 = 97.2%, not 100%.
"""
'''

BODY = '''

def prompt(item, reply, direction="outflow"):
    """(system, user) for the clerk. The whitelist IS the safety model, as everywhere.

    Same signature and same return shape as the production prompt(). All FOUR facts
    are always asked for: to_event() ignores whose_money on an outflow today, but a
    prompt that quietly stops asking is how the last bug got in.
    """
    return SYSTEM, (
{user_body}
        % (direction, item.get("amount", "?"), str(item.get("desc", ""))[:60],
           str(reply)[:300], ", ".join(COUNTERPARTY), ", ".join(NATURE),
           ", ".join(SETTLES), ", ".join(WHOSE)))
'''


def main():
    name = sys.argv[1] if len(sys.argv) > 1 else "v8_merged"
    var = V.VARIANTS[name]
    system, _user = var["prompt"]({"amount": "42.00", "desc": "BANK LINE"},
                                  "REPLY", "outflow")

    res = os.path.join(HERE, "results", "%s_f1.json" % name)
    if os.path.exists(res):
        s = json.load(open(res, encoding="utf-8"))["score"]
        block = ("Variant %s — MEASURED: accuracy %.1f%% (%d/%d determinate commits),\n"
                 "abstention %.1f%% (%d ambiguous rows), missed %d, wrong commit %d, "
                 "n=%d.\n%s"
                 % (name, s["pct"], s["commit_ok"], s["n_determinate"],
                    s["abstain_pct"] or 0, s["n_ambiguous"], s["missed"],
                    s["wrong_commit"], s["n"],
                    "BOTH FLOORS CLEARED." if (s["pct"] >= 85 and
                                               (s["abstain_pct"] or 0) >= 80)
                    else "DOES NOT CLEAR BOTH FLOORS."))
    else:
        block = ("Variant %s — *** NOT YET MEASURED AT TIME OF WRITING ***\n"
                 "It is the leading candidate by design reasoning and by a 14-row hard-"
                 "subset\nprobe of its predecessor (9/14). The only fully measured "
                 "variant so far is the\nproduction baseline: 58.3%% accuracy (21/36) "
                 "/ 90.0%% abstention, 12 missed,\n5 wrong commit. DO NOT quote this "
                 "file's prompt as a proven winner until\nresults/%s_f1.json exists."
                 % (name, name))

    # the user-message template, re-derived from the variant so it cannot drift
    lines = []
    tmpl = _user.replace("outflow", "%s", 1).replace("42.00", "%s", 1)
    tmpl = tmpl.replace("BANK LINE", "%s", 1).replace("REPLY", "%s", 1)
    tmpl = tmpl.replace(", ".join(V.rf.COUNTERPARTY), "%s")
    tmpl = tmpl.replace(", ".join(V.rf.NATURE), "%s")
    tmpl = tmpl.replace(", ".join(V.rf.SETTLES), "%s")
    tmpl = tmpl.replace(", ".join(V.rf.WHOSE), "%s")
    for i, ln in enumerate(tmpl.split("\n")):
        lines.append("        %s%s" % (json.dumps(ln + ("\n" if i < len(
            tmpl.split("\n")) - 1 else "")), ""))
    user_body = "\n".join(lines)

    out = [HEADER.format(score_block=block)]
    out.append("COUNTERPARTY = %r\n" % (V.rf.COUNTERPARTY,))
    out.append("NATURE = %r\n" % (V.rf.NATURE,))
    out.append("SETTLES = %r\n" % (V.rf.SETTLES,))
    out.append("WHOSE = %r\n" % (V.rf.WHOSE,))
    out.append("\nSYSTEM = (\n")
    # splitlines(True), NOT split("\n"). The old form appended a newline to EVERY
    # element including the empty tail that split() leaves on a string ending in "\n",
    # so the emitted SYSTEM carried one trailing blank line the measured prompt never
    # had. The deliverable was not the thing that was scored. Caught by the round-trip
    # assertion below, which is now the reason that assertion exists.
    for ln in system.splitlines(True):
        out.append("    %s\n" % json.dumps(ln))
    out.append(")\n")
    out.append(BODY.format(user_body=user_body))
    path = os.path.join(HERE, "best_prompt.py")
    open(path, "w", encoding="utf-8").write("".join(out))

    # ROUND-TRIP OR IT DID NOT HAPPEN. A generated deliverable that differs by so much
    # as one character from the variant that was measured is a prompt with no score.
    sys.path.insert(0, HERE)
    for mod in ("best_prompt",):
        sys.modules.pop(mod, None)
    import best_prompt                                         # noqa: E402
    item = {"amount": "42.00", "desc": "BANK LINE"}
    for direction in ("outflow", "inflow"):
        gs, gu = best_prompt.prompt(item, "a test reply", direction)
        ws, wu = var["prompt"](item, "a test reply", direction)
        if gs != ws or gu != wu:
            raise SystemExit(
                "ABORT: best_prompt.py does not reproduce %s on a %s row. The file has "
                "been written but MUST NOT be shipped as the measured prompt."
                % (name, direction))
    print("wrote best_prompt.py from %s (round-trips exactly, both directions)" % name)
    print(block)


if __name__ == "__main__":
    main()
