"""Function-of-expense classifier (IAS 1.103 / IFRS 18) — DETERMINISTIC, no API.

Two ideas working together:

1. PRODUCT-ESSENCE keying (the memory). The same vendor sells different things with
   different functions, and the bank string churns monthly. So we key the learned
   function on (vendor + month-stable product essence), not the raw string.

2. THE FUNCTIONAL-PURPOSE PRINCIPLE (the decision). IAS 1.103 classifies a cost by its
   FUNCTION = what the activity is FOR, NOT by line-item lists. The same nature of cost
   (employee benefits, depreciation, software, travel) lands in a different function
   depending on the role/department that consumes it:

       cost_of_sales    delivering the live product/service (production hosting/compute,
                        payment processing, contracted support).
       selling          the go-to-market engine — acquiring, retaining or growing
                        customers and generating revenue.
       distribution     physically moving the product to the customer after the sale.
       administrative   running the entity as a going concern — finance, legal, HR,
                        audit, executive/corporate stewardship.
       r_and_d          building the product (engineering, experimentation; IAS 38).

   The principles are NOT held in code — the Mind READS them from
   `the_mind/principles/ias1_function/*.md`, each carrying its IFRS citation and the
   statutory caption it rolls into. Editing a rule = editing a Markdown file. Every
   decision records the principle id + IFRS paragraph into the audit trail, so the trail
   cites IFRS and never US GAAP. The LLM is only ever reached for what the
   principles and the learned essence cache cannot resolve.

3. A VENDOR HAS NO FUNCTION. The mesh answers who the counterparty is; it must never
   carry an IAS 1 caption, because the same vendor sells things that land in different
   functions and the same purchase lands differently for a different entity.
"""
import hashlib
import json
import os
import re
from datetime import datetime, timezone

from ..unknown import is_unknown, unknown
from ..mesh.vendor_mind import looks_personal

FUNCTIONS = ("cost_of_sales", "r_and_d", "selling", "distribution", "administrative")

# Month-stable product essence — used as the CACHE KEY, not the decision.
_ESSENCE = (
    ("api_compute", ("api", "credits", "usage", "compute", "inference", "tokens", "requests")),
    ("hosting",     ("hosting", "web service", "server", "deployment", "infrastructure",
                     "cdn", "backend", "storage", "registrar", "domain")),
    ("advertising", ("ads", "advertis", "campaign", "promoted", "ppc")),
    ("recruiting",  ("recruit", "headhunt", "talent", "hiring", "candidate")),
    ("consulting",  ("consult", "advisory", "audit", "accounting", "legal", "professional fee")),
    ("distribution", ("courier", "postage", "postal", "parcel", "freight", "shipping",
                      "delivery", "fulfil", "fulfill", "warehous", "logistics", "haulage",
                      "carriage", "dispatch", "last mile", "last-mile")),
    ("hardware",    ("laptop", "macbook", "monitor", "server rack", "machine", "printer",
                     "shredder", "webcam", "desk", "chair", "furniture", "equipment", "device")),
    ("saas_seat",   ("seat", "team", "pro ", "plan", "subscription", "licen", "user",
                     "standard", "starter", "premium", "plus", "creator", "all products", "membership")),
)

# Strong PRODUCT-DELIVERY essences — a fast fallback if the principle table is silent.
_ESSENCE_FN = {
    "api_compute": "cost_of_sales",
    "hosting": "cost_of_sales",
    "advertising": "selling",
    "distribution": "distribution",
}

_PRINCIPLE_DIR = os.path.normpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "..", "..",
    "the_mind", "principles", "ias1_function"))
_PRINCIPLES = None


def _parse_principle(path):
    with open(path, encoding="utf-8") as fh:
        raw = fh.read()
    parts = raw.split("---", 2)
    if len(parts) < 3:
        return None
    meta, body = parts[1], parts[2]
    p = {"why": " ".join(body.split()), "priority": 0, "triggers": ()}
    for line in meta.splitlines():
        if ":" not in line:
            continue
        k, _, v = line.partition(":")
        k, v = k.strip(), v.strip()
        if k == "triggers":
            p["triggers"] = tuple(t.strip().lower() for t in v.split(",") if t.strip())
        elif k == "priority":
            p["priority"] = int(v) if v.lstrip("-").isdigit() else 0
        else:
            p[k] = v
    return p


def load_principles(directory=None):
    """Read the IAS 1 function principles from .md files (highest priority first)."""
    d = directory or _PRINCIPLE_DIR
    out = []
    if os.path.isdir(d):
        for name in sorted(os.listdir(d)):
            if name.endswith(".md"):
                p = _parse_principle(os.path.join(d, name))
                if p and p.get("function") and p.get("triggers"):
                    out.append(p)
    out.sort(key=lambda p: -p["priority"])
    return out


def principles():
    global _PRINCIPLES
    if _PRINCIPLES is None:
        _PRINCIPLES = load_principles()
    return _PRINCIPLES


def reload_principles(directory=None):
    """Re-read the principle files (use after editing them, or to point at a test dir)."""
    global _PRINCIPLES, _PRINCIPLE_DIR
    if directory:
        _PRINCIPLE_DIR = os.path.normpath(directory)
    _PRINCIPLES = load_principles(_PRINCIPLE_DIR)
    return _PRINCIPLES


def essence(text):
    t = text.lower()
    for name, words in _ESSENCE:
        if any(w in t for w in words):
            return name
    return "general"


def _principle_match(text):
    """Highest-priority principle whose any trigger appears at a word start (suffixes
    allowed, e.g. 'advertis' -> 'advertising'). Pure string logic — no API, no randomness."""
    t = text.lower()
    best = None
    for p in principles():
        if any(re.search(r"\b" + re.escape(w), t) for w in p["triggers"]):
            if best is None or p["priority"] > best["priority"]:
                best = p
    return best


def etag(entity):
    """Short stable tag for an entity profile. A cost FUNCTION is entity-RELATIVE
    (groceries are admin for a SaaS but cost-of-sales for a caterer), so the learned
    cache must be scoped per entity — live test #2 proved the leak by teaching a
    household's functions into the business cache."""
    return hashlib.sha256((entity or "").encode()).hexdigest()[:8]


def cache_key(entity, rel_id, ess):
    return "%s|%s|%s" % (etag(entity), rel_id, ess)


class FunctionCache:
    """Learned function per (entity + vendor relationship + product essence).
    Corrupt lines (interrupted append / cloud-sync collision) are skipped, not fatal."""

    def __init__(self, path):
        self.path = path
        self.by_key = {}
        self.corrupt = 0
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        r = json.loads(line)
                    except Exception:
                        self.corrupt += 1
                        continue
                    if "key" in r:
                        self.by_key[r["key"]] = r

    def get(self, key, legacy=None):
        """Scoped lookup; a legacy (pre-scoping) record is grandfathered on first hit:
        migrated under the scoped key so old knowledge is kept, once, explicitly."""
        rec = self.by_key.get(key)
        if rec is not None or legacy is None:
            return rec
        old = self.by_key.get(legacy)
        if old is not None:
            rec = self.put(key, old["rel"], old["essence"], old["vendor"],
                           old["function"], old["source"] + "+migrated", old.get("reason", ""))
        return rec

    def put(self, key, rel, ess, vendor, function, source, reason="", provenance=None):
        rec = {"key": key, "rel": rel, "essence": ess, "vendor": vendor,
               "function": function, "source": source, "reason": reason,
               "ts": datetime.now(timezone.utc).isoformat()}
        if provenance:
            rec["provenance"] = provenance             # which brain taught this, and when
        self.by_key[key] = rec
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec) + "\n")
        return rec


def deepseek_function(headline, ess, vendor_profile, entity, client):
    system = "You classify a business cost by FUNCTIONAL PURPOSE for an IAS 1 by-function P&L. Return STRICT JSON only."
    user = (f'Entity: {entity}\n'
            f'Vendor: "{vendor_profile.get("canonical_name", "?")}" ({vendor_profile.get("business_type", "?")}).\n'
            f'Item: "{headline}"  (product type: {ess}).\n'
            'Classify by what the activity is FOR, for THIS entity (IAS 1.103): cost_of_sales '
            '(delivers the live product — production compute/API, hosting, payment processing, '
            'contracted support); r_and_d (building it — engineering, dev tools; IAS 38); selling '
            '(winning/retaining customers — advertising, sales, commissions, CRM, customer growth); '
            'distribution (moving the product to the customer — delivery, courier, freight, postage, '
            'warehousing, fulfilment); administrative (running the company — finance, legal, HR, audit, '
            'executive, corporate IT).\n'
            'Return JSON: {"function": one of cost_of_sales|r_and_d|selling|distribution|administrative, "reason": short}')
    if client is None:
        # NO MODEL CONFIGURED is not the same as a model that failed. Pepper runs
        # offline by design, and the deterministic ladder above has already had its
        # say; falling back here is a DECLARED choice, recorded as such. UNKNOWN is
        # reserved for "we asked and could not get an answer".
        return "administrative", "no model configured (declared fallback)"
    try:
        r = client.chat_json(system, user, max_tokens=90)
        raw = r.get("function")
        fn = str(raw or "").lower().replace(" ", "_").replace("&", "and")
        if fn in FUNCTIONS:
            return fn, r.get("reason", "")
        # A MISSING or unrecognised key is not "administrative". The old default made a
        # schema failure indistinguishable from a real classification — the model that
        # answered {"costFunctionType": ...} was scored as having said "administrative",
        # and the cost posted to a caption nobody chose.
        return unknown("model returned %r, not an IAS 1 function" % (raw,)),             r.get("reason", "")
    except Exception as e:
        return unknown("refiner unavailable: " + type(e).__name__), "refiner unavailable"


def classify(rel_id, headline, vendor_profile, entity, cache, client, semantic=None,
             facet=None):
    """Return (function, source). Resolution order: cache -> keyword PRINCIPLES (exact, fast)
    -> SEMANTIC nearest-principle (fuzzy retrieval, deterministic finish) -> product essence
    -> vendor library -> LLM (last resort, then learned). Every principle hit records its IFRS
    citation into the audit trail; the semantic hit also records the cosine similarity.

    `facet`: the vendor's product-line facet ('mktp', 'prime'). When the headline is
    OPAQUE (essence 'general') the facet becomes the cache key, so one grouped vendor
    can learn a DIFFERENT function per facet — Amazon Prime is not Amazon Marketplace."""
    ess = essence(headline)
    if ess == "general" and facet and facet != "core":
        ess = "facet:" + facet
    key = cache_key(entity, rel_id, ess)               # entity-scoped: functions never
    canon = vendor_profile.get("canonical_name", "")   # leak across tenants
    cached = cache.get(key, legacy="%s|%s" % (rel_id, ess))
    if cached:
        return cached["function"], "cached"

    text = "%s %s %s" % (headline, vendor_profile.get("business_type", ""),
                         " ".join(vendor_profile.get("sells", [])))
    p = _principle_match(text)                                  # the purpose test — exact triggers
    if p:
        reason = "[%s] %s | %s -- %s" % (p.get("id", ""), p.get("ifrs", ""),
                                         p.get("caption", ""), p.get("why", ""))
        cache.put(key, rel_id, ess, canon, p["function"], "principle", reason)
        return p["function"], "principle"
    # Same guard as the IAS 16 rung: a person is not a vendor, and their name is not
    # embedding fodder. The enricher already refuses them; this path did not.
    if semantic is not None and not looks_personal(headline):   # fuzzy retrieval,
        sm = semantic.match(text)                               # deterministic finish
        if sm:
            reason = "[%s] %s | %s -- semantic match (cosine %.2f) -- %s" % (
                sm.get("id", ""), sm.get("ifrs", ""), sm.get("caption", ""),
                sm.get("score", 0.0), sm.get("why", ""))
            cache.put(key, rel_id, ess, canon, sm["function"], "semantic", reason)
            return sm["function"], "semantic"
    fn = _ESSENCE_FN.get(ess)                                  # strong product-delivery essence
    if fn:
        cache.put(key, rel_id, ess, canon, fn, "essence")
        return fn, "essence:" + ess
    # THE LIBRARY RUNG IS GONE, and with it the idea that a vendor has a function.
    #
    # It read `default_function` off the vendor profile: a counterparty carrying an IAS 1
    # caption as though the caption were a property of WHO you paid. Amazon sells PPE,
    # inventory, software, office supplies, advertising and personal items. Tesco is
    # administrative for a SaaS firm and cost of sales for a caterer. The function
    # belongs to the EVENT — what was bought, by whom, for what — and the vendor is only
    # one of its inputs.
    #
    # The axis that does carry it is `essence`, immediately above: what the money bought,
    # keyed month-stably so a churning bank string still lands on the same learned
    # answer. Vendor identity narrows; essence decides.
    # A PERSON'S NAME NEVER LEAVES THE MACHINE — and this path walked around the guard.
    #
    # looks_personal() is applied to the semantic rung twenty lines above, and then the
    # refiner below it was handed the raw headline regardless. Verified live against the
    # real feed: "MISS D WU" (25.00) and "MR J DOME" (175.00) both had their names put
    # in a prompt and sent to a third party. That is the identical shape as the embedder
    # bug — the rule existed, was written down, was enforced on one rung, and the next
    # rung down did not inherit it.
    #
    # Refusing is the right answer rather than sending a redacted version. A payment to a
    # person may be salary, a contractor, or drawings, and those are DIFFERENT functions
    # with different captions; stripping the name removes the only thing that would let
    # anyone tell them apart. So this halts for a human instead of guessing, which is
    # also what the founder would have to do.
    if looks_personal(headline):
        return (unknown("payment to a person — the name must not reach a model, and "
                        "salary / contractor / drawings cannot be told apart without it"),
                "person-halt")
    fn, reason = deepseek_function(headline, ess, vendor_profile, entity, client)
    if is_unknown(fn):
        # Never LEARN an absence. A cached UNKNOWN would be served forever with no LLM,
        # which is precisely how 1,144 network-failure ASKs fossilised in the IAS 16
        # cache. The caller decides what to do with a cost it cannot classify.
        return fn, "unknown"
    prov = client.provenance() if hasattr(client, "provenance") else None
    cache.put(key, rel_id, ess, canon, fn, "deepseek", reason, provenance=prov)
    return fn, "deepseek"
