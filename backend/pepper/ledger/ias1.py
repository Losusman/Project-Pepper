"""IAS 1 Presentation of Financial Statements — the presentation Mind.

Reads the IAS 1 principles (the_mind/principles/ias1) and applies the actionable ones to
turn the raw ledger into an IAS 1-compliant presentation, citing the paragraph behind every
classification (so the audit trail is IAS-1-driven, not hard-coded convention):

  * STATEMENT OF FINANCIAL POSITION — assets & liabilities split CURRENT vs NON-CURRENT
    (IAS 1.60, 66, 69, 70); no offsetting (IAS 1.32).
  * P&L by FUNCTION (IAS 1.103) with the mandatory NATURE-of-expense note (IAS 1.104):
    depreciation, amortisation, employee benefits.
  * GENERAL-FEATURE checks — accrual basis (IAS 1.27), no offsetting (IAS 1.32), going
    concern (IAS 1.25), materiality (IAS 1.29, v1 = everything material).

The Mind decides current/non-current the way IAS 16 decides capitalise/expense: by the
principle, with the paragraph recorded.
"""
import os
from decimal import Decimal

ZERO = Decimal("0.00")
_DIR = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                     "..", "..", "..", "the_mind", "principles", "ias1"))

# account -> (SOFP section, IAS 1 paragraph). Drives current/non-current per IAS 1.66/69/70.
_SOFP = {
    "PPE": ("Non-current assets", "IAS 1.66"),
    "Property, plant and equipment": ("Non-current assets", "IAS 1.66"),
    "Accumulated depreciation": ("Non-current assets", "IAS 1.66"),
    "Capital work in progress": ("Non-current assets", "IAS 1.66 / IAS 16.55"),
    "Intangible assets": ("Non-current assets", "IAS 1.66"),
    "Investment property": ("Non-current assets", "IAS 1.66"),
    "Right-of-use assets": ("Non-current assets", "IAS 1.66"),
    "Bank": ("Current assets", "IAS 1.66(d)"),
    "Cash": ("Current assets", "IAS 1.66(d)"),
    "Trade receivables": ("Current assets", "IAS 1.66(a)"),
    "Prepayments": ("Current assets", "IAS 1.66(a)"),
    "Inventories": ("Current assets", "IAS 1.66(a)"),
    "Owner's funding": ("Equity", "IAS 1.54(r)"),
    "Share capital": ("Equity", "IAS 1.54(r)"),
    "Share premium": ("Equity", "IAS 1.54(r)"),
    "Land": ("Non-current assets", "IAS 1.54(a)"),
    "Retained earnings": ("Equity", "IAS 1.54(r)"),
    "Trade payables": ("Current liabilities", "IAS 1.70"),      # working capital -> current
    "Unapplied customer receipts": ("Current liabilities", "IAS 1.69 / IFRS 15.106"),
    "Refund liability": ("Current liabilities", "IAS 1.69 / IFRS 15.55"),
    "Client money payable": ("Current liabilities", "IAS 1.69 / IAS 32.11"),
    "Due to principals (agency)": ("Current liabilities", "IAS 1.69 / IFRS 15.B36"),
    "Withholding tax payable": ("Current liabilities", "IAS 1.69"),
    # one line until the current portion is split out (IAS 1.69(d))
    "Hire purchase liability": ("Non-current liabilities", "IAS 1.69 / IFRS 9.4.2.1"),
    "Accrued employee benefits": ("Current liabilities", "IFRS for SMEs 28.3 / 28.6"),
    "Long-term employee benefit obligations": ("Non-current liabilities",
                                               "IFRS for SMEs 28.30"),
    "Accruals": ("Current liabilities", "IAS 1.70"),
    "Current tax": ("Current liabilities", "IAS 1.54(n)"),
    "Provisions (current)": ("Current liabilities", "IAS 1.69"),
    "Lease liabilities (non-current)": ("Non-current liabilities", "IAS 1.69"),
    "Loans (non-current)": ("Non-current liabilities", "IAS 1.69"),
    "Deferred tax": ("Non-current liabilities", "IAS 1.56"),
}
SECTIONS = ["Non-current assets", "Current assets", "Equity",
            "Non-current liabilities", "Current liabilities"]


def load_ias1(directory=None):
    d = directory or _DIR
    out = []
    if os.path.isdir(d):
        for name in sorted(os.listdir(d)):
            if not name.endswith(".md"):
                continue
            with open(os.path.join(d, name), encoding="utf-8") as fh:
                parts = fh.read().split("---", 2)
            if len(parts) >= 3:
                meta = {"body": parts[2].strip()}
                for line in parts[1].splitlines():
                    if ":" in line:
                        k, _, v = line.partition(":")
                        meta[k.strip()] = v.strip()
                out.append(meta)
    return out


def classify(account, coa_type):
    """(SOFP section, IAS 1 paragraph) for a balance-sheet account."""
    if account in _SOFP:
        return _SOFP[account]
    if coa_type == "asset":
        return "Current assets", "IAS 1.66"
    if coa_type == "liability":
        return "Current liabilities", "IAS 1.69"
    return "Equity", "IAS 1.54(r)"


def _result_for_period(ledger):
    income = -sum((ledger.balance(a) for a, t in ledger.coa.items() if t == "income"), ZERO)
    expense = sum((ledger.balance(a) for a, t in ledger.coa.items() if t == "expense"), ZERO)
    return income - expense


def sofp(ledger, bank_accounts=()):
    """IAS 1 statement of financial position: {section: [(account, amount, para)]}, plus
    totals and the balance check. Assets positive; liabilities/equity shown positive."""
    sections = {s: [] for s in SECTIONS}
    for acc, t in ledger.coa.items():
        if t not in ("asset", "liability", "equity") or ledger.balance(acc) == 0:
            continue
        amount = ledger.balance(acc) if t == "asset" else -ledger.balance(acc)
        section, para = classify(acc, t)
        # OVERDRAFT: A BANK ACCOUNT IN CREDIT IS A LIABILITY, NOT NEGATIVE CASH.
        #
        # Presentation only — no reclassification posting, because nothing economic
        # happened: the same account simply sits on the other side at this date and may
        # sit back tomorrow. IAS 1.66/69 puts it in current liabilities, and IAS 1.32
        # forbids netting it against other bank balances, so a group with one overdrawn
        # and one positive account shows BOTH, not the difference.
        # WHICH ACCOUNTS MAY GO OVERDRAWN is a fact about the account, not its name.
        # Once a sub-GL is called "Citi Checking" no prefix finds it, and an overdrawn
        # balance would sit in current ASSETS as negative cash.
        is_bank = acc in set(bank_accounts) or acc.startswith(("Bank", "Broker"))
        if t == "asset" and amount < 0 and is_bank:
            section, para = "Current liabilities", "IAS 1.69 (bank overdraft)"
            acc = acc + " — overdrawn"
            amount = -amount
        sections[section].append((acc, amount, para))
    net = _result_for_period(ledger)                            # rolls P&L result into equity
    if net != 0:
        sections["Equity"].append(("Retained earnings (result for the period)", net, "IAS 1.106"))
    total_assets = sum((a for _, a, _ in sections["Non-current assets"] + sections["Current assets"]), ZERO)
    total_eq = sum((a for _, a, _ in sections["Equity"]), ZERO)
    total_liab = sum((a for _, a, _ in sections["Non-current liabilities"] + sections["Current liabilities"]), ZERO)
    return sections, total_assets, total_eq, total_liab


def nature_note(ledger):
    """IAS 1.104 — nature of expenses to disclose when the P&L is presented by function."""
    out = []
    for acc, label in (("Depreciation", "Depreciation"), ("Amortisation", "Amortisation"),
                       ("Staff costs", "Employee benefits expense")):
        if acc in ledger.coa and ledger.balance(acc) != 0:
            out.append((label, ledger.balance(acc), "IAS 1.104"))
    return out


def compliance(ledger, subledger=None):
    """The IAS 1 general features, each with its paragraph and a live check where possible."""
    rows = []
    if subledger is not None and "Trade payables" in ledger.coa:
        ok = subledger.control_balance() == -ledger.balance("Trade payables")
        rows.append(("Accrual basis", "IAS 1.27",
                     "payables recognised when incurred; subledger ties to GL" + (" OK" if ok else " MISMATCH")))
    else:
        rows.append(("Accrual basis", "IAS 1.27", "items recognised when criteria met, not on cash movement"))
    rows.append(("No offsetting", "IAS 1.32", "assets and liabilities presented gross; no netting"))
    rows.append(("Going concern", "IAS 1.25", "prepared on a going concern basis; no material uncertainties"))
    rows.append(("Materiality", "IAS 1.29", "every item treated as material (v1 policy)"))
    rows.append(("No extraordinary items", "IAS 1.87", "no item presented as extraordinary"))
    return rows


def pack(ledger, report_date, subledger=None, bank_accounts=()):
    """THE IAS 1 PACK AS DATA. Every number, no formatting.

    `render` used to compute and print in one pass, so the only way to obtain a balance
    sheet was to receive it as text and parse it back. That is fine for a terminal and
    useless for an API, which needs the same numbers as JSON — and re-deriving them in a
    second code path is how a screen and a printout start disagreeing.

    So the arithmetic lives here and `render` became a formatter over it. One source of
    the numbers, two presentations."""
    sections, ta, te, tl = sofp(ledger, bank_accounts)
    return {
        "report_date": str(report_date),
        "principles_loaded": len(load_ias1()),
        "sofp": {
            "sections": [{"section": sec,
                          "lines": [{"account": a, "amount": amt, "paragraph": para}
                                    for a, amt, para in sections[sec]]}
                         for sec in SECTIONS if sections[sec]],
            "total_assets": ta,
            "total_equity": te,
            "total_liabilities": tl,
            "total_equity_and_liabilities": te + tl,
            # The check is reported as a FACT, not implied by two totals a reader is
            # expected to subtract. A statement that does not balance must say so.
            "balances": ta == te + tl,
            "difference": ta - te - tl,
        },
        "nature_note": [{"label": l, "amount": amt, "paragraph": para}
                        for l, amt, para in nature_note(ledger)],
        "compliance": [{"feature": n, "paragraph": para, "note": note}
                       for n, para, note in compliance(ledger, subledger)],
    }


def render(ledger, report_date, subledger=None, out=print, bank_accounts=()):
    """Print the IAS 1 pack. A FORMATTER over `pack` — it computes nothing itself.

    `bank_accounts` is the registered sub-GL set, and it is not decoration: the overdraft
    rule in `sofp` finds a bank by NAME unless it is told otherwise, so without it an
    overdrawn 'Citi Checking 4021' presents as negative cash in current ASSETS instead of
    a current liability (IAS 1.69).

    It was used in the body and never declared, so every call raised NameError and the
    whole pack was unreachable. Keyword with a default, so existing positional callers
    are unchanged."""
    def g(x):
        return f"£{x:,.2f}"
    d = pack(ledger, report_date, subledger, bank_accounts)
    out("IAS 1 PRESENTATION  (%d principles loaded; every line cites its paragraph)"
        % d["principles_loaded"])
    out("\nSTATEMENT OF FINANCIAL POSITION @ %s" % report_date)
    for sec in d["sofp"]["sections"]:
        out("  %s" % sec["section"])
        for ln in sec["lines"]:
            out(f"    {ln['account']:<34}{g(ln['amount']):>13}   [{ln['paragraph']}]")
    out(f"  {'-'*49}")
    out(f"  {'TOTAL ASSETS':<34}{g(d['sofp']['total_assets']):>13}")
    out(f"  {'TOTAL EQUITY + LIABILITIES':<34}{g(d['sofp']['total_equity_and_liabilities']):>13}")
    out(f"  >>> {'BALANCES' if d['sofp']['balances'] else 'OFF by ' + g(d['sofp']['difference'])}"
        f"  (IAS 1.60 current/non-current)")
    out("\nNOTE — NATURE OF EXPENSES (IAS 1.104, required with the by-function P&L)")
    for n in d["nature_note"]:
        out(f"    {n['label']:<34}{g(n['amount']):>13}   [{n['paragraph']}]")
    out("\nGENERAL FEATURES / COMPLIANCE")
    for c in d["compliance"]:
        out(f"    {c['feature']:<22} [{c['paragraph']:<10}] {c['note']}")
