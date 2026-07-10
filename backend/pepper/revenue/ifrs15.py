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
        if pattern == "point_in_time":
            when = ob.get("satisfied_date") or ob.get("end_date") or contract["contract_date"]
            sched = [(when[:10], amt)]
            cite = "IFRS 15.38/31"
        else:
            start = (ob.get("start_date") or contract["contract_date"])[:10]
            end = (ob.get("end_date") or start)[:10]
            n = _months_between(start, end)
            per, running, sched = money(amt / n), ZERO, []
            y, m = int(start[:4]), int(start[5:7])
            for i in range(n):
                a = per if i < n - 1 else money(amt - running)
                running += a
                sched.append(("%04d-%02d-28" % (y, m), a))
                m += 1
                if m > 12:
                    m, y = 1, y + 1
            cite = "IFRS 15.35(a)/31"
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
        if path and os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                self.by_id = json.load(fh)

    def add(self, contract):
        cid = contract["contract_id"]
        if cid in self.by_id:
            return self.by_id[cid], False              # idempotent capture
        self.by_id[cid] = contract
        self._save()
        return contract, True

    def _save(self):
        if self.path:
            with open(self.path, "w", encoding="utf-8") as fh:
                json.dump(self.by_id, fh, indent=1, default=str)
