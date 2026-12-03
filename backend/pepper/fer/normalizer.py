"""FER stage 1 — the bank normalizer. Rail data in, NormalizedTransaction out.

A bank feed is NOT accounting data; it is payment-rail data in a bank-specific dialect.
This module owns the translation and nothing else: no vendors, no IFRS, no LLM.

  - DIALECT PACKS (the_mind/bank_dialects/*.json) describe each bank's file shape:
    delimiter, column names, date format, signed-amount vs debit/credit columns, and the
    map from the bank's type codes (DEB, FPO, BP, CPT...) to Pepper's rail vocabulary.
    A new bank = a new JSON file, not new code.
  - The rail code is EVIDENCE, not truth — detectors weigh it with everything else.
  - The injection screen runs HERE, once, at the boundary; downstream never re-screens.
  - bank_id preserves the pipeline's original content-hash formula so books ingested
    before FER dedupe identically after it.

Rail vocabulary: card, faster_payment_out, faster_payment_in, direct_debit,
standing_order, bill_payment, atm, fee, transfer, topup, fx, deposit, unknown.
"""
import csv
import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP

from ..navigator import guard


def money(x):
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


@dataclass
class Txn:
    bank_id: str
    date: str                      # ISO yyyy-mm-dd
    amount: Decimal                # SIGNED: outflow negative, inflow positive
    direction: str                 # outflow | inflow
    rail: str
    rail_code: str                 # the bank's own code, verbatim (evidence)
    description: str
    reference: str
    merchant_hint: str             # cleaned description for the merchant resolver
    screened: list                 # injection patterns found (empty = clean)
    balance_after: object          # Decimal | None
    raw: dict
    dialect: str
    country: str = ""              # from the feed when the dialect declares the column
    # WHICH ACCOUNT THIS ROW BELONGS TO.
    #
    # A statement file IS one account, and the engine could not tell: every row arrived
    # account-less, so a savings->current movement looked like two unrelated payments and
    # `TRANSFER FROM CURRENT` parked at 100%. Set by ingest for a single-account file, or
    # by the dialect for an aggregator feed that carries an account column.
    account_id: str = ""
    # IAS 21.21 - set at the ingest boundary (orchestrator/foreign.py) for a row on an
    # account held in a foreign currency. `amount` is then the FUNCTIONAL-currency
    # translation every handler posts; `native_amount` is what the bank wrote.
    currency: str = ""
    native_amount: object = None
    fx_rate: str = ""
    fx_source: str = ""
    fx_basis: str = ""

    @property
    def magnitude(self):
        return -self.amount if self.amount < 0 else self.amount


def load_dialects(directory):
    packs = []
    if os.path.isdir(directory):
        for fn in sorted(os.listdir(directory)):
            if fn.endswith(".json"):
                with open(os.path.join(directory, fn), encoding="utf-8") as fh:
                    packs.append(json.load(fh))
    return packs


def detect(headers, dialects):
    """Pick the dialect whose fingerprint headers are all present."""
    hset = {h.strip() for h in headers if h}
    for d in dialects:
        if all(f in hset for f in d.get("fingerprint", [])):
            return d
    return None


def _iso(date_str, fmt):
    s = (date_str or "").strip()
    if re.fullmatch(r"\d{4,6}(\.0+)?", s):            # Excel serial date (days since
        from datetime import date, timedelta          # 1899-12-30) — xlsx exports mix
        serial = int(float(s))                        # these with dd/mm/yyyy strings
        if 20000 <= serial <= 80000:                  # 1954..2119: plausible dates only
            return (date(1899, 12, 30) + timedelta(days=serial)).isoformat()
    if fmt == "dmy":
        p = s.replace("-", "/").split("/")
        if len(p) == 3:
            return "%s-%02d-%02d" % (p[2], int(p[1]), int(p[0]))
    return s[:10]                                     # already ISO


def _clean_hint(desc):
    return (desc or "").split("*")[0].strip() or (desc or "").strip()


def bank_id(raw_row):
    """Content hash of the RAW row — identical to the pre-FER pipeline formula, so
    books ingested before FER dedupe identically after it."""
    return hashlib.sha256(json.dumps(raw_row, sort_keys=True).encode()).hexdigest()[:12]


# THE RAIL IS OFTEN IN THE NARRATIVE, NOT IN A COLUMN.
#
# A dialect maps a Type column to a rail. Aggregator feeds (Plaid and friends) have no
# such column, so every row arrived as rail:unknown — and the FER detectors take rail as
# EVIDENCE. Across 6,866 rows, not one carried a rail, which weakened every event the
# detectors could earn.
#
# The bank writes it in the description instead: "DIRECT DEBIT", "FASTER PAYMENT TO",
# "BGC", "CHAPS". Reading it there is free and deterministic, and turns a blank evidence
# slot into a real one. Anchored at the START, like the merchant prefix stripper, because
# these words appear inside trading names — CARD FACTORY, PAYMENTSENSE.
_NARRATIVE_RAIL = (
    (r"^direct\s+debit\b", "direct_debit"),
    (r"^standing\s+order\b", "standing_order"),
    # THE ABBREVIATIONS UK BANKS ACTUALLY PRINT. "DD MANCHESTER NQ OFFICE LEASE" and
    # "SO KINGSWAY PROPERTY GROUP" were read as rail:unknown because only the spelled-out
    # forms were listed - one fewer witness on every standing arrangement in the feed.
    (r"^(dd|ddr)\b", "direct_debit"),
    (r"^(so|sto)\b", "standing_order"),
    (r"^(faster\s+payment|fps|fp)\b", "faster_payment"),
    (r"^(bank\s+giro\s+credit|bgc)\b", "bank_giro_credit"),
    (r"^chaps\b", "chaps"),
    (r"^bacs\b", "bacs"),
    (r"^(card\s+payment|pos)\b", "card"),
    (r"^atm\b", "atm"),
    (r"^(transfer|tfr)\b", "transfer"),
)


def rail_from_narrative(desc):
    """The payment rail the bank named in the description, or None."""
    low = (desc or "").strip().lower()
    for pattern, rail in _NARRATIVE_RAIL:
        if re.search(pattern, low):
            return rail
    return None


def normalize_row(r, d, account_id=""):
    cols = d["columns"]
    desc = (r.get(cols.get("description", "")) or "").strip()
    ref = (r.get(cols.get("reference", "")) or "").strip()
    code = (r.get(cols.get("type", "")) or "").strip()
    if "amount" in cols:                               # single signed column
        amt = money((r.get(cols["amount"]) or "0").replace(",", "") or 0)
    else:                                              # debit / credit columns
        dbt = (r.get(cols["debit"]) or "").strip().replace(",", "")
        crd = (r.get(cols["credit"]) or "").strip().replace(",", "")
        amt = money(crd or 0) - money(dbt or 0)
    bal = None
    if cols.get("balance"):
        b = (r.get(cols["balance"]) or "").strip().replace(",", "")
        bal = money(b) if b else None
    rail = d.get("rail_map", {}).get(code, "unknown")
    if rail == "unknown":
        # no Type column, or a code the dialect does not map — read the narrative
        rail = rail_from_narrative(desc) or "unknown"
    if rail in ("faster_payment",):                    # direction-split rails
        rail += "_out" if amt < 0 else "_in"
    return Txn(bank_id=bank_id(r),
               date=_iso(r.get(cols.get("date", "")) or "", d.get("date_format", "iso")),
               amount=amt, direction="inflow" if amt > 0 else "outflow",
               rail=rail, rail_code=code, description=desc, reference=ref or desc,
               merchant_hint=_clean_hint(desc),
               screened=guard.screen_text(desc + " " + ref),
               balance_after=bal, raw=dict(r), dialect=d["id"],
               country=(r.get(cols.get("country", "")) or "").strip(),
               account_id=account_id)


def _xlsx_rows(path, sheet="xl/worksheets/sheet1.xml"):
    """Minimal stdlib .xlsx reader (zip + XML): header row -> list of dicts. Cells are
    mapped by their CELL REFERENCE (r=\"B2\"), so sparse rows (empty credit column) never
    shift. Float noise like 541.42999999999995 is later killed by money() quantization."""
    import time
    import zipfile
    from xml.etree import ElementTree as ET
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    z = None
    for attempt in range(4):                # OneDrive sync / an open Excel window holds a
        try:                                # transient lock — retry, don't die after a
            z = zipfile.ZipFile(path)       # two-hour ingest (live test #3 postmortem)
            break
        except PermissionError:
            if attempt == 3:
                raise
            time.sleep(1.5 * (attempt + 1))
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).iter(ns + "si"):
            shared.append("".join(t.text or "" for t in si.iter(ns + "t")))

    def col(ref):
        n = 0
        for ch in ref:
            if ch.isalpha():
                n = n * 26 + (ord(ch.upper()) - 64)
            else:
                break
        return n - 1

    grid = []
    for row in ET.fromstring(z.read(sheet)).iter(ns + "row"):
        cells = {}
        for c in row.iter(ns + "c"):
            v = c.find(ns + "v")
            if v is None or v.text is None:
                continue
            cells[col(c.get("r", "A"))] = shared[int(v.text)] if c.get("t") == "s" else v.text
        grid.append(cells)
    grid = [g for g in grid if g]
    if not grid:
        return []
    width = max(max(g) for g in grid) + 1
    header = [(grid[0].get(i) or "").strip() for i in range(width)]
    return [{header[i]: str(g.get(i, "")) for i in range(width) if header[i]}
            for g in grid[1:]]


def normalize_file(path, dialects, account_id=""):
    """Read a bank file (.csv/.tsv/.xlsx), auto-detect its dialect, return
    (txns, dialect_id, anomalies). `anomalies` counts rows whose running balance does
    not walk (a torn or missing row in the SOURCE data — reported, never repaired)."""
    if path.lower().endswith(".xlsx"):
        rows = _xlsx_rows(path)
    else:
        with open(path, encoding="utf-8-sig") as fh:
            head = fh.readline()
        delim = "\t" if "\t" in head else ","
        with open(path, encoding="utf-8-sig") as fh:
            rows = list(csv.DictReader(fh, delimiter=delim))
    if not rows:
        return [], None, 0
    d = detect(rows[0].keys(), dialects)
    if d is None:
        raise ValueError("unrecognised bank dialect: headers %s" % list(rows[0].keys())[:6])
    # the ACCOUNT column, when the dialect declares one (aggregator feeds carry many
    # accounts in one file); otherwise every row belongs to the file's own account
    acc_col = d.get("columns", {}).get("account")
    txns = [normalize_row(r, d, (r.get(acc_col) or account_id) if acc_col else account_id)
            for r in rows]
    txns = [t for t in txns if t.amount != 0]
    anomalies = walk_check(txns, d)
    if d.get("order") == "reverse":
        txns = list(reversed(txns))                    # oldest first for posting
    return txns, d["id"], anomalies


def walk_check(txns, dialect):
    """For dialects with a balance column: verify each row's balance is explained by
    its neighbour. Newest-first files: balance BEFORE row a (= after - movement) must
    equal the next-listed (earlier) row's balance. Forward files: the mirror. Returns
    the count of breaks — evidence of missing/duplicated rows in the SOURCE data."""
    if not dialect.get("columns", {}).get("balance"):
        return 0
    seq = [t for t in txns if t.balance_after is not None]
    reverse = dialect.get("order") == "reverse"
    bad = 0
    for a, b in zip(seq, seq[1:]):
        if reverse:
            ok = (a.balance_after - a.amount) == b.balance_after
        else:
            ok = (b.balance_after - b.amount) == a.balance_after
        bad += 0 if ok else 1
    return bad
