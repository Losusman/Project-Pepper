"""Can a candidate write the question Pepper puts on the owner's phone?

    py tools/question_word_bench.py --null                baselines only
    py tools/question_word_bench.py                       the configured local model
    py tools/question_word_bench.py --candidate <model>   an OpenRouter candidate

THE CORPUS IS REAL, ON THE FOUNDER'S EXPLICIT DECISION

books/model_eval_set.jsonl holds 266 question_word rows harvested from the founder's own
bank feed — the corpus qwen2.5:3b earned its licence on. Scoring a remote candidate
against it sends those descriptions to a third party.

The founder decided to accept that, and the reason that holds is "this is my own data
and I accept the transfer for a one-off evaluation" — NOT "we will self-host later, so
there is no issue". Self-hosting afterwards does not un-send anything. The distinction
is recorded because the second reason would generalise to customer data and the first
does not.

A remote score still cannot write a licence. That is measured on our own metal.

THE CONSTRAINT IS THE ANSWER KEY

question_word has no reference answer and does not need one. compliant_sentence() is a
RULE — a short question, no emoji, and every digit-run in it must appear in the
description. That rule is the production gate: whatever fails it is dropped and the
plain template is sent instead. So the score is simply how often a model clears the gate
that already exists.

AND COMPLIANCE ALONE IS A DEGENERATE FLOOR

"Is this right?" passes every clause of compliant_sentence and tells the owner nothing.
A model could score 100% by asking that 216 times. So the second floor is GROUNDING: the
question must name something from the description, because the description is the only
handle the owner has on WHICH payment is being asked about. A compliant question that
could refer to any transaction has not done the job.

Both floors, like reply_interpret. One measures the rule, the other measures whether
clearing the rule was worth anything.
"""
import argparse
import os
import re
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

COMPLY_FLOOR = 85.0             # switchboard FLOORS["sensitive"]
GROUND_FLOOR = 70.0             # of the compliant questions, how many name the item

# The rows are the founder's own, sent remotely on their explicit decision. This flag
# must return to False the moment the corpus contains any CUSTOMER's descriptions —
# a founder may consent for themselves and cannot consent for a tenant.
CORPUS_IS_FOUNDER_OWN = True

def load_cases(limit=None):
    """(desc, amount, known) from the REAL question_word rows the licence was earned on."""
    import json
    path = os.path.join(ROOT, "books", "model_eval_set.jsonl")
    out = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("task") != "question_word":
                continue
            item = (r.get("input") or {}).get("item") or {}
            desc = str(item.get("desc") or "").strip()
            if not desc:
                continue
            out.append((desc, str(item.get("amount") or "0"),
                        str((r.get("input") or {}).get("known") or "unknown")))
            if limit and len(out) >= limit:
                break
    return out


CASES = load_cases()

# Words too generic to count as naming the item: a question containing only these has
# not told the owner which payment is being asked about.
_STOP = {"the", "a", "an", "of", "for", "and", "ltd", "plc", "limited", "uk", "co",
         "com", "www", "group", "direct", "services", "payment", "payments", "pymts"}


def content_tokens(desc):
    toks = re.findall(r"[a-z]{3,}", (desc or "").lower())
    return [t for t in toks if t not in _STOP]


def grounded(question, desc):
    """Does the question name something from the description?

    Prefix-matched, because a model that writes 'Travelodge' from 'WWW.TRAVELODGE.CO.UK'
    or 'Screwfix' from 'SCREWFIX DIRECT LTD' has done exactly the right thing — it read
    the bank string and produced the human name. Requiring an exact token would punish
    the behaviour we want."""
    q = (question or "").lower()
    for t in content_tokens(desc):
        if t in q:
            return True
        for n in (6, 5, 4):                       # 'travelodge' -> 'travel', 'screwfix'
            if len(t) >= n and t[:n] in q:
                return True
    return False


NULLS = {
    "always-generic": "Is this a business expense?",
    "always-template": "Can you confirm what this payment was for?",
}


def score(rows, generate, verbose=False):
    from backend.pepper.messaging import evidence as ev
    t0 = time.time()
    comply = ground = 0
    bad = []
    for desc, amount, known in rows:
        q = generate(desc, amount, known)
        ok = ev.compliant_sentence(q, desc)
        if ok:
            comply += 1
            if grounded(ok, desc):
                ground += 1
            else:
                bad.append((desc, ok, "compliant but names nothing"))
        else:
            bad.append((desc, (q or "")[:60], "REJECTED by compliant_sentence"))
        if verbose:
            print("    %-26s %s" % (desc[:26], (ok or q or "")[:64]))
    n = len(rows)
    return {"n": n, "comply": comply, "ground": ground,
            "comply_pct": round(100.0 * comply / n, 1),
            "ground_pct": round(100.0 * ground / comply, 1) if comply else 0.0,
            "secs": round(time.time() - t0, 1), "bad": bad[:8]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--candidate")
    ap.add_argument("--null", action="store_true")
    ap.add_argument("--max-tokens", type=int, default=90, dest="max_tokens")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()

    print("=" * 74)
    print("question_word — the sentence Pepper puts on the owner's phone")
    print("=" * 74)
    print("cases %d | floors: %.0f%% compliant, %.0f%% of those GROUNDED"
          % (len(CASES), COMPLY_FLOOR, GROUND_FLOOR))
    print("corpus: the real rows from the founder's own feed\n")

    print("NULL BASELINES")
    for name, fixed in NULLS.items():
        s = score(CASES, lambda d, a, k, f=fixed: f)
        print("  %-18s %5.1f%% compliant · %5.1f%% grounded"
              % (name, s["comply_pct"], s["ground_pct"]))
    print("  " + "-" * 46)
    print("  a fixed sentence can clear COMPLIANCE outright — which is exactly why")
    print("  grounding is scored separately.\n")
    if args.null:
        return 0

    from backend.pepper.navigator import switchboard as sb
    from backend.pepper import config
    from backend.pepper.messaging import evidence as ev
    board = sb.Switchboard(ROOT, config.load(ROOT), events_log=[])
    client = board.local
    label = getattr(board.local, "model", None)
    if args.candidate:
        from backend.pepper.navigator import llm_client
        from backend.pepper.governance import crypto
        client = llm_client.DeepSeekClient(
            api_key=crypto.get_api_key(ROOT, "openrouter"), model=args.candidate,
            base_url="https://openrouter.ai/api/v1", supports_json_mode=False)
        label = args.candidate
    if client is None:
        print("no local lane configured and no --candidate given")
        return 2

    ours, host = board.on_our_infrastructure(client)
    print("SUBJECT %s at %s%s" % (label, host, "" if ours else "  (*** NOT OURS ***)"))
    if not ours and not CORPUS_IS_FOUNDER_OWN:
        print("REFUSING: a customer's descriptions must not be scored remotely.")
        return 3
    if not ours:
        print("  (remote permitted: the founder's OWN rows, by their decision. "
              "A licence is NOT written from a remote score.)")

    def generate(desc, amount, known):
        item = {"desc": desc, "amount": amount, "date": "2026-08-14", "event": "UNKNOWN"}
        system, user = ev.question_prompt(item, known)
        try:
            out = client.chat_json(system, user, args.max_tokens)
        except Exception:
            return None
        if not isinstance(out, dict):
            return str(out)
        return (out.get("sentence") or out.get("question") or out.get("text")
                or out.get("_raw") or "")

    s = score(CASES, generate, verbose=args.verbose)
    print("  %5.1f%% compliant (%d/%d) · %5.1f%% of those grounded (%d/%d) · %.1fs"
          % (s["comply_pct"], s["comply"], s["n"],
             s["ground_pct"], s["ground"], s["comply"], s["secs"]))
    c_ok = s["comply_pct"] >= COMPLY_FLOOR
    g_ok = s["ground_pct"] >= GROUND_FLOOR
    print("  compliance %s | grounding %s -> %s"
          % ("PASS" if c_ok else "FAIL", "PASS" if g_ok else "FAIL",
             "CLEARED" if (c_ok and g_ok) else "NOT CLEARED"))
    if s["bad"]:
        print("\n  where it went wrong:")
        for desc, q, why in s["bad"]:
            print("    %-24s %-38s %s" % (desc[:24], str(q)[:38], why))
    return 0


if __name__ == "__main__":
    sys.exit(main())
