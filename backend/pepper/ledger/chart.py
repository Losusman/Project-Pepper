"""THE ENTITY'S OWN CHART — and where its events are allowed to post.

THE PROBLEM THIS SOLVES

The chart of accounts was a 52-entry dict in `pipeline.py`, and every event file posted to
literal account names: "Bank charges", "Tax payable", "Staff costs". The ledger refuses any
account not in the chart, and rightly — that guard is what stops a typo becoming a GL line.

Together those two facts mean the engine can only keep books for a company that agrees to
Pepper's account names. A customer who calls it `Merchant fees` instead of `Bank charges`
gets `PROCESSOR_FEE posts to unknown account` from the linter and every one of those rows
dies. The statement-setup screen could draw them a beautiful chart that the engine could
not post a penny into.

THE JOIN KEY IS THE EVENT, AND THE ARCHETYPE IS THE GROUPING

The first design keyed overrides on the ARCHETYPE, which breaks immediately: a tax
settlement, a supplier payment and a card bill are all SETTLE_LIABILITY and all settle
DIFFERENT liabilities. The event is already the precise thing — one event, one posting pair
— so it is the key. The archetype rides along as the label that makes a screenful of
twenty-seven events legible as ten ideas, which is what a founder without a finance team
actually needs to see.

    event file      AUTHORED   what PROCESSOR_FEE does, and its default accounts
    entity chart    PER-TENANT which of MY accounts it does it to
    archetype       LABEL      "this is a bank cost", for grouping and for the clerk

An entity may rename the accounts. It may NEVER change what an event means: nothing here
can move PROCESSOR_FEE out of BANK_COST, or alter a posting's direction. Renaming is
bookkeeping; re-classifying is accounting, and accounting stays authored.

WHERE THE FILE LIVES, AND WHY NOT IN the_mind

`chart.json` sits in the ENTITY ROOT beside `pepper.config.json`, not in `the_mind/`. The
audit found per-entity state (subledger, prepayment book, temporal register) sitting in the
shared knowledge directory, where a fresh company inherits another company's balances. A
chart of accounts is the most per-entity thing there is. Putting it in `the_mind` would
repeat a mistake we have already paid for once.

    {
      "accounts": {
        "Merchant fees": {"type": "expense", "code": "5400",
                          "caption": "Administrative expenses"}
      },
      "postings": {
        "PROCESSOR_FEE": {"debit": "Merchant fees"}
      }
    }

Both blocks are optional and partial. `postings` may override one side and leave the other,
because renaming the expense account should not make you restate which bank it came out of.

FAILURE IS LOUD

An override naming an account that is not in the chart is a REFUSAL, reported through the
same lint the events use — never a silent fall-back to the default. A chart that quietly
ignores half its own overrides is the absence-as-success bug wearing a new hat: the screen
would show the mapping, the books would use something else, and nothing would say so.
"""
import json
import os

CHART_FILE = "chart.json"
SIDES = ("debit", "credit")


class EntityChart(object):
    """One tenant's account names and posting targets. Empty is a legal state — with no
    chart.json the engine behaves exactly as it did before, which is what lets this be
    added without a flag day."""

    def __init__(self, accounts=None, postings=None, path=None):
        self.accounts = dict(accounts or {})
        self.postings = dict(postings or {})
        self.path = path
        self.problems = []

    @classmethod
    def load(cls, root):
        path = os.path.join(root, CHART_FILE)
        if not os.path.exists(path):
            return cls(path=path)
        try:
            with open(path, encoding="utf-8") as fh:
                raw = json.load(fh)
        except Exception as e:
            c = cls(path=path)
            c.problems.append("unreadable chart.json (%s)" % type(e).__name__)
            return c
        return cls(accounts=raw.get("accounts"), postings=raw.get("postings"), path=path)

    # ---- the chart -----------------------------------------------------
    def coa(self, base):
        """The base chart EXTENDED by this entity's accounts. Returns a new dict —
        the module-level default is never mutated, or one tenant's chart would leak
        into the next in the same process."""
        out = dict(base)
        for name, meta in self.accounts.items():
            kind = (meta or {}).get("type")
            if kind not in ("asset", "liability", "equity", "income", "expense"):
                self.problems.append(
                    "account %r declares type %r — must be one of asset / liability / "
                    "equity / income / expense" % (name, kind))
                continue
            out[name] = kind
        return out

    def caption_of(self, account):
        """Where this account presents on the face of the statements, if the setup
        screen said. Presentation only — it never affects a posting."""
        return (self.accounts.get(account) or {}).get("caption")

    # ---- the postings --------------------------------------------------
    def apply(self, registry, coa):
        """Rewrite each event's posting pair with this entity's accounts.

        Mutates the Event objects of the registry the caller owns, which is right: the
        registry is loaded per Pepper instance, and the resolved posting is what both
        callsites in the pipeline already read. Resolving here means there is exactly ONE
        place an override happens, and `lint()` afterwards validates the RESULT."""
        by_name = {e.name: e for e in registry}
        for ev_name, over in self.postings.items():
            e = by_name.get(ev_name)
            if e is None:
                self.problems.append(
                    "postings names %r, which is not an event in the Mind" % ev_name)
                continue
            if not isinstance(over, dict):
                self.problems.append("postings[%r] must be an object" % ev_name)
                continue
            bad = [k for k in over if k not in SIDES]
            if bad:
                self.problems.append(
                    "postings[%r] has unknown key(s) %s — only debit/credit may be set; "
                    "an entity renames accounts, it never restates what an event means"
                    % (ev_name, ", ".join(sorted(bad))))
                continue
            for side in SIDES:
                acct = over.get(side)
                if acct is None:
                    continue
                if acct not in coa:
                    # LOUD. Falling back to the default here would mean the setup screen
                    # shows one mapping and the books use another, with nothing to say so.
                    self.problems.append(
                        "postings[%r].%s names account %r, which is not in the chart"
                        % (ev_name, side, acct))
                    continue
                self._set_side(e, side, acct)
        return registry

    @staticmethod
    def _set_side(event, side, account):
        """A posting pair is [debit, credit] for each direction. Both directions are
        rewritten, because an account rename is a fact about the account and does not
        depend on which way the money went."""
        idx = 0 if side == "debit" else 1
        for direction, pair in list((event.posting or {}).items()):
            if isinstance(pair, list) and len(pair) == 2:
                new = list(pair)
                new[idx] = account
                event.posting[direction] = new

    # ---- what the setup screen needs to render -------------------------
    @staticmethod
    def bindings(registry):
        """[(archetype, event, description, {direction: [dr, cr]})] — the rows the
        financial-statement setup screen draws, grouped by archetype.

        This is the whole point of carrying the archetype on the event: twenty-seven
        events is a wall of jargon, ten archetypes is a page a founder can read. The
        screen groups by the first column and binds the fourth."""
        rows = []
        for e in registry:
            if not e.enabled or not e.posting:
                continue
            rows.append((getattr(e, "archetype", "") or "UNCLASSIFIED", e.name,
                         e.description, dict(e.posting)))
        return sorted(rows, key=lambda r: (r[0], r[1]))
