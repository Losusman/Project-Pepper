# -*- coding: utf-8 -*-
"""The dashboard's Export workbook, one per company, for a whole run - full period.

    py tools/export_workbooks.py <run_dir> [--port 8795] [--start 2024-07-01] [--end 2026-07-31]

WHAT THIS IS

The same workbook the Export button in the dashboard produces
(`pepper-<company>-<end>.xlsx`), built from the same six endpoints, with the same sheet
names, the same columns and the same cell rule - but for EVERY company in a run and for
the WHOLE period rather than whatever window the picker was on.

It needs the API serving the run, read-only:

    py backend/pepper/main.py api 8795 --root <run_dir>

The sheet builders are ported line for line from `sheetsFromApi`, `detailSheets` and
`subledgerSheets` in frontend-display/index.html. Nothing is computed here: every figure
is what an endpoint returned, which is the dashboard's own rule ("this page draws, it
never computes").

TWO DELIBERATE DIFFERENCES FROM THE BUTTON, BOTH ABOUT COMPLETENESS

1. ALL MONTHS. `_month_windows` in web/api.py returns `out[-12:]` - a screen-width
   choice - so a 25-month period silently comes back as its last 12. Each month is
   computed independently by `presentation.statutory_pnl_period(start, end)`, so this
   asks for the period in 12-month chunks and stitches them. The figures per month are
   identical to what the dashboard shows for that month.

2. THE WHOLE JOURNAL. The button asks for `limit=5000`. This asks for everything and
   checks `returned == total`, because a journal sheet that stops at 5,000 entries on a
   book of 5,001 is a sheet that looks complete and is not.

(The button's own writer also only knows sixteen column letters, A-P, and writes anything
wider over column A. openpyxl has no such limit, which is what makes 26 columns safe here.)
"""
import argparse
import json
import os
import re
import sys
import urllib.parse
import urllib.request

from openpyxl import Workbook

NUMERIC = re.compile(r"^-?\d+(\.\d+)?$")


def num(v):
    """`num` in the JS: String(v == null ? '' : v)."""
    return "" if v is None else str(v)


def get(base, path, **q):
    url = base + path + "?" + urllib.parse.urlencode(q)
    with urllib.request.urlopen(url, timeout=900) as r:
        return json.loads(r.read().decode("utf-8"))


# ── the builders, ported from frontend-display/index.html ────────────────────

def sheets_from_api(fs):
    out = []
    if fs and fs.get("pnl"):
        p = fs["pnl"]
        rows = [["Caption", "As at " + (fs.get("as_of") or "")]]
        rows.append(["Revenue", num(p.get("revenue"))])
        rows.append(["Cost of sales", num(p.get("cost_of_sales"))])
        rows.append(["Gross profit", num(p.get("gross_profit"))])
        for r in p.get("below_gross") or []:
            rows.append([r.get("caption"), num(r.get("amount"))])
        rows.append(["Operating profit", num(p.get("operating_profit"))])
        rows.append(["Net", num(p.get("net"))])
        out.append(("Profit and loss", rows))
    months = (fs or {}).get("months") or []
    if months:
        head = ["Caption"] + [m.get("month") for m in months]
        caps = [r.get("caption") for r in ((fs.get("pnl") or {}).get("below_gross") or [])]

        def pick(label, f):
            return [label] + [f(m) for m in months]

        rows = [head,
                pick("Revenue", lambda m: num(m.get("revenue"))),
                pick("Cost of sales", lambda m: num(m.get("cost_of_sales"))),
                pick("Gross profit", lambda m: num(m.get("gross_profit")))]
        for c in caps:
            def one(m, c=c):
                hit = [r for r in (m.get("below_gross") or []) if r.get("caption") == c]
                return num(hit[0].get("amount") if hit else None)
            rows.append(pick(c, one))
        rows.append(pick("Operating profit", lambda m: num(m.get("operating_profit"))))
        rows.append(pick("Net", lambda m: num(m.get("net"))))
        out.append(("P and L by month", rows))
    sofp = (fs or {}).get("sofp") or {}
    sections = sofp.get("sections") or ((sofp.get("sofp") or {}).get("sections"))
    if sections:
        rows = [["Section", "Account", "Amount"]]
        for sec in sections:
            for l in sec.get("lines") or []:
                rows.append([sec.get("section") or "", l.get("account") or "",
                             num(l.get("amount"))])
        out.append(("Balance sheet", rows))
    return out


def detail_sheets(journal, taccounts, registers, inbox):
    out = []
    if journal and journal.get("entries"):
        rows = [["Date", "Narrative", "Account", "Debit", "Credit", "Decision", "Standard",
                 "Paragraph", "Entry hash"]]
        for e in journal["entries"]:
            d = e.get("decision") or {}
            for l in e.get("lines") or []:
                rows.append([e.get("date") or "", e.get("narrative") or "",
                             l.get("account") or "",
                             num(l.get("amount")) if l.get("side") == "dr" else "",
                             num(l.get("amount")) if l.get("side") == "cr" else "",
                             e.get("decision_id") or "", d.get("standard") or "",
                             d.get("paragraph") or "", e.get("hash") or ""])
        out.append(("Journal (double entry)", rows))
    if taccounts and taccounts.get("accounts"):
        rows = [["Account", "Family", "Opening", "Movement", "Amount", "Closing", "Ties"]]
        for a in taccounts["accounts"]:
            keys = a.get("order") or list((a.get("movements") or {}).keys())
            if not keys:
                rows.append([a.get("account"), a.get("family") or "", num(a.get("opening")),
                             "", "", num(a.get("closing")), "yes" if a.get("ties") else "NO"])
                continue
            for i, k in enumerate(keys):
                last = i == len(keys) - 1
                rows.append([a.get("account"), a.get("family") or "",
                             "" if i else num(a.get("opening")), k,
                             num((a.get("movements") or {}).get(k)),
                             num(a.get("closing")) if last else "",
                             ("yes" if a.get("ties") else "NO") if last else ""])
        out.append(("T-accounts", rows))
    if registers:
        def flat(items):
            if not items:
                return None
            keys = list(items[0].keys())
            return [keys] + [[num(r.get(k)) for k in keys] for r in items]
        for key, name in (("assets", "Fixed assets"), ("leases", "Leases"),
                          ("schedules", "Schedules")):
            rows = flat(((registers.get(key) or {}).get("items")) or [])
            if rows:
                out.append((name, rows))
    if inbox and inbox.get("items"):
        rows = [["Bank id", "Date", "Description", "Amount", "Material", "Question", "Missing"]]
        for i in inbox["items"]:
            rows.append([i.get("id"), i.get("date") or "", i.get("description") or "",
                         num(i.get("amount")), "yes" if i.get("material") else "no",
                         i.get("question") or "", " | ".join(i.get("missing") or [])])
        out.append(("Pending items", rows))
    return out


def subledger_sheets(sub):
    out = []
    if not sub:
        return out
    for side_key, title in (("payables", "Supplier open items"),
                            ("receivables", "Customer open items")):
        side = sub.get(side_key) or {}
        if not side.get("items"):
            continue
        rows = [["Counterparty", "Invoice", "Invoice date", "Due date", "Days overdue",
                 "Original", "Outstanding", "Account", "Status", "Inception", "Basis",
                 "IFRS class", "Currency"]]
        for i in side["items"]:
            rows.append([i.get("counterparty"), i.get("invoice_no"), i.get("invoice_date"),
                         i.get("due_date"), num(i.get("days_overdue")), num(i.get("original")),
                         num(i.get("outstanding")), i.get("account"), i.get("status"),
                         i.get("inception"), i.get("basis"), i.get("ifrs_classification"),
                         i.get("currency")])
        c = side.get("control") or {}
        rows.append([])
        rows.append(["Subledger control", "", "", "", "", "", num(c.get("subledger"))])
        rows.append([(c.get("gl_account") or "GL") + " balance", "", "", "", "", "",
                     num(c.get("gl"))])
        try:
            diff = float(c.get("subledger") or 0) - float(c.get("gl") or 0)
        except (TypeError, ValueError):
            diff = ""
        rows.append(["Ties" if c.get("ties") else "OUT OF SYNC", "", "", "", "", "",
                     num(round(diff, 2) if diff != "" else "")])
        out.append((title, rows))
        if side.get("by_counterparty"):
            agg = [["Counterparty", "Open items", "Outstanding", "Oldest overdue (days)"]]
            for c2 in side["by_counterparty"]:
                agg.append([c2.get("counterparty"), num(c2.get("items")),
                            num(c2.get("outstanding")), num(c2.get("oldest_days"))])
            out.append(("Suppliers by balance" if side_key == "payables"
                        else "Customers by balance", agg))
        if side.get("aging"):
            ag = [["Bucket", "Outstanding"]]
            for k, v in side["aging"].items():
                ag.append([k, num(v)])
            if side.get("rollforward"):
                ag.append([])
                ag.append(["Roll-forward", ""])
                for k, v in side["rollforward"].items():
                    ag.append([k.replace("_", " "), num(v)])
            out.append(("Aging and roll-forward", ag))
    return out


# ── the writer: the JS cell rule, without its sixteen-column ceiling ─────────

def write(path, sheets):
    wb = Workbook()
    wb.remove(wb.active)
    used = set()
    for name, rows in sheets:
        title = name[:31]
        n = 2
        while title in used:                 # two sides can share a name (aging)
            title = ("%s %d" % (name, n))[:31]
            n += 1
        used.add(title)
        ws = wb.create_sheet(title)
        for ri, r in enumerate(rows):
            out = []
            for v in r:
                raw = "" if v is None else str(v)
                if ri > 0 and raw and NUMERIC.match(raw):
                    out.append(float(raw))
                else:
                    out.append(raw)
            ws.append(out)
        ws.freeze_panes = "A2"
    wb.save(path)


def months_between(start, end):
    y, m = int(start[:4]), int(start[5:7])
    ey, em = int(end[:4]), int(end[5:7])
    out = []
    while (y, m) <= (ey, em):
        out.append((y, m))
        m += 1
        if m > 12:
            y, m = y + 1, 1
    return out


def full_statements(base, eid, start, end):
    """The statements payload for `end`, with `months` covering the WHOLE period.

    Asked in chunks of at most twelve months so the API's `[-12:]` never drops one."""
    import calendar
    final = get(base, "/api/statements", as_of=end, start=start, entity=eid)
    ms = months_between(start, end)
    stitched = []
    for i in range(0, len(ms), 12):
        chunk = ms[i:i + 12]
        (y0, m0), (y1, m1) = chunk[0], chunk[-1]
        c_start = "%04d-%02d-01" % (y0, m0)
        c_end = "%04d-%02d-%02d" % (y1, m1, calendar.monthrange(y1, m1)[1])
        part = get(base, "/api/statements", as_of=c_end, start=c_start, by="month",
                   entity=eid)
        stitched.extend(part.get("months") or [])
    seen, months = set(), []
    for m in stitched:
        if m.get("month") not in seen:
            seen.add(m.get("month"))
            months.append(m)
    want = ["%04d-%02d" % ym for ym in ms]
    got = [m.get("month") for m in months]
    if got != want:
        raise SystemExit("month stitching incomplete for %s: missing %s"
                         % (eid, sorted(set(want) - set(got))))
    final["months"] = months
    return final


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir")
    ap.add_argument("--port", type=int, default=8795)
    ap.add_argument("--start", default="2024-07-01")
    ap.add_argument("--end", default="2026-07-31")
    a = ap.parse_args(argv)
    base = "http://127.0.0.1:%d" % a.port
    out_dir = os.path.join(a.run_dir, "exports")
    os.makedirs(out_dir, exist_ok=True)

    ents = get(base, "/api/entities").get("entities") or []
    for e in ents:
        eid, name = e["entity_id"], e.get("name") or e["entity_id"]
        fs = full_statements(base, eid, a.start, a.end)
        journal = get(base, "/api/journal", limit=1000000, entity=eid)
        if journal.get("returned") != journal.get("total"):
            raise SystemExit("%s: journal returned %s of %s - refusing to write a partial "
                             "sheet" % (eid, journal.get("returned"), journal.get("total")))
        tacc = get(base, "/api/t-accounts", x=1, entity=eid)
        regs = get(base, "/api/registers", x=1, entity=eid)
        inbox = get(base, "/api/inbox", x=1, entity=eid)
        sub = get(base, "/api/subledger", as_of=a.end, entity=eid)
        sheets = (sheets_from_api(fs) + detail_sheets(journal, tacc, regs, inbox)
                  + subledger_sheets(sub))
        co = re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-").lower()
        path = os.path.join(out_dir, "pepper-%s-%s.xlsx" % (co, a.end))
        write(path, sheets)
        print("  %-22s %2d sheets  %2d months  %5d journal entries  %4d pending  -> %s"
              % (name, len(sheets), len(fs["months"]), journal.get("total") or 0,
                 len(inbox.get("items") or []), os.path.basename(path)))
    print("-> %s" % out_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
