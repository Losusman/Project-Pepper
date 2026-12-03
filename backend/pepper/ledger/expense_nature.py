"""Nature of expense — IAS 1.104, the analysis a by-function face is REQUIRED to add.

WHY THIS EXISTS

The face is by function: Cost of sales, Research and development, Administrative
expenses. That is IAS 1.103, and it is what a statutory P&L looks like. Opened up, it
told the reader nothing — "Administrative expenses 260,837.25" drilled down to
"Administration 3,679.40" and "Staff costs 158,657.18", which is the caption restating
itself in slightly smaller pieces. No question anybody actually has is answered by that.

IAS 1.104 says so in as many words: an entity presenting by function SHALL disclose
additional information on the nature of expenses. Nature is depreciation, employee
benefits, travel, professional fees — WHAT THE MONEY WAS SPENT ON, which is a different
question from WHICH FUNCTION CONSUMED IT and the one an operator is actually asking.

THE VOCABULARY IS CLOSED, AND ONLY THE FOUNDER GROWS IT

The same rule as ARCHETYPES and FUNCTIONS, for the same reason: a category the engine
invented is a category nobody can compare across periods, and a list that grows itself
silently is a list that means nothing by the end of the year. Anything this module cannot
place is UNCATEGORISED — visible, countable, and a prompt to extend the list deliberately.

IT INFERS FROM WHAT WAS ALREADY DECIDED, AND NEVER CALLS A MODEL

Every signal used here — the account the engine chose, the archetype the event carries,
the merchant the mesh resolved — is a decision that has already been made, recorded and
audited upstream. This module only reads them. That matters twice: an expense category is
a PRESENTATION of the books rather than a new judgement about them, and putting an LLM in
this path would add a model call to every row of a 15,000-row run for a bar chart.

The order below is deliberate. The account is the strongest signal because a human or the
classifier put the transaction there on evidence; the archetype is next; the narrative is
weakest and is only consulted when the first two are silent, because a narrative match is
a guess about words rather than a reading of a decision.
"""
from decimal import Decimal

ZERO = Decimal("0.00")

UNCATEGORISED = "Uncategorised"

#: The closed list. Grown only by the founder — see the module note.
CATEGORIES = (
    "Employee benefits",
    "Depreciation and amortisation",
    "Travel and accommodation",
    "Motor and fuel",
    "Premises and lease",
    "Software and subscriptions",
    "Hosting and infrastructure",
    "Professional fees",
    "Marketing and advertising",
    "Insurance",
    "Utilities and telecoms",
    "Goods and materials",
    "Payment and bank charges",
    "Finance costs",
    "Taxes and duties",
    "Office and general",
    UNCATEGORISED,
)

#: An account whose name already settles the nature. Strongest signal: something put the
#: transaction in this account on evidence, and second-guessing that here would make the
#: chart and the analysis disagree about the same money.
BY_ACCOUNT = {
    "Staff costs": "Employee benefits",
    "Depreciation": "Depreciation and amortisation",
    "Amortisation": "Depreciation and amortisation",
    "Short-term lease expense": "Premises and lease",
    "Property costs": "Premises and lease",
    "Property taxes": "Taxes and duties",
    "Insurance": "Insurance",
    "Selling and marketing": "Marketing and advertising",
    "Distribution": "Goods and materials",
    "Cost of sales": "Goods and materials",
    "Payment processing fees": "Payment and bank charges",
    "Bank charges": "Payment and bank charges",
    "Finance costs": "Finance costs",
    "Interest expense": "Finance costs",
    "Discounts allowed": "Marketing and advertising",
    "Other expense — loss on disposal": "Depreciation and amortisation",
    "Other expense — loss on lease termination": "Premises and lease",
    "Research and development": "Hosting and infrastructure",
    "Administration": "Office and general",
}

#: The event archetype, when the account was too broad. `STAFF_COST` says employee
#: benefits whatever caption the money landed under.
BY_ARCHETYPE = {
    "STAFF_COST": "Employee benefits",
    "BANK_COST": "Payment and bank charges",
    "FINANCE_COST": "Finance costs",
}

#: LAST, AND ONLY WHEN THE DECISIONS ARE SILENT. Each entry is (needles, category); a
#: needle matches the narrative case-insensitively. These are shapes of spend a bank
#: narrative names directly and no upstream decision captures — a hotel is travel however
#: it was captioned.
BY_NARRATIVE = (
    (("hotel", "premier inn", "travelodge", "hilton", "marriott", "airbnb",
      "lufthansa", "easyjet", "ryanair", "british airways", "rail", "trainline",
      "uber", "taxi", "flight", "expedia", "booking.com"),
     "Travel and accommodation"),
    (("petrol", "fuel", "shell", "bp ", "esso", "texaco", "ev charge", "parking",
      "congestion", "vehicle", "autolease", "arval"),
     "Motor and fuel"),
    (("aws", "amazon web", "azure", "google cloud", "gcp", "coreweave", "equinix",
      "colo", "datacent", "hetzner", "digitalocean", "cloudflare", "gpu"),
     "Hosting and infrastructure"),
    (("atlassian", "jira", "slack", "notion", "figma", "github", "datadog",
      "microsoft 365", "office 365", "adobe", "zoom", "subscription", "saas",
      "licence", "license"),
     "Software and subscriptions"),
    (("solicitor", "legal", "accountant", "audit", "consult", "advisory",
      "companies house", "contracting", "recruit"),
     "Professional fees"),
    (("rent", "lease", "office", "workspace", "regus", "wework", "coworking"),
     "Premises and lease"),
    (("insurance", "hiscox", "aviva", "axa"), "Insurance"),
    (("electric", "gas", "water", "broadband", "telecom", "mobile", "vodafone",
      "ee ", "o2 ", "bt ", "utility"),
     "Utilities and telecoms"),
    (("hmrc", "vat", "paye", "duty", "customs"), "Taxes and duties"),
    (("advert", "marketing", "campaign", "google ads", "meta ads", "linkedin ads"),
     "Marketing and advertising"),
)


def categorise(account="", archetype="", narrative="", event=""):
    """-> one of CATEGORIES. Never invents; UNCATEGORISED when nothing decides it.

    Reads decisions before words, and returns the category only — the CALLER keeps the
    amount, because a categoriser that also did arithmetic would be a second place the
    totals could come from."""
    hit = BY_ACCOUNT.get(str(account or "").strip())
    if hit:
        return hit
    hit = BY_ARCHETYPE.get(str(archetype or "").strip().upper())
    if hit:
        return hit
    text = " %s %s " % (str(narrative or ""), str(event or ""))
    text = text.lower()
    for needles, category in BY_NARRATIVE:
        for needle in needles:
            if needle in text:
                return category
    return UNCATEGORISED


def group(rows):
    """[{category, amount, n}] biggest first, from [(amount, account, archetype, desc)].

    Amounts arrive POSITIVE for spend — the caller decides what spend means on its own
    basis (the P&L reads balances, the cash view reads outflows), and normalising that
    here would make this module the third opinion on a number two places already own."""
    by = {}
    for amount, account, archetype, desc in rows:
        cat = categorise(account=account, archetype=archetype, narrative=desc)
        cell = by.setdefault(cat, {"category": cat, "amount": ZERO, "n": 0})
        cell["amount"] += Decimal(str(amount))
        cell["n"] += 1
    return sorted(by.values(), key=lambda c: -c["amount"])
