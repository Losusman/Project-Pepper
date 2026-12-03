"""Stripe driver — normalizes Stripe objects for the generic processor engine.

THE BATCH PROBLEM (founder): a payout bundles five customers — X's annual and Y's
monthly look identical inside one bank credit. THE SOLUTION: the bank line only ever
parks in the clearing account; the ITEMIZED truth comes from Stripe itself and
drives IFRS 15 per customer. Both sides meet in clearing at zero.

This module is now just the DRIVER (see base.py for the one-and-only sync engine):
paid invoices become sales with their line PERIOD (annual invoice -> 12-month
schedule); standalone captured charges become point-in-time sales; fees join from
balance transactions; VAT is excluded from the price (15.47); every raw object
lands in the processor subledger for drill-down. `sync(pepper, client)` is kept as
the original entry point."""
from datetime import datetime, timezone
from decimal import Decimal

from ...processors import base

CENT = Decimal("0.01")


def _iso(epoch):
    return datetime.fromtimestamp(int(epoch), timezone.utc).date().isoformat() \
        if epoch else None


def _money(minor):
    return (Decimal(int(minor or 0)) * CENT).quantize(CENT)


class StripeDriver:
    name = "stripe"
    clearing_account = "Processor clearing"

    def __init__(self, client, since=None):
        self.client = client
        # THE WATERMARK, NOW ACTUALLY READ. `last_synced_at` was stored and never used,
        # so every sync re-pulled the whole history - correct, because everything is
        # idempotent by object id, but it meets Stripe's rate limits long before a real
        # customer's third year. `connections.since()` rewinds a billing cycle before
        # handing it over, because this filters on CREATION and an invoice created in
        # March can be paid in July.
        self.since = since
        self._ready = False

    def _window(self):
        return {"created": {"gte": int(self.since)}} if self.since else {}

    @property
    def calls(self):
        return getattr(self.client, "calls", 0)

    def _prep(self):
        if self._ready:
            return
        self._ready = True
        self.names = {}
        for c in self.client.customers():
            self.names[c["id"]] = c.get("name") or c.get("email") or c["id"]
        self.fee_by_charge, self._rows = {}, []
        for bt in self.client.balance_transactions(**self._window()):
            if bt.get("type") in ("charge", "payment"):
                self.fee_by_charge[bt.get("source")] = bt.get("fee", 0)
            self._rows.append({"id": bt["id"], "object_type": "balance_transaction",
                               "source": bt.get("source"), "type": bt.get("type"),
                               "gross": str(_money(bt.get("amount"))),
                               "fee": str(_money(bt.get("fee"))),
                               "net": str(_money(bt.get("net"))),
                               "currency": bt.get("currency"),
                               "created": _iso(bt.get("created"))})
        self._invoices = [i for i in self.client.invoices(**self._window()) if i.get("amount_paid")]
        self._invoiced = {i.get("charge") for i in self._invoices}
        # NOT A SALE TWICE: a charge Pepper itself collected for one of its own invoices
        # (online_payments.py) already settled that invoice's receivable - importing it
        # again here would book the same money as a second sale.
        skip = set(getattr(self, "skip_payment_intents", ()) or ())
        self._charges = [c for c in self.client.charges(**self._window())
                         if c.get("paid") and not c.get("refunded")
                         and not c.get("invoice") and c["id"] not in self._invoiced
                         and c.get("payment_intent") not in skip
                         and not (c.get("metadata") or {}).get("pepper_invoice_id")]

    def raw_rows(self):
        self._prep()
        for r in self._rows:
            yield r
        for inv in self._invoices:
            yield {"id": inv["id"], "object_type": "invoice",
                   "customer": inv.get("customer"), "charge": inv.get("charge"),
                   "amount_paid": str(_money(inv.get("amount_paid"))),
                   "tax": str(_money(inv.get("tax"))), "created": _iso(inv.get("created"))}
        for ch in self._charges:
            yield {"id": ch["id"], "object_type": "charge", "customer": ch.get("customer"),
                   "amount": str(_money(ch.get("amount_captured") or ch.get("amount"))),
                   "created": _iso(ch.get("created"))}

    def sales(self):
        self._prep()
        for inv in self._invoices:
            lines = (inv.get("lines") or {}).get("data") or []
            period = (lines[0].get("period") or {}) if lines else {}
            paid_at = _iso((inv.get("status_transitions") or {}).get("paid_at")) \
                or _iso(inv.get("created"))
            yield {"id": "stripe:" + inv["id"],
                   "customer": self.names.get(inv.get("customer"),
                                              inv.get("customer_name")
                                              or inv.get("customer_email")
                                              or inv.get("customer") or "?"),
                   "gross": _money(inv.get("amount_paid")) - _money(inv.get("tax")),
                   "fee": _money(self.fee_by_charge.get(inv.get("charge"), 0)),
                   "currency": (inv.get("currency") or "gbp").upper(),
                   "date": paid_at,
                   "period_start": _iso(period.get("start")),
                   "period_end": _iso(period.get("end")),
                   "_raw_rows": []}
        for ch in self._charges:
            yield {"id": "stripe:" + ch["id"],
                   "customer": self.names.get(ch.get("customer"),
                                              (ch.get("billing_details") or {}).get("name")
                                              or ch.get("customer") or "card customer"),
                   "gross": _money(ch.get("amount_captured") or ch.get("amount")),
                   "fee": _money(self.fee_by_charge.get(ch["id"], 0)),
                   "currency": (ch.get("currency") or "gbp").upper(),
                   "date": _iso(ch.get("created")),
                   "period_start": None, "period_end": None, "_raw_rows": []}

    def payouts(self):
        for po in self.client.payouts():
            yield {"id": po["id"], "amount": _money(po.get("amount")),
                   "arrival_date": _iso(po.get("arrival_date")),
                   "status": po.get("status")}


def sync(pepper, client, since=None):
    """Original entry point, now delegating to the generic engine."""
    driver = StripeDriver(client, since=since)
    if hasattr(pepper, "collected_payment_intents"):
        driver.skip_payment_intents = pepper.collected_payment_intents()
    return base.sync(pepper, driver)


def reconcile(pepper, client, since=None):
    """Place this connection's payouts on bank rows. Runs AFTER the bank feed is ingested —
    `base.sync` captures charges before it, and the two must not be one call."""
    return base.reconcile_payouts(pepper, StripeDriver(client, since=since))
