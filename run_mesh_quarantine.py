"""Slice 3 cleanup — quarantine non-merchant records from the vendor mesh.

FER stops NEW pollution (only MERCHANT_PURCHASE events reach the mesh); this pass
tombstones the pollution of the past: people, bank fees, ATM notes, savings sweeps and
other rail noise that was registered as a "vendor" before FER existed. Tombstones are
append-only — history is kept, the record just stops being served.

    py run_mesh_quarantine.py            report only
    py run_mesh_quarantine.py --apply    write the tombstones
"""
import re
import sys
import importlib.util
import os

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
from backend.pepper.mesh import vendor_mind as vm  # noqa: E402

# rail noise that should never have been a counterparty at all
_NOISE = re.compile(
    r"^(save (the )?change|round ?up)$|"
    r"\b(non ?gbp|purch fee|trans fee|charge|charges|commission|interest|overdraft|o d usage)\b|"
    r"^(lnk|atm|cashpoint|cash (wdl|withdrawal))\b|"
    r"^(fee|fees)$", re.I)

mind = vm.VendorMind(os.path.join(ROOT, "the_mind", "vendor_mind.jsonl"))
apply = "--apply" in sys.argv

todo = []
for ckey, rec in sorted(mind.by_ckey.items()):
    name = rec.get("canonical_name", "") or ckey
    btype = ((rec.get("profile") or {}).get("business_type") or "").lower()
    enriched = btype not in ("", "unknown", "individual")
    if (vm.looks_personal(name) or vm.looks_personal(name.upper())) and not enriched:
        todo.append((ckey, "person — never a merchant (GDPR: name stays local)"))
    elif _NOISE.search(ckey) or _NOISE.search(name):
        todo.append((ckey, "rail noise — fee/transfer/ATM note, not a counterparty"))

print("mesh: %d vendors, %d aliases | candidates to quarantine: %d"
      % (len(mind.by_ckey), len(mind.alias), len(todo)))
for ckey, reason in todo:
    print("  %-34s %s" % (ckey, reason))
    if apply:
        mind.quarantine(ckey, reason)
if apply:
    print("APPLIED — %d tombstones written; %d vendors remain served"
          % (len(todo), len(mind.by_ckey)))
else:
    print("dry run — pass --apply to write tombstones")
