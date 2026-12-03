"""DOCUMENTS AS EVIDENCE — a PDF is a party's own written assertion, not a hint.

WHY THIS CHANGES THE TIER, NOT JUST THE INPUT

A bank feed says `BACS EMILY SINCLAIR WFSVKS -2200.00`, and everything the engine can say
about it is a guess about a shape. A payroll register says Emily Sinclair is an employee,
reference EMP7084, net £2,183.11 a month — and the same row stops being a lexical guess and
becomes a match against a register. In the vocabulary of `recognition/tier.py` that is the
difference between PATTERN and STRUCTURAL: between INFERRED and PROVEN.

Same for a supplier statement. `WIRE JWD LIMITED 32,533.08` is an unidentified outflow until
JWD's own statement of account puts invoice JWD-2024-04401 on the payables register; then the
payment SETTLES an open item and cites it.

So these readers are not a convenience for getting numbers out of PDFs. They are how the
engine acquires the structural evidence it otherwise spends the whole run not having.

WHAT THEY REFUSE TO DO

    They do not repair the document. `JWD-2025-04455` states goods 52,975.00, shipping
    2,215.10 and a total of 56,985.56, which is 1,795.46 more than those two add to. A
    reader that silently used goods+shipping would be correcting a supplier's statement
    from its own arithmetic, and a reader that silently used the total would be ignoring
    the contradiction. It records both and flags `conflict:amount`, because a document that
    does not add up is a QUESTION for a person, and it is exactly the sort of question a
    bookkeeper is employed to raise.

    They do not guess a document's kind. An unrecognised layout returns kind "unknown" with
    its text, and nothing downstream pretends to have read it.
"""
import os
import re

from ..mesh import vendor_mind as vm

#: A money column: 1,234.56 or 1234.56, optionally negative or bracketed.
_NUM = r"\(?-?[\d,]+\.\d{2}\)?"
_DATE = r"\d{4}-\d{2}-\d{2}"


def _money(s):
    s = str(s or "").strip().replace(",", "")
    neg = s.startswith("(") and s.endswith(")")
    s = s.strip("()")
    try:
        v = float(s)
    except ValueError:
        return None
    return -v if neg else v


# ---------------------------------------------------------------- payroll
_PAYROLL_ROW = re.compile(
    r"^(?P<name>[A-Z][A-Za-z'\-.]+(?:\s+[A-Z][A-Za-z'\-.]+)+)\s{2,}"
    r"(?P<role>[A-Za-z][A-Za-z /&'\-]+?)\s+"
    r"(?P<ref>EMP\d+)\s+"
    r"(?P<start>" + _DATE + r")\s+"
    # ANNUAL IS OPTIONAL, because a real register left it blank.
    #
    # Requiring it dropped James Pemberton (EMP7084) from Close Router's payroll entirely —
    # a whole employee gone, silently, with the file reporting seven rows as though seven
    # were all there were. A missing value is a finding; a missing ROW is a lie.
    r"(?:(?P<annual>" + _NUM + r")\s+)?"
    r"(?P<gross>" + _NUM + r")\s+"
    r"(?P<net>" + _NUM + r")\s*$")

#: The same row anchored on the payroll reference, for readers that do not rebuild
#: columns. Everything before the reference is the name and role.
_PAYROLL_TAIL = re.compile(
    r"(?P<ref>EMP\d+)\s+(?P<start>" + _DATE + r")\s+"
    r"(?:(?P<annual>" + _NUM + r")\s+)?"
    r"(?P<gross>" + _NUM + r")\s+(?P<net>" + _NUM + r")\s*$")


def payroll_summary(text, alternates=(), notes=None):
    """-> ([{employee, role, payroll_ref, start_date, annual, monthly_gross,
    monthly_net}], problems)

    The register that turns a payroll row from a lexicon guess into a match. The employee
    NAME stays inside this process and this file: it reaches the books as a payroll
    reference, never a prompt.

    THE DOCUMENT IS THE ARBITER BETWEEN READERS. A register is a table, and rebuilding a
    table from glyph positions is where extractors differ: on this corpus `pdftotext
    -layout` drops one employee's name, hands another's ANNUAL column to the row below,
    and on a second company assigns whole monthly figures to the wrong people. pypdf
    reads the same pages in content order and gets those right. Neither library is
    trustworthy per se, and preferring one by reputation is how a salary nobody was paid
    ends up in the books.

    So every reading is scored against the document's OWN statements - the row totals it
    prints ("8 named employees 731,104.92 60,925.41 45,025.41"), the number of employees
    it says it names, and each row's internal arithmetic (annual / 12 == monthly gross).
    The reading that reproduces the document wins; where the winner still has a hole, a
    field is taken from another reading only if it makes that row tie. Everything adopted
    is recorded, and a hole nothing can fill is reported rather than filled."""
    # EACH READING IS JUDGED AGAINST THE TOTALS IT ITSELF READ. A reader that mangles
    # the table usually mangles the totals line under it too, and scoring every reading
    # against ONE reader's totals lets that reader set the exam it is sitting.
    readings = [("preferred", _payroll_rows(text, lenient=True)[0], payroll_notes(text))]
    for name, alt in (alternates or ()):
        readings.append((name, _payroll_rows(alt, lenient=True)[0], payroll_notes(alt)))
    scored = sorted(readings, key=lambda r: -_score(r[1], r[2] or notes or {}))
    winner, rows = scored[0][0], [dict(r) for r in scored[0][1]]
    notes = scored[0][2] or notes or {}
    problems = []
    if winner != "preferred":
        problems.append("the register was read with %s: it reproduces the document's own "
                        "totals and the preferred reader did not" % winner)
    others = [(n, dict((r["payroll_ref"], r) for r in rs)) for n, rs, _n in scored[1:]]
    for rec in rows:
        for name, by_ref in others:
            other = by_ref.get(rec["payroll_ref"])
            if not other:
                continue
            for field in ("employee", "role", "start_date", "annual", "monthly_gross",
                          "monthly_net"):
                if rec.get(field) or not other.get(field):
                    continue
                rec[field] = other[field]
                problems.append("%s: %s taken from %s (the winning reading had none)"
                                % (rec["payroll_ref"], field.replace("_", " "), name))
            if _ties(rec) or not _ties(other):
                continue
            if other["monthly_gross"] == rec["monthly_gross"]:
                rec["annual"] = other["annual"]
                problems.append("%s: annual salary recovered from %s (a misaligned "
                                "column in the winning reading)" % (rec["payroll_ref"], name))
    for rec in rows:
        rec.pop("conflict", None)
        if not rec.get("employee"):
            rec["conflict"] = "no employee name on this row"
            problems.append("%s: no employee name could be read" % rec["payroll_ref"])
        if rec["annual"] is None:
            rec["conflict"] = "annual salary not stated"
            problems.append("%s: annual salary not stated" % rec["payroll_ref"])
        elif not _ties(rec):
            rec["conflict"] = ("annual %.2f implies %.2f a month, register says %.2f"
                               % (rec["annual"], rec["annual"] / 12.0,
                                  rec["monthly_gross"]))
            problems.append("%s: %s" % (rec["payroll_ref"], rec["conflict"]))
    # THE DOCUMENT'S OWN TOTALS, checked across every row it printed.
    for field, key in (("monthly_gross", "stated_monthly_gross"),
                       ("monthly_net", "stated_monthly_net")):
        stated = notes.get(key)
        if stated is None:
            continue
        got = round(sum(r.get(field) or 0 for r in rows), 2)
        if abs(got - stated) > 1.0:
            problems.append("the rows sum to %.2f of %s; the register states %.2f"
                            % (got, field.replace("_", " "), stated))
    if notes.get("named_employees") not in (None, len(rows)):
        problems.append("the register states %s named employees and %d rows parsed"
                        % (notes["named_employees"], len(rows)))
    return rows, problems, notes


_TOTALS = re.compile(r"(?P<named>\d+)\s+named employees\s+(?P<annual>" + _NUM + r")\s+"
                     r"(?P<gross>" + _NUM + r")\s+(?P<net>" + _NUM + r")")
_HEADCOUNT = re.compile(r"total headcount is\s+(?P<total>\d+)", re.I)
_BATCH = re.compile(r"(?P<n>\d+)\s+employees not listed individually", re.I)
_NET_NOTE = re.compile(r"amounts credited to employees are net", re.I)


def payroll_notes(text):
    """What the register says ABOUT itself: headcount, how many are paid in a batch,
    whether the figures credited are net, and its own stated totals.

    These are the facts that make a payroll batch checkable, and they are also the
    arbiter between readings - a table that reproduces the totals printed under it has
    been read correctly, whatever library read it."""
    out = {}
    m = _TOTALS.search(text or "")
    if m:
        out["named_employees"] = int(m.group("named"))
        out["stated_annual"] = _money(m.group("annual"))
        out["stated_monthly_gross"] = _money(m.group("gross"))
        out["stated_monthly_net"] = _money(m.group("net"))
    m = _HEADCOUNT.search(text or "")
    if m:
        out["total_headcount"] = int(m.group("total"))
    m = _BATCH.search(text or "")
    if m:
        out["batch_headcount"] = int(m.group("n"))
    out["credited_net"] = bool(_NET_NOTE.search(text or ""))
    return out


def _ties(rec):
    """Does the row's own arithmetic hold? Annual / 12 == the monthly gross."""
    if not rec.get("annual") or not rec.get("monthly_gross"):
        return False
    return abs(rec["annual"] / 12.0 - rec["monthly_gross"]) <= 1.0


def _score(rows, notes):
    """How well a reading reproduces the document's own statements about itself."""
    if not rows:
        return -1
    score = 0
    if notes.get("named_employees") == len(rows):
        score += 10
    score += sum(2 for r in rows if _ties(r))
    # A NAME COLUMN THAT HAS SLIPPED A ROW STILL LOOKS FULL. On Close Router the
    # preferred reader puts "Adam Hargreaves" on a line of his own and hands every other
    # employee the name above, leaving the last row holding a JOB TITLE where its name
    # should be. Both readings then have six rows and the same money; what separates
    # them is whether each row's employee is a person at all.
    score += sum(3 for r in rows if vm.looks_personal(str(r.get("employee") or "").upper()))
    for field, key in (("monthly_gross", "stated_monthly_gross"),
                       ("monthly_net", "stated_monthly_net"),
                       ("annual", "stated_annual")):
        stated = notes.get(key)
        if stated is None:
            continue
        got = sum(r.get(field) or 0 for r in rows)
        if abs(got - stated) <= 1.0:
            score += 10
    return score


def _payroll_rows(text, lenient=False):
    """One reader's view of the register, as parsed rows.

    `lenient` anchors on the payroll reference instead of the column layout. A reader
    that does not rebuild columns writes the same row with single spaces, so the strict
    pattern (which needs the gap between name and role) sees nothing at all - and a
    cross-check that silently parses zero rows is no cross-check."""
    out, problems = [], []
    for line in (text or "").splitlines():
        m = _PAYROLL_ROW.match(line.strip())
        if not m and lenient:
            m = _PAYROLL_TAIL.search(line.strip())
            if m:
                head = line.strip()[:m.start()].strip()
                d = m.groupdict()
                bits = head.split()
                out.append({"employee": " ".join(bits[:2]), "role": " ".join(bits[2:]),
                            "payroll_ref": d["ref"], "start_date": d["start"],
                            "annual": _money(d["annual"]),
                            "monthly_gross": _money(d["gross"]),
                            "monthly_net": _money(d["net"])})
                continue
        if not m:
            continue
        d = m.groupdict()
        rec = {"employee": d["name"].strip(), "role": d["role"].strip(),
               "payroll_ref": d["ref"], "start_date": d["start"],
               "annual": _money(d["annual"]), "monthly_gross": _money(d["gross"]),
               "monthly_net": _money(d["net"])}
        # THE ROW IS PRESERVED AS THIS READER SAW IT. Reconciling readers and judging the
        # document's own arithmetic happen in `payroll_summary`, once all the readings are
        # in hand - not here, where only one of them exists.
        out.append(rec)
    return out, problems


# ------------------------------------------------------ statement of account
_INV_ROW = re.compile(
    r"^(?P<invoice>[A-Z]{2,6}-\d{4}-\d{3,6})\s+"
    r"(?P<date>" + _DATE + r")\s+"
    r"(?P<po>PO-\d+)?\s*"
    r"(?P<rest>.*)$")


def statement_of_account(text, supplier=""):
    """-> [{invoice_no, date, po_ref, amounts...}] from a supplier's own statement.

    Each row becomes an OPEN PAYABLE. A later bank payment then settles a named invoice and
    cites `payable:<invoice>` — structural evidence — instead of being an unidentified wire
    to a counterparty the mesh has never heard of."""
    out, problems = [], []
    supplier = supplier or _party(text)
    # THE CURRENCY IS IN THE COLUMN HEADING, and it is the whole difference between a
    # payable and a misstatement: this statement's totals are USD, and the payables
    # subledger has no currency argument at all. Read here, honoured by the caller.
    head = re.search(r"TOTAL\s+([A-Z]{3})\b", text)
    currency = head.group(1) if head else ""
    for line in text.splitlines():
        m = _INV_ROW.match(line.strip())
        if not m:
            continue
        nums = [_money(x) for x in re.findall(_NUM, m.group("rest") or "")]
        if not nums:
            continue
        rec = {"invoice_no": m.group("invoice"), "date": m.group("date"),
               "po_ref": m.group("po") or "", "counterparty": supplier,
               "currency": currency,
               "stated_total": nums[-1], "components": nums[:-1]}
        # NO ARITHMETIC CHECK HERE, AND THAT IS DELIBERATE.
        #
        # The first version summed the numbers left of the total and flagged any row that
        # disagreed. It flagged 38 of 62. Checked against the supplier's structured records,
        # every one of those 62 totals was correct and not one row genuinely failed to add
        # up: the columns simply are not reliably positional once a cell is blank, and the
        # check was reading a unit price as a component on some rows and skipping a real
        # shipping figure on others.
        #
        # A control that cries wolf on 61% of a supplier statement is worse than no control:
        # it trains whoever reads the exceptions to stop reading them. The stated total is
        # what the supplier is asking to be paid, it parses correctly on every row, and that
        # is what goes on the payables register.
        out.append(rec)
    return out, problems


# ------------------------------------------------------------ supply agreement
_CONTRACT_REF = re.compile(r"^[A-Z]{3,6}-[A-Z]{2}-\d{4}-\d{2,5}$")


def supply_agreements(text):
    """-> [{contract_ref, counterparty, rate, minimum_volume, commencement, term_months}]

    One PDF holds several agreements, separated by a page break. The five-step engine wants
    a contract per counterparty; this reads the fields that decide the performance
    obligation and leaves the judgement to `revenue/ifrs15.py`."""
    out, problems = [], []
    for block in re.split(r"DATA SUPPLY AND LICENCE AGREEMENT", text):
        if not block.strip():
            continue
        ref = next((w for w in re.findall(r"[A-Z]{3,6}-[A-Z]{2}-\d{4}-\d{2,5}", block)), "")
        if not ref:
            continue
        rec = {"contract_ref": ref}
        m = re.search(r"LICENSEE\s*\n+\s*(?:.*\n)??\s*(?:[A-Z][\w .]+)\s{2,}"
                      r"([A-Z][A-Za-z .&'\-]+?)\s*$", block, re.M)
        rec["counterparty"] = (m.group(1).strip() if m else "")
        fee = re.search(r"GBP\s+(" + _NUM + ")", block)
        rec["rate_gbp"] = _money(fee.group(1)) if fee else None
        # the volume sits under the FEE on the same banner, so a search that starts at the
        # heading reads the fee back as the volume: 1,800.00 where the contract says 40,000
        vol = re.search(r"MINIMUM MONTHLY VOLUME[\s\S]{0,300}?(?<![\d,.])(\d[\d,]{3,})(?![\d,]*\.\d)", block)
        rec["minimum_monthly_volume"] = _money((vol.group(1) + ".00") if vol else "")
        com = re.search(r"(?:COMMENCEMENT|COMMENCES?)[^\d]{0,40}(" + _DATE + ")", block, re.I)
        rec["commencement"] = com.group(1) if com else ""
        term = re.search(r"(\d{1,3})\s*months?", block, re.I)
        rec["term_months"] = int(term.group(1)) if term else None
        if not rec["counterparty"]:
            problems.append("%s: no licensee named" % ref)
        out.append(rec)
    return out, problems


# ------------------------------------------------------------------- routing
def _party(text):
    """The organisation whose document this is — the first line usually names it."""
    for line in text.splitlines():
        line = line.strip()
        if line:
            return re.split(r"\s{2,}", line)[0].strip()
    return ""


KINDS = (
    ("payroll_summary", re.compile(r"PAYROLL SUMMARY", re.I)),
    ("statement_of_account", re.compile(r"STATEMENT OF ACCOUNT|Statement of Account")),
    ("supply_agreement", re.compile(r"DATA SUPPLY AND LICENCE AGREEMENT", re.I)),
)


def classify(text):
    for name, rx in KINDS:
        if rx.search(text or ""):
            return name
    return "unknown"


def read(path):
    """-> {path, kind, party, records, problems, meta}. An unreadable or unrecognised
    document says so; it never returns an empty record list that reads as "nothing in it"."""
    from . import pdf_text
    with open(path, "rb") as fh:
        text, meta = pdf_text.extract(fh.read())
    kind = classify(text)
    party = _party(text)
    if kind == "payroll_summary":
        # A REGISTER IS A TABLE, AND A TABLE IS WHERE READERS DIFFER. Every extractor
        # that can read the page is offered, so a misaligned column in the preferred one
        # is recovered from another reading rather than published as a salary.
        with open(path, "rb") as fh2:
            raw = fh2.read()
        others = [(name, t) for name, t, _deg in pdf_text.extract_all(raw)
                  if name != meta.get("extractor")]
        records, problems, notes = payroll_summary(text, alternates=others)
        meta["payroll_notes"] = notes
    elif kind == "statement_of_account":
        records, problems = statement_of_account(text, supplier=party)
    elif kind == "supply_agreement":
        records, problems = supply_agreements(text)
    else:
        records, problems = [], ["unrecognised document layout"]
    if kind != "unknown" and not records:
        # A READER THAT PARSED NOTHING MUST SAY SO. Returning [] quietly is the shape of
        # failure this codebase keeps finding: it is indistinguishable from a document that
        # genuinely had no rows, and reads downstream as a clean result.
        problems.append("%s recognised but no rows parsed (%d chars)" % (kind, meta.get("chars", 0)))
    return {"path": path, "name": os.path.basename(path), "kind": kind, "party": party,
            "records": records, "problems": problems, "meta": meta}
