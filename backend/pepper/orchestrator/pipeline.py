"""The transaction lifecycle — IMPLEMENTED. Pepper as a system, not a demo.

    invoices  -> Path 1: open payables (accrual)
    bank feed -> dedupe -> resolve vendor -> learner capture -> kernel shadow
              -> settle open payable | IAS 16 capitalise | prepayment | expense (ghost)
    close     -> Temporal Register tick (releases + depreciation) -> INVARIANTS -> statements

Everything runs on PERSISTENT state (the_mind/ + books/), so the predictive learner's
Day-0 capture, the vendor mesh, the subledger and the books accumulate across runs.
Every decision writes a hash-chained Decision Record (facts, route, IFRS paragraph,
negative reasoning, knowledge-pack version). The current classifier remains the
authoritative decision-maker; the cognitive kernel runs in SHADOW on every purchase
(kernel_authoritative stays False until shadow agreement earns the switch).
"""
import csv
import hashlib
import json
import os
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

from ..ledger import double_entry as de
from ..ledger import subledger as sl
from ..ledger import expense_engine as ee
from ..ledger import schedules as sch
from ..ledger import presentation as pr
from ..ledger import ias1
from ..mind import cost_classifier as cc
from ..mind import principle_memory as pm
from ..mind import prepayment as pp
from ..mind import semantic_matcher as smx
from ..mesh import vendor_mind as vm
from ..navigator import llm_client as llm
from ..navigator import predictive_learner as pl
from ..cognitive import kernel as ck
from ..governance import audit_log as al

ZERO = Decimal("0.00")

COA = {
    "Bank": "asset", "PPE": "asset", "Accumulated depreciation": "asset",
    "Intangible assets": "asset", "Prepayments": "asset",
    "Trade payables": "liability",
    "Owner's funding": "equity", "Retained earnings": "equity",
    "Revenue": "income", "Other Income": "income",
    "Cost of sales": "expense", "Research and development": "expense",
    "Selling and marketing": "expense", "Distribution": "expense",
    "Administration": "expense", "Staff costs": "expense",
    "Bank charges": "expense", "Depreciation": "expense",
}
GOODS = ("manufactur", "retail", "electronics", "hardware", "furniture", "equipment",
         "wholesale", "distributor", "goods", "appliance", "computer")
SERVICE = ("software", "saas", "cloud", "hosting", "technology", "coworking", "telecom",
           "advertis", "marketing", "consult", "account", "legal", "agency", "subscription",
           "recruit", "insurance", "research", "service", "api", "platform", "analytics")
ENTITY = ("ABC Company, an AI/SaaS startup delivering software online as subscriptions; "
          "no physical inventory.")           # TODO: per-tenant config
PPE_LIFE_MONTHS = 36                          # placeholder life until per-class lives


def money(x):
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class PersistentLedger(de.Ledger):
    """The double-entry ledger, event-sourced: every posted entry appends to
    books/journal.jsonl; on startup the journal replays into balances. The journal file
    IS the books — replayable, diffable, committable."""

    def __init__(self, coa, path):
        super().__init__(coa)
        self.path = path
        self._loading = True
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if line:
                        r = json.loads(line)
                        super().post(r["date"], r["narrative"],
                                     *[(a, Decimal(x), s) for a, x, s in r["lines"]])
        self._loading = False

    def post(self, when, narrative, *lines):
        out = super().post(when, narrative, *lines)
        if not self._loading:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"date": str(when), "narrative": narrative,
                                     "lines": [(a, str(x), s) for a, x, s in lines]}) + "\n")
        return out


class Pepper:
    def __init__(self, root, use_llm=True):
        self.root = root
        tm, bk = os.path.join(root, "the_mind"), os.path.join(root, "books")
        os.makedirs(bk, exist_ok=True)
        self.ledger = PersistentLedger(COA, os.path.join(bk, "journal.jsonl"))
        self.sub = sl.CounterpartySubledger(os.path.join(tm, "subledger.json"))
        self.register = sch.TemporalRegister(os.path.join(tm, "temporal_register.json"))
        self.mind = vm.VendorMind(os.path.join(tm, "vendor_mind.jsonl"))
        self.fcache = cc.FunctionCache(os.path.join(tm, "cost_function_learned.jsonl"))
        self.learner = pl.PredictiveLearner(os.path.join(tm, "navigation_log.jsonl"),
                                            os.path.join(tm, "vendor_model.json"))
        self.catalogue = pp.PricingCatalogue(os.path.join(tm, "vendor_pricing_learned.jsonl"),
                                             os.path.join(tm, "vendor_pricing.json"))
        self.prepay = pp.PrepaymentModule(self.catalogue)
        self.ppbook = pp.PrepaymentBook(os.path.join(tm, "prepayment_book.json"))
        self.ias16 = pm.load_principles(os.path.join(tm, "principles", "ias16"))
        self.decisions = al.DecisionLog(os.path.join(bk, "decisions.jsonl"))
        self.pack = al.knowledge_pack_version(os.path.join(tm, "principles"))
        with open(os.path.join(tm, "global_vendor_library.json"), encoding="utf-8") as fh:
            self.lib = json.load(fh)["vendors"]
        self.client = None
        if use_llm:
            try:
                self.client = llm.DeepSeekClient(os.path.join(root, "API Key.txt"))
            except Exception:
                self.client = None
        try:
            self.matcher = smx.from_openai(cc.load_principles(), os.path.join(root, "Open AI Key.txt"),
                                           vector_cache=os.path.join(tm, "rule_vectors_openai.json"))
            self.semantic = "openai"
        except Exception:
            self.matcher = smx.SemanticMatcher(cc.load_principles(), smx.HashingEmbedder())
            self.semantic = "hashing"
        self.clerk = ck.ParsingClerk(client=self.client)
        self._paths = {"processed": os.path.join(bk, "processed.json"),
                       "halts": os.path.join(bk, "halts.json"),
                       "answers": os.path.join(bk, "answers.json"),
                       "shadow": os.path.join(bk, "shadow.jsonl"),
                       "deferred": os.path.join(bk, "deferred.json"),
                       "books": bk}
        self.processed = set(self._load(self._paths["processed"], []))
        self.halts = self._load(self._paths["halts"], {})
        self.answers = self._load(self._paths["answers"], {})
        self.deferred = self._load(self._paths["deferred"], [])

    # ---------- state helpers ----------
    @staticmethod
    def _load(path, default):
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                return json.load(fh)
        return default

    def _save(self, key, value):
        with open(self._paths[key], "w", encoding="utf-8") as fh:
            json.dump(value, fh, indent=1, default=str)

    def _log(self, **rec):
        rec.setdefault("ts", datetime.now(timezone.utc).isoformat())
        rec["pack"] = self.pack
        return self.decisions.append(rec)

    # ---------- vendor resolution (mesh -> library -> DeepSeek) ----------
    @staticmethod
    def _clean(d):
        return d.split("*")[0].strip() or d.strip()

    def _lib_lookup(self, desc):
        sig = vm.raw_signature(desc)
        return self.lib.get(sig) or self.lib.get(sig.split(" ")[0] if sig else "")

    def _resolve(self, desc):
        k = self.mind.resolve(desc)
        if k:
            return dict(k["profile"]), k["relationship_id"], "mesh"
        lib = self._lib_lookup(desc)
        if lib:
            prof = {"canonical_name": self._clean(desc), **lib}
            r = self.mind.register(desc, prof["canonical_name"], prof, "library")
            return dict(r["profile"]), r["relationship_id"], "library"
        prof = {"canonical_name": self._clean(desc), "business_type": "unknown", "sells": []}
        if self.client is not None:
            try:
                prof = self.client.chat_json(
                    "Classify a vendor. STRICT JSON only.",
                    f'Vendor: "{self._clean(desc)}". JSON: {{"canonical_name": brand, '
                    '"business_type": short, "sells": [..]}}', 140)
            except Exception:
                pass
        r = self.mind.register(desc, prof.get("canonical_name") or self._clean(desc), prof, "deepseek")
        return dict(r["profile"]), r["relationship_id"], "deepseek"

    @staticmethod
    def _is_service(p):
        s = (p.get("business_type", "") + " " + " ".join(p.get("sells", []))).lower()
        return False if any(g in s for g in GOODS) else any(h in s for h in SERVICE)

    # ---------- Path 1: captured invoices open payables ----------
    def capture_invoices(self, path):
        with open(path, encoding="utf-8") as fh:
            invoices = json.load(fh)
        opened = []
        for inv in invoices:
            fn, _ = cc.classify(inv["counterparty"], inv["description"],
                                {"canonical_name": inv.get("vendor", inv["counterparty"])},
                                ENTITY, self.fcache, None, semantic=self.matcher)
            item = self.sub.open_invoice(
                self.ledger, counterparty_id=inv["counterparty"], account=ee.FN_ACCT[fn],
                gross=money(inv["gross"]), ifrs_classification="IAS_1_103",
                created_by_rule="IAS 1.27 (accrual) / IAS 1.103",
                invoice_no=inv.get("invoice_no", ""), invoice_date=inv.get("invoice_date", ""),
                due_date=inv.get("due_date", ""))
            self._log(ref=inv.get("invoice_no", ""), route="invoice_open",
                      standard="IAS 1", paragraph="IAS 1.27",
                      journal=[(ee.FN_ACCT[fn], str(money(inv["gross"])), "dr"),
                               ("Trade payables", str(money(inv["gross"])), "cr")],
                      detail="%s %s" % (inv.get("vendor", ""), inv["description"]))
            opened.append(item.item_id)
        return {"invoices": len(invoices), "opened_or_matched": len(opened)}

    # ---------- Path 2: the bank feed ----------
    def ingest_statement(self, path):
        with open(path, encoding="utf-8-sig") as fh:
            rows = list(csv.DictReader(fh))
        summary = {}
        for r in rows:
            bank_id = hashlib.sha256(json.dumps(r, sort_keys=True).encode()).hexdigest()[:12]
            if bank_id in self.processed:
                route = "duplicate_skipped"
            else:
                route = self._process_row(r, bank_id)
                self.processed.add(bank_id)
        # persist run state
            summary[route] = summary.get(route, 0) + 1
        self._save("processed", sorted(self.processed))
        self._save("halts", self.halts)
        self._save("deferred", self.deferred)
        return summary

    def _process_row(self, r, bank_id):
        typ, dt = r["Type"], r["Date"][:10]
        desc, ref = r["Description"], (r.get("Reference") or r["Description"])
        low = (desc + " " + ref).lower()
        amt = money(abs(float(r["Amount"] or 0)))
        # ---- structural ----
        if typ == "TOPUP":
            acc = "Other Income" if "interest" in low else "Owner's funding"
            self.ledger.post(dt, ref, ("Bank", amt, "dr"), (acc, amt, "cr"))
            self._log(ref=bank_id, route="structural", standard="IAS 32" if acc != "Other Income" else "IFRS 9",
                      paragraph="IAS 32.11 (owner contribution)" if acc != "Other Income" else "IFRS 9 (interest)",
                      journal=[("Bank", str(amt), "dr"), (acc, str(amt), "cr")], detail=desc)
            return "structural"
        if typ == "TRANSFER" and "stripe" in low:
            self.ledger.post(dt, "Stripe payout", ("Bank", amt, "dr"), ("Revenue", amt, "cr"))
            self._log(ref=bank_id, route="revenue", standard="IFRS 15",
                      paragraph="IFRS 15 (cash-settled, v1)", detail=desc,
                      journal=[("Bank", str(amt), "dr"), ("Revenue", str(amt), "cr")])
            return "revenue"
        if "salary" in low or "payroll" in low:
            self.ledger.post(dt, desc, ("Staff costs", amt, "dr"), ("Bank", amt, "cr"))
            self._log(ref=bank_id, route="payroll", standard="IAS 19", paragraph="IAS 19.11",
                      journal=[("Staff costs", str(amt), "dr"), ("Bank", str(amt), "cr")], detail=desc)
            return "payroll"
        if typ == "FEE":
            self.ledger.post(dt, desc, ("Bank charges", amt, "dr"), ("Bank", amt, "cr"))
            self._log(ref=bank_id, route="bank_fee", standard="IAS 1", paragraph="IAS 1.99",
                      journal=[("Bank charges", str(amt), "dr"), ("Bank", str(amt), "cr")], detail=desc)
            return "bank_fee"
        if typ == "EXCHANGE" or "savings" in low or "reserve" in low or "vault" in low:
            self.deferred.append({"bank_id": bank_id, "date": dt, "desc": desc, "amount": str(amt)})
            self._log(ref=bank_id, route="deferred", standard="IAS 21", paragraph="IAS 21 (pending)",
                      detail=desc + " — held back until FX lands")
            return "deferred"
        # ---- purchase ----
        profile, rid, src = self._resolve(desc)
        self.learner.observe(desc, pl._vendor_key(profile, desc), profile, source=src)
        sig = vm.raw_signature(desc)
        cp = (sig.split(" ")[0] if sig else "") or "unknown"
        # 2a: settles an open payable? (a settlement extinguishes a liability — no
        #     recognition question, so it is never kernel-shadowed)
        m = self.sub.match_open(cp, amt, dt, ref, self.matcher)
        if m is None:
            # kernel SHADOW (observe-only; user answers act as document facts = memory prefill)
            facts = self.clerk.extract(desc, profile, amt, document=self.answers.get(cp))
            kr = ck.reason(facts)
            self._shadow(bank_id, desc, cp, kr)
        else:
            kr = {"rejections": []}
        if m:
            self.sub.settle(self.ledger, m, amt, dt, bank_id)
            self._log(ref=bank_id, route="settle", standard="IFRS 9",
                      paragraph="IFRS 9.3.3.1 (liability extinguished)",
                      journal=[("Trade payables", str(amt), "dr"), ("Bank", str(amt), "cr")],
                      detail="settles %s (%s)" % (m.invoice_no or m.item_id, cp))
            return "settle"
        lib = self._lib_lookup(desc)
        if lib and lib.get("default_function"):
            profile["default_function"] = lib["default_function"]
        # 2b: IAS 16 capitalise (+ depreciation legs on the Temporal Register)
        if not self._is_service(profile) and \
                pm.decide(ref, self.ias16)["effect"] in ("CAPITALISE", "ATTACH", "CAPITALISE_REPLACEMENT"):
            self.sub.book_ghost(self.ledger, counterparty_id=cp, amount=amt, when=dt, desc=ref,
                                bank_id=bank_id, account="PPE", ifrs_classification="IAS_16_PPE",
                                created_by_rule="IAS 16.7")
            self.register.add_monthly("dep:" + bank_id, dt, PPE_LIFE_MONTHS, amt,
                                      "Depreciation", "Accumulated depreciation",
                                      "depreciation %s" % ref[:30])
            self._log(ref=bank_id, route="capitalise", standard="IAS 16", paragraph="IAS 16.7",
                      journal=[("PPE", str(amt), "dr"), ("Bank", str(amt), "cr")],
                      rejections=kr.get("rejections", []), detail=ref)
            return "capitalise"
        # 2c: prepayment (multi-period plan) -> release legs on the Temporal Register
        info = self.prepay.identify(sig, profile.get("canonical_name", desc), amt, "GBP", None)
        if info["prepay"]:
            res = ee.post_expense(self.ledger, self.ppbook, date=dt,
                                  vendor=profile.get("canonical_name", desc), signature=sig,
                                  headline=ref, amount=amt, currency="GBP", basis="accrual",
                                  prepay=self.prepay, client=None, cc=cc, rid=rid, profile=profile,
                                  entity=ENTITY, fcache=self.fcache, semantic=self.matcher)
            self.register.add_monthly(res["schedule_id"], dt, res["term"], amt,
                                      res["account"], "Prepayments",
                                      "release %s" % profile.get("canonical_name", desc)[:28])
            self._log(ref=bank_id, route="prepaid", standard="IAS 1", paragraph="IAS 1.27 (accrual)",
                      journal=[("Prepayments", str(amt), "dr"), ("Bank", str(amt), "cr")],
                      detail="%s over %d months (%s/mo)" % (ref, res["term"], res["monthly"]))
            return "prepaid"
        # 2d: expense now (cash-to-ghost keeps the bank reconciliation complete)
        fn, how = cc.classify(rid, ref, profile, ENTITY, self.fcache, self.client, semantic=self.matcher)
        rec = self.fcache.get("%s|%s" % (rid, cc.essence(ref)))
        self.sub.book_ghost(self.ledger, counterparty_id=cp, amount=amt, when=dt, desc=ref,
                            bank_id=bank_id, account=ee.FN_ACCT[fn], ifrs_classification="IAS_1_103",
                            created_by_rule=(rec or {}).get("reason", "IAS 1.103")[:160])
        self._log(ref=bank_id, route="expense", standard="IAS 1", paragraph="IAS 1.103",
                  detail="%s -> %s [%s]" % (ref, ee.FN_ACCT[fn], how),
                  journal=[(ee.FN_ACCT[fn], str(amt), "dr"), ("Bank", str(amt), "cr")],
                  rejections=kr.get("rejections", []))
        return "expense"

    def _shadow(self, bank_id, desc, cp, kr):
        krec = next((d for d in kr["decisions"] if d.get("layer") == "recognition"), None)
        tag = kr["status"] if kr["status"] != "OK" else \
            (("CAPITALISE " + krec["account"]) if krec and krec["effect"] == "CAPITALISE" else "EXPENSE")
        with open(self._paths["shadow"], "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"bank_id": bank_id, "desc": desc, "kernel": tag,
                                 "missing": kr.get("missing", [])}) + "\n")
        if kr["status"] == "HALT":
            self.halts[bank_id] = {"desc": desc, "counterparty": cp,
                                   "missing": kr.get("missing", []), "ask": kr.get("ask", "")}
        else:
            self.halts.pop(bank_id, None)

    # ---------- the review loop: answers become user-evidence facts ----------
    def answer(self, counterparty, **facts):
        cur = self.answers.get(counterparty, {"_source": "user"})
        cur.update(facts)
        self.answers[counterparty] = cur
        self._save("answers", self.answers)
        return cur

    # ---------- the continuous close ----------
    def close(self, as_of=None):
        as_of = str(as_of or date.today())[:10]
        posted = self.register.tick(self.ledger, as_of)
        checks = self.verify()
        bad = [c for c in checks if not c[1]]
        if bad:
            raise AssertionError("CLOSE BLOCKED — invariants failed: " +
                                 "; ".join("%s (%s)" % (c[0], c[2]) for c in bad))
        return {"as_of": as_of, "legs_posted": len(posted), "checks": checks}

    def verify(self):
        rows, tdr, tcr = self.ledger.trial_balance()
        total = self.ledger.total("asset", "liability", "equity", "income", "expense")
        sections, ta, te, tl = ias1.sofp(self.ledger)
        ok_chain, n_chain, bad_at = self.decisions.verify()
        gl_pay = -self.ledger.balance("Trade payables")
        gl_pre = self.ledger.balance("Prepayments")
        return [
            ("Trial balance ties (Dr == Cr)", tdr == tcr, "%s vs %s" % (tdr, tcr)),
            ("Sum of all balances == 0", total == ZERO, str(total)),
            ("Subledger control == GL Trade payables",
             self.sub.control_balance() == gl_pay,
             "%s vs %s" % (self.sub.control_balance(), gl_pay)),
            ("Register prepay outstanding == GL Prepayments",
             self.register.outstanding(cr="Prepayments") == gl_pre,
             "%s vs %s" % (self.register.outstanding(cr="Prepayments"), gl_pre)),
            ("IAS 1 SOFP balances (A == E + L)", ta == te + tl, "%s vs %s" % (ta, te + tl)),
            ("Decision chain intact", ok_chain, "%d records%s" % (n_chain, "" if ok_chain else
                                                                  ", broken at line %s" % bad_at)),
        ]

    # ---------- statements ----------
    def statements(self, report_date=None):
        report_date = str(report_date or date.today())[:10]
        out = []
        emit = out.append
        rows, tdr, tcr = self.ledger.trial_balance()
        emit("TRIAL BALANCE")
        for acc, d, c in rows:
            emit("  %-28s%14s%14s" % (acc, ("%.2f" % d if d else ""), ("%.2f" % c if c else "")))
        emit("  %-28s%14.2f%14.2f   %s" % ("TOTALS", tdr, tcr, "TIES" if tdr == tcr else "OFF"))
        rev, cos, gross, below, op, oth = pr.statutory_pnl(self.ledger)
        emit("\nP&L — IAS 1 STATUTORY (by function)")
        emit("  Revenue %.2f | Cost of sales (%.2f) | Gross %.2f" % (rev, cos, gross))
        for cpt, v in below:
            emit("    %-36s(%.2f)" % (cpt, v))
        emit("  Operating profit %.2f -> Net %.2f" % (op, op + oth))
        emit("")
        ias1.render(self.ledger, report_date, self.sub, out=emit)
        return "\n".join(out)

    # ---------- audit evidence pack ----------
    def audit_pack(self, outdir=None):
        outdir = outdir or os.path.join(self.root, "audit_pack")
        os.makedirs(outdir, exist_ok=True)
        with open(os.path.join(outdir, "statements.txt"), "w", encoding="utf-8") as fh:
            fh.write(self.statements())
        with open(os.path.join(outdir, "invariants.txt"), "w", encoding="utf-8") as fh:
            for name, ok, detail in self.verify():
                fh.write("%-46s %s  (%s)\n" % (name, "OK" if ok else "FAIL", detail))
        rf = self.sub.rollforward()
        aging = self.sub.aging(str(date.today()))
        with open(os.path.join(outdir, "payables.txt"), "w", encoding="utf-8") as fh:
            fh.write("ROLL-FORWARD: raised %s - paid %s = closing %s (direct purchases %s)\n"
                     % (rf["invoices_raised"], rf["payments"], rf["closing"], rf["direct_purchases_memo"]))
            fh.write("AGING: " + " | ".join("%s %s" % kv for kv in aging.items()) + "\n")
        for src in ("journal.jsonl", "decisions.jsonl"):
            p = os.path.join(self._paths["books"], src)
            if os.path.exists(p):
                with open(p, encoding="utf-8") as s, \
                        open(os.path.join(outdir, src), "w", encoding="utf-8") as d:
                    d.write(s.read())
        ok, n, bad = self.decisions.verify()
        with open(os.path.join(outdir, "chain_verification.txt"), "w", encoding="utf-8") as fh:
            fh.write("decision chain: %s (%d records, knowledge pack %s)\n"
                     % ("INTACT" if ok else "BROKEN at %s" % bad, n, self.pack))
        return outdir

    # ---------- snapshot for Frontview / status ----------
    def snapshot(self):
        rf = self.sub.rollforward()
        shadow = []
        if os.path.exists(self._paths["shadow"]):
            with open(self._paths["shadow"], encoding="utf-8") as fh:
                shadow = [json.loads(l) for l in fh if l.strip()][-20:]
        ok_chain, n_chain, _ = self.decisions.verify()
        return {
            "journal_entries": len(self.ledger.journal),
            "processed_bank_lines": len(self.processed),
            "vendors_known": len(self.mind.by_key) if hasattr(self.mind, "by_key") else "-",
            "learner_events": self.learner.log.count(),
            "learner_vendors": len(self.learner.model),
            "decision_records": n_chain, "chain_intact": ok_chain,
            "knowledge_pack": self.pack, "semantic": self.semantic,
            "halts": self.halts, "shadow_tail": shadow,
            "rollforward": {k: str(v) for k, v in rf.items()},
            "aging": {k: str(v) for k, v in self.sub.aging(str(date.today())).items()},
            "deferred": len(self.deferred),
            "checks": [(n, bool(ok), d) for n, ok, d in self.verify()],
        }
