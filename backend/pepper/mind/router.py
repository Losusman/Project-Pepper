"""Which standard owns this transaction — decided by what the minds CLAIM.

The router this replaces asked one question: "IAS 16, do you disown this?" For that to
work, IAS 16's scope rule has to enumerate the vocabulary of every other standard —
every intangibles word, every inventory word, every investment-property word — and
that list lags reality permanently. It scored 54.5%, and the failures were not bugs in
any rule:

    13 misroutes were ASK   "Exclusive port-operating right purchased from another
                            company" contains no word on IAS 16's disown list, so
                            IAS 16 shrugged. Nothing was wrong; the enumeration was
                            simply incomplete, as it always will be.

     2 misroutes were worse "hosted on the supplier's SERVERS" fires IAS16.07's
                            `server` trigger, so the PP&E mind actively claimed a SaaS
                            arrangement. A disown list cannot outrun a collision in
                            the recognition list.

Meanwhile the IAS 38 mind answers 31 of those 33 cases correctly on its own. The
ownership knowledge already exists inside the owning standard's triggers. The router
just never asked it.

SO THE QUESTION IS INVERTED. Every mind's deterministic layer runs — microseconds,
offline, no LLM — and the results are read as claims:

    a committed effect   "this question is mine, and here is my answer"
    ASK                  silence, no claim
    NOT_IN_SCOPE         self-veto, explicitly not mine

An EXPENSE claim is still a claim. IAS 38 answering EXPENSE on a hosted service is not
"no asset here, not my problem" — it is "this accounting question is mine and the
answer is expense". Owning the question, not owning an asset.

CONFLICTS ARE RESOLVED BY THE STANDARDS, NOT BY SCORES

The tempting resolution is to compare trigger counts or rule priorities across minds.
That is rejected: IAS16.07 at priority 50 and IAS38.25 at priority 80 are numbers from
two uncalibrated scales, and comparing them is a similarity contest. This project has
been burned by mushy scoring often enough.

The real answer is written in the standards. IAS 16.3 lists its own carve-outs, and
each carve-out names the standard that takes precedence. Those paragraphs ARE a
precedence graph: the specific standard beats the residual one, on the residual
standard's own authority. Every edge below carries its citation.

UNRANKED PAIRS FAIL CLOSED. Two claims with no edge between them return ASK naming
both, because some conflicts are real — an invoice for "server hardware plus software
licences" genuinely spans two standards, and guessing there is worse than asking. The
ASK is richer than the old one: "IAS 16 says CAPITALISE via 16.07, IAS 38 says EXPENSE
via 38.13 — which substance?" is a question a refiner or a person can answer, and the
answer is teachable.
"""

CLAIM = "CLAIM"              # the mind committed to an effect: it owns the question
SILENT = "SILENT"            # ASK — no claim made
VETO = "VETO"                # NOT_IN_SCOPE — explicitly not mine
NEEDS_FACT = "NEEDS_FACT"    # claims the domain but a decisive fact is absent

# Effects that are NOT a claim of ownership.
_NON_CLAIM = {"ASK": SILENT, "NOT_IN_SCOPE": VETO}

# Precedence, cited. (winner, loser): why. Specific standard beats residual standard,
# by the residual standard's own scope paragraph. Add an edge only when a standard's
# text actually says so — an unranked pair is an honest ASK, not a gap to fill with
# an opinion.
EDGES = {
    ("IAS 38", "IAS 16"): "IAS 16.3 / IAS 38.2 — intangible substance is not PP&E",
    ("IAS 2", "IAS 16"): "IAS 16.3 / IAS 2.6 — held for sale in the ordinary course",
    ("IAS 40", "IAS 16"): "IAS 16.5 / IAS 40.9 — held for rentals or capital appreciation",
    ("IFRS 5", "IAS 16"): "IAS 16.3 — classified as held for sale",
    ("IAS 41", "IAS 16"): "IAS 16.3 — biological assets related to agricultural activity",
    ("IFRS 16", "IAS 16"): "IAS 16.3 — right-of-use assets are measured under IFRS 16",
}


class Claim(object):
    """What one mind said about one transaction.

    `status` carries NEEDS_FACT deliberately unused for now: the required-facts layer
    will set it when a mind claims the domain but cannot see a decisive fact
    ("IAS 38 claims this, but the hosting arrangement is not stated"). Building the
    shape now means that layer slots in without re-plumbing every caller."""

    __slots__ = ("standard", "status", "effect", "driver", "citations", "note")

    def __init__(self, standard, status, effect=None, driver=None,
                 citations=None, note=None):
        self.standard = standard
        self.status = status
        self.effect = effect
        self.driver = driver
        self.citations = citations or []
        self.note = note

    def __repr__(self):
        return "Claim(%s %s %s)" % (self.standard, self.status, self.effect or "")

    def as_dict(self):
        return {"standard": self.standard, "status": self.status,
                "effect": self.effect, "driver": self.driver,
                "citations": self.citations, "note": self.note}


def _beats(a, b):
    """Does standard `a` take precedence over `b`? Returns the citation, or None."""
    return EDGES.get((a, b))


def resolve(claims):
    """Pick the owner among committed claims. Returns (owner, why, conflict)."""
    live = [c for c in claims if c.status == CLAIM]
    if not live:
        return None, "no standard claimed this", None
    if len(live) == 1:
        return live[0], "sole claim", None

    # A winner must beat EVERY other claimant on a cited edge. Anything less is
    # unranked, and unranked fails closed.
    for cand in live:
        others = [c for c in live if c is not cand]
        cites = [_beats(cand.standard, o.standard) for o in others]
        if all(cites):
            same = len({c.effect for c in live}) == 1
            why = "; ".join(x for x in cites if x)
            return cand, why, {"claimants": [c.standard for c in live],
                               "same_effect": same, "resolved_by": why}

    return None, "unranked conflict", {
        "claimants": [c.standard for c in live],
        "same_effect": len({c.effect for c in live}) == 1,
        "resolved_by": None}


def route(task_text, minds, *, has_parent_asset=False, cache=None, refiner=None,
          per_standard=None):
    """Run every mind's deterministic layer and let the claims decide the owner.

    `minds` is {standard_name: [Principle, ...]}. Returns a dict carrying the owner's
    verdict AND every claim, so a Decision Record can show why a standard owned a
    posting rather than only what it decided.

    `per_standard` is {std: {"cache": ..., "refiner": ...}} for the live pipeline, where
    each standard keeps its OWN learned cache and its own refiner prompt — IAS 16 asks
    about capital assets, IAS 38 about intangibles, and a shared refiner would answer
    both questions with one standard's vocabulary."""
    from . import principle_memory as pm

    claims = []
    for std, principles in minds.items():
        if not principles:
            continue
        opts = (per_standard or {}).get(std) or {}
        got = pm.decide(task_text, principles,
                        cache=opts.get("cache", cache),
                        refiner=opts.get("refiner", refiner),
                        has_parent_asset=has_parent_asset)
        effect = got.get("effect")
        status = _NON_CLAIM.get(effect, CLAIM)
        # AN ASK THAT NAMES A RULE IS NOT SILENCE. IAS 38 returns ASK with driver
        # IAS38.57 when it recognises development spend and needs the six criteria
        # demonstrated — it knows exactly what the transaction is and is asking for a
        # fact, which is a different thing from having nothing to say.
        #
        # Treating the two alike lost the six-criteria question the moment the router
        # went live: the flag that reaches the founder was keyed on that driver, and a
        # SILENT claim discards it. NEEDS_FACT keeps the driver while still not
        # claiming ownership — the mind cannot own a decision it has not made.
        if status is SILENT and got.get("driver"):
            status = NEEDS_FACT
        claims.append(Claim(std, status, effect=effect, driver=got.get("driver"),
                            citations=got.get("citations") or [],
                            note=got.get("source")))

    owner, why, conflict = resolve(claims)
    out = {"claims": [c.as_dict() for c in claims],
           "conflict": conflict, "resolution": why}
    if owner is None:
        vetoed = [c.standard for c in claims if c.status == VETO]
        out.update({"owner": None, "effect": "ASK", "driver": None, "citations": [],
                    "source": "router/" + ("conflict" if conflict else "no-claim"),
                    "vetoed_by": vetoed})
    else:
        out.update({"owner": owner.standard, "effect": owner.effect,
                    "driver": owner.driver, "citations": owner.citations,
                    "source": "router/" + (owner.note or "deterministic")})
    return out


def needs_fact(routed, standard=None):
    """The claims that recognised the transaction but could not decide it.

    These are the questions worth putting to a human: the mind knows what the thing is
    and is missing one fact. An ASK with no driver is not here, because "I have nothing
    to say" is not a question anyone can answer."""
    return [c for c in routed.get("claims", [])
            if c["status"] == NEEDS_FACT and (standard is None or c["standard"] == standard)]


def explain(routed):
    """One-line audit string for the Decision Record."""
    if not routed.get("owner"):
        heard = ", ".join("%s=%s" % (c["standard"], c["effect"])
                          for c in routed["claims"])
        return "ASK (%s) — heard: %s" % (routed["resolution"], heard)
    line = "%s owns -> %s via %s" % (routed["owner"], routed["effect"],
                                     routed["driver"])
    if routed.get("conflict"):
        line += " [over %s: %s]" % (
            ", ".join(s for s in routed["conflict"]["claimants"]
                      if s != routed["owner"]),
            routed["conflict"]["resolved_by"])
    return line
