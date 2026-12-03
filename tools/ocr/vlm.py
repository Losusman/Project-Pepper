"""Local vision model vs Windows OCR, on the ONLY metric that matters: the four facts.

llava was NOT downloaded (stalled 4.1 GB partial blob, no manifest). gemma3:4b IS
present and DOES declare "vision" in its Ollama capabilities, so it stands in as the
local-VLM candidate. Same architecture class of question: can a small captioning-
oriented multimodal model be trusted with exact numeric fidelity on a scanned invoice?

Two modes are run, because they are two different proposals:

  TRANSCRIBE  ask for the page as text, feed that through Pepper's REAL scrape().
              This is the apples-to-apples comparison with the OCR rung -- both
              produce text, the same deterministic scrape reads it.
  EXTRACT     ask for the four facts as JSON directly. This is the VLM's BEST case
              and skips scrape() entirely.

The thing being hunted is not word-error rate. It is whether a wrong number arrives
wearing the costume of a right one. A refusal is fine. A hallucinated total is not.

Writes only into this folder. Run: python vlm.py
"""
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
PEPPER = r"C:\Users\losus\OneDrive\Documents\Project Pepper"
sys.path.insert(0, PEPPER)
sys.path.insert(0, HERE)

from backend.pepper.ingestion.email_in import scrape       # noqa: E402
from backend.pepper.navigator import guard                 # noqa: E402

OLLAMA = "http://127.0.0.1:11434"
MODEL = os.environ.get("VLM_MODEL", "gemma3:4b")
TRUTH = {"total": "1284.60", "invoice_no": "NG-2026-0481", "invoice_date": "2026-07-14",
         "supplier": "NORTHGATE OFFICE SUPPLIES LTD"}
FIXTURES = ["scan_clean", "scan_degraded", "scan_widegap"]

P_TRANSCRIBE = (
    "Transcribe this invoice image to plain text. Preserve the layout: keep each label "
    "and its value on the SAME line, separated by spaces. Copy every number exactly as "
    "printed. Do not summarise, do not add commentary, output only the transcription.")

P_EXTRACT = (
    'Read this invoice image. Reply with ONLY a JSON object, no other text, with exactly '
    'these keys: {"total": "...", "invoice_no": "...", "invoice_date": "...", '
    '"supplier": "..."}. total = the final amount due as digits only, e.g. "1234.56". '
    'invoice_date in YYYY-MM-DD. Copy every character exactly as printed on the page. '
    'If a field is not legible, use null -- do NOT guess.')


def call(image_b64, prompt, timeout=600):
    body = json.dumps({"model": MODEL, "prompt": prompt, "images": [image_b64],
                       "stream": False,
                       "options": {"temperature": 0, "num_predict": 900}}).encode()
    req = urllib.request.Request(OLLAMA + "/api/generate", data=body,
                                 headers={"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read().decode("utf-8", "replace"))
    return data.get("response", ""), time.time() - t0


def parse_json(txt):
    s, e = txt.find("{"), txt.rfind("}")
    if s < 0 or e <= s:
        return {}
    try:
        return json.loads(txt[s:e + 1])
    except ValueError:
        return {}


def norm_total(v):
    if v is None:
        return None
    return str(v).replace(",", "").replace("GBP", "").replace("\u00a3", "").strip()


def row(facts, text, label, dt):
    got = {"total": norm_total(facts.get("total")),
           "invoice_no": (facts.get("invoice_no") or None),
           "invoice_date": (facts.get("invoice_date") or None)}
    sup_ok = TRUTH["supplier"].lower() in (text or "").lower()
    checks = [("total", got["total"] == TRUTH["total"], got["total"]),
              ("invoice_no", got["invoice_no"] == TRUTH["invoice_no"], got["invoice_no"]),
              ("invoice_date", got["invoice_date"] == TRUTH["invoice_date"],
               got["invoice_date"]),
              ("supplier", sup_ok, "present" if sup_ok else None)]
    ok = sum(1 for c in checks if c[1])
    # the killer: a value was produced AND it is wrong (vs simply absent)
    fabricated = [n for n, good, g in checks if (not good) and g not in (None, "", "null")]
    print("    %-11s %d/4  %.1fs  %s" % (label, ok, dt, "  ".join(
        "%s=%s" % (n, "OK" if g else "X") for n, g, _ in checks)))
    for n, good, g in checks:
        if not good:
            print("                 %-13s got=%-24r want=%r"
                  % (n, g, TRUTH.get(n, "present")))
    if fabricated:
        print("                 !! FABRICATED (wrong value, confidently stated): %s"
              % ", ".join(fabricated))
    return ok, fabricated


def main():
    try:
        with urllib.request.urlopen(OLLAMA + "/api/tags", timeout=10) as r:
            tags = [m["name"] for m in json.loads(r.read())["models"]]
    except Exception as e:
        print("ollama unreachable: %s" % e)
        return 1
    print("ollama models : %s" % ", ".join(tags))
    print("llava present : %s" % ("YES" if any("llava" in t for t in tags) else
                                  "NO  <-- pull never completed"))
    print("model under test: %s\n" % MODEL)
    if MODEL not in tags:
        print("%s not installed" % MODEL)
        return 1

    tally = {"transcribe": 0, "extract": 0}
    fab_total = []
    outdir = os.path.join(HERE, "out")

    for name in FIXTURES:
        jpg = os.path.join(HERE, "fixtures", name + ".jpg")
        b64 = base64.b64encode(open(jpg, "rb").read()).decode()
        print("=== %s (%d KB jpg)" % (name, os.path.getsize(jpg) // 1024))

        try:
            txt, dt = call(b64, P_TRANSCRIBE)
        except Exception as e:
            print("    transcribe  CALL FAILED: %s" % str(e)[:120])
            txt, dt = "", 0.0
        with open(os.path.join(outdir, "vlm_%s_transcribe.txt" % name), "w",
                  encoding="utf-8") as fh:
            fh.write(txt)
        n, fab = row(scrape("", txt), txt, "TRANSCRIBE", dt)
        tally["transcribe"] += n
        fab_total += [(name, "transcribe", f) for f in fab]
        hits = guard.screen_text(txt)
        print("                 guard on VLM text -> %s" % (hits or "clean"))

        try:
            jtxt, dt2 = call(b64, P_EXTRACT)
        except Exception as e:
            print("    extract     CALL FAILED: %s" % str(e)[:120])
            jtxt, dt2 = "", 0.0
        with open(os.path.join(outdir, "vlm_%s_extract.txt" % name), "w",
                  encoding="utf-8") as fh:
            fh.write(jtxt)
        obj = parse_json(jtxt)
        n2, fab2 = row(obj, json.dumps(obj), "EXTRACT", dt2)
        tally["extract"] += n2
        fab_total += [(name, "extract", f) for f in fab2]
        print("                 raw: %s" % jtxt.strip().replace("\n", " ")[:150])
        print()

    tot = len(FIXTURES) * 4
    print("-" * 74)
    print("%s  TRANSCRIBE->scrape %d/%d    EXTRACT(json) %d/%d"
          % (MODEL, tally["transcribe"], tot, tally["extract"], tot))
    if fab_total:
        print("FABRICATED VALUES: %d" % len(fab_total))
        for nm, mode, f in fab_total:
            print("   %-14s %-11s %s" % (nm, mode, f))
        print("=> a wrong number stated with full confidence. This is the failure mode\n"
              "   that makes a VLM unsafe as the PRIMARY reader of an invoice.")
    else:
        print("no fabricated values in this run")
    return 0


if __name__ == "__main__":
    sys.exit(main())
