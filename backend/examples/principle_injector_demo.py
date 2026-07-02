"""Principle injector — runnable proof that IAS 16 principles DRIVE the decision.

Loads the IAS 16 principle memory, then for each transaction recalls the matching
principle(s) (deterministic, offline) and lets the highest-priority effect drive
the verdict — every matched principle cited. Watch it fix the keyword bug:
'SERVER DELIVERY' is driven to ATTACH by para 16, not mis-booked as a new asset.

    py backend/examples/principle_injector_demo.py
"""
import importlib.util
import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PRINCIPLES = os.path.join(ROOT, "the_mind", "principles", "ias16")
ENGINE = os.path.join(ROOT, "backend", "pepper", "mind", "principle_memory.py")

spec = importlib.util.spec_from_file_location("principle_memory", ENGINE)
pm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pm)

principles = pm.load_principles(PRINCIPLES)

cases = [
    "MK2-9876 SERVER RACK 48U",
    "SERVER DELIVERY & INSTALL",
    "3YR PROSUPPORT WARRANTY",
    "AC REPAIR (Compressor change)",
    "ALEXA FOR BUSINESS (DASH)",
    "DISPOSAL - OLD DELL SERVERS",
    "HERMAN MILLER CHAIRS (x6)",
    "AC UNIT INSTALLATION (Office)",
    "SERVER MEMORY UPGRADE",
    "WAREHOUSE EXTENSION",
    "BOILER REPAIR & SERVICE",
    "OFFICE REFURBISHMENT",
]

print("=" * 72)
print("IAS 16 PRINCIPLE INJECTOR — principles drive the decision (offline)")
print(f"Loaded {len(principles)} principles from the_mind/principles/ias16/")
print("=" * 72)
print("\nManifest (the cheap index — the description IS the index):")
print(pm.manifest(principles))
print("\n" + "-" * 72)
for desc in cases:
    d = pm.decide(desc, principles)
    cites = ", ".join(d["citations"]) or "—"
    print(f"\n{desc}")
    print(f"   -> EFFECT: {d['effect']}   driven by {d['driver'] or '(none)'}")
    print(f"      recalled & cited: {cites}")
    if d["selected"]:
        print(f"      principle: {d['selected'][0].description}")

print("\n" + "=" * 72)
print("Reading the result:")
print("- 'SERVER DELIVERY' -> ATTACH (para 16, priority 70) beats recognition (para 7,")
print("  priority 50): the keyword bug that mis-booked it as an asset is fixed by the rulebook.")
print("- Decisions are vendor-AGNOSTIC: only the item's nature drives them, so 'BT' can")
print("  never tilt a capital item to opex - the vendor never enters the principle match.")
print("- 'AC UNIT INSTALLATION' is the honest hard case (asset-noun + 'installation') ->")
print("  ATTACH offline; the hybrid LLM refine exists precisely to disambiguate these online.")
print("=" * 72)
