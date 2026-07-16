"""The corroboration triangle — three independent witnesses to one revenue event.

    email invoice  <->  processor record  <->  bank settlement

Each source alone is a CLAIM; together they are PROOF. The matcher walks the three
stores and upgrades evidence deterministically:

    an OPEN email draft (halted as material) whose amount+date matches a processor
    transaction  ->  AUTO-CAPTURED, tier CORROBORATED (two witnesses agree — the
    founder's queue empties itself)

    a captured email contract whose processor twin appears  ->  CORROBORATED

    a contract whose receivable the bank has SETTLED  ->  PROVEN (all three)

    a processor point-in-time contract (PayPal sees no periods) whose matching email
    shows a service PERIOD  ->  reported as a recognition-upgrade candidate (the
    founder rules; the engine never silently reposts recognition)

Every tier change is appended to the EVENT CHAIN (the perception spine), so the
audit trail reads: claimed, corroborated, proven — by whom, when, on what basis.
Matching is strict: equal amount, dates within 5 days, and customer-token overlap
unless a side has no customer at all. No fuzzy scores, no percentages — tiers.
"""
import json
import os
from datetime import datetime
from decimal import Decimal

from ..ingestion import email_in

WINDOW_DAYS = 5


def _amount(row):
    for k in ("amount_paid", "amount", "gross", "total"):
        v = row.get(k)
        if v not in (None, ""):
            try:
                return Decimal(str(v))
            except Exception:
                continue
    return None


def _tokens(s):
    return {w for w in str(s or "").lower().replace(",", " ").split() if len(w) > 2}


def _near(d1, d2, days=WINDOW_DAYS):
    try:
        return abs((datetime.fromisoformat(str(d1)[:10])
                    - datetime.fromisoformat(str(d2)[:10])).days) <= days
    except Exception:
        return False


def _customer_ok(a, b):
    ta, tb = _tokens(a), _tokens(b)
    return not ta or not tb or bool(ta & tb)


def _processor_rows(pepper):
    path = os.path.join(pepper._paths["books"], "processor_txns.jsonl")
    rows = []
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                if r.get("object_type") in ("invoice", "charge", "transaction") \
                        and _amount(r) is not None:
                    rows.append(r)
    return rows


def _upgrade(pepper, contract_id, tier, basis):
    c = pepper.contracts.by_id.get(contract_id)
    if not c or c.get("evidence_tier") == tier:
        return False
    order = ("INFERRED", "CORROBORATED", "PROVEN")
    if c.get("evidence_tier") in order and order.index(c.get("evidence_tier", "INFERRED")) \
            >= order.index(tier):
        return False                                    # never downgrade
    c["evidence_tier"] = tier
    pepper.contracts._save()
    pepper.events_log.append({"event": "EVIDENCE_UPGRADED", "contract": contract_id,
                              "tier": tier, "basis": basis})
    return True


def match(pepper):
    """Run the triangle. Returns the report; mutates only through the same chained,
    idempotent paths as everything else."""
    proc = _processor_rows(pepper)
    report = {"auto_captured": [], "corroborated": [], "proven": [],
              "period_upgrade_candidates": [], "unmatched_drafts": []}

    # 1. open drafts: two witnesses -> capture without waiting for the founder
    for did, d in email_in.load_drafts(pepper).items():
        if d.get("state") != "open":
            continue
        f = d.get("facts", {})
        amt, when = _amount(f), f.get("invoice_date")
        hit = next((r for r in proc if _amount(r) == amt and _near(r.get("created"), when)
                    and _customer_ok(f.get("customer"), r.get("customer"))), None) \
            if amt is not None else None
        if hit is None:
            report["unmatched_drafts"].append(did)
            continue
        d["evidence_tier"] = "CORROBORATED"
        r = email_in.capture_draft(pepper, d, source="email+processor")
        if r.get("ok"):
            d["state"] = "captured"
            email_in._save_draft(pepper._paths["books"], d)
            pepper.halts.pop(did, None)
            pepper._save("halts", pepper.halts)
            pepper.events_log.append({"event": "EVIDENCE_UPGRADED", "draft": did,
                                      "tier": "CORROBORATED",
                                      "basis": "processor:" + hit.get("id", "?")})
            report["auto_captured"].append(did)

    # 2. captured contracts: corroborate against processors, prove against the bank
    settled = {i.invoice_no for i in pepper.sub.items
               if i.entry_type == "RECEIVABLE" and i.status == "CLOSED"}
    for cid, c in list(pepper.contracts.by_id.items()):
        src = str(c.get("source", ""))
        tier = c.get("evidence_tier")
        if src.startswith("email") and tier == "INFERRED":
            amt = _amount({"total": c.get("contract_value")})
            hit = next((r for r in proc if _amount(r) == amt
                        and _near(r.get("created"), c.get("contract_date"))
                        and _customer_ok(c.get("customer_id"), r.get("customer"))), None)
            if hit is not None and _upgrade(pepper, cid, "CORROBORATED",
                                            "processor:" + hit.get("id", "?")):
                report["corroborated"].append(cid)
        if any(inv.startswith(cid + "-") for inv in settled):
            if _upgrade(pepper, cid, "PROVEN", "bank settlement"):
                report["proven"].append(cid)
        # PayPal cannot see periods: an email twin that CAN is a recognition upgrade
        if src in ("paypal",) and c.get("obligations", [{}])[0] \
                .get("satisfaction_pattern") == "point_in_time":
            amt = _amount({"total": c.get("contract_value")})
            twin = next((e for e in pepper.contracts.by_id.values()
                         if str(e.get("source", "")).startswith("email")
                         and _amount({"total": e.get("contract_value")}) == amt
                         and (e.get("obligations", [{}])[0] or {}).get("start_date")
                         and _customer_ok(c.get("customer_id"), e.get("customer_id"))),
                        None)
            if twin is not None:
                report["period_upgrade_candidates"].append(
                    {"contract": cid, "email_twin": twin["contract_id"],
                     "period": [twin["obligations"][0].get("start_date"),
                                twin["obligations"][0].get("end_date")],
                     "action": "founder ruling: reverse + recapture as over_time"})
    return report
