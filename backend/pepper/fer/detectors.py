"""FER stage 3 — event reconstruction. "What financial event best explains this line?"

TWO-PHASE ROUTER (founder's ruling): the engine never asks "which GL account is
this?" — it asks "what BANK-SIDE event happened?", and it asks that FIRST.

  Phase 1 — BANK PROTOCOL ROUTER: bank/system events (fees, interest, transfers,
      round-ups, ATM, deposits, FX, loan legs) are decided before the vendor mesh is
      consulted at all. 'ESAVINGS ACCOUNT' can never become a vendor, an expense or
      an investment — it is routed as a bank event or it parks.
  Phase 2 — COUNTERPARTY EVENTS: settlements, payouts, salary, refunds, people and
      merchant purchases, with mesh/library/subledger probes allowed.

One small detector per problem, each emitting EVIDENCE ATOMS (auditable strings like
`rail:fee`, `registry:own-account`, `payable:INV-104`) and a tier — never a
percentage. The winner is the candidate with the highest (tier, event priority).
Nothing earned -> UNKNOWN. The rail code is evidence, not truth; the LLM is not
consulted here at all — event TYPE is always proven deterministically.

The detectors READ the engine's organs through injected probes and never mutate
anything: detector, never decider of the books.
"""
import re
from decimal import Decimal

from . import events as ev
from ..mesh import vendor_mind as vm

_FEE_PAT = re.compile(r"\b(fee|fees|charge|charges|commission|maintenance|penalt\w*)\b", re.I)
_FX_FEE_PAT = re.compile(r"\b(non[- ]?(gbp|stg|sterling)|fx fee|currency (conversion|fee)|"
                         r"foreign exchange fee)\b", re.I)
_OD_PAT = re.compile(r"\b(o/?d|overdraft)\b", re.I)
_FEE_REV_PAT = re.compile(r"\b(fee[s]? (refund\w*|revers\w*)|charge[s]? refund\w*|"
                          r"refund of (fee|charge)s?)\b", re.I)
# strong interest lexicon (founder: 'savings' is NEVER an interest word — banks
# abbreviate, so the bare word-boundary 'interest' is not enough either)
_INT_PAT = re.compile(r"\b(interest|(credit|debit|gross|net) int|"
                      r"int(erest)? (paid|charged|earned|net))\b", re.I)
_SAVE_PAT = re.compile(r"\b(save the change|round[- ]?up|sweep|e?savings|vault|reserve|pot)\b", re.I)
_ROUNDUP_PAT = re.compile(r"\b(save the change|round[- ]?up|sweep)\b", re.I)
_ATM_PAT = re.compile(r"\b(atm|cashpoint|cash (wdl|withdrawal)|lnk)\b", re.I)
_DEP_PAT = re.compile(r"\b(cash|chq|cheque)\s+(dep\w*|paid in)\b", re.I)
_SAL_PAT = re.compile(r"\b(salary|payroll|wages|stipend)\b", re.I)
_OWN_PAT = re.compile(r"\b(owner|founder|capital|director)('s)?\b.*\b(fund\w*|loan|invest\w*|contribut\w*)\b"
                      r"|\bowner funding\b", re.I)
_LOAN_PAT = re.compile(r"\bloan\b.*\b(repay\w*|payment|pymt|instal\w*)\b|\b(repay\w*|pymt) loan\b", re.I)
_CC_PAT = re.compile(r"\bcredit card\b", re.I)
PURCHASE_RAILS = ("card", "direct_debit", "standing_order", "bill_payment")


class Reconstructor:
    """Binds the event registry to the engine's probes. detect(txn) -> candidate dict:
    {event, status, evidence, missing, detail} where `event` is the Event object."""

    def __init__(self, registry, *, own_accounts=(), payout_providers=(),
                 settle_probe=None, merchant_probe=None, history_probe=None,
                 receivable_probe=None):
        self.by_name = {e.name: e for e in registry if e.enabled}
        self.own_accounts = [a.lower() for a in own_accounts]
        self.providers = [p.lower() for p in payout_providers]
        self.settle_probe = settle_probe or (lambda txn: None)      # -> open-item match
        self.merchant_probe = merchant_probe or (lambda txn: None)  # -> "mesh"|"library"|None
        self.history_probe = history_probe or (lambda cp: [])       # -> [(date, amount)]
        self.receivable_probe = receivable_probe or (lambda txn: None)  # -> open receivable

    # ---------- phase 1: bank-protocol detectors (NO mesh, NO probes*) ----------
    # (*) the single exception: a pattern-only fee consults the merchant probe as a
    #     GUARD (a real shop named "Fee's" must not become a bank charge) — read-only,
    #     never a registration, never an LLM call.
    def _registry_hit(self, txn):
        low = txn.description.lower() + " " + txn.reference.lower()
        return next((a for a in self.own_accounts if a and a in low), None)

    def _savings_roundup(self, txn):
        if not _ROUNDUP_PAT.search(txn.description):
            return None
        reg = self._registry_hit(txn)
        if reg:
            return "CORROBORATED", ["pattern:round-up", "registry:" + reg], []
        return "INFERRED", ["pattern:round-up"], ["own-account registry entry"]

    def _internal_transfer(self, txn):
        low = txn.description.lower() + " " + txn.reference.lower()
        reg = self._registry_hit(txn)
        if reg:
            return "CORROBORATED", ["registry:" + reg, "rail:" + txn.rail], []
        if _SAVE_PAT.search(low) or txn.rail == "transfer":
            hit = "pattern:savings" if _SAVE_PAT.search(low) else "rail:transfer"
            return "INFERRED", [hit], ["own-account registry entry", "counter-leg"]
        return None

    def _fee_family(self, txn):
        """One family, four events (founder's fee taxonomy): FX fee, overdraft fee,
        generic service fee — reversals are detected separately on the inflow side."""
        if txn.direction != "outflow":
            return None
        if _FX_FEE_PAT.search(txn.description):
            base = "PROVEN" if txn.rail == "fee" else "CORROBORATED"
            return "FX_TRANSACTION_FEE", (base, ["pattern:fx-fee", "rail:" + txn.rail], [])
        if _OD_PAT.search(txn.description) and _FEE_PAT.search(txn.description):
            return "OVERDRAFT_FEE", ("CORROBORATED", ["pattern:overdraft-fee"], [])
        if txn.rail == "fee":
            return "BANK_FEE", ("PROVEN", ["rail:fee"], [])
        if _FEE_PAT.search(txn.description):
            src = self.merchant_probe(txn)
            if src is None or src == "mesh-unenriched":
                return "BANK_FEE", ("CORROBORATED",
                                    ["pattern:fee", "merchant:" + (src or "none")], [])
        return None

    def _fee_reversal(self, txn):
        if txn.direction == "inflow" and _FEE_REV_PAT.search(txn.description):
            return "CORROBORATED", ["pattern:fee-reversal", "rail:" + txn.rail], []
        return None

    def _interest(self, txn):
        if not _INT_PAT.search(txn.description):
            return None
        if txn.direction == "inflow":
            return "INTEREST_EARNED", ("CORROBORATED",
                                       ["pattern:interest-lexicon", "rail:" + txn.rail], [])
        if _OD_PAT.search(txn.description):
            return "OVERDRAFT_INTEREST", ("CORROBORATED",
                                          ["pattern:interest-lexicon", "pattern:overdraft"], [])
        return "INTEREST_CHARGED", ("CORROBORATED", ["pattern:interest-lexicon"], [])

    def _atm(self, txn):
        if txn.direction != "outflow":
            return None
        if txn.rail == "atm":
            return "PROVEN", ["rail:atm"], []
        if _ATM_PAT.search(txn.description):
            return "CORROBORATED", ["pattern:atm"], []
        return None

    def _cash_deposit(self, txn):
        """A deposit RAIL alone proves only that a credit arrived — not that it was
        CASH (interest and giro credits ride the same codes). The cash/cheque wording
        is required; the rail merely upgrades it."""
        if txn.direction != "inflow" or not _DEP_PAT.search(txn.description):
            return None
        if txn.rail == "deposit":
            return "PROVEN", ["pattern:cash-deposit", "rail:deposit"], []
        return "CORROBORATED", ["pattern:cash-deposit"], []

    def _fx(self, txn):
        if txn.rail == "fx":
            return "PROVEN", ["rail:fx"], ["IAS 21 translation module"]
        return None

    def _loan(self, txn):
        if txn.direction == "outflow" and _LOAN_PAT.search(txn.description):
            return "CORROBORATED", ["pattern:loan-repayment"], ["loan schedule"]
        return None

    def _credit_card(self, txn):
        if txn.direction == "outflow" and _CC_PAT.search(txn.description):
            return "CORROBORATED", ["pattern:credit-card"], ["card statement"]
        return None

    # ---------- phase 2: counterparty detectors (probes allowed) ----------
    def _customer_settlement(self, txn):
        if txn.direction != "inflow":
            return None
        m = self.receivable_probe(txn)
        if m is not None:
            return "PROVEN", ["receivable:%s" % (getattr(m, "invoice_no", "") or
                                                 getattr(m, "item_id", "open-item"))], [], m
        return None

    def _supplier_settlement(self, txn):
        if txn.direction != "outflow":
            return None
        m = self.settle_probe(txn)
        if m is not None:
            return "PROVEN", ["payable:%s" % (getattr(m, "invoice_no", "") or
                                              getattr(m, "item_id", "open-item"))], [], m
        return None

    def _owner(self, txn):
        if txn.direction != "inflow":
            return None
        if txn.rail == "topup" and _OWN_PAT.search(txn.description):
            return "PROVEN", ["rail:topup", "pattern:owner"], []
        if txn.rail == "topup" or _OWN_PAT.search(txn.description):
            return "CORROBORATED", ["rail:topup" if txn.rail == "topup" else "pattern:owner"], []
        return None

    def _revenue_payout(self, txn):
        low = txn.description.lower()
        if txn.direction == "inflow" and any(p in low for p in self.providers):
            return "CORROBORATED", ["provider:" + next(p for p in self.providers if p in low),
                                    "rail:" + txn.rail], []
        return None

    def _salary(self, txn):
        if txn.direction == "outflow" and _SAL_PAT.search(txn.description):
            evd = ["pattern:salary"]
            cp = (vm.raw_signature(txn.description).split(" ") or ["?"])[0]
            hist = self.history_probe(cp)
            if len(hist) >= 2:
                evd.append("recurrence:%dx" % len(hist))
            return "CORROBORATED", evd, []
        return None

    def _refund(self, txn):
        if txn.direction != "inflow" or txn.rail != "card":
            return None
        src = self.merchant_probe(txn)
        if src is None:
            return None
        cp = (vm.raw_signature(txn.description).split(" ") or ["?"])[0]
        amts = {Decimal(str(a)) for _, a in self.history_probe(cp)}
        if txn.magnitude in amts:
            return "CORROBORATED", ["rail:card-credit", "merchant:" + src,
                                    "history:amount-match"], []
        return "INFERRED", ["rail:card-credit", "merchant:" + src], ["matching original purchase"]

    def _person(self, txn):
        if txn.rail.startswith("faster_payment") and vm.looks_personal(txn.description):
            which = "PERSON_PAYMENT" if txn.direction == "outflow" else "PERSON_RECEIPT"
            return which, ("CORROBORATED", ["rail:" + txn.rail, "person:name-shape"], [])
        return None

    def _merchant_purchase(self, txn):
        if txn.direction != "outflow":
            return None
        src = self.merchant_probe(txn)
        if txn.rail in PURCHASE_RAILS:
            if src:
                return "CORROBORATED", ["rail:" + txn.rail, "merchant:" + src], []
            return "INFERRED", ["rail:" + txn.rail], ["merchant identity"]
        if src and not vm.looks_personal(txn.description):     # push payment to a KNOWN business
            return "CORROBORATED", ["rail:" + txn.rail, "merchant:" + src], []
        return None

    # ---------- the reconstruction ----------
    @staticmethod
    def _pick(cands):
        return max(cands, key=lambda c: (ev.tier_rank(c["status"]), c["event"].priority)) \
            if cands else None

    def detect(self, txn):
        cands = []

        def add(name, res):
            e = self.by_name.get(name)
            if e is None or res is None:
                return
            status, evidence, missing = res[0], res[1], res[2]
            detail = res[3] if len(res) > 3 else None
            cands.append({"event": e, "status": status, "evidence": evidence,
                          "missing": missing, "detail": detail})

        def add2(res):
            if res:
                add(res[0], res[1])

        # PHASE 1 — the Bank Protocol Router: a corroborated bank/system event is
        # FINAL here; the vendor mesh is never consulted for it
        add("SAVINGS_ROUNDUP", self._savings_roundup(txn))
        add("INTERNAL_TRANSFER", self._internal_transfer(txn))
        add2(self._fee_family(txn))
        add("FEE_REVERSAL", self._fee_reversal(txn))
        add2(self._interest(txn))
        add("ATM_WITHDRAWAL", self._atm(txn))
        add("CASH_DEPOSIT", self._cash_deposit(txn))
        add("FX_CONVERSION", self._fx(txn))
        add("LOAN_REPAYMENT", self._loan(txn))
        add("CREDIT_CARD_PAYMENT", self._credit_card(txn))
        bank_best = self._pick([c for c in cands
                                if ev.tier_rank(c["status"]) >= ev.tier_rank("CORROBORATED")])
        if bank_best is not None:
            return bank_best

        # PHASE 2 — counterparty events (mesh/library/subledger probes allowed)
        add("CUSTOMER_RECEIPT", self._customer_settlement(txn))
        add("SUPPLIER_SETTLEMENT", self._supplier_settlement(txn))
        add("OWNER_CONTRIBUTION", self._owner(txn))
        add("REVENUE_PAYOUT", self._revenue_payout(txn))
        add("SALARY_PAYMENT", self._salary(txn))
        add("REFUND_IN", self._refund(txn))
        p = self._person(txn)
        if p:
            add(p[0], p[1])
        add("MERCHANT_PURCHASE", self._merchant_purchase(txn))

        best = self._pick([c for c in cands if ev.tier_rank(c["status"]) > 0])
        if best is not None:
            return best
        unknown = self.by_name.get("UNKNOWN")
        return {"event": unknown, "status": "UNKNOWN", "evidence": [],
                "missing": ["any earned evidence"], "detail": None}
