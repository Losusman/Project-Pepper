"""Stripe sync — itemized processor truth into the revenue engine (Puzzle-style).

THE BATCH PROBLEM (founder): a payout bundles five customers — X's annual and Y's
monthly look identical inside one bank credit. THE SOLUTION: the bank line only ever
parks in Processor clearing; the ITEMIZED truth comes from Stripe itself and drives
IFRS 15 per customer. Both sides meet in the clearing account:

    Stripe invoice X (annual)   Dr Clearing 600 / Cr Deferred revenue 600 + 12 releases
    Stripe invoice Y (monthly)  Dr Clearing  50 / Cr Deferred revenue 50 + release
    Stripe fee                  Dr Payment processing fees / Cr Clearing
    Bank payout (batch, net)    Dr Bank / Cr Clearing          <- never revenue
                                => Clearing nets to zero, books itemized per customer

Subledger-first: every Stripe object lands in the PROCESSOR SUBLEDGER
(books/processor_txns.jsonl + processor_payouts.jsonl, append-only, idempotent by
Stripe id) so the GL stays readable while the drill-down keeps every object.
Derived contracts are written to books/stripe_contracts_derived.json and captured
through the SAME five-step engine as any contract — one code path, fully chained.

A PAID Stripe invoice evidences all five IFRS 15.9 criteria (approved & committed,
rights and payment terms stated on the invoice, commercial substance, collection
already occurred). VAT/tax amounts are excluded from the price when Stripe itemizes
them; multi-currency parks for IAS 21.
"""
import json
import os
from datetime import datetime, timezone
from decimal import Decimal

ZERO = Decimal("0.00")
CENT = Decimal("0.01")


def _iso(epoch):
    return datetime.fromtimestamp(int(epoch), timezone.utc).date().isoformat() \
        if epoch else None


def _money(minor):
    return (Decimal(int(minor or 0)) * CENT).quantize(CENT)


class _Jsonl:
    """Append-only, id-idempotent store (tolerant loader — learned data, not books)."""

    def __init__(self, path, key="id"):
        self.path, self.key, self.by_id = path, key, {}
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        r = json.loads(line)
                        self.by_id[r[self.key]] = r
                    except Exception:
                        continue

    def upsert(self, rec):
        known = self.by_id.get(rec[self.key])
        if known == rec:
            return False
        self.by_id[rec[self.key]] = rec
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, default=str) + "\n")
        return True


def derive_contract_from_invoice(inv, fee_by_charge, customer_names):
    """One PAID Stripe invoice -> one IFRS 15 contract. The line period decides the
    satisfaction pattern: a real period earns over time (15.35(a)); no period means
    point in time at payment (15.38)."""
    lines = (inv.get("lines") or {}).get("data") or []
    period = (lines[0].get("period") or {}) if lines else {}
    start, end = _iso(period.get("start")), _iso(period.get("end"))
    paid_at = _iso((inv.get("status_transitions") or {}).get("paid_at")) \
        or _iso(inv.get("created"))
    tax = _money(inv.get("tax"))
    value = _money(inv.get("amount_paid")) - tax          # 15.47: amounts collected on
    customer = customer_names.get(inv.get("customer"), inv.get("customer_name") or
                                  inv.get("customer_email") or inv.get("customer") or "?")
    over_time = bool(start and end and end > start)
    ob = {"obligation_id": "PERIOD", "type": "subscription_period",
          "satisfaction_pattern": "over_time" if over_time else "point_in_time",
          "standalone_selling_price": value}
    if over_time:
        ob["start_date"], ob["end_date"] = start, end
    else:
        ob["satisfied_date"] = paid_at
    return {"contract_id": "stripe:" + inv["id"], "customer_id": str(customer)[:60],
            "contract_date": paid_at, "contract_value": value,
            "currency": (inv.get("currency") or "gbp").upper(),
            "settlement": "processor",
            "processor_fee": _money(fee_by_charge.get(inv.get("charge"), 0)),
            "approved": True, "rights_identifiable": True, "payment_terms": True,
            "commercial_substance": True, "collection_probable": True,
            "obligations": [ob],
            "source": "stripe_invoice"}


def derive_contract_from_charge(ch, fee_by_charge, customer_names):
    """A standalone paid charge (no invoice): a one-off point-in-time sale."""
    when = _iso(ch.get("created"))
    customer = customer_names.get(ch.get("customer"), ch.get("customer") or
                                  (ch.get("billing_details") or {}).get("name") or "card customer")
    value = _money(ch.get("amount_captured") or ch.get("amount"))
    return {"contract_id": "stripe:" + ch["id"], "customer_id": str(customer)[:60],
            "contract_date": when, "contract_value": value,
            "currency": (ch.get("currency") or "gbp").upper(),
            "settlement": "processor",
            "processor_fee": _money(fee_by_charge.get(ch["id"], 0)),
            "approved": True, "rights_identifiable": True, "payment_terms": True,
            "commercial_substance": True, "collection_probable": True,
            "obligations": [{"obligation_id": "SALE", "type": "one_off_sale",
                             "satisfaction_pattern": "point_in_time",
                             "satisfied_date": when,
                             "standalone_selling_price": value}],
            "source": "stripe_charge"}


def sync(pepper, client):
    """Pull -> subledger -> derive contracts -> capture through the live engine ->
    match payouts to bank lines. Idempotent end to end: re-syncing changes nothing."""
    bk = pepper._paths["books"]
    txns = _Jsonl(os.path.join(bk, "processor_txns.jsonl"))
    pouts = _Jsonl(os.path.join(bk, "processor_payouts.jsonl"))

    customer_names = {}
    for c in client.customers():
        customer_names[c["id"]] = c.get("name") or c.get("email") or c["id"]

    fee_by_charge, gbp_warn = {}, 0
    for bt in client.balance_transactions():
        if bt.get("type") in ("charge", "payment"):
            fee_by_charge[bt.get("source")] = bt.get("fee", 0)
        txns.upsert({"id": bt["id"], "object_type": "balance_transaction",
                     "source": bt.get("source"), "type": bt.get("type"),
                     "gross": str(_money(bt.get("amount"))),
                     "fee": str(_money(bt.get("fee"))),
                     "net": str(_money(bt.get("net"))),
                     "currency": bt.get("currency"), "created": _iso(bt.get("created"))})

    derived, invoiced_charges = [], set()
    for inv in client.invoices():
        if not inv.get("amount_paid"):
            continue
        if (inv.get("currency") or "gbp").lower() != "gbp":
            gbp_warn += 1
            continue                                    # parks for IAS 21 — never guessed
        invoiced_charges.add(inv.get("charge"))
        txns.upsert({"id": inv["id"], "object_type": "invoice",
                     "customer": inv.get("customer"), "charge": inv.get("charge"),
                     "amount_paid": str(_money(inv.get("amount_paid"))),
                     "tax": str(_money(inv.get("tax"))),
                     "created": _iso(inv.get("created"))})
        derived.append(derive_contract_from_invoice(inv, fee_by_charge, customer_names))
    for ch in client.charges():
        if not ch.get("paid") or ch.get("refunded") or ch.get("invoice") \
                or ch["id"] in invoiced_charges:
            continue
        if (ch.get("currency") or "gbp").lower() != "gbp":
            gbp_warn += 1
            continue
        txns.upsert({"id": ch["id"], "object_type": "charge",
                     "customer": ch.get("customer"),
                     "amount": str(_money(ch.get("amount_captured") or ch.get("amount"))),
                     "created": _iso(ch.get("created"))})
        derived.append(derive_contract_from_charge(ch, fee_by_charge, customer_names))

    captured = {"captured": 0, "halted": 0, "duplicate": 0}
    if derived:
        cpath = os.path.join(bk, "stripe_contracts_derived.json")
        with open(cpath, "w", encoding="utf-8") as fh:
            json.dump(derived, fh, indent=1, default=str)
        captured = pepper.capture_contracts(cpath)      # the SAME five-step engine

    # payouts: record composition + match the bank side (the batch meets its itemization)
    bank_events = [(ev.get("bank_id"), ev.get("date"), Decimal(str(ev.get("amount", "0"))))
                   for ev in pepper.events_log.records() or []
                   if ev.get("event") in ("REVENUE_PAYOUT", "UNKNOWN") and ev.get("bank_id")]
    matched = in_transit = 0
    for po in client.payouts():
        net = _money(po.get("amount"))
        arrival = _iso(po.get("arrival_date"))
        hit = next((b for b, d, a in bank_events
                    if a == net and d and arrival
                    and abs((datetime.fromisoformat(d)
                             - datetime.fromisoformat(arrival)).days) <= 3), None)
        rec = {"id": po["id"], "amount": str(net), "arrival_date": arrival,
               "status": po.get("status"),
               "matched_bank_id": hit,
               "reconciliation_status": "matched" if hit else "in_transit"}
        pouts.upsert(rec)
        matched += 1 if hit else 0
        in_transit += 0 if hit else 1

    return {"api_calls": client.calls, "customers": len(customer_names),
            "processor_txns": len(txns.by_id), "contracts_derived": len(derived),
            **captured, "payouts_matched": matched, "payouts_in_transit": in_transit,
            "non_gbp_parked": gbp_warn,
            "clearing_balance": str(pepper.ledger.balance("Processor clearing"))}
