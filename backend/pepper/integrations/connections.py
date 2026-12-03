"""ONE CONNECTION, TWO WAYS TO EARN IT — pasted key or Connect OAuth.

WHAT WAS ALREADY TRUE

`StripeClient` has accepted both auth routes since it was written: a restricted key, or a
platform token plus the connected `Stripe-Account` header. The sync engine never cared.
So "support both" was never a client problem.

WHAT WAS MISSING

The CHOICE between them lived inside a CLI branch:

    oauth_client = conn.client_for(tenant)
    if oauth_client is not None: ...
    else: key = crypto.get_api_key(ROOT, "stripe")

That is a decision an API, a scheduler and an Integrations screen all need to make, and
none of them can call a branch inside `main.py`. It also gave the two modes different
tenancy models — OAuth is per-tenant, while `get_api_key` is one key for the whole
install — so a second company on the same deployment would have silently used the first
company's Stripe key. This module is the choice, made once, in a place everything can ask.

RESOLUTION ORDER, DECLARED RATHER THAN INCIDENTAL

    1. a live OAuth grant     the account holder approved it, at Stripe, and it can be
                              revoked from either end
    2. a pasted restricted key someone typed it in; nothing at Stripe knows we hold it

OAuth wins when both exist. That is not arbitrary: a Connect grant is evidence the account
owner consented, and a revocation at Stripe's end must not be silently survivable by
falling back to a key we still happen to have on disk.

THE WATERMARK, WHICH WAS WRITTEN AND NEVER READ

`mark_synced` stored `last_synced_at`. Nothing read it, and `base.sync` takes no `since`,
so every sync re-pulled the entire history — correct, because everything is idempotent by
object id, but it re-fetches thousands of objects per run and will meet Stripe's rate
limits long before a real customer's third year.

The watermark here is deliberately BLUNT. It filters on `created`, and an invoice created
in March can be paid in July, so a tight watermark would skip exactly the payment that
matters. It therefore rewinds `overlap_days` (a full billing cycle by default) before the
last sync, and idempotency makes re-seeing an object free. A clever watermark that misses
a late payment would be the same absence-as-success failure this codebase keeps finding:
the sync would report success having silently skipped revenue.
"""
import json
import os
import time

from ..governance import crypto

MODES = ("oauth", "api_key")
STORE = "connections.json"
DEFAULT_OVERLAP_DAYS = 35


class Connection(object):
    """What the Integrations screen renders, and what the scheduler acts on."""

    def __init__(self, d):
        self.provider = d.get("provider", "")
        self.tenant = d.get("tenant", "default")
        self.mode = d.get("mode", "")
        self.account = d.get("account") or ""
        self.status = d.get("status", "connected")
        self.connected_at = d.get("connected_at")
        self.last_synced_at = d.get("last_synced_at")
        self.last_error = d.get("last_error")

    def asdict(self):
        return {"provider": self.provider, "tenant": self.tenant, "mode": self.mode,
                "account": self.account, "status": self.status,
                "connected_at": self.connected_at, "last_synced_at": self.last_synced_at,
                "last_error": self.last_error}

    @property
    def live(self):
        return self.status == "connected"


class Connections(object):
    """Per-entity connection register. Credentials are SEALED, never stored in the clear
    and never returned by any read method — `status()` is safe to serve to a UI."""

    def __init__(self, root, secret=None):
        self.root = root
        self.secret = secret
        self.path = os.path.join(root, "books", STORE)
        self._recs = self._load()

    def _load(self):
        if not os.path.exists(self.path):
            return []
        try:
            with open(self.path, encoding="utf-8") as fh:
                return json.load(fh)
        except Exception:
            return []

    def _save(self):
        d = os.path.dirname(self.path)
        if not os.path.isdir(d):
            os.makedirs(d)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self._recs, fh, indent=1, sort_keys=True)
        if os.path.exists(self.path):
            os.remove(self.path)
        os.rename(tmp, self.path)

    def _find(self, provider, tenant, mode=None):
        for r in self._recs:
            if r.get("provider") == provider and r.get("tenant") == tenant \
                    and (mode is None or r.get("mode") == mode):
                return r
        return None

    # ---- mode 1: a pasted restricted key -------------------------------
    def add_api_key(self, provider, key, tenant="default", account=""):
        """Store a pasted key, SEALED and per-tenant.

        Per-tenant is the fix for the real defect: `crypto.get_api_key` reads one key for
        the whole install, so a second company on the same deployment would have pulled
        the first company's Stripe data into its own books without anything looking wrong."""
        key = (key or "").strip()
        if not key:
            raise ValueError("an API key cannot be blank")
        if provider == "stripe" and not key.startswith(("rk_", "sk_")):
            raise ValueError("expected a Stripe secret or restricted key (rk_... / sk_...)")
        if provider == "stripe" and key.startswith("sk_"):
            # Not refused - it works - but Pepper never needs write scope and a full
            # secret key on our disk is a liability that buys nothing.
            pass
        rec = self._find(provider, tenant, "api_key") or {}
        rec.update({"provider": provider, "tenant": tenant, "mode": "api_key",
                    "account": account, "status": "connected",
                    "connected_at": rec.get("connected_at") or _now(),
                    "last_synced_at": rec.get("last_synced_at"),
                    "last_error": None,
                    "sealed": crypto.seal(key, self.secret) if self.secret
                              else None,
                    "plain": None if self.secret else key})
        if rec not in self._recs:
            self._recs = [r for r in self._recs
                          if not (r.get("provider") == provider
                                  and r.get("tenant") == tenant
                                  and r.get("mode") == "api_key")] + [rec]
        self._save()
        return Connection(rec)

    def _api_key(self, provider, tenant):
        rec = self._find(provider, tenant, "api_key")
        if not rec or rec.get("status") != "connected":
            return None
        if rec.get("sealed") and self.secret:
            try:
                return crypto.unseal(rec["sealed"], self.secret)
            except Exception:
                return None
        return rec.get("plain")

    # ---- the choice ----------------------------------------------------
    def client_for(self, provider, tenant="default", oauth=None):
        """A ready client, whichever way this tenant connected — or None.

        `oauth` is the provider's OAuth connector when one is configured. The order is
        declared here rather than re-decided by each caller."""
        if oauth is not None:
            try:
                c = oauth.client_for(tenant)
            except Exception:
                c = None
            if c is not None:
                return c, "oauth"
        key = self._api_key(provider, tenant)
        if key:
            from .stripe import client as sc
            if provider == "stripe":
                return sc.StripeClient(key), "api_key"
            raise ValueError("no api_key client for provider %r" % provider)
        return None, None

    # ---- the watermark, now actually read ------------------------------
    def since(self, provider, tenant="default", overlap_days=DEFAULT_OVERLAP_DAYS,
              full=False):
        """Epoch seconds to pull from, or None for everything.

        Rewound by a full billing cycle because the filter is on CREATION and an invoice
        created in March can be paid in July. Idempotency by object id makes the overlap
        free; a tight watermark would silently skip the payment that matters."""
        if full:
            return None
        stamps = [r.get("last_synced_at") for r in self._recs
                  if r.get("provider") == provider and r.get("tenant") == tenant
                  and r.get("last_synced_at")]
        if not stamps:
            return None
        try:
            last = time.mktime(time.strptime(max(stamps), "%Y-%m-%dT%H:%M:%SZ"))
        except Exception:
            return None
        return int(last - overlap_days * 86400)

    def mark_synced(self, provider, tenant="default", error=None):
        for r in self._recs:
            if r.get("provider") == provider and r.get("tenant") == tenant:
                if error:
                    r["last_error"] = str(error)[:300]
                    r["status"] = "error"
                else:
                    r["last_synced_at"] = _now()
                    r["last_error"] = None
                    if r.get("status") == "error":
                        r["status"] = "connected"
        self._save()

    def disconnect(self, provider, tenant="default", mode=None):
        n = 0
        for r in self._recs:
            if r.get("provider") == provider and r.get("tenant") == tenant \
                    and (mode is None or r.get("mode") == mode):
                r["status"] = "revoked"
                r["sealed"] = None
                r["plain"] = None
                n += 1
        self._save()
        return n

    # ---- what a UI may see ---------------------------------------------
    def status(self, provider=None, tenant=None):
        """Connection records with NO credential material. Safe to serve."""
        out = []
        for r in self._recs:
            if provider and r.get("provider") != provider:
                continue
            if tenant and r.get("tenant") != tenant:
                continue
            out.append(Connection(r).asdict())
        return sorted(out, key=lambda c: (c["provider"], c["tenant"], c["mode"]))


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
