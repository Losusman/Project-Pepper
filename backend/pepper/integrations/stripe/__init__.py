"""Stripe — connection, not accounting.

    client.py    read-only by construction; accepts EITHER auth route (a restricted
                 key, or a platform token plus the connected Stripe-Account header)
    oauth.py     Connect: state, authorize_url, callback, sealed tokens, disconnect
    webhook.py   signature verification and routing
    sync.py      the DRIVER — normalizes Stripe objects into {gross, fee, period}
    routes.py    the HTTP surface for connect/callback/sync
    models.py    the shapes this integration stores

The driver's output is handed to `processors/base.py`, which is the only accounting path
and is shared with PayPal and whatever comes next.
"""
