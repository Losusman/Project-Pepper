"""People, roles, and the accountability log - who may do what, and who did.

WHY IT LIVES IN THE ENGINE. A button hidden on a screen is a convenience; the control is
the check the ENGINE makes before it posts, answers, issues or closes. The web app,
WhatsApp and any later API all come through the same `permit` call, so a door added
next year cannot forget it.

ACTIONS are the unit. A role is a named set of actions and is the founder's to define:
four come ready-made (Owner, Accountant, Staff, Viewer), any number more can be built by
ticking actions. Two guardrails are not configurable:

  * nobody gives out what they do not hold - a role can only be assigned, created or
    edited by someone whose own actions cover it, so a manager cannot mint an Owner;
  * a company always has an active Owner - the last one cannot be removed or demoted.

People are never deleted, only deactivated. The log names them for ever, and a log entry
pointing at a person who no longer exists is an entry nobody can be held to.

THE ACCOUNTABILITY LOG (activity.jsonl) records every attempt a person makes - done,
refused, or failed - with the time, the person, the role they held AT THAT MOMENT, what
they did and to what, and for changes to people and roles the before and after. It is
an HMAC chain under the root key (governance.audit_log), so an entry cannot be edited,
removed or reordered without `verify()` naming the exact place. Engine work ("system")
is not a person and is recorded in the decision log instead.

NO USERS YET = FOUNDER MODE. An install nobody has set up acts as its founder with every
action, exactly as before - and still logs, under whatever name the caller gave
("founder" from the web app). There is nobody to restrict yet. The first person added
must be an Owner, and from that moment a name that is not a person holds nothing.

IDENTITY IS DECLARED, NOT PROVEN, until sign-in exists. The picker says who is acting;
the check applies that person's rights and the log records them. Proving the person is
who they say is the sign-in step, deliberately left for when Pepper is hosted.
"""
import copy
import json
import os
import uuid
from datetime import datetime, timezone

from . import audit_log as al

# name -> what it lets a person do. Order is the order a screen shows them in.
ACTIONS = {
    "view": "See the books, reports and statements",
    "attach": "Attach receipts and documents",
    "answer": "Answer questions about a transaction (settles that one item)",
    "draft_invoice": "Create and edit draft invoices",
    "issue_invoice": "Issue invoices and stop recurring ones",
    "post_journal": "Post and reverse journal entries",
    "approve_submissions": "Approve document submissions - the step that lets Pepper "
                           "post what was read from a contract or lease",
    "teach_ai": "Teach the AI - standing rules and corrections that change future bookings",
    "close_period": "Close or reopen a month",
    "set_policy": "Change accounting policies",
    "view_activity": "See the accountability log",
    "manage_users": "Add people, assign roles, create and edit roles",
}

PRESETS = {
    "owner": {"name": "Owner", "actions": list(ACTIONS), "locked": True,
              "about": "Everything, including people and policies. Cannot be edited."},
    "accountant": {"name": "Accountant",
                   "actions": [a for a in ACTIONS if a not in ("set_policy", "manage_users")],
                   "about": "Keeps the books: posts, answers, teaches the AI, closes months."},
    "staff": {"name": "Staff", "actions": ["view", "attach", "answer", "draft_invoice"],
              "about": "Answers about their own spending and drafts invoices; "
                       "an answer settles one item and never becomes a rule."},
    "viewer": {"name": "Viewer", "actions": ["view"],
               "about": "Read only - investors, auditors, the bank."},
}

SYSTEM = "system"          # the engine itself: ingest, schedules, recurring runs
FOUNDER = "founder"        # an install with nobody set up yet


class PermissionDenied(PermissionError):
    """A person asked for an action their role does not include. The refusal is logged
    before this is raised, so an attempt leaves a trace even when it fails."""


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class AccessControl:
    def __init__(self, books_dir, secret=None):
        self.path = os.path.join(books_dir, "access.json")
        self.log = al.DecisionLog(os.path.join(books_dir, "activity.jsonl"), secret=secret)
        self._book = None

    # ------------------------------------------------------------------ storage
    def _load(self):
        if self._book is None:
            try:
                with open(self.path, encoding="utf-8") as fh:
                    self._book = json.load(fh)
            except (OSError, ValueError):
                self._book = {"users": {}, "roles": {}, "known_actions": list(ACTIONS)}
            # AN ACTION ADDED AFTER A COMPANY SET UP ITS ROLES reaches the ready-made roles
            # that would have had it - once. Books written before `known_actions` existed
            # knew exactly the original eleven. A founder who later unticks it keeps it
            # unticked, because it is then no longer new.
            known = set(self._book.setdefault("known_actions", [
                a for a in ACTIONS if a != "approve_submissions"]))
            new = [a for a in ACTIONS if a not in known]
            for rid, preset in PRESETS.items():        # presets always exist; the Owner
                role = self._book["roles"].setdefault(rid, dict(preset, id=rid,
                                                                 preset=True))
                if preset.get("locked"):               # preset cannot drift
                    role.update(actions=list(ACTIONS), locked=True)
                elif role.get("preset"):
                    role["actions"] = [a for a in ACTIONS if a in set(role["actions"]) |
                                       {n for n in new if n in preset["actions"]}]
            self._book["known_actions"] = list(ACTIONS)
        return self._book

    def _save(self):
        from .. import serial as sz
        sz.write_json(self.path, self._book, indent=1, default=str)

    # ------------------------------------------------------------------ reading
    def configured(self):
        return bool(self._load()["users"])

    def users(self):
        return sorted(self._load()["users"].values(), key=lambda u: u.get("name", ""))

    def roles(self):
        order = list(PRESETS)
        return sorted(self._load()["roles"].values(),
                      key=lambda r: (order.index(r["id"]) if r["id"] in order else 99,
                                     r.get("name", "")))

    def user(self, uid):
        return self._load()["users"].get(uid)

    def user_by_phone(self, phone):
        tail = str(phone or "")[-9:]
        if not tail:
            return None
        return next((u for u in self.users() if u.get("active")
                     and str(u.get("phone") or "")[-9:] == tail), None)

    def actions_of(self, who):
        """The set of actions `who` holds right now. Founder mode and the engine hold
        everything; an unknown or deactivated person holds nothing."""
        if who == SYSTEM or not self.configured():
            return set(ACTIONS)
        u = self.user(who)
        if not u or not u.get("active"):
            return set()
        role = self._load()["roles"].get(u.get("role"))
        return set(role["actions"]) if role else set()

    def can(self, who, action):
        return action in self.actions_of(who)

    def describe(self, who):
        """(name, role name) for the log, as they are AT THIS MOMENT."""
        if who == SYSTEM:
            return "Pepper engine", "system"
        if not self.configured():
            return ("Founder" if who == FOUNDER else str(who)[:60]),                 "Owner (no people set up yet)"
        u = self.user(who)
        if not u:
            return "unknown person (%s)" % str(who)[:24], "none"
        role = self._load()["roles"].get(u.get("role")) or {}
        return u.get("name", who), role.get("name", u.get("role", "?")) + \
            ("" if u.get("active") else " (deactivated)")

    # ------------------------------------------------------------------ the check
    def record(self, who, action, outcome, target="", detail="", channel="",
               before=None, after=None, described=None):
        """One line in the accountability log. Never raises: a log that can stop the
        books is a log someone will switch off. `described` is (name, role) captured
        BEFORE a change that alters who `who` is - adding the first Owner ends founder
        mode, and the line recording it must still say the founder did it."""
        name, role = described or self.describe(who)
        rec = {"ts": _now(), "actor": who, "name": name, "role": role, "action": action,
               "outcome": outcome, "target": str(target)[:120], "detail": str(detail)[:300],
               "channel": channel or "engine"}
        if before is not None:
            rec["before"] = before
        if after is not None:
            rec["after"] = after
        try:
            return self.log.append(rec)
        except Exception:
            return rec

    def permit(self, who, action, target="", detail="", channel=""):
        """Raise PermissionDenied (logged) unless `who` holds `action`."""
        if action not in ACTIONS:
            raise ValueError("unknown action %r" % action)
        if self.can(who, action):
            return True
        name, role = self.describe(who)
        why = ("%s (%s) may not %s" % (name, role, ACTIONS[action].lower())
               if self.user(who) else "%s is not a person on these books" % name)
        self.record(who, action, "refused", target, why, channel)
        raise PermissionDenied(why)

    def activity(self, limit=500, who=None, action=None):
        rows = list(self.log.records() or [])
        if who:
            rows = [r for r in rows if r.get("actor") == who]
        if action:
            rows = [r for r in rows if r.get("action") == action]
        return rows[-limit:][::-1]

    def verify(self):
        return self.log.verify()

    # ------------------------------------------------------------------ people
    def _covers(self, by, actions):
        missing = set(actions) - self.actions_of(by)
        if missing:
            raise PermissionDenied("you cannot give out what you do not hold: %s"
                                   % ", ".join(sorted(missing)))

    def _owners(self, excluding=None):
        return [u for u in self.users() if u.get("active") and u.get("role") == "owner"
                and u["id"] != excluding]

    def add_user(self, by, name, role, email="", phone="", channel=""):
        name = (name or "").strip()
        if not name:
            raise ValueError("a person needs a name")
        book = self._load()
        if not book["users"] and role != "owner":
            raise ValueError("the first person on the books must be an Owner - someone "
                             "has to be able to manage everyone else")
        self.permit(by, "manage_users", name, "add person", channel)
        if role not in book["roles"]:
            raise ValueError("no role %r" % role)
        self._covers(by, book["roles"][role]["actions"])
        by_was = self.describe(by)
        uid = "u_" + uuid.uuid4().hex[:8]
        u = {"id": uid, "name": name[:80], "email": str(email or "")[:120],
             "phone": str(phone or "")[:32], "role": role, "active": True,
             "added": _now(), "added_by": by}
        book["users"][uid] = u
        self._save()
        self.record(by, "manage_users", "done", name, "added as %s"
                    % book["roles"][role]["name"], channel, after=copy.deepcopy(u),
                    described=by_was)
        return u

    def update_user(self, by, uid, channel="", **changes):
        book = self._load()
        u = book["users"].get(uid)
        if not u:
            raise KeyError("no person %s" % uid)
        self.permit(by, "manage_users", u["name"], "change person", channel)
        before = copy.deepcopy(u)
        # you cannot act on someone who holds more than you (a manager demoting an Owner)
        self._covers(by, self.actions_of(uid))
        role = changes.get("role", u["role"])
        active = bool(changes.get("active", u.get("active")))
        if role not in book["roles"]:
            raise ValueError("no role %r" % role)
        self._covers(by, book["roles"][role]["actions"])
        if u["role"] == "owner" and u.get("active") and (role != "owner" or not active) \
                and not self._owners(excluding=uid):
            raise ValueError("%s is the only Owner - add another Owner first; a company "
                             "must always have someone who can manage its people" % u["name"])
        for k in ("name", "email", "phone"):
            if k in changes:
                u[k] = str(changes[k] or "").strip()[:120]
        u["role"], u["active"] = role, active
        if u == before:
            return u
        by_was = self.describe(by)
        u["changed"], u["changed_by"] = _now(), by
        self._save()
        what = "deactivated" if before.get("active") and not active else \
               "reactivated" if active and not before.get("active") else \
               "role %s -> %s" % (before["role"], role) if role != before["role"] else "details"
        self.record(by, "manage_users", "done", u["name"], what, channel,
                    before=before, after=copy.deepcopy(u), described=by_was)
        return u

    # ------------------------------------------------------------------ roles
    def save_role(self, by, name, actions, rid="", channel=""):
        book = self._load()
        name = (name or "").strip()
        actions = [a for a in ACTIONS if a in set(actions or [])]   # canonical order
        unknown = set(actions or []) - set(ACTIONS)
        if unknown:
            raise ValueError("unknown actions: %s" % ", ".join(sorted(unknown)))
        if not name:
            raise ValueError("a role needs a name")
        if "view" not in actions and actions:
            actions.insert(0, "view")          # every action needs to see what it acts on
        old = book["roles"].get(rid) if rid else None
        if rid and not old:
            raise KeyError("no role %s" % rid)
        if old and old.get("locked"):
            raise ValueError("the Owner role cannot be changed - it is how a company "
                             "always keeps someone able to manage it")
        self.permit(by, "manage_users", name, "save role", channel)
        self._covers(by, actions)
        if old:
            self._covers(by, old["actions"])   # nor narrow a role that outranks you
        before = copy.deepcopy(old) if old else None
        rid = rid or "r_" + uuid.uuid4().hex[:8]
        role = dict(old or {"id": rid, "preset": False}, name=name[:60], actions=actions)
        role["changed"], role["changed_by"] = _now(), by
        book["roles"][rid] = role
        self._save()
        self.record(by, "manage_users", "done", name,
                    ("role edited" if old else "role created") + ": " + ", ".join(actions),
                    channel, before=before, after=copy.deepcopy(role))
        return role

    def delete_role(self, by, rid, channel=""):
        book = self._load()
        role = book["roles"].get(rid)
        if not role:
            raise KeyError("no role %s" % rid)
        if role.get("preset"):
            raise ValueError("the ready-made roles stay; edit one instead")
        holders = [u["name"] for u in self.users() if u.get("role") == rid]
        if holders:
            raise ValueError("%s still hold %s - move them first"
                             % (", ".join(holders), role["name"]))
        self.permit(by, "manage_users", role["name"], "delete role", channel)
        self._covers(by, role["actions"])
        del book["roles"][rid]
        self._save()
        self.record(by, "manage_users", "done", role["name"], "role deleted", channel,
                    before=copy.deepcopy(role))
        return True
