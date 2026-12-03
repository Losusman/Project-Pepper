"""The dangerous middle: scans bad enough to read SOMETHING, not well enough to be right.

The blank page is easy -- 0 words, the floor catches it. The failure that actually hurts
Pepper is the one in between: OCR reads a confident-looking "1,264.60" where the paper
says "1,284.60". scrape() returns 4/4 facts, every floor passes, and a wrong total posts.

This script prints, for each degraded fixture, EXACTLY WHICH of the four facts is wrong
and what the confidence proxy said about it. Nothing is asserted; the numbers are shown.
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PEPPER = r"C:\Users\losus\OneDrive\Documents\Project Pepper"
sys.path.insert(0, PEPPER)
sys.path.insert(0, HERE)

from backend.pepper.ingestion.email_in import scrape       # noqa: E402
import ocr                                                 # noqa: E402
import ocr_layout                                          # noqa: E402
import pdf_images                                          # noqa: E402

TRUTH = {"total": "1284.60", "invoice_no": "NG-2026-0481", "invoice_date": "2026-07-14"}
SUPPLIER = "NORTHGATE OFFICE SUPPLIES LTD"
NAMES = ["scan_clean", "scan_degraded", "scan_widegap", "scan_injection",
         "scan_faxed", "scan_shredded", "scan_blank"]

print("%-15s %6s %5s %5s %6s   %-9s %-13s %-11s %-4s  %s"
      % ("fixture", "words", "junk", "conf", "sec", "total", "invoice_no", "date",
         "supp", "verdict"))
print("-" * 118)

for name in NAMES:
    path = os.path.join(HERE, "fixtures", name + ".pdf")
    if not os.path.exists(path):
        continue
    data = open(path, "rb").read()
    t0 = time.time()
    try:
        text, meta = ocr.page_text(data)
        dt = time.time() - t0
    except (ocr.OcrError, pdf_images.PdfImageError) as e:
        print("%-15s %6s %5s %5s %6.2f   REFUSED: %s"
              % (name, "-", "-", "-", time.time() - t0, str(e)[:60]))
        continue

    # recompute the raw junk ratio on the engine's own tokens, for visibility
    words = [{"t": t} for t in text.split()]
    junk = ocr._junk_ratio(words)

    f = scrape("", text)
    got = {"total": f.get("total"), "invoice_no": f.get("invoice_no"),
           "invoice_date": f.get("invoice_date")}
    sup = SUPPLIER.lower() in text.lower()
    wrong = [k for k in TRUTH if got[k] != TRUTH[k]]
    silent = [k for k in wrong if got[k] is not None]     # WRONG, not merely missing

    verdict = "clean"
    if silent:
        verdict = "*** SILENT WRONG ANSWER: %s ***" % ",".join(silent)
    elif wrong:
        verdict = "missing %s (parks, honest)" % ",".join(wrong)
    if not sup:
        verdict += " +supplier lost"

    print("%-15s %6d %5.2f %5.2f %6.2f   %-9s %-13s %-11s %-4s  %s"
          % (name, meta["words"], junk, meta["confidence"], dt,
             got["total"] or "-", got["invoice_no"] or "-", got["invoice_date"] or "-",
             "yes" if sup else "NO", verdict))
