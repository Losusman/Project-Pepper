"""The LLM Switchboard — one strict router; models earn narrow, revocable licenses.

Pepper is not an LLM product. The deterministic ladder answers first; when a task
genuinely needs a model, THIS is the only door, and it enforces the discipline:

    DEFAULT-PRIMARY   DeepSeek answers everything unless a task holds a license
    EARNED ROUTING    config may REQUEST local (`llm_tasks`), but the route is
                      honored only if books/model_shadow_report.json PROVES the
                      task cleared its floor — config alone can never switch a lane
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
import json
import os
import time
import urllib.request

from . import llm_client as llm

SENSITIVE = ("reply_interpret", "question_word", "invoice_extract")
FLOORS = {"sensitive": 85.0, "quality": 95.0}
MIN_SAMPLES = 200
REPORT_FILE = os.path.join("books", "model_shadow_report.json")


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
        if self.local is None and getattr(cfg, "llm_shadow", None):
            try:
                self.local = llm.make_client(root, type("C", (), {"llm": cfg.llm_shadow})())
            except Exception:
                self.local = None
        self.report = self._load_report()
        self.counts = {}
        self.warnings = []
        self.last_provenance = None
        self._chained_routes = set()
        self._health = (0.0, False)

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
        entry = (self.report.get("tasks") or {}).get(task) or {}
        return bool(entry.get("cleared"))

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

    def _route(self, task):
        if getattr(self.cfg, "llm_force_primary", False):
            return "primary"
        if (getattr(self.cfg, "llm_tasks", None) or {}).get(task) != "local":
            return "primary"
        if self.local is None:
            self.warnings.append("task %s routed local but no local model configured" % task)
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

    def call(self, task, system, user, max_tokens=300):
        route = self._route(task)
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
        try:
            out = self.primary.chat_json(system, user, max_tokens)
            self._record("deepseek", getattr(self.primary, "model", "?"), task, "primary")
            return out
        except Exception:
            try:
                out = self.primary.chat_json(system, user, max_tokens)   # one retry
                self._record("deepseek", getattr(self.primary, "model", "?"), task,
                             "primary")
                return out
            except Exception:
                if self.local is not None and task not in SENSITIVE \
                        and self._evidence_ok(task) and self._local_healthy():
                    out = self.local.chat_json(system, user, max_tokens)
                    self._record("local", getattr(self.local, "model", "?"), task,
                                 "fallback")
                    return out
                raise

    def status(self):
        tasks = getattr(self.cfg, "llm_tasks", None) or {}
        return {"primary": getattr(self.primary, "model", "?"),
                "local": getattr(self.local, "model", None) if self.local else None,
                "force_primary": bool(getattr(self.cfg, "llm_force_primary", False)),
                "routes": {t: {"requested": v, "honored": self._route(t)}
                           for t, v in tasks.items()},
                "report_at": self.report.get("generated_at"),
                "counts": {"%s/%s" % k: v for k, v in self.counts.items()},
                "warnings": self.warnings[-6:]}
