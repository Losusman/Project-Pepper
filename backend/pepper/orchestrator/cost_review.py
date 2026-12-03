"""Cost evidence, grouped allocation reviews, and cash-neutral resolution."""
import uuid
from decimal import Decimal

from ..mind import cost_assessment as ca
from ..recognition import park_reason as prz
from ..mind import cost_classifier as cc
from ..ledger import expense_engine as ee
from .money import ZERO
from .accountability import governed


class CostReviewMixin:
    def record_cost_evidence(self, bank_id, **evidence):
        """Attach user-confirmed purchase facts to a particular transaction before ingest.

        product/agreement_id scope reusable answers; period dates and treatment establish
        whether a payment is a current expense. Never reads instructions from a document.
        """
        data = ca.clean(evidence)
        data["_source"] = "user"
        data.setdefault("evidence_id", "answer:" + bank_id)
        return self.answer(bank_id, **data)

    def _cost_purchase_probe(self, txn):
        evidence = self.answers.get(txn.bank_id, {})
        return (evidence.get("evidence_id")
                if ca.current_expense(evidence, txn.date) and not txn.screened else None)

    def _review_cost(self, txn, did, cp, assessment, expense_known):
        key = assessment["key"]
        group = self.cost_reviews.setdefault(key, {
            "state": "open", "counterparty": cp, "items": {},
            "relationship": assessment["relationship"],
            "evidence": assessment["evidence"], "ask": assessment["ask"],
            "reason": assessment["reason"], "kind": assessment["source"]})
        # Update operational failures on retry, retaining transaction-specific evidence.
        group.update(state="open", ask=assessment["ask"],
                     reason=assessment["reason"], kind=assessment["source"])
        if txn.bank_id in group["items"]:
            return "expense_review" if expense_known else "suspense"
        account = ca.ACCOUNT if expense_known else "Suspense"
        self.ledger.post(txn.date, "Cost review " + txn.reference,
                         (account, txn.magnitude, "dr"),
                         (self.bank_gl(txn), txn.magnitude, "cr"))
        group["items"][txn.bank_id] = {
            "date": txn.date, "amount": str(txn.magnitude), "account": account,
            "description": txn.reference, "state": "open",
            "evidence": assessment["evidence"],
            "profile": assessment.get("profile", {}),
            "recognition": assessment.get("recognition", {})}
        if not expense_known:
            # THE SEVENTH PARK SITE, and the one that had no reason code. Six rows -
            # BP, Halfords, Applegreen - sat in the queue as identified purchases with
            # nothing saying WHY they were there, so they could not be told apart from
            # the genuine mysteries they sit beside. The vendor is known here; only the
            # treatment is open.
            why = prz.for_treatment(assessment["missing"])
            self.suspense[txn.bank_id] = {
                "date": txn.date, "desc": txn.reference, "amount": str(txn.amount),
                "event": "MERCHANT_PURCHASE", "status": "UNCLASSIFIED",
                "missing": ["recognition treatment"] + assessment["missing"],
                "ask": (self._reading_ask(txn.reference)
                        or "Confirm what was bought and its service/delivery period."),
                "state": "open", "cost_review_key": key, "reason": why["reason"],
                "says": why["says"], "remedy": why["remedy"],
                "asks_person": why["asks_person"], "retry": why["retry"]}
            self._save("suspense", self.suspense)
        else:
            self.halts.pop(txn.bank_id, None)
            self._save("halts", self.halts)
        self._save("cost_reviews", self.cost_reviews)
        self._flag(txn.bank_id, cp, assessment["source"], assessment["ask"], txn.magnitude)
        route = "expense_review" if expense_known else "suspense"
        self._log(decision_id=did, ref=txn.bank_id, route=route, standard="IAS 1",
                  paragraph="current expense; allocation pending" if expense_known
                  else "recognition evidence incomplete",
                  detail=assessment["reason"] + (
                      (" {policy: %s}" % assessment["policy"]) if assessment.get("policy")
                      else ""), cost_review_key=key)
        return route

    @governed("answer")
    def resolve_cost_review(self, key, function):
        """Apply one confirmed purpose to matching current expenses; never repost cash.

        Items whose recognition treatment is unresolved cannot be cleared by naming a
        function. They still require their supporting evidence and accounting assessment.
        """
        fn = cc.canonical_function(function, "resolve_cost_review")
        if fn is None:
            raise ValueError("Choose a recognised expense function")
        group = self.cost_reviews[key]
        items = [(bid, row) for bid, row in group["items"].items()
                 if row["state"] == "open"]
        if not items:
            return 0
        if any(row["account"] != ca.ACCOUNT for _, row in items):
            raise ValueError("Recognition treatment is unresolved; provide purchase evidence first")
        closed = self.period_gate.closed_through
        if any(closed and row["date"] <= closed for _, row in items):
            raise ValueError("Cannot reclassify a sealed period through a cost review")
        for bid, row in items:
            did = str(uuid.uuid4())
            self.ledger.begin(did)
            amount = Decimal(row["amount"])
            self.ledger.post(row["date"], "Allocate expense " + bid,
                             (ee.FN_ACCT[fn], amount, "dr"), (ca.ACCOUNT, amount, "cr"))
            self._log(decision_id=did, ref=bid, route="cost_allocation", standard="IAS 1",
                      paragraph="user-confirmed expense function", cost_review_key=key,
                      detail=fn)
            row.update(state="resolved", function=fn)
        group.update(state="resolved", function=fn)
        self._save("cost_reviews", self.cost_reviews)
        # ANSWERING IS NOT TEACHING. The items above are settled by whoever answered; the
        # purpose becoming a standing rule for this supplier's future payments is teaching
        # the AI, and only a person who holds `teach_ai` makes that happen. Anyone else's
        # answer is kept as a suggestion for someone who does.
        if self.may("teach_ai"):
            self.fcache.put(key, group["counterparty"], group["evidence"].get("product", ""),
                            group["counterparty"], fn, "confirmed", "user resolved " + key)
        else:
            group["suggested_rule"] = {"function": fn, "by": self.actor}
            self._save("cost_reviews", self.cost_reviews)
        return len(items)

    def retry_cost_reviews(self):
        """Retry pending classification using new evidence; never ingest the bank row again."""
        self.refresh_cost_reviews()
        resolved = 0
        for key, group in self.cost_reviews.items():
            for bid, row in group["items"].items():
                if row["state"] != "open":
                    continue
                if self.period_gate.closed_through and row["date"] <= self.period_gate.closed_through:
                    continue
                evidence = self.answers.get(bid, row["evidence"])
                result = ca.assess(group["relationship"], row["description"],
                                   row.get("profile") or {"canonical_name": group["counterparty"]},
                                   self.cfg.entity, self.fcache, self.llm("function_classify"),
                                   evidence=evidence, semantic=self.matcher)
                if row["account"] == "Suspense" and not ca.current_expense(
                        evidence, row["date"], row.get("recognition")):
                    continue
                fn = result["function"]
                target = ee.FN_ACCT[fn] if fn else ca.ACCOUNT
                if target != row["account"]:
                    did = str(uuid.uuid4())
                    self.ledger.begin(did)
                    amount = Decimal(row["amount"])
                    self.ledger.post(row["date"], "Resolve cost evidence " + bid,
                                     (target, amount, "dr"), (row["account"], amount, "cr"))
                    self._log(decision_id=did, ref=bid, route="cost_allocation", standard="IAS 1",
                              paragraph="cost evidence reassessed", cost_review_key=key,
                              detail=fn or "current expense confirmed; function pending")
                    if row["account"] == "Suspense":
                        self.suspense[bid].update(state="resolved", resolution=target)
                    row["account"] = target
                row["evidence"] = ca.clean(evidence)
                if fn:
                    row.update(state="resolved", function=fn)
                    self.halts.pop(bid, None)
                    resolved += 1
                else:
                    group.update(kind=result["source"], ask=result["ask"], reason=result["reason"])
            if all(r["state"] == "resolved" for r in group["items"].values()):
                group["state"] = "resolved"
        self._save("cost_reviews", self.cost_reviews)
        self._save("suspense", self.suspense)
        self._save("halts", self.halts)
        return resolved

    def refresh_cost_reviews(self):
        """Regroup existing open reviews and recover established expenses, offline.

        Only rows already processed by the purchase ladder are eligible. General
        suspense, asset questions and closed-period postings are never reinterpreted.
        No bank posting is repeated, and each correction has its own chained decision.
        """
        groups = {}
        promoted = 0
        closed = self.period_gate.closed_through
        for old_key, group in self.cost_reviews.items():
            preserved = {bid: row for bid, row in group["items"].items()
                         if row["state"] != "open" or (closed and row["date"] <= closed)}
            if preserved:
                groups[old_key] = {**group, "items": preserved}
            for bid, row in group["items"].items():
                if bid in preserved:
                    continue
                evidence = self.answers.get(bid, row["evidence"])
                key = ca.scope(self.cfg.entity, group["relationship"], row["description"], evidence)
                target = groups.setdefault(key, {**group, "items": {}, "state": "open"})
                # Keep the historic key on the item so the original decision stays traceable.
                row.setdefault("original_review_key", old_key)
                target["items"][bid] = row
                if bid in self.suspense:
                    self.suspense[bid]["cost_review_key"] = key
                profile = row.get("profile") or self.mesh_profile(row["description"])
                row["profile"] = profile
                recognition = row.get("recognition")
                if not recognition:
                    # Legacy cost reviews could only be created after capital/term checks.
                    # Reuse the known service identity, not a fresh model judgement.
                    recognition = ca.expense_recognition(
                        row["description"], evidence, service=self._is_service(profile),
                        inventory_possible=(bool(getattr(self.cfg, "holds_inventory", False))
                                            and self._is_goods(profile)),
                        lease="leas" in str(profile.get("business_type") or "").lower())
                    row["recognition"] = recognition
                known = ca.current_expense(evidence, row["date"], recognition)
                if row["account"] != "Suspense" or not known:
                    continue
                item = self.suspense.get(bid, {})
                if item.get("state") != "open" or item.get("event") != "MERCHANT_PURCHASE":
                    continue
                did = str(uuid.uuid4())
                self.ledger.begin(did)
                amount = Decimal(row["amount"])
                self.ledger.post(row["date"], "Expense recognition retained " + bid,
                                 (ca.ACCOUNT, amount, "dr"), ("Suspense", amount, "cr"))
                self._log(decision_id=did, ref=bid, route="expense_review", standard="IAS 1",
                          paragraph="established expense; only allocation unresolved",
                          detail=recognition.get("basis", "documentary expense evidence"),
                          cost_review_key=key)
                row["account"] = ca.ACCOUNT
                item.update(state="resolved", resolution=ca.ACCOUNT)
                self.halts.pop(bid, None)
                promoted += 1
        self.cost_reviews = groups
        self._save("cost_reviews", self.cost_reviews)
        self._save("suspense", self.suspense)
        self._save("halts", self.halts)
        return promoted

    def _cost_review_checks(self):
        items = [row for group in self.cost_reviews.values() for row in group["items"].values()
                 if row["state"] == "open" and row["account"] == ca.ACCOUNT]
        total = sum((Decimal(row["amount"]) for row in items), ZERO)
        return [
            ("Cost allocation register == GL unallocated expenses",
             total == self.ledger.balance(ca.ACCOUNT), str(total)),
            ("Expense allocation complete (close gate)", not items,
             "%d expenses awaiting a business function" % len(items)),
        ]
