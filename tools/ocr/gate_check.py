"""Does a pdf_text.py-only change auto-post a scanned invoice? Reproduce the real gate.

email_in._handle_message decides park-vs-post with these three lines (verbatim, and
line numbers are from the live file):

    355  unread = [m for m in pdf_meta if m.get("error") or m.get("note") == "no_text_layer"]
    356  material = total is None or total >= pepper.cfg.review_threshold
    357  if hits or material or unread:   -> park;  else -> capture_draft(...)  = POST

Today a scan lands with note="no_text_layer", so `unread` is non-empty and the item
ALWAYS parks. If the OCR rung sets note="ocr" and pdf_text.py is changed ALONE, that
same invoice stops matching line 355 -- and a sub-threshold one falls through to
capture_draft with a total that came out of an OCR engine. That is the exact silent
failure this whole investigation exists to prevent, so it is measured, not assumed.

Reads real config; writes nothing.
"""
import os
import sys
from decimal import Decimal

PEPPER = r"C:\Users\losus\OneDrive\Documents\Project Pepper"
sys.path.insert(0, PEPPER)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from backend.pepper import config                          # noqa: E402

THRESHOLD = Decimal(str(config.DEFAULTS["review_threshold"]
                        if hasattr(config, "DEFAULTS") else 500))
print("review_threshold = %s\n" % THRESHOLD)


def gate(note, total, park_notes):
    """The live expression, with the note-matching rule as the only variable."""
    pdf_meta = [{"note": note, "filename": "invoice.pdf"}]
    unread = [m for m in pdf_meta if m.get("error") or m.get("note") in park_notes]
    material = total is None or total >= THRESHOLD
    return "PARK" if (material or unread) else "POST"


TODAY = {"no_text_layer"}                 # the live rule
NAIVE = {"no_text_layer"}                 # pdf_text.py changed alone: "ocr" not listed
FIXED = {"no_text_layer", "ocr"}          # pdf_text.py + the one-line email_in change

CASES = [("scan, unreadable (today)", "no_text_layer", None),
         ("scan, OCR'd, GBP 1284.60", "ocr", Decimal("1284.60")),
         ("scan, OCR'd, GBP 200.00",  "ocr", Decimal("200.00")),
         ("scan, OCR'd, GBP 49.99",   "ocr", Decimal("49.99")),
         ("digital PDF, GBP 200.00",  None,  Decimal("200.00"))]

print("%-28s %-14s %-10s %-12s %s"
      % ("case", "note", "today", "pdf_text only", "pdf_text + email_in"))
print("-" * 88)
danger = 0
for label, note, total in CASES:
    a = gate(note, total, TODAY) if note != "ocr" else "n/a (no OCR)"
    b = gate(note, total, NAIVE)
    c = gate(note, total, FIXED)
    flag = ""
    if note == "ocr" and b == "POST":
        flag = "  <-- OCR total auto-posts, unreviewed"
        danger += 1
    print("%-28s %-14s %-10s %-12s %s%s"
          % (label, note or "-", a, b, c, flag))

print("-" * 88)
print("cases where a pdf_text.py-only change would auto-post OCR output: %d" % danger)
print("=> the email_in.py one-line change is MANDATORY, not optional."
      if danger else "=> pdf_text.py alone would be safe.")
