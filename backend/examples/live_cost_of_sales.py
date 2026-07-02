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
CSV = os.path.join(ROOT, "ABC_Company_Revolut_Business_Statement.csv")
OUT = os.path.join(ROOT, "output_examples", "CostOfSales_PnL.txt")


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, *rel))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


pm = load("principle_memory", ("backend", "pepper", "mind", "principle_memory.py"))
llm = load("llm_client", ("backend", "pepper", "navigator", "llm_client.py"))
vm = load("vendor_mind", ("backend", "pepper", "mesh", "vendor_mind.py"))
cc = load("cost_classifier", ("backend", "pepper", "mind", "cost_classifier.py"))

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
    s = (p.get("business_type", "") + " " + " ".join(p.get("sells", []))).lower()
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

T = {k: 0.0 for k in ("revenue", "other_income", "cost_of_sales", "r_and_d",
                      "sales_marketing", "g_and_a", "staff", "capex", "intangible")}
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
        T["g_and_a"] += -amt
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
opprofit = gross - (T["r_and_d"] + T["sales_marketing"] + T["g_and_a"] + T["staff"])
emit("=" * 86)
emit("ABC COMPANY — MANAGEMENT P&L BY FUNCTION")
emit("=" * 86)
emit(f"  Revenue (net Stripe)                      {gbp(T['revenue']):>14}")
emit(f"  Cost of sales                             {gbp(-T['cost_of_sales']):>14}")
emit(f"  {'GROSS PROFIT':<41} {gbp(gross):>14}   ({gross / T['revenue'] * 100:.1f}%)")
emit(f"    Research & development                  {gbp(-T['r_and_d']):>14}")
emit(f"    Sales & marketing                       {gbp(-T['sales_marketing']):>14}")
emit(f"    General & administrative                {gbp(-T['g_and_a']):>14}")
emit(f"    Staff costs (unallocated)               {gbp(-T['staff']):>14}")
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
