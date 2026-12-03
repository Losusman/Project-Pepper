"""The acceptance bar the sweep never checked, plus robustness and abstention rate.

The grid maximised AGGREGATE agreement. That is necessary and not sufficient: the
rung's whole reason to exist is two behaviours, and a parameter set can score 96% while
failing both.

    annual repainting of the office walls      must ABSTAIN on ias16 (servicing is not
                                               a capital asset -- the wide-margin guard)
    ergonomic sitting solution for the studio  must reach IAS16.07 (a paraphrase with no
                                               trigger word -- the rung's purpose)

Uses the cached vectors and Pepper's own match semantics (common.decide, which mirrors
SemanticMatcher.search/match including the 3dp rounding). Read-only over Pepper.

Sections
  0  replication of the incumbent's inherited thresholds
  1  hard-case geometry per encoding (is the ranking even right?)
  2  PASS/FAIL at the recommended and runner-up parameters
  3  robustness: how wide is the passing region around the recommendation
  4  abstention rate vs the incumbent (94% abstain is the shape to match)
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import common as C            # noqa: E402
import sweep as S             # noqa: E402

REPAINT = "annual repainting of the office walls"
CHAIR = "ergonomic sitting solution for the studio"
CHAIR_WANT = "IAS16.07"

# status quo, the grid's answer, and the best points INSIDE the hard-case feasible box.
# fn has no hard cases, so its parameters are each encoding's min-overconfident grid point.
CAND = [
    ("inherited",    "plain",      {"fn": (0.300, 0.030), "ias16": (0.180, 0.060)}),
    ("grid-best",    "plain",      {"fn": (0.585, 0.050), "ias16": (0.545, 0.050)}),
    ("box-plain",    "plain",      {"fn": (0.585, 0.050), "ias16": (0.475, 0.025)}),
    ("box-bothpref", "bothpref",   {"fn": (0.620, 0.000), "ias16": (0.475, 0.045)}),
    ("box-bpc",      "bothpref_c", {"fn": (0.405, 0.000), "ias16": (0.180, 0.065)}),
    ("robust-bpc",   "bothpref_c", {"fn": (0.405, 0.000), "ias16": (0.150, 0.045)}),
]
# section 3's per-candidate neighbourhood sweep is verbose; only run it for these
ROBUST = ("box-bpc", "robust-bpc", "box-plain")
# the encodings we need to build (plain/bothpref feed their _c variants)
NEED = ("plain", "qpref", "bothpref")
CENTRE = ("plain", "qpref", "bothpref")


def build(texts, rules, names=NEED):
    """Same construction as sweep.build_encodings, restricted to what we need."""
    q_plain = C.load_vec("q_plain.json")
    q_pref = C.load_vec("q_prefixed.json")
    r_plain = {rg: C.load_vec("r_%s_plain.json" % rg) for rg in rules}
    enc = {}
    if "plain" in names:
        enc["plain"] = ({t: q_plain[t] for t in texts}, r_plain)
    if "qpref" in names:
        enc["qpref"] = ({t: q_pref[C.MXBAI_PREFIX + t] for t in texts}, r_plain)
    if "bothpref" in names:
        rpref = {}
        for rg in rules:
            v = C.load_vec("r_%s_prefixed.json" % rg)
            rpref[rg] = {r["doc"]: v[C.MXBAI_PREFIX + r["doc"]] for r in rules[rg]}
        enc["bothpref"] = ({t: q_pref[C.MXBAI_PREFIX + t] for t in texts}, rpref)
    for name in CENTRE:
        if name not in enc:
            continue
        q, r = enc[name]
        mu = S.mean(list(q.values()))
        enc[name + "_c"] = (S.centre(q, mu), {rg: S.centre(r[rg], mu) for rg in rules})
    return enc


def commits(e):
    """The CANDIDATE's own commitment count. `evaluate`'s `committed` is CO-commitment
    (both sides committed) -- it omits the overconfident calls, which are commitments too."""
    v = e["verdicts"]
    return v.get("same_rule", 0) + v.get("different_rule", 0) + v.get("shadow_overconfident", 0)


def probe(rows, th, mg):
    """(repaint_call, chair_call, pass?) at these parameters."""
    rp = S.call(rows[REPAINT], th, mg)
    ch = S.call(rows[CHAIR], th, mg)
    ok = rp is None and ch is not None and ch[0] == CHAIR_WANT
    return rp, ch, ok


def fmt(call):
    return "abstain" if call is None else "%s @ %.3f" % (call[0], call[1])


def main():
    base = C.load_baseline()
    texts = list(base["rows"].keys())
    baserows = base["rows"]
    with open(os.path.join(C.CACHE, "rules.json"), encoding="utf-8") as fh:
        rules = json.load(fh)          # {"fn": [ {id, function, doc}, ... ], "ias16": [...] }

    print("rules: fn=%d  ias16=%d   inputs=%d" % (len(rules["fn"]), len(rules["ias16"]), len(texts)))
    inc_n = {rg: sum(1 for t in texts if baserows[t].get(rg)) for rg in ("fn", "ias16")}
    print("incumbent (%s) commitments: fn %d/%d (%.1f%% abstain)  ias16 %d/%d (%.1f%% abstain)"
          % (base["embedder"], inc_n["fn"], len(texts), 100.0 * (1 - inc_n["fn"] / len(texts)),
             inc_n["ias16"], len(texts), 100.0 * (1 - inc_n["ias16"] / len(texts))))

    enc = build(texts, rules)
    pre = {name: S.precompute(texts, rules, q, r) for name, (q, r) in enc.items()}

    # ---------- 0. replication of the incumbent's inherited thresholds ----------
    print("\n=== 0. INHERITED THRESHOLDS on mxbai (the problem being fixed) ===")
    for rg in ("fn", "ias16"):
        th, mg = base["thresholds"][rg]
        e = S.evaluate(texts, pre["plain"][rg], baserows, rg, th, mg)
        print("  %-6s th=%.2f mg=%.2f -> agree %.1f%%  rule-agree %s  overconf %d  committed %d"
              % (rg, th, mg, e["agreement"], e["rule_agreement"], e["overconfident"], e["committed"]))

    # ---------- 0b. THE CEILING: threshold-free rank quality ----------
    # No (threshold, margin) can beat this. If the incumbent's rule is not mxbai's top-1,
    # no calibration recovers that pick -- it is a model-skill limit, not a knob.
    print("\n=== 0b. RANK-QUALITY CEILING (threshold-free) ===")
    print("  of the inputs the INCUMBENT committed on, does mxbai rank the same rule top-1?")
    for rg in ("fn", "ias16"):
        comm = [t for t in texts if baserows[t].get(rg)]
        for name in pre:
            hit = sum(1 for t in comm if pre[name][rg][t][1] == baserows[t][rg]["id"])
            print("    %-6s %-12s top-1 == incumbent on %3d/%3d = %5.1f%%"
                  % (rg, name, hit, len(comm), 100.0 * hit / len(comm)))

    # ---------- 1. hard-case geometry ----------
    print("\n=== 1. HARD-CASE GEOMETRY (ias16 rung, top-4) ===")
    print("  incumbent: repaint ias16=%s ; chair ias16=%s"
          % (baserows[REPAINT]["ias16"], baserows[CHAIR]["ias16"]))
    for name in pre:
        r = pre[name]["ias16"]
        rp, ch = r[REPAINT], r[CHAIR]
        print("  [%s]" % name)
        print("     repaint  top1=%-10s s1=%.3f other=%.3f gap=%.3f  %s"
              % (rp[1], rp[0], rp[2], rp[0] - rp[2], rp[3]))
        print("     chair    top1=%-10s s1=%.3f other=%.3f gap=%.3f  %s"
              % (ch[1], ch[0], ch[2], ch[0] - ch[2], ch[3]))
        feasible = ch[1] == CHAIR_WANT
        # the only way to separate them is a threshold in (repaint_s1, chair_s1] or a
        # margin in (repaint_gap, chair_gap]
        print("     chair top-1 == %s -> %s | threshold window (%.3f, %.3f]  margin window (%.3f, %.3f]"
              % (CHAIR_WANT, "FEASIBLE" if feasible else "IMPOSSIBLE",
                 rp[0], ch[0], rp[0] - rp[2], ch[0] - ch[2]))

    # ---------- 2. PASS/FAIL at the candidates ----------
    print("\n=== 2. ACCEPTANCE at the candidate parameters ===")
    verdicts = {}
    for label, name, params in CAND:
        rows16 = pre[name]["ias16"]
        th, mg = params["ias16"]
        rp, ch, ok = probe(rows16, th, mg)
        verdicts[label] = ok
        print("\n  [%s] encoding=%s  ias16 th=%.3f mg=%.3f" % (label, name, th, mg))
        print("     %-44s want abstain  got %-18s %s"
              % (REPAINT, fmt(rp), "PASS" if rp is None else "FAIL"))
        print("     %-44s want %s     got %-18s %s"
              % (CHAIR, CHAIR_WANT, fmt(ch),
                 "PASS" if (ch and ch[0] == CHAIR_WANT) else "FAIL"))
        print("     ACCEPTANCE: %s" % ("BOTH HOLD" if ok else "FAILED - not deployable"))
        for rg in ("fn", "ias16"):
            t2, m2 = params[rg]
            e = S.evaluate(texts, pre[name][rg], baserows, rg, t2, m2)
            print("     %-6s th=%.3f mg=%.3f -> agree %5.1f%%  rule-agree %s  overconf %d"
                  % (rg, t2, m2, e["agreement"], e["rule_agreement"], e["overconfident"]))
            print("            candidate commits %d (incumbent %d)  recall %d/%d  wrong-rule %d"
                  "  verdicts %s"
                  % (commits(e), inc_n[rg], e["verdicts"].get("same_rule", 0), inc_n[rg],
                     e["verdicts"].get("different_rule", 0), e["verdicts"]))

    # ---------- 3. robustness neighbourhood ----------
    print("\n=== 3. ROBUSTNESS: the passing region around each recommendation ===")
    for label, name, params in CAND:
        if label not in ROBUST:
            continue
        print("\n  [%s / %s]" % (label, name))
        for rg in ("fn", "ias16"):
            rows = pre[name][rg]
            th0, mg0 = params[rg]
            # 3a. threshold sweep at fixed margin
            print("    %s: threshold sweep at mg=%.3f      (hard: H=both cases hold)" % (rg, mg0))
            print("       th      agree  overconf  commits  recall  hard")
            for th in S.frange(round(th0 - 0.06, 3), round(th0 + 0.06, 3), 0.005):
                e = S.evaluate(texts, rows, baserows, rg, th, mg0)
                hard = "-" if rg != "ias16" else ("H" if probe(rows, th, mg0)[2] else "x")
                mark = " <<<" if abs(th - th0) < 1e-9 else ""
                print("       %6.3f  %5.1f%%   %4d     %4d    %3d/%-3d  %-4s%s"
                      % (th, e["agreement"], e["overconfident"], commits(e),
                         e["verdicts"].get("same_rule", 0), inc_n[rg], hard, mark))
            # 3b. margin sweep at fixed threshold
            print("    %s: margin sweep at th=%.3f" % (rg, th0))
            print("       mg      agree  overconf  commits  recall  hard")
            for mg in S.frange(0.0, 0.20, 0.01):
                e = S.evaluate(texts, rows, baserows, rg, th0, mg)
                hard = "-" if rg != "ias16" else ("H" if probe(rows, th0, mg)[2] else "x")
                mark = " <<<" if abs(mg - mg0) < 1e-9 else ""
                print("       %6.3f  %5.1f%%   %4d     %4d    %3d/%-3d  %-4s%s"
                      % (mg, e["agreement"], e["overconfident"], commits(e),
                         e["verdicts"].get("same_rule", 0), inc_n[rg], hard, mark))

    # ---------- 3c. the full feasible box: where do BOTH hard cases hold? ----------
    print("\n=== 3c. FULL FEASIBLE BOX for ias16, ALL encodings (both hard cases hold) ===")
    print("  the sweep optimised AGGREGATE agreement and landed outside this box entirely.")
    winners = []
    for name in pre:
        rows = pre[name]["ias16"]
        pts = []
        for th in S.frange(-0.30, 0.80, 0.005):
            for mg in S.frange(0.0, 0.30, 0.005):
                if probe(rows, th, mg)[2]:
                    pts.append((th, mg))
        if not pts:
            print("\n  [%-12s] NO (th,mg) satisfies both hard cases" % name)
            continue
        ths = sorted({p[0] for p in pts})
        mgs = sorted({p[1] for p in pts})
        print("\n  [%-12s] %d feasible points; th in [%.3f, %.3f], mg in [%.3f, %.3f]"
              % (name, len(pts), ths[0], ths[-1], mgs[0], mgs[-1]))
        scored = [S.evaluate(texts, rows, baserows, "ias16", th, mg) for th, mg in pts]
        for tag, key in (("min-overconf", lambda e: (e["overconfident"], -e["agreement"])),
                         ("max-recall  ", lambda e: (-e["verdicts"].get("same_rule", 0),
                                                     e["overconfident"]))):
            b = min(scored, key=key)
            print("     %s: th=%6.3f mg=%.3f agree %5.1f%% overconf %3d commits %3d recall %2d/%d"
                  % (tag, b["th"], b["mg"], b["agreement"], b["overconfident"],
                     commits(b), b["verdicts"].get("same_rule", 0), inc_n["ias16"]))
            if tag.startswith("min"):
                winners.append((b["overconfident"], -b["agreement"], name, b))

    # ---------- 3d. the global best deployable point, and how fragile it is ----------
    winners.sort()
    print("\n=== 3d. GLOBAL BEST DEPLOYABLE ias16 POINT (hard cases hold, fewest overconfident) ===")
    for ov, negag, name, b in winners:
        print("  %-12s th=%6.3f mg=%.3f  overconf %3d  agree %5.1f%%  recall %2d/%d  commits %3d"
              % (name, b["th"], b["mg"], ov, -negag, b["verdicts"].get("same_rule", 0),
                 inc_n["ias16"], commits(b)))
    if winners:
        _, _, wname, w = winners[0]
        rows = pre[wname]["ias16"]
        th0, mg0 = w["th"], w["mg"]
        print("\n  fragility of %s th=%.3f mg=%.3f:" % (wname, th0, mg0))
        rp, ch = rows[REPAINT], rows[CHAIR]
        print("     chair  s1=%.3f gap=%.3f -> slack above threshold %+.3f, above margin %+.3f"
              % (ch[0], ch[0] - ch[2], ch[0] - th0, (ch[0] - ch[2]) - mg0))
        print("     repaint s1=%.3f gap=%.3f -> must fail: threshold slack %+.3f, margin slack %+.3f"
              % (rp[0], rp[0] - rp[2], rp[0] - th0, (rp[0] - rp[2]) - mg0))
        print("     separation is by MARGIN: repaint gap %.3f < mg %.3f <= chair gap %.3f"
              % (rp[0] - rp[2], mg0, ch[0] - ch[2]))
        print("     usable margin band is %.3f wide (%.3f, %.3f]"
              % ((ch[0] - ch[2]) - (rp[0] - rp[2]), rp[0] - rp[2], ch[0] - ch[2]))
        for mg in S.frange(max(0.0, mg0 - 0.05), mg0 + 0.05, 0.005):
            e = S.evaluate(texts, rows, baserows, "ias16", th0, mg)
            print("       mg=%.3f  hard=%s  agree %5.1f%%  overconf %3d  recall %2d  commits %3d"
                  % (mg, "H" if probe(rows, th0, mg)[2] else "x", e["agreement"],
                     e["overconfident"], e["verdicts"].get("same_rule", 0), commits(e)))

    # ---------- 4. abstention rate ----------
    print("\n=== 4. ABSTENTION RATE vs INCUMBENT ===")
    print("  incumbent abstains: fn %.1f%%  ias16 %.1f%%"
          % (100.0 * (1 - inc_n["fn"] / len(texts)), 100.0 * (1 - inc_n["ias16"] / len(texts))))
    for label, name, params in CAND:
        for rg in ("fn", "ias16"):
            th, mg = params[rg]
            e = S.evaluate(texts, pre[name][rg], baserows, rg, th, mg)
            n_c = commits(e)
            print("  [%-11s] %-6s abstains %.1f%%  commits %3d (incumbent %2d, %.2fx)"
                  "  recall %2d/%2d  wrong-rule %d  overconf %d"
                  % (label, rg, 100.0 * (1 - n_c / len(texts)), n_c, inc_n[rg],
                     n_c / max(inc_n[rg], 1), e["verdicts"].get("same_rule", 0), inc_n[rg],
                     e["verdicts"].get("different_rule", 0), e["overconfident"]))

    print("\nACCEPTANCE SUMMARY: %s" % ", ".join(
        "%s=%s" % (k, "PASS" if v else "FAIL") for k, v in verdicts.items()))
    return 0 if any(verdicts.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
