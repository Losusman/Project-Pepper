"""Beyond the headline numbers: is mxbai RANKING like the incumbent, or just abstaining?

Overall agreement is dominated by both_abstained (the incumbent abstains on 863/916
for ias16, 881/916 for fn), so "abstain on everything" scores 94.2%/96.2% with zero
overconfidence. That is a degenerate optimum, not parity. This script separates:

  rank quality   threshold-free: on the inputs the incumbent COMMITTED on, does the
                 candidate put the same rule at top-1? This is the model's real skill.
  recall         of the incumbent's commitments, how many the candidate reproduces
                 under a given (threshold, margin).
  overconfidence the dangerous direction.

Also tests "all-but-the-top" whitening (centre + strip the top principal directions)
as a stronger version of centring.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C
import sweep as S

REPAINT = S.REPAINT
CHAIR = S.CHAIR
CHAIR_WANT = S.CHAIR_WANT


def power_iteration(vecs, k, iters=20):
    """Top-k principal directions of a centred set (no numpy)."""
    d = len(vecs[0])
    comps = []
    work = [list(v) for v in vecs]
    for _ in range(k):
        u = [1.0 / (d ** 0.5)] * d
        for _ in range(iters):
            acc = [0.0] * d
            for v in work:
                dot = 0.0
                for i in range(d):
                    dot += v[i] * u[i]
                for i in range(d):
                    acc[i] += dot * v[i]
            n = sum(x * x for x in acc) ** 0.5 or 1.0
            u = [x / n for x in acc]
        comps.append(u)
        for v in work:                      # deflate
            dot = sum(v[i] * u[i] for i in range(d))
            for i in range(d):
                v[i] -= dot * u[i]
    return comps


def strip(vecs, comps):
    out = {}
    for k, v in vecs.items():
        w = list(v)
        for u in comps:
            dot = sum(w[i] * u[i] for i in range(len(w)))
            for i in range(len(w)):
                w[i] -= dot * u[i]
        out[k] = C.norm(w)
    return out


def main():
    base = C.load_baseline()
    texts = list(base["rows"].keys())
    baserows = base["rows"]
    with open(os.path.join(C.CACHE, "rules.json"), encoding="utf-8") as fh:
        rules = json.load(fh)

    enc = S.build_encodings(texts, rules)
    # whitened variants of the two strongest bases
    for src in ("plain", "bothpref"):
        q, r = enc[src]
        mu = S.mean(list(q.values()))
        qc = S.centre(q, mu)
        rc = {rg: S.centre(r[rg], mu) for rg in rules}
        comps = power_iteration(list(qc.values()), 3)
        for k in (1, 2, 3):
            enc["%s_w%d" % (src, k)] = (strip(qc, comps[:k]),
                                        {rg: strip(rc[rg], comps[:k]) for rg in rules})
        print("whitened %s: built k=1,2,3" % src)
        sys.stdout.flush()

    pre = {name: S.precompute(texts, rules, q, r) for name, (q, r) in enc.items()}

    # ---------- A. threshold-free rank quality ----------
    print("\n=== A. RANK QUALITY (threshold-free) ===")
    print("   of the inputs the INCUMBENT committed on, does the candidate rank the")
    print("   same rule top-1?  (this is model skill, not calibration)")
    for rg in ("fn", "ias16"):
        committed = [t for t in texts if baserows[t].get(rg)]
        print("\n  [%s]  incumbent committed on %d inputs" % (rg, len(committed)))
        for name in pre:
            hit = sum(1 for t in committed
                      if pre[name][rg][t][1] == baserows[t][rg]["id"])
            print("     %-14s top-1 match %3d/%3d = %5.1f%%"
                  % (name, hit, len(committed), 100.0 * hit / len(committed)))

    # ---------- B. Pareto: recall vs overconfidence, hard constraints enforced ----------
    print("\n=== B. ias16 PARETO (hard constraints enforced) ===")
    print("   recall = incumbent commitments reproduced (same_rule) out of %d"
          % sum(1 for t in texts if baserows[t].get("ias16")))
    pareto_all = {}
    for name in pre:
        rows = pre[name]["ias16"]
        pts = []
        for th in S.frange(0.0, 0.70, 0.005):
            for mg in S.frange(0.0, 0.30, 0.005):
                if S.call(rows[REPAINT], th, mg) is not None:
                    continue
                c = S.call(rows[CHAIR], th, mg)
                if not c or c[0] != CHAIR_WANT:
                    continue
                e = S.evaluate(texts, rows, baserows, "ias16", th, mg)
                pts.append(e)
        pareto_all[name] = pts
        if not pts:
            print("\n  [%s] no feasible point" % name)
            continue
        # Pareto front: maximise same_rule, minimise overconfident
        front = []
        for e in sorted(pts, key=lambda e: (e["overconfident"], -e["verdicts"].get("same_rule", 0))):
            sr = e["verdicts"].get("same_rule", 0)
            if not front or sr > front[-1]["verdicts"].get("same_rule", 0):
                front.append(e)
        print("\n  [%s] %d feasible points; front (overconf -> best recall):" % (name, len(pts)))
        for e in front[:10]:
            print("     th=%.3f mg=%.3f  overconf %3d  recall %2d  diff %d  agree %.1f%%"
                  % (e["th"], e["mg"], e["overconfident"], e["verdicts"].get("same_rule", 0),
                     e["verdicts"].get("different_rule", 0), e["agreement"]))

    # ---------- C. fn rung, same treatment (no hard constraints defined) ----------
    print("\n=== C. fn PARETO (no hard constraints; recall out of %d) ==="
          % sum(1 for t in texts if baserows[t].get("fn")))
    for name in pre:
        rows = pre[name]["fn"]
        pts = [S.evaluate(texts, rows, baserows, "fn", th, mg)
               for th in S.frange(0.0, 0.70, 0.005) for mg in S.frange(0.0, 0.30, 0.005)]
        front = []
        for e in sorted(pts, key=lambda e: (e["overconfident"], -e["verdicts"].get("same_rule", 0))):
            sr = e["verdicts"].get("same_rule", 0)
            if not front or sr > front[-1]["verdicts"].get("same_rule", 0):
                front.append(e)
        print("\n  [%s] front:" % name)
        for e in front[:8]:
            print("     th=%.3f mg=%.3f  overconf %3d  recall %2d  diff %d  agree %.1f%%"
                  % (e["th"], e["mg"], e["overconfident"], e["verdicts"].get("same_rule", 0),
                     e["verdicts"].get("different_rule", 0), e["agreement"]))

    json.dump({n: pareto_all[n] for n in pareto_all},
              open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "pareto_ias16.json"), "w", encoding="utf-8"))

    # ---------- D. hard-case slack for the leading encodings ----------
    print("\n=== D. HARD-CASE GEOMETRY (ias16) ===")
    for name in pre:
        rp = pre[name]["ias16"][REPAINT]
        ch = pre[name]["ias16"][CHAIR]
        lo, hi = rp[0] - rp[2], ch[0] - ch[2]
        print("  %-14s margin window (%.3f, %.3f]  width %.3f   threshold ceiling %.3f"
              % (name, lo, hi, hi - lo, ch[0]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
