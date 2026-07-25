"""Live Test #3 — the FER Engine vs the real bank statement (openbanktransaction.xlsx).

Ingested through Financial Event Reconstruction: normalize -> reconstruct the EVENT
with evidence -> account (Suspense when unproven). A fresh sandbox tenant is created
so the business books are untouched.

    py run_live_test3.py            OFFLINE (free, deterministic)
    py run_live_test3.py --live     FULL MECHANICS: DeepSeek vendor enrichment +
                                    facets ('which Amazon is what') + heal-on-encounter
                                    + OpenAI semantic matcher + learner shadow

Success criteria (agreed before the run):
  1. ZERO non-merchants enter the vendor mesh (fees, transfers, people, ATM noise)
  2. bank reconciliation ties to the statement to the penny, INCLUDING parked lines
  3. the UNKNOWN/suspense rate is MEASURED (honesty metric, not vanity)

Output: output/Live_Test_3_FER_Report.txt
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
LIVE = "--live" in sys.argv
REPORT_ONLY = "--report-only" in sys.argv      # rebuild the report from the sandbox's
SANDBOX = os.path.join(ROOT, "output", "live_test3_root")   # DURABLE chains, no ingest
DATASET = next((c for c in (os.path.join(ROOT, "data", "openbanktransaction.xlsx"),
                            os.path.join(ROOT, "openbanktransaction.xlsx"))
                if os.path.exists(c)), os.path.join(ROOT, "data", "openbanktransaction.xlsx"))   # test 2's dataset, now xlsx +
                                                           # Location Country, 8.3k rows

if not REPORT_ONLY:
    if os.path.exists(SANDBOX):
        # LEARNED DATA IS AN ASSET (scar: an offline rerun once wiped the live run's
        # 421 enrichments + 251 facets): archive the stores before any wipe
        import time as _t
        arch = os.path.join(ROOT, "output", "archives",
                            "live_test3_" + _t.strftime("%Y%m%d-%H%M%S"))
        os.makedirs(arch, exist_ok=True)
        for rel in ("the_mind/navigation_log.jsonl", "the_mind/vendor_mind.jsonl",
                    "the_mind/cost_function_learned.jsonl",
                    "the_mind/principles/ias16/_learned.jsonl",
                    "the_mind/principles/ias38/_learned.jsonl",
                    "books/decisions.jsonl", "books/events.jsonl"):
            src = os.path.join(SANDBOX, rel)
            if os.path.exists(src):
                shutil.copy(src, os.path.join(arch, rel.replace("/", "__")))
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
from backend.pepper.governance import crypto             # noqa: E402

if LIVE and not REPORT_ONLY:                             # sandbox needs the real keys
    import shutil as _sh
    for kf in ("API Key.txt", "Open AI Key.txt", ".pepper.keys"):
        src = os.path.join(ROOT, kf)
        if os.path.exists(src):
            _sh.copy(src, SANDBOX)

p = Pepper(SANDBOX, use_llm=LIVE and not REPORT_ONLY)
print("mode: %s | LLM client: %s | semantic: %s" % (
    "report-only" if REPORT_ONLY else ("LIVE" if LIVE else "offline"),
    "yes" if p.client else "no", p.semantic), flush=True)
if not REPORT_ONLY:
    p.ingest_statement(DATASET)

# ---- metrics ----
txns, dialect, breaks = norm.normalize_file(DATASET, p.dialects)
total = len(txns)
closing = txns[-1].balance_after
opening = txns[0].balance_after - txns[0].amount
gl_bank = p.ledger.balance("Bank")
tie = gl_bank == (closing - opening)

# event distribution rebuilt from the HASH-CHAINED records (not in-memory counters):
# the durable spine survives any crash — audit-grade reporting
events = Counter()
suspensed = 0
for rec in p.events_log.records() or []:
    name = rec.get("event")
    if not name or name == "RESOLVED":
        continue
    if rec.get("bank_id") in p.suspense:
        events["SUSPENSE(%s)" % name] += 1
        suspensed += 1
    else:
        events[name] += 1
routes = Counter(r.get("route") for r in p.decisions.records() or [])
purchase_routes = {k: routes[k] for k in ("expense", "capitalise", "prepaid", "refund")
                   if routes.get(k)}
rp = os.path.join(SANDBOX, "books", "review.jsonl")
review_flags = sum(1 for l in open(rp, encoding="utf-8") if l.strip()) \
    if os.path.exists(rp) else 0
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

# ---- mechanics: every machine the engine used, with counts ----
mesh_src = Counter((r.get("source") or "?").split("-")[0] for r in p.mind.by_ckey.values())
facets_n = sum(len((r.get("profile") or {}).get("facets") or {}) for r in p.mind.by_ckey.values())
facet_ex = [(ck, f) for ck, r in p.mind.by_ckey.items()
            for f in ((r.get("profile") or {}).get("facets") or {})][:8]
fc_src = Counter((r.get("source") or "?") for r in p.fcache.by_key.values())
rep = p.learner.report()
enriched = sum(1 for r in p.mind.by_ckey.values() if not p._unenriched(r.get("profile")))

mech = ["0. MECHANICS — what the engine actually used",
        "   mode: %s" % ("LIVE, report rebuilt from the hash chains" if REPORT_ONLY
                         else ("LIVE (full API mechanics)" if LIVE else "offline (0 API calls)"))]
if p.client is not None and p.client.calls:
    mech.append("   DeepSeek: %d calls | %d in / %d out tokens | $%.4f"
                % (p.client.calls, p.client.tokens_in, p.client.tokens_out,
                   p.client.cost_estimate_usd()))
else:
    nav = Counter((r.get("source") or "?") for r in p.learner.log.replay())
    heals = sum(1 for r in p.mind.by_ckey.values()
                if str(r.get("source", "")).startswith("deepseek-heal"))
    ias16_llm = sum(1 for r in p.ias16_cache.by_sig.values()
                    if str(r.get("source", "")).startswith("deepseek"))
    api_est = nav.get("api", 0) + nav.get("api_shadow", 0) + facets_n + heals \
        + fc_src.get("deepseek", 0) + ias16_llm
    mech.append("   DeepSeek calls (reconstructed from the durable logs): ~%d (~$%.2f est)"
                % (api_est, api_est * 0.00013))
    mech.append("   breakdown: vendor enrich %d | facets %d | heals %d | function "
                "classify %d | IAS 16 refine %d"
                % (nav.get("api", 0) + nav.get("api_shadow", 0), facets_n, heals,
                   fc_src.get("deepseek", 0), ias16_llm))
mech.append("   review flags raised: %d" % review_flags)
emb = getattr(p.matcher.embedder, "calls", None)
mech.append("   semantic matcher: %s%s" % (p.semantic,
            (" (%d embedding calls)" % emb) if emb is not None else ""))
mech.append("   vendor mesh: %d vendors (%d enriched, %d facets e.g. %s)"
            % (len(p.mind.by_ckey), enriched, facets_n,
               ", ".join("%s/%s" % x for x in facet_ex[:4]) or "-"))
mech.append("   mesh sources: %s" % dict(mesh_src))
mech.append("   context enrichment failures: %d (visible, never silent)" % p.enrich_failures)
mech.append("   function cache: %d learned slots, by source %s" % (len(p.fcache.by_key), dict(fc_src)))
mech.append("   learner: %d observations, %d vendors, %d trusted (served with no API)"
            % (rep["observations"], rep["vendors"], len(rep["trusted"])))
mech.append("")

out = ["=" * 78,
       "LIVE TEST #3 — FER ENGINE vs %d-row real bank statement%s" % (
           total, " — LIVE MECHANICS RUN" if LIVE else " (offline, 0 API calls)"),
       "=" * 78,
       ""] + mech + [
       "1. RECONCILIATION (books stay complete even while questions are open)",
       "   statement: opening %s -> closing %s (movement %s)" % (opening, closing, closing - opening),
       "   GL Bank per engine: %s  ->  %s" % (gl_bank, "TIES TO THE PENNY" if tie else "OFF"),
       "   source-file balance breaks (torn rows in the FILE): %s" % breaks,
       "",
       "2. EVENT RECONSTRUCTION (%d bank lines -> %d proven-event kinds)" % (total, len(events))]
for name, n in events.most_common():
    out.append("   %-38s %5d  (%4.1f%%)" % (name, n, 100.0 * n / total))
if purchase_routes:
    out.append("   MERCHANT_PURCHASE ladder: " +
               " | ".join("%s %d" % kv for kv in sorted(purchase_routes.items())))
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
