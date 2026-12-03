"""WHAT A CITATION IS FOR — and which kind of paragraph can justify a posting.

THE 920 ROWS

Across four corpus companies, 920 decisions cited `IAS 1.103` as their authority. IAS 1.103
says an entity presenting expenses BY FUNCTION shall disclose additional information on
their nature. It is a rule about the FACE OF A STATEMENT. It has nothing to say about
whether a cost was incurred, when it was incurred, or which caption it belongs to — and it
was the whole stated basis for nearly a thousand postings.

Nobody wrote that on purpose. It was a default: `(rec or {}).get("reason", "IAS 1.103")`,
a placeholder that became an audit trail. And it reads perfectly well — an auditor scanning
the column sees a real paragraph of a real standard next to every row.

THE DISTINCTION THAT MATTERS

    recognition   does this belong in the books at all, and when
                  IAS 1.27 accrual · IAS 16.7 · IFRS 15.31 · IFRS 16.22
    measurement   at what amount
                  IAS 16.30 · IFRS 9.5.1.1 · IAS 21.21
    presentation  where it appears on the face of a statement
                  IAS 1.82 · IAS 1.99-105 · IAS 7.10
    disclosure    what must be said about it in the notes
                  IAS 1.112+ · IAS 16.73+ · IFRS 15.110+

A posting is a RECOGNITION act. It may also be governed by presentation and disclosure
paragraphs, and citing those alongside is right — but a posting whose ONLY authority is a
presentation paragraph has not been justified at all. It has been described.

WHY A SHORT DECLARED LIST AND NOT A PARSER

Classifying every paragraph of every standard is a project. Classifying the ones this engine
actually cites is five minutes and catches the defect. Anything unlisted is UNKNOWN and does
not fail the check — a lint that guesses would be the same error one level up.
"""
import re

RECOGNITION = "recognition"
MEASUREMENT = "measurement"
PRESENTATION = "presentation"
DISCLOSURE = "disclosure"
UNKNOWN = "unknown"

#: (standard, paragraph-matching regex) -> kind. Declared, narrow, and extended only when
#: the engine starts citing something new.
KINDS = (
    # ---- presentation: the face of a statement -------------------------------
    (r"^IAS\s*1\.(82|85|54|55|60|66|69)\b", PRESENTATION),
    (r"^IAS\s*1\.(99|100|101|102|103|104|105)\b", PRESENTATION),
    (r"^IAS\s*7\.(10|11|12|13|14|18|21)\b", PRESENTATION),
    # ---- disclosure: the notes ------------------------------------------------
    (r"^IAS\s*1\.1[1-3]\d\b", DISCLOSURE),
    (r"^IAS\s*16\.7[3-9]\b", DISCLOSURE),
    (r"^IFRS\s*15\.1[1-2]\d\b", DISCLOSURE),
    # ---- recognition: does it belong in the books, and when --------------------
    (r"^IAS\s*1\.27\b", RECOGNITION),
    (r"^IAS\s*16\.7\b", RECOGNITION),
    (r"^IAS\s*23\.8\b", RECOGNITION),
    (r"^IAS\s*38\.(21|54|57)\b", RECOGNITION),
    (r"^IAS\s*40\.(16|20)\b", RECOGNITION),
    (r"^IFRS\s*9\.(3\.3\.1|5\.1\.1)\b", RECOGNITION),
    (r"^IFRS\s*15\.(9|31|35|38|47|56)\b", RECOGNITION),
    (r"^IFRS\s*16\.(22|46)\b", RECOGNITION),
    # ---- measurement ----------------------------------------------------------
    (r"^IAS\s*16\.(30|31|43)\b", MEASUREMENT),
    (r"^IAS\s*21\.(21|23)\b", MEASUREMENT),
    (r"^IAS\s*36\.59\b", MEASUREMENT),
)

_COMPILED = tuple((re.compile(rx, re.I), kind) for rx, kind in KINDS)
#: a citation is a paragraph reference, not a sentence. `pattern:fee; merchant:none` is
#: evidence that ended up in the paragraph column, and is not a citation at all.
_CITE = re.compile(r"\b(IAS|IFRS|SIC|IFRIC)\s*\d+[A-Z]?\.[\d.]+[a-z()]*", re.I)


def citations(text):
    """The standard references inside a free-text paragraph field."""
    return [m.group(0) for m in _CITE.finditer(str(text or ""))]


def kind(citation):
    for rx, k in _COMPILED:
        if rx.match(str(citation or "").strip()):
            return k
    return UNKNOWN


def justifies_a_posting(text):
    """(ok, why). False only when a citation IS present and every one of them is
    presentation or disclosure — the 920-row case.

    A decision with no citation at all is a different failure and is not this check's
    business: `verify_books` already refuses an unattributed posting, and a row parked for
    want of evidence is supposed to have no standard behind it."""
    found = citations(text)
    if not found:
        return True, "no citation to judge"
    kinds = [kind(c) for c in found]
    if any(k in (RECOGNITION, MEASUREMENT, UNKNOWN) for k in kinds):
        return True, ", ".join("%s=%s" % kv for kv in zip(found, kinds))
    return False, "cites only %s: %s" % (
        "/".join(sorted(set(kinds))), ", ".join(found))
