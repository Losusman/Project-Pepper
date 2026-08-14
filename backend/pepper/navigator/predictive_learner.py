"""Predictive Learning — Pepper's self-built extraction dataset and local Navigator.

Every time the external Navigator (DeepSeek) turns a messy bank string into facts
("AMZN MKTP UK*2X4 LON" -> {canonical_name: Amazon, business_type: e-commerce, ...}),
this module CAPTURES the (input -> output) pair, LEARNS the vendor's pattern, and builds
its own hub core. Over time it can PREDICT the facts for a new, unseen variant of a known
vendor itself, and it CROSS-CHECKS every prediction against the API in shadow mode. When a
vendor's hit-rate is proven, the API can be skipped for it (cutover) — but that switch is
OFF by default; Day 0 is pure logging + learning + shadow cross-checking.

GUARDRAIL (anti-slop): the learner learns EXTRACTION — the facts the Navigator reads —
NEVER the accounting decision, which stays with the deterministic Mind. It replaces
Pepper's eyes, never its brain. A learned pattern can misread a string; it can never invent
an accounting treatment.

Durable asset (grows into the largest, most valuable files in the repo):
    navigation_log.jsonl   append-only corpus — the perishable training data
    vendor_model.json      the learned per-vendor hub core (fully rebuildable from the log)
"""
import json
import os
import re
from datetime import datetime, timezone

_NOISE = {"purchase", "card", "payment", "pos", "visa", "mastercard", "debit", "credit",
          "ltd", "limited", "inc", "llc", "plc", "the", "com", "co", "uk", "us", "usa",
          "gbp", "usd", "eur", "ref", "payee", "dd", "standing", "order", "bill", "online",
          "contactless", "transaction", "trx", "txn", "pmt", "ach", "sepa", "faster", "bacs"}
_CODE = re.compile(r"^\d+$|^[a-z]{1,3}\d{2,}[a-z0-9]*$|^x+\d*$")


def _tokens(raw):
    return [p for p in re.split(r"[^a-z0-9]+", (raw or "").lower())
            if p and p not in _NOISE and not _CODE.match(p)]


def _signature(raw):
    return " ".join(_tokens(raw))


def _vendor_key(output, raw):
    name = (output.get("canonical_name") if isinstance(output, dict) else "") or ""
    toks = _tokens(name) or _tokens(raw)
    return "_".join(toks[:3]) if toks else "unknown"


def _now():
    return datetime.now(timezone.utc).isoformat()


def _fresh(vk):
    return {"vendor_key": vk, "canonical": "", "signatures": {}, "tokens": {},
            "facts": {}, "samples": 0, "shadow_seen": 0, "shadow_agreed": 0}


# A vendor FACT answers "who is this?". An IAS 1 function answers "what was this
# spend for?", which the vendor cannot know — so default_function was removed
# from the learned fact set rather than merely stopped being read.
_FACT_FIELDS = ("business_type", "is_platform")


class NavigationLog:
    """Append-only corpus of every extraction event — the perishable training data."""

    def __init__(self, path):
        self.path = path

    def append(self, rec):
        rec = dict(rec)
        rec.setdefault("ts", _now())
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec) + "\n")

    def replay(self):
        if os.path.exists(self.path):
            with open(self.path, encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:                       # learned corpus: skip torn lines (cloud-sync
                        yield json.loads(line)  # collisions); the BOOKS stay strict
                    except Exception:
                        continue

    def count(self):
        return sum(1 for _ in self.replay())


class PredictiveLearner:
    """Learns vendor-wise extraction patterns from the Navigator and predicts them itself."""

    def __init__(self, log_path, model_path, *, min_samples=8, gate=0.95,
                 match_floor=0.45, confident=0.80, cutover=False):
        self.log = NavigationLog(log_path)
        self.model_path = model_path
        self.min_samples, self.gate = min_samples, gate          # cutover gate: >= min_samples shadowed at >= gate
        self.match_floor, self.confident = match_floor, confident
        self.cutover = cutover                                    # OFF = always call API (Day 0); ON = skip API on trusted
        self.model = {}
        if os.path.exists(model_path):
            with open(model_path, encoding="utf-8") as fh:
                self.model = json.load(fh)

    # ---------- learning ----------
    def observe(self, raw, vendor_key, output, source="api", log=True):
        """Record one (raw -> facts) example into the corpus and the vendor model."""
        if log:
            self.log.append({"raw": raw, "vendor_key": vendor_key, "output": output, "source": source})
        rec = self.model.setdefault(vendor_key, _fresh(vendor_key))
        sig = _signature(raw)
        if sig:
            rec["signatures"][sig] = rec["signatures"].get(sig, 0) + 1
        for t in _tokens(raw):
            rec["tokens"][t] = rec["tokens"].get(t, 0) + 1
        if isinstance(output, dict):
            rec["canonical"] = output.get("canonical_name") or rec["canonical"]
            for f in _FACT_FIELDS:
                if output.get(f) is not None:
                    rec["facts"].setdefault(f, {})
                    k = str(output[f])
                    rec["facts"][f][k] = rec["facts"][f].get(k, 0) + 1
            if isinstance(output.get("sells"), list):
                rec["facts"].setdefault("sells", {})
                k = json.dumps(output["sells"])
                rec["facts"]["sells"][k] = rec["facts"]["sells"].get(k, 0) + 1
        rec["samples"] += 1
        self._save()

    def rebuild_from_log(self):
        """Reconstruct the model from the corpus (the log is the durable source of truth)."""
        self.model = {}
        for r in self.log.replay():
            if r.get("source") != "learner":                     # never train on our own predictions
                self.observe(r["raw"], r["vendor_key"], r.get("output", {}),
                             source=r.get("source", "api"), log=False)
        self._save()
        return len(self.model)

    def _save(self):
        os.makedirs(os.path.dirname(self.model_path), exist_ok=True)
        with open(self.model_path, "w", encoding="utf-8") as fh:
            json.dump(self.model, fh, indent=1)

    # ---------- prediction ----------
    def _match(self, raw):
        """Best vendor for a raw string by token fingerprint -> (vendor_key, score)."""
        sig, toks = _signature(raw), set(_tokens(raw))
        if not toks:
            return None, 0.0
        best, best_score = None, 0.0
        for vk, rec in self.model.items():
            if sig and sig in rec["signatures"]:                 # exact string seen before
                return vk, 1.0
            fp = rec["tokens"]
            shared = toks & set(fp)
            if not fp or not shared:
                continue
            score = sum(fp[t] for t in shared) / sum(fp.values())
            if max(fp, key=fp.get) in toks:                      # dominant brand token present -> boost
                score = max(score, 0.6 + 0.4 * min(score, 1.0))
            if score > best_score:
                best, best_score = vk, score
        return (best, round(best_score, 3)) if best_score >= self.match_floor else (None, 0.0)

    def _consensus(self, rec):
        out = {"canonical_name": rec["canonical"]}
        for f, counter in rec["facts"].items():
            val = max(counter, key=counter.get)
            out[f] = json.loads(val) if f == "sells" else (val == "True") if val in ("True", "False") else val
        return out

    def _consistency(self, rec):
        shares = [max(c.values()) / sum(c.values()) for c in rec["facts"].values() if sum(c.values())]
        return sum(shares) / len(shares) if shares else 0.5

    def predict(self, raw):
        """Return {vendor_key, output, confidence, samples} or None if not recognised."""
        vk, score = self._match(raw)
        if not vk:
            return None
        rec = self.model[vk]
        saturation = min(1.0, rec["samples"] / self.min_samples)
        conf = round(score * self._consistency(rec) * saturation, 3)
        return {"vendor_key": vk, "output": self._consensus(rec), "confidence": conf, "samples": rec["samples"]}

    # ---------- shadow cross-check + cutover gate ----------
    def record_shadow(self, vendor_key, agreed):
        rec = self.model.get(vendor_key)
        if rec:
            rec["shadow_seen"] += 1
            rec["shadow_agreed"] += 1 if agreed else 0
            self._save()

    def hit_rate(self, vendor_key):
        rec = self.model.get(vendor_key)
        return rec["shadow_agreed"] / rec["shadow_seen"] if rec and rec["shadow_seen"] else 0.0

    def trusted(self, vendor_key):
        rec = self.model.get(vendor_key)
        return bool(rec and rec["shadow_seen"] >= self.min_samples and self.hit_rate(vendor_key) >= self.gate)

    @staticmethod
    def _agree(a, b):
        def t(d, k):
            return _tokens(str((d or {}).get(k, "")).lower())
        if (t(a, "canonical_name")[:1] or [""]) != (t(b, "canonical_name")[:1] or [""]):
            return False
        ba, bb = set(t(a, "business_type")), set(t(b, "business_type"))
        return (not ba or not bb) or bool(ba & bb)

    # ---------- the Day-0 flow (the integration contract) ----------
    def resolve(self, raw, api_fn):
        """Predict locally; serve from the learner ONLY if cutover is on AND the vendor is
        trusted AND confident. Otherwise call the API, learn from it, and (if a prediction
        existed) cross-check it in shadow. Returns (output, source, confidence)."""
        pred = self.predict(raw)
        if self.cutover and pred and pred["confidence"] >= self.confident and self.trusted(pred["vendor_key"]):
            self.observe(raw, pred["vendor_key"], pred["output"], source="learner")
            return pred["output"], "learner", pred["confidence"]
        out = api_fn(raw)
        vk = _vendor_key(out, raw)
        if pred:
            self.record_shadow(pred["vendor_key"], self._agree(pred["output"], out))
        self.observe(raw, vk, out, source="api_shadow" if pred else "api")
        return out, "api", (pred["confidence"] if pred else 0.0)

    # ---------- reporting ----------
    def report(self):
        rows = [{"vendor": vk, "samples": r["samples"], "shadow": r["shadow_seen"],
                 "hit_rate": round(self.hit_rate(vk), 3), "trusted": self.trusted(vk)}
                for vk, r in sorted(self.model.items(), key=lambda kv: -kv[1]["samples"])]
        return {"vendors": len(self.model), "observations": sum(r["samples"] for r in self.model.values()),
                "trusted": [vk for vk in self.model if self.trusted(vk)], "rows": rows}
