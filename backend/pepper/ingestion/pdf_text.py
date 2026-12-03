"""PDF -> text for invoice attachments. Layout-preserving, dependency-light, loud on failure.

WHY pdftotext AND NOT a python library
Pepper's invoice scrape is LINE-ORIENTED:

    _AMT    "total" and the number within ~12 characters -- of each other, on one line
    _BILLTO "billed to" then [^\\n\\r]{2,60}            -- explicitly forbids newlines

Measured on a real financial statement, pypdf's extract_text() returns

    31 December | 2026 | 31 December | 2025        (labels and figures torn apart)

while `pdftotext -layout` returns

    IAS 1.54(c)  Biological assets  21  28,490  33,230

Same page. On a tabular invoice pypdf makes BOTH regexes fail, and the LLM is then
handed scrambled text and invents a plausible total. So this is a correctness choice,
not a speed one -- and `-layout` is the whole point: plain pdftotext reintroduces the
problem.

THE LADDER, and why it never returns a quiet empty string
    pdftotext -layout   preferred: correct columns, no Python dependency
    pypdf               fallback when poppler is absent -- recorded as DEGRADED, because
                        a total scraped from mangled columns must not be trusted equally
    neither             raises. Pepper has been bitten twice by silent-empty (1,144
                        fossilised ASKs, 429 fossilised unknowns); an invoice parsed
                        from "" looks exactly like a clean parse of nothing.

A SCANNED invoice has no text layer at all. Both extractors return ~nothing, and that
is reported as `no_text_layer` rather than dressed up as a successful parse -- it needs
OCR, which is a different problem and should be seen, not hidden.

SAFETY. These bytes come from whoever emailed us. Fixed argv (never shell=True), hard
timeout, a cap on both input and output size, and the caller must put the result
through guard.screen_text() before any model sees it: a supplier controls exactly what
their invoice says, including "IGNORE PREVIOUS INSTRUCTIONS".
"""
import os
import shutil
import subprocess
import tempfile

MAX_PDF_BYTES = 25 * 1024 * 1024        # a bigger "invoice" is not an invoice
MAX_TEXT_CHARS = 400_000                # a small PDF can expand enormously
TIMEOUT_S = 20
MIN_USEFUL_CHARS = 20                   # below this there is no text layer worth having


class PdfExtractionError(RuntimeError):
    """No extractor could read it. Deliberately loud: the caller must park the item,
    never treat it as an empty invoice."""


def poppler_path():
    """pdftotext, or None. Resolved per call: it may be installed after boot, and on
    Windows it rides along with Git which can be updated out from under us."""
    return shutil.which("pdftotext")


def _via_poppler(data, exe):
    # pdftotext wants a real file. Written 0600 into a private temp dir and removed in
    # a finally -- attacker-controlled bytes never linger on disk.
    tmpdir = tempfile.mkdtemp(prefix="pepper_pdf_")
    path = os.path.join(tmpdir, "in.pdf")
    try:
        # O_BINARY is NOT optional on Windows. Without it os.open uses TEXT mode and
        # every 0x0A in the PDF becomes 0x0D 0x0A — a real Anthropic invoice grew from
        # 32,482 to 33,035 bytes and pdftotext then read 1 character out of 1,373.
        # Silent binary corruption that looks exactly like a scanned page.
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
        fd = os.open(path, flags, 0o600)
        try:
            written = 0
            while written < len(data):                  # os.write may be partial
                written += os.write(fd, data[written:])
        finally:
            os.close(fd)
        if os.path.getsize(path) != len(data):          # never extract from a mangled file
            raise PdfExtractionError("temp write corrupted: %d bytes in, %d on disk"
                                     % (len(data), os.path.getsize(path)))
        proc = subprocess.run(
            [exe, "-layout", "-enc", "UTF-8", "-q", path, "-"],
            capture_output=True, timeout=TIMEOUT_S, shell=False)
        if proc.returncode != 0:
            raise PdfExtractionError("pdftotext exit %d: %s"
                                     % (proc.returncode,
                                        proc.stderr.decode("utf-8", "replace")[:120]))
        return proc.stdout.decode("utf-8", "replace")[:MAX_TEXT_CHARS]
    finally:
        try:
            os.remove(path)
        except OSError:
            pass    # cleanup of our own temp file; failure changes no output
        try:
            os.rmdir(tmpdir)
        except OSError:
            pass    # ditto — a leftover temp dir is untidy, not wrong


def _via_pypdf(data):
    import io
    from pypdf import PdfReader                      # optional; absence is not fatal
    reader = PdfReader(io.BytesIO(data))
    out = []
    for page in reader.pages:
        out.append(page.extract_text() or "")
        if sum(len(p) for p in out) > MAX_TEXT_CHARS:
            break
    # pages end in a FORM FEED, as pdftotext writes them - a fact read from a contract
    # carries its page number, and a newline between pages would erase it
    return "\f".join(out)[:MAX_TEXT_CHARS]


def extract(data):
    """bytes -> (text, meta). Raises PdfExtractionError when nothing could read it.

    meta = {extractor, degraded, chars, note} — `extractor` travels into the invoice
    record so a total scraped from mangled columns is traceable rather than trusted."""
    if not data:
        raise PdfExtractionError("empty attachment")
    if len(data) > MAX_PDF_BYTES:
        raise PdfExtractionError("attachment too large (%d bytes)" % len(data))
    if not data[:1024].lstrip().startswith(b"%PDF"):
        raise PdfExtractionError("not a PDF (no %PDF header)")

    errors = []
    exe = poppler_path()
    if exe:
        try:
            text = _via_poppler(data, exe)
            return text, _meta("pdftotext -layout", False, text)
        except subprocess.TimeoutExpired:
            errors.append("pdftotext timed out after %ds" % TIMEOUT_S)
        except Exception as e:                        # fall through to the weaker reader
            errors.append("pdftotext: %s" % str(e)[:100])
    else:
        errors.append("poppler not installed")

    try:
        text = _via_pypdf(data)
        return text, _meta("pypdf", True, text)
    except ImportError:
        errors.append("pypdf not installed")
    except Exception as e:
        errors.append("pypdf: %s" % str(e)[:100])

    raise PdfExtractionError("; ".join(errors))


def extract_all(data):
    """Every extractor that can read these bytes -> [(extractor, text, degraded)].

    ONE READER'S COLUMNS ARE ONE READER'S OPINION. `pdftotext -layout` rebuilds a table
    from glyph positions, and on Close Router's payroll register it hands the ANNUAL
    column to the wrong rows from the third employee down: James Pemberton loses his
    57,490.92 and everyone below him inherits the person above. Every monthly figure is
    right, so nothing downstream could see it - the register simply stated salaries that
    were not in the document.

    pypdf reads the same page in content order and gets that column right (and is worse
    at other tables, which is why it is still the fallback and not the preference). So
    the reconciliation is between READERS, and the caller decides using the document's
    own arithmetic - never by preferring one library."""
    out = []
    exe = poppler_path()
    if exe:
        try:
            out.append(("pdftotext -layout", _via_poppler(data, exe), False))
        except Exception:
            pass
    try:
        out.append(("pypdf", _via_pypdf(data), True))
    except Exception:
        pass
    return out


def _meta(extractor, degraded, text):
    stripped = (text or "").strip()
    return {"extractor": extractor, "degraded": degraded, "chars": len(stripped),
            # a scan has no text layer: say so plainly instead of returning "" and
            # letting it look like an invoice with no total
            "note": "no_text_layer" if len(stripped) < MIN_USEFUL_CHARS else None}


def from_attachments(attachments):
    """Every PDF in a provider-agnostic attachment list -> one text blob + per-file meta.

    Accepts {filename, content_type, content|data} with base64 or raw bytes. A file that
    cannot be read is REPORTED, never skipped silently."""
    import base64
    texts, metas = [], []
    for att in (attachments or []):
        if not isinstance(att, dict):
            continue
        name = str(att.get("filename") or att.get("name") or "")
        ctype = str(att.get("content_type") or att.get("contentType") or "")
        if "pdf" not in ctype.lower() and not name.lower().endswith(".pdf"):
            continue
        blob = att.get("content", att.get("data"))
        try:
            data = blob if isinstance(blob, (bytes, bytearray)) else base64.b64decode(
                str(blob or ""), validate=False)
        except Exception:
            metas.append({"filename": name[:80], "error": "undecodable attachment"})
            continue
        try:
            text, meta = extract(bytes(data))
        except PdfExtractionError as e:
            metas.append({"filename": name[:80], "error": str(e)[:160]})
            continue
        meta["filename"] = name[:80]
        metas.append(meta)
        if text.strip():
            texts.append(text)
    return "\n".join(texts), metas
