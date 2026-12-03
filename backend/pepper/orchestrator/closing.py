"""THE CLOSE, and everything that reads the books rather than writing them.

The period tick, the invariants, the liveness sweep, the movement notes. This is the half
of the engine an ERP surface will spend most of its time calling, which is why it is the
first seam worth having: read paths and write paths stop sharing a 2,400-line file.
"""
import json
import os
import uuid
from datetime import date


from ..ledger import movements as mv
from decimal import Decimal

from .money import ZERO, money


class ClosingMixin:
    def tick_schedules(self, as_of, decision_id=None, log=True):
        """Post the calendar's due legs AND teach the asset register what was charged.

        The two used to drift silently. `tick` posted depreciation into the GL while the
        register's own accumulated depreciation stayed at zero, so every carrying value
        was the full cost and every disposal would have computed its gain against a
        number nobody had updated. The GL said 12,000 charged; the register said none.

        A control account and its subledger have to move together or the control is not
        controlling anything — the same reason the counterparty subledger is asserted
        against Trade payables at close.

        IT WRITES ITS OWN DECISION RECORD. The first version opened a decision id, posted
        against it, and left `close()` to write the record — safe inside close and a
        completeness breach anywhere else. Called directly it produced journal entries
        with no decision, which is exactly what the books-complete invariant exists to
        catch, and exactly the call an API would make. `log=False` is for the one caller
        that writes a richer record itself."""
        did = decision_id or uuid.uuid4().hex[:12]
        self.ledger.begin(did)
        posted = self.register.tick(self.ledger, as_of)
        for leg in posted:
            src = leg.get("source", "")
            if src.startswith("dep:"):
                self.assets.charge(src[4:], leg["amount"], save=False)
            elif src.startswith("leasedep:"):
                self._lease_move(src[9:], "accumulated_depreciation", leg["amount"])
            elif src.startswith("leaseint:"):
                # interest GROWS the liability (16.36(a)) — one leg per period, so the
                # lease's own balance follows the schedule instead of a portfolio average
                self._lease_move(src[9:].rsplit(":", 1)[0], "liability", leg["amount"])
        self.assets._save()
        self._save("leases", self.leases)
        if posted and log:
            self._log(decision_id=did, ref=str(as_of)[:10], route="close_tick",
                      standard="IAS 1", paragraph="IAS 1.27 (accrual basis)",
                      detail="%d schedule legs posted" % len(posted))
        return posted, did

    # ---------- what the liveness checks read (H4) ----------
    def journal_records(self):
        """Every journal entry as a dict, WITH its decision id — read from the chained
        journal on disk rather than the in-memory list, because the in-memory one is the
        base ledger's (date, narrative, lines) tuple and carries no attribution. Anything
        deriving a statement from the books needs to know which decision caused a line."""
        p = os.path.join(self._paths["books"], "journal.jsonl")
        if not os.path.exists(p):
            return []
        out = []
        with open(p, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    try:
                        out.append(json.loads(line))
                    except ValueError:
                        pass
        return out

    def _decisions(self):
        """Every decision record, as dicts. The liveness sweep asks what HAPPENED, and
        the decision log is the only place that answers without re-deriving it."""
        p = os.path.join(self._paths["books"], "decisions.jsonl")
        if not os.path.exists(p):
            return []
        out = []
        with open(p, encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    out.append(json.loads(line))
        return out

    def payments_seen(self, lease_id, start, end):
        """How many payments for this lease were settled inside the period."""
        n = 0
        for d in self._decisions():
            if d.get("route") != "lease_payment":
                continue
            if lease_id not in str(d.get("detail", "")):
                continue
            when = str(d.get("ts", ""))[:10]
            if (not start or when >= start[:10]) and (not end or when <= end[:10]):
                n += 1
        return n

    def lender_rows_seen(self, account_id, start, end):
        n = 0
        for d in self._decisions():
            if d.get("route") not in ("lender_statement", "mortgage_repayment"):
                continue
            when = str(d.get("ts", ""))[:10]
            if (not start or when >= start[:10]) and (not end or when <= end[:10]):
                n += 1
        return n

    def periods_between(self, commencement, start, end):
        """Whole months of a schedule falling inside the window — how many payments
        SHOULD have been seen. Nothing is asserted from this; it is the expectation the
        liveness check compares reality against."""
        try:
            a = date.fromisoformat(max(str(commencement)[:10], str(start)[:10]))
            b = date.fromisoformat(str(end)[:10])
        except ValueError:
            return 0
        if b <= a:
            return 0
        return (b.year - a.year) * 12 + (b.month - a.month)

    def liveness(self, start, end):
        """[(label, ok, detail)] — what every domain expected and did not see.

        Reported, never posted. An absence is a question for a human, and inventing an
        entry for a payment that did not happen would be the worse error by far."""
        return self.domains.liveness(self, start, end)

    # ---------- THE INBOX: the engine's open questions, as data ----------
    def inbox(self, limit=0, offset=0):
        """Every open question, with the answers it will accept.

        THE TRANSPORT IS NOT THE QUESTION. The engine writes a question to the suspense
        queue and something else asks it: `gateway.py` asks in a terminal, `whatsapp.py`
        asks on a phone. Both READ this same queue - neither is wired into the engine, and
        that is why an application inbox is a third reader rather than a rewrite.

        `options` is `build_options`, the same whitelist the other two transports use, so
        an inbox cannot offer an answer WhatsApp would have refused. The whitelist IS the
        safety model: a free-text reply can never name an account.

        Returns {total, material, blocking_close, items:[...]}. `blocking_close` is the
        link the close cockpit needs - material open items are what stop a period closing,
        so the same list drives both the needs-action panel and the close checklist."""
        from ..messaging import evidence as _ev
        floor = money(Decimal(str(getattr(self.cfg, "materiality_floor", 500) or 500)))
        rows = []
        for bank_id, it in self.suspense.items():
            if it.get("state") != "open":
                continue
            amt = money(abs(Decimal(str(it.get("amount") or 0))))
            rows.append({
                "id": bank_id,
                "date": it.get("date"),
                "description": it.get("desc"),
                "amount": Decimal(str(it.get("amount") or 0)),
                "event": it.get("event"),
                "status": it.get("status"),
                "missing": list(it.get("missing") or []),
                "question": it.get("ask"),
                "material": amt >= floor,
                "options": _ev.build_options(self, it),
                # the disposal shortlist, when the engine has one - a UI renders it as
                # named candidates rather than asking "what economic event was this?"
                "candidates": (it.get("disposal_hint") or {}).get("candidates", []),
            })
        rows.sort(key=lambda r: (not r["material"], r["date"] or "", r["id"]))
        window = rows[offset:offset + limit] if limit else rows[offset:]
        return {"total": len(rows),
                "material": sum(1 for r in rows if r["material"]),
                "materiality_floor": floor,
                "blocking_close": sum(1 for r in rows if r["material"]),
                "items": window}

    def t_account(self, account, since="", until=""):
        """The opening -> movements -> closing reconciliation for one account.

        Read straight off the journal and the decision records — nothing is re-derived, so
        the note cannot disagree with the books it describes. Returns the reconciliation
        plus whether it ties to the ledger balance, because a note that does not tie is a
        story about the books rather than a reading of them."""
        entries, routes = [], {}
        jp = os.path.join(self._paths["books"], "journal.jsonl")
        if os.path.exists(jp):
            with open(jp, encoding="utf-8") as fh:
                for line in fh:
                    if line.strip():
                        entries.append(json.loads(line))
        dp = os.path.join(self._paths["books"], "decisions.jsonl")
        if os.path.exists(dp):
            with open(dp, encoding="utf-8") as fh:
                for line in fh:
                    if not line.strip():
                        continue
                    d = json.loads(line)
                    if d.get("decision_id"):
                        routes[d["decision_id"]] = d.get("route", "")
        t = mv.t_account(entries, routes, account, since, until,
                         extra_routes=self.domains.routes())
        bal = self.ledger.balance(account) if account in self.ledger.coa else ZERO
        t["ties"], t["tie_detail"] = mv.reconciles(t, bal)
        # the family travels with the note so a reader gets a liability the right way up
        t["family"] = self.ledger.coa.get(account, "asset")
        return t

    def t_accounts(self, accounts=None, since="", until=""):
        """Every control account worth a note. Defaults to the ones the standards ask for
        by name: IAS 16.73(e), IAS 38.118(e), IAS 40.76 and IFRS 16.53."""
        wanted = list(mv.NOTED) + list(self.domains.noted(self))
        names = accounts or [a for a in dict.fromkeys(wanted) if a in self.ledger.coa]
        return [self.t_account(a, since, until) for a in names]
