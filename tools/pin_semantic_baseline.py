"""Pin the semantic rung's CURRENT behaviour — the definition of "same result".

WHY THIS EXISTS
The semantic matcher has ZERO test coverage. Its two hard-won behaviours live only in
a code comment in pipeline.py:

    # right answer at 0.21 -- but a WRONG capitalisation ("annual repainting", top-1
    # CAPITALISE by 0.03) must abstain, hence low threshold + WIDE margin.

So today, swapping the embedder could start capitalising annual repainting and the
whole suite would still pass. Before anything is swapped or shadowed, the incumbent's
behaviour has to be RECORDED. That record is what any candidate is measured against.

WHAT IT RECORDS, per input, for BOTH rungs the pipeline builds:
    fn      the IAS 1 function matcher   (cost_classifier's semantic rung)
    ias16   the IAS 16 injector's rung   (paraphrase -> recognition principle)
each as {id, score} or null for an ABSTENTION. The abstention is not a gap in the
data -- it is the safety behaviour, and a candidate that stops abstaining has
regressed even if its top-1 agreement looks perfect.

INPUTS: every distinct real bank description Pepper has ever seen (live + sandbox
stores), plus authored PARAPHRASE PROBES. The probes matter because the semantic rung
exists precisely for wording the keyword layer misses -- a corpus of strings the
regex already catches would test the regex.

Costs a fraction of a cent (text-embedding-3-small, ~12 tokens per input) and writes
only to tests/golden/. Read-only over the stores.
"""
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

OUT = os.path.join(ROOT, "tests", "golden", "semantic_baseline.json")
WORKERS = 12

# ---- authored paraphrase probes: what the rung is FOR --------------------------
# Each dodges the literal trigger words, so it can only be resolved by meaning.
# `expect` is a NOTE for a human reader, never an assertion -- this file records what
# the incumbent DOES, it does not grade it.
PROBES = [
    # the two cases the pipeline comment calls out by name
    ("annual repainting of the office walls", "must NOT capitalise (servicing)"),
    ("ergonomic sitting solution for the studio", "should reach office furniture"),
    # IAS 16 paraphrases with no trigger word
    ("a sit-stand work surface for the design team", "furniture"),
    ("portable computing device for the new starter", "equipment"),
    ("high-resolution display panel", "equipment"),
    ("cold storage unit for the staff kitchen", "appliance/equipment"),
    ("powered cutting tool for the workshop", "tool/equipment"),
    ("four-wheeled delivery transport", "vehicle"),
    ("making good the premises after the leak", "repair, not improvement"),
    ("routine servicing of the heating system", "servicing"),
    ("swapping the worn compressor for a new one", "component replacement"),
    ("bringing the machine into working order on site", "directly attributable"),
    # function-of-expense paraphrases (IAS 1.103)
    ("compute capacity that keeps the product online", "cost_of_sales"),
    ("paid search placements to win new customers", "selling"),
    ("moving parcels to the buyer after checkout", "distribution"),
    ("engineers building the next release", "r_and_d"),
    ("the firm's statutory audit", "administrative"),
    ("headhunter fee for the finance hire", "administrative"),
    ("card processing charges on customer payments", "cost_of_sales"),
    ("conference stand to meet prospects", "selling"),
    # NEGATIVE controls: nothing should match confidently
    ("zzzz qqqq xxxx", "noise -> abstain"),
    ("41", "torn statement row -> abstain"),
    ("NON-STG TRANS FEE", "bank mechanic -> abstain"),
    ("payment received with thanks", "ambiguous -> abstain"),
]


def _lines(path):
    if not os.path.exists(path):
        return []
    out = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            try:
                out.append(json.loads(line))
            except Exception:
                continue
    return out


def collect_inputs():
    """Every distinct real description Pepper has seen. Duplicates are pointless:
    embeddings are deterministic, so the same string twice is the same vector."""
    sb = os.path.join(ROOT, "output", "live_test3_root")
    texts, sources = {}, {}

    def add(src, items):
        for t in items:
            t = str(t or "").strip()
            if len(t) >= 3 and t not in texts:
                texts[t] = src
                sources[src] = sources.get(src, 0) + 1

    add("shadow", [r.get("desc") for r in _lines(os.path.join(ROOT, "books/shadow.jsonl"))])
    add("shadow", [r.get("desc") for r in _lines(os.path.join(sb, "books/shadow.jsonl"))])
    add("navlog", [r.get("raw") for r in _lines(os.path.join(ROOT, "the_mind/navigation_log.jsonl"))])
    add("navlog", [r.get("raw") for r in _lines(os.path.join(sb, "the_mind/navigation_log.jsonl"))])
    for base in (ROOT, sb):
        add("ias16_learned", [r.get("raw") or r.get("sig")
                              for r in _lines(os.path.join(base, "the_mind/principles/ias16/_learned.jsonl"))])
    add("fcache", [r.get("vendor") for r in _lines(os.path.join(ROOT, "the_mind/cost_function_learned.jsonl"))])
    try:
        with open(os.path.join(sb, "books/suspense.json"), encoding="utf-8") as fh:
            d = json.load(fh)
        add("suspense", [i.get("desc") for i in (d.values() if isinstance(d, dict) else d)])
    except Exception:
        pass
    for r in _lines(os.path.join(ROOT, "books/model_eval_set.jsonl")):
        inp = r.get("input") or {}
        add("eval", [inp.get("description") or (inp.get("item") or {}).get("desc")
                     or inp.get("vendor")])
    return texts, sources


def shape(m):
    """A match, reduced to what a regression must preserve. None = ABSTAINED, which is
    a behaviour to protect, not missing data."""
    if not m:
        return None
    return {"id": m.get("id"), "score": round(float(m.get("score") or 0), 4),
            "function": m.get("function")}


def main():
    from backend.pepper.orchestrator.pipeline import Pepper
    p = Pepper(ROOT)
    if p.semantic != "openai":
        print("REFUSING: semantic rung is %r, not the OpenAI incumbent — a baseline "
              "pinned from the hashing fallback would be worthless." % p.semantic)
        return 1

    texts, sources = collect_inputs()
    corpus = [(t, sources_key) for t, sources_key in texts.items()]
    for probe, note in PROBES:
        if probe not in texts:
            corpus.append((probe, "probe"))
    print("inputs: %d real + %d probes = %d distinct" % (len(texts), len(PROBES), len(corpus)))
    print("embedder: %s  fn(th=%.2f,mg=%.2f)  ias16(th=%.2f,mg=%.2f)" % (
        p.matcher.embedder.name, p.matcher.threshold, p.matcher.margin,
        p.ias16_sem.threshold, p.ias16_sem.margin))
    sys.stdout.flush()

    rows, t0 = {}, time.time()

    def one(item):
        text, src = item
        rec = {"src": src}
        try:
            rec["fn"] = shape(p.matcher.match(text))
        except Exception as e:
            rec["fn_error"] = type(e).__name__
        try:
            rec["ias16"] = shape(p.ias16_sem.match(text))
        except Exception as e:
            rec["ias16_error"] = type(e).__name__
        return text, rec

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for i, (text, rec) in enumerate(pool.map(one, corpus), 1):
            rows[text] = rec
            if i % 200 == 0:
                print("  %d/%d  (%.0fs)" % (i, len(corpus), time.time() - t0))
                sys.stdout.flush()

    fn_hit = sum(1 for r in rows.values() if r.get("fn"))
    i16_hit = sum(1 for r in rows.values() if r.get("ias16"))
    baseline = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "embedder": p.matcher.embedder.name,
        "thresholds": {"fn": [p.matcher.threshold, p.matcher.margin],
                       "ias16": [p.ias16_sem.threshold, p.ias16_sem.margin]},
        "counts": {"inputs": len(rows), "fn_matched": fn_hit,
                   "fn_abstained": len(rows) - fn_hit, "ias16_matched": i16_hit,
                   "ias16_abstained": len(rows) - i16_hit},
        "probe_notes": {t: n for t, n in PROBES},
        "rows": rows,
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(baseline, fh, indent=1, sort_keys=True)
    print("\npinned -> %s" % OUT)
    print("  embed calls: %s   wall %.0fs" % (getattr(p.matcher.embedder, "calls", "?"),
                                              time.time() - t0))
    print("  fn:    %d matched / %d abstained" % (fn_hit, len(rows) - fn_hit))
    print("  ias16: %d matched / %d abstained" % (i16_hit, len(rows) - i16_hit))
    print("\n  the two documented hard cases:")
    for probe in ("annual repainting of the office walls",
                  "ergonomic sitting solution for the studio"):
        r = rows.get(probe, {})
        print("    %-44s fn=%s  ias16=%s" % (probe[:44], r.get("fn"), r.get("ias16")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
