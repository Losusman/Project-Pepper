"""Offline grid-search of (threshold, margin) per rung, over cached embeddings.

Nothing here calls Ollama. The per-text ranking is computed once per encoding; a
(threshold, margin) trial is then O(1) per text, so thousands of combinations sweep
in seconds.

Encodings under test:
  plain          query and rule doc embedded as-is            (what the first run did)
  qpref          mxbai retrieval prefix on the QUERY only     (asymmetric, as trained)
  bothpref       prefix on both sides                         (control)
  *_c            the same, with the corpus mean removed then re-normalised
                 (kills the "hub" direction that compresses every cosine)
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C

REPAINT = "annual repainting of the office walls"
CHAIR = "ergonomic sitting solution for the studio"
CHAIR_WANT = "IAS16.07"


def centre(vecs, mu):
    return {k: C.norm([x - m for x, m in zip(v, mu)]) for k, v in vecs.items()}


def mean(vec_list):
    n = len(vec_list)
    d = len(vec_list[0])
    mu = [0.0] * d
    for v in vec_list:
        for i, x in enumerate(v):
            mu[i] += x
    return [x / n for x in mu]


def build_encodings(texts, rules):
    q_plain = C.load_vec("q_plain.json")
    q_pref = C.load_vec("q_prefixed.json")
    enc = {}
    enc["plain"] = ({t: q_plain[t] for t in texts},
                    {rg: C.load_vec("r_%s_plain.json" % rg) for rg in rules})
    enc["qpref"] = ({t: q_pref[C.MXBAI_PREFIX + t] for t in texts},
                    {rg: C.load_vec("r_%s_plain.json" % rg) for rg in rules})
    # prefixed rule caches are keyed by the PREFIXED doc -> re-key to the plain doc
    rpref = {}
    for rg in rules:
        v = C.load_vec("r_%s_prefixed.json" % rg)
        rpref[rg] = {r["doc"]: v[C.MXBAI_PREFIX + r["doc"]] for r in rules[rg]}
    enc["bothpref"] = ({t: q_pref[C.MXBAI_PREFIX + t] for t in texts}, rpref)
    # centred variants: subtract the mean of the QUERY corpus from everything
    for name in ("plain", "qpref", "bothpref"):
        q, r = enc[name]
        mu = mean(list(q.values()))
        enc[name + "_c"] = (centre(q, mu), {rg: centre(r[rg], mu) for rg in rules})
    return enc


def precompute(texts, rules, qvecs, rvecs):
    """Per text per rung: (top1_score, top1_id, best_other_function_score, full_ranked)."""
    out = {}
    for rg, rl in rules.items():
        docs = [rvecs[rg][r["doc"]] for r in rl]
        rows = {}
        for t in texts:
            q = qvecs[t]
            ranked = sorted(((round(C.cos(q, v), 3), r) for v, r in zip(docs, rl)),
                            key=lambda x: -x[0])
            s1, p1 = ranked[0]
            other = next((s for s, r in ranked if r["function"] != p1["function"]), 0.0)
            rows[t] = (s1, p1["id"], other, [(s, r["id"]) for s, r in ranked[:4]])
        out[rg] = rows
    return out


def call(row, th, mg):
    s1, id1, other, _ = row
    if s1 < th:
        return None
    if (s1 - other) >= mg:
        return (id1, s1)
    return None


def evaluate(texts, rows, baserows, rung, th, mg):
    counts = {}
    over_scores = []
    for t in texts:
        a = baserows[t].get(rung)
        c = call(rows[t], th, mg)
        v = C.verdict(a, c)
        counts[v] = counts.get(v, 0) + 1
        if v == "shadow_overconfident":
            over_scores.append(c[1])
    n = len(texts)
    agreed = counts.get("both_abstained", 0) + counts.get("same_rule", 0)
    committed = counts.get("same_rule", 0) + counts.get("different_rule", 0)
    return {"th": round(th, 3), "mg": round(mg, 3), "verdicts": counts,
            "agreement": round(100.0 * agreed / n, 1),
            "rule_agreement": (round(100.0 * counts.get("same_rule", 0) / committed, 1)
                               if committed else None),
            "overconfident": counts.get("shadow_overconfident", 0),
            "committed": committed}


def frange(a, b, step):
    out, x = [], a
    while x <= b + 1e-9:
        out.append(round(x, 4))
        x += step
    return out


def main():
    base = C.load_baseline()
    texts = list(base["rows"].keys())
    baserows = base["rows"]
    with open(os.path.join(C.CACHE, "rules.json"), encoding="utf-8") as fh:
        rules = json.load(fh)

    enc = build_encodings(texts, rules)
    pre = {name: precompute(texts, rules, q, r) for name, (q, r) in enc.items()}

    # ---------- 0. replication check: inherited thresholds, plain encoding ----------
    fn_th, fn_mg = base["thresholds"]["fn"]
    i16_th, i16_mg = base["thresholds"]["ias16"]
    print("=== replication check (plain encoding, inherited thresholds) ===")
    print("  expect fn 64.7%% / 306 overconf ; ias16 92.2%% / 23 overconf")
    for rg, th, mg in (("fn", fn_th, fn_mg), ("ias16", i16_th, i16_mg)):
        e = evaluate(texts, pre["plain"][rg], baserows, rg, th, mg)
        print("  %-6s th=%.2f mg=%.2f -> agreement %.1f%%  overconf %d  verdicts %s"
              % (rg, th, mg, e["agreement"], e["overconfident"], e["verdicts"]))

    # ---------- 1. hard-case feasibility, per encoding ----------
    print("\n=== hard cases: is the RANKING even right? (top-4, ias16 rung) ===")
    for name in pre:
        r = pre[name]["ias16"]
        rp, ch = r[REPAINT], r[CHAIR]
        print("  [%s]" % name)
        print("     repaint  top1=%s other=%.3f gap=%.3f  %s"
              % (rp[1], rp[2], rp[0] - rp[2], rp[3]))
        print("     chair    top1=%s other=%.3f gap=%.3f  %s"
              % (ch[1], ch[2], ch[0] - ch[2], ch[3]))
        ok = ch[1] == CHAIR_WANT
        print("     chair top-1 is %s -> %s" % (CHAIR_WANT, "FEASIBLE" if ok else "IMPOSSIBLE"))

    # also what the incumbent recorded
    print("\n  incumbent (openai) baseline rows:")
    print("     repaint ias16=%s fn=%s" % (baserows[REPAINT]["ias16"], baserows[REPAINT]["fn"]))
    print("     chair   ias16=%s fn=%s" % (baserows[CHAIR]["ias16"], baserows[CHAIR]["fn"]))

    # ---------- 2. full sweep ----------
    results = {}
    for name in pre:
        results[name] = {}
        for rg in ("fn", "ias16"):
            rows = pre[name][rg]
            lo = min(r[0] for r in rows.values())
            hi = max(r[0] for r in rows.values())
            grid = []
            for th in frange(round(lo - 0.02, 2), round(hi + 0.02, 2), 0.005):
                for mg in frange(0.0, 0.30, 0.005):
                    grid.append(evaluate(texts, rows, baserows, rg, th, mg))
            results[name][rg] = grid
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "sweep_results.json"), "w", encoding="utf-8") as fh:
        json.dump({"encodings": list(pre), "grid": results}, fh)

    # ---------- 3. best per encoding/rung under the constraints ----------
    print("\n=== best (threshold, margin) per encoding ===")
    for name in pre:
        print("\n  [%s]" % name)
        for rg in ("fn", "ias16"):
            rows = pre[name][rg]
            cand = results[name][rg]
            if rg == "ias16":
                cand = [e for e in cand
                        if call(rows[REPAINT], e["th"], e["mg"]) is None
                        and (call(rows[CHAIR], e["th"], e["mg"]) or ("", 0))[0] == CHAIR_WANT]
                tag = "hard-constraints satisfied"
            else:
                tag = "unconstrained"
            if not cand:
                print("    %-6s NO (th,mg) satisfies the hard constraints" % rg)
                continue
            # objective: fewest overconfident, then highest agreement
            cand.sort(key=lambda e: (e["overconfident"], -e["agreement"]))
            b = cand[0]
            # and the best-agreement point among those with <= best overconf
            print("    %-6s %s: %d candidate points" % (rg, tag, len(cand)))
            print("       min-overconf : th=%.3f mg=%.3f  agree %.1f%%  overconf %d  %s"
                  % (b["th"], b["mg"], b["agreement"], b["overconfident"], b["verdicts"]))
            cand.sort(key=lambda e: (-e["agreement"], e["overconfident"]))
            a = cand[0]
            print("       max-agree    : th=%.3f mg=%.3f  agree %.1f%%  overconf %d  %s"
                  % (a["th"], a["mg"], a["agreement"], a["overconfident"], a["verdicts"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
