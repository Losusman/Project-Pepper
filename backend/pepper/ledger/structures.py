"""THE STRUCTURE LIBRARY — a starting chart per kind of business.

WHY A LIBRARY AND NOT A MODEL

The first plan for onboarding was a local model that reads example charts and proposes one
for a new company. The founder's call was that this is overkill for v1, and it is the
better architecture as well as the cheaper one:

    a template is inspectable, diffable, versionable, and identical for every customer
    who picks it. An inference is none of those, and it has to be audited every time.

A consulting company's chart is a consulting company's chart. The genuinely variable part
is which of THIS customer's account names correspond to the template's — and that is a
matching problem the setup screen's keyword mapper already handles, with the founder
accepting the result. Recognition assisted, treatment authored: the same split that makes
the role deck safe.

WHAT A STRUCTURE IS

    accounts    the chart lines this kind of business needs beyond the base chart
    postings    which of them the engine's events post to (chart.py schema, exactly)
    statement   the presentation tree the Financial Statements screen draws

`accounts` + `postings` ARE a `chart.json`. Accepting a template writes the entity's chart
through the same code path as any other chart, rather than being a second path that drifts.

WHAT THE VALIDATOR IS FOR, AND HOW IT WAS EARNED

The first hand-written structure referenced three accounts that do not exist — `ROU assets`,
`ROU accumulated depreciation`, `Loans (non-current)` — and nothing noticed, because a
statement tree is just JSON until something checks it. On the setup screen those captions
would have rendered with no balance behind them and totalled to a number quietly missing
three lines.

So a structure does not ship unless it validates: every account it presents exists in the
chart it produces, every posting override names a real event and a real account, and every
account it declares carries a real type. `validate_all()` is asserted over the whole
library in the test suite, which is what stops a broken template reaching a customer.
"""
import json
import os

STRUCTURES_DIR = "structures"
ACCOUNT_TYPES = ("asset", "liability", "equity", "income", "expense")


class Structure(object):
    """One kind of business, as a starting chart and a presentation tree."""

    def __init__(self, raw, path=""):
        self.raw = raw or {}
        self.path = path
        self.id = self.raw.get("id") or os.path.basename(path)[:-5]
        self.name = self.raw.get("name") or self.id
        self.when = self.raw.get("when") or ""
        self.accounts = self.raw.get("accounts") or {}
        self.postings = self.raw.get("postings") or {}
        self.statement = self.raw.get("statement") or {}
        self.notes = self.raw.get("notes") or {}
        self.open_question = self.raw.get("open_question") or ""

    # ---- what the setup screen accepts ---------------------------------
    def as_chart(self):
        """The `chart.json` this template writes. One shape, one code path."""
        return {"accounts": dict(self.accounts), "postings": dict(self.postings)}

    def presented_accounts(self):
        """Every account name the statement tree puts on the face."""
        out = set()

        def walk(node):
            if isinstance(node, list):
                for n in node:
                    walk(n)
            elif isinstance(node, dict):
                for a in node.get("accounts", []) or []:
                    out.add(a)
                walk(node.get("children", []) or [])

        st = self.statement or {}
        walk(st.get("is", []))
        bs = st.get("bs") or {}
        walk(bs.get("left", []))
        walk(bs.get("right", []))
        return out

    # ---- the guard -----------------------------------------------------
    def validate(self, base_coa, event_names):
        """[] when the template is sound. Findings, never mutation."""
        out = []
        for name, meta in self.accounts.items():
            kind = (meta or {}).get("type")
            if kind not in ACCOUNT_TYPES:
                out.append("%s: account %r has type %r (must be one of %s)"
                           % (self.id, name, kind, "/".join(ACCOUNT_TYPES)))

        chart = dict(base_coa)
        chart.update({k: (v or {}).get("type") for k, v in self.accounts.items()})

        # THE ONE THAT CAUGHT THE FIRST TEMPLATE. A caption presenting an account that
        # does not exist renders as an empty line and silently drops out of its total.
        for acct in sorted(self.presented_accounts()):
            if acct not in chart:
                out.append("%s: statement presents %r, which is in no chart" % (self.id, acct))

        for ev, over in self.postings.items():
            if ev not in event_names:
                out.append("%s: postings names %r, which is not an event" % (self.id, ev))
                continue
            if not isinstance(over, dict):
                out.append("%s: postings[%r] must be an object" % (self.id, ev))
                continue
            for side, acct in over.items():
                if side not in ("debit", "credit"):
                    out.append("%s: postings[%r] sets %r — only debit/credit may be set"
                               % (self.id, ev, side))
                elif acct not in chart:
                    out.append("%s: postings[%r].%s names %r, which is in no chart"
                               % (self.id, ev, side, acct))
        return out


def load_all(mind_dir):
    """Every structure in the library, id-ordered. A file that will not parse becomes a
    finding rather than an exception — one bad template must not take the library down."""
    d = os.path.join(mind_dir, STRUCTURES_DIR)
    out, problems = [], []
    if not os.path.isdir(d):
        return out, problems
    for fn in sorted(os.listdir(d)):
        if not fn.endswith(".json"):
            continue
        p = os.path.join(d, fn)
        try:
            with open(p, encoding="utf-8") as fh:
                out.append(Structure(json.load(fh), p))
        except Exception as e:
            problems.append("%s: unreadable (%s)" % (fn, type(e).__name__))
    return out, problems


def validate_all(mind_dir, base_coa, event_names):
    """Every finding across the whole library. Empty is the only shippable state."""
    structures, problems = load_all(mind_dir)
    for s in structures:
        problems.extend(s.validate(base_coa, event_names))
    return problems


def catalogue(mind_dir):
    """[{id, name, when, accounts, presents}] — the picker the setup screen renders."""
    structures, _ = load_all(mind_dir)
    return [{"id": s.id, "name": s.name, "when": s.when,
             "accounts": len(s.accounts), "presents": len(s.presented_accounts()),
             "open_question": s.open_question} for s in structures]
