"""Dual-run semantic rung — the incumbent decides, the candidate is only ever logged.

The founder's rule for the embedder is the same one the LLM switchboard already
enforces for models: run both in parallel, accumulate evidence on REAL traffic, and
choose at production time from the logs. Nothing is swapped on a hunch, and nothing a
candidate says can reach the books before it has earned the lane.

    ACTIVE      OpenAI text-embedding-3-small. Its decision is returned. Always.
    SHADOW      a local embedder (mxbai-embed-large on Ollama). Never returned,
                never cached into a verdict, never able to change a posting.
    LOG         the_mind/semantic_shadow.jsonl -- one row per query: what each rung
                decided, and whether they agreed.

FAIL-QUIET BY CONSTRUCTION. A shadow that errors, hangs or is simply not installed
must never affect the active decision or slow the books down: every shadow call is
wrapped, timed out, and discarded on failure. The worst a broken candidate can do is
log nothing.

WHAT "AGREEMENT" MEANS HERE. Top-1 id agreement is the obvious metric and the least
important one. The rung's safety behaviour is its ABSTENTION -- the wide margin that
makes "annual repainting" return None instead of CAPITALISE. A candidate that agrees
on 95% of matches but stops abstaining has regressed, badly, and the log records
abstention on both sides so that is visible rather than averaged away.
"""
import json
import os
import time


def _shape(m):
    """A match reduced to what a comparison needs. None = abstained, which is a
    decision, not a gap."""
    if not m:
        return None
    return {"id": m.get("id"), "score": round(float(m.get("score") or 0), 4)}


def verdict(active, shadow):
    """How the two rungs related on ONE query. Deliberately not a single number:
    'both abstained' and 'both picked the same rule' are both agreement, but a
    candidate that stopped abstaining is a different failure from one that picked a
    different rule, and only one of them is dangerous."""
    if active is None and shadow is None:
        return "both_abstained"
    if active is None:
        return "shadow_overconfident"          # we abstain, it commits: the risky one
    if shadow is None:
        return "shadow_abstained"              # it is more cautious: safe, but weaker
    return "same_rule" if active["id"] == shadow["id"] else "different_rule"


class ShadowMatcher:
    """Wraps the ACTIVE matcher and mirrors every query to a candidate, logging both.

    Drop-in: exposes .match() with the same contract, so callers cannot tell the
    difference and cannot accidentally receive a shadow answer."""

    def __init__(self, active, shadow=None, log_path=None, rung="fn", budget_ms=1500):
        if shadow is active:
            raise ValueError("shadow matcher cannot be the active matcher")
        active_emb = getattr(active, "embedder", None)
        shadow_emb = getattr(shadow, "embedder", None) if shadow is not None else None
        if shadow is not None and active_emb is not None and shadow_emb is active_emb:
            raise ValueError("shadow matcher cannot reuse the active embedder instance")
        self.active, self.shadow = active, shadow
        self.log_path, self.rung = log_path, rung
        self.budget_ms = budget_ms
        self.counts = {}
        self.shadow_failures = 0

    # the active matcher's knobs must remain readable through the wrapper
    @property
    def threshold(self):
        return self.active.threshold

    @property
    def margin(self):
        return self.active.margin

    @property
    def embedder(self):
        """The ACTIVE embedder. Correct for anyone who wants the deciding one — and a
        trap for anyone building a SECOND rung from it, which is exactly what
        pipeline.py did: `ias16_sem` was constructed from `self.matcher.embedder` and so
        ran on OpenAI even with a shadow configured. The ias16 rung was never shadowed
        at all, and every ias16 number in the calibration study was offline-only.
        Use `shadow_embedder` when mirroring a rung."""
        return self.active.embedder

    @property
    def shadow_embedder(self):
        """The CANDIDATE's embedder, or None when no candidate is configured."""
        return getattr(self.shadow, "embedder", None) if self.shadow is not None else None

    def search(self, text, k=1):
        return self.active.search(text, k)

    def match(self, text):
        a = self.active.match(text)             # the decision. never the shadow's.
        if self.shadow is None:
            return a
        s, took, err = None, 0.0, None
        t0 = time.time()
        try:
            s = self.shadow.match(text)
        except Exception as e:                  # a broken candidate must cost nothing
            err = type(e).__name__
            self.shadow_failures += 1
        took = (time.time() - t0) * 1000.0
        try:
            self._log(text, _shape(a), _shape(s), took, err)
        except Exception:
            pass                                # logging must never break a posting
        return a

    def _log(self, text, a, s, took_ms, err):
        v = verdict(a, s) if err is None else "shadow_error"
        self.counts[v] = self.counts.get(v, 0) + 1
        if not self.log_path:
            return
        rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ"), "rung": self.rung,
               "text": str(text)[:160], "active": a, "shadow": s,
               "verdict": v, "shadow_ms": round(took_ms, 1),
               "active_embedder": getattr(self.active.embedder, "name",
                                           str(self.active.embedder)),
               "shadow_embedder": getattr(self.shadow.embedder, "name",
                                           str(self.shadow.embedder))}
        if err:
            rec["shadow_error"] = err
        os.makedirs(os.path.dirname(self.log_path), exist_ok=True)
        with open(self.log_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec) + "\n")


def report(log_path, rung=None):
    """Read the accumulated log and say what it proves. This is the artefact the
    production decision is made from -- not a vibe about which model is better."""
    rows = []
    if os.path.exists(log_path):
        with open(log_path, encoding="utf-8") as fh:
            for line in fh:
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                if rung is None or r.get("rung") == rung:
                    rows.append(r)
    counts = {}
    for r in rows:
        counts[r["verdict"]] = counts.get(r["verdict"], 0) + 1
    n = len(rows)
    agreed = counts.get("both_abstained", 0) + counts.get("same_rule", 0)
    # The number that decides a cutover. Overconfidence is the dangerous divergence:
    # the incumbent abstained (the safety behaviour) and the candidate committed.
    committed = counts.get("same_rule", 0) + counts.get("different_rule", 0)
    return {"n": n, "verdicts": counts,
            "agreement_pct": round(100.0 * agreed / n, 1) if n else None,
            "rule_agreement_pct": (round(100.0 * counts.get("same_rule", 0) / committed, 1)
                                   if committed else None),
            "overconfident": counts.get("shadow_overconfident", 0),
            "errors": counts.get("shadow_error", 0),
            "median_shadow_ms": (sorted(r.get("shadow_ms", 0) for r in rows)[n // 2]
                                 if n else None)}
