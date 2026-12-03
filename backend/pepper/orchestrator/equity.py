"""SHARES ISSUED FOR SOMETHING OTHER THAN CASH — the issuer's side.

Two shapes, one rule: the entity issues its own shares and receives an ASSET or GOODS
AND SERVICES instead of money. No bank row ever shows it, so it arrives as a document or
as the owner telling Pepper, and posts only on approval (assistant/intake.py).

    land from a shareholder        IFRS for SMEs 22.8 (IAS 32 / IAS 16.6): the shares are
                                   measured at the FAIR VALUE of what was received -
                                   Dr Land / Cr Share capital (shares x par) / Cr Share
                                   premium (the rest). Land is never depreciated (17.16).
    credits from an accelerator    IFRS for SMEs 26.7-26.8 (IFRS 2.10): goods or services
                                   received for equity, at their fair value - a right to
                                   future services is an asset (prepayment) until used:
                                   Dr Prepayments / Cr Share capital / Cr Share premium,
                                   released to expense AS THE CREDITS ARE USED, and what is
                                   unused when they expire is written off (founder,
                                   2026-10-08).

NOT IFRS 3. A business combination needs CONTROL of a business; a 10% or 5% stake obtains
none, and these entries are the issuer's, not an acquirer's. Acquisition accounting
(goodwill, the acquiree's identifiable net assets) is a separate module.

THE SHARE REGISTER is the source of the share count. "10% to Company A" means the new
shares are 10% of the shares in issue AFTERWARDS: new = existing x p / (1 - p). The par
value comes from the register; share capital is shares x par and share premium is the
fair value less that. A fair value BELOW the par value of the shares would be an issue at
a discount, which UK company law forbids (Companies Act 2006 s580) - refused, never
posted.

FAIR VALUE IS EVIDENCE, NOT ARITHMETIC. Every issue records where its fair value came
from (a valuation report, the credits' stated cash price). Pepper never estimates one.
"""
import json
import os
import uuid
from decimal import Decimal, ROUND_HALF_UP

from ..ledger import assets as fa
from .money import ZERO, money

REGISTER_FILE = "share_register.json"
SHARE_CAPITAL = "Share capital"
SHARE_PREMIUM = "Share premium"
LAND = "Land"
PREPAYMENTS = "Prepayments"
#: what the shares were exchanged for -> the asset line it lands on
RECEIVED = {"land": LAND, "equipment": "PPE", "credits": PREPAYMENTS}


class EquityMixin:

    # ------------------------------------------------------------ the register
    def _share_register_path(self):
        return os.path.join(self._paths["books"], REGISTER_FILE)

    def share_register(self):
        if getattr(self, "_share_reg", None) is None:
            p = self._share_register_path()
            self._share_reg = (json.load(open(p, encoding="utf-8")) if os.path.exists(p)
                               else {"par_value": None, "shares_in_issue": 0, "issues": []})
        return self._share_reg

    def _save_share_register(self):
        from ..serial import write_json
        write_json(self._share_register_path(), self.share_register(), indent=1,
                   default=str)

    def declare_shares(self, shares_in_issue, par_value, as_of=""):
        """The shares in issue and their par value, as the company's register states them
        (onboarding). A record, not a posting: the capital they represent is already in
        the opening balances."""
        reg = self.share_register()
        reg.update(shares_in_issue=int(shares_in_issue), par_value=str(Decimal(str(par_value))),
                   declared_as_of=str(as_of)[:10])
        self._save_share_register()
        return dict(reg)

    def shares_for_stake(self, stake_pct):
        """New shares that give `stake_pct` of the company AFTER the issue, or None when
        the register does not know the shares in issue. Exact to the share, or the
        rounded number is flagged for confirmation."""
        n = int(self.share_register().get("shares_in_issue") or 0)
        p = Decimal(str(stake_pct)) / 100
        if not n or not 0 < p < 1:
            return None
        exact = Decimal(n) * p / (1 - p)
        shares = int(exact.quantize(Decimal(1), rounding=ROUND_HALF_UP))
        return {"shares": shares, "exact": exact == shares, "existing": n,
                "after": n + shares,
                "stake_after_pct": str((Decimal(shares) / (n + shares) * 100)
                                       .quantize(Decimal("0.01")))}

    # ------------------------------------------------------------ the issue
    def plan_share_issue(self, received, fair_value, shares=None, stake_pct=None):
        """-> the entry an issue WOULD post, or {"refused": why}. Nothing posts."""
        reg = self.share_register()
        if received not in RECEIVED:
            return {"refused": "Pepper records shares issued for land, equipment or credits"}
        if not reg.get("par_value"):
            return {"refused": "the par value of the shares is not in the share register"}
        fv = money(Decimal(str(fair_value or 0)))
        if fv <= 0:
            return {"refused": "a fair value is needed - Pepper never estimates one"}
        count = None
        if shares:
            count = {"shares": int(shares), "exact": True}
        elif stake_pct:
            count = self.shares_for_stake(stake_pct)
            if count is None:
                return {"refused": "the shares in issue are not in the share register, so "
                                   "%s%% cannot be turned into a number of shares" % stake_pct}
        else:
            return {"refused": "how many shares are issued (or what stake) is needed"}
        par = Decimal(reg["par_value"])
        capital = money(Decimal(count["shares"]) * par)
        if capital > fv:
            return {"refused": "%s shares at par %s is %s, more than the %s received: an "
                               "issue at a discount, which company law forbids"
                               % (count["shares"], par, capital, fv)}
        return dict(count, received=received, account=RECEIVED[received],
                    fair_value=str(fv), share_capital=str(capital),
                    share_premium=str(fv - capital), par_value=str(par))

    def issue_shares_for_non_cash(self, issue_id, date, received, fair_value, fv_source,
                                  shares=None, stake_pct=None, holder="", description="",
                                  expense_account=None, expires=None, source="declared"):
        """Post an approved issue. Idempotent by issue_id. -> the plan, with `posted`."""
        reg = self.share_register()
        if any(i["issue_id"] == issue_id for i in reg["issues"]):
            return {"posted": False, "duplicate": True, "issue_id": issue_id}
        plan = self.plan_share_issue(received, fair_value, shares, stake_pct)
        if plan.get("refused"):
            return dict(plan, posted=False)
        if received == "credits" and not expense_account:
            return {"posted": False, "refused": "what the credits will be used for decides "
                                                "where their cost lands - it is needed"}
        if not str(fv_source or "").strip():
            return {"posted": False, "refused": "where the fair value comes from is needed"}
        day = str(date)[:10]
        self.period_gate.require_source_date(day, "share issue %s" % issue_id)
        fv, cap, prem = (Decimal(plan["fair_value"]), Decimal(plan["share_capital"]),
                         Decimal(plan["share_premium"]))
        did = uuid.uuid4().hex[:12]
        self.ledger.begin(did, {"kind": "declaration",
                                "legs": [{"account_id": "", "ref": "shares:%s" % issue_id}]})
        legs = [(plan["account"], fv, "dr"), (SHARE_CAPITAL, cap, "cr")]
        if prem:
            legs.append((SHARE_PREMIUM, prem, "cr"))
        self.ledger.post(day, "Shares issued to %s for %s" % (holder or "a shareholder",
                                                             description or received), *legs)
        if received in ("land", "equipment"):
            land = received == "land"
            self.assets.add(fa.Asset(
                "shares:%s" % issue_id, description=(description or received)[:60],
                asset_class="land_and_buildings" if land else "plant_and_equipment",
                cost=fv, acquired=day, life_months=0 if land else self.cfg.ppe_life_months,
                bank_id="", basis="received for shares - fair value (IFRS for SMEs 22.8)"))
            if not land:
                self.register.add_monthly("dep:shares:%s" % issue_id, day,
                                          self.cfg.ppe_life_months, fv, "Depreciation",
                                          "Accumulated depreciation",
                                          "depreciation %s" % (description or "")[:30])
        rec = dict(plan, issue_id=issue_id, date=day, holder=holder,
                   description=description, fv_source=fv_source, source=source,
                   decision=did, expense_account=expense_account,
                   expires=str(expires)[:10] if expires else None,
                   remaining=str(fv) if received == "credits" else None, used=[])
        reg["issues"].append(rec)
        reg["shares_in_issue"] = int(reg.get("shares_in_issue") or 0) + int(plan["shares"])
        self._save_share_register()
        self._log(decision_id=did, ref="shares:%s" % issue_id,
                  route="share_issue_non_cash", standard="IFRS for SMEs",
                  paragraph=("26.7-26.8 goods or services received for equity, at their "
                             "fair value" if received == "credits" else
                             "22.8 equity issued for a non-cash asset, at the fair value of "
                             "the asset received"),
                  detail="%s shares (par %s) to %s for %s: fair value %s (%s) - share "
                         "capital %s, share premium %s"
                         % (plan["shares"], plan["par_value"], holder or "?",
                            description or received, fv, fv_source, cap, prem))
        return dict(rec, posted=True)

    # ------------------------------------------------------------ the credits
    def _credit_issue(self, issue_id):
        return next((i for i in self.share_register()["issues"]
                     if i["issue_id"] == issue_id and i["received"] == "credits"), None)

    def use_share_credits(self, issue_id, amount, date, ref):
        """Credits received for shares, used: their cost moves from the prepayment to the
        expense the issue named, never more than is left. Idempotent by ref."""
        rec = self._credit_issue(issue_id)
        if rec is None:
            raise KeyError("no credits issue %s" % issue_id)
        if any(u["ref"] == ref for u in rec["used"]):
            return {"posted": False, "duplicate": True}
        left = Decimal(rec["remaining"])
        amt = min(money(Decimal(str(amount))), left)
        if amt <= 0:
            return {"posted": False, "remaining": str(left)}
        day = str(date)[:10]
        did = uuid.uuid4().hex[:12]
        self.ledger.begin(did, {"kind": "declaration",
                                "legs": [{"account_id": "", "ref": "credits:%s" % ref}]})
        self.ledger.post(day, "Credits used - %s" % (rec["description"] or rec["holder"]),
                         (rec["expense_account"], amt, "dr"), (PREPAYMENTS, amt, "cr"))
        rec["remaining"] = str(left - amt)
        rec["used"].append({"ref": ref, "date": day, "amount": str(amt)})
        self._save_share_register()
        self._log(decision_id=did, ref="credits:%s" % ref, route="share_credits_used",
                  standard="IFRS for SMEs", paragraph="26.7 - the services are consumed",
                  detail="%s of credits used (%s left)" % (amt, rec["remaining"]))
        return {"posted": True, "amount": str(amt), "remaining": rec["remaining"]}

    def expire_share_credits(self, as_of):
        """Credits unused on their expiry date will never give a service: written off to
        the expense they were for. -> [(issue_id, amount)]."""
        out = []
        for rec in self.share_register()["issues"]:
            if rec.get("received") != "credits" or not rec.get("expires"):
                continue
            left = Decimal(rec.get("remaining") or 0)
            if left <= 0 or rec["expires"] > str(as_of)[:10]:
                continue
            did = uuid.uuid4().hex[:12]
            self.ledger.begin(did, {"kind": "declaration", "legs": [
                {"account_id": "", "ref": "credits-expired:%s" % rec["issue_id"]}]})
            self.ledger.post(rec["expires"], "Unused credits expired - %s"
                             % (rec["description"] or rec["holder"]),
                             (rec["expense_account"], left, "dr"), (PREPAYMENTS, left, "cr"))
            rec["remaining"] = "0.00"
            rec["used"].append({"ref": "expired", "date": rec["expires"], "amount": str(left)})
            self._log(decision_id=did, ref="credits-expired:%s" % rec["issue_id"],
                      route="share_credits_expired", standard="IFRS for SMEs",
                      paragraph="26.7 / 2.27 - no future service: no longer an asset",
                      detail="%s of unused credits written off on expiry" % left)
            out.append((rec["issue_id"], str(left)))
        if out:
            self._save_share_register()
        return out
