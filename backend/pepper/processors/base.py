"""The processor abstraction — a new payment processor is a DRIVER, not a rewrite.

Exactly the bank-dialect philosophy applied to processors: the sync engine below is
the ONLY accounting path (subledger-first, contracts through the five-step engine,
payout-to-bank matching), and each provider ships a driver that normalizes its
objects into two streams:

    sales():   {"id": "<proc>:<objid>", "customer": str, "gross": Decimal,
                "fee": Decimal, "currency": "GBP", "date": iso,
                "period_start": iso|None, "period_end": iso|None,
                "_raw_rows": [subledger drill-down rows]}
    payouts(): {"id", "amount": Decimal, "arrival_date": iso, "status"}

A period makes the obligation over-time (IFRS 15.35(a)); none makes it point-in-time
(15.38) — and if the processor cannot see periods (PayPal), the email-in triangle
corroborates them later. Non-functional-currency items PARK for IAS 21, never
guessed. Everything is idempotent by object id, so webhooks, re-syncs and crashes
are all harmless."""
import json
import os
from datetime import datetime
from decimal import Decimal

ZERO = Decimal("0.00")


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


def derive_contract(sale, processor, clearing_account):
    """One normalized sale -> one IFRS 15 contract for the five-step engine. A paid
    processor sale evidences the 15.9 criteria; the period decides the pattern."""
    over_time = bool(sale.get("period_start") and sale.get("period_end")
                     and sale["period_end"] > sale["period_start"])
    ob = {"obligation_id": "PERIOD" if over_time else "SALE",
          "type": "subscription_period" if over_time else "one_off_sale",
          "satisfaction_pattern": "over_time" if over_time else "point_in_time",
          "standalone_selling_price": sale["gross"]}
    if over_time:
        ob["start_date"], ob["end_date"] = sale["period_start"], sale["period_end"]
    else:
        ob["satisfied_date"] = sale["date"]
    return {"contract_id": sale["id"], "customer_id": str(sale.get("customer", "?"))[:60],
            "contract_date": sale["date"], "contract_value": sale["gross"],
            "currency": sale.get("currency", "GBP"), "settlement": "processor",
            "clearing_account": clearing_account,
            "processor_fee": sale.get("fee", ZERO),
            "approved": True, "rights_identifiable": True, "payment_terms": True,
            "commercial_substance": True, "collection_probable": True,
            "obligations": [ob], "source": processor}


def sync(pepper, driver):
    """Pull -> subledger -> derive -> capture through the LIVE engine -> match payouts
    to bank lines. One code path for every processor."""
    bk = pepper._paths["books"]
    txns = _Jsonl(os.path.join(bk, "processor_txns.jsonl"))
    pouts = _Jsonl(os.path.join(bk, "processor_payouts.jsonl"))
    clearing = getattr(driver, "clearing_account", "Processor clearing")
    fcur = pepper.cfg.functional_currency.upper()

    for row in getattr(driver, "raw_rows", lambda: [])():
        row.setdefault("processor", driver.name)
        txns.upsert(row)
    derived, parked_fx = [], 0
    for sale in driver.sales():
        for row in sale.pop("_raw_rows", []):
            row.setdefault("processor", driver.name)
            txns.upsert(row)
        if (sale.get("currency") or fcur).upper() != fcur:
            parked_fx += 1                              # IAS 21 pending — never guessed
            continue
        derived.append(derive_contract(sale, driver.name, clearing))

    captured = {"captured": 0, "halted": 0, "duplicate": 0}
    if derived:
        cpath = os.path.join(bk, "%s_contracts_derived.json" % driver.name)
        with open(cpath, "w", encoding="utf-8") as fh:
            json.dump(derived, fh, indent=1, default=str)
        captured = pepper.capture_contracts(cpath)

    bank_events = [(ev.get("bank_id"), ev.get("date"), Decimal(str(ev.get("amount", "0"))))
                   for ev in pepper.events_log.records() or []
                   if ev.get("event") in ("REVENUE_PAYOUT", "UNKNOWN") and ev.get("bank_id")]
    matched = in_transit = 0
    for po in driver.payouts():
        hit = next((b for b, d, a in bank_events
                    if a == po["amount"] and d and po.get("arrival_date")
                    and abs((datetime.fromisoformat(d)
                             - datetime.fromisoformat(po["arrival_date"])).days) <= 3),
                   None)
        pouts.upsert({"id": po["id"], "processor": driver.name,
                      "amount": str(po["amount"]), "arrival_date": po.get("arrival_date"),
                      "status": po.get("status"), "matched_bank_id": hit,
                      "reconciliation_status": "matched" if hit else "in_transit"})
        matched += 1 if hit else 0
        in_transit += 0 if hit else 1

    return {"processor": driver.name, "api_calls": getattr(driver, "calls", 0),
            "processor_txns": len(txns.by_id), "contracts_derived": len(derived),
            **captured, "payouts_matched": matched, "payouts_in_transit": in_transit,
            "non_functional_currency_parked": parked_fx,
            "clearing_balance": str(pepper.ledger.balance(clearing))}
