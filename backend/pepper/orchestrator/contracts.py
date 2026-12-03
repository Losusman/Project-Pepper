"""CONTRACTS — the arrangements a bank feed can never tell you about.

A lease, a mortgage and an asset disposal are not transactions; they are contracts that
EMIT transactions. They arrive by declaration or by document, they create schedules that
post for years, and the feed afterwards only ever shows the cash.

Everything here writes through `self.ledger`, so entries stay attributed and hash-chained
exactly as before the split.
"""
import json
import os
import uuid

from decimal import Decimal

from ..ledger import assets as fa
from ..ledger import leases as lz
from .money import ZERO, money, _month_after
from .accountability import governed


class ContractsMixin:
    @governed("answer", target=lambda a, k: k.get("lease_id") or (a[0] if a else ""))
    def recognise_lease(self, lease_id, payment, months, timing="advance",
                        annual_rate=None, risk_free=None, spread=None,
                        asset="", lessor="", purchase_option=False, low_value=False,
                        commencement="", initial_direct_costs="0",
                        incentives_received="0", restoration="0", account_id=""):
        """Recognise a lease at commencement — IFRS 16.22, or take the 16.5 exemption.

        A LEASE IS NOT A BANK ROW. It arrives as a contract, so this is a declaration the
        owner or a document makes, exactly like a loan facility. What the bank feed then
        shows is the monthly payment, and that settles against the liability this creates.

        Returns the decision, including whether the rate was PROVISIONAL and the question
        to put to the owner if so."""
        ok, why = lz.exempt(months, low_value=low_value, purchase_option=purchase_option,
                            policy_low_value=bool(getattr(self.cfg, "lease_low_value_election",
                                                          False)))
        if ok:
            # 16.6: expensed straight-line. No asset, no liability, and the ELECTION is
            # recorded — a lease kept off the balance sheet by choice must be visible as
            # a choice, not as an absence.
            did = uuid.uuid4().hex[:12]
            self._log(decision_id=did, ref=lease_id, route="lease_exempt",
                      standard="IFRS 16", paragraph=why,
                      detail="%s x %s months expensed straight-line" % (payment, months))
            return {"recognised": False, "why": why, "monthly_expense": money(Decimal(str(payment)))}

        rate, basis, provisional = (Decimal(str(annual_rate)), "rate stated in the agreement", False)             if annual_rate is not None else lz.ibr(risk_free=risk_free, spread=spread)
        if rate is None:
            self._flag(lease_id, asset, "lease_unmeasurable", basis, Decimal(str(payment)))
            return {"recognised": False, "why": basis, "ask": lz.rate_question(asset, months)}

        liability = lz.liability(payment, rate, months, timing)
        paid_now = Decimal(str(payment)) if timing == "advance" else ZERO
        rou = lz.rou_cost(liability, paid_at_commencement=paid_now,
                          initial_direct_costs=initial_direct_costs,
                          incentives_received=incentives_received, restoration=restoration)
        did = uuid.uuid4().hex[:12]
        # A PAYMENT AT COMMENCEMENT LEFT A REAL ACCOUNT. `account_id` names it; without
        # one the ledger refuses the cash line rather than crediting a "Bank" no
        # statement carries (the phantom that absorbed £717k of prepayments).
        self.ledger.begin(did, {"kind": "declaration",
                                "legs": [{"account_id": account_id,
                                          "ref": "lease:%s" % lease_id}]})
        legs = [("Right-of-use assets", rou, "dr"),
                ("Lease liabilities (non-current)", liability, "cr")]
        if paid_now:
            legs.append((self.cash_gl_of(account_id), paid_now, "cr"))
        self.ledger.post(commencement or "1900-01-01",
                         "LEASE COMMENCEMENT " + (asset or lease_id)[:30], *legs)
        sched = lz.schedule(payment, rate, months, timing)
        start = (commencement or "1900-01-01")[:10]

        # THE LEASE MUST UNWIND, or it is recognised once and then frozen — an asset that
        # never depreciates and a liability that never falls, both wrong by a little more
        # every month while the accounts still balance.
        #
        # Two schedules on two different shapes (16.31/32 straight line, 16.36/37 reducing
        # balance), so they register differently. Depreciation is `add_monthly`; interest
        # is one dated leg per period, because a reducing balance has a different amount
        # every time and averaging it would misstate every period except the middle one.
        self.register.add_monthly("leasedep:" + lease_id, start, int(months), rou,
                                  "Depreciation", "Accumulated depreciation — ROU",
                                  memo="IFRS 16.31/32 %s" % (asset or lease_id)[:40])
        for period, _open, _pay, interest, _close in sched:
            if interest <= 0:
                continue
            self.register.add_on("leaseint:%s:%d" % (lease_id, period),
                                 _month_after(start, period), interest,
                                 "Interest expense", "Lease liabilities (non-current)",
                                 memo="IFRS 16.36/37 period %d" % period)

        # WHAT THE BANK FEED WILL SHOW. The payment settles this liability, and without a
        # way back to the lease it lands on the merchant path and becomes an expense —
        # rent recognised twice, once as depreciation and interest, once as a supplier.
        # A PER-LEASE SUBLEDGER, not just a payment matcher.
        #
        # The GL carries ONE "Lease liabilities" line for every lease in the business, so
        # a termination cannot be posted from it: 16.46(a) needs THIS lease's liability
        # and THIS lease's accumulated depreciation. Same reason PPE needed an asset
        # register. The control is the roll-up of these, asserted and never plugged.
        self.leases[lease_id] = {
            "asset": asset, "payment": str(money(Decimal(str(payment)))),
            "months": int(months), "timing": timing, "commencement": start,
            "lessor": (lessor or asset or "").lower(),
            "gl": "Lease liabilities (non-current)",
            "rou_cost": str(rou), "accumulated_depreciation": "0.00",
            "liability": str(liability), "status": "active"}
        self._save("leases", self.leases)

        self.register.flush()              # a declaration is a single act: written now
        out = {"recognised": True, "liability": liability, "rou": rou,
               "rate": str(rate), "provisional": provisional, "basis": basis,
               "monthly_depreciation": lz.depreciation(rou, months),
               "schedule": sched}
        if provisional:
            # ACT, THEN ASK. The lease is on the balance sheet — 16.22 requires that — but
            # the rate is knowably too low and the error runs one way, so the owner is
            # asked and the entry is marked for remeasurement rather than left to settle.
            out["ask"] = lz.rate_question(asset or lease_id, months, rate)
            self._flag(lease_id, asset, "lease_rate_provisional",
                       out["ask"]["ask"], liability)
        self._log(decision_id=did, ref=lease_id, route="lease_commencement",
                  standard="IFRS 16", paragraph="IFRS 16.22/24/26",
                  detail="ROU %s / liability %s at %s%s"
                         % (rou, liability, rate, " (PROVISIONAL)" if provisional else ""))
        return out

    def _lease_move(self, lease_id, field, amount):
        """Move one lease's own balance. Silent on an unknown lease — a leg for a lease
        that is not in the register is a finding for the close, not a crash mid-tick."""
        L = self.leases.get(lease_id)
        if L is None:
            return
        L[field] = str(money(Decimal(L.get(field, "0")) + Decimal(str(amount))))

    def terminate_lease(self, lease_id, when, termination_payment="0", reason="",
                        account_id=""):
        """End a lease early — IFRS 16.46(a).

            Dr  Lease liability              what is still owed on THIS lease
            Dr  Accumulated depreciation     what has been charged on THIS lease
                Cr  Right-of-use asset       the gross cost
                Cr  Bank                     any termination payment
                Cr  Gain on termination      the balance

        The balancing figure is the gain or loss, and 16.46(a) is explicit that it goes to
        profit or loss. It arises because the liability and the asset were never the same
        number after day one: the liability unwinds on a reducing balance while the asset
        depreciates straight line, so at any point before the end they have drifted apart —
        and that drift, plus whatever it costs to walk away, IS the result.

        Both schedules stop. A termination that cancelled only the depreciation would keep
        charging interest on a liability that no longer exists, and one that cancelled only
        the interest would keep depreciating an asset the entity no longer has the right to
        use. Neither would look wrong on the face of the accounts.

        A gain here is NOT revenue, for the same reason a disposal gain is not (IAS 16.68,
        and IAS 1.34 on not offsetting) — it goes to other income."""
        L = self.leases.get(lease_id)
        if L is None:
            return {"posted": False, "why": "no lease %r" % lease_id}
        if L.get("status") != "active":
            return {"posted": False, "why": "%s is already %s" % (lease_id, L.get("status"))}
        liability = money(Decimal(L.get("liability", "0")))
        accum = money(Decimal(L.get("accumulated_depreciation", "0")))
        rou = money(Decimal(L.get("rou_cost", "0")))
        paid = money(Decimal(str(termination_payment or 0)))
        result = money(liability + accum - rou - paid)

        legs = []
        if liability:
            legs.append((L["gl"], liability, "dr"))
        if accum:
            legs.append(("Accumulated depreciation — ROU", accum, "dr"))
        legs.append(("Right-of-use assets", rou, "cr"))
        if paid:
            legs.append((self.cash_gl_of(account_id), paid, "cr"))
        if result > 0:
            legs.append(("Other income — gain on lease termination", result, "cr"))
        elif result < 0:
            legs.append(("Other expense — loss on lease termination", -result, "dr"))

        did = uuid.uuid4().hex[:12]
        self.ledger.begin(did, {"kind": "declaration",
                                "legs": [{"account_id": account_id,
                                          "ref": "lease-end:%s" % lease_id}]})
        self.ledger.post(str(when)[:10],
                         "LEASE TERMINATION " + (L.get("asset") or lease_id)[:30], *legs)
        cancelled = (self.register.cancel("leasedep:" + lease_id, reason or "terminated")
                     + self.register.cancel("leaseint:" + lease_id, reason or "terminated"))
        L["status"], L["terminated_on"] = "terminated", str(when)[:10]
        L["liability"], L["accumulated_depreciation"], L["rou_cost"] = "0.00", "0.00", "0.00"
        self._save("leases", self.leases)
        self._log(decision_id=did, ref=lease_id, route="lease_termination",
                  standard="IFRS 16", paragraph="IFRS 16.46(a) — derecognise on termination; "
                                                "gain or loss to profit or loss",
                  detail="liability %s + accum dep %s - ROU %s - payment %s = %s %s; "
                         "%d schedule legs cancelled"
                         % (liability, accum, rou, paid,
                            "gain" if result > 0 else "loss", abs(result), cancelled))
        return {"posted": True, "liability": liability, "accumulated_depreciation": accum,
                "rou": rou, "payment": paid, "result": result,
                "gain": result if result > 0 else ZERO,
                "loss": -result if result < 0 else ZERO,
                "legs_cancelled": cancelled}

    def dispose_asset(self, asset_id, proceeds, when, bank=None, reason="", source=None):
        """Sell or scrap an asset — IAS 16.67-71.

            recorded in PPE -> carrying value -> sold -> transaction price
                            -> gain or loss -> OTHER INCOME

        The balancing figure is the gain or loss BECAUSE the other three numbers are
        facts: what it cost, what has been charged against it, and what somebody paid.
        Nothing is estimated.

        Two things happen that a single "PPE" balance could never do. The asset's own
        accumulated depreciation is released — not an average, not a share of the control
        account, but the amount charged on THIS asset. And its future depreciation legs
        are cancelled, because a schedule registered at acquisition has no idea the asset
        has left and would otherwise charge depreciation on it forever."""
        a = self.assets.get(asset_id)
        if a is None:
            return {"posted": False, "why": "no asset %r in the register" % asset_id}
        if a.status == fa.DISPOSED:
            return {"posted": False, "why": "%s was disposed on %s" % (asset_id, a.disposed_on)}
        # `source` is the bank row the proceeds arrived on (or the parked row being
        # answered); its account is the cash leg. `bank` stays for a non-cash counter
        # such as Suspense.
        legs_src = (source or {}).get("legs") or []
        cash = bank or self.cash_gl_of(legs_src[0].get("account_id", "") if legs_src else "")
        legs, cv, result = fa.disposal_legs(a, proceeds, bank=cash)
        did = uuid.uuid4().hex[:12]
        self.ledger.begin(did, source)
        self.ledger.post(str(when)[:10], "DISPOSAL " + (a.description or asset_id)[:34], *legs)
        self.assets.dispose(asset_id, proceeds, when)
        cancelled = self.register.cancel("dep:" + asset_id,
                                         "asset disposed %s" % str(when)[:10])
        self._log(decision_id=did, ref=asset_id, route="disposal",
                  standard="IAS 16", paragraph="IAS 16.67-71 (gain/loss on derecognition; "
                                               "16.68 — NOT revenue)",
                  detail="cost %s less accum dep %s = carrying %s; proceeds %s -> %s %s; "
                         "%d future depreciation legs cancelled"
                         % (a.cost, a.accumulated_depreciation, cv, proceeds,
                            "gain" if result > 0 else "loss", abs(result), cancelled))
        return {"posted": True, "carrying_value": cv, "result": result,
                "gain": result if result > 0 else ZERO,
                "loss": -result if result < 0 else ZERO,
                "legs_cancelled": cancelled, "reason": reason}

    def backfill_assets(self, apply=False):
        """Rebuild the fixed asset register from the journal — for books that predate it.

        The register was added after the engine had been posting PP&E for months, so live
        books carry assets the register has never heard of. The new roll-up invariant
        found exactly that on its first run: PPE 2,099.00 in the ledger, 0.00 in the
        register.

        The journal is the authority, so the register is reconstructed FROM it: every
        decision routed `capitalise` that debits PPE is an asset, and the depreciation
        already charged against it is the sum of its own schedule's ticks. Nothing is
        estimated and nothing is posted — this writes the register only, and the invariant
        it satisfies is the same one that will catch it if the reconstruction is wrong.

        `apply=False` reports what it would do. Idempotent: an asset already in the
        register is left alone."""
        entries = []
        jp = os.path.join(self._paths["books"], "journal.jsonl")
        if os.path.exists(jp):
            with open(jp, encoding="utf-8") as fh:
                for line in fh:
                    if line.strip():
                        entries.append(json.loads(line))
        routes = {d.get("decision_id"): d for d in self._decisions()}

        charged = {}                       # schedule key -> depreciation already posted
        for e in entries:
            nar = str(e.get("narrative", ""))
            if not nar.startswith("[tick:dep:"):
                continue
            key = nar[10:].split("]", 1)[0]
            for acct, amt, side in e.get("lines", []):
                if acct == "Accumulated depreciation" and side == "cr":
                    charged[key] = charged.get(key, ZERO) + Decimal(str(amt))

        found = []
        for e in entries:
            d = routes.get(e.get("did")) or {}
            if d.get("route") != "capitalise":
                continue
            cost = sum((Decimal(str(a)) for acct, a, side in e.get("lines", [])
                        if acct == "PPE" and side == "dr"), ZERO)
            if cost <= 0:
                continue
            key = str(d.get("ref") or e.get("did"))
            if self.assets.get(key) is not None:
                continue                   # already known — idempotent
            found.append({"asset_id": key, "description": str(e.get("narrative", ""))[:60],
                          "cost": str(money(cost)), "acquired": str(e.get("date", ""))[:10],
                          "accumulated_depreciation": str(money(charged.get(key, ZERO)))})
        if apply:
            for a in found:
                self.assets.add(fa.Asset(
                    a["asset_id"], description=a["description"],
                    asset_class=fa.CLASSES[1], cost=a["cost"], acquired=a["acquired"],
                    life_months=self.cfg.ppe_life_months,
                    accumulated_depreciation=a["accumulated_depreciation"],
                    bank_id=a["asset_id"], basis="backfilled from the journal"), save=False)
            if found:
                self.assets._save()
        return {"applied": bool(apply), "assets": found}
