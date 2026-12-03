"""Stripe API client — stdlib urllib, READ-ONLY BY CONSTRUCTION.

Pepper is accounting software, not a payment processor: this client has no write
method at all — it cannot create charges, refund customers, or modify a Stripe
account, whatever key it is given. Auth routes (both feed the same client):

    v1 (single tenant, works today): a RESTRICTED read-only key (rk_...) the founder
        creates in the Stripe dashboard, stored like every Pepper key — DPAPI
        encrypted, never logged ("Stripe Key.txt" -> secure-keys).
    v2 (multi-tenant SaaS): Stripe Connect OAuth — the platform token plus the
        connected `Stripe-Account` header this client already accepts.

Pagination is Stripe's cursor style (`starting_after`); transient failures retry
with backoff; every call is counted so the sync report shows its API footprint.
"""
import json
import time
import urllib.parse
import urllib.request

BASE = "https://api.stripe.com/v1"


class StripeClient:
    def __init__(self, api_key, account=None):
        self._key = api_key                    # never logged, never stored by this class
        self.account = account                 # connected-account id (OAuth stage)
        self.calls = 0

    def _get(self, path, **params):
        q = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None},
                                   doseq=True)
        url = "%s/%s%s" % (BASE, path.lstrip("/"), ("?" + q) if q else "")
        headers = {"Authorization": "Bearer " + self._key,
                   "Stripe-Version": "2024-06-20"}
        if self.account:
            headers["Stripe-Account"] = self.account
        req = urllib.request.Request(url, headers=headers, method="GET")
        for attempt in range(4):
            try:
                with urllib.request.urlopen(req, timeout=45) as r:
                    self.calls += 1
                    return json.loads(r.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                if e.code in (429, 500, 502, 503) and attempt < 3:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise
        raise RuntimeError("unreachable")

    def list_all(self, path, limit=100, max_items=10000, **params):
        """Auto-paginate a list endpoint; yields each object."""
        seen, after = 0, None
        while True:
            page = self._get(path, limit=limit, starting_after=after, **params)
            data = page.get("data", [])
            for obj in data:
                yield obj
                seen += 1
                if seen >= max_items:
                    return
            if not page.get("has_more") or not data:
                return
            after = data[-1]["id"]

    # ---- the read-only surface the sync needs ----
    def customers(self, **p):
        return self.list_all("customers", **p)

    def invoices(self, **p):
        return self.list_all("invoices", status="paid", **p)

    def charges(self, **p):
        return self.list_all("charges", **p)

    def balance_transactions(self, payout=None, **p):
        return self.list_all("balance_transactions", payout=payout, **p)

    def payouts(self, **p):
        return self.list_all("payouts", **p)

    def subscriptions(self, **p):
        return self.list_all("subscriptions", status="all", **p)
