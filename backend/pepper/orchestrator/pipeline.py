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
import json
import os
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP

from ..ledger import accounts as acct
from ..ledger import mortgage as mtg
from ..ledger import leases as lz
from ..ledger import assets as fa
from ..ledger import movements as mv
from ..ledger import domain_impls as di
from .. import domains as dom
from ..ledger import close_steps as cs
from ..ledger import subledger as sl
from ..ledger import expense_engine as ee
from ..ledger import schedules as sch
from ..ledger import presentation as pr
from ..ledger import ias1
from ..ledger import posting
from ..mind import cost_classifier as cc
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
from ..fer import obligation as fob
from ..fer import reconciliation as frec
from ..revenue import ifrs15 as rev
from .. import config as cfg_mod

ZERO = Decimal("0.00")

COA = {
    "Bank": "asset", "PPE": "asset", "Accumulated depreciation": "asset",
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
    "Contract asset": "asset",                     # IFRS 15.107 (performance before right)
    "Processor clearing": "asset",                 # Stripe: gross sale -> fee -> payout
    "PayPal clearing": "asset",                    # one clearing PER processor: a recon
                                                   # gap stays attributable
    "Allowance for doubtful debts": "asset",       # contra-asset (ECL-ready)
    "Trade payables": "liability",
    "Deferred revenue": "liability",               # obligation not yet satisfied (IFRS 15)
    "Owner's funding": "equity", "Retained earnings": "equity",
    "Owner's drawings": "equity",                  # contra-equity
    "Revenue": "income", "Other Income": "income",
    "Sales returns": "income",                     # contra-revenue (debit-normal)
    "Discounts allowed": "income",                 # contra-revenue (debit-normal)
    "Discounts received": "income",
    "Cost of sales": "expense", "Payment processing fees": "expense",
    "Research and development": "expense",
    "Selling and marketing": "expense", "Distribution": "expense",
    "Administration": "expense", "Staff costs": "expense",
    "Bank charges": "expense", "Finance costs": "expense", "Depreciation": "expense",
    "Amortisation": "expense",
}
# CONTRA accounts (founder's rulebook): they deliberately run AGAINST their family's
# normal side — returns and discounts are debit-normal income, accumulated
# depreciation is credit-normal asset, drawings are debit-normal equity.
CONTRA = ("Accumulated depreciation — ROU","Accumulated depreciation", "Accumulated amortisation", "Sales returns",
          "Discounts allowed", "Allowance for doubtful debts", "Owner's drawings")
NB_EXEMPT = ("Suspense", "Bank")          # legitimate swingers: parking / overdraft
# Revenue purity: ONLY customer events may credit Revenue — a SaaS selling its own
# PPE books a gain in Other Income, never turnover. Routes allowed to touch it:
REVENUE_ROUTES = {"revenue_payout", "revenue", "close_tick", "reversal",
                  "suspense_resolved", "invoice_open", "contract", "customer_receipt"}
CLEARING_BY_PROVIDER = {"paypal": "PayPal clearing"}   # default: Processor clearing
GOODS = ("manufactur", "retail", "electronics", "hardware", "furniture", "equipment",
         "wholesale", "distributor", "goods", "appliance", "computer")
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


def money(x):
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)



def _month_after(start, n):
    """The same day-of-month, n months on — how a lease charges interest."""
    y, m = int(str(start)[:4]), int(str(start)[5:7])
    d = str(start)[8:10] or "01"
    total = (m - 1) + int(n)
    y2, m2 = y + total // 12, total % 12 + 1
    day = min(int(d), 28)                 # never roll into the next month
    return "%04d-%02d-%02d" % (y2, m2, day)


class Pepper:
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
        chart = dict(COA)
        chart.update(dom.Registry(list(di.ALL)).chart())   # every domain's own GL lines
        chart.update(self.accounts.gl_accounts())
        chart.setdefault("Transfers in transit", "asset")   # unpaired leg parking, phase 1
        self.ledger = posting.ChainedLedger(chart, os.path.join(bk, "journal.jsonl"),
                                            secret=self.secret, contra=CONTRA)
        self.sub = sl.CounterpartySubledger(os.path.join(tm, "subledger.json"))
        self.register = sch.TemporalRegister(os.path.join(tm, "temporal_register.json"))
        self.mind = vm.VendorMind(os.path.join(tm, "vendor_mind.jsonl"))
        self.fcache = cc.FunctionCache(os.path.join(tm, "cost_function_learned.jsonl"))
        self.learner = pl.PredictiveLearner(os.path.join(tm, "navigation_log.jsonl"),
                                            os.path.join(tm, "vendor_model.json"),
                                            cutover=True)   # serve locally ONLY per-vendor
                                                            # trusted (>=8 shadowed @ >=95%)
        self.catalogue = pp.PricingCatalogue(os.path.join(tm, "vendor_pricing_learned.jsonl"),
                                             os.path.join(tm, "vendor_pricing.json"))
        self.prepay = pp.PrepaymentModule(self.catalogue)
        self.ppbook = pp.PrepaymentBook(os.path.join(tm, "prepayment_book.json"))
        self.ias16 = pm.load_principles(os.path.join(tm, "principles", "ias16"))
        p38 = os.path.join(tm, "principles", "ias38")
        self.ias38 = pm.load_principles(p38) if os.path.isdir(p38) else []
        self.ias38_cache = pm.LearnedCache(os.path.join(p38, "_learned.jsonl"))
        self.decisions = al.DecisionLog(os.path.join(bk, "decisions.jsonl"), secret=self.secret)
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
        self.event_lint = fev.lint(self.registry, COA)
        self.events_log = al.DecisionLog(os.path.join(bk, "events.jsonl"),   # SEPARATE chain
                                         secret=self.secret)                 # (founder ruling)
        if self.client is not None and hasattr(self.client, "events_log"):
            self.client.events_log = self.events_log   # route activations get chained
        self.recon = fdet.Reconstructor(
            self.registry,
            own_accounts=self.cfg.own_accounts,
            payout_providers=self.cfg.payout_providers,
            settle_probe=lambda t: self.sub.match_open(self._cp(t.description), t.magnitude,
                                                       t.date, t.reference, self.matcher),
            receivable_probe=lambda t: self.sub.match_open_receivable(
                self._cp(t.description), t.magnitude, t.date, t.reference),
            merchant_probe=self._merchant_probe,
            history_probe=lambda cp: self.immune.state.get(cp, {}).get("recent", []))
        self._paths = {"processed": os.path.join(bk, "processed.json"),
                       "halts": os.path.join(bk, "halts.json"),
                       "answers": os.path.join(bk, "answers.json"),
                       "shadow": os.path.join(bk, "shadow.jsonl"),
                       "deferred": os.path.join(bk, "deferred.json"),
                       "suspense": os.path.join(bk, "suspense.json"),
                       "leases": os.path.join(bk, "leases.json"),
                       "review": os.path.join(bk, "review.jsonl"),
                       "books": bk, "seals": os.path.join(root, "seals")}
        self.processed = set(self._load(self._paths["processed"], []))
        self.leases = self._load(self._paths["leases"], {})   # active leases, for settlement
        # THE FIXED ASSET REGISTER. `PPE` in the GL is a roll-up of this, asserted at
        # close and never plugged — the same discipline as the counterparty subledger.
        self.assets = fa.AssetRegister(os.path.join(bk, "asset_register.json"))
        # THE DOMAIN REGISTRY. Chart additions, close invariants, movement-note accounts,
        # route mappings and the liveness sweep are ASSEMBLED from here rather than
        # hardcoded in five different places. Adding a domain wires all five at once; a
        # domain that forgets one is reported by `missing_obligations()` instead of
        # discovered by an audit a month later.
        self.domains = dom.Registry(list(di.ALL))
        self.halts = self._load(self._paths["halts"], {})
        self.answers = self._load(self._paths["answers"], {})
        self.deferred = self._load(self._paths["deferred"], [])     # legacy (pre-FER) display
        self.suspense = self._load(self._paths["suspense"], {})
        self.contracts = rev.ContractRegistry(os.path.join(bk, "revenue_contracts.json"))
        self.enrich_failures = 0                       # per-run counter (status shows it)

    # ---------- state helpers ----------
    @staticmethod
    def _load(path, default):
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                return json.load(fh)
        return default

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
        self._log(kind="ACCOUNT_REGISTERED", account_id=account.account_id,
                  subtype=account.subtype, gl=account.gl, currency=account.currency,
                  basis="account register")
        return account

    def _own_names(self):
        """The names this business is known by on a bank statement — legal name first,
        then any trading names. Empty by default, so an install that never onboarded a
        name behaves exactly as before rather than matching everything."""
        names = [getattr(self.cfg, "legal_name", "") or ""]
        names += list(getattr(self.cfg, "trading_names", ()) or ())
        return [n for n in names if str(n).strip()]

    def recognise_lease(self, lease_id, payment, months, timing="advance",
                        annual_rate=None, risk_free=None, spread=None,
                        asset="", lessor="", purchase_option=False, low_value=False,
                        commencement="", initial_direct_costs="0",
                        incentives_received="0", restoration="0"):
        """Recognise a lease at commencement — IFRS 16.22, or take the 16.5 exemption.

        A LEASE IS NOT A BANK ROW. It arrives as a contract, so this is a declaration the
        owner or a document makes, exactly like a loan facility. What the bank feed then
        shows is the monthly payment, and that settles against the liability this creates.

        Returns the decision, including whether the rate was PROVISIONAL and the question
        to put to the owner if so."""
        ok, why = lz.exempt(months, low_value=low_value, purchase_option=purchase_option,
                            policy_low_value=bool(getattr(self.cfg, "lease_low_value_election",
                                                          False)))
        if ok:
            # 16.6: expensed straight-line. No asset, no liability, and the ELECTION is
            # recorded — a lease kept off the balance sheet by choice must be visible as
            # a choice, not as an absence.
            did = uuid.uuid4().hex[:12]
            self._log(decision_id=did, ref=lease_id, route="lease_exempt",
                      standard="IFRS 16", paragraph=why,
                      detail="%s x %s months expensed straight-line" % (payment, months))
            return {"recognised": False, "why": why, "monthly_expense": money(Decimal(str(payment)))}

        rate, basis, provisional = (Decimal(str(annual_rate)), "rate stated in the agreement", False)             if annual_rate is not None else lz.ibr(risk_free=risk_free, spread=spread)
        if rate is None:
            self._flag(lease_id, asset, "lease_unmeasurable", basis, Decimal(str(payment)))
            return {"recognised": False, "why": basis, "ask": lz.rate_question(asset, months)}

        liability = lz.liability(payment, rate, months, timing)
        paid_now = Decimal(str(payment)) if timing == "advance" else ZERO
        rou = lz.rou_cost(liability, paid_at_commencement=paid_now,
                          initial_direct_costs=initial_direct_costs,
                          incentives_received=incentives_received, restoration=restoration)
        did = uuid.uuid4().hex[:12]
        self.ledger.begin(did)
        legs = [("Right-of-use assets", rou, "dr"),
                ("Lease liabilities (non-current)", liability, "cr")]
        if paid_now:
            legs.append(("Bank", paid_now, "cr"))
        self.ledger.post(commencement or "1900-01-01",
                         "LEASE COMMENCEMENT " + (asset or lease_id)[:30], *legs)
        sched = lz.schedule(payment, rate, months, timing)
        start = (commencement or "1900-01-01")[:10]

        # THE LEASE MUST UNWIND, or it is recognised once and then frozen — an asset that
        # never depreciates and a liability that never falls, both wrong by a little more
        # every month while the accounts still balance.
        #
        # Two schedules on two different shapes (16.31/32 straight line, 16.36/37 reducing
        # balance), so they register differently. Depreciation is `add_monthly`; interest
        # is one dated leg per period, because a reducing balance has a different amount
        # every time and averaging it would misstate every period except the middle one.
        self.register.add_monthly("leasedep:" + lease_id, start, int(months), rou,
                                  "Depreciation", "Accumulated depreciation — ROU",
                                  memo="IFRS 16.31/32 %s" % (asset or lease_id)[:40])
        for period, _open, _pay, interest, _close in sched:
            if interest <= 0:
                continue
            self.register.add_on("leaseint:%s:%d" % (lease_id, period),
                                 _month_after(start, period), interest,
                                 "Interest expense", "Lease liabilities (non-current)",
                                 memo="IFRS 16.36/37 period %d" % period)

        # WHAT THE BANK FEED WILL SHOW. The payment settles this liability, and without a
        # way back to the lease it lands on the merchant path and becomes an expense —
        # rent recognised twice, once as depreciation and interest, once as a supplier.
        # A PER-LEASE SUBLEDGER, not just a payment matcher.
        #
        # The GL carries ONE "Lease liabilities" line for every lease in the business, so
        # a termination cannot be posted from it: 16.46(a) needs THIS lease's liability
        # and THIS lease's accumulated depreciation. Same reason PPE needed an asset
        # register. The control is the roll-up of these, asserted and never plugged.
        self.leases[lease_id] = {
            "asset": asset, "payment": str(money(Decimal(str(payment)))),
            "months": int(months), "timing": timing, "commencement": start,
            "lessor": (lessor or asset or "").lower(),
            "gl": "Lease liabilities (non-current)",
            "rou_cost": str(rou), "accumulated_depreciation": "0.00",
            "liability": str(liability), "status": "active"}
        self._save("leases", self.leases)

        out = {"recognised": True, "liability": liability, "rou": rou,
               "rate": str(rate), "provisional": provisional, "basis": basis,
               "monthly_depreciation": lz.depreciation(rou, months),
               "schedule": sched}
        if provisional:
            # ACT, THEN ASK. The lease is on the balance sheet — 16.22 requires that — but
            # the rate is knowably too low and the error runs one way, so the owner is
            # asked and the entry is marked for remeasurement rather than left to settle.
            out["ask"] = lz.rate_question(asset or lease_id, months, rate)
            self._flag(lease_id, asset, "lease_rate_provisional",
                       out["ask"]["ask"], liability)
        self._log(decision_id=did, ref=lease_id, route="lease_commencement",
                  standard="IFRS 16", paragraph="IFRS 16.22/24/26",
                  detail="ROU %s / liability %s at %s%s"
                         % (rou, liability, rate, " (PROVISIONAL)" if provisional else ""))
        return out

    def tick_schedules(self, as_of, decision_id=None, log=True):
        """Post the calendar's due legs AND teach the asset register what was charged.

        The two used to drift silently. `tick` posted depreciation into the GL while the
        register's own accumulated depreciation stayed at zero, so every carrying value
        was the full cost and every disposal would have computed its gain against a
        number nobody had updated. The GL said 12,000 charged; the register said none.

        A control account and its subledger have to move together or the control is not
        controlling anything — the same reason the counterparty subledger is asserted
        against Trade payables at close.

        IT WRITES ITS OWN DECISION RECORD. The first version opened a decision id, posted
        against it, and left `close()` to write the record — safe inside close and a
        completeness breach anywhere else. Called directly it produced journal entries
        with no decision, which is exactly what the books-complete invariant exists to
        catch, and exactly the call an API would make. `log=False` is for the one caller
        that writes a richer record itself."""
        did = decision_id or uuid.uuid4().hex[:12]
        self.ledger.begin(did)
        posted = self.register.tick(self.ledger, as_of)
        for leg in posted:
            src = leg.get("source", "")
            if src.startswith("dep:"):
                self.assets.charge(src[4:], leg["amount"], save=False)
            elif src.startswith("leasedep:"):
                self._lease_move(src[9:], "accumulated_depreciation", leg["amount"])
            elif src.startswith("leaseint:"):
                # interest GROWS the liability (16.36(a)) — one leg per period, so the
                # lease's own balance follows the schedule instead of a portfolio average
                self._lease_move(src[9:].rsplit(":", 1)[0], "liability", leg["amount"])
        self.assets._save()
        self._save("leases", self.leases)
        if posted and log:
            self._log(decision_id=did, ref=str(as_of)[:10], route="close_tick",
                      standard="IAS 1", paragraph="IAS 1.27 (accrual basis)",
                      detail="%d schedule legs posted" % len(posted))
        return posted, did

    def _lease_move(self, lease_id, field, amount):
        """Move one lease's own balance. Silent on an unknown lease — a leg for a lease
        that is not in the register is a finding for the close, not a crash mid-tick."""
        L = self.leases.get(lease_id)
        if L is None:
            return
        L[field] = str(money(Decimal(L.get(field, "0")) + Decimal(str(amount))))

    def terminate_lease(self, lease_id, when, termination_payment="0", reason=""):
        """End a lease early — IFRS 16.46(a).

            Dr  Lease liability              what is still owed on THIS lease
            Dr  Accumulated depreciation     what has been charged on THIS lease
                Cr  Right-of-use asset       the gross cost
                Cr  Bank                     any termination payment
                Cr  Gain on termination      the balance

        The balancing figure is the gain or loss, and 16.46(a) is explicit that it goes to
        profit or loss. It arises because the liability and the asset were never the same
        number after day one: the liability unwinds on a reducing balance while the asset
        depreciates straight line, so at any point before the end they have drifted apart —
        and that drift, plus whatever it costs to walk away, IS the result.

        Both schedules stop. A termination that cancelled only the depreciation would keep
        charging interest on a liability that no longer exists, and one that cancelled only
        the interest would keep depreciating an asset the entity no longer has the right to
        use. Neither would look wrong on the face of the accounts.

        A gain here is NOT revenue, for the same reason a disposal gain is not (IAS 16.68,
        and IAS 1.34 on not offsetting) — it goes to other income."""
        L = self.leases.get(lease_id)
        if L is None:
            return {"posted": False, "why": "no lease %r" % lease_id}
        if L.get("status") != "active":
            return {"posted": False, "why": "%s is already %s" % (lease_id, L.get("status"))}
        liability = money(Decimal(L.get("liability", "0")))
        accum = money(Decimal(L.get("accumulated_depreciation", "0")))
        rou = money(Decimal(L.get("rou_cost", "0")))
        paid = money(Decimal(str(termination_payment or 0)))
        result = money(liability + accum - rou - paid)

        legs = []
        if liability:
            legs.append((L["gl"], liability, "dr"))
        if accum:
            legs.append(("Accumulated depreciation — ROU", accum, "dr"))
        legs.append(("Right-of-use assets", rou, "cr"))
        if paid:
            legs.append(("Bank", paid, "cr"))
        if result > 0:
            legs.append(("Other income — gain on lease termination", result, "cr"))
        elif result < 0:
            legs.append(("Other expense — loss on lease termination", -result, "dr"))

        did = uuid.uuid4().hex[:12]
        self.ledger.begin(did)
        self.ledger.post(str(when)[:10],
                         "LEASE TERMINATION " + (L.get("asset") or lease_id)[:30], *legs)
        cancelled = (self.register.cancel("leasedep:" + lease_id, reason or "terminated")
                     + self.register.cancel("leaseint:" + lease_id, reason or "terminated"))
        L["status"], L["terminated_on"] = "terminated", str(when)[:10]
        L["liability"], L["accumulated_depreciation"], L["rou_cost"] = "0.00", "0.00", "0.00"
        self._save("leases", self.leases)
        self._log(decision_id=did, ref=lease_id, route="lease_termination",
                  standard="IFRS 16", paragraph="IFRS 16.46(a) — derecognise on termination; "
                                                "gain or loss to profit or loss",
                  detail="liability %s + accum dep %s - ROU %s - payment %s = %s %s; "
                         "%d schedule legs cancelled"
                         % (liability, accum, rou, paid,
                            "gain" if result > 0 else "loss", abs(result), cancelled))
        return {"posted": True, "liability": liability, "accumulated_depreciation": accum,
                "rou": rou, "payment": paid, "result": result,
                "gain": result if result > 0 else ZERO,
                "loss": -result if result < 0 else ZERO,
                "legs_cancelled": cancelled}

    def backfill_assets(self, apply=False):
        """Rebuild the fixed asset register from the journal — for books that predate it.

        The register was added after the engine had been posting PP&E for months, so live
        books carry assets the register has never heard of. The new roll-up invariant
        found exactly that on its first run: PPE 2,099.00 in the ledger, 0.00 in the
        register.

        The journal is the authority, so the register is reconstructed FROM it: every
        decision routed `capitalise` that debits PPE is an asset, and the depreciation
        already charged against it is the sum of its own schedule's ticks. Nothing is
        estimated and nothing is posted — this writes the register only, and the invariant
        it satisfies is the same one that will catch it if the reconstruction is wrong.

        `apply=False` reports what it would do. Idempotent: an asset already in the
        register is left alone."""
        entries = []
        jp = os.path.join(self._paths["books"], "journal.jsonl")
        if os.path.exists(jp):
            with open(jp, encoding="utf-8") as fh:
                for line in fh:
                    if line.strip():
                        entries.append(json.loads(line))
        routes = {d.get("decision_id"): d for d in self._decisions()}

        charged = {}                       # schedule key -> depreciation already posted
        for e in entries:
            nar = str(e.get("narrative", ""))
            if not nar.startswith("[tick:dep:"):
                continue
            key = nar[10:].split("]", 1)[0]
            for acct, amt, side in e.get("lines", []):
                if acct == "Accumulated depreciation" and side == "cr":
                    charged[key] = charged.get(key, ZERO) + Decimal(str(amt))

        found = []
        for e in entries:
            d = routes.get(e.get("did")) or {}
            if d.get("route") != "capitalise":
                continue
            cost = sum((Decimal(str(a)) for acct, a, side in e.get("lines", [])
                        if acct == "PPE" and side == "dr"), ZERO)
            if cost <= 0:
                continue
            key = str(d.get("ref") or e.get("did"))
            if self.assets.get(key) is not None:
                continue                   # already known — idempotent
            found.append({"asset_id": key, "description": str(e.get("narrative", ""))[:60],
                          "cost": str(money(cost)), "acquired": str(e.get("date", ""))[:10],
                          "accumulated_depreciation": str(money(charged.get(key, ZERO)))})
        if apply:
            for a in found:
                self.assets.add(fa.Asset(
                    a["asset_id"], description=a["description"],
                    asset_class=fa.CLASSES[1], cost=a["cost"], acquired=a["acquired"],
                    life_months=self.cfg.ppe_life_months,
                    accumulated_depreciation=a["accumulated_depreciation"],
                    bank_id=a["asset_id"], basis="backfilled from the journal"), save=False)
            if found:
                self.assets._save()
        return {"applied": bool(apply), "assets": found}

    # ---------- what the liveness checks read (H4) ----------
    def _decisions(self):
        """Every decision record, as dicts. The liveness sweep asks what HAPPENED, and
        the decision log is the only place that answers without re-deriving it."""
        p = os.path.join(self._paths["books"], "decisions.jsonl")
        if not os.path.exists(p):
            return []
        out = []
        with open(p, encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    out.append(json.loads(line))
        return out

    def payments_seen(self, lease_id, start, end):
        """How many payments for this lease were settled inside the period."""
        n = 0
        for d in self._decisions():
            if d.get("route") != "lease_payment":
                continue
            if lease_id not in str(d.get("detail", "")):
                continue
            when = str(d.get("ts", ""))[:10]
            if (not start or when >= start[:10]) and (not end or when <= end[:10]):
                n += 1
        return n

    def lender_rows_seen(self, account_id, start, end):
        n = 0
        for d in self._decisions():
            if d.get("route") not in ("lender_statement", "mortgage_repayment"):
                continue
            when = str(d.get("ts", ""))[:10]
            if (not start or when >= start[:10]) and (not end or when <= end[:10]):
                n += 1
        return n

    def periods_between(self, commencement, start, end):
        """Whole months of a schedule falling inside the window — how many payments
        SHOULD have been seen. Nothing is asserted from this; it is the expectation the
        liveness check compares reality against."""
        try:
            a = date.fromisoformat(max(str(commencement)[:10], str(start)[:10]))
            b = date.fromisoformat(str(end)[:10])
        except ValueError:
            return 0
        if b <= a:
            return 0
        return (b.year - a.year) * 12 + (b.month - a.month)

    def liveness(self, start, end):
        """[(label, ok, detail)] — what every domain expected and did not see.

        Reported, never posted. An absence is a question for a human, and inventing an
        entry for a payment that did not happen would be the worse error by far."""
        return self.domains.liveness(self, start, end)

    def t_account(self, account, since="", until=""):
        """The opening -> movements -> closing reconciliation for one account.

        Read straight off the journal and the decision records — nothing is re-derived, so
        the note cannot disagree with the books it describes. Returns the reconciliation
        plus whether it ties to the ledger balance, because a note that does not tie is a
        story about the books rather than a reading of them."""
        entries, routes = [], {}
        jp = os.path.join(self._paths["books"], "journal.jsonl")
        if os.path.exists(jp):
            with open(jp, encoding="utf-8") as fh:
                for line in fh:
                    if line.strip():
                        entries.append(json.loads(line))
        dp = os.path.join(self._paths["books"], "decisions.jsonl")
        if os.path.exists(dp):
            with open(dp, encoding="utf-8") as fh:
                for line in fh:
                    if not line.strip():
                        continue
                    d = json.loads(line)
                    if d.get("decision_id"):
                        routes[d["decision_id"]] = d.get("route", "")
        t = mv.t_account(entries, routes, account, since, until,
                         extra_routes=self.domains.routes())
        bal = self.ledger.balance(account) if account in self.ledger.coa else ZERO
        t["ties"], t["tie_detail"] = mv.reconciles(t, bal)
        # the family travels with the note so a reader gets a liability the right way up
        t["family"] = self.ledger.coa.get(account, "asset")
        return t

    def t_accounts(self, accounts=None, since="", until=""):
        """Every control account worth a note. Defaults to the ones the standards ask for
        by name: IAS 16.73(e), IAS 38.118(e), IAS 40.76 and IFRS 16.53."""
        wanted = list(mv.NOTED) + list(self.domains.noted(self))
        names = accounts or [a for a in dict.fromkeys(wanted) if a in self.ledger.coa]
        return [self.t_account(a, since, until) for a in names]

    def dispose_asset(self, asset_id, proceeds, when, bank=None, reason=""):
        """Sell or scrap an asset — IAS 16.67-71.

            recorded in PPE -> carrying value -> sold -> transaction price
                            -> gain or loss -> OTHER INCOME

        The balancing figure is the gain or loss BECAUSE the other three numbers are
        facts: what it cost, what has been charged against it, and what somebody paid.
        Nothing is estimated.

        Two things happen that a single "PPE" balance could never do. The asset's own
        accumulated depreciation is released — not an average, not a share of the control
        account, but the amount charged on THIS asset. And its future depreciation legs
        are cancelled, because a schedule registered at acquisition has no idea the asset
        has left and would otherwise charge depreciation on it forever."""
        a = self.assets.get(asset_id)
        if a is None:
            return {"posted": False, "why": "no asset %r in the register" % asset_id}
        if a.status == fa.DISPOSED:
            return {"posted": False, "why": "%s was disposed on %s" % (asset_id, a.disposed_on)}
        legs, cv, result = fa.disposal_legs(a, proceeds, bank=bank or "Bank")
        did = uuid.uuid4().hex[:12]
        self.ledger.begin(did)
        self.ledger.post(str(when)[:10], "DISPOSAL " + (a.description or asset_id)[:34], *legs)
        self.assets.dispose(asset_id, proceeds, when)
        cancelled = self.register.cancel("dep:" + asset_id,
                                         "asset disposed %s" % str(when)[:10])
        self._log(decision_id=did, ref=asset_id, route="disposal",
                  standard="IAS 16", paragraph="IAS 16.67-71 (gain/loss on derecognition; "
                                               "16.68 — NOT revenue)",
                  detail="cost %s less accum dep %s = carrying %s; proceeds %s -> %s %s; "
                         "%d future depreciation legs cancelled"
                         % (a.cost, a.accumulated_depreciation, cv, proceeds,
                            "gain" if result > 0 else "loss", abs(result), cancelled))
        return {"posted": True, "carrying_value": cv, "result": result,
                "gain": result if result > 0 else ZERO,
                "loss": -result if result < 0 else ZERO,
                "legs_cancelled": cancelled, "reason": reason}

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
        with open(self._paths[key], "w", encoding="utf-8") as fh:
            json.dump(value, fh, indent=1, default=str)

    def _log(self, **rec):
        rec.setdefault("ts", datetime.now(timezone.utc).isoformat())
        rec["pack"] = self.pack
        did = rec.get("decision_id")
        if did:
            rec.setdefault("journal", self.ledger.take(did))   # the lines ACTUALLY posted
        return self.decisions.append(rec)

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
        return d.split("*")[0].strip() or d.strip()

    def _lib_lookup(self, desc):
        sig = vm.raw_signature(desc)
        return self.lib.get(sig) or self.lib.get(sig.split(" ")[0] if sig else "")

    def llm(self, task):
        """The task-tagged lane onto the Switchboard. Test fakes (no .lane) pass
        through untagged — clients stay dumb, discipline stays in one place."""
        c = self.client
        return c.lane(task) if hasattr(c, "lane") else c

    @staticmethod
    def _unenriched(profile):
        return (profile or {}).get("business_type") in (None, "", "unknown")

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
            return clean if clean.get("canonical_name") else \
                {"canonical_name": self._clean(raw), "business_type": "unknown", "sells": []}
        return api_fn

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
            self.mind.corroborate(k["ckey"])           # one more consistent sighting on
                                                       # the identity-evidence ladder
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
            try:
                # the PREDICTIVE LEARNER is the resolution rung: predicts locally, shadow
                # cross-checks against the API, and serves trusted vendors with NO API call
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
    def _is_service(p):
        s = " ".join([p.get("business_type") or "", " ".join(p.get("sells") or [])]).lower()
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
            item = self.sub.open_invoice(
                self.ledger, counterparty_id=inv["counterparty"], account=ee.FN_ACCT[fn],
                gross=money(inv["gross"]), ifrs_classification="IAS_1_103",
                created_by_rule="IAS 1.27 (accrual) / IAS 1.103",
                invoice_no=inv.get("invoice_no", ""), invoice_date=inv.get("invoice_date", ""),
                due_date=inv.get("due_date", ""))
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
            self._post_contract(c, plan)
            summary["captured"] += 1
        return summary

    def _post_contract(self, c, plan):
        did = uuid.uuid4().hex[:12]
        self.ledger.begin(did)
        cid = c["contract_id"]
        cp = self._cp(c.get("customer_id") or cid)
        when = (c.get("contract_date") or str(date.today()))[:10]
        settlement = c.get("settlement", "invoice")
        price, fee = plan["price"], plan["fee"]
        recognise_now, defer = ZERO, ZERO
        for row in plan["plan"]:
            if row["pattern"] == "point_in_time" and row["schedule"][0][0] <= when:
                recognise_now += row["amount"]          # control already transferred
            else:
                defer += row["amount"]                  # contract liability + releases
                for d_, a_ in row["schedule"]:
                    self.register.add_on("rev:%s:%s:%s" % (cid, row["obligation"], d_),
                                         d_, a_, "Deferred revenue", "Revenue",
                                         "IFRS 15.31 %s %s" % (cid, row["obligation"]))
        if settlement in ("invoice", "advance_cash"):
            for row in plan["plan"]:
                satisfied = row["pattern"] == "point_in_time" and row["schedule"][0][0] <= when
                self.sub.open_receivable(
                    self.ledger, counterparty_id=cp,
                    account="Revenue" if satisfied else "Deferred revenue",
                    gross=row["amount"], ifrs_classification="IFRS_15",
                    created_by_rule=row["citation"],
                    invoice_no="%s-%s" % (cid, row["obligation"]), invoice_date=when)
        elif settlement == "processor":
            clr = c.get("clearing_account", "Processor clearing")
            legs = [(clr, price, "dr")]
            if recognise_now:
                legs.append(("Revenue", recognise_now, "cr"))
            if defer:
                legs.append(("Deferred revenue", defer, "cr"))
            self.ledger.post(when, "Contract %s gross via processor" % cid, *legs)
            if fee:
                self.ledger.post(when, "Processor fee %s" % cid,
                                 ("Payment processing fees", fee, "dr"),
                                 (clr, fee, "cr"))
        else:                                           # immediate_cash: money at the till
            legs = [("Bank", price, "dr")]
            if recognise_now:
                legs.append(("Revenue", recognise_now, "cr"))
            if defer:
                legs.append(("Deferred revenue", defer, "cr"))
            self.ledger.post(when, "Contract %s settled immediately" % cid, *legs)
        self._log(decision_id=did, ref=cid, route="contract", standard="IFRS 15",
                  paragraph="; ".join(sorted({r["citation"] for r in plan["plan"]}))
                  + " | " + settlement,
                  detail="%s %s: price %s, now %s, deferred %s, fee %s"
                  % (c.get("customer_id", ""), cid, price, recognise_now, defer, fee))

    # ---------- Path 2: the bank feed (FER: normalize -> reconstruct -> account) ----------
    @staticmethod
    def _cp(desc):
        sig = vm.raw_signature(desc)
        return (sig.split(" ")[0] if sig else "") or "unknown"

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

        handled = self._settle_transfers(allrows, summary)
        handled |= self._settle_lender_statements(allrows, summary, handled)
        handled |= self._settle_lease_payments(allrows, summary, handled)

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
                    route = self._process_txn(txn)
                except smx.EmbedderUnavailable as exc:
                    self.suspense[txn.bank_id] = {
                        "date": txn.date, "desc": txn.description[:60],
                        "amount": str(txn.amount), "event": "UNKNOWN",
                        "status": "UNKNOWN", "missing": ["embedder unavailable"],
                        "detail": str(exc)[:160]}
                    route = "SUSPENSE(EMBEDDER_DOWN)"
                self.processed.add(txn.bank_id)
            summary[route] = summary.get(route, 0) + 1
        for k in ("processed", "halts", "suspense"):
            self._save(k, sorted(self.processed) if k == "processed" else getattr(self, k))
        if self._run_flags:
            summary["review_flags"] = self._run_flags
        return summary

    def _settle_transfers(self, allrows, summary):
        """Post own-account movements and return the bank_ids they consumed."""
        handled = set()
        for out, inn, event in tfr.find_pairs(allrows, self.accounts):
            src, dst = self.accounts.get(out.account_id), self.accounts.get(inn.account_id)
            did = uuid.uuid4().hex[:12]
            self.ledger.begin(did)      # no journal entry may exist unattributed
            # BOTH LEGS, ONE POSTING. Money left src and arrived at dst; there is no P&L
            # here at all, and posting each leg separately is how cash gets double-counted.
            self.ledger.post(out.date, "%s %s -> %s" % (event, src.name, dst.name),
                             (dst.gl, out.magnitude, "dr"), (src.gl, out.magnitude, "cr"))
            for t in (out, inn):
                handled.add(t.bank_id)
                self.processed.add(t.bank_id)
                self.suspense.pop(t.bank_id, None)
            self._log(decision_id=did, ref=out.bank_id, route="transfer",
                      standard="—", paragraph="own-account movement (both legs evidenced)",
                      detail="%s %s->%s %s [pair %s/%s]" % (event, src.account_id,
                                                            dst.account_id, out.magnitude,
                                                            out.bank_id, inn.bank_id))
            summary[event] = summary.get(event, 0) + 1

        for t in allrows:
            if t.bank_id in handled or t.bank_id in self.processed:
                continue
            # THE LADDER, second rung: does the row name the ENTITY ITSELF?
            #
            # A bank never writes "INTERNAL TRANSFER". It writes the counterparty, and on
            # a movement between your own accounts the counterparty is you —
            # "TRANSFER TO ACCOUNT 12345678 CAPSTON CONSULTING COMPANY". So the onboarding
            # name is checked BEFORE account aliases: it is the evidence that actually
            # appears in feeds, and it is stronger, because an alias describes an account
            # while the legal name identifies the business.
            #
            # A transfer-shaped row naming ANYONE ELSE gets no rung at all and falls
            # through to suspense. That is the founder's rule and it is the safe
            # direction: an unrecognised own transfer sits visibly in suspense, while a
            # third party mistaken for one nets to zero and disappears.
            named = None
            me = tfr.self_named(t, self._own_names())
            if me is not None:
                named = self.accounts.get(getattr(t, "account_id", "")) or None
            if named is None:
                named = tfr.named_account(t, self.accounts)
            if named is None:
                continue
            # ONE LEG EVIDENCED. The description names another of the entity's own
            # accounts but that account's feed was not supplied, so the other half is
            # unproven. It posts through TRANSIT rather than being called a completed
            # transfer — and transit must zero at close, which is what turns a missing
            # feed into a visible question instead of a silent hole.
            own = self.bank_gl(t)
            did = uuid.uuid4().hex[:12]
            self.ledger.begin(did)
            if t.direction == "outflow":
                self.ledger.post(t.date, "TRANSFER OUT (in transit) " + t.description[:30],
                                 ("Transfers in transit", t.magnitude, "dr"),
                                 (own, t.magnitude, "cr"))
            else:
                self.ledger.post(t.date, "TRANSFER IN (in transit) " + t.description[:30],
                                 (own, t.magnitude, "dr"),
                                 ("Transfers in transit", t.magnitude, "cr"))
            handled.add(t.bank_id)
            self.processed.add(t.bank_id)
            self._flag(t.bank_id, named.account_id, "transfer_leg_unpaired",
                       "names own account %s but that feed was not supplied — parked in "
                       "transit until the other leg arrives" % named.account_id,
                       t.magnitude)
            self._log(decision_id=did, ref=t.bank_id, route="transfer_in_transit",
                      standard="—", paragraph="one leg evidenced; transit must zero at close",
                      detail="%s names own account %s" % (t.description[:40], named.account_id))
            summary["TRANSFER(IN_TRANSIT)"] = summary.get("TRANSFER(IN_TRANSIT)", 0) + 1
        return handled

    def _settle_lender_statements(self, allrows, summary, already):
        """Rows on a LENDER'S account are contract events, not purchases.

        A mortgage account has its own statement and its own purpose. It shows the advance
        drawn and paid straight to the vendor, the interest the lender charges each month,
        and the repayment arriving from the current account. None of that is a merchant
        transaction, and none of it may reach the merchant resolver, the cost classifier or
        the IAS 16 ladder — those answer "what did we buy and from whom", which is the
        wrong question for every row here. Asked anyway, an interest charge acquires a
        vendor and a cost function, and the debt it represents never appears.

        Only the REPAYMENT corresponds to cash, and it is the other half of the payment
        leaving the bank — so it settles as a pair, exactly like an own-account transfer,
        and the same rule applies: count the cash once.

        The advance and the interest never touch the bank at all. That is the whole reason
        the account exists: the lender's statement is the authority for what is owed, and
        the bank statement only ever shows the money that actually moved."""
        seen = set()
        for t in sorted(allrows, key=lambda x: (x.date, x.bank_id)):
            if t.bank_id in already or t.bank_id in self.processed:
                continue
            acct = self.accounts.get(getattr(t, "account_id", "") or "")
            if acct is None or not acct.statement_is_the_lenders:
                continue
            event, matched = mtg.classify(t.description)
            if mtg.is_cash(event):
                # The repayment is the other half of a payment leaving the bank, and the
                # TRANSFER LADDER already owns two-legged movements: it pairs on amount
                # and date and routes by subtype, so a bank->mortgage pair settles as
                # MORTGAGE_REPAYMENT there. Claiming it a second time here would post the
                # same cash twice. If it was not paired, it falls through to the normal
                # path and parks, which is the visible failure rather than the silent one.
                continue
            seen.add(t.bank_id)
            amount = t.magnitude
            if event == mtg.ESCROW_OUT:
                legs = mtg.release_escrow(amount, t.description)
                basis = "escrow released as the cost is incurred"
            else:
                asset = None            # an ADVANCE needs the asset named; see mortgage.py
                legs = mtg.legs(event, amount, acct.gl, bank=self.bank_gl(t), asset=asset)
                basis = (mtg.TEMPLATES.get(event) or (None, None, ""))[2]
            if not legs:
                # UNKNOWN, or an event that cannot be posted without a fact we do not have.
                # Parked with the reason, never defaulted into the asset or the P&L.
                self._flag(t.bank_id, acct.account_id, "lender_statement_unposted",
                           "%s on %s: %s" % (event, acct.gl, t.description[:60]), amount)
                summary["LENDER(PARKED)"] = summary.get("LENDER(PARKED)", 0) + 1
                self.processed.add(t.bank_id)
                continue
            did = uuid.uuid4().hex[:12]
            self.ledger.begin(did)
            self.ledger.post(t.date, event + " " + t.description[:30], *legs)
            self.processed.add(t.bank_id)
            self._log(decision_id=did, ref=t.bank_id, route="lender_statement",
                      standard="IFRS 9 / IAS 23", paragraph=basis,
                      detail="%s %s on %s" % (event, amount, acct.gl))
            summary[event] = summary.get(event, 0) + 1
        return seen

    def _settle_lease_payments(self, allrows, summary, already):
        """A monthly lease payment SETTLES the liability. It is not a purchase.

        Without this the row reaches the merchant resolver and becomes rent expense, so
        the same lease is charged twice — once properly as depreciation and interest, once
        again as a supplier payment — while the liability it should have reduced sits
        there for the whole term.

        MATCHING NEEDS TWO THINGS, not one. An amount alone is far too weak: 1,200.00
        leaves a bank account for a hundred reasons a month. So the row must match the
        payment AND name the lessor declared at recognition. An amount-only match is
        flagged for review rather than posted — the wrong direction here is silent, and
        the visible one is a question.

        The commencement payment of a lease paid in ADVANCE is skipped, because
        `recognise_lease` already credited the bank for it under 16.24(b). Settling it
        again would count the same cash twice."""
        if not self.leases:
            return set()
        seen = set()
        for t in sorted(allrows, key=lambda x: (x.date, x.bank_id)):
            if t.bank_id in already or t.bank_id in self.processed:
                continue
            if getattr(t, "direction", "") != "outflow":
                continue
            desc = str(t.description or "").lower()
            for lease_id, L in self.leases.items():
                if L.get("status") != "active":
                    continue
                expected = money(Decimal(L["payment"]))
                # A RENT REVIEW MUST NOT SILENTLY UNMATCH THE LEASE.
                #
                # This was exact equality. The first review — 1,200.00 to 1,260.00 — made
                # every future payment miss, and a missed payment does not stop: it falls
                # through to the merchant path and books as rent expense ON TOP of the
                # depreciation and interest still posting on the calendar. The exact
                # double-charge this matcher exists to prevent, restored by 60.
                #
                # So the amount is a tolerance and the LESSOR NAME is what identifies the
                # lease. A named row at an unexpected amount is still this lease's payment;
                # it is posted at the amount that actually left the bank, and flagged,
                # because a changed rent is a remeasurement somebody has to make.
                gap = abs(t.magnitude - expected)
                near = gap <= max(expected * Decimal("0.25"), money(Decimal("50")))
                if not near:
                    continue
                day = str(t.date)[:10]
                if L["timing"] == "advance" and day <= L["commencement"]:
                    continue              # already credited at commencement — see above
                lessor = (L.get("lessor") or "").strip()
                if not lessor or not any(w in desc for w in lessor.split() if len(w) > 3):
                    self._flag(t.bank_id, lease_id, "lease_payment_amount_only",
                               "matches the %s payment on %s but names no lessor — not "
                               "settled" % (L["payment"], lease_id), t.magnitude)
                    continue
                if gap > ZERO:
                    self._flag(t.bank_id, lease_id, "lease_payment_amount_changed",
                               "%s names %s but paid %s against an expected %s — settled "
                               "at the amount that left the bank; the schedule needs "
                               "remeasuring (IFRS 16.42)"
                               % (t.description[:40], lease_id, t.magnitude, expected),
                               t.magnitude)
                did = uuid.uuid4().hex[:12]
                self.ledger.begin(did)
                self.ledger.post(t.date, "LEASE PAYMENT " + (L.get("asset") or lease_id)[:30],
                                 (L["gl"], t.magnitude, "dr"),
                                 (self.bank_gl(t), t.magnitude, "cr"))
                seen.add(t.bank_id)
                self.processed.add(t.bank_id)
                self._lease_move(lease_id, "liability", -t.magnitude)   # 16.36(b)
                self._save("leases", self.leases)
                self._log(decision_id=did, ref=t.bank_id, route="lease_payment",
                          standard="IFRS 16", paragraph="IFRS 16.36(b) — payments reduce "
                                                        "the carrying amount",
                          detail="%s settles %s" % (t.magnitude, lease_id))
                summary["LEASE_PAYMENT"] = summary.get("LEASE_PAYMENT", 0) + 1
                break
        return seen

    def ingest_statement(self, path, account_id=""):
        """A statement file IS one account. `account_id` names which — every row inherits
        it, so a transfer between two of the entity's own accounts becomes recognisable
        (phase 1) and each posting reaches its own GL control rather than one shared
        "Bank". Omitted: behaves exactly as before, on the default control."""
        txns, dialect, breaks = norm.normalize_file(path, self.dialects, account_id)
        summary = {"dialect": dialect}
        self._run_flags = 0
        for i, txn in enumerate(txns):
            if txn.bank_id in self.processed:
                route = "duplicate_skipped"
            else:
                try:
                    route = self._process_txn(txn)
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
                    self.suspense[txn.bank_id] = {
                        "date": txn.date, "desc": txn.description[:60],
                        "amount": str(txn.amount), "event": "UNKNOWN",
                        "status": "UNKNOWN", "missing": ["embedder unavailable"],
                        "detail": str(exc)[:160]}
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
        if self._run_flags:
            summary["review_flags"] = self._run_flags
        return summary

    def _process_txn(self, txn):
        """FER doctrine: reconstruct the EVENT first (own hash chain), account second.
        UNKNOWN is the fallback — even a merchant purchase must be EARNED with evidence.
        The two chains cross-tie on bank_id."""
        did = uuid.uuid4().hex[:12]
        self.ledger.begin(did)
        if txn.screened:                                # screened once, at the boundary
            self._flag(txn.bank_id, txn.description[:40], "injection_pattern",
                       "instruction-like input (%s) — withheld from all LLM calls"
                       % ", ".join(txn.screened), txn.magnitude)
        cand = self.recon.detect(txn)
        e, status = cand["event"], cand["status"]
        ob = fob.assess(e.name, txn.rail,               # the OBLIGATION ENGINE: lifecycle
                        settles_open_item=cand["detail"] is not None)   # over instrument
        erec = self.events_log.append({
            "bank_id": txn.bank_id, "event": e.name, "status": status,
            "evidence": cand["evidence"], "missing": cand["missing"],
            "obligation": ob,
            "date": txn.date, "amount": str(txn.amount), "rail": txn.rail,
            "desc": txn.description, "dialect": txn.dialect})
        ok_tier = fev.tier_rank(status) >= fev.tier_rank(e.min_status)
        if e.handler == "settle" and cand["detail"] is not None:
            m = cand["detail"]
            self.sub.settle(self.ledger, m, txn.magnitude, txn.date, txn.bank_id, bank=self.bank_gl(txn))
            self._log(decision_id=did, ref=txn.bank_id, route="settle", standard="IFRS 9",
                      paragraph="IFRS 9.3.3.1 (liability extinguished)",
                      event=e.name, event_hash=erec["hash"],
                      detail="settles %s (%s)" % (m.invoice_no or m.item_id,
                                                  self._cp(txn.description)))
            return e.name
        if e.handler == "settle_receivable" and cand["detail"] is not None:
            m = cand["detail"]
            self.sub.settle_receivable(self.ledger, m, txn.magnitude, txn.date, txn.bank_id, bank=self.bank_gl(txn))
            self._log(decision_id=did, ref=txn.bank_id, route="customer_receipt",
                      standard="IFRS 15", paragraph="IFRS 15.108 (receivable settled)",
                      event=e.name, event_hash=erec["hash"],
                      detail="settles %s (%s)" % (m.invoice_no or m.item_id,
                                                  self._cp(txn.description)))
            return e.name
        if e.handler == "purchase":
            return self._handle_purchase(txn, did)
        if e.handler == "refund" and ok_tier:
            out = self._handle_refund(txn, did, e, erec)
            if out:
                return out
        if e.handler == "simple" and ok_tier:
            pair = e.posting.get(txn.direction)
            if pair:
                dr, cr = pair
                if e.via == "receivables" and txn.direction == "inflow":
                    # PROCESSOR CLEARING FIRST (IFRS 15.47): if gross sales are already
                    # recognised through the clearing account, this payout merely
                    # SETTLES it — revenue was never the bank receipt. Clearing is
                    # PER PROCESSOR (PayPal vs Stripe gaps stay attributable).
                    clr = next((acct for prov, acct in CLEARING_BY_PROVIDER.items()
                                if prov in txn.description.lower()), "Processor clearing")
                    clearing = self.ledger.balance(clr)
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

    def _park(self, txn, did, e, cand, erec):
        """Suspense: books stay complete (bank rec still ties) while the question is
        open; a MATERIAL open item blocks the close. The books never close on a guess."""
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
        item = {"date": txn.date, "desc": txn.description,
                "amount": str(txn.amount), "event": e.name,
                "status": cand["status"], "missing": cand["missing"],
                "ask": hint["ask"] if hint else ask, "state": "open"}
        if hint:
            item["disposal_hint"] = hint
            self._flag(txn.bank_id, self._cp(txn.description), "possible_disposal",
                       "%s (%s) — %d candidate assets on the register"
                       % (hint["ask"], hint["channel"], len(hint["candidates"])), amt)
        self.suspense[txn.bank_id] = item
        self.halts[txn.bank_id] = {"desc": txn.description,
                                   "counterparty": self._cp(txn.description),
                                   "missing": cand["missing"], "ask": ask}
        self._flag(txn.bank_id, self._cp(txn.description), "suspense",
                   "%s [%s] parked — %s" % (e.name, cand["status"], ask), amt)
        self._log(decision_id=did, ref=txn.bank_id, route="suspense", standard="FER " + e.id,
                  paragraph=("parked; missing: " + ", ".join(cand["missing"]))[:120],
                  event=e.name, event_hash=erec["hash"], detail=txn.description)
        return "SUSPENSE(%s)" % e.name

    def resolve_suspense(self, bank_id, target):
        """The founder answers a parked item: `target` is an event NAME (its posting pair
        is used) or a literal account. Reclassifies out of Suspense on the item's own date
        (the period cannot have closed — material suspense blocks the seal)."""
        item = self.suspense.get(bank_id)
        if not item or item.get("state") != "open":
            raise KeyError("no open suspense item %s" % bank_id)
        amt = money(abs(Decimal(item["amount"])))
        outflow = Decimal(item["amount"]) < 0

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
            if target not in COA:
                raise ValueError("unknown event or account: %s" % target)
            acct, label = target, target
        did = uuid.uuid4().hex[:12]
        self.ledger.begin(did)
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
        profile, rid, src = self._resolve(desc, allow_llm=not hits,
                                          ctx={"country": txn.country, "rail": txn.rail,
                                               "amount": txn.magnitude})
        if src in ("mesh", "library"):                  # learner learns good variants only;
            self.learner.observe(desc, pl._vendor_key(profile, desc), profile, source=src)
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
        # confidence x materiality gate: a material amount on a merely-INFERRED vendor
        # identity flags for review; a CORROBORATED or PROVEN identity has EARNED trust
        if amt >= self.cfg.review_threshold:
            k = self.mind.resolve(desc)
            vtier = (self.mind.evidence(k["ckey"]) if k else {}) or {}
            if vtier.get("tier", "INFERRED") == "INFERRED":
                self._flag(bank_id, cp, "llm_evidence_material",
                           "material amount on an INFERRED vendor identity — verify", amt)
        # 2b: IAS 16 capitalise (+ depreciation legs on the Temporal Register)
        # consumption vendors never reach the IAS 16 ladder at all: the enriched
        # profile IS the context — a flight from an airline is not a capital asset,
        # whatever a poisoned cache or an eager model might say
        routed = None
        ask_facts = None
        if self._is_service(profile):
            cap, driver, dsource = False, None, "consumption-vendor"
        elif amt < self.cfg.capitalisation_floor:
            cap, driver, dsource = False, "IAS 8.8 (immaterial)", "materiality_floor"
        else:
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
        if not self._is_service(profile) and cap:
            self.sub.book_ghost(self.ledger, counterparty_id=cp, amount=amt, when=dt, desc=ref,
                                bank_id=bank_id, account="PPE", ifrs_classification="IAS_16_PPE",
                                created_by_rule=driver or "IAS 16.7", bank=self.bank_gl(txn))
            # ONE ROW IN THE REGISTER PER ASSET. Without it the disposal cannot be
            # posted, because IAS 16.71 needs THIS asset's cost and accumulated
            # depreciation, and the note in 16.73 needs them class by class.
            self.assets.add(fa.Asset(
                bank_id, description=ref[:60],
                asset_class=fa.CLASSES[1], cost=amt, acquired=dt,
                life_months=self.cfg.ppe_life_months, bank_id=bank_id,
                basis=driver or "IAS 16.7"))
            self.register.add_monthly("dep:" + bank_id, dt, self.cfg.ppe_life_months, amt,
                                      "Depreciation", "Accumulated depreciation",
                                      "depreciation %s" % ref[:30])
            self._log(decision_id=did, ref=bank_id, route="capitalise", standard="IAS 16",
                      paragraph=driver or "IAS 16.7", rejections=kr.get("rejections", []),
                      ownership=router.explain(routed) if routed else None,
                      claims=[c["standard"] + "=" + str(c["effect"])
                              for c in (routed or {}).get("claims", [])],
                      detail="%s [%s]" % (ref, dsource))
            return "capitalise"
        # 2b': IAS 38 intangibles (word-for-word pack): licences/patents/domains
        # capitalise + amortise; research is ALWAYS expense; development spend flags
        # the six-criteria question for the founder — never auto-capitalised.
        # The ROUTER already asked IAS 38 in the same breath as IAS 16, so this reads
        # the claim rather than running a second, order-dependent ladder.
        if routed is not None:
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
        if icap:
            self.sub.book_ghost(self.ledger, counterparty_id=cp, amount=amt, when=dt,
                                desc=ref, bank_id=bank_id, account="Intangible assets",
                                ifrs_classification="IAS_38_INTANGIBLE",
                                created_by_rule=idriver or "IAS 38.21", bank=self.bank_gl(txn))
            self.register.add_monthly("amort:" + bank_id, dt,
                                      self.cfg.intangible_life_months, amt,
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
            self.halts[bank_id] = {
                "desc": ref[:60], "counterparty": cp, "missing": ask_facts,
                "ask": "is this for the business's own long-term use? (%s, %s)"
                       % (cp, amt), "amount": str(amt)}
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
        info = self.prepay.identify(sig, profile.get("canonical_name", desc), amt,
                                    self.cfg.functional_currency, None)
        if info["prepay"]:
            res = ee.post_expense(self.ledger, self.ppbook, date=dt,
                                  vendor=profile.get("canonical_name", desc), signature=sig,
                                  headline=ref, amount=amt, currency=self.cfg.functional_currency,
                                  basis="accrual", prepay=self.prepay, client=None, cc=cc, rid=rid,
                                  profile=profile, entity=self.cfg.entity, fcache=self.fcache,
                                  semantic=self.matcher)
            self.register.add_monthly(res["schedule_id"], dt, res["term"], amt,
                                      res["account"], "Prepayments",
                                      "release %s" % profile.get("canonical_name", desc)[:28])
            self._log(decision_id=did, ref=bank_id, route="prepaid", standard="IAS 1",
                      paragraph="IAS 1.27 (accrual)",
                      detail="%s over %d months (%s/mo)" % (ref, res["term"], res["monthly"]))
            return "prepaid"
        # 2d: expense now (cash-to-ghost keeps the bank reconciliation complete)
        fn, how = cc.classify(rid, ref, profile, self.cfg.entity, self.fcache,
                              self.llm("function_classify") if not hits else None,
                              semantic=self.matcher,
                              facet=facet)
        if _unknown(fn):
            # The cost could not be classified — the model was unreachable or answered
            # off-schema. It used to post to "administrative" by default, which put real
            # money in a caption nobody chose. An unclassifiable cost is a QUESTION.
            self._flag(bank_id, cp, "unclassified_cost",
                       "function undetermined (%s) — parked, not defaulted" % fn.reason, amt)
            self.suspense[bank_id] = {
                "date": dt, "desc": ref, "amount": str(amt), "event": "UNKNOWN",
                "status": "UNCLASSIFIED", "missing": ["cost function"],
                "ask": "which function does this cost serve? (%s)" % fn.reason,
                "state": "open"}
            self._save("suspense", self.suspense)
            return "suspense"
        ess = cc.essence(ref)
        if ess == "general" and facet and facet != "core":
            ess = "facet:" + facet
        rec = self.fcache.get(cc.cache_key(self.cfg.entity, rid, ess))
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
        self.sub.book_ghost(self.ledger, counterparty_id=cp, amount=amt, when=dt, desc=ref,
                            bank_id=bank_id, account=ee.FN_ACCT[fn], ifrs_classification="IAS_1_103",
                            created_by_rule=(rec or {}).get("reason", "IAS 1.103")[:160], bank=self.bank_gl(txn))
        self._log(decision_id=did, ref=bank_id, route="expense", standard="IAS 1",
                  paragraph="IAS 1.103", detail="%s -> %s [%s]" % (ref, ee.FN_ACCT[fn], how),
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

    # ---------- the continuous close: tick -> invariants -> SEAL -> ANCHOR ----------
    def close(self, as_of=None, anchor_external=True):
        as_of = str(as_of or date.today())[:10]
        posted, did = self.tick_schedules(as_of)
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
                       as_of=as_of, days=int(getattr(self.cfg, "close_accrual_days", 0) or 0))
        for name, ok, detail, postings in steps:
            for p in postings:
                self.ledger.post(as_of, p["narrative"],
                                 *[(a, money(Decimal(str(x))), sd) for a, x, sd in p["lines"]])
                self._log(decision_id=did, ref=as_of, route="close_step", standard=name,
                          paragraph=p.get("basis", ""), detail=p["narrative"])
        blocked = [(n, d) for n, ok, d, _ in steps if not ok and n in cs.BLOCKING]
        if blocked:
            raise AssertionError("CLOSE BLOCKED — " +
                                 "; ".join("%s: %s" % b for b in blocked))
        checks = self.verify()
        bad = [c for c in checks if not c[1]]
        if bad:
            raise AssertionError("CLOSE BLOCKED — invariants failed: " +
                                 "; ".join("%s (%s)" % (c[0], c[2]) for c in bad))
        rows, tdr, _ = self.ledger.trial_balance()
        seal = self._log(route="seal", ref=as_of, standard="—", paragraph="close seal",
                         journal_head=self.ledger.head, tb_total=str(tdr),
                         payables=str(self.sub.control_balance()),
                         prepayments=str(self.ledger.balance("Prepayments")))
        result = {"as_of": as_of, "legs_posted": len(posted), "checks": checks,
                  "steps": [(n, ok, d) for n, ok, d, _ in steps],
                  "seal": seal["hash"], "git": None, "tsa": "skipped"}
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
            ("Books complete (journal<->decisions 1:1)", books_ok, books_detail),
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
        ] + self.domains.invariants(self)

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
        self.ledger.begin(did)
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
            w.writerows(sorted(rows, key=lambda r: (r["date"], r["bank_id"])))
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
