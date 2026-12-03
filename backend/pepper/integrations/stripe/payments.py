"""Stripe Connect for COLLECTING an invoice - the one place Pepper writes to Stripe.

`client.py` is read-only by construction and stays that way: it reads a business's
Stripe history so the books can be kept. This module is the narrow exception the
invoicing product needs - and it is narrow on purpose. It can do exactly five things:

    create_account_v2      a connected account for a client new to Stripe (Accounts v2:
                           the client is merchant of record, Stripe collects its own fees
                           from the client and carries negative balances - "Stripe-owned
                           pricing", no application fee)
    account_link_v2        a single-use Stripe-hosted onboarding link for it
    retrieve_account       is it ready to take card payments? (v2 or v1/OAuth)
    create_checkout        a Checkout Session for ONE invoice, as a direct charge on the
                           client's own account (the Stripe-Account header), carrying the
                           invoice's id so the payment can never be anyone else's
    retrieve_checkout      the session, with the charge's balance transaction (the fee)

It cannot refund, dispute, transfer, pay out, change an account's settings or bank
details. KYC, bank accounts, the checkout page, card handling and payouts are Stripe's.
The platform secret lives in the key store ("stripe_platform"), never in config, never
logged; a transport can be injected so tests never touch the network."""
import json
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.stripe.com"
V1_VERSION = "2024-06-20"
#: Accounts v2 requires a dated version header; kept in one place to move with Stripe.
V2_VERSION = "2026-09-30.preview"


class StripeError(RuntimeError):
    def __init__(self, status, message):
        super().__init__("Stripe %s: %s" % (status, message))
        self.status = status


def _urllib_transport(method, url, headers, body):
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode("utf-8") or "{}")
        except ValueError:
            return e.code, {}


def _form(data, prefix=""):
    """Stripe v1 form encoding of nested dicts/lists: a[b][0][c]=..."""
    out = []
    if isinstance(data, dict):
        for k, v in data.items():
            out += _form(v, "%s[%s]" % (prefix, k) if prefix else str(k))
    elif isinstance(data, (list, tuple)):
        for i, v in enumerate(data):
            out += _form(v, "%s[%d]" % (prefix, i))
    elif data is not None:
        out.append((prefix, str(data).lower() if isinstance(data, bool) else str(data)))
    return out


def _amount_minor(amount):
    """Decimal money -> integer minor units (pence/cents)."""
    from decimal import Decimal, ROUND_HALF_UP
    return int((Decimal(str(amount)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


class StripePayments:
    def __init__(self, platform_key, transport=None):
        self._key = platform_key                 # never logged, never stored on disk here
        self._send = transport or _urllib_transport
        self.calls = 0

    def _call(self, method, path, *, form=None, body=None, account=None, v2=False,
              query=None):
        headers = {"Authorization": "Bearer " + self._key,
                   "Stripe-Version": V2_VERSION if v2 else V1_VERSION}
        if account:
            headers["Stripe-Account"] = account
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body).encode("utf-8")
        elif form is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
            data = urllib.parse.urlencode(_form(form)).encode("utf-8")
        url = API + path + (("?" + urllib.parse.urlencode(_form(query))) if query else "")
        self.calls += 1
        status, out = self._send(method, url, headers, data)
        if status >= 400:
            msg = ((out or {}).get("error") or {}).get("message") or "request failed"
            raise StripeError(status, msg)
        return out

    # ---------- onboarding (Accounts v2) -------------------------------------------------
    def create_account_v2(self, *, email, display_name, country, currency):
        return self._call("POST", "/v2/core/accounts", v2=True, body={
            "contact_email": email, "display_name": display_name, "dashboard": "full",
            "identity": {"country": country.lower()},
            "configuration": {"merchant": {"capabilities": {
                "card_payments": {"requested": True}}}},
            "defaults": {"currency": currency.lower(),
                         "responsibilities": {"fees_collector": "stripe",
                                              "losses_collector": "stripe"}},
            "include": ["configuration.merchant", "requirements"]})

    def account_link_v2(self, account, *, refresh_url, return_url):
        return self._call("POST", "/v2/core/account_links", v2=True, body={
            "account": account,
            "use_case": {"type": "account_onboarding", "account_onboarding": {
                "configurations": ["merchant"],
                "collection_options": {"fields": "currently_due"},
                "refresh_url": refresh_url, "return_url": return_url}}})

    def retrieve_account(self, account, *, v2=True):
        if v2:
            return self._call("GET", "/v2/core/accounts/%s" % account, v2=True,
                              query={"include": ["configuration.merchant", "requirements"]})
        return self._call("GET", "/v1/account", account=account)

    # ---------- collecting one invoice --------------------------------------------------
    def create_checkout(self, account, *, invoice_id, company_id, number, amount, currency,
                        customer_email, success_url, cancel_url):
        return self._call("POST", "/v1/checkout/sessions", account=account, form={
            "mode": "payment",
            "client_reference_id": invoice_id,
            "customer_email": customer_email or None,
            "line_items": [{"quantity": 1, "price_data": {
                "currency": currency.lower(), "unit_amount": _amount_minor(amount),
                "product_data": {"name": "Invoice %s" % number}}}],
            "metadata": {"pepper_invoice_id": invoice_id, "pepper_company": company_id,
                         "pepper_invoice_number": number},
            "payment_intent_data": {"metadata": {"pepper_invoice_id": invoice_id,
                                                 "pepper_company": company_id}},
            "success_url": success_url, "cancel_url": cancel_url})

    def retrieve_checkout(self, account, session_id):
        return self._call("GET", "/v1/checkout/sessions/%s" % session_id, account=account,
                          query={"expand": ["payment_intent.latest_charge.balance_transaction"]})


#: tests substitute a fake here; production builds from the key store
WRITER_FACTORY = None


def platform_writer(root):
    """The write client, keyed with the PLATFORM secret from the key store."""
    if WRITER_FACTORY is not None:
        return WRITER_FACTORY(root)
    from ...governance import crypto
    key = crypto.get_api_key(root, "stripe_platform")
    if not key:
        raise ValueError("the Stripe platform key is not configured - add 'stripe_platform' "
                         "to the key store")
    return StripePayments(key)


def payments_enabled(account_obj, v2=True):
    """Can this connected account take card payments right now?"""
    a = account_obj or {}
    if not v2:
        return bool(a.get("charges_enabled"))
    cap = ((((a.get("configuration") or {}).get("merchant") or {}).get("capabilities")
            or {}).get("card_payments") or {})
    return cap.get("status") == "active"
