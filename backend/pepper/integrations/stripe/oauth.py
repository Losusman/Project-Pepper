"""Stripe Connect OAuth — Pepper's side of the handshake (multi-tenant, OAuth-first).

The founder does the dashboard/deployment half (platform registration -> client_id,
HTTPS in front of the callback). This module does everything code can do:

    mint_state()        fresh single-use CSRF token, 10-minute expiry, file-backed
                        (a server restart mid-approval doesn't strand the user)
    authorize_url()     the "Connect Stripe" redirect, state bound to the tenant
    handle_callback()   state verified (exists, unexpired, SINGLE-USE), user-denied
                        handled, code exchanged at connect.stripe.com/oauth/token,
                        tokens SEALED at rest (crypto.seal — encrypt-then-MAC; never
                        plaintext on disk, never logged)
    client_for()        a read-only StripeClient for the tenant's connection
    handle_webhook()    signature-verified events; account.application.deauthorized
                        revokes the connection; money events request a sync
    disconnect()        deauthorize at Stripe + mark revoked locally

Security posture: the platform secret and webhook secret live in the key store
(never in config); access tokens are sealed with the root secret; states are
single-use; nothing here can write to a Stripe account (the client has no write
surface)."""
import json
import os
import time
import urllib.parse
import urllib.request

from ...governance import crypto
from ...ingestion.webhooks import stripe_authorize_url, verify_stripe_signature
from . import webhook
from .client import StripeClient

TOKEN_URL = "https://connect.stripe.com/oauth/token"
DEAUTH_URL = "https://connect.stripe.com/oauth/deauthorize"
STATE_TTL = 600                                        # seconds; single-use regardless
SYNC_EVENTS = ("payout.paid", "payout.created", "invoice.paid", "invoice.finalized",
               "charge.succeeded", "charge.refunded", "payment_intent.succeeded",
               "customer.subscription.created", "customer.subscription.updated",
               "customer.subscription.deleted", "credit_note.created", "dispute.created")


def _http_form(url, form, bearer=None):
    """Default transport: POST form-encoded, JSON back. Injectable for tests."""
    data = urllib.parse.urlencode(form).encode()
    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    if bearer:
        headers["Authorization"] = "Bearer " + bearer
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


class OAuthConnector:
    def __init__(self, root, *, client_id, base_url, secret=None, transport=None):
        self.root = root
        self.client_id = client_id
        self.redirect_uri = base_url.rstrip("/") + "/integrations/stripe/callback"
        self.secret = secret or crypto.get_secret(root)
        self.transport = transport or _http_form
        bk = os.path.join(root, "books")
        os.makedirs(bk, exist_ok=True)
        self._states_path = os.path.join(bk, "oauth_states.json")
        self._conn_path = os.path.join(bk, "stripe_connections.jsonl")
        self.states = self._load(self._states_path)
        self.connections = {}
        if os.path.exists(self._conn_path):
            with open(self._conn_path, encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if line:
                        try:
                            rec = json.loads(line)
                            self.connections[rec["tenant_id"]] = rec
                        except Exception:
                            continue

    @staticmethod
    def _load(path):
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                return json.load(fh)
        return {}

    def _save_states(self):
        with open(self._states_path, "w", encoding="utf-8") as fh:
            json.dump(self.states, fh)

    def _append_conn(self, rec):
        self.connections[rec["tenant_id"]] = rec
        with open(self._conn_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec) + "\n")

    # ---- the outbound leg ----
    def mint_state(self, tenant_id, scope="read_only"):
        import secrets
        state = secrets.token_urlsafe(32)
        # the SCOPE travels with the state: a read_write grant is the one that lets
        # Pepper create a Checkout Session on the client's own account (invoice PAY NOW)
        self.states[state] = {"tenant": tenant_id, "exp": time.time() + STATE_TTL,
                              "scope": scope}
        self._save_states()
        return state

    def authorize_url(self, tenant_id, scope="read_only"):
        if scope not in ("read_only", "read_write"):
            raise ValueError("scope must be read_only or read_write")
        return stripe_authorize_url(self.client_id, self.redirect_uri,
                                    self.mint_state(tenant_id, scope), scope=scope)

    # ---- the return leg ----
    def handle_callback(self, params):
        """params: dict from the callback query string. Returns {ok, ...} — never
        raises to the HTTP layer, never leaks token material in the result."""
        state = params.get("state", "")
        entry = self.states.pop(state, None)            # SINGLE-USE: pop before anything
        self._save_states()
        if entry is None or time.time() > entry["exp"]:
            return {"ok": False, "error": "invalid_or_expired_state"}
        if params.get("error"):
            return {"ok": False, "error": params["error"],
                    "detail": params.get("error_description", "user denied access")}
        code = params.get("code")
        if not code:
            return {"ok": False, "error": "missing_code"}
        platform_secret = crypto.get_api_key(self.root, "stripe_platform")
        if not platform_secret:
            return {"ok": False, "error": "platform_secret_not_configured"}
        try:
            tok = self.transport(TOKEN_URL, {"grant_type": "authorization_code",
                                             "code": code,
                                             "client_secret": platform_secret})
        except Exception as e:
            return {"ok": False, "error": "token_exchange_failed:" + type(e).__name__}
        if tok.get("error") or not tok.get("stripe_user_id"):
            return {"ok": False, "error": tok.get("error", "no_account_in_response")}
        rec = {"tenant_id": entry["tenant"],
               "stripe_account_id": tok["stripe_user_id"],
               "scope": tok.get("scope") or entry.get("scope", "read_only"),
               "livemode": bool(tok.get("livemode")),
               "access_token_sealed": crypto.seal(tok.get("access_token", ""), self.secret),
               "refresh_token_sealed": crypto.seal(tok.get("refresh_token", ""), self.secret),
               "status": "connected", "connected_at": time.strftime("%Y-%m-%dT%H:%M:%SZ"),
               "last_synced_at": None, "revoked_at": None}
        self._append_conn(rec)
        return {"ok": True, "tenant": entry["tenant"],
                "stripe_account_id": tok["stripe_user_id"], "livemode": rec["livemode"],
                "scope": rec["scope"]}

    # ---- using the connection ----
    def client_for(self, tenant_id):
        rec = self.connections.get(tenant_id)
        if not rec or rec.get("status") != "connected":
            return None
        token = crypto.unseal(rec["access_token_sealed"], self.secret)
        if token:                                       # Standard-account OAuth token
            return StripeClient(token)
        platform = crypto.get_api_key(self.root, "stripe_platform")
        return StripeClient(platform, account=rec["stripe_account_id"]) if platform else None

    def mark_synced(self, tenant_id):
        rec = self.connections.get(tenant_id)
        if rec:
            rec = dict(rec, last_synced_at=time.strftime("%Y-%m-%dT%H:%M:%SZ"))
            self._append_conn(rec)

    # ---- webhooks ----
    def handle_webhook(self, payload, sig_header):
        """Verify and classify in `webhook`, then ACT here.

        The split is the point: verification is pure and belongs to a function over
        bytes, while revoking a connection needs the records this object owns. Keeping
        both here made the security half untestable without building a connector."""
        res = webhook.receive(payload, sig_header, self.root)
        if not res.get("ok") or res.get("action") != "revoked":
            return res
        acct = res.get("account") or ""
        for t, rec in list(self.connections.items()):
            if rec.get("stripe_account_id") == acct:
                self._append_conn(dict(rec, status="revoked",
                                       revoked_at=time.strftime("%Y-%m-%dT%H:%M:%SZ")))
                return {"ok": True, "action": "revoked", "tenant": t}
        return {"ok": True, "action": "revoked", "tenant": None}

    # ---- disconnect ----
    def disconnect(self, tenant_id):
        rec = self.connections.get(tenant_id)
        if not rec:
            return {"ok": False, "error": "no_connection"}
        platform_secret = crypto.get_api_key(self.root, "stripe_platform")
        try:
            self.transport(DEAUTH_URL, {"client_id": self.client_id,
                                        "stripe_user_id": rec["stripe_account_id"]},
                           bearer=platform_secret)
        except Exception as e:
            return {"ok": False, "error": "deauthorize_failed:" + type(e).__name__}
        self._append_conn(dict(rec, status="revoked",
                               revoked_at=time.strftime("%Y-%m-%dT%H:%M:%SZ")))
        return {"ok": True, "tenant": tenant_id}
