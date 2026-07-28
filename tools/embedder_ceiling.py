"""The decisive test for a candidate embedder, run BEFORE any threshold sweep.

    py tools/embedder_ceiling.py bge-large                   (Ollama tag)
    py tools/embedder_ceiling.py bge-large --url http://...  (any OpenAI-compatible)

WHY THIS ORDER
The mxbai study spent an afternoon grid-searching ~5,000 threshold/margin combinations
and produced a "96.8% / 94.4%" winner that turned out to commit on 6 of 916 inputs —
it scored well by switching the rung OFF. The number that actually decided the question
took one pass and no sweep at all:

    of the inputs the INCUMBENT committed on, does the candidate rank the SAME rule #1?

That is threshold-free. A threshold can only ever REMOVE a commitment; it can never
promote a rule the candidate ranked second. So this is a hard CEILING on any
calibration, and mxbai's was 63% (fn) / 59% (ias16) — two in five decisions
unrecoverable, a model-skill limit rather than a knob. Measuring it first is the
difference between an hour and a minute.

SECOND, and only if the ceiling is decent: are the two hard cases even FEASIBLE?

    annual repainting of the office walls      must ABSTAIN on ias16
    ergonomic sitting solution for the studio  must reach IAS16.07

They are separable only if a threshold sits in (repaint_score, chair_score] or a margin
in (repaint_gap, chair_gap]. If the input that must abstain scores HIGHER than the one
that must commit, the window is EMPTY and no parameter exists — mxbai inverted under
every prefixed and centred encoding. Printing the windows says "impossible" up front
instead of after a sweep.

Read-only over Pepper. Writes one report to books/embedder_ceiling_<model>.json.
"""
import json
import os
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

BASELINE = os.path.join(ROOT, "tests", "golden", "semantic_baseline.json")
REPAINT = "annual repainting of the office walls"
CHAIR = "ergonomic sitting solution for the studio"
CHAIR_WANT = "IAS16.07"
# BGE and mxbai are both trained with an asymmetric retrieval instruction on the QUERY
# side only. Worth testing both ways: for mxbai the prefix INVERTED the hard cases.
PREFIX = "Represent this sentence for searching relevant passages: "
WORKERS = 8


def embed_many(texts, model, url, prefix=""):
    """Embed with an Ollama / OpenAI-compatible /embeddings endpoint."""
    out, lock_err = {}, []

    def one(t):
        body = json.dumps({"model": model, "input": prefix + t}).encode()
        req = urllib.request.Request(url, data=body, method="POST",
                                     headers={"Authorization": "Bearer local",
                                              "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=120) as r:
            return t, json.loads(r.read().decode())["data"][0]["embedding"]

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for t, v in pool.map(one, texts):
            out[t] = v
    return out


def _norm(v):
    n = sum(x * x for x in v) ** 0.5 or 1.0
    return [x / n for x in v]


def cos(a, b):
    return sum(x * y for x, y in zip(a, b))


def rung_docs():
    """The two rungs' rule documents, exactly as pipeline.py builds them."""
    from backend.pepper.mind import semantic_matcher as smx
    from backend.pepper.mind import cost_classifier as cc
    from backend.pepper.mind import principle_memory as pm
    doc = smx.SemanticMatcher._doc
    fn = [{"id": p.get("id", ""), "function": p.get("function", ""),
           "doc": doc(None, p)} for p in cc.load_principles()]
    ias16 = pm.load_principles(os.path.join(ROOT, "the_mind", "principles", "ias16"))
    adapted = [{"id": p.id, "function": p.effect,
                "caption": p.name + " " + p.description,
                "why": p.text[:400], "triggers": p.triggers} for p in ias16]
    i16 = [{"id": a["id"], "function": a["function"], "doc": doc(None, a)} for a in adapted]
    return {"fn": fn, "ias16": i16}


def rank(qv, rules, vecs):
    """(top_score, top_id, best_other_function_score) — mirrors SemanticMatcher.match."""
    scored = sorted(((round(cos(qv, vecs[r["doc"]]), 3), r) for r in rules),
                    key=lambda x: -x[0])
    s1, r1 = scored[0]
    other = next((s for s, r in scored[1:] if r["function"] != r1["function"]), 0.0)
    return s1, r1["id"], other


def main(argv):
    model = argv[0] if argv else "bge-large"
    url = "http://127.0.0.1:11434/v1/embeddings"
    if "--url" in argv:
        url = argv[argv.index("--url") + 1]

    with open(BASELINE, encoding="utf-8") as fh:
        base = json.load(fh)
    rows, texts = base["rows"], list(base["rows"].keys())
    rules = rung_docs()
    print("candidate : %s" % model)
    print("incumbent : %s" % base["embedder"])
    print("inputs    : %d   rules: fn=%d ias16=%d\n"
          % (len(texts), len(rules["fn"]), len(rules["ias16"])))
    sys.stdout.flush()

    report = {"candidate": model, "incumbent": base["embedder"], "encodings": {}}
    for enc, qpre, rpre in (("plain", "", ""), ("qpref", PREFIX, "")):
        t0 = time.time()
        docs = sorted({r["doc"] for rg in rules for r in rules[rg]})
        try:
            qv = {t: _norm(v) for t, v in embed_many(texts, model, url, qpre).items()}
            rv = {d: _norm(v) for d, v in embed_many(docs, model, url, rpre).items()}
        except Exception as e:
            print("  [%s] FAILED: %s — is the model pulled?" % (enc, str(e)[:90]))
            return 1
        dim = len(next(iter(qv.values())))
        enc_rep = {"dim": dim, "secs": round(time.time() - t0, 1)}
        print("=== encoding: %s   (%d-d, %.0fs) ===" % (enc, dim, enc_rep["secs"]))

        # 1. THE CEILING — no threshold can beat this
        for rg in ("fn", "ias16"):
            committed = [t for t in texts if rows[t].get(rg)]
            hit = sum(1 for t in committed
                      if rank(qv[t], rules[rg], rv)[1] == rows[t][rg]["id"])
            pct = 100.0 * hit / len(committed) if committed else 0.0
            enc_rep["ceiling_" + rg] = round(pct, 1)
            verdict = "STRONG" if pct >= 85 else "usable" if pct >= 70 else "CEILING TOO LOW"
            print("  ceiling %-6s top-1 == incumbent on %3d/%-3d = %5.1f%%   %s"
                  % (rg, hit, len(committed), pct, verdict))

        # 2. hard-case FEASIBILITY — is a separating parameter even possible?
        rp = rank(qv[REPAINT], rules["ias16"], rv)
        ch = rank(qv[CHAIR], rules["ias16"], rv)
        feasible_rule = ch[1] == CHAIR_WANT
        th_win = (rp[0], ch[0])
        mg_win = (rp[0] - rp[2], ch[0] - ch[2])
        enc_rep.update({"repaint": rp, "chair": ch,
                        "chair_top1_correct": feasible_rule,
                        "threshold_window": th_win, "margin_window": mg_win})
        print("  repaint  top1=%-11s s1=%.3f gap=%.3f" % (rp[1], rp[0], rp[0] - rp[2]))
        print("  chair    top1=%-11s s1=%.3f gap=%.3f  (want %s: %s)"
              % (ch[1], ch[0], ch[0] - ch[2], CHAIR_WANT,
                 "YES" if feasible_rule else "NO — unreachable at any threshold"))
        print("  threshold window (%.3f, %.3f]  %s" % (
            th_win[0], th_win[1], "OK" if th_win[1] > th_win[0] else "EMPTY (inverted)"))
        print("  margin    window (%.3f, %.3f]  %s\n" % (
            mg_win[0], mg_win[1], "OK" if mg_win[1] > mg_win[0] else "EMPTY (inverted)"))
        report["encodings"][enc] = enc_rep
        sys.stdout.flush()

    out = os.path.join(ROOT, "books",
                       "embedder_ceiling_%s.json" % model.replace(":", "_").replace("/", "_"))
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=1)
    best = max(e["ceiling_ias16"] for e in report["encodings"].values())
    print("VERDICT: best ias16 ceiling %.1f%% — %s" % (
        best, "worth a threshold sweep" if best >= 70 else
        "STOP: a sweep cannot fix a rank-quality ceiling (mxbai was 59%)"))
    print("-> %s" % out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
