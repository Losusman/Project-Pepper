"""Moduler — what could this purchase actually BE?

THE QUESTION THE ENGINE HAS BEEN ASKING IS ONE NO MODEL CAN ANSWER

`cost_classifier` asks a model which of five business functions a cost serves. That needs
the entity's own org chart — which team bought it, for what activity — and no amount of
world knowledge supplies it. Thirty items sat unclassified at one company for exactly that
reason, and the corpus proves the harder version of the same point: `DELL UK LTD 4UB0YB`
appears as a £2,065 consumable AND as a £518 fixed asset, same vendor, same narrative,
overlapping prices. Nothing in the bank row separates them.

This module asks a different question, and it is one a model is genuinely good at:

    "What does this shop sell for this amount?"

£54.21 at an Apple Store is a charging cable, a power adapter or a dongle. That is
high-frequency, well-represented world knowledge. £2,400 at the same shop is a laptop.
The identification is the missing evidence — not the accounting.

IT NAMES ITEMS. IT NEVER NAMES A TREATMENT.

The same division `reply_facts` already draws, for the same reason: "the clerk's whole job
is translation... It never names an event, never picks a caption." A language model
deciding capitalise-vs-expense would be a language model doing accounting. So `identify`
returns candidate ITEMS with the two facts IAS 16 actually turns on — how long the thing
lasts, and whether it is a thing in its own right — and `decide` below applies the
standard to those facts deterministically.

DISAGREEMENT IS AN ANSWER

£54 at Apple might be a cable. It might also be a gift card or an AppleCare payment. Where
every plausible candidate implies the same treatment, the treatment is safe. Where they
split, `decide` returns None and the item goes to a person. Taking the first candidate
would replace a threshold guess with a model guess, which is not an improvement.

WHY IT IS CAPPED

Only purchases below `MAX_AMOUNT` come here. Above that the sums justify a human answer,
and the identification gets less reliable precisely as the stakes rise — a £9,000 payment
to Dell could be twenty laptops or one server, and guessing costs more than asking.
"""
import json
import os
import re
from decimal import Decimal

from ..mesh import vendor_mind as vm

ZERO = Decimal("0.00")

#: Purchases at or above this never reach the model — they are asked about instead.
MAX_AMOUNT = Decimal("1000.00")

#: WHAT A CANDIDATE MAY BE, as a closed vocabulary. An `unknown` kind is not a failure to
#: be smoothed over: it stops `decide` concluding anything, which is the correct outcome
#: when the model has not established what it is looking at.
#:
#: `lease` EXISTS BECAUSE ITS ABSENCE PRODUCED A WRONG POSTING.
#:
#: The model identified "vehicle lease monthly payment" correctly and then had to label
#: it from a list with no lease on it, so it chose the nearest thing — `servicing` — and
#: `decide` sent £391 a month to the P&L under IAS 16.12. The identification was right;
#: the vocabulary was too small, and a closed vocabulary missing a real category does not
#: produce "unknown", it produces the nearest wrong answer. That is worse than a gap,
#: because it looks like a decision.
KINDS = (
    "standalone",        # a thing that works on its own: a monitor, a chair, a drill
    "part_replacement",  # a part fitted INTO an existing asset: a gearbox, a boiler,
                         # a lift motor, a roof covering. IAS 16.13 CAPITALISES these
                         # and derecognises what they replaced — the single most
                         # commonly mishandled case, and the reason "it is a component
                         # therefore expense" is the wrong rule.
    "servicing",         # keeping an existing thing working: an MOT, a boiler service,
                         # a battery swap, brake pads. IAS 16.12, expensed as incurred.
    "consumable",        # used up in normal use: paper, toner, screws, tape, gloves
    "accessory",         # serves another thing: a cable, an adapter, a case
    "software_licence",  # a PERPETUAL licence — IAS 38, an intangible asset
    "subscription",      # a recurring digital service billed for the period consumed
    "prepaid_service",   # a multi-period service PAID UP FRONT: a 3-year care plan,
                         # an annual membership. A prepayment, not a cost of the month.
    "stored_value",      # a gift card, an account top-up, a REFUNDABLE deposit. Not a
                         # cost at all — value the entity still holds.
    "lease",             # a recurring payment for the USE of something not owned
    "unknown")

#: Where the worked examples live. Founder-authored, read at call time, never written by
#: the engine — the same contract as `the_mind/events/*.md` and the principle packs. They
#: do two jobs: they steer the model (few-shot), and they are the regression cases the
#: engine's own decisions are scored against.
EXAMPLES_FILE = os.path.join("principles", "ias16", "moduler_examples.json")

SYSTEM = (
    "You identify WHAT WAS BOUGHT from a shop name and an amount. You do no accounting.\n"
    "\n"
    "You are told a merchant and what was paid. List the things that merchant plausibly\n"
    "sells at approximately that price. Judge only what the money could have bought.\n"
    "\n"
    "For each candidate give:\n"
    "  item                 short plain name, e.g. \"USB-C charging cable\"\n"
    "  typical_life_months  how long that thing is normally useful, in months. A cable\n"
    "                       or adapter is usually 12-36; a consumable that is used up is\n"
    "                       0; a laptop or a desk is 36-120.\n"
    "  kind                 EXACTLY one of:\n"
    "     standalone   a thing that works on its own: a laptop, a desk, a monitor\n"
    "     part_replacement  a major component fitted INTO an existing machine or\n"
    "                  building, REPLACING what was there: a gearbox or engine fitted to\n"
    "                  a van, a replacement boiler, a lift motor, a new roof covering.\n"
    "                  Use this when a component is replaced, not merely serviced.\n"
    "     servicing    keeping an existing thing working WITHOUT replacing a major\n"
    "                  component: an MOT, a boiler service, brake pads, a battery swap,\n"
    "                  a repair, an annual inspection\n"
    "     consumable   used up in normal use: paper, toner, screws, tape, gloves\n"
    "     accessory    something that serves another thing: a cable, an adapter, a case\n"
    "     software_licence  a PERPETUAL software licence bought outright\n"
    "     subscription a digital service billed for the period just used\n"
    "     prepaid_service   a multi-period service PAID UP FRONT: a three-year care\n"
    "                  plan, an annual membership, an extended warranty\n"
    "     stored_value a gift card, an account top-up, or a REFUNDABLE deposit — value\n"
    "                  the payer still holds, not something consumed\n"
    "     lease        a recurring payment for the USE of something the payer does not\n"
    "                  own: a vehicle lease or hire, equipment rental, a rack or suite\n"
    "                  rental, a hire agreement. Use this whenever the payment is for\n"
    "                  ongoing use rather than for buying or repairing a thing.\n"
    "     unknown      you cannot tell what this could be\n"
    "\n"
    "RULES\n"
    "1. NEVER say whether it should be capitalised or expensed. That is not your job and\n"
    "   an answer about it will be discarded.\n"
    "2. List every plausible candidate, not just the likeliest. If the amount could buy\n"
    "   very different things, say so by listing them — that disagreement is useful.\n"
    "3. If the merchant is unfamiliar or the amount tells you nothing, return one\n"
    "   candidate of kind \"unknown\". Do not invent a product.\n"
    "\n"
    "Reply with JSON only: {\"candidates\": [{\"item\": str, \"typical_life_months\": int,\n"
    "\"kind\": str}]}"
)


class Cache:
    """vendor+price -> candidates, on disk.

    Its own store rather than a borrowed one. The pricing catalogue and the function
    cache both look superficially like key/value maps and neither is — `match` takes an
    amount and a tolerance, `put` takes a vendor and a list of plans — so reusing either
    would have meant bending a structure that already answers a different question.

    An identification is a fact about a SHOP AND A PRICE, not about a transaction, so it
    is reusable across companies and across months: the second `APPLE STORE £54` costs
    nothing, for ever."""

    def __init__(self, path):
        self.path, self.rows = path, {}
        try:
            with open(path, encoding="utf-8") as fh:
                saved = json.load(fh)
            if isinstance(saved, dict):
                self.rows = saved
        except (OSError, ValueError):
            pass

    def get(self, key):
        return self.rows.get(key)

    def put(self, key, value):
        self.rows[key] = value
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(self.rows, fh, indent=1)
            os.replace(tmp, self.path)
        except OSError:
            pass          # a cache that cannot write is slow, never wrong


#: A LEASE THE NARRATIVE ITSELF NAMES.
#:
#: `decide` can only see a lease if `identify` ran, and `identify` runs only below
#: MAX_AMOUNT. So `DD GPU RACK LEASE SCHEDULE 1` at £16,237.95 — a statement line with the
#: word LEASE printed in it — never reached the lease path at all and parked as an
#: unidentifiable mystery, while a £34 water cooler rental was routed correctly. The cap
#: exists to bound MODEL CALLS; it was never meant to bound comprehension, and a lease is
#: a lease at any size. The large ones matter more: those are the ones that keep a
#: material right-of-use asset and liability off the balance sheet.
#:
#: Words only, no model, no cost. `hire purchase` is deliberately absent — that is a
#: financing arrangement to BUY, not a lease, and it takes a different treatment.
LEASE_PAT = re.compile(
    r"\blease\b|\bleasing\b|\bleased\b|\brental\b|\brent\b|\bhire\b(?!\s*purchase)", re.I)


def names_a_lease(text):
    """-> True when the statement line itself says this is a payment for USE.

    Deliberately a word test rather than a judgement. It does not decide the treatment —
    IFRS 16.5 turns on the term, which no narrative carries — it decides only that the
    right QUESTION is 'how long is the agreement', and that question can be asked at any
    amount without asking a model anything."""
    return bool(LEASE_PAT.search(str(text or "")))


def _examples(mind_dir):
    """Founder-authored worked examples, or []. A malformed file is EMPTY and loud-free:
    the module still works, it simply stops being steered — which is better than an
    exception on every purchase because somebody left a trailing comma."""
    path = os.path.join(mind_dir, EXAMPLES_FILE)
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return []
    rows = data.get("examples") if isinstance(data, dict) else data
    return rows if isinstance(rows, list) else []


def _prompt_examples(rows, limit=8):
    """The examples as few-shot text. Only the identification half is shown — the
    expected TREATMENT is deliberately withheld from the model, so the examples cannot
    teach it to answer the question it is forbidden to answer."""
    out = []
    for r in rows[:limit]:
        cands = [c for c in (r.get("candidates") or []) if c.get("item")]
        if not r.get("vendor") or not cands:
            continue
        out.append('%s, %s -> %s' % (
            r["vendor"], r.get("amount", "?"),
            json.dumps({"candidates": [{"item": c["item"],
                                        "typical_life_months": c.get("typical_life_months", 0),
                                        "kind": c.get("kind", "unknown")} for c in cands]})))
    return "\n".join(out)


def _clean(candidates):
    """Whitelist what came back. A kind outside the closed vocabulary becomes `unknown`
    rather than being passed on — an unrecognised kind is not a classification, and
    letting it through would put a word nobody declared into a recognition decision."""
    out = []
    for c in candidates or []:
        if not isinstance(c, dict) or not c.get("item"):
            continue
        kind = str(c.get("kind") or "unknown").strip().lower()
        try:
            life = int(c.get("typical_life_months") or 0)
        except (TypeError, ValueError):
            life = 0
        out.append({"item": str(c["item"])[:80],
                    "typical_life_months": max(0, min(life, 600)),
                    "kind": kind if kind in KINDS else "unknown"})
    return out


def identify(vendor, amount, narrative, client, mind_dir="", cache=None):
    """-> {candidates, source} — what this purchase plausibly WAS. Never a treatment.

    `cache` is any object with get/put on a string key. An identification is a fact about
    a shop and a price, not about this transaction, so the second identical row costs
    nothing. Without it this is one API call per row for ever, which is how a corpus run
    turns into an overnight job."""
    amt = Decimal(str(amount or 0))
    if amt <= ZERO or amt >= MAX_AMOUNT:
        return {"candidates": [], "source": "out-of-scope"}
    # A PERSON IS NOT A SHOP. The name never leaves the machine, here as everywhere.
    if vm.looks_personal(narrative or "") or vm.looks_personal(vendor or ""):
        return {"candidates": [], "source": "person"}
    if not vendor:
        return {"candidates": [], "source": "no-vendor"}

    key = "moduler:%s:%d" % (re.sub(r"\s+", " ", vendor.strip().lower()), int(amt))
    if cache is not None:
        hit = cache.get(key)
        if hit and hit.get("candidates"):
            return {"candidates": _clean(hit["candidates"]), "source": "cache"}
    if client is None:
        return {"candidates": [], "source": "no-client"}

    shots = _prompt_examples(_examples(mind_dir)) if mind_dir else ""
    user = (("EXAMPLES\n%s\n\n" % shots) if shots else "") + \
           ("MERCHANT: %s\nAMOUNT PAID: %s\nSTATEMENT LINE: %s"
            % (vendor, amt, str(narrative or "")[:120]))
    try:
        out = client.chat_json(SYSTEM, user, 400)
    except Exception as exc:
        # A DEAD SERVICE IS NOT AN EMPTY SHOP. Distinguished so the caller can retry
        # rather than record "nothing plausible" as though the question was answered.
        return {"candidates": [], "source": "error", "why": type(exc).__name__}
    cands = _clean((out or {}).get("candidates"))
    if cands and cache is not None:
        cache.put(key, {"candidates": cands})
    return {"candidates": cands, "source": "model"}


def decide(candidates):
    """-> (treatment, why). 'capitalise' | 'expense' | None.

    THE ENGINE'S HALF. IAS 16.7 recognises an item of property, plant and equipment when
    future economic benefits are probable and cost is measurable; 16.6 defines PPE as
    held for use over MORE THAN ONE PERIOD. So the two facts that decide it are how long
    the thing lasts and whether it is a thing at all:

        servicing    IAS 16.12 — day-to-day servicing is expensed as incurred. NOTE this
                     is the rule, not "it is a component". 16.13 CAPITALISES a replacement
                     part that meets the recognition criteria, derecognising the old one:
                     a replacement engine in a van is an asset, a laptop battery swap is
                     servicing. Encoding it as "component -> expense" would misfire on
                     every substantial part replacement.
        consumable   used up in use; no benefit beyond the period
        software     not tangible; IAS 38's question, not this one
        life <= 12   16.6 — not held for use over more than one period
        standalone   with a life over twelve months, this is PPE

    None where the candidates DISAGREE. £54 at Apple is a cable or a gift card, and those
    are not the same answer — so a person is asked instead of the engine choosing the
    first row of a list."""
    cands = _clean(candidates)
    if not cands:
        return None, "nothing plausible identified"
    if any(c["kind"] == "unknown" for c in cands):
        return None, "at least one candidate could not be identified"

    verdicts = set()
    for c in cands:
        if c["kind"] == "servicing":
            verdicts.add(("expense", "IAS 16.12 — day-to-day servicing"))
        elif c["kind"] == "consumable":
            verdicts.add(("expense", "consumed in use; no benefit beyond the period"))
        elif c["kind"] == "part_replacement":
            # IAS 16.13 — THE RULE THAT LOOKS LIKE ITS OPPOSITE.
            #
            # A replacement part is CAPITALISED when it meets the recognition criteria,
            # and the carrying amount of what it replaced is derecognised. A gearbox
            # fitted to a van, a replacement boiler, a lift motor, a new roof covering:
            # all assets, none of them servicing. The tempting rule — "it is a component
            # of something we already own, so it is a repair" — gets every one of these
            # wrong, and they are the largest amounts in the small-item population.
            #
            # 16.12 is the counterpart, not the contradiction: DAY-TO-DAY servicing is
            # expensed. The line is whether a major component was REPLACED.
            verdicts.add(("capitalise", "IAS 16.13 — replacement of a major part; the "
                                        "part replaced is derecognised"))
        elif c["kind"] == "software_licence":
            # IAS 38.8/21 — a perpetual licence bought outright is an identifiable
            # non-monetary asset without physical substance. Not IAS 16, and not a cost
            # of the month it was paid in.
            verdicts.add(("intangible", "IAS 38.21 — perpetual licence, an intangible "
                                        "asset"))
        elif c["kind"] == "subscription":
            verdicts.add(("expense", "a service billed for the period just used"))
        elif c["kind"] == "prepaid_service":
            # IAS 1.27 accrual — paid up front for a service spanning future periods, so
            # it is an asset until consumed. Note the contrast the examples draw with
            # `software_licence`: a PERPETUAL Office licence is an intangible, an ANNUAL
            # Microsoft 365 subscription paid up front is a prepayment. Same vendor,
            # same price, different substance.
            verdicts.add(("prepayment", "IAS 1.27 — paid in advance for a service "
                                        "spanning future periods"))
        elif c["kind"] == "stored_value":
            # NOT A COST AT ALL. A gift card, an account top-up and a refundable deposit
            # are value the entity still holds — an asset, and expensing them would
            # report a cost for money that has not been spent on anything yet.
            verdicts.add(("asset", "value still held — a gift card, top-up or refundable "
                                   "deposit is not an expense"))
        elif c["kind"] == "lease":
            # NOT MODULER'S DECISION, AND NOT AN EXPENSE EITHER.
            #
            # IFRS 16.22 recognises a right-of-use asset and a lease liability at
            # commencement; each payment is then principal against that liability plus
            # interest (16.36/37), with the asset depreciating (16.31). Expensing the
            # whole payment keeps a real asset and a real liability off the balance sheet
            # for the life of the agreement.
            #
            # Whether 16.5 exempts it turns on the TERM and whether the underlying asset
            # is low-value, and neither is in a bank narrative — a £34 water cooler
            # rental and a £391 vehicle lease look identical here and land on opposite
            # sides of that test. So this returns nothing and the lease flow asks for the
            # term, exactly as it does for a lease found any other way.
            verdicts.add((None, "IFRS 16 — a payment for use, not a purchase; the term "
                                "decides 16.5 exemption and no statement line carries it"))
        elif c["kind"] == "accessory":
            # AN ACCESSORY IS NOT AN ASSET IN ITS OWN RIGHT.
            #
            # This rule was missing and the worked examples caught it on the first run: a
            # £54 Apple charging cable has a three-year life, so it fell through to
            # "life > 12 months -> capitalise" and became PPE. It also broke the Dell
            # £88 case, where a battery (servicing -> expense) and a charger (accessory
            # -> capitalise) disagreed and sent a trivial item to a person.
            #
            # IAS 16.9 leaves aggregation to judgement, and the judgement below MAX_AMOUNT
            # is that something serving an existing machine — a cable, an adapter, a case,
            # a stand — is not separately recognised. Above that cap nothing reaches this
            # module, so this rule cannot quietly expense a significant accessory.
            verdicts.add(("expense", "IAS 16.9 — serves an existing asset; not "
                                     "separately recognised at this size"))
        elif c["typical_life_months"] <= 12:
            verdicts.add(("expense", "IAS 16.6 — not held for use over more than one period"))
        else:
            verdicts.add(("capitalise", "IAS 16.6/7 — a tangible item held for use over "
                                        "more than one period"))
    treatments = {v[0] for v in verdicts}
    if len(treatments) > 1:
        # `None` is one of the possible treatments (a lease defers to its own flow), so
        # the names are sorted as text — sorting a set containing None raises.
        return None, ("plausible items imply different treatments (%s) — a person decides"
                      % ", ".join(sorted(str(t or "unresolved") for t in treatments)))
    treatment = treatments.pop()
    why = sorted({v[1] for v in verdicts})[0]
    return treatment, why


#: How far above everything a vendor is known to sell a payment must be before the
#: amount itself becomes evidence of several units rather than one.
MULTIPLE_UNITS_FACTOR = Decimal("2.5")


def _vendor_key(vendor):
    return re.sub(r"\s+", " ", str(vendor or "").strip().lower())


def known_prices(vendor, cache=None, mind_dir=""):
    """[(price, candidates)] this vendor is KNOWN to sell at - model-free.

    Two sources, both already on disk: identifications the engine has made before (the
    cache is keyed vendor + amount, and each entry lists what sells AT that amount), and
    the founder's worked examples. Nothing is asked of a model here."""
    v = _vendor_key(vendor)
    if not v:
        return []
    out = []
    if cache is not None:
        for key, val in (getattr(cache, "rows", {}) or {}).items():
            parts = str(key).split(":")
            if len(parts) < 3 or parts[0] != "moduler" or ":".join(parts[1:-1]) != v:
                continue
            cands = _clean((val or {}).get("candidates"))
            if cands and parts[-1].isdigit() and int(parts[-1]) > 0:
                out.append((Decimal(parts[-1]), cands))
    for r in (_examples(mind_dir) if mind_dir else []):
        raw = _vendor_key(r.get("vendor"))
        if v in raw and r.get("amount"):
            cands = _clean(r.get("candidates"))
            if cands:
                out.append((Decimal(str(r["amount"])), cands))
    return out


def price_clue(vendor, amount, cache=None, mind_dir=""):
    """THE PRICE IS EVIDENCE OF QUANTITY. -> clue dict, or None.

    The founder's principle (2026-09-29), meant for the whole engine: our entry point is a
    bank line, and a line says who and how much, never how many. If a vendor is known to
    sell things at about £249 and a payment of £4,980 arrives, the library holding
    nothing at that price is itself a clue - this is probably not ONE item.

    It is a SIGN, not a count. £5,000 at a shop known only for £19 cables may be 263
    cables or two laptops the library has never seen. So the clue decides only where
    either reading gives the same answer:

        the known item is PPE in nature   -> the aggregate is capital either way
                                             (several insignificant items, IAS 16.9, or
                                             one larger asset) - capitalise, and say so
        anything else                     -> no decision; the clue travels with the row
                                             so the question asked names it"""
    amt = Decimal(str(amount or 0))
    known = [(p, c) for p, c in known_prices(vendor, cache, mind_dir) if p > 0]
    if amt <= ZERO or not known:
        return None
    dearest, cands = max(known, key=lambda x: x[0])
    if amt < dearest * MULTIPLE_UNITS_FACTOR:
        return None                       # within the range of one known item
    qty = int((amt / dearest).to_integral_value())
    treatment, _why = decide(cands)
    items = [c["item"] for c in cands][:3]
    note = ("%s is %.1fx the dearest thing %s is known to sell (%s at %s) - read as about "
            "%d units, not one" % (amt, float(amt / dearest), vendor, items[0] if items
                                   else "an item", dearest, qty))
    if treatment == "capitalise":
        return {"quantity": qty, "unit_price": str(dearest), "items": items,
                "treatment": "capitalise",
                "why": "IAS 16.9 - aggregation of individually insignificant items: "
                       + note + "; capital whether several of them or one larger asset"}
    return {"quantity": qty, "unit_price": str(dearest), "items": items,
            "treatment": None, "why": note + "; not decided - several units or something "
                                              "new, so it is asked"}


def assess(vendor, amount, narrative, client, mind_dir="", cache=None):
    """identify + decide, with everything the decision rested on kept for the record.

    A model asserting a fact about the world that goes on to drive a posting has to be as
    auditable as any other rung: what was asked, what came back, and which candidates
    produced the answer."""
    found = identify(vendor, amount, narrative, client, mind_dir=mind_dir, cache=cache)
    treatment, why = decide(found["candidates"])
    return {"treatment": treatment, "why": why, "source": found["source"],
            "candidates": found["candidates"],
            "items": [c["item"] for c in found["candidates"]]}
