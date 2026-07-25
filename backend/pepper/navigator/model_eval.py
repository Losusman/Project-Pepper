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

Output: one JSONL, `{task, input, expected, reference_tier, source_ref}` per line.
Read-only over the stores; regenerable identically at any time.
"""
import json
import os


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
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, default=str) + "\n")
    summary = {}
    for row in rows:
        summary[row["task"]] = summary.get(row["task"], 0) + 1
    return {"path": out_path, "total": len(rows), "by_task": summary}


def _harvest(root):
    tm = os.path.join(root, "the_mind")
    bk = os.path.join(root, "books")
    rows = []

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
            rows.append({"task": "function_classify",
                         "input": {"vendor": r.get("vendor"),
                                   "essence": r.get("essence")},
                         "expected": {"function": r["function"]},
                         "reference_tier": "MODEL_ACCEPTED",
                         "source_ref": "fcache:" + str(r.get("key", ""))[:40]})

    for std in ("ias16", "ias38"):
        for r in _lines(os.path.join(tm, "principles", std, "_learned.jsonl")):
            if str(r.get("source", "")).startswith("deepseek") and r.get("effect"):
                rows.append({"task": std + "_refine",
                             "input": {"description": r.get("raw", r.get("sig"))},
                             "expected": {"effect": r["effect"],
                                          "driver": r.get("driver")},
                             "reference_tier": "MODEL_ACCEPTED",
                             "source_ref": std + ":" + str(r.get("sig", ""))[:36]})

    seen_drafts = {}
    for r in _lines(os.path.join(bk, "email_drafts.jsonl")):
        seen_drafts[r.get("draft_id")] = r                 # last state wins
    for d in seen_drafts.values():
        facts = d.get("facts") or {}
        if facts.get("total"):
            rows.append({"task": "invoice_extract",
                         "input": {"subject": d.get("subject"),
                                   "direction": d.get("direction")},
                         "expected": facts,
                         "reference_tier": "HUMAN_CONFIRMED"
                         if d.get("state") == "captured" else "MODEL_ACCEPTED",
                         "source_ref": "email:" + str(d.get("draft_id"))})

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
