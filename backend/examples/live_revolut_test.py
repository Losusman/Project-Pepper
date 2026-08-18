"""Live FULL test on the Revolut Business statement — v2 pipeline.

Per transaction:
  1. structural rules (income / fee / payroll / disposal / refund / FX / funding);
  2. VENDOR-NATURE router — a service vendor (coworking, SaaS, courier, ads, travel,
     telecom...) -> expense, using the DeepSeek enrichment we already cached;
  3. ITEM pipeline (goods vendors only): principle memory (word-boundary triggers +
     the consumable/service exclusion principle) -> on a miss or orphan-attach, the
     LearnedCache, then the DeepSeek item-refiner (tie-breaker), then RECORD it.

Vendor mesh is REUSED (cached from the prior run); the principle learned-cache is
fresh so we can watch the refiner fire and learn. Switches the learning loop ON.

    py backend/examples/live_revolut_test.py
"""
import csv
import importlib.util
import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CSV = os.path.join(ROOT, "ABC_Company_Revolut_Business_Statement.csv")
OUT = os.path.join(ROOT, "output_examples", "Revolut_FULL_Result.txt")
IAS16 = os.path.join(ROOT, "the_mind", "principles", "ias16")


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, *rel))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


pm = load("principle_memory", ("backend", "pepper", "mind", "principle_memory.py"))
llm = load("llm_client", ("backend", "pepper", "navigator", "llm_client.py"))
vm = load("vendor_mind", ("backend", "pepper", "mesh", "vendor_mind.py"))

principles = pm.load_principles(IAS16)
mind = vm.VendorMind(os.path.join(ROOT, "the_mind", "vendor_mind.jsonl"))   # reuse cached vendors
LEARN = os.path.join(IAS16, "_learned.jsonl")
if os.path.exists(LEARN):
    os.remove(LEARN)                                                        # fresh principle learning
pcache = pm.LearnedCache(LEARN)
client = llm.DeepSeekClient(os.path.join(ROOT, "API Key.txt"))

GOODS = ("manufactur", "retail", "electronics", "hardware", "furniture", "equipment",
         "wholesale", "distributor", "e-commerce", "ecommerce", "goods", "supplies", "appliance")
SERVICE = ("software", "saas", "cloud", "hosting", "technology", "coworking", "telecom",
           "communicat", "advertis", "marketing", "travel", "airline", "hotel", "courier",
           "delivery", "postal", "logistics", "consult", "account", "legal", "law", "agency",
           "stream", "social", "media", "subscription", "recruit", "freelance", "financial",
           "insurance", "transport", "ride", "food", "coffee", "restaurant", "research", "service")

EFFECT_BUCKET = {"CAPITALISE": "PPE — capitalise (IAS 16)", "ATTACH": "PPE — capitalise (IAS 16)",
                 "CAPITALISE_REPLACEMENT": "PPE — capitalise (IAS 16)", "DERECOGNISE": "PPE DISPOSAL (IAS 16)",
                 "EXPENSE": "Expense (item)", "NOT_IN_SCOPE": "Not IAS 16 -> IAS 38 / expense",
                 "ASK": "Review (ASK)"}

REFINE_SYS = "You are an IAS 16 classifier deciding how a purchased item is treated. Return STRICT JSON only."


def item_refiner(task_text, principles_):
    user = (f'Purchased item from a bank statement: "{task_text}".\n'
            'Apply the IAS 16 recognition criteria. Choose:\n'
            'CAPITALISE = a tangible asset held for use for more than one period, OR subsequent '
            'spend that CREATES or ENHANCES an asset (adds future benefit beyond its original '
            'standard — an upgrade, extension, or added capacity);\n'
            'EXPENSE = a consumable / accessory / service / membership / rental, OR maintenance '
            'or repair that merely RESTORES or maintains the existing standard of performance;\n'
            'NOT_IN_SCOPE = software / SaaS / subscription / intangible.\n'
            'Return JSON: {"effect": "CAPITALISE"|"EXPENSE"|"NOT_IN_SCOPE", "reason": short}')
    try:
        r = client.chat_json(REFINE_SYS, user, max_tokens=100)
    except Exception:
        r = {"effect": "EXPENSE", "reason": "refiner unavailable"}
    eff = str(r.get("effect", "EXPENSE")).upper()
    drv = {"CAPITALISE": "IAS16.07", "NOT_IN_SCOPE": "IAS16.03"}.get(eff, "IAS16.08")
    return {"effect": eff, "driver": drv, "citations": [drv],
            "source": "deepseek:%s" % client.model, "reason": r.get("reason", "")}


def clean_vendor(desc):
    return desc.split("*")[0].strip() or desc.strip()


def enrich(vendor):
    user = (f'Vendor from a bank statement: "{vendor}".\n'
            'Return JSON: {"canonical_name": brand, "business_type": short, '
            '"sells": [up to 3], "is_platform": boolean, '
            '"likely_ifrs": one of "PPE","intangible","expense","inventory","mixed", "confidence": 0..1}')
    try:
        return client.chat_json("You classify a vendor. Return STRICT JSON only. canonical_name is the brand.",
                                user, max_tokens=160)
    except Exception as e:
        return {"canonical_name": vendor, "business_type": "unknown(%s)" % e, "is_platform": False, "sells": []}


def is_service(profile):
    s = " ".join([profile.get("business_type") or "", " ".join(profile.get("sells") or [])]).lower()
    if any(g in s for g in GOODS):
        return False
    return any(h in s for h in SERVICE)


def structural(row):
    t = row["Type"]
    low = (row["Description"] + " " + row["Reference"]).lower()
    if t == "TOPUP":
        return "Funding / interest (not P&L)"
    if t == "FEE":
        return "Bank fees (expense)"
    if t == "EXCHANGE":
        return "FX / internal"
    if t == "CARD_REFUND":
        return "Refund / reversal (IAS 16 if asset)"
    if t == "TRANSFER":
        if "stripe" in low:
            return "Revenue (Stripe payout)"
        if "salary" in low or "payroll" in low:
            return "Payroll (expense)"
        if "sale of" in low:
            return "PPE DISPOSAL (IAS 16 derecognition)"
        if "savings" in low or "reserve" in low or "vault" in low:
            return "Internal transfer"
    return None


with open(CSV, encoding="utf-8-sig") as fh:
    rows = list(csv.DictReader(fh))

out = open(OUT, "w", encoding="utf-8")


def emit(s):
    print(s)
    out.write(s + "\n")
    out.flush()


emit("=" * 108)
emit(f"LIVE REVOLUT FULL TEST v2 — {len(rows)} txns | vendor router + word-boundary principles + learned refiner")
emit("=" * 108)
buckets, fixed = {}, []
for r in rows:
    bucket = structural(r)
    label = ""
    if bucket is None:
        raw = r["Description"]
        known = mind.resolve(raw)
        if known:
            profile, rid, vsrc = known["profile"], known["relationship_id"], "cached"
        else:
            profile = enrich(clean_vendor(raw))
            rec = mind.register(raw, profile.get("canonical_name") or clean_vendor(raw), profile, "deepseek")
            rid, vsrc = rec["relationship_id"], "deepseek"
        low = (r["Description"] + " " + r["Reference"]).lower()
        if "trademark" in low or "patent" in low:
            bucket, label = "Intangible (IAS 38)", f"{rid} vendor:ip"
        elif is_service(profile):
            bucket, label = "Expense (service)", f"{rid} vendor:service [{profile.get('business_type','?')[:18]}]"
        else:
            d = pm.decide(r["Reference"] or raw, principles, cache=pcache, refiner=item_refiner)
            bucket = EFFECT_BUCKET.get(d["effect"], "Review (ASK)")
            label = f"{rid} {d['source']}"
            if "deepseek" in d["source"] or "learned" in d["source"]:
                fixed.append((r["Reference"], d["effect"], d["source"]))
    buckets[bucket] = buckets.get(bucket, 0) + 1
    emit(f"  {r['Date completed (UTC)'][:10]} {clean_vendor(r['Description'])[:20]:<20} "
         f"{(r['Reference'] or '')[:26]:<26} {r['Amount']:>10} -> {bucket[:34]:<34} {label}")

emit("\n" + "-" * 108)
emit("BUCKET TOTALS:")
for b, n in sorted(buckets.items(), key=lambda x: -x[1]):
    emit(f"   {n:>3}  {b}")
emit("\nITEMS RESOLVED BY THE LEARNED REFINER (DeepSeek tie-breaker -> cached):")
for item, eff, src in fixed:
    emit(f"   {item}  ->  {eff}  [{src}]")
emit("\nLEARNED CACHE (now permanent — next run is deterministic):")
if os.path.exists(LEARN):
    for line in open(LEARN, encoding="utf-8"):
        emit("   " + line.strip())
emit(f"\nVendor mind: {len(mind.by_ckey)} brands (reused from prior run; 0 new enrich if all cached).")
emit(f"DeepSeek this run: {client.calls} calls | {client.tokens_in} in / {client.tokens_out} out | approx ${client.cost_estimate_usd():.5f}")
emit("=" * 108)
out.close()
