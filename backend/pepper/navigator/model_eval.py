"""Step 0 of the open-model plan — freeze the judge before any candidate speaks.

Pepper already owns its evaluation corpus: every LLM answer the engine ACCEPTED is
sitting in the durable learned stores with full provenance. This module collects
them into one per-task eval set, so a model choice is a SCORE ON THIS SET — never a
vibe. Human-confirmed records outrank model-only ones (reference_tier).

Tasks harvested:
    vendor_enrich      navigation_log.jsonl (raw string -> accepted profile)
    facet              vendor_mind.jsonl (vendor+facet token -> product line)
    function_classify  cost_function_learned.jsonl, deepseek-sourced slots
    ias16_refine       principles/ias16/_learned.jsonl (raw -> effect/driver)
    ias38_refine       principles/ias38/_learned.jsonl
    invoice_extract    books/email_drafts.jsonl (email facts, human-confirmed first)
    reply_interpret    books/messaging_questions.jsonl (answered questions)

FIDELITY MATTERS. Production never asks the refiner a context-free question — it
carries the ENRICHED VENDOR ("easyJet (airline; sells flights)"), because live test
#3 proved a context-free refiner calls a flight booking PPE. So the corpus rebuilds
that same context line from the mesh at harvest time; a replay without it grades the
harness, not the model.

Output: one JSONL, `{task, input, expected, reference_tier, source_ref}` per line.
Read-only over the stores; regenerable identically at any time.
"""
import json
import os

from ..messaging import evidence as ev


def _lines(path):
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except Exception:
                continue


def build(root, out_path=None, extra_roots=()):
    """Harvest the main root plus any extra tenant/sandbox roots (the live-test
    sandboxes hold the richest corpora), deduplicated by (task, input)."""
    out_path = out_path or os.path.join(root, "books", "model_eval_set.jsonl")
    rows, seen = [], set()
    for r in (root,) + tuple(extra_roots):
        for row in _harvest(r):
            key = (row["task"], json.dumps(row["input"], sort_keys=True, default=str))
            if key not in seen:
                seen.add(key)
                rows.append(row)
    acceptance = os.path.join(root, "tests", "golden",
                              "model_acceptance_cases.json")
    if os.path.exists(acceptance):
        try:
            with open(acceptance, encoding="utf-8") as fh:
                authored = json.load(fh)
        except Exception:
            authored = []
        for row in authored:
            row = dict(row, critical=True, reference_tier="HUMAN_CONFIRMED")
            key = (row["task"], json.dumps(row["input"], sort_keys=True, default=str))
            if key not in seen:
                seen.add(key)
                rows.append(row)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, default=str) + "\n")
    summary = {}
    for row in rows:
        summary[row["task"]] = summary.get(row["task"], 0) + 1
    return {"path": out_path, "total": len(rows), "by_task": summary}


# Enough to clear MIN_SAMPLES with headroom; past that, more of the same bank strings
# buys nothing but shadow-run minutes.
QUESTION_CAP = 260


def _vendor_context(root):
    """(context_for_raw_string, context_for_canonical_name) — the vendor line exactly
    as pipeline._ias16_decide/_ias38_decide build it, recovered from the mesh."""
    from ..mesh import vendor_mind as vm
    mind = vm.VendorMind(os.path.join(root, "the_mind", "vendor_mind.jsonl"))

    def line(prof):
        sells = ("; sells " + ", ".join(prof.get("sells", [])[:3])) if prof.get("sells") else ""
        return "%s (%s%s)" % (prof.get("canonical_name", "unknown"),
                              prof.get("business_type", "unknown"), sells)

    def for_raw(raw):
        k = mind.resolve(raw or "")
        return line(k["profile"] if k else {})     # unresolvable -> "unknown (unknown)",
                                                   # exactly what an empty profile yields
    def known_for_raw(raw):
        """Just the business_type — what draft_question passes as `known`."""
        k = mind.resolve(raw or "")
        return (k["profile"].get("business_type", "") if k else "") or None

    by_name = {}
    for rec in mind.by_ckey.values():
        prof = rec.get("profile") or {}
        name = prof.get("canonical_name") or rec.get("canonical_name")
        if name:
            by_name[str(name).lower()] = prof
    return (for_raw, (lambda name: line(by_name.get(str(name or "").lower()) or {})),
            known_for_raw)


def _harvest(root):
    tm = os.path.join(root, "the_mind")
    bk = os.path.join(root, "books")
    rows = []
    ctx_for_raw, ctx_for_name, mind_resolve = _vendor_context(root)

    for r in _lines(os.path.join(tm, "navigation_log.jsonl")):
        if r.get("source") in ("api", "api_shadow") and r.get("raw") and \
                isinstance(r.get("output"), dict) and r["output"].get("business_type"):
            rows.append({"task": "vendor_enrich", "input": {"raw": r["raw"]},
                         "expected": {k: r["output"].get(k) for k in
                                      ("canonical_name", "business_type", "sells")},
                         "reference_tier": "MODEL_ACCEPTED",
                         "source_ref": "nav:" + r.get("ts", "")[:19]})

    for r in _lines(os.path.join(tm, "vendor_mind.jsonl")):
        if r.get("type") != "vendor":
            continue
        prof = r.get("profile") or {}
        for facet, data in (prof.get("facets") or {}).items():
            if data.get("product_line"):
                rows.append({"task": "facet",
                             "input": {"vendor": r.get("canonical_name"),
                                       "business_type": prof.get("business_type"),
                                       "facet_token": facet},
                             "expected": {"product_line": data["product_line"]},
                             "reference_tier": "MODEL_ACCEPTED",
                             "source_ref": "mesh:" + r.get("ckey", "")})

    for r in _lines(os.path.join(tm, "cost_function_learned.jsonl")):
        if "refiner unavailable" in str(r.get("reason", "")):
            continue                                   # offline FALLBACK, not a model
        if str(r.get("source", "")).startswith("deepseek") and r.get("function"):
            from ..mind.cost_classifier import FUNCTIONS
            rows.append({"task": "function_classify",
                         "input": {"vendor": r.get("vendor"),
                                   "essence": r.get("essence"),
                                   "vendor_context": ctx_for_name(r.get("vendor"))},
                         "expected": {"function": r["function"]},
                         # answers in a RETIRED vocabulary ("g_and_a", "sales_marketing")
                         # predate the IAS 1 function set: audited apart, never scored —
                         # a candidate must be judged against current doctrine
                         "reference_tier": "MODEL_ACCEPTED"
                         if r["function"] in FUNCTIONS else "LEGACY",
                         "source_ref": "fcache:" + str(r.get("key", ""))[:40]})

    for std in ("ias16", "ias38"):
        for r in _lines(os.path.join(tm, "principles", std, "_learned.jsonl")):
            if str(r.get("source", "")).startswith("deepseek") and r.get("effect"):
                raw = r.get("raw", r.get("sig"))
                rows.append({"task": std + "_refine",
                             "input": {"description": raw,
                                       "vendor_context": ctx_for_raw(raw)},
                             "expected": {"effect": r["effect"],
                                          "driver": r.get("driver")},
                             "reference_tier": "MODEL_ACCEPTED",
                             "source_ref": std + ":" + str(r.get("sig", ""))[:36]})

    raw_by_mid = {}
    for r in _lines(os.path.join(bk, "email_raw.jsonl")):
        if r.get("message_id"):
            raw_by_mid[r["message_id"]] = r
    seen_drafts = {}
    for r in _lines(os.path.join(bk, "email_drafts.jsonl")):
        seen_drafts[r.get("draft_id")] = r                 # last state wins
    for d in seen_drafts.values():
        facts = d.get("facts") or {}
        if facts.get("total"):
            rows.append({"task": "invoice_extract",
                         "input": {"subject": d.get("subject"),
                                   "text": (raw_by_mid.get(d.get("message_id")) or {}).get(
                                       "text", ""),
                                   "direction": d.get("direction")},
                         "expected": facts,
                         "reference_tier": "HUMAN_CONFIRMED"
                         if d.get("state") == "captured" else "MODEL_ACCEPTED",
                         "source_ref": "email:" + str(d.get("draft_id"))})

    # question_word has nothing to AGREE with — there is no correct sentence. What the
    # lane needs is INPUTS, and real parked items are the honest source: the model is
    # scored on whether it obeys the constraints the callsite promised the owner.
    qw, seen_desc = [], set()
    susp = os.path.join(bk, "suspense.json")
    if os.path.exists(susp):
        try:
            with open(susp, encoding="utf-8") as fh:
                parked = json.load(fh)
        except Exception:
            parked = {}
        for bank_id, item in (parked.items() if isinstance(parked, dict)
                              else enumerate(parked)):
            desc = str(item.get("desc") or "").strip()
            key = (desc.lower(), str(item.get("amount")))
            if not desc or key in seen_desc:
                continue        # every DISTINCT parked item is a distinct question —
                                # production asks about each one on its own
            if not ev.askable(item)[0]:
                continue
            seen_desc.add(key)
            k = mind_resolve(desc)
            qw.append({"task": "question_word",
                       "input": {"item": {"amount": item.get("amount"),
                                          "date": item.get("date"), "desc": desc,
                                          "event": item.get("event", "UNKNOWN")},
                                 "known": k or "unknown"},
                       "expected": {"compliance": True},
                       "reference_tier": "CONSTRAINT",
                       "source_ref": "suspense:" + str(bank_id)[:16]})
            if len(qw) >= QUESTION_CAP:
                break
    rows.extend(qw)

    seen_q = {}
    for r in _lines(os.path.join(bk, "messaging_questions.jsonl")):
        seen_q[r.get("question_id")] = r
    for q in seen_q.values():
        if q.get("status") == "resolved" and q.get("answer") and q.get("notes"):
            rows.append({"task": "reply_interpret",
                         "input": {"options": q.get("options"),
                                   "text": (q.get("notes") or [""])[0]},
                         "expected": {"choice": q["answer"]},
                         "reference_tier": "HUMAN_CONFIRMED",
                         "source_ref": "msg:" + str(q.get("question_id"))})
    return rows
