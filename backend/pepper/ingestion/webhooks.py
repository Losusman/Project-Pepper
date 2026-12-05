"""Webhook + OAuth surface (Stage 2 — needs a deployed HTTPS endpoint).

Stage 1 (live today) is polling: `main.py stripe-sync` with a restricted read-only
key. This module holds the pieces that only make sense once Pepper is a hosted app:

  - stripe_authorize_url(): the Connect-OAuth link behind the "Connect Stripe"
    button. The founder registers Pepper as a Stripe platform (dashboard step, gets
    the client_id) and deploys the callback; `state` must be a fresh random token
    checked on return (CSRF).
  - verify_stripe_signature(): Stripe-Signature header check (t=timestamp,v1=HMAC-
    SHA256 over "{t}.{payload}") — stdlib hmac, constant-time compare, replay window.
  - handle_transaction_webhook(): verify -> persist raw verbatim -> enqueue ->
    fast 2xx. Idempotent by event id (providers retry).

The sync worker is shared with Stage 1: a webhook merely TRIGGERS the same
idempotent stripe_sync.sync(), so nothing here invents a second code path.
"""
import hashlib
import hmac
import time
import urllib.parse

STRIPE_AUTHORIZE = "https://connect.stripe.com/oauth/authorize"


def stripe_authorize_url(client_id, redirect_uri, state, scope="read_only"):
    """The 'Connect Stripe' button target. `state` MUST be a fresh random token the
    callback verifies — never reuse, never omit (CSRF)."""
    return STRIPE_AUTHORIZE + "?" + urllib.parse.urlencode({
        "response_type": "code", "client_id": client_id, "scope": scope,
        "state": state, "redirect_uri": redirect_uri})


def verify_stripe_signature(payload, sig_header, secret, tolerance_secs=300):
    """Stripe-Signature: t=<ts>,v1=<hmac>. True only for a fresh, genuine event.
    Constant-time compare; stale timestamps rejected (replay window)."""
    try:
        parts = dict(p.split("=", 1) for p in (sig_header or "").split(",") if "=" in p)
        ts, given = parts["t"], parts["v1"]
    except (KeyError, ValueError):
        return False
    try:
        stale = abs(time.time() - int(ts)) > tolerance_secs
    except (TypeError, ValueError, OverflowError):
        return False
    if stale:
        return False
    signed = ("%s.%s" % (ts, payload if isinstance(payload, str)
                         else payload.decode("utf-8"))).encode("utf-8")
    want = hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()
    return hmac.compare_digest(want, given)


def handle_transaction_webhook(request):
    """Verify, persist raw, enqueue a sync. Deployment wiring lands with the hosted
    app; the accounting path it triggers (stripe_sync.sync) already exists and is
    idempotent, so retries and duplicate deliveries are harmless by construction."""
    raise NotImplementedError("Stage 2: needs the hosted endpoint; use main.py stripe-sync")
