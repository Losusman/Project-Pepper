"""Hunt for the failure that would sink this: a SILENTLY WRONG total.

The whole safety argument rests on a claim that has to be tested, not assumed:

    when OCR degrades, does it LOSE facts, or does it INVENT them?

Losing is survivable -- scrape() returns no total, email_in parks the item, a human
looks. Inventing is not: "1,264.60" where the paper says "1,284.60" is a valid amount
next to a valid label, every floor passes, and a wrong figure reaches the ledger.

So: sweep the scanner across its whole quality range and count the three outcomes.
    RIGHT    total matches the paper
    MISSING  no total scraped -> parks -> honest
    WRONG    a total was scraped and it is not the one on the paper  <- the killer

Run: py sweep.py
"""
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PEPPER = r"C:\Users\losus\OneDrive\Documents\Project Pepper"
sys.path.insert(0, PEPPER)
sys.path.insert(0, HERE)

from backend.pepper.ingestion.email_in import scrape       # noqa: E402
import make_scan_pdf                                       # noqa: E402
import ocr                                                 # noqa: E402
import pdf_images                                          # noqa: E402

TRUTH_TOTAL, TRUTH_NO, TRUTH_DATE = "1284.60", "NG-2026-0481", "2026-07-14"
TMP = os.path.join(HERE, "out", "sweep")
os.makedirs(TMP, exist_ok=True)

# dpi, rotate, noise, quality -- from a good flatbed down to a bad fax
GRID = [(200, 0.0,  0,  92), (200, 0.8,  8,  85), (180, 1.4, 18,  80),
        (150, 0.0,  0,  85), (150, 1.4, 24,  75), (150, 2.6, 40,  60),
        (130, 0.6, 30,  55), (120, 1.8, 48,  45), (110, 1.1, 60,  30),
        (100, 3.0, 70,  25), (96,  2.4, 96,  18), (90,  0.4, 40,  35),
        (200, 4.5, 20,  70), (150, 0.0, 80,  90), (250, 1.0, 12,  88)]

print("%-4s %-5s %-5s %-4s | %6s %5s | %-9s %-13s %-11s | %s"
      % ("dpi", "rot", "noise", "q", "words", "conf", "total", "invoice_no", "date",
         "outcome"))
print("-" * 108)

tally = {"RIGHT": 0, "MISSING": 0, "WRONG": 0, "REFUSED": 0}
t_start = time.time()

for dpi, rot, noise, q in GRID:
    name = "sw_%d_%d_%d_%d" % (dpi, rot * 10, noise, q)
    subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                    "-File", os.path.join(HERE, "make_scan_image.ps1"),
                    "-OutDir", TMP, "-Name", name, "-Dpi", str(dpi),
                    "-Rotate", str(rot), "-Noise", str(noise), "-Quality", str(q)],
                   capture_output=True, shell=False, timeout=420)
    jpg = os.path.join(TMP, name + ".jpg")
    if not os.path.exists(jpg):
        print("%-4d %-5.1f %-5d %-4d | render failed" % (dpi, rot, noise, q))
        continue
    pdf = os.path.join(TMP, name + ".pdf")
    make_scan_pdf.build(open(jpg, "rb").read(), pdf)

    try:
        text, meta = ocr.page_text(open(pdf, "rb").read())
    except (ocr.OcrError, pdf_images.PdfImageError) as e:
        tally["REFUSED"] += 1
        print("%-4d %-5.1f %-5d %-4d | %6s %5s | REFUSED: %s"
              % (dpi, rot, noise, q, "-", "-", str(e)[:52]))
        continue

    f = scrape("", text)
    tot, no, dt = f.get("total"), f.get("invoice_no"), f.get("invoice_date")
    if tot == TRUTH_TOTAL:
        outcome = "RIGHT"
    elif tot is None:
        outcome = "MISSING (parks)"
    else:
        outcome = "*** WRONG: %s ***" % tot
    key = outcome.split()[0].strip("*")
    tally[key if key in tally else "WRONG"] += 1
    # a wrong invoice_no / date is just as bad; flag those too
    extra = []
    if no is not None and no != TRUTH_NO:
        extra.append("no=%s" % no)
    if dt is not None and dt != TRUTH_DATE:
        extra.append("date=%s" % dt)
    if extra:
        outcome += "  WRONG-FIELD " + ",".join(extra)

    print("%-4d %-5.1f %-5d %-4d | %6d %5.2f | %-9s %-13s %-11s | %s"
          % (dpi, rot, noise, q, meta["words"], meta["confidence"],
             tot or "-", no or "-", dt or "-", outcome))

print("-" * 108)
print("%d settings in %.0fs:  RIGHT %d   MISSING/parks %d   REFUSED %d   WRONG %d"
      % (len(GRID), time.time() - t_start, tally["RIGHT"], tally["MISSING"],
         tally["REFUSED"], tally["WRONG"]))
if tally["WRONG"]:
    print("!! a silently wrong total occurred -- the always-park rule is MANDATORY")
else:
    print("no silently wrong total in this sweep (see REPORT.md for what that does "
          "and does not prove)")
