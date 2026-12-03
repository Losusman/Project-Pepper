"""THE ENTITY REGISTRY — entity_id -> root, and whose books those are.

WHAT WAS WRONG BEFORE THIS

`Pepper(root)` takes a directory and nothing else. One root, chosen once at startup, for
the life of the process. That is correct for one company and silently wrong for two, and
the silence is the problem — `bind_entity()` already spelled it out:

    "`cfg.entity` is one string in pepper.config.json ... and the cache key that is
     supposed to keep one tenant's learned functions away from another's. With a single
     global value that isolation cannot happen — every tenant shares the key, and
     cost_classifier's own comment ('entity-scoped: functions never leak across tenants')
     describes an intention the configuration silently defeats."

Two things go wrong, and neither raises:

  * a second company's learned cost functions MERGE into the first's, because they share
    a cache key. The books just start drifting toward another business's habits.
  * capitalisation is judged against the wrong business. `capitalisation_floor` is global
    and the corpus alone spans 250 to 2,500 — a joinery firm's van and a SaaS laptop face
    the same test today.

So the registry's job is not routing. It is making `bind_entity` happen on every path,
with THIS tenant's facts, every time.

WHAT IT IS DELIBERATELY NOT

Not a database. A tenant map is a handful of rows that changes when a customer is
onboarded, and a JSON file read on demand is honest about that. When it stops being
honest — when tenants number in the thousands, or two processes onboard at once — the
interface here is narrow enough to put Postgres behind without touching a caller.

ABSENT IS A LEGAL STATE

With no `entities.json`, `resolve()` returns the configured root and no binding, which is
exactly today's behaviour. A single-tenant install must not need a registry to keep
working, or this becomes a migration instead of an addition.
"""
import json
import os

REGISTRY_FILE = "entities.json"
ACTIVE, SUSPENDED = "active", "suspended"


class Entity(object):
    """One tenant: where its books live, and the facts that decide its accounting."""

    __slots__ = ("entity_id", "root", "name", "status", "description",
                 "capitalisation_floor", "legal_name", "trading_names")

    def __init__(self, entity_id, d, base=""):
        self.entity_id = entity_id
        root = (d or {}).get("root") or ""
        # A relative root resolves against the deployment directory, so the registry
        # stays portable between machines instead of pinning one person's home folder.
        self.root = root if os.path.isabs(root) else os.path.join(base, root or ".")
        self.name = (d or {}).get("name") or entity_id
        self.status = (d or {}).get("status") or ACTIVE
        self.description = (d or {}).get("description") or ""
        self.capitalisation_floor = (d or {}).get("capitalisation_floor")
        self.legal_name = (d or {}).get("legal_name") or ""
        self.trading_names = tuple((d or {}).get("trading_names") or ())

    @property
    def live(self):
        return self.status == ACTIVE

    def binding(self):
        """The kwargs for `Pepper.bind_entity` — only what this tenant actually declared.

        Anything absent is left alone rather than defaulted, because `bind_entity` treats
        an unbound value as "keep the configured one" and inventing a floor here would be
        worse than not binding at all."""
        kw = {}
        if self.description:
            kw["description"] = self.description
        if self.capitalisation_floor is not None:
            kw["capitalisation_floor"] = self.capitalisation_floor
        if self.legal_name:
            kw["legal_name"] = self.legal_name
        if self.trading_names:
            kw["trading_names"] = list(self.trading_names)
        return kw

    def public(self):
        """Safe to serve: where the books live is deployment detail, not tenant data."""
        return {"entity_id": self.entity_id, "name": self.name, "status": self.status,
                "capitalisation_floor": self.capitalisation_floor}


class Registry(object):
    """The deployment's tenant map. Read on demand; there is no cache to go stale."""

    def __init__(self, base, default_root=None):
        self.base = base
        self.path = os.path.join(base, REGISTRY_FILE)
        self.default_root = default_root or base
        self.problems = []
        raw = {}
        if os.path.exists(self.path):
            try:
                with open(self.path, encoding="utf-8") as fh:
                    raw = json.load(fh)
            except Exception as e:
                self.problems.append("unreadable %s (%s)" % (REGISTRY_FILE,
                                                             type(e).__name__))
        self.default_id = raw.get("default") or ""
        self.entities = {}
        for eid, d in (raw.get("entities") or {}).items():
            ent = Entity(eid, d, self.base)
            if not os.path.isdir(ent.root):
                # LOUD. A tenant pointing at a directory that is not there would
                # otherwise resolve, boot an empty Pepper, and serve zeros as though
                # they were that company's real position.
                self.problems.append(
                    "entity %r names root %r which is not a directory" % (eid, ent.root))
            self.entities[eid] = ent
        if self.default_id and self.default_id not in self.entities:
            self.problems.append("default %r is not a declared entity" % self.default_id)
            self.default_id = ""

    # ---- resolution ----------------------------------------------------
    def resolve(self, entity_id=""):
        """-> Entity. Raises KeyError for an unknown or suspended tenant.

        With no registry, or no id asked for, this is the configured root and no binding:
        the single-tenant install keeps working unchanged."""
        eid = (entity_id or "").strip() or self.default_id
        if not eid:
            if entity_id:
                raise KeyError("no entity registry; cannot resolve %r" % entity_id)
            return Entity("default", {"root": self.default_root, "name": "default"},
                          self.base)
        ent = self.entities.get(eid)
        if ent is None:
            raise KeyError("unknown entity %r" % eid)
        if not ent.live:
            # A suspended tenant must not serve. Returning its books because the row
            # still exists is how an offboarded customer keeps being billed for reads.
            raise KeyError("entity %r is %s" % (eid, ent.status))
        return ent

    def ids(self):
        return sorted(self.entities)

    def listing(self):
        return [self.entities[e].public() for e in self.ids()]
