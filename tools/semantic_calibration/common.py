"""Shared loading/geometry for the mxbai calibration. READ-ONLY over Project Pepper.

Everything Pepper-side is imported, never re-implemented, so the match semantics are
byte-identical to production. Nothing is written outside this folder.
"""
import json
import math
import os
import sys

PEPPER = r"C:\Users\losus\OneDrive\Documents\Project Pepper"
HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "cache")
BASELINE = os.path.join(PEPPER, "tests", "golden", "semantic_baseline.json")

# mxbai-embed-large was trained with an asymmetric retrieval prefix on the QUERY side.
MXBAI_PREFIX = "Represent this sentence for searching relevant passages: "

if PEPPER not in sys.path:
    sys.path.insert(0, PEPPER)


def pepper_mods():
    from backend.pepper.mind import semantic_matcher as smx
    from backend.pepper.mind import cost_classifier as cc
    from backend.pepper.mind import principle_memory as pm
    return smx, cc, pm


def load_rules():
    """The two rungs exactly as pipeline.py builds them (lines 159-196)."""
    smx, cc, pm = pepper_mods()
    fn = cc.load_principles()
    ias16 = pm.load_principles(os.path.join(PEPPER, "the_mind", "principles", "ias16"))
    adapted = [{"id": p.id, "function": p.effect,
                "caption": p.name + " " + p.description,
                "why": p.text[:400], "triggers": p.triggers} for p in ias16]
    # _doc() does not touch self -> call it unbound so the doc text is identical.
    doc = smx.SemanticMatcher._doc
    rungs = {
        "fn":    [{"id": p.get("id", ""), "function": p.get("function"), "doc": doc(None, p)}
                  for p in fn],
        "ias16": [{"id": p.get("id", ""), "function": p.get("function"), "doc": doc(None, p)}
                  for p in adapted],
    }
    return rungs


def load_baseline():
    with open(BASELINE, encoding="utf-8") as fh:
        return json.load(fh)


def norm(v):
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def cos(a, b):
    return sum(x * y for x, y in zip(a, b))


def load_vec(name):
    with open(os.path.join(CACHE, name), encoding="utf-8") as fh:
        return json.load(fh)


# ---- the production decision, replicated exactly (semantic_matcher.search/match) ----

def decide(sims, rules, threshold, margin):
    """sims: list of raw cosines aligned to `rules` (rule-file order).

    Mirrors search(): round to 3dp, stable sort by -score (ties keep rule order);
    then match(): top-1 must clear `threshold` AND beat the best DIFFERENT-function
    rule by >= `margin`. Returns (id, score) or None for an abstention.
    """
    ranked = sorted(((round(s, 3), r) for s, r in zip(sims, rules)), key=lambda x: -x[0])
    if not ranked:
        return None
    s1, p1 = ranked[0]
    if s1 < threshold:
        return None
    other = next((s for s, r in ranked if r["function"] != p1["function"]), 0.0)
    if (s1 - other) >= margin:
        return (p1["id"], s1)
    return None


def verdict(active, cand):
    """semantic_shadow.verdict(), on (id, score) tuples / None."""
    if active is None and cand is None:
        return "both_abstained"
    if active is None:
        return "shadow_overconfident"
    if cand is None:
        return "shadow_abstained"
    return "same_rule" if active["id"] == cand[0] else "different_rule"
