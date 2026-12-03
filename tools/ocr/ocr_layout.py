"""Word boxes -> column-preserving text. The piece that makes OCR usable by Pepper.

THE PROBLEM THIS SOLVES
Pepper's invoice scrape is LINE-ORIENTED. _AMT wants "total" and the figure within ~12
characters OF EACH OTHER ON ONE LINE. That is why `pdftotext -layout` was chosen over
pypdf in the first place.

An OCR engine returns text in READING ORDER, not table order. Measured on the fixture,
Windows OCR emits:

    Total Due                     <- one OcrLine
    ...
    GBP 1,284.60                  <- a different OcrLine, 8 lines later

Label and figure are in different lines, so _AMT matches NOTHING. Feeding that to the
LLM is precisely the pypdf failure the module docstring warns about: scrambled text in,
plausible invented total out. OCR *accuracy* was never the blocker -- Windows OCR read
every digit of 1,284.60 correctly. LAYOUT was the blocker.

WHAT THIS DOES
Every OCR engine worth using returns a bounding box per word. That is enough to rebuild
the page as a character grid, which is exactly what `pdftotext -layout` itself does:

    de-skew   ->  rotate boxes by -TextAngle about the page centre, so a sheet that sat
                  crooked on the glass stops smearing rows into each other (1.4 deg over
                  1240 px moves a row by 30 px -- more than a line height)
    row       ->  group words whose y-centres agree within ~0.55 of a median glyph height
    column    ->  place each word at round(x / median_char_width) and pad with spaces

Output is byte-comparable in shape to pdftotext -layout, so the EXISTING regexes work
unchanged. No new parsing surface, no new failure modes to learn.

stdlib only.
"""
import math

MIN_WORDS = 12                  # fewer than this on a page is not a read invoice

# THE GAP CAP, and why it is not cosmetic.
# _AMT allows at most 12 non-digit characters between "total" and the figure. A column
# gap is made of those characters. Measured on the fixtures: with the totals label at
# its usual place the gap is 9 spaces + "GBP" = EXACTLY 12, i.e. the match succeeds with
# zero margin; move the label 190 px left (scan_widegap.pdf, a perfectly ordinary
# layout) and the gap grows past 12 and scrape() returns total=None -- despite OCR
# having read "1,284.60" flawlessly. That is a read invoice thrown away by padding.
# Capping any single inter-word gap keeps the two words ON THE SAME ROW, which is all
# the regexes actually require, while guaranteeing adjacent columns stay inside the
# window. It costs cross-row visual alignment, which nothing in Pepper parses.
MAX_GAP = 8


class OcrLayoutError(RuntimeError):
    pass


def _median(xs):
    s = sorted(xs)
    n = len(s)
    if not n:
        raise OcrLayoutError("no samples")
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2.0


def _deskew(words, width, height, angle_deg):
    """Rotate word centres by -angle about the page centre. Widths/heights are left
    alone: for the small skews a scanner produces (< ~5 deg) the box size barely
    changes, and only the CENTRES decide row membership."""
    if not angle_deg or abs(angle_deg) < 0.05:
        return words
    a = math.radians(-angle_deg)
    ca, sa = math.cos(a), math.sin(a)
    cx, cy = width / 2.0, height / 2.0
    out = []
    for w in words:
        px, py = w["x"] + w["w"] / 2.0 - cx, w["y"] + w["h"] / 2.0 - cy
        rx, ry = px * ca - py * sa + cx, px * sa + py * ca + cy
        d = dict(w)
        d["x"], d["y"] = rx - w["w"] / 2.0, ry - w["h"] / 2.0
        out.append(d)
    return out


def _rows_at(words, tol):
    rows = []
    for w in sorted(words, key=lambda w: w["y"] + w["h"] / 2.0):
        yc = w["y"] + w["h"] / 2.0
        if rows and abs(yc - rows[-1][0]) <= tol:
            rows[-1][1].append(w)
            n = len(rows[-1][1])
            rows[-1][0] += (yc - rows[-1][0]) / n        # running mean keeps the row true
        else:
            rows.append([yc, [w]])
    return rows


def _coherence(rows):
    """Lower is better: correct de-skew merges a table row into ONE row, so a good
    hypothesis yields fewer rows and tighter y-spread inside each."""
    spread = 0.0
    for yc, row in rows:
        if len(row) > 1:
            cs = [w["y"] + w["h"] / 2.0 for w in row]
            spread += max(cs) - min(cs)
    return (len(rows), spread)


def to_layout_text(words, width, height, angle=0.0, max_gap=MAX_GAP):
    """[{t,x,y,w,h}] -> text laid out in columns. Raises when there is too little to
    call a page -- an empty string must never leave this function.

    The skew correction is CHOSEN, not assumed. Engines disagree about what their boxes
    mean: measured on the fixture, Windows OCR reports TextAngle=1.40 but its boxes are
    ALREADY de-skewed (DESCRIPTION and AMOUNT both land on y-centre 519.00), so applying
    -1.40 pulled that table row apart by 22.7 px -- past the 9.4 px row tolerance -- and
    split every line item in two. Tesseract, by contrast, reports boxes in raw image
    space and does need the rotation. Rather than encode a per-engine convention that
    will silently rot, try each hypothesis and keep whichever groups rows best."""
    words = [w for w in words if (w.get("t") or "").strip()]
    if len(words) < MIN_WORDS:
        raise OcrLayoutError("only %d words recognised; not a readable page" % len(words))

    heights = [w["h"] for w in words if w["h"] > 0]
    line_h = _median(heights)
    tol = line_h * 0.55

    best = None
    seen = set()
    for cand in (0.0, angle or 0.0, -(angle or 0.0)):
        key = round(cand, 3)
        if key in seen:
            continue
        seen.add(key)
        ws = _deskew(words, width, height, cand)
        rows = _rows_at(ws, tol)
        sc = _coherence(rows)
        if best is None or sc < best[0]:
            best = (sc, ws, rows, cand)
    _, words, rows, chosen = best

    # characters-per-pixel from the words themselves, so DPI never has to be known
    widths = [w["w"] / len(w["t"]) for w in words if len(w["t"]) >= 3 and w["w"] > 0]
    char_w = _median(widths) if widths else line_h * 0.5
    if char_w <= 0:
        raise OcrLayoutError("degenerate glyph metrics")

    lines = []
    for _, row in rows:
        buf, prev_right = "", None
        for w in sorted(row, key=lambda w: w["x"]):
            gap = None if prev_right is None else w["x"] - prev_right
            if gap is not None and gap < char_w * 1.6:
                # Words of one phrase. Emit exactly ONE space: column padding inside
                # "Pepper Systems Ltd" would hand _BILLTO "Pepper  Systems   Ltd", and
                # the counterparty string is a lookup key, not decoration.
                buf += " "
            else:
                col = int(round(w["x"] / char_w))
                if col > len(buf):
                    pad = col - len(buf)
                    buf += " " * (min(pad, max_gap) if max_gap else pad)
                elif buf:
                    buf += " "                           # never fuse two words together
            buf += w["t"]
            prev_right = w["x"] + w["w"]
        lines.append(buf.rstrip())
    return "\n".join(lines), {"skew_applied": round(chosen, 3), "rows": len(rows),
                              "char_w": round(char_w, 2), "line_h": round(line_h, 2),
                              "words": len(words)}


def reading_order_text(lines):
    """The engine's own line grouping, for comparison. This is what you get if you skip
    the layout step -- kept so the difference is measurable, not asserted."""
    return "\n".join(ln.get("text", "") for ln in lines)
