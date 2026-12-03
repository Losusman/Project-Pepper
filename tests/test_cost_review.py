"""Targeted cost-classification and engine integration regressions; no external calls."""
import os
import tempfile
import unittest
from decimal import Decimal

from test_core import new_root, _txn, ROOT
from backend.pepper.mind import cost_assessment as ca, cost_classifier as cc
from backend.pepper.orchestrator.pipeline import Pepper
from backend.pepper.ledger import presentation, posting


class Unsure:
    def chat_json(self, *args, **kwargs):
        return {"function": "unsure"}


class CostReviewTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.cache = cc.FunctionCache(os.path.join(self.directory.name, "cache.jsonl"))
        cc.reload_principles(os.path.join(ROOT, "the_mind", "principles", "ias1_function"))

    def tearDown(self):
        self.directory.cleanup()

    def evidence(self, **extra):
        return dict(product="workspace access", agreement_id="A1", treatment="current_expense",
                    period_start="2026-07-01", period_end="2026-07-31",
                    evidence_id="INV-1", _source="user", **extra)

    def test_purchase_purpose_overrides_supplier_catalogue(self):
        r = ca.assess("new", "compute", {"sells": ["production hosting"]}, "tenant",
                      self.cache, Unsure(), {"business_purpose": "model training"})
        self.assertEqual(r["function"], "r_and_d")
        r = ca.assess("new", "opaque", {"sells": ["everything"]}, "tenant",
                      self.cache, Unsure())
        self.assertIsNone(r["function"])

    def test_confirmed_answer_is_scoped_to_product_and_entity(self):
        e = self.evidence(function="selling")
        ca.assess("new", "opaque", {}, "tenant", self.cache, Unsure(), e)
        e.pop("function")
        self.assertEqual(ca.assess("new", "opaque", {}, "tenant", self.cache, Unsure(), e)["function"], "selling")
        e["agreement_id"] = "A2"
        self.assertIsNone(ca.assess("new", "opaque", {}, "tenant", self.cache, Unsure(), e)["function"])
        self.assertIsNone(ca.assess("new", "opaque", {}, "other", self.cache, Unsure(), e)["function"])

    def test_failure_retries_without_learning_or_asking_owner(self):
        class Offline:
            calls = 0
            def chat_json(self, *args, **kwargs):
                self.calls += 1
                raise TimeoutError()
        client = Offline()
        r = ca.assess("new", "opaque", {}, "tenant", self.cache, client)
        self.assertEqual(client.calls, 2)
        self.assertEqual(r["source"], "system_retry")
        self.assertEqual(r["missing"], [])
        self.assertFalse(self.cache.by_key)
        self.assertIsNone(ca.assess("new", "opaque", {}, "tenant", self.cache, None)["function"])

    def test_current_expense_needs_dated_evidence(self):
        e = self.evidence()
        self.assertTrue(ca.current_expense(e, "2026-07-03"))
        self.assertFalse(ca.current_expense(e, "2026-08-03"))
        e["period_start"] = "bad"
        self.assertFalse(ca.current_expense(e, "2026-07-03"))
        self.assertFalse(ca.current_expense({"treatment": "current_expense"}, "2026-07-03"))

    def test_bank_references_group_without_merging_products_or_agreements(self):
        key = ca.scope("tenant", "datadog", "DATADOG DB90T4", {})
        for text in ("DATADOG 0W3HRP", "DATADOG GYVGPW", "DATADOG G7ADNY",
                     "DATADOG TBUGHN", "CARD PAYMENT TO DATADOG REF 7FK20A", "DATADOG JUL-24"):
            self.assertEqual(key, ca.scope("tenant", "datadog", text, {}))
        self.assertNotEqual(ca.scope("tenant", "amazon", "AMAZON*PRIME 0W3HRP", {}),
                            ca.scope("tenant", "amazon", "AMAZON*MKTP DB90T4", {}))
        self.assertNotEqual(ca.scope("tenant", "rack", "GPU RACK SCHEDULE 1", {}),
                            ca.scope("tenant", "rack", "GPU RACK SCHEDULE 2", {}))
        self.assertNotEqual(ca.scope("tenant", "vendor", "VENDOR GROWTH", {}),
                            ca.scope("tenant", "vendor", "VENDOR STARTER", {}))

    def test_legacy_service_reviews_regroup_and_reclassify_without_cash_changes(self):
        p = self.pepper()
        for bid, desc in (("a", "DATADOG DB90T4"), ("b", "DATADOG GYVGPW")):
            txn = _txn(desc, -5000, "card")
            txn.bank_id = bid
            p.ledger.begin(bid)
            p._review_cost(txn, bid, "datadog", {
                "key": "old-" + bid, "relationship": "datadog", "evidence": {},
                "ask": "Which team?", "reason": "unsure", "source": "needs_purpose",
                "missing": ["business_purpose"]}, False)
        p.mesh_profile = lambda desc: {"canonical_name": "Datadog", "business_type": "software"}
        bank = p.ledger.balance("Bank")
        self.assertEqual(p.refresh_cost_reviews(), 2)
        self.assertEqual(p.refresh_cost_reviews(), 0)
        self.assertEqual(len(p.cost_reviews), 1)
        self.assertEqual(p.ledger.balance("Bank"), bank)
        self.assertEqual(p.ledger.balance(ca.ACCOUNT), 10000)
        self.assertEqual(p.ledger.balance("Suspense"), 0)
        self.assertTrue(posting.verify_books(p.ledger.path, p.decisions.path, p.secret)[0])

    def test_service_review_uses_completed_engine_recognition(self):
        p = self.pepper()
        p.client = Unsure()
        p._resolve = lambda *a, **kw: ({"canonical_name": "Datadog", "business_type": "software"}, "datadog", "mesh")
        for bid, desc in (("a", "DATADOG DB90T4"), ("b", "DATADOG 0W3HRP")):
            txn = _txn(desc, -5000, "card")
            txn.bank_id = bid
            self.assertEqual(p._process_txn(txn), "expense_review")
        self.assertEqual(len(p.cost_reviews), 1)
        self.assertEqual(p.ledger.balance(ca.ACCOUNT), 10000)
        self.assertEqual(p.ledger.balance("Suspense"), 0)
        key = next(iter(p.cost_reviews))
        self.assertEqual(p.resolve_cost_review(key, "administrative"), 2)
        self.assertTrue(posting.verify_books(p.ledger.path, p.decisions.path, p.secret)[0])

    def test_allocation_gate_preserves_asset_and_timing_uncertainty(self):
        for text in ("GPU rack", "lease payment", "capacity reservation", "annual software", "upgrade deposit"):
            r = ca.expense_recognition(text, {}, service=True)
            self.assertFalse(ca.current_expense({}, "2026-07-03", r))
        for extra in ({"capital_unresolved": True}, {"inventory_possible": True}, {"lease": True}):
            r = ca.expense_recognition("opaque", {}, service=True, **extra)
            self.assertFalse(ca.current_expense({}, "2026-07-03", r))

    def test_capital_purchase_does_not_reach_allocation(self):
        p = self.pepper()
        p._resolve = lambda *a, **kw: ({"canonical_name": "Dell", "business_type": "hardware"}, "dell", "mesh")
        txn = _txn("DELL SERVER DB90T4", -5000, "card")
        self.assertEqual(p._process_txn(txn), "capitalise")
        self.assertEqual(p.ledger.balance("PPE"), 5000)
        self.assertEqual(p.ledger.balance(ca.ACCOUNT), 0)
        self.assertEqual(p.cost_reviews, {})

    def pepper(self):
        p = Pepper(new_root(principles=("ias16", "ias38", "ias1_function")), use_llm=False)
        p.matcher = None
        # Isolate cost classification from external vendor discovery and asset reasoning.
        p._resolve = lambda *a, **kw: ({"canonical_name": "NewCo"}, "new", "unknown")
        p._facet = lambda *a, **kw: ("core", {})
        return p

    def purchase(self, p, bid, evidence=True):
        txn = _txn("NEWCO OPAQUE", -100, "faster_payment_out" if evidence else "card")
        txn.bank_id = bid
        if evidence:
            p.record_cost_evidence(bid, **self.evidence())
        route = p._process_txn(txn)
        return txn, route

    def test_unknown_vendor_expense_review_group_resolve_and_reopen(self):
        p = self.pepper()
        txn, route = self.purchase(p, "one")
        self.assertEqual(route, "expense_review")
        self.assertEqual(p.recon.detect(txn)["event"].name, "MERCHANT_PURCHASE")
        self.purchase(p, "two")
        self.assertEqual(len(p.cost_reviews), 1)
        self.assertEqual(p.ledger.balance("Suspense"), 0)
        self.assertEqual(p.ledger.balance(ca.ACCOUNT), Decimal(200))
        self.assertFalse(dict((a, b) for a, b, _ in p._cost_review_checks())["Expense allocation complete (close gate)"])
        self.assertEqual(presentation.statutory_pnl(p.ledger)[4], Decimal(-200))
        key = next(iter(p.cost_reviews))
        bank = p.ledger.balance("Bank")
        self.assertEqual(p.resolve_cost_review(key, "administrative"), 2)
        self.assertEqual(p.resolve_cost_review(key, "administrative"), 0)
        self.assertEqual(p.ledger.balance("Bank"), bank)
        self.assertEqual(p.ledger.balance("Administration"), Decimal(200))
        self.assertTrue(posting.verify_books(p.ledger.path, p.decisions.path, p.secret)[0])
        reloaded = Pepper(p.root, use_llm=False)
        self.assertEqual(reloaded.cost_reviews[key]["state"], "resolved")
        self.assertEqual(reloaded.ledger.balance(ca.ACCOUNT), 0)

    def test_retry_applies_new_evidence_without_reposting_bank(self):
        p = self.pepper()
        self.purchase(p, "one")
        bank = p.ledger.balance("Bank")
        p.record_cost_evidence("one", **self.evidence(function="selling"))
        self.assertEqual(p.retry_cost_reviews(), 1)
        self.assertEqual(p.retry_cost_reviews(), 0)
        self.assertEqual(p.ledger.balance("Bank"), bank)
        self.assertEqual(p.ledger.balance("Selling and marketing"), Decimal(100))
        self.assertTrue(posting.verify_books(p.ledger.path, p.decisions.path, p.secret)[0])

    def test_unresolved_treatment_cannot_be_cleared_by_function_alone(self):
        p = self.pepper()
        _, route = self.purchase(p, "one", evidence=False)
        self.assertEqual(route, "suspense")
        self.assertEqual(p.ledger.balance("Suspense"), Decimal(100))
        key = next(iter(p.cost_reviews))
        with self.assertRaises(ValueError):
            p.resolve_cost_review(key, "administrative")
        bank = p.ledger.balance("Bank")
        p.record_cost_evidence("one", **self.evidence(function="administrative"))
        self.assertEqual(p.retry_cost_reviews(), 1)
        self.assertEqual(p.ledger.balance("Bank"), bank)
        self.assertEqual(p.ledger.balance("Suspense"), 0)
        self.assertEqual(p.suspense["one"]["state"], "resolved")
        self.assertTrue(posting.verify_books(p.ledger.path, p.decisions.path, p.secret)[0])


if __name__ == "__main__":
    unittest.main()
