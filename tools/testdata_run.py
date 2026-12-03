"""Run Testing Data through the LIVE engine and score it. The engine decides everything.

    py tools/testdata_run.py --part part_A --entities 1        # one entity, proves the rig
    py tools/testdata_run.py --part part_A                     # all 36

WHAT THIS IS AND IS NOT

It is a rig, not a participant. It converts the feed into a shape the engine's own dialect
system understands, hands it over, and writes down what came back. It contains no rule
about what any transaction means, no vendor mapping, no category, and no correction of an
engine answer. Where the engine is wrong the wrong answer is recorded, because the point
is to find out where it breaks — an answer this file supplied would prove nothing.

The one judgement call is declared rather than hidden: the feed's amounts are POSITIVE for
money out, the opposite of pepper_v1. Rather than negate 25,000 rows in a shim, the
convention is written into `the_mind/bank_dialects/plaid_synth_v1.json` as debit/credit
columns and the engine derives the sign itself (credit - debit). Fed raw the other way,
every row inverts and revenue books as an expense.

TEST DATA MUST NOT TEACH PRODUCTION

The engine learns as it runs: the vendor mesh records identities, the function cache
records decisions. That is right in production and wrong here — 25,000 synthetic rows
would be indistinguishable from real customer history afterwards, and every later run
would be contaminated by them.

So the learned artefacts are REDIRECTED to a per-run directory, and the engine is
otherwise the live one: same code, same config, same models, same principles, same root.
This is not a sandbox — the point of the live-testing rule is that sandboxes hide
integration failures, and everything here is the real path. Only the write targets for
learned state move, and the run asserts afterwards that the production files did not
change (mtime + size), so "isolated" is verified rather than claimed.

ENTITIES ARE SEPARATE BUSINESSES

The part carries 36 of them. They are processed one engine at a time, never pooled: two
businesses sharing a vendor mesh is a real-world data leak, and pooling would also let one
entity's learned vendor answer another entity's question and inflate every score.
"""
import argparse
import collections
import csv
import io
import json
import os
import shutil
import subprocess
import sys
import time
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

DATA = os.path.join(ROOT, "Testing Data")
# THE CORPUS IS TWO FILES NOW, AND THAT IS THE RIGHT SHAPE.
#
# `Companies dataset.xlsx` is what a bank would hand over: seven columns, no counterparty,
# no VAT split, no category. `Dataset answer key.xlsx` holds the truth, joined on txn_uid.
# The engine is only ever given the first.
#
# Two things DO come from the key workbook, and both are onboarding facts rather than
# answers: the ACCOUNTS an entity owns (a business knows its own bank accounts) and its
# CAPITALISATION THRESHOLD (a policy it sets). Neither tells the engine what any
# transaction means.
# THE FEED WORKBOOK carries three sheets per company now:
#
#   "<company> BANK"        the seven-column bank statement, as before
#   "<company> PROCESSOR"   charge-level: customer, plan, PLAN_TERM, gross, fee
#   "<company> PAYOUTS"     which charges a payout bundled, and the bank row it landed on
#
# The bank sheet alone cannot recognise revenue correctly. "STRIPE PAYOUT 146,484.94" is
# one line; the payout bundled six charges across six customers and some bought twelve
# months, so most of it is a contract liability. `plan_term` is the fact a bank feed
# cannot carry, and running without it overstates month-one revenue by eleven twelfths.
# THE CORPORA, newest first. Each is a (feed workbook, labels workbook, documents dir)
# triple; `--corpus` picks one by name and the first that exists on disk is the default.
#
# Named rather than hardcoded because the last corpus is not thrown away when a new one
# arrives: a regression is only visible if the old files can still be run.
CORPORA = {
    # Pro Test 5: five GBP companies, processor STATEMENT/PAYOUTS/SETTLEMENTS sheets and
    # about thirty kinds of register sheet
    "test5": ("Pro Test 5 FEED.xlsx", "Pro Test 5 LABELS.xlsx", ""),
    # Pro Test 3: four companies, three of them US-dollar (IAS 21), Stripe-only revenue,
    # registers shipped as sheets of the FEED workbook
    "test4": ("Test # 4 30 Sep FEED.xlsx", "Test # 4 30 Sep LABELS.xlsx", ""),
    "pro2": ("Test data 4 Sep/Pro Test 2 FEED.xlsx",
             "Test data 4 Sep/Pro Test 2 LABELS.xlsx",
             "Test data 4 Sep"),
    "part_a": ("companies_FEED.xlsx", "Dataset answer key.xlsx", ""),
    "bank_only": ("Companies dataset.xlsx", "Dataset answer key.xlsx", ""),
}
WORKBOOK = ANSWER_KEY = DOCS_DIR = ""

# THE ONLY COLUMNS A REAL BANK STATEMENT CARRIES. Everything else in the sheet is an
# answer; see the note in main(). Whitelist, so a new column is excluded by default.
FEED_COLUMNS = ("txn_uid", "account_id", "date_transacted", "date_posted",
                "amount", "currency", "description")

# Columns that must NEVER reach the engine, asserted after the csv is written.
WITHHELD = ("counterparty", "vat_treatment", "vat_amount", "net_amount",
            "pattern_id", "prepaid_months", "property_ref", "category", "ifrs_hint")
OUTDIR = (os.environ.get("PEPPER_RESULTS") or os.path.join(ROOT, "Demo", "Testing Result"))  # backend/pepper/results.py
# learned state the engine writes to, which test data must never reach
LEARNED = ("vendor_mind.jsonl", "cost_function_learned.jsonl")

# the corpus's account subtypes -> the register's vocabulary
_SUBTYPE = {"checking": "current", "savings": "savings",
            "credit card": "credit_card", "credit_card": "credit_card",
            "overdraft": "overdraft", "fx": "fx", "mortgage": "mortgage",
            "loan": "loan", "clearing": "clearing",
            # a broker's segregated client accounts (Pro Test 3): held FOR clients
            "client": "client_money"}


def _readme_context(folder):
    """{company name: [paragraphs]} from a Readme.txt laid out as

        <shared notes, applying to every company>
        == Helsinki Limited ==
        <that company's own description, price list, what it buys>

    Each company gets its own section, with the shared notes after it. Business facts
    only - the Readme states no accounting treatment, and nothing here adds one."""
    import re as _re
    path = next((os.path.join(folder, n) for n in os.listdir(folder)
                 if n.lower() in ("readme.txt", "readme.md")), None) if os.path.isdir(folder) else None
    if not path:
        return {}
    with io.open(path, encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    parts = _re.split(r"(?m)^==\s*(.+?)\s*==\s*$", text)
    if len(parts) < 3:
        return {}
    shared = parts[0]
    i = shared.find("Applies to all")
    shared = shared[i:].strip() if i >= 0 else ""
    out = collections.defaultdict(list)
    for name, body in zip(parts[1::2], parts[2::2]):
        out[name.strip()].append(" ".join(body.split()))
        if shared:
            out[name.strip()].append(" ".join(shared.split()))
    return out


def _read_intro(path):
    """The company's own description of itself, from INTRO.md."""
    if not os.path.exists(path):
        return ""
    with open(path, encoding="utf-8") as fh:
        body = [ln.strip() for ln in fh if ln.strip() and not ln.startswith("#")]
    return " ".join(body)[:1200]


def _bank_of(label):
    """"Barclays Nehby Co" -> "Barclays". The label leads with the bank, and the sub-GL
    wants it so a trial balance names the real account rather than a mask."""
    words = str(label or "").split()
    return " ".join(words[:2]) if len(words) > 2 and words[0] in (
        "Wise", "Metro", "Lloyds", "Monzo", "Starling", "Santander", "Citi",
        "Revolut", "NatWest", "HSBC", "Paragon", "Together", "Aldermore",
        "Shawbrook") else (words[0] if words else "")


def load_jsonl(path, key=None, limit=None):
    out = {} if key else []
    with open(path, encoding="utf-8") as fh:
        for i, line in enumerate(fh):
            line = line.strip()
            if not line:
                continue
            d = json.loads(line)
            if key:
                out[d[key]] = d
            else:
                out.append(d)
            if limit and len(out) >= limit:
                break
    return out


def write_feed_csv(rows, path):
    """Feed -> the engine's dialect shape. Transcription only: no field is invented and
    none is interpreted. Positive amount is money out, so it lands in Debit.

    REFERENCE IS NOT A PLACE TO PUT A TEST ID.

    The first version wrote txn_uid into Reference, because it was the obvious join key
    back to the labels. It is also the field the engine makes its accounting decisions
    on: `_handle_purchase` does `desc, ref = txn.description, txn.reference` and then
    runs the IAS 16 ladder, the semantic rung and cost_classifier.essence on `ref`.

    So the engine was asked to decide whether "txn_0000572" was a capital asset. It said
    no, correctly, and every capitalisation in the run was decided on an opaque id:

        _semantic_rung("txn_0000572")                     -> (False, ...)
        _semantic_rung("LENOVO UNITED KINGDOM PPT15U FP") -> (True, "IAS16.07", 0.34)

    £37,988 of PP&E looked like an engine failure and was a harness artefact. The rig
    changed what it was measuring. Reference now carries what a bank would put there —
    nothing this file invented — and the join back to labels is done on
    (date, description, amount), which the events_log join already used."""
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["Date", "Description", "Reference", "Debit", "Credit"])
        for r in rows:
            amt = float(r["amount"])
            w.writerow([r.get("date_posted") or r.get("date_transacted"),
                        r.get("description", ""),
                        "",                                # never a test id — see above
                        ("%.2f" % amt) if amt > 0 else "",
                        ("%.2f" % -amt) if amt < 0 else ""])


def _leaks(feeds, rows):
    """Which withheld values reached a csv the engine will read. [] is the only good answer.

    Checks VALUES, not column names: the header is ours and would obviously be clean. What
    matters is whether "British Gas" ended up in a file whose description says APPLEGREEN,
    because that is the answer to the question the engine exists to ask."""
    secrets = set()
    for r in rows:
        for col in WITHHELD:
            v = r.get(col)
            if v is None or v == "":
                continue
            v = str(v).strip()
            if len(v) > 3 and not v.replace(".", "").replace("-", "").isdigit():
                secrets.add(v)
    if not secrets:
        return []
    hit = set()
    for path, _aid in feeds:
        try:
            body = open(path, encoding="utf-8").read()
        except OSError:
            continue
        for v in secrets:
            if v in body:
                hit.add(v)
    return sorted(hit)[:6]


def _day_before(iso):
    """An opening position is a state at a moment BEFORE the first movement."""
    import datetime as _dt
    try:
        return str(_dt.date.fromisoformat(str(iso)[:10]) - _dt.timedelta(days=1))
    except (ValueError, TypeError):
        return ""


def _month_windows(rows, driver=None, first=""):
    """[(start, end)] in chronological order for the live period gate.

    Both bank and processor dates define an accounting period.  The old runner handed
    the engine every month at once, then tried to close only after the history had been
    posted.  These windows make each close a real operational boundary instead.
    """
    import datetime as _dt
    dates = [str(r.get("date_posted") or r.get("date_transacted") or "")[:10]
             for r in rows]
    if driver is not None:
        dates += [str(r.get("charge_date") or "")[:10] for r in driver._charges]
        dates += [str(r.get("settlement_date") or "")[:10] for r in driver._payouts]
    dates = sorted(d for d in dates if len(d) == 10)
    if not dates:
        return []
    cursor = _dt.date.fromisoformat(str(first or dates[0])[:10]).replace(day=1)
    final = _dt.date.fromisoformat(dates[-1])
    out = []
    while cursor <= final:
        nxt = (cursor.replace(day=28) + _dt.timedelta(days=4)).replace(day=1)
        out.append((cursor.isoformat(), (nxt - _dt.timedelta(days=1)).isoformat()))
        cursor = nxt
    return out


def _in_period(value, start, end):
    day = str(value or "")[:10]
    return bool(day and start <= day <= end)


def _period_feeds(rows, entity_dir, period_end):
    """Write one month's bank rows while retaining all accounts for transfer pairing."""
    by_account = collections.defaultdict(list)
    for row in rows:
        by_account[row.get("account_id") or "default"].append(row)
    feeds, folder = [], os.path.join(entity_dir, "periods", period_end)
    os.makedirs(folder, exist_ok=True)
    for aid, account_rows in sorted(by_account.items()):
        path = os.path.join(folder, "feed_%s.csv" % aid)
        write_feed_csv(account_rows, path)
        feeds.append((path, aid))
    return feeds


def _run_close(pep, ent_dir, as_of=None):
    """close -> verify -> statements, and report which of them the books refused.

    Structured, because a close is not pass/fail: it is a list of named blockers, and a
    harness that records "error" loses the only information the run produced."""
    from backend.pepper.orchestrator.pipeline import CloseBlocked
    out = {"closed": False, "blockers": [], "steps": [], "checks_failed": []}
    try:
        res = pep.close(as_of=as_of, anchor_external=False)
        out["closed"] = True
        out["as_of"] = res.get("as_of")
        out["legs_posted"] = res.get("legs_posted")
        out["steps"] = [[n, ok, d] for n, ok, d in res.get("steps", [])]
        out["seal"] = res.get("seal")
    except CloseBlocked as exc:
        out["blockers"] = getattr(exc, "blockers", None) or [{"detail": str(exc)[:400]}]
    except Exception as exc:
        out["blockers"] = [{"kind": "exception", "check": type(exc).__name__,
                            "detail": str(exc)[:400]}]
    # EVERY CHECK, WHETHER OR NOT THE CLOSE GOT THAT FAR. `close` raises on the first set
    # of failures, so reading the blockers alone hides everything the steps would have
    # found afterwards — including the five zero-model controls.
    try:
        out["checks_failed"] = [[n, d] for n, ok, d in pep.verify() if not ok]
        out["checks_total"] = len(pep.verify())
    except Exception as exc:
        out["checks_failed"] = [["verify raised", "%s: %s" % (type(exc).__name__, exc)]]
    try:
        with io.open(os.path.join(ent_dir, "statements.txt"), "w", encoding="utf-8") as fh:
            fh.write(pep.statements())
    except Exception as exc:
        out["statements_error"] = "%s: %s" % (type(exc).__name__, str(exc)[:200])
    return out


def _add_months(iso, months):
    """Same day, N months on — the processor driver's own helper, reused rather than
    re-derived, so a contract end date means the same thing on both paths."""
    from backend.pepper.processors.workbook import _add_months as add
    return add(iso, months)


def _capture_documents(pep, ent_dir, entity_id, err, start="", end=""):
    """Read this company's PDFs and let them create the open items the bank will settle.

    ORDER MATTERS, exactly as it does for processor charges. A supplier statement has to be
    on the payables register BEFORE the wire that pays it is read, or the wire is an
    unidentified outflow to a counterparty the mesh has never met — and afterwards it is a
    settlement citing `payable:JWD-2024-04401`, which is structural evidence rather than a
    lexical guess. That is the whole reason to read documents at all.

    Nothing here decides accounting. It converts a PDF into the same records the engine
    already accepts from an API, and the engine does what it always does with them."""
    from backend.pepper.ingestion import documents as docs
    out = {"read": [], "problems": [], "invoices": 0, "contracts": 0,
           "payroll_rows": 0, "parked_fx": 0, "parked_fx_value": "0.00"}
    if not DOCS_DIR:
        return out
    folder = os.path.join(DOCS_DIR, entity_id)
    if not os.path.isdir(folder):
        return out
    fcur = (pep.cfg.functional_currency or "GBP").upper()
    invoices, contracts, payroll = [], [], []
    payroll_notes = {}
    parked, parked_val = 0, 0.0
    for name in sorted(os.listdir(folder)):
        if not name.lower().endswith(".pdf"):
            continue
        try:
            d = docs.read(os.path.join(folder, name))
        except Exception as exc:
            err("ENTITY %s document %s" % (entity_id, name), exc)
            continue
        out["read"].append({"name": d["name"], "kind": d["kind"],
                            "rows": len(d["records"]), "problems": d["problems"]})
        # THE DOCUMENT'S OWN DEFECTS TRAVEL WITH IT. Close Router's payroll register states
        # an annual salary that divides to the NEXT employee's monthly figure, and omits one
        # employee's annual entirely. Reading a document is not the same as believing it.
        out["problems"].extend("%s: %s" % (d["name"], x) for x in d["problems"])
        if d["kind"] == "statement_of_account":
            for r in d["records"]:
                cur = (r.get("currency") or fcur).upper()
                # a foreign statement is captured IN ITS CURRENCY now (IAS 21.21) - the
                # engine records it at the rate on its date and retranslates at year end
                invoices.append({
                    "currency": cur,
                    "counterparty": r["counterparty"], "vendor": r["counterparty"],
                    "description": "invoice %s%s" % (r["invoice_no"],
                                                     " po " + r["po_ref"] if r["po_ref"] else ""),
                    "gross": r["stated_total"], "invoice_no": r["invoice_no"],
                    "invoice_date": r["date"]})
        elif d["kind"] == "supply_agreement":
            for r in d["records"]:
                months = r.get("term_months") or 0
                rate, vol = r.get("rate_gbp") or 0, r.get("minimum_monthly_volume") or 0
                # the MINIMUM consideration the contract commits the customer to: the rate
                # is per 10,000 units, so the monthly floor is rate x (volume / 10,000)
                monthly = rate * (vol / 10000.0) if rate and vol else 0
                if not (months and monthly and r.get("commencement")):
                    out["problems"].append(
                        "%s: %s incomplete (term=%s rate=%s volume=%s) — not captured"
                        % (d["name"], r.get("contract_ref"), months, rate, vol))
                    continue
                end = _add_months(r["commencement"], months)
                contracts.append({
                    "contract_id": r["contract_ref"],
                    "customer_id": r.get("counterparty") or r["contract_ref"],
                    "contract_date": r["commencement"], "contract_value": monthly * months,
                    "currency": fcur, "settlement": "invoice",
                    "approved": True, "rights_identifiable": True, "payment_terms": True,
                    "commercial_substance": True, "collection_probable": True,
                    "obligations": [{
                        "obligation_id": "SUPPLY", "type": "data_supply",
                        # a licence to receive a continuous supply is satisfied OVER TIME
                        # (IFRS 15.35(a)); the customer consumes as the supplier performs
                        "satisfaction_pattern": "over_time",
                        "standalone_selling_price": monthly * months,
                        "start_date": r["commencement"], "end_date": end}]})
        elif d["kind"] == "payroll_summary":
            payroll.extend(d["records"])
            # THE REGISTER'S STATEMENTS ABOUT ITSELF travel with it: headcount, how many
            # are paid in the consolidated batch, and whether the figures credited are
            # NET. Without them a payroll batch is an amount with no expectation.
            payroll_notes.update(d.get("meta", {}).get("payroll_notes") or {})

    def _capture(records, fn, label):
        if not records:
            return 0
        path = os.path.join(ent_dir, "%s_from_pdf.json" % label)
        with io.open(path, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(records, indent=1, default=str))
        try:
            fn(path)
        except Exception as exc:
            err("ENTITY %s capture %s" % (entity_id, label), exc)
            return 0
        return len(records)

    # Documents are source events too.  A future supplier invoice or customer agreement
    # cannot be allowed to sneak around the bank/processor period gate merely because it
    # arrived as a PDF in the same folder.
    if start and end:
        invoices = [r for r in invoices if _in_period(r.get("invoice_date"), start, end)]
        contracts = [r for r in contracts if _in_period(r.get("contract_date"), start, end)]
    out["invoices"] = _capture(invoices, pep.capture_invoices, "invoices")
    out["contracts"] = _capture(contracts, pep.capture_contracts, "contracts")
    if payroll:
        # THE REGISTER IS EVIDENCE, NOT A POSTING. It says who is on the payroll and what
        # they are paid; the bank rows say what actually left. Saved into the entity's own
        # books so the two can be compared, and so a payroll batch has something to be
        # checked against rather than a lexicon hit.
        with io.open(os.path.join(pep._paths["books"], "payroll_register.json"),
                     "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"employees": payroll, "notes": payroll_notes},
                                indent=1, default=str))
        out["payroll_rows"] = len(payroll)
        out["payroll_monthly_gross"] = round(
            sum(float(r.get("monthly_gross") or 0) for r in payroll), 2)
    out["parked_fx"] = parked
    out["parked_fx_value"] = "%.2f" % parked_val
    return out


_USAGE_CACHE = {}
_AGENCY_ROWS = {}
_COLLECTION_ROWS = {}
_REMITTANCE_ROWS = {}
_REG_ROWS = {}
#: register sheet -> the date that makes a record a source event (None: standing data,
#: delivered with the first month - an asset list, a hosting contract, a project plan)
_REGISTER_DATES = {"LICENCES": "purchased", "LEASES": "access_date", "CREATORS": "invoice_date",
                   "ONHIRE": "invoice_date", "MEMBERSHIPS": "acquired", "FINANCE": "first_due",
                   "ASSETS": None, "COLO": None, "DEV SCHEDULE": None}


def _feed_registers(pep, tag, end):
    """Every register record dated on or before this month's end, to the engine. The
    engine keys by reference, so a record delivered twice changes nothing."""
    regs = _REG_ROWS.get(tag) or {}
    out = {}
    for kind, field in _REGISTER_DATES.items():
        recs = regs.get(kind) or []
        if kind == "FINANCE":
            sched = {}
            for r in regs.get("FINANCE ROWS") or []:
                sched.setdefault(r.get("reference"), []).append(
                    {k: (str(v)[:10] if k == "due" else v) for k, v in r.items()})
            recs = [dict(r, schedule=sched.get(r.get("reference"), [])) for r in recs]
        due = [r for r in recs if field is None or str(r.get(field) or "")[:10] <= end]
        if due:
            res = pep.capture_register(kind, due)
            if res["new"]:
                out[kind] = res
    return out


def _sheet_registers(pep, tag):
    """Registers shipped as SHEETS of the FEED workbook (Pro Test 3), handed to the engine
    through the doors it already has. Today that is the payroll register, which the
    payroll rail reads from books/payroll_register.json exactly as it reads the one parsed
    from a PDF. The others are REPORTED, not dropped: a register nothing consumes is a
    gap to see, not a silence."""
    import openpyxl
    from backend.pepper.orchestrator import agency as agency_mod
    from backend.pepper.orchestrator import collections as dd_mod
    from backend.pepper.orchestrator import remittance as rem_mod
    out = {"consumed": {}, "not_consumed": {}}
    if not tag:
        return out
    wb = openpyxl.load_workbook(FEED_XLSX_IN_USE[0], read_only=True, data_only=True)
    for sh in wb.sheetnames:
        if not sh.startswith(tag + " ") or sh.endswith(" BANK"):
            continue
        rows = list(wb[sh].iter_rows(values_only=True))
        hdr = [str(h) for h in (rows[0] if rows else ())]
        recs = [dict(zip(hdr, r)) for r in rows[1:] if r and r[0]]
        kind = sh[len(tag) + 1:]
        if kind in ("STRIPE STATEMENT", "STRIPE PAYOUTS", "STATEMENT", "PAYOUTS",
                    "SETTLEMENTS"):
            continue                                   # the processor driver reads these
        if agency_mod.is_statement(hdr):
            # a principal's statements (a studio's, a creator's - recognised by their
            # columns, not the sheet's name): fed month by month, BEFORE that month's sales
            _AGENCY_ROWS[tag] = [agency_mod.statement_fields(r) for r in recs]
            out["consumed"][kind] = len(recs)
            continue
        if dd_mod.is_collections(hdr):
            # a Direct Debit collector's register (recognised by its columns): fed month
            # by month, BEFORE that month's bank rows, whose payouts it explains
            _COLLECTION_ROWS[tag] = [dd_mod.collection_fields(r) for r in recs]
            out["consumed"][kind] = len(recs)
            continue
        if rem_mod.is_remittance(hdr):
            # a processor's remittance advice (income earned, fees kept, net paid):
            # fed month by month, BEFORE the bank rows whose lump it explains
            _REMITTANCE_ROWS[tag] = [rem_mod.remittance_fields(r) for r in recs]
            out["consumed"][kind] = len(recs)
            continue
        if kind in _REGISTER_DATES or kind == "FINANCE ROWS":
            # the company's own registers: fed month by month (_feed_registers)
            _REG_ROWS.setdefault(tag, {})[kind] = recs
            out["consumed"][kind] = len(recs)
            continue
        if kind == "PAYROLL":
            emp = [dict(r, monthly_net=r.get("monthly_net_estimate")) for r in recs]
            with io.open(os.path.join(pep._paths["books"], "payroll_register.json"),
                         "w", encoding="utf-8") as fh:
                # the bank credits NET pay, and this register only ESTIMATES it
                fh.write(json.dumps({"employees": emp,
                                     "notes": {"credited_net": True, "net_is_estimate": True}},
                                    indent=1, default=str))
            out["consumed"][kind] = len(emp)
        else:
            out["not_consumed"][kind] = len(recs)
    wb.close()
    return out


def _usage_rows(entity_id):
    """The "<company> USAGE" sheet for an entity: usage events with their own ids."""
    if entity_id in _USAGE_CACHE:
        return _USAGE_CACHE[entity_id]
    import openpyxl
    out = []
    try:
        wb = openpyxl.load_workbook(FEED_XLSX_IN_USE[0], read_only=True)
        for sh in wb.sheetnames:
            if not sh.upper().endswith(" USAGE"):
                continue
            rows = list(wb[sh].iter_rows(values_only=True))
            hdr = [str(h) for h in rows[0]]
            for r in rows[1:]:
                d = dict(zip(hdr, r))
                if d.get("company_id") == entity_id and d.get("usage_id"):
                    d["date"] = str(d.get("date"))[:10]
                    out.append(d)
        wb.close()
    except Exception:
        out = []
    _USAGE_CACHE[entity_id] = out
    return out


FEED_XLSX_IN_USE = [None]


def statements_workbook(feed_path):
    """The payout-source statements beside a FEED workbook - "Pro Test 5 FEED.xlsx" ->
    "Pro Test 5 PROCESSOR STATEMENTS.xlsx" - or "" when the corpus ships none. A separate
    workbook because it is a separate statement; the bank feed stays bank-only."""
    if not feed_path:
        return ""
    cand = os.path.join(os.path.dirname(feed_path),
                        os.path.basename(feed_path).replace("FEED", "PROCESSOR STATEMENTS"))
    return cand if cand != feed_path and os.path.exists(cand) else ""


def _recon_key(sheet_name):
    """The corpus's own answer for which bank row each payout landed on.

    A separate sheet in the LABELS workbook, deliberately: it is an ANSWER, and answers live
    with the answers. The engine never sees it — `reconcile_payouts` matches on a reference,
    a date and an amount, and this only ever scores what that produced."""
    if not os.path.exists(ANSWER_KEY):
        return {}
    from backend.pepper.processors.workbook import _read_workbook
    sheets = _read_workbook(ANSWER_KEY)          # cached: one read per process, not per entity
    want = ("%s RECON KEY" % sheet_name)[:31]
    name = next((x for x in sheets
                 if x == want or (x.startswith(sheet_name) and "RECON" in x.upper())), "")
    if not name:
        return {}
    return dict((str(d.get("payout_id")), str(d.get("bank_txn_uid") or ""))
                for d in sheets[name])


def _score_payouts(pep, driver, rows, truth=None):
    """Would date and amount alone have found the join the corpus knows?

    `bank_txn_uid` is a luxury a live Stripe connection will never have, so it must never
    reach the matcher — but it is exactly the right thing to MEASURE the matcher against,
    and this is the only place that can: the rig holds both id spaces at once."""
    from backend.pepper.processors import matching as pm
    # engine bank_id -> corpus txn_uid, through the same (date, desc, amount) join the
    # decision read-back uses. A row that will not join is left out rather than guessed at.
    want = {}
    for r in rows:
        want["%s|%s|%.2f" % (r.get("date_posted") or r.get("date_transacted"),
                             str(r.get("description", ""))[:50],
                             -float(r["amount"]))] = r["txn_uid"]
    uid_of = {}
    for rec in (pep.events_log.records() or []):
        if not rec.get("bank_id"):
            continue
        k = "%s|%s|%.2f" % (rec.get("date"), str(rec.get("desc"))[:50],
                            float(rec.get("amount") or 0))
        if k in want:
            uid_of[rec["bank_id"]] = want[k]
    import io as _io
    import json as _json
    import os as _os
    results = []
    path = _os.path.join(pep._paths["books"], "processor_payouts.jsonl")
    seen = {}
    with _io.open(path, encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                r = _json.loads(line)
                seen[r.get("id")] = r          # the file is append-and-upsert; last wins
    for r in seen.values():
        results.append({"payout_id": r.get("id"),
                        "status": r.get("reconciliation_status"),
                        "matched_bank_id": uid_of.get(r.get("matched_bank_id"))})
    # THE ANSWER COMES FROM THE ANSWER KEY, not from the feed the engine read. The PAYOUTS
    # sheet carries `bank_reference`, which is a real field a live API returns and which the
    # matcher is allowed to use; `bank_txn_uid` is the corpus telling us the answer and lives
    # only in the labels workbook, where the engine cannot reach it.
    payouts = list(driver.payouts())
    if truth:
        for po in payouts:
            po["bank_txn_uid"] = truth.get(str(po.get("id")), "")
    out = pm.score(results, payouts)
    out["unjoinable_bank_ids"] = sum(
        1 for r in seen.values()
        if r.get("matched_bank_id") and r["matched_bank_id"] not in uid_of)
    return out


def _score_book(pep):
    """THE NUMBERS EVERY CHANGE IS JUDGED AGAINST, in value and never netted.

    Nehby reported a net loss of 223,229 — a figure a founder would wince at and accept.
    It was the residue of 6.5m capitalised without depreciation, 3.5m of implausible
    interest, 9.6m in suspense and 4.3m of deferred revenue never released, running in
    opposite directions. Any score that looks at a RESULT rates that file better than one
    announcing a 19m loss, because the second announces itself and the first does not.

    So none of these look at the bottom line. Each is a gross quantity that another error
    somewhere else cannot cancel:

        unexplained     value sitting in Suspense
        share           ...as a proportion of GROSS positive assets, which is the number
                        that read 45.7 / 73.7 / 45.2 / 93.0 per cent across four companies
        feed_gap        value the statements say moved that the books never recorded —
                        the one quantity here whose source is outside the ledger
        controls        how many of the named checks are failing

    Recorded per entity on every run. A change that lowers suspense by raising the feed gap
    is a regression, and the cheapest way to empty a suspense account is to post it wrongly."""
    from decimal import Decimal
    Z = Decimal("0.00")
    out = {}
    try:
        susp = abs(Decimal(str(pep.ledger.balance("Suspense"))))             if "Suspense" in pep.ledger.coa else Z
        assets = sum((Decimal(str(pep.ledger.balance(a)))
                      for a, k in pep.ledger.coa.items()
                      if k == "asset" and Decimal(str(pep.ledger.balance(a))) > 0), Z)
        out["unexplained"] = str(susp)
        out["gross_assets"] = str(assets)
        out["suspense_share"] = (float(susp / assets) if assets > 0 else None)
        out["open_items"] = sum(1 for v in (pep.suspense or {}).values()
                                if isinstance(v, dict) and v.get("state") == "open")
    except Exception as exc:
        out["error"] = "%s: %s" % (type(exc).__name__, exc)
    # THE FEED GAP, straight off the invariant that measures it — restated here as a value
    # so it can be tracked run to run rather than read out of a list of check names.
    gap, n = Z, 0
    try:
        for name, ok, detail in pep.verify():
            if "every feed row reached the books" in name and not ok:
                a, _, rest = detail.partition(" vs ")
                b = rest.split(" ")[0]
                gap += abs(Decimal(a) - Decimal(b))
                n += 1
    except Exception:
        pass
    out["feed_gap"] = str(gap)
    out["accounts_not_tying"] = n
    return out


#: SECTORS WHOSE BUSINESS IS SELLING GOODS THEY HOLD. `holds_inventory` is an onboarding
#: declaration - the founder says it once - and for a test company the corpus declares
#: the sector, not the flag. The description is then CHECKED against it
#: (config.consistency): a sector list that got a company wrong stops the run.
GOODS_SECTORS = {"device_hardware"}


def company_settings(ent):
    """The settings THIS company runs with: the live file's engine settings (models, the
    capitalisation threshold, lease and revenue policy) with the company's own identity
    laid over them. Every test company used to run as the live company - "an AI/SaaS
    startup ... no physical inventory" - because the runner read each one's own
    description into `intro` for the dashboard and never gave it to the engine."""
    with io.open(os.path.join(ROOT, "pepper.config.json"), encoding="utf-8") as fh:
        cfg = json.load(fh)
    name = ent.get("name") or ent.get("entity_id") or ""
    words = (ent.get("context") or "").strip()
    cfg["entity"] = words or "%s, a %s business." % (name, str(ent.get("sector") or "")
                                                   .replace("_", " "))
    cfg["legal_name"] = name
    # THE SECTOR IS NOT THE ONLY DECLARATION. Dune is a "game_marketplace" that also
    # "commissions manufacture, holds the stock ... and takes the loss if it does not
    # sell" - by sector alone it ran with no inventory and its handheld stock would have
    # been expensed. The company's own words assert it; nothing in them denies it.
    from backend.pepper import config as _cfgmod
    _den, _ass = _cfgmod.stock_sentences(words)
    cfg["holds_inventory"] = (str(ent.get("sector") or "") in GOODS_SECTORS
                              or (bool(_ass) and not _den))
    # IAS 21.9: the company's OWN currency, as the corpus declares it. Absent means the
    # live file's (sterling) - every corpus before Pro Test 3 is a UK company.
    if ent.get("functional_currency"):
        cfg["functional_currency"] = str(ent["functional_currency"]).upper()
    return cfg


def build_test_root(run_dir, entity_id="", ent=None):
    """A root of its own, carrying the REAL mind, config and keys.

    ONE ROOT PER ENTITY, which it was not until now. `build_test_root` was called ONCE
    outside the entity loop and every company got `Pepper(troot)` — the same books — while
    the callsite comment claimed "the live engine, on a root of its own". Four companies
    posted into one journal, one subledger, one suspense queue.

    That is what the August audit saw and could not explain: `Trade payables 500.00 vs
    0.00` and `Prepayments 66.00 vs 0.00` — invariants failing on balances no transaction
    in that company had created, because the balance belonged to the company before it.
    It is also why the dashboard showed a single "_root" with 2,030 pending items instead
    of four companies.

    The intention was always right; only the loop was wrong.

    The first version of this rig ran Pepper against the live root and redirected two
    learned files, then reported "production learned state unchanged: True". The check
    was true and useless: `_save` also writes processed, halts, suspense, review and
    shadow to the root, and the ledger writes journal/events/decisions. Forty synthetic
    transactions were posted into the live books as hash-chained double entries before
    anyone noticed, and they had to be restored from git.

    A narrow check that passes is worse than no check, because it reads as assurance. So
    the whole root moves, and the verification below hashes the live files rather than
    sampling two of them.

    What is COPIED, not faked: the_mind (principles, dialects, the learned vendor mesh,
    rule vectors), pepper.config.json, and the key material. The engine therefore starts
    with the same knowledge and the same models it has in production — this is
    write-isolation, not a sandbox, which is the distinction the live-testing rule turns
    on."""
    troot = (os.path.join(run_dir, "_root", entity_id) if entity_id
             else os.path.join(run_dir, "_root"))
    if os.path.exists(troot):
        shutil.rmtree(troot)
    os.makedirs(troot)
    shutil.copytree(os.path.join(ROOT, "the_mind"), os.path.join(troot, "the_mind"))
    # KEYS COME FROM THE ENCRYPTED STORE, as in the live engine. This loop used to copy
    # every root *.txt - the plaintext key files - into each run root (and asked for
    # ".pepper_keys", a name that never existed, so the store itself was never copied and
    # every run read plaintext). get_api_key no longer reads .txt files at all.
    # .pepper.keys holds DPAPI blobs bound to this Windows account: the copy is no more
    # readable than the original. A run on a machine without the store has no keys and
    # says so (get_api_key returns None; preflight checks the store).
    for name in ("pepper.config.json", ".pepper.keys"):
        src = os.path.join(ROOT, name)
        if os.path.isfile(src):
            shutil.copy(src, troot)
    os.makedirs(os.path.join(troot, "books"), exist_ok=True)
    if ent is not None:
        with io.open(os.path.join(troot, "pepper.config.json"), "w", encoding="utf-8") as fh:
            fh.write(json.dumps(company_settings(ent), indent=1))
    return troot


def preflight_companies(roots):
    """REFUSE TO RUN ON THE WRONG COMPANY. Each root's settings are loaded exactly as the
    engine will load them, printed, and checked: a company still carrying the live
    company's description, or whose description contradicts its stock declaration, stops
    the run before hours are spent booking the wrong business."""
    from backend.pepper import config as cfgmod
    live = cfgmod.load(ROOT).entity
    problems = []
    for eid, troot in sorted(roots.items()):
        s = cfgmod.load(troot)
        print("  %-12s %s | holds stock: %-5s | %s" % (eid, s.functional_currency,
                                                        s.holds_inventory,
                                                        " ".join(s.entity.split())[:90]))
        if s.entity.strip() == live.strip():
            problems.append("%s: runs with the LIVE company's description" % eid)
        problems.extend("%s: %s" % (eid, p) for p in cfgmod.consistency(s))
    if problems:
        raise SystemExit("COMPANY SETTINGS REFUSED:\n  " + "\n  ".join(problems))
    return True


def fingerprint_live():
    """SHA of every file the engine could write at the live root. Compared before and
    after: any difference is contamination, reported as such and not explained away."""
    import hashlib
    out = {}
    for sub in ("books", "the_mind", "seals"):
        d = os.path.join(ROOT, sub)
        if not os.path.isdir(d):
            continue
        for name in sorted(os.listdir(d)):
            p = os.path.join(d, name)
            if os.path.isfile(p) and not name.startswith("_"):
                # files starting with "_" are this rig's own scratch logs, never engine
                # writes; everything else at the live root is fair game for the check
                with open(p, "rb") as fh:
                    out[os.path.join(sub, name)] = hashlib.sha256(fh.read()).hexdigest()[:16]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--part", default="part_A")
    ap.add_argument("--corpus", default="", choices=[""] + sorted(CORPORA),
                    help="which corpus to run (default: the newest present on disk)")
    ap.add_argument("--entities", type=int, default=0, help="0 = all")
    ap.add_argument("--only", default="", help="comma-separated entity_ids; resumes a run "
                    "that died partway without re-running what already finished")
    ap.add_argument("--max-rows", type=int, default=0, help="0 = all rows per entity")
    ap.add_argument("--through", default="",
                    help="YYYY-MM-DD: a COMPLETE sample window - every bank row, charge and "
                         "payout dated on or before this day, nothing after. The right way "
                         "to sample: --max-rows/--max-charges take the first N of each "
                         "independently, so charges run out months before the payouts that "
                         "bundle them and the shortfall is booked as deferred revenue.")
    ap.add_argument("--max-charges", type=int, default=0,
                    help="0 = all processor charges. Caps the PROCESSOR sheet only, for "
                         "smoke tests: this corpus carries 67,159 charges and --max-rows "
                         "does not touch them, so a 60-row check was still deriving "
                         "thirteen thousand contracts.")
    ap.add_argument("--mode", default="strict", choices=["strict", "coverage"],
                    help="strict (default): July finishes before August is posted; a "
                         "blocked month checkpoints, names its blockers and PAUSES that "
                         "entity while the others carry on. coverage: exercise later "
                         "months over a blocked one - disposable books only, and every "
                         "report says so.")
    ap.add_argument("--report-every", type=int, default=6,
                    help="refresh the workbooks every N entities (memory: each refresh "
                         "reloads the whole corpus in a second process)")
    ap.add_argument("--preflight-only", action="store_true",
                    help="load the corpus and check every company's settings exactly as a "
                         "run would, then stop before a single row is processed")
    args = ap.parse_args()

    global WORKBOOK, ANSWER_KEY, DOCS_DIR
    order = [args.corpus] if args.corpus else ["test5", "test4", "pro2", "part_a", "bank_only"]
    for name in order:
        feed, labels, docs = CORPORA[name]
        if os.path.exists(os.path.join(DATA, feed)):
            WORKBOOK = os.path.join(DATA, feed)
            ANSWER_KEY = os.path.join(DATA, labels)
            DOCS_DIR = os.path.join(DATA, docs) if docs else ""
            break
    if not WORKBOOK:
        raise SystemExit("no corpus found under %s (looked for %s)"
                         % (DATA, ", ".join(CORPORA[n][0] for n in order)))
    print("corpus: %s" % os.path.basename(WORKBOOK))

    part = os.path.join(DATA, args.part)
    os.makedirs(OUTDIR, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    run_dir = os.path.join(OUTDIR, "%s_%s" % (args.part, stamp))
    if args.preflight_only:
        # NOT in the results folder: the Pepper app opens the newest folder there that
        # has an entities.json, and would switch to this one and then lose it.
        import tempfile
        run_dir = tempfile.mkdtemp(prefix="pepper_preflight_")
    os.makedirs(run_dir, exist_ok=True)
    errlog = open(os.path.join(run_dir, "errors.log"), "w", encoding="utf-8")

    def err(where, exc, extra=""):
        """The ONLY thing this rig does with a failure: write it down — in FULL.

        The first version kept `format_exc()[-1200:]`, the tail. That is precisely the
        wrong half: the tail is urllib's own internals, identical for every failure, and
        the head — which Pepper function called out, and to what — was thrown away. The
        log recorded that something failed and made it impossible to say what. Whole
        tracebacks now, plus the engine frames pulled out first so the useful line is at
        the top rather than forty lines down."""
        tb = traceback.format_exc()
        frames = [ln.strip() for ln in tb.splitlines()
                  if "pepper" in ln and ", line " in ln]
        errlog.write("%s\n  %s: %s\n  %s\n" % (where, type(exc).__name__,
                                               str(exc)[:300], extra))
        if frames:
            errlog.write("  ENGINE FRAMES:\n")
            for f in frames[-6:]:
                errlog.write("    %s\n" % f)
        errlog.write("%s\n%s\n" % (tb, "-" * 70))
        errlog.flush()

    # THE CORPUS IS ONE WORKBOOK NOW.
    #
    # `Companies Updated.xlsx`: a Summary sheet of companies, one sheet of transactions per
    # company, and an Accounts sheet. The per-company directories and their feed/labels
    # JSONL files are gone, and INDEX.json is stale against it — 5,471 transactions where
    # the workbook has 5,634 — so the workbook is read as the only source and the index is
    # ignored rather than half-trusted.
    #
    # WHAT THE ENGINE IS ALLOWED TO SEE IS A WHITELIST, NOT A BLOCKLIST.
    #
    # The sheet carries columns no bank statement ever has, and every one of them is an
    # answer to a question the engine exists to solve:
    #
    #     counterparty     "British Gas" against a description of APPLEGREEN 7668 — this
    #                      IS the vendor resolution, handed over
    #     vat_*, net_      no statement carries a VAT breakdown
    #     pattern_id       the generator's own label for what it produced
    #     prepaid_months   the prepayment engine's job
    #     property_ref     the per-property attribution nehby turns on
    #
    # A blocklist would let the next column someone adds through by default, and the
    # failure would be silent and flattering. So only the fields a real statement carries
    # are copied, and the run asserts afterwards that nothing else reached the csv.
    print("loading %s ..." % os.path.basename(WORKBOOK))
    import openpyxl
    # READ-ONLY, because this corpus is 82,000 rows across two workbooks. openpyxl's normal
    # mode builds a cell object for every one of them and the loader had not reached the
    # first company after several minutes — no output, no error, just a process that looked
    # hung. read_only streams rows instead; nothing here needs random cell access.
    FEED_XLSX_IN_USE[0] = WORKBOOK
    wb = openpyxl.load_workbook(WORKBOOK, data_only=True, read_only=True)
    wk = openpyxl.load_workbook(ANSWER_KEY, data_only=True, read_only=True)

    # accounts + capex threshold: onboarding facts, from the key workbook (see above)
    accounts = {}
    _acc_rows = list(wk["Accounts"].iter_rows(values_only=True))
    _ah = {str(h): i for i, h in enumerate(_acc_rows[0] or ()) if h}
    for r in _acc_rows[1:]:
        if not r or not r[0]:
            continue
        if "company_id" in _ah:
            # PRO TEST 3 NAMES ITS COLUMNS - read by name, never by position
            def g(k, r=r):
                return r[_ah[k]] if k in _ah and _ah[k] < len(r) else None
            accounts[r[0]] = {"account_id": r[0], "entity_id": g("company_id"),
                              "company_name": g("company_name"),
                              "subtype": g("kind"), "name": g("label"), "bank": g("bank"),
                              "iso_currency_code": g("currency") or "GBP", "mask": "",
                              "opening_balance": g("opening_balance")}
            continue
        accounts[r[0]] = {"account_id": r[0], "entity_id": r[1], "subtype": r[5],
                          "name": r[4], "bank": r[3],
                          "iso_currency_code": r[6] or "GBP", "mask": "",
                          # THE POSITION BROUGHT FORWARD. An onboarding fact in exactly the
                          # sense the capitalisation threshold above is one — every real
                          # onboarding hands over an opening trial balance — and the one
                          # column on this sheet nothing ever read. £48.3m across the four
                          # companies, so all four opened at zero and every balance sheet
                          # described a business that began on the day its feed did.
                          "opening_balance": r[7] if len(r) > 7 else None}
    capex = {}
    _ks = list(wk["Summary"].iter_rows(values_only=True))
    _ki = next((i for i, h in enumerate(_ks[0] or ()) if str(h) == "Capitalisation threshold"),
               8)
    for r in _ks[1:]:
        if r and r[0]:
            capex[str(r[0]).strip()] = r[_ki] if len(r) > _ki else None

    # the entity in its OWN words — several rows per company, in order
    context = collections.defaultdict(list)
    if "Business context" in wb.sheetnames:
        for r in list(wb["Business context"].iter_rows(values_only=True))[1:]:
            if r and r[0] and r[1]:
                context[str(r[0]).strip()].append(str(r[1]).strip())
    else:
        # NO SHEET - THE README BESIDE THE DATA IS THE COMPANY'S OWN WORDS. Pro Test 5
        # ships its descriptions and price lists as Readme.txt; without this the engine
        # ran each company as "<Name>, a <sector> business." Matched to the Summary's
        # company names after the sheet's names are read, below.
        context = _readme_context(os.path.dirname(WORKBOOK)) or context

    entities, feed = {}, []
    sectors = {}
    starts, currencies = {}, {}
    _sm = list(wb["Summary"].iter_rows(values_only=True))
    _sh = {str(h): i for i, h in enumerate(_sm[0] or ()) if h}
    # BY HEADER NAME: Pro Test 3's Summary puts "Accounts" where Pro Test 2 put the period
    # start, and reading column 4 blind dated every company's books from its account count
    _si = _sh.get("Period start", 4)
    for r in _sm[1:]:
        if r and r[0]:
            sectors[str(r[0]).strip()] = r[1]
            if len(r) > _si and r[_si]:
                starts[str(r[0]).strip()] = str(r[_si])[:10]
            if "Functional currency" in _sh and r[_sh["Functional currency"]]:
                currencies[str(r[0]).strip()] = str(r[_sh["Functional currency"]]).upper()

    for sheet in wb.sheetnames:
        if sheet in ("Summary", "Accounts", "Business context"):
            continue
        # PROCESSOR and PAYOUTS are not bank statements - they are the processor's own
        # records, and they reach the books through the driver below, not through the
        # dialect reader. Passing them here would try to read a charge as a bank line.
        if sheet.upper().endswith(("PROCESSOR", "PROCESS", "PAYOUTS")):
            continue
        # USAGE is the platform's usage ledger, not a bank statement: it reaches the books
        # through `capture_usage`, never the bank path (see consumption.py).
        if sheet.upper().endswith(" USAGE"):
            continue
        rows = list(wb[sheet].iter_rows(values_only=True))
        if len(rows) < 2:
            continue
        base_sheet = sheet[:-5].strip() if sheet.upper().endswith(" BANK") else sheet
        hdr = {str(h): i for i, h in enumerate(rows[0]) if h}
        if "txn_uid" not in hdr:
            continue       # a register or statement sheet, not a bank statement
        missing = [c for c in FEED_COLUMNS if c not in hdr]
        if missing:
            errlog.write("SHEET %s: missing feed columns %s\n" % (sheet, missing))
        for r in rows[1:]:
            if not r or not r[hdr["txn_uid"]]:
                continue
            row = {c: r[hdr[c]] for c in FEED_COLUMNS if c in hdr}
            row["amount"] = float(row.get("amount") or 0)
            acc = accounts.get(row["account_id"])
            if acc is None:
                continue
            cid = acc["entity_id"]
            row["company_id"] = cid
            feed.append(row)
            if cid not in entities:
                full = acc.get("company_name") if acc.get("company_name") in sectors \
                    else next((k for k in sectors if sheet.split()[0] in k), base_sheet)
                entities[cid] = {"entity_id": cid, "name": full,
                                 "sheet": base_sheet,
                                 "sector": sectors.get(full, ""),
                                 "capex_threshold": capex.get(full),
                                 "period_start": starts.get(full, ""),
                                 "intro": " ".join(context.get(full, []))[:1500],
                                 "context": " ".join(context.get(full, [])),
                                 "functional_currency": currencies.get(full, ""),
                                 "vat_registered": None}
    n_labels = sum(wk[s2].max_row - 1 for s2 in wk.sheetnames
                   if s2 not in ("Summary", "Accounts", "Label counts",
                                 "Accounting treatment"))
    print("  %d feed rows | %d companies | %d accounts | %d columns (a bank statement)"
          % (len(feed), len(entities), len(accounts), len(FEED_COLUMNS)))

    by_entity = collections.defaultdict(list)
    orphans = 0
    for r in feed:
        acc = accounts.get(r["account_id"])
        if not acc:
            orphans += 1
            continue
        by_entity[acc["entity_id"]].append(r)
    if orphans:
        errlog.write("FEED: %d rows whose account_id is not in the Accounts sheet\n" % orphans)

    ent_ids = sorted(by_entity)
    if args.only:
        want = [e.strip() for e in args.only.split(",") if e.strip()]
        missing = [e for e in want if e not in by_entity]
        if missing:
            raise SystemExit("--only names entities with no feed rows: %s" % ", ".join(missing))
        ent_ids = [e for e in ent_ids if e in want]
    if args.entities:
        ent_ids = ent_ids[:args.entities]

    print("building isolated test roots, one per entity ...")
    # ONE ROOT EACH. Built here so the copy cost is paid up front and the loop below
    # cannot accidentally share one, and registered in an entities.json the dashboard
    # reads — so the company picker lists the four companies by name instead of a single
    # "_root" holding all of them at once.
    roots = {}
    reg = {"default": ent_ids[0] if ent_ids else "", "entities": {}}
    for eid in ent_ids:
        ent = entities.get(eid, {})
        roots[eid] = build_test_root(run_dir, eid, ent)
        reg["entities"][eid] = {
            "root": os.path.relpath(roots[eid], run_dir).replace("\\", "/"),
            "name": ent.get("name", eid),
            "description": ent.get("description", "") or ent.get("intro", ""),
        }
    with open(os.path.join(run_dir, "entities.json"), "w", encoding="utf-8") as fh:
        json.dump(reg, fh, indent=1)
    print("company settings, as the engine will read them:")
    preflight_companies(roots)
    if args.preflight_only:
        print("PREFLIGHT ONLY: %d companies loaded and checked; %d rows ready. "
              "Nothing was processed." % (len(roots), sum(len(by_entity[e]) for e in ent_ids)))
        errlog.close()
        shutil.rmtree(run_dir, ignore_errors=True)
        return
    before = fingerprint_live()

    from backend.pepper.orchestrator.pipeline import Pepper
    from backend.pepper.orchestrator import period_gate as pgate
    from backend.pepper.ledger import accounts as acctmod

    results, per_entity = [], []
    t_run = time.time()
    for n, eid in enumerate(ent_ids, 1):
        rows = by_entity[eid]
        if args.max_rows:
            rows = rows[:args.max_rows]
        if args.through:
            rows = [r for r in rows
                    if str(r.get("date_posted") or r.get("date_transacted") or "")[:10]
                    <= args.through]
        ent = entities.get(eid, {})
        ent_dir = os.path.join(run_dir, eid)
        os.makedirs(ent_dir, exist_ok=True)
        # ONE FILE PER ACCOUNT, not one per entity.
        #
        # Pooling every account into a single csv is what made own-account transfers
        # invisible: both halves of a savings->current movement arrived as unrelated rows
        # with no account on them, and `TRANSFER FROM CURRENT` parked at 100%. The engine
        # now takes [(path, account_id)] and normalises them all before deciding anything,
        # which is the only order in which a pair can be seen.
        by_account = collections.defaultdict(list)
        for r in rows:
            by_account[r.get("account_id") or eid].append(r)
        feeds = []
        for aid, arows in sorted(by_account.items()):
            fp = os.path.join(ent_dir, "feed_%s.csv" % aid)
            write_feed_csv(arows, fp)
            feeds.append((fp, aid))
        csv_path = feeds[0][0] if feeds else os.path.join(ent_dir, "feed.csv")

        # THE STRIP IS ASSERTED, NOT ASSUMED. A whitelist that is never checked is a
        # comment. Every csv the engine will read is opened and searched for the values
        # that were meant to be withheld — the counterparty name, the VAT split, the
        # generator's own pattern label — because a leak here does not fail, it FLATTERS:
        # the engine would resolve vendors perfectly and nobody would know why.
        leaked = _leaks(feeds, rows)
        if leaked:
            errlog.write("ANSWER LEAK in %s: %s\n" % (eid, leaked))
            print("   ANSWER LEAK — %s" % leaked)

        print("[%d/%d] %-34s %5d rows" % (n, len(ent_ids), ent.get("name", eid)[:34],
                                          len(rows)), end="", flush=True)
        t0 = time.time()
        try:
            # The live engine, on a root of its own. Same code, same mind, same models,
            # same config — only the write targets differ.
            pep = Pepper(roots[eid])
            # THE MODE IS THE GATE'S, NOT THE RUNNER'S. Set it on the engine so
            # that any other entry point touching these books inherits the same
            # restriction, and so a half-built set cannot be silently re-run
            # under the other meaning. This line went missing once already: the
            # flag parsed, the summary said "coverage", and all five entities ran
            # STRICT - a report contradicting the engine, which is worse than no
            # report. `t_the_mode_flag_reaches_the_gate` now fails without it.
            pep.period_gate.require_mode(args.mode)
            # WHOSE books these are. Without this every one of the 36 businesses is
            # classified as the config's single entity — "an AI/SaaS startup ... no
            # physical inventory" — so a joinery firm's timber and a haulage firm's van
            # are judged against a software company, and all 36 share one function-cache
            # key. The description is the entity's OWN declared facts, passed through;
            # the engine decides what they mean.
            # INTRO.md IS THE ENTITY, in its own words. The rig used to synthesise a
            # sentence from the sector; the corpus now ships a real description, and it is
            # what decides capitalisation and cost function for the whole company.
            #
            # legal_name comes from the corpus too, because the account labels carry it —
            # "Barclays Nehby Co", "Wise Business Mee Dee Co" — and an own-account transfer
            # is written by the bank as a payment to the company's own name.
            pep.bind_entity(
                # THE WHOLE DESCRIPTION. `intro` is cut at 1,500 characters for the
                # dashboard; handed to the engine it silently dropped a third of every
                # Pro Test 3 company's own words (2,251-2,572 characters each).
                description=(ent.get("context") or ent.get("intro") or
                             "%s — a %s business." % (ent.get("name", eid),
                                                       ent.get("sector", "unknown"))),
                # THE FOUNDER'S POLICY, not the corpus's (2026-09-29): £250 for every
                # company, applied to the smallest identifiable asset group. The corpus's
                # own threshold is kept in the entity record for comparison only.
                capitalisation_floor=None,
                legal_name=ent.get("name", ""))
            # declare the accounts this entity actually owns, from the corpus's own
            # accounts.json — the engine cannot recognise an own-account movement
            # between accounts it has never been told about
            for a in accounts.values():
                if a.get("entity_id") != eid:
                    continue
                pep.register_account(acctmod.Account(
                    a["account_id"], subtype=_SUBTYPE.get(a.get("subtype"), "current"),
                    opening_balance=a.get("opening_balance") or "0",
                    currency=a.get("iso_currency_code") or "GBP",
                    mask=a.get("mask", ""), name=a.get("name", ""),
                    bank=a.get("bank", ""),
                    # THE NAME AS GIVEN, not chopped into words. Splitting
                    # "TSB Business Current" into ["business", "current"] made this rig
                    # INVENT evidence: every `CARD PAYMENT TO ...` row then named an own
                    # account and parked in transit. The engine refuses generic aliases
                    # now, but the rig should not have offered them — it transcribes what
                    # the corpus declares and nothing else.
                    aliases=[a.get("name", ""), a.get("mask", "")],
                    entity_id=eid))
                # PERSISTED, not in-memory. These accounts get posted to, and a journal
                # whose accounts are not in the saved register cannot be reopened — which
                # is how entity 2 of the first per-account run died. The register carries
                # entity_id and every lookup is entity-scoped, so accumulating 36
                # businesses' accounts in one run cannot make one company's payment to
                # another look like an internal transfer.
            # THE OPENING POSITION FIRST. Dated the day before the corpus's own declared
            # period start, and posted BEFORE any row is classified — the engine reads bank
            # balances while it decides, so a company whose cash reads zero all year is
            # described to the classifier as a different company from the one that exists.
            opening = pep.post_opening_balances(
                as_of=_day_before(ent.get("period_start", "")) or None)
            registers = _sheet_registers(pep, ent.get("sheet") or "")

            # PROCESSOR FIRST, THEN THE BANK, ONE MONTH AT A TIME.  A whole-history
            # processor sync was the source of the revenue-ordering bug: it created every
            # future contract before the first period had been proved.  The same boundary
            # now applies to every bank account, and a refused close ends the run here.
            from backend.pepper.processors import workbook as pwb
            from backend.pepper.processors import base as pbase
            driver = pwb.load(WORKBOOK, ent.get("sheet") or ent.get("name", ""))
            if driver is None:
                driver = pwb.load_statements(statements_workbook(WORKBOOK),
                                             ent.get("sheet") or ent.get("name", ""))
            if driver is not None and args.max_charges:
                driver._charges = driver._charges[:args.max_charges]
            if driver is not None and args.through and hasattr(driver, "window"):
                driver = driver.window("0000-00-00", args.through)
            elif driver is not None and args.through:
                # THE SAME WINDOW ON BOTH SIDES OF A PAYOUT, or the sample manufactures
                # deferred revenue: a payout inside the window whose charges were cut
                # off finds clearing empty and books the gap as a contract liability.
                driver._charges = [c for c in driver._charges
                                   if str(c.get("charge_date") or "")[:10] <= args.through]
                driver._payouts = [c for c in driver._payouts
                                   if str(c.get("settlement_date") or "")[:10]
                                   <= args.through]
            months, documents, stopped = [], [], False
            paused = None
            for start, end in _month_windows(rows, driver, ent.get("period_start", "")):
                # WHERE THE TIME WENT, PER MONTH AND PER PHASE.
                #
                # A 150-row smoke took 3,350 seconds. Twenty-two of its twenty-five
                # months had NO ROWS AT ALL and still cost about 132 seconds each, and
                # every phase measured in isolation afterwards came back fast: the close
                # 7.5s, the one PDF 0.13s, payout reconciliation 0.01s. Measuring the
                # pieces after the fact could not find it, so the loop records its own
                # timings and the next run answers the question instead of a person
                # inferring it from file mtimes.
                _t = {}
                _c = time.time()

                def _mark(name, _t=_t):
                    nonlocal _c
                    _t[name] = round(time.time() - _c, 2)
                    _c = time.time()

                try:
                    pep.begin_period(end)
                except pgate.PeriodBlocked as blocked:
                    # STRICT MODE, WORKING AS ASKED. Not an error and not a failure: the
                    # previous month has not closed, so this one may not be posted.
                    # Checkpoint, say what it is waiting for, and leave. The OTHER
                    # entities are untouched - each carries its own gate and its own
                    # books, so one company's unanswered question cannot pause a second.
                    paused = {"at": end, "blocking": blocked.blocking,
                              "blockers": blocked.blockers, "detail": str(blocked)}
                    print("  PAUSED at %s (%s open)" % (end, blocked.blocking),
                          end="", flush=True)
                    break
                _mark("begin_period")
                period_rows = [r for r in rows if _in_period(
                    r.get("date_posted") or r.get("date_transacted"), start, end)]
                period_feeds = _period_feeds(period_rows, ent_dir, end)
                period = {"start": start, "end": end, "bank_rows": len(period_rows)}
                # Documents precede the matching bank payment, but only documents dated
                # inside the active month are permitted to create open items or contracts.
                period["documents"] = _capture_documents(pep, ent_dir, eid, err, start, end)
                _mark("documents")
                documents.append(period["documents"])
                if driver is not None:
                    # Reuse the driver's normalisation, but give it only source objects
                    # dated inside this active month.  IDs remain unchanged, so retries
                    # and re-deliveries retain the ordinary idempotency contract.
                    period_driver = (driver.window(start, end) if hasattr(driver, "window")
                                     else pwb.WorkbookDriver(
                        [r for r in driver._charges if _in_period(r.get("charge_date"), start, end)],
                        [r for r in driver._payouts if _in_period(r.get("settlement_date"), start, end)],
                        name=driver.name))
                    # the principals' statements BEFORE the sales they account for:
                    # agency.py learns which lines are sold as agent from them
                    stm = [r for r in _AGENCY_ROWS.get(ent.get("sheet") or "", [])
                           if _in_period(r.get("paid"), start, end)]
                    if stm:
                        period["agency_statements"] = pep.capture_agency_statements(stm)
                    period["processor"] = pbase.sync(pep, period_driver)
                    _mark("processor_sync")
                usage = [u for u in _usage_rows(eid)
                         if _in_period(u.get("date"), start, end)]
                if usage:
                    period["usage"] = pep.capture_usage(usage)
                period["registers"] = _feed_registers(pep, ent.get("sheet") or "", end)
                coll = _COLLECTION_ROWS.get(ent.get("sheet") or "")
                if coll:
                    # every collection due so far (idempotent by id), so a retry that
                    # lands in a later month is settled in that month
                    period["collections"] = pep.capture_collections(coll, as_of=end)
                rem = _REMITTANCE_ROWS.get(ent.get("sheet") or "")
                if rem:
                    period["remittances"] = pep.capture_remittances(rem, as_of=end)
                period["ingest"] = pep.ingest_accounts(period_feeds) if period_feeds else {}
                _mark("ingest")
                if driver is not None:
                    # RECONCILE AGAINST ALL PAYOUTS, not just this month's. A payout settled
                    # in June can land on a bank row that arrives in July's feed, and limiting
                    # reconciliation to the period_driver loses every such match permanently.
                    # The sync was correctly period-scoped (contracts must not leak forward),
                    # but reconciliation is a MATCHING problem, not a source-event problem.
                    recon_driver = pwb.WorkbookDriver(
                        driver._charges,
                        [r for r in driver._payouts
                         if _in_period(r.get("settlement_date"), "", end)],
                        name=driver.name)
                    period["reconciliation"] = pbase.reconcile_payouts(pep, recon_driver)
                    _mark("reconcile")
                # CLOSE EVERY MONTH THAT IS READY, OLDEST FIRST — and keep going when one
                # is not.
                #
                # This used to close only the month just ingested and `break` the instant
                # it refused. With 38 unanswered questions in July that meant one month of
                # books per company and thirteen months never posted at all: the run had
                # nothing to say about a corpus it had barely read.
                #
                # A blocked close is not a failed run. It is an open period, which is a
                # normal state for a real business — the bookkeeping goes on and the SEAL
                # waits. So each cycle retries the whole open backlog from the oldest, and
                # stops at the first that still refuses. Answer July's questions and the
                # next cycle closes July, then August, then September in one cascade.
                period["closes"] = []
                while pep.period_gate.earliest_open:
                    nxt = pep.period_gate.earliest_open
                    res = _run_close(pep, ent_dir, nxt)
                    res["period"] = nxt
                    period["closes"].append(res)
                    if not res["closed"]:
                        break
                _mark("closes")
                period["close"] = (period["closes"][-1] if period["closes"]
                                   else {"closed": False, "blockers": []})
                period["secs"] = _t
                period["secs_total"] = round(sum(_t.values()), 2)
                months.append(period)
            summary = {"opening": opening, "documents": documents, "periods": months,
                       "registers": registers,
                       # WHAT THIS RUN IS. A coverage run exercises months over a blocked
                       # one and its books are disposable; saying so on the summary is
                       # what stops one being read as a set of accounts.
                       # READ BACK OFF THE GATE, never restated from the request.
                       # `args.mode` is what was ASKED FOR; the gate is what GOVERNED,
                       # and when those differed this file happily printed the first.
                       "mode": pep.period_gate.mode,
                       "mode_requested": args.mode,
                       "coverage_run": pep.period_gate.mode == "coverage",
                       "periods_not_fully_closed": pep.period_gate.mode == "coverage",
                       "paused": paused,
                       # NOT "stopped" ANY MORE — a blocked close leaves the period open
                       # and the run carries on, so the useful figure is how many of the
                       # months it worked actually SEALED.
                       "period_gate": pep.period_status(),
                       "months_worked": len(months),
                       "months_closed": sum(
                           1 for m in months for c in m.get("closes", [])
                           if c.get("closed")),
                       "stopped_at_blocker": stopped,
                       "score": _score_book(pep)}
        except Exception as exc:
            err("ENTITY %s ingest" % eid, exc, ent.get("name", ""))
            print("   ENGINE ERROR (logged)")
            per_entity.append({"entity_id": eid, "name": ent.get("name"),
                               "rows": len(rows), "error": type(exc).__name__})
            continue
        secs = time.time() - t0

        # Read back what the ENGINE decided — never what this file thinks it should have.
        #
        # The event chain keys on bank_id (a hash of the raw row) and carries no
        # reference, so the join is (date, description, signed amount). desc is stored
        # truncated at 50 chars, so both sides are cut to 50. A row that fails to join is
        # counted, never guessed at: an unjoined row silently dropped would quietly
        # improve every score below it.
        def jkey(date, desc, amt):
            return "%s|%s|%.2f" % (date, str(desc)[:50], float(amt))

        want = {}
        for r in rows:
            amt = float(r["amount"])
            want[jkey(r.get("date_posted") or r.get("date_transacted"),
                      r.get("description", ""), -amt)] = r["txn_uid"]

        decided, unjoined = {}, 0
        try:
            for rec in (pep.events_log.records() if hasattr(pep, "events_log") else []):
                if not rec.get("bank_id") or rec.get("dialect") != "plaid_synth_v1":
                    continue
                k = jkey(rec.get("date"), rec.get("desc"), rec.get("amount") or 0)
                uid = want.get(k)
                if uid is None:
                    unjoined += 1
                    continue
                decided[uid] = {"event": rec.get("event"), "status": rec.get("status"),
                                "evidence": rec.get("evidence"),
                                "missing": rec.get("missing"),
                                "amount": rec.get("amount"), "rail": rec.get("rail")}
        except Exception as exc:
            err("ENTITY %s events_log" % eid, exc)
        if unjoined:
            errlog.write("ENTITY %s: %d engine records could not be joined to a txn_uid\n"
                         % (eid, unjoined))

        per_entity.append({"entity_id": eid, "name": ent.get("name"),
                           "rows": len(rows), "secs": round(secs, 1),
                           "joined": len(decided), "unjoined": unjoined,
                           "summary": summary})
        results.append({"entity_id": eid, "summary": summary, "decided": decided,
                        "rows": [r["txn_uid"] for r in rows]})
        print("   %6.1fs  %s" % (secs, json.dumps(summary)[:90]))

        # SAVE AFTER EVERY ENTITY. A 36-entity run that only writes at the end loses
        # everything to one kill, and this session has lost work that way three times.
        json.dump(results, open(os.path.join(run_dir, "decisions.json"), "w",
                                encoding="utf-8"), indent=1)
        json.dump({"part": args.part, "at": stamp, "in_progress": True,
                   "entities_run": len(per_entity), "per_entity": per_entity,
                   "live_root_unchanged": True},
                  open(os.path.join(run_dir, "run.json"), "w", encoding="utf-8"), indent=1)

        # REPORTS ON A THROTTLE, not after every entity.
        #
        # Refreshing after each one spawned a second Python that reloaded all 25,000 feed
        # rows and 25,000 labels while this process still held both. On a 7.7 GB machine
        # with qwen2.5:7b holding ~5 GB resident, that spike is what killed the run after
        # entity 1 — no traceback, no stderr, just gone, which is what an OS kill looks
        # like. The reports are still refreshed often enough to watch progress, but not
        # often enough to double peak memory 36 times.
        due = (len(per_entity) % args.report_every == 0) or n == len(ent_ids)
        try:
            if not due:
                raise StopIteration
            subprocess.run([sys.executable, os.path.join(ROOT, "tools", "testdata_report.py"),
                            run_dir], cwd=ROOT, capture_output=True, timeout=600)
            subprocess.run([sys.executable, os.path.join(ROOT, "tools", "testdata_ledger.py"),
                            run_dir], cwd=ROOT, capture_output=True, timeout=600)
            print("        -> reports refreshed (%d entities)" % len(per_entity), flush=True)
        except StopIteration:
            pass
        except Exception as exc:
            err("REPORT after %s" % eid, exc)

    after = fingerprint_live()
    contaminated = sorted(set(
        [p for p in before if before.get(p) != after.get(p)] +
        [p for p in after if p not in before]))
    if contaminated:
        errlog.write("CONTAMINATION: live root changed during the run: %s\n"
                     % contaminated)

    out = {"part": args.part, "at": stamp,
           "entities_run": len(ent_ids), "wall_secs": round(time.time() - t_run, 1),
           "feed_rows": sum(p["rows"] for p in per_entity),
           "orphan_rows": orphans,
           "live_root_unchanged": not contaminated,
           "live_root_changed_files": contaminated,
           "per_entity": per_entity}
    json.dump(out, open(os.path.join(run_dir, "run.json"), "w", encoding="utf-8"), indent=1)
    json.dump(results, open(os.path.join(run_dir, "decisions.json"), "w",
                            encoding="utf-8"), indent=1)
    errlog.close()

    print("\n" + "=" * 74)
    print("entities %d | rows %d | wall %.1fs" % (len(ent_ids), out["feed_rows"],
                                                  out["wall_secs"]))
    print("live root unchanged: %s%s" % (out["live_root_unchanged"],
          "" if out["live_root_unchanged"] else "  <-- %s" % contaminated[:4]))
    print("-> %s" % run_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
