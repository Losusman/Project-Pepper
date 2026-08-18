"""THE LIVE PIPELINE — every component, wired into one self-auditing pass.

PATH 1 (invoices)   captured invoice -> OPEN payable on the counterparty node (accrual)
bank line
  -> structural routing (funding / revenue / payroll / fee / FX)
  -> vendor resolve   : mesh -> global library -> DeepSeek      (Navigator = facts only)
  -> PREDICTIVE LEARNER captures every (raw -> facts) pair       (Day-0 training corpus)
  PATH 2 (settlement) -> matches an OPEN payable -> settle (Dr Payables / Cr Bank)
                      -> no match -> IAS 16 capitalise / prepayment / CASH-TO-GHOST
  -> classify (keyword PRINCIPLES -> SEMANTIC -> essence -> library -> LLM) + PREPAYMENT
  -> period end       : release prepayments, run depreciation
  -> SELF-AUDIT       : subledger control == GL Trade payables, or hard exception
  -> statements       : Trial Balance, P&L (mgmt + IAS 1 statutory), Balance Sheet

No sample CSV present, so inline invoices + statement drive it; real feeds drop straight in.

    py backend/examples/live_pipeline.py
"""
import importlib.util
import json
import os
import sys
import tempfile
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def load(name, *rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, *rel))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


pm = load("principle_memory", "backend", "pepper", "mind", "principle_memory.py")
llm = load("llm_client", "backend", "pepper", "navigator", "llm_client.py")
vm = load("vendor_mind", "backend", "pepper", "mesh", "vendor_mind.py")
pl = load("predictive_learner", "backend", "pepper", "navigator", "predictive_learner.py")
cc = load("cost_classifier", "backend", "pepper", "mind", "cost_classifier.py")
sm = load("semantic_matcher", "backend", "pepper", "mind", "semantic_matcher.py")
pp = load("prepayment", "backend", "pepper", "mind", "prepayment.py")
ee = load("expense_engine", "backend", "pepper", "ledger", "expense_engine.py")
de = load("double_entry", "backend", "pepper", "ledger", "double_entry.py")
pr = load("presentation", "backend", "pepper", "ledger", "presentation.py")
sl = load("subledger", "backend", "pepper", "ledger", "subledger.py")
ias1 = load("ias1", "backend", "pepper", "ledger", "ias1.py")
ck = load("cognitive", "backend", "pepper", "cognitive", "kernel.py")

ENTITY = "ABC Company, an AI/SaaS startup delivering software online as subscriptions; no physical inventory."
REPORT = date(2026, 3, 31)
LIFE_M = 36
TM = os.path.join(ROOT, "the_mind")
TMP = tempfile.mkdtemp()   # clean, self-contained run; in production this state persists under the_mind/

ias16 = pm.load_principles(os.path.join(TM, "principles", "ias16"))
mind = vm.VendorMind(os.path.join(TMP, "vendor_mind.jsonl"))
learner = pl.PredictiveLearner(os.path.join(TMP, "navigation_log.jsonl"), os.path.join(TMP, "vendor_model.json"))
fcache = cc.FunctionCache(os.path.join(TMP, "cost_function_learned.jsonl"))
client = llm.DeepSeekClient(os.path.join(ROOT, "API Key.txt"))
catalogue = pp.PricingCatalogue(os.path.join(TMP, "vendor_pricing_learned.jsonl"), os.path.join(TM, "vendor_pricing.json"))
prepay = pp.PrepaymentModule(catalogue)
ppbook = pp.PrepaymentBook(os.path.join(TMP, "prepayment_book.json"))
sub = sl.CounterpartySubledger(os.path.join(TMP, "subledger.json"))
with open(os.path.join(TM, "global_vendor_library.json"), encoding="utf-8") as fh:
    LIB = json.load(fh)["vendors"]

OPENAI_KEY = os.path.join(ROOT, "Open AI Key.txt")
try:
    matcher = sm.from_openai(cc.load_principles(), OPENAI_KEY, vector_cache=os.path.join(TM, "rule_vectors_openai.json"))
    EMB = "openai text-embedding-3-small"
except Exception:
    matcher = sm.SemanticMatcher(cc.load_principles(), sm.HashingEmbedder())
    EMB = "hashing (no key)"

COA = {
    "Bank": "asset", "PPE": "asset", "Accumulated depreciation": "asset",
    "Intangible assets": "asset", "Prepayments": "asset",
    "Trade payables": "liability",
    "Owner's funding": "equity", "Retained earnings": "equity",
    "Revenue": "income", "Other Income": "income",
    "Cost of sales": "expense", "Research and development": "expense",
    "Selling and marketing": "expense", "Distribution": "expense", "Administration": "expense",
    "Staff costs": "expense", "Bank charges": "expense", "Depreciation": "expense",
}
led = de.Ledger(COA)
ppe, skipped, srcs, shadow = [], [], {}, []
clerk = ck.ParsingClerk(client=None)   # deterministic shadow — no API in the comparison

GOODS = ("manufactur", "retail", "electronics", "hardware", "furniture", "equipment",
         "wholesale", "distributor", "goods", "appliance", "computer")
SERVICE = ("software", "saas", "cloud", "hosting", "technology", "coworking", "telecom",
           "advertis", "marketing", "consult", "account", "legal", "agency", "subscription",
           "recruit", "insurance", "research", "service", "api", "platform", "analytics")


def money(x):
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def is_service(p):
    s = " ".join([p.get("business_type") or "", " ".join(p.get("sells") or [])]).lower()
    return False if any(g in s for g in GOODS) else any(h in s for h in SERVICE)


def clean(d):
    return d.split("*")[0].strip() or d.strip()


def cp_id(desc, profile=None):
    base = (profile or {}).get("canonical_name") or clean(desc)
    sig = vm.raw_signature(base)
    return (sig.split(" ")[0] if sig else "") or "unknown"


def lib_lookup(desc):
    sig = vm.raw_signature(desc)
    return LIB.get(sig) or LIB.get(sig.split(" ")[0] if sig else "")


def resolve(desc):
    k = mind.resolve(desc)
    if k:
        return dict(k["profile"]), k["relationship_id"], "mesh"
    lib = lib_lookup(desc)
    if lib:
        prof = {"canonical_name": clean(desc), **lib}
        r = mind.register(desc, prof["canonical_name"], prof, "library")
        return dict(r["profile"]), r["relationship_id"], "library"
    try:
        prof = client.chat_json("Classify a vendor. STRICT JSON only.",
                                f'Vendor: "{clean(desc)}". JSON: {{"canonical_name": brand, '
                                '"business_type": short, "sells": [..]}}', 140)
    except Exception:
        prof = {"canonical_name": clean(desc), "business_type": "unknown", "sells": []}
    r = mind.register(desc, prof.get("canonical_name") or clean(desc), prof, "deepseek")
    return dict(r["profile"]), r["relationship_id"], "deepseek"


# PATH 1 — captured invoices (cp, vendor, description, gross, invoice_no, invoice_date, due_date)
INVOICES = [
    ("landlord", "Landlord Ltd", "quarterly office rent", 1200, "RENT-Q1", "2026-01-03", "2026-02-01"),
    ("devtools", "DevTools Ltd", "software development tooling february", 480, "DEV-12", "2026-01-20", "2026-03-10"),
]
# Type, date, description, reference, amount (+ in, - out)
STATEMENT = [
    ("TOPUP",    "2026-01-02", "Owner funding",        "founder capital",                       25000),
    ("TRANSFER", "2026-01-05", "Stripe payout",        "stripe payout jan",                      4800),
    ("CARD",     "2026-01-06", "AWS",                  "aws cloud hosting jan",                   -820),
    ("CARD",     "2026-01-07", "Xero",                 "xero accounting subscription",            -39),
    ("CARD",     "2026-01-08", "Microsoft 365 Annual", "microsoft 365 business annual prepaid",  -132),
    ("CARD",     "2026-01-09", "DPD",                  "dpd next-day courier delivery",           -45),
    ("CARD",     "2026-01-10", "Apple Store",          "MacBook Pro 14 M4",                      -2099),
    ("CARD",     "2026-01-12", "ZYX Analytics Ltd",    "monthly product analytics platform",     -300),
    ("CARD",     "2026-01-14", "Northwind Agency",     "campaign to bring in new buyers",        -500),
    ("TRANSFER", "2026-01-28", "Landlord Ltd",         "DD RENT-Q1 landlord ltd",               -1200),
    ("EXCHANGE", "2026-01-15", "FX USD",               "usd conversion",                         -200),
    ("FEE",      "2026-01-20", "Revolut",              "monthly account fee",                      -5),
    ("CARD",     "2026-01-25", "Payroll",              "salary january",                        -3000),
]

print("=" * 92)
print("ABC COMPANY — LIVE PIPELINE  (semantic: %s)" % EMB)
print("=" * 92)
print("\nPATH 1 — CAPTURED INVOICES open payables (accrual, before the bank pays)")
for cp, vendor, desc, gross, inv_no, inv_date, due in INVOICES:
    fn, _ = cc.classify(cp, desc, {"canonical_name": vendor}, ENTITY, fcache, None, semantic=matcher)
    sub.open_invoice(led, counterparty_id=cp, account=ee.FN_ACCT[fn], gross=money(gross),
                     ifrs_classification="IAS_1_103", created_by_rule="IAS 1.103 / IAS 1.27 accrual",
                     invoice_no=inv_no, invoice_date=inv_date, due_date=due)
    print(f"  {vendor:<16} {inv_no:<9} {money(gross)}  -> OPEN payable  (Dr {ee.FN_ACCT[fn]} / Cr Trade payables)")

print("\nPATH 2 — BANK FEED  (settle a matched invoice, else IAS 16 / prepay / cash-to-ghost)")
for i, (typ, dt, desc, ref, amount) in enumerate(STATEMENT):
    low = (desc + " " + ref).lower()
    amt = money(abs(amount))
    if typ == "TOPUP":
        led.post(dt, ref, ("Bank", amt, "dr"),
                 ("Other Income" if "interest" in low else "Owner's funding", amt, "cr"))
        print(f"  {desc:<22} funding/income          -> Owner's funding   {amt}")
        continue
    if typ == "TRANSFER" and "stripe" in low:
        led.post(dt, "Stripe payout", ("Bank", amt, "dr"), ("Revenue", amt, "cr"))
        print(f"  {desc:<22} revenue                 -> Revenue           {amt}")
        continue
    if "salary" in low or "payroll" in low:
        led.post(dt, desc, ("Staff costs", amt, "dr"), ("Bank", amt, "cr"))
        print(f"  {desc:<22} payroll                 -> Staff costs       {amt}")
        continue
    if typ == "FEE":
        led.post(dt, desc, ("Bank charges", amt, "dr"), ("Bank", amt, "cr"))
        print(f"  {desc:<22} bank fee                -> Bank charges      {amt}")
        continue
    if typ == "EXCHANGE" or "savings" in low or "reserve" in low:
        skipped.append(desc)
        print(f"  {desc:<22} FX / internal           -> held back (IAS 21 later)")
        continue
    # ---- purchase: resolve vendor + Day-0 capture ----
    profile, rid, src = resolve(desc)
    srcs[src] = srcs.get(src, 0) + 1
    learner.observe(desc, pl._vendor_key(profile, desc), profile, source=src)
    cp, bid = cp_id(desc, profile), "BANK-%02d" % i
    # ---- PATH 2a: does this settle an OPEN payable? ----
    m = sub.match_open(cp, amt, dt, ref, matcher)
    if m:
        sub.settle(led, m, amt, dt, bid)
        print(f"  {desc:<22} SETTLES {m.invoice_no:<9}      -> Dr Trade payables / Cr Bank  {amt}")
        continue
    # ---- SHADOW: cognitive kernel vs current classifier (observe only, no posting) ----
    kr = ck.reason(clerk.extract(desc, profile, amt))
    krec = next((d for d in kr["decisions"] if d.get("layer") == "recognition"), None)
    ktag = kr["status"] if kr["status"] != "OK" else \
        (("CAPITALISE " + krec["account"]) if krec and krec["effect"] == "CAPITALISE" else "EXPENSE")
    ccap = (not is_service(profile)
            and pm.decide(ref, ias16)["effect"] in ("CAPITALISE", "ATTACH", "CAPITALISE_REPLACEMENT"))
    shadow.append((desc[:22], "CAPITALISE PPE" if ccap else "EXPENSE", ktag))
    lib = lib_lookup(desc)
    if lib and lib.get("default_function"):
        profile["default_function"] = lib["default_function"]
    # ---- PATH 2b: IAS 16 capitalise ----
    if not is_service(profile) and pm.decide(ref, ias16)["effect"] in ("CAPITALISE", "ATTACH", "CAPITALISE_REPLACEMENT"):
        sub.book_ghost(led, counterparty_id=cp, amount=amt, when=dt, desc=ref, bank_id=bid,
                       account="PPE", ifrs_classification="IAS_16_PPE", created_by_rule="IAS 16.7 recognition")
        ppe.append((dt, amt))
        print(f"  {desc:<22} IAS 16 capitalise [{src:<7}]-> PPE             {amt}")
        continue
    # ---- PATH 2c: prepayment (multi-period plan) ----
    info = prepay.identify(vm.raw_signature(desc), profile.get("canonical_name", desc), amt, "GBP", None)
    if info["prepay"]:
        r = ee.post_expense(led, ppbook, date=dt, vendor=profile.get("canonical_name", desc),
                            signature=vm.raw_signature(desc), headline=ref, amount=amt, currency="GBP",
                            basis="accrual", prepay=prepay, client=None, cc=cc, rid=rid,
                            profile=profile, entity=ENTITY, fcache=fcache, semantic=matcher)
        print(f"  {desc:<22} prepaid {r['term']}mo [{src:<7}]  -> {r['account']:<17}{amt} (={r['monthly']}/mo)")
        continue
    # ---- PATH 2d: cash-to-ghost (card / instant purchase, no invoice) ----
    fn, _ = cc.classify(rid, ref, profile, ENTITY, fcache, None, semantic=matcher)
    sub.book_ghost(led, counterparty_id=cp, amount=amt, when=dt, desc=ref, bank_id=bid,
                   account=ee.FN_ACCT[fn], ifrs_classification="IAS_1_103", created_by_rule="IAS 1.103")
    print(f"  {desc:<22} cash purchase [{src:<7}]   -> {ee.FN_ACCT[fn]:<17}{amt}")

# ---- period end ----
rel = ee.run_releases(led, ppbook, "2026-03")
dep_total = Decimal("0.00")
for acq, cost in ppe:
    months = max(0, (REPORT.year - int(acq[:4])) * 12 + (REPORT.month - int(acq[5:7])) + 1)
    dep_total += money(cost / LIFE_M * min(months, LIFE_M))
if dep_total:
    led.post(str(REPORT), "Depreciation for the period",
             ("Depreciation", dep_total, "dr"), ("Accumulated depreciation", dep_total, "cr"))

# ---- SELF-AUDIT: subledger control must equal the GL to the penny ----
control = sub.assert_ties(led)                                   # raises AssertionError if out of sync


def g(x):
    return f"£{x:,.2f}"


print(f"\n  vendor resolution: " + " | ".join("%s %d" % (k, v) for k, v in srcs.items()) +
      f"  |  DeepSeek calls {client.calls} (~${client.cost_estimate_usd():.4f})")
print(f"  prepayment releases: {len(rel)} | depreciation {g(dep_total)} | learner corpus {learner.log.count()} events")
rf = sub.rollforward()
print(f"  SUBLEDGER roll-forward: invoices raised {g(rf['invoices_raised'])} - payments {g(rf['payments'])}"
      f" = closing {g(rf['closing'])}  (direct purchases {g(rf['direct_purchases_memo'])})")
print(f"  >>> SELF-AUDIT OK: subledger control {g(control)} == GL Trade payables {g(-led.balance('Trade payables'))}")
print(f"  aging @ {REPORT}: " + " | ".join(f"{k} {g(v)}" for k, v in sub.aging(str(REPORT)).items()))

rows, tdr, tcr = led.trial_balance()
print("\nTRIAL BALANCE")
for acc, d, c in rows:
    print(f"  {acc:<26}{(g(d) if d else ''):>13}{(g(c) if c else ''):>13}")
print(f"  {'':-<52}\n  {'TOTALS':<26}{g(tdr):>13}{g(tcr):>13}   {'BALANCES' if tdr == tcr else 'OFF'}")

rev, cos, gross, slines, sop, oth = pr.statutory_pnl(led)
net = sop + oth
print("\nP&L — IAS 1 STATUTORY (by function)")
print(f"  Revenue {g(rev)} | Cost of sales ({g(cos)}) | Gross {g(gross)}")
for c, v in slines:
    print(f"    {c:<34}({g(v)})")
print(f"  Operating profit {g(sop)}  ->  Net profit {g(net)}")

print()
ias1.render(led, REPORT, sub)      # IAS 1 statement of financial position (current/non-current) + note + compliance
print("\nSHADOW — cognitive kernel vs current classifier (observe only, nothing switched):")
agree = 0
for d, ctag, ktag in shadow:
    if ktag.startswith("HALT"):
        mark = "HALT — kernel wants a fact"
    else:
        same = ktag.startswith("CAPITALISE") == ctag.startswith("CAPITALISE")
        agree += 1 if same else 0
        mark = "agree" if same else "DIFFER"
    print(f"    {d:<24} current={ctag:<16} kernel={ktag:<24} [{mark}]")
decided = [s for s in shadow if not s[2].startswith("HALT")]
print(f"    -> recognition (asset vs expense) agrees {agree}/{len(decided)} decided"
      f"  ({len(shadow) - len(decided)} halted for a missing fact)")
print("=" * 92)
