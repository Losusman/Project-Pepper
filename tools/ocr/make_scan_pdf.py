"""JPEG -> single-page PDF with NO text layer, built the way a scanner builds one.

This is the fixture generator, but it doubles as documentation of the file shape the
OCR rung has to cope with: one page, one /DCTDecode image XObject drawn full-bleed,
zero /Font resources, zero text-showing operators. That is what a Canon/Xerox MFP,
an iPhone "Scan Document", and most email-to-PDF gateways actually emit.

stdlib only.
"""
import os
import struct
import sys

A4_W_PT, A4_H_PT = 595.276, 841.89


def jpeg_size(data):
    """(width, height, components) from the JPEG SOF marker. Raises on anything that is
    not a baseline/progressive JPEG -- we must never guess an image's dimensions."""
    if data[:2] != b"\xff\xd8":
        raise ValueError("not a JPEG (no SOI)")
    i = 2
    n = len(data)
    while i < n - 1:
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        i += 2
        if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7 or marker == 0x01:
            continue
        if i + 2 > n:
            break
        seglen = struct.unpack(">H", data[i:i + 2])[0]
        # SOF0..SOF15 except DHT(C4) DAC(CC) RSTn
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                      0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            h, w = struct.unpack(">HH", data[i + 3:i + 7])
            comps = data[i + 7]
            return w, h, comps
        i += seglen
    raise ValueError("no SOF marker in JPEG")


def build(jpeg_bytes, out_path):
    w, h, comps = jpeg_size(jpeg_bytes)
    cs = b"/DeviceGray" if comps == 1 else (b"/DeviceCMYK" if comps == 4 else b"/DeviceRGB")

    # fit the page, preserving aspect
    scale = min(A4_W_PT / w, A4_H_PT / h)
    dw, dh = w * scale, h * scale
    ox, oy = (A4_W_PT - dw) / 2.0, (A4_H_PT - dh) / 2.0
    content = ("q\n%.4f 0 0 %.4f %.4f %.4f cm\n/Im0 Do\nQ\n" % (dw, dh, ox, oy)).encode()

    objs = []
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>")
    objs.append(("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %.3f %.3f] "
                 "/Resources << /XObject << /Im0 5 0 R >> >> /Contents 4 0 R >>"
                 % (A4_W_PT, A4_H_PT)).encode())          # note: NO /Font entry at all
    objs.append(b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream")
    objs.append(b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace %s "
                b"/BitsPerComponent 8 /Filter /DCTDecode /Length %d >>\nstream\n"
                % (w, h, cs, len(jpeg_bytes)) + jpeg_bytes + b"\nendstream")

    buf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for i, body in enumerate(objs, start=1):
        offsets.append(len(buf))
        buf += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(buf)
    buf += b"xref\n0 %d\n" % (len(objs) + 1)
    buf += b"0000000000 65535 f \n"
    for off in offsets:
        buf += b"%010d 00000 n \n" % off
    buf += (b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
            % (len(objs) + 1, xref))

    with open(out_path, "wb") as fh:
        fh.write(bytes(buf))
    return w, h, len(buf)


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    fx = os.path.join(here, "fixtures")
    for name in ("scan_clean", "scan_degraded"):
        src = os.path.join(fx, name + ".jpg")
        if not os.path.exists(src):
            print("missing %s" % src)
            sys.exit(1)
        with open(src, "rb") as fh:
            data = fh.read()
        out = os.path.join(fx, name + ".pdf")
        w, h, size = build(data, out)
        print("%-16s %dx%d px -> %s (%d bytes)" % (name, w, h, os.path.basename(out), size))
