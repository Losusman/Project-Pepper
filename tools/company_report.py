# -*- coding: utf-8 -*-
"""A presentable Excel report for ONE company in a run - everything, full period.

    py backend/pepper/main.py api 8795 --root <run_dir>        (read-only, in another shell)
    py tools/company_report.py <run_dir> <entity_id> [--port 8795] [--start ..] [--end ..]

The statements, journal, T-accounts, registers and open items come from the SAME
endpoints the dashboard's Export button uses (via tools/export_workbooks.py), for every
month of the period. Parked items, bank events, IFRS coverage and run health are read
straight from the run's books. Nothing is recomputed: every figure is one the engine
wrote or one an endpoint returned.
"""
import argparse
import collections
import importlib.util
import json
import os
import sys
from datetime import datetime

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("ew", os.path.join(HERE, "export_workbooks.py"))
ew = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ew)

# Pepper palette: forest / pepper-green / white / lime / sage
FOREST, PEPPER, LIME, SAGE, INK, GREY = "1F3A2E", "2F6B4F", "DDF3B0", "EEF3EF", "1B1F1D", "6B7570"
WARN, BAD = "FDEBD3", "F9D6D5"
F_TITLE = Font(name="Calibri", size=20, bold=True, color=FOREST)
F_SUB = Font(name="Calibri", size=11, color=GREY, italic=True)
F_H = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
F_SEC = Font(name="Calibri", size=12, bold=True, color=FOREST)
F_BOLD = Font(name="Calibri", size=11, bold=True, color=INK)
F_TILE_L = Font(name="Calibri", size=10, color=GREY)
F_TILE_V = Font(name="Calibri", size=16, bold=True, color=FOREST)
FILL_H = PatternFill("solid", fgColor=FOREST)
FILL_SEC = PatternFill("solid", fgColor=SAGE)
FILL_TOT = PatternFill("solid", fgColor=LIME)
FILL_TILE = PatternFill("solid", fgColor=SAGE)
FILL_WARN = PatternFill("solid", fgColor=WARN)
FILL_BAD = PatternFill("solid", fgColor=BAD)
LINE = Side(style="thin", color="C9D3CC")
B_BOTTOM = Border(bottom=LINE)
B_TOP2 = Border(top=Side(style="thin", color=FOREST), bottom=Side(style="double", color=FOREST))
MONEY = '#,##0.00;[Red](#,##0.00);"-"'
MONEY0 = '#,##0;[Red](#,##0);"-"'
INT = '#,##0'

WHO = {"unidentified": "A person", "named_fact_required": "A person",
       "treatment_unresolved": "A person", "sources_conflict": "A person (urgent)",
       "evidence_below_bar": "A second witness", "recurrence_insufficient": "Time",
       "balance_history_short": "Earlier statement", "provider_unavailable": "Retry",
       "budget_exhausted": "Retry"}
PLAIN = {"unidentified": "Not identified", "named_fact_required": "One fact missing",
         "treatment_unresolved": "Vendor known, treatment open",
         "sources_conflict": "Sources disagree", "evidence_below_bar": "Short of its evidence bar",
         "recurrence_insufficient": "Standing charge too new",
         "balance_history_short": "History does not cover period",
         "provider_unavailable": "Service unavailable", "budget_exhausted": "Timed out"}
BANK_EVENTS = ("BANK_FEE", "OVERDRAFT_FEE", "FX_FEE", "FEE_REVERSAL", "INTEREST_EARNED",
               "INTEREST_CHARGED", "OVERDRAFT_INTEREST", "SAVINGS_ROUNDUP")


def f(v):
    if v is None or v == "":
        return None
    try:
        return float(str(v).replace(",", ""))
    except ValueError:
        return None


def jl(path):
    out = []
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    try:
                        out.append(json.loads(line))
                    except ValueError:
                        pass
    return out


def js(path, default):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return default


# ── sheet helpers ────────────────────────────────────────────────────────────

def banner(ws, title, sub, width):
    ws.sheet_view.showGridLines = False
    ws["A1"] = title
    ws["A1"].font = F_TITLE
    ws["A2"] = sub
    ws["A2"].font = F_SUB
    ws.row_dimensions[1].height = 30
    return 4


def header(ws, row, cols, widths=None):
    for i, c in enumerate(cols, 1):
        cell = ws.cell(row=row, column=i, value=c)
        cell.font, cell.fill = F_H, FILL_H
        cell.alignment = Alignment(vertical="center", horizontal="left" if i == 1 else "center",
                                   wrap_text=True)
    ws.row_dimensions[row].height = 30
    for i, w in enumerate(widths or [], 1):
        ws.column_dimensions[get_column_letter(i)].width = w


def table(ws, row, cols, rows, widths=None, money_cols=(), int_cols=(), wrap_cols=(),
          freeze=True, filt=True, fills=None):
    header(ws, row, cols, widths)
    first = row + 1
    for n, r in enumerate(rows):
        rr = first + n
        for i, v in enumerate(r, 1):
            c = ws.cell(row=rr, column=i, value=v)
            c.border = B_BOTTOM
            if cols[i - 1] in money_cols:
                c.number_format = MONEY
            elif cols[i - 1] in int_cols:
                c.number_format = INT
            if cols[i - 1] in wrap_cols:
                c.alignment = Alignment(wrap_text=True, vertical="top")
        if fills and fills[n]:
            for i in range(1, len(cols) + 1):
                ws.cell(row=rr, column=i).fill = fills[n]
    if freeze:
        ws.freeze_panes = ws.cell(row=first, column=2)
    if filt and rows:
        ws.auto_filter.ref = "A%d:%s%d" % (row, get_column_letter(len(cols)), first + len(rows) - 1)
    return first + len(rows)


def tile(ws, row, col, label, value, fmt=MONEY0, note=None):
    a = ws.cell(row=row, column=col, value=label)
    a.font, a.fill = F_TILE_L, FILL_TILE
    b = ws.cell(row=row + 1, column=col, value=value)
    b.font, b.fill = F_TILE_V, FILL_TILE
    b.number_format = fmt
    b.alignment = Alignment(horizontal="left")
    c = ws.cell(row=row + 2, column=col, value=note or "")
    c.font, c.fill = F_SUB, FILL_TILE


# ── the report ───────────────────────────────────────────────────────────────

def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir")
    ap.add_argument("entity")
    ap.add_argument("--port", type=int, default=8795)
    ap.add_argument("--start", default="2024-07-01")
    ap.add_argument("--end", default="2026-07-31")
    a = ap.parse_args(argv)
    base = "http://127.0.0.1:%d" % a.port
    eid = a.entity

    ents = {e["entity_id"]: e for e in ew.get(base, "/api/entities").get("entities") or []}
    name = (ents.get(eid) or {}).get("name") or eid
    reg = js(os.path.join(a.run_dir, "entities.json"), {})
    root = os.path.join(a.run_dir, *(((reg.get("entities") or {}).get(eid) or {})
                                      .get("root", "_root/" + eid)).split("/"))
    books = os.path.join(root, "books")

    print("  reading endpoints ...", flush=True)
    fs = ew.full_statements(base, eid, a.start, a.end)
    journal = ew.get(base, "/api/journal", limit=1000000, entity=eid)
    if journal.get("returned") != journal.get("total"):
        raise SystemExit("journal returned %s of %s" % (journal.get("returned"), journal.get("total")))
    tacc = ew.get(base, "/api/t-accounts", x=1, entity=eid)
    regs = ew.get(base, "/api/registers", x=1, entity=eid)
    sub = ew.get(base, "/api/subledger", as_of=a.end, entity=eid)
    snap = ew.get(base, "/api/snapshot", start=a.start, end=a.end, entity=eid)
    badge = ew.get(base, "/api/summary", entity=eid)

    print("  reading books ...", flush=True)
    gate = js(os.path.join(books, "period_gate.json"), {})
    mode = gate.get("mode") or "?"
    stages = js(os.path.join(books, "llm_stages.json"), {})
    sj = js(os.path.join(books, "suspense.json"), {})
    parked = [i for i in (sj if isinstance(sj, list) else list(sj.values())) if isinstance(i, dict)]
    events = jl(os.path.join(books, "events.jsonl"))
    decisions = jl(os.path.join(books, "decisions.jsonl"))
    runj = js(os.path.join(a.run_dir, "run.json"), {})
    pe = next((e for e in runj.get("per_entity") or [] if e.get("entity_id") == eid), {})

    period = "%s to %s" % (a.start, a.end)
    label = ("COVERAGE RUN - test books, periods not closed" if mode == "coverage"
             else "STRICT RUN - months close in order")
    sub_line = "%s  |  %s  |  run %s" % (period, label, os.path.basename(a.run_dir))

    wb = Workbook()

    # ── 1. Overview ──────────────────────────────────────────────────────────
    ws = wb.active
    ws.title = "Overview"
    banner(ws, name, sub_line, 8)
    for col, w in zip("ABCDEFGH", (26, 26, 26, 26, 4, 4, 4, 4)):
        ws.column_dimensions[col].width = w
    pnl = fs.get("pnl") or {}
    sofp = fs.get("sofp") or {}
    if "sections" not in sofp and isinstance(sofp.get("sofp"), dict):
        sofp = sofp["sofp"]            # the statements route nests the IAS 1 pack
    rev = f(pnl.get("revenue")); net = f(pnl.get("net"))
    cash = f((snap.get("cash") or {}).get("total"))
    deferred = f((snap.get("revenue") or {}).get("deferred_balance"))
    opex = f((snap.get("opex") or {}).get("total"))
    parked_val = sum(abs(f(i.get("amount")) or 0) for i in parked)
    bank_rows = [e for e in events if e.get("event") in BANK_EVENTS]
    bank_parked = [i for i in parked if i.get("event") in BANK_EVENTS]
    ss = stages.get("summary") or {}
    ws["A4"] = "Headline figures"; ws["A4"].font = F_SEC
    tile(ws, 5, 1, "Revenue", rev, note="recognised to date")
    tile(ws, 5, 2, "Operating costs", opex, note="all captions")
    tile(ws, 5, 3, "Net result", net, note="statutory P&L")
    tile(ws, 5, 4, "Cash", cash, note="all bank accounts")
    tile(ws, 9, 1, "Deferred revenue", deferred, note="not yet recognised")
    tile(ws, 9, 2, "Total assets", f(sofp.get("total_assets")), note="balance sheet")
    tile(ws, 9, 3, "Parked items", len(parked), fmt=INT, note="{:,.0f} at stake".format(parked_val))
    tile(ws, 9, 4, "Bank events", len(bank_rows), fmt=INT,
         note="%d in suspense" % len(bank_parked))
    tile(ws, 13, 1, "Journal entries", journal.get("total"), fmt=INT, note="double entry")
    tile(ws, 13, 2, "Decisions", len(decisions), fmt=INT, note="each one attributed")
    tile(ws, 13, 3, "Months worked", len(fs.get("months") or []), fmt=INT,
         note="sealed: %s" % (gate.get("closed_through") or "none"))
    tile(ws, 13, 4, "LLM calls", ss.get("attempts"), fmt=INT,
         note="%s timeouts, breaker never tripped" % ss.get("timeouts")
         if not ss.get("refused_open") else "%s refused by breaker" % ss.get("refused_open"))

    r = 18
    ws.cell(row=r, column=1, value="Checks").font = F_SEC
    tb_ok = bool(sofp.get("balances"))
    checks = [
        ("Balance sheet balances", "Yes" if tb_ok else "NO",
         "difference {:,.2f}".format(f(sofp.get("difference")) or 0)),
        ("Monthly P&L sums to the cumulative P&L",
         "Yes" if abs(sum(f(m.get("revenue")) or 0 for m in fs.get("months") or []) - (rev or 0)) < 0.01
         else "NO", "revenue, all months"),
        ("Every parked item states a reason",
         "Yes" if all(i.get("reason") for i in parked) else
         "%d without" % sum(1 for i in parked if not i.get("reason")), "%d parked" % len(parked)),
        ("Bank events in suspense", str(len(bank_parked)), "target is zero"),
        ("Errors logged", "None" if not os.path.getsize(os.path.join(a.run_dir, "errors.log"))
         else "SEE errors.log", "errors.log"),
    ]
    header(ws, r + 1, ["Check", "Result", "Detail"])
    for n, (c1, c2, c3) in enumerate(checks):
        rr = r + 2 + n
        ws.cell(row=rr, column=1, value=c1).border = B_BOTTOM
        cc = ws.cell(row=rr, column=2, value=c2)
        cc.font = F_BOLD
        cc.fill = FILL_TOT if c2 in ("Yes", "None", "0") else FILL_BAD
        ws.cell(row=rr, column=3, value=c3).border = B_BOTTOM

    r = r + 3 + len(checks)
    ws.cell(row=r, column=1, value="How to read this report").font = F_SEC
    notes = []
    if mode == "coverage":
        notes.append("This is a COVERAGE run: every month was posted but no month was closed. "
                     "Revenue releases, depreciation and prepayment releases post only when a "
                     "month closes, so Revenue here is a floor and Deferred revenue is high.")
    notes += ["Figures come from the same engine endpoints as the dashboard; nothing in this "
              "file is recalculated.",
              "Parked items are held in Suspense with the reason and who can resolve them. "
              "The books still balance while they are open.",
              "Interest arithmetic is checked against balances rebuilt from the statement "
              "within a +/-20% band - a plausibility check, not a reconciliation."]
    for n, t in enumerate(notes):
        c = ws.cell(row=r + 1 + n, column=1, value="-  " + t)
        ws.merge_cells(start_row=r + 1 + n, start_column=1, end_row=r + 1 + n, end_column=4)
        c.alignment = Alignment(wrap_text=True, vertical="top")
        ws.row_dimensions[r + 1 + n].height = 32

    # ── 2. Profit and loss ───────────────────────────────────────────────────
    ws = wb.create_sheet("Profit and loss")
    banner(ws, "Profit and loss", "Statutory, by function (IAS 1.103)  |  cumulative, " + period, 3)
    ws.column_dimensions["A"].width = 44
    ws.column_dimensions["B"].width = 20
    header(ws, 4, ["Caption", "Amount"])
    lines = [("Revenue", pnl.get("revenue"), "line"), ("Cost of sales", pnl.get("cost_of_sales"), "line"),
             ("Gross profit", pnl.get("gross_profit"), "sub")]
    lines += [(x.get("caption"), x.get("amount"), "line") for x in pnl.get("below_gross") or []]
    lines += [("Operating profit", pnl.get("operating_profit"), "sub"),
              ("Other income", pnl.get("other"), "line"), ("Net result", pnl.get("net"), "total")]
    for n, (cap, amt, kind) in enumerate(lines):
        rr = 5 + n
        a1 = ws.cell(row=rr, column=1, value=cap)
        b1 = ws.cell(row=rr, column=2, value=f(amt))
        b1.number_format = MONEY
        if kind == "sub":
            a1.font = b1.font = F_BOLD
            a1.fill = b1.fill = FILL_SEC
        elif kind == "total":
            a1.font = b1.font = F_BOLD
            a1.fill = b1.fill = FILL_TOT
            b1.border = B_TOP2
        else:
            a1.border = b1.border = B_BOTTOM
    ws.freeze_panes = "A5"

    # ── 3. P&L by month ──────────────────────────────────────────────────────
    ws = wb.create_sheet("P&L by month")
    months = fs.get("months") or []
    banner(ws, "Profit and loss by month", "%d months  |  each month computed on its own" % len(months), 3)
    caps = [x.get("caption") for x in pnl.get("below_gross") or []]
    cols = ["Caption"] + [m.get("month") for m in months] + ["Total"]
    header(ws, 4, cols)
    ws.column_dimensions["A"].width = 36
    for i in range(2, len(cols) + 1):
        ws.column_dimensions[get_column_letter(i)].width = 13

    def mv(m, key):
        if key in ("revenue", "cost_of_sales", "gross_profit", "operating_profit", "net"):
            return f(m.get(key))
        hit = [x for x in m.get("below_gross") or [] if x.get("caption") == key]
        return f(hit[0].get("amount")) if hit else None

    rowdef = [("Revenue", "revenue", "line"), ("Cost of sales", "cost_of_sales", "line"),
              ("Gross profit", "gross_profit", "sub")] + [(c, c, "line") for c in caps] + \
             [("Operating profit", "operating_profit", "sub"), ("Net result", "net", "total")]
    for n, (lab, key, kind) in enumerate(rowdef):
        rr = 5 + n
        vals = [mv(m, key) for m in months]
        cells = [ws.cell(row=rr, column=1, value=lab)]
        for i, v in enumerate(vals):
            c = ws.cell(row=rr, column=2 + i, value=v)
            c.number_format = MONEY0
            cells.append(c)
        t = ws.cell(row=rr, column=len(cols), value=sum(v or 0 for v in vals))
        t.number_format = MONEY0
        t.font = F_BOLD
        cells.append(t)
        for c in cells:
            if kind == "sub":
                c.font, c.fill = F_BOLD, FILL_SEC
            elif kind == "total":
                c.font, c.fill = F_BOLD, FILL_TOT
            else:
                c.border = B_BOTTOM
    ws.freeze_panes = "B5"

    # ── 4. Balance sheet ─────────────────────────────────────────────────────
    ws = wb.create_sheet("Balance sheet")
    banner(ws, "Statement of financial position", "As at %s  (IAS 1.54)" % a.end, 3)
    ws.column_dimensions["A"].width = 46
    ws.column_dimensions["B"].width = 20
    ws.column_dimensions["C"].width = 14
    header(ws, 4, ["Line", "Amount", "IAS 1"])
    rr = 5
    for sec in sofp.get("sections") or []:
        c = ws.cell(row=rr, column=1, value=sec.get("section"))
        c.font = F_SEC
        for col in (1, 2, 3):
            ws.cell(row=rr, column=col).fill = FILL_SEC
        rr += 1
        tot = 0.0
        for l in sec.get("lines") or []:
            ws.cell(row=rr, column=1, value="   " + str(l.get("account"))).border = B_BOTTOM
            b = ws.cell(row=rr, column=2, value=f(l.get("amount")))
            b.number_format, b.border = MONEY, B_BOTTOM
            ws.cell(row=rr, column=3, value=l.get("paragraph") or "").font = F_SUB
            tot += f(l.get("amount")) or 0
            rr += 1
        ws.cell(row=rr, column=1, value="Total " + str(sec.get("section")).lower()).font = F_BOLD
        b = ws.cell(row=rr, column=2, value=tot)
        b.number_format, b.font = MONEY, F_BOLD
        rr += 2
    for lab, key in (("Total assets", "total_assets"), ("Total liabilities", "total_liabilities"),
                     ("Total equity", "total_equity"),
                     ("Total equity and liabilities", "total_equity_and_liabilities")):
        a1 = ws.cell(row=rr, column=1, value=lab)
        b1 = ws.cell(row=rr, column=2, value=f(sofp.get(key)))
        a1.font = b1.font = F_BOLD
        a1.fill = b1.fill = FILL_TOT
        b1.number_format = MONEY
        rr += 1
    ws.cell(row=rr + 1, column=1, value="Balances: %s   difference %s"
            % ("yes" if sofp.get("balances") else "NO", sofp.get("difference"))).font = F_SUB
    ws.freeze_panes = "A5"

    # ── 5. Parked items ──────────────────────────────────────────────────────
    ws = wb.create_sheet("Parked by reason")
    banner(ws, "What is parked, and why", "%d items, {:,.0f} at stake".format(parked_val) % len(parked), 5)
    agg = collections.defaultdict(lambda: [0, 0.0])
    for i in parked:
        k = i.get("reason") or "(no reason)"
        agg[k][0] += 1
        agg[k][1] += abs(f(i.get("amount")) or 0)
    rows = sorted(([PLAIN.get(k, k), k, WHO.get(k, "?"), n, v] for k, (n, v) in agg.items()),
                  key=lambda x: -x[4])
    end = table(ws, 4, ["Reason", "Code", "Who can resolve it", "Items", "Value"], rows,
                [32, 26, 22, 10, 18], money_cols=("Value",), int_cols=("Items",), filt=False)
    a1 = ws.cell(row=end, column=1, value="Total"); a1.font = F_BOLD
    c = ws.cell(row=end, column=4, value=len(parked)); c.font = F_BOLD
    c = ws.cell(row=end, column=5, value=parked_val); c.font = F_BOLD; c.number_format = MONEY
    for col in range(1, 6):
        ws.cell(row=end, column=col).fill = FILL_TOT

    ws = wb.create_sheet("Parked items")
    banner(ws, "Parked items - detail", "sorted by value, largest first", 9)
    rows, fills = [], []
    for i in sorted(parked, key=lambda x: -abs(f(x.get("amount")) or 0)):
        code = i.get("reason") or "(no reason)"
        rows.append([i.get("date"), i.get("desc"), f(i.get("amount")), i.get("event"),
                     PLAIN.get(code, code), WHO.get(code, "?"), i.get("ask") or "",
                     "; ".join(str(x) for x in i.get("missing") or []),
                     i.get("remedy") or ""])
        fills.append(FILL_WARN if not i.get("reason") else None)
    table(ws, 4, ["Date", "Description", "Amount", "Engine read it as", "Reason",
                  "Who resolves", "Question", "What is missing", "Remedy"], rows,
          [11, 42, 15, 20, 26, 16, 48, 48, 48], money_cols=("Amount",),
          wrap_cols=("Question", "What is missing", "Remedy"), fills=fills)

    # ── 6. Bank events ───────────────────────────────────────────────────────
    ws = wb.create_sheet("Bank events")
    banner(ws, "Bank-originated events", "charges, interest and own-account sweeps", 6)
    agg = collections.defaultdict(lambda: [0, 0.0, collections.Counter()])
    for e in bank_rows:
        k = (e.get("event"), e.get("status"))
        agg[k][0] += 1
        agg[k][1] += abs(f(e.get("amount")) or 0)
        for x in e.get("evidence") or []:
            agg[k][2][x] += 1
    parked_ids = {i.get("bank_id") for i in bank_parked}
    rows = [[k[0], k[1], n, v, ", ".join("%s x%d" % kv for kv in atoms.most_common(5))]
            for k, (n, v, atoms) in sorted(agg.items())]
    end = table(ws, 4, ["Event", "Evidence tier", "Rows", "Value", "Evidence earned"], rows,
                [24, 16, 9, 18, 90], money_cols=("Value",), int_cols=("Rows",), filt=False)
    ws.cell(row=end + 1, column=1, value="Bank events in suspense: %d" % len(bank_parked)).font = F_BOLD
    ws.cell(row=end + 1, column=1).fill = FILL_TOT if not bank_parked else FILL_BAD

    # ── 7. IFRS coverage ─────────────────────────────────────────────────────
    ws = wb.create_sheet("IFRS coverage")
    banner(ws, "Which standards the engine reasoned in",
           "accounting standards only; FER event references excluded", 5)
    std = collections.Counter()
    paras = collections.defaultdict(set)
    for d in decisions:
        s = (d.get("standard") or "").strip()
        if s and s not in ("-", "—") and not s.upper().startswith("FER "):
            std[s] += 1
            if d.get("paragraph"):
                paras[s].add(str(d["paragraph"])[:80])
    rows = [[s, n, len(paras[s]), "Judgement (3+ paragraphs)" if len(paras[s]) >= 3 else
             "Lookup (1-2 paragraphs)", " | ".join(sorted(paras[s]))] for s, n in std.most_common()]
    table(ws, 4, ["Standard", "Decisions", "Paragraphs", "Depth", "Paragraphs cited"], rows,
          [14, 12, 12, 26, 110], int_cols=("Decisions", "Paragraphs"),
          wrap_cols=("Paragraphs cited",), filt=False,
          fills=[FILL_TOT if r[2] >= 3 else None for r in rows])

    # ── 8. Journal ───────────────────────────────────────────────────────────
    ws = wb.create_sheet("Journal")
    banner(ws, "Journal (double entry)", "%d entries" % (journal.get("total") or 0), 9)
    rows = []
    for e in journal.get("entries") or []:
        d = e.get("decision") or {}
        for l in e.get("lines") or []:
            rows.append([e.get("date"), e.get("narrative"), l.get("account"),
                         f(l.get("amount")) if l.get("side") == "dr" else None,
                         f(l.get("amount")) if l.get("side") == "cr" else None,
                         d.get("standard") or "", d.get("paragraph") or "",
                         e.get("decision_id") or "", e.get("hash") or ""])
    table(ws, 4, ["Date", "Narrative", "Account", "Debit", "Credit", "Standard", "Paragraph",
                  "Decision", "Entry hash"], rows, [11, 46, 34, 15, 15, 10, 46, 14, 18],
          money_cols=("Debit", "Credit"))

    # ── 9. T-accounts ────────────────────────────────────────────────────────
    ws = wb.create_sheet("T-accounts")
    banner(ws, "T-accounts", "opening, movements and closing per account", 7)
    rows, fills = [], []
    for acc in tacc.get("accounts") or []:
        keys = acc.get("order") or list((acc.get("movements") or {}).keys()) or [""]
        for n, k in enumerate(keys):
            last = n == len(keys) - 1
            rows.append([acc.get("account"), acc.get("family") or "",
                         f(acc.get("opening")) if n == 0 else None, k,
                         f((acc.get("movements") or {}).get(k)) if k else None,
                         f(acc.get("closing")) if last else None,
                         ("Yes" if acc.get("ties") else "NO") if last else ""])
            fills.append(FILL_BAD if last and not acc.get("ties") else None)
    table(ws, 4, ["Account", "Family", "Opening", "Movement", "Amount", "Closing", "Ties"],
          rows, [36, 12, 16, 24, 16, 16, 8], money_cols=("Opening", "Amount", "Closing"),
          fills=fills)

    # ── 10. Registers & open items ───────────────────────────────────────────
    for key, title in (("assets", "Fixed assets"), ("leases", "Leases"), ("schedules", "Schedules")):
        items = ((regs.get(key) or {}).get("items")) or []
        if not items:
            continue
        ws = wb.create_sheet(title)
        banner(ws, title, "%d items" % len(items), 3)
        cols = list(items[0].keys())
        rows = [[f(it.get(c)) if isinstance(it.get(c), (int, float)) or
                 (isinstance(it.get(c), str) and ew.NUMERIC.match(it.get(c) or "x"))
                 else it.get(c) for c in cols] for it in items]
        table(ws, 4, [c.replace("_", " ").capitalize() for c in cols], rows,
              [max(12, min(40, len(c) + 6)) for c in cols],
              money_cols={c.replace("_", " ").capitalize() for c in cols
                          if any(w in c for w in ("cost", "value", "depreciation", "proceeds",
                                                  "impairment", "amount", "liability"))})
    for side, title in (("payables", "Supplier open items"), ("receivables", "Customer open items")):
        s = sub.get(side) or {}
        items = s.get("items") or []
        if not items:
            continue
        ws = wb.create_sheet(title)
        banner(ws, title, "%d open items" % len(items), 3)
        rows = [[i.get("counterparty"), i.get("invoice_no"), i.get("invoice_date"),
                 i.get("due_date"), f(i.get("days_overdue")), f(i.get("original")),
                 f(i.get("outstanding")), i.get("status"), i.get("ifrs_classification")]
                for i in items]
        table(ws, 4, ["Counterparty", "Invoice", "Invoice date", "Due date", "Days overdue",
                      "Original", "Outstanding", "Status", "IFRS class"], rows,
              [30, 22, 12, 12, 12, 16, 16, 12, 12], money_cols=("Original", "Outstanding"),
              int_cols=("Days overdue",))

    # ── 11. Run health ───────────────────────────────────────────────────────
    ws = wb.create_sheet("Run health")
    banner(ws, "Run health", "how the engine behaved while it worked", 3)
    rows = [["Mode", mode], ["Open periods", len(gate.get("open_periods") or [])],
            ["Sealed through", gate.get("closed_through") or "none"],
            ["Wall time (s)", f(pe.get("secs")) or f(runj.get("wall_secs"))],
            ["LLM calls", ss.get("attempts")], ["LLM timeouts", ss.get("timeouts")],
            ["LLM retries", ss.get("retries")], ["Refused by breaker", ss.get("refused_open")],
            ["Test data kept out of live vendor records",
             "Yes" if runj.get("live_root_unchanged") else "CHECK"]]
    table(ws, 4, ["Measure", "Value"], rows, [44, 28], freeze=False, filt=False)
    r0 = 6 + len(rows)
    ws.cell(row=r0, column=1, value="Blockers on the earliest open month").font = F_SEC
    for n, b in enumerate(gate.get("blockers") or []):
        c = ws.cell(row=r0 + 1 + n, column=1, value="-  " + str(b.get("blocker")))
        ws.merge_cells(start_row=r0 + 1 + n, start_column=1, end_row=r0 + 1 + n, end_column=2)
    r1 = r0 + 3 + len(gate.get("blockers") or [])
    ws.cell(row=r1, column=1, value="Slowest LLM calls").font = F_SEC
    table(ws, r1 + 1, ["Task", "Seconds", "Outcome", "Row"],
          [[s.get("task"), s.get("seconds"), s.get("outcome"), s.get("row")]
           for s in (stages.get("slowest") or [])[:15]], [44, 28, 16, 18],
          freeze=False, filt=False)

    for w in wb.worksheets:
        w.sheet_properties.tabColor = FOREST if w.title in ("Overview",) else PEPPER
    stamp = datetime.now().strftime("%Y-%m-%d")
    safe = "".join(ch if ch.isalnum() else "-" for ch in name).strip("-").lower()
    out = os.path.join(a.run_dir, "Pepper-report-%s-%s.xlsx" % (safe, a.end))
    wb.save(out)
    print("-> %s  (%d sheets, built %s)" % (out, len(wb.sheetnames), stamp))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
