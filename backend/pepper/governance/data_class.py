"""What kind of data is this, and is it allowed to leave the machine?

Pepper's switchboard has two gates and both are about CAPABILITY: Evidence (has this
model earned the lane) and Class (is this task closed-world). Neither asks the question
compliance actually turns on — whether this PAYLOAD may be transmitted at all,
regardless of how good the remote model is.

This module supplies the missing axis. It labels a payload before anything sends it, so
a residency gate can sit ABOVE the capability gates: no amount of earned evidence
should let a customer's personal data out of the building.

WHY LABELLING COMES BEFORE RELOCATION

"We'll self-host" answers where the model runs. It does not answer what we send, and
the two failures are independent — a self-hosted model still logs, still gets backed
up, still ends up in a support bundle. The measurable win available today is sending
less, and that requires knowing what is in there. So: label first, minimise against the
labels, then relocate what remains.

THIS SCANNER MUST NOT BECOME THE LEAK

A detector that records what it found — "matched email d.okafor@northwind.co.uk" — has
copied the personal data into a log that is less protected than the thing it was
guarding. Findings here are COUNTS AND KINDS ONLY. No matched text is returned, stored
or logged, ever. The only exception is `redact()`, which returns the text with findings
replaced, because that is its whole purpose.

CLASSES, most restrictive first:

    RESTRICTED  bank details, card numbers, national identifiers. Never leaves.
    PERSONAL    names, emails, phones, postal addresses — GDPR personal data.
    BUSINESS    company names, invoice numbers, amounts, dates. Commercially
                sensitive, not personal.
    DERIVED     computed facts and classifications only. No raw identifiers.
"""
import re

RESTRICTED = "RESTRICTED"
PERSONAL = "PERSONAL"
BUSINESS = "BUSINESS"
DERIVED = "DERIVED"

ORDER = {DERIVED: 0, BUSINESS: 1, PERSONAL: 2, RESTRICTED: 3}

# Each detector is (kind, class, pattern). Deliberately conservative: a false positive
# costs one unnecessary local routing, a false negative costs a disclosure.
_DETECTORS = [
    # ---- RESTRICTED: financial and identity credentials ----
    ("iban", RESTRICTED, re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b")),
    ("sort_code", RESTRICTED, re.compile(r"\b\d{2}-\d{2}-\d{2}\b")),
    ("account_no", RESTRICTED,
     re.compile(r"\b(?:acc(?:ount)?\s*(?:no|number|#)?\s*[:\-]?\s*)\d{8}\b", re.I)),
    ("card", RESTRICTED, re.compile(r"\b(?:\d[ -]?){13,19}\b")),
    ("ni_number", RESTRICTED,
     re.compile(r"\b[A-CEGHJ-PR-TW-Z]{2}\d{6}[A-D]\b")),
    # ---- PERSONAL: GDPR personal data ----
    ("email", PERSONAL, re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]{2,}\b")),
    # A phone number starts with + or 0, and is not embedded in an alphanumeric token.
    # The loose version matched INV-2026-0417 and redacted it to "INV-[PHONE]" — a
    # privacy control quietly destroying the invoice number it was meant to sit beside.
    # That failure would have surfaced as the extractor getting worse, not as redaction
    # misfiring, which is the most expensive kind of bug this project has.
    ("phone", PERSONAL,
     re.compile(r"(?<![\w-])(?:\+\d{1,3}[\s-]?\d{2,4}|0\d{2,4})[\s-]?\d{3,4}[\s-]?\d{3,4}(?![\w-])")),
    ("uk_postcode", PERSONAL,
     re.compile(r"\b[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2}\b", re.I)),
    ("street_address", PERSONAL,
     re.compile(r"\b\d{1,4}[A-Za-z]?\s+[A-Z][a-z]+\s+"
                r"(road|street|st|avenue|ave|lane|drive|way|close|court|place|"
                r"terrace|crescent|gardens|square|hill|park)\b", re.I)),
    ("person_title", PERSONAL,
     re.compile(r"\b(mr|mrs|ms|miss|dr|prof)\.?\s+[A-Z][a-z]+", re.I)),
]

# Card detectors match any long digit run — invoice numbers, order references and phone
# numbers included. Luhn is what separates a payment card from a long number.
_CARD_KIND = "card"


def _luhn(digits):
    total, alt = 0, False
    for ch in reversed(digits):
        d = ord(ch) - 48
        if alt:
            d *= 2
            if d > 9:
                d -= 9
        total += d
        alt = not alt
    return total % 10 == 0


def scan(text):
    """(class, findings) where findings is {kind: count}. NEVER returns matched text."""
    t = text or ""
    findings = {}
    worst = DERIVED
    for kind, klass, pat in _DETECTORS:
        n = 0
        for m in pat.finditer(t):
            if kind == _CARD_KIND:
                digits = re.sub(r"\D", "", m.group(0))
                if not (13 <= len(digits) <= 19 and _luhn(digits)):
                    continue          # a long number is not a card until Luhn says so
            n += 1
        if n:
            findings[kind] = n
            if ORDER[klass] > ORDER[worst]:
                worst = klass
    return worst, findings


def classify(text, *, has_person_name=None):
    """Class only. `has_person_name` lets a caller feed in the mesh's own person guard
    (vendor_mind.looks_personal), which knows shapes like "MISS D WU" that a regex
    written here would either miss or over-match."""
    klass, _ = scan(text)
    if has_person_name and ORDER[klass] < ORDER[PERSONAL]:
        klass = PERSONAL
    return klass


def redact(text):
    """(redacted_text, findings). The only function that touches matched values, and it
    replaces them rather than reporting them."""
    t = text or ""
    findings = {}
    for kind, _klass, pat in _DETECTORS:
        def _sub(m):
            if kind == _CARD_KIND:
                digits = re.sub(r"\D", "", m.group(0))
                if not (13 <= len(digits) <= 19 and _luhn(digits)):
                    return m.group(0)
            findings[kind] = findings.get(kind, 0) + 1
            return "[%s]" % kind.upper()
        t = pat.sub(_sub, t)
    return t, findings


def may_leave(text, *, allow_up_to=BUSINESS, has_person_name=None):
    """(bool, class, why). The residency decision, stated in one place.

    Fails CLOSED: an unrecognised class is treated as RESTRICTED rather than waved
    through, because the failure mode of a permissive default here is a disclosure that
    nothing reports."""
    klass = classify(text, has_person_name=has_person_name)
    limit = ORDER.get(allow_up_to)
    if limit is None:
        return False, klass, "unknown allowance %r — refusing" % (allow_up_to,)
    if ORDER[klass] <= limit:
        return True, klass, "%s is within the %s allowance" % (klass, allow_up_to)
    return False, klass, ("%s exceeds the %s allowance — this payload must stay on "
                          "local infrastructure" % (klass, allow_up_to))
