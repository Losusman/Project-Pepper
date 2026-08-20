"""THE DOMAIN CONTRACT — what every accounting domain owes the engine.

WHY THIS EXISTS

Five domains were added in one month: transfers, mortgages, leases, disposals and the
movement notes. Each of them owed the same five things — the GL lines it posts to, an
invariant tying its register to its control, the controls that need a movement note, a
check that what it expects actually arrived, and a mapping from its decision routes to
movement types.

Every one of them shipped missing at least one. Two carried docstrings claiming an
invariant that was never wired. That was not carelessness; it is what happens when a
five-point checklist lives in somebody's head instead of in a type. The audit found them
one at a time, after the fact, by reading code and running proofs.

So the checklist becomes an object. A domain that forgets its roll-up is now visible
because a method is missing, not because a reviewer remembered to look — and
`missing_obligations()` prints exactly what has not been answered.

WHAT A DOMAIN DOES NOT GET TO DO

It does not post. It returns legs, checks and questions; the engine posts them, inside a
decision, through the chained ledger. That boundary is why every entry in the books can
name the rule that produced it.
"""

CHART = "chart"
INVARIANTS = "invariants"
NOTED = "noted"
ROUTES = "routes"
LIVENESS = "liveness"

# The five obligations, and what each one prevents when answered.
OBLIGATIONS = {
    CHART: "the GL lines this domain posts to — a missing one is a crash mid-run",
    INVARIANTS: "register == control — without it, drift is invisible",
    NOTED: "controls needing a movement note — without it, notes skip real balances",
    ROUTES: "decision route -> movement type — without it, notes read UNCLASSIFIED",
    LIVENESS: "what was expected and did NOT arrive — the absence nobody sees",
}


class Domain:
    """One accounting area. Subclasses answer as many obligations as apply.

    Every method has a safe default, because not every domain owes every obligation — a
    presentation-only domain has no register to reconcile. The difference that matters is
    that declining is now EXPLICIT: `waives` names the obligations this domain genuinely
    does not have, and anything neither answered nor waived is reported as missing."""

    name = "unnamed"
    waives = ()

    def chart(self):
        """{account: family} this domain needs in the chart of accounts."""
        return {}

    def invariants(self, ctx):
        """[(label, ok, detail)] — its register against its control. Never plugs."""
        return []

    def noted(self, ctx):
        """Control accounts that deserve an opening->movements->closing note."""
        return ()

    def routes(self):
        """{decision_route: movement_type} for the T-account classifier."""
        return {}

    def liveness(self, ctx, period_start, period_end):
        """[(label, ok, detail)] — what this domain EXPECTED in the period and did not
        see. Absence is the failure mode this codebase keeps meeting; a domain with
        schedules owes an answer here."""
        return []

    # ---- introspection ----
    def answered(self):
        """Which obligations this subclass actually overrides."""
        out = set()
        for ob in OBLIGATIONS:
            mine = getattr(type(self), ob, None)
            base = getattr(Domain, ob, None)
            if mine is not None and mine is not base:
                out.add(ob)
        return out

    def missing(self):
        return sorted(set(OBLIGATIONS) - self.answered() - set(self.waives))


class Registry:
    """The domains this engine runs, and the assembly of what they collectively owe.

    The engine asks the registry — never a hardcoded list — for the chart additions, the
    close invariants, the noted accounts, the route map and the liveness sweep. Adding a
    domain therefore wires all five at once, and forgetting one is a reportable state
    rather than a silent gap."""

    def __init__(self, domains=()):
        self.domains = list(domains)

    def add(self, domain):
        self.domains.append(domain)
        return domain

    def chart(self):
        out = {}
        for d in self.domains:
            out.update(d.chart())
        return out

    def invariants(self, ctx):
        out = []
        for d in self.domains:
            for label, ok, detail in d.invariants(ctx):
                out.append(("%s: %s" % (d.name, label), ok, detail))
        return out

    def noted(self, ctx):
        seen, out = set(), []
        for d in self.domains:
            for a in d.noted(ctx):
                if a not in seen:
                    seen.add(a)
                    out.append(a)
        return out

    def routes(self):
        out = {}
        for d in self.domains:
            out.update(d.routes())
        return out

    def liveness(self, ctx, start, end):
        out = []
        for d in self.domains:
            for label, ok, detail in d.liveness(ctx, start, end):
                out.append(("%s: %s" % (d.name, label), ok, detail))
        return out

    def missing_obligations(self):
        """{domain: [unanswered]} — the table the audit had to reconstruct by hand.

        This is the whole point. It reads the same information the audit spent a morning
        proving, from the code, in a millisecond, before anything ships."""
        return {d.name: d.missing() for d in self.domains if d.missing()}
