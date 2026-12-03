"""Who a supplier is, how sure Pepper is, and what one payment to them actually bought.

THE IDENTITY IS A CLUE, NOT THE TREATMENT (founder, 2026-09-30). A contract manufacturer
paid by 86 wires was guessed once to be "a logistics company", the guess was promoted to
proven by repetition, and every payment then went to Distribution because a service is
"consumed on receipt". Three rules replace that chain:

  1. THE COMPANY'S OWN WORDS COME FIRST. If the company's description names a supplier
     ("Manufacture is outsourced to JWD Limited..."), that sentence is given to the model
     that identifies the supplier, and the identity it produces is recorded as company
     context - independent evidence, not a guess.
  2. A GUESS STAYS PROVISIONAL. An identity only a model ever asserted is INFERRED however
     often it recurs (mesh/vendor_mind). Once the money resting on it becomes material, or
     the company's words contradict it, the payment is parked with a question that says
     what is known and what is missing - never posted on the guess.
  3. EACH PAYMENT IS JUDGED ON ITS OWN EVIDENCE. For a company that holds stock, what the
     supplier is does not decide whether a payment is inventory:
        inbound freight, duty, clearance, handling   -> part of inventory cost (IAS 2.11)
        outbound fulfilment and delivery             -> distribution
        engineering, tooling, fees, licences         -> judged as that, even from a
                                                        goods supplier
        goods the company says this supplier makes   -> inventory (IAS 2.10)
        a logistics bill with no direction           -> a question, when material
     There is no supplier-specific rule anywhere in this file.
"""
import json
import os
import re
from decimal import Decimal

from ..mesh import vendor_mind as vm

# words that are bank plumbing, legal form or reference noise - never a supplier's name
_STOP = {"INTL", "WIRE", "REF", "BACS", "CHAPS", "FPS", "DD", "DDR", "SO", "STO", "CARD",
         "PAYMENT", "PAYMENTS", "TO", "FROM", "LTD", "LIMITED", "PLC", "LLP", "INC", "GMBH",
         "SARL", "SAS", "HK", "UK", "USA", "EU", "THE", "AND", "INV", "SETTLEMENT",
         "TRANSFER", "FASTER", "PAY", "DIRECT", "DEBIT", "CREDIT", "BANK", "ONLINE", "FEE",
         "FEES", "LTD.", "CO", "COMPANY", "GROUP", "HOLDINGS", "SERVICES", "SERVICE"}

INBOUND = re.compile(r"\b(import\w*|customs|dut(y|ies)|clearance|brokerage|port|harbour|"
                     r"inbound|freight|shipment|container|forwarder|haulage|landed)\b"
                     r"|\bPO[\s#:\-]*\d", re.I)
RECOVERABLE_TAX = re.compile(r"\b(VAT|C79|input tax)\b", re.I)
_DUTY = re.compile(r"\b(customs|import)?\s*dut(y|ies)\b", re.I)
_NOT_IMPORT_DUTY = re.compile(r"\b(VAT|PAYE|NIC|NI|corporation|stamp|SDLT|excise|"
                              r"fuel|alcohol|tobacco)\b", re.I)
# IAS 2.16(b): storage costs are expensed, unless the storage is necessary in production
STORAGE = re.compile(r"\bstorage\b", re.I)


def import_duty(txn):
    """Is this tax payment duty on imported goods? Positive words only."""
    text = "%s %s" % (getattr(txn, "description", "") or "", getattr(txn, "reference", "") or "")
    return bool(_DUTY.search(text)) and not _NOT_IMPORT_DUTY.search(text)
OUTBOUND = re.compile(r"\b(fulfil+ment|fulfill\w*|deliver(y|ies)|last[\s\-]?mile|courier|"
                      r"parcel|returns?|dispatch|despatch|outbound)\b", re.I)
# services named ON THE PAYMENT. Deliberately narrow: "tooling" is left out (production
# tooling can be PPE), and "design"/"software"/"development" are left to IAS 38's own
# ladder rather than decided here.
SERVICE_ROW = re.compile(r"\b(engineering|nre|consult\w*|licen[cs]e|subscription|support|"
                         r"maintenance|repair|retainer|media|advertis\w*|marketing|"
                         r"commission)\b", re.I)
#: a supplier whose TRADE is the border: its name may carry the landed-cost word
_BORDER_TRADE = re.compile(r"customs|\bports?\b|harbou?r|terminal|shipping|freight|"
                           r"forward|logistic|haulage|clearance", re.I)
LOGISTICS = re.compile(r"logistic|freight|shipping|courier|forward|haulage|warehous|"
                       r"fulfil|postal|parcel|delivery", re.I)
# what a company says when a supplier provides the goods it sells
GOODS_SAID = re.compile(r"\b(manufactur\w*|builds?|built|assembl\w*|produces?|"
                        r"supplies|supplied|components?|raw materials?|finished goods|"
                        r"per unit|units)\b", re.I)


def name_tokens(text):
    """The distinctive words of a supplier name or bank string."""
    out = []
    for t in re.findall(r"[A-Za-z][A-Za-z&+'\-]{2,}", str(text or "")):
        u = t.upper().strip("'-")
        if u not in _STOP and len(u) >= 3:
            out.append(u)
    return out


class IdentityMixin:
    """Mixed into Pepper. Needs self.cfg, self.mind, self.suspense, self.ledger."""

    IDENTITY_MATERIALITY = Decimal("5000")      # money on an unconfirmed identity

    # ------------------------------------------------------------ company context
    def _context_sentences(self, text):
        """Sentences of the company's own description that name this supplier."""
        desc = str(getattr(self.cfg, "entity", "") or "")
        toks = name_tokens(text)
        if not desc or not toks:
            return []
        out = []
        for s in re.split(r"(?<=[.;])\s+", desc):
            if any(re.search(r"\b%s\b" % re.escape(t), s, re.I) for t in toks):
                out.append(" ".join(s.split())[:300])
        return out[:3]

    def _payer_sentence(self):
        """The company's own first sentence - what it does - as context for naming a
        supplier it says nothing about. One sentence, capped: context, not a briefing."""
        desc = getattr(self.cfg, "entity", "") or ""
        if isinstance(desc, (list, tuple)):
            desc = " ".join(str(x) for x in desc)
        desc = " ".join(str(desc).split())
        if not desc:
            return ""
        return re.split(r"(?<=[.;])\s+", desc)[0][:200]

    _ROLES =(("forward", ("forwarder", "forwarding")), ("customs", ("customs broker", "broker")),
              ("port", ("port",)), ("freight", ("freight",)), ("courier", ("courier",)),
              ("parcel", ("parcel", "courier")), ("warehous", ("warehouse",)),
              ("fulfil", ("fulfilment", "fulfillment")), ("haulage", ("haulier", "haulage")))

    def _role_sentences(self, profile):
        """Sentences of the company's description about the ROLE this supplier plays
        (a forwarder, a customs broker, a port), each with the sentence before it -
        a role is often explained by the paragraph it sits in. -> [(sentence, around)]"""
        desc = str(getattr(self.cfg, "entity", "") or "")
        p = profile or {}
        words = " ".join([p.get("business_type") or ""] + list(p.get("sells") or [])).lower()
        roles = [r for key, rs in self._ROLES if key in words for r in rs]
        if not desc or not roles:
            return []
        sents = [" ".join(s.split()) for s in re.split(r"(?<=[.;])\s+", desc) if s.strip()]
        out = []
        for i, s in enumerate(sents):
            if any(re.search(r"\b%s\b" % re.escape(r), s, re.I) for r in roles):
                out.append((s, " ".join(sents[max(0, i - 1): i + 1])))
        return out[:3]

    # ------------------------------------------------------------ exposure
    def _exposure_path(self):
        return os.path.join(self.root, "books", "identity_exposure.json")

    def _exposure(self):
        if not hasattr(self, "_exposure_cache"):
            try:
                with open(self._exposure_path(), encoding="utf-8") as fh:
                    self._exposure_cache = json.load(fh)
            except (OSError, ValueError):
                self._exposure_cache = {}
        return self._exposure_cache

    def _add_exposure(self, ckey, amt):
        from .. import serial as sz
        ex = self._exposure()
        ex[ckey] = str(Decimal(ex.get(ckey, "0")) + Decimal(str(amt)))
        sz.write_json(self._exposure_path(), ex, indent=1)

    # ------------------------------------------------------------ the gate
    def _identity_gate(self, txn, did, profile, cp):
        """Park the payment when it rests on an UNCONFIRMED identity and either the money
        on that guess is material or the company's own words contradict it. Otherwise
        count the exposure and let it through (provisional). -> result or None."""
        k = self.mind.resolve(txn.description)
        if not k:
            return None
        ev = self.mind.evidence(k["ckey"]) or {}
        if ev.get("tier", "INFERRED") != "INFERRED":
            return None
        amt = txn.magnitude
        said = self._context_sentences((profile or {}).get("canonical_name")
                                       or txn.description)
        conflict = self._context_conflict(profile, said)
        exposed = Decimal(self._exposure().get(k["ckey"], "0")) + amt
        if not conflict and exposed < self.IDENTITY_MATERIALITY:
            self._add_exposure(k["ckey"], amt)
            return None
        name = (profile or {}).get("canonical_name") or cp
        guess = (profile or {}).get("business_type") or "unknown"
        why = (conflict or "%s now rests on this guess (material)" % exposed)
        ask = ("Who is %s to you? Pepper's only evidence is a model's guess from the bank "
               "text (%s), seen %d time(s); %s. Tell Pepper what they supply you - goods "
               "you sell or use to make them, a service, equipment - or attach an invoice."
               % (name, guess, ev.get("sightings", 1), why))
        return self._park_identity(txn, did, name, guess, ask, why)

    def _context_conflict(self, profile, said):
        """The company's words say this supplier provides goods; the guess says a service
        (or the reverse). -> reason or ''."""
        if not said:
            return ""
        words = " ".join(said)
        says_goods = bool(GOODS_SAID.search(words))
        p = profile or {}
        # "logistics company" is not in the service lexicon, and it is precisely the
        # guess that started this: a manufacturer mistaken for a freight firm
        guessed = " ".join([p.get("business_type") or ""] + list(p.get("sells") or []))
        guess_service = (self._is_service(p) or bool(LOGISTICS.search(guessed))) \
            and not self._is_goods(p)
        if says_goods and guess_service:
            return ("your description says %r, but the guess is %r"
                    % (said[0][:120], (profile or {}).get("business_type")))
        return ""

    @staticmethod
    def _is_goods(p):
        from .pipeline import GOODS
        s = " ".join([(p or {}).get("business_type") or "",
                      " ".join((p or {}).get("sells") or [])]).lower()
        return any(g in s for g in GOODS)

    def _park_identity(self, txn, did, name, guess, ask, why):
        amt = txn.magnitude
        if txn.direction == "outflow":
            self.ledger.post(txn.date, "SUSPENSE " + txn.reference,
                             ("Suspense", amt, "dr"), (self.bank_gl(txn), amt, "cr"))
        else:
            self.ledger.post(txn.date, "SUSPENSE " + txn.reference,
                             (self.bank_gl(txn), amt, "dr"), ("Suspense", amt, "cr"))
        self.suspense[txn.bank_id] = {
            "date": txn.date, "desc": txn.reference, "amount": str(txn.amount),
            "event": "SUPPLIER_IDENTITY", "status": "INFERRED",
            "missing": ["who %s is and what they supply" % name],
            "ask": ask, "state": "open", "reason": "named_fact_required",
            "identified_as": [w for w in [name, "guessed: " + guess] if w]}
        self._save("suspense", self.suspense)
        self._log(decision_id=did, ref=txn.bank_id, route="ask_supplier_identity",
                  standard="-", paragraph="an unconfirmed supplier identity cannot carry "
                                          "a material treatment",
                  detail="%s [%s; guess %s]" % (txn.reference[:50], why[:120], guess))
        return "ASK(SUPPLIER_IDENTITY)"

    # ------------------------------------------------------------ one payment's evidence
    def _supply_evidence(self, txn, profile):
        """What THIS payment bought, from its own words first. -> (kind, why).

        kind: recoverable_tax | landed_cost | outbound | service_row | storage |
              goods_context | freight_unknown | goods_profile | service | None"""
        text = "%s %s" % (getattr(txn, "description", "") or "",
                          getattr(txn, "reference", "") or "")
        said = self._context_sentences((profile or {}).get("canonical_name") or text)
        logistics = bool(LOGISTICS.search(" ".join([(profile or {}).get("business_type")
                                                    or ""] + list((profile or {})
                                                                  .get("sells") or []))))
        # RECOVERABLE TAX IS NEVER STOCK COST (IAS 2.11 excludes it). Import VAT arrives
        # beside duty and freight on the same shipment, and says "import" too - left to
        # the rule below it would have been capitalised into every unit.
        if RECOVERABLE_TAX.search(text):
            return "recoverable_tax", "the payment is VAT - recoverable, not a cost of the stock"
        # A WORD IN THE PAYEE'S NAME IS NOT WHAT THE PAYMENT BOUGHT. "WIRE PALE HARBOUR
        # GAMES STMT-..." is a studio's revenue share, and matching "HARBOUR" booked $3.1m
        # of it into Inventory as a port charge. So the rules read the narrative with the
        # payee's own name taken out; a port or customs word that lives ONLY in the name
        # counts when the supplier's trade is that - Port of Felixstowe, a customs broker.
        bare = text
        for tok in name_tokens((profile or {}).get("canonical_name") or ""):
            bare = re.sub(r"\b%s\b" % re.escape(tok), " ", bare, flags=re.I)
        btype = str((profile or {}).get("business_type") or "")
        border_trade = bool(_BORDER_TRADE.search(btype))
        m = INBOUND.search(bare) or (INBOUND.search(text) if border_trade else None)
        if m:
            return "landed_cost", "the payment says %r - a cost of bringing goods in" % m.group(0)
        m = OUTBOUND.search(bare)
        if m:
            return "outbound", "the payment says %r - getting goods to customers" % m.group(0)
        m = SERVICE_ROW.search(text)
        if m:
            return "service_row", "the payment itself says %r" % m.group(0)
        m = STORAGE.search(text)
        if m:
            return "storage", "storage is expensed as incurred (IAS 2.16(b))"
        if said and GOODS_SAID.search(" ".join(said)):
            return "goods_context", "your description says: %r" % said[0][:160]
        if logistics:
            # THE ROLE, WHEN THE NAME IS NOT THERE. "Freight is billed by the forwarder",
            # in a paragraph about imported shipments, says which way a forwarder's bills
            # run even though it never names the forwarder.
            for sentence, around in self._role_sentences(profile):
                if INBOUND.search(around) or re.search(r"\bimport", around, re.I):
                    return "landed_cost", ("your description says: %r - a cost of bringing "
                                           "goods in" % sentence[:160])
                if OUTBOUND.search(sentence):
                    return "outbound", "your description says: %r" % sentence[:160]
            return "freight_unknown", "a logistics supplier, direction not stated"
        if self._is_goods(profile):
            return "goods_profile", "the supplier sells goods"
        if self._is_service(profile or {}):
            return "service", "the supplier sells services"
        return None, ""

    def _park_freight(self, txn, did, cp, why):
        amt = txn.magnitude
        self.ledger.post(txn.date, "SUSPENSE " + txn.reference,
                         ("Suspense", amt, "dr"), (self.bank_gl(txn), amt, "cr"))
        ask = ("Is this %s bill for goods coming IN (part of what the stock cost, IAS 2.11) "
               "or for getting goods OUT to customers (distribution)?" % cp)
        self.suspense[txn.bank_id] = {
            "date": txn.date, "desc": txn.reference, "amount": str(txn.amount),
            "event": "FREIGHT_DIRECTION", "status": "INFERRED",
            "missing": ["whether the freight is inbound or outbound"],
            "ask": ask, "state": "open", "reason": "named_fact_required",
            "identified_as": [cp]}
        self._save("suspense", self.suspense)
        self._log(decision_id=did, ref=txn.bank_id, route="ask_freight_direction",
                  standard="IAS 2", paragraph="IAS 2.11 inbound transport is a cost of "
                                              "purchase; outbound is not",
                  detail="%s [%s]" % (txn.reference[:50], why))
        return "ASK(FREIGHT_DIRECTION)"

    def _park_stock_or_own_use(self, txn, did, cp):
        amt = txn.magnitude
        self.ledger.post(txn.date, "SUSPENSE " + txn.reference,
                         ("Suspense", amt, "dr"), (self.bank_gl(txn), amt, "cr"))
        ask = ("Is this purchase from %s stock you will sell (or use to make what you sell), "
               "or something for the business's own use?" % cp)
        self.suspense[txn.bank_id] = {
            "date": txn.date, "desc": txn.reference, "amount": str(txn.amount),
            "event": "STOCK_OR_OWN_USE", "status": "INFERRED",
            "missing": ["whether the goods are held for sale (IAS 2.6) or for own use"],
            "ask": ask, "state": "open", "reason": "named_fact_required",
            "identified_as": [cp]}
        self._save("suspense", self.suspense)
        self._log(decision_id=did, ref=txn.bank_id, route="ask_stock_or_own_use",
                  standard="IAS 2", paragraph="IAS 2.6 - inventories are assets held for "
                                              "sale or consumed in production",
                  detail="%s [goods supplier the company does not name]" % txn.reference[:50])
        return "ASK(STOCK_OR_OWN_USE)"

    def _post_inventory(self, txn, did, cp, route, paragraph, why):
        """Dr Inventory / Cr bank, through the payables ghost like every purchase."""
        amt, dt = txn.magnitude, txn.date
        from . import period_gate as pg
        self.sub.book_ghost(self.ledger, counterparty_id=cp, amount=amt, when=dt,
                            desc=txn.reference, bank_id=txn.bank_id, account="Inventory",
                            ifrs_classification="IAS_2_INVENTORY",
                            created_by_rule=paragraph, bank=self.bank_gl(txn))
        self.stock.purchase(pg.month_end(dt), amt)
        self._log(decision_id=did, ref=txn.bank_id, route=route, standard="IAS 2",
                  paragraph=paragraph,
                  detail="%s -> Inventory (%s)" % (txn.reference, why[:160]))
        return route
