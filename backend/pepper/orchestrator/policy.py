"""Two company policies the engine applies, records, and never silently bends.

1. THE CAPITALISATION POLICY — IAS 16.9 aggregation of individually insignificant items.

   IAS 16 has no minimum amount, and a company is still entitled to a capitalisation
   policy (IAS 8.10, materiality under IAS 1.31). The engine had deleted the policy
   instead of recording it: below its identifier's cap, anything tangible that lasts
   more than a year went to PPE, which is how a £9.48 purchase became a fixed asset
   and 190 assets under £2,500 sat on Close Router's register.

   The founder's rule (2026-09-29): the floor is £250, applied as IAS 16.9 permits -
   by aggregating individually insignificant items and applying the recognition
   criteria to their combined value, not to the bank payment and not to the unit.
   One £249 chair is an expense. Ten £249 chairs are a £2,490 group of like assets:
   expensing them would misrepresent the business, so the group is capitalised and
   depreciated as one (IAS 16.9 - "it may be appropriate to aggregate individually
   insignificant items ... and to apply the criteria to the aggregate value").

       one purchase >= floor, PPE in nature      -> capitalise (one asset or one batch)
       one purchase <  floor                     -> expense under the policy, remembered
       like purchases from the same supplier     -> grouped: once the group reaches the
         within GROUP_WINDOW_DAYS reach the floor   floor it is capitalised, and the
                                                    earlier members are brought across
                                                    from expense by correcting entries
       a component of an asset already on the    -> outside the floor (IAS 16.13): it is
         register                                   judged at the level of that asset

   Only purchases the engine has already judged PPE IN NATURE can join a group.
   Consumables never aggregate into an asset because they were bought together.

   SIGNIFICANCE IS A JUDGEMENT, NOT A NUMBER ANYONE DECLARES (founder, 2026-10-03).
   A fixed floor treats a £500 cable and a £1,000 table and chair the same way, and a
   £1,200 laptop the same at a seven-person start-up and a company spending £20m a year.
   So the floor above is only the point below which NOTHING is significant; above it the
   engine judges, as an accountant would, from two things it can see:

     what the item IS   a durable thing standing on its own (a desk, a server, a laptop),
                        or something serving another thing / used up (a cable, toner) -
                        from the item identifier, or from a supplier that MAKES lasting
                        goods; a RETAILER's line (Currys, Apple, IKEA, Amazon) cannot say
                        which, so there the item is unidentified
     how big it is      against THIS company's own scale - its operating cost run-rate,
                        read from its own books: trivial below one ten-thousandth of a
                        year's costs, plainly significant from one thousandth

       trivial for this company               -> expense (IAS 1.31 / IAS 8.8), grouped
       a lasting standalone item, not trivial -> capitalise (IAS 16.6/7)
       plainly significant                    -> capitalise
       not trivial, item unidentified         -> ASK what was bought - never guessed
       a consumable or accessory              -> never capital (decided upstream)

   The yardsticks are Pepper's own, written into every decision with the scale they
   came from, so a reader can see the judgement and overturn any one of them.

2. THE R&D PURPOSE QUESTION.

   A cost the classifier puts in Research and development is a claim about what the
   BUSINESS is doing, not about the vendor, and the bank line cannot evidence it. So the
   inbox asks once per supplier, plainly: "are you building something with this?"
   "No - it's a normal running cost" posts a correcting entry out of R&D into the
   operating function, and every later cost from that supplier goes straight there.
   "Yes" keeps it in R&D, expensed (IAS 38.68) - capitalising development needs the
   six IAS 38.57 criteria demonstrated at project level, which is deliberately not
   this module's job. UK R&D tax relief is out of scope by decision.
"""
import io
import json
import os
import uuid
from datetime import date, timedelta
from decimal import Decimal

from ..ledger import assets as fa
from ..ledger import expense_engine as ee
from .money import ZERO, money
from .accountability import governed

GROUP_WINDOW_DAYS = 31
#: Pepper's yardsticks for "trivial" and "plainly significant", as fractions of the
#: company's own annual operating costs (see SIGNIFICANCE IS A JUDGEMENT above)
TRIVIAL_SHARE = Decimal("0.0001")
SIGNIFICANT_SHARE = Decimal("0.001")
#: books younger than this have no run-rate worth judging by: the floor is used alone
MIN_HISTORY_DAYS = 28
#: a supplier that MAKES lasting goods, and the goods - its line says what was bought
_MAKER = ("manufacturer", "maker", "integrator", "installer", "specialist")
_DURABLE = ("furniture", "computer", "server", "hardware", "machinery", "equipment",
            "audio visual", "av ", "video conferencing", "vehicle", "printer", "desk",
            "chair", "workstation")
#: a supplier selling across categories: its line cannot say what was bought
_MIXED = ("retail", "store", "marketplace", "e-commerce", "+ services", "multi")
#: expense lines that are not running costs
_NOT_RUNNING = ("Depreciation", "Foreign exchange gains/(losses)", "Suspense")


def supplier_nature(profile):
    """'standalone' when the supplier makes lasting goods, 'mixed' when it sells across
    categories, 'unknown' when the evidence says neither."""
    p = profile or {}
    btype = str(p.get("business_type") or "").lower()
    offer = " ".join([btype] + [str(s).lower() for s in (p.get("sells") or [])]) + " "
    if any(m in btype for m in _MIXED):
        return "mixed"
    if any(m in btype for m in _MAKER) and any(d in offer for d in _DURABLE):
        return "standalone"
    return "unknown"
RD_ACCOUNT = "Research and development"
#: the drivers that mark a cost as part of an asset ALREADY on the register
_COMPONENT_MARKERS = ("16.13", "replacement", "attach", "subsequent")


def _d(s):
    y, m, dd = (int(x) for x in str(s)[:10].split("-"))
    return date(y, m, dd)


class PolicyMixin:

    # ------------------------------------------------------------ state
    def _policy_books(self):
        if getattr(self, "_policy_state", None) is None:
            path = os.path.join(self._paths["books"], "policy_state.json")
            state = {"groups": {}, "pending": {}, "rd": {"answers": {}, "pending": {}}}
            if os.path.exists(path):
                try:
                    with io.open(path, encoding="utf-8") as fh:
                        state.update(json.load(fh))
                except (IOError, ValueError):
                    pass
            self._policy_state = state
        return self._policy_state

    def _save_policy_books(self):
        from .. import serial as sz
        sz.write_json(os.path.join(self._paths["books"], "policy_state.json"),
                      self._policy_books(), indent=1, default=str)

    def significance_levels(self):
        """(trivial, significant, basis) for THIS company, from its own books.

        Scale is the annualised operating cost run-rate: expense lines posted so far,
        over the days the books have run. Too young to judge by -> the floor alone, and
        ten floors for plainly significant."""
        floor = money(Decimal(str(self.cfg.capitalisation_floor)))
        days, run = 0, ZERO
        dates = [str(d)[:10] for d, _n, _l in self.ledger.journal if d]
        if dates:
            days = (_d(max(dates)) - _d(min(dates))).days + 1
            run = sum((self.ledger.balance(a) for a, f in self.ledger.coa.items()
                       if f == "expense" and a not in _NOT_RUNNING), ZERO)
        if days < MIN_HISTORY_DAYS or run <= 0:
            return floor, floor * 10, ("the books are too young to judge scale by; the "
                                       "%s floor applies" % floor)
        annual = money(run * Decimal(365) / Decimal(days))
        trivial = max(floor, money(annual * TRIVIAL_SHARE))
        significant = max(trivial * 10, money(annual * SIGNIFICANT_SHARE))
        return trivial, significant, ("operating costs run at %s a year over %d days of "
                                      "books: trivial below %s, plainly significant from %s"
                                      % (annual, days, trivial, significant))

    def capitalisation_policy(self):
        """The effective policy, as it is applied - written into every decision it touches."""
        return {"floor": str(money(Decimal(str(self.cfg.capitalisation_floor)))),
                "unit": "IAS 16.9 - individually insignificant items aggregated, recognition "
                        "criteria applied to their combined value",
                "group_window_days": GROUP_WINDOW_DAYS,
                "outside_the_floor": ["components of an asset already on the register "
                                      "(IAS 16.13)", "deposits", "prepayments"],
                "basis": "IAS 8.10 accounting policy; materiality IAS 1.31"}

    def record_policy(self):
        """Persist the effective policy beside the books, where a reader can see it.

        `bind_entity` changed the floor in memory only, so the saved configuration kept
        saying £250 while a run applied £2,500 - and no decision said which. The policy
        in force is now a file in the books and a line in every decision it decides."""
        from .. import serial as sz
        path = os.path.join(self._paths["books"], "policy.json")
        want = {"capitalisation": self.capitalisation_policy()}
        # ONLY WHEN IT CHANGES. Opening the books is a read; a start-up that writes marks
        # the books modified, and the web API's engine cache then rebuilds the engine on
        # every request because the books look newer than the engine it holds.
        try:
            with io.open(path, encoding="utf-8") as fh:
                if json.load(fh) == want:
                    return
        except (IOError, OSError, ValueError):
            pass
        sz.write_json(path, want, indent=1)

    # ------------------------------------------------ capitalisation
    def _apply_capitalisation_policy(self, cp, amt, dt, driver, nature="standalone"):
        """-> (verdict, note, members) for a purchase already judged PPE in nature.

        verdict: "capitalise" | "group" | "expense" | "ask". `members` are the earlier
        trivial purchases the group brings across (only for "group"). `nature` is what is
        known of the ITEM: 'standalone', or 'mixed' / 'unknown' when the line cannot say
        what was bought (see SIGNIFICANCE IS A JUDGEMENT)."""
        floor, significant, scale = self.significance_levels()
        # written down the first time it decides anything (a no-op once it matches) -
        # never on opening the books, which must stay a read
        self.record_policy()
        if any(m in str(driver or "").lower() for m in _COMPONENT_MARKERS):
            return ("capitalise", "component of an asset already on the register - "
                    "judged at the level of that asset, outside the %s floor (IAS 16.13)"
                    % floor, [])
        if amt >= significant:
            return ("capitalise", "%s is plainly significant for this company (%s) - "
                    "capitalised (IAS 16.7)" % (amt, scale), [])
        if amt >= floor and nature == "standalone":
            return ("capitalise", "%s is a lasting standalone item and not trivial for this "
                    "company (%s) - capitalised (IAS 16.6/7); like items on one purchase "
                    "are aggregated (IAS 16.9)" % (amt, scale), [])
        if amt >= floor:
            return ("ask", "%s is not trivial for this company (%s) but the line cannot "
                    "say what was bought - a lasting item is an asset, accessories and "
                    "supplies are a cost; asked, never guessed" % (amt, scale), [])
        state = self._policy_books()
        today = _d(dt)
        pool = [m for m in state["pending"].get(cp, [])
                if not m.get("grouped")
                and 0 <= (today - _d(m["date"])).days <= GROUP_WINDOW_DAYS]
        total = money(amt + sum((Decimal(m["amount"]) for m in pool), ZERO))
        if pool and total >= floor:
            return ("group", "%d like purchase(s) from the same supplier within %d days "
                    "total %s, past the %s this company treats as trivial - individually "
                    "insignificant items "
                    "aggregated and capitalised on their combined value (IAS 16.9)"
                    % (len(pool) + 1, GROUP_WINDOW_DAYS, total, floor), pool)
        return ("expense", "%s is trivial for this company (%s) and no like purchase "
                "brings its group past that - expensed (IAS 1.31, IAS 8.8)"
                % (amt, scale), [])

    def _remember_small_asset(self, cp, bank_id, amt, dt, account, account_id):
        """A below-floor, PPE-natured purchase, expensed now - and kept, because the
        next like purchase may bring the group to the floor."""
        state = self._policy_books()
        state["pending"].setdefault(cp, []).append(
            {"bank_id": bank_id, "amount": str(amt), "date": str(dt)[:10],
             "account": account, "account_id": account_id or ""})
        self._save_policy_books()

    def _capitalise_group_members(self, cp, members, dt, group_id, label, driver):
        """Bring earlier members of a group across from expense into PPE.

        A correcting entry, dated when the group reached the floor - that is when the
        evidence that these were one asset arrived. No cash moves: the payments were
        posted to their own accounts when they happened."""
        for m in members:
            amt = money(Decimal(m["amount"]))
            # WHERE THE COST SITS NOW, read off the journal: it may have gone to a
            # function, or to the holding account while its function was asked about,
            # and been reallocated since. Crediting where it WAS would leave it twice.
            m["account"] = self._expense_account_of(m["bank_id"]) or m.get("account")
            if not m["account"]:
                continue
            did = uuid.uuid4().hex[:12]
            self.ledger.begin(did, {"kind": "policy_group",
                                    "legs": [{"account_id": "", "ref": m["bank_id"]}]})
            self.ledger.post(dt, "ASSET GROUP %s - brought across from %s"
                             % (group_id, m["account"]),
                             ("PPE", amt, "dr"), (m["account"], amt, "cr"))
            self.assets.add(fa.Asset(
                m["bank_id"], description=("%s member" % label)[:60],
                asset_class=fa.CLASSES[1], cost=amt, acquired=m["date"],
                life_months=self.cfg.ppe_life_months, bank_id=m["bank_id"],
                basis="IAS 16.9 group %s" % group_id))
            self.register.add_monthly("dep:" + m["bank_id"], dt, self.cfg.ppe_life_months,
                                      amt, "Depreciation", "Accumulated depreciation",
                                      "depreciation group %s" % group_id)
            m["grouped"] = group_id
            self._log(decision_id=did, ref=m["bank_id"], route="capitalise",
                      standard="IAS 16",
                      paragraph="IAS 16.9 - aggregated with like items; the group clears "
                                "the capitalisation policy",
                      detail="%s of %s brought into asset group %s {policy: %s}"
                             % (amt, cp, group_id, driver))
        self._save_policy_books()

    def _expense_account_of(self, bank_id):
        """The expense account currently carrying this input row's cost, or None."""
        net = {}
        for e in self.journal_records():
            refs = [l.get("ref") for l in ((e.get("src") or {}).get("legs") or [])]
            if bank_id not in refs:
                continue
            for acc, amt, side in e["lines"]:
                if self.ledger.coa.get(acc) != "expense":
                    continue
                net[acc] = net.get(acc, ZERO) + (amt if side == "dr" else -amt)
        live = [(v, a) for a, v in net.items() if v > ZERO]
        return max(live)[1] if live else None

    # ----------------------------------------------------- R&D purpose
    def _rd_gate(self, cp, bank_id, amt, dt, account_id):
        """-> the function this R&D-tagged cost should post to.

        Answered "not building" -> the operating function the owner named.
        Answered "building"      -> stays in R&D.
        Not yet asked            -> stays in R&D, remembered, and ONE question per
                                    supplier goes to the inbox."""
        rd = self._policy_books()["rd"]
        ans = rd["answers"].get(cp)
        if ans is not None:
            return "r_and_d" if ans.get("building") else ans.get("function", "administrative")
        rd["pending"].setdefault(cp, []).append(
            {"bank_id": bank_id, "amount": str(amt), "date": str(dt)[:10],
             "account_id": account_id or ""})
        self._save_policy_books()
        self._todo("rd_purpose", cp,
                   "We have booked costs paid to %s as Research and development. Are you "
                   "building something new with them - a product, software or a process? "
                   "If not, they are ordinary running costs and we will move them." % cp,
                   amount=amt, when=dt)
        return "r_and_d"

    @governed("teach_ai")
    def answer_rd(self, counterparty, building, function="administrative", when=""):
        """The owner's answer to the R&D purpose question.

        building=False -> correcting entries move every R&D cost from this supplier into
                          `function`, and future ones post there directly.
        building=True  -> they stay in R&D (expensed, IAS 38.68); nothing posts."""
        rd = self._policy_books()["rd"]
        pending = rd["pending"].get(counterparty) or []
        if not pending and counterparty not in rd["answers"]:
            raise KeyError("no R&D question open for %r" % counterparty)
        if not building:
            if function not in ee.FN_ACCT or function in ("r_and_d",):
                raise ValueError("move R&D to an operating function (administrative, "
                                 "cost_of_sales, selling, distribution), not %r" % function)
        rd["answers"][counterparty] = {"building": bool(building), "function": function,
                                       "answered": str(when or date.today())[:10]}
        moved = ZERO
        if not building:
            target = ee.FN_ACCT[function]
            for m in pending:
                amt = money(Decimal(m["amount"]))
                day = self._open_date_for(m["date"])
                did = uuid.uuid4().hex[:12]
                self.ledger.begin(did, {"kind": "answer",
                                        "legs": [{"account_id": "", "ref": m["bank_id"]}]})
                self.ledger.post(day, "RECLASS R&D -> %s (%s)" % (target, counterparty[:24]),
                                 (target, amt, "dr"), (RD_ACCOUNT, amt, "cr"))
                self._log(decision_id=did, ref=m["bank_id"], route="cost_allocation",
                          standard="IAS 1",
                          paragraph="IAS 1.103 - the owner confirmed this is not "
                                    "development; an operating cost presented by function",
                          detail="%s from %s moved out of R&D to %s"
                                 % (amt, counterparty, target))
                moved += amt
        else:
            self._log(decision_id=uuid.uuid4().hex[:12], ref="rd:" + counterparty,
                      route="answer", standard="IAS 38",
                      paragraph="IAS 38.68 - the owner says this builds something; it stays "
                                "in R&D, expensed until a development project meets IAS 38.57",
                      detail="%s: building - %d cost(s) remain in R&D"
                             % (counterparty, len(pending)))
        rd["pending"][counterparty] = []
        t = self.todos.get("rd_purpose:%s" % counterparty)
        if t:
            t["state"] = "answered"
            self._save("todos", self.todos)
        self._save_policy_books()
        return {"counterparty": counterparty, "building": bool(building),
                "moved": str(moved), "to": None if building else ee.FN_ACCT[function]}

    def _open_date_for(self, day):
        """The row's own date if its month is still open, else the first open day - a
        correction is never written into a sealed month."""
        closed = self.period_gate.closed_through
        if closed and str(day)[:10] <= closed:
            nxt = self.period_gate.earliest_open
            return (nxt[:8] + "01") if nxt else str(day)[:10]
        return str(day)[:10]
