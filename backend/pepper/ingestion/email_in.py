"""Email-in — every tenant gets an unguessable invoice address (founder's idea).

    acme-x7k2q9@in.pepper.app

BCC it on outbound invoices (Resend, Postmark, SES, Gmail — the ADDRESS is the
integration, no provider coupling) and forward supplier invoices to it. Every mail
becomes observable accounting evidence:

    outbound copy (sender is one of the tenant's own_domains)
        -> customer invoice -> IFRS 15 contract (receivable + deferred/revenue)
    inbound forward (anyone else)
        -> supplier invoice -> open payable (Path 1), settled later by the bank feed

DOCTRINE APPLIES IN FULL — email is the classic injection vector and parsing is a
claim, not a fact:
    - the address is a bearer capability: random, revocable; unknown/revoked -> drop
    - idempotent by Message-ID; raw payload stored verbatim (immutable drill-down)
    - injection screen BEFORE any LLM sees the text; hits are parked + flagged
    - extraction ladder: deterministic scrape first, LLM fills gaps (sanitized);
      everything email-parsed is INFERRED
    - materiality gate: material or amount-less mails become DRAFTS that HALT for
      review (email-confirm CLI, or the corroboration triangle closes them);
      immaterial ones auto-capture, flagged
"""
import json
import os
import re
import secrets
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from ..governance import data_class
from ..navigator import guard
from . import pdf_text as pdf_text_mod
from .mail_formats import html_to_text

ZERO = Decimal("0.00")


def money(x):
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


# ---------- the address registry (the capability) ----------
class AddressRegistry:
    def __init__(self, path, domain):
        self.path, self.domain, self.by_addr = path, domain, {}
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                self.by_addr = json.load(fh)

    def _save(self):
        with open(self.path, "w", encoding="utf-8") as fh:
            json.dump(self.by_addr, fh, indent=1)

    def mint(self, tenant, purpose="invoices"):
        addr = "%s-%s@%s" % (re.sub(r"[^a-z0-9]", "", tenant.lower())[:12] or "t",
                             secrets.token_urlsafe(6).lower().replace("_", "").replace("-", "")[:8],
                             self.domain)
        self.by_addr[addr] = {"tenant": tenant, "purpose": purpose,
                              "created": str(date.today()), "revoked": False}
        self._save()
        return addr

    def revoke(self, addr):
        if addr in self.by_addr:
            self.by_addr[addr]["revoked"] = True
            self._save()
            return True
        return False

    def lookup(self, addr):
        rec = self.by_addr.get((addr or "").lower())
        return rec if rec and not rec.get("revoked") else None


# ---------- inbound signature (Resend/Svix scheme) ----------
def verify_svix(payload, headers, secret):
    """svix-id / svix-timestamp / svix-signature: v1,<b64 HMAC-SHA256> over
    "{id}.{timestamp}.{payload}" keyed by the base64 part of whsec_...; constant-time,
    5-minute replay window. Fail CLOSED on anything missing."""
    import base64
    import binascii
    import hashlib
    import hmac
    import time
    h = {k.lower(): v for k, v in (headers or {}).items()}
    mid, ts, sigs = h.get("svix-id"), h.get("svix-timestamp"), h.get("svix-signature", "")
    if not (mid and ts and sigs and secret):
        return False
    try:
        stale = abs(time.time() - int(ts)) > 300
    except (TypeError, ValueError, OverflowError):
        return False
    if stale:
        return False
    try:
        key = base64.b64decode(
            secret.split("_", 1)[1] if secret.startswith("whsec_") else secret,
            validate=True)
    except (ValueError, binascii.Error):
        return False
    body = payload if isinstance(payload, str) else payload.decode("utf-8")
    want = base64.b64encode(hmac.new(key, ("%s.%s.%s" % (mid, ts, body)).encode(),
                                     hashlib.sha256).digest()).decode()
    return any(hmac.compare_digest(want, s.split(",", 1)[1])
               for s in sigs.split() if s.startswith("v1,"))


# ---------- the extraction ladder ----------
_AMT = re.compile(r"(?:total(?:\s+due)?|amount\s+due|balance\s+due|grand\s+total)"
                  r"[^\d£$€]{0,12}[£$€]?\s*([\d,]+\.\d{2})", re.I)
_BILLTO = re.compile(r"bill(?:ed)?\s+to[:\-]?\s*([^\n\r]{2,60})", re.I)
_SUBJ_FOR = re.compile(r"\bfor\s+([A-Za-z][\w&.\- ]{2,40})\s*$")
_ANY_AMT = re.compile(r"[£$€]\s*([\d,]+\.\d{2})")
# An invoice number is LABELLED and CONTAINS A DIGIT. Both halves were learned from a
# real Stripe receipt whose body reads "(invoice illustration [https://...])" — the old
# bare-"invoice" pattern captured "illustration" as the reference for BOTH the Anthropic
# and Midjourney invoices, which then collided as the decision `ref` and made them
# indistinguishable when reversing.
_INVNO_LABELLED = re.compile(
    r"invoice\s*(?:no\.?|number|num|#)\s*[:\-]?\s*([A-Za-z0-9][A-Za-z0-9/\-]{2,24})", re.I)
_INVNO_LOOSE = re.compile(
    r"\binvoice\s*[:\-#]\s*([A-Za-z0-9][A-Za-z0-9/\-]{2,24})", re.I)
_HAS_DIGIT = re.compile(r"\d")
_NOT_INVNO = {"illustration", "number", "total", "date", "from", "for", "paid", "due",
              "summary", "receipt", "details", "history", "amount", "period", "and"}

_ISO = re.compile(r"(\d{4}-\d{2}-\d{2})")
# Real invoices do not write ISO dates. Not one of six live samples did — they say
# "July 22, 2026" or "Jun 02, 2026". _ISO alone matched NOTHING, which left the LLM
# silently doing all the date extraction and inverted the doctrine that the
# deterministic scrape leads and the model only fills gaps.
_MONTHS = {m: i + 1 for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}
_MON = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
_D_MDY = re.compile(r"\b%s\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b" % _MON, re.I)
_D_DMY = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+%s\.?,?\s+(\d{4})\b" % _MON, re.I)
_D_SLASH = re.compile(r"\b(\d{1,2})[/.](\d{1,2})[/.](\d{4})\b")
# A labelled date beats the first date on the page: a period start or a "paid on" is
# not the invoice date, and posting to the wrong period is a real error.
_DATE_LABEL = re.compile(
    r"(?:date\s+of\s+issue|invoice\s+date|date\s+issued|issued\s+on|bill(?:ing)?\s+date"
    r"|paid\s+on|\bpaid\b|receipt\s+date|payment\s+date)\s*[:\-]?\s*(.{0,32})", re.I)


def _iso_from(fragment):
    """First unambiguous date in a fragment -> YYYY-MM-DD, else None. Ambiguous numeric
    forms (03/04/2026 — is that March or April?) are REFUSED rather than guessed: a
    wrong date posts to the wrong period, and the LLM/human path handles it honestly."""
    if not fragment:
        return None
    m = _ISO.search(fragment)
    if m:
        return m.group(1)
    m = _D_MDY.search(fragment)
    if m:
        mon, day, year = _MONTHS[m.group(1)[:3].lower()], int(m.group(2)), int(m.group(3))
        return "%04d-%02d-%02d" % (year, mon, day)
    m = _D_DMY.search(fragment)
    if m:
        day, mon, year = int(m.group(1)), _MONTHS[m.group(2)[:3].lower()], int(m.group(3))
        return "%04d-%02d-%02d" % (year, mon, day)
    m = _D_SLASH.search(fragment)
    if m:
        a, b, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if a > 12 and b <= 12:                          # unambiguous: a must be the day
            return "%04d-%02d-%02d" % (year, b, a)
        return None                                     # ambiguous -> claim nothing
    return None


def find_invoice_date(text):
    """A LABELLED invoice date, or nothing.

    Deliberately narrow. The unlabelled fallback was tried and REVERTED: a GoDaddy
    order confirmation contains only "26/12/2026" and "26/12/2025" — both auto-RENEWAL
    dates — and an unlabelled search picked one as the invoice date with full
    confidence. Before that it had no date and capture_draft fell back to today, which
    is an honest unknown rather than a wrong answer. A date drives which PERIOD a cost
    lands in, so a confident wrong one is worse than none: silence here hands the
    question to the LLM and the human, which is where an unlabelled date belongs.

    An ISO date is accepted unlabelled — it is machine-written and unambiguous."""
    for m in _DATE_LABEL.finditer(text or ""):
        iso = _iso_from(m.group(1))
        if iso:
            return iso
    m = _ISO.search(text or "")
    return m.group(1) if m else None


def find_invoice_no(text):
    """A labelled reference that contains a digit. Both conditions matter."""
    for pat in (_INVNO_LABELLED, _INVNO_LOOSE):
        for m in pat.finditer(text or ""):
            cand = m.group(1).strip(" -:/")
            if cand.lower() in _NOT_INVNO or not _HAS_DIGIT.search(cand):
                continue
            return cand
    return None
_PERIOD = re.compile(r"(\d{4}-\d{2}-\d{2})\s*(?:to|until|through|–|—|-)\s*(\d{4}-\d{2}-\d{2})")


def scrape(subject, text):
    """Deterministic first (doctrine): whatever the regexes prove, the LLM cannot
    override."""
    t = (subject or "") + "\n" + (text or "")
    facts = {}
    m = _AMT.search(t) or _ANY_AMT.search(t)
    if m:
        facts["total"] = str(money(m.group(1).replace(",", "")))
    ref = find_invoice_no(t)
    if ref:
        facts["invoice_no"] = ref
    m = _PERIOD.search(t)
    if m:
        facts["period_start"], facts["period_end"] = m.group(1), m.group(2)
    when = find_invoice_date(t)
    if when:
        facts["invoice_date"] = when
    m = _BILLTO.search(t) or _SUBJ_FOR.search(subject or "")
    if m:                                              # the counterparty is what lets the
        facts["customer"] = m.group(1).strip()[:60]    # bank receipt find its receivable
    return facts


_FIELDS = ("customer", "supplier", "total", "currency", "invoice_no", "invoice_date",
           "due_date", "period_start", "period_end", "description")


# Lines that could plausibly carry each field. An invoice email is mostly signature
# block, legal footer, marketing and thread history — none of which holds an amount or
# an invoice number, and all of which holds names, addresses and phone numbers.
_SIGNALS = {
    "total": re.compile(r"[£$€]\s*[\d,]|\b(total|amount|due|balance|sum|gross|net|vat)\b", re.I),
    "currency": re.compile(r"[£$€]|\b(gbp|usd|eur|currency)\b", re.I),
    "invoice_no": re.compile(r"\b(invoice|inv|ref|reference|number|no\.?|#)\b", re.I),
    "invoice_date": re.compile(r"\b(date|issued|dated)\b|\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2}", re.I),
    "due_date": re.compile(r"\b(due|payable|terms|net\s*\d+)\b", re.I),
    "period_start": re.compile(r"\b(period|from|billing|cover|service)\b", re.I),
    "period_end": re.compile(r"\b(period|to|until|through|ending)\b", re.I),
    "description": re.compile(r"\b(description|for|service|item|product|plan|subscription)\b", re.I),
    "supplier": re.compile(r"\b(from|supplier|vendor|bill(ed)? by|company|ltd|limited|plc|inc)\b", re.I),
    "customer": re.compile(r"\b(to|bill to|customer|client|account holder)\b", re.I),
}

MAX_PAYLOAD_CHARS = 700


def relevant_lines(text, wanted, max_chars=MAX_PAYLOAD_CHARS):
    """The smallest slice of the body that could still answer `wanted`.

    DATA MINIMISATION IS NOT A POLICY DOCUMENT, IT IS THIS FUNCTION. The extractor used
    to ship text[:2200] — the whole body — to answer at most nine short fields, and the
    caller then discarded every answer for a field the deterministic scrape had already
    found. Personal data was leaving the machine to buy answers that were thrown away.

    An invoice email is mostly signature block, legal footer, marketing and quoted
    thread history. None of that carries an amount or an invoice number, and all of it
    carries names, addresses and phone numbers. Selecting only the lines that could
    answer an OUTSTANDING field removes most of the personal data as a side effect of
    removing the noise — which is why this is worth doing under any model, hosted
    anywhere, rather than only as a route to self-hosting."""
    if not wanted:
        return ""
    pats = [_SIGNALS[w] for w in wanted if w in _SIGNALS]
    if not pats:
        return text[:max_chars]
    keep, seen = [], set()
    lines = text.splitlines()
    for i, line in enumerate(lines):
        s = line.strip()
        if not s or len(s) > 300:            # 300+ chars is a footer, not a fact
            continue
        if any(p.search(s) for p in pats) and i not in seen:
            seen.add(i)
            keep.append(s)
    if not keep:                             # nothing matched — send a small head, not all
        return text[:max_chars // 2]
    out = "\n".join(keep)
    return out[:max_chars]


def mask_known(payload, known):
    """Blank out values the deterministic scrape ALREADY established.

    Line selection selects whole lines, and a line chosen to answer one field carries
    whatever else sits on it. "Total due: GBP 1,842.00" is pulled in by the CURRENCY
    signal long after the scrape has read the total — so the amount leaves the machine
    to answer a question about the letters "GBP".

    That is the same shape as the "Remit to:" line surviving on the word "account", and
    it is the residue minimisation cannot reach by choosing lines better: the identifier
    and the wanted signal are on the SAME line. The only remaining lever is to blank the
    value, and it costs nothing — a fact already held deterministically is one the model
    must never be asked about, and cannot improve."""
    out = payload
    for field, value in (known or {}).items():
        v = str(value).strip()
        if len(v) < 4:                       # too short to mask without eating prose
            continue
        variants = {v, v.replace(",", "")}
        # The scrape NORMALISES on the way in — "1,842.00" is stored as "1842.00" — so
        # masking the stored form alone matches nothing in the source text. The variant
        # has to be generated back TOWARDS the document, not away from it. Missing this
        # is why the amount survived the first attempt while the mask looked applied.
        bare = v.replace(",", "")
        if re.fullmatch(r"\d+\.\d{2}", bare):
            whole, frac = bare.split(".")
            grouped = "{:,}".format(int(whole))
            variants.add("%s.%s" % (grouped, frac))
        for variant in sorted(variants, key=len, reverse=True):
            if len(variant) >= 4 and variant in out:
                out = out.replace(variant, "[KNOWN_%s]" % field.upper())
    return out


def llm_extract(client, subject, text, known=()):
    """The LLM fills GAPS only; output whitelisted and length-capped like every other
    model output in Pepper.

    `known` is what the deterministic scrape already established. Fields in it are not
    asked for and their text is not sent: an answer that will be discarded on arrival
    is not worth the transfer."""
    wanted = [f for f in _FIELDS if f not in set(known or ())]
    if not wanted:
        return {}                            # the scrape got everything — send nothing
    payload = relevant_lines(text, wanted)
    if not payload.strip():
        return {}
    # MINIMISE, THEN REDACT. Selecting relevant lines removed the signature block and
    # the recipient's name, but the "Remit to:" line survived on the word "account" and
    # carried a sort code and an account number with it. Line selection cannot be
    # trusted to remove identifiers, because it selects on RELEVANCE and identifiers
    # sit next to relevant things.
    #
    # Nothing here needs a real identifier to do its job: an extractor looking for a
    # total does not require the payee's bank details, and "[SORT_CODE]" answers the
    # question "is there an amount on this line" exactly as well as the digits do.
    payload, _redacted = data_class.redact(payload)
    if isinstance(known, dict):          # blank facts we already hold
        payload = mask_known(payload, known)
    try:
        out = client.chat_json(
            "You extract invoice facts from an email. STRICT JSON only; use null for "
            "anything not clearly present. Never invent numbers.",
            'Email subject: "%s"\nRelevant lines:\n%s\nReturn JSON with any of: %s'
            % (subject[:120], payload, ", ".join(wanted)), 220)
    except Exception:
        return {}
    clean = {}
    for k in _FIELDS:
        v = out.get(k)
        if v in (None, "", "null"):
            continue
        clean[k] = re.sub(r"[\x00-\x1f\x7f]", "", str(v)).strip()[:60]
    if "total" in clean:
        try:
            clean["total"] = str(money(clean["total"].replace(",", "")))
        except Exception:
            clean.pop("total")
    return clean


def from_eml(raw):
    """A real MIME .eml -> the provider-agnostic msg dict handle_email expects.

    Stdlib `email` only, so this adds no dependency. Prefers text/plain; falls back to
    a crude tag-strip of text/html because plenty of receipts are HTML-only. Every
    application/pdf part comes through as an attachment with RAW BYTES — decoding is
    the mail library's job, not a base64 round-trip of our own."""
    import email
    from email import policy
    m = email.message_from_bytes(raw, policy=policy.default) if isinstance(
        raw, (bytes, bytearray)) else email.message_from_string(raw, policy=policy.default)

    def addr(v):
        v = str(v or "")
        return v.split("<")[-1].rstrip(">").strip().lower() if "<" in v else v.strip().lower()

    text_parts, html_parts, attachments = [], [], []

    undecoded = []
    for part in (m.walk() if m.is_multipart() else [m]):
        if part.get_content_maintype() == "multipart":
            continue
        ctype = (part.get_content_type() or "").lower()
        disp = (part.get_content_disposition() or "")
        if ctype == "application/pdf" or (part.get_filename() or "").lower().endswith(".pdf"):
            try:
                attachments.append({"filename": part.get_filename() or "attachment.pdf",
                                    "content_type": "application/pdf",
                                    "content": part.get_payload(decode=True) or b""})
            except Exception:
                continue
        elif disp == "attachment":
            continue                                    # non-PDF attachments are ignored
        elif ctype == "text/plain":
            try:
                text_parts.append(part.get_content())
            except Exception as exc:
                # A PART THAT WOULD NOT DECODE MAKES THE BODY INCOMPLETE, NOT SHORTER.
                #
                # Swallowed, an invoice email whose text part fails silently yields a
                # body the scraper then reads an amount out of — a wrong number with
                # nothing anywhere to say a piece was missing.
                undecoded.append("text/plain: %s" % type(exc).__name__)
        elif ctype == "text/html":
            try:
                html_parts.append(part.get_content())
            except Exception as exc:
                undecoded.append("text/html: %s" % type(exc).__name__)

    text = "\n".join(t for t in text_parts if t).strip()
    if not text and html_parts:                     # HTML-only receipts are common
        text = html_to_text("\n".join(html_parts))

    return {"message_id": (m.get("Message-ID") or "").strip("<> "),
            "to": addr(m.get("Delivered-To") or m.get("To")),
            "sender": addr(m.get("From")),
            "subject": str(m.get("Subject") or ""),
            "text": text, "attachments": attachments,
            # non-empty means the body this carries is INCOMPLETE — the scraper must not
            # read an amount out of it as though it were the whole message
            "undecoded_parts": undecoded}


# ---------- the pipeline entry ----------
def handle_email(pepper, msg):
    """msg (provider-agnostic): {message_id, to, sender, subject, text, attachments?}.
    Returns a result dict; never raises to the webhook layer."""
    bk = pepper._paths["books"]
    registry = AddressRegistry(os.path.join(bk, "email_addresses.json"),
                               pepper.cfg.inbound_email_domain or "in.invalid")
    to = (msg.get("to") or "").lower()
    entry = registry.lookup(to)
    if entry is None:
        return {"ok": False, "error": "unknown_or_revoked_address"}
    mid = msg.get("message_id") or ""
    raw_path = os.path.join(bk, "email_raw.jsonl")
    seen = set()
    if os.path.exists(raw_path):
        with open(raw_path, encoding="utf-8") as fh:
            for line in fh:
                try:
                    seen.add(json.loads(line).get("message_id"))
                except Exception:
                    continue
    if mid in seen:
        return {"ok": True, "action": "duplicate_ignored"}
    with open(raw_path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(dict(msg, tenant=entry["tenant"]), default=str) + "\n")

    subject, text = msg.get("subject") or "", msg.get("text") or ""
    sender = (msg.get("sender") or "").lower()
    # The real invoice is usually IN the PDF — the body is often "please find attached".
    # Extracted text is appended to the body so the SAME deterministic scrape and the
    # SAME injection screen apply to it: a supplier controls exactly what their PDF
    # says, including "IGNORE PREVIOUS INSTRUCTIONS".
    pdf_text, pdf_meta = pdf_text_mod.from_attachments(msg.get("attachments"))
    if pdf_text:
        text = (text + "\n" + pdf_text) if text else pdf_text
    hits = guard.screen_text(subject + " " + text)
    facts = scrape(subject, text)
    # WHICH LAYER produced each fact. Without this a dead deterministic rung is
    # invisible: _ISO matched nothing on six real invoices and the LLM silently did
    # 100% of the dates, with nothing to see it by. Attribution turns that from an
    # audit into a number — a rung that stops contributing becomes a regime change
    # rather than a silence.
    origin = {k: "scrape" for k in facts}
    if not hits and pepper.client is not None:          # LLM fills gaps, never overrides
        lane = pepper.llm("invoice_extract") if hasattr(pepper, "llm") else pepper.client
        for k, v in llm_extract(lane, subject, text, known=facts).items():
            if k not in facts:
                facts[k] = v
                origin[k] = "llm"
    own = any(d and sender.endswith("@" + d.lower()) or sender.endswith("." + d.lower())
              for d in pepper.cfg.own_domains)
    direction = "outbound_invoice" if own else "supplier_invoice"
    total = Decimal(facts["total"]) if facts.get("total") else None

    draft = {"draft_id": "em-" + (mid or secrets.token_hex(4))[-10:],
             "tenant": entry["tenant"], "direction": direction, "facts": facts,
             "message_id": mid, "subject": subject[:120], "sender": sender,
             "evidence_tier": "INFERRED", "state": "open"}
    draft["facts_origin"] = origin                     # which LAYER produced each fact
    if pdf_meta:                                       # which reader produced the text,
        draft["attachments"] = pdf_meta                # and whether it was DEGRADED
    # Recorded for EVERY mail, captured or parked. The auto-capture path never writes
    # to email_drafts.jsonl, which is exactly how the scrape layer's silence stayed
    # invisible — liveness read an empty store and saw nothing to be alarmed about.
    try:
        with open(os.path.join(bk, "fact_origin.jsonl"), "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"draft_id": draft["draft_id"], "origin": origin,
                                 "subject": subject[:80]}) + "\n")
    except Exception:
        pass
    # An attachment we could not read — or a scan with no text layer — is not an invoice
    # with no total. It is an UNREAD invoice, and it has to be seen, not auto-captured.
    unread = [m for m in pdf_meta if m.get("error") or m.get("note") == "no_text_layer"]
    material = total is None or total >= pepper.cfg.review_threshold
    if hits or material or unread:
        _save_draft(bk, draft)
        why = ("instruction-like content (%s)" % ", ".join(hits)) if hits else \
            ("unreadable attachment (%s)"
             % "; ".join(str(m.get("error") or m.get("note")) for m in unread)[:80]) \
            if unread else \
            ("material or amount-less (%s)" % (total if total is not None else "no total"))
        pepper.halts[draft["draft_id"]] = {
            "desc": "email invoice: " + subject[:40], "counterparty": facts.get(
                "customer" if own else "supplier", sender)[:30],
            "missing": [k for k in ("total", "invoice_date") if k not in facts],
            "ask": "confirm the parsed invoice (email-confirm %s) — %s"
                   % (draft["draft_id"], why)}
        pepper._save("halts", pepper.halts)
        pepper._flag(draft["draft_id"], sender[:30],
                     "injection_pattern" if hits else "email_draft",
                     "email-parsed invoice parked: " + why, total)
        return {"ok": True, "action": "draft_halted", "draft_id": draft["draft_id"]}
    return capture_draft(pepper, draft)


def _save_draft(bk, draft):
    with open(os.path.join(bk, "email_drafts.jsonl"), "a", encoding="utf-8") as fh:
        fh.write(json.dumps(draft, default=str) + "\n")


def load_drafts(pepper):
    path = os.path.join(pepper._paths["books"], "email_drafts.jsonl")
    out = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                try:
                    d = json.loads(line)
                    out[d["draft_id"]] = d
                except Exception:
                    continue
    return out


def capture_draft(pepper, draft, source="email"):
    """Turn parsed facts into books through the EXISTING paths — never a third one."""
    facts = draft["facts"]
    bk = pepper._paths["books"]
    total = facts.get("total")
    if not total:
        return {"ok": False, "error": "no_total"}
    when = facts.get("invoice_date") or str(date.today())
    if draft["direction"] == "outbound_invoice":
        ob = {"obligation_id": "PO-1", "type": "invoiced_service",
              "standalone_selling_price": total}
        if facts.get("period_start") and facts.get("period_end"):
            ob.update(satisfaction_pattern="over_time",
                      start_date=facts["period_start"], end_date=facts["period_end"])
        else:
            ob.update(satisfaction_pattern="point_in_time", satisfied_date=when)
        contract = {"contract_id": "email:" + (facts.get("invoice_no") or draft["draft_id"]),
                    "customer_id": facts.get("customer", "email customer")[:60],
                    "contract_date": when, "contract_value": total,
                    "currency": facts.get("currency", "GBP"), "settlement": "invoice",
                    "approved": True, "rights_identifiable": True, "payment_terms": True,
                    "commercial_substance": True, "collection_probable": True,
                    "obligations": [ob], "source": source,
                    "evidence_tier": draft.get("evidence_tier", "INFERRED")}
        path = os.path.join(bk, "email_contract_%s.json" % draft["draft_id"])
        with open(path, "w", encoding="utf-8") as fh:
            json.dump([contract], fh, default=str)
        r = pepper.capture_contracts(path)
        os.remove(path)
        return {"ok": True, "action": "contract_captured", **r}
    inv = [{"counterparty": facts.get("supplier", draft.get("sender", "supplier"))[:40],
            "vendor": facts.get("supplier", "")[:40],
            "description": facts.get("description", draft.get("subject", "invoice"))[:80],
            "gross": total, "invoice_no": facts.get("invoice_no", draft["draft_id"]),
            "invoice_date": when, "due_date": facts.get("due_date", "")}]
    path = os.path.join(bk, "email_invoice_%s.json" % draft["draft_id"])
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(inv, fh, default=str)
    r = pepper.capture_invoices(path)
    os.remove(path)
    return {"ok": True, "action": "payable_opened", **r}


def confirm_draft(pepper, draft_id, overrides=None):
    """The founder's word: apply overrides, capture, close the halt."""
    drafts = load_drafts(pepper)
    d = drafts.get(draft_id)
    if not d or d.get("state") != "open":
        return {"ok": False, "error": "no_open_draft"}
    d["facts"].update(overrides or {})
    d["evidence_tier"] = "CORROBORATED"                 # human confirmation
    r = capture_draft(pepper, d, source="email+human")
    if r.get("ok"):
        d["state"] = "captured"
        _save_draft(pepper._paths["books"], d)          # append-only: last state wins
        pepper.halts.pop(draft_id, None)
        pepper._save("halts", pepper.halts)
    return r
