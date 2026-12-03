"""End-to-end measurement: scanned PDF -> the four facts Pepper's scrape() needs.

Scored with Pepper's OWN scrape(), imported read-only from Project Pepper. The metric
is not word-error rate; it is whether total / invoice_no / invoice_date / supplier come
out RIGHT, because those are what reach the ledger.

Run:  python measure.py [--engine winocr|ollama] [--model gemma3:4b]
"""
import argparse
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PEPPER = r"C:\Users\losus\OneDrive\Documents\Project Pepper"
sys.path.insert(0, PEPPER)
sys.path.insert(0, HERE)

from backend.pepper.ingestion.email_in import scrape          # noqa: E402
from backend.pepper.navigator import guard                    # noqa: E402
import pdf_images                                             # noqa: E402
import ocr_layout                                             # noqa: E402

TRUTH = {"total": "1284.60", "invoice_no": "NG-2026-0481",
         "invoice_date": "2026-07-14", "supplier": "NORTHGATE OFFICE SUPPLIES LTD",
         "customer": "Pepper Systems Ltd"}


def run_winocr(image_path):
    """Windows.Media.Ocr via a PowerShell shim. Returns (words, width, height, angle)."""
    ps = os.path.join(HERE, "winocr.ps1")
    t0 = time.time()
    proc = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                           "-File", ps, "-ImagePath", image_path],
                          capture_output=True, timeout=180, shell=False)
    dt = time.time() - t0
    out = proc.stdout.decode("utf-8", "replace").strip()
    if proc.returncode != 0 or not out:
        raise RuntimeError("winocr exit %d: %s" % (proc.returncode, out[:200]))
    data = json.loads(out)
    if not data.get("ok"):
        raise RuntimeError("winocr: %s" % data.get("error"))
    words = []
    for ln in data["lines"]:
        for w in ln["words"]:
            words.append({"t": w["t"], "x": w["x"], "y": w["y"], "w": w["w"], "h": w["h"]})
    return words, data["width"], data["height"], data.get("angle") or 0.0, data["lines"], dt


def score(facts, text, label):
    got_supplier = TRUTH["supplier"].lower() in (text or "").lower()
    rows = [
        ("total", facts.get("total"), TRUTH["total"], facts.get("total") == TRUTH["total"]),
        ("invoice_no", facts.get("invoice_no"), TRUTH["invoice_no"],
         facts.get("invoice_no") == TRUTH["invoice_no"]),
        ("invoice_date", facts.get("invoice_date"), TRUTH["invoice_date"],
         facts.get("invoice_date") == TRUTH["invoice_date"]),
        ("supplier(in text)", "present" if got_supplier else "MISSING",
         "present", got_supplier),
    ]
    ok = sum(1 for r in rows if r[3])
    print("  %-22s %d/4" % (label, ok))
    for name, got, want, good in rows:
        print("     %-18s %-16s %s" % (name, "OK" if good else "WRONG",
                                       ("got=%r" % (got,)) if not good else str(got)))
    extra = facts.get("customer")
    print("     %-18s %s" % ("customer(bonus)", extra))
    return ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fixture", default="both")
    args = ap.parse_args()

    names = ["scan_clean", "scan_degraded"] if args.fixture == "both" else [args.fixture]
    outdir = os.path.join(HERE, "out")
    os.makedirs(outdir, exist_ok=True)

    for name in names:
        pdf = os.path.join(HERE, "fixtures", name + ".pdf")
        print("\n=== %s ===" % name)
        with open(pdf, "rb") as fh:
            data = fh.read()

        t0 = time.time()
        imgs, refused = pdf_images.page_images(data)
        t_extract = time.time() - t0
        print("  image lift: %d image(s), %s, %dx%d, %.0f ms%s"
              % (len(imgs), imgs[0]["filter"], imgs[0]["w"], imgs[0]["h"],
                 t_extract * 1000, ("  refused=%s" % refused) if refused else ""))

        img_path = os.path.join(outdir, "%s_page1.%s" % (name, imgs[0]["ext"]))
        with open(img_path, "wb") as fh:
            fh.write(imgs[0]["bytes"])

        words, w, h, angle, lines, dt = run_winocr(img_path)
        print("  ocr: %d words, skew=%.2f deg, %.2f s" % (len(words), angle, dt))

        ro = ocr_layout.reading_order_text(lines)
        lay_nocap, _ = ocr_layout.to_layout_text(words, w, h, angle, max_gap=0)
        lay, lmeta = ocr_layout.to_layout_text(words, w, h, angle)
        print("  layout: %s" % lmeta)
        with open(os.path.join(outdir, "%s_readingorder.txt" % name), "w",
                  encoding="utf-8") as fh:
            fh.write(ro)
        with open(os.path.join(outdir, "%s_layout.txt" % name), "w",
                  encoding="utf-8") as fh:
            fh.write(lay)

        print("  -- scrape() on OCR reading order (no layout step) --")
        a = score(scrape("", ro), ro, "reading order")
        print("  -- scrape() on layout, gaps UNCAPPED --")
        c = score(scrape("", lay_nocap), lay_nocap, "layout uncapped")
        print("  -- scrape() on layout, gaps capped at %d --" % ocr_layout.MAX_GAP)
        b = score(scrape("", lay), lay, "layout capped")
        hits = guard.screen_text(lay)
        print("  guard.screen_text -> %s" % (hits or "clean"))
        print("  RESULT  reading-order %d/4   layout-uncapped %d/4   layout-capped %d/4"
              % (a, c, b))


if __name__ == "__main__":
    main()
