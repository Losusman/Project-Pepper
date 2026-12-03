"""Stripe webhooks — verify, then classify. No side effects live here.

THE SEAM

Handling a webhook is two jobs that fail differently:

    VERIFY + CLASSIFY   pure. Is this really from Stripe, and what is it asking for?
                        Wrong answers here are a security bug.
    ACT                 stateful. Revoke a connection, request a sync.
                        Wrong answers here are an accounting bug.

They were one method on the connector, which made the security half untestable without
constructing a connector with real connection records. Split, the verification is a
function over bytes and the mutation stays with the object that owns the records.

WHY AN UNVERIFIED PAYLOAD IS NEVER PARSED

`verify` runs before `json.loads`, and that order is the point: a webhook endpoint is
unauthenticated by definition — anyone on the internet can POST to it. Parsing first and
checking later means attacker-controlled JSON has already been through the parser, and any
field read from it before the signature check is a field an attacker chose.

WHY THE EVENT LIST IS AN ALLOWLIST

`SYNC_EVENTS` names the events that mean money moved. Everything else returns `ignore`
rather than triggering a sync, because Stripe emits hundreds of event types and a
sync-on-anything endpoint is a free way for a third party to make us do expensive work.
"""
import json

from ...ingestion.webhooks import verify_stripe_signature
from ...governance import crypto

# Events that mean the money picture changed. An allowlist, not a denylist: a new Stripe
# event type must be considered before it can cost us a sync.
SYNC_EVENTS = (
    "invoice.paid",
    "invoice.payment_succeeded",
    "charge.succeeded",
    "charge.captured",
    "charge.refunded",
    "payout.paid",
    "payout.failed",
)

DEAUTHORIZED = "account.application.deauthorized"


def verify(payload, sig_header, root):
    """True only if this really came from Stripe. Runs BEFORE any parsing."""
    whsec = crypto.get_api_key(root, "stripe_webhook")
    if not whsec:
        return False
    return bool(verify_stripe_signature(payload, sig_header, whsec))


def parse(payload):
    """-> the event dict, or None. Only ever called on a VERIFIED payload."""
    try:
        return json.loads(payload if isinstance(payload, str)
                          else payload.decode("utf-8"))
    except Exception:
        return None


def classify(event):
    """What this event asks for, without doing any of it.

    -> {"action": "revoked"|"sync"|"ignore", "event": str, "account": str|None}"""
    etype = (event or {}).get("type", "")
    if etype == DEAUTHORIZED:
        acct = (event.get("account")
                or ((event.get("data") or {}).get("object") or {}).get("id") or "")
        return {"action": "revoked", "event": etype, "account": acct}
    if etype in SYNC_EVENTS:
        return {"action": "sync", "event": etype, "account": event.get("account")}
    return {"action": "ignore", "event": etype, "account": event.get("account")}


def receive(payload, sig_header, root):
    """The whole pure half, in the order that matters.

    -> {"ok": False, "error": ...} | {"ok": True, "action": ..., "event": ..., "account": ...}
    The caller performs the action; nothing here mutates a connection."""
    if not verify(payload, sig_header, root):
        return {"ok": False, "error": "bad_signature"}
    event = parse(payload)
    if event is None:
        return {"ok": False, "error": "bad_payload"}
    out = {"ok": True}
    out.update(classify(event))
    return out
