# -*- coding: utf-8 -*-
"""One Excel workbook for a whole corpus run - every entity, as the dashboard sees it.

    py tools/run_workbook.py                 # newest run
    py tools/run_workbook.py <run_dir>

WHY A NEW FILE AND NOT THE OLD REPORT TOOLS

`testdata_report.py`, `testdata_ledger.py` and `testdata_consolidated.py` read the
previous corpus layout (`Testing Data/part_A/entities.json`, `feed.jsonl`, a single answer
key) and cannot open a Pro Test 2 run at all. This one does not read the corpus. It reads
the ENGINE, through the same functions the dashboard calls:

    Dashboard.snapshot()     revenue, opex by caption, cash by account, runway
    ledger.trial_balance()   the trial balance, and whether it ties
    register.rows_for()      the Transactions screen
    register.master()        the Master data screen
    api.summary()            the numbers on the dashboard badges

So a figure here is a figure on the screen. Nothing is re-derived: a report that computes
its own totals is a second engine nobody tests, and when the two disagree the tidy one
gets believed.

WHAT KIND OF RUN THIS IS goes at the top of every sheet. A coverage run exercises months
over an unclosed July; its books are disposable and its periods are not closed, and a
workbook that does not say so is one someone will read as a set of accounts.
"""
import collections
import json
import os
import sys
from decimal import Decimal

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
OUT = (os.environ.get("PEPPER_RESULTS") or os.path.join(ROOT, "Demo", "Testing Result"))  # backend/pepper/results.py

from openpyxl import Workbook                                        # noqa: E402
from openpyxl.styles import Alignment, Font, PatternFill, Border, Side   # noqa: E402
from openpyxl.utils import get_column_letter                         # noqa: E402

# Pepper palette: forest / pepper-green / white / lime / sage.
FOREST, PEPPER, LIME, SAGE, WARN = "1F3A2E", "2F6B4F", "D9F2A6", "E8EFE9", "FCE4D6"
HEAD = Font(bold=True, color="FFFFFF")
FILL_HEAD = PatternFill("solid", fgColor=FOREST)
FILL_BAND = PatternFill("solid", fgColor=SAGE)
FILL_WARN = PatternFill("solid", fgColor=WARN)
FILL_GOOD = PatternFill("solid", fgColor=LIME)
MONEY = '#,##0.00;[Red]-#,##0.00'
INT = '#,##0'
THIN = Border(bottom=Side(style="thin", color="BBBBBB"))

WHO_FIXES = {
    "unidentified": "a person",
    "named_fact_required": "a person",
    "treatment_unresolved": "a person",
    "sources_conflict": "a person, urgently",
    "evidence_below_bar": "a witness",
    "recurrence_insufficient": "time (resolves itself)",
    "balance_history_short": "more statement",
    "provider_unavailable": "a retry",
    "budget_exhausted": "a retry",
}
BANK_EVENTS = ("BANK_FEE", "INTEREST_EARNED", "INTEREST_CHARGED", "OVERDRAFT_INTEREST",
               "OVERDRAFT_FEE")


def _n(v):
    """A number Excel can sum, or None. Never a string that looks like one."""
    if v is None or v == "":
        return None
    try:
        return float(Decimal(str(v).replace(",", "")))
    except Exception:
        return None


def _json(path, default):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return default


def _jsonl(path):
    out = []
    if not os.path.exists(path):
        return out
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
    return out


def newest_run():
    runs = [os.path.join(OUT, d) for d in os.listdir(OUT)
            if os.path.isdir(os.path.join(OUT, d))]
    return max(runs, key=os.path.getmtime) if runs else None


# ─────────────────────────────────────────────────────────────────────────────
# sheets
# ─────────────────────────────────────────────────────────────────────────────

class Sheet(object):
    def __init__(self, wb, title, banner, headers, widths=None, first=False):
        self.ws = wb.active if first else wb.create_sheet()
        self.ws.title = title[:31]
        self.ws.append([banner])
        self.ws["A1"].font = Font(bold=True, color=PEPPER, size=12)
        self.ws.append([])
        self.ws.append(headers)
        for i, _ in enumerate(headers, 1):
            c = self.ws.cell(row=3, column=i)
            c.font, c.fill = HEAD, FILL_HEAD
            c.alignment = Alignment(vertical="center", wrap_text=True)
        self.ws.freeze_panes = "A4"
        self.headers = headers
        self.formats = {}
        for i, w in enumerate(widths or [], 1):
            self.ws.column_dimensions[get_column_letter(i)].width = w

    def fmt(self, **cols):
        """column-name -> number format"""
        for name, f in cols.items():
            if name in self.headers:
                self.formats[self.headers.index(name) + 1] = f

    def row(self, values, fill=None):
        self.ws.append(values)
        r = self.ws.max_row
        for col, f in self.formats.items():
            self.ws.cell(row=r, column=col).number_format = f
        if fill:
            for col in range(1, len(values) + 1):
                self.ws.cell(row=r, column=col).fill = fill
        return r

    def close(self):
        if self.ws.max_row > 3:
            self.ws.auto_filter.ref = "A3:%s%d" % (get_column_letter(len(self.headers)),
                                                  self.ws.max_row)


# ─────────────────────────────────────────────────────────────────────────────

def main():
    run_dir = sys.argv[1] if len(sys.argv) > 1 else newest_run()
    if not run_dir or not os.path.isdir(run_dir):
        print("no run directory"); return 1
    run_name = os.path.basename(run_dir)
    reg = _json(os.path.join(run_dir, "entities.json"), {})
    runj = _json(os.path.join(run_dir, "run.json"), {})
    per = {e.get("entity_id"): e for e in (runj.get("per_entity") or [])}

    from backend.pepper.orchestrator import pipeline as pl
    from backend.pepper import dashboard as dbm
    from backend.pepper.web import register as rg
    from backend.pepper.web import api

    ents = []
    for eid, rec in (reg.get("entities") or {}).items():
        root = os.path.join(run_dir, *(rec.get("root") or "").split("/"))
        ents.append((eid, rec.get("name") or eid, root))

    mode = "?"
    for eid, _n2, root in ents:
        g = _json(os.path.join(root, "books", "period_gate.json"), {})
        mode = g.get("mode") or mode
        break
    label = ("COVERAGE RUN - periods not fully closed. Disposable test books, not accounts."
             if mode == "coverage" else
             "STRICT RUN - a month is posted only after the one before it closed.")
    banner = "Pepper  |  %s  |  %s" % (run_name, label)

    wb = Workbook()
    summ = Sheet(wb, "Summary", banner,
                 ["Entity", "Revenue", "Operating costs", "Result", "Cash", "Deferred revenue",
                  "Runway (months)", "Journal entries", "Decisions", "Events",
                  "Months worked", "Months sealed", "Open questions", "Material (>=1,000)",
                  "Unresolved value", "Parked rows", "Parked w/o reason",
                  "Trial balance Dr", "Trial balance Cr", "TB ties",
                  "LLM calls", "LLM timeouts", "Secs"],
                 [30, 15, 16, 15, 16, 16, 11, 11, 10, 9, 9, 9, 10, 11, 16, 9, 10, 17, 17, 8,
                  9, 9, 9], first=True)
    summ.fmt(**{"Revenue": MONEY, "Operating costs": MONEY, "Result": MONEY, "Cash": MONEY,
                "Deferred revenue": MONEY, "Unresolved value": MONEY,
                "Trial balance Dr": MONEY, "Trial balance Cr": MONEY,
                "Runway (months)": "0.0", "Journal entries": INT, "Decisions": INT,
                "Events": INT, "LLM calls": INT, "Secs": INT})

    tb = Sheet(wb, "Trial balance", banner, ["Entity", "Account", "Debit", "Credit", "Net"],
               [30, 44, 17, 17, 17])
    tb.fmt(Debit=MONEY, Credit=MONEY, Net=MONEY)

    pnl = Sheet(wb, "P&L by caption", banner, ["Entity", "Line", "Amount"], [30, 36, 17])
    pnl.fmt(Amount=MONEY)

    cash = Sheet(wb, "Cash", banner, ["Entity", "Account", "Balance"], [30, 46, 17])
    cash.fmt(Balance=MONEY)

    susp = Sheet(wb, "Suspense", banner,
                 ["Entity", "Date", "Description", "Amount", "Event", "Status", "Reason",
                  "Who fixes it", "What it says", "Remedy", "Missing"],
                 [14, 11, 44, 14, 20, 14, 24, 20, 60, 50, 50])
    susp.fmt(Amount=MONEY)

    sreason = Sheet(wb, "Suspense by reason", banner,
                    ["Entity", "Reason", "Who fixes it", "Rows", "Value"],
                    [14, 26, 22, 8, 17])
    sreason.fmt(Value=MONEY, Rows=INT)

    bank = Sheet(wb, "Bank events", banner,
                 ["Entity", "Event", "Status", "Rows", "Value", "Arithmetic ties",
                  "Evidence earned"], [14, 22, 15, 7, 16, 14, 90])
    bank.fmt(Value=MONEY, Rows=INT)

    ifrs = Sheet(wb, "IFRS reach", banner,
                 ["Entity", "Standard", "Decisions", "Distinct paragraphs", "Depth",
                  "Paragraphs cited"], [14, 14, 11, 11, 18, 110])
    ifrs.fmt(Decisions=INT)

    routes = Sheet(wb, "What it decided", banner, ["Entity", "Treatment", "Decisions"],
                   [14, 34, 11])
    routes.fmt(Decisions=INT)

    txn = Sheet(wb, "Transactions", banner,
                ["Entity", "Date", "Description", "Counterparty", "Category", "Status",
                 "Amount", "Standard", "Paragraph", "Route", "Accounts"],
                [14, 11, 46, 26, 26, 11, 15, 10, 44, 18, 60])
    txn.fmt(Amount=MONEY)

    master = Sheet(wb, "Master data", banner,
                   ["Entity", "Counterparty", "Role", "Purchases", "Purchase value",
                    "Contracts", "Contract value", "Payable open", "Receivable open",
                    "Parked", "First", "Last"],
                   [14, 36, 12, 10, 16, 10, 16, 14, 14, 8, 11, 11])
    master.fmt(**{"Purchase value": MONEY, "Contract value": MONEY, "Payable open": MONEY,
                  "Receivable open": MONEY})

    health = Sheet(wb, "Health", banner,
                   ["Entity", "Mode", "Open periods", "Sealed through", "LLM calls",
                    "Timeouts", "Retries", "Refused by breaker", "Slowest call (s)",
                    "Slowest task", "Blockers on the earliest open month"],
                   [14, 10, 10, 13, 9, 9, 8, 11, 12, 18, 90])

    totals = collections.Counter()
    for eid, ename, root in ents:
        books = os.path.join(root, "books")
        print("  %-14s reading the engine ..." % eid, flush=True)
        p = pl.Pepper(root, use_llm=False)
        dash = dbm.Dashboard(p)
        gate = _json(os.path.join(books, "period_gate.json"), {})
        periods = sorted(set((gate.get("open_periods") or [])))
        start = "2024-07-01"
        end = periods[-1] if periods else "2026-07-31"
        snap = dash.snapshot(start, end)

        # ── trial balance ──
        rows_tb, tdr, tcr = p.ledger.trial_balance()
        for acct, dr, cr in rows_tb:
            tb.row([ename, acct, _n(dr), _n(cr), (_n(dr) or 0) - (_n(cr) or 0)])

        # ── P&L ──
        rev = _n((snap.get("revenue") or {}).get("total"))
        opex = snap.get("opex") or {}
        pnl.row([ename, "Revenue", rev], fill=FILL_GOOD)
        for cap, amt in sorted((opex.get("by_caption") or {}).items()):
            v = amt.get("amount") if isinstance(amt, dict) else amt
            pnl.row([ename, cap, _n(v)])
        pnl.row([ename, "Total operating costs", _n(opex.get("total"))], fill=FILL_BAND)

        # ── cash ──
        c = snap.get("cash") or {}
        for acct, bal in sorted((c.get("accounts") or {}).items()):
            v = bal.get("balance") if isinstance(bal, dict) else bal
            cash.row([ename, acct, _n(v)])
        cash.row([ename, "Total", _n(c.get("total"))], fill=FILL_BAND)

        # ── suspense ──
        sj = _json(os.path.join(books, "suspense.json"), {})
        items = [i for i in (sj if isinstance(sj, list) else list(sj.values()))
                 if isinstance(i, dict)]
        agg = collections.defaultdict(lambda: [0, 0.0])
        naked = 0
        for i in items:
            reason = i.get("reason") or "(no reason recorded)"
            if not i.get("reason") or not i.get("missing"):
                naked += 1
            amt = _n(i.get("amount"))
            agg[reason][0] += 1
            agg[reason][1] += abs(amt or 0)
            susp.row([eid, i.get("date"), i.get("desc"), amt, i.get("event"),
                      i.get("status"), reason, WHO_FIXES.get(reason, "?"),
                      i.get("says") or "", i.get("remedy") or "",
                      "; ".join(str(x) for x in (i.get("missing") or []))[:300]],
                     fill=FILL_WARN if reason == "(no reason recorded)" else None)
        for reason, (n, v) in sorted(agg.items(), key=lambda kv: -kv[1][1]):
            sreason.row([eid, reason, WHO_FIXES.get(reason, "?"), n, v],
                        fill=FILL_WARN if reason == "(no reason recorded)" else None)

        # ── events ──
        events = _jsonl(os.path.join(books, "events.jsonl"))
        be = collections.defaultdict(lambda: [0, 0.0, 0, collections.Counter()])
        for r in events:
            if r.get("event") not in BANK_EVENTS:
                continue
            k = (r.get("event"), r.get("status"))
            be[k][0] += 1
            be[k][1] += abs(_n(r.get("amount")) or 0)
            ev = r.get("evidence") or []
            if any(str(a).endswith("interest-ties") for a in ev):
                be[k][2] += 1
            for a in ev:
                be[k][3][a] += 1
        for (evt, st), (n, v, ties, atoms) in sorted(be.items()):
            bank.row([eid, evt, st, n, v, ties,
                      ", ".join("%s x%d" % kv for kv in atoms.most_common(6))],
                     fill=FILL_GOOD if st in ("CORROBORATED", "PROVEN") else None)

        # ── decisions: routes + IFRS ──
        decisions = _jsonl(os.path.join(books, "decisions.jsonl"))
        rc = collections.Counter()
        std = collections.Counter()
        paras = collections.defaultdict(set)
        for d in decisions:
            r = d.get("route") or ("onboarding: %s" % (d.get("kind") or "").lower())
            rc[r] += 1
            s = (d.get("standard") or "").strip()
            if s and s not in ("-", "—") and not s.upper().startswith("FER "):
                std[s] += 1
                if d.get("paragraph"):
                    paras[s].add(str(d["paragraph"])[:70])
        for r, n in rc.most_common():
            routes.row([eid, r, n])
        for s, n in std.most_common():
            depth = "judgement (3+ paras)" if len(paras[s]) >= 3 else "lookup (1-2 paras)"
            ifrs.row([eid, s, n, len(paras[s]), depth, " | ".join(sorted(paras[s]))[:900]],
                     fill=FILL_GOOD if len(paras[s]) >= 3 else None)

        # ── register + master (the Transactions and Master data screens) ──
        reg_rows, _ = rg.rows_for(p, root)
        for r in reg_rows:
            txn.row([eid, r.get("date"), r.get("description"), r.get("counterparty"),
                     r.get("category"), r.get("status"), _n(r.get("amount")),
                     r.get("standard"), r.get("paragraph"), r.get("route"),
                     ", ".join(r.get("accounts") or [])[:300]])
        for m in rg.master(p, root):
            master.row([eid, m.get("display") or m.get("name"), m.get("role"),
                        m.get("purchases"), _n(m.get("purchase_value")),
                        m.get("contracts"), _n(m.get("contract_value")),
                        _n(m.get("payable_open")), _n(m.get("receivable_open")),
                        m.get("parked"), m.get("first_buy") or m.get("first_sale"),
                        m.get("last_buy") or m.get("last_sale")])

        # ── health ──
        stages = _json(os.path.join(books, "llm_stages.json"), {})
        ss = stages.get("summary") or {}
        slow = (stages.get("slowest") or [{}])[0]
        health.row([eid, gate.get("mode"), len(gate.get("open_periods") or []),
                    gate.get("closed_through") or "nothing sealed",
                    ss.get("attempts"), ss.get("timeouts"), ss.get("retries"),
                    ss.get("refused_open"), slow.get("seconds"), slow.get("task"),
                    " | ".join(b.get("blocker", "") for b in gate.get("blockers") or [])])

        # ── the dashboard badges, verbatim ──
        badge = api.summary(root)
        fc = snap.get("forecast") or {}
        opt = _n(opex.get("total"))
        pe = per.get(eid) or {}
        sumry = (pe.get("summary") or {})
        tie = "yes" if abs((_n(tdr) or 0) - (_n(tcr) or 0)) < 0.01 else "NO"
        summ.row([ename, rev, opt, (rev or 0) - (opt or 0), _n(c.get("total")),
                  _n((snap.get("revenue") or {}).get("deferred_balance")),
                  _n(fc.get("runway_months")),
                  len(_jsonl(os.path.join(books, "journal.jsonl"))), len(decisions),
                  len(events), sumry.get("months_worked"),
                  sumry.get("months_closed"), badge.get("questions"),
                  badge.get("material_questions"), _n(badge.get("unresolved_value")),
                  len(items), naked, _n(tdr), _n(tcr), tie,
                  ss.get("attempts"), ss.get("timeouts"), _n(pe.get("secs"))],
                 fill=FILL_WARN if tie == "NO" else None)
        totals["rev"] += rev or 0
        totals["opex"] += opt or 0
        totals["cash"] += _n(c.get("total")) or 0
        totals["parked"] += len(items)
        totals["naked"] += naked
        totals["unres"] += _n(badge.get("unresolved_value")) or 0

    r = summ.row(["ALL ENTITIES", totals["rev"], totals["opex"],
                  totals["rev"] - totals["opex"], totals["cash"], None, None, None, None,
                  None, None, None, None, None, totals["unres"], totals["parked"],
                  totals["naked"]], fill=FILL_BAND)
    for col in range(1, 24):
        summ.ws.cell(row=r, column=col).font = Font(bold=True)

    # ── the issues this run surfaced, so they travel with the numbers ──
    iss = Sheet(wb, "Known issues", banner, ["#", "Issue", "Status", "Where"],
                [4, 100, 22, 46])
    for i, (issue, status, where) in enumerate([
        ("Parked rows with no reason code: the cost-review park site was stamped after "
         "this run had imported the module, so its rows still carry none",
         "fixed in tree, next run", "orchestrator/cost_review.py"),
        ("'JOHN LEWIS CARDIFF' identified as PERSON_PAYMENT - a department store matching "
         "the human-name shape", "open", "fer/detectors.py person pattern"),
        ("P&L UNDERSTATED IN COVERAGE MODE: revenue, depreciation and prepayment releases "
         "post only at close (Temporal Register tick runs from closing.py), and no period "
         "closed - so scheduled releases already due never reached the P&L. Read revenue "
         "here as a floor, not a result", "open - coverage limitation", "orchestrator/closing.py"),
        ("Nothing sealed in any entity: blocked on material suspense, an unreconciled tax "
         "payable and a control break", "open - expected in coverage", "close gate"),
        ("IFRS 16 and IFRS 9 reached through one paragraph each - recognised, not reasoned",
         "open - roadmap", "the Mind"),
        ("LLM timeouts ~7.6% of calls; all bounded by the row budget, breaker never tripped",
         "monitored", "navigator/switchboard.py"),
        ("Six dashboard fetches render a failed request as 0 (.catch(() => null))",
         "open", "frontend-display/index.html"),
        ("Saboteur mutation sweep not completed this session", "open", "tools/saboteur.py"),
        ("Old report tools read the previous corpus layout and cannot open this run",
         "superseded by this workbook", "tools/testdata_*.py"),
    ], 1):
        iss.row([i, issue, status, where])

    for s in (summ, tb, pnl, cash, susp, sreason, bank, ifrs, routes, txn, master,
              health, iss):
        s.close()

    out = os.path.join(run_dir, "PEPPER_REPORT_%s.xlsx" % run_name)
    wb.save(out)
    print("-> %s" % out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
