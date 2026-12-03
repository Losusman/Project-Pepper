"""The LLM Switchboard — one strict router; models earn narrow, revocable licenses.

Pepper is not an LLM product. The deterministic ladder answers first; when a task
genuinely needs a model, THIS is the only door, and it enforces the discipline:

    DEFAULT-PRIMARY   DeepSeek answers everything unless a task holds a license
    EARNED ROUTING    config may REQUEST local (`llm_tasks`), but the route is
                      honored only if books/model_shadow_report.json PROVES the
                      task cleared its floor — config alone can never switch a lane.
                      That report is now produced by TESTING on data we control. The
                      live shadow harness that used to write it was removed: it
                      evaluated candidates by sending the same payload to a second
                      model, including the two lanes this switchboard refuses to send
                      to the cloud at all. A licence for private work cannot be earned
                      by breaking the privacy it is a licence for.
    SENSITIVE LANES   reply_interpret / question_word / invoice_extract routed
                      local FAIL CLOSED: if the local model is down, the exception
                      propagates to the callsite's deterministic fallback — private
                      text is never silently rerouted to the cloud
    FAILOVER          primary failure -> one retry -> proven local (non-sensitive)
    KILL SWITCH       llm_force_primary: true -> everything to DeepSeek
    PROVENANCE        every answer carries {provider, model, task, mode, at};
                      non-default routes are chained (LLM_ROUTE_ACTIVE) once/session

Clients stay dumb (plain chat_json). Callsites use pepper.llm(task) — a bound lane
on this switchboard; test fakes pass through untouched.
"""
import inspect
import json
from ..governance import data_class
import os
import time
import urllib.request

from . import llm_client as llm
from . import budget as bud

SENSITIVE = ("reply_interpret", "question_word", "invoice_extract")
FLOORS = {"sensitive": 85.0, "quality": 95.0}
MIN_SAMPLES = 200
REPORT_FILE = os.path.join("books", "model_shadow_report.json")

# The axis that decides what a SMALL model may be trusted with is not sensitivity —
# it is whether the answer is already IN the prompt.
#
#   CLOSED_WORLD  everything needed is in the prompt, the output is whitelisted, and
#                 failing means UNSURE / a plain template / the deterministic scrape.
#                 Clerk work: read this text, pick from this list, fill these fields.
#   OPEN_WORLD    needs knowledge the prompt does not carry — WHO a merchant is in
#                 the real world, or whether IFRS says capitalise. A 3.8B model does
#                 not hallucinate less because a report says 96%, and these answers
#                 land in the balance sheet.
#
# Happily the two closed-world lanes are also the private ones, so the work a small
# local model is actually good at is the same work we most want off the cloud.
CLOSED_WORLD = ("reply_interpret", "question_word", "invoice_extract",
                # counterparty_role: "what kind of business is this signature?",
                # answered from a closed list of the founder's declared roles.
                # World knowledge, not IFRS judgment, and the payload is a scrubbed
                # signature — so a clerk-class model may hold it.
                "counterparty_role")
OPEN_WORLD = ("vendor_enrich", "facet", "function_classify", "ias16_refine",
              "ias38_refine")


def floor_for(task):
    return FLOORS["sensitive"] if task in SENSITIVE else FLOORS["quality"]


class _Lane:
    """A task-bound view of the switchboard: chat_json without a task argument, so
    every existing callsite shape (and every test fake) keeps working."""

    def __init__(self, board, task):
        self._board, self._task = board, task

    def chat_json(self, system, user, max_tokens=300):
        return self._board.call(self._task, system, user, max_tokens)

    def provenance(self):
        return self._board.last_provenance


class Switchboard:
    def __init__(self, root, cfg, events_log=None, primary=None, local=None):
        self.root, self.cfg = root, cfg
        self.events_log = events_log
        self.primary = primary if primary is not None else llm.make_client(root, cfg)
        self.local = local
        shadow = dict(getattr(cfg, "llm_shadow", None) or {})
        # a small model is a CLERK until it is declared otherwise, and the declaration
        # is the founder's to make — not something a good score can grant
        self.local_class = shadow.get("class", "clerk")
        if self.local is None and shadow:
            try:
                self.local = llm.make_client(root, type("C", (), {"llm": shadow})())
            except Exception:
                self.local = None
        self.report = self._load_report()
        self.counts = {}
        self.warnings = []
        self.last_provenance = None
        self._chained_routes = set()
        self._task_clients = {}
        self._health = (0.0, False)
        # ---- BOUNDED WAITING. See navigator/budget.py for what happened without it.
        # A row gets ONE wall clock shared by every question it asks; the provider gets a
        # breaker so an outage is discovered once rather than 2,318 times.
        llmcfg = dict(getattr(cfg, "llm", None) or {})
        self.row_seconds = float(llmcfg.get("row_budget_seconds", 90))
        self.attempt_seconds = float(llmcfg.get("attempt_timeout_seconds", 45))
        self.max_attempts = int(llmcfg.get("max_attempts", 2))
        self.breaker = bud.CircuitBreaker(
            threshold=int(llmcfg.get("breaker_failures", 6)),
            cooldown=float(llmcfg.get("breaker_cooldown_seconds", 120)),
            name="deepseek")
        self.stages = bud.StageLog()
        self._budget = None

    # ---- passthrough aggregates (runners read client.calls / cost) ----
    @property
    def calls(self):
        return getattr(self.primary, "calls", 0) + getattr(self.local, "calls", 0) \
            if self.local else getattr(self.primary, "calls", 0)

    @property
    def tokens_in(self):
        return getattr(self.primary, "tokens_in", 0)

    @property
    def tokens_out(self):
        return getattr(self.primary, "tokens_out", 0)

    def cost_estimate_usd(self):
        return self.primary.cost_estimate_usd() if hasattr(self.primary,
                                                           "cost_estimate_usd") else 0.0

    def lane(self, task):
        return _Lane(self, task)

    def chat_json(self, system, user, max_tokens=300):
        """Untagged calls stay legal (task 'general' -> always primary)."""
        return self.call("general", system, user, max_tokens)

    # ---- the discipline ----
    def _load_report(self):
        path = os.path.join(self.root, REPORT_FILE)
        if os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as fh:
                    return json.load(fh)
            except Exception:
                return {}
        return {}

    def _evidence_ok(self, task):
        """A license is earned by a MODEL, not by a lane. Swapping the configured
        local model must not inherit the previous one's evidence -- otherwise a report
        qwen earned would silently authorise whatever is configured tomorrow."""
        entry = (self.report.get("tasks") or {}).get(task) or {}
        if not entry.get("cleared"):
            return False
        earned_by = entry.get("scored_model") or self.report.get("shadow_model")
        running = getattr(self.local, "model", None)
        if earned_by and running and earned_by != running:
            self.warnings.append(
                "task %s license was earned by %s but %s is configured — not honored"
                % (task, earned_by, running))
            return False
        return True

    def _local_healthy(self):
        if self.local is None:
            return False
        ts, ok = self._health
        if time.time() - ts < 60:
            return ok
        ok = False
        try:
            base = self.local.url.rsplit("/chat/completions", 1)[0]
            req = urllib.request.Request(base + "/models",
                                         headers={"Authorization": "Bearer local"})
            with urllib.request.urlopen(req, timeout=3):
                ok = True
        except Exception:
            ok = False
        self._health = (time.time(), ok)
        return ok

    def eligible(self, task):
        """Whether the local model's CLASS may hold this lane at all. A clerk model
        gets closed-world work only; world knowledge and IFRS judgment stay with the
        primary however good the shadow score looks. Evidence can grant a license —
        it cannot promote a 3.8B model into an expert."""
        return True if self.local_class == "generalist" else task in CLOSED_WORLD

    def task_client(self, task):
        """A REMOTE model chosen for one task, or None to use the default primary.

        `llm_task_models: {"reply_interpret": "glimmer"}` names an entry in
        `llm_candidates`. This routes a task to a better remote model — it does NOT make
        the task private, and the distinction matters enough to say twice:

            a task override changes WHICH third party sees the payload
            a licence changes WHETHER a third party sees it at all

        Only the second is a privacy improvement, and only Gate 3 and a self-hosted lane
        deliver it. An override sits UNDER Gate 3, exactly like the default primary, so
        a payload above the allowance is still held or refused."""
        name = (getattr(self.cfg, "llm_task_models", None) or {}).get(task)
        if not name:
            return None
        if name in self._task_clients:
            return self._task_clients[name]
        block = dict((getattr(self.cfg, "llm_candidates", None) or {}).get(name) or {})
        if not block:
            self.warnings.append("task %s names candidate %r which is not in "
                                 "llm_candidates — using the primary" % (task, name))
            self._task_clients[name] = None
            return None
        try:
            cli = llm.make_client(self.root, type("C", (), {"llm": block})())
        except Exception as e:
            self.warnings.append("candidate %r failed to build (%s) — using the primary"
                                 % (name, type(e).__name__))
            cli = None
        self._task_clients[name] = cli
        return cli

    def _route(self, task):
        if getattr(self.cfg, "llm_force_primary", False):
            return "primary"
        if (getattr(self.cfg, "llm_tasks", None) or {}).get(task) != "local":
            return "primary"
        if self.local is None:
            self.warnings.append("task %s routed local but no local model configured" % task)
            return "primary"
        if not self.eligible(task):
            self.warnings.append(
                "task %s is OPEN-WORLD; local model class '%s' is not eligible — "
                "staying on primary" % (task, self.local_class))
            return "primary"
        if not self._evidence_ok(task):
            self.warnings.append("task %s routed local WITHOUT shadow evidence — "
                                 "staying on primary (earned cutover)" % task)
            return "primary"
        return "local"

    def _record(self, provider_name, model, task, mode):
        self.last_provenance = {"provider": provider_name, "model": model,
                                "task": task, "mode": mode,
                                "at": time.strftime("%Y-%m-%dT%H:%M:%SZ")}
        self.counts[(provider_name, task)] = self.counts.get((provider_name, task), 0) + 1
        if mode != "primary" and self.events_log is not None \
                and (task, provider_name) not in self._chained_routes:
            self._chained_routes.add((task, provider_name))
            try:
                self.events_log.append({"event": "LLM_ROUTE_ACTIVE", "task": task,
                                        "provider": provider_name, "model": model,
                                        "mode": mode})
            except Exception:
                pass

    def on_our_infrastructure(self, client):
        """Is this client's endpoint actually ours? Verified, never taken on trust.

        THE LABEL IS NOT THE PROPERTY. `llm_shadow` is called the "local" lane and today
        points at 127.0.0.1 — genuinely ours. `llm_candidates.gemma4` is the same open
        weights and points at openrouter.ai, which is a third-party transfer wearing the
        same model name. Open weights make self-hosting possible; only the ENDPOINT
        makes it true, so this reads the URL rather than the configuration's adjective.

        Fails CLOSED: a client whose endpoint cannot be established is not ours."""
        if client is None:
            return False, "no lane configured"
        url = (getattr(client, "base_url", None) or getattr(client, "url", "") or "")
        if not url:
            return False, "lane has no resolvable endpoint"
        host = str(url).split("//", 1)[-1].split("/", 1)[0].split(":", 1)[0].lower()
        allowed = tuple(getattr(self.cfg, "own_llm_hosts", None)
                        or ("127.0.0.1", "localhost", "::1"))
        if host in allowed or any(host.endswith("." + a.lstrip(".")) for a in allowed
                                  if a.startswith(".")):
            return True, host
        return False, host

    def residency(self, user):
        """GATE 3 — may this PAYLOAD leave our infrastructure at all?

        Evidence and Class both ask about CAPABILITY: has this model earned the lane, and
        is this task closed-world. Neither asks the question compliance turns on. A model
        can be excellent, fully licensed and still be the wrong place to send a
        customer's bank details.

        So residency sits ABOVE both. No amount of earned evidence opens this gate, and
        the fallback when it closes is the LOCAL lane — or a refusal. Never the primary.
        A privacy gate whose failure mode is "send it anyway" is not a gate.

        Returns (must_stay_local, klass, why)."""
        allow = getattr(self.cfg, "llm_data_allowance", None) or data_class.BUSINESS
        may, klass, why = data_class.may_leave(user, allow_up_to=allow)
        return (not may), klass, why

    @staticmethod
    def _dial(client, system, user, max_tokens, wait):
        """Call a client, passing a timeout only to clients that accept one.

        "Clients stay dumb (plain chat_json). Callsites use pepper.llm(task) - test fakes
        pass through untouched" is this module's own contract, and a fake with the
        three-argument signature is the commonest client in the repository. Forcing
        `timeout=` on everything broke two of them with a TypeError that looked, from the
        switchboard's side, exactly like a provider failure - so the breaker would have
        counted a bad keyword as an outage."""
        fn = client.chat_json
        ok = getattr(fn, "_accepts_timeout", None)
        if ok is None:
            try:
                ok = "timeout" in inspect.signature(fn).parameters
            except (TypeError, ValueError):
                ok = False
        if ok and wait is not None:
            return fn(system, user, max_tokens, timeout=wait)
        return fn(system, user, max_tokens)

    def begin_row(self, key=""):
        """Open a wall clock for one row. Used as a context manager around a single
        transaction, so every question that row asks shares one budget."""
        board = self

        class _Ctx(object):
            def __enter__(self):
                board._budget = bud.RowBudget(board.row_seconds, key)
                return board._budget

            def __exit__(self, *a):
                board._budget = None
                return False

        return _Ctx()

    def budget_left(self):
        """Seconds left on the current row, or None when no budget is open. None means
        UNBOUNDED, which is right for a CLI question a person is waiting on and wrong for
        a corpus run - the runner opens a budget, an interactive caller need not."""
        return None if self._budget is None else self._budget.remaining()

    def call(self, task, system, user, max_tokens=300):
        route = self._route(task)

        # ---- GATE 3: residency, before capability is even consulted ----
        must_stay, klass, why = self.residency(user)
        if must_stay:
            ours, host = self.on_our_infrastructure(self.local)
            if not ours:
                self.warnings.append(
                    "task %s carried %s data and no lane on our infrastructure was "
                    "available (%s) — refused" % (task, klass, host))
                raise PermissionError(
                    "RESIDENCY REFUSED: %s. The configured local lane is %s, which is "
                    "not our infrastructure. Route this to a self-hosted model or "
                    "reduce the payload — it is not going to the primary."
                    % (why, host))
            try:
                self.events_log.append({"event": "LLM_RESIDENCY_HELD", "task": task,
                                        "data_class": klass, "host": host})
            except Exception:
                pass
            out = self.local.chat_json(system, user, max_tokens)
            self._record("local", getattr(self.local, "model", "?"), task, "residency")
            return out

        if route == "local":
            if task in SENSITIVE and not self._local_healthy():
                # FAIL CLOSED: the callsite's deterministic fallback takes over;
                # private text is never silently rerouted to the cloud
                raise ConnectionError("local lane down — sensitive task fails closed")
            try:
                out = self.local.chat_json(system, user, max_tokens)
                self._record("local", getattr(self.local, "model", "?"), task, "local")
                return out
            except Exception:
                if task in SENSITIVE:
                    raise                              # never bounce private text to cloud
                route = "primary"                      # quality tasks may fall back
        # A task may name a better REMOTE model. Still remote, still under Gate 3 —
        # which has already run above, so a payload that must stay home never reaches
        # this line whichever third party is on the other end of it.
        chosen = self.task_client(task) or self.primary
        pname = "task-model" if chosen is not self.primary else "deepseek"
        row = getattr(self._budget, "key", "") if self._budget else ""

        # THE BREAKER ANSWERS BEFORE THE NETWORK DOES. An open breaker is not a failed
        # call - no call was made, so nothing was learned about this row, and the caller
        # must be told THAT rather than told the row is unintelligible.
        if not self.breaker.allow():
            self.stages.record(task, pname, "refused_open", 0.0, row=row,
                               detail="breaker open, %.0fs of cooldown left"
                                      % self.breaker.cooling_for())
            raise bud.ProviderDown(
                "%s is presumed down (%d consecutive failures); not calling for %.0fs"
                % (pname, self.breaker.threshold, self.breaker.cooling_for()))

        last = None
        for attempt in range(1, self.max_attempts + 1):
            # WHAT IS LEFT, NOT A FRESH TIMEOUT EACH TIME. This one line is the
            # difference between a bounded row and a thirty-minute one.
            wait = self.attempt_seconds if self._budget is None                 else self._budget.slice_for(self.attempt_seconds)
            if self._budget is not None and wait <= 0:
                self.stages.record(task, pname, "budget_exhausted", 0.0, attempt, row)
                raise bud.BudgetExhausted(
                    "row %s spent its %.0fs budget before %s could answer"
                    % (row or "?", self.row_seconds, task))
            t0 = time.time()
            try:
                out = self._dial(chosen, system, user, max_tokens, wait)
                self.breaker.record_success()
                self.stages.record(task, pname, "ok", time.time() - t0, attempt, row)
                self._record(pname, getattr(chosen, "model", "?"), task, "primary")
                return out
            except Exception as exc:
                last = exc
                self.breaker.record_failure()
                self.stages.record(task, pname, "timeouts", time.time() - t0, attempt,
                                   row, str(exc)[:160])
                if not self.breaker.allow():
                    break                       # it just tripped; stop dialling

        # THE LOCAL MODEL IS OPTIONAL, AND IT IS NOT WHAT MAKES A RUN SURVIVABLE - the
        # budget and the breaker are. It earns its lane the same way everything does, and
        # a run with no local model must degrade to "unresolved, ask again later" rather
        # than to a 45-minute standstill.
        if self.local is not None and task not in SENSITIVE                 and self._evidence_ok(task) and self._local_healthy():
            wait = None if self._budget is None                 else self._budget.slice_for(self.attempt_seconds)
            if wait is None or wait > 0:
                t0 = time.time()
                try:
                    out = self._dial(self.local, system, user, max_tokens, wait)
                    self.stages.record(task, "local", "fallbacks", time.time() - t0,
                                       1, row)
                    self._record("local", getattr(self.local, "model", "?"), task,
                                 "fallback")
                    return out
                except Exception as exc:
                    self.stages.record(task, "local", "timeouts", time.time() - t0,
                                       1, row, str(exc)[:160])
        raise last if last is not None else RuntimeError("no lane answered %s" % task)

    def status(self):
        tasks = getattr(self.cfg, "llm_tasks", None) or {}
        return {"primary": getattr(self.primary, "model", "?"),
                "local": getattr(self.local, "model", None) if self.local else None,
                "local_class": self.local_class,
                "local_eligible_for": [t for t in CLOSED_WORLD + OPEN_WORLD
                                       if self.eligible(t)],
                "force_primary": bool(getattr(self.cfg, "llm_force_primary", False)),
                "routes": {t: {"requested": v, "honored": self._route(t)}
                           for t, v in tasks.items()},
                "report_at": self.report.get("generated_at"),
                "counts": {"%s/%s" % k: v for k, v in self.counts.items()},
                "warnings": self.warnings[-6:]}
