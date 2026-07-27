"""Every saved-mail format we can read with the STDLIB — and honesty about the one we can't.

Pepper is written in Python; "zero-dependency" means no pip installs, not no Python.
`email`, `mailbox`, `re`, `json`, `base64` all ship WITH the interpreter, exactly like
`os` and `hashlib` — importing them adds nothing to install, nothing to vendor, nothing
to keep patched. That is why the mail reader is Python and the PDF reader is not: a PDF
text-extractor would have meant `pip install pypdf`, a real third-party dependency, so
that one was pushed out to `pdftotext`.

WHAT LANDS IN AN INBOX, and what we do with it:

    .eml            RFC 5322 MIME. The universal export from Gmail, Outlook, Apple
                    Mail, Thunderbird. stdlib `email`.                        SUPPORTED
    .mbox / .mbx    a concatenation of RFC 5322 messages. stdlib `mailbox`.   SUPPORTED
    .txt            a raw message someone saved. Parsed as MIME if it has
                    headers, otherwise treated as a plain body.               SUPPORTED
    .html / .htm    an HTML-only receipt saved from a browser.                SUPPORTED
    .pdf            the invoice with no email around it at all.               SUPPORTED
    .json           a provider webhook payload already in Pepper's shape.     SUPPORTED
    .msg / .oft     Outlook's proprietary OLE2 Compound File. NOT text, NOT
                    MIME, and NOT readable with the stdlib.                   REFUSED

The .msg refusal is deliberate and loud. Parsing OLE2 properly needs a third-party
library (extract-msg / olefile), and a half-implementation that silently returned an
empty body would be the worst outcome: an invoice that looks read and isn't. Outlook
exports .eml directly (drag to the desktop, or File > Save As > .eml), which is the
one-step fix.
"""
import json
import os
import re

_TAG = re.compile(r"<[^>]+>")
_SCRIPT = re.compile(r"(?is)<(script|style).*?</\1>")
_BREAK = re.compile(r"(?i)<br\s*/?>|</p>|</tr>|</div>|</h[1-6]>")
_ENTITY = {"&nbsp;": " ", "&amp;": "&", "&lt;": "<", "&gt;": ">", "&quot;": '"',
           "&#39;": "'", "&pound;": "£", "&euro;": "€", "&dollar;": "$"}


def html_to_text(html):
    """Crude but dependency-free. Block-level tags become newlines FIRST so a receipt
    laid out in a table keeps one field per line — the invoice scrape is line-oriented,
    so flattening everything onto one line would break _AMT and _BILLTO exactly the way
    pypdf's column-mangling does."""
    h = _SCRIPT.sub(" ", html or "")
    h = _BREAK.sub("\n", h)
    h = _TAG.sub(" ", h)
    for ent, ch in _ENTITY.items():
        h = h.replace(ent, ch)
    h = re.sub(r"&#(\d+);", lambda m: chr(int(m.group(1))) if int(m.group(1)) < 0x110000 else " ", h)
    h = re.sub(r"[ \t]{2,}", " ", h)
    return re.sub(r"\n{3,}", "\n\n", h).strip()


class UnreadableMail(RuntimeError):
    """A format we will not pretend to read. Loud on purpose."""


SUPPORTED = (".eml", ".mbox", ".mbx", ".txt", ".html", ".htm", ".pdf", ".json")
REFUSED = {".msg": "Outlook OLE2 — export as .eml (File > Save As > .eml) or drag the "
                   "message to the desktop",
           ".oft": "Outlook template — export as .eml",
           ".pst": "Outlook archive — export the individual messages as .eml",
           ".ost": "Outlook offline store — export the individual messages as .eml"}


def load(path):
    """One file -> a LIST of msg dicts (an mbox holds many). Never guesses: an
    unsupported container raises rather than yielding an empty body."""
    from . import email_in
    ext = os.path.splitext(path)[1].lower()
    if ext in REFUSED:
        raise UnreadableMail("%s is not readable without a third-party library: %s"
                             % (ext, REFUSED[ext]))

    if ext == ".json":
        with open(path, encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, list) else [d]

    if ext == ".pdf":                                   # the invoice with no mail around it
        with open(path, "rb") as fh:
            data = fh.read()
        return [{"message_id": "file-" + os.path.basename(path),
                 "subject": os.path.basename(path), "sender": "", "text": "",
                 "attachments": [{"filename": os.path.basename(path),
                                  "content_type": "application/pdf", "content": data}]}]

    if ext in (".mbox", ".mbx"):
        import mailbox
        out = []
        for m in mailbox.mbox(path):
            out.append(email_in.from_eml(m.as_bytes()))
        return out

    with open(path, "rb") as fh:
        raw = fh.read()

    if ext in (".html", ".htm"):
        return [{"message_id": "file-" + os.path.basename(path),
                 "subject": os.path.basename(path), "sender": "",
                 "text": html_to_text(raw.decode("utf-8", "replace")), "attachments": []}]

    # .eml and .txt: parse as MIME when it carries headers, else treat as a plain body
    head = raw[:2048].decode("utf-8", "replace").lower()
    looks_mime = any(h in head for h in ("from:", "subject:", "message-id:",
                                         "content-type:", "received:"))
    if looks_mime:
        return [email_in.from_eml(raw)]
    return [{"message_id": "file-" + os.path.basename(path),
             "subject": os.path.basename(path), "sender": "",
             "text": raw.decode("utf-8", "replace"), "attachments": []}]


def load_folder(folder):
    """Every readable mail file in a folder -> [(path, [msg, ...]) | (path, error)].
    Refusals are RETURNED, never skipped: a folder of .msg files must not look like a
    folder with nothing in it."""
    results = []
    for name in sorted(os.listdir(folder)):
        path = os.path.join(folder, name)
        if not os.path.isfile(path):
            continue
        ext = os.path.splitext(name)[1].lower()
        if ext not in SUPPORTED and ext not in REFUSED:
            continue
        try:
            results.append((path, load(path), None))
        except UnreadableMail as e:
            results.append((path, None, str(e)))
        except Exception as e:
            results.append((path, None, "%s: %s" % (type(e).__name__, str(e)[:120])))
    return results
