"""PASS ONE — the claims made across the WHOLE BATCH, before any row is judged.

A transfer only exists when both legs are in view at once, so these run over every row
first. Anything they consume never reaches the merchant resolver: a caption on an internal
movement is an invented expense, and a lease payment booked as rent charges the same lease
twice.

Split out of `pipeline.py` unchanged. The seam is real — these three methods share only
`self.accounts`, `self.ledger` and the summary dict — and it was chosen because the
whole-company test crosses it, so a break here fails loudly rather than subtly.
"""
import uuid

from decimal import Decimal

from ..ledger import mortgage as mtg
from ..fer import transfers as tfr
from .money import ZERO, money


class SettlementMixin:
    def _own_names(self):
        """The names this business is known by on a bank statement — legal name first,
        then any trading names. Empty by default, so an install that never onboarded a
        name behaves exactly as before rather than matching everything."""
        names = [getattr(self.cfg, "legal_name", "") or ""]
        names += list(getattr(self.cfg, "trading_names", ()) or ())
        return [n for n in names if str(n).strip()]

    def _settle_transfers(self, allrows, summary):
        """Post own-account movements and return the bank_ids they consumed."""
        handled = set()
        for out, inn, event in tfr.find_pairs(allrows, self.accounts):
            src, dst = self.accounts.get(out.account_id), self.accounts.get(inn.account_id)
            did = uuid.uuid4().hex[:12]
            self.ledger.begin(did)      # no journal entry may exist unattributed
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
            # ONE LEG EVIDENCED. The description names another of the entity's own
            # accounts but that account's feed was not supplied, so the other half is
            # unproven. It posts through TRANSIT rather than being called a completed
            # transfer — and transit must zero at close, which is what turns a missing
            # feed into a visible question instead of a silent hole.
            own = self.bank_gl(t)
            did = uuid.uuid4().hex[:12]
            self.ledger.begin(did)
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
            if event == mtg.ESCROW_OUT:
                legs = mtg.release_escrow(amount, t.description)
                basis = "escrow released as the cost is incurred"
            else:
                asset = None            # an ADVANCE needs the asset named; see mortgage.py
                legs = mtg.legs(event, amount, acct.gl, bank=self.bank_gl(t), asset=asset)
                basis = (mtg.TEMPLATES.get(event) or (None, None, ""))[2]
            if not legs:
                # UNKNOWN, or an event that cannot be posted without a fact we do not have.
                # Parked with the reason, never defaulted into the asset or the P&L.
                self._flag(t.bank_id, acct.account_id, "lender_statement_unposted",
                           "%s on %s: %s" % (event, acct.gl, t.description[:60]), amount)
                summary["LENDER(PARKED)"] = summary.get("LENDER(PARKED)", 0) + 1
                self.processed.add(t.bank_id)
                continue
            did = uuid.uuid4().hex[:12]
            self.ledger.begin(did)
            self.ledger.post(t.date, event + " " + t.description[:30], *legs)
            self.processed.add(t.bank_id)
            self._log(decision_id=did, ref=t.bank_id, route="lender_statement",
                      standard="IFRS 9 / IAS 23", paragraph=basis,
                      detail="%s %s on %s" % (event, amount, acct.gl))
            summary[event] = summary.get(event, 0) + 1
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
                self.ledger.begin(did)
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
