"""OCR rung for the PDF ladder: a scanned invoice -> column-preserving text, or a loud refusal.

Proposed for `backend/pepper/ingestion/ocr.py`. Imported lazily by pdf_text.extract() so
that a machine with no OCR engine behaves exactly as it does today.

SHAPE OF THE PROBLEM
A scanned invoice has no text layer. pdftotext -layout returns "\\x0c" (one form feed,
0 characters) and pdf_text reports note="no_text_layer". Safe, but unread.

Three things have to be true before OCR is allowed anywhere near the ledger:

  1. COLUMNS, NOT WORDS. Pepper's scrape is line-oriented -- _AMT wants "total" and the
     figure within 12 characters ON ONE LINE, _BILLTO forbids newlines. An OCR engine
     returns reading order, which puts "Total Due" and "GBP 1,284.60" eight lines apart.
     Measured: reading order scores 2/4 on the facts; the same words re-laid into columns
     score 4/4. The engine was never the problem -- it read every digit correctly. The
     LAYOUT was. That is what ocr_layout.to_layout_text does, and it is the portable,
     engine-independent half of this work.

  2. FAIL LOUD. Pepper has been bitten twice by silent-empty (1,144 fossilised ASKs, 429
     fossilised unknowns). Every path here either returns text that cleared a floor, or
     raises. An empty string never leaves this module.

  3. NEVER TRUSTED. OCR text is DEGRADED by construction and carries note="ocr", which
     keeps the item on the park path. OCR does not remove the human from a scanned
     invoice; it stops the human having to retype it.

ENGINES -- a PORT, not a dependency
    windows   Windows.Media.Ocr, via a PowerShell shim. Ships with Windows 10/11.
              No install, no pip, fully offline. Gives word bounding boxes but NO
              confidence score -- see _confidence().
    tesseract `tesseract --psm 6 tsv`, one system package on Linux. Gives boxes AND a
              real per-word confidence. UNVERIFIED HERE: not installed on the dev box.

Both engines return the same {t,x,y,w,h} word list, so ocr_layout -- the part that
actually earns the accuracy -- is shared. Swapping engines does not re-open the layout
question.

SAFETY. Attacker-controlled bytes throughout. Fixed argv (never shell=True), hard
timeouts, bounded page count, and the resulting text goes through guard.screen_text()
on exactly the same path as pdftotext output -- a supplier controls every character of
their own invoice, including the description column.

stdlib only.
"""
import json
import os
import subprocess
import sys
import tempfile

MAX_PAGES = 4                   # OCR is seconds per page; an "invoice" is not a book
TIMEOUT_S = 120
MIN_WORDS = 12                  # fewer than this on a page is not a read invoice
MIN_CHARS = 80
MAX_JUNK_RATIO = 0.25           # share of tokens that are unreadable debris
MIN_TESS_CONF = 60.0            # mean word confidence, when the engine reports one

_HERE = os.path.dirname(os.path.abspath(__file__))
_SHIM = os.path.join(_HERE, "winocr.ps1")


class OcrError(RuntimeError):
    """OCR could not read the page. Deliberately loud: the caller parks the item."""


# ---------- engines ----------

def _run(argv, timeout, stdin_bytes=None):
    try:
        p = subprocess.run(argv, capture_output=True, timeout=timeout, shell=False,
                           input=stdin_bytes)
    except FileNotFoundError:
        raise OcrError("engine not installed: %s" % argv[0])
    except subprocess.TimeoutExpired:
        raise OcrError("%s timed out after %ds" % (os.path.basename(argv[0]), timeout))
    return p


def _engine_windows(image_path):
    """Windows.Media.Ocr. Returns (words, width, height, angle, conf|None)."""
    if not os.path.exists(_SHIM):
        raise OcrError("winocr shim missing at %s" % _SHIM)
    p = _run(["powershell.exe", "-NoProfile", "-NonInteractive",
              "-ExecutionPolicy", "Bypass", "-File", _SHIM,
              "-ImagePath", image_path], TIMEOUT_S)
    out = p.stdout.decode("utf-8", "replace").strip()
    if not out:
        raise OcrError("winocr produced no output (exit %d): %s"
                       % (p.returncode, p.stderr.decode("utf-8", "replace")[:160]))
    try:
        data = json.loads(out)
    except ValueError:
        raise OcrError("winocr returned non-JSON: %s" % out[:160])
    if not data.get("ok"):
        raise OcrError("winocr: %s" % str(data.get("error"))[:160])
    words = [{"t": w["t"], "x": w["x"], "y": w["y"], "w": w["w"], "h": w["h"]}
             for ln in data.get("lines", []) for w in ln.get("words", [])]
    # Windows.Media.Ocr's OcrWord carries Text and BoundingRect and NOTHING ELSE. There
    # is no confidence to report, so None is returned and _confidence() falls back to
    # structural evidence. Saying None is the honest answer; inventing a 0.99 is not.
    return words, data["width"], data["height"], data.get("angle") or 0.0, None


def _engine_tesseract(image_path):
    """tesseract TSV. UNVERIFIED: tesseract is not installed on the dev machine, so this
    path has never been executed. It is written from the documented TSV column order
    (level page block par line word left top width height conf text) and must be run
    against a real binary before it is trusted."""
    p = _run(["tesseract", image_path, "stdout", "--psm", "6", "-c",
              "tessedit_create_tsv=1"], TIMEOUT_S)
    if p.returncode != 0:
        raise OcrError("tesseract exit %d: %s"
                       % (p.returncode, p.stderr.decode("utf-8", "replace")[:160]))
    words, confs, maxx, maxy = [], [], 0, 0
    for line in p.stdout.decode("utf-8", "replace").splitlines()[1:]:
        f = line.split("\t")
        if len(f) < 12 or f[0] != "5":
            continue
        text = f[11].strip()
        if not text:
            continue
        try:
            x, y, w, h, c = int(f[6]), int(f[7]), int(f[8]), int(f[9]), float(f[10])
        except ValueError:
            continue
        if c < 0:
            continue
        words.append({"t": text, "x": x, "y": y, "w": w, "h": h})
        confs.append(c)
        maxx, maxy = max(maxx, x + w), max(maxy, y + h)
    mean = (sum(confs) / len(confs)) if confs else None
    return words, maxx or 1, maxy or 1, 0.0, mean


ENGINES = [("windows", _engine_windows), ("tesseract", _engine_tesseract)]


def available():
    """Engine names usable on THIS machine, best first."""
    found = []
    if sys.platform.startswith("win") and os.path.exists(_SHIM):
        found.append("windows")
    try:
        p = subprocess.run(["tesseract", "--version"], capture_output=True, timeout=10,
                           shell=False)
        if p.returncode == 0:
            found.append("tesseract")
    except Exception:
        pass
    return found


# ---------- confidence ----------

def _junk_ratio(words):
    """Share of tokens that are unreadable debris. A page of speckle OCRs as a scatter of
    one-character tokens ('.', '~', 'i'), so this separates a bad scan from a good one
    WITHOUT needing an engine confidence score."""
    if not words:
        return 1.0
    junk = 0
    for w in words:
        t = (w.get("t") or "").strip()
        if not t:
            junk += 1
        elif len(t) == 1 and not t.isalnum():
            junk += 1
        elif not any(ch.isalnum() for ch in t):
            junk += 1
    return junk / float(len(words))


def _confidence(words, text, engine_conf):
    """(ok, score, reasons). NEVER an opinion dressed as a number: when the engine
    reports a real confidence it is used, and when it does not (Windows) the score is
    built from structural evidence that is stated in `reasons`."""
    reasons = []
    n, chars = len(words), len((text or "").strip())
    junk = _junk_ratio(words)
    if n < MIN_WORDS:
        reasons.append("only %d words recognised (floor %d)" % (n, MIN_WORDS))
    if chars < MIN_CHARS:
        reasons.append("only %d characters recognised (floor %d)" % (chars, MIN_CHARS))
    if junk > MAX_JUNK_RATIO:
        reasons.append("%.0f%% of tokens unreadable (cap %.0f%%)"
                       % (junk * 100, MAX_JUNK_RATIO * 100))
    if engine_conf is not None and engine_conf < MIN_TESS_CONF:
        reasons.append("engine confidence %.1f below %.1f" % (engine_conf, MIN_TESS_CONF))
    score = round(engine_conf / 100.0 if engine_conf is not None else 1.0 - junk, 3)
    return (not reasons), score, reasons


# ---------- the rung ----------

def page_text(pdf_bytes, engine=None):
    """Scanned PDF bytes -> (text, meta). Raises OcrError -- never returns "".

    meta = {engine, pages, words, confidence, engine_confidence, low_confidence, reasons,
            skew_applied}
    """
    import pdf_images
    import ocr_layout

    names = available()
    if engine:
        if engine not in dict(ENGINES):
            raise OcrError("unknown OCR engine %r" % engine)
        names = [engine]
    if not names:
        raise OcrError("no OCR engine available on this host")
    fn = dict(ENGINES)[names[0]]

    images, refused = pdf_images.page_images(pdf_bytes)     # raises if it cannot lift one
    images = images[:MAX_PAGES]

    tmpdir = tempfile.mkdtemp(prefix="pepper_ocr_")
    texts, total_words, confs, skews = [], 0, [], []
    try:
        for i, img in enumerate(images):
            path = os.path.join(tmpdir, "p%d.%s" % (i, img["ext"]))
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
            fd = os.open(path, flags, 0o600)
            try:
                written = 0
                while written < len(img["bytes"]):
                    written += os.write(fd, img["bytes"][written:])
            finally:
                os.close(fd)
            words, w, h, angle, econf = fn(path)
            try:
                text, lmeta = ocr_layout.to_layout_text(words, w, h, angle)
            except ocr_layout.OcrLayoutError as e:
                raise OcrError("page %d: %s" % (i + 1, e))
            texts.append(text)
            total_words += len(words)
            skews.append(lmeta["skew_applied"])
            if econf is not None:
                confs.append(econf)
    finally:
        for fn_ in os.listdir(tmpdir) if os.path.isdir(tmpdir) else []:
            try:
                os.remove(os.path.join(tmpdir, fn_))
            except OSError:
                pass
        try:
            os.rmdir(tmpdir)
        except OSError:
            pass

    text = "\n".join(texts)
    econf = (sum(confs) / len(confs)) if confs else None
    all_words = [{"t": t} for t in text.split()]
    ok, score, reasons = _confidence(all_words, text, econf)
    if not ok:
        raise OcrError("OCR confidence too low: " + "; ".join(reasons))
    return text, {"engine": names[0], "pages": len(images), "words": total_words,
                  "confidence": score, "engine_confidence": econf,
                  "low_confidence": False, "reasons": [], "skew_applied": skews,
                  "refused": refused}
