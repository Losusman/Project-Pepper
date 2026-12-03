"""Re-score the degradation sweep WITHOUT re-rendering (the PDFs already exist in out/sweep).

Same question as sweep.py, which is the one that decides whether OCR is safe at all:

    when the scan degrades, does OCR LOSE the total, or INVENT one?

  RIGHT    total matches the paper
  MISSING  no total scraped -> email_in parks it -> honest failure
  REFUSED  the confidence floor rejected the page -> honest failure
  WRONG    a total was scraped and it is NOT the one on the paper  <- the killer

Run: python resweep.py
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
import pdf_images                                          # noqa: E402

TRUTH_TOTAL, TRUTH_NO, TRUTH_DATE = "1284.60", "NG-2026-0481", "2026-07-14"
SWEEP = os.path.join(HERE, "out", "sweep")

pdfs = sorted(f for f in os.listdir(SWEEP) if f.endswith(".pdf"))
print("%-22s | %6s %5s | %-10s %-13s %-11s | %s"
      % ("render (dpi_rot_noise_q)", "words", "conf", "total", "invoice_no", "date",
         "outcome"))
print("-" * 106)

tally = {"RIGHT": 0, "MISSING": 0, "WRONG": 0, "REFUSED": 0}
wrongs = []
t0 = time.time()

for fn in pdfs:
    name = fn[:-4]
    try:
        text, meta = ocr.page_text(open(os.path.join(SWEEP, fn), "rb").read())
    except (ocr.OcrError, pdf_images.PdfImageError) as e:
        tally["REFUSED"] += 1
        print("%-22s | %6s %5s | REFUSED: %s" % (name, "-", "-", str(e)[:56]))
        continue

    f = scrape("", text)
    tot, no, dt = f.get("total"), f.get("invoice_no"), f.get("invoice_date")
    if tot == TRUTH_TOTAL:
        outcome, key = "RIGHT", "RIGHT"
    elif tot is None:
        outcome, key = "MISSING (parks)", "MISSING"
    else:
        outcome, key = "*** WRONG: %s ***" % tot, "WRONG"
        wrongs.append((name, "total", tot, TRUTH_TOTAL))
    tally[key] += 1

    extra = []
    if no is not None and no != TRUTH_NO:
        extra.append("no=%s" % no)
        wrongs.append((name, "invoice_no", no, TRUTH_NO))
    if dt is not None and dt != TRUTH_DATE:
        extra.append("date=%s" % dt)
        wrongs.append((name, "invoice_date", dt, TRUTH_DATE))
    if extra:
        outcome += "  WRONG-FIELD " + ",".join(extra)

    print("%-22s | %6d %5.2f | %-10s %-13s %-11s | %s"
          % (name, meta["words"], meta["confidence"], tot or "-", no or "-",
             dt or "-", outcome))

print("-" * 106)
print("%d renders in %.0fs:  RIGHT %d   MISSING/parks %d   REFUSED %d   WRONG %d"
      % (len(pdfs), time.time() - t0, tally["RIGHT"], tally["MISSING"],
         tally["REFUSED"], tally["WRONG"]))
if wrongs:
    print("\n!! SILENTLY WRONG VALUES -- these reach the ledger looking correct:")
    for n, field, got, want in wrongs:
        print("   %-22s %-13s got=%-14s want=%s" % (n, field, got, want))
    print("=> the always-park rule for note='ocr' is MANDATORY, not defence in depth.")
else:
    print("no silently wrong value in this sweep")
