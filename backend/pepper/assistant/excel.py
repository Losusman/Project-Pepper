"""The workbook a report task produces.

  Summary      the request, the headline, the findings (each marked verified or not),
               what is missing, and the provenance: which books, when, which model, who.
  one sheet    per query: the figures, as the catalogue computed them - real numbers,
               not text, so the workbook can be re-added and checked
  Sources      every figure's journal entries and decisions, cell by cell - how a number
               in this workbook is traced back into Pepper
  Definitions  what each query means and how margin is defined

Built from the task's stored results, so the same task always produces the same
workbook.
"""
import io
from decimal import Decimal

from openpyxl import Workbook
from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from . import catalogue as cat

BOLD = Font(bold=True)
HEAD = PatternFill("solid", fgColor="111111")
HEAD_FONT = Font(bold=True, color="FFFFFF")
MONEY = '#,##0.00;[Red]-#,##0.00'
PCT = '0.0"%"'
TITLES = {"coverage": "Coverage", "revenue_by_month": "Revenue",
          "cost_of_sales_by_month": "Cost of sales", "expenses_by_month": "Expenses",
          "usage_by_month": "Usage", "margin_by_month": "Margin", "balances": "Balances"}
TEXT_COLS = ("month", "customer", "provider", "series", "account", "source", "kind",
             "first_month", "last_month")


def _num(v):
    if v is None or isinstance(v, (int, float)):
        return v
    if isinstance(v, (list, tuple)):
        return ", ".join(str(x) for x in v)      # e.g. the businesses a signal names
    try:
        return float(Decimal(str(v)))
    except Exception:
        return v


def _sheet_name(wb, base):
    name, n = base[:28], 2
    while name in wb.sheetnames:
        name, n = "%s %d" % (base[:25], n), n + 1
    return name


def build(task, res):
    wb = Workbook()
    s = wb.active
    s.title = "Summary"
    story = res.get("story") or {}
    s["A1"] = "Pepper report"
    s["A1"].font = Font(bold=True, size=16)
    info = [("Request", task["request"]), ("Asked by", task.get("actor_name")),
            ("Asked", task["created"]), ("Books state", task.get("books")),
            ("Status", task["status"]),
            ("Models", ", ".join(sorted(set((task.get("models") or {}).values())))),
            ("Headline", story.get("headline", ""))]
    r = 3
    for k, v in info:
        s.cell(r, 1, k).font = BOLD
        s.cell(r, 2, v)
        r += 1
    r += 1
    s.cell(r, 1, "Findings").font = Font(bold=True, size=12)
    r += 1
    for f in story.get("findings") or []:
        s.cell(r, 1, "verified" if f["verified"] else "UNVERIFIED")
        c = s.cell(r, 2, f["text"] + ("" if f["verified"] else
                                     "   [figures not found in the results: %s]"
                                     % ", ".join(f["unverified_figures"])))
        c.alignment = Alignment(wrap_text=True, vertical="top")
        if not f["verified"]:
            s.cell(r, 1).font = Font(bold=True, color="C00000")
        r += 1
    if task.get("missing"):
        r += 1
        s.cell(r, 1, "Missing data").font = Font(bold=True, size=12)
        r += 1
        for m in task["missing"]:
            s.cell(r, 1, m.get("what"))
            c = s.cell(r, 2, "%s - %s" % (m.get("why", ""), m.get("ask", "")))
            c.alignment = Alignment(wrap_text=True, vertical="top")
            r += 1
    for cav in story.get("caveats") or []:
        r += 1
        s.cell(r, 1, "Caveat")
        s.cell(r, 2, cav).alignment = Alignment(wrap_text=True)
    s.column_dimensions["A"].width = 18
    s.column_dimensions["B"].width = 110

    src = []                                   # (sheet, cell, row, refs)
    for result in res.get("results") or []:
        rows = result.get("rows") or []
        ws = wb.create_sheet(_sheet_name(wb, TITLES.get(result["query"], result["query"])))
        cols = []
        for row in rows:
            for k in row:
                if k != "refs" and k not in cols:
                    cols.append(k)
        if result.get("args"):
            ws.append(["Arguments: %s" % ", ".join("%s=%s" % kv for kv in
                                                   sorted(result["args"].items()))])
        ws.append(cols or ["(no rows)"])
        hr = ws.max_row
        for i in range(1, len(cols) + 1):
            c = ws.cell(hr, i)
            c.fill, c.font = HEAD, HEAD_FONT
        for row in rows:
            ws.append([row.get(k) if k in TEXT_COLS else _num(row.get(k)) for k in cols])
            rr = ws.max_row
            for i, k in enumerate(cols, 1):
                if k.endswith("_pct"):
                    ws.cell(rr, i).number_format = PCT
                elif k in ("amount", "change", "revenue", "cost_of_sales", "gross_margin"):
                    ws.cell(rr, i).number_format = MONEY
            if row.get("refs") and "amount" in cols:
                src.append((ws.title, "%s%d" % (get_column_letter(cols.index("amount") + 1),
                                                rr), row, row["refs"]))
        for i, k in enumerate(cols, 1):
            ws.column_dimensions[get_column_letter(i)].width = max(12, min(40, len(k) + 6))
        for m in result.get("missing") or []:
            ws.append([])
            ws.append(["MISSING: %s" % m.get("what"), m.get("why"), m.get("ask")])
        if result.get("note"):
            ws.append([])
            ws.append([result["note"]])
        _chart(ws, result, cols, hr, len(rows))

    so = wb.create_sheet("Sources")
    so.append(["Sheet", "Cell", "Month", "Line", "Figure", "Records", "Journal entries",
               "Decisions", "Dates"])
    for i in range(1, 10):
        so.cell(1, i).fill, so.cell(1, i).font = HEAD, HEAD_FONT
    for sheet, cell, row, refs in src:
        label = row.get("customer") or row.get("provider") or row.get("account") or \
            row.get("series") or ""
        so.append([sheet, cell, row.get("month", ""), label, _num(row.get("amount")),
                   len(refs), " ".join(x["entry"] for x in refs[:60]) +
                   (" ...+%d" % (len(refs) - 60) if len(refs) > 60 else ""),
                   " ".join(x["decision"] for x in refs[:60]),
                   "%s .. %s" % (min(x["date"] for x in refs), max(x["date"] for x in refs))])
        so.cell(so.max_row, 5).number_format = MONEY
    for col, w in zip("ABCDEFGHI", (14, 8, 10, 30, 14, 9, 70, 70, 24)):
        so.column_dimensions[col].width = w

    de = wb.create_sheet("Definitions")
    de.append(["Query", "What it is"])
    de.cell(1, 1).font = de.cell(1, 2).font = BOLD
    for name, (_fn, desc, _spec) in cat.QUERIES.items():
        de.append([name, desc])
    de.append([])
    de.append(["Gross margin", "Revenue - cost of sales. Cost of sales is every account the "
               "books present under the Cost of sales caption (IAS 1.103)."])
    de.append(["Revenue", "Accrual basis: what was earned in the month (IFRS 15), not "
               "what was collected."])
    de.append(["Individuals", "A counterparty that looks like a private person is shown "
               "as 'Individual N'; the name never leaves Pepper."])
    de.append(["Sources", "Journal entries are identified by their chain hash and "
               "decisions by id - search either in Pepper to open the record."])
    de.column_dimensions["A"].width = 24
    de.column_dimensions["B"].width = 110
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _chart(ws, result, cols, header_row, n):
    """One chart where it helps: a single monthly series, or the margin sheet."""
    if n < 2 or "month" not in cols:
        return
    if result["query"] == "margin_by_month":
        ch = BarChart()
        ch.title = "Revenue, cost of sales and gross margin"
        for k in ("revenue", "cost_of_sales", "gross_margin"):
            i = cols.index(k) + 1
            ch.add_data(Reference(ws, min_col=i, min_row=header_row, max_row=header_row + n),
                        titles_from_data=True)
    elif "series" in cols and "amount" in cols:
        ch = LineChart()
        ch.title = TITLES.get(result["query"], result["query"])
        i = cols.index("amount") + 1
        ch.add_data(Reference(ws, min_col=i, min_row=header_row, max_row=header_row + n),
                    titles_from_data=True)
    else:
        return
    m = cols.index("month") + 1
    ch.set_categories(Reference(ws, min_col=m, min_row=header_row + 1,
                                max_row=header_row + n))
    ch.height, ch.width = 8, 18
    ws.add_chart(ch, "%s%d" % (get_column_letter(len(cols) + 2), header_row))
