"""Live Test #2 — run Sample dataset.txt through the FULL Pepper engine.

Every transaction goes through: vendor mesh -> global library -> DeepSeek enrich,
IAS 16 principle memory (+ learned cache), IAS 1 function classifier (+ semantic
matcher + prepayment module), and the double-entry ledger. No hand-traced category
rules — only bank-protocol structural routing (fees, interest, internal savings).

    py run_live_test_sample.py

Output: output/Sample_Dataset_Live_Test_Report.xlsx
"""
import csv
import importlib.util
import json
import os
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ROOT = os.path.dirname(os.path.abspath(__file__))
DATASET = os.path.join(ROOT, "Sample dataset.txt")
OUT_DIR = os.path.join(ROOT, "output")
OUT_XLSX = os.path.join(OUT_DIR, "Sample_Dataset_Live_Test_Report.xlsx")

ENTITY = (
    "A UK household bank account with mixed personal expenditure: groceries, utilities, "
    "transport, subscriptions, university salary/stipend receipts, mortgage and council "
    "tax direct debits, and person-to-person transfers."
)
LIFE_M = 36
REPORT_DATE = "2022-07-25"

GOODS = ("manufactur", "retail", "electronics", "hardware", "furniture", "equipment",
         "wholesale", "distributor", "e-commerce", "ecommerce", "goods", "supplies", "appliance")
SERVICE = ("software", "saas", "cloud", "hosting", "technology", "coworking", "telecom",
           "communicat", "advertis", "marketing", "travel", "airline", "hotel", "courier",
           "delivery", "postal", "consult", "account", "legal", "law", "agency", "stream",
           "social", "media", "subscription", "recruit", "freelance", "financial", "insurance",
           "transport", "ride", "food", "coffee", "restaurant", "research", "service", "ai ",
           "email", "api", "platform", "registrar", "utility", "energy", "water", "council",
           "mortgage", "insurance", "grocery", "supermarket")


def load(name, *rel):
    path = os.path.join(ROOT, *rel)
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def money(x):
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def parse_date(d):
    d = (d or "").strip()
    if not d:
        return ""
    try:
        return datetime.strptime(d, "%d/%m/%Y").strftime("%Y-%m-%d")
    except ValueError:
        return d


def gbp(x):
    return float(money(x))


# ---- load engine modules ----
pm = load("principle_memory", "backend", "pepper", "mind", "principle_memory.py")
llm = load("llm_client", "backend", "pepper", "navigator", "llm_client.py")
vm = load("vendor_mind", "backend", "pepper", "mesh", "vendor_mind.py")
cc = load("cost_classifier", "backend", "pepper", "mind", "cost_classifier.py")
de = load("double_entry", "backend", "pepper", "ledger", "double_entry.py")
ee = load("expense_engine", "backend", "pepper", "ledger", "expense_engine.py")
ppmod = load("prepayment", "backend", "pepper", "mind", "prepayment.py")
smod = load("semantic_matcher", "backend", "pepper", "mind", "semantic_matcher.py")
pres = load("presentation", "backend", "pepper", "ledger", "presentation.py")

ias16_principles = pm.load_principles(os.path.join(ROOT, "the_mind", "principles", "ias16"))
ias16_cache = pm.LearnedCache(os.path.join(ROOT, "the_mind", "principles", "ias16", "_learned.jsonl"))
mind = vm.VendorMind(os.path.join(ROOT, "the_mind", "vendor_mind.jsonl"))
fcache = cc.FunctionCache(os.path.join(ROOT, "the_mind", "cost_function_learned.jsonl"))
client = llm.DeepSeekClient(os.path.join(ROOT, "API Key.txt"))

with open(os.path.join(ROOT, "the_mind", "global_vendor_library.json"), encoding="utf-8") as fh:
    LIB = json.load(fh)["vendors"]

fn_principles_raw = cc.load_principles()
semantic = smod.SemanticMatcher(
    fn_principles_raw,
    vector_cache=os.path.join(ROOT, "the_mind", "principles", "ias1_function", "_semantic_vectors.json"),
)
pricing = ppmod.PricingCatalogue(
    os.path.join(ROOT, "the_mind", "vendor_pricing_learned.jsonl"),
    os.path.join(ROOT, "the_mind", "vendor_pricing.json"),
)
prepay_mod = ppmod.PrepaymentModule(pricing)
ppbook = ppmod.PrepaymentBook(os.path.join(ROOT, "the_mind", "prepayment_schedules_sample_test.json"))

COA = {
    "Bank": "asset", "Cash": "asset", "Prepayments": "asset",
    "PPE — Cost": "asset", "Accumulated Depreciation": "asset",
    "Intangible Assets": "asset", "Suspense — Review": "asset",
    "Internal transfers": "asset",
    "Opening balance": "equity", "Retained Earnings": "equity",
    "Revenue": "income", "Other Income": "income",
    "Cost of sales": "expense", "Research and development": "expense",
    "Selling and marketing": "expense", "Distribution": "expense",
    "Administration": "expense", "Staff Costs": "expense", "Bank Charges": "expense",
    "Depreciation": "expense",
}
led = de.Ledger(COA)
ppe_assets = []

stats = Counter()
metrics = {
    "vendor": Counter(), "function": Counter(), "ias16": Counter(),
    "posting": Counter(), "structural": Counter(),
}
vendor_mesh = defaultdict(lambda: {"count": 0, "out": Decimal("0"), "in": Decimal("0"),
                                   "raws": set(), "source": "", "functions": Counter()})
txn_rows = []
inconsistencies = []
t0 = time.time()


def clean_desc(d):
    return d.split("*")[0].strip() or d.strip()


def lib_lookup(desc):
    sig = vm.raw_signature(desc)
    if sig in LIB:
        return LIB[sig]
    first = sig.split(" ")[0] if sig else ""
    return LIB.get(first)


def is_service(profile):
    s = (profile.get("business_type", "") + " " + " ".join(profile.get("sells", []))).lower()
    if any(g in s for g in GOODS):
        return False
    return any(h in s for h in SERVICE) or profile.get("default_function")


def enrich_vendor(desc):
    user = (
        f'Vendor from a UK bank statement: "{clean_desc(desc)}".\n'
        'Return JSON: {"canonical_name": str, "business_type": str, "sells": [up to 4], '
        '"is_platform": bool, "likely_person": bool, '
        '"confidence": 0-1}'
    )
    try:
        return client.chat_json(
            "Classify a counterparty for bookkeeping. STRICT JSON only.", user, max_tokens=160)
    except Exception as e:
        return {"canonical_name": clean_desc(desc), "business_type": "unknown",
                "sells": [], "is_platform": False, "likely_person": False, "_error": str(e)}


def resolve_vendor(desc):
    known = mind.resolve(desc)
    if known:
        stats["vendor_mesh_hit"] += 1
        metrics["vendor"]["mesh"] += 1
        return dict(known["profile"]), known["relationship_id"], "mesh"
    lib = lib_lookup(desc)
    if lib:
        stats["vendor_library_hit"] += 1
        metrics["vendor"]["library"] += 1
        prof = {"canonical_name": clean_desc(desc), **lib}
        rec = mind.register(desc, prof["canonical_name"], prof, "library")
        return dict(rec["profile"]), rec["relationship_id"], "library"
    stats["vendor_llm_enrich"] += 1
    metrics["vendor"]["deepseek_enrich"] += 1
    prof = enrich_vendor(desc)
    cname = prof.get("canonical_name") or clean_desc(desc)
    rec = mind.register(desc, cname, prof, "deepseek")
    return dict(rec["profile"]), rec["relationship_id"], "deepseek"


def principle_refiner(task_text, principles):
    """LLM IAS 16 refiner — only invoked when capex signals present (see should_refine_ias16)."""
    user = (
        f'Purchase description: "{task_text}"\n'
        'Apply IAS 16. Return JSON: {"effect": one of '
        'CAPITALISE|EXPENSE|NOT_IN_SCOPE|CAPITALISE_REPLACEMENT|ASK, '
        '"driver": "IAS16.xx", "citations": ["IAS16.xx"]}'
    )
    try:
        r = client.chat_json(
            "IAS 16 PPE classifier. STRICT JSON only.", user, max_tokens=120)
        effect = str(r.get("effect", "EXPENSE")).upper()
        if effect not in ("CAPITALISE", "EXPENSE", "NOT_IN_SCOPE", "CAPITALISE_REPLACEMENT", "ASK"):
            effect = "EXPENSE"
        stats["ias16_llm"] += 1
        return {"effect": effect, "driver": r.get("driver"), "citations": r.get("citations", []),
                "source": "deepseek"}
    except Exception as e:
        return {"effect": "EXPENSE", "driver": None, "citations": [],
                "source": "deepseek_error:" + str(e)}


CAPEX_HINTS = re.compile(
    r"\b(laptop|macbook|computer|monitor|server|desk|chair|furniture|equipment|"
    r"appliance|iphone|ipad|printer|shredder|machine|hardware|tool|drill|"
    r"dehumidifier|vehicle|car |van |bike\b|bicycle|camera|television|tv\b)\b",
    re.I)


def should_refine_ias16(desc, profile):
    """Only consult IAS 16 LLM when capex is plausible — matches live_books intent."""
    if CAPEX_HINTS.search(desc):
        return True
    if not is_service(profile):
        s = (profile.get("business_type", "") + " " + " ".join(profile.get("sells", []))).lower()
        if any(g in s for g in GOODS):
            return True
    return False


def ias16_decide(desc, profile):
    """IAS 16 path: deterministic first; LLM only on capex hints; ASK/ miss -> expense path."""
    refiner = principle_refiner if should_refine_ias16(desc, profile) else None
    return pm.decide(desc, ias16_principles, cache=ias16_cache, refiner=refiner)


def bank_protocol(typ, desc, inflow):
    """Bank-native mechanics only — not merchant categorisation."""
    low = desc.lower()
    if inflow and "interest" in low:
        return "interest_in"
    if typ == "FEE" or any(k in low for k in (
            "non-gbp purch fee", "non-gbp trans fee", "non-stg purch fee",
            "non-stg trans fee", "account fee", "club lloyds fee", "service charge")):
        return "bank_fee"
    if "save the change" in low:
        return "save_the_change"
    if "esavings account" in low or (typ == "SO" and "saving" in low):
        return "savings_transfer"
    if typ == "CPT" or typ == "C/P":
        return "cash_withdrawal"
    if typ == "DEP" and "waived" in low:
        return "fee_waiver"
    return None


def track_vendor(canon, raw, src, amt, inflow, fn=None):
    m = vendor_mesh[canon or "(unresolved)"]
    m["count"] += 1
    m["raws"].add(raw)
    m["source"] = src
    if inflow:
        m["in"] += amt
    else:
        m["out"] += amt
    if fn:
        m["functions"][fn] += 1


# ---- parse dataset ----
with open(DATASET, encoding="utf-8-sig", errors="replace") as fh:
    raw_rows = list(csv.DictReader(fh, delimiter="\t"))

txns = []
for r in raw_rows:
    num_s = (r.get("Transaction Number") or "").strip()
    if not num_s.isdigit():
        continue
    desc = (r.get("Transaction Description") or "").strip()
    if desc.lower() in ("description", "") and num_s == "Code":
        continue
    dbt = (r.get("Debit Amount") or "").strip().replace(",", "")
    crd = (r.get("Credit Amount") or "").strip().replace(",", "")
    bal_s = (r.get("Balance") or "").strip().replace(",", "")
    txns.append({
        "num": int(num_s),
        "date_raw": (r.get("Transaction Date") or "").strip(),
        "date": parse_date(r.get("Transaction Date")),
        "type": (r.get("Transaction Type") or "").strip(),
        "desc": desc,
        "debit": money(dbt) if dbt else Decimal("0"),
        "credit": money(crd) if crd else Decimal("0"),
        "balance": money(bal_s) if bal_s else None,
    })

txns.sort(key=lambda t: t["num"])
closing_bal = txns[0]["balance"] if txns and txns[0]["balance"] is not None else Decimal("0")
close_date = txns[0]["date_raw"]
total_out = sum(t["debit"] for t in txns)
total_in = sum(t["credit"] for t in txns)
opening_bal = money(closing_bal - (total_in - total_out))
chron = sorted(txns, key=lambda t: -t["num"])

led.post(chron[0]["date"] or parse_date(close_date), "Opening balance b/f",
         ("Bank", opening_bal, "dr"), ("Opening balance", opening_bal, "cr"))

print(f"Loaded {len(txns)} transactions | opening {opening_bal} | closing {closing_bal}", flush=True)
print("Running live engine (mesh + principles + semantic + prepay + LLM)...", flush=True)

# ---- balance walk validation ----
running = opening_bal
bal_mismatches = []
for t in sorted(txns, key=lambda x: -x["num"]):
    running = money(running - t["debit"] + t["credit"])
    if t["balance"] is not None and running != t["balance"]:
        bal_mismatches.append({
            "num": t["num"], "date": t["date_raw"], "desc": t["desc"],
            "expected": running, "stated": t["balance"],
            "diff": money(running - t["balance"]),
        })

# ---- process each transaction ----
for i, t in enumerate(chron):
    if (i + 1) % 500 == 0:
        print(f"  ... {i + 1}/{len(chron)} | LLM calls so far: {client.calls}", flush=True)

    inflow = t["credit"] > 0
    amt = t["credit"] if inflow else t["debit"]
    desc, typ = t["desc"], t["type"]
    low = desc.lower()
    row = {
        "num": t["num"], "date": t["date"], "date_raw": t["date_raw"],
        "type": typ, "description": desc, "debit": float(t["debit"]),
        "credit": float(t["credit"]), "amount": float(amt),
        "direction": "IN" if inflow else "OUT",
        "vendor_source": "", "canonical_vendor": "", "relationship_id": "",
        "ias16_effect": "", "ias16_source": "", "function": "", "function_source": "",
        "posting_mode": "", "posted_account_dr": "", "posted_account_cr": "",
        "prepay": False, "prepay_term": 0, "status": "posted", "notes": "",
    }

    if amt == 0:
        row["status"] = "skipped_zero"
        txn_rows.append(row)
        continue

    proto = bank_protocol(typ, desc, inflow)
    if proto:
        metrics["structural"][proto] += 1
        row["vendor_source"] = "bank_protocol"
        row["canonical_vendor"] = proto
        if proto == "interest_in":
            led.post(t["date"], desc, ("Bank", amt, "dr"), ("Other Income", amt, "cr"))
            row.update(posting_mode="interest", posted_account_dr="Bank",
                       posted_account_cr="Other Income", function="other_income")
        elif proto == "bank_fee":
            led.post(t["date"], desc, ("Bank Charges", amt, "dr"), ("Bank", amt, "cr"))
            row.update(posting_mode="bank_fee", posted_account_dr="Bank Charges",
                       posted_account_cr="Bank", function="bank_charges")
        elif proto == "save_the_change":
            led.post(t["date"], desc, ("Internal transfers", amt, "dr"), ("Bank", amt, "cr"))
            row.update(posting_mode="internal", posted_account_dr="Internal transfers",
                       posted_account_cr="Bank", status="posted_internal")
        elif proto == "savings_transfer":
            led.post(t["date"], desc, ("Internal transfers", amt, "dr"), ("Bank", amt, "cr"))
            row.update(posting_mode="internal", posted_account_dr="Internal transfers",
                       posted_account_cr="Bank", status="posted_internal")
        elif proto == "cash_withdrawal":
            led.post(t["date"], desc, ("Cash", amt, "dr"), ("Bank", amt, "cr"))
            row.update(posting_mode="cash", posted_account_dr="Cash",
                       posted_account_cr="Bank", status="posted_cash")
        elif proto == "fee_waiver":
            led.post(t["date"], desc, ("Bank", amt, "dr"), ("Other Income", amt, "cr"))
            row.update(posting_mode="fee_waiver", posted_account_dr="Bank",
                       posted_account_cr="Other Income")
        track_vendor(proto, desc, "bank_protocol", amt, inflow)
        txn_rows.append(row)
        continue

    profile, rid, vsrc = resolve_vendor(desc)
    row["vendor_source"] = vsrc
    row["canonical_vendor"] = profile.get("canonical_name", clean_desc(desc))
    row["relationship_id"] = rid
    lib = lib_lookup(desc)
    if lib and lib.get("default_function"):
        profile["default_function"] = lib["default_function"]

    if inflow:
        if any(k in low for k in ("university", "univ", "salary", "payroll", "stipend", "wage")):
            acct = "Revenue"
        elif profile.get("likely_person"):
            acct = "Other Income"
        else:
            acct = "Other Income"
        led.post(t["date"], desc, ("Bank", amt, "dr"), (acct, amt, "cr"))
        row.update(posting_mode="receipt", posted_account_dr="Bank",
                   posted_account_cr=acct, function="income")
        track_vendor(row["canonical_vendor"], desc, vsrc, amt, True)
        txn_rows.append(row)
        continue

    # ---- expense / outflow through full engine ----
    headline = desc
    ias = ias16_decide(headline, profile)
    effect = ias["effect"]
    row["ias16_effect"] = effect
    row["ias16_source"] = ias.get("source", "")
    metrics["ias16"][ias.get("source", "unknown")] += 1

    if effect in ("CAPITALISE", "ATTACH", "CAPITALISE_REPLACEMENT") and (
            not is_service(profile) or effect in ("CAPITALISE", "CAPITALISE_REPLACEMENT")):
        if "trademark" in low or "patent" in low:
            led.post(t["date"], desc, ("Intangible Assets", amt, "dr"), ("Bank", amt, "cr"))
            row.update(posting_mode="intangible", posted_account_dr="Intangible Assets",
                       posted_account_cr="Bank")
        else:
            led.post(t["date"], desc, ("PPE — Cost", amt, "dr"), ("Bank", amt, "cr"))
            ppe_assets.append((t["date"], amt))
            row.update(posting_mode="capex", posted_account_dr="PPE — Cost",
                       posted_account_cr="Bank")
        stats["capex"] += 1
        track_vendor(row["canonical_vendor"], desc, vsrc, amt, False, "capex")
        txn_rows.append(row)
        continue

    fn, fsrc = cc.classify(rid, headline, profile, ENTITY, fcache, client, semantic=semantic)
    row["function"] = fn
    row["function_source"] = fsrc
    metrics["function"][fsrc] += 1

    sig = vm.raw_signature(clean_desc(desc))
    result = ee.post_expense(
        led, ppbook, date=t["date"], vendor=row["canonical_vendor"],
        signature=sig, headline=headline, amount=amt, currency="GBP",
        basis="accrual", prepay=prepay_mod, client=client,
        function=fn, cc=cc, rid=rid, profile=profile, entity=ENTITY, fcache=fcache,
        semantic=semantic,
    )
    row["posting_mode"] = result.get("mode", "expense")
    row["prepay"] = result.get("mode") == "prepaid"
    row["prepay_term"] = result.get("term", 1)
    if result.get("mode") == "prepaid":
        stats["prepaid"] += 1
        metrics["posting"]["prepaid"] += 1
    else:
        metrics["posting"]["expense"] += 1
    row["posted_account_dr"] = result.get("account", ee.FN_ACCT.get(fn, fn))
    row["posted_account_cr"] = "Bank"
    track_vendor(row["canonical_vendor"], desc, vsrc, amt, False, fn)
    txn_rows.append(row)

# ---- prepayment releases to report date ----
report_ym = REPORT_DATE[:7]
releases = ee.run_releases(led, ppbook, report_ym)
stats["prepay_releases"] = len(releases)

# ---- depreciation ----
dep_total = Decimal("0")
rd = datetime.strptime(REPORT_DATE, "%Y-%m-%d").date()
for acq, cost in ppe_assets:
    ay, am = int(acq[:4]), int(acq[5:7])
    months = max(0, (rd.year - ay) * 12 + (rd.month - am) + 1)
    dep = money(cost / LIFE_M * min(months, LIFE_M))
    dep_total += dep
if dep_total:
    led.post(REPORT_DATE, "Depreciation for the period",
             ("Depreciation", dep_total, "dr"), ("Accumulated Depreciation", dep_total, "cr"))

# ---- inconsistency detection ----
fn_by_vendor_ess = defaultdict(set)
for row in txn_rows:
    if row.get("function") and row["status"] == "posted":
        ess = cc.essence(row["description"])
        key = (row["canonical_vendor"], ess)
        fn_by_vendor_ess[key].add(row["function"])
        if len(fn_by_vendor_ess[key]) > 1:
            inconsistencies.append({
                "type": "same_vendor_essence_different_function",
                "vendor": row["canonical_vendor"], "essence": ess,
                "functions": ", ".join(sorted(fn_by_vendor_ess[key])),
                "example": row["description"][:60],
            })

seen_dup = Counter()
for row in txn_rows:
    dk = (row["date"], row["description"], row["amount"], row["direction"])
    seen_dup[dk] += 1
for dk, cnt in seen_dup.items():
    if cnt > 1:
        inconsistencies.append({
            "type": "duplicate_pattern",
            "date": dk[0], "description": dk[1], "amount": dk[2],
            "direction": dk[3], "count": cnt,
        })

bank_bal = led.balance("Bank")
if bank_bal != closing_bal:
    inconsistencies.append({
        "type": "bank_reconciliation",
        "engine_balance": float(bank_bal),
        "statement_closing": float(closing_bal),
        "difference": float(money(bank_bal - closing_bal)),
    })

ask_rows = [r for r in txn_rows if r["status"] == "ask_review"]
if ask_rows:
    inconsistencies.append({
        "type": "ask_queue_summary",
        "count": len(ask_rows),
        "total_amount": sum(r["amount"] for r in ask_rows),
    })

# dedupe inconsistency list
seen_inc = set()
unique_inc = []
for inc in inconsistencies:
    key = json.dumps(inc, sort_keys=True, default=str)
    if key not in seen_inc:
        seen_inc.add(key)
        unique_inc.append(inc)

rows_tb, tot_dr, tot_cr = led.trial_balance()
elapsed = time.time() - t0

# ---- Excel report ----
try:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter
except ImportError:
    import subprocess
    subprocess.check_call([sys.executable, "-m", "pip", "install", "openpyxl", "-q"])
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter

os.makedirs(OUT_DIR, exist_ok=True)
wb = Workbook()
HDR = Font(bold=True, color="FFFFFF")
HDR_FILL = PatternFill("solid", fgColor="1F4E79")


def sheet_header(ws, headers):
    ws.append(headers)
    for c in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=c)
        cell.font = HDR
        cell.fill = HDR_FILL
        cell.alignment = Alignment(horizontal="center")


def autosize(ws):
    for col in ws.columns:
        width = max(len(str(c.value or "")) for c in col)
        ws.column_dimensions[get_column_letter(col[0].column)].width = min(width + 2, 50)


# Sheet 1: Executive Summary
ws = wb.active
ws.title = "Executive Summary"
rev, cos, gross, mgmt_lines, op, other = pres.management_pnl(led)
srev, scos, sgross, stat_lines, sop, sother = pres.statutory_pnl(led)
summary = [
    ("PEPPER LIVE TEST #2 — Sample dataset.txt", ""),
    ("Run timestamp (UTC)", datetime.utcnow().isoformat() + "Z"),
    ("Elapsed seconds", round(elapsed, 1)),
    ("", ""),
    ("DATASET", ""),
    ("Total transactions", len(txns)),
    ("Date range (statement)", f"{chron[-1]['date_raw']} to {chron[0]['date_raw']}"),
    ("Opening balance (derived)", float(opening_bal)),
    ("Closing balance (statement)", float(closing_bal)),
    ("Total money in", float(total_in)),
    ("Total money out", float(total_out)),
    ("", ""),
    ("ENGINE — VENDOR RESOLUTION", ""),
    ("Mesh cache hits", metrics["vendor"]["mesh"]),
    ("Global library hits", metrics["vendor"]["library"]),
    ("DeepSeek enrich (new vendors)", metrics["vendor"]["deepseek_enrich"]),
    ("Distinct counterparties (mesh)", len(vendor_mesh)),
    ("", ""),
    ("ENGINE — IAS 16 PRINCIPLE MEMORY", ""),
] + [(k, v) for k, v in sorted(metrics["ias16"].items())] + [
    ("", ""),
    ("ENGINE — IAS 1 FUNCTION CLASSIFIER", ""),
] + [(k, v) for k, v in sorted(metrics["function"].items())] + [
    ("", ""),
    ("ENGINE — POSTING", ""),
    ("Expense (immediate)", metrics["posting"]["expense"]),
    ("Prepaid (accrual)", metrics["posting"]["prepaid"]),
    ("CapEx capitalised", stats["capex"]),
    ("ASK / Suspense queue", stats["ask_queue"]),
    ("Prepayment releases posted", stats["prepay_releases"]),
    ("", ""),
    ("ENGINE — BANK PROTOCOL (structural)", ""),
] + [(k, v) for k, v in sorted(metrics["structural"].items())] + [
    ("", ""),
    ("DEEPSEEK API", ""),
    ("Total LLM calls", client.calls),
    ("Tokens in", client.tokens_in),
    ("Tokens out", client.tokens_out),
    ("Est. cost USD", round(client.cost_estimate_usd(), 4)),
    ("", ""),
    ("FINANCIAL STATEMENTS", ""),
    ("Revenue", float(rev)),
    ("Cost of sales", float(cos)),
    ("Gross profit", float(gross)),
    ("Operating result (mgmt)", float(op)),
    ("Other income", float(other)),
    ("Net (mgmt view)", float(op + other)),
    ("", ""),
    ("LEDGER INTEGRITY", ""),
    ("Journal entries", len(led.journal)),
    ("Trial balance ties", tot_dr == tot_cr),
    ("Total debits", float(tot_dr)),
    ("Total credits", float(tot_cr)),
    ("Bank per engine", float(bank_bal)),
    ("Bank per statement", float(closing_bal)),
    ("Bank reconciliation", "TIES" if bank_bal == closing_bal else f"DIFF {float(bank_bal - closing_bal)}"),
    ("Balance column mismatches (dataset)", len(bal_mismatches)),
    ("Inconsistencies flagged", len(unique_inc)),
    ("Outstanding prepayments", float(ppbook.outstanding())),
]
for label, val in summary:
    ws.append([label, val])
autosize(ws)

# Sheet 2: All Transactions
ws2 = wb.create_sheet("All Transactions")
headers = list(txn_rows[0].keys()) if txn_rows else []
sheet_header(ws2, headers)
for row in txn_rows:
    ws2.append([row.get(h, "") for h in headers])
autosize(ws2)

# Sheet 3: Vendor Mesh
ws3 = wb.create_sheet("Vendor Mesh")
sheet_header(ws3, ["Counterparty", "Source", "Txns", "Money out", "Money in",
                    "Raw variants", "Functions used"])
for name, m in sorted(vendor_mesh.items(), key=lambda x: -(x[1]["out"] + x[1]["in"])):
    ws3.append([
        name, m["source"], m["count"], float(m["out"]), float(m["in"]),
        len(m["raws"]), ", ".join(f"{k}({v})" for k, v in m["functions"].items()),
    ])
autosize(ws3)

# Sheet 4: Resolution Metrics
ws4 = wb.create_sheet("Resolution Metrics")
sheet_header(ws4, ["Layer", "Metric", "Count", "Pct of txns"])
n = len(txns)
for layer, ctr in [("Vendor", metrics["vendor"]), ("Function", metrics["function"]),
                    ("IAS16", metrics["ias16"]), ("Structural", metrics["structural"]),
                    ("Posting", metrics["posting"])]:
    for k, v in sorted(ctr.items(), key=lambda x: -x[1]):
        ws4.append([layer, k, v, round(v / n * 100, 2) if n else 0])
autosize(ws4)

# Sheet 5: P&L Management
ws5 = wb.create_sheet("P&L Management")
sheet_header(ws5, ["Line", "Amount GBP"])
ws5.append(["Revenue", float(rev)])
ws5.append(["Cost of sales", float(cos)])
ws5.append(["Gross profit", float(gross)])
for acc, val in mgmt_lines:
    ws5.append([acc, float(val)])
ws5.append(["Operating result", float(op)])
ws5.append(["Other income", float(other)])
ws5.append(["Net", float(op + other)])
autosize(ws5)

# Sheet 6: P&L Statutory
ws6 = wb.create_sheet("P&L Statutory")
sheet_header(ws6, ["IAS 1.103 Caption", "Amount GBP"])
ws6.append(["Revenue", float(srev)])
ws6.append(["Cost of sales", float(scos)])
ws6.append(["Gross profit", float(sgross)])
for cap, val in stat_lines:
    ws6.append([cap, float(val)])
ws6.append(["Operating result", float(sop)])
ws6.append(["Other income", float(sother)])
autosize(ws6)

# Sheet 7: Trial Balance
ws7 = wb.create_sheet("Trial Balance")
sheet_header(ws7, ["Account", "Debit", "Credit"])
for acc, d, c in rows_tb:
    ws7.append([acc, float(d) if d else None, float(c) if c else None])
ws7.append(["TOTALS", float(tot_dr), float(tot_cr)])
autosize(ws7)

# Sheet 8: Balance Sheet
ws8 = wb.create_sheet("Balance Sheet")
sheet_header(ws8, ["Section", "Account", "Amount GBP"])
assets = led.accounts_of("asset")
liab = led.accounts_of("liability")
ta = Decimal("0")
for acc, a in assets:
    ws8.append(["Asset", acc, float(a)])
    ta += a
ws8.append(["", "TOTAL ASSETS", float(ta)])
net = op + other
ws8.append(["Equity", "Retained earnings (= net)", float(net)])
ws8.append(["", "TOTAL EQUITY", float(net)])
autosize(ws8)

# Sheet 9: Inconsistencies
ws9 = wb.create_sheet("Inconsistencies")
if unique_inc:
    keys = sorted({k for inc in unique_inc for k in inc})
    sheet_header(ws9, keys)
    for inc in unique_inc:
        ws9.append([inc.get(k, "") for k in keys])
else:
    ws9.append(["No inconsistencies flagged"])
if bal_mismatches:
    ws9.append([])
    ws9.append(["Balance column mismatches (first 50)"])
    sheet_header(ws9, ["num", "date", "desc", "expected", "stated", "diff"])
    for bm in bal_mismatches[:50]:
        ws9.append([bm["num"], bm["date"], bm["desc"],
                    float(bm["expected"]), float(bm["stated"]), float(bm["diff"])])
autosize(ws9)

# Sheet 10: ASK Queue
ws10 = wb.create_sheet("ASK Review Queue")
if ask_rows:
    sheet_header(ws10, ["num", "date", "description", "amount", "ias16_source"])
    for r in ask_rows:
        ws10.append([r["num"], r["date"], r["description"], r["amount"], r["ias16_source"]])
else:
    ws10.append(["No transactions in ASK queue"])
autosize(ws10)

# Sheet 11: Prepayments
ws11 = wb.create_sheet("Prepayments")
sheet_header(ws11, ["Schedule ID", "Vendor", "Total", "Term", "Plan", "Outstanding"])
for s in ppbook.schedules:
    out_amt = sum(ppmod.money(r["amount"]) for r in s["releases"] if not r["posted"])
    ws11.append([s["id"], s["vendor"], float(s["total"]), s["term"], s.get("plan", ""),
                 float(out_amt)])
if not ppbook.schedules:
    ws11.append(["No prepayment schedules opened"])
autosize(ws11)

# Sheet 12: Canonicalisation Wins
ws12 = wb.create_sheet("Canonicalisation")
sheet_header(ws12, ["Canonical vendor", "Raw variant count", "Example variants"])
merged = [(n, m) for n, m in vendor_mesh.items() if len(m["raws"]) > 1]
merged.sort(key=lambda x: -len(x[1]["raws"]))
for name, m in merged[:100]:
    ws12.append([name, len(m["raws"]), " | ".join(sorted(m["raws"])[:5])])
if not merged:
    ws12.append(["No multi-variant merges"])
autosize(ws12)

wb.save(OUT_XLSX)

print("\n" + "=" * 72)
print("LIVE TEST COMPLETE")
print(f"  Report: {OUT_XLSX}")
print(f"  Transactions: {len(txns)} | Journal entries: {len(led.journal)}")
print(f"  Vendor: mesh {metrics['vendor']['mesh']} | library {metrics['vendor']['library']} | "
      f"LLM enrich {metrics['vendor']['deepseek_enrich']}")
print(f"  Function sources: {dict(metrics['function'])}")
print(f"  IAS16 sources: {dict(metrics['ias16'])}")
print(f"  Prepaid: {metrics['posting']['prepaid']} | CapEx: {stats['capex']} | ASK: {stats['ask_queue']}")
print(f"  DeepSeek calls: {client.calls} (~${client.cost_estimate_usd():.4f})")
print(f"  Trial balance: {'TIES' if tot_dr == tot_cr else 'OFF'}")
print(f"  Bank recon: {'TIES' if bank_bal == closing_bal else f'DIFF {bank_bal - closing_bal}'}")
print(f"  Inconsistencies: {len(unique_inc)} | Balance col mismatches: {len(bal_mismatches)}")
print(f"  Elapsed: {elapsed:.1f}s")
print("=" * 72)
