"""Credit consumption — a USAGE EVENT, which is its own source and never a bank row.

WHAT WENT WRONG, TWICE

Close Router's bank export carried twenty-five rows that were not bank transactions, one
per month end:

    2024-07-31   49,480.27   CREDIT CONSUMPTION RECOGNISED JUL-24

No cash moved. The line reports how much prepaid customer credit was BURNED in the month —
the event that turns a contract liability into revenue (IFRS 15.31).

The first reading parked it as a purchase, and parking posts Dr Suspense / Cr Bank, so the
books invented a bank credit every month. The second reading recognised the words
"credit consumption" on a bank row and posted the right non-cash entry — but left the row
in the bank feed, so the bank reconciliation failed by exactly £1,308,260.45: the feed
said cash moved, and the books (correctly) said it had not.

Both readings asked the wrong question. The defect was in the SOURCE CONTRACT: operational
usage records were being presented as bank debits. A description is not a data contract,
and excluding a bank row from reconciliation because of what its narrative says would let
any real payment that happens to mention "consumption" disappear from the one control that
proves cash.

THE CONTRACT NOW

  * A bank feed carries money that moved. Every row on it is a cash movement and is tied
    to the bank control — no row is excused by its wording.
  * Usage arrives through its own channel, `capture_usage`, as records with their own
    identifiers (`usage_id`) from the platform's usage ledger. Each posts
        Dr Contract liability — credits / Cr Revenue
    with the usage record as its source, so the release is traceable to the report that
    caused it, and it never touches a bank account.

WHAT IT REFUSES TO DO

Release more credit than customers actually hold. The liability is what has been paid for
and not yet delivered; releasing beyond it would drive a liability into debit and book
revenue nobody has bought. The excess is REPORTED and not posted — a consumption figure
larger than the credit outstanding is a contradiction in the source data and a question for
a person, not a rounding difference.
"""
import uuid
from decimal import Decimal

from .money import ZERO, money


class ConsumptionMixin:
    """Releases prepaid customer credit into revenue as usage reports say it was consumed."""

    #: Where the released credit comes from and goes to. Named here so the two accounts
    #: cannot drift from the ones `_post_contract` credited when the top-up arrived.
    CREDIT_LIABILITY = "Contract liability — credits"
    CREDIT_REVENUE = "Revenue"

    def capture_usage(self, records):
        """Post each usage record's liability release. -> summary.

        A record is {usage_id, date, amount, description?, source?, contract_id?}.
        `usage_id` is required and is the record's identity: a record without one cannot
        be linked to its posting and is rejected, never guessed at. A usage_id already
        posted is skipped (idempotent), so re-sending a usage file changes nothing."""
        out = {"usage_records": 0, "released": ZERO, "rejected": [], "refused": []}
        for r in sorted(records or [], key=lambda x: (str(x.get("date")), str(x.get("usage_id")))):
            uid = str(r.get("usage_id") or "").strip()
            if not uid:
                out["rejected"].append({"record": {k: str(v) for k, v in r.items()},
                                        "reason": "usage record has no usage_id"})
                continue
            ref = "usage:" + uid
            if ref in self.ledger.posted_refs or ref in self.processed:
                continue
            when = str(r.get("date") or "")[:10]
            self.period_gate.require_source_date(when, "usage record %s" % uid)
            try:
                amt = money(abs(Decimal(str(r.get("amount") or 0))))
            except Exception:
                out["rejected"].append({"usage_id": uid, "reason": "amount unreadable"})
                continue
            if amt <= ZERO:
                out["rejected"].append({"usage_id": uid, "reason": "amount is zero"})
                continue
            out["usage_records"] += 1
            desc = str(r.get("description") or "credit consumed")[:40]
            # THE LIABILITY IS THE CEILING. Credit that was never bought cannot be
            # consumed, and revenue recognised past the balance is revenue from nobody.
            held = money(-self.ledger.balance(self.CREDIT_LIABILITY))
            post = amt if held >= amt else (held if held > ZERO else ZERO)
            if post < amt:
                out["refused"].append({"usage_id": uid, "date": when, "reported": str(amt),
                                       "available": str(held)})
                self._flag(ref, "contract-liability", "consumption_exceeds_credit",
                           "usage %s reports %s consumed but only %s of customer credit "
                           "is outstanding — the excess is NOT recognised" % (uid, amt, held),
                           amt - post)
            if post > ZERO:
                did = uuid.uuid4().hex[:12]
                # the usage record is the source; no statement account is named, and
                # none may move (the ledger would refuse a cash line here)
                self.ledger.begin(did, {"kind": "usage",
                                        "legs": [{"account_id": "", "ref": ref}]})
                self.ledger.post(when, "Credit consumed %s" % desc,
                                 (self.CREDIT_LIABILITY, post, "dr"),
                                 (self.CREDIT_REVENUE, post, "cr"))
                self._log(decision_id=did, ref=ref, route="revenue", standard="IFRS 15",
                          paragraph="IFRS 15.31 — prepaid credit consumed, contract "
                                    "liability released to revenue (15.106 on receipt)",
                          detail="usage %s (%s): released %s of %s reported%s"
                                 % (uid, r.get("source") or "usage ledger", post, amt,
                                    (" for contract %s" % r["contract_id"])
                                    if r.get("contract_id") else " from the credit pool"))
                out["released"] += post
            self.processed.add(ref)
        self._save("processed", sorted(self.processed))
        out["released"] = str(out["released"])
        return out
