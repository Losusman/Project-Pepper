"""The Cognitive CA Kernel (renovation increment 1) — reasoning over FACTS, not text.

  Clerk (LLM, upstream) -> FACT BASE (economic substance + evidence)
      -> SCOPE ROUTER   which standards own this? why did the others decline? (negative reasoning)
      -> REQUIRED FACTS missing & material? HALT and ask — never guess.
      -> OWNER EXPERT   recognise() + measure(), citing the IFRS paragraph.

Zero AI in this loop: pure deduction over typed facts. Scope is decided by SUBSTANCE
(purpose = rental -> IAS 40, not IAS 16) — no keyword guessing, no bright-line myths. Owners
are mutually exclusive by facts; genuine conflicts or missing facts HALT for human review.

The knowledge still lives in the_mind/principles/<std>; an expert is the reasoning that
consumes facts and cites the paragraph. This grafts onto the existing pipeline (the Navigator
is the Clerk; the double-entry engine is downstream); nothing here posts a journal.
"""
import re
from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum
from typing import Any


# ── the economic-substance fact vocabulary (union of what the experts test) ──────────────
class F(str, Enum):
    TANGIBLE = "tangible"                              # bool  physical substance?
    CONTROL_OBTAINED = "control_obtained"              # bool  entity controls the resource?
    PURPOSE = "purpose"                                # own_use|rental|capital_appreciation|resale|construction|consumption|service
    ANCILLARY_SERVICES = "ancillary_services"          # insignificant|significant (IAS 40.11-13)
    BENEFIT_PERIOD_MONTHS = "benefit_period_months"    # int   expected period of future benefit
    OBLIGATION_CREATED = "obligation_created"          # bool  a present obligation arises?
    PERFORMANCE_OBLIGATION = "performance_obligation"  # bool  promise to transfer goods/services to a customer?
    RISK_REWARD_TRANSFER = "risk_reward_transfer"      # bool  substantially all risks & rewards transferred?
    IS_LEASE = "is_lease"                              # bool  right to use an identified asset for a period?
    CONSIDERATION = "consideration"                    # Decimal  amount
    CURRENCY = "currency"                              # str
    CONTRACT_TERM_MONTHS = "contract_term_months"      # int
    DISCOUNT_RATE = "discount_rate"                    # Decimal
    PAYMENT_PER_MONTH = "payment_per_month"            # Decimal  periodic lease payment
    GENERATION = "generation"                          # acquired|internal (IAS 38.51+)
    PHASE = "phase"                                    # research|development (IAS 38.52)
    DEV_CRITERIA_MET = "dev_criteria_met"              # bool  ALL SIX of IAS 38.57?
    INDEFINITE_LIFE = "indefinite_life"                # bool  no foreseeable limit (38.88)


@dataclass
class Evidence:
    source: str = "bank_feed"      # bank_feed | invoice.pdf | contract.pdf | user
    locator: str = ""              # "line 42" | "page 6"
    confidence: float = 1.0


@dataclass
class Fact:
    key: F
    value: Any
    evidence: Evidence = field(default_factory=Evidence)


@dataclass
class FactBase:
    subject: str = "txn"
    facts: dict = field(default_factory=dict)

    def put(self, key, value, source="bank_feed", locator="", confidence=1.0):
        self.facts[key] = Fact(key, value, Evidence(source, locator, confidence))
        return self

    def get(self, key, default=None):
        f = self.facts.get(key)
        return f.value if f is not None else default

    def has(self, key):
        return key in self.facts and self.facts[key].value is not None

    def evidence(self, key):
        f = self.facts.get(key)
        return f.evidence if f else None


@dataclass
class Policy:
    """Client accounting-policy elections — same facts + same standard can yield different
    treatments, so this is kept OUT of the IFRS knowledge and fed to measure()."""
    ias16_model: str = "cost"          # cost | revaluation
    ias40_model: str = "fair_value"    # fair_value | cost
    inventory: str = "FIFO"            # FIFO | weighted_average
    functional_currency: str = "GBP"


# ── the IFRS experts (recognition layer) ─────────────────────────────────────────────────
# A standard's answer to "is this mine?" has THREE states, not two.
#
# owns() returning a bare False meant both "I have every required fact and this is not
# PPE" and "I cannot tell without PURPOSE". Live consequence: LENOVO lost its purpose fact
# to a substring bug, owns() said False, and the caller read that as "not a capital asset"
# and expensed a £6,305 laptop. A missing fact is not a negative finding, and a component
# that cannot say so will always be misread by its callers.
OWNS, NOT_OWNS, INSUFFICIENT = "OWNS", "NOT_OWNS", "INSUFFICIENT"


class Verdict:
    """(state, missing, why). Truthy ONLY when state is OWNS, so existing `if owns(...)`
    callers keep working and an INSUFFICIENT never reads as a yes."""

    __slots__ = ("state", "missing", "why")

    def __init__(self, state, missing=(), why=""):
        self.state, self.missing, self.why = state, tuple(missing), why

    def __bool__(self):
        return self.state == OWNS

    def __repr__(self):
        return "Verdict(%s%s)" % (self.state,
                                  ", missing=%s" % list(self.missing) if self.missing else "")


class Standard:
    code, name = "IAS-XX", ""
    def owns(self, fb): return False
    def why_not(self, fb): return "not applicable"
    def required_facts(self): return []

    def adjudicate(self, fb):
        """THE three-state entry point. Facts missing -> INSUFFICIENT, naming them, so the
        caller can fill the gap or ask the owner. Never a silent no."""
        missing = [k for k in self.required_facts() if not fb.has(k)]
        if missing:
            return Verdict(INSUFFICIENT, missing,
                           "%s cannot decide without: %s"
                           % (self.code, ", ".join(k.value for k in missing)))
        return (Verdict(OWNS, (), "%s recognises this" % self.code) if self.owns(fb)
                else Verdict(NOT_OWNS, (), self.why_not(fb)))
    def recognise(self, fb, policy): return {}
    def measure(self, fb, policy): return {}
    def disclose(self, fb, policy): return {}


class IAS16(Standard):
    code, name = "IAS 16", "Property, Plant and Equipment"
    def owns(self, fb):
        # LETTING A PROPERTY IS NOT ALWAYS PASSIVE. Where the entity provides SIGNIFICANT
        # ancillary services the arrangement is an operation, not an investment, and
        # IAS 40.12 names an owner-managed hotel as the example. A serviced short-let —
        # cleaning, linen, furnishings, utilities — is the same shape.
        serviced = (fb.get(F.PURPOSE) == "rental"
                    and fb.get(F.ANCILLARY_SERVICES) == "significant")
        return (fb.get(F.TANGIBLE) is True and fb.get(F.CONTROL_OBTAINED) is True
                and fb.get(F.IS_LEASE) is not True
                and (fb.get(F.PURPOSE) in ("own_use", "construction") or serviced)
                and (fb.get(F.BENEFIT_PERIOD_MONTHS) or 0) > 12)
    def why_not(self, fb):
        if fb.get(F.TANGIBLE) is False: return "IAS 16.6 — not a tangible item"
        if fb.get(F.IS_LEASE) is True: return "IFRS 16 — right-of-use under a lease, not owned PPE"
        if fb.get(F.PURPOSE) == "rental": return "IAS 16.5 — held to earn rentals -> IAS 40"   # services insignificant
        if fb.get(F.PURPOSE) == "capital_appreciation": return "IAS 16.5 — held for appreciation -> IAS 40"
        if fb.get(F.PURPOSE) == "resale": return "IAS 2 — held for sale in ordinary course -> inventory"
        if (fb.get(F.BENEFIT_PERIOD_MONTHS) or 0) <= 12: return "IAS 16.7 — benefit <= 12 months, not capitalised"
        return "does not meet the IAS 16 definition of PPE"
    def required_facts(self):
        return [F.TANGIBLE, F.CONTROL_OBTAINED, F.PURPOSE, F.BENEFIT_PERIOD_MONTHS, F.CONSIDERATION]
    def recognise(self, fb, policy):
        return {"layer": "recognition", "effect": "CAPITALISE", "account": "PPE", "paragraph": "IAS 16.7",
                "narrative": "tangible item, controlled, held for own use, benefit > 12 months -> capitalise as PPE"}
    def measure(self, fb, policy):
        basis = "revalued amount (IAS 16.31)" if policy.ias16_model == "revaluation" else "cost (IAS 16.15)"
        months = fb.get(F.BENEFIT_PERIOD_MONTHS) or 0
        per = None
        if months and fb.get(F.CONSIDERATION) is not None:
            per = (Decimal(str(fb.get(F.CONSIDERATION))) / months).quantize(Decimal("0.01"))
        return {"layer": "measurement", "paragraph": "IAS 16.30/50", "basis": basis,
                "monthly_depreciation": str(per) if per is not None else None,
                "narrative": "%s; depreciate straight-line over %s months (IAS 16.50)%s"
                             % (basis, months, " = %s/month" % per if per is not None else "")}

    def disclose(self, fb, policy):
        return {"layer": "disclosure", "standard": "IAS 16", "paragraph": "IAS 16.73",
                "narrative": "disclose measurement basis, useful lives, and the gross carrying "
                             "amount + accumulated depreciation reconciliation"}


class IAS40(Standard):
    code, name = "IAS 40", "Investment Property"
    def owns(self, fb):
        # IAS 40.11-13: ancillary services decide whether letting is an INVESTMENT or an
        # OPERATION. Insignificant (security, maintenance) -> investment property.
        # Significant -> the entity is running a business out of the building, and
        # 40.12 sends an owner-managed hotel to IAS 16.
        #
        # Unstated is treated as insignificant, because 40.11 frames that as the ordinary
        # case for letting — and requiring the fact would HALT every tenancy in the book.
        # The assumption is narrow, declared, and only ever reached for a let property.
        if fb.get(F.ANCILLARY_SERVICES) == "significant":
            return False
        return (fb.get(F.TANGIBLE) is True and fb.get(F.CONTROL_OBTAINED) is True
                and fb.get(F.IS_LEASE) is not True and fb.get(F.PURPOSE) in ("rental", "capital_appreciation")
                and (fb.get(F.BENEFIT_PERIOD_MONTHS) or 0) > 12)
    def why_not(self, fb):
        if fb.get(F.ANCILLARY_SERVICES) == "significant":
            return ("IAS 40.12 — significant ancillary services; the entity operates a "
                    "business from the property (owner-managed hotel) -> IAS 16")
        if fb.get(F.PURPOSE) in ("own_use", "construction"): return "IAS 40.5 — owner-occupied -> IAS 16"
        if fb.get(F.PURPOSE) == "resale": return "IAS 2 — held for sale -> inventory"
        if fb.get(F.TANGIBLE) is False: return "IAS 40.5 — not land/building"
        return "not held to earn rentals or for capital appreciation"
    def required_facts(self):
        return [F.TANGIBLE, F.PURPOSE, F.CONSIDERATION]
    def recognise(self, fb, policy):
        return {"layer": "recognition", "effect": "CAPITALISE", "account": "Investment property",
                "paragraph": "IAS 40.16",
                "narrative": "property held to earn rentals / for capital appreciation -> investment property"}
    def measure(self, fb, policy):
        if policy.ias40_model == "fair_value":
            return {"layer": "measurement", "paragraph": "IAS 40.33 / IFRS 13", "basis": "fair value",
                    "narrative": "fair value model — remeasured to fair value through P&L, no depreciation"}
        return {"layer": "measurement", "paragraph": "IAS 40.56", "basis": "cost model",
                "narrative": "cost less accumulated depreciation"}

    def disclose(self, fb, policy):
        return {"layer": "disclosure", "standard": "IAS 40", "paragraph": "IAS 40.75-76",
                "narrative": "disclose the model applied, fair-value movements, and rental "
                             "income earned from the property"}


class IAS2(Standard):
    code, name = "IAS 2", "Inventories"
    def owns(self, fb):
        return fb.get(F.PURPOSE) == "resale" and fb.get(F.IS_LEASE) is not True
    def why_not(self, fb):
        return "IAS 2.6 — not held for sale in the ordinary course of business"
    def required_facts(self):
        return [F.PURPOSE, F.CONSIDERATION]
    def recognise(self, fb, policy):
        return {"layer": "recognition", "effect": "CAPITALISE", "account": "Inventories", "paragraph": "IAS 2.9",
                "narrative": "held for sale in the ordinary course of business -> inventory"}


class IAS38(Standard):
    code, name = "IAS 38", "Intangible Assets"
    def owns(self, fb):
        return (fb.get(F.TANGIBLE) is False and fb.get(F.CONTROL_OBTAINED) is True
                and fb.get(F.IS_LEASE) is not True and (fb.get(F.BENEFIT_PERIOD_MONTHS) or 0) > 12)
    def why_not(self, fb):
        if fb.get(F.TANGIBLE) is True: return "IAS 38.8 — has physical substance -> not intangible"
        if fb.get(F.CONTROL_OBTAINED) is False: return "IAS 38.13 — no control (e.g. SaaS service, not a licence)"
        if (fb.get(F.BENEFIT_PERIOD_MONTHS) or 0) <= 12: return "IAS 38 — benefit <= 12 months -> expense"
        return "does not meet the IAS 38 definition"
    def required_facts(self):
        return [F.TANGIBLE, F.CONTROL_OBTAINED, F.BENEFIT_PERIOD_MONTHS, F.CONSIDERATION,
                F.GENERATION]
    def recognise(self, fb, policy):
        if fb.get(F.GENERATION) == "internal":
            if fb.get(F.PHASE) == "research":
                return {"layer": "recognition", "effect": "EXPENSE", "account": None,
                        "paragraph": "IAS 38.54",
                        "narrative": "no intangible asset arising from research shall be "
                                     "recognised — expensed when incurred"}
            if fb.get(F.DEV_CRITERIA_MET) is not True:
                return {"layer": "recognition", "effect": "EXPENSE", "account": None,
                        "paragraph": "IAS 38.57",
                        "narrative": "development is recognised if and only if ALL SIX "
                                     "criteria are demonstrated — not demonstrated, so "
                                     "expensed (and 38.71: never reinstated later)"}
            return {"layer": "recognition", "effect": "CAPITALISE",
                    "account": "Intangible assets", "paragraph": "IAS 38.57",
                    "narrative": "development phase with all six criteria demonstrated "
                                 "-> capitalise"}
        return {"layer": "recognition", "effect": "CAPITALISE",
                "account": "Intangible assets", "paragraph": "IAS 38.21/25",
                "narrative": "separately acquired: the price paid reflects the "
                             "probability of benefits — recognition criteria satisfied"}
    def measure(self, fb, policy):
        if fb.get(F.INDEFINITE_LIFE) is True:
            return {"layer": "measurement", "basis": "cost (IAS 38.74)",
                    "amortisation": "none — indefinite useful life (IAS 38.107)",
                    "note": "annual impairment test under IAS 36 (IAS 38.108)",
                    "paragraph": "IAS 38.107"}
        months = fb.get(F.BENEFIT_PERIOD_MONTHS) or 0
        out = {"layer": "measurement", "basis": "cost (IAS 38.74)",
               "paragraph": "IAS 38.97"}
        if months and fb.get(F.CONSIDERATION) is not None:
            out["monthly_amortisation"] = str(
                (Decimal(str(fb.get(F.CONSIDERATION))) / months).quantize(Decimal("0.01")))
            out["narrative"] = ("straight-line over %d months from availability for use "
                                "(IAS 38.97)") % months
        return out
    def disclose(self, fb, policy):
        return {"layer": "disclosure", "paragraph": "IAS 38.118/126",
                "narrative": "useful lives/amortisation, reconciliation of carrying "
                             "amount; aggregate research and development expenditure "
                             "expensed in the period"}


class IFRS16(Standard):
    code, name = "IFRS 16", "Leases"
    def owns(self, fb):
        return fb.get(F.IS_LEASE) is True and (fb.get(F.CONTRACT_TERM_MONTHS) or 0) > 12
    def why_not(self, fb):
        if fb.get(F.IS_LEASE) is not True: return "IFRS 16.9 — no contract conveying the right to use an identified asset"
        if (fb.get(F.CONTRACT_TERM_MONTHS) or 0) <= 12: return "IFRS 16.5 — short-term lease exemption (<= 12 months)"
        return ""
    def required_facts(self):
        return [F.IS_LEASE, F.CONTRACT_TERM_MONTHS, F.DISCOUNT_RATE, F.CONSIDERATION]
    def recognise(self, fb, policy):
        return {"layer": "recognition", "effect": "CAPITALISE", "account": "Right-of-use asset", "paragraph": "IFRS 16.22",
                "narrative": "lease > 12 months -> recognise a right-of-use asset and a lease liability (lessee)"}
    def measure(self, fb, policy):
        out = {"layer": "measurement", "paragraph": "IFRS 16.23/26",
               "basis": "present value of lease payments",
               "narrative": "lease liability = PV of payments at the discount rate; ROU asset at cost"}
        pay, n, rate = fb.get(F.PAYMENT_PER_MONTH), fb.get(F.CONTRACT_TERM_MONTHS), fb.get(F.DISCOUNT_RATE)
        if pay is not None and n and rate is not None:      # compute when the facts allow
            i = Decimal(str(rate)) / 12
            pv = (Decimal(str(pay)) * ((1 - (1 + i) ** -int(n)) / i) if i
                  else Decimal(str(pay)) * int(n)).quantize(Decimal("0.01"))
            out["liability_pv"] = str(pv)
            out["narrative"] += " = %s (%s/month x %s months @ %s)" % (pv, pay, n, rate)
        return out

    def disclose(self, fb, policy):
        return {"layer": "disclosure", "standard": "IFRS 16", "paragraph": "IFRS 16.53",
                "narrative": "disclose ROU carrying amounts by class, interest expense on lease "
                             "liabilities, and the maturity analysis"}


# ---------------------------------------------------------------------------
# DERIVING ancillary_services — IAS 40.11-13, from the books rather than by asking
# ---------------------------------------------------------------------------
#
# The fact that decides investment property against PPE for a let building is whether the
# services provided are a significant component of the arrangement. Nobody has to be asked
# for that: the entity is already paying for those services, and the ratio is in its own
# ledger.
#
# WHICH COSTS COUNT IS THE WHOLE JUDGEMENT. Servicing the OCCUPIER counts — cleaning,
# linen, housekeeping, guest supplies, the utilities you provide them, the furniture you
# put in for them. Costs of OWNING the building do not: insurance, structural repairs,
# ground rent, mortgage interest and property taxes are what any passive landlord pays,
# and counting them would make every investment property look like a hotel.

# Security and maintenance are IAS 40.11's OWN example of ancillary services, so they are
# counted — and on a passive office block they come to a few per cent, which is exactly
# the point the paragraph makes. Leaving them out would give every landlord 0% and prove
# nothing.
_SERVICE_COSTS = ("cleaning", "linen", "laundry", "housekeeping", "guest",
                  "furnishing", "furniture", "utilities", "reception",
                  "property management", "concierge", "welcome", "consumables",
                  "security", "maintenance", "porter", "grounds", "waste")
# Costs that are NOT servicing an occupier, checked FIRST. Two kinds: owning the building
# (any passive landlord pays these), and running the rest of the business (a van is not a
# guest amenity — "Motor vehicles - consumables" matched the consumables rule and had to
# be excluded by name).
_NOT_SERVICE = ("insurance", "repair", "ground rent", "mortgage", "interest",
                "property tax", "council tax", "rates", "head lease", "depreciation",
                "motor", "vehicle", "travel", "software", "wages", "payroll",
                "office rent", "bank charge", "legal", "audit")

SIGNIFICANT_ABOVE = Decimal("0.30")     # a third of the income spent servicing guests
INSIGNIFICANT_BELOW = Decimal("0.10")   # security and maintenance on an office block


def is_service_cost(category):
    """Does this cost service the OCCUPIER, or merely own the building?"""
    c = str(category or "").lower()
    if any(w in c for w in _NOT_SERVICE):
        return False
    return any(w in c for w in _SERVICE_COSTS)


def assess_ancillary_services(income, costs):
    """(verdict, ratio, why) — 'significant' | 'insignificant' | None.

    `income` is the property income; `costs` is {category: amount}. None means the ratio
    landed in the band where the standard genuinely calls for judgement, and saying so is
    the honest answer — IAS 40 draws no line, so neither does this. A number invented for
    the middle would decide fair-value-through-P&L against cost-and-depreciation on a
    threshold nobody could defend.

    Measured on the founder's corpus, nehby spends 69% of short-stay income on cleaning,
    linen, furnishings and utilities. That is not a marginal call."""
    income = Decimal(str(income or 0))
    if income <= 0:
        return (None, None, "no property income to measure services against")
    served = sum(Decimal(str(v)) for k, v in (costs or {}).items() if is_service_cost(k))
    ratio = (served / income).quantize(Decimal("0.0001"))
    if ratio >= SIGNIFICANT_ABOVE:
        return ("significant", ratio,
                "IAS 40.12 — %.1f%% of property income is spent servicing the occupier; "
                "the entity is operating a business from the building (owner-managed "
                "hotel) rather than holding an investment" % (ratio * 100))
    if ratio <= INSIGNIFICANT_BELOW:
        return ("insignificant", ratio,
                "IAS 40.11 — %.1f%% on services; ancillary to the arrangement as a whole"
                % (ratio * 100))
    return (None, ratio,
            "%.1f%% on services falls between the clear cases — IAS 40 draws no line "
            "here and neither will this; the arrangement needs a human view"
            % (ratio * 100))


EXPERTS = [IAS16(), IAS40(), IAS2(), IAS38(), IFRS16()]
# facts needed just to ROUTE (which standard owns it) — checked before anything else.
ROUTING_FACTS = [F.TANGIBLE, F.PURPOSE, F.BENEFIT_PERIOD_MONTHS, F.IS_LEASE]

# recognised account -> IAS 1 statement-of-financial-position presentation (gap 5.1:
# presentation is its OWN layer, owned by IAS 1, composed with the recognising standard).
_PRESENTATION = {
    "PPE": ("non-current asset — property, plant and equipment", "IAS 1.66 / 54(a)"),
    "Investment property": ("non-current asset — investment property", "IAS 1.66 / 54(b)"),
    "Right-of-use asset": ("non-current asset — right-of-use assets", "IAS 1.66 / IFRS 16.47"),
    "Inventories": ("current asset — inventories", "IAS 1.66(a) / 54(g)"),
    "Intangible assets": ("non-current asset — intangible assets", "IAS 1.66 / 54(c)"),
}


def reason(fb, policy=None, material=True):
    """Deterministic reasoning result: status + participants + rejections (negative reasoning)
    + missing facts + recognition/measurement decisions. Never guesses; HALTs when material
    facts are missing or the scope is genuinely ambiguous."""
    policy = policy or Policy()
    r = {"status": "OK", "participants": [], "rejections": [], "missing": [], "decisions": [], "ask": ""}

    missing_routing = [k.value for k in ROUTING_FACTS if not fb.has(k)]   # 1. can we route at all?
    if missing_routing and material:
        r.update(status="HALT", missing=missing_routing,
                 ask="cannot determine which IFRS standard owns this without: " + ", ".join(missing_routing))
        return r

    participants = [e for e in EXPERTS if e.owns(fb)]                     # 2. scope router + negative reasoning
    r["rejections"] = [(e.code, e.why_not(fb)) for e in EXPERTS if e not in participants]

    if len(participants) > 1:
        r.update(status="CONFLICT", participants=[e.code for e in participants],
                 ask="scope conflict — more than one standard claims this; human review")
        return r
    if not participants:                                                 # 3a. no asset/lease -> expensed
        r["decisions"] = [{"layer": "recognition", "standard": "—", "effect": "EXPENSE", "account": "Expense",
                           "paragraph": "Conceptual Framework 4.68 / IAS 1.27",
                           "narrative": "no asset or lease recognised (consumed / <=12m / no control) -> expense"},
                          {"layer": "presentation", "standard": "IAS 1", "paragraph": "IAS 1.99/103",
                           "narrative": "profit or loss — analysed by function (cost of sales method)"}]
        return r

    owner = participants[0]
    r["participants"] = [owner.code]
    missing = [k.value for k in owner.required_facts() if not fb.has(k)]  # 3b. facts to MEASURE?
    if missing and material:
        r.update(status="HALT", missing=missing,
                 ask="%s needs these facts to measure: %s" % (owner.code, ", ".join(missing)))
        return r

    rec = owner.recognise(fb, policy); rec["standard"] = owner.code       # 4. the decision SET:
    r["decisions"] = [rec]                                                #    recognition + measurement
    meas = owner.measure(fb, policy)                                      #    + presentation + disclosure
    if meas:                                                              #    (accounting is LAYERED)
        meas["standard"] = owner.code
        r["decisions"].append(meas)
    pres = _PRESENTATION.get(rec.get("account"))
    if pres:
        r["decisions"].append({"layer": "presentation", "standard": "IAS 1",
                               "paragraph": pres[1], "narrative": pres[0]})
    disc = owner.disclose(fb, policy)
    if disc:
        r["decisions"].append(disc)
    return r


def facts_from_profile(profile, item_text, amount):
    """Adapter: current vendor profile + item -> economic-substance facts. A DETERMINISTIC
    stand-in for the LLM Parsing Clerk (which will populate the FactBase with confidence and
    null-on-uncertain). Shows the existing pipeline plugging into the kernel."""
    fb = FactBase()
    # same null-vs-missing trap as _derive: an explicit None is normal vendor data
    bt = " ".join([profile.get("business_type") or "",
                   " ".join(profile.get("sells") or [])]).lower()
    it = (item_text or "").lower()
    tangible = (any(w in bt for w in ("hardware", "equipment", "furniture", "computer", "electronics", "manufactur"))
                or any(w in it for w in ("laptop", "macbook", "monitor", "printer", "server rack", "desk", "chair", "machine")))
    fb.put(F.TANGIBLE, bool(tangible), source="clerk", confidence=0.9)
    fb.put(F.CONTROL_OBTAINED, bool(tangible), source="clerk", confidence=0.8)   # owned goods -> control; SaaS -> no control
    fb.put(F.IS_LEASE, False, source="clerk")
    fb.put(F.PURPOSE, "own_use" if tangible else "service", source="clerk", confidence=0.7)
    fb.put(F.BENEFIT_PERIOD_MONTHS, 36 if tangible else 1, source="clerk", confidence=0.6)
    fb.put(F.CONSIDERATION, Decimal(str(amount)), source="bank_feed")
    return fb


# ── The Parsing Clerk (renovation gap 1) — the "eyes", layered so the LLM is the last resort ──
_GOODS = ("hardware", "equipment", "furniture", "computer", "electronics", "manufactur",
          "appliance", "machinery", "vehicle", "tool", "device")
_HARDWARE_ITEM = ("laptop", "macbook", "monitor", "printer", "server rack", "desk", "chair",
                  "machine", "vehicle", "van", "equipment", "furniture", "handset")
_PROPERTY = ("building", "property", "land", "office block", "premises", "warehouse", "unit")
_SERVICE = ("hosting", "cloud", "subscription", "saas", "software", " api", "consulting",
            "advertis", "insurance", "service", "licence", "license", "platform",
            # deriver fusion phase 1: vocabulary the shadow run showed we were missing —
            "365", "workspace", "courier", "delivery", "postage", "freight", "logistics",
            "campaign", "marketing", "agency", "accounting", "analytics", "telecom", "email")


BOUND = chr(92) + "b"      # a regex word boundary, built from chr() so no
                           # quoting layer between here and the file can eat it


def _has(text, words):
    """Whole-word match. The tuples below are read WITH WORD BOUNDARIES, not as substrings.

    `"unit" in "lenovo united kingdom"` is True, and that one substring sent every Lenovo
    purchase down the PROPERTY branch: a 480-month (40-year) benefit period, and PURPOSE
    deliberately not derived — so IAS16.owns() answered False for a missing fact and the
    laptop was expensed. `"land"` matched "Ireland", `"van"` matched "advance", `"api"`
    matched "capital".

    The original author knew: several entries carry a leading space (" land", " van",
    " api") as a hand-rolled left boundary. That fixes the left side only, misses the
    right, and silently fails for the first word in a string. A real boundary on both
    sides makes the hack unnecessary, so the spaces are gone from the tuples above.

    Multi-word entries ("office block", "server rack") still work — the boundary wraps
    the whole phrase."""
    return any(re.search(BOUND + re.escape(w) + BOUND, text) for w in words)


#: words that make a goods word about PHYSICAL things - "tool" and "device" are just as
#: often software ("design tool", "device management")
_AMBIGUOUS_GOODS = ("tool", "device")
_DIGITAL = ("software", "saas", "subscription", "design", "digital", "online", "app", "cloud",
            "licence", "license", "platform", "web", "collaboration")


def _digital_tool(text, item):
    """IAS 16.6 needs PHYSICAL SUBSTANCE. A profile whose only goods word is an ambiguous
    one ("design tool" - Figma) and which otherwise describes software is not equipment.
    Before this, the word "tool" made every Figma subscription a 36-month tangible asset
    and the kernel capitalised it at all four Pro Test 3 companies."""
    firm = [w for w in _GOODS if w not in _AMBIGUOUS_GOODS]
    if _has(text, firm) or _has(item, _HARDWARE_ITEM):
        return False
    return _has(text, _AMBIGUOUS_GOODS) and _has(text, _DIGITAL)


class ParsingClerk:
    """raw text + vendor profile (+ optional parsed document) -> economic-substance FactBase.

      1. DERIVE deterministically from the vendor library/essence   (free — the routine ~90%)
      2. DOCUMENT facts (authoritative) from a parsed invoice/contract if present
      3. DeepSeek ONLY for routing facts still missing, NULL-ON-UNCERTAIN (never guess)

    Reuses the existing DeepSeek client (not a second AI). Whatever stays null after all three
    layers is left ABSENT, so the kernel halts and asks rather than inventing a fact."""

    def __init__(self, client=None):
        self.client = client
        self.deepseek_calls = 0

    def extract(self, bank_desc, profile, amount, document=None, use_llm=True):
        fb = FactBase()
        self._derive(fb, bank_desc, profile or {}, amount)
        if document:
            self._apply_document(fb, document)
        if use_llm:                       # withheld for screened/injected input
            self._residual(fb, bank_desc, profile or {})
        return fb

    def _coerce(self, key, v):
        try:
            if key in (F.BENEFIT_PERIOD_MONTHS, F.CONTRACT_TERM_MONTHS):
                return int(v)
            if key in (F.DISCOUNT_RATE, F.CONSIDERATION, F.PAYMENT_PER_MONTH):
                return Decimal(str(v))
            if key in (F.TANGIBLE, F.CONTROL_OBTAINED, F.IS_LEASE, F.OBLIGATION_CREATED,
                       F.PERFORMANCE_OBLIGATION, F.RISK_REWARD_TRANSFER):
                return v if isinstance(v, bool) else str(v).strip().lower() in ("true", "1", "yes")
            return v
        except Exception:
            return v

    def _derive(self, fb, desc, profile, amount):
        # `.get(k, "")` returns the DEFAULT only when the key is missing. A profile that
        # carries an explicit business_type=None — which the library and the enricher both
        # produce — returns None, and "str" + None raises TypeError, killing the whole
        # statement ingest. A vendor record with a null field is normal data, not a fault,
        # so read it as absent rather than trusting the default to cover it.
        text = " ".join([desc or "",
                         profile.get("business_type") or "",
                         " ".join(profile.get("sells") or [])]).lower()
        it = (desc or "").lower()
        fb.put(F.CONSIDERATION, Decimal(str(amount)), source="bank_feed")
        fb.put(F.IS_LEASE, False, source="derived", confidence=0.8)          # a purchase unless a document says otherwise
        if _has(it, _PROPERTY):
            fb.put(F.TANGIBLE, True, source="derived", confidence=0.9)
            fb.put(F.CONTROL_OBTAINED, True, source="derived", confidence=0.7)
            fb.put(F.BENEFIT_PERIOD_MONTHS, 480, source="derived", confidence=0.5)
            # PURPOSE deliberately NOT derived: own-use vs rental vs resale is unknowable from the string
        elif (_has(text, _GOODS) or _has(it, _HARDWARE_ITEM)) and not _digital_tool(text, it):
            fb.put(F.TANGIBLE, True, source="derived", confidence=0.9)
            fb.put(F.CONTROL_OBTAINED, True, source="derived", confidence=0.85)
            fb.put(F.PURPOSE, "own_use", source="derived", confidence=0.75)
            fb.put(F.BENEFIT_PERIOD_MONTHS, 36, source="derived", confidence=0.6)
        elif _has(text, _SERVICE) or _digital_tool(text, it):
            fb.put(F.TANGIBLE, False, source="derived", confidence=0.9)
            fb.put(F.CONTROL_OBTAINED, False, source="derived", confidence=0.8)   # SaaS = service, no control (IFRIC)
            fb.put(F.PURPOSE, "service", source="derived", confidence=0.85)
            fb.put(F.BENEFIT_PERIOD_MONTHS, 1, source="derived", confidence=0.8)
        # else: routing facts left missing -> residual (DeepSeek) or halt

    def _apply_document(self, fb, doc):
        src = doc.get("_source", "invoice.pdf")
        for key in F:
            if key.value in doc and doc[key.value] is not None:
                fb.put(key, self._coerce(key, doc[key.value]), source=src, confidence=0.99)

    def _residual(self, fb, desc, profile):
        missing = [k for k in ROUTING_FACTS if not fb.has(k)]
        if not missing or self.client is None:
            return
        # A PERSON'S NAME NEVER LEAVES THE MACHINE — third rung to need telling.
        #
        # looks_personal() was written for the enricher, then the semantic rung walked
        # around it, then cost_classifier's refiner walked around it, and this one did
        # too. Verified live: extract("MISS D WU", ...) put the name in a prompt and
        # sent it. The rule keeps being enforced one rung at a time while each new rung
        # is written as though the guard applies itself.
        #
        # Nothing is lost by refusing. The kernel HALTS on missing facts by design, and
        # a person's name cannot establish purpose or is_lease anyway — the model would
        # be guessing at substance from a name, which is exactly what it must not do.
        from ..mesh.vendor_mind import looks_personal
        if looks_personal(desc):
            return
        keys = [k.value for k in missing]
        system = ("You extract economic-substance facts for accounting. STRICT JSON only. "
                  "Use null for any value the text does not make clear. NEVER infer the accounting treatment.")
        user = ('Transaction: "%s" (vendor: %s, %s).\nExtract ONLY these keys, null if unclear: %s.\n'
                'purpose is one of own_use|rental|capital_appreciation|resale|construction|service. '
                'is_lease is true only for a contract to use an identified asset for a period.\nReturn JSON.'
                % (desc, profile.get("canonical_name", "?"), profile.get("business_type", "?"), ", ".join(keys)))
        try:
            self.deepseek_calls += 1
            r = self.client.chat_json(system, user, 120)
        except Exception:
            return
        for k in missing:
            v = r.get(k.value) if isinstance(r, dict) else None
            if v is not None:
                fb.put(k, self._coerce(k, v), source="deepseek", confidence=0.7)


# ── The bridge (gap 2): a kernel decision -> a balanced AccountingEvent -> posted ──────────
@dataclass
class AccountingEvent:
    date: str
    standard: str
    paragraph: str
    narrative: str
    lines: list = field(default_factory=list)          # [(account, Decimal, "dr"|"cr")]


def to_event(result, facts, date, credit_account="Bank", expense_account="Administration"):
    """Turn a kernel reason() result into a balanced AccountingEvent. The kernel supplies the
    DEBIT side (which asset/expense + measured amount + standard + paragraph); the CREDIT side
    (Bank now, or Trade payables if invoiced) is supplied by the caller = the subledger.
    Returns None if the kernel HALTed — no posting is made on missing facts."""
    if result.get("status") != "OK":
        return None
    rec = next((d for d in result["decisions"] if d.get("layer") == "recognition"), None)
    if rec is None:
        return None
    amount = facts.get(F.CONSIDERATION)
    debit = rec["account"] if rec["effect"] == "CAPITALISE" else expense_account
    return AccountingEvent(date=date, standard=rec.get("standard", "—"),
                           paragraph=rec.get("paragraph", ""), narrative=rec.get("narrative", ""),
                           lines=[(debit, amount, "dr"), (credit_account, amount, "cr")])


def post_event(ledger, event):
    """Post an AccountingEvent to the double-entry ledger (which enforces Dr == Cr)."""
    ledger.post(event.date, "[%s %s] %s" % (event.standard, event.paragraph, event.narrative[:44]),
                *event.lines)
    return event
