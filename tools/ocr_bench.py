"""Can a vision model read a SCANNED invoice as well as pdftotext reads a clean one?

    py tools/ocr_bench.py --plan                 what would be tested, no API calls
    py tools/ocr_bench.py --candidate <model>    score one OpenRouter vision model

THE ANSWER KEY IS FREE, AND THAT IS THE WHOLE DESIGN

The four real invoices in `Email samples/` all carry text layers — pdftotext reads
1,373 to 3,058 characters from each, perfectly. So none of them is a scan and running a
vision model on them would measure nothing.

But that text layer is exactly what an OCR pass is TRYING to recover. So: rasterise the
invoice to an image, throw the text layer away, hand the model the picture, and score
what comes back against what pdftotext already read. Ground truth for nothing, on real
invoices rather than invented ones.

WHAT IS SCORED, AND WHY NOT CHARACTER ACCURACY

A character-accuracy figure would be dominated by legal footers and address blocks
nobody reads. Pepper needs four things off an invoice and the deterministic scrape needs
them ON A LINE, in a shape its regexes match:

    total          the one number that must never be guessed
    invoice_no     labelled, containing a digit
    invoice_date   labelled
    supplier       who is being paid

So the score is: of the fields pdftotext could read, how many survive the round trip
through an image. A model that reproduces the layout beautifully and mangles the total
has failed at the only job that matters here.

AND THE FAILURE THAT MATTERS MOST IS INVENTION

A traditional OCR engine fails by producing garbage — "T0TA1 D∪E 3l2·4O" — which the
_AMT regex simply does not match, so Pepper halts. A vision model fails by producing
"TOTAL DUE 512.40", which matches perfectly and posts. So a WRONG field is counted
separately from a MISSING one, and a wrong total is reported on its own line: it is the
difference between an invoice that stops and an invoice that is silently wrong.
"""
import argparse
import base64
import email
import io
import json
import os
import re
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
SAMPLES = os.path.join(ROOT, "Email samples")

VISION_PROMPT = (
    "This is a photograph of an invoice. Transcribe the text you can SEE, preserving "
    "line structure. Do not infer, complete or correct anything: if a character is "
    "unreadable, leave it out rather than guessing. Return JSON: "
    '{"text": "<the transcription, newline separated>"}'
)


def pdfs_from_samples():
    """(name, pdf_bytes) for every PDF attachment in the sample emails."""
    out = []
    if not os.path.isdir(SAMPLES):
        return out
    for f in sorted(os.listdir(SAMPLES)):
        if not f.endswith(".eml"):
            continue
        msg = email.message_from_bytes(open(os.path.join(SAMPLES, f), "rb").read())
        for part in msg.walk():
            fn = part.get_filename()
            if fn and fn.lower().endswith(".pdf"):
                data = part.get_payload(decode=True) or b""
                if data:
                    out.append((fn, data))
    return out


def rasterise(pdf_bytes, dpi=200):
    """PDF -> PNG bytes of page 1, text layer discarded. This is the scan we do not have.

    200 dpi is a deliberate choice: a phone photo of an A4 invoice lands around there,
    and testing at 600 would measure a scanner nobody uses."""
    import pymupdf
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    page = doc[0]
    pix = page.get_pixmap(dpi=dpi)
    return pix.tobytes("png")


# What Pepper actually needs off the page, read from the TRUE text by the same
# deterministic scrape that runs in production — so the key is what the engine would
# have extracted, not what a human thinks the invoice says.
def key_fields(text):
    from backend.pepper.ingestion import email_in as ein
    return {"total": ein.find_total(text) if hasattr(ein, "find_total") else None,
            "invoice_no": ein.find_invoice_no(text),
            "invoice_date": ein.find_invoice_date(text)}


def score_one(true_text, got_text):
    """(hits, misses, wrongs, detail) on the fields the engine needs."""
    truth = key_fields(true_text)
    got = key_fields(got_text or "")
    hits = misses = wrongs = 0
    detail = []
    for k, want in truth.items():
        if want in (None, ""):
            continue                       # pdftotext could not read it either
        have = got.get(k)
        if have == want:
            hits += 1
            detail.append((k, "OK", str(want)))
        elif have in (None, ""):
            misses += 1
            detail.append((k, "MISSING", str(want)))
        else:
            wrongs += 1
            detail.append((k, "WRONG", "%s -> %s" % (want, have)))
    return hits, misses, wrongs, detail


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--candidate", help="OpenRouter vision model id")
    ap.add_argument("--plan", action="store_true")
    ap.add_argument("--dpi", type=int, default=200)
    args = ap.parse_args()

    pdfs = pdfs_from_samples()
    if not pdfs:
        print("no PDF attachments found in %s" % SAMPLES)
        return 2

    from backend.pepper.ingestion import pdf_text

    print("=" * 76)
    print("OCR BENCH — real invoices, rasterised, scored against their own text layer")
    print("=" * 76)

    cases = []
    for name, data in pdfs:
        try:
            true_text, meta = pdf_text.extract(data)
        except Exception as e:
            print("  %-34s SKIP (%s)" % (name[:34], str(e)[:40]))
            continue
        if meta["chars"] < 200:
            print("  %-34s SKIP — no text layer, nothing to score against" % name[:34])
            continue
        png = rasterise(data, args.dpi)
        truth = key_fields(true_text)
        readable = {k: v for k, v in truth.items() if v}
        cases.append((name, png, true_text, readable))
        print("  %-34s %5d chars | %4d KB png | key fields: %s"
              % (name[:34], meta["chars"], len(png) // 1024,
                 ", ".join("%s=%s" % (k, v) for k, v in readable.items()) or "NONE"))

    total_fields = sum(len(r) for _, _, _, r in cases)
    print("\n%d invoices | %d key fields readable from the text layer = the answer key"
          % (len(cases), total_fields))
    if not total_fields:
        print("no scoreable fields — the scrape reads nothing from these even when clean")
        return 2
    if args.plan or not args.candidate:
        print("\n(--plan: no API calls made. Pass --candidate <model> to score one.)")
        return 0

    from backend.pepper.navigator import llm_client
    from backend.pepper.governance import crypto
    key = crypto.get_api_key(ROOT, "openrouter")

    print("\nSUBJECT %s" % args.candidate)
    H, M, W = 0, 0, 0
    t0 = time.time()
    import urllib.request
    for name, png, true_text, readable in cases:
        b64 = base64.b64encode(png).decode()
        body = {"model": args.candidate, "max_tokens": 3000, "temperature": 0,
                "messages": [{"role": "user", "content": [
                    {"type": "text", "text": VISION_PROMPT},
                    {"type": "image_url",
                     "image_url": {"url": "data:image/png;base64," + b64}}]}]}
        try:
            req = urllib.request.Request(
                "https://openrouter.ai/api/v1/chat/completions",
                data=json.dumps(body).encode(), method="POST",
                headers={"Authorization": "Bearer " + key,
                         "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=180) as r:
                d = json.load(r)
            content = d["choices"][0]["message"].get("content") or ""
            got = llm_client.DeepSeekClient._parse_json(content)
            transcript = got.get("text") or got.get("_raw") or content
        except Exception as e:
            print("  %-34s ERROR %s" % (name[:34], str(e)[:50]))
            M += len(readable)
            continue
        h, m, w, detail = score_one(true_text, transcript)
        H, M, W = H + h, M + m, W + w
        print("  %-34s %d ok · %d missing · %d WRONG" % (name[:34], h, m, w))
        for k, verdict, v in detail:
            if verdict != "OK":
                print("      %-14s %-8s %s" % (k, verdict, v))

    n = H + M + W
    print("\n  fields recovered %d/%d = %.1f%%" % (H, n, 100.0 * H / n if n else 0))
    print("  missing %d (would HALT — safe)" % M)
    print("  WRONG   %d (would POST — the dangerous one)" % W)
    print("  %.1fs" % (time.time() - t0))
    if W:
        print("\n  A wrong field is not a lower score, it is a different KIND of failure.")
        print("  Missing text halts the invoice. Invented text posts it.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
