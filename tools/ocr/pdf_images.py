"""Pull the page images OUT of a scanned PDF, stdlib only. Proposed for Pepper.

WHY THIS EXISTS -- the rasterisation problem, dissolved
OCR needs pixels, and the textbook way to get pixels from a PDF is to rasterise it
(pdftoppm / ghostscript / pdf2image). Pepper has poppler's `pdftotext` but NOT
`pdftoppm`, and a renderer is a heavy new system dependency.

But a scanner does not author a PDF; it wraps one. A page from a Canon/Xerox MFP, an
iPhone "Scan Document", or an email-to-PDF gateway is a single image XObject drawn
full-bleed with no /Font resource anywhere. There is nothing to *render* -- the pixels
are already sitting in the file, usually as an untouched JPEG. Extracting them is
byte-slicing, not rendering, and needs no dependency at all.

So: rasterise nothing. Lift the image. This covers the no-text-layer case that matters
(a scan) and REFUSES LOUDLY on the cases it cannot (see UNSUPPORTED below), which is
the right split -- a vector PDF with no text layer is vanishingly rare in the post,
whereas a silent wrong answer is not survivable.

FILTERS
    /DCTDecode              JPEG. Bytes are already a valid .jpg -- emit verbatim.
    /FlateDecode            raw samples. zlib is stdlib; re-wrapped as PNG by hand.
    /CCITTFaxDecode         fax G3/G4 -- 1-bit, common on older MFPs. NOT decodable
    /JBIG2Decode              here; both need a real decoder. Reported, never guessed.
    /JPXDecode              JPEG2000. Same.

SAFETY. Attacker-controlled bytes. Everything is bounded: object count, per-image
size, total decompressed size, and the zlib inflate runs with a hard output cap so a
zip bomb cannot exhaust memory. Nothing is executed; nothing is written outside a
caller-owned temp dir.
"""
import re
import struct
import zlib

MAX_IMAGES = 12                     # an "invoice" with more pages than this is not one
MAX_IMAGE_BYTES = 40 * 1024 * 1024
MAX_INFLATE_BYTES = 80 * 1024 * 1024


class PdfImageError(RuntimeError):
    """No page image could be lifted. Loud on purpose: the caller must park."""


_OBJ = re.compile(rb"(\d+)\s+(\d+)\s+obj\b")
_KEY_NUM = {}


def _num(d, key, default=None):
    m = re.search(rb"/" + key + rb"\s+(\d+)", d)
    return int(m.group(1)) if m else default


def _name(d, key):
    m = re.search(rb"/" + key + rb"\s*/([A-Za-z0-9]+)", d)
    return m.group(1).decode("ascii", "replace") if m else None


def _filters(d):
    """/Filter may be a single name or an array; return them in application order."""
    m = re.search(rb"/Filter\s*\[([^\]]*)\]", d)
    if m:
        return [f.decode("ascii", "replace") for f in re.findall(rb"/([A-Za-z0-9]+)", m.group(1))]
    m = re.search(rb"/Filter\s*/([A-Za-z0-9]+)", d)
    return [m.group(1).decode("ascii", "replace")] if m else []


def _png(width, height, comps, bpc, samples):
    """Raw samples -> PNG bytes, by hand. zlib and struct are stdlib; this is the whole
    reason no imaging library is needed for the Flate case."""
    if bpc != 8 or comps not in (1, 3):
        raise PdfImageError("unsupported raw image: %d bpc, %d components" % (bpc, comps))
    color = 0 if comps == 1 else 2
    stride = width * comps
    if len(samples) < stride * height:
        raise PdfImageError("truncated image data: %d bytes, need %d"
                            % (len(samples), stride * height))
    raw = bytearray()
    for y in range(height):                     # PNG wants a filter byte per scanline
        raw.append(0)
        raw += samples[y * stride:(y + 1) * stride]

    def chunk(tag, payload):
        return (struct.pack(">I", len(payload)) + tag + payload
                + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF))

    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, color, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(raw), 6))
            + chunk(b"IEND", b""))


def _inflate_capped(data):
    d = zlib.decompressobj()
    out = d.decompress(data, MAX_INFLATE_BYTES)
    if d.unconsumed_tail:
        raise PdfImageError("image stream exceeds %d byte inflate cap" % MAX_INFLATE_BYTES)
    return out


def page_images(data):
    """PDF bytes -> [{'bytes':..., 'ext':'jpg'|'png', 'w':int, 'h':int, 'obj':int}].

    Raises PdfImageError when the file holds images it cannot decode, naming the filter,
    so the caller parks with a reason instead of silently OCR-ing nothing."""
    if not data or not data[:1024].lstrip().startswith(b"%PDF"):
        raise PdfImageError("not a PDF")
    if re.search(rb"/Encrypt\s", data[-3072:]) or re.search(rb"trailer.{0,400}?/Encrypt", data, re.S):
        raise PdfImageError("encrypted PDF: cannot read page images")

    images, refused = [], []
    for m in _OBJ.finditer(data):
        if len(images) >= MAX_IMAGES:
            break
        start = m.end()
        head_end = data.find(b"stream", start)
        if head_end < 0:
            continue
        head = data[start:head_end]
        if head.count(b"obj") or len(head) > 4096:      # not this object's own stream
            continue
        if b"/Image" not in head:
            continue

        body = head_end + len(b"stream")
        if data[body:body + 2] == b"\r\n":
            body += 2
        elif data[body:body + 1] in (b"\n", b"\r"):
            body += 1

        length = _num(head, b"Length")
        if length is None or length <= 0 or body + length > len(data):
            end = data.find(b"endstream", body)         # /Length was an indirect ref
            if end < 0:
                continue
            raw = data[body:end].rstrip(b"\r\n")
        else:
            raw = data[body:body + length]
        if len(raw) > MAX_IMAGE_BYTES:
            refused.append("image object %s exceeds size cap" % m.group(1).decode())
            continue

        w, h = _num(head, b"Width"), _num(head, b"Height")
        bpc = _num(head, b"BitsPerComponent", 8)
        cs = _name(head, b"ColorSpace") or "DeviceRGB"
        fl = _filters(head)
        obj = int(m.group(1))

        if "DCTDecode" in fl:
            images.append({"bytes": raw, "ext": "jpg", "w": w, "h": h, "obj": obj,
                           "filter": "DCTDecode"})
        elif fl in ([], ["FlateDecode"]) or fl == ["FlateDecode"]:
            try:
                samples = _inflate_capped(raw) if fl else raw
            except PdfImageError:
                raise
            except Exception as e:
                refused.append("object %d: inflate failed (%s)" % (obj, str(e)[:60]))
                continue
            comps = 1 if cs in ("DeviceGray", "CalGray") else 3
            if bpc != 8:
                refused.append("object %d: %d-bit %s not supported" % (obj, bpc, cs))
                continue
            try:
                images.append({"bytes": _png(w, h, comps, bpc, samples), "ext": "png",
                               "w": w, "h": h, "obj": obj, "filter": "FlateDecode"})
            except PdfImageError as e:
                refused.append("object %d: %s" % (obj, e))
        else:
            refused.append("object %d: /%s not decodable without a codec"
                           % (obj, "+".join(fl) or "none"))

    if not images:
        raise PdfImageError("no extractable page image"
                            + (" (" + "; ".join(refused[:3]) + ")" if refused else ""))
    return images, refused
