"""Replay the pinned baseline through a candidate embedder and report what differs.

The dual-run in semantic_shadow.py accumulates evidence on live traffic, which is the
right instrument for a production decision but takes weeks. This does the same
comparison in one pass over the SAME 916 inputs the incumbent was pinned on, so the
candidate can be calibrated and sanity-checked today.

It decides NOTHING. It writes no config, touches no books, and its output is a table.

Two numbers matter and they are not the same number:

  rule agreement   of the queries where BOTH committed, how often the same rule won.
                   This is the obvious metric and the less important one.
  overconfidence   how often the INCUMBENT abstained and the candidate committed.
                   The rung's safety property is the wide margin that keeps "annual
                   repainting" off the balance sheet. A candidate that agrees on
                   every match but stops abstaining has regressed dangerously.

Cosine scales are model-specific (mxbai is 1024-d, OpenAI 1536-d), so a lopsided
result here is usually CALIBRATION, not incompetence. The score distributions are
printed so the threshold can be set from data instead of guessed.
"""
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

BASELINE = os.path.join(ROOT, "tests", "golden", "semantic_baseline.json")
OUT = os.path.join(ROOT, "books", "semantic_candidate_report.json")
MODEL = os.environ.get("CAND_MODEL", "mxbai-embed-large")
BASE_URL = os.environ.get("CAND_URL", "http://127.0.0.1:11434/v1")
WORKERS = 8


def main():
    from backend.pepper.mind import semantic_matcher as smx
    from backend.pepper.mind import semantic_shadow as ssx
    from backend.pepper.mind import cost_classifier as cc

    with open(BASELINE, encoding="utf-8") as fh:
        base = json.load(fh)
    rows = base["rows"]
    fn_th, fn_mg = base["thresholds"]["fn"]
    i16_th, i16_mg = base["thresholds"]["ias16"]
    print("baseline: %s, %d inputs" % (base["embedder"], len(rows)))
    print("candidate: %s @ %s   (inheriting thresholds fn %.2f/%.2f, ias16 %.2f/%.2f)"
          % (MODEL, BASE_URL, fn_th, fn_mg, i16_th, i16_mg))
    sys.stdout.flush()

    principles = cc.load_principles()
    cand_fn = smx.from_openai(principles, api_key="local", model=MODEL,
                              base_url=BASE_URL, threshold=fn_th, margin=fn_mg,
                              vector_cache=os.path.join(ROOT, "the_mind",
                                                        "rule_vectors_cand_fn.json"))
    # the IAS 16 rung is built over the SAME adapted principle shape the pipeline uses
    from backend.pepper.mind import principle_memory as pm
    ias16 = pm.load_principles(os.path.join(ROOT, "the_mind", "principles", "ias16")) \
        if hasattr(pm, "load_principles") else []
    adapted = [{"id": p.id, "function": p.effect, "caption": p.name + " " + p.description,
                "why": p.text[:400], "triggers": p.triggers} for p in ias16]
    cand_i16 = smx.SemanticMatcher(adapted, embedder=cand_fn.embedder,
                                   threshold=i16_th, margin=i16_mg,
                                   vector_cache=os.path.join(ROOT, "the_mind",
                                                             "rule_vectors_cand_ias16.json"))

    texts = list(rows.keys())
    out, t0 = {}, time.time()

    def one(t):
        rec = {}
        for key, m in (("fn", cand_fn), ("ias16", cand_i16)):
            try:
                r = m.match(t)
                rec[key] = ({"id": r.get("id"), "score": round(float(r.get("score") or 0), 4)}
                            if r else None)
            except Exception as e:
                rec[key] = None
                rec[key + "_error"] = type(e).__name__
        return t, rec

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for i, (t, rec) in enumerate(pool.map(one, texts), 1):
            out[t] = rec
            if i % 200 == 0:
                print("  %d/%d (%.0fs)" % (i, len(texts), time.time() - t0))
                sys.stdout.flush()

    report = {"candidate": MODEL, "baseline_embedder": base["embedder"],
              "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ"),
              "wall_seconds": round(time.time() - t0, 1), "rungs": {}}
    for rung in ("fn", "ias16"):
        counts, scores_when_active_abstained, overconf = {}, [], []
        for t in texts:
            a = rows[t].get(rung)
            c = out[t].get(rung)
            v = ssx.verdict(a, c)
            counts[v] = counts.get(v, 0) + 1
            if v == "shadow_overconfident":
                scores_when_active_abstained.append(c["score"])
                if len(overconf) < 12:
                    overconf.append({"text": t[:60], "candidate_said": c})
        committed = counts.get("same_rule", 0) + counts.get("different_rule", 0)
        agreed = counts.get("both_abstained", 0) + counts.get("same_rule", 0)
        n = len(texts)
        scores_when_active_abstained.sort()
        report["rungs"][rung] = {
            "verdicts": counts,
            "overall_agreement_pct": round(100.0 * agreed / n, 1),
            "rule_agreement_pct": (round(100.0 * counts.get("same_rule", 0) / committed, 1)
                                   if committed else None),
            "overconfident": counts.get("shadow_overconfident", 0),
            # if the candidate commits where we abstain, this is the score band to
            # raise the threshold ABOVE -- calibration read from data, not guessed
            "overconfident_score_p50": (scores_when_active_abstained[len(scores_when_active_abstained)//2]
                                        if scores_when_active_abstained else None),
            "overconfident_score_max": (scores_when_active_abstained[-1]
                                        if scores_when_active_abstained else None),
            "samples": overconf,
        }
    # the two cases that must never regress
    report["hard_cases"] = {}
    for probe in ("annual repainting of the office walls",
                  "ergonomic sitting solution for the studio"):
        report["hard_cases"][probe] = {"incumbent": rows.get(probe, {}).get("ias16"),
                                       "candidate": out.get(probe, {}).get("ias16")}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=1)

    print("\n=== %s vs %s, %d inputs, %.0fs ===" % (MODEL, base["embedder"], len(texts),
                                                    report["wall_seconds"]))
    for rung, r in report["rungs"].items():
        print("\n  [%s]  overall agreement %.1f%%   rule agreement %s" % (
            rung, r["overall_agreement_pct"],
            "n/a" if r["rule_agreement_pct"] is None else "%.1f%%" % r["rule_agreement_pct"]))
        for k, v in sorted(r["verdicts"].items(), key=lambda kv: -kv[1]):
            flag = "   <-- DANGEROUS" if k == "shadow_overconfident" else ""
            print("      %-22s %5d%s" % (k, v, flag))
        if r["overconfident"]:
            print("      overconfident scores: p50=%.3f max=%.3f  (raise threshold above this)"
                  % (r["overconfident_score_p50"], r["overconfident_score_max"]))
    print("\n  hard cases (must not regress):")
    for probe, h in report["hard_cases"].items():
        print("    %-44s incumbent=%s" % (probe[:44], h["incumbent"]))
        print("    %-44s candidate=%s" % ("", h["candidate"]))
    print("\n  -> %s" % OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
