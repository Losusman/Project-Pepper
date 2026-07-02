"""Live end-to-end test: bank line -> DeepSeek enrich (once per NEW vendor) ->
vendor mind (relationship ID, cached) -> principle memory decides IFRS treatment.

    py backend/examples/live_vendor_pipeline.py

Reads the API key from "API Key.txt" in the project root. DeepSeek fires once per
NEW vendor; the vendor mesh then serves repeats with NO LLM. Amazon/eBay/AliExpress
are platforms -> the product is taken from the memo (asked from the user when opaque).
"""
import importlib.util
import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, *rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


pm = load("principle_memory", ("backend", "pepper", "mind", "principle_memory.py"))
llm = load("llm_client", ("backend", "pepper", "navigator", "llm_client.py"))
vm = load("vendor_mind", ("backend", "pepper", "mesh", "vendor_mind.py"))

principles = pm.load_principles(os.path.join(ROOT, "the_mind", "principles", "ias16"))
mind = vm.VendorMind(os.path.join(ROOT, "the_mind", "vendor_mind.jsonl"))
client = llm.DeepSeekClient(os.path.join(ROOT, "API Key.txt"))

PLATFORMS = ("amazon", "ebay", "aliexpress", "alibaba")

ENRICH_SYS = ("You classify a vendor for an accounting system. Return STRICT JSON only. "
              "is_platform is true ONLY for marketplaces that resell many third-party "
              "products (Amazon, eBay, AliExpress). Keep every field short.")


def enrich(vendor):
    user = (f'Vendor name from a bank statement: "{vendor}".\n'
            'Return JSON: {"canonical_name": string, "business_type": short string, '
            '"sells": [up to 4 short categories], "is_platform": boolean, '
            '"likely_ifrs": one of "PPE","intangible","expense","inventory","mixed", '
            '"confidence": number between 0 and 1}')
    return client.chat_json(ENRICH_SYS, user, max_tokens=200)


# representative slice of distinct vendors for a cheap live check
feed = [
    ("LENOVO UK",       "THINKPAD SERVER NODE"),
    ("DELL DIRECT",     "LATITUDE 5540 LAPTOP X5"),
    ("LENOVO UK",       "THINKPAD X1 LAPTOP"),            # repeat vendor -> mesh, NO LLM
    ("AMAZON UK",       "ECHO SHOW 15 (x5 AI DEVICES)"),  # platform -> product from memo
    ("SCREWFIX DIRECT", "INDUSTRIAL DEHUMIDIFIER"),
    ("MITIE GROUP",     "AC REPAIR (Compressor change)"),
]

print("=" * 84)
print("LIVE PIPELINE — DeepSeek enrich (once/vendor) -> vendor mind -> principle memory")
print("=" * 84)
for vendor, memo in feed:
    known = mind.get(vendor)
    if known:
        prof, src, rid = known["profile"], "mesh-cached", known["relationship_id"]
    else:
        prof = enrich(vendor)
        rec = mind.register(vendor, prof, source="deepseek:%s" % client.model)
        src, rid = "deepseek", rec["relationship_id"]
    is_platform = bool(prof.get("is_platform")) or vm.VendorMind.signature(vendor).split(" ")[0] in PLATFORMS
    d = pm.decide(memo, principles)   # memo carries the product; platforms resolved from it
    print(f"\n{vendor}   [{src}]   {rid}")
    print(f"   vendor profile: {prof.get('business_type', '?')} | sells {prof.get('sells')} | "
          f"platform={is_platform} | ifrs-hint={prof.get('likely_ifrs')} | conf={prof.get('confidence')}")
    print(f"   txn '{memo}'  ->  {d['effect']}  (driven by {d['driver']}, cites {','.join(d['citations']) or '—'})")

print("\n" + "-" * 84)
print(f"DeepSeek: {client.calls} calls | tokens {client.tokens_in} in / {client.tokens_out} out "
      f"| approx ${client.cost_estimate_usd():.5f}")
print(f"Vendor mind now holds {len(mind.by_sig)} relationship(s); repeat vendors used NO LLM.")
print("=" * 84)
