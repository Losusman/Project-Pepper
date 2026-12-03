"""PASS ONE — the claims made across the WHOLE BATCH, before any row is judged.

A transfer only exists when both legs are in view at once, so these run over every row
first. Anything they consume never reaches the merchant resolver: a caption on an internal
movement is an invented expense, and a lease payment booked as rent charges the same lease
twice.

Split out of `pipeline.py` unchanged. The seam is real — these three methods share only
`self.accounts`, `self.ledger` and the summary dict — and it was chosen because the
whole-company test crosses it, so a break here fails loudly rather than subtly.
"""
import hashlib
import hmac
import io
import json
import os
import re
import uuid

from ..recognition import park_reason as prz

from decimal import Decimal

from ..ledger import mortgage as mtg
from ..ledger.posting import source_of
from ..fer import transfers as tfr
from ..mesh import vendor_mind as vm
from .money import ZERO, money

# HOW FAR A REAL SALARY DRIFTS FROM ITS REGISTER FIGURE, AND WHY THE NUMBER IS 2%.
#
# The register states a monthly gross; the bank pays what the run actually produced. Across
# Close Router's payroll rows the widest gap between the two was 0.60% (11,164.78 paid
# against 11,098.28 stated) - overtime, a pension change, a part-month. 2% is a little over
# three times the worst drift observed, which leaves room for a month carrying a small
# extra line without the constant having to be widened by hand later.
#
# The CEILING is what stops it being widened further. The narrowest gross-to-net gap in the
# same register is 23% (8,527.57 net against 11,098.28 gross), so at 2% a NET payment can
# never be mistaken for a gross one - the two windows are an order of magnitude apart.
# Anything approaching 20% would begin booking net pay as though it were the whole employee
# cost, which is the one wrong answer here that would look entirely plausible in the books.
PAYROLL_TOLERANCE = Decimal("0.02")

_WORD = re.compile(r"[A-Za-z']+")

#: "BACS PAYROLL BATCH 22 EMP 1961ML" - one payment for the people the register does not
#: list individually. The headcount is captured because it is checkable.
_BATCH_PAT = re.compile(r"\bpayroll\s+batch\b(?:\s+(?P<n>\d+)\s*(?:emp\w*)?)?", re.I)

# "CHAPS DEPOSIT ON <project> <ref>" - the purpose a deposit names, for CWIP matching
_DEPOSIT = re.compile(r"\bdeposit (?:on|for|towards)\s+(.+)$", re.I)


class SettlementMixin:
    def _own_names(self):
        """The names this business is known by on a bank statement — legal name first,
        then any trading names. Empty by default, so an install that never onboarded a
        name behaves exactly as before rather than matching everything."""
        names = [getattr(self.cfg, "legal_name", "") or ""]
        names += list(getattr(self.cfg, "trading_names", ()) or ())
        return [n for n in names if str(n).strip()]

    def _post_related_loan(self, t, acct, summary, source=None, contra=None):
        """A bank line moving money to or from a loan with a related person.

        Nobody sends a statement for a director's loan, so the bank line IS the evidence
        and there is no second leg to wait for: money in from the director is owed back
        to the director, money out repays (or lends). Interest-free and repayable on
        demand unless terms say otherwise - no principal/interest split to ask for.
        `contra` replaces the bank leg when the cash was already booked (to Suspense)."""
        own = contra or self.bank_gl(t)
        did = uuid.uuid4().hex[:12]
        self.ledger.begin(did, source or source_of(t))
        if t.direction == "inflow":
            self.ledger.post(t.date, "%s %s" % (acct.name, t.description[:36]),
                             (own, t.magnitude, "dr"), (acct.gl, t.magnitude, "cr"))
        else:
            self.ledger.post(t.date, "%s %s" % (acct.name, t.description[:36]),
                             (acct.gl, t.magnitude, "dr"), (own, t.magnitude, "cr"))
        self.processed.add(t.bank_id)
        self.suspense.pop(t.bank_id, None)
        route = ("related_party_loan" if acct.subtype == "related_loan"
                 else "related_party_advance")
        self._log(decision_id=did, ref=t.bank_id, route=route, standard="IFRS 9",
                  paragraph="IAS 32.11 / IFRS 9.3.1.1 - a loan with a related person: what "
                            "is owed moves by the cash, no statement exists to pair with",
                  detail="%s %s %s (%s)" % (t.description[:40], t.direction, t.magnitude,
                                            acct.name))
        summary[route.upper()] = summary.get(route.upper(), 0) + 1

    def _settle_transfers(self, allrows, summary):
        """Post own-account movements and return the bank_ids they consumed."""
        handled = set()
        for out, inn, event in tfr.find_pairs(allrows, self.accounts):
            src, dst = self.accounts.get(out.account_id), self.accounts.get(inn.account_id)
            if (src.subtype == "client_money") != (dst.subtype == "client_money"):
                # the firm's money crossing INTO or OUT OF client money is not a movement
                # of its own cash - it changes what it owes its clients (client_money.py)
                self._post_client_crossing(out, inn, src, dst, summary)
                for t in (out, inn):
                    handled.add(t.bank_id)
                    self.processed.add(t.bank_id)
                    self.suspense.pop(t.bank_id, None)
                continue
            did = uuid.uuid4().hex[:12]
            # both rows are the source: each leg is linked to this one posting
            self.ledger.begin(did, source_of(out, inn, kind="pair"))
            # BOTH LEGS, ONE POSTING. Money left src and arrived at dst; there is no P&L
            # here at all, and posting each leg separately is how cash gets double-counted.
            self.ledger.post(out.date, "%s %s -> %s" % (event, src.name, dst.name),
                             (dst.gl, out.magnitude, "dr"), (src.gl, out.magnitude, "cr"))
            for t in (out, inn):
                handled.add(t.bank_id)
                self.processed.add(t.bank_id)
                self.suspense.pop(t.bank_id, None)
            self._log(decision_id=did, ref=out.bank_id, route="transfer",
                      standard="—", paragraph="own-account movement (both legs evidenced)",
                      detail="%s %s->%s %s [pair %s/%s]" % (event, src.account_id,
                                                            dst.account_id, out.magnitude,
                                                            out.bank_id, inn.bank_id))
            summary[event] = summary.get(event, 0) + 1

        for t in allrows:
            if t.bank_id in handled or t.bank_id in self.processed:
                continue
            # THE LADDER, second rung: does the row name the ENTITY ITSELF?
            #
            # A bank never writes "INTERNAL TRANSFER". It writes the counterparty, and on
            # a movement between your own accounts the counterparty is you —
            # "TRANSFER TO ACCOUNT 12345678 CAPSTON CONSULTING COMPANY". So the onboarding
            # name is checked BEFORE account aliases: it is the evidence that actually
            # appears in feeds, and it is stronger, because an alias describes an account
            # while the legal name identifies the business.
            #
            # A transfer-shaped row naming ANYONE ELSE gets no rung at all and falls
            # through to suspense. That is the founder's rule and it is the safe
            # direction: an unrecognised own transfer sits visibly in suspense, while a
            # third party mistaken for one nets to zero and disappears.
            named = None
            me = tfr.self_named(t, self._own_names())
            if me is not None:
                named = self.accounts.get(getattr(t, "account_id", "")) or None
            if named is None:
                named = tfr.named_account(t, self.accounts)
            if named is None:
                continue
            if named.has_no_statement:
                self._post_related_loan(t, named, summary)
                handled.add(t.bank_id)
                continue
            # ONE LEG EVIDENCED. The description names another of the entity's own
            # accounts but that account's feed was not supplied, so the other half is
            # unproven. It posts through TRANSIT rather than being called a completed
            # transfer — and transit must zero at close, which is what turns a missing
            # feed into a visible question instead of a silent hole.
            own = self.bank_gl(t)
            did = uuid.uuid4().hex[:12]
            self.ledger.begin(did, source_of(t))
            if t.direction == "outflow":
                self.ledger.post(t.date, "TRANSFER OUT (in transit) " + t.description[:30],
                                 ("Transfers in transit", t.magnitude, "dr"),
                                 (own, t.magnitude, "cr"))
            else:
                self.ledger.post(t.date, "TRANSFER IN (in transit) " + t.description[:30],
                                 (own, t.magnitude, "dr"),
                                 ("Transfers in transit", t.magnitude, "cr"))
            handled.add(t.bank_id)
            self.processed.add(t.bank_id)
            self._flag(t.bank_id, named.account_id, "transfer_leg_unpaired",
                       "names own account %s but that feed was not supplied — parked in "
                       "transit until the other leg arrives" % named.account_id,
                       t.magnitude)
            self._log(decision_id=did, ref=t.bank_id, route="transfer_in_transit",
                      standard="—", paragraph="one leg evidenced; transit must zero at close",
                      detail="%s names own account %s" % (t.description[:40], named.account_id))
            summary["TRANSFER(IN_TRANSIT)"] = summary.get("TRANSFER(IN_TRANSIT)", 0) + 1
        return handled

    def _settle_lender_statements(self, allrows, summary, already):
        """Rows on a LENDER'S account are contract events, not purchases.

        A mortgage account has its own statement and its own purpose. It shows the advance
        drawn and paid straight to the vendor, the interest the lender charges each month,
        and the repayment arriving from the current account. None of that is a merchant
        transaction, and none of it may reach the merchant resolver, the cost classifier or
        the IAS 16 ladder — those answer "what did we buy and from whom", which is the
        wrong question for every row here. Asked anyway, an interest charge acquires a
        vendor and a cost function, and the debt it represents never appears.

        Only the REPAYMENT corresponds to cash, and it is the other half of the payment
        leaving the bank — so it settles as a pair, exactly like an own-account transfer,
        and the same rule applies: count the cash once.

        The advance and the interest never touch the bank at all. That is the whole reason
        the account exists: the lender's statement is the authority for what is owed, and
        the bank statement only ever shows the money that actually moved."""
        seen = set()
        for t in sorted(allrows, key=lambda x: (x.date, x.bank_id)):
            if t.bank_id in already or t.bank_id in self.processed:
                continue
            acct = self.accounts.get(getattr(t, "account_id", "") or "")
            if acct is None or not acct.statement_is_the_lenders:
                continue
            event, matched = mtg.classify(t.description)
            if mtg.is_cash(event):
                # The repayment is the other half of a payment leaving the bank, and the
                # TRANSFER LADDER already owns two-legged movements: it pairs on amount
                # and date and routes by subtype, so a bank->mortgage pair settles as
                # MORTGAGE_REPAYMENT there. Claiming it a second time here would post the
                # same cash twice. If it was not paired, it falls through to the normal
                # path and parks, which is the visible failure rather than the silent one.
                continue
            seen.add(t.bank_id)
            amount = t.magnitude
            if event == mtg.ADVANCE:
                # QUALIFYING EXPENDITURE PAID BY THE LENDER, NOT THROUGH OUR BANK.
                #
                # These two advances (668,041.99 and 635,577.40) used to vanish: no
                # posting, no suspense item, no event - two statement rows that simply
                # ceased to exist. The lender paid the vendor directly, so NO current
                # account moved and none may be invented. What did happen is that the
                # borrowing rose (IFRS 9.5.1.1) and an asset under construction received
                # cost (IAS 16.16). When the lender names what it paid for, that is the
                # project: Dr Capital work in progress / Cr the borrowing, on one CWIP
                # record that the deposit and later costs attach to as well.
                self._post_lender_advance(t, acct, amount, summary)
                continue
            if event == mtg.ESCROW_OUT:
                legs = mtg.release_escrow(amount, t.description)
                basis = "escrow released as the cost is incurred"
            else:
                legs = mtg.legs(event, amount, acct.gl, bank=self.bank_gl(t))
                basis = (mtg.TEMPLATES.get(event) or (None, None, ""))[2]
            if not legs:
                # PENDING WITH A REASON. An unrecognised line on a lender's statement
                # ("RATE CHANGE NOTIFICATION 0.01") says nothing certain about the debt,
                # so nothing is posted - moving the borrowing by a notice would be a
                # guess. It is not dropped either: it is a named pending item, which the
                # completeness census counts, and a person answers it.
                self._pend_lender_row(t, acct, event, "the lender event",
                                      "What is this entry on the lender's statement?",
                                      summary)
                continue
            did = uuid.uuid4().hex[:12]
            self.ledger.begin(did, source_of(t))
            self.ledger.post(t.date, event + " " + t.description[:30], *legs)
            self.processed.add(t.bank_id)
            self._log(decision_id=did, ref=t.bank_id, route="lender_statement",
                      standard="IFRS 9 / IAS 23", paragraph=basis,
                      detail="%s %s on %s" % (event, amount, acct.gl))
            summary[event] = summary.get(event, 0) + 1
        return seen

    def _pend_lender_row(self, t, acct, event, fact, ask, summary, posted_did=None):
        """A lender-statement row that waits for a named fact: a suspense item with its
        reason and question. `posted_did` names the posting already made for the part
        that IS certain (an advance's borrowing), so the item links to it."""
        why = prz.for_named_fact(event, [fact])
        item = {"date": t.date, "desc": t.description, "amount": str(t.amount),
                "event": event, "status": "UNCLASSIFIED",
                "missing": why["says"] and [why["says"]], "ask": ask,
                "state": "open", "account_id": acct.account_id}
        if posted_did:
            item["posted_as"] = posted_did
        item.update(why)
        self.suspense[t.bank_id] = item
        self._save("suspense", self.suspense)
        self._flag(t.bank_id, acct.account_id, "lender_statement_pending",
                   "%s on %s: %s" % (event, acct.gl, t.description[:60]), t.magnitude)
        if not posted_did:
            self._log(decision_id=uuid.uuid4().hex[:12], ref=t.bank_id, route="pending",
                      standard="IFRS 9", paragraph="pending: %s" % fact, event=event,
                      detail="%s %s on %s: %s" % (event, t.magnitude, acct.gl, ask))
        summary["LENDER(PARKED)"] = summary.get("LENDER(PARKED)", 0) + 1
        self.processed.add(t.bank_id)

    def _post_lender_advance(self, t, acct, amount, summary):
        """An advance on a lender's statement -> borrowing up, and cost to the asset.

        Purpose named ("PAID TO VENDOR <project>"): Dr Capital work in progress / Cr the
        borrowing, attached to that project's CWIP record (opened on first sight).
        Purpose not named: the borrowing is still certain, so it is recognised, and the
        debit waits in Suspense for the asset - pending, with the question, linked to
        the posting."""
        name = mtg.purpose(t.description)
        did = uuid.uuid4().hex[:12]
        self.ledger.begin(did, source_of(t))
        if name:
            p = self.cwip.find_open(name) or self.cwip.get(
                self.cwip.open_project(name, when=t.date,
                                       note="opened by a lender advance paid to the vendor"))
            self.cwip.attach(self.ledger, p.project_id, amount=amount, when=t.date,
                             memo="lender advance paid to vendor", credit_account=acct.gl,
                             source_ref=t.bank_id, decision_id=did)
            self.processed.add(t.bank_id)
            self._log(decision_id=did, ref=t.bank_id, route="lender_advance",
                      standard="IAS 16 / IFRS 9",
                      paragraph="IAS 16.16 cost of an asset under construction; IFRS 9.5.1.1 "
                                "borrowing recognised - paid by the lender, no bank movement",
                      event=mtg.ADVANCE,
                      detail="%s drawn on %s, paid to vendor for %s (%s)"
                             % (amount, acct.gl, p.name, p.project_id))
            summary["LENDER_ADVANCE(CWIP)"] = summary.get("LENDER_ADVANCE(CWIP)", 0) + 1
            return
        self.ledger.post(t.date, "ADVANCE (asset not named) " + t.description[:30],
                         ("Suspense", amount, "dr"), (acct.gl, amount, "cr"))
        self._log(decision_id=did, ref=t.bank_id, route="suspense", standard="IFRS 9",
                  paragraph="IFRS 9.5.1.1 - the borrowing is recognised; the debit waits "
                            "for the asset", event=mtg.ADVANCE,
                  detail="%s drawn on %s; asset not named" % (amount, acct.gl))
        self._pend_lender_row(t, acct, mtg.ADVANCE, "the asset the advance paid for",
                              "Which asset did this advance pay for? The borrowing is "
                              "recognised; the cost waits for the asset to be named.",
                              summary, posted_did=did)

    def _settle_project_deposits(self, allrows, summary, already):
        """A deposit from our own account on a project a lender is funding.

        "CHAPS DEPOSIT ON POWER AND COOLING UPGRADE" leaves the current account the same
        day the lender pays the vendor the balance. It is the same asset's cost, so it
        attaches to the SAME CWIP record: Dr Capital work in progress / Cr the account
        it left. Only an open project may claim a deposit - a deposit naming nothing we
        are building takes the normal path."""
        seen = set()
        if not self.cwip.open_projects():
            return seen
        for t in sorted(allrows, key=lambda x: (x.date, x.bank_id)):
            if t.bank_id in already or t.bank_id in self.processed:
                continue
            if getattr(t, "direction", "") != "outflow":
                continue
            acct = self.accounts.get(getattr(t, "account_id", "") or "")
            if acct is None or acct.statement_is_the_lenders:
                continue
            m = _DEPOSIT.search(t.description or "")
            p = self.cwip.find_open(m.group(1)) if m else None
            if p is None:
                continue
            did = uuid.uuid4().hex[:12]
            self.ledger.begin(did, source_of(t))
            self.cwip.attach(self.ledger, p.project_id, amount=t.magnitude, when=t.date,
                             memo="deposit paid from %s" % acct.gl,
                             credit_account=self.bank_gl(t), source_ref=t.bank_id,
                             decision_id=did)
            seen.add(t.bank_id)
            self.processed.add(t.bank_id)
            self.suspense.pop(t.bank_id, None)
            self._log(decision_id=did, ref=t.bank_id, route="cwip_attach",
                      standard="IAS 16", paragraph="IAS 16.16 - directly attributable cost "
                                                   "of an asset under construction",
                      detail="deposit %s attached to %s (%s)"
                             % (t.magnitude, p.name, p.project_id))
            summary["CWIP(DEPOSIT)"] = summary.get("CWIP(DEPOSIT)", 0) + 1
        return seen

    def _settle_lease_payments(self, allrows, summary, already):
        """A monthly lease payment SETTLES the liability. It is not a purchase.

        Without this the row reaches the merchant resolver and becomes rent expense, so
        the same lease is charged twice — once properly as depreciation and interest, once
        again as a supplier payment — while the liability it should have reduced sits
        there for the whole term.

        MATCHING NEEDS TWO THINGS, not one. An amount alone is far too weak: 1,200.00
        leaves a bank account for a hundred reasons a month. So the row must match the
        payment AND name the lessor declared at recognition. An amount-only match is
        flagged for review rather than posted — the wrong direction here is silent, and
        the visible one is a question.

        The commencement payment of a lease paid in ADVANCE is skipped, because
        `recognise_lease` already credited the bank for it under 16.24(b). Settling it
        again would count the same cash twice."""
        if not self.leases:
            return set()
        seen = set()
        for t in sorted(allrows, key=lambda x: (x.date, x.bank_id)):
            if t.bank_id in already or t.bank_id in self.processed:
                continue
            if getattr(t, "direction", "") != "outflow":
                continue
            desc = str(t.description or "").lower()
            for lease_id, L in self.leases.items():
                if L.get("status") != "active":
                    continue
                expected = money(Decimal(L["payment"]))
                # A RENT REVIEW MUST NOT SILENTLY UNMATCH THE LEASE.
                #
                # This was exact equality. The first review — 1,200.00 to 1,260.00 — made
                # every future payment miss, and a missed payment does not stop: it falls
                # through to the merchant path and books as rent expense ON TOP of the
                # depreciation and interest still posting on the calendar. The exact
                # double-charge this matcher exists to prevent, restored by 60.
                #
                # So the amount is a tolerance and the LESSOR NAME is what identifies the
                # lease. A named row at an unexpected amount is still this lease's payment;
                # it is posted at the amount that actually left the bank, and flagged,
                # because a changed rent is a remeasurement somebody has to make.
                gap = abs(t.magnitude - expected)
                near = gap <= max(expected * Decimal("0.25"), money(Decimal("50")))
                if not near:
                    continue
                day = str(t.date)[:10]
                if L["timing"] == "advance" and day <= L["commencement"]:
                    continue              # already credited at commencement — see above
                lessor = (L.get("lessor") or "").strip()
                if not lessor or not any(w in desc for w in lessor.split() if len(w) > 3):
                    self._flag(t.bank_id, lease_id, "lease_payment_amount_only",
                               "matches the %s payment on %s but names no lessor — not "
                               "settled" % (L["payment"], lease_id), t.magnitude)
                    continue
                if gap > ZERO:
                    self._flag(t.bank_id, lease_id, "lease_payment_amount_changed",
                               "%s names %s but paid %s against an expected %s — settled "
                               "at the amount that left the bank; the schedule needs "
                               "remeasuring (IFRS 16.42)"
                               % (t.description[:40], lease_id, t.magnitude, expected),
                               t.magnitude)
                did = uuid.uuid4().hex[:12]
                self.ledger.begin(did, source_of(t))
                self.ledger.post(t.date, "LEASE PAYMENT " + (L.get("asset") or lease_id)[:30],
                                 (L["gl"], t.magnitude, "dr"),
                                 (self.bank_gl(t), t.magnitude, "cr"))
                seen.add(t.bank_id)
                self.processed.add(t.bank_id)
                self._lease_move(lease_id, "liability", -t.magnitude)   # 16.36(b)
                self._save("leases", self.leases)
                self._log(decision_id=did, ref=t.bank_id, route="lease_payment",
                          standard="IFRS 16", paragraph="IFRS 16.36(b) — payments reduce "
                                                        "the carrying amount",
                          detail="%s settles %s" % (t.magnitude, lease_id))
                summary["LEASE_PAYMENT"] = summary.get("LEASE_PAYMENT", 0) + 1
                break
        return seen


    def _payroll_register(self):
        """The register as (by_ref, notes), or ({}, {}) if there is none.

        by_ref[ref] = {"tokens": [NAME WORDS], "gross": Decimal, "net": Decimal or None}
        notes are the document's statements ABOUT itself - headcount, how many people are
        paid in the consolidated batch, and whether the amounts credited are NET.

        A missing file is not a failure. Most entities that ingest a bank feed never hand
        the engine a payroll summary, and for them this rail simply does not exist - it
        must cost them nothing and raise nothing. An unreadable or empty one is treated
        the same way: the rows then park exactly as they did before, visibly, rather than
        the run stopping on a document that was never required."""
        path = os.path.join(self._paths["books"], "payroll_register.json")
        try:
            with io.open(path, encoding="utf-8") as fh:
                raw = json.load(fh)
        except (IOError, OSError, ValueError):
            return {}, {}
        # Two shapes: a bare list (the register alone) or {employees, notes}. The notes
        # are what make a consolidated batch checkable, so they travel with it.
        if isinstance(raw, dict):
            rows, notes = raw.get("employees") or [], dict(raw.get("notes") or {})
        elif isinstance(raw, list):
            rows, notes = raw, {}
        else:
            return {}, {}
        reg = {}
        for r in rows:
            if not isinstance(r, dict):
                continue
            ref = str(r.get("payroll_ref") or "").strip()
            gross = r.get("monthly_gross")
            if not ref or gross in (None, "", 0):
                # A row with no reference cannot be posted without naming a person, and a
                # row with no gross has nothing for an amount to be matched against. Both
                # are skipped rather than half-used - `documents.payroll_summary` already
                # reports a missing value as a finding, which is where it belongs.
                continue
            # 2-3 caps words is the shape `looks_personal` recognises and the shape a BACS
            # narrative carries. Single letters are dropped: an initial matches almost any
            # narrative, and it would turn a two-token identity into a one-token guess.
            tokens = [w for w in _WORD.findall(str(r.get("employee") or "").upper())
                      if len(w) > 1]
            if len(tokens) < 2:
                continue
            net = r.get("monthly_net")
            reg[ref] = {"tokens": tokens, "gross": money(Decimal(str(gross))),
                        "net": money(Decimal(str(net))) if net else None}
        return reg, notes

    def _payee_key(self, description):
        """A STABLE, NON-REVERSIBLE handle for a payee, so a matched relationship can be
        reused without the name being written anywhere.

        The name is the one string this rail must never persist. A link keyed by the name
        would put it in books/, which is exactly what `looks_personal` exists to prevent -
        so the key is an HMAC of the name words under the entity's own root secret. It is
        stable across runs of the same books and meaningless outside them."""
        words = " ".join(vm.person_tokens(description))
        secret = getattr(self, "secret", None) or b"pepper-payroll"
        if not isinstance(secret, bytes):
            secret = str(secret).encode("utf-8")
        return hmac.new(secret, words.encode("utf-8"), hashlib.sha256).hexdigest()[:16]

    def _settle_payroll(self, allrows, summary, already):
        """Reconcile what left the bank to the register - on the right column, and once.

        WHAT THE BANK PAYS IS NET. The register states a gross and a net, and its own
        notes say "amounts credited to employees are NET": PAYE and employee NI are
        deducted at source. Matching a net payment against a gross salary is comparing two
        different numbers, and at Close Router the gap is 23-30%% - so every one of the 150
        payments missed, and 1,018,958.59 sat parked against a register that described it
        perfectly. The basis comes from the DOCUMENT, never from whichever column happens
        to fit.

        THE BATCH IS RECONCILED AS A BATCH. "BACS PAYROLL BATCH 22 EMP" is one payment for
        many people; the register accounts for the named employees paid separately and
        states how many are in the batch. Those two numbers are checked against each other,
        and a batch nobody can verify says so rather than passing quietly.

        A MATCHED RELATIONSHIP IS REUSED. Once a payee has been settled against a payroll
        reference, the link is kept (keyed by an HMAC of the name, never the name) and the
        next month matches on it. Recurrence then does what it is for - detecting a CHANGE
        in a known relationship - instead of asking who the person is for the 25th time.

        A NAMED ROW AT THE WRONG AMOUNT IS STILL NOT POSTED. A salary that has changed is
        a question for a human, and both silent answers to it are wrong: a silent miss
        loses the cost, and a silent posting at whatever left the bank writes an unapproved
        salary into the accounts as though the register agreed.

        THE NAME NEVER LEAVES THIS METHOD. It is matched here and dropped here; the
        journal, the decision record, the link file and the review flags all identify the
        employee by payroll reference or by a hash.

        WHAT IS RECOGNISED IS THE CASH THAT LEFT. Posting the gross would require
        recognising PAYE and NI the engine has no authority to compute, so the net is
        expensed and the gap the register implies is REPORTED, never invented."""
        register, notes = self._payroll_register()
        if not register:
            return set()
        basis = "net" if notes.get("credited_net") else "gross"
        seen, matched_refs, unmatched_people = set(), set(), {}
        gap = ZERO
        for t in sorted(allrows, key=lambda x: (x.date, x.bank_id)):
            if t.bank_id in already or t.bank_id in self.processed:
                continue
            if getattr(t, "direction", "") != "outflow":
                continue
            if _BATCH_PAT.search(t.description or ""):
                if self._settle_payroll_batch(t, register, notes, summary):
                    seen.add(t.bank_id)
                continue
            words = set(_WORD.findall(str(t.description or "").upper()))
            hits = [ref for ref, r in register.items()
                    if all(w in words for w in r["tokens"])]
            key = self._payee_key(t.description)
            if not hits:
                link = self.payroll_links.get(key)
                if link and link.get("payroll_ref") in register:
                    # THE RELATIONSHIP IS ALREADY PROVEN. The name may be abbreviated this
                    # month ("R DOYLE"), and re-asking who they are is the behaviour this
                    # link exists to end.
                    hits = [link["payroll_ref"]]
                else:
                    if vm.looks_personal(t.description or ""):
                        unmatched_people[key] = unmatched_people.get(key, 0) + 1
                    continue
            if len(hits) > 1:
                # Two employees cannot both have been paid by one row. Overlapping names
                # in a register are a real possibility, and guessing between them puts the
                # wrong reference on a real posting - which is unfindable afterwards,
                # precisely because the name that would have settled it is deliberately
                # not recorded anywhere downstream.
                self._flag(t.bank_id, ",".join(sorted(hits)), "payroll_ambiguous_employee",
                           "the narrative matches %d register entries (%s) - not settled"
                           % (len(hits), ", ".join(sorted(hits))), t.magnitude)
                summary["PAYROLL(AMBIGUOUS)"] = summary.get("PAYROLL(AMBIGUOUS)", 0) + 1
                continue
            ref = hits[0]
            row = register[ref]
            expected = row["net"] if basis == "net" and row["net"] else row["gross"]
            tol = money(expected * PAYROLL_TOLERANCE)
            # A REGISTER THAT ONLY ESTIMATES NET PAY cannot be held to the cent: what it
            # does fix is the GROSS, and a net payment is a share of it. A payment between
            # half the gross and the gross is this employee's pay (IFRS for SMEs 28.4(a));
            # its distance from the estimate is reported, not used to park real wages.
            estimate_band = bool(notes.get("net_is_estimate") and row["gross"]
                                 and money(row["gross"] / 2) <= t.magnitude <= row["gross"])
            if estimate_band and abs(t.magnitude - expected) > tol:
                self._flag(t.bank_id, ref, "payroll_net_differs_from_estimate",
                           "%s paid %s against an ESTIMATED net of %s (gross %s) - settled"
                           " at the amount paid" % (ref, t.magnitude, expected, row["gross"]),
                           abs(t.magnitude - expected))
            if not estimate_band and abs(t.magnitude - expected) > tol:
                other = row["gross"] if expected == row["net"] else row["net"]
                if other and abs(t.magnitude - other) <= money(other * PAYROLL_TOLERANCE):
                    # THE OTHER COLUMN FITS, AND THAT IS A FINDING, NOT A MATCH. A register
                    # that says it credits net against a payment equal to gross means one
                    # of the two documents is wrong about this employee.
                    self._flag(t.bank_id, ref, "payroll_basis_mismatch",
                               "%s paid %s, which is the register's %s, not the %s it "
                               "says is credited - not settled"
                               % (ref, t.magnitude,
                                  "gross" if expected == row["net"] else "net", basis),
                               t.magnitude)
                    summary["PAYROLL(BASIS)"] = summary.get("PAYROLL(BASIS)", 0) + 1
                    continue
                link = self.payroll_links.get(key) or {}
                last = money(Decimal(str(link.get("last_amount")))) if link.get("last_amount") else None
                if last is not None and abs(t.magnitude - last) <= money(last * PAYROLL_TOLERANCE):
                    # A KNOWN RELATIONSHIP PAYING WHAT IT PAID LAST MONTH. The register is
                    # out of date, not the payment: settle it and say the register differs.
                    self._flag(t.bank_id, ref, "payroll_register_stale",
                               "%s has been paid %s each period; the register states %s "
                               "%s - settled at the amount paid, the register needs "
                               "updating" % (ref, t.magnitude, expected, basis),
                               abs(t.magnitude - expected))
                    summary["PAYROLL(REGISTER_STALE)"] = summary.get(
                        "PAYROLL(REGISTER_STALE)", 0) + 1
                else:
                    self._flag(t.bank_id, ref, "payroll_amount_out_of_tolerance",
                               "names %s but paid %s against a register %s of %s "
                               "(tolerance %s%%) - NOT settled; a changed salary is a "
                               "question, not a posting"
                               % (ref, t.magnitude, basis, expected,
                                  PAYROLL_TOLERANCE * 100), t.magnitude)
                    summary["PAYROLL(OUT_OF_TOLERANCE)"] = summary.get(
                        "PAYROLL(OUT_OF_TOLERANCE)", 0) + 1
                    continue
            did = uuid.uuid4().hex[:12]
            self.ledger.begin(did, source_of(t))      # no journal entry may exist unattributed
            booked = self._book_employee_cost(t, did, "emp:" + ref, "net_pay",
                                              "PAYROLL " + ref, "", log=False)
            seen.add(t.bank_id)
            matched_refs.add(ref)
            self.processed.add(t.bank_id)
            self.suspense.pop(t.bank_id, None)
            self.payroll_links[key] = {"payroll_ref": ref, "last_amount": str(t.magnitude),
                                       "last_date": t.date,
                                       "times": (self.payroll_links.get(key) or {}).get("times", 0) + 1}
            if basis == "net" and row["net"] and row["gross"]:
                gap += money(row["gross"] - row["net"])
            # route="expense" because that is what this IS - an operating cost settled in
            # cash - and because the route is read by `movements.classify` and
            # `cashflow.ROUTE_ACTIVITY`, each of which declares its mappings in full and
            # reports an unlisted route as UNCLASSIFIED rather than guessing.
            self._log(decision_id=did, ref=t.bank_id, route="expense",
                      standard="IFRS for SMEs 28",
                      paragraph="IFRS for SMEs 28.3/28.4(a) - wages recognised for the "
                                "service rendered",
                      detail="payroll %s settled at %s against a register %s of %s; "
                             "service month %s%s"
                             % (ref, t.magnitude, basis, expected, booked["covers"],
                                ("; " + booked["why"]) if booked["why"] else ""))
            summary["PAYROLL_SETTLEMENT"] = summary.get("PAYROLL_SETTLEMENT", 0) + 1
        if seen or unmatched_people:
            self._save("payroll_links", self.payroll_links)
            self._payroll_consistency(register, notes, matched_refs, unmatched_people,
                                      gap, summary)
        return seen

    def _settle_payroll_batch(self, t, register, notes, summary):
        """One payment for the people who are not listed individually.

        It cannot be matched to a person, and it must not pretend to be: what CAN be
        checked is the headcount the row states against the headcount the register says
        is in the batch, and whether the register gives any figure to check the amount
        against at all. Both answers are recorded with the posting."""
        m = _BATCH_PAT.search(t.description or "")
        stated = int(m.group("n")) if m and m.group("n") else None
        expected = notes.get("batch_headcount")
        did = uuid.uuid4().hex[:12]
        self.ledger.begin(did, source_of(t))
        booked = self._book_employee_cost(
            t, did, "batch", "net_pay",
            "PAYROLL BATCH%s" % ((" %d" % stated) if stated else ""), "", log=False)
        self.processed.add(t.bank_id)
        self.suspense.pop(t.bank_id, None)
        note = "the register states no figure for the batch, so %s cannot be verified" \
               % t.magnitude
        if stated is not None and expected is not None and stated != expected:
            self._flag(t.bank_id, "payroll-batch", "payroll_batch_headcount_mismatch",
                       "the batch pays %d employees; the register says %d are not listed "
                       "individually - one of the two documents is out of date"
                       % (stated, expected), t.magnitude)
            summary["PAYROLL_BATCH(HEADCOUNT)"] = summary.get(
                "PAYROLL_BATCH(HEADCOUNT)", 0) + 1
        self._flag(t.bank_id, "payroll-batch", "payroll_batch_unverifiable", note,
                   t.magnitude)
        self._log(decision_id=did, ref=t.bank_id, route="expense",
                  standard="IFRS for SMEs 28",
                  paragraph="IFRS for SMEs 28.3/28.4(a) - wages recognised for the service "
                            "rendered",
                  detail="consolidated payroll batch of %s%s; %s; service month %s%s"
                         % (t.magnitude,
                            (" for %d employees" % stated) if stated else "", note,
                            booked["covers"],
                            ("; " + booked["why"]) if booked["why"] else ""))
        summary["PAYROLL_BATCH"] = summary.get("PAYROLL_BATCH", 0) + 1
        return True

    def _payroll_consistency(self, register, notes, matched, unmatched_people, gap,
                             summary):
        """Do the register and the bank describe the same workforce?

        An HR budget is not a payroll register, and a register can be a year out of date.
        At Close Router the two shared NOT ONE NAME: eight people on the document, six
        different people in the feed, every month for 25 months - and nothing said so,
        because a register that matches nothing looks exactly like a register nobody
        needed. Both directions are reported, and the payees are counted, never named."""
        never_paid = sorted(set(register) - set(matched))
        if never_paid:
            self._flag("payroll-register", ",".join(never_paid[:6]),
                       "payroll_register_employee_not_paid",
                       "%d employee(s) on the register received no payment in this period: "
                       "%s" % (len(never_paid), ", ".join(never_paid)), ZERO)
            summary["PAYROLL(REGISTER_UNPAID)"] = len(never_paid)
        recurring = [k for k, n in unmatched_people.items() if n >= 2]
        if recurring:
            self._flag("payroll-register", "unregistered-payees",
                       "payroll_payee_not_on_register",
                       "%d individual(s) were paid more than once in this period and "
                       "appear on no register row - the register does not describe who is "
                       "actually being paid" % len(recurring), ZERO)
            summary["PAYROLL(UNREGISTERED_PAYEES)"] = len(recurring)
        if gap > ZERO:
            # THE DEDUCTIONS ARE NOT INVENTED, AND NOT HIDDEN EITHER. Net pay is what left
            # the bank and what is recognised; the PAYE and NI the register implies are
            # somebody else's module, and until it exists this says so out loud.
            self._flag("payroll-register", "paye-nic", "payroll_deductions_not_accrued",
                       "net pay was settled; the register implies %s of PAYE and employee "
                       "NI for the same period, which is NOT accrued" % gap, gap)
            summary["PAYROLL(DEDUCTIONS_NOT_ACCRUED)"] = str(gap)

