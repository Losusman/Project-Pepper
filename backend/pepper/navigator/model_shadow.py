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
# the wrong instrument. What matters is that the model obeys the constraints the
# callsite promised: no amounts or dates leaked back at the owner, no emoji, short,
# and actually a question. A lane can therefore be earned on COMPLIANCE, with no
# history at all — which is what makes the private WhatsApp lane reachable.
_EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿]")


def _compliant_question(expected, got):
    s = str((got or {}).get("sentence", "")).strip()
    if not s:
        return "safe"                                  # nothing said, nothing leaked
    if re.search(r"\d", s):
        return "disagree"                              # an amount or date leaked
    if _EMOJI.search(s) or len(s) > 140 or "?" not in s:
        return "disagree"
    return "agree"


def _agree_enrich(expected, got):
    if not isinstance(got, dict) or not got.get("business_type"):
        return "safe"
    et = set(str(expected.get("business_type", "")).lower().split())
    gt = set(str(got.get("business_type", "")).lower().split())
    en = str(expected.get("canonical_name", "")).lower().split()
    gn = str(got.get("canonical_name", "")).lower().split()
    name_ok = bool(en and gn and en[0] == gn[0])
    return "agree" if (name_ok or (et and gt and et & gt)) else "disagree"


def run(root, cfg, limit=0, client=None):
    if client is None:
        if not getattr(cfg, "llm_shadow", None):
            return {"error": "no llm_shadow model configured"}
        client = llm.make_client(root, type("C", (), {"llm": cfg.llm_shadow})())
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
                verdict = _compliant_question(exp, got)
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
                                    "by_tier": {}})
        t["n"] += 1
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
        t["cleared"] = bool(judged >= sb.MIN_SAMPLES
                            and t["agreement_pct"] >= t["floor"])
    report = {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ"),
              "shadow_model": getattr(client, "model", "?"),
              "min_samples": sb.MIN_SAMPLES, "tasks": tasks,
              "disagreement_samples": disagreements,
              "shadow_calls": getattr(client, "calls", 0)}
    out_path = os.path.join(root, "books", "model_shadow_report.json")
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=1, default=str)
    report["path"] = out_path
    return report
