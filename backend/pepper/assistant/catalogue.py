"""The ONLY things the reporting assistant can ask of the books.

READ-ONLY BY CONSTRUCTION. Each query reads the journal, the decisions and the registers
and returns rows. None of them can post, and the planner cannot reach anything that is
not in QUERIES - so "a report request cannot change the books" is a property of this
file, not a promise in a prompt.

EVERY FIGURE CARRIES ITS SOURCES. A row's `refs` are the journal entries (their chain
hashes) and decisions behind it, so a number in a workbook opens onto the records that
made it. Refs stay on this machine: the model is sent totals, never refs.

A GAP IS A RESULT, NOT A ZERO. A query about data the books do not hold returns
`missing` with the question to ask - "no usage records" is an answer, and £0.00 of
consumption would be a lie. Consumption is never inferred from cash.

NAMES. Business names are reported as the books hold them. A counterparty that looks like
a private individual is masked to "Individual N" before anything leaves - the rule the
payroll path already follows (vendor_mind.looks_personal).
"""
import re
from collections import OrderedDict
from decimal import Decimal

from ..ledger import presentation as pres
from ..mesh import vendor_mind as vm

ZERO = Decimal("0.00")
COS = "Cost of sales"
MONTH = re.compile(r"^\d{4}-\d{2}$")
#: what a bank prints around a name - the payment rail, the direction, the card - never
#: part of who was paid ("FPS DIRECTOR LOAN IN WGMKB7U" -> "Director Loan")
_RAIL = frozenset(("fps", "bacs", "chaps", "wire", "dd", "so", "tfr", "trf", "bgc", "card",
                   "pos", "in", "out", "payment", "to", "from", "ref"))
# contract ids look like "workbook:ch_5ay2m9qewwm7eq" and sit inside refs, details and
# register memos ("rev:workbook:ch_...:PERIOD:2024-07-28") - found by lookup, not by scan
_IDISH = re.compile(r"[A-Za-z0-9_.\-]+(?::[A-Za-z0-9_.\-]+)*")


# ---------------------------------------------------------------- the spine
class Books:
    """One company's books, read once per task. Holds nothing it did not read."""

    def __init__(self, pep):
        self.p = pep
        self.coa = getattr(pep.ledger, "coa", {}) or {}
        self.captions = getattr(pep.ledger, "captions", None) or {}
        self.entries = pep.journal_records()
        self.decisions = {d.get("decision_id"): d for d in (pep._decisions() or [])
                          if d.get("decision_id")}
        self.contracts = dict(getattr(pep, "revenue_contracts", None) or
                              _load_contracts(pep))
        self._people = {}                 # real name -> "Individual N", local only
        self._cp = {}                     # entry hash -> counterparty, once per task

    # which accounts are which - the engine's own definitions, not new ones
    def revenue_accounts(self):
        return sorted(a for a, k in self.coa.items()
                      if k == "income" and a.lower().startswith("revenue"))

    def cos_accounts(self):
        return sorted(a for a, k in self.coa.items() if k == "expense" and
                      (self.captions.get(a) or pres.STATUTORY.get(a)) == COS)

    def expense_accounts(self):
        return sorted(a for a, k in self.coa.items() if k == "expense")

    def months(self):
        ms = sorted({str(e.get("date") or "")[:7] for e in self.entries
                     if MONTH.match(str(e.get("date") or "")[:7])})
        return ms

    # who an entry was with
    def counterparty(self, e):
        k = e.get("hash") or id(e)
        if k not in self._cp:
            self._cp[k] = self._counterparty(e)
        return self._cp[k]

    def _contract_in(self, text):
        for tok in _IDISH.findall(text):
            parts = tok.split(":")
            # every contiguous run of the colon-separated parts: "rev:workbook:ch_x:P"
            # contains "workbook:ch_x", which is the key
            for i in range(len(parts)):
                for j in range(i + 1, min(len(parts), i + 3) + 1):
                    c = self.contracts.get(":".join(parts[i:j]))
                    if c is not None:
                        return c
        return None

    def _counterparty(self, e):
        d = self.decisions.get(e.get("did")) or {}
        text = " ".join(str(x or "") for x in (d.get("ref"), d.get("detail"),
                                                e.get("narrative")))
        c = self._contract_in(text)                            # revenue: the contract
        if c is not None:
            return self._name(c.get("customer_id") or c.get("contract_id"))
        if d.get("counterparty"):
            return self._name(d["counterparty"])
        desc = str(d.get("detail") or e.get("narrative") or "").split(" -> ")[0]
        try:
            hit = self.p.mind.resolve(desc) if getattr(self.p, "mind", None) else None
        except Exception:
            hit = None
        if hit and hit.get("canonical_name"):
            return self._name(hit["canonical_name"])
        from ..web import register as reg
        return self._name(reg.narrative_name(desc).title())

    @staticmethod
    def _tidy(name):
        """A name as a person would write it: no rail words, no references (a token with
        a digit in it), and title case where the bank shouted."""
        words = [w for w in str(name or "").split()
                 if not any(ch.isdigit() for ch in w)]
        # a trailing code with too few vowels to be a word: "QQZZYY", "NPHTZS", "EXKKLN"
        while len(words) > 1 and len(words[-1]) >= 5 and words[-1].isupper() and \
                sum(ch in "AEIOU" for ch in words[-1]) <= 1:
            words.pop()
        while words and words[0].lower() in _RAIL:
            words.pop(0)
        while words and words[-1].lower() in _RAIL:
            words.pop()
        out = " ".join(words) or str(name or "").strip()
        return out.title() if out.isupper() and " " in out else out

    def _name(self, name):
        name = self._tidy(name) or "(unnamed)"
        # THE DETECTOR READS BANK FEEDS, WHICH SHOUT. It requires capitals ("SARAH
        # MITCHELL") because prose does not, and a contract or invoice names a customer
        # "Sarah Mitchell" - which it passed as a business, straight into the prompt.
        # Asked in the feed's own form, the same rules answer correctly.
        if vm.looks_personal(name) or vm.looks_personal(name.upper()):
            if name not in self._people:
                self._people[name] = "Individual %d" % (len(self._people) + 1)
            return self._people[name]
        return name

    def lines(self, accounts, start="", end=""):
        """(entry, account, signed amount Dr+) for every line on `accounts` in range."""
        want = set(accounts)
        for e in self.entries:
            day = str(e.get("date") or "")[:10]
            if (start and day < start) or (end and day > end):
                continue
            for a, x, side in e.get("lines") or []:
                if a in want:
                    amt = Decimal(str(x))
                    yield e, a, (amt if side == "dr" else -amt)

    def ref_of(self, e):
        return {"entry": e.get("hash") or "", "decision": e.get("did") or "",
                "date": str(e.get("date") or "")[:10]}


def _load_contracts(pep):
    import json
    import os
    path = os.path.join(pep.root, "books", "revenue_contracts.json")
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def _bounds(args):
    start = str(args.get("start") or "")[:7]
    end = str(args.get("end") or "")[:7]
    s = (start + "-01") if MONTH.match(start) else ""
    e = (end + "-31") if MONTH.match(end) else ""
    return s, e


def _monthly(books, accounts, start, end, sign, by=None):
    """{(month, key): {amount, refs}} for lines on `accounts`, signed by `sign`."""
    cells = OrderedDict()
    for e, _a, amt in books.lines(accounts, start, end):
        month = str(e.get("date"))[:7]
        key = by(e) if by else "Total"
        cell = cells.setdefault((month, key), {"amount": ZERO, "refs": []})
        cell["amount"] += sign * amt
        cell["refs"].append(books.ref_of(e))
    return cells


def _rows_from(cells, label):
    rows = []
    for (month, key), c in sorted(cells.items()):
        rows.append({"month": month, label: key, "amount": c["amount"].quantize(ZERO),
                     "refs": c["refs"]})
    return rows


def _change(rows, key=None):
    """Month-on-month change, computed HERE so the model never has to do arithmetic."""
    prev = {}
    for r in rows:
        k = r.get(key) if key else "_"
        p = prev.get(k)
        if p is not None:
            r["change"] = (r["amount"] - p).quantize(ZERO)
            r["change_pct"] = (((r["amount"] - p) / abs(p) * 100).quantize(Decimal("0.1"))
                               if p else None)
        prev[k] = r["amount"]
    return rows


# ---------------------------------------------------------------- the queries
def q_coverage(books, args):
    """What these books hold, and for which months - read first, so a plan never asks
    for data that is not there."""
    usage = sum(1 for e in books.entries
                if (e.get("src") or {}).get("kind") == "usage")
    ms = books.months()
    open_susp = [i for i in (getattr(books.p, "suspense", None) or {}).values()
                 if i.get("state") == "open"]
    rows = [{"source": "Journal (all postings)", "records": len(books.entries),
             "first_month": ms[0] if ms else "", "last_month": ms[-1] if ms else ""},
            {"source": "Revenue contracts", "records": len(books.contracts)},
            {"source": "Usage records (customer credit consumption, in money)",
             "records": usage},
            {"source": "Capacity data in units (GPU-hours, tokens, seats)", "records": 0},
            {"source": "Unresolved items in suspense", "records": len(open_susp),
             "amount": sum((abs(Decimal(str(i.get("amount") or 0))) for i in open_susp),
                           ZERO).quantize(ZERO)}]
    missing = []
    if not usage:
        missing.append({"what": "usage records", "why": "no usage file has been sent for "
                        "this company, so credit consumption cannot be reported",
                        "ask": "send the usage/consumption export (one row per usage "
                               "event with an id, date and amount)"})
    missing.append({"what": "capacity data in units", "why": "Pepper holds money, not "
                    "operational units - GPU-hours, tokens or seats are not in the books",
                    "ask": "send the capacity/usage export from your platform if you want "
                           "consumption in units"})
    return {"rows": rows, "missing": missing}


def q_revenue_by_month(books, args):
    s, e = _bounds(args)
    by = args.get("by") == "customer"
    acc = books.revenue_accounts()
    if not acc:
        return {"rows": [], "missing": [{"what": "revenue", "why": "no revenue account",
                                         "ask": ""}]}
    cells = _monthly(books, acc, s, e, -1, by=books.counterparty if by else None)
    rows = _rows_from(cells, "customer" if by else "series")
    return {"rows": _change(rows, "customer" if by else None)}


def q_cost_of_sales_by_month(books, args):
    s, e = _bounds(args)
    by = args.get("by") == "provider"
    acc = books.cos_accounts()
    cells = _monthly(books, acc, s, e, 1, by=books.counterparty if by else None)
    rows = _rows_from(cells, "provider" if by else "series")
    return {"rows": _change(rows, "provider" if by else None),
            "note": "accounts presented as Cost of sales: " + ", ".join(acc)}


def q_expenses_by_month(books, args):
    s, e = _bounds(args)
    per = OrderedDict()
    for e_, a, amt in books.lines(books.expense_accounts(), s, e):
        k = (str(e_.get("date"))[:7], a)
        c = per.setdefault(k, {"amount": ZERO, "refs": []})
        c["amount"] += amt
        c["refs"].append(books.ref_of(e_))
    return {"rows": _change(_rows_from(per, "account"), "account")}


def q_usage_by_month(books, args):
    s, e = _bounds(args)
    cells = OrderedDict()
    for ent in books.entries:
        if (ent.get("src") or {}).get("kind") != "usage":
            continue
        day = str(ent.get("date") or "")[:10]
        if (s and day < s) or (e and day > e):
            continue
        amt = sum((Decimal(str(x)) for a, x, side in ent["lines"] if side == "dr"), ZERO)
        c = cells.setdefault((day[:7], "Total"), {"amount": ZERO, "refs": []})
        c["amount"] += amt
        c["refs"].append(books.ref_of(ent))
    if not cells:
        return {"rows": [], "missing": [{
            "what": "usage records", "why": "these books hold no usage records for the "
            "period; consumption is never estimated from payments",
            "ask": "send the usage/consumption export for the period"}]}
    return {"rows": _change(_rows_from(cells, "series")),
            "note": "customer credit consumed, in money (released from contract liability)"}


def q_margin_by_month(books, args):
    """Gross margin = revenue - cost of sales. The founder's definition (2026-09-29)."""
    s, e = _bounds(args)
    rev = _monthly(books, books.revenue_accounts(), s, e, -1)
    cos = _monthly(books, books.cos_accounts(), s, e, 1)
    months = sorted({m for m, _k in list(rev) + list(cos)})
    rows = []
    for m in months:
        r = rev.get((m, "Total"), {"amount": ZERO, "refs": []})
        c = cos.get((m, "Total"), {"amount": ZERO, "refs": []})
        gm = (r["amount"] - c["amount"]).quantize(ZERO)
        rows.append({"month": m, "revenue": r["amount"].quantize(ZERO),
                     "cost_of_sales": c["amount"].quantize(ZERO), "gross_margin": gm,
                     "gross_margin_pct": ((gm / r["amount"] * 100).quantize(Decimal("0.1"))
                                          if r["amount"] else None),
                     "amount": gm, "refs": r["refs"] + c["refs"]})
    # the change in EACH line, not only the margin - "revenue grew by X" is the first
    # thing an explanation says, and the model must be quoting that X, not computing it
    for i in range(1, len(rows)):
        for k in ("revenue", "cost_of_sales"):
            prev, now = rows[i - 1][k], rows[i][k]
            rows[i][k + "_change"] = (now - prev).quantize(ZERO)
            rows[i][k + "_change_pct"] = (((now - prev) / abs(prev) * 100)
                                          .quantize(Decimal("0.1")) if prev else None)
    return {"rows": _change(rows),
            "note": "gross margin = revenue - cost of sales (accounts presented as Cost of "
                    "sales: %s)" % ", ".join(books.cos_accounts())}


def q_balances(books, args):
    as_of = str(args.get("as_of") or "")[:10]
    tot = OrderedDict()
    for e in books.entries:
        if as_of and str(e.get("date") or "")[:10] > as_of:
            continue
        for a, x, side in e.get("lines") or []:
            t = tot.setdefault(a, {"amount": ZERO, "refs": []})
            t["amount"] += Decimal(str(x)) if side == "dr" else -Decimal(str(x))
            if len(t["refs"]) < 200:
                t["refs"].append(books.ref_of(e))
    rows = [{"account": a, "kind": books.coa.get(a, ""), "amount": t["amount"].quantize(ZERO),
             "refs": t["refs"]} for a, t in sorted(tot.items()) if t["amount"] != 0]
    return {"rows": rows, "note": "debit positive, credit negative, as of %s"
                                  % (as_of or "the latest posting")}


# ---------------------------------------------------------------- who, not which line
#
# A caption total ("Cost of sales 135,824.51") is a number the owner can already read off
# the P&L - an answer built on it tells them nothing. What they cannot see at a glance is
# WHO: which business the money went to, how concentrated it is, who is new, who moved,
# and what is still sitting unanswered in the Inbox and therefore missing from every
# total. These three queries hand the model that altitude - the engine is counterparty-
# wise, and the assistant must be too. All arithmetic stays here.

#: journal entries that are a payment with someone (a bank row, a transfer pair); the
#: rest - accruals, releases, contract recognition - have no "who" to report
_PAID = ("row", "pair")


def _pct(part, whole):
    return (part / whole * 100).quantize(Decimal("0.1")) if whole else None


def _period_revenue(books, s, e):
    return sum((-amt for _e, _a, amt in books.lines(books.revenue_accounts(), s, e)), ZERO)


def q_spend_by_counterparty(books, args):
    """Who the money went to: expense lines grouped by the business paid, largest first,
    each with its share of all costs and of revenue, and its change on the month before."""
    s, e = _bounds(args)
    per, book_entries, total = OrderedDict(), ZERO, ZERO
    for ent, acc, amt in books.lines(books.expense_accounts(), s, e):
        total += amt
        if (ent.get("src") or {}).get("kind") not in _PAID:
            book_entries += amt
            continue
        who = ("Payroll (wages, tax and pension)" if acc == "Staff costs"
               else books.counterparty(ent))
        c = per.setdefault(who, {"amount": ZERO, "months": {}, "accounts": {}, "refs": []})
        m = str(ent.get("date"))[:7]
        c["amount"] += amt
        c["months"][m] = c["months"].get(m, ZERO) + amt
        c["accounts"][acc] = c["accounts"].get(acc, ZERO) + amt
        c["refs"].append(books.ref_of(ent))
    revenue = _period_revenue(books, s, e)
    first_ever = {}
    for ent, acc, _amt in books.lines(books.expense_accounts()):
        if (ent.get("src") or {}).get("kind") in _PAID:
            who = ("Payroll (wages, tax and pension)" if acc == "Staff costs"
                   else books.counterparty(ent))
            m = str(ent.get("date"))[:7]
            if who not in first_ever or m < first_ever[who]:
                first_ever[who] = m
    months = sorted({m for c in per.values() for m in c["months"]})
    last, prev = (months[-1] if months else None), (months[-2] if len(months) > 1 else None)
    rows = []
    for who, c in sorted(per.items(), key=lambda kv: -kv[1]["amount"]):
        if c["amount"] <= 0:
            continue
        r = {"counterparty": who, "amount": c["amount"].quantize(ZERO),
             "share_of_costs_pct": _pct(c["amount"], total),
             "share_of_revenue_pct": _pct(c["amount"], revenue),
             "mainly": max(c["accounts"].items(), key=lambda kv: kv[1])[0],
             "first_paid": first_ever.get(who, min(c["months"])), "refs": c["refs"]}
        if last:
            now, before = c["months"].get(last, ZERO), c["months"].get(prev, ZERO)
            r.update({"last_month": last, "last_month_amount": now.quantize(ZERO)})
            if prev:
                r["change_on_previous_month"] = (now - before).quantize(ZERO)
        rows.append(r)
    return {"rows": rows,
            "note": "period costs %s, of which %s are book entries with no counterparty "
                    "(accruals, depreciation, releases); revenue %s"
                    % (total.quantize(ZERO), book_entries.quantize(ZERO),
                       revenue.quantize(ZERO))}


def _inbox_groups(books, s="", e=""):
    from ..web import register as reg
    groups = OrderedDict()
    for bid, it in (getattr(books.p, "suspense", None) or {}).items():
        if it.get("state") != "open":
            continue
        desc = str(it.get("desc") or "")
        try:
            hit = books.p.mind.resolve(desc) if getattr(books.p, "mind", None) else None
        except Exception:
            hit = None
        who = books._name((hit or {}).get("canonical_name")
                          or reg.narrative_name(desc).title())
        amt = Decimal(str(it.get("amount") or 0))
        g = groups.setdefault(who, {"out": ZERO, "in": ZERO, "out_in_period": ZERO,
                                    "items": 0, "oldest": "", "refs": []})
        g["out" if amt < 0 else "in"] += abs(amt)
        day0 = str(it.get("date") or "")[:10]
        if amt < 0 and (not day0 or ((not s or day0 >= s) and (not e or day0 <= e))):
            g["out_in_period"] += abs(amt)
        g["items"] += 1
        day = str(it.get("date") or "")[:10]
        if day and (not g["oldest"] or day < g["oldest"]):
            g["oldest"] = day
        g["refs"].append({"suspense": bid, "date": day})
    return groups


def q_waiting_in_inbox(books, args):
    """What is still waiting for the owner's answer, by business. NONE of it is in any
    P&L total yet - so a cost or revenue figure is understated by exactly this much
    until it is answered."""
    s, e = _bounds(args)
    costs = sum((amt for _e, _a, amt in books.lines(books.expense_accounts(), s, e)), ZERO)
    rows = []
    groups = _inbox_groups(books, s, e)
    for who, g in sorted(groups.items(),
                         key=lambda kv: -(kv[1]["out"] + kv[1]["in"])):
        rows.append({"counterparty": who, "amount": (g["out"] + g["in"]).quantize(ZERO),
                     "paid_out": g["out"].quantize(ZERO), "received": g["in"].quantize(ZERO),
                     "items": g["items"], "oldest": g["oldest"],
                     "paid_out_in_period": g["out_in_period"].quantize(ZERO),
                     "refs": g["refs"]})
    out_total = sum((r["paid_out"] for r in rows), ZERO)
    in_period = sum((r["paid_out_in_period"] for r in rows), ZERO)
    # LIKE FOR LIKE: only what was paid inside the period is compared with its costs
    return {"rows": rows, "paid_out_total": out_total, "paid_out_in_period": in_period,
            "period_costs": costs.quantize(ZERO),
            "in_period_share_of_costs_pct": _pct(in_period, costs),
            "note": "%d business(es), %s paid out in all and not yet in any cost total; "
                    "%s of it paid in the period asked about (%s%% of that period's costs "
                    "%s)" % (len(rows), out_total, in_period, _pct(in_period, costs),
                             costs.quantize(ZERO))}


def q_signals(books, args):
    """Facts worth telling the owner that no single statement line shows: concentration,
    what is missing from the totals, who is new, who moved. Computed here, in full
    sentences with their figures, so the model narrates and never derives."""
    spend = q_spend_by_counterparty(books, args)["rows"]
    waiting = q_waiting_in_inbox(books, args)
    rev = q_revenue_by_month(books, dict(args, by="customer"))["rows"]
    s, e = _bounds(args)
    costs = sum((amt for _e, _a, amt in books.lines(books.expense_accounts(), s, e)), ZERO)
    rows = []

    def add(kind, text, amount, **kw):
        rows.append(dict({"signal": kind, "text": text, "amount": amount}, **kw))
    if spend:
        top = spend[:3]
        share = sum((r["amount"] for r in top), ZERO)
        add("supplier_concentration",
            "%s take %s of all costs (%s%%)" % (", ".join(r["counterparty"] for r in top),
                                                share, _pct(share, costs)),
            share, share_pct=_pct(share, costs), names=[r["counterparty"] for r in top])
        movers = [r for r in spend if r.get("change_on_previous_month")]
        if movers:
            m = max(movers, key=lambda r: abs(r["change_on_previous_month"]))
            add("biggest_mover", "%s moved by %s in %s against the month before"
                % (m["counterparty"], m["change_on_previous_month"], m["last_month"]),
                m["change_on_previous_month"], names=[m["counterparty"]])
        last = max(r.get("last_month") or "" for r in spend)
        new = [r for r in spend if r["first_paid"] == last and last]
        if new:
            amt = sum((r["amount"] for r in new), ZERO)
            add("new_suppliers", "%d supplier(s) first paid in %s: %s, %s in total"
                % (len(new), last, ", ".join(r["counterparty"] for r in new[:5]), amt),
                amt, names=[r["counterparty"] for r in new[:5]])
    if waiting["rows"]:
        out, inp = waiting["paid_out_total"], waiting["paid_out_in_period"]
        big = [r for r in waiting["rows"] if r["paid_out"]][:3]
        if out:
            add("unanswered_costs",
                "%s paid out is waiting for an answer in the Inbox and is in no cost total "
                "yet - %s of it paid in this period, %s%% of the period's costs; largest: %s"
                % (out, inp, waiting["in_period_share_of_costs_pct"],
                   ", ".join("%s %s" % (r["counterparty"], r["paid_out"]) for r in big)),
                out, in_period=inp, share_pct=waiting["in_period_share_of_costs_pct"],
                names=[r["counterparty"] for r in big])
    if rev:
        per = OrderedDict()
        for r in rev:
            per[r["customer"]] = per.get(r["customer"], ZERO) + r["amount"]
        total = sum(per.values(), ZERO)
        top = max(per.items(), key=lambda kv: kv[1])
        add("revenue_concentration", "%s brings %s, %s%% of revenue"
            % (top[0], top[1].quantize(ZERO), _pct(top[1], total)), top[1].quantize(ZERO),
            share_pct=_pct(top[1], total), names=[top[0]])
    return {"rows": rows, "note": "worth telling - pick the ones that answer the question"}


# name -> (function, description for the planner, allowed args and their kinds)
QUERIES = OrderedDict([
    ("coverage", (q_coverage, "What data these books hold and for which months, and "
                  "what is missing. ALWAYS include this.", {})),
    ("revenue_by_month", (q_revenue_by_month, "Revenue earned per month (accrual), "
                          "optionally by customer.",
                          {"start": "month", "end": "month", "by": ["total", "customer"]})),
    ("cost_of_sales_by_month", (q_cost_of_sales_by_month, "Cost of sales per month - the "
                                "provider costs of delivering the service - optionally by "
                                "provider.",
                                {"start": "month", "end": "month",
                                 "by": ["total", "provider"]})),
    ("expenses_by_month", (q_expenses_by_month, "Every expense account per month.",
                           {"start": "month", "end": "month"})),
    ("usage_by_month", (q_usage_by_month, "Customer credit consumption per month, in "
                        "money, from usage records. Reports missing if there are none.",
                        {"start": "month", "end": "month"})),
    ("margin_by_month", (q_margin_by_month, "Revenue, cost of sales, gross margin and "
                         "gross margin % per month, with month-on-month change.",
                         {"start": "month", "end": "month"})),
    ("balances", (q_balances, "Every account balance at a date.", {"as_of": "date"})),
    ("spend_by_counterparty", (q_spend_by_counterparty, "WHO the money went to: costs by "
                               "business paid, largest first, with share of costs and of "
                               "revenue and change on the previous month. Use for any "
                               "question about suppliers, providers or what something "
                               "costs (AI, cloud, software, any vendor).",
                               {"start": "month", "end": "month"})),
    ("waiting_in_inbox", (q_waiting_in_inbox, "What is still waiting for the owner's answer, "
                          "by business, with amounts - none of it is in any total yet. "
                          "ALWAYS include this.", {"start": "month", "end": "month"})),
    ("signals", (q_signals, "Facts worth telling that no statement line shows: supplier and "
                 "customer concentration, unanswered costs, new suppliers, biggest mover. "
                 "ALWAYS include this.", {"start": "month", "end": "month"})),
])


def clean_args(name, args):
    """Only the arguments a query declares, of the kind it declares. Anything else the
    model produced is dropped, never passed through."""
    spec = QUERIES[name][2]
    out = {}
    for k, kind in spec.items():
        v = (args or {}).get(k)
        if v in (None, ""):
            continue
        v = str(v)
        if kind == "month" and MONTH.match(v[:7]):
            out[k] = v[:7]
        elif kind == "date" and re.match(r"^\d{4}-\d{2}-\d{2}$", v[:10]):
            out[k] = v[:10]
        elif isinstance(kind, list) and v in kind:
            out[k] = v
    return out


def run(books, name, args):
    if name not in QUERIES:
        raise KeyError("no query %r" % name)
    args = clean_args(name, args)
    out = QUERIES[name][0](books, args)
    out.update(query=name, args=args)
    return out


def for_model(result, max_rows=120):
    """What the model may see of a result: the figures, never the refs, and business
    names only (people were masked in `Books._name`). Long results are cut to the
    largest rows - the model explains, it does not need every line."""
    rows = [{k: (str(v) if isinstance(v, Decimal) else v) for k, v in r.items()
             if k != "refs"} for r in result.get("rows") or []]
    cut = len(rows) > max_rows
    if cut:
        rows = sorted(rows, key=lambda r: -abs(float(r.get("amount") or 0)))[:max_rows]
    # a query's own totals ride as figures, so a model quoting one is checked against it
    totals = dict((k, str(v)) for k, v in result.items() if isinstance(v, Decimal))
    return {"query": result.get("query"), "args": result.get("args"),
            "rows": rows, "truncated_to_largest": max_rows if cut else None,
            "totals": totals or None,
            "note": result.get("note"), "missing": result.get("missing") or []}
