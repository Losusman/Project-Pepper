"""What the clerk actually hands the engine, in full, per model.

    py tools/clerk_transcript.py --n 5

A score says how often a model was right. It does not show WHAT it said, and the two
failures that mattered most in this lane were only visible in the words: a model picking
a plausible option, and a model answering an accounting question it should never have
been asked. So this writes the whole hand-off — the owner's sentence, the four facts the
clerk extracted, and the event the deterministic table produced from them.

The event column is not the model's answer. It is what the TABLE produced from the
model's facts, which is the point of the split: if the facts are right and the event is
wrong, the table is at fault and no larger model would have helped.
"""
import argparse
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))
OUT = os.path.join(ROOT, "books", "clerk_transcript.txt")

MODELS = [("qwen2.5:3b", None, 250),
          ("qwen/qwen-2.5-7b-instruct", "qwen/qwen-2.5-7b-instruct", 250),
          ("meta/muse-glimmer-30b", "meta/muse-glimmer-30b", 450)]


def client_for(remote):
    from backend.pepper.navigator import switchboard as sb
    from backend.pepper.navigator import llm_client
    from backend.pepper.governance import crypto
    from backend.pepper import config
    if remote is None:
        return sb.Switchboard(ROOT, config.load(ROOT), events_log=[]).local
    return llm_client.DeepSeekClient(
        api_key=crypto.get_api_key(ROOT, "openrouter"), model=remote,
        base_url="https://openrouter.ai/api/v1", supports_json_mode=False)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=5)
    args = ap.parse_args()

    from backend.pepper.messaging import reply_facts as rf
    import reply_interpret_bench as bench

    # A spread rather than the first N: one of each shape, so the transcript shows the
    # easy case, the indirect case and the one that must be declined.
    picks, seen = [], set()
    for opts, reply, exp in bench.CASES:
        if exp not in seen:
            seen.add(exp)
            picks.append((opts, reply, exp))
        if len(picks) >= args.n:
            break

    lines = ["CLERK TRANSCRIPT — what each model hands the engine",
             "=" * 78,
             "",
             "reply      what the owner typed",
             "facts      what the clerk extracted (the clerk's ONLY output)",
             "-> event   what the DETERMINISTIC table produced from those facts",
             "           (not the model's answer — if facts are right and this is wrong,",
             "            the table is at fault)",
             ""]

    for label, remote, toks in MODELS:
        try:
            cli = client_for(remote)
        except Exception as e:
            lines += ["=" * 78, "%s — UNAVAILABLE (%s)" % (label, str(e)[:50]), ""]
            continue
        if cli is None:
            lines += ["=" * 78, "%s — no client" % label, ""]
            continue
        lines += ["=" * 78, "MODEL: %s" % label, "=" * 78, ""]
        for opts, reply, exp in picks:
            direction = "inflow" if "OWNER_CONTRIBUTION" in opts else "outflow"
            system, user = rf.prompt({"amount": "42.00", "desc": "BANK LINE"},
                                     reply, direction)
            t0 = time.time()
            try:
                raw = cli.chat_json(system, user, toks)
            except Exception as e:
                lines += ['  reply    "%s"' % reply,
                          "  facts    ERROR %s" % str(e)[:56], ""]
                continue
            facts = rf.clean(raw if isinstance(raw, dict) else {})
            ev, why = rf.to_event(facts, direction, options=opts)
            mark = "OK " if (ev or "NOT_SURE") == exp else "XX "
            lines += ['  reply    "%s"' % reply,
                      "  facts    counterparty=%-16s nature=%-9s settles=%-8s whose=%s"
                      % (facts["counterparty"], facts["nature"],
                         facts["settles_existing"], facts["whose_money"]),
                      "  -> event %s%-20s expected %-20s (%.1fs)"
                      % (mark, ev or "NOT_SURE", exp, time.time() - t0),
                      "           %s" % why,
                      ""]
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print("\n".join(lines[-40:]))
    print("\n-> %s" % OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
