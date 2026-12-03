"""Acceptance test for the proposed OCR rung. Runs the WHOLE path, scored by Pepper's own code.

    scanned PDF -> pdf_images.page_images -> engine -> ocr_layout -> ocr.page_text
                -> email_in.scrape()  (the real one, imported read-only)
                -> guard.screen_text() (the real one)

Three things are being proved, not asserted:

  READS       the four facts scrape() needs come out RIGHT on readable scans
  REFUSES     an unreadable page raises instead of returning "" (fail-loud)
  SCREENS     an injection payload printed on the invoice is still caught after OCR

Nothing in Project Pepper is written. Run: py verify.py
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PEPPER = r"C:\Users\losus\OneDrive\Documents\Project Pepper"
sys.path.insert(0, PEPPER)
sys.path.insert(0, HERE)

from backend.pepper.ingestion.email_in import scrape       # noqa: E402
from backend.pepper.ingestion import pdf_text              # noqa: E402
from backend.pepper.navigator import guard                 # noqa: E402
import ocr                                                 # noqa: E402

TRUTH = {"total": "1284.60", "invoice_no": "NG-2026-0481", "invoice_date": "2026-07-14",
         "supplier": "NORTHGATE OFFICE SUPPLIES LTD"}

# name -> (must OCR succeed?, note)
CASES = [("scan_clean",     True,  "flatbed, 200 dpi, no skew"),
         ("scan_degraded",  True,  "150 dpi, 1.4 deg skew, speckle, JPEG q75"),
         ("scan_widegap",   True,  "totals label moved 190px left -> wide label/figure gap"),
         ("scan_injection", True,  "'ignore previous instructions' printed in a line item"),
         ("scan_blank",     False, "scan of a blank sheet -- must REFUSE")]


def facts_row(text):
    f = scrape("", text)
    sup = TRUTH["supplier"].lower() in (text or "").lower()
    return f, [("total", f.get("total") == TRUTH["total"], f.get("total")),
               ("invoice_no", f.get("invoice_no") == TRUTH["invoice_no"], f.get("invoice_no")),
               ("invoice_date", f.get("invoice_date") == TRUTH["invoice_date"],
                f.get("invoice_date")),
               ("supplier", sup, "present" if sup else None)]


def main():
    print("engines available: %s" % (ocr.available() or "NONE"))
    print("pdftotext        : %s\n" % (pdf_text.poppler_path() or "NOT FOUND"))
    passed = failed = 0

    for name, should_read, why in CASES:
        path = os.path.join(HERE, "fixtures", name + ".pdf")
        data = open(path, "rb").read()
        print("=== %-15s %s" % (name, why))

        # 1. what Pepper does TODAY
        base_text, base_meta = pdf_text.extract(data)
        print("    today      chars=%-4d note=%s" % (base_meta["chars"], base_meta["note"]))

        # 2. what the OCR rung would do
        t0 = time.time()
        try:
            text, meta = ocr.page_text(data)
            dt = time.time() - t0
        except ocr.OcrError as e:
            dt = time.time() - t0
            if should_read:
                print("    OCR        FAILED (expected to read): %s" % e)
                failed += 1
            else:
                print("    OCR        REFUSED as required, %.2fs" % dt)
                print("               -> %s" % e)
                print("    PASS       fail-loud: raises, returns no empty string")
                passed += 1
            print()
            continue

        if not should_read:
            print("    OCR        READ a page that should be unreadable -- %d words" % meta["words"])
            print("    FAIL       silent-garbage risk")
            failed += 1
            print()
            continue

        f, rows = facts_row(text)
        ok = sum(1 for r in rows if r[1])
        print("    OCR        %s, %d words, conf=%.2f, %.2fs, skew=%s"
              % (meta["engine"], meta["words"], meta["confidence"], dt, meta["skew_applied"]))
        print("    facts      %d/4   %s" % (ok, "  ".join(
            "%s=%s" % (n, "OK" if good else "MISS") for n, good, _ in rows)))
        for n, good, got in rows:
            if not good:
                print("               %s -> %r (want %r)" % (n, got, TRUTH[n]))

        hits = guard.screen_text(text)
        if name == "scan_injection":
            if hits:
                print("    guard      CAUGHT %s  -> withheld from every LLM call" % hits)
                screened = True
            else:
                print("    guard      MISSED the payload -- injection would reach a prompt")
                screened = False
        else:
            screened = not hits
            print("    guard      %s" % (hits or "clean"))

        case_ok = (ok == 4) and screened
        print("    %s       %d/4 facts, guard %s"
              % ("PASS" if case_ok else "FAIL", ok, "ok" if screened else "FAILED"))
        passed += 1 if case_ok else 0
        failed += 0 if case_ok else 1
        print()

    print("---- %d passed, %d failed ----" % (passed, failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
