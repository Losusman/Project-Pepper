"""Run the IFRS exam across OpenRouter models in priority batches, resumably.

    py tools/ifrs_bench_openrouter.py --plan            show the roster, spend nothing
    py tools/ifrs_bench_openrouter.py --batch 10        next 10 pending models, screen
    py tools/ifrs_bench_openrouter.py --batch 10 --full full exam for survivors
    py tools/ifrs_bench_openrouter.py --status          what is done, what is pending

THE BUDGET IS THE DESIGN CONSTRAINT
There is $1.70. A full 46-question exam is 46 answer calls plus 46 judge calls per
model; twenty models is roughly 1,840 calls. Spent evenly that is 8.5 cents a model,
which the cheap models fit inside and the large ones do not. So this does not spend
evenly.

SCREEN FIRST, THEN COMMIT — the same discipline the embedder study arrived at the
expensive way. A model sits SCREEN_N of the most discriminating questions first. Only
models that clear the null floor on the screen earn the full 46. A model that cannot
beat a constant answer on ten questions will not start beating it on forty-six, and
paying to confirm that is how a budget disappears without producing a decision.

THE SCREEN SET IS NOT THE EASY QUESTIONS. It is the ones that separate: the expert
band, plus every control case. A screen of easy questions ranks everything the same
and tells you nothing, which is the degenerate-metric failure in a new costume.

BUDGET IS ENFORCED, NOT ESTIMATED AFTERWARDS
Live rates come from OpenRouter's own /models endpoint at startup. Spend is checked
BEFORE each model and again after every call, against a hard ceiling with a reserve.
When the ceiling is reached the run stops cleanly and writes state — it does not
finish the batch and apologise.

RESUMABLE
Every model's outcome is written to books/ifrs_bench_state.json the moment it
finishes: status, score, margin over null, actual spend. Re-running skips anything
already done. Killing this mid-run loses at most one model.
"""
import argparse
import json
import os
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

CASES = os.path.join(ROOT, "the_mind", "cases", "ifrs_testset.jsonl")
STATE = os.path.join(ROOT, "books", "ifrs_bench_state.json")
DETAIL = os.path.join(ROOT, "books", "ifrs_bench_detail")

BUDGET_USD = 1.70
RESERVE_USD = 0.15          # never spend the last cents; leaves room to finish a model
SCREEN_N = 12

# Wall-clock budget per model. The spend ceiling bounds money and bounded nothing else:
# z-ai/glm-4.6 took 2,915 seconds for twelve questions against a ~230s median — a 12x
# outlier that consumed most of an hour on its own while the batch looked hung. The
# client caps a single call at 120s, so a slow model simply approaches that cap on
# every question and the truncation retry doubles it.
#
# A model abandoned on time is recorded as TIMEOUT and never scored. A partial score is
# worse than no score: it is not comparable to a model that answered everything, and it
# would sit in the ranking table looking like a result.
MODEL_TIME_BUDGET = int(os.environ.get("PEPPER_MODEL_SECS", 900))

# Priority order. The first block is the measured ranking from the 13-model priority
# smoke (books/5.5_openrouter_priority_open_models_smoke_summary.json) — a model that
# already scored well on Pepper's own tasks is the best prior for how it will do here.
# The second block is untested candidates worth a look. The three that scored NEGATIVE
# on the smoke are last: they are on the roster for completeness, not for hope.
ROSTER = [
    # (openrouter id, prior score on Pepper tasks or None)
    ("qwen/qwen3-30b-a3b-instruct-2507", 71.10),
    ("mistralai/mistral-small-3.2-24b-instruct", 65.38),
    ("google/gemma-3-27b-it", 63.95),
    ("microsoft/phi-4", 61.43),
    ("qwen/qwen-2.5-7b-instruct", 61.43),
    ("deepseek/deepseek-v3.2", 54.29),
    ("meta-llama/llama-3.1-8b-instruct", 51.43),
    ("google/gemma-3-4b-it", 46.43),
    ("meta-llama/llama-3.3-70b-instruct", 33.86),
    # untested, but IFRS reasoning is not the same task as the smoke measured
    ("google/gemma-4-26b-a4b-it", None),
    ("qwen/qwen3-235b-a22b-instruct-2507", None),
    ("mistralai/mistral-medium-3.1", None),
    ("moonshotai/kimi-k2-0905", None),
    ("z-ai/glm-4.6", None),
    ("nvidia/nemotron-nano-9b-v2", None),
    ("openai/gpt-oss-120b", None),
    ("ibm-granite/granite-4.0-h-small", None),
    ("qwen/qwen3-next-80b-a3b-instruct", None),
    # scored negative on the smoke — last, and only if budget survives
    ("qwen/qwen-2.5-72b-instruct", -3.57),
    ("qwen/qwen3-32b", -10.00),
    ("qwen/qwen3-8b", -15.00),
]


def load_state():
    if os.path.exists(STATE):
        return json.load(open(STATE, encoding="utf-8"))
    return {"spent_usd": 0.0, "models": {}}


def save_state(st):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    json.dump(st, open(STATE, "w", encoding="utf-8"), indent=1)


def fetch_rates():
    """Live per-token pricing from OpenRouter. A stale hard-coded table is how a
    budget guard silently stops guarding."""
    try:
        req = urllib.request.Request("https://openrouter.ai/api/v1/models",
                                     headers={"User-Agent": "pepper-bench"})
        with urllib.request.urlopen(req, timeout=30) as fh:
            data = json.load(fh)
        out = {}
        for m in data.get("data", []):
            p = m.get("pricing") or {}
            try:
                out[m["id"]] = (float(p.get("prompt", 0)), float(p.get("completion", 0)))
            except (TypeError, ValueError):
                continue
        return out
    except Exception as e:
        print("  WARNING: could not fetch live rates (%s)" % e)
        return {}


def screen_set(rows):
    """The questions that separate: expert band + every control."""
    hard = [r for r in rows if r["difficulty"]["band"] == "expert"]
    ctrl = [r for r in rows if r["source"] != "founder"]
    seen, out = set(), []
    for r in ctrl + sorted(hard, key=lambda x: -x["difficulty"]["score"]):
        if r["id"] not in seen:
            seen.add(r["id"])
            out.append(r)
    return out[:SCREEN_N]


def make_subject(model):
    from backend.pepper.navigator import llm_client
    from backend.pepper.governance import crypto
    return llm_client.DeepSeekClient(
        api_key=crypto.get_api_key(ROOT, "openrouter"),
        model=model,
        base_url="https://openrouter.ai/api/v1",
        supports_json_mode=False)


def run_model(model, rows, judge, rate, spent, ceiling, verbose=False):
    """Sit one model. Returns (summary, results, cost) or None if aborted on budget."""
    import ifrs_exam as ex

    subject = make_subject(model)
    pin, pout = rate
    cost = 0.0
    results = []
    started = time.time()
    for row in rows:
        if spent + cost > ceiling:
            return None, results, cost          # hard stop mid-model
        if time.time() - started > MODEL_TIME_BUDGET:
            return "TIMEOUT", results, cost     # bounded in time as well as in money
        answer = ""
        # 1400 tokens truncated 5 of 12 answers on the first run and every one of them
        # was scored as a result rather than as a transport failure. Retry wider once.
        for budget_tokens in (2600, 4000):
            try:
                got = subject.chat_json(
                    ex.ANSWER_SYSTEM,
                    row["question"][:4000]
                    + '\n\nReturn JSON: {"answer":"<your full answer>"}',
                    max_tokens=budget_tokens)
                answer = ex.extract_answer(got)
                if answer:
                    break
            except Exception as e:
                answer = "[ERROR: %s]" % str(e)[:120]
                if "truncated" not in str(e):
                    break                        # only truncation is worth retrying
        if not answer:
            answer = "[NO ANSWER RETURNED]"
        # rough token accounting: ~4 chars/token, both directions
        cost += (len(row["question"]) / 4.0) * pin + (len(answer) / 4.0) * pout

        r = ex.grade(judge, row, answer)          # judged by OUR model, not the subject
        r["answer_chars"] = len(answer)
        r["error"] = answer.startswith("[")
        r["answer"] = answer[:4000]               # kept so a score can be audited later
        results.append(r)
        if verbose:
            print("      %-7s %6.1f%%" % (row["id"], r["pct"]), flush=True)

    s = ex.summarise(model, rows, results)
    return s, results, cost


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", type=int, default=10)
    ap.add_argument("--full", action="store_true",
                    help="full 46-question exam (only for models that cleared the screen)")
    ap.add_argument("--plan", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--budget", type=float, default=BUDGET_USD)
    ap.add_argument("--models", help="comma-separated model ids to run, in this order, "
                    "regardless of whether they cleared the screen. Use when a model's "
                    "screen was spoiled by transport errors rather than by capability.")
    ap.add_argument("--redo", action="store_true",
                    help="re-run models already recorded for this phase")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()

    rows = [json.loads(l) for l in open(CASES, encoding="utf-8") if l.strip()]
    st = load_state()
    phase = "full" if args.full else "screen"
    subset = rows if args.full else screen_set(rows)

    if args.status:
        print("SPENT $%.4f of $%.2f\n" % (st["spent_usd"], args.budget))
        print("%-46s %-8s %7s %8s %8s" % ("MODEL", "PHASE", "SCORE", "MARGIN", "COST"))
        for mid, _ in ROSTER:
            e = st["models"].get(mid)
            if not e:
                print("%-46s %-8s" % (mid[:46], "pending"))
            else:
                print("%-46s %-8s %6.1f%% %+7.1f  $%.4f"
                      % (mid[:46], e["phase"], e["score"], e["margin"], e["cost"]))
        return 0

    print("=" * 84)
    print("IFRS BENCH — OpenRouter, %s phase, %d questions" % (phase.upper(), len(subset)))
    print("=" * 84)
    print("budget $%.2f | spent so far $%.4f | reserve $%.2f"
          % (args.budget, st["spent_usd"], RESERVE_USD))

    rates = fetch_rates()
    ceiling = args.budget - RESERVE_USD

    # who is pending for THIS phase
    if args.models:
        # An explicit list overrides the earned-on-the-screen rule. That rule exists to
        # stop money going to models that lost to a constant — not to models whose
        # screen was spoiled by calls that never returned. gemma-4-26b-a4b-it scored
        # 86.3% with 3 of 12 missing: it did not fail the screen, the screen failed.
        prior_by_id = dict(ROSTER)
        pending = [(m.strip(), prior_by_id.get(m.strip()))
                   for m in args.models.split(",") if m.strip()]
    else:
        pending = []
        for mid, prior in ROSTER:
            e = st["models"].get(mid)
            if e and (e["phase"] == phase or e["phase"] == "full") and not args.redo:
                continue
            if args.full and not (e and e.get("cleared")):
                continue                          # full exam is earned on the screen
            pending.append((mid, prior))

    print("\nroster %d | done %d | pending this phase %d"
          % (len(ROSTER), len(st["models"]), len(pending)))

    if args.plan or not pending:
        print("\n%-46s %-8s %10s %10s" % ("MODEL", "PRIOR", "$/Mtok in", "$/Mtok out"))
        est_total = 0.0
        for mid, prior in pending[:args.batch]:
            r = rates.get(mid)
            chars = sum(len(x["question"]) for x in subset)
            est = ((chars / 4.0) * r[0] + (len(subset) * 350) * r[1]) if r else None
            if est:
                est_total += est
            print("%-46s %-8s %10s %10s   est $%s"
                  % (mid[:46], ("%.1f" % prior) if prior is not None else "-",
                     ("%.2f" % (r[0] * 1e6)) if r else "?",
                     ("%.2f" % (r[1] * 1e6)) if r else "?",
                     ("%.4f" % est) if est else "?"))
        print("\nestimated batch cost $%.4f against $%.4f available"
              % (est_total, ceiling - st["spent_usd"]))
        if args.plan:
            return 0
        if not pending:
            print("\nnothing pending for this phase.")
            return 0

    from backend.pepper.navigator import llm_client
    from backend.pepper import config
    judge = llm_client.make_client(ROOT, config.load(ROOT))

    # JUDGE CALIBRATION FIRST, then the null floor. Both are subject-independent, so
    # both are computed once for this subset.
    #
    # The gate exists because this harness already shipped the failure it guards
    # against: the judge scored 100% on the string "The turbine is an asset." by
    # marking the scheme instead of the submission. A grader that cannot fail is not a
    # grader, and every number produced under one is void. So the run refuses to start
    # until a fluent answer about an unrelated standard scores ~zero.
    import ifrs_exam as ex
    print("\njudge calibration:", flush=True)
    off = ex.summarise("off-topic", subset,
                       ex.sit(judge, subset, "off-topic",
                              canned=ex.NULLS["off-topic"]))["overall_pct"]
    print("  off-topic (IAS 19 answer to IAS 16/38/15 questions)  %6.1f%%" % off)
    if off > 2.0:
        print("\n  *** REFUSING TO RUN ***")
        print("  A fluent answer about an unrelated standard scored %.1f%%. The judge is"
              % off)
        print("  not reading the submission, so no score from this run would mean")
        print("  anything. Fix the judge before spending credit.")
        return 3
    print("  OK — the judge can fail an answer, so it can pass one")

    # The floor is subject-independent: it depends only on WHICH questions are in the
    # subset. Recomputing it per run costs 138 judge calls and several minutes to
    # reproduce a number already measured — and the gemma-4 rerun paid that toll for
    # a floor established twenty minutes earlier on the identical 46 questions.
    # Keyed on the question ids so a changed subset recomputes rather than reusing a
    # floor that no longer belongs to it.
    key = "|".join(r["id"] for r in subset)
    cached = (st.get("floors") or {}).get(key)
    if cached is not None:
        floor = cached
        print("\nnull floor for this subset: %.1f%% (cached — same %d questions)"
              % (floor, len(subset)), flush=True)
    else:
        print("\nnull floor for this subset:", flush=True)
        floor = 0.0
        for name in ("always-capitalise", "always-expense", "waffle"):
            res = ex.sit(judge, subset, name, canned=ex.NULLS[name])
            p = ex.summarise(name, subset, res)["overall_pct"]
            print("  %-20s %6.1f%%" % (name, p))
            floor = max(floor, p)
        print("  FLOOR                %6.1f%%" % floor)
        st.setdefault("floors", {})[key] = floor
        save_state(st)

    os.makedirs(DETAIL, exist_ok=True)
    ran = 0
    for mid, prior in pending[:args.batch]:
        if st["spent_usd"] >= ceiling:
            print("\nBUDGET CEILING REACHED — stopping cleanly with %d models unrun."
                  % (len(pending) - ran))
            break
        rate = rates.get(mid)
        if not rate:
            print("\n%-46s SKIP — no live rate, cannot bound the spend" % mid[:46])
            continue

        print("\n%-46s (prior %s)" % (mid[:46], prior if prior is not None else "-"),
              flush=True)
        t0 = time.time()
        s, results, cost = run_model(mid, subset, judge, rate,
                                     st["spent_usd"], ceiling, verbose=args.verbose)
        st["spent_usd"] = round(st["spent_usd"] + cost, 6)

        if s == "TIMEOUT":
            print("    TIMEOUT after %ds and %d of %d questions ($%.4f) — not scored"
                  % (time.time() - t0, len(results), len(subset), cost))
            # Keep what was already paid for. A partial run cannot be RANKED — it is
            # not comparable to a model that answered everything — but it is the only
            # evidence of HOW the model was failing, and discarding it means the rerun
            # starts blind. gemma-4's first timeout threw away 31 graded answers that
            # would have shown whether the extract_answer fix had worked.
            os.makedirs(DETAIL, exist_ok=True)
            json.dump({"model": mid, "phase": phase + "-PARTIAL-UNSCORED",
                       "answered": len(results), "of": len(subset),
                       "why": "abandoned on the %ds time budget" % MODEL_TIME_BUDGET,
                       "results": results},
                      open(os.path.join(DETAIL, mid.replace("/", "_")
                                        + "." + phase + ".partial.json"),
                           "w", encoding="utf-8"), indent=1)
            st["spent_usd"] = round(st["spent_usd"], 6)
            st["models"][mid] = {"phase": phase, "score": 0.0, "founder": None,
                                 "control": None, "margin": -999.0,
                                 "cost": round(cost, 6), "errors": len(subset),
                                 "contradictions": 0, "cleared": False,
                                 "timeout": True, "answered": len(results),
                                 "secs": round(time.time() - t0, 1),
                                 "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
            save_state(st)
            ran += 1
            continue
        if s is None:
            print("    ABORTED on budget after %d questions ($%.4f)" % (len(results), cost))
            save_state(st)
            break

        errs = sum(1 for r in results if r.get("error"))
        margin = s["overall_pct"] - floor
        # Two independent reasons a result cannot be trusted, reported separately:
        # the model lost to a constant, or too much of the run never reached it.
        beat_floor = margin > 0
        transport_ok = errs <= len(subset) * 0.2
        cleared = beat_floor and transport_ok
        st["models"][mid] = {"phase": phase, "score": s["overall_pct"],
                             "founder": s["founder_pct"], "control": s["control_pct"],
                             "margin": round(margin, 1), "cost": round(cost, 6),
                             "errors": errs, "contradictions": s["contradictions"],
                             "cleared": cleared, "secs": round(time.time() - t0, 1),
                             "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        save_state(st)
        json.dump({"model": mid, "phase": phase, "summary": s, "results": results},
                  open(os.path.join(DETAIL, mid.replace("/", "_") + "." + phase + ".json"),
                       "w", encoding="utf-8"), indent=1)

        print("    %6.1f%% overall | margin %+.1f | %d contradictions | %d errors | $%.4f | %ds"
              % (s["overall_pct"], margin, s["contradictions"], errs, cost,
                 time.time() - t0))
        if cleared:
            verdict = "CLEARED, earns the full exam"
        elif not beat_floor:
            verdict = "did not beat the null floor (%.1f%%)" % floor
        else:
            verdict = ("beat the floor but %d of %d calls never returned — rerun before "
                       "believing this" % (errs, len(subset)))
        print("    -> %s" % verdict)
        ran += 1

    print("\n" + "=" * 84)
    print("spent $%.4f of $%.2f | %d models done overall"
          % (st["spent_usd"], args.budget, len(st["models"])))
    done = sorted((kv for kv in st["models"].items() if not kv[1].get("timeout")),
                  key=lambda kv: -kv[1]["score"])
    timed_out = [k for k, v in st["models"].items() if v.get("timeout")]
    if timed_out:
        print("\nTIMED OUT — abandoned, never scored: %s" % ", ".join(timed_out))
    print("\n%-46s %-8s %7s %8s" % ("MODEL", "PHASE", "SCORE", "MARGIN"))
    for mid, e in done:
        print("%-46s %-8s %6.1f%% %+7.1f" % (mid[:46], e["phase"], e["score"], e["margin"]))
    print("\n-> %s" % STATE)
    return 0


if __name__ == "__main__":
    sys.exit(main())
