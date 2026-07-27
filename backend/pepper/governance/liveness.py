"""Has each component ever actually DONE anything?

A green test suite proves code is correct when it runs. It says nothing about whether
it ever runs. Pepper shipped four components that were wired, tested and DEAD:

    the ias16 rung was never shadowed     matcher.embedder returned the ACTIVE one
    _ISO matched nothing on real mail     the LLM silently did 100% of the dates
    the ias38 refiner has never fired     0 learned rows, ever
    the email_drafts path never ran       0 rows, no facts, unexercised

Each was invisible because ABSENCE LOOKS LIKE SUCCESS. Nothing errors when a rung
quietly contributes nothing — something else covers for it and the books still balance.

So every load-bearing component DECLARES what it expects to do, and this counts what it
actually did. The declaration is the point: a rung firing zero times may be perfectly
correct (the deterministic layer caught everything first) or completely dead, and only
a human who wrote down the expectation can tell those apart. Silence stops being
ambiguous.

    py backend/pepper/main.py liveness

`expect` is the honest question, not a threshold to satisfy:
    ALWAYS      firing zero times is a BUG — something upstream is broken
    EXPECTED    should fire in normal operation; zero is suspicious, explain it
    OCCASIONAL  fires only on specific inputs; zero is plausible but worth seeing
    RARE        a guard that fires only under attack or error; zero is usually GOOD
"""
import json
import os
from collections import Counter

ALWAYS, EXPECTED, OCCASIONAL, RARE = "ALWAYS", "EXPECTED", "OCCASIONAL", "RARE"


def _rows(path):
    if not os.path.exists(path):
        return []
    out = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except Exception:
                continue
    return out


def _json(path, default):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return default


def probe(root):
    """Count what each component actually produced. Read-only over the stores."""
    tm = os.path.join(root, "the_mind")
    bk = os.path.join(root, "books")
    P = lambda *p: os.path.join(*p)

    dec = _rows(P(bk, "decisions.jsonl"))
    routes = Counter(r.get("route", "?") for r in dec)
    fcache = _rows(P(tm, "cost_function_learned.jsonl"))
    fsrc = Counter(str(r.get("source", "?")).split(":")[0] for r in fcache)
    review = Counter(r.get("kind", "?") for r in _rows(P(bk, "review.jsonl")))
    sub = _json(P(tm, "subledger.json"), [])
    inception = Counter(i.get("inception_type", "?") for i in sub)
    drafts = _rows(P(bk, "email_drafts.jsonl"))
    # fact_origin records EVERY mail, captured or parked. email_drafts holds only the
    # PARKED ones, so measuring scrape liveness from it reported three rungs DEAD that
    # were working perfectly the whole time — the probe was reading a store the happy
    # path never writes to. A liveness check that lies is worse than none.
    origins = _rows(P(bk, "fact_origin.jsonl"))
    by_layer = Counter((k, v) for r in origins for k, v in (r.get("origin") or {}).items())
    draft_facts = Counter()
    for (field, layer), n in by_layer.items():
        if layer == "scrape":
            draft_facts[field] += n
    shadow = _rows(P(tm, "semantic_shadow.jsonl"))
    shadow_rungs = Counter(r.get("rung", "?") for r in shadow)

    return [
        # --- the IFRS ladder: which rung actually decided? ---
        ("ias16.refiner", EXPECTED, len(_rows(P(tm, "principles", "ias16", "_learned.jsonl"))),
         "LLM disambiguation for capex the keyword layer missed"),
        ("ias38.refiner", OCCASIONAL, len(_rows(P(tm, "principles", "ias38", "_learned.jsonl"))),
         "intangibles refiner — needs an intangible-hint purchase to fire at all"),
        ("function.principle", EXPECTED, fsrc.get("principle", 0),
         "IAS 1.103 keyword principles winning outright"),
        ("function.semantic", OCCASIONAL, fsrc.get("semantic", 0),
         "the paraphrase rung — the one a saboteur could delete unnoticed"),
        ("function.essence", OCCASIONAL, fsrc.get("essence", 0), "product-essence fallback"),
        ("function.library", OCCASIONAL, fsrc.get("library", 0), "global vendor library default"),
        ("function.deepseek", EXPECTED, fsrc.get("deepseek", 0), "LLM last resort"),

        # --- extraction: the deterministic layer must LEAD, not be covered for ---
        ("scrape.total", EXPECTED, draft_facts.get("total", 0),
         "amount scraped deterministically (never guessed)"),
        ("scrape.invoice_date", EXPECTED, draft_facts.get("invoice_date", 0),
         "the _ISO scar: 0 here means the LLM is doing all the dates"),
        ("scrape.invoice_no", EXPECTED, draft_facts.get("invoice_no", 0), "invoice reference"),
        ("scrape.customer", OCCASIONAL, draft_facts.get("customer", 0),
         "_BILLTO / _SUBJ_FOR — same class as _ISO, never yet verified"),
        ("scrape.period", OCCASIONAL, draft_facts.get("period_start", 0),
         "_PERIOD — drives over-time revenue recognition"),
        ("scrape.llm_fallback", OCCASIONAL,
         sum(n for (f, lay), n in by_layer.items() if lay == "llm"),
         "facts the LLM had to supply — a RISING share means a rung is dying"),
        ("email.drafts", OCCASIONAL, len(drafts),
         "the material/parked path; auto-captured mail never lands here"),

        # --- the books ---
        ("books.invoice_open", EXPECTED, routes.get("invoice_open", 0), "payables raised"),
        ("books.expense", EXPECTED, routes.get("expense", 0), "expense postings"),
        ("books.capitalise", OCCASIONAL, routes.get("capitalise", 0), "IAS 16 recognition"),
        ("books.capitalise_intangible", OCCASIONAL, routes.get("capitalise_intangible", 0),
         "IAS 38 recognition — pairs with ias38.refiner"),
        ("books.prepaid", OCCASIONAL, routes.get("prepaid", 0), "accruals engine"),
        ("books.contract", OCCASIONAL, routes.get("contract", 0), "IFRS 15 five-step"),
        ("books.reversal", RARE, routes.get("reversal", 0), "corrections"),
        ("subledger.ghost", OCCASIONAL, inception.get("BANK_INFERRED", 0),
         "bank-first inception (card charge before the receipt)"),

        # --- guards: RARE is healthy here ---
        ("guard.injection", RARE, review.get("injection_pattern", 0),
         "injection screen — zero is good news, but prove it can still fire"),
        ("immune.anomaly", RARE, review.get("amount_anomaly", 0), "amount anomalies"),
        ("immune.duplicate", RARE, review.get("possible_duplicate", 0), "duplicate detection"),

        # --- the shadow: it must actually mirror ---
        ("shadow.fn", OCCASIONAL, shadow_rungs.get("fn", 0), "candidate embedder, fn rung"),
        ("shadow.ias16", OCCASIONAL, shadow_rungs.get("ias16", 0),
         "the rung that was never shadowed — 0 means it still is not"),
    ]


def report(root):
    rows = probe(root)
    dead = [r for r in rows if r[2] == 0 and r[1] in (ALWAYS, EXPECTED)]
    quiet = [r for r in rows if r[2] == 0 and r[1] == OCCASIONAL]
    return {"rows": rows, "dead": dead, "quiet": quiet}
