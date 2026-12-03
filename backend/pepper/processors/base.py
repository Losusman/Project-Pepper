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

from . import matching as pmatch
from ..ledger import fx

ZERO = Decimal("0.00")


def _d(v):
    return Decimal(str(v if v not in (None, "") else 0))


def _m(v):
    return fx._m(v)

#: WHICH CLEARING ACCOUNT A PROCESSOR'S MONEY SITS IN — decided HERE and nowhere else.
#:
#: Both halves of a payout have to name the same account or the money splits in two. The
#: charge side posts Dr <clearing> when the sale is captured; the bank side credits
#: <clearing> when the payout lands. If the two disagree, the payout finds an empty
#: account, settles nothing, and the remainder is deferred as cash-before-performance —
#: which is the correct rule applied to a bookkeeping error.
#:
#: That is exactly what happened. The pipeline settled PayPal payouts against "PayPal
#: clearing" (right: one clearing per processor keeps a reconciliation gap attributable)
#: while the workbook driver posted EVERY processor's charges to "Processor clearing".
#: At Close Router that left 212,690.78 sitting in Processor clearing as a debit the
#: processor supposedly still owed, and an identical 212,690.78 credited to Deferred
#: revenue — a contract liability for performance that had already been delivered and
#: paid for. It blocked the close on "Register deferred release == GL Deferred revenue",
#: since no schedule ever released it.
#:
#: One map, imported by the orchestrator and by every driver, so the two sides cannot
#: drift again. A processor absent from it clears through the default.
CLEARING_BY_PROVIDER = {"paypal": "PayPal clearing"}
DEFAULT_CLEARING = "Processor clearing"


def clearing_for(processor):
    """-> the clearing account for a processor name, matched on the name it prints.

    Substring, not equality, because the same processor arrives spelled several ways:
    "PayPal", "paypal", "PAYPAL PPWDL 6958988273" on a bank narrative. Every account
    this can return must exist in the orchestrator's account-type map."""
    p = str(processor or "").lower()
    for key, account in CLEARING_BY_PROVIDER.items():
        if key in p:
            return account
    return DEFAULT_CLEARING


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
    # CASH BEFORE PERFORMANCE outranks the period test. A prepaid top-up has no period AND
    # is not satisfied — the driver says so explicitly, because "no period" alone reads as
    # "satisfied today" and that is how 26,971 top-ups became revenue on the day they were
    # paid (IFRS 15.106: a contract liability until the credit is consumed).
    prepaid = sale.get("satisfaction") == "on_consumption"
    over_time = bool(not prepaid and sale.get("period_start") and sale.get("period_end")
                     and sale["period_end"] > sale["period_start"])
    ob = {"obligation_id": "CREDIT" if prepaid else ("PERIOD" if over_time else "SALE"),
          "type": ("prepaid_credit" if prepaid else
                   "subscription_period" if over_time else "one_off_sale"),
          "satisfaction_pattern": ("on_consumption" if prepaid else
                                   "over_time" if over_time else "point_in_time"),
          "standalone_selling_price": sale["gross"]}
    if over_time:
        ob["start_date"], ob["end_date"] = sale["period_start"], sale["period_end"]
    elif not prepaid:
        ob["satisfied_date"] = sale["date"]
    return {"contract_id": sale["id"], "customer_id": str(sale.get("customer", "?"))[:60],
            "contract_date": sale["date"], "contract_value": sale["gross"],
            "currency": sale.get("currency", "GBP"), "settlement": "processor",
            # PER SALE where the driver knows the processor, per DRIVER otherwise. A live
            # connection serves one processor and answers with `driver.clearing_account`;
            # the corpus driver reads one sheet carrying four of them, and only the row
            # knows which. Same account the payout will settle either way — see
            # CLEARING_BY_PROVIDER.
            "clearing_account": sale.get("clearing_account") or clearing_account,
            "processor_fee": sale.get("fee", ZERO),
            # translated at the sale's date: the original amounts and the rate's source
            "fx": sale.get("fx"),
            "approved": True, "rights_identifiable": True, "payment_terms": True,
            "commercial_substance": True, "collection_probable": True,
            "obligations": [ob], "source": processor}


def _translate(pepper, sale, ccy, fcur):
    """A foreign-currency sale, in place, at the spot rate on its date (IAS 21.21 / s30.7).

    The gross and fee become functional amounts, the original amounts ride along as
    `fx` (the audit trail, and the units the processor now owes - Pepper's shadow of
    them, shadow.py). -> False when
    there is no rate for the day: the line is held and the rate asked for, never guessed."""
    try:
        rate, source = pepper.rates.get(ccy + fcur, sale.get("date"))
    except fx.MissingRate as exc:
        pepper._todo("fx_rate", ccy + fcur,
                     "Declare the %s to %s exchange rate for the dates listed. Processor "
                     "sales in %s are held until it is known (IAS 21.21): %s"
                     % (ccy, fcur, ccy, str(exc)[:120]),
                     amount=abs(_d(sale.get("gross"))), when=sale.get("date"))
        return False
    gross, fee = _d(sale.get("gross")), _d(sale.get("fee"))
    sale["fx"] = {"currency": ccy, "gross": str(gross), "fee": str(fee),
                  "rate": str(rate), "source": source}
    sale["gross"], sale["fee"] = _m(gross * rate), _m(fee * rate)
    sale["currency"] = fcur
    return True


def _processor_of(sale, default):
    """The processor that printed a sale - the charge row knows, the driver may not."""
    for row in sale.get("_raw_rows") or []:
        if row.get("processor"):
            return str(row["processor"])
    cl = str(sale.get("clearing_account") or "")
    return "PayPal" if "PayPal" in cl else (default if default != "workbook" else "Stripe")


def sync(pepper, driver):
    """Pull -> subledger -> derive -> capture through the LIVE engine. One code path for
    every processor.

    RECONCILIATION IS NOT HERE ANY MORE, and that was the whole bug.

    The charges must be captured BEFORE the bank feed is read — that ordering is the
    accounting, because a payout row arriving first is just money and would credit Revenue
    in full instead of settling clearing. But payout-to-bank matching was in this same
    function, so it ran when the engine had read ZERO bank rows. Every payout was compared
    against an empty candidate list and reported `in_transit`, forever, on every run: 45 of
    45 at Mee Dee. The reconciliation never failed to find a match — it never had anything
    to look at.

    So the payouts are recorded here as PENDING and `reconcile_payouts` runs after ingest."""
    bk = pepper._paths["books"]
    txns = _Jsonl(os.path.join(bk, "processor_txns.jsonl"))
    pouts = _Jsonl(os.path.join(bk, "processor_payouts.jsonl"))
    clearing = getattr(driver, "clearing_account", "Processor clearing")
    fcur = pepper.cfg.functional_currency.upper()

    for row in getattr(driver, "raw_rows", lambda: [])():
        row.setdefault("processor", driver.name)
        txns.upsert(row)
    derived, parked_fx, refunds, candidates = [], 0, [], []
    for sale in driver.sales():
        proc = _processor_of(sale, driver.name)        # before the raw rows are popped
        for row in sale.pop("_raw_rows", []):
            row.setdefault("processor", driver.name)
            txns.upsert(row)
        ccy = (sale.get("currency") or fcur).upper()
        if ccy != fcur and not _translate(pepper, sale, ccy, fcur):
            parked_fx += 1                              # no rate: held, never guessed
            continue
        if sale.get("satisfaction") == "refund":
            # IFRS 15.55: a liability to give consideration back, not a negative contract
            refunds.append(dict(sale, processor=proc))
            continue
        candidates.append(sale)
    # PRINCIPAL OR AGENT (IFRS 15.B34-B38), per product line - agency.py. Lines sold for
    # another party are owed to it; only the rest are the entity's contracts.
    agent = (pepper.agency_products(candidates)
             if hasattr(pepper, "agency_products") else set())
    agency_sales = [s for s in candidates if str(s.get("product") or "").lower() in agent]
    for sale in candidates:
        if str(sale.get("product") or "").lower() not in agent:
            derived.append(derive_contract(sale, driver.name, clearing))
    agency_out = (pepper.capture_agency_sales(agency_sales, "Stripe"
                                              if driver.name == "workbook" else driver.name,
                                              clearing)
                  if agency_sales else {})
    refunded = (pepper.capture_refunds(refunds, refunds[0]["processor"])
                if refunds and hasattr(pepper, "capture_refunds") else {})

    captured = {"captured": 0, "halted": 0, "duplicate": 0}
    if derived:
        cpath = os.path.join(bk, "%s_contracts_derived.json" % driver.name)
        with open(cpath, "w", encoding="utf-8") as fh:
            json.dump(derived, fh, indent=1, default=str)
        captured = pepper.capture_contracts(cpath)

    # CONVERSIONS INSIDE THE PROCESSOR, after the sales they convert are captured: euros a
    # processor turned into sterling (or dollars) before paying out. Only a statement can
    # say so - the bank sees the sterling payout and nothing else. A driver without them
    # (a live API, the charge-level corpora) simply has none.
    converted = []
    if hasattr(pepper, "processor_conversion"):
        for conv in getattr(driver, "conversions", lambda: [])():
            res = pepper.processor_conversion(
                conv, conv.get("clearing_account") or clearing_for(conv.get("processor")))
            if res:
                converted.append(res)

    # RECORDED, NOT YET RECONCILED. A payout the engine has heard of but not yet placed
    # is `pending` — a fourth state, distinct from the three `reconcile_payouts` assigns,
    # so a run that never reconciles cannot read as a run where nothing matched.
    npay = 0
    for po in driver.payouts():
        npay += 1
        pouts.upsert({"id": po.get("id"), "processor": driver.name,
                      "amount": str(po.get("amount")), "arrival_date": po.get("arrival_date"),
                      "status": po.get("status"), "matched_bank_id": None,
                      "reconciliation_status": "pending"})

    # EVERY CLEARING ACCOUNT THIS SYNC TOUCHED, not just the driver's default one. A
    # driver serving four processors clears through more than one, and reporting a single
    # balance named the one account the charges may not even have used.
    used = sorted({c.get("clearing_account") or clearing for c in derived}) or [clearing]
    out = {"processor": driver.name, "api_calls": getattr(driver, "calls", 0),
           "processor_txns": len(txns.by_id), "contracts_derived": len(derived),
           **captured, "payouts_pending": npay, "refunds": refunded,
           "conversions": len(converted),
           "agency": agency_out,
           "non_functional_currency_parked": parked_fx,
           "clearing_balance": str(pepper.ledger.balance(clearing)),
           "clearing_balances": dict((a, str(pepper.ledger.balance(a))) for a in used)}
    return out


def reconcile_payouts(pepper, driver):
    """Place each payout on a bank row — AFTER the feed has been ingested.

    A Stripe statement and a bank statement share no reference, and the bank line is a net
    bundle of many customers' charges, so the join is inferred from a date and an amount by
    `matching.py`. Everything about how that inference is made, and what it refuses to do,
    is documented there."""
    pouts = _Jsonl(os.path.join(pepper._paths["books"], "processor_payouts.jsonl"))
    # EVERY INFLOW THE FEED CARRIED, not the ones already believed to be payouts.
    #
    # The predecessor searched only rows classified REVENUE_PAYOUT or UNKNOWN, so a payout
    # misrouted to Selling and distribution was not in the candidate set at all and reported
    # as in-transit forever: a CLASSIFICATION error became an invisible RECONCILIATION miss.
    # What the engine currently believes a row to be is not evidence about which bank row a
    # payout landed on, and must not narrow the search.
    #
    # Rows settled before the event chain — own-account transfers, lender statements, lease
    # payments — are not here. None of them is a processor payout, and saying so is better
    # than a filter that silently decides the same thing.
    bank_rows = [{"id": ev.get("bank_id"), "date": ev.get("date"),
                  "amount": Decimal(str(ev.get("amount", "0") or 0)),
                  # the narrative, because a bank often writes the processor's own payout
                  # reference into it and that beats any inference from a date and an amount
                  "description": ev.get("desc") or ""}
                 for ev in pepper.events_log.records() or [] if ev.get("bank_id")]
    horizon = max([r["date"] for r in bank_rows if r["date"]] or [""])
    payouts = list(driver.payouts())
    results = pmatch.match(payouts, bank_rows, as_of=horizon)
    counts = {"matched": 0, "in_transit": 0, "unmatched": 0, "ambiguous": 0}
    byid = dict((p.get("id"), p) for p in payouts)
    for r in results:
        po = byid.get(r["payout_id"], {})
        counts[r["status"]] = counts.get(r["status"], 0) + 1
        pouts.upsert({"id": po.get("id"), "processor": driver.name,
                      "amount": str(po.get("amount")), "arrival_date": po.get("arrival_date"),
                      "status": po.get("status"),
                      "matched_bank_id": r.get("matched_bank_id"),
                      "reconciliation_status": r["status"],
                      # WHY, not just whether. A match is an inference from a date and an
                      # amount, and an inference whose grounds are not recorded cannot be
                      # audited or argued with.
                      "match_evidence": r.get("evidence"),
                      "candidates": r.get("candidates"),
                      "ask": r.get("ask")})
    matched, in_transit = counts["matched"], counts["in_transit"]

    out = {"processor": driver.name, "bank_rows_considered": len(bank_rows),
           "payouts_matched": counts["matched"], "payouts_in_transit": counts["in_transit"],
           "payouts_unmatched": counts["unmatched"],
           "payouts_ambiguous": counts["ambiguous"],
           "clearing_balance": str(pepper.ledger.balance(
               getattr(driver, "clearing_account", "Processor clearing")))}
    # THE ENGINE DOES NOT SCORE ITSELF. Whether these matches are RIGHT is a question only
    # the corpus can answer, and the corpus's row ids are not the engine's — so scoring here
    # compared two different id spaces and reported 0% on 14 matches that may well have been
    # correct. `matching.score` lives in the rig, which owns the join, and the engine never
    # sees an answer key. Anything else is the test data teaching production.
    return out
