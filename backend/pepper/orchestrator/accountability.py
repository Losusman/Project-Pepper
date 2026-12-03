"""The engine's side of people and roles: every human-facing method checks, then logs.

`governed(action)` wraps a method so that, when a PERSON is acting (`as_actor`), the
engine first asks `access.permit` and then writes the outcome - done, refused or failed -
to the accountability log. The engine acting for itself ("system": ingest, schedules,
the recurring-invoice run) passes straight through; its work is in the decision log.

Only the OUTERMOST governed call checks and logs. Issuing an invoice applies waiting
receipts; that is part of issuing, not a second thing the person did, and a Staff
member drafting an invoice must not be refused because drafting touches a helper that
issuing also uses.
"""
import functools

from ..governance import access as acc


def governed(action, target=None):
    """Decorator. `target(args, kwargs) -> str` names what was acted on, for the log."""
    def wrap(fn):
        @functools.wraps(fn)
        def inner(self, *args, **kwargs):
            if getattr(self, "_governed_depth", 0) or self.actor == acc.SYSTEM:
                return fn(self, *args, **kwargs)
            what = ""
            try:
                what = target(args, kwargs) if target else (str(args[0]) if args else "")
            except Exception:
                pass
            self.access.permit(self.actor, action, what, fn.__name__, self.channel)
            self._governed_depth = 1
            try:
                out = fn(self, *args, **kwargs)
            except Exception as exc:
                self.access.record(self.actor, action, "failed", what,
                                   "%s: %s" % (fn.__name__, str(exc)[:200]), self.channel)
                raise
            finally:
                self._governed_depth = 0
            self.access.record(self.actor, action, "done", what,
                               _summary(fn.__name__, out), self.channel)
            return out
        inner.governed_action = action
        return inner
    return wrap


def _summary(name, out):
    """A short, human line of what the call produced - for the log, not the screen."""
    if isinstance(out, dict):
        bits = [str(out[k]) for k in ("number", "status", "resolved_as", "state")
                if out.get(k)]
        return "%s: %s" % (name, " / ".join(bits)) if bits else name
    if out is None or isinstance(out, (bool, int, str)):
        return "%s: %s" % (name, out) if out not in (None, "") else name
    return name


class AccountabilityMixin:
    """Mixed into Pepper. Needs `self.access`, `self.actor`."""

    @property
    def channel(self):
        return getattr(self, "_channel", "") or "engine"

    def may(self, action):
        """Does the person acting now hold `action`? For choices INSIDE a method -
        e.g. whether an answer may also become a rule."""
        return self.access.can(self.actor, action)

    @governed("approve_submissions", target=lambda a, k: (a[0] or {}).get("name", ""))
    def submit_document(self, doc, kind, facts, obligations):
        """The ONE door from a read document into the books. The person approving must
        hold `approve_submissions`; what reaches Pepper is built from checked facts and
        goes through the module's own rules (assistant/intake.submit)."""
        from ..assistant import intake
        return intake.submit(self, doc, kind, facts, obligations)

    def _config_problems(self):
        from .. import config as cfgmod
        return cfgmod.consistency(self.cfg)

    def _activity_check(self):
        """(ok, detail) for the close invariants."""
        ok, n, bad = self.access.verify()
        return ok, "%d entries%s" % (n, "" if ok else ", broken at entry %s" % bad)

    def people_state(self):
        me = self.actor
        name, role = self.access.describe(me)
        return {"configured": self.access.configured(),
                "actions": [{"id": k, "label": v} for k, v in acc.ACTIONS.items()],
                "roles": self.access.roles(),
                "users": self.access.users(),
                "me": {"id": me, "name": name, "role": role,
                       "actions": sorted(self.access.actions_of(me))}}
