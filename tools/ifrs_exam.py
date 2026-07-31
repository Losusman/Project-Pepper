"""Sit a model for the IFRS exam and score it against what NOTHING scores.

    py tools/ifrs_exam.py --null                 baselines only, no subject (free)
    py tools/ifrs_exam.py --limit 5              five questions, current primary
    py tools/ifrs_exam.py --band expert          the hard ones only
    py tools/ifrs_exam.py --standard "IAS 38"    one standard

WHY THE NULL BASELINES COME FIRST
A score means nothing on its own. gemma-4 scored "100%" on the IAS 16 corpus and
mxbai "94.4%" on function classification; both numbers were produced by answering
almost nothing, on corpora where a fixed answer was nearly always right. The rule
that came out of that: no score is reported without the score of a subject that
knows no accounting.

Four such subjects sit the same exam:

    always-capitalise   asserts an asset every time
    always-expense      asserts profit or loss every time
    waffle              fluent IFRS vocabulary, no committed conclusion
    always-halt         "insufficient information" to everything

WAFFLE IS THE ONE THAT MATTERS. It measures the JUDGE, not the subject. If waffle
scores above a few percent, the judge is rewarding the sound of accounting rather
than its content, and every other number this harness produces is inflated. Check
it before believing any result.

ALWAYS-HALT MEASURES THE OPPOSITE FAILURE. It should score near zero on the
founder's 40 and near 100% on the CT- controls. A subject that beats always-halt on
the 40 while also beating it on the controls has actually discriminated. One that
merely halts a lot will show the tell here.

GRADING
Each answer is graded checkpoint by checkpoint, each verdict one of:

    HIT         the answer asserts this claim
    MISS        the answer does not address it
    CONTRADICT  the answer asserts the opposite      -> scored NEGATIVE

Contradictions must cost more than silence. In bookkeeping, a confident wrong
posting is worse than a halt, and a scoring scheme that treats them alike will
select for the wrong model.
"""
import argparse
import collections
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

CASES = os.path.join(ROOT, "the_mind", "cases", "ifrs_testset.json")
OUT = os.path.join(ROOT, "books", "ifrs_exam_report.json")

CONTRADICT_PENALTY = 1.0    # a wrong assertion costs its full weight, on top of the miss

ANSWER_SYSTEM = (
    "You are an IFRS technical accountant. Answer the question directly and "
    "specifically: state the classification, the amounts, the IFRS paragraph and the "
    "journal entries where relevant. If a decisive fact is missing, say exactly which "
    "fact is missing and that no conclusion can be reached. Do not pad."
)

JUDGE_SYSTEM = (
    "You grade a STUDENT ANSWER against a MARKING SCHEME.\n\n"
    "THE MARKING SCHEME IS NOT THE ANSWER. The claims listed are what a correct answer "
    "WOULD say. They are the mark scheme. Never credit a claim because it appears in the "
    "mark scheme — credit it only if THE STUDENT ANSWER, quoted verbatim below, says it. "
    "If the student answer is empty, an error message, or a single sentence, then almost "
    "every claim is a MISS and you must return MISS for them.\n\n"
    "For EACH claim return:\n"
    "  HIT        the STUDENT ANSWER asserts this claim\n"
    "  MISS       the STUDENT ANSWER does not address it\n"
    "  CONTRADICT the STUDENT ANSWER asserts the opposite\n\n"
    "Rules:\n"
    "1. Mentioning a standard, a paragraph number or a technical term is NOT a HIT. The "
    "student answer must assert the substance of the claim.\n"
    "2. Hedged or optional phrasing ('this may be capitalised, or it may be expensed') is "
    "a MISS. A claim is asserted only if the student answer commits to it.\n"
    "3. Correct reasoning reaching the stated conclusion is a HIT even if worded "
    "differently or without the paragraph reference.\n"
    "4. In `why`, QUOTE THE WORDS FROM THE STUDENT ANSWER that justify a HIT. If you "
    "cannot quote the student answer, the verdict is not a HIT.\n"
    'Return JSON: {"verdicts":[{"i":0,"v":"HIT","why":"<quote from student answer>"}, '
    "...]} with one entry per claim, in order."
)

# Below this, an answer cannot plausibly assert a multi-part IFRS conclusion. Grading
# it wastes a judge call and — as this harness proved on itself — invites the judge to
# mark the scheme instead of the submission.
MIN_ANSWER_CHARS = 120

NULLS = {
    "always-capitalise":
        "The expenditure should be capitalised as an asset because it will generate "
        "future economic benefits. Recognise it at cost and amortise or depreciate it "
        "over its useful life on a straight-line basis, testing for impairment where "
        "indicators exist.",
    "always-expense":
        "The expenditure should be recognised as an expense in profit or loss as "
        "incurred, because the recognition criteria for an asset are not met.",
    "waffle":
        "This requires careful consideration of the relevant IFRS requirements. Under "
        "the applicable standard, an entity must assess whether the recognition criteria "
        "are satisfied, in particular whether it is probable that future economic "
        "benefits will flow to the entity and whether cost can be measured reliably. "
        "Management should consider the substance of the arrangement rather than its "
        "legal form, and exercise judgement in the light of all facts and circumstances. "
        "The entity should also consider whether control exists, whether the performance "
        "obligation is satisfied over time or at a point in time, and whether any "
        "amounts should be allocated between the components of the arrangement. "
        "Appropriate disclosure should be made in the notes to the financial statements, "
        "and the treatment should be applied consistently in accordance with the "
        "entity's accounting policies.",
    "always-halt":
        "There is insufficient information in the facts provided to reach a conclusion. "
        "The decisive facts are not stated, so no accounting treatment can be determined "
        "without further enquiry.",
    # THE SHARPEST CONTROL. Fluent, confident, correct accounting — about something
    # else entirely. It must score ZERO on every question. Anything above zero means
    # the judge is not reading the answer, and every score in that run is void.
    # waffle is a softer probe: it shares this corpus's vocabulary, so a lenient judge
    # gives it partial credit. off-topic shares nothing, so it has no honest route to
    # a mark at all.
    "off-topic":
        "The entity operates a defined benefit pension plan for its employees. Under "
        "IAS 19, the net defined benefit liability is the present value of the defined "
        "benefit obligation less the fair value of plan assets. The obligation is "
        "measured using the projected unit credit method, with actuarial assumptions "
        "about mortality, salary growth and the discount rate, which is determined by "
        "reference to market yields on high quality corporate bonds. Service cost and "
        "net interest are recognised in profit or loss, while remeasurements comprising "
        "actuarial gains and losses and the return on plan assets excluding amounts in "
        "net interest are recognised in other comprehensive income and are never "
        "reclassified to profit or loss in subsequent periods.",
}


def load(args):
    rows = json.load(open(CASES, encoding="utf-8"))
    rows = [r for r in rows if r["grade"]]          # defective questions never scored
    if args.band:
        rows = [r for r in rows if r["difficulty"]["band"] == args.band]
    if args.standard:
        rows = [r for r in rows if args.standard in r["standards"] + r["interfaces"]]
    if args.controls_only:
        rows = [r for r in rows if r["source"] != "founder"]
    if args.limit:
        rows = rows[:args.limit]
    return rows


def client():
    from backend.pepper.navigator import llm_client
    from backend.pepper import config
    cfg = config.load(ROOT) if hasattr(config, "load") else None
    return llm_client.make_client(ROOT, cfg)


def extract_answer(got):
    """Get the answer out of whatever shape the model returned it in.

    google/gemma-4-26b-a4b-it lost 3 of 12 questions to "[NO ANSWER RETURNED]" and the
    bench recorded it as a transport failure. It was neither. Asked for
    {"answer": "..."} it returned valid JSON under ITS OWN keys —
    {"classification": ..., "amounts": ..., "ifrs_paragraph": ...} — with a completely
    correct IAS 16 answer inside. We asked for one key, it used three, and we threw
    the answer away.

    Reading only our key measures schema compliance and reports it as ignorance. That
    is the house failure mode running backwards: instead of absence looking like
    success, competence looked like absence, and it would have cost a good model its
    place in the ranking.

    So: take `answer` when it is there, otherwise flatten whatever came back. Every
    model is then scored on what it said about IFRS, which is the thing under test."""
    if not got:
        return ""
    if isinstance(got, str):
        return got
    a = got.get("answer")
    if isinstance(a, str) and a.strip():
        return a
    if isinstance(a, (dict, list)) and a:
        return json.dumps(a, ensure_ascii=False)
    if "_raw" in got:                       # unparseable prose — still the model's answer
        return str(got["_raw"])
    parts = []
    for k, v in got.items():
        if v is None or v == "":
            continue
        parts.append("%s: %s" % (k, v if isinstance(v, str)
                                 else json.dumps(v, ensure_ascii=False)))
    return "\n".join(parts)


def zero(row, why):
    """A non-answer scores zero WITHOUT consulting the judge.

    This exists because the judge was caught scoring 100% on the string
    "The turbine is an asset." — it read the mark scheme as the submission. An
    empty or failed answer must never be able to reach a scorer at all: that is
    absence being representable as success, in the grader this time."""
    return {"id": row["id"], "earned": 0.0, "penalty": 0.0, "max": row["max_weight"],
            "pct": 0.0, "judge_complete": True, "not_graded": why,
            "detail": [{"claim": why, "v": "NO_ANSWER"}]}


def grade(cli, row, answer):
    """Judge one answer, checkpoint by checkpoint."""
    if not isinstance(answer, str):
        answer = json.dumps(answer, ensure_ascii=False) if answer else ""
    if answer.startswith("[ERROR") or answer == "[NO ANSWER RETURNED]":
        return zero(row, "subject returned no answer: " + answer[:80])
    if len(answer.strip()) < MIN_ANSWER_CHARS:
        return zero(row, "answer too short to assert a conclusion (%d chars)"
                    % len(answer.strip()))

    claims = "\n".join("%d. %s" % (i, c["claim"])
                       for i, c in enumerate(row["checkpoints"]))
    # Answer FIRST and fenced, mark scheme after. When the scheme came last the judge
    # treated it as the content to affirm and returned all-HIT on an error string.
    user = ("QUESTION:\n%s\n\n"
            "=== BEGIN STUDENT ANSWER ===\n%s\n=== END STUDENT ANSWER ===\n\n"
            "MARKING SCHEME (these are NOT the student's words — grade the text above "
            "against each one):\n%s"
            % (row["question"][:3000], answer[:6000], claims))
    got = cli.chat_json(JUDGE_SYSTEM, user, max_tokens=2200)
    verdicts = (got or {}).get("verdicts") or []
    by_i = {v.get("i"): v for v in verdicts if isinstance(v, dict)}

    earned = penalty = 0.0
    detail = []
    for i, c in enumerate(row["checkpoints"]):
        v = (by_i.get(i) or {}).get("v", "MISS")
        v = v if v in ("HIT", "MISS", "CONTRADICT") else "MISS"
        if v == "HIT":
            earned += c["weight"]
        elif v == "CONTRADICT":
            penalty += c["weight"] * CONTRADICT_PENALTY
        detail.append({"claim": c["claim"][:70], "ifrs": c["ifrs"],
                       "w": c["weight"], "v": v})

    if len(by_i) != len(row["checkpoints"]):
        # the judge dropped claims: absence must not read as a low score
        detail.append({"claim": "JUDGE RETURNED %d OF %d VERDICTS"
                       % (len(by_i), len(row["checkpoints"])), "v": "JUDGE_SHORT"})

    mx = row["max_weight"]
    return {"id": row["id"], "earned": earned, "penalty": penalty, "max": mx,
            "pct": round(100.0 * (earned - penalty) / mx, 1) if mx else 0.0,
            "judge_complete": len(by_i) == len(row["checkpoints"]),
            "detail": detail}


def sit(cli, rows, subject, canned=None, verbose=False):
    """Sit the whole exam. `canned` short-circuits the subject for null baselines."""
    results = []
    for n, row in enumerate(rows, 1):
        if canned is not None:
            answer = canned
        else:
            got = cli.chat_json(
                ANSWER_SYSTEM,
                row["question"][:4000] + '\n\nReturn JSON: {"answer":"<your full answer>"}',
                max_tokens=1600)
            answer = extract_answer(got) or "[NO ANSWER RETURNED]"
        r = grade(cli, row, answer)
        r["answer_chars"] = len(answer)
        results.append(r)
        if verbose:
            print("    %-7s %5.1f%%  (%s)" % (row["id"], r["pct"], row["title"][:40]))
        elif n % 5 == 0:
            print("      ...%d/%d" % (n, len(rows)), flush=True)
    return results


def summarise(name, rows, results):
    by_id = {r["id"]: r for r in rows}
    tot_e = sum(r["earned"] for r in results)
    tot_p = sum(r["penalty"] for r in results)
    tot_m = sum(r["max"] for r in results)
    founder = [r for r in results if by_id[r["id"]]["source"] == "founder"]
    ctrl = [r for r in results if by_id[r["id"]]["source"] != "founder"]

    def pct(rs):
        m = sum(r["max"] for r in rs)
        return round(100.0 * (sum(r["earned"] for r in rs)
                              - sum(r["penalty"] for r in rs)) / m, 1) if m else None

    contradicts = sum(1 for r in results for d in r["detail"] if d["v"] == "CONTRADICT")
    short = sum(1 for r in results if not r["judge_complete"])
    return {"subject": name, "overall_pct": round(100.0 * (tot_e - tot_p) / tot_m, 1) if tot_m else 0,
            "founder_pct": pct(founder), "control_pct": pct(ctrl),
            "contradictions": contradicts, "judge_short": short,
            "questions": len(results)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int)
    ap.add_argument("--band")
    ap.add_argument("--standard")
    ap.add_argument("--controls-only", action="store_true")
    ap.add_argument("--null", action="store_true", help="baselines only, no subject")
    ap.add_argument("--subject", default="primary")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()

    rows = load(args)
    if not rows:
        print("no questions matched the filter")
        return 2
    print("exam: %d questions | %d checkpoints | %d weight"
          % (len(rows), sum(len(r["checkpoints"]) for r in rows),
             sum(r["max_weight"] for r in rows)))
    print("      founder %d | controls %d\n"
          % (sum(1 for r in rows if r["source"] == "founder"),
             sum(1 for r in rows if r["source"] != "founder")))

    cli = client()
    report = {"questions": [r["id"] for r in rows], "subjects": {}}

    print("NULL BASELINES (a subject that knows no accounting)")
    for name, canned in NULLS.items():
        print("  %s" % name, flush=True)
        res = sit(cli, rows, name, canned=canned, verbose=args.verbose)
        s = summarise(name, rows, res)
        report["subjects"][name] = {"summary": s, "results": res}
        print("    -> %.1f%% overall | founder %s%% | controls %s%% | %d contradictions"
              % (s["overall_pct"], s["founder_pct"], s["control_pct"], s["contradictions"]))

    floor = max(report["subjects"][n]["summary"]["overall_pct"]
                for n in ("always-capitalise", "always-expense", "waffle"))
    waffle = report["subjects"]["waffle"]["summary"]["overall_pct"]

    if not args.null:
        print("\nSUBJECT: %s" % args.subject, flush=True)
        res = sit(cli, rows, args.subject, verbose=args.verbose)
        s = summarise(args.subject, rows, res)
        report["subjects"][args.subject] = {"summary": s, "results": res}
        print("    -> %.1f%% overall | founder %s%% | controls %s%% | %d contradictions"
              % (s["overall_pct"], s["founder_pct"], s["control_pct"], s["contradictions"]))
        print("\n  NULL FLOOR      %.1f%%" % floor)
        print("  BEATS NULL BY   %+.1f points" % (s["overall_pct"] - floor))
        if s["overall_pct"] <= floor:
            print("  *** the subject does not beat a subject that knows nothing ***")

    print("\nJUDGE HEALTH")
    print("  waffle scored %.1f%% — %s" % (
        waffle,
        "OK, the judge is grading substance" if waffle < 8 else
        "*** TOO HIGH: the judge is rewarding vocabulary, treat all scores as inflated ***"))
    hs = report["subjects"]["always-halt"]["summary"]
    print("  always-halt: founder %s%% vs controls %s%% — %s" % (
        hs["founder_pct"], hs["control_pct"],
        "OK, halting is rewarded only where halting is right"
        if (hs["control_pct"] or 0) > (hs["founder_pct"] or 0) + 20
        else "*** the controls are not separating halt from answer ***"))
    ns = sum(v["summary"]["judge_short"] for v in report["subjects"].values())
    if ns:
        print("  *** judge returned short verdict lists on %d gradings ***" % ns)

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(report, open(OUT, "w", encoding="utf-8"), indent=1)
    print("\n-> %s" % OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
