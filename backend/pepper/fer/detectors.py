"""FER stage 3 — event reconstruction. "What financial event best explains this line?"

One small detector per problem, each emitting EVIDENCE ATOMS (auditable strings like
`rail:fee`, `registry:own-account`, `payable:INV-104`, `recurrence:3x~monthly`) and a
tier — never a percentage. The winner is the candidate with the highest (tier, event
priority). Nothing earned -> UNKNOWN. The rail code is evidence, not truth; the LLM is
not consulted here at all — event TYPE is always proven deterministically.

The detectors READ the engine's existing organs through injected probes (own-account
registry, subledger open items, vendor mesh/library, immune history) and never mutate
anything: detector, never decider of the books.
"""
import re
from decimal import Decimal

from . import events as ev
from ..mesh import vendor_mind as vm

_FEE_PAT = re.compile(r"\b(fee|fees|charge|charges|commission|non[- ]gbp|overdraft usage|"
                      r"maintenance|penalt\w*)\b", re.I)
_ATM_PAT = re.compile(r"\b(atm|cashpoint|cash (wdl|withdrawal)|lnk)\b", re.I)
_INT_PAT = re.compile(r"\binterest\b", re.I)
_SAL_PAT = re.compile(r"\b(salary|payroll|wages|stipend)\b", re.I)
_OWN_PAT = re.compile(r"\b(owner|founder|capital|director)('s)?\b.*\b(fund\w*|loan|invest\w*|contribut\w*)\b"
                      r"|\bowner funding\b", re.I)
_SAVE_PAT = re.compile(r"\b(save the change|round[- ]?up|sweep|vault|savings|reserve|pot)\b", re.I)
PURCHASE_RAILS = ("card", "direct_debit", "standing_order", "bill_payment")


class Reconstructor:
    """Binds the event registry to the engine's probes. detect(txn) -> candidate dict:
    {event, status, evidence, missing, detail} where `event` is the Event object."""

    def __init__(self, registry, *, own_accounts=(), payout_providers=(),
                 settle_probe=None, merchant_probe=None, history_probe=None):
        self.by_name = {e.name: e for e in registry if e.enabled}
        self.own_accounts = [a.lower() for a in own_accounts]
        self.providers = [p.lower() for p in payout_providers]
        self.settle_probe = settle_probe or (lambda txn: None)      # -> open-item match
        self.merchant_probe = merchant_probe or (lambda txn: None)  # -> "mesh"|"library"|None
        self.history_probe = history_probe or (lambda cp: [])       # -> [(date, amount)]

    # ---------- individual detectors (each: txn -> candidate or None) ----------
    def _internal_transfer(self, txn):
        low = txn.description.lower() + " " + txn.reference.lower()
        reg = next((a for a in self.own_accounts if a and a in low), None)
        if reg:
            return "CORROBORATED", ["registry:" + reg, "rail:" + txn.rail], []
        if _SAVE_PAT.search(low) or txn.rail == "transfer":
            hit = "pattern:savings" if _SAVE_PAT.search(low) else "rail:transfer"
            return "INFERRED", [hit], ["own-account registry entry", "counter-leg"]
        return None

    def _supplier_settlement(self, txn):
        if txn.direction != "outflow":
            return None
        m = self.settle_probe(txn)
        if m is not None:
            return "PROVEN", ["payable:%s" % (getattr(m, "invoice_no", "") or
                                              getattr(m, "item_id", "open-item"))], [], m
        return None

    def _bank_fee(self, txn):
        if txn.direction != "outflow":
            return None
        if txn.rail == "fee":
            return "PROVEN", ["rail:fee"], []
        if _FEE_PAT.search(txn.description):
            src = self.merchant_probe(txn)
            # a mesh hit only defeats the fee pattern if it is an ENRICHED merchant —
            # a fee string that once leaked into the mesh as "unknown" must not convert
            # bank charges into purchases forever (a real shop named "Fee's" is enriched)
            if src is None or src == "mesh-unenriched":
                return "CORROBORATED", ["pattern:fee", "merchant:" + (src or "none")], []
        return None

    def _interest(self, txn):
        if _INT_PAT.search(txn.description):
            which = "INTEREST_EARNED" if txn.direction == "inflow" else "INTEREST_CHARGED"
            return which, ("CORROBORATED", ["pattern:interest", "rail:" + txn.rail], [])
        return None

    def _atm(self, txn):
        if txn.direction != "outflow":
            return None
        if txn.rail == "atm":
            return "PROVEN", ["rail:atm"], []
        if _ATM_PAT.search(txn.description):
            return "CORROBORATED", ["pattern:atm"], []
        return None

    def _fx(self, txn):
        if txn.rail == "fx":
            return "PROVEN", ["rail:fx"], ["IAS 21 translation module"]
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

        add("INTERNAL_TRANSFER", self._internal_transfer(txn))
        add("SUPPLIER_SETTLEMENT", self._supplier_settlement(txn))
        add("BANK_FEE", self._bank_fee(txn))
        r = self._interest(txn)
        if r:
            add(r[0], r[1])
        add("ATM_WITHDRAWAL", self._atm(txn))
        add("FX_CONVERSION", self._fx(txn))
        add("OWNER_CONTRIBUTION", self._owner(txn))
        add("REVENUE_PAYOUT", self._revenue_payout(txn))
        add("SALARY_PAYMENT", self._salary(txn))
        add("REFUND_IN", self._refund(txn))
        p = self._person(txn)
        if p:
            add(p[0], p[1])
        add("MERCHANT_PURCHASE", self._merchant_purchase(txn))

        if cands:
            best = max(cands, key=lambda c: (ev.tier_rank(c["status"]), c["event"].priority))
            if ev.tier_rank(best["status"]) > 0:
                return best
        unknown = self.by_name.get("UNKNOWN")
        return {"event": unknown, "status": "UNKNOWN", "evidence": [],
                "missing": ["any earned evidence"], "detail": None}
