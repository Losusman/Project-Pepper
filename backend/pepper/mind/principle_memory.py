"""Principle-memory engine — Pepper's "memory orchestra" for IFRS standards.

Generic and reusable across standards (IAS 16 first; IAS 36/38/40 plug in the
same way by adding their own principle folder). Mirrors Claude Code's memdir:
each principle is a file whose frontmatter `description` is the cheap index, and
only the principles relevant to a task are pulled in full.

Two deliberate differences from memdir:
  1. Selection is HYBRID — a DETERMINISTIC trigger match runs offline and always
     (same input -> same principles, audit-stable); an optional LLM refine step
     disambiguates when online (llm_refine, stubbed until a model is wired).
  2. A selected principle does not merely inform — its `effect` DRIVES the
     decision. The highest-priority matched principle's effect is the verdict;
     every matched principle is returned as a citation for the audit trail.

Principle file — the_mind/principles/<standard>/<name>.md:

    ---
    id: IAS16.12
    name: subsequent-costs-repairs
    description: Repairs/maintenance of PPE are expensed, not capitalised.
    rule: {"triggers": ["repair","maintenance"], "effect": "EXPENSE", "priority": 80}
    ---
    <the IFRS principle, restated, with the paragraph cite>

scan/load -> select (deterministic substring trigger match, priority-ordered)
-> [llm_refine if online] -> decide (top effect drives; all matches cited).
"""
import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone


@dataclass
class Principle:
    id: str
    name: str
    description: str
    triggers: tuple
    effect: str
    priority: int
    text: str
    path: str


def _parse_frontmatter(content):
    """Return (fields, body). Simple `key: value` lines; the `rule:` value is a
    single JSON object. No YAML dependency, so it runs anywhere offline."""
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", content, re.S)
    if not m:
        return {}, content.strip()
    fields, body = {}, m.group(2).strip()
    for line in m.group(1).splitlines():
        if ":" not in line:
            continue
        key, _, val = line.partition(":")
        fields[key.strip()] = val.strip()
    return fields, body


def load_principles(standard_dir):
    """Load every principle file in a standard's folder (skips INDEX.md)."""
    principles = []
    for fn in sorted(os.listdir(standard_dir)):
        if not fn.endswith(".md") or fn.upper() == "INDEX.MD":
            continue
        with open(os.path.join(standard_dir, fn), encoding="utf-8") as fh:
            fields, body = _parse_frontmatter(fh.read())
        try:
            rule = json.loads(fields.get("rule", "{}"))
        except Exception:
            rule = {}
        principles.append(Principle(
            id=fields.get("id", fn),
            name=fields.get("name", fn[:-3]),
            description=fields.get("description", ""),
            triggers=tuple(t.lower() for t in rule.get("triggers", [])),
            effect=rule.get("effect", "NONE"),
            priority=int(rule.get("priority", 0)),
            text=body,
            path=os.path.join(standard_dir, fn),
        ))
    return principles


def manifest(principles):
    """The cheap index — one line per principle (description IS the index)."""
    return "\n".join(f"- [{p.id}] {p.name}: {p.description}" for p in principles)


def select(task_text, principles):
    """Deterministic offline recall: principles whose triggers appear in the task
    text as WHOLE WORDS (word boundary + optional plural), highest priority first.
    Boundaries kill the substring trap — 'desk' no longer fires inside 'desktop',
    'land' no longer fires inside a vendor name — while 'desks' still matches."""
    t = task_text.lower()

    def fires(p):
        return any(re.search(r"\b" + re.escape(tr) + r"s?\b", t) for tr in p.triggers)

    return sorted([p for p in principles if fires(p)], key=lambda p: -p.priority)


def llm_refine(task_text, candidates, *, online=False):
    """Hybrid online step (stub). When a model is wired it disambiguates among
    `candidates` using their descriptions — like memdir's Sonnet selector. The
    deterministic result is the floor; the LLM can only narrow/reorder, never
    invent a principle that did not match. Offline: identity."""
    if not online:
        return candidates
    raise NotImplementedError("principle-memory: wire DeepSeek/Anthropic refine when online")


def signature(task_text):
    """Normalise a description into a stable recall key, so the same KIND of item
    maps to one learned decision (drops codes, quantities, parentheticals)."""
    t = re.sub(r"\([^)]*\)", " ", task_text.lower())  # drop "(Office)" etc.
    t = re.sub(r"[^a-z\s]", " ", t)                    # letters only (drop digits/codes)
    return re.sub(r"\s+", " ", t).strip()


# Verdicts the cache is allowed to LEARN. An ASK is a question, not knowledge; an error is
# a failure, not knowledge. Recording either would poison the memory permanently (live test
# #2 proved it: 1,144 network-failure ASKs were durably recorded before this gate existed).
AUTHORITATIVE = ("CAPITALISE", "EXPENSE", "NOT_IN_SCOPE", "CAPITALISE_REPLACEMENT", "ATTACH")


def teachable(verdict):
    return (verdict.get("effect") in AUTHORITATIVE
            and "error" not in str(verdict.get("source", "")).lower())


class LearnedCache:
    """The self-improvement layer. Every decision made for a previously-unknown
    item (by the LLM, or a human) is DOCUMENTED here — recall key, effect,
    citations, and provenance (source + timestamp) — so the same recall is served
    deterministically next time, with NO LLM. This is the Memory-Bus idea applied
    to principle selection: AI dependency decays toward zero as the cache fills.
    Persisted as JSONL: survives across runs and is fully auditable.

    Defensive on both sides: corrupt lines (interrupted append / cloud-sync
    collision) are skipped, not fatal; non-authoritative records already in the
    file are never loaded, so a polluted cache cannot serve poison."""

    def __init__(self, path):
        self.path = path
        self.by_sig = {}
        self.corrupt = 0
        self.refused = 0
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                        rec["sig"]
                    except Exception:
                        self.corrupt += 1
                        continue
                    if teachable(rec):
                        self.by_sig[rec["sig"]] = rec
                    else:
                        self.refused += 1

    def get(self, sig):
        return self.by_sig.get(sig)

    def compact(self):
        """Rewrite the file keeping only what the loader accepted (drops corrupt and
        non-authoritative lines). Returns (kept, dropped)."""
        total = 0
        if os.path.exists(self.path):
            with open(self.path, encoding="utf-8") as fh:
                total = sum(1 for l in fh if l.strip())
        with open(self.path, "w", encoding="utf-8") as fh:
            for rec in self.by_sig.values():
                fh.write(json.dumps(rec) + "\n")
        return len(self.by_sig), total - len(self.by_sig)

    def record(self, sig, raw, verdict):
        rec = {
            "sig": sig, "raw": raw,
            "effect": verdict["effect"], "driver": verdict.get("driver"),
            "citations": verdict.get("citations", []),
            "source": verdict.get("source", "llm"),
            "provenance": verdict.get("provenance"),
            "ts": datetime.now(timezone.utc).isoformat(),
        }
        self.by_sig[sig] = rec
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec) + "\n")
        return rec


# Cheap structural gate: only consult the LLM refiner when the text carries a capital-asset
# signal at all. "LIDL GB NOTTINGHA £15" should never cost an API call to be ruled not-PPE.
_CAPEX_HINTS = re.compile(
    r"\b(laptop|macbook|computer|monitor|server|desk|chair|furniture|equipment|appliance|"
    r"iphone|ipad|phone|printer|shredder|machine|machinery|hardware|tool|drill|vehicle|"
    r"car|van|bike|bicycle|camera|television|tv|fixture|fitting|plant|premises|property|"
    r"building|install|renovation|refurb)\b", re.I)


def capex_hints(text):
    return bool(_CAPEX_HINTS.search(text or ""))


_INTANGIBLE_HINTS = re.compile(
    r"\b(licen[cs]e|patent|trademark|copyright|domain|franchise|website|app dev\w*|"
    r"intellectual property|ip right|software licen[cs]e|development (project|sprint|phase)|"
    r"research)\b", re.I)


# "licence" is the trap in that list. A TV licence, a driving licence, a vehicle or
# premises licence are periodic FEES for permission to do something — they buy no
# controlled resource and are never IAS 38 intangibles. The live corpus proved it: of
# 725 real bank descriptions exactly ONE matched the hints, and it was "TV LICENCE MBP".
# It escaped becoming an intangible-asset candidate only because £169 sits under the
# £250 capitalisation floor — raise the floor, or meet a larger licence fee, and the
# engine would have proposed capitalising a television licence.
_LICENCE_FEES = re.compile(
    r"\b(tv|television|driving|driver'?s|vehicle|road|car|dog|premises|liquor|alcohol|"
    r"music|prs|firearms|fishing|hunting|trade|business|street|market)\s+licen[cs]e\b",
    re.I)


# WHAT MAKES A LICENCE AN ASSET. IAS 38.13 needs CONTROL of a resource and 38.21 future
# benefits beyond the period; a licence that shows neither - "MONOTYPE FONT LICENCE",
# paid again and again in varying amounts - is a fee for the right to use something now.
# The word alone fired IAS 38.25 and capitalised font fees at three companies. These are
# the words that DO establish a lasting right.
_LASTING_RIGHT = re.compile(
    r"\b(perpetual|outright|lifetime|patent|trademark|trade mark|copyright|domain|"
    r"franchise|exclusive rights?|multi[- ]?year|\d+[- ]?(year|yr)s?|"
    r"installed on (our|its) own)\b", re.I)


def bare_licence(text):
    """True when the only intangible evidence is the word "licence" - a fee for use."""
    t = text or ""
    return bool(re.search(r"\blicen[cs]", t, re.I)) and not _LASTING_RIGHT.search(t)


def intangible_hints(text):
    """A capital-INTANGIBLE signal, not merely the word 'licence'."""
    t = text or ""
    if _LICENCE_FEES.search(t):
        return False                                   # a permission fee, not an asset
    return bool(_INTANGIBLE_HINTS.search(t))


def deepseek_refiner(client, context=None, standard="IAS 16"):
    """Build the online disambiguation rung: a refiner closure over an injected chat
    client (provider-agnostic — anything with chat_json(system, user, max_tokens)).
    `context` carries the ENRICHED VENDOR ("easyJet (airline; sells flights)") so the
    model judges the purchase with the mesh's knowledge — live test #3 proved that a
    context-free refiner will call a flight booking PPE. Returns a verdict {effect,
    driver, citations, source}. On failure the verdict is ASK with an error-tagged
    source — decide() will neither trust nor RECORD it."""
    tag = standard.replace(" ", "")
    def refine(task_text, principles):
        user = (f'Purchase description: "{task_text}"\n'
                + (f"Vendor context: {context}\n" if context else "")
                + f'Apply {standard}. A purchase FROM a travel, hospitality, transport, '
                'food, retail-consumables or similar consumption vendor is almost never '
                'a capital asset — prefer NOT_IN_SCOPE or EXPENSE there. Return STRICT '
                'JSON: {"effect": one of CAPITALISE|EXPENSE|NOT_IN_SCOPE|'
                'CAPITALISE_REPLACEMENT|ASK, '
                f'"driver": "{tag}.xx", "citations": ["{tag}.xx"]}}')
        try:
            r = client.chat_json(f"{standard} classifier. STRICT JSON only.",
                                 user, max_tokens=120)
            effect = str(r.get("effect", "ASK")).upper()
            if effect not in AUTHORITATIVE + ("ASK",):
                effect = "ASK"
            v = {"effect": effect, "driver": r.get("driver"),
                 "citations": r.get("citations", []), "source": "deepseek"}
            if hasattr(client, "provenance"):
                v["provenance"] = client.provenance()
            return v
        except Exception as e:
            return {"effect": "ASK", "driver": None, "citations": [],
                    "source": "deepseek_error:" + type(e).__name__}
    return refine


def decide(task_text, principles, *, cache=None, refiner=None, has_parent_asset=False):
    """Hybrid + self-improving recall. The deterministic verdict drives, EXCEPT an
    ATTACH (directly-attributable cost) with NO parent asset is an orphan — not
    capitalisable on its own — so it is escalated like a miss:
      1. deterministic trigger match -> confident verdict (offline, no LLM);
      2. on MISS or orphan-ATTACH: serve from the LearnedCache if seen before;
         else consult the LLM refiner (DeepSeek) and RECORD the verdict so the same
         recall never needs the LLM again;
      3. no refiner: orphan-ATTACH -> EXPENSE, pure miss -> ASK.
    Every verdict carries its `source` (deterministic | learned(...) | deepseek |
    orphan-attach->expense | ask) for the audit trail."""
    selected = select(task_text, principles)
    orphan_attach = bool(selected) and selected[0].effect == "ATTACH" and not has_parent_asset
    if selected and not orphan_attach:
        return {"effect": selected[0].effect, "driver": selected[0].id,
                "citations": [p.id for p in selected], "selected": selected,
                "source": "deterministic"}

    sig = signature(task_text)
    if cache is not None:
        learned = cache.get(sig)
        if learned is not None:                         # taught previously -> no LLM
            return {"effect": learned["effect"], "driver": learned.get("driver"),
                    "citations": learned.get("citations", []), "selected": selected,
                    "source": "learned(" + learned["source"] + ")"}

    if refiner is not None:                             # consult LLM, then LEARN it —
        verdict = refiner(task_text, principles)        # but ONLY a real verdict: an ASK
        if cache is not None and teachable(verdict):    # or an error is never knowledge
            cache.record(sig, task_text, verdict)
        if teachable(verdict):
            return {**verdict, "selected": selected, "source": verdict.get("source", "deepseek")}

    if orphan_attach:
        return {"effect": "EXPENSE", "driver": "IAS16.16/orphan", "citations": [],
                "selected": selected, "source": "orphan-attach->expense"}
    return {"effect": "ASK", "driver": None, "citations": [], "selected": [], "source": "ask"}
