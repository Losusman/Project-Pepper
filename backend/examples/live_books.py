"""Live: from a bank statement to a full set of double-entry books.

Each transaction is classified (recognition + function), posted as a BALANCED
journal entry, depreciation is run on the capitalised assets, and the Trial
Balance, P&L and Balance Sheet are produced FROM the posted ledger.

    py backend/examples/live_books.py
"""
import csv
import importlib.util
import json
import os
import sys
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, *rel))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


pm = load("principle_memory", ("backend", "pepper", "mind", "principle_memory.py"))
llm = load("llm_client", ("backend", "pepper", "navigator", "llm_client.py"))
vm = load("vendor_mind", ("backend", "pepper", "mesh", "vendor_mind.py"))
cc = load("cost_classifier", ("backend", "pepper", "mind", "cost_classifier.py"))
de = load("double_entry", ("backend", "pepper", "ledger", "double_entry.py"))

principles = pm.load_principles(os.path.join(ROOT, "the_mind", "principles", "ias16"))
mind = vm.VendorMind(os.path.join(ROOT, "the_mind", "vendor_mind.jsonl"))
fcache = cc.FunctionCache(os.path.join(ROOT, "the_mind", "cost_function_learned.jsonl"))
client = llm.DeepSeekClient(os.path.join(ROOT, "API Key.txt"))
with open(os.path.join(ROOT, "the_mind", "global_vendor_library.json"), encoding="utf-8") as fh:
    LIB = json.load(fh)["vendors"]

ENTITY = ("ABC Company — an AI/SaaS software startup delivering products online "
          "as subscriptions; no physical inventory.")
REPORT_DATE = date(2026, 3, 31)
LIFE_M = 36                                    # placeholder useful life (months), all PPE

COA = {
    "Bank": "asset", "PPE — Cost": "asset", "Accumulated Depreciation": "asset",
    "Intangible Assets": "asset",
    "Owner's Funding": "equity", "Retained Earnings": "equity",
    "Revenue": "income", "Other Income": "income",
    "Cost of Sales": "expense", "Research & Development": "expense",
    "Sales & Marketing": "expense", "General & Administrative": "expense",
    "Staff Costs": "expense", "Bank Charges": "expense", "Depreciation": "expense",
}
FN_ACCT = {"cost_of_sales": "Cost of Sales", "r_and_d": "Research & Development",
           "sales_marketing": "Sales & Marketing", "g_and_a": "General & Administrative"}
GOODS = ("manufactur", "retail", "electronics", "hardware", "furniture", "equipment",
         "wholesale", "distributor", "e-commerce", "ecommerce", "goods", "supplies", "appliance")
SERVICE = ("software", "saas", "cloud", "hosting", "technology", "coworking", "telecom",
           "communicat", "advertis", "marketing", "travel", "airline", "hotel", "courier",
           "delivery", "postal", "consult", "account", "legal", "law", "agency", "stream",
           "social", "media", "subscription", "recruit", "freelance", "financial", "insurance",
           "transport", "ride", "food", "coffee", "restaurant", "research", "service", "ai ",
           "email", "api", "platform", "registrar")
led = de.Ledger(COA)
ppe = []          # (date, cost) for depreciation
skipped = []


def money(x):
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def is_service(p):
    s = " ".join([p.get("business_type") or "", " ".join(p.get("sells") or [])]).lower()
    return False if any(g in s for g in GOODS) else any(h in s for h in SERVICE)


def clean(d):
    return d.split("*")[0].strip() or d.strip()


def lib_lookup(desc):
    sig = vm.raw_signature(desc)
    return LIB.get(sig) or LIB.get(sig.split(" ")[0] if sig else "")


def resolve(desc):
    k = mind.resolve(desc)
    if k:
        return dict(k["profile"]), k["relationship_id"]
    lib = lib_lookup(desc)
    if lib:
        prof = {"canonical_name": clean(desc), **lib}
        r = mind.register(desc, prof["canonical_name"], prof, "library")
        return dict(r["profile"]), r["relationship_id"]
    user = (f'Vendor: "{clean(desc)}". JSON: {{"canonical_name": brand, "business_type": short, "sells":[..]}}')
    try:
        prof = client.chat_json("Classify a vendor. STRICT JSON only.", user, 140)
    except Exception:
        prof = {"canonical_name": clean(desc), "business_type": "unknown", "sells": []}
    r = mind.register(desc, prof.get("canonical_name") or clean(desc), prof, "deepseek")
    return dict(r["profile"]), r["relationship_id"]


with open(os.path.join(ROOT, "ABC_Company_Revolut_Business_Statement.csv"), encoding="utf-8-sig") as fh:
    rows = list(csv.DictReader(fh))

for r in rows:
    typ, dt = r["Type"], r["Date completed (UTC)"][:10]
    desc, ref = r["Description"], (r["Reference"] or r["Description"])
    low = (desc + " " + ref).lower()
    amt = money(abs(float(r["Amount"] or 0)))
    # ---- structural ----
    if typ == "TOPUP":
        led.post(dt, ref, ("Bank", amt, "dr"),
                 ("Other Income" if "interest" in low else "Owner's Funding", amt, "cr"))
        continue
    if typ == "TRANSFER" and "stripe" in low:
        led.post(dt, "Stripe payout", ("Bank", amt, "dr"), ("Revenue", amt, "cr"))
        continue
    if "salary" in low or "payroll" in low:
        led.post(dt, desc, ("Staff Costs", amt, "dr"), ("Bank", amt, "cr"))
        continue
    if typ == "FEE":
        led.post(dt, desc, ("Bank Charges", amt, "dr"), ("Bank", amt, "cr"))
        continue
    if typ == "EXCHANGE" or "savings" in low or "reserve" in low or "vault" in low \
            or typ == "CARD_REFUND" or "sale of" in low:
        skipped.append((dt, desc, ref, r["Amount"]))      # FX / internal / disposal / refund -> later
        continue
    # ---- purchase ----
    profile, rid = resolve(desc)
    lib = lib_lookup(desc)
    if lib and lib.get("default_function"):
        profile["default_function"] = lib["default_function"]
    if "trademark" in low or "patent" in low:
        led.post(dt, ref, ("Intangible Assets", amt, "dr"), ("Bank", amt, "cr"))
        continue
    if not is_service(profile) and pm.decide(ref, principles)["effect"] in ("CAPITALISE", "ATTACH", "CAPITALISE_REPLACEMENT"):
        led.post(dt, ref, ("PPE — Cost", amt, "dr"), ("Bank", amt, "cr"))
        ppe.append((dt, amt))
        continue
    fn, _ = cc.classify(rid, ref, profile, ENTITY, fcache, client)
    led.post(dt, "%s — %s" % (clean(desc), ref), (FN_ACCT[fn], amt, "dr"), ("Bank", amt, "cr"))

# ---- depreciation to period end ----
dep_total = Decimal("0.00")
for acq, cost in ppe:
    ay, am = int(acq[:4]), int(acq[5:7])
    months = max(0, (REPORT_DATE.year - ay) * 12 + (REPORT_DATE.month - am) + 1)
    dep = money(cost / LIFE_M * min(months, LIFE_M))
    dep_total += dep
if dep_total:
    led.post(str(REPORT_DATE), "Depreciation for the period",
             ("Depreciation", dep_total, "dr"), ("Accumulated Depreciation", dep_total, "cr"))


def gbp(x):
    return f"£{x:,.2f}"


OUT = os.path.join(ROOT, "output_examples", "Books.txt")
out = open(OUT, "w", encoding="utf-8")


def emit(s):
    print(s)
    out.write(s + "\n")
    out.flush()


emit("=" * 78)
emit("ABC COMPANY — DOUBLE-ENTRY BOOKS (from the Revolut statement)")
emit(f"{len(led.journal)} balanced journal entries posted | reporting date {REPORT_DATE}")
emit("=" * 78)
emit("\nSAMPLE JOURNAL ENTRIES")
for dt, narr, lines in (led.journal[1], led.journal[3], next(j for j in led.journal if j[2][0][0] == "PPE — Cost"),
                        led.journal[-1]):
    emit(f"  {dt}  {narr[:46]}")
    for acc, a, side in lines:
        emit(f"        {'Dr' if side == 'dr' else '  Cr'} {acc:<26} {gbp(a):>12}")

rows_tb, tot_dr, tot_cr = led.trial_balance()
emit("\nTRIAL BALANCE")
emit(f"  {'Account':<28}{'Debit':>14}{'Credit':>14}")
for acc, d, c in rows_tb:
    emit(f"  {acc:<28}{(gbp(d) if d else ''):>14}{(gbp(c) if c else ''):>14}")
emit(f"  {'':-<56}")
emit(f"  {'TOTALS':<28}{gbp(tot_dr):>14}{gbp(tot_cr):>14}")
emit(f"  >>> Trial balance {'BALANCES' if tot_dr == tot_cr else 'DOES NOT BALANCE'} (Dr == Cr)")

rev = led.balance("Revenue") * -1
cogs = led.balance("Cost of Sales")
gross = rev - cogs
rd, sm, ga = led.balance("Research & Development"), led.balance("Sales & Marketing"), led.balance("General & Administrative")
staff, fees, dep = led.balance("Staff Costs"), led.balance("Bank Charges"), led.balance("Depreciation")
other_inc = led.balance("Other Income") * -1
opex = rd + sm + ga + staff + fees + dep
net = gross - opex + other_inc
emit("\nPROFIT & LOSS (by function)")
emit(f"  Revenue                         {gbp(rev):>14}")
emit(f"  Cost of sales                   {gbp(-cogs):>14}")
emit(f"  {'GROSS PROFIT':<31}{gbp(gross):>14}   ({gross / rev * 100:.1f}%)")
for label, v in (("Research & development", rd), ("Sales & marketing", sm),
                 ("General & administrative", ga), ("Staff costs", staff),
                 ("Bank charges", fees), ("Depreciation", dep)):
    emit(f"    {label:<29}{gbp(-v):>14}")
emit(f"  Other income                    {gbp(other_inc):>14}")
emit(f"  {'NET PROFIT':<31}{gbp(net):>14}")

assets = led.accounts_of("asset")
liab = led.accounts_of("liability")
funding = led.balance("Owner's Funding") * -1
emit("\nBALANCE SHEET @ %s" % REPORT_DATE)
emit("  Assets")
ta = Decimal("0.00")
for acc, a in assets:
    emit(f"    {acc:<29}{gbp(a):>14}")
    ta += a
emit(f"  {'TOTAL ASSETS':<31}{gbp(ta):>14}")
emit("  Equity")
emit(f"    Owner's funding               {gbp(funding):>14}")
emit(f"    Retained earnings (= net profit){gbp(net):>13}")
te = funding + net
tl = sum((a for _, a in liab), Decimal("0.00"))
emit(f"  {'TOTAL EQUITY + LIABILITIES':<31}{gbp(te + tl):>14}")
emit(f"  >>> Balance sheet {'BALANCES' if ta == te + tl else 'OFF by ' + gbp(ta - (te + tl))} (Assets == Equity + Liabilities)")
emit("\nNote: VAT not split (posted gross); FX / internal transfers / disposals / refund held back")
emit(f"      ({len(skipped)} lines) pending cross-period + multi-currency handling.")
emit("=" * 78)
out.close()
