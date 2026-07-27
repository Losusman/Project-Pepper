"""Step 2 — the shadow harness. Books untouched; the candidate answers the frozen
eval set through the SAME production prompt paths, and agreement per task decides
whether a routing license exists.

Tier weighting (founder's caution — judge against current doctrine, not old scar
tissue): HUMAN_CONFIRMED is gold, PROVEN/CORROBORATED strong, MODEL_ACCEPTED
useful-but-lower; the report splits agreement by tier so a candidate that matches
humans but diverges from old model answers is visible as such.

Agreement semantics are task-specific, and a SAFE abstention (ASK/UNSURE/null)
is counted separately — a clerk that says 'not sure' is safe, not wrong.

Output: the human table on stdout + books/model_shadow_report.json — the machine
file the Switchboard treats as its routing license (cleared = floor met AND
n >= MIN_SAMPLES)."""
import json
import os
import re
import time

from . import llm_client as llm
from . import switchboard as sb
from ..messaging import evidence as ev
from ..mind import principle_memory as pm
from ..mind import cost_classifier as cc


# What actually reaches the books is CAPITALISE-or-not. EXPENSE vs NOT_IN_SCOPE is a
# real distinction in the audit trail, but both post the same way — so a swap between
# them is LABEL divergence, not a wrong decision, and grading them as equal failures
# would have hidden the one case that matters behind sixty that do not.
_CAPITALISING = ("CAPITALISE", "CAPITALISE_REPLACEMENT", "ATTACH")


def _agree_refine(expected, got):
    ge = str(got.get("effect", "")).upper()
    ee = str(expected.get("effect", "")).upper()
    if ge in ("ASK", "", "NONE") or got.get("_raw"):
        return "safe"
    if ge == ee:
        return "agree"
    return "label" if (ge in _CAPITALISING) == (ee in _CAPITALISING) else "disagree"


def _agree_function(expected, got_fn):
    if not got_fn:
        return "safe"
    return "agree" if got_fn == expected.get("function") else "disagree"


def _agree_reply(expected, got):
    """UNSURE is the DESIGNED safe answer (the item stays parked), so it is an
    abstention, never a wrong answer. Anything outside the whitelist is a fail."""
    choice = str((got or {}).get("choice", "")).upper().replace(" ", "_")
    if choice in ("", "UNSURE"):
        return "safe"
    if choice not in [str(o).upper() for o in (expected.get("options") or [])] \
            and expected.get("options"):
        return "disagree"                              # invented an answer: never ok
    return "agree" if choice == str(expected.get("choice", "")).upper() else "disagree"


# question_word has NO ground truth — there is no "correct" sentence, so agreement is
# the wrong instrument. What matters is that the model obeys the promise the callsite
# made to the owner, and that promise is ev.compliant_sentence() — the SAME function
# production runs, not a copy that can drift from it. A lane can therefore be earned
# on COMPLIANCE with no history at all, which is what makes the private lane reachable.
def _compliant_question(expected, got):
    g = got or {}
    raw = g.get("sentence") or g.get("question") or g.get("text") or g.get("_raw") or ""
    if not str(raw).strip():
        return "safe"                                  # said nothing, leaked nothing
    return "agree" if ev.compliant_sentence(raw, (expected or {}).get("_desc")) else "disagree"


def _agree_enrich(expected, got):
    if not isinstance(got, dict) or not got.get("business_type"):
        return "safe"
    et = set(str(expected.get("business_type", "")).lower().split())
    gt = set(str(got.get("business_type", "")).lower().split())
    en = str(expected.get("canonical_name", "")).lower().split()
    gn = str(got.get("canonical_name", "")).lower().split()
    name_ok = bool(en and gn and en[0] == gn[0])
    return "agree" if (name_ok or (et and gt and et & gt)) else "disagree"


# The key a task's sanitizer reads. A model that answers {"costFunctionType": ...}
# has not given a slightly-wrong answer — it has given NO answer, and the sanitizer's
# default silently dressed it up as a plausible one. In a deterministic system a wrong
# key is a wrong number, so schema drift is tracked on its own and DISQUALIFIES.
# question_word is the ONE task whose payload is a single free-text string: there is
# no key to get wrong, and whatever comes back is held to compliant_sentence() before
# it can reach a human. So a bare sentence counts as an answer there, and only there.
SCHEMA_KEY = {"function_classify": ("function",), "ias16_refine": ("effect",),
              "ias38_refine": ("effect",), "reply_interpret": ("choice",),
              "question_word": ("sentence", "question", "text", "_raw"),
              "vendor_enrich": ("canonical_name", "business_type")}



# A score means nothing until you know what NOTHING scores. Two results this project
# published were pure artefact:
#
#   gemma-4 "100%" on IAS 16   the corpus held zero capitalisations, so a model that
#                              answers EXPENSE to everything also scores 100%
#   mxbai "94.4%" on ias16     it committed on 6 of 916 inputs; the incumbent abstains
#                              94.2% of the time, so "abstain always" scores 94.2% FREE
#
# Both cleared their floor. Neither did any work. So every task reports the score of
# the best TRIVIAL strategy and the LIFT over it, and a candidate that cannot beat
# doing nothing is not a result.
def _expected_class(task, expected):
    """The CLASS an item belongs to — what a constant-answer strategy would exploit."""
    if task in ("ias16_refine", "ias38_refine"):
        return ("capitalising" if str(expected.get("effect", "")).upper() in _CAPITALISING
                else "noncapitalising")
    if task == "function_classify":
        return str(expected.get("function", "unknown"))
    if task == "reply_interpret":
        return str(expected.get("choice", "unknown")).upper()
    if task == "vendor_enrich":
        bt = str(expected.get("business_type", "")).lower()
        return "noise" if bt in ("", "unknown", "none", "null") else "merchant"
    return task


MIN_LIFT_PCT = 10.0


def null_baseline(task, items):
    """The best score a strategy with NO intelligence achieves on this corpus."""
    expected = [_expected_class(task, it.get("expected") or {}) for it in items
                if it.get("reference_tier") != "LEGACY"]
    n = len(expected)
    if not n:
        return {"strategy": "none", "pct": 0.0, "n": 0}
    counts = {}
    for e in expected:
        counts[e] = counts.get(e, 0) + 1
    top, top_n = max(counts.items(), key=lambda kv: kv[1])
    return {"strategy": "constant:" + str(top), "pct": round(100.0 * top_n / n, 1),
            "n": n, "class_counts": counts}


class _Recorder:
    """Sees the RAW dict before any sanitizer normalises it — the only place schema
    drift is still visible."""

    def __init__(self, inner):
        self.inner, self.last = inner, None

    def chat_json(self, system, user, max_tokens=300):
        self.last = self.inner.chat_json(system, user, max_tokens)
        return self.last

    def __getattr__(self, name):
        return getattr(self.inner, name)


def run(root, cfg, limit=0, client=None, only_task=None, candidate=None):
    if client is None:
        block = None
        if candidate:                                   # a NAMED offline candidate
            block = (getattr(cfg, "llm_candidates", None) or {}).get(candidate)
            if not block:
                return {"error": "no llm_candidates entry named %r" % candidate}
        else:
            block = getattr(cfg, "llm_shadow", None)
        if not block:
            return {"error": "no shadow model configured (set llm_shadow or pass a candidate)"}
        client = llm.make_client(root, type("C", (), {"llm": dict(block)})())
    eval_path = os.path.join(root, "books", "model_eval_set.jsonl")
    if not os.path.exists(eval_path):
        return {"error": "run model-eval first (no frozen eval set)"}
    items = []
    with open(eval_path, encoding="utf-8") as fh:
        for line in fh:
            try:
                items.append(json.loads(line))
            except Exception:
                continue
    client = _Recorder(client)
    if only_task:
        items = [i for i in items if i.get("task") == only_task]
    if limit:
        items = items[:limit]

    ias16 = []                                          # refiner needs no principle list
    entity = getattr(cfg, "entity", "a SaaS startup")

    def refiner(standard, ctx):
        """One refiner PER ITEM: the enriched vendor is part of the question production
        asked, so a context-free replay would grade the harness, not the model."""
        return pm.deepseek_refiner(client, context=ctx, standard=standard)

    tasks, disagreements = {}, []
    for it in items:
        task, inp, exp = it["task"], it["input"], it["expected"]
        tier = it.get("reference_tier", "MODEL_ACCEPTED")
        verdict, got = None, None
        client.last, t_item = None, time.time()
        try:
            ctx = inp.get("vendor_context")
            if task in ("ias16_refine", "ias38_refine"):
                std = "IAS 16" if task == "ias16_refine" else "IAS 38"
                got = refiner(std, ctx)(inp.get("description", ""), ias16)
                verdict = _agree_refine(exp, got)
            elif task == "function_classify":
                prof = {"canonical_name": inp.get("vendor", "?")}
                if ctx and "(" in ctx:                  # "Acme (saas; sells seats)"
                    prof["business_type"] = ctx.split("(", 1)[1].rstrip(")").split(";")[0]
                got, _why = cc.deepseek_function(inp.get("vendor", "?"),
                                                 inp.get("essence", "general"),
                                                 prof, entity, client)
                verdict = _agree_function(exp, got)
            elif task == "reply_interpret":
                system, user = ev.reply_prompt(
                    {"bank_id": inp.get("bank_id", ""), "amount": inp.get("amount", "?"),
                     "options": inp.get("options") or []}, inp.get("text", ""))
                got = client.chat_json(system, user, 80)
                verdict = _agree_reply({**exp, "options": inp.get("options")}, got)
            elif task == "question_word":
                system, user = ev.question_prompt(inp.get("item") or {},
                                                  inp.get("known", "unknown"))
                got = client.chat_json(system, user, 90)
                # the desc travels with the item: production judges the sentence
                # against the description it was shown, so the judge must too
                verdict = _compliant_question(
                    {**exp, "_desc": (inp.get("item") or {}).get("desc", "")}, got)
            elif task == "vendor_enrich":
                got = client.chat_json(
                    "You identify the MERCHANT behind a bank-statement string.",
                    'Bank string: "%s"\nReturn JSON like: {"canonical_name": "...", '
                    '"business_type": "...", "sells": []}' % inp.get("raw", ""), 160)
                verdict = _agree_enrich(exp, got)
            else:
                continue                                # tasks without a replayer yet
        except Exception as e:
            verdict, got = "error", {"error": type(e).__name__ + ": " + str(e)[:120]}
        t = tasks.setdefault(task, {"n": 0, "agree": 0, "safe": 0, "label": 0,
                                    "disagree": 0, "error": 0, "legacy": 0,
                                    "schema_ok": 0, "schema_seen": 0, "secs": 0.0,
                                    "by_tier": {}})
        t["n"] += 1
        t["secs"] += time.time() - t_item
        raw = client.last
        if isinstance(raw, dict):                       # nothing to judge if it threw
            t["schema_seen"] += 1
            t["schema_ok"] += 1 if any(k in raw for k in SCHEMA_KEY.get(task, ()))                else 0
        tier_slot = t["by_tier"].setdefault(tier, {"n": 0, "agree": 0})
        tier_slot["n"] += 1
        tier_slot["agree"] += 1 if verdict == "agree" else 0
        if tier == "LEGACY":
            t["legacy"] += 1                            # audited apart, never scored
            continue
        t[verdict if verdict in ("agree", "safe", "label", "disagree") else "error"] += 1
        if verdict in ("disagree", "error") and len(disagreements) < 40:
            # a disagreement is only REVIEWABLE if it records what the candidate said
            disagreements.append({"task": task, "input": inp, "expected": exp,
                                  "got": got, "reference_tier": tier,
                                  "source_ref": it.get("source_ref")})

    for task, t in tasks.items():
        judged = t["agree"] + t["label"] + t["disagree"]   # safe abstentions excluded
        # the gate is the DECISION; strict label equality is reported beside it
        t["agreement_pct"] = round(100.0 * (t["agree"] + t["label"]) / judged, 1) \
            if judged else 0.0
        t["strict_pct"] = round(100.0 * t["agree"] / judged, 1) if judged else 0.0
        t["judged"] = judged
        t["floor"] = sb.floor_for(task)
        t["schema_pct"] = round(100.0 * t["schema_ok"] / t["schema_seen"], 1)             if t["schema_seen"] else 0.0
        t["secs_per_call"] = round(t["secs"] / t["n"], 1) if t["n"] else 0.0
        # what NOTHING scores here, and whether this candidate beats it
        t["null"] = null_baseline(task, [i for i in items if i["task"] == task])
        t["lift_pct"] = round(t["agreement_pct"] - t["null"]["pct"], 1)
        t["beats_null"] = t["lift_pct"] >= MIN_LIFT_PCT
        t["cleared"] = bool(judged >= sb.MIN_SAMPLES
                            and t["beats_null"]
                            and t["agreement_pct"] >= t["floor"]
                            and t["schema_pct"] == 100.0)   # one wrong key disqualifies
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ")
    model = getattr(client, "model", "?")
    for t in tasks.values():
        t["scored_at"], t["scored_model"] = now, model
    out_path = os.path.join(root, "books", "model_shadow_report.json")
    if os.path.exists(out_path):
        # The report is a per-TASK ledger of licenses, each stamped with the model that
        # earned it. Scoring gemma4 on IAS 16 must not revoke the license qwen earned on
        # question_word -- so entries for OTHER tasks are always carried forward, and an
        # entry for a task this run DID score is replaced. Safety comes from the
        # switchboard checking scored_model, not from refusing to merge.
        try:
            with open(out_path, encoding="utf-8") as fh:
                prev = json.load(fh)
            merged = dict(prev.get("tasks") or {})
            merged.update(tasks)
            tasks = merged
        except Exception:
            pass
    report = {"generated_at": now, "shadow_model": model,
              "min_samples": sb.MIN_SAMPLES, "tasks": tasks,
              "scored_task": only_task, "disagreement_samples": disagreements,
              "shadow_calls": getattr(client, "calls", 0)}
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=1, default=str)
    report["path"] = out_path
    return report
