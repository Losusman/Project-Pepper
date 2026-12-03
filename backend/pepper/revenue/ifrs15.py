"""IFRS 15 — the Revenue Contract Engine (word-for-word knowledge in
the_mind/principles/ifrs15/; this module is the deterministic executor).

Founder's ruling: the five-step model runs on CUSTOMER CONTRACTS and revenue
events — never blindly on bank credits. A bank credit is a settlement fact; the
CONTRACT is where revenue truth lives.

    contract captured -> SCOPE GATE (15.5) -> CONTRACT CRITERIA (15.9, all five or
    HALT) -> PERFORMANCE OBLIGATIONS (15.22) -> TRANSACTION PRICE (15.47, VAT out,
    processor fee is an EXPENSE not a price reduction) -> ALLOCATION (15.73-75,
    relative SSP) -> RECOGNITION PLAN (15.31/35/38: over time or point in time)

Cash is never revenue by itself:
    cash before performance  -> Dr Bank/Clearing  / Cr Deferred revenue   (15.106,
                                named per 15.109)  + scheduled releases
    performance before cash  -> Dr Trade receivables / Cr Revenue         (15.108)
    processor batch          -> Dr Processor clearing gross / Cr Revenue|Deferred,
                                Dr Payment processing fees / Cr Clearing (fee),
                                payout settles: Dr Bank / Cr Clearing

The recognition schedule reuses the Temporal Register: releases post at close with
everything else, under the same chains and invariants.
"""
from .. import serial as sz
import json
import os
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

ZERO = Decimal("0.00")

# events that can NEVER be IFRS 15 revenue (scope gate, IFRS15.5 file)
OUT_OF_SCOPE_EVENTS = {
    "INTEREST_EARNED": "IFRS 9 (financial instrument income)",
    "INTEREST_CHARGED": "IFRS 9", "OVERDRAFT_INTEREST": "IFRS 9",
    "OWNER_CONTRIBUTION": "IAS 32 (equity)", "LOAN_REPAYMENT": "IFRS 9",
    "INTERNAL_TRANSFER": "own funds", "SAVINGS_ROUNDUP": "own funds",
    "FX_CONVERSION": "IAS 21", "CASH_DEPOSIT": "asset relocation",
    "ATM_WITHDRAWAL": "asset relocation", "FEE_REVERSAL": "cost recovery",
    "PERSON_RECEIPT": "unproven counterparty",
}
CRITERIA = ("approved", "rights_identifiable", "payment_terms",
            "commercial_substance", "collection_probable")


def money(x):
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def scope_gate(event_name=None, counterparty_kind=None):
    """(in_scope, why). IFRS 15 needs a CUSTOMER buying the entity's ordinary
    output — everything else routes to its own standard."""
    if event_name in OUT_OF_SCOPE_EVENTS:
        return False, "%s -> %s" % (event_name, OUT_OF_SCOPE_EVENTS[event_name])
    if counterparty_kind == "individual_unknown":
        return False, "counterparty not evidenced as a customer"
    return True, "contract with a customer (IFRS 15.5/9)"


def check_contract(c):
    """IFRS 15.9: ALL five criteria or the contract is not accounted for. Missing
    facts HALT with the exact question — the engine never assumes a criterion."""
    missing = [k for k in CRITERIA if not c.get(k)]
    return (not missing), missing


def allocate(price, obligations):
    """IFRS 15.73-75: relative stand-alone selling price; final obligation absorbs
    the rounding remainder so the allocation always sums exactly."""
    price = money(price)
    if len(obligations) == 1:
        return [price]                                 # 15.75: single PO, no allocation
    ssps = [money(o.get("standalone_selling_price", 0)) for o in obligations]
    total_ssp = sum(ssps, ZERO)
    if total_ssp <= 0:
        raise ValueError("multi-obligation contract needs standalone selling prices (IFRS 15.74)")
    out, running = [], ZERO
    for i, s in enumerate(ssps):
        amt = money(price * s / total_ssp) if i < len(ssps) - 1 else money(price - running)
        running += amt
        out.append(amt)
    return out


def _time_elapsed(start, end, amount):
    """[(month-end, amount)] - an over-time obligation measured by TIME ELAPSED, by day
    (IFRS 15.39-41: an output method that depicts the transfer of the service).

    The first version split the price equally over the calendar months the period
    TOUCHED. A year from 15 January touches thirteen months, so each got 1/13 and January
    got a full share for seventeen days of service - every January plan carried 3/13 of
    its year by 31 March, whatever day it began. Dot.Com released $276k on annual plans
    in Q1 against $211k earned by day.

    Each month gets amount x (days of service falling in that month / days in the whole
    period), the last month taking the rounding so the schedule sums to the price. A
    period with no length is satisfied on its start date."""
    d0, d1 = date.fromisoformat(start), date.fromisoformat(end)
    # AN END STATED INCLUSIVELY. "1 Jul to 30 Jun" and "1 Jul to 31 Jul" include their
    # last day; "15 Jan to 15 Jan" (an anniversary, as a processor states it) does not.
    # An end that is the day BEFORE an anniversary of the start is read as inclusive,
    # so neither convention loses or gains a day of service.
    if d1 > d0 and (d1 + timedelta(days=1)).day == d0.day:
        d1 = d1 + timedelta(days=1)
    days = (d1 - d0).days
    amount = money(amount)
    if days <= 0:
        return [(start, amount)]
    out, running, cur = [], ZERO, d0
    while cur < d1:
        nxt = (date(cur.year + (cur.month == 12), cur.month % 12 + 1, 1))
        stop = min(nxt, d1)
        month_end = (nxt - timedelta(days=1)).isoformat()
        share = money(amount * Decimal((stop - cur).days) / Decimal(days))
        out.append([month_end, share])
        running += share
        cur = stop
    out[-1][1] = money(out[-1][1] + amount - running)
    return [(d, a) for d, a in out]


def _months_between(start, end):
    y0, m0 = int(start[:4]), int(start[5:7])
    y1, m1 = int(end[:4]), int(end[5:7])
    return max(1, (y1 - y0) * 12 + (m1 - m0) + 1)


def recognition_plan(contract):
    """Steps 2-5 in one pass: obligations -> price -> allocation -> per-obligation
    schedule. Returns {ok, missing/ask} or {ok, allocations, plan[]} where each plan
    row is {obligation, amount, pattern, schedule: [(date, amount)...], citation}."""
    ok, missing = check_contract(contract)
    if not ok:
        return {"ok": False, "missing": missing,
                "ask": "IFRS 15.9 criteria unmet: " + ", ".join(missing)}
    obligations = contract.get("obligations") or [
        {"obligation_id": "PO-1", "type": contract.get("type", "service"),
         "satisfaction_pattern": contract.get("satisfaction_pattern", "over_time"),
         "start_date": contract.get("start_date", contract.get("contract_date")),
         "end_date": contract.get("end_date", contract.get("contract_date")),
         "standalone_selling_price": contract.get("contract_value")}]
    price = money(contract.get("contract_value", 0))   # 15.47: entitled consideration;
    fee = money(contract.get("processor_fee", 0))      # a processor fee NEVER reduces it
    amounts = allocate(price, obligations)
    plan = []
    for ob, amt in zip(obligations, amounts):
        pattern = ob.get("satisfaction_pattern", "over_time")
        if pattern == "on_consumption":
            # CASH BEFORE PERFORMANCE — IFRS 15.106. A prepaid credit top-up satisfies
            # nothing: the customer has paid and the entity has done no work, so the whole
            # amount is a contract liability and NONE of it is revenue yet. Release comes
            # from the consumption events, which arrive as their own charges.
            #
            # An EMPTY schedule is the point. `_post_contract` defers anything that is not
            # point-in-time and drives releases off the schedule, so no schedule means the
            # liability is raised and nothing is ever released by the calendar — which is
            # correct, because time does not consume credit; use does.
            #
            # Without this, `prepaid` fell through to "no period, therefore satisfied on the
            # charge date" and 26,971 top-ups worth 7,656,412 booked as revenue the moment
            # the cash arrived. The corpus says it plainly: "Top-ups are a contract
            # liability, not revenue. Cash received in the period is substantially larger
            # than revenue earned."
            sched = []
            cite = "IFRS 15.106"
        elif pattern == "point_in_time":
            when = ob.get("satisfied_date") or ob.get("end_date") or contract["contract_date"]
            sched = [(when[:10], amt)]
            cite = "IFRS 15.38/31"
        else:
            start = (ob.get("start_date") or contract["contract_date"])[:10]
            end = (ob.get("end_date") or start)[:10]
            sched = _time_elapsed(start, end, amt)
            cite = "IFRS 15.35(a)/39-41 (time elapsed, by day)"
        plan.append({"obligation": ob.get("obligation_id", "PO-1"), "amount": amt,
                     "pattern": pattern, "schedule": sched, "citation": cite})
    return {"ok": True, "price": price, "fee": fee, "allocations": amounts, "plan": plan}


class ContractRegistry:
    """The revenue subledger's spine: every customer contract, its obligations and
    its state — fed by invoices, Stripe reports, manual capture; never by bank
    descriptions alone."""

    def __init__(self, path):
        self.path = path
        self.by_id = {}
        self._dirty = 0
        if path and os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                self.by_id = json.load(fh)

    #: Contracts added between flushes. The registry is written WHOLE, so writing it on
    #: every add is quadratic: at 13,000 contracts the file is 8.6 MB and each new
    #: contract rewrote all 8.6 MB of it.
    #:
    #: A real run made this unmissable. Close Router's PROCESSOR sheet holds 43,293
    #: charges and each becomes a contract. The derivation started at 2.6/sec, was 1.9/sec
    #: on average by the first hour, and had fallen to 0.12/sec by 13,300 — a 20x collapse,
    #: with roughly 56 GB written to disk to store 8.6 MB of data. Left alone, the entity
    #: would have taken some 69 hours, and five of them a week.
    #:
    #: Flushed every `SAVE_EVERY` and at the end of every batch. The bound on loss is
    #: therefore SAVE_EVERY contracts, and it is not a loss of record: `decisions.jsonl`
    #: is append-only and hash-chained, and carries the contract behind every posting.
    SAVE_EVERY = 500

    def add(self, contract):
        cid = contract["contract_id"]
        if cid in self.by_id:
            return self.by_id[cid], False              # idempotent capture
        self.by_id[cid] = contract
        self._dirty += 1
        if self._dirty >= self.SAVE_EVERY:
            self.flush()
        return contract, True

    def flush(self):
        """Write the registry if anything has changed since the last write. Called at the
        end of every ingest batch and every close, so a period never ends unsaved."""
        if self._dirty:
            self._save()
            self._dirty = 0

    def _save(self):
        if self.path:
            sz.write_json(self.path, self.by_id, indent=1, default=str)
