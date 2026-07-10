"""Revenue-model test — feeds your data folder into the LIVE ENGINE.

    py run_revenue_test.py <folder> [--offline] [--close YYYY-MM-DD]

FOUNDER'S RULING (2026-07-11): tests run on the LIVE engine — the real root, the
real books, the real mesh/caches learning, real API mechanics. Sandbox testing hid
the context-enricher breakage for weeks; never again. Entries land in the real
chained journal (nothing is ever deleted — corrections are reversals via
`main.py reverse <ref>`).

The folder may contain any mix of:
    contracts*.json      IFRS 15 customer contracts  -> Path 3 five-step engine
    invoices*.json       supplier invoices           -> Path 1 open payables
    *.csv / *.tsv / *.xlsx  bank statements          -> Path 2 FER pipeline

Outputs into the data folder: _revenue_test_report.txt + _transaction_register.csv.
--offline exists only for a free dry pass; the default IS live.
"""
import glob
import json
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

args = [a for a in sys.argv[1:] if not a.startswith("--")]
if not args:
    print(__doc__)
    raise SystemExit(1)
FOLDER = os.path.abspath(args[0])
LIVE = "--offline" not in sys.argv
CLOSE = next((sys.argv[i + 1] for i, a in enumerate(sys.argv) if a == "--close"), None)

from backend.pepper.orchestrator.pipeline import Pepper  # noqa: E402

p = Pepper(ROOT, use_llm=LIVE)
print("LIVE ENGINE — root books | LLM: %s | semantic: %s"
      % ("yes" if p.client else "no", p.semantic), flush=True)

results = []
for f in sorted(glob.glob(os.path.join(FOLDER, "contracts*.json"))):
    r = p.capture_contracts(f)
    results.append(("contracts", os.path.basename(f), r))
    print("contracts %-28s %s" % (os.path.basename(f), r))
for f in sorted(glob.glob(os.path.join(FOLDER, "invoices*.json"))):
    r = p.capture_invoices(f)
    results.append(("invoices", os.path.basename(f), r))
    print("invoices  %-28s %s" % (os.path.basename(f), r))
statements = [f for pat in ("*.csv", "*.tsv", "*.xlsx")
              for f in sorted(glob.glob(os.path.join(FOLDER, pat)))
              if not os.path.basename(f).startswith("_")]
for f in statements:
    r = p.ingest_statement(f)
    results.append(("statement", os.path.basename(f), r))
    print("statement %-28s %s" % (os.path.basename(f), json.dumps(r)))

out = ["=" * 78, "REVENUE MODEL TEST (LIVE ENGINE) — %s" % FOLDER, "=" * 78, ""]
out.append("1. WHAT RAN")
for kind, name, r in results:
    out.append("   %-10s %-30s %s" % (kind, name, json.dumps(r, default=str)))
if p.client:
    out.append("   DeepSeek: %d calls | $%.4f | enrichment failures: %d"
               % (p.client.calls, p.client.cost_estimate_usd(), p.enrich_failures))

out += ["", "2. REVENUE CYCLE BALANCES (live books)"]
for acc in ("Revenue", "Deferred revenue", "Trade receivables", "Processor clearing",
            "Payment processing fees", "Sales returns", "Discounts allowed", "Bank",
            "Suspense"):
    b = p.ledger.balance(acc)
    if b != 0:
        out.append("   %-26s %12s" % (acc, b))
out.append("   deferred-income schedule outstanding: %s" % p.register.outstanding(cr="Revenue"))

out += ["", "3. OPEN QUESTIONS (halts + suspense)"]
for cid, h in list(p.halts.items())[:15]:
    out.append("   HALT %-14s %s" % (cid, h.get("ask", "")[:70]))
open_s = {k: v for k, v in p.suspense.items() if v.get("state") == "open"}
for bid, i in sorted(open_s.items(), key=lambda kv: kv[1]["date"])[:15]:
    out.append("   SUSP %s %10s %-26s %s" % (i["date"], i["amount"], i["desc"][:26], i["ask"][:36]))
if not p.halts and not open_s:
    out.append("   none — every line proven")

out += ["", "4. INVARIANTS (the live books that refuse to lie)"]
for name, ok, detail in p.verify():
    out.append("   %-52s %s  (%s)" % (name, "OK" if ok else "FAIL", detail))

if CLOSE:
    out += ["", "5. CLOSE %s" % CLOSE]
    try:
        r = p.close(CLOSE)
        out.append("   sealed %s — %d schedule legs posted | tsa %s"
                   % (r["seal"][:16], r["legs_posted"], r["tsa"]))
    except AssertionError as e:
        out.append("   BLOCKED (by design): %s" % str(e)[:160])

for f in statements:
    r = p.reconcile(f)
    out += ["", "6. RECONCILIATION PROOF — %s" % os.path.basename(f),
            "   %s" % r["equation"],
            "   %s" % ("PROVED" if r["proved"] else "GAP — bank-side not in books: %d rows %s"
                       % (r["gap"]["bank_side_not_in_books"]["count"],
                          r["gap"]["bank_side_not_in_books"]["amount"]))]

reg = os.path.join(FOLDER, "_transaction_register.csv")
n = p.transaction_register(reg)
out += ["", "register: %s (%d transactions)" % (reg, n)]
report = "\n".join(out)
with open(os.path.join(FOLDER, "_revenue_test_report.txt"), "w", encoding="utf-8") as fh:
    fh.write(report + "\n")
print(report)
