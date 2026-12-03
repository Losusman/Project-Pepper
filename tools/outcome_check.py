"""Where did the money go - per supplier, against the answer key.

    py tools/outcome_check.py <run_dir> <entity_id> [--corpus pro2] [--top 25]

The check that was missing when a hardware company's £2.62m of stock went to
Distribution: not "did the run error" or "do the accounts tie", but "for the largest
counterparties, what did Pepper book, and is that what the company's truth says?"

Joins every engine decision to its bank row (date, description, amount - the runner's
own join) and that row to the corpus LABELS. Prints one line per (counterparty, true
category), largest first, with what Pepper did, and a verdict:

    OK        Pepper's treatment is compatible with the answer key
    WRONG     it is not (e.g. inventory expensed, VAT capitalised)
    ASKED     Pepper parked it with a question - not wrong, not yet done
    ?         no rule to judge it

Nothing is recomputed; the verdict rules are deliberately few and visible below.
"""
import argparse
import collections
import glob
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORPORA = {"pro2": ("Test data 4 Sep/Pro Test 2 FEED.xlsx", "Test data 4 Sep/Pro Test 2 LABELS.xlsx"),
           "test4": ("Test # 4 30 Sep FEED.xlsx", "Test # 4 30 Sep LABELS.xlsx"),
           "test5": ("Pro Test 5 FEED.xlsx", "Pro Test 5 LABELS.xlsx")}

EXPENSE_HINTS = ("OPEX", "OPEX_CONTRACT_STAFF", "SAAS_SERVICE_EXPENSED", "BANK_CHARGE",
                 "IFRS16_LOW_VALUE", "IAS16_SERVICING_EXPENSED", "COST_OF_SALES_UGC",
                 "IAS38_69_ADVERTISING_EXPENSED", "IAS38_RESEARCH_EXPENSED")
CAPITAL_ROUTES = {"capitalise", "capitalise_intangible"}

INVENTORY_ROUTES = {"inventory_purchase", "inventory_cost"}
ASK_ROUTES_PREFIX = ("ask_", "suspense")


def verdict(hint, category, routes):
    r = set(routes)
    if r and all(x.startswith(ASK_ROUTES_PREFIX) or x in ("suspense_park",) for x in r):
        return "ASKED"
    cat = (category or "").lower()
    if hint == "IAS2_INVENTORY":
        if r & INVENTORY_ROUTES and not (r - INVENTORY_ROUTES - {"ask_supplier_identity",
                                                                 "ask_freight_direction"}):
            return "OK"
        return "WRONG"
    if "vat" in cat or hint.startswith("VAT"):
        return "WRONG" if r & INVENTORY_ROUTES else "OK"
    if hint == "OPEX":
        return "WRONG" if r & (INVENTORY_ROUTES | {"capitalise", "capitalise_intangible"}) \
            else "OK"
    if hint in EXPENSE_HINTS:
        return "WRONG" if r & (INVENTORY_ROUTES | CAPITAL_ROUTES) else "OK"
    if hint == "INTERNAL_TRANSFER":
        return "OK" if r <= {"transfer", "transfer_in_transit"} else "WRONG"
    if hint in ("IAS16_PPE", "IAS16_PART_REPLACEMENT"):
        return "OK" if "capitalise" in r else "WRONG"
    if hint in ("IAS38_DEVELOPMENT_CAP", "IAS38_PERPETUAL_LICENCE", "IAS38_INDEFINITE_LIFE"):
        return "OK" if "capitalise_intangible" in r else "WRONG"
    if hint == "PREPAYMENT":
        return "OK" if "prepaid" in r else "WRONG"
    if hint in ("IFRS15_REVENUE", "IFRS15_MIXED_SETTLEMENT_SPLIT_ON_STATEMENT"):
        return "OK" if r & {"revenue_payout", "customer_receipt", "revenue"} else "WRONG"
    if hint in ("IFRS9_HP_PRINCIPAL", "IFRS9_HP_INTEREST"):
        return "OK" if r and r <= {"hire_purchase", "hire_purchase_payment",
                                   "hire_purchase_interest"} else "WRONG"
    if hint == "IAS16_SERVICING_EXPENSED":
        return "WRONG" if r & (INVENTORY_ROUTES | CAPITAL_ROUTES) else "OK"
    if hint == "PLATFORM_DEVELOPER_SETTLEMENT":
        return "OK" if r <= {"agency_settlement"} else "WRONG"
    if hint == "IFRS15_REFUND_LIABILITY":
        return "OK" if r <= {"refund_settled"} else "WRONG"
    if hint == "CLIENT_MONEY_HELD":
        return "OK" if r <= {"client_money"} else "WRONG"
    if hint in ("PAYROLL", "TAX_PAYE_NIC"):
        return "OK" if r and r <= {"employee_benefit", "expense", "salary_payment"} \
            else "WRONG"
    if hint == "PAYROLL_UNUSED":
        return "OK" if r & {"salary_payment", "payroll"} else "?"
    if hint == "IAS38_IP_INTANGIBLE":
        return "OK" if "capitalise_intangible" in r else "WRONG"
    return "?"


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir")
    ap.add_argument("entity")
    ap.add_argument("--corpus", default="pro2")
    ap.add_argument("--top", type=int, default=25)
    a = ap.parse_args(argv)
    import openpyxl
    feed_p, lab_p = (os.path.join(ROOT, "Testing Data", x) for x in CORPORA[a.corpus])
    books = os.path.join(a.run_dir, "_root", a.entity, "books")

    lab_wb = openpyxl.load_workbook(lab_p, read_only=True, data_only=True)
    feed_wb = openpyxl.load_workbook(feed_p, read_only=True, data_only=True)
    ent_name = json.load(open(os.path.join(a.run_dir, "entities.json"),
                              encoding="utf-8"))["entities"][a.entity]["name"]
    sheet = ent_name.replace(" Limited", "")
    if sheet not in lab_wb.sheetnames:
        # Pro Test 3 names sheets by a short tag ("SWerk"): find the one holding this company
        for s in lab_wb.sheetnames:
            it = lab_wb[s].iter_rows(values_only=True)
            h = next(it, None) or ()
            first = next(it, None)
            if "company_id" in h and first and first[list(h).index("company_id")] == a.entity:
                sheet = s
                break
    labels = {}
    rows = lab_wb[sheet].iter_rows(values_only=True)
    hdr = {h: i for i, h in enumerate(next(rows))}
    for r in rows:
        if r and r[0]:
            labels[r[0]] = (r[hdr["counterparty"]], r[hdr["category"]], r[hdr["ifrs_hint"]])
    want = {}
    rows = feed_wb[sheet + " BANK"].iter_rows(values_only=True)
    hdr = {h: i for i, h in enumerate(next(rows))}
    for r in rows:
        if r and r[0]:
            k = "%s|%s|%.2f" % (r[hdr["date_posted"]] or r[hdr["date_transacted"]],
                                str(r[hdr["description"]] or "")[:50], -float(r[hdr["amount"]]))
            want[k] = r[0]

    uid_of = {}
    for line in open(os.path.join(books, "events.jsonl"), encoding="utf-8"):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get("bank_id"):
            # a foreign-currency row: the corpus states what the BANK wrote (IAS 21)
            k = "%s|%s|%.2f" % (e.get("date"), str(e.get("desc"))[:50],
                                float(e.get("native_amount") or e.get("amount") or 0))
            if k in want:
                uid_of[e["bank_id"]] = want[k]
    # EVERY ROW THE ENGINE READ, not only those that reached the event chain. Rows
    # settled first - transfers, client money, refunds, agency wires, register-quoted
    # payments - never enter events.jsonl, so joining on it alone made the very rows those
    # settlements handled invisible to this check. The period feeds the runner wrote are
    # re-read with the engine's own normaliser, which gives the same bank_id it assigned.
    sys.path.insert(0, ROOT)
    from backend.pepper.fer import normalizer as norm
    dialects = norm.load_dialects(os.path.join(ROOT, "the_mind", "bank_dialects"))
    for fp in glob.glob(os.path.join(a.run_dir, a.entity, "periods", "*", "feed_*.csv")):
        aid = os.path.basename(fp)[5:-4]
        try:
            txns, _d, _b = norm.normalize_file(fp, dialects, aid)
        except Exception:
            continue
        for t in txns:
            k = "%s|%s|%.2f" % (t.date, str(t.description)[:50], float(t.amount))
            if k in want and t.bank_id not in uid_of:
                uid_of[t.bank_id] = want[k]
    routes = collections.defaultdict(list)
    for line in open(os.path.join(books, "decisions.jsonl"), encoding="utf-8"):
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if d.get("ref") in uid_of and d.get("route"):
            routes[d["ref"]].append(d["route"])
        # a two-legged movement is ONE decision filed under its first leg; the second leg
        # is named in its detail ("[pair <out>/<in>]") and was otherwise "no decision"
        for m in re.finditer(r"\[pair (\w+)/(\w+)\]", str(d.get("detail") or "")):
            for leg in m.groups():
                if leg != d.get("ref") and leg in uid_of and d.get("route"):
                    routes[leg].append(d["route"])

    groups = collections.defaultdict(lambda: {"n": 0, "amount": 0.0, "routes": collections.Counter(),
                                              "bank_ids": []})
    amount_of = {}
    for k, uid in want.items():
        amount_of[uid] = abs(float(k.rsplit("|", 1)[1]))
    for bid, uid in uid_of.items():
        cp, cat, hint = labels.get(uid, ("?", "?", "?"))
        g = groups[(cp, cat, hint)]
        g["n"] += 1
        g["amount"] += amount_of.get(uid, 0)
        for r_ in routes.get(bid) or ["(no decision)"]:
            g["routes"][r_] += 1
        g["bank_ids"].append(bid)

    out = []
    for (cp, cat, hint), g in sorted(groups.items(), key=lambda kv: -kv[1]["amount"]):
        v = verdict(str(hint), str(cat), list(g["routes"]))
        out.append((cp, cat, hint, g, v))
    print("%-26s %-36s %-18s %4s %13s  %-6s %s" % ("counterparty", "true category", "answer key",
                                                  "n", "amount", "verdict", "Pepper did"))
    for cp, cat, hint, g, v in out[:a.top]:
        print("%-26s %-36s %-18s %4d %13s  %-6s %s" % (
            str(cp)[:26], str(cat)[:36], str(hint)[:18], g["n"], "{:,.2f}".format(g["amount"]),
            v, ", ".join("%s x%d" % kv for kv in g["routes"].most_common(4))))
    tally = collections.Counter(v for *_x, v in out)
    wrong = [o for o in out if o[4] == "WRONG"]
    print("\nverdicts:", dict(tally), "| joined rows:", len(uid_of))
    if wrong:
        print("WRONG, largest first:")
        for cp, cat, hint, g, v in wrong[:15]:
            print("  %-26s %-36s %13s  %s" % (str(cp)[:26], str(cat)[:36],
                                              "{:,.2f}".format(g["amount"]),
                                              dict(g["routes"])))
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
