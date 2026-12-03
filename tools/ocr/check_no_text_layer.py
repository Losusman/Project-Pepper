"""Confirm the fixtures are genuine no-text-layer scans according to Pepper's OWN reader.

Imports the live module read-only. Nothing here writes into Project Pepper.
"""
import os
import sys

PEPPER = r"C:\Users\losus\OneDrive\Documents\Project Pepper"
sys.path.insert(0, PEPPER)
from backend.pepper.ingestion import pdf_text  # noqa: E402

here = os.path.dirname(os.path.abspath(__file__))
fx = os.path.join(here, "fixtures")

print("pdftotext: %s" % (pdf_text.poppler_path() or "NOT FOUND"))
print()
for name in sorted(os.listdir(fx)):
    if not name.endswith(".pdf"):
        continue
    with open(os.path.join(fx, name), "rb") as fh:
        data = fh.read()
    try:
        text, meta = pdf_text.extract(data)
        print("%-20s chars=%-5d extractor=%-18s degraded=%-5s note=%s"
              % (name, meta["chars"], meta["extractor"], meta["degraded"], meta["note"]))
        print("   raw repr: %r" % (text[:120],))
    except pdf_text.PdfExtractionError as e:
        print("%-20s RAISED: %s" % (name, e))
