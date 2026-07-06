"""Live Test #3 — the FER Engine vs the 6,583-row real bank statement.

Same dataset as Live Test #2, but ingested through Financial Event Reconstruction:
normalize -> reconstruct the EVENT with evidence -> account (Suspense when unproven).
Runs fully OFFLINE (use_llm=False): free, deterministic, and every unknown is an honest
finding. A fresh sandbox tenant is created so the business books are untouched.

Success criteria (agreed before the run):
  1. ZERO non-merchants enter the vendor mesh (fees, transfers, people, ATM noise)
  2. bank reconciliation ties to the statement to the penny, INCLUDING parked lines
  3. the UNKNOWN/suspense rate is MEASURED (honesty metric, not vanity)

    py run_live_test3.py     ->  output/Live_Test_3_FER_Report.txt
"""
import json
import os
import shutil
import sys
from collections import Counter
from decimal import Decimal

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

os.environ.setdefault("PEPPER_HMAC_KEY", "live-test-3-sandbox-key")
SANDBOX = os.path.join(ROOT, "output", "live_test3_root")
DATASET = os.path.join(ROOT, "openbanktransaction.xlsx")   # test 2's dataset, now xlsx +
                                                           # Location Country, 8.3k rows

if os.path.exists(SANDBOX):
    shutil.rmtree(SANDBOX)
tm = os.path.join(SANDBOX, "the_mind")
os.makedirs(tm)
for sub in ("bank_dialects", "events", "principles"):
    shutil.copytree(os.path.join(ROOT, "the_mind", sub), os.path.join(tm, sub))
shutil.copy(os.path.join(ROOT, "the_mind", "global_vendor_library.json"), tm)
with open(os.path.join(SANDBOX, "pepper.config.json"), "w", encoding="utf-8") as fh:
    json.dump({"entity": "A UK personal current account (Live Test #3 sandbox).",
               "own_accounts": ["save the change", "round up", "savings pot", "vault"],
               "payout_providers": []}, fh)

from backend.pepper.orchestrator.pipeline import Pepper  # noqa: E402
from backend.pepper.fer import normalizer as norm        # noqa: E402
from backend.pepper.mesh import vendor_mind as vm        # noqa: E402

p = Pepper(SANDBOX, use_llm=False)
summary = p.ingest_statement(DATASET)

# ---- metrics ----
txns, dialect, breaks = norm.normalize_file(DATASET, p.dialects)
total = len(txns)
closing = txns[-1].balance_after
opening = txns[0].balance_after - txns[0].amount
gl_bank = p.ledger.balance("Bank")
tie = gl_bank == (closing - opening)

events = Counter()
suspensed = 0
for k, v in summary.items():
    if k in ("dialect", "review_flags", "source_balance_breaks"):
        continue
    events[k] += v
    if k.startswith("SUSPENSE("):
        suspensed += v
open_items = [i for i in p.suspense.values() if i.get("state") == "open"]
material = [i for i in open_items if abs(Decimal(i["amount"])) >= p.cfg.review_threshold]

lint = p.mind.lint()
bad_mesh = []
for ckey in p.mind.by_ckey:
    if vm.looks_personal(p.mind.by_ckey[ckey].get("canonical_name", "").upper()):
        bad_mesh.append((ckey, "person"))
for pat in ("save", "fee", "lnk", "atm", "round", "interest", "charge"):
    bad_mesh += [(c, pat) for c in p.mind.by_ckey if c.split(" ")[0] == pat]
ok_ev, n_ev, _ = p.events_log.verify()
checks = p.verify()

out = ["=" * 78,
       "LIVE TEST #3 — FER ENGINE vs %d-row real bank statement (offline, 0 API calls)" % total,
       "=" * 78,
       "",
       "1. RECONCILIATION (books stay complete even while questions are open)",
       "   statement: opening %s -> closing %s (movement %s)" % (opening, closing, closing - opening),
       "   GL Bank per engine: %s  ->  %s" % (gl_bank, "TIES TO THE PENNY" if tie else "OFF"),
       "   source-file balance breaks (torn rows in the FILE): %s" % summary.get("source_balance_breaks", 0),
       "",
       "2. EVENT RECONSTRUCTION (%d bank lines -> %d proven-event kinds)" % (total, len(events))]
for name, n in events.most_common():
    out.append("   %-38s %5d  (%4.1f%%)" % (name, n, 100.0 * n / total))
out += ["",
        "   parked in Suspense: %d lines (%.1f%%) — the honesty metric" % (suspensed, 100.0 * suspensed / total),
        "   material parked items (block the close): %d" % len(material),
        "",
        "3. VENDOR MESH HYGIENE (success criterion #1)",
        "   vendors registered: %d | aliases: %d" % (lint["vendors"], lint["aliases"]),
        "   NON-MERCHANTS in the mesh (people/fees/transfers/ATM): %d %s"
        % (len(bad_mesh), "<- ZERO POLLUTION" if not bad_mesh else str(bad_mesh[:6])),
        "",
        "4. CHAINS & INVARIANTS",
        "   event chain (separate spine): %s — %d reconstructions" % ("INTACT" if ok_ev else "BROKEN", n_ev)]
for name, ok, detail in checks:
    out.append("   %-46s %s  (%s)" % (name, "OK" if ok else "FAIL", detail))
out += ["",
        "5. TOP OPEN QUESTIONS (what the engine ASKS instead of guessing)"]
top = sorted(open_items, key=lambda i: -abs(Decimal(i["amount"])))[:12]
for i in top:
    out.append("   %10s  %-11s %-30s %s" % (i["amount"], i["date"], i["desc"][:30], i["ask"][:40]))
out.append("=" * 78)

report = "\n".join(out)
os.makedirs(os.path.join(ROOT, "output"), exist_ok=True)
with open(os.path.join(ROOT, "output", "Live_Test_3_FER_Report.txt"), "w", encoding="utf-8") as fh:
    fh.write(report + "\n")
print(report)
