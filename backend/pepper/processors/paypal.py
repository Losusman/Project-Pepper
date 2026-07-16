"""PayPal driver — client + normalization for the generic processor engine.

v1 auth (single tenant, like Stripe's restricted key): the merchant's OWN REST app
credentials — "PayPal Client ID.txt" + "PayPal Secret.txt" -> secure-keys — traded
for a client-credentials token. READ-ONLY BY CONSTRUCTION: token POST aside, this
client only GETs; it cannot move money or touch the account. Partner/Connect
onboarding is the later multi-tenant stage (PayPal's third-party OAuth is far
clunkier than Stripe's — staged deliberately).

Data: the Transactions Search API (max 31-day windows — chunked automatically).
Event codes T00xx with positive gross are SALES (fee joined from fee_amount);
T04xx negatives are WITHDRAWALS to the bank = payouts. PayPal exposes no service
PERIOD, so sales derive as point-in-time (IFRS 15.38) — the email-in corroboration
triangle upgrades them to over-time when the matching invoice shows a period.
Everything lands in its own clearing account ("PayPal clearing"): a reconciliation
gap stays attributable per processor."""
import base64
import json
import time
import urllib.parse
import urllib.request
from datetime import date, timedelta
from decimal import Decimal

BASES = {"live": "https://api-m.paypal.com",
         "sandbox": "https://api-m.sandbox.paypal.com"}


class PayPalClient:
    def __init__(self, client_id, secret, env="live"):
        self._id, self._secret = client_id, secret     # never logged
        self.base = BASES.get(env, BASES["live"])
        self.calls = 0
        self._token, self._token_exp = None, 0

    def _get_token(self):
        if self._token and time.time() < self._token_exp:
            return self._token
        basic = base64.b64encode(("%s:%s" % (self._id, self._secret)).encode()).decode()
        req = urllib.request.Request(
            self.base + "/v1/oauth2/token",
            data=b"grant_type=client_credentials",
            headers={"Authorization": "Basic " + basic,
                     "Content-Type": "application/x-www-form-urlencoded"},
            method="POST")
        with urllib.request.urlopen(req, timeout=30) as r:
            tok = json.loads(r.read().decode())
        self._token = tok["access_token"]
        self._token_exp = time.time() + int(tok.get("expires_in", 300)) - 60
        return self._token

    def _get(self, path, **params):
        q = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
        req = urllib.request.Request(
            "%s/%s%s" % (self.base, path.lstrip("/"), ("?" + q) if q else ""),
            headers={"Authorization": "Bearer " + self._get_token()})
        for attempt in range(4):
            try:
                with urllib.request.urlopen(req, timeout=45) as r:
                    self.calls += 1
                    return json.loads(r.read().decode())
            except urllib.error.HTTPError as e:
                if e.code in (429, 500, 502, 503) and attempt < 3:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise
        raise RuntimeError("unreachable")

    def transactions(self, start_iso, end_iso):
        """All transaction_details in [start, end], chunked into <=31-day windows."""
        cur = date.fromisoformat(start_iso)
        end = date.fromisoformat(end_iso)
        while cur <= end:
            hi = min(cur + timedelta(days=30), end)
            page, pages = 1, 1
            while page <= pages:
                r = self._get("/v1/reporting/transactions",
                              start_date=cur.isoformat() + "T00:00:00-0000",
                              end_date=hi.isoformat() + "T23:59:59-0000",
                              fields="transaction_info,payer_info",
                              page_size=500, page=page)
                pages = int(r.get("total_pages", 1) or 1)
                for t in r.get("transaction_details", []):
                    yield t
                page += 1
            cur = hi + timedelta(days=1)


class PayPalDriver:
    name = "paypal"
    clearing_account = "PayPal clearing"

    def __init__(self, client, start_iso, end_iso):
        self.client = client
        self.window = (start_iso, end_iso)
        self._ready = False

    @property
    def calls(self):
        return getattr(self.client, "calls", 0)

    def _prep(self):
        if self._ready:
            return
        self._ready = True
        self._sales, self._payouts, self._rows = [], [], []
        for t in self.client.transactions(*self.window):
            ti = t.get("transaction_info") or {}
            if ti.get("transaction_status") not in ("S", "P"):
                continue
            code = ti.get("transaction_event_code", "")
            amt = Decimal(str((ti.get("transaction_amount") or {}).get("value", "0")))
            cur = (ti.get("transaction_amount") or {}).get("currency_code", "GBP")
            fee = abs(Decimal(str((ti.get("fee_amount") or {}).get("value", "0") or 0)))
            when = (ti.get("transaction_initiation_date") or "")[:10]
            tid = ti.get("transaction_id", "")
            self._rows.append({"id": "pp_" + tid, "object_type": "transaction",
                               "event_code": code, "gross": str(amt), "fee": str(fee),
                               "currency": cur, "created": when})
            payer = (t.get("payer_info") or {})
            pname = ((payer.get("payer_name") or {}).get("alternate_full_name")
                     or payer.get("email_address") or "paypal customer")
            if code.startswith("T00") and amt > 0:
                self._sales.append({"id": "paypal:" + tid, "customer": pname,
                                    "gross": amt.quantize(Decimal("0.01")),
                                    "fee": fee.quantize(Decimal("0.01")),
                                    "currency": cur, "date": when,
                                    "period_start": None, "period_end": None,
                                    "_raw_rows": []})
            elif code.startswith("T04") and amt < 0:
                self._payouts.append({"id": "pp_payout_" + tid,
                                      "amount": (-amt).quantize(Decimal("0.01")),
                                      "arrival_date": when, "status": "paid"})

    def raw_rows(self):
        self._prep()
        return iter(self._rows)

    def sales(self):
        self._prep()
        return iter(self._sales)

    def payouts(self):
        self._prep()
        return iter(self._payouts)
