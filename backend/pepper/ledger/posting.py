"""The ChainedLedger — the production posting engine. IMPLEMENTED.

The skeleton's rule was "no posting ever happens without a rule_id (enforced upstream)".
This is that rule, enforced CRYPTOGRAPHICALLY and at the point of posting:

  * every journal entry must carry a DECISION ID (`begin(did)` before posting) —
    an unattributed `post()` RAISES. The books physically refuse anonymous entries.
  * the journal itself is an HMAC hash chain (like the decision log): edit any past
    entry and the chain breaks; without the root key the chain cannot be recomputed.
  * `verify_books()` is the COMPLETENESS invariant: both chains intact, every journal
    entry's decision id exists in the decision log, and each decision's recorded lines
    equal the lines actually posted. No entry without a decision; no decision that lies
    about its entry.

The ledger stays event-sourced: books/journal.jsonl replays into balances on startup.
"""
import json
import os
from decimal import Decimal

from . import double_entry as de
from ..governance import audit_log as al


#: The placeholder every early posting site used for "the bank". Once an entity has
#: registered accounts it names NO account: it is cash that moved nowhere anyone can
#: reconcile, which is how 13 prepayments credited £717,456.05 to a "Bank" that no
#: statement carries while Wise and Santander each disagreed with their feed by the same.
GENERIC_CASH = "Bank"


class CashSourceError(PermissionError):
    """A cash posting that cannot say which real account, and which input record, it
    came from. Refused before anything is written."""


def source_of(*txns, kind="row"):
    """The source record for an entry: which account(s) moved, on which input row(s).

    One row for an ordinary posting; two for a movement whose two legs are two rows (an
    own-account transfer, a repayment seen on both the bank and the lender statement)."""
    legs = [{"account_id": getattr(t, "account_id", "") or "",
             "ref": getattr(t, "bank_id", "") or ""} for t in txns if t is not None]
    return {"kind": kind, "legs": legs}


class ChainedLedger(de.Ledger):
    def __init__(self, coa, path, secret=None, contra=()):
        super().__init__(coa, contra=contra)
        self.path = path
        self.secret = secret
        self.head = al.GENESIS
        self._did = None
        self._src = None
        self._captured = {}
        # gl -> account_id for every registered statement account. Empty means the
        # entity never registered accounts (a single-"Bank" install), and nothing below
        # is enforced — there is exactly one cash account and "Bank" is its name.
        self.cash_gls = {}
        # input refs every posted entry names as its source: the completeness census
        # reads this to prove a row was POSTED rather than infer it from a side set.
        self.posted_refs = set()
        self.linked_refs = {}          # second-leg ref -> the ref its posting is filed under
        self._loading = True
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if line:
                        r = json.loads(line)
                        try:
                            super().post(r["date"], r["narrative"],
                                         *[(a, Decimal(x), s) for a, x, s in r["lines"]])
                        except KeyError as e:
                            # The books will not OPEN. Say why, because a bare
                            # "account not in chart" three frames inside a constructor
                            # reads like a posting bug when it is a chart bug: an
                            # account was registered while the books were live, posted
                            # to, and the register was never persisted — so the line
                            # exists in history and the account it names does not.
                            raise KeyError(
                                "BOOKS WILL NOT REOPEN: journal entry of %s ('%s') posts "
                                "to %s, which the account register does not declare. The "
                                "register must be saved before anything is posted to a "
                                "runtime-registered account."
                                % (r.get("date"), str(r.get("narrative"))[:60], e.args[0]))
                        self.head = r.get("hash", self.head)
                        if r.get("src"):
                            self._note_refs(r["src"])
        self._loading = False

    def _note_refs(self, src):
        """Remember which input records an entry names. A two-leg entry LINKS its
        second row to the posting made for the pair."""
        legs = [l for l in (src.get("legs") or ()) if l.get("ref")]
        for i, leg in enumerate(legs):
            self.posted_refs.add(leg["ref"])
            if src.get("kind") == "pair" and i:
                self.linked_refs[leg["ref"]] = legs[0]["ref"]

    def bind_cash(self, mapping):
        """Declare the entity's statement accounts: {gl: account_id}."""
        self.cash_gls = dict(mapping or {})

    def begin(self, did, source=None):
        """Open a decision context — every subsequent post is attributed to it.

        `source` is the input record(s) the decision is about (`source_of(txn)`), or a
        dict naming a non-row origin: {"kind": "opening"|"declaration"|"reversal",
        "legs": [{"account_id": ..., "ref": ...}]}. Required for any entry that moves a
        registered statement account."""
        self._did = did
        self._src = source

    def _check_cash(self, lines):
        """THE RULE: a line on a statement account names that account's own source.

        Two failures, both refused before anything is written:

          * the generic "Bank" — an account no statement carries, so nothing can ever
            reconcile it. Refused outright once accounts are registered.
          * a registered account moved by an entry whose source does not name that
            account — cash invented on an account whose statement never showed it.
        """
        if not self.cash_gls:
            return
        accts = [a for a, _x, _s in lines]
        if GENERIC_CASH in accts and GENERIC_CASH not in self.cash_gls:
            raise CashSourceError(
                "GENERIC BANK REFUSED — a line to %r names no real account; post to the "
                "source account's own control" % GENERIC_CASH)
        moved = {self.cash_gls[a] for a in accts if a in self.cash_gls}
        if not moved:
            return
        legs = (self._src or {}).get("legs") or []
        named = {l.get("account_id") for l in legs if l.get("account_id")}
        if not named:
            raise CashSourceError(
                "CASH POSTING WITHOUT A SOURCE — %s moved with no source account "
                "identified" % ", ".join(sorted(moved)))
        stray = moved - named
        if stray:
            raise CashSourceError(
                "CASH ON AN ACCOUNT ITS SOURCE DOES NOT NAME — %s moved, source names %s"
                % (", ".join(sorted(stray)), ", ".join(sorted(named))))

    def take(self, did):
        """The lines actually posted under a decision id (for the decision record)."""
        return self._captured.pop(did, [])

    def post(self, when, narrative, *lines):
        if self._loading:
            return super().post(when, narrative, *lines)
        if not self._did:
            raise PermissionError(
                "UNATTRIBUTED POSTING REFUSED — call begin(decision_id) first; "
                "no journal entry may exist without a decision record")
        self._check_cash(lines)
        out = super().post(when, narrative, *lines)
        rec = {"date": str(when), "narrative": narrative,
               "lines": [[a, str(x), s] for a, x, s in lines],
               "did": self._did,
               "alg": "hmac-sha256-full" if self.secret else "sha256-full",
               "prev": self.head}
        if self._src:
            rec["src"] = self._src
            self._note_refs(self._src)
        rec["hash"] = al.chain_hash(rec, self.head, self.secret)
        self.head = rec["hash"]
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec) + "\n")
        self._captured.setdefault(self._did, []).extend(rec["lines"])
        return out


def verify_books(journal_path, decisions_path, secret=None):
    """The completeness invariant. Returns (ok, detail)."""
    # 1. journal chain
    prev, journal_by_did = al.GENESIS, {}
    if os.path.exists(journal_path):
        with open(journal_path, encoding="utf-8") as fh:
            for i, line in enumerate(fh):
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except Exception:
                    return False, "journal line %d is unparseable (torn write?)" % i
                if "hash" not in r:
                    return False, "journal entry %d is unchained (legacy record)" % i
                want = al.chain_hash(r, prev, secret)
                if r.get("prev") != prev or want is None or want != r["hash"]:
                    return False, "journal chain broken at entry %d" % i
                prev = r["hash"]
                journal_by_did.setdefault(r.get("did"), []).extend(r["lines"])
    # 2. decision chain
    log = al.DecisionLog(decisions_path, secret=secret)
    ok, n, bad = log.verify()
    if not ok:
        return False, "decision chain broken at record %s" % bad
    # 3. cross-tie: every entry has a decision; every decision's journal matches reality
    decision_dids = {}
    for rec in log.records() or []:
        if rec.get("decision_id"):
            decision_dids[rec["decision_id"]] = rec.get("journal", [])
    orphans = [d for d in journal_by_did if d not in decision_dids]
    if None in journal_by_did:
        return False, "journal contains unattributed entries"
    if orphans:
        return False, "journal entries with no decision record: %s" % orphans[:3]
    for did, recorded in decision_dids.items():
        actual = journal_by_did.get(did, [])
        if sorted(map(tuple, recorded)) != sorted(map(tuple, actual)):
            return False, "decision %s journal does not match posted lines" % did
    return True, "%d entries / %d decisions, chains intact, 1:1 complete" % (
        sum(len(v) for v in journal_by_did.values()), n)
