"""The transaction lifecycle — IMPLEMENTED. Pepper as a system, not a demo.

    invoices  -> Path 1: open payables (accrual)
    bank feed -> dedupe -> resolve vendor -> learner capture -> kernel shadow
              -> settle open payable | IAS 16 capitalise | prepayment | expense (ghost)
    close     -> Temporal Register tick -> INVARIANTS -> SEAL -> ANCHOR (git + RFC 3161)

SEALED BOOKS: the journal and the decision log are both HMAC hash chains under the Pepper
root key (DPAPI-protected). Every journal entry must carry a decision id — the ledger
REFUSES unattributed postings — and `verify_books` asserts the 1:1 cross-tie, so there is
no entry without a decision and no decision that lies about its entry. Each close writes a
SEAL record and anchors it externally (git commit/push + an RFC 3161 timestamp token from
a public TSA — only a 32-byte hash ever leaves the machine).

The current classifier remains the authoritative decision-maker; the cognitive kernel runs
in SHADOW on every purchase (kernel_authoritative stays False until agreement earns it).
"""
import csv
import dataclasses
import hashlib
import contextlib
import json
import os
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP

from ..ledger import accounts as acct
from ..ledger import chart as chrt
from ..ledger import mortgage as mtg
from ..ledger import leases as lz
from ..ledger import assets as fa
from ..ledger import movements as mv
from ..ledger import domain_impls as di
from .. import serial as sz
from ..recognition import account_shape as ashape
from . import settlement, contracts, closing, consumption, policy, patterns, invoicing, period_gate as pg
from . import accountability
from . import identity
from . import foreign
from . import refunds
from . import client_money
from . import agency
from . import registers
from . import employee_benefits
from . import online_payments
from . import collections as dd_collections
from . import shadow as shadow_fx
from . import remittance
from . import equity
from ..ledger import fx
from .accountability import governed
from ..governance import access as acc
from .. import domains as dom
from .money import ZERO, money, _month_after
from ..ledger import close_steps as cs
from ..ledger import subledger as sl
from ..ledger import inventory as inv
from ..ledger import expense_engine as ee
from ..ledger import schedules as sch
from ..ledger import presentation as pr
from ..ledger import ias1
from ..ledger import posting
from ..ledger import cwip as cwipmod
from ..ledger import balance_history as bhist
from ..recognition import park_reason as prz
from ..recognition import tier as rtier
from ..recognition import cold_start as cold
from ..navigator import budget as bud
from ..mind import cost_classifier as cc
from ..mind import moduler as mdl
from ..mind import cost_assessment as ca
from .cost_review import CostReviewMixin
from ..unknown import is_unknown as _unknown
from ..mind import principle_memory as pm
from ..mind import router
from ..mind import prepayment as pp
from ..mind import semantic_matcher as smx
from ..mind import semantic_shadow as ssx
from ..mesh import vendor_mind as vm
from ..navigator import llm_client as llm
from ..navigator import predictive_learner as pl
from ..cognitive import kernel as ck
from ..governance import audit_log as al
from ..governance import anchor
from ..governance import crypto
from ..navigator import guard
from ..agents import immune_system as imm
from ..fer import normalizer as norm
from ..fer import events as fev
from ..fer import transfers as tfr
from ..fer import detectors as fdet
from ..fer import roles as frl
from ..fer import obligation as fob
from ..fer import reconciliation as frec
from ..revenue import ifrs15 as rev
from .. import config as cfg_mod

def _state_path(mind_dir, books_dir, name):
    """Where a per-entity state file lives now, moving it if it is still in the Mind.

    Returns the books/ path. If the old copy exists and the new one does not, it is MOVED
    - not copied, so there is exactly one file and no chance of two diverging while both
    look authoritative."""
    new = os.path.join(books_dir, name)
    old = os.path.join(mind_dir, name)
    if not os.path.exists(new) and os.path.exists(old):
        try:
            if not os.path.isdir(books_dir):
                os.makedirs(books_dir)
            os.replace(old, new)
        except OSError:
            return old          # cannot move (locked, read-only): keep working from it
    return new


class CloseBlocked(AssertionError):
    """The close refused, WITH the reasons as data.

    It used to be `raise AssertionError("CLOSE BLOCKED - " + "; ".join(...))`, which is
    fine for a person reading a terminal and useless to a close cockpit that wants to
    list three blockers and link each to the rows causing it. Re-parsing that string in
    the UI would be the kind of coupling that breaks the first time someone improves the
    wording.

    It subclasses AssertionError and str()s to the identical message, so every existing
    caller and test is unaffected; `.blockers` is the addition.

    Each blocker is {check, detail, kind} where kind is:
        step        a close step that BLOCKS (a leg in transit, a missing rate)
        invariant   a book that does not tie

    NOTE FOR THE API: close() POSTS the period's accruals before it evaluates any of
    this, and that is correct - those entries are real and belong in the period whether
    or not the close then succeeds. So "attempt the close and show me what stopped it"
    is the honest shape of the button, and there is no pure can-I-close query."""

    def __init__(self, blockers):
        self.blockers = list(blockers)
        AssertionError.__init__(self, self.message())

    def message(self):
        step = [b for b in self.blockers if b["kind"] == "step"]
        inv = [b for b in self.blockers if b["kind"] == "invariant"]
        if step:
            return "CLOSE BLOCKED - " + "; ".join(
                "%s: %s" % (b["check"], b["detail"]) for b in step)
        return "CLOSE BLOCKED - invariants failed: " + "; ".join(
            "%s (%s)" % (b["check"], b["detail"]) for b in inv)


#: WHY AN ORDINARY COST IS IN THESE BOOKS AT ALL.
#:
#: This was `IAS 1.103` alone — a paragraph about how to PRESENT expenses analysed by
#: function — standing as the entire authority for 920 postings across four companies. It
#: arrived as a default argument and became an audit trail, and it read perfectly: a real
#: paragraph of a real standard beside every row.
#:
#: A posting is a recognition act. IAS 1.27 is the paragraph that says so — the accrual
#: basis, under which a cost enters the books in the period it is incurred. IAS 1.103 still
#: belongs here, because choosing a FUNCTION caption really is a presentation decision, and
#: naming both is more honest than either alone.
_EXPENSE_BASIS = "IAS 1.27 (accrual basis) / IAS 1.103 (analysis by function)"

COA = {
    "Bank": "asset", "PPE": "asset", "Accumulated depreciation": "asset",
    "Capital work in progress": "asset",  # IAS 16.55: cost of an asset not yet in use
    "Lease and rental costs": "expense",  # IFRS for SMEs 20.15: operating lease payments
    "Intangible assets": "asset", "Accumulated amortisation": "asset",
    "Prepayments": "asset",
    "Suspense": "asset",                  # FER parking: unproven events live here, visibly;
    # WHAT A LENDER'S STATEMENT CAN REACH. A mortgage account posts interest, fees,
    # insurance and escrow, and the ledger refuses any account not in the chart — rightly,
    # since that guard is what stops a typo becoming a GL line. These are the lines the
    # mortgage handler is allowed to use, and nothing else.
    "Interest expense": "expense",
    "Insurance": "expense",
    "Property taxes": "expense",
    "Property costs": "expense",
    # Escrow is an ASSET: money held by a third party against future tax and insurance,
    # still the entity's until it is disbursed and the cost is actually incurred.
    "Escrow account": "asset",
    "Mortgage payable": "liability",
    "Other income — gain on disposal": "income",     # IAS 16.68 — NOT revenue
    "Other expense — loss on disposal": "expense",
    "Other income — gain on lease termination": "income",
    "Other expense — loss on lease termination": "expense",
    "Right-of-use assets": "asset",
    "Accumulated depreciation — ROU": "asset",          # contra
    "Lease liabilities (non-current)": "liability",
    "Short-term lease expense": "expense",              # the 16.5 exemption lands here
    "Accrued interest": "liability",
    "Other own accounts": "asset",        # material items BLOCK the close
    "Petty cash": "asset",
    # Both exist so the scope veto has somewhere to POST TO rather than merely a reason
    # to refuse. A veto that stops a savings sweep reaching the P&L and then has no
    # account for it would park every one of them in Suspense, which trades a
    # misstatement for a backlog.
    "Investments": "asset",               # IFRS 9 — cash exchanged for a financial asset
    "Tax payable": "liability",           # IAS 12 / VAT / PAYE — settled, not incurred
    "Trade receivables": "asset",
    # IAS 2. Stock BOUGHT is an asset, not a cost — the cost arises when it is sold, and
    # is derived as opening + purchases - closing. Without this account every purchase
    # went straight to Cost of sales on the day it was paid for, which is why Close Router
    # showed £658,477 of revenue against £5,575,281 of "cost of sales" that was in fact
    # PURCHASES. See ledger/inventory.py.
    "Inventory": "asset",
    "Contract asset": "asset",                     # IFRS 15.107 (performance before right)
    "Processor clearing": "asset",                 # Stripe: gross sale -> fee -> payout
    "PayPal clearing": "asset",                    # one clearing PER processor: a recon
                                                   # gap stays attributable
    "Allowance for doubtful debts": "asset",       # contra-asset (ECL-ready)
    "Trade payables": "liability",
    "Deferred revenue": "liability",               # obligation not yet satisfied (IFRS 15)
    # BOTH ARE CONTRACT LIABILITIES; ONLY ONE IS RELEASED BY A CALENDAR.
    #
    # "Deferred revenue" is time-based: an annual plan raises it and the temporal register
    # releases a twelfth a month, which is why `verify` can assert the register and the GL
    # agree to the penny. A prepaid credit top-up is a contract liability too (IFRS 15.106)
    # but nothing about it is temporal — it is released when the credit is CONSUMED, so it
    # has no schedule and no register legs at all.
    #
    # Sharing one account made those two facts contradict each other: 217,041.47 of Close
    # Router top-ups sat in Deferred revenue that the register had never heard of, and the
    # close was blocked by an invariant that was right. Widening the invariant to tolerate
    # the gap would have destroyed the only check that proves time-based deferral works.
    # Separate accounts keep it exact, keep `controls._deferred_released` from eventually
    # reporting prepaid credit as a liability nobody ever releases, and disaggregate the
    # contract liability on the face of the balance sheet — which IFRS 15.105 wants anyway.
    "Contract liability — credits": "liability",   # IFRS 15.106 — released on consumption
    # CASH IN, OBLIGATION UNKNOWN. A receipt we can attribute to a customer but not yet to
    # an invoice: a liability until it is applied, never revenue and never a receivable.
    "Unapplied customer receipts": "liability",    # IFRS 15.106
    "Refund liability": "liability",               # IFRS 15.55 - see refunds.py
    "Client money payable": "liability",           # IAS 32.11 - see client_money.py
    "Due to principals (agency)": "liability",     # IFRS 15.B36 - see agency.py
    "Withholding tax payable": "liability",        # withheld from a principal - agency.py
    "Hire purchase liability": "liability",        # IFRS 9 - see registers.py
    # IFRS for SMEs 28.3 - see employee_benefits.py
    "Accrued employee benefits": "liability",
    "Long-term employee benefit obligations": "liability",
    "Owner's funding": "equity", "Retained earnings": "equity",
    # shares issued: par value to share capital, the rest to premium (equity.py)
    "Share capital": "equity", "Share premium": "equity",
    "Land": "asset",                               # IFRS for SMEs 17.16 - not depreciated
    "Owner's drawings": "equity",                  # contra-equity
    "Revenue": "income", "Other Income": "income",
    "Sales returns": "income",                     # contra-revenue (debit-normal)
    "Discounts allowed": "income",                 # contra-revenue (debit-normal)
    "Discounts received": "income",
    # A COST WHOSE FUNCTION IS UNKNOWN IS STILL A COST. It belongs in the P&L, in the
    # period the money was spent — what is unresolved is only WHICH CAPTION reports it.
    # Parking the whole payment in Suspense treated "I don't know where to file this" as
    # "I don't know what this is", and the second is a much bigger claim. Holding it here
    # keeps the bank reconciliation complete and the profit honest while the question
    # stays open, and `_cost_review_checks` blocks the close until the account is empty,
    # so it can never quietly become a permanent home. See mind/cost_assessment.py.
    "Expenses awaiting allocation": "expense",
    "Cost of sales": "expense", "Payment processing fees": "expense",
    "Research and development": "expense",
    "Selling and marketing": "expense", "Distribution": "expense",
    "Administration": "expense", "Staff costs": "expense",
    "Bank charges": "expense", "Finance costs": "expense", "Depreciation": "expense",
    "Amortisation": "expense",
    # IAS 21.28 / s30.10 - exchange differences on monetary items go to profit or loss;
    # 21.52(a) / s30.25(a) require the amount disclosed, so it has its own line.
    "Foreign exchange gains/(losses)": "expense",
}
# CONTRA accounts (founder's rulebook): they deliberately run AGAINST their family's
# normal side — returns and discounts are debit-normal income, accumulated
# depreciation is credit-normal asset, drawings are debit-normal equity.
CONTRA = ("Accumulated depreciation — ROU","Accumulated depreciation", "Accumulated amortisation", "Sales returns",
          "Discounts allowed", "Allowance for doubtful debts", "Owner's drawings")
NB_EXEMPT = ("Suspense", "Bank", "Foreign exchange gains/(losses)")          # legitimate swingers: parking / overdraft
# Revenue purity: ONLY customer events may credit Revenue — a SaaS selling its own
# PPE books a gain in Other Income, never turnover. Routes allowed to touch it:
REVENUE_ROUTES = {"revenue_payout", "revenue", "close_tick", "reversal",
                  "suspense_resolved", "invoice_open", "contract", "customer_receipt",
                  # an agent's revenue IS its commission (IFRS 15.B36) - agency.py
                  "agency_commission",
                  # income a processor earned for the entity, per its advice - remittance.py
                  "remittance_earned"}
#: The contract liability that time does not touch (IFRS 15.106). Named once so the
#: posting side and the account-type map cannot drift; see ACCOUNT_TYPES for why it is
#: not simply Deferred revenue.
CREDITS_ACCOUNT = "Contract liability — credits"
# NOT DEFINED HERE ANY MORE. The charge side (a driver) and the payout side (this file)
# have to name the same clearing account, and two copies of the map is precisely how they
# stopped doing so — see the note on CLEARING_BY_PROVIDER in processors/base.py. Every
# account it can name must appear in ACCOUNT_TYPES above.
from ..processors.base import CLEARING_BY_PROVIDER      # noqa: E402  (one source of truth)

def _provider_of(description, profile):
    """Which payment processor sent this money, ASKED OF THE MESH — or None.

    Not a list of names in this file. `global_vendor_library.json` already records
    `business_type: "payment processor"` against Stripe, PayPal and GoCardless, and the
    right fix for Wise and Revolut was to teach the mesh rather than to hardcode them
    somewhere else. A second list here would be a second thing to keep in step, and the
    weaker one would win the first time they disagreed."""
    prof = profile(description) or {}
    if "payment" not in str(prof.get("business_type") or "").lower():
        return None
    # the vendor's own key is the name to ask about: "upload the WISE reconciliation", not
    # "upload the processor reconciliation". `canonical_name` is the raw narrative, which
    # carries the payout reference and would make every row its own to-do.
    sig = vm.raw_signature(description or "")
    return (sig.split(" ")[0] if sig else "") or "processor"
_CHARGE_DIGITS = __import__("re").compile(r"\d+")


def _charge_key(txn):
    """Account + narrative shape. Digits are flattened so `FEE 07/26` and `FEE 08/26`
    are recognised as the same standing charge, and the amount is deliberately NOT in
    the key: a fee that rises with inflation is still the same arrangement."""
    aid = getattr(txn, "account_id", "") or ""
    desc = _CHARGE_DIGITS.sub("#", str(getattr(txn, "description", "") or "").upper())
    return (aid + "|" + desc) if aid and desc else ""


GOODS = ("manufactur", "retail", "electronics", "hardware", "furniture", "equipment",
         "wholesale", "distributor", "goods", "appliance", "computer")
#: COUNTERPARTIES THROUGH WHOM AN ENTITY ACQUIRES A FINANCIAL ASSET, and the reason this
#: tuple has to be tested FIRST.
#:
#: `_is_service` joins business_type and sells into one string and asks whether any
#: SERVICE word appears in it. IG Markets came back from the mesh perfectly identified —
#: business_type "financial services", sells ["trading", "CFDs", "spread betting"],
#: is_platform true — and the substring "service" inside "financial serviceS" made it a
#: consumed service. 170,299.78 of AstraZeneca and Diageo shares went to the cost
#: classifier to be given an operating-expense caption.
#:
#: A broker sells a service; buying SHARES through one is not buying that service. The
#: distinction is what the money bought, and no amount of lexicon on the counterparty
#: settles it — so a financial counterparty is neither goods nor service here, and the
#: payment is put to the owner as the INVESTMENT question the Mind already declares.
FINANCIAL = ("brokerage", "broker", "stockbroker", "securities", "investment platform",
             "trading platform", "spread betting", "cfd", "contract for difference",
             "share dealing", "stock trading", "wealth management", "fund manager",
             "asset management", "custodian", "financial services", "financial service")
import re as _re_fin
_NOT_FIN_BROKER = _re_fin.compile(r"\b(customs|freight|shipping|insurance|mortgage|energy|"
                                  r"business|property|real estate|ship)\s*(clearance\s*)?"
                                  r"broker", _re_fin.I)
SERVICE = ("software", "saas", "cloud", "hosting", "technology", "coworking", "telecom",
           "advertis", "marketing", "consult", "account", "legal", "agency", "subscription",
           "recruit", "insurance", "research", "service", "api", "platform", "analytics",
           # consumption vendors (enrichment-era categories): what they sell is consumed,
           # never capitalised — a flight is not PPE (live test #3 postmortem)
           "airline", "flight", "travel", "hotel", "hospitality", "accommodation",
           "railway", "rail", "train", "transport", "transit", "taxi", "ride",
           "restaurant", "cafe", "coffee", "food", "grocery", "supermarket", "bakery",
           "takeaway", "bar", "pub", "entertainment", "cinema", "leisure", "gym",
           "fitness", "pharmacy", "education", "university", "charity", "utility",
           "utilities", "energy", "water", "council", "nightclub")
# OBLIGATION ENGINE (founder's ruling): the accounting follows the obligation's
# lifecycle, never the payment instrument — see fer/obligation.py. Trade payables /
# receivables move ONLY when an obligation is OBSERVED outstanding (a captured
# invoice); a bank line that already shows settlement posts direct.
# entity profile, PPE life, review threshold, currency and policy elections now live in
# pepper.config.json (config.load) — per-tenant, no longer hardcoded here.



class Pepper(CostReviewMixin, settlement.SettlementMixin, contracts.ContractsMixin,
             consumption.ConsumptionMixin, closing.ClosingMixin, policy.PolicyMixin,
             patterns.PatternMixin, invoicing.InvoicingMixin,
             accountability.AccountabilityMixin, identity.IdentityMixin,
             foreign.ForeignCurrencyMixin, refunds.ProcessorRefundMixin,
             client_money.ClientMoneyMixin, agency.AgencyMixin,
             registers.RegisterMixin, employee_benefits.EmployeeBenefitsMixin,
             online_payments.OnlinePaymentsMixin, dd_collections.CollectionsMixin,
             shadow_fx.ShadowCurrencyMixin, remittance.RemittanceMixin,
             equity.EquityMixin):
    def __init__(self, root, use_llm=True):
        self.root = root
        tm, bk = os.path.join(root, "the_mind"), os.path.join(root, "books")
        os.makedirs(bk, exist_ok=True)
        self.cfg = cfg_mod.load(root)                 # per-tenant settings (was hardcoded)
        self.policy = ck.Policy(functional_currency=self.cfg.functional_currency,
                                **self.cfg.policy)    # client accounting-policy elections
        self.secret = crypto.get_secret(root)
        # THE ACCOUNT REGISTER, and the per-account GL controls it implies.
        #
        # Every posting used to land on one hard-coded "Bank". A business has 3.5 accounts
        # on average and up to 6, and a credit card is a LIABILITY — IAS 1.66 will not let
        # it share a line with cash. So the chart is COA plus one control per registered
        # account, built before the ledger so the ledger accepts postings to them.
        self.accounts = acct.AccountRegister(os.path.join(bk, "accounts.json"))
        # THE ENTITY'S OWN CHART. Optional: with no chart.json this is the default COA and
        # nothing changes. With one, the tenant's account NAMES extend the chart and its
        # `postings` block redirects each event onto them — which is what lets the engine
        # keep books for a company that calls it "Merchant fees" instead of "Bank charges".
        # It lives in the entity ROOT, not `the_mind`, because a chart is the most
        # per-entity thing there is and shared-directory state is a mistake already paid for.
        self.chart = chrt.EntityChart.load(root)
        chart = self.chart.coa(COA)
        chart[ca.ACCOUNT] = "expense"
        chart.update(dom.Registry(list(di.ALL)).chart())   # every domain's own GL lines
        chart.update(self.accounts.gl_accounts())
        chart.setdefault("Transfers in transit", "asset")   # unpaired leg parking, phase 1
        chart.update(foreign.clearing_accounts(bk))   # a processor's EUR/USD clearing (IAS 21)
        self.ledger = posting.ChainedLedger(chart, os.path.join(bk, "journal.jsonl"),
                                            secret=self.secret, contra=CONTRA)
        # EVERY CASH LINE NAMES ITS OWN ACCOUNT. See posting.ChainedLedger._check_cash.
        self._bind_cash()
        # AN ENTITY MAY NAME ITS OWN ACCOUNTS, so it may also say where they present.
        # Without this a tenant account would hit the mapping exception on every report.
        self.ledger.captions = dict((acc, self.chart.caption_of(acc)) for acc in chart
                                    if self.chart.caption_of(acc))
        # PER-ENTITY STATE BELONGS IN books/, NOT IN THE SHARED MIND.
        #
        # These three lived in `the_mind/` - the directory that holds PRINCIPLES, events,
        # dialects and the vendor library, i.e. knowledge shared by every tenant. A
        # subledger is the opposite of shared: it is one company's open payables. The
        # audit found it, and the corpus run proved it, with two invariants failing on
        # balances no transaction in that company had created:
        #
        #     Trade payables 500.00 vs 0.00     Prepayments 66.00 vs 0.00
        #
        # It became load-bearing when `for_entity` arrived: tenants are meant to SHARE a
        # Mind, so leaving state there would have made every tenant share one subledger -
        # a data leak rather than a stale balance.
        #
        # Migrated rather than reset: an existing install's open items move with it.
        self.sub = sl.CounterpartySubledger(_state_path(tm, bk, "subledger.json"))
        self.register = sch.TemporalRegister(_state_path(tm, bk, "temporal_register.json"))
        self.mind = vm.VendorMind(os.path.join(tm, "vendor_mind.jsonl"))
        self.fcache = cc.FunctionCache(os.path.join(tm, "cost_function_learned.jsonl"))
        self.learner = pl.PredictiveLearner(os.path.join(tm, "navigation_log.jsonl"),
                                            os.path.join(tm, "vendor_model.json"),
                                            cutover=True)   # serve locally ONLY per-vendor
                                                            # trusted (>=8 shadowed @ >=95%)
        self.catalogue = pp.PricingCatalogue(os.path.join(tm, "vendor_pricing_learned.jsonl"),
                                             os.path.join(tm, "vendor_pricing.json"))
        self.prepay = pp.PrepaymentModule(self.catalogue)
        self.ppbook = pp.PrepaymentBook(_state_path(tm, bk, "prepayment_book.json"))
        self.stock = inv.InventoryBook(os.path.join(bk, "inventory.json"))
        self.mind_dir = tm
        self.moduler_cache = mdl.Cache(os.path.join(bk, "moduler_cache.json"))
        self.ias16 = pm.load_principles(os.path.join(tm, "principles", "ias16"))
        p38 = os.path.join(tm, "principles", "ias38")
        self.ias38 = pm.load_principles(p38) if os.path.isdir(p38) else []
        self.ias38_cache = pm.LearnedCache(os.path.join(p38, "_learned.jsonl"))
        self.decisions = al.DecisionLog(os.path.join(bk, "decisions.jsonl"), secret=self.secret)
        # WHO MAY DO WHAT, and the chained log of what each person did (governance.access)
        self.access = acc.AccessControl(bk, secret=self.secret)
        self.pack = al.knowledge_pack_version(os.path.join(tm, "principles"))
        with open(os.path.join(tm, "global_vendor_library.json"), encoding="utf-8") as fh:
            self.lib = json.load(fh)["vendors"]
        self.client = None
        if use_llm:
            try:                                       # THE SWITCHBOARD: DeepSeek primary,
                from ..navigator import switchboard as _sb   # local lanes only by earned
                self.client = _sb.Switchboard(root, self.cfg)  # licence, sensitive fails
            except Exception:                          # closed — see navigator/switchboard
                self.client = None
        try:
            self.matcher = smx.from_openai(cc.load_principles(),
                                           api_key=crypto.get_api_key(root, "openai"),
                                           vector_cache=os.path.join(tm, "rule_vectors_openai.json"))
            self.semantic = "openai"
        except Exception:
            self.matcher = smx.SemanticMatcher(cc.load_principles(), smx.HashingEmbedder())
            self.semantic = "hashing"
        # DUAL-RUN (founder's rule): a candidate embedder runs alongside and is LOGGED,
        # never obeyed. Production picks from the accumulated log, not from a hunch.
        self.semantic_shadow = None
        shadow_cfg = getattr(self.cfg, "semantic_shadow", None) or {}
        if shadow_cfg.get("model"):
            try:
                # A candidate's cosine scale is ITS OWN. Inheriting the incumbent's
                # thresholds made the shadow log measure scale mismatch rather than
                # disagreement — 306 of 916 "overconfident" verdicts were the wrong
                # threshold. Default 0.510/0.050 is where mxbai commits 32 times against
                # the incumbent's 35: same appetite, so a divergence is a real one.
                cand = smx.from_openai(
                    cc.load_principles(), api_key=shadow_cfg.get("key", "local"),
                    model=shadow_cfg["model"],
                    base_url=shadow_cfg.get("base_url", "http://127.0.0.1:11434/v1"),
                    threshold=float(shadow_cfg.get("threshold", 0.510)),
                    margin=float(shadow_cfg.get("margin", 0.050)),
                    vector_cache=os.path.join(tm, "rule_vectors_shadow.json"))
                self.matcher = ssx.ShadowMatcher(
                    self.matcher, cand, os.path.join(tm, "semantic_shadow.jsonl"), "fn")
                self.semantic_shadow = shadow_cfg["model"]
            except Exception:                    # a candidate that will not load must
                self.semantic_shadow = None      # never stop the books opening
        # semantic rung for the IAS 16 injector: embed the recognition principles so a
        # paraphrase with no trigger word ("ergonomic sitting solution") still finds its rule
        adapted = [{"id": p.id, "function": p.effect, "caption": p.name + " " + p.description,
                    "why": p.text[:400], "triggers": p.triggers} for p in self.ias16]
        try:
            # calibrated on live probes: rule captions are short, so absolute cosines run low
            # (right answer at 0.21) — but a WRONG capitalisation ("annual repainting", top-1
            # CAPITALISE by 0.03) must abstain, hence low threshold + WIDE margin.
            th, mg = (0.18, 0.06) if self.semantic == "openai" else (0.18, 0.05)
            self.ias16_sem = smx.SemanticMatcher(adapted, embedder=self.matcher.embedder,
                                                 threshold=th, margin=mg,
                                                 vector_cache=os.path.join(tm, "rule_vectors_ias16.json"))
        except Exception:
            self.ias16_sem = smx.SemanticMatcher(
                adapted, smx.HashingEmbedder(), threshold=0.18, margin=0.05)

        try:
            # ...and mirror THIS rung too. `matcher.embedder` is deliberately the ACTIVE
            # one, so building from it silently left ias16 unshadowed — the rung that
            # decides capitalisation was the one never being measured.
            cand_emb = getattr(self.matcher, "shadow_embedder", None)
            if cand_emb is not None:
                cand16 = smx.SemanticMatcher(
                    adapted, embedder=cand_emb,
                    threshold=float(shadow_cfg.get("ias16_threshold", th)),
                    margin=float(shadow_cfg.get("ias16_margin", mg)),
                    vector_cache=os.path.join(tm, "rule_vectors_shadow_ias16.json"))
                self.ias16_sem = ssx.ShadowMatcher(
                    self.ias16_sem, cand16,
                    os.path.join(tm, "semantic_shadow.jsonl"), "ias16")
        except Exception:
            pass                                         # shadow cannot degrade active
        # the injector's memory: learned cache (poison-proof). The refiner is built
        # PER PURCHASE so it carries the enriched vendor as context (never bare strings)
        self.ias16_cache = pm.LearnedCache(os.path.join(tm, "principles", "ias16", "_learned.jsonl"))
        self.clerk = ck.ParsingClerk(client=self.client)
        self.immune = imm.ImmuneSystem(os.path.join(bk, "immune.json"))
        # ---- FER: Financial Event Reconstruction (rail data -> proven economic events) ----
        self.dialects = norm.load_dialects(os.path.join(tm, "bank_dialects"))
        self.registry = fev.load_events(os.path.join(tm, "events"))
        # THE ROLE DECK — recognition as data. Loaded from the Mind beside the events,
        # because that is what it is: knowledge, editable by the founder, and grown by
        # the minter as new counterparties are met.
        self.deck = frl.Deck.load(tm)
        # THE MINTER grows the deck as new counterparties are met. It asks a model only
        # after a signature has been seen three times, and only ever which of the
        # founder's declared roles it is — never what to do about it.
        self.minter = frl.Minter(
            self.deck,
            ask_role=(frl.clerk_asker(self.client.lane("counterparty_role"), self.deck.roles)
                      if (self.client is not None and hasattr(self.client, "lane")
                          and self.deck.roles) else None),
            review=lambda sig, role, detail: self._flag(
                "deck:" + sig, sig, "role_card_minted", "%s -> %s (%s)" % (sig, role, detail),
                ZERO))
        # The entity's overrides are applied to the loaded registry BEFORE lint, so the
        # linter validates what the books will actually use — not the defaults it replaced.
        self.chart.apply(self.registry, self.ledger.coa)
        self.event_lint = fev.lint(self.registry, self.ledger.coa) +             ["chart: " + p for p in self.chart.problems] +             ["role deck: " + p for p in self.deck.problems] +             ["%s is enabled in the Mind and nothing can fire it" % n
             for n in self.deck.unreachable(self.registry, fdet.STRUCTURAL)]
        self.events_log = al.DecisionLog(os.path.join(bk, "events.jsonl"),   # SEPARATE chain
                                         secret=self.secret)                 # (founder ruling)
        if self.client is not None and hasattr(self.client, "events_log"):
            self.client.events_log = self.events_log   # route activations get chained
        self.recon = fdet.Reconstructor(
            self.registry,
            own_accounts=self.cfg.own_accounts,
            # WHOLE WORDS, FROM THE THING THAT KNOWS. The register was built to replace the
            # config substring list and was never wired to the detectors that still used it.
            account_probe=lambda t: (
                lambda a: a.account_id if a else None)(
                    self.accounts.match_alias(t.description + " " + t.reference,
                                              getattr(self, "entity_id", ""))),
            payout_providers=self.cfg.payout_providers,
            settle_probe=lambda t: self.sub.match_open(self._cp(t.description), t.magnitude,
                                                       t.date, t.reference, self.matcher),
            # the subledger first (an accrued receivable), then our own invoice
            # register (an invoice issued on the settlement basis): either way the
            # receipt quotes a document WE issued, which is structural evidence
            receivable_probe=lambda t: (self.sub.match_open_receivable(
                self._cp(t.description), t.magnitude, t.date, t.reference)
                or self.match_issued_invoice(t)),
            merchant_probe=self._merchant_probe,
            purchase_probe=self._cost_purchase_probe,
            history_probe=lambda cp: self.immune.state.get(cp, {}).get("recent", []),
            # THE ACCOUNT'S BALANCE HISTORY, so the interest arithmetic has something to
            # re-derive a charge from. Cumulative and persisted — never from the ledger,
            # which would be the engine checking its own homework.
            #
            # THE ROW BEING EXPLAINED IS EXCLUDED FROM ITS OWN EVIDENCE. A charge that
            # lands on the period end already carries zero days of time-weight, so today
            # this changes no number; a bank that posts interest on the 1st of the
            # following month would put it INSIDE the next window with real weight, and
            # then the charge would be helping to explain itself.
            balance_probe=lambda t: self.balances.series(t.account_id or "",
                                                         exclude=t.bank_id),
            # WALKED BY US, OR PRINTED BY THE BANK? Decides whether a tie earns `arith:`
            # (STRUCTURAL) or `consistency:` (PATTERN). See ledger/balance_history.py.
            printed_probe=lambda t: self.balances.is_printed(t.account_id or ""),
            # WHAT ONBOARDING DECLARED, not what the engine inferred. `account_shape.json`
            # holds a subtype derived from behaviour and must never be used here — a type
            # read out of the same rows it would be corroborating is one source agreeing
            # with itself.
            subtype_probe=lambda t: getattr(self.accounts.get(t.account_id or ""),
                                            "subtype", None),
            recurrence_probe=lambda t: (self.recurrence.get(_charge_key(t)) or 0),
            deck=self.deck)
        #: WHAT EACH ACCOUNT WAS WORTH, DAY BY DAY — cumulative across every statement
        #: this entity has ever ingested, and persisted, because a second statement
        #: continues an account rather than replacing it. Assigned per batch it was a
        #: fabricated past and the interest arithmetic never once tied against it.
        #: See ledger/balance_history.py, which carries the full account.
        self.balances = bhist.BalanceHistory(os.path.join(bk, "balance_history.json"))
        # IAS 21: rates a person declared, plus the ECB reference history shipped in the
        # mind (tools/fx_rates.py). Consulted at the ingest boundary and at close.
        self.rates = fx.RateRegister(os.path.join(bk, "fx_rates.json"),
                                     reference=os.path.join(tm, fx.ECB_FILE))
        self._paths = {"processed": os.path.join(bk, "processed.json"),
                       "cost_reviews": os.path.join(bk, "cost_reviews.json"),
                       "halts": os.path.join(bk, "halts.json"),
                       "answers": os.path.join(bk, "answers.json"),
                       "shadow": os.path.join(bk, "shadow.jsonl"),
                       "deferred": os.path.join(bk, "deferred.json"),
                       "suspense": os.path.join(bk, "suspense.json"),
                       "leases": os.path.join(bk, "leases.json"),
                       "feed_control": os.path.join(bk, "feed_control.json"),
                       "recurrence": os.path.join(bk, "recurrence.json"),
                       "series": os.path.join(bk, "series.json"),
                       # ROWS NOTHING WAS LEARNED ABOUT. Not suspense (a row we could
                       # not identify) and not todos (an identified row awaiting a
                       # document): these were never judged at all, and the remedy is to
                       # ask again rather than to ask anyone.
                       "retry": os.path.join(bk, "retry.json"),
                       "rejected": os.path.join(bk, "rejected.json"),
                       "unapplied": os.path.join(bk, "unapplied_receipts.json"),
                       "payroll_links": os.path.join(bk, "payroll_links.json"),
                       "completeness": os.path.join(bk, "completeness.json"),
                       # WHERE OUR WALK DISAGREES WITH A BALANCE THE BANK PRINTED.
                       # Written only when there is a break, so the file's existence is
                       # itself the signal.
                       "balance_breaks": os.path.join(bk, "balance_breaks.json"),
                       "account_shape": os.path.join(bk, "account_shape.json"),
                       "period_gate": os.path.join(bk, "period_gate.json"),
                       "todos": os.path.join(bk, "todos.json"),
                       "review": os.path.join(bk, "review.jsonl"),
                       "books": bk, "seals": os.path.join(root, "seals")}
        self.processed = set(self._load(self._paths["processed"], []))
        self.leases = self._load(self._paths["leases"], {})   # active leases, for settlement
        # WHAT THE FEED ITSELF SAID, kept apart from what the ledger did with it. This is
        # the only record in the books whose author is the bank rather than Pepper, and it
        # is what `Banking.invariants` judges the bank controls against.
        self.feed_control = self._load(self._paths["feed_control"], {})
        # HOW OFTEN EACH CHARGE HAS EVER BEEN SEEN. Cumulative and persisted for the same
        # reason `feed_control` is: a second statement CONTINUES an account rather than
        # replacing it. Counted per ingest batch it was useless — the runner ingests one
        # PERIOD at a time and a monthly charge appears once per period, so the count was
        # always 1 and the witness never fired.
        self.recurrence = self._load(self._paths["recurrence"], {})
        # series key -> the rows filed under it; what lets a parked row follow its
        # siblings once they are identified (patterns.py)
        self.series = self._load(self._paths["series"], {})
        self.retry = self._load(self._paths["retry"], {})
        # INPUT RECORDS REFUSED WITH A REASON. One of the four ends a row may reach; see
        # `completeness`.
        self.rejected = self._load(self._paths["rejected"], {})
        # RECEIPTS HELD AGAINST A CUSTOMER, WAITING FOR THEIR PAPERWORK. The GL control
        # "Unapplied customer receipts" is a live roll-up of this, asserted at close.
        self.unapplied = self._load(self._paths["unapplied"], {})
        # PAYEE (hashed) -> the payroll reference it was proved to be, and what it last
        # paid. The name is never stored; see settlement._payee_key.
        self.payroll_links = self._load(self._paths["payroll_links"], {})
        #: The date the opening position is as at, set by `post_opening_balances`
        #: and used by the balance history so the two cannot disagree about when
        #: these books begin. Empty until an opening is posted, and then the
        #: balance history falls back to inferring one.
        self._opening_as_of = ""
        # what each account BEHAVES like, against what onboarding declared it to be
        self.account_shape = self._load(self._paths["account_shape"], {})
        # what the OWNER must supply, one per thing. Not suspense: suspense is a row
        # the engine could not identify, this is an identified row whose supporting
        # document has not arrived.
        self.todos = self._load(self._paths["todos"], {})
        # THE FIXED ASSET REGISTER. `PPE` in the GL is a roll-up of this, asserted at
        # close and never plugged — the same discipline as the counterparty subledger.
        self.assets = fa.AssetRegister(os.path.join(bk, "asset_register.json"))
        # CAPITAL WORK IN PROGRESS: an asset being built, whose cost arrives before it is
        # available for use. The GL control is a roll-up of this register (cwip.py).
        self.cwip = cwipmod.CwipRegister(os.path.join(bk, "cwip.json"))
        # THE DOMAIN REGISTRY. Chart additions, close invariants, movement-note accounts,
        # route mappings and the liveness sweep are ASSEMBLED from here rather than
        # hardcoded in five different places. Adding a domain wires all five at once; a
        # domain that forgets one is reported by `missing_obligations()` instead of
        # discovered by an audit a month later.
        self.domains = dom.Registry(list(di.ALL))
        self.halts = self._load(self._paths["halts"], {})
        self.answers = self._load(self._paths["answers"], {})
        self.cost_reviews = self._load(self._paths["cost_reviews"], {})
        self.deferred = self._load(self._paths["deferred"], [])     # legacy (pre-FER) display
        self.suspense = self._load(self._paths["suspense"], {})
        self.contracts = rev.ContractRegistry(os.path.join(bk, "revenue_contracts.json"))
        # OFF by default for a continuous live feed.  Once a caller opens a period,
        # however, this persisted gate is the ingestion boundary: July cannot leak into
        # an unfinished June close merely because both months arrived in one export.
        # STRICT UNLESS THE BOOKS SAY OTHERWISE. The mode belongs to the gate, not to
        # whichever loop is driving: a restriction only a runner applies is one every
        # other entry point bypasses by not knowing about it. `require_mode` then refuses
        # a SILENT switch on books that already have periods in them.
        self.period_gate = pg.PeriodGate(
            self._paths["period_gate"],
            mode=getattr(self.cfg, "period_mode", None) or pg.PeriodGate.STRICT)
        self.enrich_failures = 0                       # per-run counter (status shows it)

    # ---------- state helpers ----------
    @staticmethod
    def _load(path, default):
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                return json.load(fh)
        return default

    # ---------- the accounting calendar -----------------------------------------
    def begin_period(self, as_of):
        """Open the next calendar month for posting.

        The gate is explicit so existing continuous users are not silently moved to a
        calendar workflow.  A caller that opts in gets the stronger contract: source
        events after this month are refused, and the next month cannot open until this
        one has passed every close check.

        THE MONTH JUST FINISHED IS ACCRUED FIRST. Depreciation, revenue releases and
        prepayment releases are scheduled legs that used to post only when a month CLOSED
        - and only the earliest open month can close. One blocked July therefore froze
        every later month's accruals: on a full Close Router run 3,076 depreciation charges
        (508,419.88) were due and 7 (68.41) posted, and the revenue releases stopped at the
        same wall. August's depreciation belongs in August whether or not July's questions
        are answered, so opening the next month posts every leg due through the month
        before it. Idempotent: `tick` only posts legs not yet posted. Sealing is untouched
        and still requires every check.
        """
        latest = self.period_gate.active_through
        if latest and str(as_of)[:10] > latest:
            self.accrue_through(latest)
        self.register.flush()
        return self.period_gate.begin(as_of)

    def accrue_through(self, as_of):
        """Post every scheduled leg dated on or before `as_of` into its own month.

        A period accrual, not a close: nothing is sealed and no invariant is judged. It is
        the same `tick` the close runs, so the two can never disagree about what is due."""
        posted, _did = self.tick_schedules(as_of)
        return posted

    def count_stock(self, as_of, closing):
        """A person counted the stock at a period end — IAS 2.36(b).

        EVIDENCE, NOT A SETTING. This is somebody asserting what was physically there on a
        date, and it decides the cost of sales for the period, so it is chained into the
        decision log like any other human input. The close derives the expense; this only
        records what was counted."""
        period = pg.month_end(as_of)
        amount = money(Decimal(str(closing)))
        if amount < ZERO:
            raise ValueError("closing stock cannot be negative: %s" % amount)
        self.stock.count(period, amount)
        self._log(route="stock_count", ref=period, standard="IAS 2",
                  paragraph="IAS 2.36(b) — closing inventory, counted",
                  detail="closing %s (opening %s + purchases %s)"
                         % (amount, self.stock.opening(period),
                            self.stock.purchases(period)))
        return {"period": period, "opening": self.stock.opening(period),
                "purchases": self.stock.purchases(period), "closing": amount,
                "cost_of_sales": self.stock.cost_of_sales(period)}

    def period_status(self):
        """The current close boundary, suitable for a runner or close cockpit.

        `open_periods` is the honest picture now that several months can be open at once:
        a cockpit showing only the latest would say "August" while July sat unfinished
        underneath it, which is the one thing the operator most needs to see."""
        return {"active_through": self.period_gate.active_through,
                "closed_through": self.period_gate.closed_through,
                "open_periods": self.period_gate.open_periods,
                "next_to_close": self.period_gate.earliest_open}

    def _require_active_period_rows(self, rows, source):
        for row in rows:
            self.period_gate.require_source_date(row.date, source)

    @classmethod
    def for_entity(cls, entity_id="", base=None, default_root=None, use_llm=True):
        """Resolve a tenant, construct its Pepper, AND BIND IT.

        The binding is the whole point. `bind_entity` has existed and been correct for a
        while, and nothing on the API path called it - so every request was judged against
        one globally configured business. A joinery firm's van and a SaaS laptop met the
        same capitalisation floor, and every tenant shared the cost-function cache key
        that was supposed to keep them apart.

        Resolving without binding would have been the same bug with a router in front of
        it, which is why these are one call and not two."""
        from .. import entities as ent_mod
        base = base or os.path.dirname(os.path.dirname(os.path.dirname(
            os.path.dirname(os.path.abspath(__file__)))))
        reg = ent_mod.Registry(base, default_root=default_root)
        ent = reg.resolve(entity_id)          # raises KeyError: unknown or suspended
        p = cls(ent.root, use_llm=use_llm)
        binding = ent.binding()
        if binding:
            p.bind_entity(**binding)
        p.entity_id = ent.entity_id
        p.entity_name = ent.name
        return p

    def bind_entity(self, description=None, capitalisation_floor=None,
                    legal_name=None, trading_names=None):
        """Bind WHOSE books these are, for the statement about to be ingested.

        `cfg.entity` is one string in pepper.config.json, and it is read in five places
        that decide accounting: the cost classifier's context, and the cache key that is
        supposed to keep one tenant's learned functions away from another's. With a
        single global value that isolation cannot happen — every tenant shares the key,
        and cost_classifier's own comment ("entity-scoped: functions never leak across
        tenants") describes an intention the configuration silently defeats.

        It also decided capitalisation wrongly for anyone who is not the configured
        entity. A joinery firm's van and a SaaS startup's laptop were both judged against
        "an AI/SaaS startup ... no physical inventory", and `capitalisation_floor` is
        likewise global while real businesses set their own — the test data alone spans
        £250 to £2,500.

        Binding is per-instance and explicit: a caller that does not bind gets exactly
        the old behaviour, so nothing silently changes for a single-tenant install.
        """
        kw = {}
        if description:
            kw["entity"] = str(description)
        if capitalisation_floor is not None:
            kw["capitalisation_floor"] = money(Decimal(str(capitalisation_floor)))
        if legal_name:
            kw["legal_name"] = str(legal_name)       # the name a bank writes, from onboarding
        if trading_names:
            kw["trading_names"] = tuple(trading_names)
        if kw:
            self.cfg = dataclasses.replace(self.cfg, **kw)
        # THE POLICY IN FORCE IS WRITTEN DOWN, not only held in memory - see
        # policy.record_policy for the £250-vs-£2,500 confusion this ends.
        self.record_policy()
        return self.cfg

    def register_account(self, account, save=True):
        """Declare an account the entity owns, AFTER the books already exist.

        The chart is built once at construction from the register, and the ledger raises
        `account not in chart` for anything it has not been told about. That is right —
        it is what stops a typo becoming a new GL line — but it made the register a
        construction-time-only thing, and accounts are not: a business connects a new
        bank feed in month seven, opens a savings account, takes a card. The account has
        to be addable while the books are live, with its control appearing in the chart
        at the same instant, or the first posting to it dies.

        Registering an account is also a POLICY act, not bookkeeping — it changes what
        "my own money" means, and therefore which movements are transfers rather than
        expenses. So it is recorded as its own decision rather than slipped in silently."""
        self.accounts.add(account, save=save)
        self.ledger.open_account(account.gl, account.family)
        self._bind_cash()
        self._log(kind="ACCOUNT_REGISTERED", account_id=account.account_id,
                  subtype=account.subtype, gl=account.gl, currency=account.currency,
                  basis="account register")
        return account















    # ---------- completeness: every input record reaches an END ----------
    def _end_of(self, bank_id):
        """-> (end, detail). The four ends an input record may reach, strongest proof
        first. Anything else is ("vanished", ...).

          rejected  refused with a reason (rejected.json)
          pending   a suspense item that says WHY it waits (reason / missing)
          linked    the second row of a two-row posting (a transfer's other leg)
          posted    a journal entry names this row as its source

        Proof is read from the books themselves - the journal's own `src` - never from
        `processed`, which only says a row was LOOKED AT. The two mortgage advances were
        in `processed` and in nothing else; that is how they disappeared."""
        if bank_id in self.rejected:
            return "rejected", self.rejected[bank_id].get("detail", "")
        item = self.suspense.get(bank_id)
        if item and item.get("state") in ("open", "retry"):
            why = item.get("reason") or item.get("missing")
            return ("pending", str(why)[:120]) if why else                 ("vanished", "pending with no reason recorded")
        if bank_id in self.ledger.linked_refs:
            return "linked", "posted with %s" % self.ledger.linked_refs[bank_id]
        if bank_id in self.ledger.posted_refs:
            return "posted", ""
        return "vanished", "no posting, link, pending item or rejection names this row"

    def _census(self, rows, summary):
        """Prove every row in the batch reached an end; record any that did not.

        A vanished row is a FINDING and a close blocker, never silently tolerated -
        "nothing may disappear" is checked, not assumed."""
        book = self._load(self._paths["completeness"], {}) or {}
        ends = dict(book.get("ends") or {})
        vanished = dict(book.get("vanished") or {})
        for t in rows:
            end, detail = self._end_of(t.bank_id)
            ends[end] = ends.get(end, 0) + 1
            if end == "vanished":
                vanished[t.bank_id] = {"date": t.date, "desc": (t.description or "")[:60],
                                       "amount": str(t.amount),
                                       "account_id": getattr(t, "account_id", "") or "",
                                       "why": detail}
                self._flag(t.bank_id, getattr(t, "account_id", "") or "?",
                           "input_record_vanished", detail, t.magnitude)
            else:
                vanished.pop(t.bank_id, None)
        book = {"ends": ends, "vanished": vanished}
        self._save("completeness", book)
        summary["completeness"] = {k: v for k, v in ends.items()}
        return book

    def _bind_cash(self):
        """Tell the ledger which GL lines are statement accounts, and whose. A loan with a
        related person has no statement - the bank line naming it is the source - so it
        is not one."""
        self.ledger.bind_cash({a.gl: a.account_id for a in self.accounts.accounts.values()
                               if not a.has_no_statement})

    def cash_gl_of(self, account_id):
        """The control for a DECLARED account id (a contract, a lease, a disposal that
        arrives without a bank row). Unknown -> the generic placeholder, which the ledger
        refuses once accounts are registered, so the omission surfaces as a refusal."""
        a = self.accounts.get(account_id) if account_id else None
        return a.gl if a else posting.GENERIC_CASH

    def bank_gl(self, txn=None):
        """The GL control for the account a row belongs to, or the default "Bank".

        Eighteen sites posted the literal "Bank". That was correct while an entity had
        one account and wrong the moment it had two: a credit-card payment credited cash
        that never moved, and a savings balance was indistinguishable from a current one.
        Unregistered rows still land on "Bank", so nothing changes for a single-account
        install."""
        aid = getattr(txn, "account_id", "") if txn is not None else ""
        a = self.accounts.get(aid) if aid else None
        return a.gl if a else "Bank"

    def _save(self, key, value):
        # ATOMIC, because the dashboard reads these files while the run is still writing
        # them. See `serial.write_json` — truncate-in-place is a race the moment there is a
        # second process, and `suspense.json` alone reached 1.3 MB mid-run.
        sz.write_json(self._paths[key], value, indent=1, default=str)

    def _log(self, **rec):
        rec.setdefault("ts", datetime.now(timezone.utc).isoformat())
        # WHO. The ledger already refuses an unattributed POSTING - that is the hard half
        # and it was done - but a decision id says which decision, not which person. For
        # an ERP that is the difference between auditable and audit-ready, and retrofitting
        # it after an API exists means changing every callsite twice.
        #
        # Stamped here because `_log` is the single funnel: all twenty-eight callsites,
        # including the ones deep inside ingest that no request handler will ever pass an
        # argument to, come through this one method.
        rec.setdefault("actor", self.actor)
        if rec["actor"] != acc.SYSTEM:
            # the person's name and role AS THEY WERE when they decided - a role changed
            # next month must not rewrite who had authority for this entry
            rec.setdefault("actor_name", self.access.describe(rec["actor"])[0])
            rec.setdefault("actor_role", self.access.describe(rec["actor"])[1])
        rec["pack"] = self.pack
        did = rec.get("decision_id")
        if did:
            rec.setdefault("journal", self.ledger.take(did))   # the lines ACTUALLY posted
        return self.decisions.append(rec)

    @property
    def actor(self):
        """Who is acting. Never empty: an anonymous actor is the same absence-as-success
        shape as an unattributed posting, and would read in the audit trail as though
        someone had been recorded."""
        return getattr(self, "_actor", None) or "system"

    @actor.setter
    def actor(self, who):
        who = (who or "").strip()
        if not who:
            raise ValueError("an actor must be named - use 'system' for engine-initiated "
                             "work, never an empty string")
        self._actor = who

    @contextlib.contextmanager
    def as_actor(self, who, channel=""):
        """Scope the actor to one request, and restore it afterwards even on failure.

        An API sets this per request. It is a context manager rather than an argument on
        every write method because the writes that matter most - the ones inside ingest -
        are not called by the request handler at all."""
        was, was_ch = getattr(self, "_actor", None), getattr(self, "_channel", "")
        self.actor = who
        self._channel = channel or was_ch
        try:
            yield self
        finally:
            self._actor, self._channel = was, was_ch

    def _flag(self, bank_id, counterparty, kind, detail, amount=None):
        """Immune-system / gate finding -> the review queue. Flags never block a posting."""
        with open(self._paths["review"], "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": datetime.now(timezone.utc).isoformat(),
                                 "bank_id": bank_id, "counterparty": counterparty,
                                 "kind": kind, "detail": detail,
                                 "amount": str(amount) if amount is not None else None}) + "\n")
        self._run_flags = getattr(self, "_run_flags", 0) + 1

    # ---------- vendor resolution (mesh -> library -> DeepSeek) ----------
    @staticmethod
    def _clean(d):
        return vm.without_reference_tail(d.split("*")[0].strip() or d.strip())

    def _lib_lookup(self, desc):
        """The library, matched on the LONGEST leading phrase that is actually a key.

        It used to try exactly two things: the whole signature, and its first word. A bank
        narrative almost never equals a library key — it carries a reference code, a city,
        a purpose — so the full-signature try missed by construction, and the first-word
        try can only ever reach a single-word key.

        44 of the 155 library keys are multi-word, and every one of them was unreachable.
        `BRITISH AIRWAYS FGKGQJ MWC BARCELONA` looked up 'british airways fgkgqj mwc
        barcelona' (miss) and then 'british' (miss), while 'british airways' sat in the
        file the whole time. Same for Regus, Royal Mail, Lex Autolease, HMRC PAYE NI.

        Walking the leading phrases longest-first also settles precedence the right way
        round: 'hmrc vat' beats 'hmrc' where both exist, so the specific key wins."""
        sig = vm.raw_signature(desc)
        if not sig:
            return None
        tokens = sig.split(" ")
        for n in range(len(tokens), 0, -1):
            hit = self.lib.get(" ".join(tokens[:n]))
            if hit:
                return hit
        return None

    def llm(self, task):
        """The task-tagged lane onto the Switchboard. Test fakes (no .lane) pass
        through untagged — clients stay dumb, discipline stays in one place."""
        c = self.client
        return c.lane(task) if hasattr(c, "lane") else c

    @staticmethod
    def _unenriched(profile):
        return (profile or {}).get("business_type") in (None, "", "unknown")

    #: Most enrichment calls a single batch may make. A corpus month is a few hundred
    #: distinct new merchants at the very worst; a number far above that means something
    #: is feeding rubbish at the enricher, and a cap turns a runaway into a short report
    #: rather than a bill.
    SEED_CALL_CAP = 250

    def _seed_unknown_merchants(self, rows):
        """Ask about merchants NOTHING has heard of, before detection runs. -> how many
        were identified.

        THIS BREAKS A CIRCLE, and the circle is the reason 53% of every parked row in the
        corpus was a household name.

            enrichment lives inside the purchase ladder
            the purchase ladder runs only on an EARNED merchant purchase
            earning one requires _merchant_probe to find the merchant
            the probe reads only the mesh and the library
            and the only way into the mesh was enrichment

        A vendor could not be learned without evidence and could not earn evidence without
        already being known. The library was the sole door — a fixed file — so Delta Air
        Lines, Tesco, NVIDIA, Cisco and Salesforce were unreachable by construction, and a
        15,000-row run made ONE api call. `tools/library_seed.py` names the disease in its
        own docstring and then widens the library instead, which is why it went unfixed.

        Neither of the two fixes that created it is wrong, and NEITHER IS BEING UNDONE:

          FER (d70304e) said an event must be EARNED — a bank fee must not become an
          invented vendor. Still true. Identifying a merchant here earns nothing on its
          own; the detectors still decide the event, and they run afterwards on exactly
          the evidence they always did.

          The enricher (8c90fe0) said a model must not conjure a business out of rail
          noise. Still true, and it is the very guarantee that makes this safe: the prompt
          instructs `canonical_name: null` for anything that is not a real merchant, and
          that was verified live against 'NON-STG TRANS FEE'. A null answer registers
          NOTHING, so the mesh stays clean and the fee detector still wins its rows.

        Ordering is deliberate. This runs BEFORE detection so that a merchant which is
        found is in the mesh when the detectors read it — not after, which would mean
        reversing postings already made. It cannot pre-empt the deterministic detectors,
        because it decides no events: it only answers "is this string a business, and
        which one".

        ONE CALL PER SIGNATURE, not per row. 254 parked rows at Close Router are a few
        dozen distinct merchants, and asking per row would be the same question hundreds
        of times."""
        if self.client is None:
            return 0
        wanted = {}
        for t in rows:
            desc = getattr(t, "description", "") or ""
            # A PERSON IS NEVER ASKED ABOUT. The name does not leave the machine, which is
            # the same rule the resolver keeps and the reason it is repeated here rather
            # than assumed from a caller.
            if not desc or vm.looks_personal(desc):
                continue
            if self._merchant_probe(t):
                continue                       # the mesh or the library already knows
            sig = vm.raw_signature(desc)
            if sig and sig not in wanted:
                wanted[sig] = t
        found = 0
        for sig, t in list(wanted.items())[:self.SEED_CALL_CAP]:
            desc = t.description
            try:
                prof = self._enrich_fn(self._ctx_of(t))(desc)
            except Exception:
                self.enrich_failures += 1      # visible, never silent
                continue
            # `_enrich_fn` falls back to {canonical_name: <raw>, business_type: unknown}
            # when the model declines. That is NOT an identification — registering it
            # would fossilise the string as a known vendor of unknown type and stop the
            # engine ever asking again, which is the 429-record bug this codebase already
            # paid for once.
            if self._unenriched(prof):
                continue
            self.mind.register(desc, prof.get("canonical_name") or self._clean(desc),
                               prof, "deepseek-seed")
            found += 1
        return found

    def _ctx_of(self, t):
        """The rail facts the feed already carries, for a context-aware prompt. Bare
        strings are what made the enricher hallucinate in the first place."""
        return {"country": getattr(t, "country", "") or "",
                "rail": getattr(t, "rail", "") or "",
                "amount": getattr(t, "amount", None)}

    def _merchant_probe(self, t):
        """Detector evidence: is this string a KNOWN merchant? Distinguishes an enriched
        mesh identity from a bare unknown record, so leaked noise can't masquerade."""
        k = self.mind.resolve(t.description)
        if k is not None:
            return "mesh-unenriched" if self._unenriched(k.get("profile")) else "mesh"
        return "library" if self._lib_lookup(t.description) else None

    def _enrich_fn(self, ctx=None):
        """Build the CONTEXT-AWARE enrichment call: the merchant string plus the rail
        facts the feed already knows (country, payment rail, amount). A non-merchant
        string must come back canonical_name=null, so rail noise can never gain a
        hallucinated business (the probe showed 'SAVE THE CHANGE' -> 'Nonprofit')."""
        ctx = ctx or {}

        def api_fn(raw):
            hints = "; ".join(h for h in (
                ("country: " + ctx["country"]) if ctx.get("country") else "",
                ("paid by: " + str(ctx["rail"]).replace("_", " ")) if ctx.get("rail") else "",
                ("amount: %s" % ctx["amount"]) if ctx.get("amount") is not None else "") if h)
            # THE COMPANY'S OWN WORDS ABOUT THIS SUPPLIER, when it has any. Without them
            # the model identified a contract manufacturer from "INTL WIRE JWD LIMITED HK"
            # alone and answered "logistics company"; the company's description said
            # plainly who JWD was and nobody asked it.
            said = self._context_sentences(raw)
            if said:
                hints = (hints + "; " if hints else "") + \
                    "the paying company describes this supplier: " + " ".join(said)
            else:
                # WHO IS PAYING, when the company says nothing about the payee. A name
                # alone is read in the commonest sense: `RUNWAY` came back as a fashion
                # business, for a company that "runs an AI video and image generation
                # platform" - where Runway is the obvious AI-video supplier. The buyer's
                # own first sentence is context, never an answer: the model must still
                # return null for a string that names no business.
                #
                # AND NEVER A DESCRIPTION. Said plainly ("the paying company: ..."), the
                # model copied it onto names it did not know: an invented `NOVA STUDIO`
                # came back as "AI video and image generation platform" - the buyer's
                # own business, worn by a stranger. So it is labelled as the BUYER and
                # licensed only to choose between meanings of a brand already known.
                payer = self._payer_sentence()
                if payer:
                    hints = (hints + "; " if hints else "") + (
                        "the BUYER, not this merchant: \"%s\" - use this only to choose "
                        "between meanings of a brand you already know; if you do not "
                        "recognise the brand, business_type is \"unknown\" and never "
                        "the buyer's own business" % payer)
            out = self.llm("vendor_enrich").chat_json(
                "You identify the MERCHANT behind a bank-statement string. STRICT JSON "
                "only. Use the context given; never invent one. If the string is NOT a "
                "real merchant (a bank fee, an internal transfer or savings sweep, a "
                'reference code), return {"canonical_name": null}.',
                'Bank string: "%s"%s\nReturn JSON exactly like: '
                '{"canonical_name": "Starbucks", "business_type": "coffee shop chain", '
                '"sells": ["coffee", "food"], "is_platform": false} — the BRAND, without '
                "store numbers or city suffixes."
                % (self._clean(raw), (" (" + hints + ")") if hints else ""), 160)
            clean = guard.sanitize_profile(out)        # whitelist the LLM's output
            if clean.get("canonical_name") and not self._unenriched(clean):
                return clean
            # NO BUSINESS NAMED - BUT THE LINE MAY STILL SAY WHAT WAS BOUGHT.
            bought = self._what_was_bought(raw, hints)
            if bought:
                return bought
            return clean if clean.get("canonical_name") else \
                {"canonical_name": self._clean(raw), "business_type": "unknown", "sells": []}
        return api_fn

    #: words that say a payment happened, not what it bought - never enough on their own
    _GENERIC_WORDS = frozenset(
        "payment payments pmt fee fees charge charges transfer tfr to from for ref invoice "
        "inv bill purchase order card dd so fps bacs chaps monthly annual services "
        "service ltd limited".split())

    def _what_was_bought(self, raw, hints=""):
        """A bank line that names no business can still say what it bought:
        `INFLUENCER FEE`, `NUTRITIONIST CONTENT`, `CONTRIBUTOR BOUNTY`. Parked as "nothing
        in this row identifies what it is", 120 rows a year in Pro Test 5 - all ordinary
        operating costs, each saying so in its own words.

        The model READS the line; Pepper CHECKS the reading. A confident answer must
        quote the words of the line that say what was bought, the words must really be
        there, and at least one must say more than "a payment happened". Anything less
        is a low signal: nothing is booked, and the reading becomes the question the
        person is asked (see `_suspend`). Wages, tax and transfers never come this way -
        the line is not even sent when it says salary, wages or payroll.

        -> a supplier profile marked `supplier not named`, or None."""
        line = self._clean(raw)
        if not line or fdet._SAL_PAT.search(line) or self.client is None:
            return None
        try:
            out = self.llm("vendor_enrich").chat_json(
                "You read ONE line from a company's bank statement. It names no business. "
                "Say what the company paid FOR, if the line's own words say it. STRICT "
                "JSON only. A role or trade with fee, content, bounty, retainer or "
                "commission (\"PHOTOGRAPHER FEE\", \"COPYWRITER CONTENT\") says the "
                "company bought that person's service: kind service, confidence high. "
                "kind is \"not_a_purchase\" ONLY for wages, salary or payroll to staff, "
                "tax or duty, loans, transfers between the company's own accounts, "
                "savings, refunds, bank charges and interest. If the words do not say "
                "what was bought (a bare reference, \"PAYMENT\", a name you do not "
                "recognise), confidence is low.",
                'Bank line: "%s"%s\nReturn JSON exactly like: {"bought": "promotional '
                'content", "supplier": "freelance influencer", "words": ["INFLUENCER", '
                '"FEE"], "kind": "service", "confidence": "high"} - words are copied from '
                'the line; kind is service, goods or not_a_purchase; confidence is high '
                'only if the words alone say what was bought, otherwise low.'
                % (line, (" (" + hints + ")") if hints else ""), 160)
        except Exception:
            self.enrich_failures += 1
            return None
        out = out if isinstance(out, dict) else {}
        bought = guard._clean_str(out.get("bought") or "", 60)
        supplier = guard._clean_str(out.get("supplier") or "", 50)
        words = [str(w).lower() for w in (out.get("words") or []) if str(w).strip()]
        present = set(re.findall(r"[a-z0-9]+", line.lower()))
        quoted = [w for w in words if w in present]
        telling = [w for w in quoted if w not in self._GENERIC_WORDS]
        strong = (out.get("kind") in ("service", "goods") and out.get("confidence") == "high"
                  and bought and words and len(quoted) == len(words) and telling)
        if not strong:
            # LOW SIGNAL: remembered for the question, never booked
            if out.get("kind") in ("service", "goods") and bought:
                hints_ = getattr(self, "_bought_hints", {})
                hints_[vm.raw_signature(raw)] = {"bought": bought, "supplier": supplier}
                self._bought_hints = hints_
            return None
        # `supply` carries the reading's own answer - service or goods - because the word
        # lists in `_is_service` cannot: "influencer" and "nutritionist" are on none of
        # them, so the capital check asked "is this for long-term use?" about promotional
        # content that was consumed the day it was posted.
        return {"canonical_name": line.title()[:60],
                "business_type": ((supplier or "supplier") + " (supplier not named)")[:80],
                "sells": [bought], "supply": out.get("kind")}

    def _facet(self, desc, profile, allow_llm=True, ctx=None):
        """One vendor, many product lines. 'AMZN Mktp' and 'Amazon Prime' GROUP under one
        relationship (the mesh's job) but carry different cost functions (the books' job).
        The facet is derived from the raw descriptor; a NEW facet of an enriched vendor is
        asked ONCE, with the vendor as context, then lives on the mesh record forever.
        Returns (facet, facet_data)."""
        k = self.mind.resolve(desc)
        if not k:
            return "core", {}
        facet = vm.facet_of(desc, k["ckey"])
        facets = dict((k.get("profile") or {}).get("facets") or {})
        if facet == "core" or facet in facets:
            return facet, facets.get(facet, {})
        data = {}
        if self.client is not None and allow_llm and not self._unenriched(profile) \
                and len(facets) < 12:                  # facet cap: noise can't explode it
            try:
                out = self.llm("facet").chat_json(
                    "You identify which PRODUCT LINE of a known vendor a bank descriptor "
                    "refers to. STRICT JSON only. Do not invent.",
                    'Vendor: "%s" (%s). Descriptor: "%s"%s.\nWhich product line is this? '
                    'Return JSON like: {"product_line": "third-party marketplace goods", '
                    '"sells": ["household goods"]}'
                    % (profile.get("canonical_name") or "", profile.get("business_type") or "",
                       self._clean(desc),
                       (" (country: %s)" % (ctx or {}).get("country")) if (ctx or {}).get("country") else ""),
                    120)
                data = guard.sanitize_facet(out)
                if data.get("product_line"):
                    facets[facet] = data
                    lane = self.llm("facet")
                    self.mind.update_profile(
                        k["ckey"], {**(k.get("profile") or {}), "facets": facets},
                        "deepseek-facet",
                        provenance=lane.provenance() if hasattr(lane, "provenance") else None)
            except Exception:
                self.enrich_failures += 1
        return facet, data

    def _resolve(self, desc, allow_llm=True, ctx=None):
        k = self.mind.resolve(desc)
        if k:
            prof = dict(k["profile"])
            self.mind.corroborate(k["ckey"])           # one more sighting: RECURRENCE
                                                       # only, never a tier change
            # A GUESS THE COMPANY'S OWN WORDS CAN SETTLE. An identity nothing independent
            # ever confirmed is re-asked ONCE with the company's sentence about this
            # supplier in front of the model, and the answer is recorded as company
            # context - which is what outranks the original guess.
            ev = self.mind.evidence(k["ckey"]) or {}
            checked = getattr(self, "_context_checked", set())
            self._context_checked = checked
            if ev.get("tier") == "INFERRED" and k["ckey"] not in checked \
                    and self.client is not None and allow_llm \
                    and not vm.looks_personal(desc) and self._context_sentences(desc):
                checked.add(k["ckey"])
                try:
                    better = self._enrich_fn(ctx)(desc)
                    if not self._unenriched(better):
                        healed = self.mind.update_profile(k["ckey"], {**prof, **better},
                                                          "company-context")
                        self.mind.corroborate(k["ckey"], "company-context")
                        if healed:
                            return dict(healed["profile"]), k["relationship_id"], "company-context"
                except Exception:
                    self.enrich_failures += 1
            # HEAL-ON-ENCOUNTER: a mesh record stuck at business_type=unknown gets a
            # fresh, context-aware enrichment whenever it is seen again — the mesh was
            # write-once before, which fossilised 429 unknown profiles
            if self._unenriched(prof) and self.client is not None and allow_llm \
                    and not vm.looks_personal(desc):
                try:
                    better = self._enrich_fn(ctx)(desc)
                    if not self._unenriched(better):
                        lane = self.llm("vendor_enrich")
                        healed = self.mind.update_profile(
                            k["ckey"], {**prof, **better}, "deepseek-heal",
                            provenance=lane.provenance() if hasattr(lane, "provenance") else None)
                        if healed:
                            return dict(healed["profile"]), k["relationship_id"], "deepseek"
                except Exception:
                    self.enrich_failures += 1          # visible, never silent
            return prof, k["relationship_id"], "mesh"
        if vm.looks_personal(desc):                    # a PERSON is not a vendor: no library,
            prof = {"canonical_name": desc.strip().title(),  # no LLM — the name never
                    "business_type": "individual", "sells": [],  # leaves the machine (GDPR)
                    "is_individual": True}
            r = self.mind.register(desc, prof["canonical_name"], prof, "person")
            return dict(r["profile"]), r["relationship_id"], "person"
        lib = self._lib_lookup(desc)
        if lib:
            prof = {"canonical_name": self._clean(desc), **lib}
            r = self.mind.register(desc, prof["canonical_name"], prof, "library")
            return dict(r["profile"]), r["relationship_id"], "library"
        prof, src = {"canonical_name": self._clean(desc), "business_type": "unknown", "sells": []}, "deepseek"
        if self.client is not None and allow_llm:      # screened text never reaches a prompt
            # outside the try: a fault in reading the company's own words must surface,
            # not be counted as a network failure
            named_by_company = bool(self._context_sentences(desc))
            try:
                if named_by_company:
                    # the company names this supplier: identify it WITH those words, not
                    # from the learner's replay of an answer given without them
                    out = self._enrich_fn(ctx)(desc)
                    prof, src = dict(out), ("company-context" if not self._unenriched(out)
                                            else "deepseek")
                else:
                    # the PREDICTIVE LEARNER is the resolution rung: predicts locally,
                    # shadow cross-checks against the API, and serves trusted vendors with
                    # NO API call
                    out, psrc, _conf = self.learner.resolve(desc, self._enrich_fn(ctx))
                    prof, src = dict(out), ("learner" if psrc == "learner" else "deepseek")
            except Exception:
                self.enrich_failures += 1              # visible, never silent
                # UNKNOWN IS NOT A CLASSIFICATION. It means "we have not found out yet",
                # never "this vendor is of type unknown" — and the difference decides
                # whether the system ever tries again.
                #
                # This line used to fall through to register() with the failure default
                # still in `prof`, tagged src="deepseek" as though a model had answered.
                # 423 of 614 mesh records carry `_error: getaddrinfo failed` from one
                # network outage, frozen as facts, and the resolver treats a stored
                # profile as knowledge — so those vendors are never re-enriched. The
                # engine learned its own outage.
                #
                # Returning WITHOUT registering leaves the mesh untouched: this run uses
                # the unenriched profile, and the next encounter with the same vendor
                # tries again. A failure must cost one retry, not one permanent gap.
                return dict(prof), None, "enrich-failed"
        r = self.mind.register(desc, prof.get("canonical_name") or self._clean(desc), prof, src)
        return dict(r["profile"]), r["relationship_id"], src

    @staticmethod
    def _profile_words(p):
        return " ".join([(p or {}).get("business_type") or "",
                         " ".join((p or {}).get("sells") or [])]).lower()

    @staticmethod
    def _is_financial(p):
        """Does the mesh say this counterparty is how one BUYS A FINANCIAL ASSET?

        Checked before goods and before services, because `financial services` matches
        the service lexicon on the word `service` and every securities purchase would
        otherwise be an operating expense."""
        s = Pepper._profile_words(p)
        # A BROKER OF WHAT? "broker" alone made a CUSTOMS broker - a cost of importing
        # stock - into an investment question, before any other evidence was read. Only a
        # broker of securities is how a financial asset is bought.
        return any(f in s for f in FINANCIAL) and not _NOT_FIN_BROKER.search(s)

    def _reading_ask(self, desc):
        """The question for a row whose line Pepper read but could not book on: what it
        read, said plainly. None when there was no reading - every asking site falls
        back to its own question."""
        r = (getattr(self, "_bought_hints", None) or {}).get(vm.raw_signature(desc))
        if not r:
            return None
        who = (" from a " + r["supplier"]) if r.get("supplier") else ""
        return ("This looks like %s%s, but the line alone doesn't say enough to be "
                "sure. What was it?" % (r["bought"], who))

    @staticmethod
    def _is_service(p):
        # A DECLARED SUPPLY BEATS THE WORD LISTS. A profile read from the line itself
        # (`_what_was_bought`) says outright whether a service or goods were bought.
        supply = (p or {}).get("supply")
        if supply in ("service", "goods"):
            return supply == "service"
        s = Pepper._profile_words(p)
        if any(f in s for f in FINANCIAL):
            return False              # a share purchase is not the broker's service
        return False if any(g in s for g in GOODS) else any(h in s for h in SERVICE)

    def _ias38_decide(self, ref, amt, profile=None):
        """IAS 38 ladder (word-for-word pack): triggers -> learned cache -> refiner on
        intangible hints. NOT_IN_SCOPE (internally generated brands/goodwill 38.48/63)
        and EXPENSE (research 38.54, start-up/training 38.69) refuse; development
        (38.57) returns a six-criteria ASK — the founder demonstrates, never the
        engine. Returns (capitalise, driver, source)."""
        if not self.ias38 or amt < self.cfg.capitalisation_floor:
            return False, None, "floor"
        refiner = None
        if self.client is not None and pm.intangible_hints(ref):
            p = profile or {}
            vline = "%s (%s)" % (p.get("canonical_name", "unknown"),
                                 p.get("business_type", "unknown"))
            refiner = pm.deepseek_refiner(self.llm("ias38_refine"), context=vline, standard="IAS 38")
        d = pm.decide(ref, self.ias38, cache=self.ias38_cache, refiner=refiner)
        if d["effect"] == "CAPITALISE":
            return True, d.get("driver") or "IAS 38.21", d.get("source", "deterministic")
        if d.get("driver") == "IAS38.57":
            return False, "IAS38.57", "six-criteria-ask"
        return False, d.get("driver"), d.get("source", "deterministic")

    def _ifrs_route(self, ref, amt, profile=None):
        """Which standard OWNS this transaction, decided by what the minds claim.

        Replaces a sequential cascade — IAS 16 asked first, IAS 38 consulted only if
        IAS 16 declined — in which ORDER decided ownership. That order was invisible
        and wrong in one direction that matters: when IAS 16 wrongly claims (its
        recognition list contains `server`, so a SaaS arrangement hosted on a
        supplier's SERVERS reads as PP&E), IAS 38 was never asked at all. The engine
        capitalised a service and no rung ever got the chance to disagree.

        Now both minds run and a committed effect IS a claim on the question. Conflicts
        are broken by the standards' own scope paragraphs (IAS 16.3 names its
        carve-outs and where each goes), never by comparing priority numbers across two
        uncalibrated scales. Unranked pairs fail closed with both claims named.

        Measured on the corpus: ownership 54.5% -> 100%, with zero new triggers.

        Returns the routed dict, with `claims` intact for the Decision Record."""
        minds, per_standard = {}, {}
        if self.ias16:
            minds["IAS 16"] = self.ias16
            per_standard["IAS 16"] = {"cache": self.ias16_cache,
                                      "refiner": self._refiner_16(ref, profile)}
        if self.ias38 and amt >= self.cfg.capitalisation_floor:
            minds["IAS 38"] = self.ias38
            per_standard["IAS 38"] = {"cache": self.ias38_cache,
                                      "refiner": self._refiner_38(ref, profile)}
        if not minds:
            return {"owner": None, "effect": "ASK", "driver": None, "claims": [],
                    "source": "router/no-minds", "resolution": "no principles loaded"}
        return router.route(ref, minds, per_standard=per_standard)

    def _semantic_rung(self, ref):
        """Last deterministic word when no standard claimed. Returns (cap, driver, src).

        Both guards that were learned the hard way still apply. A PERSON's name must
        never reach the embedder — looks_personal() guarded the enricher and the FER
        detectors while this rung walked around it and sent "MISS D WU" to a third
        party. And intangible-flavoured text must not be cosine-matched into PP&E:
        'App development sprint' matched IAS16.09 live."""
        if pm.intangible_hints(ref) or vm.looks_personal(ref):
            return False, None, "router/no-claim"
        sm = self.ias16_sem.match(ref)
        if sm and sm["function"] in ("CAPITALISE", "ATTACH", "CAPITALISE_REPLACEMENT"):
            return True, sm["id"], "semantic(%.2f)" % sm.get("score", 0)
        return False, None, "router/no-claim"

    def _refiner_16(self, ref, profile):
        if self.client is None or not pm.capex_hints(ref):
            return None
        p = profile or {}
        vline = "%s (%s%s)" % (p.get("canonical_name", "unknown"),
                               p.get("business_type", "unknown"),
                               ("; sells " + ", ".join(p.get("sells") or [][:3]))
                               if p.get("sells") else "")
        return pm.deepseek_refiner(self.llm("ias16_refine"), context=vline)

    def _refiner_38(self, ref, profile):
        if self.client is None or not pm.intangible_hints(ref):
            return None
        p = profile or {}
        vline = "%s (%s)" % (p.get("canonical_name", "unknown"),
                             p.get("business_type", "unknown"))
        return pm.deepseek_refiner(self.llm("ias38_refine"), context=vline,
                                   standard="IAS 38")

    def _ias16_decide(self, ref, amt, profile=None):
        """IAS 16 recognition, full ladder: materiality floor -> deterministic triggers ->
        learned cache -> DeepSeek refiner (only on capex signals; carries the ENRICHED
        VENDOR as context; verdicts learned, errors never) -> semantic rung. Fuzzy
        retrieval where useful, but the rule that executes is always a hard, cited
        principle. Returns (capitalise, driver, source)."""
        if amt < self.cfg.capitalisation_floor:             # £15 groceries never cost an
            return False, "IAS 8.8 (immaterial)", "materiality_floor"  # API call to rule out
        refiner = None
        if self.client is not None and pm.capex_hints(ref):
            p = profile or {}
            vline = "%s (%s%s)" % (p.get("canonical_name", "unknown"),
                                   p.get("business_type", "unknown"),
                                   ("; sells " + ", ".join(p.get("sells") or [][:3]))
                                   if p.get("sells") else "")
            refiner = pm.deepseek_refiner(self.llm("ias16_refine"), context=vline)
        d = pm.decide(ref, self.ias16, cache=self.ias16_cache, refiner=refiner)
        if d["effect"] in ("CAPITALISE", "ATTACH", "CAPITALISE_REPLACEMENT"):
            return True, d.get("driver") or "IAS 16.7", d.get("source", "deterministic")
        # A PERSON's name must never leave the machine. looks_personal() already guards
        # the enricher and the FER detectors, but the semantic rung walked around it —
        # "MISS D WU" was embedded and sent to the cloud on a path the doctrine covers
        # everywhere else. The rung fires on 4-6% of inputs, so skipping people costs
        # nothing and closes a rule that was written down and then bypassed.
        if d.get("source") == "ask" and not pm.intangible_hints(ref)                 and not vm.looks_personal(ref):
            # the semantic rung judges MEANING, not tangibility — intangible-flavoured
            # text (licences, development, research) must reach the IAS 38 ladder, not
            # be cosine-matched into PPE (caught live: 'App development sprint' -> 16.09)
            sm = self.ias16_sem.match(ref)
            if sm and sm["function"] in ("CAPITALISE", "ATTACH", "CAPITALISE_REPLACEMENT"):
                return True, sm["id"], "semantic(%.2f)" % sm.get("score", 0)
        return False, d.get("driver"), d.get("source", "deterministic")

    # ---------- Path 1: captured invoices open payables ----------
    def capture_invoices(self, path):
        with open(path, encoding="utf-8") as fh:
            invoices = json.load(fh)
        opened = []
        for inv in invoices:
            self.period_gate.require_source_date(inv.get("invoice_date"),
                                                  "invoice %s" % inv.get("invoice_no", "?"))
            did = uuid.uuid4().hex[:12]
            self.ledger.begin(did)
            fn, _ = cc.classify(inv["counterparty"], inv["description"],
                                {"canonical_name": inv.get("vendor", inv["counterparty"])},
                                self.cfg.entity, self.fcache, None, semantic=self.matcher)
            if _unknown(fn):
                # An invoice whose cost function could not be determined must not post
                # to a default caption. It becomes a HALT — a question, not a guess.
                self.halts["inv-" + str(inv.get("invoice_no") or did)[:12]] = {
                    "desc": "invoice: " + str(inv.get("description", ""))[:40],
                    "counterparty": str(inv.get("counterparty", ""))[:30],
                    "missing": ["cost function"],
                    "ask": "which function does this cost serve? (%s)" % fn.reason}
                self._save("halts", self.halts)
                continue
            # A SUPPLIER INVOICE IN A FOREIGN CURRENCY (IAS 21.21 / SMEs 30.7): recorded
            # at the rate on its date - the one stated with it, else the published rate -
            # and remembered in its own currency for year-end retranslation and for the
            # exchange difference when it is paid. No rate: a question, never 1.0.
            fx_kw, gross = {}, money(inv["gross"])
            ccy = str(inv.get("currency") or self._functional()).upper()
            if ccy != self._functional():
                try:
                    rate = (Decimal(str(inv["fx_rate"])) if inv.get("fx_rate") else
                            self.rates.get(ccy + self._functional(),
                                           inv.get("invoice_date") or "")[0])
                except fx.MissingRate as exc:
                    self.halts["inv-" + str(inv.get("invoice_no") or did)[:12]] = {
                        "desc": "invoice: " + str(inv.get("description", ""))[:40],
                        "counterparty": str(inv.get("counterparty", ""))[:30],
                        "missing": ["exchange rate"], "ask": str(exc)[:200]}
                    self._save("halts", self.halts)
                    continue
                fx_kw = {"currency": ccy, "fx_rate": str(rate), "original_fc": str(gross)}
                gross = money(gross * rate)
            item = self.sub.open_invoice(
                self.ledger, counterparty_id=inv["counterparty"], account=ee.FN_ACCT[fn],
                gross=gross, ifrs_classification="IAS_1_103",
                created_by_rule="IAS 1.27 (accrual) / IAS 1.103",
                invoice_no=inv.get("invoice_no", ""), invoice_date=inv.get("invoice_date", ""),
                due_date=inv.get("due_date", ""), **fx_kw)
            # the subledger item this decision created — without it a reversal can undo
            # the journal and silently leave the open item standing, which breaks the
            # control invariant (found the hard way reversing six test payables)
            self._log(decision_id=did, ref=inv.get("invoice_no", ""), route="invoice_open",
                      standard="IAS 1", paragraph="IAS 1.27", item_id=item.item_id,
                      detail="%s %s" % (inv.get("vendor", ""), inv["description"]))
            opened.append(item.item_id)
        return {"invoices": len(invoices), "opened_or_matched": len(opened)}

    # ---------- Path 3: customer contracts (IFRS 15 — the Revenue Contract Engine) ----------
    def capture_contracts(self, path):
        """The five-step model runs HERE — on contracts with customers, never on bank
        credits (founder's ruling). Per contract: scope gate (15.5) -> the five 15.9
        criteria (any miss HALTS with the exact question) -> obligations (15.22) ->
        price (15.47, fee never reduces it) -> allocation (15.73-75) -> recognition
        plan (15.31/35/38). Invoice/advance contracts open a RECEIVABLE (15.108) so
        the later bank credit settles via CUSTOMER_RECEIPT — cash can never double-
        count; unearned amounts sit in Deferred revenue (contract liability,
        15.106/109) and release through the Temporal Register at close."""
        with open(path, encoding="utf-8") as fh:
            contracts = json.load(fh)
        summary = {"captured": 0, "halted": 0, "duplicate": 0}
        for c in contracts:
            cid = c.get("contract_id", "?")
            self.period_gate.require_source_date(c.get("contract_date"),
                                                  "contract %s" % cid)
            _, new = self.contracts.add(c)
            if not new:
                summary["duplicate"] += 1
                continue
            ok, why = rev.scope_gate(c.get("event"), c.get("counterparty_kind"))
            if not ok:
                self._flag(cid, c.get("customer_id", "?"), "ifrs15_scope", why,
                           c.get("contract_value"))
                summary["halted"] += 1
                continue
            plan = rev.recognition_plan(c)
            if not plan["ok"]:
                self.halts[cid] = {"desc": "contract %s" % cid,
                                   "counterparty": c.get("customer_id", ""),
                                   "missing": plan["missing"], "ask": plan["ask"]}
                self._save("halts", self.halts)
                self._flag(cid, c.get("customer_id", "?"), "ifrs15_criteria", plan["ask"],
                           c.get("contract_value"))
                summary["halted"] += 1
                continue
            try:
                self._post_contract(c, plan)
            except posting.CashSourceError as exc:
                # REJECTED WITH A REASON, never half-posted and never crashed on.
                self.halts[cid] = {"desc": "contract %s" % cid, "counterparty": cid,
                                   "missing": ["the account the cash was received in"],
                                   "ask": str(exc)[:160]}
                self._save("halts", self.halts)
                summary["halted"] += 1
                continue
            summary["captured"] += 1
        # the batch is over: its schedules are written now, not held for a later ingest
        self.contracts.flush()
        self.register.flush()
        return summary

    def _post_contract(self, c, plan):
        did = uuid.uuid4().hex[:12]
        self.ledger.begin(did)
        cid = c["contract_id"]
        cp = self._cp(c.get("customer_id") or cid)
        when = (c.get("contract_date") or str(date.today()))[:10]
        settlement = c.get("settlement", "invoice")
        price, fee = plan["price"], plan["fee"]
        # THREE OUTCOMES, because IFRS 15 has three. Control already transferred is
        # revenue; an obligation satisfied over time is a liability the calendar releases;
        # cash for credit not yet consumed is a liability nothing releases until it is
        # used. The third used to fall in with the second, which put money in Deferred
        # revenue that the temporal register had no leg for — see CREDITS_ACCOUNT above.
        recognise_now, defer, credits = ZERO, ZERO, ZERO
        for row in plan["plan"]:
            if row["pattern"] == "point_in_time" and row["schedule"][0][0] <= when:
                recognise_now += row["amount"]          # control already transferred
            elif row["pattern"] == "on_consumption":
                credits += row["amount"]                # 15.106 — no schedule, by design
            else:
                defer += row["amount"]                  # contract liability + releases
                for d_, a_ in row["schedule"]:
                    self.register.add_on("rev:%s:%s:%s" % (cid, row["obligation"], d_),
                                         d_, a_, "Deferred revenue", "Revenue",
                                         "IFRS 15.31 %s %s" % (cid, row["obligation"]))

        def credit_legs():
            """What the money became, in the order a reader expects. Built once: three
            postings needed the same three-way split and two of them used to omit the
            third leg entirely."""
            out = []
            if recognise_now:
                out.append(("Revenue", recognise_now, "cr"))
            if defer:
                out.append(("Deferred revenue", defer, "cr"))
            if credits:
                out.append((CREDITS_ACCOUNT, credits, "cr"))
            return out

        if settlement in ("invoice", "advance_cash"):
            for row in plan["plan"]:
                satisfied = row["pattern"] == "point_in_time" and row["schedule"][0][0] <= when
                self.sub.open_receivable(
                    self.ledger, counterparty_id=cp,
                    account=("Revenue" if satisfied else
                             CREDITS_ACCOUNT if row["pattern"] == "on_consumption"
                             else "Deferred revenue"),
                    gross=row["amount"], ifrs_classification="IFRS_15",
                    created_by_rule=row["citation"],
                    invoice_no="%s-%s" % (cid, row["obligation"]), invoice_date=when)
        elif settlement == "processor":
            clr = c.get("clearing_account", "Processor clearing")
            self.ledger.post(when, "Contract %s gross via processor" % cid,
                             (clr, price, "dr"), *credit_legs())
            if fee:
                self.ledger.post(when, "Processor fee %s" % cid,
                                 ("Payment processing fees", fee, "dr"),
                                 (clr, fee, "cr"))
            fxs = c.get("fx") or {}
            if fxs:                                     # the units the processor now owes
                self.shadow_move(clr, fxs["currency"], "sale:%s" % cid,
                                 Decimal(fxs["gross"]) - Decimal(fxs["fee"]), price - fee)
        else:                                           # immediate_cash: money at the till
            # The till is a real account. A contract settled in cash names the account
            # the money landed in, or the posting is refused (see _check_cash).
            aid = str(c.get("account_id") or "")
            self.ledger.begin(did, {"kind": "declaration",
                                    "legs": [{"account_id": aid, "ref": "contract:%s" % cid}]})
            self.ledger.post(when, "Contract %s settled immediately" % cid,
                             (self.cash_gl_of(aid), price, "dr"), *credit_legs())
        self._log(decision_id=did, ref=cid, route="contract", standard="IFRS 15",
                  paragraph="; ".join(sorted({r["citation"] for r in plan["plan"]}))
                  + " | " + settlement,
                  detail="%s %s: price %s, now %s, deferred %s, credits %s, fee %s"
                  % (c.get("customer_id", ""), cid, price, recognise_now, defer,
                     credits, fee))

    # ---------- Path 2: the bank feed (FER: normalize -> reconstruct -> account) ----------
    def _cp(self, desc):
        """The counterparty key for a narrative — the mesh's canonical name where it has
        one, the first word where it does not.

        THE FIRST WORD WAS THE WHOLE RULE, and it is right often enough to have survived:
        `SCREWFIX ...` -> screwfix, `AMAZON ...` -> amazon. It is wrong for every brand
        whose name is two words. `IG MARKETS BUY AZN 2Y0UPC` became `ig` — a counterparty
        called "ig", holding 170,299.78, asked about as "which team uses ig markets buy
        azn" — while the mesh record sitting beside it read canonical_name "IG Markets".
        The engine knew the name and the key never asked.

        STABILITY MATTERS MORE THAN PRETTINESS HERE, because this key is the subledger's
        counterparty_id: if it changed mid-run the control would split in two. It does not
        drift, because `_seed_unknown_merchants` populates the mesh for the whole batch
        BEFORE any row is decided — the same ordering fix that broke the enrichment cycle.
        Where the mesh is silent the answer is exactly what it always was."""
        sig = vm.raw_signature(desc)
        if not sig:
            return "unknown"
        try:
            rec = self.mind.resolve(desc) if getattr(self, "mind", None) else None
        except Exception:
            rec = None
        if rec:
            name = rec.get("canonical_name") or (rec.get("profile") or {}).get("canonical_name")
            key = vm.canonical_key(name) if name else ""
            if key:
                return key
        return sig.split(" ")[0] or "unknown"

    def ingest_accounts(self, feeds):
        """Ingest SEVERAL accounts as one movement of money. feeds: [(path, account_id)].

        TWO PHASES, and the order is the whole point. Every file is normalised FIRST, then
        the rows are considered together, because a transfer is only visible when both
        halves are in view at once. Ingesting account-by-account can never see it: the
        outflow is processed and posted long before the matching inflow is read, and the
        pair is gone.

        Transfers are settled before anything else runs. A row that is half of a movement
        between the entity's own accounts is not a purchase, and must never reach the
        merchant resolver, the cost classifier or the IAS 16 ladder — those would give it
        a caption, and a caption on an internal movement is an invented expense."""
        batches, summary = [], {"accounts": len(feeds)}
        for path, aid in feeds:
            txns, dialect, breaks = norm.normalize_file(path, self.dialects, aid)
            summary["dialect"] = dialect
            if breaks:
                summary["source_balance_breaks"] = summary.get("source_balance_breaks", 0) + breaks
            batches.append(txns)
        allrows = [t for b in batches for t in b]
        self._require_active_period_rows(allrows, "bank statement")
        # BEFORE A SINGLE DECISION. The feed's own arithmetic is recorded here, on the
        # normalised rows, so that the bank control has something outside the ledger to be
        # judged against at close. Recorded after the decisions it would agree with them
        # by construction, which is what "the ledger IS the register" used to mean.
        self._record_feed_control(allrows)
        self._record_balance_series(allrows)
        self._record_recurrence(allrows)
        self._file_in_series(allrows, _charge_key)
        self._observe_account_shapes(allrows)
        # IAS 21.21 - AFTER the bank's own figures are recorded in the account's currency
        # and BEFORE any decision: every handler below posts `txn.amount`.
        allrows = self._translate_foreign(allrows, summary)

        seeded = self._seed_unknown_merchants(allrows)
        if seeded:
            summary["merchants_identified"] = seeded

        handled = self._settle_transfers(allrows, summary)
        # money held FOR clients: every remaining row on a client account is the
        # liability to them, never income, cost or suspense (client_money.py)
        handled |= self._settle_client_money(allrows, summary, handled)
        handled |= self._settle_lender_statements(allrows, summary, handled)
        handled |= self._settle_project_deposits(allrows, summary, handled)
        handled |= self._settle_lease_payments(allrows, summary, handled)
        # THE REGISTER THE ENGINE ALREADY READ AND NEVER CONSULTED. `documents.py` parses
        # the payroll summary PDF into books/payroll_register.json and nothing in the
        # engine opened it again — so 61 of 61 parked PERSON_PAYMENT rows at Close Router
        # were employees sitting in that file, identified by name shape alone and parked
        # for want of an evidence tier. Implemented in settlement.py beside the other
        # register-settled rails.
        handled |= self._settle_payroll(allrows, summary, handled)
        # payroll tax and pension REMITTANCES: part of the month's employee-benefit cost
        # (IFRS for SMEs 28.4(a)), never a settlement of PAYE nobody accrued
        handled |= self._settle_payroll_remittances(allrows, summary, handled)
        # a bank debit that PAYS a refund the processor statement already granted
        handled |= self._settle_processor_refunds(allrows, summary, handled)
        # the wire paying a principal its statement - settles what was collected for it
        handled |= self._settle_agency_payouts(allrows, summary, handled)
        # the processor paying an advice: income it earned for us, net of its fees
        handled |= self._settle_remittances(allrows, summary, handled)
        # a row quoting one of the company's own registers is settled BY that register
        # (licences, leases, colocation, memberships, invoices, hire purchase, projects,
        # parts fitted to registered assets) - registers.py
        handled |= self._settle_by_register(allrows, summary, handled)
        # NO USAGE SHORTCUT ON THE BANK PATH. A consumption report is a usage event and
        # arrives through `capture_usage`; every row on a bank statement is cash and is
        # tied to the bank control, whatever its narrative says. See consumption.py.

        # everything that was not half of an own-account movement takes the normal path,
        # in global date order so cross-account context is consistent
        self._run_flags = 0
        for i, txn in enumerate(sorted(allrows, key=lambda t: (t.date, t.account_id,
                                                               t.bank_id))):
            if txn.bank_id in handled:
                continue
            if txn.bank_id in self.processed:
                route = "duplicate_skipped"
            else:
                try:
                    # ONE WALL CLOCK FOR THE WHOLE ROW. Every question this row asks
                    # shares it, so a row consulting four stages cannot spend four
                    # separate timeouts discovering the same outage. See
                    # navigator/budget.py for the 14 September arithmetic.
                    # `self.llm` is a METHOD that hands back a task-tagged lane; the
                    # board itself is `self.client`. Opening the budget on the method
                    # silently did nothing at all - hasattr on a bound method is always
                    # False - so the first run after this was written was as unbounded
                    # as the one it was written for.
                    ctx = self.client.begin_row(txn.bank_id)                         if hasattr(self.client, "begin_row") else None
                    if ctx is None:
                        route = self._process_txn(txn)
                    else:
                        with ctx:
                            route = self._process_txn(txn)
                except (bud.ProviderDown, bud.BudgetExhausted) as exc:
                    # NOTHING WAS LEARNED ABOUT THIS ROW, and that is a different fact
                    # from "we could not identify it". It is not a mystery, it is not
                    # the owner's to answer, and it must not join the queue a person
                    # works through. Parked, named, and RETRIED.
                    kind = "budget" if isinstance(exc, bud.BudgetExhausted) else "provider"
                    why = prz.for_outage(kind, str(exc)[:160])
                    item = {"date": txn.date, "desc": txn.description[:60],
                            "amount": str(txn.amount), "event": "UNRESOLVED",
                            "status": "UNKNOWN", "missing": [why["says"]],
                            "ask": None, "state": "retry"}
                    item.update(why)
                    self.suspense[txn.bank_id] = item
                    self.retry[txn.bank_id] = {"date": txn.date, "reason": why["reason"],
                                               "detail": str(exc)[:160]}
                    self._save("retry", self.retry)
                    route = "RETRY(%s)" % why["reason"].upper()
                    summary[route] = summary.get(route, 0) + 1
                    # DELIBERATELY NOT MARKED PROCESSED. `processed` is what stops a row
                    # being handled twice; a row nothing was learned about has not been
                    # handled once, and marking it would make the outage permanent for
                    # every row it touched.
                    continue
                except posting.CashSourceError as exc:
                    # REJECTED, WITH ITS REASON. Nothing was written (the ledger refuses
                    # before the entry exists), so the row is not half-posted; it is
                    # recorded as refused and the refusal is a finding, never a crash
                    # that loses the rest of the batch.
                    self.rejected[txn.bank_id] = {
                        "date": txn.date, "desc": txn.description[:60],
                        "amount": str(txn.amount),
                        "account_id": getattr(txn, "account_id", "") or "",
                        "reason": "cash_source", "detail": str(exc)[:200]}
                    self._save("rejected", self.rejected)
                    self._flag(txn.bank_id, getattr(txn, "account_id", "") or "?",
                               "cash_source_refused", str(exc)[:160], txn.magnitude)
                    route = "REJECTED(CASH_SOURCE)"
                except smx.EmbedderUnavailable as exc:
                    # AN OUTAGE, NOT A MYSTERY - the same distinction the budget and
                    # breaker enforce for the model provider. This path wrote
                    # `event: UNKNOWN` and dropped the row into the queue a person works
                    # through, where it reads as "we could not identify this" about a row
                    # nothing ever looked at. The embedder being down is fixed by the
                    # embedder coming back, and by nobody being asked anything.
                    why = prz.for_outage("provider", str(exc)[:160])
                    item = {"date": txn.date, "desc": txn.description[:60],
                            "amount": str(txn.amount), "event": "UNRESOLVED",
                            "status": "UNKNOWN", "missing": [why["says"]],
                            "ask": None, "state": "retry",
                            "detail": str(exc)[:160]}
                    item.update(why)
                    self.suspense[txn.bank_id] = item
                    self.retry[txn.bank_id] = {"date": txn.date,
                                               "reason": "embedder_unavailable",
                                               "detail": str(exc)[:160]}
                    self._save("retry", self.retry)
                    route = "SUSPENSE(EMBEDDER_DOWN)"
                self.processed.add(txn.bank_id)
            summary[route] = summary.get(route, 0) + 1
        for k in ("processed", "halts", "suspense"):
            self._save(k, sorted(self.processed) if k == "processed" else getattr(self, k))
        # THE REVENUE REGISTRY IS WRITTEN WHOLE, so it is written in batches — see
        # ContractRegistry.SAVE_EVERY. A batch must never end with contracts held only in
        # memory, whatever the counter is at.
        self.contracts.flush()
        self.register.flush()
        self._save_stages(summary)
        swept = self.clear_by_pattern()
        if swept:
            summary["cleared_by_pattern"] = swept
        self._census(allrows, summary)
        if self._run_flags:
            summary["review_flags"] = self._run_flags
        return summary




    # ---------- what the books actually say, for anything that needs to READ them ----------
    def journal_records(self):
        """The chained journal as records: {date, narrative, lines, did}.

        `controls.py` has called this method since the day it was written and IT DID NOT
        EXIST — the call sits inside a bare `except: return []`, so two of the five
        zero-model controls have been judging an EMPTY journal and reporting green.
        `_deferred_released` said "none recognised" on books carrying 385 deferred credits;
        `_no_single_vendor_caption` said "clean" on all four companies. The controls written
        to catch absence-as-success were themselves absent, and said so as a pass.

        The attributed ledger already writes exactly this shape to journal.jsonl, one line
        per entry, with the decision id on it. Nothing needed inventing — only exposing."""
        out = []
        path = os.path.join(self._paths["books"], "journal.jsonl")
        if not os.path.exists(path):
            return out
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                rec["lines"] = [(a, Decimal(str(x)), sd) for a, x, sd in (rec.get("lines") or [])]
                out.append(rec)
        return out

    def _decisions(self):
        """Every decision record. Same story as `journal_records`: called, absent, silent."""
        return self.decisions.records() or []

    def _record_feed_control(self, txns):
        """Per account: how many rows arrived, what they sum to, and the balance the bank
        printed on the last of them.

        Cumulative, because a second statement file continues an account rather than
        replacing it — and keyed on `bank_id` nowhere, deliberately: this is a control
        total, not a row store. `balance_after` was already being parsed by the dialect
        reader and consumed by nothing; it is the strongest single fact available about an
        account and it was being thrown away."""
        for t in txns:
            aid = t.account_id or ""
            if not aid:
                continue
            slot = self.feed_control.setdefault(
                aid, {"rows": 0, "sum": "0.00", "first": "", "last": ""})
            slot["rows"] += 1
            slot["sum"] = str(money(Decimal(slot["sum"]) + t.amount))
            if not slot["first"] or t.date < slot["first"]:
                slot["first"] = t.date
            if t.date >= (slot["last"] or ""):
                slot["last"] = t.date
                if t.balance_after is not None:
                    slot["closing_stated"] = str(money(t.balance_after))
        self._save("feed_control", self.feed_control)

    def mesh_profile(self, description):
        """What the mesh already knows about this counterparty. Read-only, and NEVER an LLM
        call: this runs on the way to suspense, where the answer must be cheap and must not
        depend on a model being reachable."""
        try:
            profile, _rid, _src = self._resolve(description, allow_llm=False)
            return profile or {}
        except Exception:
            return {}

    def _todo(self, kind, key, ask, amount=ZERO, when=""):
        """A thing the OWNER must supply, aggregated per thing — never per row.

        Suspense is for a row the engine could not identify. This is the other case, and
        conflating them is what made the inbox unusable: 369 Wise payouts, every one plainly
        takings, each parked with "What economic event was this?" — the engine describing
        its own failure 369 times about a question that has one answer.

        The event IS identified. What is missing is the processor's customer breakdown, and
        that is one request per provider no matter how many payouts arrive under it. So it
        lands here, with the rows and the value behind it, and the books carry the money
        gross in clearing meanwhile — visible, not guessed into revenue per customer, and
        not pretending to be a mystery."""
        t = self.todos.setdefault("%s:%s" % (kind, key), {
            "kind": kind, "key": key, "ask": ask, "rows": 0, "amount": "0.00",
            "first": "", "last": "", "state": "open"})
        t["rows"] += 1
        t["amount"] = str(money(Decimal(t["amount"]) + Decimal(str(amount or 0))))
        day = str(when or "")[:10]
        if day:
            if not t["first"] or day < t["first"]:
                t["first"] = day
            if day > t["last"]:
                t["last"] = day
        self._save("todos", self.todos)
        return t

    def _record_balance_series(self, txns):
        """What each account was WORTH, day by day, according to the feed.

        Delegates to `ledger/balance_history.py`, which holds the whole account of why.
        The short version: this used to rebuild the series from scratch on every ingest,
        the runner ingests one period at a time, and so every month the history was
        thrown away and walked again from the original opening balance over that month's
        rows alone. The arithmetic was handed a fabricated past and tied against it zero
        times in a 29,629-entry run.

        THE ANCHOR IS THE START OF THE BOOKS, NOT THE ACCOUNT'S FIRST ROW, and getting
        that wrong is not a rounding matter. An opening balance is the position brought
        forward at the start of the accounting period: the account STOOD at it from that
        moment until its first movement, and on this facility that stretch is three weeks
        long. Dated instead to the day before its own first row, those three weeks become
        days the engine knows nothing about, the drawn-day count for July 2024 falls from
        31 to 9, and the charge reproduces at 32.1% instead of 99.4% - a clean miss on a
        charge that is plainly correct.

        So it uses `_opening_date()`, the entity-wide day-before-the-earliest-movement
        that `post_opening_balances` already anchors the ledger's own opening entry to.
        One anchor, so the balance history and the trial balance cannot disagree about
        when this entity's books begin.

        Runs BEFORE any decision, for the same reason `_record_feed_control` does - the
        clerk may read only what the bank wrote."""
        # THE DECLARED ANCHOR WINS. `_opening_date()` infers one from the earliest
        # movement and is only a fallback for books whose opening was never posted.
        anchor = getattr(self, "_opening_as_of", "") or self._opening_date()
        for aid in {t.account_id for t in txns if t.account_id}:
            a = self.accounts.get(aid) if hasattr(self.accounts, "get") else None
            self.balances.declare(aid, getattr(a, "opening_balance", 0) or 0, anchor)
        self.balances.apply(txns)
        self.balances.flush()
        # WHERE THE BANK PRINTED A BALANCE, DOES OUR WALK AGREE? Recorded, never silently
        # passed: a reconstruction that disagrees with the bank's own figure is worth more
        # than either number alone. The part_A corpus prints none, so this is empty there
        # and honestly so - nothing to reconcile against is not the same as reconciled.
        breaks = []
        for aid in self.balances.accounts():
            breaks.extend(self.balances.reconcile(aid))
        if breaks:
            self._save("balance_breaks", breaks)

    def _record_recurrence(self, txns):
        """How often the SAME charge lands on the SAME account.

        One `MONTHLY ACCOUNT FEE` is a word in a narrative. The same charge, on the same
        account, twenty-five months running, is a standing arrangement — and that is a
        fact about the world independent of the lexicon that read the word. It is the
        second witness a bank charge can actually have: it has no counterparty (so no
        merchant atom), the bank debits it directly (so no rail), and the account type
        says nothing, because `current` is where all the money lives and would corroborate
        a monthly account fee and a law firm's invoice equally.

        Counted on the normalised feed BEFORE any decision, like the feed control and the
        balance series, so no classified row can feed back into it.

        CUMULATIVE, and that is not a detail. The runner ingests one PERIOD at a time, so
        a monthly charge appears exactly once in any single batch: counted per batch the
        answer was always 1, always below the threshold, and the witness never once fired.
        A charge is counted against everything the entity has ever seen, which is what
        "this happens every month" actually means.

        The cost is that the first sightings of a new standing charge are not yet a
        pattern and still park — honestly, because two occurrences could be coincidence.
        From the third onward it posts."""
        for t in txns:
            k = _charge_key(t)
            if k:
                self.recurrence[k] = (self.recurrence.get(k) or 0) + 1
        self._save("recurrence", self.recurrence)

    def _observe_account_shapes(self, txns):
        """What each account BEHAVES like, recorded beside what onboarding declared it to be.

        Run here, on the normalised feed and before any decision, for the same reason the
        feed control is: the clerk may read only what the bank wrote. `interest_event` needs
        `account.family` to tell interest income from a finance cost, so letting a classified
        row back into this would be a circle that always agrees with itself.

        A CLAIM IS STORED, NOT THE ROWS. One small record per account — shape, atoms, tier —
        so the close can check a declaration without the books carrying a second copy of the
        feed. And it is only ever a claim: `Banking.invariants` compares it to the declared
        subtype and asks a question when they differ. Nothing here re-tags an account, because
        subtype decides asset or liability and that is not a thing to change out from under a
        set of books on a pattern count."""
        by_account = {}
        for t in txns:
            if t.account_id:
                by_account.setdefault(t.account_id, []).append(
                    {"date": t.date, "amount": t.amount, "description": t.description})
        for aid, rows in by_account.items():
            a = self.accounts.get(aid)
            claim = ashape.observe(
                rows,
                opening_balance=getattr(a, "opening_balance", 0) if a else 0,
                currency=getattr(a, "currency", "GBP") if a else "GBP",
                functional=self.cfg.functional_currency)
            claim["declared"] = getattr(a, "subtype", "") if a else ""
            self.account_shape[aid] = claim
        if by_account:
            self._save("account_shape", self.account_shape)

    def _opening_date(self):
        """The day BEFORE the earliest movement. An opening position is a state at a moment
        before the first transaction, not an entry on the same day as it — dating it on the
        first day puts the brought-forward figure inside the first period's movement."""
        firsts = [v.get("first") for v in (self.feed_control or {}).values() if v.get("first")]
        earliest = min(firsts) if firsts else ""
        if not earliest:
            for d, _n, _l in self.ledger.journal:
                if d and (not earliest or d < earliest):
                    earliest = d
        if not earliest:
            return str(date.today())
        return str(date.fromisoformat(str(earliest)[:10]) - timedelta(days=1))

    def post_opening_balances(self, as_of=None):
        """The position brought forward, posted as a dated opening journal.

        `Account.opening_balance` has been a field on the register since it was written and
        NOTHING HAS EVER POSTED IT. Every entity therefore opened at zero: £48.3m across the
        four corpus companies, £13.9m at Mee Dee alone. Everything computed off the balance
        sheet was measuring a business that began on the day its feed did — which is why a
        cash figure read negative and was diagnosed as an overdraft for weeks.

        THE SIGN IS THE HOLDER'S, on every account. A statement prints what the holder has
        or owes: positive is money held, negative is money owed, and the corpus states an
        overdraft at -5,167,628.16 for exactly that reason. So one rule covers every family
        and the ledger's own dr-positive convention agrees with it without a special case.

        LENDER STATEMENTS ARE NOT EXCLUDED HERE, only from the feed tie: an opening mortgage
        balance is a real brought-forward position and belongs in the books. What cannot be
        tied afterwards is the MOVEMENT, because a repayment is decomposed on the way in.

        Idempotent. An opening balance posted twice is a misstatement that balances."""
        # THE DATE THE POSITION IS AS AT, REMEMBERED. The balance history needs the same
        # anchor as the trial balance, and inferring it from the earliest movement is not
        # the same answer: the corpus runner anchors on the entity's DECLARED period
        # start, and on Close Router that is 2024-06-30 against an earliest movement of
        # 2024-07-02. One day here - but the overdraft facility's own first row is
        # twenty-two days later than the books open, and an anchor that drifts with
        # whichever account happens to move first is not an anchor.
        self._opening_as_of = str(as_of or self._opening_date())[:10]
        if any(d.get("route") == "opening_balance" for d in self._decisions()):
            return {"posted": 0, "accounts": 0, "already_posted": True}
        legs, contra, named, fx_notes, fx_missing = [], ZERO, [], [], []
        for a in sorted(self.accounts.accounts.values(), key=lambda x: x.account_id):
            eid = getattr(self, "entity_id", "")   # only set when resolved via a registry
            if eid and a.entity_id and a.entity_id != eid:
                continue
            v = money(Decimal(str(a.opening_balance or 0)))
            if v == 0:
                continue
            # A FOREIGN BALANCE IS UNITS OF THAT CURRENCY. Posted raw, 427,194.53 pounds
            # became 427,194.53 dollars. Translated at the rate on the day the books open
            # (the prior period's closing rate, IAS 21.23(a)); no rate, no opening at all -
            # half an opening position is worse than none, and this one can be retried.
            try:
                v, note = self._opening_in_functional(a, v, self._opening_as_of)
            except fx.MissingRate as exc:
                fx_missing.append("%s: %s" % (a.account_id, exc))
                continue
            if note:
                fx_notes.append(note)
            if a.subtype == "client_money":
                # HELD FOR CLIENTS: brought forward against the liability to them, never
                # against the firm's equity (client_money.py)
                legs.append((a.gl, abs(v), "dr" if v > 0 else "cr"))
                legs.append((client_money.CLIENT_LIABILITY, abs(v), "cr" if v > 0 else "dr"))
                named.append(a.account_id)
                continue
            legs.append((a.gl, abs(v), "dr" if v > 0 else "cr"))
            contra += v
            named.append(a.account_id)
        if fx_missing:
            for m in fx_missing:
                self._todo("fx_rate", "opening", "Declare the exchange rate for the opening "
                           "balance of a foreign-currency account (IAS 21.21): " + m,
                           when=self._opening_as_of)
            return {"posted": 0, "accounts": 0, "fx_missing": fx_missing}
        if not legs:
            return {"posted": 0, "accounts": 0}
        if contra != 0:
            legs.append((acct.OPENING_EQUITY, abs(contra), "cr" if contra > 0 else "dr"))
        as_of = str(as_of or self._opening_date())[:10]
        did = uuid.uuid4().hex[:12]
        self.ledger.begin(did, {"kind": "opening", "legs": [
            {"account_id": aid, "ref": "opening:%s" % aid} for aid in named]})
        self.ledger.post(as_of, "Opening balances brought forward", *legs)
        self._log(decision_id=did, ref=as_of, route="opening_balance", standard="IAS 1",
                  paragraph="IAS 1.10(f) (statement of financial position at the beginning "
                            "of the earliest comparative period)",
                  detail="brought forward %d account(s): %s%s"
                         % (len(named), ", ".join(named),
                            ("; translated IAS 21.21 / s30.7: " + "; ".join(fx_notes))
                            if fx_notes else ""))
        return {"posted": len(legs), "accounts": len(named), "as_of": as_of,
                "opening_balance_equity": str(-contra)}

    def ingest_statement(self, path, account_id=""):
        """A statement file IS one account. `account_id` names which — every row inherits
        it, so a transfer between two of the entity's own accounts becomes recognisable
        (phase 1) and each posting reaches its own GL control rather than one shared
        "Bank". Omitted: behaves exactly as before, on the default control."""
        txns, dialect, breaks = norm.normalize_file(path, self.dialects, account_id)
        # THE PATTERN IS COUNTED ON BOTH DOORS. Only the multi-account ingest recorded
        # recurrence, so a standing charge arriving through a single statement was never
        # a pattern at all - three identical rents were three first sightings.
        self._record_recurrence(txns)
        self._file_in_series(txns, _charge_key)
        self._require_active_period_rows(txns, "bank statement")
        summary = {"dialect": dialect}
        txns = self._translate_foreign(txns, summary)          # IAS 21.21, see foreign.py
        self._run_flags = 0
        for i, txn in enumerate(txns):
            if txn.bank_id in self.processed:
                route = "duplicate_skipped"
            else:
                try:
                    # ONE WALL CLOCK FOR THE WHOLE ROW. Every question this row asks
                    # shares it, so a row consulting four stages cannot spend four
                    # separate timeouts discovering the same outage. See
                    # navigator/budget.py for the 14 September arithmetic.
                    # `self.llm` is a METHOD that hands back a task-tagged lane; the
                    # board itself is `self.client`. Opening the budget on the method
                    # silently did nothing at all - hasattr on a bound method is always
                    # False - so the first run after this was written was as unbounded
                    # as the one it was written for.
                    ctx = self.client.begin_row(txn.bank_id)                         if hasattr(self.client, "begin_row") else None
                    if ctx is None:
                        route = self._process_txn(txn)
                    else:
                        with ctx:
                            route = self._process_txn(txn)
                except (bud.ProviderDown, bud.BudgetExhausted) as exc:
                    # NOTHING WAS LEARNED ABOUT THIS ROW, and that is a different fact
                    # from "we could not identify it". It is not a mystery, it is not
                    # the owner's to answer, and it must not join the queue a person
                    # works through. Parked, named, and RETRIED.
                    kind = "budget" if isinstance(exc, bud.BudgetExhausted) else "provider"
                    why = prz.for_outage(kind, str(exc)[:160])
                    item = {"date": txn.date, "desc": txn.description[:60],
                            "amount": str(txn.amount), "event": "UNRESOLVED",
                            "status": "UNKNOWN", "missing": [why["says"]],
                            "ask": None, "state": "retry"}
                    item.update(why)
                    self.suspense[txn.bank_id] = item
                    self.retry[txn.bank_id] = {"date": txn.date, "reason": why["reason"],
                                               "detail": str(exc)[:160]}
                    self._save("retry", self.retry)
                    route = "RETRY(%s)" % why["reason"].upper()
                    summary[route] = summary.get(route, 0) + 1
                    # DELIBERATELY NOT MARKED PROCESSED. `processed` is what stops a row
                    # being handled twice; a row nothing was learned about has not been
                    # handled once, and marking it would make the outage permanent for
                    # every row it touched.
                    continue
                except posting.CashSourceError as exc:
                    # REJECTED, WITH ITS REASON. Nothing was written (the ledger refuses
                    # before the entry exists), so the row is not half-posted; it is
                    # recorded as refused and the refusal is a finding, never a crash
                    # that loses the rest of the batch.
                    self.rejected[txn.bank_id] = {
                        "date": txn.date, "desc": txn.description[:60],
                        "amount": str(txn.amount),
                        "account_id": getattr(txn, "account_id", "") or "",
                        "reason": "cash_source", "detail": str(exc)[:200]}
                    self._save("rejected", self.rejected)
                    self._flag(txn.bank_id, getattr(txn, "account_id", "") or "?",
                               "cash_source_refused", str(exc)[:160], txn.magnitude)
                    route = "REJECTED(CASH_SOURCE)"
                except smx.EmbedderUnavailable as exc:
                    # THE EMBEDDER IS DOWN. Park this row and keep going.
                    #
                    # One `getaddrinfo failed` used to abort the entire ingest: it rose
                    # out of _semantic_rung, through _handle_purchase, and out of
                    # ingest_statement, losing two entities of 863 and 795 rows to a
                    # momentary DNS fault. A network blip is not an accounting event.
                    #
                    # The row is PARKED, not expensed. The rung it failed in is the one
                    # that decides capitalisation, so "could not ask" must not become
                    # "not a capital asset" — that is how an outage silently expenses
                    # every asset bought while it lasts. Suspense with a stated reason is
                    # the honest answer, and the item is recoverable once the service is
                    # back.
                    # AN OUTAGE, NOT A MYSTERY - the same distinction the budget and
                    # breaker enforce for the model provider. This path wrote
                    # `event: UNKNOWN` and dropped the row into the queue a person works
                    # through, where it reads as "we could not identify this" about a row
                    # nothing ever looked at. The embedder being down is fixed by the
                    # embedder coming back, and by nobody being asked anything.
                    why = prz.for_outage("provider", str(exc)[:160])
                    item = {"date": txn.date, "desc": txn.description[:60],
                            "amount": str(txn.amount), "event": "UNRESOLVED",
                            "status": "UNKNOWN", "missing": [why["says"]],
                            "ask": None, "state": "retry",
                            "detail": str(exc)[:160]}
                    item.update(why)
                    self.suspense[txn.bank_id] = item
                    self.retry[txn.bank_id] = {"date": txn.date,
                                               "reason": "embedder_unavailable",
                                               "detail": str(exc)[:160]}
                    self._save("retry", self.retry)
                    self._flag(txn.bank_id, self._cp(txn.description),
                               "embedder_unavailable", str(exc)[:120], txn.magnitude)
                    route = "SUSPENSE(EMBEDDER_DOWN)"
                self.processed.add(txn.bank_id)
            summary[route] = summary.get(route, 0) + 1
            if i % 200 == 199:                      # crash-safe on long LIVE runs: dedupe
                self._save("processed", sorted(self.processed))   # state survives a kill
                self._save("suspense", self.suspense)
        self._save("processed", sorted(self.processed))
        self._save("halts", self.halts)
        self._save("suspense", self.suspense)
        if breaks:
            summary["source_balance_breaks"] = breaks    # missing/duplicated rows in the FILE
        swept = self.clear_by_pattern()
        if swept:
            summary["cleared_by_pattern"] = swept
        self._census(txns, summary)
        self.register.flush()
        if self._run_flags:
            summary["review_flags"] = self._run_flags
        return summary

    def _process_txn(self, txn):
        """FER doctrine: reconstruct the EVENT first (own hash chain), account second.
        UNKNOWN is the fallback — even a merchant purchase must be EARNED with evidence.
        The two chains cross-tie on bank_id."""
        did = uuid.uuid4().hex[:12]
        self.ledger.begin(did, posting.source_of(txn))
        if txn.screened:                                # screened once, at the boundary
            self._flag(txn.bank_id, txn.description[:40], "injection_pattern",
                       "instruction-like input (%s) — withheld from all LLM calls"
                       % ", ".join(txn.screened), txn.magnitude)
        cand = self.recon.detect(txn)
        e, status = cand["event"], cand["status"]
        ob = fob.assess(e.name, txn.rail,               # the OBLIGATION ENGINE: lifecycle
                        settles_open_item=cand["detail"] is not None)   # over instrument
        erec = self.events_log.append({
            # WHICH ACCOUNT THE ROW CAME OFF. The Txn has carried it since the per-account
            # ingest was built and the event record dropped it, so nothing downstream could
            # tell which statement a decision answered — including the control that ties the
            # feed to the books.
            "account_id": txn.account_id,
            "bank_id": txn.bank_id, "event": e.name, "status": status,
            "evidence": cand["evidence"], "missing": cand["missing"],
            "obligation": ob,
            "date": txn.date, "amount": str(txn.amount), "rail": txn.rail,
            "desc": txn.description, "dialect": txn.dialect,
            # IAS 21: what the BANK wrote, beside what the books carry
            **({"native_amount": str(txn.native_amount), "currency": txn.currency,
                "fx_rate": txn.fx_rate, "fx_source": txn.fx_source}
               if getattr(txn, "native_amount", None) is not None else {})})
        ok_tier = fev.tier_rank(status) >= fev.tier_rank(e.min_status)
        if e.handler == "settle" and cand["detail"] is not None:
            m = cand["detail"]
            self.sub.settle(self.ledger, m, txn.magnitude, txn.date, txn.bank_id,
                            bank=self.bank_gl(txn), native=self._native_for(txn, m))
            self._log(decision_id=did, ref=txn.bank_id, route="settle", standard="IFRS 9",
                      paragraph="IFRS 9.3.3.1 (liability extinguished)",
                      event=e.name, event_hash=erec["hash"],
                      detail="settles %s (%s)" % (m.invoice_no or m.item_id,
                                                  self._cp(txn.description)))
            return e.name
        if e.handler == "settle_receivable" and cand["detail"] is not None \
                and getattr(cand["detail"], "register_only", False):
            return self.settle_invoice_on_receipt(txn, did, cand["detail"], e, erec)
        if e.handler == "settle_receivable" and cand["detail"] is not None:
            m = cand["detail"]
            self.sub.settle_receivable(self.ledger, m, txn.magnitude, txn.date, txn.bank_id,
                                       bank=self.bank_gl(txn), native=self._native_for(txn, m))
            self._log(decision_id=did, ref=txn.bank_id, route="customer_receipt",
                      standard="IFRS 15", paragraph="IFRS 15.108 (receivable settled)",
                      event=e.name, event_hash=erec["hash"],
                      detail="settles %s (%s)" % (m.invoice_no or m.item_id,
                                                  self._cp(txn.description)))
            return e.name
        if e.handler == "unapplied_receipt" and ok_tier:
            return self._handle_unapplied_receipt(txn, did, e, erec)
        if e.handler == "lease_expense" and ok_tier:
            return self._handle_lease_expense(txn, did, e, erec)
        if e.handler == "purchase":
            return self._handle_purchase(txn, did)
        if e.handler == "refund" and ok_tier:
            out = self._handle_refund(txn, did, e, erec)
            if out:
                return out
        # IMPORT DUTY IS A COST OF THE STOCK (IAS 2.11), not a tax liability settled. The
        # tax event is right that HMRC is being paid; for a company that holds stock, duty
        # on imported goods is part of what those goods cost. VAT, PAYE, NIC, corporation
        # and stamp duty are never this - identity.import_duty says so explicitly.
        if e.name == "TAX_PAYMENT" and txn.direction == "outflow" \
                and bool(getattr(self.cfg, "holds_inventory", False)) \
                and identity.import_duty(txn):
            return self._post_inventory(
                txn, did, self._cp(txn.description), "inventory_cost",
                "IAS 2.11 - costs of purchase include import duties",
                "import duty paid to the tax authority")
        if e.name == "SALARY_PAYMENT" and txn.direction == "outflow" and ok_tier:
            # ONE ROUTINE FOR EVERY PAYROLL PAYMENT, so a month-end accrual is settled by
            # the payment that follows it (IFRS for SMEs 28.3) - employee_benefits.py
            self._book_employee_cost(
                txn, did, "pay:%s" % self._payee_key(txn.description), "net_pay",
                "PAYROLL", "IFRS for SMEs 28.3/28.4(a) - wages for the service rendered")
            return e.name
        if e.handler == "simple" and ok_tier:
            pair = e.posting.get(txn.direction)
            if pair:
                dr, cr = pair
                # THE CASH LEG IS THE ROW'S OWN ACCOUNT, never the literal "Bank".
                #
                # Seventeen of the twenty-eight event files in the Mind name "Bank" as the
                # cash side of their posting rule, because they were written when an entity
                # had one account. `bank_gl` was added when accounts became objects and the
                # events were never told: so a credit-interest row on a Santander savings
                # account debited the generic control, and the savings sub-GL — the one a
                # human reads to check the bank agrees — never moved. £365,629.93 on one
                # account of one company, from three hundred rows.
                #
                # Resolved here rather than by editing seventeen Mind files, because the
                # correct account is not knowable when the rule is WRITTEN — it depends on
                # which statement the row came off. `bank_gl` still returns "Bank" for an
                # unregistered row, so a single-account install is unchanged.
                if dr == "Bank":
                    dr = self.bank_gl(txn)
                if cr == "Bank":
                    cr = self.bank_gl(txn)
                if e.via == "receivables" and txn.direction == "inflow":
                    # PROCESSOR CLEARING FIRST (IFRS 15.47): if gross sales are already
                    # recognised through the clearing account, this payout merely
                    # SETTLES it — revenue was never the bank receipt. Clearing is
                    # PER PROCESSOR (PayPal vs Stripe gaps stay attributable).
                    clr = next((acct for prov, acct in CLEARING_BY_PROVIDER.items()
                                if prov in txn.description.lower()), "Processor clearing")
                    fpay = self.foreign_payout_legs(txn, clr)
                    if fpay:                    # foreign units at carrying (IAS 21.28)
                        self.ledger.post(txn.date, "Payout settles clearing "
                                         + txn.description[:24], *fpay[0])
                        self._log(decision_id=did, ref=txn.bank_id, route="revenue_payout",
                                  standard="IFRS 15", paragraph="settles processor clearing "
                                  "in its own currency (IAS 21.28 / s30.10)",
                                  event=e.name, event_hash=erec["hash"],
                                  detail="%s; %s" % (txn.description[:60], fpay[1]))
                        return e.name
                    clearing = (self.ledger.balance(clr)
                                - self.shadow_foreign_carrying(clr))
                    if clearing > 0 or self.cfg.payout_to_clearing:
                        # gross already itemized -> this payout SETTLES clearing; or
                        # payout arrived FIRST (founder's batch ruling): PARK it in
                        # clearing as an unidentified batch — a payout of 5 mixed
                        # customers must never be guessed into Revenue
                        self.ledger.post(txn.date, "Payout settles clearing " + txn.description[:24],
                                         (self.bank_gl(txn), txn.magnitude, "dr"),
                                         (clr, txn.magnitude, "cr"))
                        if clearing <= 0:
                            self._flag(txn.bank_id, self._cp(txn.description),
                                       "unidentified_batch",
                                       "processor batch parked in clearing — run stripe-sync "
                                       "to itemize per customer", txn.magnitude)
                        self._log(decision_id=did, ref=txn.bank_id, route="revenue_payout",
                                  standard="IFRS 15", paragraph="settles processor clearing "
                                  "(itemized gross drives revenue, never the batch)",
                                  event=e.name, event_hash=erec["hash"], detail=txn.description)
                        return e.name
                    # customer money: post DIRECT (no receivable was observably
                    # outstanding) but keep the counterparty item in the register.
                    # MONEY-BACK GUARANTEE (founder's rule): while the refund window
                    # is open the obligation is NOT finished — credit Deferred revenue
                    # and schedule the release for when the guarantee lapses
                    acct, gdays = cr, int(self.cfg.revenue_guarantee_days or 0)
                    if gdays > 0 and cr == "Revenue":
                        acct = "Deferred revenue"
                        rel = (date.fromisoformat(txn.date)
                               + timedelta(days=gdays)).isoformat()
                        self.register.add_on("defrev:" + txn.bank_id, rel, txn.magnitude,
                                             "Deferred revenue", "Revenue",
                                             "guarantee lapsed: %s" % txn.description[:26])
                    self.sub.book_ghost_receivable(
                        self.ledger, counterparty_id=self._cp(txn.description),
                        amount=txn.magnitude, when=txn.date, desc=txn.description,
                        bank_id=txn.bank_id, account=acct, ifrs_classification="IFRS_15",
                        created_by_rule="FER " + e.id)
                else:
                    self.ledger.post(txn.date, txn.description, (dr, txn.magnitude, "dr"),
                                     (cr, txn.magnitude, "cr"))
                self._log(decision_id=did, ref=txn.bank_id, route=e.name.lower(),
                          standard="FER " + e.id,
                          paragraph="; ".join(cand["evidence"])[:120] or status,
                          event=e.name, event_hash=erec["hash"], detail=txn.description)
                return e.name
        return self._park(txn, did, e, cand, erec)

    def disposal_hint(self, txn):
        """Does this inflow sound like a disposal channel? -> the question and a shortlist.

        A feed never says "sale of asset". It says FASTER PAYMENT FROM MR ADMIN, which is
        genuinely unknown and belongs in suspense. But it also says BCA AUTOMOTIVE
        REMARKETING and JOHN PYE LIQUIDATION SALE, and almost nobody receives money from an
        auction house for any other reason.

        The channel evidences that a disposal HAPPENED. It never evidences WHICH asset —
        the amount cannot say either, because an asset can sell far above or below its
        carrying value and that gap is the entire point of the gain-or-loss calculation.
        So this returns a shortlist to ask about, ordered, and chooses nothing."""
        if getattr(txn, "direction", "") != "inflow":
            return None
        channel, matched = fa.disposal_channel(txn.description)
        if not channel:
            return None
        opts = fa.candidates(self.assets, txn.magnitude, channel)
        return {"channel": channel, "matched": matched, "amount": str(txn.magnitude),
                "ask": ("%s paid in %s. That is where assets get sold — is this the "
                        "disposal of something on the books?" % (matched.upper(), txn.magnitude)),
                "candidates": [{"asset_id": a.asset_id, "description": a.description,
                                "class": a.asset_class, "cost": str(a.cost),
                                "carrying_value": str(a.carrying_value)} for a in opts]}

    def _catch_before_suspense(self, txn, did, e, erec):
        """THE LAST THING ASKED BEFORE A ROW IS CALLED A MYSTERY.

        Money arriving from a payment processor is takings. There is no other reason Stripe,
        Wise or PayPal sends a business money — and 369 such rows at one company parked with
        "What economic event was this?", which is the engine describing its own failure
        about a question that has one answer.

        THE MESH ALREADY KNEW. `global_vendor_library.json` carries
        `business_type: "payment processor"` on Stripe, PayPal and GoCardless; it simply did
        not know Wise or Revolut, and nothing read the field to route an inflow. So this
        asks the mesh rather than carrying a list of names: teach the mesh a new processor
        and the routing follows, which is the whole point of having a mesh.

        WHAT IT DOES WITH THE MONEY, AND WHY NOT REVENUE. The gross is held in
        `Processor clearing` — an asset, what the processor owes us — and NONE of it is
        called revenue. A payout is a bundle of many customers' charges, some of them
        prepaid credits and annual plans whose revenue belongs to later months, so
        recognising the batch on arrival would overstate the period by exactly the amount
        that has not been earned. What is genuinely missing is the processor's own customer
        breakdown, and that is asked for ONCE per provider rather than once per row.

        WHAT IT REFUSES. An own-account row. `TRANSFER FROM WISE BUSINESS CLOSE ROUTER`
        names Wise and is the company moving its own money between its own accounts —
        eleven such rows sit in this corpus, and claiming them would invent revenue out of
        an internal transfer. A row naming one of our own accounts has a known counterparty
        and is not a payout, whatever name is printed on it."""
        if txn.direction != "inflow":
            return None
        if self.accounts.match_alias(txn.description + " " + txn.reference,
                                     getattr(self, "entity_id", "")):
            return None                     # our own account: not a counterparty at all
        prov = _provider_of(txn.description, self.mesh_profile)
        if not prov:
            return None
        clr = next((acct for p, acct in CLEARING_BY_PROVIDER.items()
                    if p in txn.description.lower()), "Processor clearing")
        # SETTLE WHAT IS THERE; DEFER WHAT IS NOT.
        #
        # Clearing is an asset — what the processor owes us for charges already collected.
        # When the charges are known the payout SETTLES it and no revenue arises, which is
        # the whole point. When they are not, crediting clearing anyway drives it negative:
        # more paid out of it than ever went in, which `controls._clearing_never_negative`
        # exists to catch and which would be true but useless here.
        #
        # Cash received before any obligation is satisfied is a contract liability
        # (IFRS 15.106). So the remainder goes to Deferred revenue and is released when the
        # reconciliation names the charges behind it — never guessed into Revenue.
        # A payout in a foreign currency settles the units the processor holds in that
        # currency, at their carrying amount (foreign.py, IAS 21.28 / s30.10).
        fpay = self.foreign_payout_legs(txn, clr)
        if fpay:
            legs = fpay[0]
        else:
            # what is held in POUNDS: the line's foreign part waits for its own currency
            held = self.ledger.balance(clr) - self.shadow_foreign_carrying(clr)
            settle = txn.magnitude if held >= txn.magnitude else (held if held > 0 else ZERO)
            legs = [(self.bank_gl(txn), txn.magnitude, "dr")]
            if settle:
                legs.append((clr, settle, "cr"))
            if txn.magnitude - settle:
                legs.append(("Deferred revenue", txn.magnitude - settle, "cr"))
        self.ledger.post(txn.date, "Processor payout %s" % txn.description[:36], *legs)
        self._todo("processor_reconciliation", prov,
                   "Upload the %s customer reconciliation so each payout can be recognised "
                   "per contract (IFRS 15.35) rather than on the day the batch arrived"
                   % prov.title(), txn.magnitude, txn.date)
        self._log(decision_id=did, ref=txn.bank_id, route="revenue_payout",
                  standard="IFRS 15",
                  paragraph="processor payout held in clearing (15.106); revenue follows the "
                            "charges, never the batch",
                  event="REVENUE_PAYOUT", event_hash=erec["hash"],
                  detail="%s — %s payout, awaiting customer reconciliation%s"
                         % (txn.description[:60], prov, "; " + fpay[1] if fpay else ""))
        return "REVENUE_PAYOUT"

    #: What a contract-shaped item needs before it can be recognised, and what the form
    #: has to collect. Declared here so the cockpit renders the right fields rather than
    #: a free-text box, and so a new contract type is one entry and not a UI rewrite.
    TERM_NEEDS = {
        "lease_terms": {
            "standard": "IFRS 16",
            "title": "Lease terms",
            "why": "IFRS 16.22 recognises a right-of-use asset and a lease liability at "
                   "commencement; 16.5 exempts a short-term or low-value lease. Both turn "
                   "on the TERM, which no bank statement carries.",
            "fields": [
                {"name": "months", "label": "Lease term in months", "type": "int",
                 "required": True},
                {"name": "annual_rate", "label": "Interest rate in the agreement "
                                                 "(leave blank to use the IBR)",
                 "type": "rate", "required": False},
                {"name": "low_value", "label": "Underlying asset is low value (IFRS 16.5)",
                 "type": "bool", "required": False},
            ],
            "post_to": "/api/lease",
        },
    }

    def _park_for_terms(self, txn, did, need, evidence=None):
        """Park an item that needs CONTRACT TERMS, naming what is missing.

        Distinct from ordinary suspense on purpose. Suspense means the engine could not
        say what a payment was; this means it knows exactly what the payment was and
        cannot recognise it without a fact the statement does not carry. Those need
        different questions and different forms, and collapsing them is how a lease ends
        up being asked about as though nobody could identify it."""
        amt = txn.magnitude
        spec = self.TERM_NEEDS.get(need) or {}
        if txn.direction == "outflow":
            self.ledger.post(txn.date, "SUSPENSE " + txn.reference,
                             ("Suspense", amt, "dr"), (self.bank_gl(txn), amt, "cr"))
        else:
            self.ledger.post(txn.date, "SUSPENSE " + txn.reference,
                             (self.bank_gl(txn), amt, "dr"), ("Suspense", amt, "cr"))
        self.suspense[txn.bank_id] = {
            "date": txn.date, "desc": txn.reference, "amount": str(txn.amount),
            "event": "CONTRACT_TERMS", "status": "UNCLASSIFIED",
            "missing": [need], "needs": need,
            "ask": spec.get("why", ""), "state": "open",
            # A CODE, so a queue can sort "read the lease" apart from "we have no idea
            # what this is". The question here was always good; what it lacked was a
            # machine-readable reason beside it.
            "reason": "named_fact_required",
            # what was identified, so the person answering sees why they are being asked
            "identified_as": [c["item"] for c in (evidence or {}).get("candidates", [])],
        }
        self._save("suspense", self.suspense)
        self._log(decision_id=did, ref=txn.bank_id, route="ask_contract_terms",
                  standard=spec.get("standard", "—"),
                  paragraph="recognition needs terms the statement does not carry",
                  detail="%s [needs %s: %s]" % (txn.reference[:50], need,
                                                ", ".join((evidence or {}).get("items", []))[:60]))

    def _park_for_investment(self, txn, did, profile):
        """Park a payment to a broker as the INVESTMENT question.

        Distinct from ordinary suspense and from a contract-terms park: the engine knows
        the counterparty and knows the category, and what is missing is the one fact that
        settles it — whether this is the entity's own investment account or a payment to
        somebody who merely happens to be a broker. `investment.md` states the evidence
        rule; this asks the question it implies rather than letting the row fall to a
        cost caption."""
        amt = txn.magnitude
        if txn.direction == "outflow":
            self.ledger.post(txn.date, "SUSPENSE " + txn.reference,
                             ("Suspense", amt, "dr"), (self.bank_gl(txn), amt, "cr"))
        else:
            self.ledger.post(txn.date, "SUSPENSE " + txn.reference,
                             (self.bank_gl(txn), amt, "dr"), ("Suspense", amt, "cr"))
        # `self.recon` is the Reconstructor — I wrote `self.detectors`, which does not
        # exist, and it crashed the FIRST time a financial counterparty was seen. Worse
        # than one lost row: the exception unwound `ingest_accounts`, so the whole
        # period's ingest died with it.
        ev = getattr(getattr(self, "recon", None), "by_name", {}).get("INVESTMENT")
        ask = (getattr(ev, "ask", None)
               or "Is this a transfer into your own investment account, or a payment "
                  "to someone?")
        name = (profile or {}).get("canonical_name") or self._cp(txn.description)
        self.suspense[txn.bank_id] = {
            "date": txn.date, "desc": txn.reference, "amount": str(txn.amount),
            "event": "INVESTMENT", "status": "INFERRED",
            "missing": ["whether the destination is our own investment account"],
            "ask": ask, "state": "open", "reason": "named_fact_required",
            "identified_as": [w for w in [name, (profile or {}).get("business_type")] if w],
        }
        self._save("suspense", self.suspense)
        self._log(decision_id=did, ref=txn.bank_id, route="ask_investment",
                  standard="IFRS 9", event="INVESTMENT",
                  paragraph="acquiring a financial asset is not an expense; the entity "
                            "is no poorer for it (investment.md)",
                  detail="%s [%s]" % (txn.reference[:50], name))
        return "ASK(INVESTMENT)"

    def _save_stages(self, summary=None):
        """Where the time went, written down rather than inferred.

        The 14 September stall was diagnosed from gaps between timestamps in unrelated
        files, and the strongest claim the evidence supported was "consistent with
        waiting" - it could not say WHICH call waited. That is not good enough to call a
        cause settled. Every attempt now records its provider, its outcome and its
        seconds, and the slowest are kept where a person can read them.

        A TLS handshake completing says nothing about whether a model answers, so this
        measures the thing that actually matters: wall time from the call to its
        result."""
        board = self.client                 # the Switchboard; `self.llm` is a method
        stages = getattr(board, "stages", None)
        if stages is None:
            # SAY SO, RATHER THAN RETURN. This guard was written `if stages is None:
            # return`, bound to the wrong object, and a 150-row run took 56 minutes with
            # no budget in force and no file to say the budget was not in force. A silent
            # skip made a wiring failure indistinguishable from a healthy quiet run -
            # which is the exact class of defect this codebase keeps being bitten by, and
            # this time I wrote it. An unbudgeted run is allowed; an unbudgeted run that
            # looks budgeted is not.
            sz.write_json(
                os.path.join(self._paths["books"], "llm_stages.json"),
                {"active": False,
                 "why": ("this client carries no stage log, so no row budget, breaker or "
                         "timing was in force (client=%s)" % type(board).__name__)},
                indent=1, default=str)
            if summary is not None:
                summary["llm_budget_active"] = False
            return
        rec = {"active": True, "summary": stages.summary(),
               "slowest": stages.slowest(20)}
        br = getattr(board, "breaker", None)
        if br is not None:
            rec["breaker"] = {"state": br.state, "trips": br.trips,
                              "threshold": br.threshold, "cooldown": br.cooldown}
        rec["limits"] = {"row_budget_seconds": getattr(board, "row_seconds", None),
                         "attempt_timeout_seconds": getattr(board, "attempt_seconds",
                                                            None),
                         "max_attempts": getattr(board, "max_attempts", None)}
        rec["retry_queue"] = len(self.retry)
        sz.write_json(os.path.join(self._paths["books"], "llm_stages.json"), rec,
                      indent=1, default=str)
        if summary is not None and rec["summary"].get("timeouts"):
            summary["llm_timeouts"] = rec["summary"]["timeouts"]
        if summary is not None and rec.get("breaker", {}).get("trips"):
            summary["llm_breaker_trips"] = rec["breaker"]["trips"]

    def reconsider_parked(self):
        """Which parked rows a later fact has actually changed - and what may be done.

        Recurrence is cumulative, so a charge seen twice in January may be seen five
        times by May, and the January row that parked for want of a third sighting is now
        decidable. DECIDABLE IS NOT POSTABLE. If January is sealed, a set of books that
        quietly posts into it is a set of books nobody can rely on - so this reports and
        never writes: `decide` is safe to re-run, `disclose` is a prior-period item
        somebody has to choose to recognise, `leave` says why not.

        Deliberately NOT called at the end of ingest. A sweep that reopens items on its
        own changes last month's numbers while nobody is looking; the caller asks."""
        def _key_of(item):
            return item.get("series_key") or ""

        def _need_of(item):
            ev = (getattr(self.recon, "by_name", None) or {}).get(item.get("event"))
            return (getattr(ev, "evidence", None) or {}).get("recurrence_min") if ev                 else None

        plan = cold.reopen_plan(self.suspense, self.recurrence, _key_of,
                                self.period_gate.closed_through, _need_of)
        return {k: [{"bank_id": b, "date": i.get("date"), "desc": i.get("desc"),
                     "event": i.get("event"), "reason": i.get("reason"), "note": n}
                    for b, i, n in v] for k, v in plan.items()}

    def _park(self, txn, did, e, cand, erec):
        """Suspense: books stay complete (bank rec still ties) while the question is
        open; a MATERIAL open item blocks the close. The books never close on a guess."""
        caught = self._catch_before_suspense(txn, did, e, erec)
        if caught:
            return caught
        amt = txn.magnitude
        if txn.direction == "outflow":
            self.ledger.post(txn.date, "SUSPENSE " + txn.description,
                             ("Suspense", amt, "dr"), (self.bank_gl(txn), amt, "cr"))
        else:
            self.ledger.post(txn.date, "SUSPENSE " + txn.description,
                             (self.bank_gl(txn), amt, "dr"), ("Suspense", amt, "cr"))
        ask = e.ask or "What economic event was this?"
        # AN AUCTION HOUSE PAYING MONEY IN IS NOT AN ORDINARY MYSTERY. The row still parks
        # — the asset is still unidentified and guessing one would be inventing a fact —
        # but the question put to the owner names the channel and offers a shortlist off
        # the register, instead of asking "what economic event was this?" about a receipt
        # from BCA.
        hint = self.disposal_hint(txn)
        # WHY THIS PARKED, SPECIFICALLY ENOUGH TO ACT ON.
        #
        # Ten MONTHLY ACCOUNT FEE rows parked in the 14 September run with `missing: []`
        # and "What economic event was this?" - the engine declining a row, naming
        # nothing it lacked, and then asking a person to explain a line that says
        # MONTHLY ACCOUNT FEE on a bank statement. The real answer was "seen twice, I
        # want three", which needs March rather than a human. See
        # recognition/park_reason.py: the remedies differ, so the reasons must.
        ev = getattr(e, "evidence", None) or {}
        why = prz.derive(e.name, cand["status"], e.min_status, cand.get("evidence"),
                         cand["missing"], rtier,
                         recurrence=(self.recurrence.get(_charge_key(txn)) or 0),
                         recurrence_min=(ev.get("recurrence_min")
                                         if ev.get("recurrence") else None),
                         arith=getattr(self.recon, "last_arith", None))
        item = {"date": txn.date, "desc": txn.description,
                "amount": str(txn.amount), "event": e.name,
                "status": cand["status"],
                # NEVER EMPTY. A row that parked without a nameable shortfall is the
                # defect this replaces, so the derived sentence stands in when the
                # detector named nothing.
                "missing": cand["missing"] or [why["says"]],
                "ask": hint["ask"] if hint else ask, "state": "open"}
        item.update(why)
        # A LOW-SIGNAL READING IS THE QUESTION, NOT THE ANSWER. The line said something
        # (`_what_was_bought`) but not enough to book on; "nothing in this row identifies
        # what it is" would be false, so the person is shown what Pepper read.
        reading = (getattr(self, "_bought_hints", None) or {}).get(
            vm.raw_signature(txn.description))
        if e.name == "UNKNOWN" and reading and not hint:
            item["ask"] = self._reading_ask(txn.description)
            item["says"] = "The line reads like %s - not certain enough to book." \
                % reading["bought"]
            item["reading"] = reading
        if hint:
            item["disposal_hint"] = hint
            self._flag(txn.bank_id, self._cp(txn.description), "possible_disposal",
                       "%s (%s) — %d candidate assets on the register"
                       % (hint["ask"], hint["channel"], len(hint["candidates"])), amt)
        # A YOUNG STANDING CHARGE IS ONE QUESTION ABOUT A CHARGE, NOT TEN ABOUT ROWS.
        #
        # Ten MONTHLY ACCOUNT FEE rows parked in the 14 September run, each asking a
        # person "What economic event was this?" about a line reading MONTHLY ACCOUNT
        # FEE. They are one question - is this a standing bank charge - and the answer
        # covers the occurrence that prompted it and every later one.
        #
        # It matters beyond tidiness. Recurrence is backward-looking, so the first
        # sightings can NEVER reach the threshold, and January is not allowed to wait for
        # March to resolve January. The series confirmation is the route that does not
        # require a future. See recognition/cold_start.py.
        if why["reason"] == "recurrence_insufficient":
            key = _charge_key(txn)
            acc = self.accounts.get(txn.account_id or "") if txn.account_id else None
            q = cold.series_question(
                txn.description, getattr(acc, "label", None) or txn.account_id,
                self.recurrence.get(key) or 0,
                (getattr(e, "evidence", None) or {}).get("recurrence_min") or 0)
            self._todo(cold.KIND, key, q["ask"], amount=amt, when=txn.date)
            item["series_key"] = key
            item["ask"] = q["ask"]
            item["why_asked"] = q["why"]
        self.suspense[txn.bank_id] = item
        self.halts[txn.bank_id] = {"desc": txn.description,
                                   "counterparty": self._cp(txn.description),
                                   "missing": cand["missing"], "ask": ask}
        self._flag(txn.bank_id, self._cp(txn.description), "suspense",
                   "%s [%s] parked — %s" % (e.name, cand["status"], ask), amt)
        # A PARKED ROW IS THE MINTER'S ONLY INPUT. Nothing the engine could already
        # explain is ever offered for a card, so the deck grows strictly where the
        # engine is currently blind — and a card minted here changes nothing about THIS
        # row, which stays parked and asked about. It changes the next one.
        if e.name == "UNKNOWN" and getattr(self, "minter", None) is not None:
            self.minter.observe(txn.description, txn.direction)
        self._log(decision_id=did, ref=txn.bank_id, route="suspense", standard="FER " + e.id,
                  paragraph=("parked; missing: " + ", ".join(cand["missing"]))[:120],
                  event=e.name, event_hash=erec["hash"], detail=txn.description)
        return "SUSPENSE(%s)" % e.name

    @governed("answer")
    def resolve_suspense(self, bank_id, target):
        """The founder answers a parked item: `target` is an event NAME (its posting pair
        is used) or a literal account. Reclassifies out of Suspense on the item's own date
        (the period cannot have closed — material suspense blocks the seal)."""
        item = self.suspense.get(bank_id)
        if not item or item.get("state") != "open":
            raise KeyError("no open suspense item %s" % bank_id)
        amt = money(abs(Decimal(item["amount"])))
        outflow = Decimal(item["amount"]) < 0

        # THE WHITELIST OFFERED THREE ANSWERS THIS METHOD DID NOT IMPLEMENT.
        #
        # `build_options` appends PERSONAL, SUPPLIER_PAYMENT and NOT_SURE to every
        # question, and `config.personal_spend_account` even names the account PERSONAL is
        # supposed to reach - "PERSONAL answers post here (policy)". Nothing implemented
        # any of them, so an owner who tapped the option on WhatsApp got
        # `unknown event or account: PERSONAL` back. Declared, offered, and unreachable:
        # the same shape as an event no detector could fire.
        #
        # NOT_SURE is the one that matters most. It exists so a person can decline without
        # guessing, and the honest outcome of declining is that the item STAYS PARKED and
        # keeps blocking the close. Silently resolving it would turn "I don't know" into an
        # answer, which is the failure this whole system is built to refuse.
        choice = str(target).strip().upper()
        if choice in ("DIRECTOR_LOAN", "DIRECTORS_LOAN", "DIRECTOR'S LOAN"):
            return self.answer_loan(bank_id, who="Director")
        if choice == "NOT_SURE":
            self._log(decision_id=uuid.uuid4().hex[:12], ref=bank_id, route="answer",
                      standard="-", paragraph="declined: still unknown",
                      detail=item.get("desc", ""))
            return "STILL_PARKED"
        if choice == "PERSONAL":
            target = getattr(self.cfg, "personal_spend_account", None) or "Owner's drawings"
        elif choice == "SUPPLIER_PAYMENT":
            # Which supplier is a SECOND question, and the subledger cannot open a payable
            # against a counterparty nobody has named. Refused with the follow-up rather
            # than posting to a guess.
            raise ValueError(
                "SUPPLIER_PAYMENT needs the supplier before it can settle a payable - "
                "resolve with 'SUPPLIER_SETTLEMENT' once the counterparty is known, or "
                "name the expense account directly")

        # A DISPOSAL IS NOT A RECLASSIFICATION.
        #
        # Everything else here moves one amount from Suspense to a caption. A disposal
        # cannot: it has to derecognise the asset's cost AND its accumulated depreciation
        # and compute the gain or loss between them. Reclassified to "Other income" the
        # 1,500 would look settled while the asset stayed on the balance sheet, kept
        # depreciating, and showed a profit nobody earned.
        #
        # The cash leg is SUSPENSE, not Bank — the bank was already debited when the
        # receipt was parked, and debiting it again would invent money.
        if str(target).lower().startswith("disposal:"):
            asset_id = str(target).split(":", 1)[1]
            out = self.dispose_asset(asset_id, amt, item["date"], bank="Suspense",
                                     source={"kind": "answer", "legs": [
                                         {"account_id": item.get("account_id", ""),
                                          "ref": bank_id}]},
                                     reason="resolved from suspense %s" % bank_id)
            if not out.get("posted"):
                raise ValueError(out.get("why", "disposal refused"))
            item["state"], item["resolved_as"] = "resolved", "DISPOSAL of %s" % asset_id
            self.halts.pop(bank_id, None)
            self._save("suspense", self.suspense)
            self._save("halts", self.halts)
            self.events_log.append({"bank_id": bank_id, "event": "RESOLVED",
                                    "as": "DISPOSAL", "asset": asset_id, "by": "user"})
            return item

        ev_obj = next((x for x in self.registry if x.name == target.upper()), None)
        if ev_obj is not None and ev_obj.posting:
            pair = ev_obj.posting.get("outflow" if outflow else "inflow")
            if not pair:
                raise ValueError("event %s has no posting for this direction" % ev_obj.name)
            acct = pair[0] if outflow else pair[1]
            label = ev_obj.name
        else:
            # any line of the LIVE chart - a registered account's own control included
            if target not in COA and target not in self.ledger.coa:
                raise ValueError("unknown event or account: %s" % target)
            acct, label = target, target
        did = uuid.uuid4().hex[:12]
        # the answer is ABOUT the parked row: same account, same input record
        self.ledger.begin(did, {"kind": "answer", "legs": [
            {"account_id": item.get("account_id", ""), "ref": bank_id}]})
        if outflow:                                     # was Dr Suspense / Cr Bank
            self.ledger.post(item["date"], "RECLASS " + item["desc"],
                             (acct, amt, "dr"), ("Suspense", amt, "cr"))
        else:                                           # was Dr Bank / Cr Suspense
            self.ledger.post(item["date"], "RECLASS " + item["desc"],
                             ("Suspense", amt, "dr"), (acct, amt, "cr"))
        item["state"] = "resolved"
        item["resolved_as"] = label
        self.halts.pop(bank_id, None)
        self._save("suspense", self.suspense)
        self._save("halts", self.halts)
        self.events_log.append({"bank_id": bank_id, "event": "RESOLVED",
                                "as": label, "by": "user"})     # human answer, chained too
        self._log(decision_id=did, ref=bank_id, route="suspense_resolved", standard="—",
                  paragraph="user evidence", detail="%s -> %s" % (item["desc"], label))
        return item

    #: words a bank prints around a loan's name that do not identify the lender
    _LOAN_NOISE = frozenset(("fps", "bacs", "chaps", "so", "dd", "tfr", "trf", "bgc", "bp",
                             "faster", "payment", "payments", "transfer", "in", "out", "to",
                             "from", "repay", "repayment", "repaid", "received", "receipt",
                             "paid", "ref", "credit", "debit", "advance", "drawdown"))

    def answer_loan(self, bank_id, who="Director", alias=None):
        """The owner answers a parked row: "this is a loan with <who>".

        Money IN from a related person is owed back to them (a liability); money OUT to
        one is owed to the entity (an asset). The loan is registered once, as an account
        with no statement of its own, under the words the bank used to name it - so this
        row moves out of Suspense onto it, every other parked row naming it does too, and
        every later row (more lent, a repayment) posts to it with no question at all.
        -> {"account": gl, "settled": [bank_ids]}."""
        import re
        from types import SimpleNamespace
        from ..ledger.accounts import Account
        item = self.suspense.get(bank_id)
        if not item or item.get("state") != "open":
            raise KeyError("no open suspense item %s" % bank_id)
        if alias is None:
            # a token carrying a digit is a reference, never a name
            words = [re.sub(r"[^a-z']+", "", w.lower())
                     for w in str(item.get("desc") or "").split()
                     if not any(c.isdigit() for c in w)]
            alias = " ".join(w for w in words if w and w not in self._LOAN_NOISE)
        alias = str(alias).strip().lower()
        acct = next((a for a in self.accounts.accounts.values()
                     if a.has_no_statement and alias in a.aliases), None)
        if acct is None:
            inflow = Decimal(str(item["amount"])) > 0
            acct = Account(
                "rel-%s" % re.sub(r"[^a-z0-9]+", "-", alias).strip("-"),
                subtype="related_loan" if inflow else "related_advance",
                name=("Loan from %s" if inflow else "Loan to %s") % who, aliases=[alias])
            if not acct.aliases:
                raise ValueError("'%s' cannot tell this loan's rows from others - say which "
                                 "words on the statement name it" % alias)
            self.register_account(acct)
        settled = []
        for bid, it in sorted(self.suspense.items(), key=lambda kv: str(kv[1].get("date"))):
            if it.get("state") != "open":
                continue
            if bid != bank_id and self.accounts.match_alias(str(it.get("desc") or "")) is not acct:
                continue
            amt = money(abs(Decimal(str(it["amount"]))))
            row = SimpleNamespace(bank_id=bid, date=it["date"], description=it.get("desc", ""),
                                  magnitude=amt, account_id=it.get("account_id", ""),
                                  direction="inflow" if Decimal(str(it["amount"])) > 0
                                  else "outflow")
            self._post_related_loan(row, acct, {}, contra="Suspense", source={
                "kind": "answer", "legs": [{"account_id": it.get("account_id", ""),
                                            "ref": bid}]})
            it["state"], it["resolved_as"] = "resolved", acct.gl
            self.suspense[bid] = it                 # resolved, not forgotten
            self.halts.pop(bid, None)
            self.events_log.append({"bank_id": bid, "event": "RESOLVED", "as": acct.gl,
                                    "by": "user" if bid == bank_id else "user-rule"})
            settled.append(bid)
        self._save("suspense", self.suspense)
        self._save("halts", self.halts)
        return {"account": acct.gl, "settled": settled}

    LEASE_ACCOUNT = "Lease and rental costs"

    def _handle_lease_expense(self, txn, did, e, erec):
        """OPERATING_LEASE: a payment for use, read from the row's own pattern."""
        if self.cfg.lease_model != "sme_expense":
            # full IFRS 16: the term and the rate are needed, and the question stands
            self._park_for_terms(txn, did, "lease_terms",
                                 {"items": ["a payment for use: %s"
                                            % ", ".join(erec.get("evidence") or [])],
                                  "candidates": []})
            return "ASK(LEASE_TERMS)"
        return self._post_lease_expense(
            txn, did, "evidence: %s" % ", ".join(erec.get("evidence") or []),
            event=e.name, event_hash=erec.get("hash"))

    def _post_lease_expense(self, txn, did, why, event="OPERATING_LEASE", event_hash=None):
        """IFRS for SMEs 20.15: the lease payment is the expense, as it falls due.

        No right-of-use asset, no liability, no discount rate - and no question. The
        IFRS 16 engine is untouched and takes over when the entity's lease model is
        `ifrs16`."""
        amt = txn.magnitude
        self.ledger.post(txn.date, "LEASE/RENTAL " + (txn.description or "")[:34],
                         (self.LEASE_ACCOUNT, amt, "dr"), (self.bank_gl(txn), amt, "cr"))
        self._log(decision_id=did, ref=txn.bank_id, route="lease_expense",
                  standard="IFRS for SMEs",
                  paragraph="Section 20.15 - operating lease payments recognised as an "
                            "expense on a straight-line basis as they fall due",
                  event=event, event_hash=event_hash,
                  detail="%s -> %s (%s)" % ((txn.description or "")[:40],
                                            self.LEASE_ACCOUNT, why))
        return "LEASE_EXPENSE"

    UNAPPLIED = "Unapplied customer receipts"

    def _invoice_ref(self, txn):
        """The invoice number a receipt quotes, or ""."""
        m = fdet._INV_REF.search("%s %s" % (getattr(txn, "description", "") or "",
                                            getattr(txn, "reference", "") or ""))
        return m.group(0).upper() if m else ""

    def _handle_unapplied_receipt(self, txn, did, e, erec):
        """Hold a customer receipt whose paperwork has not arrived - and ask for it BY NAME.

        WHAT IS KNOWN: money arrived, from a business the mesh can name, quoting something
        shaped like one of our invoice numbers.

        WHAT IS NOT: whether revenue was earned, in which period, and at what VAT. A
        receipt proves cash, not performance (IFRS 15.31), so nothing here touches Revenue
        and nothing here touches VAT.

        AND NO RECEIVABLE IS OPENED. Being paid does not create something owed to us; a
        receipt that opens a receivable invents a debt out of a payment and then leaves it
        outstanding for ever.

        The cash is credited to a liability (IFRS 15.106) against the named customer, and
        the question is the specific one a person can actually answer: send invoice X, or
        say what this covers. `apply_receipt` then applies it - to the invoice, to revenue
        where delivery is evidenced, or to a customer advance."""
        amt = txn.magnitude
        # THE NAME THE MESH HOLDS, not the scrap of narrative. The question goes to a
        # person, and "phoenix software" is not what their remittance advice says.
        known = self.mind.resolve(txn.description) or {}
        cp = known.get("canonical_name") or self._cp(txn.description)
        inv = self._invoice_ref(txn)
        self.ledger.post(txn.date, "UNAPPLIED RECEIPT " + (txn.description or "")[:34],
                         (self.bank_gl(txn), amt, "dr"), (self.UNAPPLIED, amt, "cr"))
        ask = ("Please send invoice %s from %s, or say what this receipt of %s covers "
               "(invoice, delivery already made, or payment on account)."
               % (inv, cp, amt)) if inv else \
              ("Please say what this receipt of %s from %s covers (invoice, delivery "
               "already made, or payment on account)." % (amt, cp))
        self.unapplied[txn.bank_id] = {
            "date": txn.date, "counterparty": cp, "amount": str(amt),
            "invoice_ref": inv, "desc": (txn.description or "")[:60],
            "account_id": getattr(txn, "account_id", "") or "", "state": "open",
            "ask": ask}
        self._save("unapplied", self.unapplied)
        self.halts[txn.bank_id] = {"desc": (txn.description or "")[:40],
                                   "counterparty": cp,
                                   "missing": ["the invoice or contract behind the receipt"],
                                   "ask": ask}
        self._save("halts", self.halts)
        self._todo("unapplied_receipt", txn.bank_id, ask, amount=amt, when=txn.date)
        self._log(decision_id=did, ref=txn.bank_id, route="unapplied_receipt",
                  standard="IFRS 15",
                  paragraph="IFRS 15.106 - consideration received before the obligation "
                            "behind it is identified is a contract liability; no revenue, "
                            "no VAT and no receivable arises on receipt",
                  event=e.name, event_hash=erec["hash"],
                  detail="%s from %s held unapplied%s"
                         % (amt, cp, (" against " + inv) if inv else ""))
        return e.name

    @governed("answer")
    def apply_receipt(self, bank_id, to, invoice_no="", vat="0", when=""):
        """Answer the question a held receipt asked. `to` is how it is applied:

            INVOICE   settle the open receivable named by `invoice_no` (IFRS 15.108)
            REVENUE   delivery is evidenced, so the obligation is satisfied (15.31);
                      `vat` splits the output tax out of the gross rather than assuming
            ADVANCE   payment on account - it stays a liability, as a customer advance

        The cash leg is ALWAYS the unapplied account, never the bank: the bank was
        debited when the receipt arrived, and debiting it again would invent money."""
        item = self.unapplied.get(bank_id)
        if not item or item.get("state") != "open":
            raise KeyError("no open unapplied receipt %s" % bank_id)
        amt = money(Decimal(item["amount"]))
        when = str(when or item["date"])[:10]
        did = uuid.uuid4().hex[:12]
        self.ledger.begin(did, {"kind": "answer", "legs": [
            {"account_id": item.get("account_id", ""), "ref": bank_id}]})
        choice = str(to).strip().upper()
        if choice == "INVOICE":
            m = None
            for it in self.sub.items:
                if getattr(it, "entry_type", "") == "RECEIVABLE" and \
                        (getattr(it, "invoice_no", "") or "") == invoice_no and it.out() > ZERO:
                    m = it
                    break
            if m is None:
                raise ValueError("no open receivable %r to apply this receipt to - capture "
                                 "the invoice first" % invoice_no)
            paid = self.sub.settle_receivable(self.ledger, m, amt, when, bank_id,
                                              bank=self.UNAPPLIED)
            applied, para = "invoice %s" % invoice_no, "IFRS 15.108 (receivable settled)"
            if money(paid) < amt:
                # PART OF A RECEIPT IS STILL A RECEIPT. What the invoice could not absorb
                # stays held and keeps asking, rather than being quietly called revenue.
                item["amount"] = str(amt - money(paid))
                self._save("unapplied", self.unapplied)
                self._log(decision_id=did, ref=bank_id, route="receipt_applied",
                          standard="IFRS 15", paragraph=para,
                          detail="%s of %s applied to %s; %s still held"
                                 % (paid, amt, invoice_no, item["amount"]))
                return {"applied": str(paid), "still_held": item["amount"], "to": applied}
        elif choice == "REVENUE":
            tax = money(Decimal(str(vat or 0)))
            legs = [(self.UNAPPLIED, amt, "dr"), ("Revenue", amt - tax, "cr")]
            if tax:
                if "VAT payable" not in self.ledger.coa:
                    # THE OUTPUT TAX HAS NOWHERE TO GO. Crediting the whole gross to
                    # Revenue instead would overstate revenue by the VAT - the exact
                    # error a receipt-to-revenue shortcut makes - so this is refused
                    # until the book declares the account.
                    raise ValueError(
                        "this book has no 'VAT payable' account, so %s of output tax "
                        "cannot be separated - declare the account, or apply the receipt "
                        "to its invoice instead" % tax)
                legs.append(("VAT payable", tax, "cr"))
            self.ledger.post(when, "RECEIPT APPLIED " + item["desc"][:30], *legs)
            applied = "revenue" + (" (VAT %s)" % tax if tax else "")
            para = "IFRS 15.31 (obligation satisfied - delivery evidenced)"
        elif choice == "ADVANCE":
            self.ledger.post(when, "RECEIPT ON ACCOUNT " + item["desc"][:30],
                             (self.UNAPPLIED, amt, "dr"),
                             ("Contract liability — credits", amt, "cr"))
            applied = "customer advance"
            para = "IFRS 15.106 (payment on account - still a contract liability)"
        else:
            raise ValueError("apply a receipt to INVOICE, REVENUE or ADVANCE, not %r" % to)
        item["state"], item["applied_as"] = "applied", applied
        self.halts.pop(bank_id, None)
        self._save("unapplied", self.unapplied)
        self._save("halts", self.halts)
        self._log(decision_id=did, ref=bank_id, route="receipt_applied", standard="IFRS 15",
                  paragraph=para, detail="%s from %s applied to %s"
                                         % (amt, item["counterparty"], applied))
        return {"applied": str(amt), "still_held": "0.00", "to": applied}

    def unapplied_total(self):
        """What the register says is held - the roll-up the GL control must equal."""
        return money(sum((Decimal(i["amount"]) for i in self.unapplied.values()
                          if i.get("state") == "open"), ZERO))

    def _handle_refund(self, txn, did, e, erec):
        """Credit the SAME function the original expense used (learned cache); no
        history -> caller parks it."""
        profile, rid, src = self._resolve(txn.description, allow_llm=False)
        rec = self.fcache.get(cc.cache_key(self.cfg.entity, rid, cc.essence(txn.reference)),
                              legacy="%s|%s" % (rid, cc.essence(txn.reference)))
        if not rec:
            return None
        acct = ee.FN_ACCT[rec["function"]]
        # a refund is a receivable FROM the merchant (credit note): raise it against the
        # original function, settle it with the bank receipt — full obligation flow
        self.sub.book_ghost_receivable(
            self.ledger, counterparty_id=self._cp(txn.description), amount=txn.magnitude,
            when=txn.date, desc="REFUND " + txn.description, bank_id=txn.bank_id,
            account=acct, ifrs_classification="IAS_1_103",
            created_by_rule="refund reverses " + acct)
        self._log(decision_id=did, ref=txn.bank_id, route="refund", standard="FER " + e.id,
                  paragraph="reverses into " + acct, event=e.name, event_hash=erec["hash"],
                  detail=txn.description)
        return e.name

    def _handle_purchase(self, txn, did):
        """The MERCHANT_PURCHASE handler — the ONLY path into the vendor mesh and the
        IAS 16 / IAS 1 ladder. What used to be the pipeline's FALLBACK now runs only
        when the detectors have EARNED a purchase event (rail + merchant evidence)."""
        desc, ref = txn.description, txn.reference
        dt, amt, bank_id, hits = txn.date, txn.magnitude, txn.bank_id, txn.screened
        cost_evidence = self.answers.get(bank_id, {}) if not hits else {}
        current_expense = ca.current_expense(cost_evidence, dt)
        profile, rid, src = self._resolve(desc, allow_llm=not hits,
                                          ctx={"country": txn.country, "rail": txn.rail,
                                               "amount": txn.magnitude})
        if src in ("mesh", "library"):                  # learner learns good variants only;
            self.learner.observe(desc, pl._vendor_key(profile, desc), profile, source=src)
        # MONEY INTO A FINANCIAL ASSET IS NOT A COST, AND THE MIND ALREADY SAYS SO.
        #
        # `the_mind/events/investment.md` predicted this exactly: "Without it these
        # payments fall to UNKNOWN and reach the cost classifier, which is asked 'which
        # IAS 1 function is this?' about money that was never spent. There is no correct
        # answer to that question, so every answer is a misstatement." It then names the
        # only proof it will accept — "the event proves itself by the account being
        # declared once in the registry" — and no corpus declares a broker account, so
        # INVESTMENT never fired and 170,299.78 of shares queued for a caption.
        #
        # BEFORE THE FACET, deliberately. A facet is a PRODUCT LINE and a broker has one
        # relationship, not one per share: faceting first minted `buy azn 2y0upc` and
        # `buy dge h1lhme`, splitting a single counterparty into a cost-review group per
        # trade. It also spends an enrichment call working out the product line of a
        # purchase that is about to be parked.
        #
        # This does not post the investment. A wording match is a HINT and the event file
        # is explicit that wording alone stays INFERRED — so it asks, which is what the
        # event asked for and what nothing was doing.
        if self._is_financial(profile) and not current_expense:
            return self._park_for_investment(txn, did, profile)
        # WHICH Amazon is this? the facet separates product lines the mesh groups
        facet, fdata = self._facet(desc, profile, allow_llm=not hits,
                                   ctx={"country": txn.country})
        if fdata.get("product_line"):
            profile = {**profile,
                       "business_type": (profile.get("business_type") or "" + " — " +
                                         fdata["product_line"]).strip(" —"),
                       "sells": fdata.get("sells") or profile.get("sells") or []}
        sig = vm.raw_signature(desc)                    # api/learner paths log themselves,
        cp = self._cp(desc)                             # unknown/injected never pollute it
        # kernel SHADOW (observe-only; user answers act as document facts = memory
        # prefill). Settlements never reach here — SUPPLIER_SETTLEMENT is its own event.
        facts = self.clerk.extract(desc, profile, amt, document=self.answers.get(cp),
                                   use_llm=not hits)
        kr = ck.reason(facts, self.policy)              # policy elections shape measurement
        self._shadow(bank_id, desc, cp, kr, amt)
        # IMMUNE SYSTEM: review this purchase against the vendor's history, then record it
        ess = cc.essence(ref)
        for kind, detail in self.immune.review(cp, amt, ess, dt):
            self._flag(bank_id, cp, kind, detail, amt)
        self.immune.record(cp, amt, ess, dt)
        # CONFIDENCE x MATERIALITY, AS A GATE - it used to be a flag, and a flag does not
        # stop a posting: £2.62m went to Distribution on a guess while the review queue
        # said "verify". An identity nothing independent has confirmed carries postings
        # only until the money on it is material, or the company's words contradict it;
        # then the payment waits with a question (orchestrator/identity.py).
        if not current_expense:
            parked = self._identity_gate(txn, did, profile, cp)
            if parked:
                return parked
        # 2b: IAS 16 capitalise (+ depreciation legs on the Temporal Register)
        # consumption vendors never reach the IAS 16 ladder at all: the enriched
        # profile IS the context — a flight from an airline is not a capital asset,
        # whatever a poisoned cache or an eager model might say
        routed = None
        ask_facts, ask_text = None, None
        moduler_seen = None
        # `dsource` staying None is the signal that nothing has decided yet, so the
        # ladder below runs. An unresolved identification is not an answer either way.
        cap, driver, dsource = False, None, None
        if mdl.names_a_lease(ref) and not current_expense:
            # THE STATEMENT SAYS LEASE. Ask for the term, whatever the amount.
            #
            # This used to depend on moduler having identified a lease candidate, and
            # moduler only runs below its cap — so a £34 water cooler rental was routed
            # correctly while `DD GPU RACK LEASE SCHEDULE 1` at £16,237.95 parked as an
            # unidentifiable mystery with the word LEASE printed in it. The cap bounds
            # MODEL CALLS; it was never meant to bound comprehension, and the large
            # leases are the ones that keep a material right-of-use asset and liability
            # off the balance sheet entirely.
            #
            # `_settle_lease_payments` has already run by now, so anything still here
            # belongs to a lease nobody has recognised yet — which is precisely the
            # question the Connections queue exists to ask.
            if self.cfg.lease_model == "sme_expense":
                return self._post_lease_expense(txn, did, "named as a lease on the statement")
            self._park_for_terms(txn, did, "lease_terms",
                                 {"items": ["named as a lease on the statement"],
                                  "candidates": []})
            return "ASK(LEASE_TERMS)"
        # IAS 2 BEFORE IAS 16, FOR A COMPANY THAT HOLDS STOCK - and on THIS payment's
        # evidence, not the supplier's label. Inbound freight and duty are part of what
        # the stock cost; goods the company says this supplier makes are stock; a
        # logistics bill that does not say which way the goods moved is a question.
        supply_kind, supply_why = None, ""
        holds_stock = bool(getattr(self.cfg, "holds_inventory", False))
        if holds_stock and not current_expense and txn.direction == "outflow":
            supply_kind, supply_why = self._supply_evidence(txn, profile)
            if supply_kind == "landed_cost":
                return self._post_inventory(
                    txn, did, cp, "inventory_cost",
                    "IAS 2.11 - costs of purchase include import duties, transport and "
                    "handling", supply_why)
            if supply_kind == "goods_context":
                return self._post_inventory(
                    txn, did, cp, "inventory_purchase",
                    "IAS 2.10 - cost of purchase, an ASSET until sold (IAS 2.34)", supply_why)
            if supply_kind == "freight_unknown" and amt >= self.cfg.review_threshold:
                return self._park_freight(txn, did, cp, supply_why)
        if current_expense:
            cap, driver, dsource = False, None, "consumption-vendor"
        elif self._is_service(profile) or supply_kind in ("service_row", "storage", "outbound"):
            # A SERVICE IS NOT PPE - whether the SUPPLIER sells services or THIS PAYMENT
            # says it bought one (a manufacturer's engineering invoice). That is ALL a
            # service settles. It used
            # to mean "consumed on receipt" too, which decided inventory and advances as
            # well: a contract manufacturer guessed to be a logistics firm had every
            # payment expensed. Those questions are answered above, from the payment.
            cap, driver, dsource = False, None, "service-not-ppe"
        elif amt < mdl.MAX_AMOUNT:
            # SUBSTANCE, NOT SIZE — and this branch replaces a floor that decided on size.
            #
            # It used to be `amt < capitalisation_floor -> expense, "IAS 8.8 (immaterial)"`:
            # anything under £250 was expensed BECAUSE it was small. IAS 16 has no de
            # minimis. There is no paragraph permitting a small asset to be expensed, and
            # the floor was quietly deciding recognition for every cheap purchase in the
            # book — it is what happened to save an £85 NVIDIA consumable this morning
            # while the kernel was busy trying to capitalise it. A rule that reaches the
            # right answer for the wrong reason will reach a wrong one the moment the
            # amounts move.
            #
            # So the amount now decides only WHO IS ASKED, never what the answer is.
            # Below the checking level the question goes to moduler, which finds out what
            # the money actually bought and applies IAS 16.6/9/12 to that. Where the
            # plausible items disagree it returns nothing and the ladder below runs as
            # usual — an unresolved identification is not an answer either way.
            moduler_seen = mdl.assess(
                profile.get("canonical_name") or self._clean(desc), amt, ref,
                self.llm("vendor_enrich") if not hits else None,
                mind_dir=self.mind_dir, cache=self.moduler_cache)
            if moduler_seen["treatment"] in ("capitalise", "expense"):
                cap = moduler_seen["treatment"] == "capitalise"
                driver, dsource = moduler_seen["why"], "moduler"
            elif any(c["kind"] == "lease" for c in moduler_seen["candidates"]):
                # A CONTRACT QUESTION, NOT A CAPTION QUESTION.
                #
                # Left to the ladder this parks as "is this for long-term use?", which is
                # unanswerable and the wrong question anyway: what IFRS 16 needs is the
                # TERM and the RATE, and no amount of thinking about the bank row supplies
                # either. Recorded here with the need named, so the cockpit can put the
                # right form in front of a person instead of a free-text box.
                if self.cfg.lease_model == "sme_expense":
                    return self._post_lease_expense(
                        txn, did, "identified as a payment for use: %s"
                        % ", ".join(moduler_seen.get("items") or [])[:80])
                self._park_for_terms(txn, did, "lease_terms", moduler_seen)
                return "ASK(LEASE_TERMS)"
        # THE PRICE IS EVIDENCE OF QUANTITY - at any amount, and without a model. A
        # payment far above everything this vendor is known to sell is probably several
        # units, not one; where either reading is capital it is capitalised under IAS
        # 16.9, and otherwise the clue rides with the row. See moduler.price_clue.
        price_clue = None
        if dsource is None and not current_expense and not self._is_service(profile):
            price_clue = mdl.price_clue(profile.get("canonical_name") or self._clean(desc),
                                        amt, self.moduler_cache, self.mind_dir)
            if price_clue and price_clue["treatment"] == "capitalise":
                cap, driver, dsource = True, price_clue["why"], "price-clue"
        if dsource is None:
            # THE KERNEL DECIDES WHEN IT HAS THE FACTS. It used to run in shadow only:
            # for IKEA it derived tangible/control/own_use/36-months and answered
            # IAS16.owns() = True, while a cosine score between the bank string and IFRS
            # prose sent the £7,064 to Administration. Fifty of sixty-three capital rows
            # (£173,064) were decided that way against a kernel that had complete facts
            # and was right on every one of them.
            #
            # So the order of authority is now explicit:
            #   complete facts   -> the kernel's verdict, full stop
            #   missing facts    -> NOT a verdict; the weaker rungs may fill the gap
            #   still unresolved -> ASK. Never "expense because nothing proved otherwise".
            verdict = ck.IAS16().adjudicate(facts)
            if verdict.state == ck.OWNS:
                cap, driver, dsource = True, "IAS 16.7", "kernel(complete-facts)"
            elif verdict.state == ck.NOT_OWNS:
                cap, driver, dsource = False, verdict.why, "kernel(complete-facts)"
            else:
                # INSUFFICIENT — the kernel named what it lacks. Weaker rungs try now.
                routed = self._ifrs_route(ref, amt, profile)
                cap = (routed["owner"] == "IAS 16"
                       and routed["effect"] in ("CAPITALISE", "ATTACH",
                                                "CAPITALISE_REPLACEMENT"))
                driver, dsource = routed.get("driver"), routed.get("source", "router")
                if not cap and routed["owner"] is None:
                    # nobody claimed — the semantic rung is the last deterministic word,
                    # and the person guard still applies to it
                    cap, driver, dsource = self._semantic_rung(ref)
                # NEEDS_FACT IS NOT SILENCE. A standard that raises it has engaged and
                # already settled what happens now — IAS 38.57 expenses development spend
                # pending the six criteria and asks about the criteria on its own path.
                # Treating that as "nobody could conclude" turned a correctly expensed
                # development sprint into a capital-nature question.
                engaged = any(c.get("status") == "NEEDS_FACT"
                              for c in (routed or {}).get("claims", []))
                if not cap and not engaged:
                    # NOTHING could conclude, and nothing even tried. A material amount
                    # whose capital nature is genuinely unknown is a QUESTION, not an
                    # expense — the missing facts are named so the owner can be asked one
                    # plain thing.
                    ask_facts = [k.value for k in verdict.missing]
        # THE CAPITALISATION POLICY - IAS 16.9 aggregation of individually insignificant
        # items, recognition criteria applied to their combined value. Everything
        # above decided whether this is PPE IN NATURE; the policy decides whether the
        # company capitalises it. See orchestrator/policy.py.
        policy_note, group_members, group_id = None, [], ""
        if not self._is_service(profile) and cap:
            # WHAT THE ITEM IS: identified by the item identifier or the price, or else
            # only as much as the supplier says - a maker of lasting goods, or a retailer
            # whose line cannot tell a laptop from a cable (policy.supplier_nature)
            nature = ("standalone" if dsource in ("moduler", "price-clue")
                      else policy.supplier_nature(profile))
            verdict, policy_note, group_members = self._apply_capitalisation_policy(
                cp, amt, dt, driver, nature)
            if verdict == "ask":
                cap, ask_facts = False, ["what was bought"]
                ask_text = ("What did you buy from %s for %s? A lasting item (a laptop, a "
                            "desk, a screen) is an asset; accessories and supplies are a "
                            "cost." % (cp, amt))
            elif verdict == "expense":
                cap, dsource, driver = False, "capitalisation-policy", policy_note
                # remembered HERE, whichever path then posts the expense - a cost whose
                # function is still being asked about is still a member of its group
                self._remember_small_asset(cp, bank_id, amt, dt, None,
                                           getattr(txn, "account_id", ""))
            elif verdict == "group":
                group_id = "G-" + uuid.uuid4().hex[:6].upper()
        if not self._is_service(profile) and cap:
            self.sub.book_ghost(self.ledger, counterparty_id=cp, amount=amt, when=dt, desc=ref,
                                bank_id=bank_id, account="PPE", ifrs_classification="IAS_16_PPE",
                                created_by_rule=driver or "IAS 16.7", bank=self.bank_gl(txn))
            # ONE ROW IN THE REGISTER PER ASSET. Without it the disposal cannot be
            # posted, because IAS 16.71 needs THIS asset's cost and accumulated
            # depreciation, and the note in 16.73 needs them class by class.
            label = ("ASSET GROUP %s: %s x%d" % (group_id, cp[:24], len(group_members) + 1)
                     if group_id else
                     ("~%d x %s (IAS 16.9)" % (price_clue["quantity"], price_clue["items"][0])
                      if price_clue and price_clue.get("items") else ""))
            self.assets.add(fa.Asset(
                bank_id, description=(label or ref)[:60],
                asset_class=fa.CLASSES[1], cost=amt, acquired=dt,
                life_months=self.cfg.ppe_life_months, bank_id=bank_id,
                basis=(("IAS 16.9 group %s" % group_id) if group_id else driver or "IAS 16.7")))
            self.register.add_monthly("dep:" + bank_id, dt, self.cfg.ppe_life_months, amt,
                                      "Depreciation", "Accumulated depreciation",
                                      "depreciation %s" % ref[:30])
            self._log(decision_id=did, ref=bank_id, route="capitalise", standard="IAS 16",
                      paragraph=driver or "IAS 16.7", rejections=kr.get("rejections", []),
                      ownership=router.explain(routed) if routed else None,
                      claims=[c["standard"] + "=" + str(c["effect"])
                              for c in (routed or {}).get("claims", [])],
                      detail="%s [%s]%s" % (ref, dsource,
                                            (" {policy: %s}" % policy_note) if policy_note else ""))
            if group_id:
                self._capitalise_group_members(cp, group_members, dt, group_id, label,
                                               policy_note)
            return "capitalise"
        # 2b': IAS 38 intangibles (word-for-word pack): licences/patents/domains
        # capitalise + amortise; research is ALWAYS expense; development spend flags
        # the six-criteria question for the founder — never auto-capitalised.
        # The ROUTER already asked IAS 38 in the same breath as IAS 16, so this reads
        # the claim rather than running a second, order-dependent ladder.
        if current_expense:
            icap, idriver, isrc = False, None, "confirmed-current-expense"
        elif routed is not None:
            icap = (routed["owner"] == "IAS 38" and routed["effect"] == "CAPITALISE")
            idriver = routed.get("driver") if routed["owner"] == "IAS 38" else None
            isrc = routed.get("source", "router")
            # IAS 38 recognising development spend does not CLAIM the posting — it asks
            # the founder to demonstrate the six criteria. That arrives as NEEDS_FACT
            # rather than as an owner, and the driver has to be read off the claim.
            for c in router.needs_fact(routed, "IAS 38"):
                if c.get("driver") == "IAS38.57":
                    idriver, isrc = "IAS38.57", "six-criteria-ask"
        else:
            icap, idriver, isrc = self._ias38_decide(ref, amt, profile)
        if (icap and str(idriver or "").replace(" ", "").startswith("IAS38.25")
                and pm.bare_licence(ref)):
            # A LICENCE WITH NOTHING LASTING ABOUT IT IS A FEE (IAS 38.10/38.13). Separate
            # acquisition (38.25) presumes there is an asset to acquire; a licence charge
            # that shows no perpetual right, outright purchase or multi-year term is the
            # price of using something now - see principle_memory.bare_licence.
            icap, idriver, isrc = False, None, "licence-fee"
            self._flag(bank_id, cp, "licence_fee",
                       "licence with no lasting right shown - expensed as a fee for use "
                       "(IAS 38.10/38.13); a perpetual or multi-year licence would be "
                       "capitalised", amt)
        if icap:
            self.sub.book_ghost(self.ledger, counterparty_id=cp, amount=amt, when=dt,
                                desc=ref, bank_id=bank_id, account="Intangible assets",
                                ifrs_classification="IAS_38_INTANGIBLE",
                                created_by_rule=idriver or "IAS 38.21", bank=self.bank_gl(txn))
            # THE FRAMEWORK DECIDES THE LIFE - config.intangible_life (SMEs 18.20 cap)
            life, _life_basis = cfg_mod.intangible_life(self.cfg)
            self.register.add_monthly("amort:" + bank_id, dt, life, amt,
                                      "Amortisation", "Accumulated amortisation",
                                      "amortisation %s" % ref[:28])
            self._log(decision_id=did, ref=bank_id, route="capitalise_intangible",
                      standard="IAS 38", paragraph=idriver or "IAS 38.21",
                      rejections=kr.get("rejections", []),
                      ownership=router.explain(routed) if routed else None,
                      claims=[c["standard"] + "=" + str(c["effect"])
                              for c in (routed or {}).get("claims", [])],
                      detail="%s [%s]" % (ref, isrc))
            return "capitalise_intangible"

        # THE ASK IS THE LAST RESORT, AFTER IAS 38 HAS ALSO DECLINED.
        # Placed before the intangible branch it short-circuited it: a trademark
        # licence, which IAS 38 capitalises correctly, became a question instead
        # because the IAS 16 kernel had no tangible/purpose facts for it. Asking is
        # only right once every standard has had its turn and none could conclude.
        if ask_facts and amt >= self.cfg.capitalisation_floor:
            # ASKING IS NOT A REASON NOT TO POST — the second site in this file to make
            # that mistake, and the more expensive one, because the ask only fires ABOVE
            # the capitalisation floor: the rows it loses are the largest in the book.
            # £91,318.05 vanished from one Mee Dee account on two rows. The money left the
            # bank, the feed says so, and the books had never heard of it. Worse than the
            # cost-function case, which at least appeared in the suspense register: this
            # wrote only a `halts` entry, so the amount was in neither the ledger nor the
            # queue that reports what is unexplained.
            ask = ask_text or self._reading_ask(ref) or (
                "is this for the business's own long-term use? (%s, %s)" % (cp, amt))
            if txn.direction == "outflow":
                self.ledger.post(dt, "SUSPENSE " + ref,
                                 ("Suspense", amt, "dr"), (self.bank_gl(txn), amt, "cr"))
            else:
                self.ledger.post(dt, "SUSPENSE " + ref,
                                 (self.bank_gl(txn), amt, "dr"), ("Suspense", amt, "cr"))
            self.suspense[bank_id] = {
                "date": dt, "desc": ref, "amount": str(txn.amount), "event": "UNKNOWN",
                "status": "UNCLASSIFIED", "missing": list(ask_facts),
                "ask": ask, "state": "open", "reason": "named_fact_required"}
            self._save("suspense", self.suspense)
            self.halts[bank_id] = {
                "desc": ref[:60], "counterparty": cp, "missing": ask_facts,
                "ask": ask, "amount": str(amt)}
            self._save("halts", self.halts)
            self._flag(bank_id, cp, "capital_nature_unresolved",
                       "material amount, capital nature undetermined: missing %s"
                       % ", ".join(ask_facts), amt)
            self._log(decision_id=did, ref=bank_id, route="ask_capital_nature",
                      standard="IAS 16", paragraph="IAS 16.7 (facts incomplete)",
                      detail="%s [missing %s]" % (ref, ",".join(ask_facts)))
            return "ASK(CAPITAL_NATURE)"
        if isrc == "six-criteria-ask":
            self._flag(bank_id, cp, "ias38_development",
                       "development spend expensed pending IAS 38.57 — capitalise ONLY "
                       "if you demonstrate all six criteria (reverse + recapture)", amt)
        # 2c: prepayment (multi-period plan) -> release legs on the Temporal Register
        # THE HEADLINE GOES IN. It was never passed, so the one rung that could read
        # "ANNUAL PREMIUM" off the statement did not exist and every annual contract in
        # the corpus was expensed in a single month.
        #
        # THE CATALOGUE'S API RUNG STAYS OFF, deliberately and with the reason written
        # down rather than left as a bare `None` nobody could explain.
        #
        # It is a real closed door — the catalogue cannot grow without it — but a pricing
        # pull per material vendor is a second paid call on top of merchant enrichment,
        # on every row above the review threshold, and it buys very little: the narrative
        # rung above already reads the term off the statement for free and deterministically,
        # which is where £3,209,315 of this corpus's annual contracts actually live.
        # Turn it on when there is a vendor whose term is genuinely unstated AND material
        # enough to matter — not by default, across every company, every month.
        info = self.prepay.identify(sig, profile.get("canonical_name", desc), amt,
                                    self.cfg.functional_currency, None, headline=ref)
        if info["prepay"]:
            res = ee.post_expense(self.ledger, self.ppbook, date=dt,
                                  vendor=profile.get("canonical_name", desc), signature=sig,
                                  headline=ref, amount=amt, currency=self.cfg.functional_currency,
                                  basis="accrual", prepay=self.prepay, client=None, cc=cc, rid=rid,
                                  profile=profile, entity=self.cfg.entity, fcache=self.fcache,
                                  semantic=self.matcher,
                                  # THE ROW'S OWN ACCOUNT. Omitted, `post_expense` defaults to
                                  # the literal "Bank": every prepayment in the corpus was
                                  # credited to a phantom account, overstating Wise GBP by
                                  # 713,864.50 and inventing a "Bank - overdrawn" liability.
                                  bank=self.bank_gl(txn))
            self.register.add_monthly(res["schedule_id"], dt, res["term"], amt,
                                      res["account"], "Prepayments",
                                      "release %s" % profile.get("canonical_name", desc)[:28])
            self._log(decision_id=did, ref=bank_id, route="prepaid", standard="IAS 1",
                      paragraph="IAS 1.27 (accrual)",
                      detail="%s over %d months (%s/mo)" % (ref, res["term"], res["monthly"]))
            return "prepaid"
        # 2d: expense now (cash-to-ghost keeps the bank reconciliation complete)
        cost_evidence = {**cost_evidence, "facet": facet or "core"}
        # WHAT THIS PAYMENT SHOWS, not only what the supplier is: a goods supplier's
        # engineering invoice is a service; a stock-holder's payment to a goods supplier
        # with nothing else said might be stock and is not settled as an expense here.
        row_service = supply_kind in ("service_row", "outbound", "service", "storage")
        recognition = ca.expense_recognition(
            ref, cost_evidence,
            service=(row_service or (supply_kind is None and self._is_service(profile))),
            policy_expense=(dsource in ("materiality_floor", "capitalisation-policy")
                            and not self._unenriched(profile)),
            # possibly stock only where it could MATTER: a material payment, from a goods
            # supplier or one nothing is known about, at a company that holds stock
            inventory_possible=(holds_stock and supply_kind in ("goods_profile", None)
                                and amt >= self.cfg.review_threshold
                                and not (supply_kind is None and self._is_service(profile))),
            lease=(facts.get(ck.F.IS_LEASE) is True
                   or "leas" in str(profile.get("business_type") or "").lower()),
            capital_unresolved=(bool(ask_facts) or
                (amt >= self.cfg.capitalisation_floor
                 and ck.IAS16().adjudicate(facts).state == ck.OWNS)),
            # THE MESH DID ITS JOB; THE LEXICON THREW IT AWAY. An enriched vendor below
            # the level this engine already declares it will decide for itself (moduler's
            # own cap) does not need a word list's permission to be an expense — see the
            # note on `identified_small` in cost_assessment.
            identified_small=(not self._unenriched(profile) and amt < mdl.MAX_AMOUNT))
        assessment = ca.assess(rid, ref, profile, self.cfg.entity, self.fcache,
                               self.llm("function_classify") if not hits else None,
                               evidence=cost_evidence, semantic=self.matcher if not hits else None)
        assessment["relationship"] = rid
        assessment["recognition"] = recognition
        assessment["profile"] = profile
        # the capitalisation policy travels with the cost into whichever path posts it
        assessment["policy"] = policy_note
        fn, how = assessment["function"], assessment["source"]
        if fn is None:
            return self._review_cost(txn, did, cp, assessment,
                                     current_expense or ca.current_expense(cost_evidence, dt, recognition))
        # ---- IAS 2: STOCK IS BOUGHT ONTO THE BALANCE SHEET, NEVER INTO THE P&L -------
        #
        # The classifier says WHICH FUNCTION a cost serves. For `cost_of_sales` from a
        # vendor that sells GOODS, that answer is about the cost the stock will EVENTUALLY
        # become — it is not authority to expense the purchase today. IAS 2.34 recognises
        # the cost in the period the related revenue is recognised, and the amount is
        # derived at close as opening + purchases - closing.
        #
        # This posting used to be Dr Cost of sales / Cr Bank, so purchases and cost of
        # sales were the same number by construction and the balance sheet never carried
        # any stock. The engine could not have told you gross profit.
        #
        # SERVICES ARE NOT STOCK and never come here: cloud compute, a flight, an audit
        # fee are consumed on receipt. `_is_service` is the existing answer to that
        # question and is not re-litigated here.
        #
        # POSITIVE EVIDENCE, NEVER THE ABSENCE OF THE OPPOSITE.
        #
        # This asked only `not self._is_service(profile)` and called the result stock.
        # Failing to recognise a service does not establish that stock was bought, and a
        # vendor with no profile at all fails that test too. It put £3,110.97 of Dell and
        # Supermicro servers into Inventory at an inference marketplace — a company that
        # resells compute and has never held a physical good. Those are servers it installs
        # and runs: IAS 16, or an expense, but never stock.
        #
        # IAS 2.6 turns on what the goods are FOR — held for sale in the ordinary course of
        # business, or consumed in production — not on what the seller happens to sell.
        # No bank narrative answers that, so the entity declares it ONCE and by default
        # declares nothing: a business that carries stock says so, and every other business
        # can never accidentally acquire an inventory balance nobody can count.
        # A GOODS SUPPLIER THE COMPANY NEVER NAMED IS NOT EVIDENCE OF STOCK. A device maker
        # buying a Magic Mouse from an Apple Store is buying a mouse for a desk; the
        # classifier saying "cost of sales" does not make it merchandise. Stock needs the
        # company's own words about the supplier (goods_context, above) or the payment's
        # (landed cost). A material goods purchase with neither is ASKED; a small one
        # takes its ordinary course - never Inventory on a supplier label.
        if (fn == "cost_of_sales" and holds_stock and not current_expense
                and supply_kind == "goods_profile" and amt >= self.cfg.review_threshold):
            return self._park_stock_or_own_use(txn, did, cp)

        ess = cc.essence(ref)
        if ess == "general" and facet and facet != "core":
            ess = "facet:" + facet
        rec = self.fcache.get(assessment["key"])
        # CONFIDENCE x MATERIALITY, pointed at the FUNCTION.
        #
        # The same gate already guards vendor IDENTITY: a material amount resting on a
        # merely-INFERRED vendor flags for review. The function was ungated, so a £9,000
        # cost whose caption came from a model's sentence posted as quietly as a £9 one
        # backed by IAS 1.103. Which caption a cost lands in IS the accounting answer, so
        # it deserves the gate more than the vendor name does.
        #
        # Flagging, never blocking: the posting stands, and a human is told where to look.
        src_used = str((rec or {}).get("source", how or ""))
        inferred = src_used.startswith(("deepseek", "llm")) or "uncited" in             str((rec or {}).get("reason", ""))
        if inferred and amt >= self.cfg.review_threshold:
            self._flag(bank_id, cp, "llm_function_material",
                       "material cost classified as %s by %s, not by a cited rule"
                       % (ee.FN_ACCT[fn], src_used or "model"), amt)
        if ess == "general":
            # ESSENCE QUALITY. A 'general' essence means the cache key degenerated to
            # vendor-level, so ONE purchase's function answers every future purchase from
            # that vendor — the Amazon problem. Counted so weak keys are visible rather
            # than silently widening the cache's authority.
            self._flag(bank_id, cp, "weak_essence",
                       "essence 'general' — function keyed on the vendor, not on what "
                       "was bought", amt)
        # R&D IS A CLAIM ABOUT WHAT THE BUSINESS IS DOING. The inbox asks once per
        # supplier; a "no" moves it to operating costs. See policy._rd_gate.
        if fn == "r_and_d":
            fn = self._rd_gate(cp, bank_id, amt, dt, getattr(txn, "account_id", ""))
        self.sub.book_ghost(self.ledger, counterparty_id=cp, amount=amt, when=dt, desc=ref,
                            bank_id=bank_id, account=ee.FN_ACCT[fn], ifrs_classification="IAS_1_103",
                            created_by_rule=(rec or {}).get("reason", _EXPENSE_BASIS)[:160],
                            bank=self.bank_gl(txn))
        # WHAT DECIDED THE RECOGNITION, not only what chose the caption.
        #
        # This logged `how` — the cost classifier's source — and nothing else, so the
        # branch that decided expense-versus-capitalise left no trace on an expensed row.
        # Moduler settled three rows in a 150-row run and the decision log showed it
        # deciding none, which reads exactly like a component nothing reaches. A model
        # claim about the world that drives a posting has to be traceable to the claim.
        self._log(decision_id=did, ref=bank_id, route="expense", standard="IAS 1",
                  paragraph=_EXPENSE_BASIS,
                  detail="%s -> %s [%s]%s%s" % (
                      ref, ee.FN_ACCT[fn], how,
                      "" if not dsource else " {recognition: %s%s}" % (
                          dsource,
                          "" if not moduler_seen or not moduler_seen.get("items") else
                          " — " + ", ".join(moduler_seen["items"][:3])),
                      (" {policy: %s}" % policy_note) if policy_note else ""),
                  rejections=kr.get("rejections", []))
        return "expense"

    def _shadow(self, bank_id, desc, cp, kr, amt=None):
        krec = next((d for d in kr["decisions"] if d.get("layer") == "recognition"), None)
        tag = kr["status"] if kr["status"] != "OK" else \
            (("CAPITALISE " + krec["account"]) if krec and krec["effect"] == "CAPITALISE" else "EXPENSE")
        with open(self._paths["shadow"], "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"bank_id": bank_id, "desc": desc, "kernel": tag,
                                 "missing": kr.get("missing", [])}) + "\n")
        if kr["status"] == "HALT" and (amt is None
                                       or amt >= self.cfg.capitalisation_floor):
            # MATERIALITY GATES THE QUESTION, not just the posting. Without this the
            # kernel halted on £30 of kitchen roll for a missing benefit_period_months —
            # a real question, about an amount no one would ever capitalise. Entity 1
            # produced 40 halts against 10 capitalisations; asking the owner about every
            # immaterial unknown is how a confirmation flow gets ignored, and an ignored
            # confirmation flow is worse than none. IAS 8.8 already decides these.
            self.halts[bank_id] = {"desc": desc, "counterparty": cp,
                                   "missing": kr.get("missing", []), "ask": kr.get("ask", "")}
        else:
            self.halts.pop(bank_id, None)

    # ---------- the review loop: answers become user-evidence facts (chained) ----------
    def answer(self, counterparty, **facts):
        cur = self.answers.get(counterparty, {"_source": "user"})
        cur.update(facts)
        self.answers[counterparty] = cur
        self._save("answers", self.answers)
        self._log(route="answer", ref=counterparty, standard="—", paragraph="user evidence",
                  detail=json.dumps(facts, default=str))     # human input is chained too
        return cur

    @staticmethod
    def _month_ends_after(first, last):
        """The month-ends strictly after `first`'s month, up to `last`'s, oldest first."""
        out, cur = [], pg.month_end(first)
        end = pg.month_end(last) if last else cur
        while True:
            d = date.fromisoformat(cur) + timedelta(days=1)
            cur = pg.month_end(d.isoformat())
            if cur > end:
                return out
            out.append(cur)

    # ---------- the continuous close: tick -> invariants -> SEAL -> ANCHOR ----------
    @governed("close_period", target=lambda a, k: str(k.get("as_of") or (a[0] if a else "")))
    def close(self, as_of=None, anchor_external=True):
        as_of = str(as_of or date.today())[:10]
        # Nothing may be held in memory when a period is sealed.
        self.contracts.flush()
        self.register.flush()
        if self.period_gate.active_through:
            as_of = self.period_gate.require_close(as_of)
        self.retry_cost_reviews()
        # THROUGH THE LATEST OPEN MONTH, not only the one being sealed. The seal is still
        # for `as_of` alone; the accruals belong to every month already posted, and the
        # last month of a run has no "next month" to accrue it on the way in.
        posted, did = self.tick_schedules(max(as_of, self.period_gate.active_through or as_of))
        # IFRS for SMEs 28.3: wages for service rendered in a month belong to that month,
        # whenever the bank posts them - every month-end the books have reached
        for _me in [pg.month_end(as_of)] + self._month_ends_after(
                as_of, self.period_gate.active_through or as_of):
            self.accrue_employee_benefits(_me)
        self.ledger.begin(did)
        # THE CALENDAR'S OWN POSTINGS, before the invariants judge the books.
        #
        # These are the entries nothing in the bank feed asks for: a monetary balance is
        # worth a different number at the closing rate whether or not anything moved
        # (IAS 21.23(a)), interest accrues between payment dates (IAS 1.27), and a leg
        # stranded in transit means a feed is missing. Run here, in one declared order,
        # and posted through the SAME attributed ledger as everything else — a close
        # entry written behind the ledger would be an unchained journal line.
        steps = cs.run(self.ledger, register=getattr(self, "rates", None),
                       accounts=self.accounts, terms=getattr(self, "terms", None),
                       as_of=as_of, days=int(getattr(self.cfg, "close_accrual_days", 0) or 0),
                       functional=self._functional(),
                       native=lambda a: self.fx_native_balance(a, as_of),
                       # IAS 21.23: only at the end of a REPORTING period (config)
                       reporting=cfg_mod.is_reporting_date(self.cfg, as_of))

        def _post_steps(steps, when):
            for name, ok, detail, postings in steps:
                for p in postings:
                    pdid = did
                    if p.get("account_id"):
                        # A CASH LINE NAMES ITS ACCOUNT (posting._check_cash): a
                        # retranslation moves a bank control, so it is its own decision
                        # with that source.
                        pdid = uuid.uuid4().hex[:12]
                        self.ledger.begin(pdid, {"kind": "close_step", "legs": [
                            {"account_id": p["account_id"], "ref": "%s:%s" % (name, when)}]})
                    self.ledger.post(when, p["narrative"],
                                     *[(a, money(Decimal(str(x))), sd) for a, x, sd in p["lines"]])
                    self._log(decision_id=pdid, ref=when, route=p.get("route", "close_step"),
                              standard=name, paragraph=p.get("basis", ""),
                              detail=p["narrative"])
                    if pdid != did:
                        self.ledger.begin(did)

        _post_steps(steps, as_of)
        # IAS 21.23 AT EVERY REPORTING DATE THE BOOKS HAVE REACHED, not only the month
        # being sealed - and ONLY at reporting dates. 21.23 measures foreign monetary items
        # "at the end of each reporting period": the financial year end and any interim
        # period the company reports (config.is_reporting_date). An internal month-end is
        # not one, and foreign balances stay at their transaction rates through it
        # (founder, 2026-10-01). But a year end the books have reached while an EARLIER
        # month is still open has still ENDED, so it is retranslated here rather than
        # waiting for the backlog to clear. Each date is measured against the carrying
        # amount AT that date, oldest first, so a retried close changes nothing; only the
        # month being sealed can be blocked by its own step.
        later = []
        for me in self._month_ends_after(as_of, self.period_gate.active_through or as_of):
            if not cfg_mod.is_reporting_date(self.cfg, me):
                continue
            step = cs.fx_retranslate(self.ledger, register=getattr(self, "rates", None),
                                     accounts=self.accounts, as_of=me,
                                     functional=self._functional(),
                                     native=lambda a, me=me: self.fx_native_balance(a, me))
            _post_steps([step], me)
            later.append(("%s@%s" % (step[0], me), step[1], step[2], step[3]))
        steps = list(steps) + later
        blocked = [{"kind": "step", "check": n, "detail": d}
                   for n, ok, d, _ in steps if not ok and n in cs.BLOCKING]
        # FOREIGN PAYABLES AND RECEIVABLES are monetary items too (IAS 21.23(a)): at each
        # REPORTING date the books have reached, retranslated at that date's closing rate.
        for _rd in [pg.month_end(as_of)] + self._month_ends_after(
                as_of, self.period_gate.active_through or as_of):
            if cfg_mod.is_reporting_date(self.cfg, _rd):
                _miss = (self.retranslate_open_items(_rd)
                         + self.retranslate_shadow(_rd))
                if _miss and _rd == pg.month_end(as_of):
                    blocked.append({"kind": "step", "check": "fx_open_items",
                                    "detail": "; ".join(_miss)[:300]})
        # credits received for shares and unused at their expiry give no further service
        self.expire_share_credits(pg.month_end(as_of))
        self.ledger.begin(did)

        # ---- IAS 2: THE COST OF SALES IS DERIVED HERE, OR THE PERIOD DOES NOT CLOSE ----
        #
        #     opening + purchases - closing = cost of materials sold
        #
        # Closing stock is a COUNT. It is the one figure in this close no algorithm can
        # produce — a person walks the stockroom, and IAS 2.36(b) requires it disclosed.
        # So a period whose stock actually moved cannot close until somebody supplies it,
        # exactly like a lease that cannot be measured without its rate.
        #
        # Carrying last month's figure forward, or assuming zero, would compute a cost of
        # sales that is wrong in the P&L AND wrong in the balance sheet — and the accounts
        # would balance to the penny either way. That is the shape of error this engine
        # exists to refuse.
        period = pg.month_end(as_of)
        if self.stock.needs_count(period):
            blocked.append({
                "kind": "invariant", "check": "IAS 2 closing stock count",
                "detail": "opening %s + purchases %s, and no closing count for %s — "
                          "cost of sales cannot be derived (IAS 2.34/36(b)); "
                          "count the stock and post it with count_stock()"
                          % (self.stock.opening(period), self.stock.purchases(period),
                             period)})
        if blocked:
            # WHAT IT IS WAITING FOR, ON THE GATE ITSELF. A paused entity has to be able
            # to name its blockers without anyone re-running a close to rediscover them -
            # and the close is the expensive phase, so rediscovering is exactly what must
            # not be necessary.
            self.period_gate.record_blockers(as_of, [b.get("detail") or b.get("check")
                                                     for b in blocked])
            raise CloseBlocked(blocked)
        cogs = self.stock.cost_of_sales(period)
        if cogs is not None and cogs != ZERO and self.stock.periods.get(
                period, {}).get("expensed") is None:
            self.ledger.post(as_of, "IAS 2 cost of materials sold %s" % period,
                             ("Cost of sales", cogs, "dr"), ("Inventory", cogs, "cr"))
            self.stock.mark_expensed(period, cogs)
            self._log(decision_id=did, ref=period, route="cost_of_sales",
                      standard="IAS 2", paragraph="IAS 2.34 — recognised as the related "
                                                  "revenue is recognised",
                      detail="opening %s + purchases %s - closing %s = %s"
                             % (self.stock.opening(period), self.stock.purchases(period),
                                self.stock.closing(period), cogs))
        checks = self.verify()
        bad = [{"kind": "invariant", "check": c[0], "detail": c[2]}
               for c in checks if not c[1]]
        if bad:
            self.period_gate.record_blockers(as_of, [b.get("detail") or b.get("check")
                                                     for b in bad])
            raise CloseBlocked(bad)
        rows, tdr, _ = self.ledger.trial_balance()
        seal = self._log(route="seal", ref=as_of, standard="—", paragraph="close seal",
                         journal_head=self.ledger.head, tb_total=str(tdr),
                         payables=str(self.sub.control_balance()),
                         prepayments=str(self.ledger.balance("Prepayments")))
        result = {"as_of": as_of, "legs_posted": len(posted), "checks": checks,
                  "steps": [(n, ok, d) for n, ok, d, _ in steps],
                  "seal": seal["hash"], "git": None, "tsa": "skipped"}
        self.period_gate.complete(as_of)
        if anchor_external:
            os.makedirs(self._paths["seals"], exist_ok=True)
            try:
                token, granted = anchor.rfc3161_timestamp(al.full_digest(seal))
                tsr = os.path.join(self._paths["seals"], "%s-%s.tsr" % (as_of, seal["hash"][:8]))
                with open(tsr, "wb") as fh:
                    fh.write(token)
                result["tsa"] = "granted" if granted else "token saved (status unconfirmed)"
            except Exception as e:
                result["tsa"] = "unavailable (%s)" % type(e).__name__
            result["git"] = anchor.git_anchor(self.root, "seal %s as of %s" % (seal["hash"], as_of))
        return result

    def verify(self):
        rows, tdr, tcr = self.ledger.trial_balance()
        total = self.ledger.total("asset", "liability", "equity", "income", "expense")
        sections, ta, te, tl = ias1.sofp(self.ledger, self.accounts.gl_accounts())
        ok_chain, n_chain, bad_at = self.decisions.verify()
        books_ok, books_detail = posting.verify_books(self.ledger.path, self.decisions.path,
                                                      self.secret)
        gl_pay = -self.ledger.balance("Trade payables")
        gl_pre = self.ledger.balance("Prepayments")
        open_items = [i for i in self.suspense.values() if i.get("state") == "open"]
        # an outflow parks as Dr Suspense (+), an inflow as Cr Suspense (-): the register's
        # signed amounts negated must equal the GL balance exactly
        reg_expect = sum((-Decimal(i["amount"]) for i in open_items), ZERO)
        gl_susp = self.ledger.balance("Suspense")
        material = [i for i in open_items
                    if abs(Decimal(i["amount"])) >= self.cfg.review_threshold]
        ok_events, n_events, bad_ev = self.events_log.verify()
        # Every REGISTERED bank account is a legitimate swinger, not just the literal
        # "Bank". A current account goes overdrawn; a credit card sits in debit after a
        # refund. NB_EXEMPT was an exact-name list written when there was one control
        # called "Bank", so the moment phase 0 gave each account its own — "Bank ·2111",
        # "Credit card ·6051" — an ordinary overdraft began BLOCKING the close as an
        # abnormal balance. The register knows which accounts are real bank accounts;
        # the exemption follows it rather than a hardcoded string.
        abnormal = self.ledger.abnormal_balances(
            exempt=NB_EXEMPT + tuple(self.accounts.gl_accounts()))
        recs = list(self.decisions.records() or [])
        reversed_ids = {r.get("reverses") for r in recs if r.get("route") == "reversal"}
        rogue = sorted({r.get("route", "?") for r in recs
                        if r.get("decision_id") and r.get("route") not in REVENUE_ROUTES
                        and r.get("hash") not in reversed_ids
                        and any(acc == "Revenue" and side == "cr"
                                for acc, amt, side in (r.get("journal") or []))})
        gl_defrev = -self.ledger.balance("Deferred revenue")
        reg_defrev = self.register.outstanding(cr="Revenue")
        return [
            ("Trial balance ties (Dr == Cr)", tdr == tcr, "%s vs %s" % (tdr, tcr)),
            ("Sum of all balances == 0", total == ZERO, str(total)),
            ("Subledger control == GL Trade payables",
             self.sub.control_balance() == gl_pay,
             "%s vs %s" % (self.sub.control_balance(), gl_pay)),
            ("Receivables control == GL Trade receivables",
             self.sub.receivables_control() == self.ledger.balance("Trade receivables"),
             "%s vs %s" % (self.sub.receivables_control(),
                           self.ledger.balance("Trade receivables"))),
            ("Register prepay outstanding == GL Prepayments",
             self.register.outstanding(cr="Prepayments") == gl_pre,
             "%s vs %s" % (self.register.outstanding(cr="Prepayments"), gl_pre)),
            ("IAS 1 SOFP balances (A == E + L)", ta == te + tl, "%s vs %s" % (ta, te + tl)),
            ("Decision chain intact (HMAC)", ok_chain,
             "%d records%s" % (n_chain, "" if ok_chain else ", broken at line %s" % bad_at)),
            ("Event chain intact (HMAC, separate spine)", ok_events,
             "%d events%s" % (n_events, "" if ok_events else ", broken at %s" % bad_ev)),
            # who did what: a doctored accountability log blocks the close like a
            # doctored ledger would, because it is the record of who had authority
            ("Accountability log intact (HMAC)", *self._activity_check()),
            # the company's own words against its declarations - a hardware company that
            # holds stock booked as "no physical inventory" is a misstatement of every
            # purchase it makes, however well each one balances
            ("Company settings consistent with its description",
             not self._config_problems(), "; ".join(self._config_problems())[:300]),
            ("Books complete (journal<->decisions 1:1)", books_ok, books_detail),
            ("Every input record reached an end (posted/linked/pending/rejected)",
             not (self._load(self._paths["completeness"], {}) or {}).get("vanished"),
             "%d vanished" % len((self._load(self._paths["completeness"], {}) or {})
                                 .get("vanished") or {})),
            # A CAPTION NOBODY CHOSE IS A MISSTATEMENT THAT ADDS UP. Interest expense
            # had no mapping, so 161,651.59 of mortgage interest was presented as an
            # administrative expense and every total still tied.
            ("Every expense account has a presentation caption",
             not pr.unmapped(self.ledger.coa,
                             dict((a, self.ledger.balance(a)) for a in self.ledger.coa),
                             getattr(self.ledger, "captions", None)),
             ", ".join(pr.unmapped(self.ledger.coa,
                                   dict((a, self.ledger.balance(a))
                                        for a in self.ledger.coa),
                                   getattr(self.ledger, "captions", None)))
             or "every expense account maps to a face line"),
            # THE HELD CASH IS A REGISTER, NOT A BALANCE. Same discipline as the
            # subledger: the control is a roll-up of named customer receipts, asserted.
            ("Unapplied receipts register == GL Unapplied customer receipts",
             self.unapplied_total() == -self.ledger.balance("Unapplied customer receipts"),
             "%s vs %s" % (self.unapplied_total(),
                           -self.ledger.balance("Unapplied customer receipts"))),
            ("Suspense register == GL Suspense", reg_expect == gl_susp,
             "%s vs %s" % (reg_expect, gl_susp)),
            ("No material unresolved suspense (close gate)", not material,
             "%d open, %d material (>= %s)" % (len(open_items), len(material),
                                               self.cfg.review_threshold)),
            ("Normal balances respected (contras declared)", not abnormal,
             ", ".join("%s %s" % a for a in abnormal[:4]) or "every account on its side"),
            ("Revenue purity (only customer events credit Revenue)", not rogue,
             ("rogue routes: " + ", ".join(rogue))[:90] if rogue else "clean"),
            ("Register deferred release == GL Deferred revenue", reg_defrev == gl_defrev,
             "%s vs %s" % (reg_defrev, gl_defrev)),
            # IAS 2, tied the same way every other register is: the stock book says what
            # was bought and counted, the GL says what the asset is worth, and they are
            # asserted equal rather than one being derived from the other. A cost of sales
            # posted against a stock figure nobody can reproduce is exactly the number an
            # auditor asks for and nobody can produce.
            ("Stock book == GL Inventory", self._stock_ties()[0], self._stock_ties()[1]),
        ] + self._cost_review_checks() + self.domains.invariants(self)

    def _stock_ties(self):
        """(ok, detail) — the stock book's expected carrying amount against the GL.

        Expected is the LAST COUNTED figure plus anything bought since it was taken. Until
        a first count exists the expectation is simply everything purchased, because no
        stock has been expensed yet."""
        gl = money(self.ledger.balance("Inventory"))
        periods = sorted(self.stock.periods)
        counted, expected = None, ZERO
        for p in periods:
            slot = self.stock.periods[p]
            if slot.get("closing") is not None:
                counted, expected = p, money(Decimal(slot["closing"]))
            else:
                expected += money(Decimal(slot.get("purchases") or 0))
        if counted is None:
            expected = sum((money(Decimal(self.stock.periods[p].get("purchases") or 0))
                            for p in periods), ZERO)
        return (expected == gl,
                "%s vs %s%s" % (expected, gl,
                                "" if counted is None else " (counted %s)" % counted))

    # ---------- corrections: NEVER cancel — REVERSE (founder's rulebook) ----------
    def reverse_entry(self, ref, reason, when=None):
        """A posted entry is immutable — a correction is a NEW, chained, mirror-image
        entry that references the original. Expenses reduce by CREDIT via reversal,
        income by DEBIT via reversal; history is never edited or deleted. The decision
        record carries `reverses=<original hash>`, so the audit trail reads: posted,
        then reversed, by whom, why."""
        src = None
        for r in self.decisions.records() or []:
            if r.get("decision_id") and r.get("journal") and \
                    ref in (r.get("ref"), r.get("decision_id"), r.get("hash")):
                src = r
        if src is None:
            raise KeyError("no posted decision found for %s" % ref)
        if src.get("route") == "reversal":
            raise ValueError("refusing to reverse a reversal — post afresh instead")
        did = uuid.uuid4().hex[:12]
        # A MIRROR HAS THE ORIGINAL'S SOURCE. The entry being reversed already proved
        # which accounts it moved; the reversal moves exactly those back.
        orig = next((j.get("src") for j in self.journal_records()
                     if j.get("did") == src.get("decision_id") and j.get("src")), None)
        self.ledger.begin(did, dict(orig, kind="reversal") if orig else None)
        when = str(when or date.today())[:10]
        lines = [(acc, money(Decimal(str(amt))), "cr" if side == "dr" else "dr")
                 for acc, amt, side in src["journal"]]
        self.ledger.post(when, ("REVERSAL of %s" % (src.get("detail") or src.get("ref")))[:60],
                         *lines)
        # An invoice_open created a subledger item ALONGSIDE its journal lines. Undoing
        # only the journal leaves the item open and the control balance disagreeing with
        # the GL — Pepper's own invariant catches it, but the books are wrong until
        # someone notices. A reversal has to unwind BOTH halves in one breath.
        voided = None
        if src.get("item_id"):
            try:
                voided = self.sub.void(src["item_id"],
                                       "invoice reversed (%s) — %s" % (did, reason))
            except KeyError:
                voided = None                      # already gone: nothing to unwind
        self._log(decision_id=did, ref=src.get("ref", ""), route="reversal", standard="—",
                  paragraph=("reverses %s — %s" % (src.get("hash", "")[:16], reason))[:120],
                  reverses=src.get("hash"), detail=reason,
                  voided_item=(voided.item_id if voided else None))
        return did

    # ---------- the reconciliation PROOF ----------
    def reconcile(self, statement_path):
        """Prove the GL bank balance against a statement file and EXPLAIN any gap by
        category (bank-side not in books, book-side not in bank, duplicates, source
        balance breaks). See fer/reconciliation.py."""
        return frec.prove(self, statement_path)

    # ---------- the full per-transaction register ----------
    def transaction_register(self, out_path):
        """One row PER BANK TRANSACTION — no summaries. Joined across the two chains:
        the EVENT record (what happened, with its evidence) and the DECISION record
        (what was posted, with the ACTUAL journal lines captured at posting time).
        UTF-8 CSV for Excel; regenerable identically from the sealed chains forever."""
        import csv as _csv
        by_ref = {}
        for rec in self.decisions.records() or []:
            ref = rec.get("ref")
            if ref and rec.get("decision_id") and ref not in by_ref:
                by_ref[ref] = rec
        rows = []
        for ev in self.events_log.records() or []:
            bid = ev.get("bank_id")
            if not bid or ev.get("event") == "RESOLVED":
                continue
            d = by_ref.get(bid, {})
            postings = " | ".join("%s %s %s" % (str(side).upper(), acc, amt)
                                  for acc, amt, side in d.get("journal", []))
            susp = self.suspense.get(bid, {})
            ob = ev.get("obligation") or {}
            rows.append({"date": ev.get("date", ""), "bank_id": bid,
                         "description": ev.get("desc", ""), "rail": ev.get("rail", ""),
                         "amount": ev.get("amount", ""), "event": ev.get("event", ""),
                         "status": ev.get("status", ""),
                         "evidence": "; ".join(ev.get("evidence", [])),
                         "obligation": ("created=%s outstanding=%s settlement=%s" % (
                             "yes" if ob.get("created") else "no",
                             "yes" if ob.get("outstanding") else "no",
                             ob.get("settlement", ""))) if ob else "",
                         "route": d.get("route", ""), "standard": d.get("standard", ""),
                         "paragraph": d.get("paragraph", ""), "postings": postings,
                         "suspense": susp.get("state", ""), "ask": susp.get("ask", ""),
                         "event_hash": ev.get("hash", ""),
                         "decision_hash": d.get("hash", "")})
        cols = ["date", "bank_id", "description", "rail", "amount", "event", "status",
                "evidence", "obligation", "route", "standard", "paragraph", "postings",
                "suspense", "ask", "event_hash", "decision_hash"]
        parent = os.path.dirname(out_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(out_path, "w", encoding="utf-8-sig", newline="") as fh:
            w = _csv.DictWriter(fh, fieldnames=cols)
            w.writeheader()

            def safe_cell(value):
                if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")) \
                        and not re.fullmatch(r"[+-]?\d[\d,]*(\.\d+)?", value):
                    return "'" + value
                return value

            w.writerows(({k: safe_cell(v) for k, v in row.items()} for row in
                         sorted(rows, key=lambda r: (r["date"], r["bank_id"]))))
        return len(rows)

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
        ias1.render(self.ledger, report_date, self.sub, out=emit,
                    bank_accounts=self.accounts.gl_accounts())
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
        for src in ("journal.jsonl", "decisions.jsonl", "events.jsonl", "review.jsonl"):
            p = os.path.join(self._paths["books"], src)
            if os.path.exists(p):
                with open(p, encoding="utf-8") as s, \
                        open(os.path.join(outdir, src), "w", encoding="utf-8") as d:
                    d.write(s.read())
        ok, n, bad = self.decisions.verify()
        books_ok, books_detail = posting.verify_books(self.ledger.path, self.decisions.path,
                                                      self.secret)
        with open(os.path.join(outdir, "chain_verification.txt"), "w", encoding="utf-8") as fh:
            fh.write("decision chain: %s (%d records, knowledge pack %s)\n"
                     % ("INTACT" if ok else "BROKEN at %s" % bad, n, self.pack))
            fh.write("books completeness: %s (%s)\n" % ("OK" if books_ok else "FAIL", books_detail))
            fh.write("seal tokens (RFC 3161): %s\n" % ", ".join(sorted(
                os.listdir(self._paths["seals"]))) if os.path.isdir(self._paths["seals"]) else "none\n")
        return outdir

    # ---------- snapshot for Frontview / status ----------
    def snapshot(self):
        rf = self.sub.rollforward()
        shadow = []
        if os.path.exists(self._paths["shadow"]):
            with open(self._paths["shadow"], encoding="utf-8") as fh:
                shadow = [json.loads(l) for l in fh if l.strip()][-20:]
        ok_chain, n_chain, _ = self.decisions.verify()
        seals = sorted(os.listdir(self._paths["seals"])) if os.path.isdir(self._paths["seals"]) else []
        review = []
        if os.path.exists(self._paths["review"]):
            with open(self._paths["review"], encoding="utf-8") as fh:
                review = [json.loads(l) for l in fh if l.strip()]
        return {
            "review_flags": len(review), "review_tail": review[-10:],
            "journal_entries": len(self.ledger.journal),
            "processed_bank_lines": len(self.processed),
            "learner_events": self.learner.log.count(),
            "learner_vendors": len(self.learner.model),
            "decision_records": n_chain, "chain_intact": ok_chain,
            "event_records": self.events_log.verify()[1],
            "suspense_open": sum(1 for i in self.suspense.values() if i.get("state") == "open"),
            "enrich_failures": self.enrich_failures,
            "unenriched_vendors": sum(1 for r in self.mind.by_ckey.values()
                                      if self._unenriched(r.get("profile"))),
            "event_lint": self.event_lint,
            "knowledge_pack": self.pack, "semantic": self.semantic,
            "secret_storage": crypto.secret_mode(self.root),
            "seals": len(seals), "last_seal_token": seals[-1] if seals else "—",
            "halts": self.halts, "shadow_tail": shadow,
            "rollforward": {k: str(v) for k, v in rf.items()},
            "aging": {k: str(v) for k, v in self.sub.aging(str(date.today())).items()},
            "deferred": len(self.deferred),
            "checks": [(n, bool(ok), d) for n, ok, d in self.verify()],
        }
