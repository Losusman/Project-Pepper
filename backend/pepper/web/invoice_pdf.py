"""An invoice as a PDF, built here - not by the browser's print dialog.

WHY NOT PRINT-TO-PDF. The screen can print itself, but what comes out depends on the
"printer" the person picks: Chrome's Save-as-PDF keeps hyperlinks, Windows' Microsoft
Print to PDF flattens them to text. The "Pay online" link is the one thing on an invoice
the customer is meant to click, so it cannot depend on a dialog choice. It is written as a
real PDF link annotation, every time.

THE LAYOUT is the one the founder chose (the Stripe-style invoices Cloudflare and
Anthropic send): title, number and dates, seller beside "Bill to", the amount due, the
lines, the totals, notes, page numbers. Black on white, no bar across the top.
"""
import base64
import io
from datetime import date
from decimal import Decimal

from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

W, H = A4
M = 48                      # page margin, points
INK = (0.07, 0.07, 0.07)
SOFT = (0.29, 0.29, 0.29)
RULE = (0.85, 0.85, 0.85)
REG, BOLD = "Helvetica", "Helvetica-Bold"
_SYMBOL = {"GBP": "£", "USD": "$", "EUR": "€", "JPY": "¥", "CAD": "$", "AUD": "$"}


def _money(v, ccy):
    d = Decimal(str(v or 0)).quantize(Decimal("0.01"))
    ccy = (ccy or "").upper()
    body = "{:,.2f}".format(abs(d)) if ccy != "JPY" else "{:,.0f}".format(abs(d))
    sym = _SYMBOL.get(ccy)
    return ("-" if d < 0 else "") + (sym + body if sym else "%s %s" % (ccy, body))


def _long_date(s):
    try:
        d = date.fromisoformat(str(s)[:10])
    except ValueError:
        return str(s or "")
    return "%s %d, %d" % (d.strftime("%B"), d.day, d.year)


def _lines(t):
    return [l.rstrip() for l in str(t or "").splitlines() if l.strip()]


def _wrap(t, font, size, width):
    out = []
    for para in (str(t or "").splitlines() or [""]):
        cur = ""
        for w in para.split():
            trial = (cur + " " + w).strip()
            if stringWidth(trial, font, size) <= width or not cur:
                cur = trial
            else:
                out.append(cur)
                cur = w
        out.append(cur)
    return [l for l in out if l] or []


def render(inv):
    """-> PDF bytes. Drawn twice: once to count the pages, once with "Page n of N"."""
    _pdf, pages = _draw(inv, None)
    return _draw(inv, pages)[0]


def _draw(inv, total_pages):
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    number = inv.get("number") or "DRAFT"
    c.setTitle("Invoice %s" % number)
    c.setAuthor((inv.get("seller") or {}).get("name") or "Pepper")
    ccy = (inv.get("currency") or "GBP").upper()
    totals = inv.get("totals") or {}
    total = Decimal(str(totals.get("total") or 0))
    paid = Decimal(str(inv.get("paid") or 0)) if inv.get("status") != "draft" else Decimal(0)
    due = max(total - paid, Decimal(0))

    def text(x, y, s, size=9.5, bold=False, rgb=INK):
        c.setFillColorRGB(*rgb)
        c.setFont(BOLD if bold else REG, size)
        c.drawString(x, y, s)

    def right(x, y, s, size=9.5, bold=False, rgb=INK):
        c.setFillColorRGB(*rgb)
        c.setFont(BOLD if bold else REG, size)
        c.drawRightString(x, y, s)

    def rule(y, x1=M, x2=W - M, width=0.6, rgb=RULE):
        c.setStrokeColorRGB(*rgb)
        c.setLineWidth(width)
        c.line(x1, y, x2, y)

    def finish_page():
        rule(56)
        if total_pages:
            right(W - M, 40, "Page %d of %d" % (c.getPageNumber(), total_pages), 8.5)
        c.showPage()

    # ---- head: title, number and dates, logo
    y = H - M - 18
    text(M, y, "Invoice", 22, bold=True)
    logo = inv.get("logo") or ""
    if logo.startswith("data:image/") and "," in logo:
        try:
            img = ImageReader(io.BytesIO(base64.b64decode(logo.split(",", 1)[1])))
            iw, ih = img.getSize()
            s = min(150.0 / iw, 56.0 / ih, 1.0)
            c.drawImage(img, W - M - iw * s, y + 22 - ih * s, iw * s, ih * s, mask="auto")
        except Exception:
            pass                            # a broken logo never stops an invoice
    y -= 30
    for label, value in (("Invoice number", number),
                         ("Date of issue", _long_date(inv.get("issue_date"))),
                         ("Date due", _long_date(inv.get("due_date")))):
        text(M, y, label, bold=True)
        text(M + 92, y, value)
        y -= 14

    # ---- seller beside "Bill to"
    y -= 16
    top = y
    seller, bill = inv.get("seller") or {}, inv.get("bill_to") or {}
    name = seller.get("name") or ""
    text(M, y, name, bold=True)
    handle = (seller.get("handle") or "").strip()
    if handle:
        hx = M + stringWidth(name, BOLD, 9.5) + 8
        c.setFillColorRGB(0.94, 0.94, 0.94)
        c.roundRect(hx, y - 4, stringWidth(handle, REG, 9) + 10, 14, 4, stroke=0, fill=1)
        text(hx + 5, y, handle, 9)
    y -= 16
    for l in _lines(seller.get("address")) + _lines(seller.get("email")):
        text(M, y, l)
        y -= 13
    if seller.get("tax_id"):
        y -= 3
        text(M, y, seller["tax_id"])
        y -= 13
    bx, by = M + 250, top
    text(bx, by, "Bill to", bold=True)
    by -= 16
    for l in _lines(bill.get("name")) + _lines(bill.get("address")) + _lines(bill.get("email")):
        text(bx, by, l)
        by -= 13
    y = min(y, by) - 26

    # ---- the amount due, and the link that must survive printing
    text(M, y, ("%s %s due %s" % (_money(due, ccy), ccy, _long_date(inv.get("due_date")))
                if due > 0 else "Paid in full - thank you"), 14, bold=True)
    y -= 22
    pay_now = (inv.get("pay_now_url") or "").strip() if inv.get("accept_online_payment") \
        else ""
    link = (inv.get("pay_link") or "").strip()
    if pay_now and due > 0:
        # PAY NOW - Pepper's signed link: it opens a fresh Stripe Checkout whenever it is
        # clicked, so it still works in an email read weeks later (online_payments.py)
        bw, bh = stringWidth("PAY NOW", BOLD, 11) + 36, 24
        c.setFillColorRGB(0.122, 0.227, 0.180)          # forest
        c.roundRect(M, y - 8, bw, bh, 4, stroke=0, fill=1)
        text(M + 18, y, "PAY NOW", 11, bold=True, rgb=(1, 1, 1))
        c.linkURL(pay_now, (M, y - 8, M + bw, y - 8 + bh), relative=0, thickness=0)
        y -= 30
    elif link and due > 0:
        if not link.lower().startswith(("http://", "https://", "mailto:")):
            link = "https://" + link
        lw = stringWidth("Pay online", BOLD, 9.5)
        text(M, y, "Pay online", bold=True)
        rule(y - 1.8, M, M + lw, 0.7, INK)
        # A REAL LINK ANNOTATION: clickable in any PDF reader, whatever printed it
        c.linkURL(link, (M, y - 3, M + lw, y + 10), relative=0, thickness=0)
        y -= 20
    y -= 12

    # ---- the lines
    has_tax = any(Decimal(str(l.get("tax") or 0)) for l in inv.get("lines") or [])
    x_amt = W - M
    x_tax = x_amt - 80
    x_unit = (x_tax - 50) if has_tax else (x_amt - 80)
    x_qty = x_unit - 80

    def head(yy):
        text(M, yy, "Description", 8.5)
        right(x_qty, yy, "Qty", 8.5)
        right(x_unit, yy, "Unit price", 8.5)
        if has_tax:
            right(x_tax, yy, "Tax %", 8.5)
        right(x_amt, yy, "Amount", 8.5)
        rule(yy - 6, width=1.4, rgb=INK)
        return yy - 22

    y = head(y)
    desc_w = x_qty - M - 40
    for ln in inv.get("lines") or []:
        desc = _wrap(ln.get("description") or "", REG, 9.5, desc_w)
        period = _wrap(ln.get("period") or "", REG, 9.5, desc_w)
        if y - (13 * (len(desc) + len(period)) + 10) < 110:
            finish_page()
            y = head(H - M - 20)
        right(x_qty, y, str(ln.get("qty") or ""))
        right(x_unit, y, _money(ln.get("unit_price") or 0, ccy))
        if has_tax:
            right(x_tax, y, "%s%%" % (ln.get("tax_rate") or 0))
        right(x_amt, y, _money(ln.get("amount") or 0, ccy))
        for l in desc:
            text(M, y, l)
            y -= 13
        for l in period:
            text(M, y, l, rgb=SOFT)
            y -= 13
        y -= 10

    # ---- totals, the right half
    if y < 170:
        finish_page()
        y = H - M - 20
    tx = W / 2
    rows = [("Subtotal", _money(totals.get("subtotal") or 0, ccy), False)]
    if Decimal(str(totals.get("tax") or 0)):
        rows.append(("Tax", _money(totals.get("tax"), ccy), False))
    rows.append(("Total", _money(total, ccy), False))
    if paid:
        rows.append(("Paid", "-" + _money(paid, ccy), False))
    rows.append(("Amount due", "%s %s" % (_money(due, ccy), ccy), True))
    for label, value, strong in rows:
        rule(y + 11, x1=tx)
        text(tx, y, label, bold=strong)
        right(W - M, y, value, bold=strong)
        y -= 17

    # ---- notes
    notes = _wrap(inv.get("notes") or "", REG, 9.5, W - 2 * M)
    if notes:
        y -= 14
        for l in notes:
            if y < 70:
                finish_page()
                y = H - M - 20
            text(M, y, l)
            y -= 13

    finish_page()
    pages = c.getPageNumber() - 1
    c.save()
    return buf.getvalue(), pages
