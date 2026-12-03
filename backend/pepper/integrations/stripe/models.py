"""What this integration persists — and the one rule about reading it back.

TWO RECORDS

    OAuthState        a single-use CSRF token bound to a tenant, with an expiry
    StripeConnection  a tenant's live grant: the connected account, the SEALED access
                      token, and the status/timestamps a UI renders

They were inline dicts in `oauth.py`, which was fine while the only reader was the module
that wrote them. It stops being fine the moment an Integrations screen or an API lists
connections, because the same dict carries the access token.

THE RULE

    `public()` is the only shape that leaves this module.

Never the token, never the refresh token, never the sealed blob. Not redacted-with-stars
either — absent. A field that reaches a response as "sk_live_****" has still told an
attacker the shape and the prefix, and a masked secret in a log is a secret in a log.

`crypto.seal` is encrypt-then-MAC against the root secret, so a stolen connections file
without the key is inert. The seal happens in `oauth.py`, where the token arrives; this
module only guarantees it is never handed back out."""
import time

SECRET_FIELDS = ("access_token", "refresh_token", "sealed", "stripe_publishable_key",
                 "plain")


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


class OAuthState(object):
    """Single-use, tenant-bound, expiring. All three matter.

    Single-use so a replayed callback cannot re-bind an account; tenant-bound so a state
    minted for company A cannot land company B's Stripe account in A's books; expiring so
    an abandoned approval does not stay usable indefinitely."""

    TTL_SECONDS = 600

    def __init__(self, d):
        self.state = d.get("state", "")
        self.tenant = d.get("tenant_id") or d.get("tenant", "")
        self.created = float(d.get("created") or 0)
        self.used = bool(d.get("used", False))

    def valid_now(self, now=None):
        now = now if now is not None else time.time()
        return bool(self.state) and not self.used \
            and (now - self.created) <= self.TTL_SECONDS

    def why_invalid(self, now=None):
        now = now if now is not None else time.time()
        if not self.state:
            return "unknown state"
        if self.used:
            return "state already used"
        if (now - self.created) > self.TTL_SECONDS:
            return "state expired"
        return ""


class StripeConnection(object):
    """One tenant's Connect grant."""

    def __init__(self, d):
        self.tenant = d.get("tenant_id") or d.get("tenant", "")
        self.account = d.get("stripe_account_id") or d.get("account") or ""
        self.livemode = bool(d.get("livemode", False))
        self.scope = d.get("scope", "read_only")
        self.status = d.get("status", "connected")
        self.connected_at = d.get("connected_at")
        self.last_synced_at = d.get("last_synced_at")
        self.revoked_at = d.get("revoked_at")

    @property
    def live(self):
        return self.status == "connected"

    def public(self):
        """THE ONLY SHAPE THAT LEAVES. No token material, absent rather than masked."""
        return {"provider": "stripe", "tenant": self.tenant, "mode": "oauth",
                "account": self.account, "livemode": self.livemode,
                "scope": self.scope, "status": self.status,
                "connected_at": self.connected_at,
                "last_synced_at": self.last_synced_at,
                "revoked_at": self.revoked_at}


def public(records):
    """Redact a list of raw connection dicts for a UI or an API."""
    return [StripeConnection(r).public() for r in records or []]


def carries_secret(obj):
    """True if this dict still holds credential material. Used by the test that stops a
    raw record ever being returned by a read path."""
    if not isinstance(obj, dict):
        return False
    return any(obj.get(f) for f in SECRET_FIELDS)
