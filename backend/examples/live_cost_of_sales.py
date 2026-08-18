"""Live: by-function management P&L — now with the GLOBAL VENDOR LIBRARY + a
persistent function cache, so the LLM is called less and less with use.

Vendor resolution:  mesh (learned) -> global library (deterministic seed, no LLM)
                    -> DeepSeek enrich (only the genuinely unknown).
Function:           cache -> deterministic pattern -> library default_function
                    -> DeepSeek (only multi-purpose/unknown), then LEARNED.

    py backend/examples/live_cost_of_sales.py        # run twice: 2nd run = 0 LLM calls
"""
import csv
import importlib.util
import json
import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# The statement to run. Overridable so a labelled set can be scored without editing code:
#     py backend/examples/live_cost_of_sales.py samples/statement_2026Q1.csv
# The default is real client data that is gitignored, so on a fresh checkout this file is
# absent and the run dies at line ~112 with a bare FileNotFoundError. Say so plainly
# instead — a missing input is not a broken classifier, and the two were confused once
# already today.
CSV = (os.path.abspath(sys.argv[1]) if len(sys.argv) > 1
       else os.path.join(ROOT, "ABC_Company_Revolut_Business_Statement.csv"))
if not os.path.exists(CSV):
    raise SystemExit(
        "statement not found: %s\n"
        "Pass one explicitly, e.g.\n"
        "    py backend/examples/live_cost_of_sales.py samples/statement_2026Q1.csv"
        % CSV)
OUT = os.path.join(ROOT, "output_examples", "CostOfSales_PnL.txt")
os.makedirs(os.path.dirname(OUT), exist_ok=True)   # absent on a fresh checkout


# PACKAGE IMPORTS, not spec_from_file_location.
#
# The old load() helper imported each module BY PATH, which makes it a top-level module
# with no package. cost_classifier.py opens with `from ..unknown import is_unknown`, and
# a top-level module has no `..`, so this example died on its first line with
# "attempted relative import with no known parent package" and could not be run at all.
#
# It also loaded a SECOND copy of any module the package had already imported, so module
# state — caches, learned files — could silently diverge between the copy the example
# held and the copy the engine used. Importing the way production does removes both.
sys.path.insert(0, ROOT)
from backend.pepper.mind import principle_memory as pm          # noqa: E402
from backend.pepper.navigator import llm_client as llm          # noqa: E402
from backend.pepper.mesh import vendor_mind as vm               # noqa: E402
from backend.pepper.mind import cost_classifier as cc           # noqa: E402

principles = pm.load_principles(os.path.join(ROOT, "the_mind", "principles", "ias16"))
mind = vm.VendorMind(os.path.join(ROOT, "the_mind", "vendor_mind.jsonl"))      # persists
fcache = cc.FunctionCache(os.path.join(ROOT, "the_mind", "cost_function_learned.jsonl"))  # persists
client = llm.DeepSeekClient(os.path.join(ROOT, "API Key.txt"))

with open(os.path.join(ROOT, "the_mind", "global_vendor_library.json"), encoding="utf-8") as fh:
    LIB = json.load(fh)["vendors"]

ENTITY = ("ABC Company — an AI/SaaS software startup that builds AI-powered products "
          "delivered online as subscriptions; no physical inventory.")

GOODS = ("manufactur", "retail", "electronics", "hardware", "furniture", "equipment",
         "wholesale", "distributor", "e-commerce", "ecommerce", "goods", "supplies", "appliance")
SERVICE = ("software", "saas", "cloud", "hosting", "technology", "coworking", "telecom",
           "communicat", "advertis", "marketing", "travel", "airline", "hotel", "courier",
           "delivery", "postal", "logistics", "consult", "account", "legal", "law", "agency",
           "stream", "social", "media", "subscription", "recruit", "freelance", "financial",
           "insurance", "transport", "ride", "food", "coffee", "restaurant", "research", "service",
           "ai ", "email", "api", "platform", "registrar", "scheduling", "forms", "signature",
           "password", "productivity", "crm")

stats = {"mesh": 0, "library": 0, "enrich_llm": 0}


def is_service(p):
    s = " ".join([p.get("business_type") or "", " ".join(p.get("sells") or [])]).lower()
    if any(g in s for g in GOODS):
        return False
    return any(h in s for h in SERVICE)


def clean_vendor(d):
    return d.split("*")[0].strip() or d.strip()


def lib_lookup(desc):
    sig = vm.raw_signature(desc)
    if sig in LIB:
        return LIB[sig]
    first = sig.split(" ")[0] if sig else ""
    return LIB.get(first)


def enrich(v):
    user = (f'Vendor: "{v}". Return JSON: {{"canonical_name": brand, "business_type": short, '
            '"sells": [up to 3], "is_platform": boolean}}')
    try:
        return client.chat_json("Classify a vendor. STRICT JSON only.", user, max_tokens=140)
    except Exception:
        return {"canonical_name": v, "business_type": "unknown", "sells": []}


def resolve_vendor(desc):
    known = mind.resolve(desc)
    if known:
        stats["mesh"] += 1
        return dict(known["profile"]), known["relationship_id"]
    lib = lib_lookup(desc)
    if lib:                                              # deterministic seed -> NO LLM
        stats["library"] += 1
        prof = {"canonical_name": clean_vendor(desc), **lib}
        rec = mind.register(desc, prof["canonical_name"], prof, "library")
        return dict(rec["profile"]), rec["relationship_id"]
    stats["enrich_llm"] += 1                             # genuinely unknown -> LLM
    prof = enrich(clean_vendor(desc))
    rec = mind.register(desc, prof.get("canonical_name") or clean_vendor(desc), prof, "deepseek")
    return dict(rec["profile"]), rec["relationship_id"]


with open(CSV, encoding="utf-8-sig") as fh:
    rows = list(csv.DictReader(fh))

# EVERY function the classifier can return gets a bucket, derived from cc.FUNCTIONS
# rather than typed out here.
#
# The old list was ("cost_of_sales", "r_and_d", "sales_marketing", "g_and_a", ...) while
# cc.FUNCTIONS is ("cost_of_sales", "r_and_d", "selling", "distribution",
# "administrative"). Only TWO of the five possible answers had a bucket, so a perfectly
# valid classification of "selling" crashed the report with a KeyError. The classifier's
# vocabulary moved and the presentation never followed.
#
# Deriving the buckets means that can no longer happen: add a function to cc.FUNCTIONS
# and it appears here automatically, counted rather than dropped.
T = {k: 0.0 for k in ("revenue", "other_income", "staff", "capex", "intangible")}
T.update({k: 0.0 for k in cc.FUNCTIONS})
fn_src = {}
out = open(OUT, "w", encoding="utf-8")


def emit(s):
    print(s)
    out.write(s + "\n")
    out.flush()


for r in rows:
    typ, amt = r["Type"], float(r["Amount"] or 0)
    desc, ref = r["Description"], (r["Reference"] or r["Description"])
    low = (desc + " " + ref).lower()
    if typ == "TOPUP":
        T["other_income"] += amt if "interest" in low else 0
        continue
    if typ == "TRANSFER" and "stripe" in low:
        T["revenue"] += amt
        continue
    if "salary" in low or "payroll" in low:
        T["staff"] += -amt
        continue
    if typ == "FEE":
        T["administrative"] += -amt
        continue
    if typ == "EXCHANGE" or "savings" in low or "reserve" in low or "vault" in low:
        continue
    if typ == "CARD_REFUND" or "sale of" in low:
        continue
    if "trademark" in low or "patent" in low:
        T["intangible"] += -amt
        continue
    profile, rid = resolve_vendor(desc)
    lib = lib_lookup(desc)
    if lib and lib.get("default_function"):
        profile["default_function"] = lib["default_function"]
    if not is_service(profile):
        d = pm.decide(ref, principles)
        if d["effect"] in ("CAPITALISE", "ATTACH", "CAPITALISE_REPLACEMENT"):
            T["capex"] += -amt
            continue
    fn, src = cc.classify(rid, ref, profile, ENTITY, fcache, client)
    T[fn] += -amt
    fn_src[src] = fn_src.get(src, 0) + 1


def gbp(x):
    return f"£{x:,.2f}"


gross = T["revenue"] - T["cost_of_sales"]
# Operating expenses are summed FROM cc.FUNCTIONS, never from a hand-written list. A
# hand-written list is how a classified cost goes missing from the P&L entirely — which
# is worse than the KeyError it replaced, because the statement still balances and simply
# understates costs. Anything the classifier can produce is subtracted here by
# construction.
_OPEX = tuple(k for k in cc.FUNCTIONS if k != "cost_of_sales")
opprofit = gross - (sum(T[k] for k in _OPEX) + T["staff"])
emit("=" * 86)
emit("ABC COMPANY — MANAGEMENT P&L BY FUNCTION")
emit("=" * 86)
emit(f"  Revenue (net Stripe)                      {gbp(T['revenue']):>14}")
emit(f"  Cost of sales                             {gbp(-T['cost_of_sales']):>14}")
_margin = ("   (%.1f%%)" % (gross / T["revenue"] * 100)) if T["revenue"] else "   (no revenue)"
emit(f"  {'GROSS PROFIT':<41} {gbp(gross):>14}{_margin}")
for _k in _OPEX:                       # every opex function, in cc.FUNCTIONS order
    emit(f"    {_k.replace('_', ' ').title():<41} {gbp(-T[_k]):>14}")
emit(f"    {'Staff costs (unallocated)':<41} {gbp(-T['staff']):>14}")
emit(f"  {'OPERATING PROFIT':<41} {gbp(opprofit):>14}")
emit(f"  (excluded -> B/S: capex {gbp(T['capex'])}, intangibles {gbp(T['intangible'])})")
emit("\n" + "-" * 86)
emit("API COST — where the work came from this run:")
emit(f"  Vendor resolution:  mesh-cached {stats['mesh']} | global library {stats['library']} | "
     f"DeepSeek enrich {stats['enrich_llm']}")
emit(f"  Function decision:  " + " | ".join(f"{k} {v}" for k, v in sorted(fn_src.items())))
emit(f"  >>> DeepSeek calls THIS run: {client.calls}  (~${client.cost_estimate_usd():.5f})")
emit("\nPRODUCT-ESSENCE split (one vendor, different product -> different function, each cached):")
byrel = {}
for rec in fcache.by_key.values():
    byrel.setdefault((rec["rel"], rec["vendor"]), []).append((rec["essence"], rec["function"]))
multi = [(k, v) for k, v in byrel.items() if len(v) > 1]
for (rel, vendor), items in multi:
    emit(f"   {vendor} ({rel}): " + ", ".join(f"{e} -> {f}" for e, f in items))
if not multi:
    emit("   (no vendor split into multiple essences this run)")
emit("=" * 86)
out.close()
