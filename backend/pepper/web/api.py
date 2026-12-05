"""Pepper read API — the books over HTTP, so the web app can load live.

    py backend/pepper/main.py api [port] [--root DIR] [--writes]

MAP.md said it plainly: "There is no REST API. These files are the interface
until someone writes one." This is that one, and it stays honest about what it
is — a PROJECTION over books/. Every read endpoint reads the files on each
request, so what the browser shows is what the engine last wrote: there is no
second copy of the truth to drift, and no cache to invalidate.

    GET  /                       the dashboard (same origin, so fetch just works)
    GET  /api/health             root, entity, whether the books are readable
    GET  /api/summary            counts for the badges
    GET  /api/questions          open suspense items — the parked bank lines
    GET  /api/halts              items the kernel refused to route
    GET  /api/options?id=<bid>   the REAL answer whitelist for one item
    GET  /api/inbox              questions with their whitelist inline (closing.inbox)
    GET  /api/snapshot           the five calculators in one read (Dashboard.snapshot)
    GET  /api/cashflow           IAS 7 statement + gross/net burn
    GET  /api/series             monthly buckets — the sparkline + spotlight spine
    GET  /api/spotlight          anomaly detector, level 2: per series, per period
    GET  /api/statements?as_of=  IAS 1 face: statutory P&L + SOFP (structured)
    GET  /api/accounts           the chart of accounts the run actually created
    GET  /api/journal            entries joined to the decision that caused them
    GET  /api/t-accounts         opening -> typed movements -> closing, per account
    GET  /api/registers          assets / leases / schedules / counterparties (AR+AP),
                                 each served with its GL control
    GET  /api/entities           the tenants this deployment serves
    GET  /api/settings           the company's own settings and policy elections (read-only)
    GET  /api/transactions       the register: every posting as a transaction
    GET  /api/transaction?id=    one row, its evidence, and where its answer goes
    GET  /api/master             the vendor master: supplier, customer, both, unknown
    GET  /api/ledger?key=        one counterparty's running account, date-filtered
    GET  /api/relationships      who this company deals with, from its own books
    GET  /api/relationship?key=  one counterparty and everything under it
    GET  /api/attachments?id=    the evidence filed against one thing
    GET  /api/attachment?id=&file=   that file, as a download
    POST /api/answer             {"bank_id":…, "target":…}          [--writes only]
    POST /api/attachment         {"id":…, "filename":…, "content_type":…, "data":b64}
    POST /api/attachment-delete  {"id":…, "file":…}

Three deliberate limits:

  * Binds 127.0.0.1 ONLY. Same posture as the Connect surface — if this is ever
    exposed, TLS and auth terminate at the founder's reverse proxy, not here.
  * Host and Origin are checked, POST accepts JSON only, and request bodies are
    limited to 36 MB.
  * Writes are OFF unless --writes is passed. A POST /api/answer runs
    resolve_suspense, which POSTS TO THE LEDGER. Turning that on should be a
    deliberate act, not a default that ships quietly.

  * ?entity=<id> ON EVERY ROUTE (and "entity" in the POST body). Absent means
    the configured root, so a single-tenant install is unchanged. The rule is
    one thing: entities.json beside --root makes that directory a DEPLOYMENT of
    tenants; without it, --root is one company's books.

The read path never constructs the Pepper pipeline — reading four JSON files is
faster than booting the engine and cannot have side effects. Pepper is built
lazily, once, only when a request genuinely needs the event registry (options)
or the resolver (answers).
"""
import collections
import json
import os
import re
from decimal import Decimal

ZERO = Decimal("0.00")
MAX_BODY_BYTES = 36 * 1024 * 1024
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from backend.pepper.governance import access as acc

#: The reporting assistant's model clients. None = built from the config per task
#: (assistant/planner.py). Tests put a fake model here; production never sets it.
ASSISTANT_CLIENTS = None


class _ExclusiveServer(ThreadingHTTPServer):
    """ONE APP PER PORT. The stock server sets SO_REUSEADDR, which on Windows lets a second
    process bind a port already in use without an error - the old process keeps answering
    and a restart looks like it took when it did not (a new route then 404s)."""
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        import socket
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

_LOCK = threading.Lock()            # resolve_suspense mutates the books; serialize it


# ── the books, read straight off disk ────────────────────────────────────────

def _books(root):
    return os.path.join(root, "books")


def _read_json(path, default):
    """Missing or unreadable is not an error here — an empty inbox and a broken
    file must look different to the caller, so the caller gets `default` and the
    health endpoint reports what it could actually read."""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return default


def open_questions(root):
    """Parked bank lines the engine could not settle. Only `state == open` —
    a resolved item is history, not a question."""
    raw = _read_json(os.path.join(_books(root), "suspense.json"), {})
    items = []
    for bank_id, item in (raw or {}).items():
        if not isinstance(item, dict) or item.get("state", "open") != "open":
            continue
        row = dict(item)
        row["id"] = bank_id
        items.append(row)
    items.sort(key=lambda r: (str(r.get("date") or ""), r["id"]))
    return items


def halts(root):
    """Items the cognitive kernel refused to route. These need FACTS, not a
    category, so they carry no resolve target — only what is missing."""
    raw = _read_json(os.path.join(_books(root), "halts.json"), {})
    out = []
    for hid, item in (raw or {}).items():
        if not isinstance(item, dict):
            continue
        row = dict(item)
        row["id"] = hid
        out.append(row)
    return out


def review(root):
    """Flagged-for-review lines. Never blocks the close — it wants a human eye."""
    path = os.path.join(_books(root), "review.jsonl")
    out = []
    try:
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    try:
                        out.append(json.loads(line))
                    except ValueError:
                        continue            # one bad line must not hide the rest
    except Exception:
        pass
    return out


def summary(root):
    qs = open_questions(root)
    material = [q for q in qs if _abs_amount(q.get("amount")) >= 1000]
    return {
        "questions": len(qs),
        "halts": len(halts(root)),
        "review": len(review(root)),
        "material_questions": len(material),
        "unresolved_value": _fmt(sum(_abs_amount(q.get("amount")) for q in qs)),
    }


def _abs_amount(raw):
    try:
        return abs(float(str(raw).replace(",", "")))
    except Exception:
        return 0.0


def _today():
    import datetime
    return datetime.date.today().isoformat()


def _days_between(due, as_of):
    """Days `as_of` is past `due`. Negative means not yet due."""
    import datetime
    try:
        d = datetime.date.fromisoformat(str(due)[:10])
        a = datetime.date.fromisoformat(str(as_of)[:10])
    except Exception:
        return 0
    return (a - d).days


def _fmt(v):
    return "%.2f" % v


# ── the engine, only when a request truly needs it ───────────────────────────

def latest_run_root(repo):
    """The newest test-run root in the results folder (Demo/Testing Result), or None.

    A run does not write to the live root - it builds `<results>/<part>_<stamp>/_root`
    so a corpus pass cannot touch the real books. That is right, and it means a dashboard
    started before the run watches a directory the run will never fill. Following resolves
    the newest one on every request instead. Where results live is decided once, in
    backend/pepper/results.py."""
    from ..results import results_dir
    base = results_dir(repo, create=False)
    best, best_m = None, -1
    try:
        for name in os.listdir(base):
            run_dir = os.path.join(base, name)
            # A RUN IS A DEPLOYMENT OF TENANTS, not one set of books.
            #
            # The harness used to pool every company into a single `_root`, so a corpus
            # pass produced one journal, one subledger and one suspense queue holding four
            # businesses at once - which is what the dashboard was showing as a single
            # "_root" with 2,030 pending items. It now builds a root per entity and drops
            # an entities.json beside them, so the run directory IS the deployment and the
            # company picker lists the four by name.
            if os.path.exists(os.path.join(run_dir, "entities.json")):
                cand = run_dir
            else:
                cand = os.path.join(run_dir, "_root")   # a pooled run, from before
            if not os.path.isdir(cand):
                continue
            try:
                m = os.stat(os.path.join(cand, "books")).st_mtime
            except OSError:
                try:
                    m = os.stat(cand).st_mtime
                except OSError:
                    continue
            if m > best_m:
                best, best_m = cand, m
    except OSError:
        return None
    return best


class _Engine:
    """Lazy, cached Pepper. Building it reads the whole mind and the books, so it
    happens once and only for the two endpoints that cannot be answered from the
    files alone."""

    # HOW MANY TENANTS MAY BE RESIDENT AT ONCE.
    #
    # Each Pepper holds the whole Mind plus that entity's books. Ten of them is ten
    # copies of the principles in memory, and an unbounded dict means the hundredth
    # customer to load a dashboard decides how much RAM this process uses. Least-recently
    # used is evicted; evicting costs one rebuild, which is the cheap side of the trade.
    MAX_RESIDENT = 4

    def __init__(self, root, base=None, follow=False):
        self.root = root
        # FOLLOW MODE. Explicit, never inferred: a dashboard that silently changed whose
        # books it showed would be worse than one that showed the wrong ones, because
        # nobody would think to check. `/api/health` reports the root it settled on.
        self.follow = follow
        self.repo = base or root
        # WHERE entities.json LIVES. It belongs beside the roots it maps, which is the
        # directory the server was pointed at - not this file's package. Deriving it from
        # __file__ meant a deployment served from anywhere else looked for its tenant map
        # inside the installed library.
        self.base = base or root
        # entity_id -> (pepper, fingerprint). ONE SLOT WAS THE BUG: a second tenant
        # replaced the first, so two dashboards open side by side would each evict the
        # other and rebuild on every request - and worse, whichever built last served
        # BOTH, because callers held no entity of their own.
        self._by_entity = collections.OrderedDict()
        # The dashboard fires snapshot, series, spotlight and statements at once, and
        # this is a threading server: without the lock all four would build their own
        # Pepper against the same books at the same time.
        self._lock = threading.Lock()

    def _fingerprint(self, root=None):
        """A cheap stat over books/. A RUN IN PROGRESS REWRITES THESE FILES, and a
        cached engine would otherwise freeze the dashboard at whatever it loaded when
        the server started — the figures would look settled while the run kept going.
        Stat is nearly free; rebuilding only when the books actually moved is not."""
        root = root or self.root
        # the root itself is part of the fingerprint: following from one run to the next
        # must rebuild even if the books happen to look alike
        out = [("__root__", root)]
        try:
            for name in sorted(os.listdir(_books(root))):
                path = os.path.join(_books(root), name)
                try:
                    st = os.stat(path)
                except OSError:
                    continue
                # FILES ONLY. The fingerprint asks one question — "have the books
                # moved?" — and a subdirectory's mtime does not answer it. books/
                # gained one when attachments arrived, so filing an invoice bumped
                # the directory, changed the fingerprint, and made the next request
                # tear down and rebuild the whole Pepper: the entire Mind re-read
                # because somebody attached a PDF. Evidence is not a posting, and
                # the cache must not treat it as one.
                if os.path.isdir(path):
                    continue
                out.append((name, st.st_mtime_ns, st.st_size))
        except OSError:
            pass                        # no books yet — a run has not written any
        return tuple(out)

    def get(self, entity_id=""):
        """The Pepper for one tenant, built at most once per change to its books.

        `entity_id` empty is the configured root and today's behaviour exactly - a
        single-tenant install needs no registry and sees no difference."""
        from backend.pepper.orchestrator.pipeline import Pepper
        from backend.pepper import entities as ent_mod
        key = (entity_id or "").strip()
        base = self.base
        if self.follow:
            # re-resolved per request, so a run that starts after the server does is
            # picked up without a restart. The resolved directory is also the REGISTRY
            # base when the run wrote one, which is what makes the four companies
            # selectable rather than merged.
            found = latest_run_root(self.repo)
            if found:
                self.root = found
                base = found
        # ONE RULE, SO THERE IS NOTHING TO GET WRONG:
        #
        #   entities.json beside --root  ->  that directory is a DEPLOYMENT of tenants,
        #                                    and --root is not itself a Pepper root
        #   no entities.json             ->  --root is one company's books, as before
        #
        # Defaulting `base` to `root` alone was ambiguous: pointed at a tenant folder it
        # looked for the tenant map inside the tenant, and every lookup 404'd - including
        # the valid ones, which is the worst kind of wrong because it looks like the
        # registry rather than the path.
        reg = ent_mod.Registry(base, default_root=self.root)
        if key:
            # Resolve OUTSIDE the lock: an unknown or suspended tenant must raise before
            # it can evict a resident one, and resolution reads a small file.
            root = reg.resolve(key).root
        elif reg.default_id:
            key = reg.default_id            # a deployment serves its default tenant
            root = reg.resolve(key).root
        else:
            root = self.root
        fp = self._fingerprint(root)
        with self._lock:
            hit = self._by_entity.get(key)
            if hit is not None and hit[1] == fp:
                self._by_entity.move_to_end(key)      # least-recently-used ordering
                return hit[0]
            p = (Pepper.for_entity(key, base=base, default_root=self.root)
                 if key else Pepper(self.root))
            self._by_entity[key] = (p, fp)
            self._by_entity.move_to_end(key)
            while len(self._by_entity) > self.MAX_RESIDENT:
                self._by_entity.popitem(last=False)
            return p

    def base_now(self):
        """Where the tenant registry lives RIGHT NOW.

        `/api/entities` read the static base, so while following a run it listed the
        deployment the server STARTED in - none - while every other endpoint resolved
        against the run. The picker said "one company" over a four-company run."""
        if self.follow:
            return latest_run_root(self.repo) or self.base
        return self.base

    def root_now(self, entity_id=""):
        """The root a request should read RIGHT NOW - re-resolved when following.

        For a run directory holding several tenants, this resolves through the registry so
        the file-reading endpoints see the SAME company the engine-backed ones do."""
        base = self.base_now() if self.follow else self.root
        try:
            from backend.pepper import entities as ent_mod
            reg = ent_mod.Registry(base, default_root=base)
            if reg.entities:
                return reg.resolve(entity_id).root
        except Exception:
            pass
        return base

    def reload(self):
        with self._lock:
            self._by_entity.clear()


class _Scoped:
    """One request's view of the shared engine cache, bound to one tenant.

    The handlers were written against `engine.get()` with no argument, and rewriting
    nine callsites to pass an entity would have meant nine chances to forget one - and a
    forgotten one serves another company's books, silently. Binding once at the top of
    the request makes that impossible to get wrong."""

    def __init__(self, engine, entity_id):
        self._engine = engine
        self._entity = entity_id
        if entity_id:
            self._engine.get(entity_id)      # resolve now: unknown tenant -> 404, not 500

    def get(self):
        return self._engine.get(self._entity)

    def root_now(self):
        return self._engine.root_now(self._entity)

    def base_now(self):
        return self._engine.base_now()

    @property
    def follow(self):
        return getattr(self._engine, "follow", False)

    def reload(self):
        self._engine.reload()


def _dash(engine):
    """The five calculators. Nothing here recomputes a balance — Dashboard reads the
    ledger, the journal and the IAS 7 classification, and a second implementation of a
    number is a second set of books."""
    from backend.pepper.dashboard import Dashboard
    return Dashboard(engine.get())


def _horizon(engine):
    """The last date the BOOKS know about, or "" if they are empty.

    Not the wall clock. `_period` said "the last 3 months of the books" and read
    `date.today()`, so the window it produced depended on WHEN the page was opened rather
    than on what the books contain — and on a corpus that ends 2026-07-14, opened on
    2026-09-04, it selected a window almost entirely past the end of the data. Cash flow
    read £0.00 and the page said "no movement in this period", which was true of the window
    and false of the books.

    The same wall-clock mistake was found and fixed in `ledger/controls.py` a fortnight
    earlier: a check whose answer moves on its own is not a check, and a window that moves
    on its own is not a window."""
    try:
        return max([str(d)[:10] for d, _n, _l in engine.get().ledger.journal] or [""]) or ""
    except Exception:
        return ""


def _period(query, root, horizon=""):
    """start/end from the query, defaulting to the last 3 months OF THE BOOKS."""
    import datetime
    end = (query.get("end") or [""])[0]
    start = (query.get("start") or [""])[0]
    if not end:
        end = horizon or datetime.date.today().isoformat()
    if not start:
        y, m = int(end[:4]), int(end[5:7])
        m -= 2
        if m <= 0:
            y, m = y - 1, m + 12
        start = "%04d-%02d-01" % (y, m)
    return start, end


def _month_windows(start, end):
    """Whole calendar months between two dates, oldest first."""
    import calendar
    y, m = int(start[:4]), int(start[5:7])
    ey, em = int(end[:4]), int(end[5:7])
    out = []
    while (y, m) <= (ey, em):
        last = calendar.monthrange(y, m)[1]
        out.append(("%04d-%02d-01" % (y, m), "%04d-%02d-%02d" % (y, m, last),
                    "%04d-%02d" % (y, m)))
        m += 1
        if m > 12:
            y, m = y + 1, 1
    return out[-12:]                       # a year of columns is already a wide table


def spotlight(engine, start, end, dimension="event", multiple=None, sigma=None):
    """Level 2 of the anomaly detector: per series, per period.

    The immune system already guards a single transaction against its counterparty's
    history. This asks the other question — is THIS MONTH unusual for THIS FLOW — using
    `Dashboard.baseline`, which is the immune system's own statistic. One definition of
    'unusual', two levels of it."""
    d = _dash(engine)
    series = d.series(start, end, dimension)
    hits = []
    for key, buckets in series.items():
        if len(buckets) < 3:
            continue                       # a short history cannot manufacture an outlier
        history = [abs(b["amount"]) for b in buckets[:-1]]
        latest = buckets[-1]
        base = d.baseline(history, multiple=multiple, sigma=sigma)
        if not base:
            continue
        value = abs(latest["amount"])
        ceiling = base.get("ceiling") or base.get("floor")
        if ceiling and float(value) > float(ceiling):
            hits.append({
                "key": key, "dimension": dimension,
                "month": latest["month"], "amount": latest["amount"], "n": latest["n"],
                "median": base.get("median"), "ceiling": ceiling,
                "detail": "%s ran at %s a month; this month is %s"
                          % (key, base.get("median"), value),
            })
    hits.sort(key=lambda h: -float(h["amount"]))
    return {"period": {"start": start, "end": end}, "dimension": dimension,
            "count": len(hits), "items": hits}


# THE COMPANY'S OWN SETTINGS, AND ONLY THOSE. The settings file also holds model
# providers, endpoints, key names and channel ids - deployment detail a browser has no
# business seeing - so this is a list of what may go out, never "the file minus X".
SETTINGS_SHOWN = ("legal_name", "trading_names", "framework", "functional_currency",
                  "financial_year_end", "interim_reporting", "holds_inventory",
                  "lease_model", "invoice_revenue", "capitalisation_floor",
                  "ppe_life_months", "intangible_life_months", "review_threshold")
POLICY_SHOWN = ("ias16_model", "ias40_model", "inventory")


def settings_view(root):
    """What Company > Settings shows, read from the company's settings file through the
    same loader the engine uses - so the screen and the books cannot disagree. Read-only."""
    from backend.pepper import config as pcfg
    cfg = pcfg.load(root)
    out = {}
    for k in SETTINGS_SHOWN:
        v = getattr(cfg, k)
        out[k] = (str(v) if isinstance(v, Decimal) else list(v) if isinstance(v, tuple) else v)
    out["policy"] = {k: cfg.policy.get(k) for k in POLICY_SHOWN if k in cfg.policy}
    return out


def options_for(engine, bank_id):
    """The REAL whitelist, from the same builder the WhatsApp channel uses —
    so the web app offers exactly what the engine will accept, no more."""
    from backend.pepper.messaging import evidence
    p = engine.get()
    item = p.suspense.get(bank_id)
    if not item or item.get("state") != "open":
        return None
    names = evidence.build_options(p, item)
    return [{"value": n, "label": evidence.label(n)} for n in names]


# ── http ─────────────────────────────────────────────────────────────────────

def make_handler(root, _engine, allow_writes, ui_path):
    class Handler(BaseHTTPRequestHandler):
        server_version = "Pepper"

        def _send(self, code, body, ctype="application/json; charset=utf-8"):
            data = body.encode("utf-8") if isinstance(body, str) else body
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)

        def _json(self, code, payload):
            self._code = code
            self._send(code, json.dumps(payload, indent=1))

        def _allowed_hosts(self):
            port = self.server.server_address[1]
            loopback = ["127.0.0.1:%d" % port, "localhost:%d" % port,
                        "[::1]:%d" % port]
            proxy = [host.strip() for host in
                     os.environ.get("PEPPER_ALLOWED_HOSTS", "").split(",")
                     if host.strip()]
            return loopback, proxy

        def _host_ok(self):
            host = self.headers.get("Host")
            if host is None:
                return True
            loopback, proxy = self._allowed_hosts()
            return host.strip().casefold() in {
                item.casefold() for item in loopback + proxy}

        def _origin_ok(self):
            origin = self.headers.get("Origin")
            if origin is None:
                return True
            loopback, proxy = self._allowed_hosts()
            allowed = {"http://" + host for host in loopback}
            allowed.update("http://" + host for host in proxy)
            allowed.update("https://" + host for host in proxy)
            return origin.strip().casefold() in {
                item.casefold() for item in allowed}

        def _identify(self, pep, action, target=""):
            """(actor, refused). The person named in X-Pepper-User, checked against this
            company's people. Founder mode (nobody set up) is the founder.

            `refused` is True once the 401/403 HAS BEEN SENT, and the caller must stop.
            It was the response object at first - which is None, because `_json` returns
            nothing - so every refusal was sent and then the request ran anyway."""
            who = str(self.headers.get("X-Pepper-User") or "").strip()[:40]
            if not pep.access.configured():
                return acc.FOUNDER, False
            u = pep.access.user(who)
            if not u or not u.get("active"):
                if who:
                    pep.access.record(who, action, "refused", target or self.path[:80],
                                      "not an active person on these books", "web")
                self._json(401, {
                    "error": "who_are_you",
                    "detail": "say who is acting - pick a person",
                    "people": [{"id": x["id"], "name": x["name"]}
                               for x in pep.access.users() if x.get("active")]})
                return None, True
            if not pep.access.can(who, action):
                detail = "not permitted"
                try:
                    pep.access.permit(who, action, target or self.path[:80], "", "web")
                except PermissionError as exc:
                    detail = str(exc)[:200]
                self._json(403, {"error": "not_permitted", "detail": detail})
                return None, True
            return who, False

        def _people_brief(self, engine):
            try:
                pep = engine.get()
            except Exception:
                return {"configured": False, "people": []}
            roles = {r["id"]: r["name"] for r in pep.access.roles()}
            return {"configured": pep.access.configured(),
                    "people": [{"id": u["id"], "name": u["name"],
                                "role": roles.get(u.get("role"), u.get("role"))}
                               for u in pep.access.users() if u.get("active")]}

        def log_message(self, fmt, *args):
            pass                        # the books are the log; stdout stays quiet

        # ── GET ──────────────────────────────────────────────────────────────
        def do_GET(self):
            if not self._host_ok():
                return self._json(403, {"error": "bad_host"})
            url = urllib.parse.urlparse(self.path)
            path = url.path.rstrip("/") or "/"
            query = urllib.parse.parse_qs(url.query)

            # THE APP'S SHARED FILES - frontend-display/ui/*.css|js|svg, one stylesheet
            # and the shell's scripts that every page links instead of carrying its own
            # copy. Read-only, flat names only, no engine and no person needed: they
            # are the same bytes for every tenant.
            if path.startswith("/ui/"):
                name = path[len("/ui/"):]
                kinds = {".css": "text/css", ".js": "text/javascript",
                         ".svg": "image/svg+xml"}
                ext = os.path.splitext(name)[1].lower()
                if ext not in kinds or not re.fullmatch(r"[A-Za-z0-9_.-]+", name) \
                        or name.startswith("."):
                    return self._send(404, "not found", "text/plain; charset=utf-8")
                try:
                    with open(os.path.join(os.path.dirname(ui_path), "ui", name),
                              "r", encoding="utf-8") as fh:
                        return self._send(200, fh.read(), kinds[ext] + "; charset=utf-8")
                except OSError:
                    return self._send(404, "not found", "text/plain; charset=utf-8")

            # ?entity= ON EVERY ROUTE, threaded HERE rather than at nine callsites.
            #
            # `engine` becomes a per-request view bound to one tenant, so the handlers
            # below keep calling `engine.get()` and get the right books. Absent means the
            # configured root - a single-tenant install behaves exactly as before, which
            # is the condition for this being an addition rather than a migration.
            entity_id = (query.get("entity") or [""])[0].strip()
            try:
                engine = _Scoped(_engine, entity_id)
            except KeyError as exc:
                return self._json(404, {"error": "unknown_entity",
                                        "detail": str(exc)[:200]})

            # THE ACTIVE ROOT, resolved once per request.
            #
            # The file-reading endpoints (summary, questions, halts, review) read books/
            # directly and were closed over the STARTUP root. In follow mode that is
            # stale the moment a run begins, and the result would be a split dashboard:
            # the engine-backed tiles following the run while the needs-action panel
            # showed the live root's empty queue. Half-right is worse than wrong here,
            # because nothing on screen would look broken.
            active = engine.root_now()

            # WHO IS ASKING. Every data route but health and the tenant list needs a
            # person once a company has people; `view` is the least any read requires.
            self._actor = acc.FOUNDER
            if path.startswith("/api/") and path not in ("/api/health", "/api/entities"):
                try:
                    pep_g = engine.get()
                except Exception:
                    pep_g = None
                if pep_g is not None:
                    actor, refusal = self._identify(pep_g, "view")
                    if refusal:
                        return
                    self._actor = actor

            if path == "/api/entities":
                # Which tenants this deployment serves. No roots - where books live is
                # deployment detail, not something a browser needs.
                from backend.pepper import entities as ent_mod
                reg = ent_mod.Registry(engine.base_now(), default_root=active)
                return self._json(200, {"entities": reg.listing(),
                                        "default": reg.default_id,
                                        "problems": reg.problems})

            if path == "/api/settings":
                return self._json(200, settings_view(active))

            if path == "/":
                try:
                    with open(ui_path, "r", encoding="utf-8") as fh:
                        return self._send(200, fh.read(), "text/html; charset=utf-8")
                except Exception:
                    return self._send(404, "dashboard not found at %s" % ui_path,
                                      "text/plain; charset=utf-8")

            if path == "/statement-setup":
                # A second page from the same folder, same origin — the app frames it
                # rather than absorbing 60KB of another screen's logic.
                page = os.path.join(os.path.dirname(ui_path), "statement-setup.html")
                try:
                    with open(page, "r", encoding="utf-8") as fh:
                        return self._send(200, fh.read(), "text/html; charset=utf-8")
                except Exception:
                    return self._send(404, "statement-setup.html not found",
                                      "text/plain; charset=utf-8")

            if path == "/assistant":
                page = os.path.join(os.path.dirname(ui_path), "assistant.html")
                try:
                    with open(page, "r", encoding="utf-8") as fh:
                        return self._send(200, fh.read(), "text/html; charset=utf-8")
                except Exception:
                    return self._send(404, "assistant.html not found",
                                      "text/plain; charset=utf-8")

            if path.startswith("/api/assistant-"):
                from backend.pepper.assistant import tasks as atk
                pep = engine.get()
                store = atk.TaskStore(pep.root)
                actor = self._actor
                tid = (query.get("id") or [""])[0]
                try:
                    if path == "/api/assistant-tasks":
                        mine = None if pep.access.can(actor, "view_activity") else actor
                        return self._json(200, {"tasks": store.listing(mine)})
                    t = self._own_task(pep, store, tid, actor, any_approver=True)
                    if path == "/api/assistant-task":
                        res = store.results(tid) or {}
                        from backend.pepper import serial
                        # the figures without their refs: a trace is asked for per figure
                        tables = [{"query": r["query"], "args": r.get("args"),
                                   "note": r.get("note"), "missing": r.get("missing"),
                                   "rows": [dict({k: v for k, v in row.items() if k != "refs"},
                                                 records=len(row.get("refs") or []))
                                            for row in r.get("rows") or []]}
                                  for r in res.get("results") or []]
                        return self._json(200, serial.jsonable({"task": t, "tables": tables}))
                    if path == "/api/assistant-trace":
                        from backend.pepper import serial
                        return self._json(200, serial.jsonable(store.trace(
                            pep, tid, (query.get("q") or ["0"])[0],
                            (query.get("row") or ["0"])[0])))
                    if path == "/api/assistant-page":
                        return self._json(200, store.page(tid, (query.get("page") or ["1"])[0]))
                    if path == "/api/assistant-excel":
                        if t.get("kind") == "document":
                            return self._json(400, {"error": "not_a_report",
                                                    "detail": "a document task has no workbook"})
                        # wrapped in JSON, like the invoice PDF: a download manager hooked
                        # into the browser grabs anything that looks like a file
                        import base64
                        from backend.pepper.assistant import excel as axl
                        res = store.results(tid)
                        if not res:
                            return self._json(409, {"error": "not_ready",
                                                    "detail": "the report is not ready yet"})
                        data = axl.build(t, res)
                        pep.access.record(actor, "view", "done", "assistant " + tid,
                                          "downloaded the Excel report", "web")
                        return self._json(200, {"name": "pepper-report-%s.xlsx" % tid,
                                                "xlsx": base64.b64encode(data).decode()})
                except PermissionError as exc:
                    return self._json(403, {"error": "not_permitted", "detail": str(exc)})
                except (KeyError, IndexError, ValueError) as exc:
                    return self._json(404, {"error": "not_found", "detail": str(exc)[:200]})
                return self._json(404, {"error": "no route %s" % path})

            if path == "/payments":
                page = os.path.join(os.path.dirname(ui_path), "payments.html")
                try:
                    with open(page, "r", encoding="utf-8") as fh:
                        return self._send(200, fh.read(), "text/html; charset=utf-8")
                except Exception:
                    return self._send(404, "payments.html not found",
                                      "text/plain; charset=utf-8")

            if path == "/people":
                page = os.path.join(os.path.dirname(ui_path), "people.html")
                try:
                    with open(page, "r", encoding="utf-8") as fh:
                        return self._send(200, fh.read(), "text/html; charset=utf-8")
                except Exception:
                    return self._send(404, "people.html not found",
                                      "text/plain; charset=utf-8")

            if path == "/invoice":
                # THE INVOICE MAKER. Same folder, same origin, same pattern as the
                # statement-setup page: the screen is a file, the state is the API's.
                page = os.path.join(os.path.dirname(ui_path), "invoice.html")
                try:
                    with open(page, "r", encoding="utf-8") as fh:
                        return self._send(200, fh.read(), "text/html; charset=utf-8")
                except Exception:
                    return self._send(404, "invoice.html not found",
                                      "text/plain; charset=utf-8")

            if path == "/api/invoice-pdf":
                # THE PDF IS BUILT HERE, so the "Pay online" link is a real link in the
                # file whatever the person's print settings are (web/invoice_pdf.py).
                inv_id = (query.get("id") or [""])[0].strip()
                try:
                    from backend.pepper.web import invoice_pdf
                    pep = engine.get()
                    rec = pep._invoice_book()["invoices"].get(inv_id)
                    if rec is None:
                        return self._json(404, {"error": "no invoice %s" % inv_id})
                    if not rec.get("number"):
                        # a draft has no number yet; it prints the one it will take when
                        # issued, as the screen shows - nothing is reserved by printing
                        rec = dict(rec, number=pep.invoice_state().get("next_number") or "")
                    data = invoice_pdf.render(rec)
                except Exception as exc:
                    return self._json(500, {"error": type(exc).__name__,
                                            "detail": str(exc)[:200]})
                name = "%s.pdf" % (rec.get("number") or "invoice-draft")
                if (query.get("as") or [""])[0] == "json":
                    # THE SCREEN'S ROUTE. A download manager hooked into the browser (IDM)
                    # grabs any response that looks like a PDF file - even one fetched by
                    # the page, even a blob saved from memory. Wrapped in JSON it is just
                    # data; the page rebuilds the file and opens it in the browser's viewer.
                    import base64
                    return self._json(200, {"name": name,
                                            "pdf": base64.b64encode(data).decode("ascii")})
                self.send_response(200)
                self.send_header("Content-Type", "application/pdf")
                # inline: opened directly, it shows in the browser's own PDF viewer
                # rather than being handed to a download manager
                self.send_header("Content-Disposition", 'inline; filename="%s"' % name)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(data)
                return

            if path == "/api/stripe-status":
                try:
                    pep = engine.get()
                    base = (pep.cfg.base_url or "").rstrip("/")
                    return self._json(200, {"stripe": pep.stripe_status(),
                                            "link_existing_url": base +
                                            "/integrations/stripe/link-existing?tenant=" +
                                            urllib.parse.quote(entity_id or "default")})
                except Exception as exc:
                    return self._json(500, {"error": type(exc).__name__})

            if path == "/api/invoices":
                try:
                    pep = engine.get()
                    # recurring invoices fall due by the calendar: raise any that have,
                    # as drafts - issued only where writes are on and the profile says so
                    with pep.as_actor("system"):      # the schedule, not the viewer
                        raised = pep.run_recurring(allow_issue=allow_writes)
                    return self._json(200, dict(pep.invoice_state(),
                                                writes_enabled=allow_writes,
                                                raised=[{"profile": a, "invoice": b,
                                                         "outcome": c} for a, b, c in raised]))
                except Exception as exc:
                    return self._json(500, {"error": type(exc).__name__,
                                            "detail": str(exc)[:200]})

            if path == "/api/health":
                books = _books(active)
                return self._json(200, {
                    "ok": os.path.isdir(books),
                    "root": active,
                    "books": books,
                    "writes_enabled": allow_writes,
                    "following": bool(getattr(_engine, "follow", False)),
                    "started_from": root,
                    "files": {name: os.path.exists(os.path.join(books, name))
                              for name in ("suspense.json", "halts.json", "review.jsonl")},
                    "people": self._people_brief(engine),
                })

            if path == "/api/people":
                with engine.get().as_actor(self._actor, "web") as pep:
                    return self._json(200, pep.people_state())

            if path == "/api/activity":
                # THE ACCOUNTABILITY LOG. Seeing it is itself an action a role must hold;
                # the chain is verified on every read so a doctored file says so here.
                pep = engine.get()
                actor, refusal = self._identify(pep, "view_activity")
                if refusal:
                    return
                ok, n, bad = pep.access.verify()
                return self._json(200, {
                    "chain": {"ok": ok, "entries": n, "first_bad": bad},
                    "rows": pep.access.activity(
                        limit=int((query.get("limit") or ["500"])[0] or 500),
                        who=(query.get("who") or [""])[0] or None,
                        action=(query.get("action") or [""])[0] or None)})

            if path == "/api/summary":
                return self._json(200, summary(active))

            if path == "/api/questions":
                return self._json(200, {"questions": open_questions(active)})

            if path == "/api/halts":
                return self._json(200, {"halts": halts(active)})

            if path == "/api/review":
                return self._json(200, {"review": review(active)})

            if path == "/api/connections":
                # THINGS THE ENGINE UNDERSTOOD AND CANNOT RECOGNISE WITHOUT A CONTRACT.
                #
                # A separate queue from suspense and from cost allocation, because it is a
                # separate question. Suspense asks "what was this?". Allocation asks
                # "which caption?". This asks "how long is the agreement, and at what
                # rate?" — a fact no statement line carries and no model should invent,
                # and the reason a £391 vehicle lease was quietly expensed every month.
                #
                # Each row carries the FIELDS to collect and where to post them, read
                # from the engine's own TERM_NEEDS, so the form is defined once beside
                # the accounting rather than typed out again in the page.
                from backend.pepper import serial
                p = engine.get()
                needs = getattr(p, "TERM_NEEDS", {}) or {}
                rows = []
                for bank_id, it in (p.suspense or {}).items():
                    if it.get("state") != "open" or not it.get("needs"):
                        continue
                    spec = needs.get(it["needs"]) or {}
                    rows.append({
                        "id": bank_id, "date": it.get("date"),
                        "description": it.get("desc"),
                        "amount": Decimal(str(it.get("amount") or 0)),
                        "needs": it["needs"], "title": spec.get("title", it["needs"]),
                        "standard": spec.get("standard", ""),
                        "why": it.get("ask") or spec.get("why", ""),
                        "identified_as": it.get("identified_as") or [],
                        "fields": spec.get("fields", []),
                        "post_to": spec.get("post_to", "")})
                rows.sort(key=lambda r: -abs(r["amount"]))
                return self._json(200, serial.jsonable({
                    "connections": rows,
                    "total": sum((abs(r["amount"]) for r in rows), Decimal("0.00")),
                    "kinds": sorted({r["needs"] for r in rows}),
                    "note": "each needs a contract fact no bank statement carries"}))

            if path == "/api/cost-reviews":
                # THE THIRD QUEUE, AND IT HAD NO DOOR.
                #
                # Suspense holds rows the engine could not identify. Todos hold rows it
                # identified whose document has not arrived. This holds rows it identified
                # and POSTED — an ordinary current-period expense — where only the
                # reporting caption is still open. `cost_reviews` was written by the
                # engine and read by nothing: no endpoint, no inbox entry, no screen. Yet
                # `_cost_review_checks` blocks the close until the queue is empty, so the
                # books were gated on a list nobody could see, let alone answer.
                #
                # GROUPED, not per row. One confirmed purpose settles every payment under
                # the same agreement — which is the entire reason the assessment computes
                # a scope key instead of asking about each transaction separately.
                from backend.pepper import serial
                from backend.pepper.mind import cost_classifier as cc
                p = engine.get()
                groups = []
                for key, g in (getattr(p, "cost_reviews", None) or {}).items():
                    items = [dict(bank_id=b, **row) for b, row in g["items"].items()
                             if row.get("state") == "open"]
                    if not items:
                        continue
                    groups.append({
                        "key": key, "counterparty": g.get("counterparty"),
                        "ask": g.get("ask"), "reason": g.get("reason"),
                        "kind": g.get("kind"), "evidence": g.get("evidence"),
                        "items": sorted(items, key=lambda r: r.get("date") or ""),
                        "count": len(items),
                        "total": sum((Decimal(str(r.get("amount") or 0))
                                      for r in items), Decimal("0.00")),
                        # only a caption is missing where the cost already sits in the
                        # holding account; Suspense means the TREATMENT is unresolved too
                        "posted": all(r.get("account") != "Suspense" for r in items)})
                # ANSWERED, KEPT VISIBLE. An allocation is a judgement someone made, and a
                # queue that forgets its answers gives nobody a way to notice a wrong one.
                resolved = []
                for key, g in (getattr(p, "cost_reviews", None) or {}).items():
                    done = [dict(bank_id=b, **row) for b, row in g["items"].items()
                            if row.get("state") == "resolved"]
                    if not done:
                        continue
                    resolved.append({
                        "key": key, "counterparty": g.get("counterparty"),
                        "function": g.get("function"), "items": done,
                        "count": len(done), "posted": True,
                        "ask": "allocated to %s" % (g.get("function") or "?"),
                        "total": sum((Decimal(str(r.get("amount") or 0))
                                      for r in done), Decimal("0.00"))})
                resolved.sort(key=lambda g: -g["total"])
                groups.sort(key=lambda g: -g["total"])
                return self._json(200, serial.jsonable({
                    "groups": groups,
                    "resolved": resolved,
                    "total": sum((g["total"] for g in groups), Decimal("0.00")),
                    # THE LIVE VOCABULARY, NOT THE ALIAS TABLE. `FN_ACCT` also carries
                    # retired names (`g_and_a`, `sales_marketing`) which are READ so old
                    # caches still resolve and must never be WRITTEN — offering them in a
                    # dropdown is precisely how a retired name gets written back.
                    "functions": sorted(cc.FUNCTIONS),
                    "note": "one answer settles every payment sharing an agreement"}))

            if path == "/api/todos":
                # WHAT THE OWNER MUST SUPPLY — a different queue from suspense, and the
                # distinction is the point. Suspense holds rows the engine could not
                # identify. This holds rows it identified perfectly whose supporting
                # document has not arrived: 369 Wise payouts are one request for one
                # reconciliation, not 369 questions about what a payout is.
                #
                # Sorted by value, because the largest missing document is the one worth
                # chasing first.
                try:
                    from backend.pepper import serial
                    eng = engine.get() if hasattr(engine, "get") else engine
                    items = sorted((getattr(eng, "todos", None) or {}).values(),
                                   key=lambda t: -abs(float(t.get("amount") or 0)))
                    return self._json(200, serial.jsonable(
                        {"todos": [t for t in items if t.get("state") == "open"],
                         "done": [t for t in items if t.get("state") != "open"]}))
                except Exception as exc:
                    return self._json(500, {"error": type(exc).__name__,
                                            "detail": str(exc)[:400]})

            if path == "/api/statements":
                from backend.pepper import serial
                from backend.pepper.ledger import ias1, presentation as pr
                as_of = (query.get("as_of") or [""])[0]
                try:
                    p = engine.get()
                    as_of = as_of or __import__("datetime").date.today().isoformat()
                    rev, cos, gross, below, op, oth = pr.statutory_pnl(p.ledger)
                    # By-month columns, when asked for: the SAME face, scoped to
                    # each window by presentation.statutory_pnl_period.
                    months = []
                    if (query.get("by") or [""])[0] == "month":
                        entries = (p.journal_records()
                                   if hasattr(p, "journal_records") else [])
                        start = (query.get("start") or [""])[0] or as_of[:8] + "01"
                        for ms, me, label in _month_windows(start, as_of):
                            r2, c2, g2, b2, o2, x2 = pr.statutory_pnl_period(
                                p.ledger, entries, ms, me)
                            months.append({
                                "month": label, "start": ms, "end": me,
                                "revenue": r2, "cost_of_sales": c2, "gross_profit": g2,
                                "below_gross": [{"caption": c, "amount": v} for c, v in b2],
                                "operating_profit": o2, "other": x2, "net": o2 + x2})
                    # WHAT EACH CAPTION IS MADE OF, from the same roll-up that produced
                    # the caption. A face line the reader cannot open is a number they
                    # have to take on trust, and "Administrative expenses 260,837.25"
                    # is exactly the line nobody can act on.
                    detail = pr.caption_accounts(
                        {a: p.ledger.balance(a) for a in p.ledger.coa}, p.ledger.coa)
                    pack = ias1.pack(p.ledger, as_of, p.sub,
                                     bank_accounts=p.accounts.gl_accounts())
                except Exception as exc:
                    return self._json(500, {"error": type(exc).__name__,
                                            "detail": str(exc)[:400]})
                return self._json(200, serial.jsonable({
                    "as_of": as_of,
                    # IAS 1.103 by-function face, straight from presentation.py —
                    # not a second P&L assembled here.
                    "pnl": {"revenue": rev, "cost_of_sales": cos, "gross_profit": gross,
                            "below_gross": [
                                {"caption": c, "amount": v,
                                 "accounts": [{"account": a, "amount": m}
                                              for a, m in detail.get(c, [])]}
                                for c, v in below],
                            # Cost of sales sits above the gross line and so is not in
                            # `below_gross`, but it is the biggest caption on this face
                            # and the least self-explanatory. It opens too.
                            "cost_of_sales_accounts": [
                                {"account": a, "amount": m}
                                for a, m in detail.get("Cost of sales", [])],
                            "operating_profit": op, "other": oth, "net": op + oth},
                    "sofp": pack,
                    "months": months,
                    "scope": "as_of",
                    "note": ("Cumulative position at as_of. A per-period P&L belongs in "
                             "presentation.statutory_pnl(ledger, start, end); deriving one "
                             "here would be a second set of books."),
                }))

            if path in ("/api/snapshot", "/api/series", "/api/inbox",
                        "/api/spotlight", "/api/cashflow"):
                from backend.pepper import serial
                start, end = _period(query, root, _horizon(engine))
                basis = (query.get("basis") or ["accrual"])[0]
                try:
                    if path == "/api/snapshot":
                        d = _dash(engine)
                        payload = d.snapshot(start, end, basis)
                    elif path == "/api/cashflow":
                        payload = _dash(engine).cash_flow(start, end)
                    elif path == "/api/series":
                        dim = (query.get("dimension") or ["event"])[0]
                        payload = {"period": {"start": start, "end": end},
                                   "dimension": dim,
                                   "series": _dash(engine).series(start, end, dim)}
                    elif path == "/api/spotlight":
                        dim = (query.get("dimension") or ["event"])[0]
                        payload = spotlight(engine, start, end, dim)
                    else:
                        limit = int((query.get("limit") or ["0"])[0] or 0)
                        offset = int((query.get("offset") or ["0"])[0] or 0)
                        payload = engine.get().inbox(limit, offset)
                except Exception as exc:
                    return self._json(500, {"error": type(exc).__name__,
                                            "detail": str(exc)[:400]})
                # money leaves as exact strings — a float here is a wrong number on a screen
                return self._json(200, serial.jsonable(payload))

            if path == "/api/accounts":
                # The chart of accounts as the RUN built it. Before a run there are no
                # accounts, and the setup screen must show captions with nothing under
                # them rather than a plausible-looking bank nobody has seen yet.
                from backend.pepper import serial
                try:
                    p = engine.get()
                    coa = getattr(p.ledger, "coa", {}) or {}
                    # THE CHART IS A TEMPLATE; THE JOURNAL IS THE FACT.
                    # the_mind seeds every account this engine can post to, so a bare
                    # chart already contains "Mortgage payable" for a client who has no
                    # mortgage. `used` is the honest signal: an account this entity has
                    # actually posted to, or holds a balance in.
                    touched = set()
                    jpath = os.path.join(_books(root), "journal.jsonl")
                    try:
                        with open(jpath, "r", encoding="utf-8") as fh:
                            for line in fh:
                                line = line.strip()
                                if not line:
                                    continue
                                try:
                                    entry = json.loads(line)
                                except ValueError:
                                    continue
                                for leg in entry.get("lines") or []:
                                    if leg:
                                        touched.add(str(leg[0]))
                    except Exception:
                        pass                    # no journal yet — nothing is used
                    rows = []
                    for acct in sorted(coa):
                        kind = coa[acct]
                        bal = p.ledger.balance(acct)
                        rows.append({"account": acct, "type": kind,
                                     "statement": ("is" if kind in ("income", "expense")
                                                   else "bs"),
                                     "balance": bal,
                                     "used": acct in touched or str(bal) not in ("0.00", "0")})
                except Exception as exc:
                    return self._json(500, {"error": type(exc).__name__,
                                            "detail": str(exc)[:400]})
                used = [r for r in rows if r["used"]]
                return self._json(200, serial.jsonable(
                    {"count": len(rows), "used_count": len(used), "accounts": rows}))


            if path == "/api/journal":
                # THE DRILL-DOWN. Every entry joined to the decision that caused it -
                # this is the screen the audit story lives on, and the one thing Rillet's
                # Aura cannot show, because their entries are drafted by a model and ours
                # are caused by a rule with a paragraph citation.
                #
                # PAGINATED BY DEFAULT. journal.jsonl was 395KB for one company; serving
                # it whole is a browser tab that stops responding, not an API.
                from backend.pepper import serial
                try:
                    p = engine.get()
                    entries = p.journal_records()
                    decs = {}
                    for d in p._decisions():
                        did = d.get("decision_id")
                        if did:
                            decs.setdefault(did, d)
                    account = (query.get("account") or [""])[0]
                    since = (query.get("since") or [""])[0]
                    until = (query.get("until") or [""])[0]
                    rows = []
                    for e in entries:
                        day = str(e.get("date") or "")[:10]
                        if since and day < since:
                            continue
                        if until and day > until:
                            continue
                        lines = e.get("lines") or []
                        if account and not any(l[0] == account for l in lines):
                            continue
                        d = decs.get(e.get("did")) or {}
                        rows.append({
                            "date": day, "narrative": e.get("narrative", ""),
                            "lines": [{"account": l[0], "amount": l[1], "side": l[2]}
                                      for l in lines],
                            "decision_id": e.get("did"),
                            "hash": e.get("hash"), "prev": e.get("prev"),
                            # the decision is the WHY. Without it a journal line is a
                            # number; with it, it is a rule and a paragraph.
                            "decision": {"route": d.get("route"), "event": d.get("event"),
                                         "standard": d.get("standard"),
                                         "paragraph": d.get("paragraph"),
                                         "actor": d.get("actor"),
                                         "detail": d.get("detail"), "ts": d.get("ts")},
                        })
                    total = len(rows)
                    limit = int((query.get("limit") or ["200"])[0] or 0)
                    offset = int((query.get("offset") or ["0"])[0] or 0)
                    window = rows[offset:offset + limit] if limit else rows[offset:]
                except ValueError as exc:
                    return self._json(400, {"error": str(exc)[:200]})
                except Exception as exc:
                    return self._json(500, {"error": type(exc).__name__,
                                            "detail": str(exc)[:400]})
                return self._json(200, serial.jsonable({
                    "total": total, "returned": len(window),
                    "offset": offset, "limit": limit,
                    "filters": {"account": account, "since": since, "until": until},
                    "entries": window,
                }))

            if path == "/api/t-accounts":
                # Opening -> movements -> closing, per account, each movement TYPED.
                # `reconciles` is the point: a T-account that does not tie back to the
                # GL balance is a presentation, not a reconciliation, and the browser
                # should be told which it is looking at.
                from backend.pepper import serial
                account = (query.get("account") or [""])[0]
                since = (query.get("since") or [""])[0]
                until = (query.get("until") or [""])[0]
                try:
                    p = engine.get()
                    if account:
                        if account not in getattr(p.ledger, "coa", {}):
                            return self._json(404, {"error": "no such account",
                                                    "account": account})
                        payload = {"accounts": [p.t_account(account, since, until)]}
                    else:
                        payload = {"accounts": p.t_accounts(since=since, until=until)}
                except Exception as exc:
                    return self._json(500, {"error": type(exc).__name__,
                                            "detail": str(exc)[:400]})
                payload["filters"] = {"account": account, "since": since, "until": until}
                return self._json(200, serial.jsonable(payload))

            if path == "/api/subledger":
                # THE COUNTERPARTY LEDGER BEHIND THE CONTROL ACCOUNTS.
                #
                # `/api/registers` answers "what is the GL control made of?" for assets,
                # leases and schedules. This answers the same question for the two
                # counterparty controls - Trade payables and Trade receivables - which are
                # the ones a person actually asks about by name ("what do we owe Adobe?").
                #
                # Every figure carries its TIE. The subledger asserting control == roll-up
                # is what the close enforces; serving the two numbers side by side lets a
                # reader see it rather than take it on trust, and an out-of-sync control is
                # visible here instead of only failing a close weeks later.
                from backend.pepper import serial
                side = (query.get("side") or [""])[0].strip().lower()
                as_of = (query.get("as_of") or [""])[0] or _today()
                try:
                    p = engine.get()
                    sub = p.sub
                    live = ("OPEN", "PARTIALLY_SETTLED")

                    def rows(kind):
                        out = []
                        for i in sub.items:
                            if i.entry_type != kind or i.status not in live:
                                continue
                            days = _days_between(i.due_date or as_of, as_of)
                            out.append({
                                "item_id": i.item_id,
                                "counterparty": i.counterparty_id,
                                "invoice_no": i.invoice_no,
                                "invoice_date": i.invoice_date,
                                "due_date": i.due_date,
                                "days_overdue": days if days > 0 else 0,
                                "original": i.original_amount,
                                "outstanding": i.out(),
                                "account": i.account,
                                "status": i.status,
                                "inception": i.inception_type,
                                # basis is machine-checkable authority; rationale is prose.
                                # Kept apart here for the same reason the item keeps them apart.
                                "basis": i.basis,
                                "rationale": i.rationale,
                                "ifrs_classification": i.ifrs_classification,
                                "currency": i.currency or "",
                            })
                        out.sort(key=lambda r: (-float(r["days_overdue"] or 0),
                                                str(r["counterparty"])))
                        return out

                    def by_counterparty(items):
                        agg = {}
                        for r in items:
                            cp = agg.setdefault(r["counterparty"],
                                                {"counterparty": r["counterparty"],
                                                 "items": 0, "outstanding": ZERO,
                                                 "oldest_days": 0})
                            agg[cp["counterparty"]]["items"] += 1
                            agg[cp["counterparty"]]["outstanding"] += Decimal(str(r["outstanding"]))
                            agg[cp["counterparty"]]["oldest_days"] = max(
                                agg[cp["counterparty"]]["oldest_days"], int(r["days_overdue"] or 0))
                        return sorted(agg.values(),
                                      key=lambda c: -float(c["outstanding"]))

                    out = {"as_of": as_of}
                    if side in ("", "payables", "supplier", "suppliers"):
                        items = rows("PAYABLE")
                        gl = -p.ledger.balance("Trade payables")
                        roll = sub.control_balance()
                        out["payables"] = {
                            "items": items, "count": len(items),
                            "by_counterparty": by_counterparty(items),
                            "control": {"subledger": roll, "gl": gl,
                                        "ties": roll == gl,
                                        "gl_account": "Trade payables"},
                            "aging": sub.aging(as_of),
                            "rollforward": sub.rollforward(),
                        }
                    if side in ("", "receivables", "customer", "customers"):
                        items = rows("RECEIVABLE")
                        gl = p.ledger.balance("Trade receivables")
                        roll = sub.receivables_control()
                        out["receivables"] = {
                            "items": items, "count": len(items),
                            "by_counterparty": by_counterparty(items),
                            "control": {"subledger": roll, "gl": gl,
                                        "ties": roll == gl,
                                        "gl_account": "Trade receivables"},
                        }
                except Exception as exc:
                    return self._json(500, {"error": type(exc).__name__,
                                            "detail": str(exc)[:400]})
                return self._json(200, serial.jsonable(out))

            if path == "/api/registers":
                # The three subledgers behind the balance sheet. Served together because
                # they answer one question - "what is the GL control actually made of?" -
                # and a UI that has to make three calls to answer it will make two.
                #
                # Each carries its CONTROL so the browser can show the tie rather than
                # assert it. Control == roll-up is the invariant the close asserts; here
                # it is visible.
                from backend.pepper import serial
                which = (query.get("which") or [""])[0]
                try:
                    p = engine.get()
                    out = {}
                    if which in ("", "assets"):
                        held = p.assets.held()
                        # Asset uses __slots__, so there is no __dict__ to lean on - and
                        # `serial.jsonable` REFUSED the raw object rather than emitting
                        # "<Asset object at 0x...>", which is the module working. Converted
                        # explicitly, with carrying_value included because that is the
                        # number a register is actually read for.
                        out["assets"] = {
                            "items": [dict([(f, getattr(a, f, None))
                                            for f in a.__slots__]
                                           + [("carrying_value", a.carrying_value)])
                                      for a in held],
                            "count": len(held),
                            "control": {"cost": p.assets.total_cost(held_only=True),
                                        "depreciation": p.assets.total_depreciation(),
                                        "gl_ppe": p.ledger.balance("PPE"),
                                        "gl_accumulated":
                                            p.ledger.balance("Accumulated depreciation")},
                        }
                    if which in ("", "leases"):
                        lp = p._paths.get("leases")
                        leases = []
                        if lp and os.path.exists(lp):
                            with open(lp, "r", encoding="utf-8") as fh:
                                leases = json.load(fh)
                        if isinstance(leases, dict):
                            leases = list(leases.values())
                        out["leases"] = {
                            "items": leases, "count": len(leases),
                            "control": {"gl_liability":
                                        p.ledger.balance("Lease liabilities (non-current)"),
                                        "gl_rou": p.ledger.balance("Right-of-use assets")},
                        }
                    if which in ("", "schedules", "prepayments"):
                        # THE TEMPORAL REGISTER IS NOT A PREPAYMENTS LIST.
                        #
                        # Its legs are every future posting the engine has committed to:
                        # depreciation, amortisation, deferred-revenue release AND
                        # prepayment release. Labelling the lot "prepayments" showed 36
                        # items against a 0.00 Prepayments control - a panel that is
                        # wrong in a way only an accountant would catch.
                        #
                        # So it is served as what it is, grouped by the accounts each leg
                        # will touch, with a control for every account involved rather
                        # than one guessed heading.
                        legs = list(getattr(p.register, "legs", []) or [])
                        groups, controls = {}, {}
                        for lg in legs:
                            key = "%s -> %s" % (lg.get("dr"), lg.get("cr"))
                            g = groups.setdefault(key, {"dr": lg.get("dr"),
                                                        "cr": lg.get("cr"),
                                                        "legs": [], "outstanding": ZERO})
                            g["legs"].append(lg)
                            if not lg.get("posted"):
                                g["outstanding"] += Decimal(str(lg.get("amount") or 0))
                            for acct in (lg.get("dr"), lg.get("cr")):
                                if acct and acct in getattr(p.ledger, "coa", {}):
                                    controls[acct] = p.ledger.balance(acct)
                        out["schedules"] = {
                            "count": len(legs),
                            "unposted": sum(1 for lg in legs if not lg.get("posted")),
                            "groups": [dict(g, count=len(g["legs"]))
                                       for g in groups.values()],
                            "control": controls,
                        }
                    if which in ("", "counterparties", "subledger"):
                        # THE ONE A FINANCE PERSON ACTUALLY LIVES IN, and the one this
                        # endpoint shipped without. Both sides are built and the close
                        # already asserts against them - `assert_ties` is the invariant -
                        # so leaving AR/AP out was an omission here, not a gap in the
                        # engine.
                        #
                        # Aging is served as the subledger computes it. A UI that buckets
                        # by date itself would be a second definition of "overdue", and
                        # the two would disagree the first time a term changed.
                        as_of = (query.get("as_of") or [""])[0] or                             __import__("datetime").date.today().isoformat()
                        # OpenItem IS A DATACLASS, not a __slots__ object like Asset.
                        # Converting via __slots__ produced {} for every row - the
                        # endpoint returned `open_items: [{}, {}]`, which reads as
                        # "nothing there" while the subledger held two real items.
                        # dataclasses.asdict is the right conversion, and the fallbacks
                        # cover both shapes rather than assuming either.
                        import dataclasses as _dc
                        items = list(getattr(p.sub, "items", []) or [])
                        rows = []
                        for i in items:
                            if isinstance(i, dict):
                                rows.append(i)
                            elif _dc.is_dataclass(i):
                                rows.append(_dc.asdict(i))
                            elif hasattr(i, "__slots__"):
                                rows.append(dict((f, getattr(i, f, None))
                                                 for f in i.__slots__))
                            else:
                                rows.append(dict(getattr(i, "__dict__", {}) or {}))
                        # OPEN vs SETTLED, stated rather than left to be inferred. Two
                        # fully-settled items and zero outstanding is a legitimate
                        # "nothing open" - but a UI cannot tell that from an empty list,
                        # and the difference matters when someone is asking why a screen
                        # is blank.
                        def _out(r):
                            try:
                                return Decimal(str(r.get("outstanding_amount") or 0))
                            except Exception:
                                return ZERO
                        open_rows = [r for r in rows if _out(r) != 0]
                        out["counterparties"] = {
                            "as_of": as_of,
                            "count": len(open_rows),
                            "settled_count": len(rows) - len(open_rows),
                            "open_items": open_rows,
                            "all_items": rows,
                            "aging": p.sub.aging(as_of),
                            "rollforward": p.sub.rollforward(),
                            # CONTROL == ROLL-UP, never a plug. Served beside the items so
                            # the browser shows the tie instead of asserting it.
                            "control": {
                                "payables": p.sub.control_balance(),
                                "gl_trade_payables": p.ledger.balance("Trade payables"),
                                "receivables": p.sub.receivables_control(),
                                "gl_trade_receivables":
                                    p.ledger.balance("Trade receivables"),
                            },
                        }
                    if not out:
                        return self._json(400, {
                            "error": ("which must be assets, leases, schedules "
                                      "or counterparties"),
                            "got": which})
                    body = serial.jsonable(out)
                except Exception as exc:
                    return self._json(500, {"error": type(exc).__name__,
                                            "detail": str(exc)[:400]})
                return self._json(200, body)

            if path == "/api/transactions":
                # THE REGISTER. Every posting the run made, in the words a person uses
                # about their own money: what it was, what we called it, and whether it
                # is still waiting on them.
                #
                # NOT a second copy of /api/journal. That endpoint answers "which accounts
                # moved", which is the auditor's question. This answers "what was this
                # payment", which is the owner's, and the two lists differ: the category is
                # read off the posting, an unresolved row shows no category at all rather
                # than the word "Suspense", and the three open queues stay three states
                # instead of collapsing into one undifferentiated "needs attention".
                from backend.pepper import serial
                from backend.pepper.web import register as reg
                try:
                    p = engine.get()
                    rows, _decs = reg.rows_for(p, active)
                    rows = reg.listing(rows)
                    counts = {"all": len(rows)}
                    for r in rows:
                        counts[r["status"]] = counts.get(r["status"], 0) + 1
                    hits = reg.filtered(
                        rows,
                        status=(query.get("status") or [""])[0],
                        q=(query.get("q") or [""])[0].strip(),
                        start=(query.get("start") or [""])[0],
                        end=(query.get("end") or [""])[0],
                        account=(query.get("account") or [""])[0])
                    # NEWEST BY DATE, not by chain position. Reversing the journal put
                    # the most recently POSTED entry first, which is not the same thing:
                    # a lease recognised today commences in July 2024, so answering one
                    # question dropped two 2024 rows above four 2026 rows under a column
                    # headed DATE. Chain order still breaks ties, so entries sharing a
                    # day stay in the order the ledger wrote them.
                    order = {r["id"]: n for n, r in enumerate(rows)}
                    hits.sort(key=lambda r: (r["date"], order.get(r["id"], 0)),
                              reverse=True)
                    limit = int((query.get("limit") or ["100"])[0] or 0)
                    offset = int((query.get("offset") or ["0"])[0] or 0)
                    window = hits[offset:offset + limit] if limit else hits[offset:]
                    # THE EVIDENCE COUNT TRAVELS WITH THE ROW. A paperclip that appears
                    # only after you open a drawer is a paperclip nobody finds, and
                    # "which of these still has no invoice" is the whole reason somebody
                    # opens this screen at the end of a month.
                    store = reg.index(active)
                    for r in window:
                        r["attachments"] = len(store.get(r["ref"]) or []) if r["ref"] else 0
                except ValueError as exc:
                    return self._json(400, {"error": str(exc)[:200]})
                except Exception as exc:
                    return self._json(500, {"error": type(exc).__name__,
                                            "detail": str(exc)[:400]})
                return self._json(200, serial.jsonable({
                    "total": len(hits), "returned": len(window),
                    "offset": offset, "limit": limit,
                    "counts": counts, "labels": reg.STATUS_LABEL,
                    "transactions": window,
                    "writes_enabled": allow_writes}))

            if path == "/api/transaction":
                # ONE ROW, WITH EVERYTHING NEEDED TO ANSWER IT. The panel that opens on a
                # click must not have to guess which endpoint settles this item. The
                # engine knows, because it knows which queue is holding it, so it says so
                # in `answer` and the page posts where it is told.
                from backend.pepper import serial
                from backend.pepper.messaging import evidence as pmsg
                from backend.pepper.mind import cost_classifier as cc
                from backend.pepper.web import register as reg
                ident = (query.get("id") or [""])[0]
                if not ident:
                    return self._json(400, {"error": "id is required"})
                try:
                    p = engine.get()
                    rows, decs = reg.rows_for(p, active)
                    row = reg.one(rows, ident)
                    if not row:
                        return self._json(404, {"error": "no transaction %s" % ident})
                    dec = decs.get(row["decision_id"]) or {}
                    parked = (p.suspense or {}).get(row["ref"]) or {}
                    open_parked = parked.get("state") == "open"

                    group = None
                    if row["cost_review_key"]:
                        group = (p.cost_reviews or {}).get(row["cost_review_key"]) or {}

                    # WHERE THE ANSWER GOES, decided here rather than in the browser.
                    if open_parked and parked.get("needs"):
                        spec = (getattr(p, "TERM_NEEDS", {}) or {}).get(parked["needs"]) or {}
                        answer = {"kind": "terms", "post_to": spec.get("post_to", ""),
                                  "fields": spec.get("fields", []),
                                  "title": spec.get("title", parked["needs"]),
                                  "standard": spec.get("standard", ""),
                                  "prompt": "Recognise this agreement"}
                    elif open_parked:
                        names = pmsg.build_options(p, parked)
                        answer = {"kind": "event", "post_to": "/api/answer",
                                  "prompt": "Record this payment as",
                                  "free_text": True,
                                  "options": [{"value": n, "label": pmsg.label(n)}
                                              for n in names],
                                  "accounts": pmsg.interpretable_accounts(p)}
                    elif group is not None:
                        answer = {"kind": "function", "post_to": "/api/cost-review",
                                  "key": row["cost_review_key"],
                                  "prompt": "Which business function does this serve",
                                  "options": [{"value": f, "label": f.replace("_", " ")}
                                              for f in sorted(cc.FUNCTIONS)],
                                  "count": len([1 for r in (group.get("items") or {}).values()
                                                if r.get("state") == "open"])}
                    else:
                        # ALREADY RECORDED IS NOT "NOTHING TO SAY". The panel still shows
                        # what it was recorded as and under which paragraph. Changing it
                        # is a reclassification, which is a posting in its own right and
                        # the engine has no route for one yet, so the panel says that
                        # rather than offering a dropdown that silently does nothing.
                        answer = {"kind": "settled", "post_to": "",
                                  "prompt": "Recorded as",
                                  "recorded_as": row["category"] or "",
                                  "why": "Already posted. Reclassifying a settled entry "
                                         "is a journal in its own right, not an edit."}

                    evid = {
                        "ask": parked.get("ask") or (group or {}).get("ask") or "",
                        "missing": parked.get("missing") or [],
                        "event": parked.get("event") or "",
                        "status": parked.get("status") or "",
                        "identified_as": parked.get("identified_as") or [],
                        "detail": dec.get("detail") or "",
                        "reason": (group or {}).get("reason") or "",
                        "kind": (group or {}).get("kind") or "",
                        "profile": (group or {}).get("evidence") or {},
                    }
                except Exception as exc:
                    return self._json(500, {"error": type(exc).__name__,
                                            "detail": str(exc)[:400]})
                return self._json(200, serial.jsonable({
                    "transaction": {k: v for k, v in row.items() if k != "lines"},
                    "lines": row.get("lines") or [],
                    "decision": {"route": dec.get("route"), "event": dec.get("event"),
                                 "standard": dec.get("standard"),
                                 "paragraph": dec.get("paragraph"),
                                 "actor": dec.get("actor"), "ts": dec.get("ts")},
                    "evidence": evid,
                    "answer": answer,
                    "attachments": (reg.attachments_for(active, row["ref"])
                                    if row["ref"] else []),
                    "attach_key": row["ref"],
                    "writes_enabled": allow_writes}))

            if path == "/api/relationships":
                # WHO THIS COMPANY DEALS WITH, from ITS OWN BOOKS and never from the mesh.
                # The mesh is shared learning across every tenant; listing relationships
                # off it would show one client another client's suppliers.
                from backend.pepper import serial
                from backend.pepper.web import register as reg
                try:
                    p = engine.get()
                    rows = reg.relationships(p, active)
                    needle = (query.get("q") or [""])[0].strip().lower()
                    if needle:
                        rows = [r for r in rows
                                if needle in r["display"].lower()
                                or needle in r["name"].lower()]
                except Exception as exc:
                    return self._json(500, {"error": type(exc).__name__,
                                            "detail": str(exc)[:400]})
                return self._json(200, serial.jsonable({
                    "count": len(rows), "relationships": rows,
                    "note": "built from this company's books; the mesh only describes"}))

            if path == "/api/relationship":
                from backend.pepper import serial
                from backend.pepper.web import register as reg
                key = (query.get("key") or [""])[0].strip().lower()
                if not key:
                    return self._json(400, {"error": "key is required"})
                try:
                    p = engine.get()
                    hit = [r for r in reg.relationships(p, active) if r["key"] == key]
                    if not hit:
                        return self._json(404, {"error": "no relationship %s" % key})
                    rel = hit[0]
                    refs = set(rel.get("refs") or [])
                    built, _d = reg.rows_for(p, active)
                    rows = reg.listing([r for r in built if r["ref"] in refs])
                    rows.reverse()
                except Exception as exc:
                    return self._json(500, {"error": type(exc).__name__,
                                            "detail": str(exc)[:400]})
                return self._json(200, serial.jsonable({
                    "relationship": rel,
                    "transactions": rows[:200],
                    "transaction_count": len(rows),
                    "attach_key": "rel:" + key,
                    "attachments": reg.attachments_for(active, "rel:" + key),
                    "writes_enabled": allow_writes}))

            if path == "/api/master":
                # THE VENDOR MASTER. Everyone this company transacts with, and which side
                # of the books they sit on — assembled from the IFRS 15 contract registry
                # (customers), the cost reviews and parked purchases (suppliers), and both
                # sides of the counterparty subledger.
                #
                # Built from THIS entity's books. The vendor mesh is shared learning across
                # tenants and only ever describes a name already found here; reading the
                # master off it would list one client's suppliers to another.
                from backend.pepper import serial
                from backend.pepper.web import register as reg
                try:
                    p = engine.get()
                    rows = reg.master_for(p, active)
                    counts = {"all": len(rows)}
                    for r in rows:
                        counts[r["role"]] = counts.get(r["role"], 0) + 1
                    hits = reg.master_filtered(
                        rows,
                        role=(query.get("role") or [""])[0],
                        q=(query.get("q") or [""])[0].strip())
                    limit = int((query.get("limit") or ["80"])[0] or 0)
                    offset = int((query.get("offset") or ["0"])[0] or 0)
                    window = hits[offset:offset + limit] if limit else hits[offset:]
                    # `refs` is how the ledger finds this counterparty's postings; it can
                    # run to thousands of ids and no list view needs one of them.
                    window = [{k: v for k, v in r.items()
                               if k not in ("refs", "contract_refs")} for r in window]
                except ValueError as exc:
                    return self._json(400, {"error": str(exc)[:200]})
                except Exception as exc:
                    return self._json(500, {"error": type(exc).__name__,
                                            "detail": str(exc)[:400]})
                return self._json(200, serial.jsonable({
                    "total": len(hits), "returned": len(window),
                    "offset": offset, "limit": limit, "counts": counts,
                    "master": window,
                    "note": "role is evidence: a contract names a customer, a purchase "
                            "names a supplier, and an unanswered parked row names neither"}))

            if path == "/api/ledger":
                # ONE COUNTERPARTY'S RUNNING ACCOUNT, date-filtered.
                #
                # `start` does not merely hide the earlier rows — everything before it is
                # rolled into the OPENING BALANCE, because a ledger whose closing figure
                # does not follow from the lines above it is not a ledger, it is a filter
                # pretending to be one.
                from backend.pepper import serial
                from backend.pepper.web import register as reg
                key = (query.get("key") or [""])[0].strip()
                if not key:
                    return self._json(400, {"error": "key is required"})
                try:
                    p = engine.get()
                    out = reg.ledger(p, active, key,
                                     start=(query.get("start") or [""])[0],
                                     end=(query.get("end") or [""])[0])
                except Exception as exc:
                    return self._json(500, {"error": type(exc).__name__,
                                            "detail": str(exc)[:400]})
                if out is None:
                    return self._json(404, {"error": "no counterparty %s" % key})
                out["writes_enabled"] = allow_writes
                return self._json(200, serial.jsonable(out))

            if path == "/api/attachments":
                from backend.pepper.web import register as reg
                key = (query.get("id") or [""])[0]
                if not key:
                    return self._json(400, {"error": "id is required"})
                return self._json(200, {"id": key,
                                        "attachments": reg.attachments_for(active, key),
                                        "accepts": sorted(reg.ALLOWED),
                                        "max_bytes": reg.MAX_BYTES})

            if path == "/api/attachment":
                # THE FILE ITSELF, served as a download rather than inline: a stored PDF
                # is somebody else's document, and rendering it in this origin would hand
                # it whatever the page can reach.
                from backend.pepper.web import register as reg
                key = (query.get("id") or [""])[0]
                name = (query.get("file") or [""])[0]
                got = reg.read_attachment(active, key, name)
                if not got:
                    return self._json(404, {"error": "no such attachment"})
                raw, ctype, shown = got
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Content-Disposition",
                                 'attachment; filename="%s"'
                                 % str(shown).replace('"', ""))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                return self.wfile.write(raw)

            if path == "/api/options":
                bank_id = (query.get("id") or [""])[0]
                if not bank_id:
                    return self._json(400, {"error": "id is required"})
                try:
                    opts = options_for(engine, bank_id)
                except Exception as exc:
                    return self._json(500, {"error": type(exc).__name__})
                if opts is None:
                    return self._json(404, {"error": "no open suspense item %s" % bank_id})
                return self._json(200, {"id": bank_id, "options": opts})

            return self._json(404, {"error": "no route %s" % path})

        # ── POST ─────────────────────────────────────────────────────────────
        # What each write route IS, in the terms of governance.access. The engine checks
        # again inside its own methods; this is the door, that is the lock.
        ROUTE_ACTION = {"/api/answer": "answer", "/api/lease": "answer",
                        "/api/cost-review": "answer",
                        "/api/attachment": "attach", "/api/attachment-delete": "attach",
                        "/api/invoice-save": "draft_invoice",
                        "/api/invoice-delete": "draft_invoice",
                        "/api/invoice-issue": "issue_invoice",
                        "/api/invoice-recurring-stop": "issue_invoice",
                        # connecting the company's payments account is a policy decision
                        "/api/stripe-connect": "set_policy",
                        "/api/stripe-refresh": "set_policy",
                        # THE ASSISTANT ONLY READS. Asking it anything is `view`, and it
                        # is not behind --writes because nothing it does can post.
                        "/api/assistant-ask": "view", "/api/assistant-answer": "view",
                        "/api/assistant-retry": "view",
                        # a document is uploaded by anyone who may attach; APPROVING it is
                        # what makes Pepper post, and that is its own action
                        "/api/assistant-upload": "attach",
                        "/api/assistant-approve": "approve_submissions"}
        PEOPLE_ROUTES = ("/api/people-user", "/api/people-role", "/api/people-role-delete")

        def do_POST(self):
            if not self._host_ok():
                return self._json(403, {"error": "bad_host"})
            if not self._origin_ok():
                return self._json(403, {"error": "cross_origin"})
            if not self.headers.get("Content-Type", "").lower().startswith("application/json"):
                return self._json(415, {"error": "json_only"})
            content_length = self.headers.get("Content-Length")
            try:
                length = int(content_length) if content_length is not None else 0
            except Exception:
                return self._json(400, {"error": "bad_json"})
            if length < 0:
                return self._json(400, {"error": "bad_json"})
            if length > MAX_BODY_BYTES:
                return self._json(413, {"error": "too_large"})
            url = urllib.parse.urlparse(self.path)
            route = url.path.rstrip("/")
            if route not in self.ROUTE_ACTION and route not in self.PEOPLE_ROUTES:
                return self._json(404, {"error": "no route %s" % url.path})
            try:
                self._payload = json.loads(self.rfile.read(length) or b"{}")
            except Exception:
                return self._json(400, {"error": "bad_json"})
            try:
                pep = _Scoped(_engine, str(self._payload.get("entity") or "").strip()).get()
            except KeyError as exc:
                return self._json(404, {"error": "unknown_entity", "detail": str(exc)[:200]})
            if route in self.PEOPLE_ROUTES:
                actor, refusal = self._identify(pep, "view")
                if refusal:
                    return
                return self._people_post(pep, route, actor)
            action = self.ROUTE_ACTION[route]
            pl = self._payload
            inv = pl.get("invoice") if isinstance(pl.get("invoice"), dict) else {}
            target = str(pl.get("bank_id") or pl.get("id") or pl.get("key") or
                         inv.get("number") or inv.get("id") or "")[:80]
            actor, refusal = self._identify(pep, action, target)
            if refusal:
                return
            mark = pep.access.log._last
            with pep.as_actor(actor, "web"):
                self._code = 0
                try:
                    if route.startswith("/api/assistant-"):
                        return self._assistant_post(pep, route, actor)
                    return self._do_post(url, route)
                finally:
                    # EVERY ATTEMPT LEAVES A LINE. The engine logs what it governs; a
                    # request that never reached a governed method (refused at the
                    # --writes gate, not understood, an attachment) is logged here.
                    if pep.access.log._last == mark:
                        pep.access.record(actor, action,
                                          "done" if 0 < self._code < 400 else "failed",
                                          target, "%s -> HTTP %s" % (route, self._code),
                                          "web")

        def _assistant_post(self, pep, route, actor):
            """Open, answer or retry a report task. The work runs on a thread; the
            screen polls the task for its status."""
            from backend.pepper.assistant import tasks as atk
            store = atk.TaskStore(pep.root)
            pl = self._payload
            try:
                if route == "/api/assistant-ask":
                    task, created = store.open(actor, pep.access.describe(actor)[0],
                                               pl.get("request"))
                elif route == "/api/assistant-upload":
                    import base64
                    try:
                        data = base64.b64decode(str(pl.get("data") or ""), validate=True)
                    except Exception:
                        raise ValueError("the file did not arrive intact")
                    if len(data) > 25 * 1024 * 1024:
                        raise ValueError("%.1f MB is over the 25 MB limit"
                                         % (len(data) / 1048576.0))
                    task, created = store.open_document(
                        actor, pep.access.describe(actor)[0], pl.get("filename"), data)
                elif route == "/api/assistant-approve":
                    if not allow_writes:
                        return self._json(403, {"error": "writes_disabled",
                                                "detail": "approving posts to the ledger - "
                                                          "start with --writes"})
                    task = self._own_task(pep, store, pl.get("id"), actor, any_approver=True)
                    task = store.approve(pep, task["id"], actor, "web")
                    return self._json(200, {"task": task, "reused": False})
                elif route == "/api/assistant-answer":
                    task = self._own_task(pep, store, pl.get("id"), actor)
                    if task.get("kind") == "document":
                        task = store.answer_facts(task["id"], pl.get("answers") or {})
                    else:
                        task = store.answer(task["id"], pl.get("answer"))
                    created = True
                else:
                    task = self._own_task(pep, store, pl.get("id"), actor)
                    task, created = store.retry(task["id"]), True
            except PermissionError as exc:
                return self._json(403, {"error": "not_permitted", "detail": str(exc)})
            except (KeyError, ValueError) as exc:
                return self._json(400, {"error": "refused", "detail": str(exc)[:300]})
            if created and task["status"] == "received":
                threading.Thread(target=store.run, args=(pep, task["id"], ASSISTANT_CLIENTS),
                                 daemon=True).start()
            pep.access.record(actor, "attach" if task.get("kind") == "document" else "view",
                              "done", "assistant " + task["id"],
                              ("uploaded: " if task.get("kind") == "document" else "asked: ")
                              + task["request"][:200], "web")
            return self._json(200, {"task": task, "reused": not created})

        def _own_task(self, pep, store, tid, actor, any_approver=False):
            """A person sees their own tasks; one who can read the accountability log
            sees everyone's - the same line the log itself draws. A document waiting for
            approval is also open to anyone who may approve it: that is who it waits on."""
            t = store.get(str(tid or ""))
            if not t:
                raise KeyError("no task %s" % tid)
            approver = t.get("kind") == "document" and \
                pep.access.can(actor, "approve_submissions")
            if t["actor"] != actor and not pep.access.can(actor, "view_activity") \
                    and not approver:
                raise PermissionError("that task belongs to someone else")
            return t

        def _people_post(self, pep, route, actor):
            pl = self._payload
            try:
                with pep.as_actor(actor, "web"):
                    if route == "/api/people-user":
                        if pl.get("id"):
                            out = pep.access.update_user(
                                actor, pl["id"], channel="web",
                                **{k: pl[k] for k in ("name", "email", "phone", "role",
                                                      "active") if k in pl})
                        else:
                            out = pep.access.add_user(actor, pl.get("name"), pl.get("role"),
                                                      pl.get("email"), pl.get("phone"), "web")
                    elif route == "/api/people-role":
                        out = pep.access.save_role(actor, pl.get("name"), pl.get("actions"),
                                                   str(pl.get("id") or ""), "web")
                    else:
                        out = pep.access.delete_role(actor, str(pl.get("id") or ""), "web")
                    return self._json(200, {"result": out, "state": pep.people_state()})
            except PermissionError as exc:
                return self._json(403, {"error": "not_permitted", "detail": str(exc)[:300]})
            except (KeyError, ValueError) as exc:
                return self._json(400, {"error": "refused", "detail": str(exc)[:300]})

        def _do_post(self, url, route):
            # EVIDENCE IS NOT A POSTING, AND THE GATE KNOWS THE DIFFERENCE.
            #
            # --writes exists because /api/answer runs resolve_suspense, which POSTS TO
            # THE LEDGER. Attaching an invoice does not: it writes one file into
            # books/attachments/ and one line into its index, touches no account, and
            # cannot move a balance by a penny. Gating it behind --writes would have made
            # the paperclip dead in the mode this API actually ships in, so the invoice
            # never arrives and the entry it supports stays unsupported - a control made
            # worse by the control. The ledger routes stay gated; this one does not.
            # A DRAFT INVOICE IS NOT A POSTING either - saving or deleting one touches no
            # account. ISSUING one opens a receivable, and stays behind --writes.
            if not allow_writes and route not in ("/api/attachment",
                                                  "/api/attachment-delete",
                                                  "/api/invoice-save",
                                                  "/api/invoice-delete",
                                                  "/api/invoice-recurring-stop"):
                # Refusing is the honest default: this endpoint posts to the ledger.
                return self._json(403, {
                    "error": "writes_disabled",
                    "detail": "start with --writes to let the web app resolve items",
                })

            payload = self._payload

            bank_id = str(payload.get("bank_id") or "").strip()
            target = str(payload.get("target") or "").strip()
            # A cost review is answered by GROUP KEY, not by row — one purpose settles
            # every payment under the agreement, so there is no single bank_id to name.
            if route not in ("/api/cost-review", "/api/attachment",
                             "/api/attachment-delete", "/api/invoice-save",
                             "/api/invoice-delete", "/api/invoice-issue",
                             "/api/invoice-recurring-stop", "/api/stripe-connect",
                             "/api/stripe-refresh"):
                if not bank_id or (route == "/api/answer" and not target):
                    return self._json(400, {"error": "bank_id and target are required"})

            # A WRITE MUST NAME ITS TENANT. The read path can default to the configured
            # root harmlessly; a POST cannot - resolve_suspense POSTS TO A LEDGER, and
            # landing that in the wrong company's books is the one failure here that
            # cannot be undone by reloading a page.
            entity_id = str(payload.get("entity") or "").strip()
            try:
                engine = _Scoped(_engine, entity_id)
            except KeyError as exc:
                return self._json(404, {"error": "unknown_entity",
                                        "detail": str(exc)[:200]})

            if route in ("/api/invoice-save", "/api/invoice-delete", "/api/invoice-issue",
                         "/api/invoice-recurring-stop"):
                try:
                    p = engine.get()
                    if route == "/api/invoice-save":
                        out = p.save_invoice(payload.get("invoice") or {})
                    elif route == "/api/invoice-recurring-stop":
                        out = p.stop_recurring(str(payload.get("id") or ""))
                    elif route == "/api/invoice-delete":
                        out = {"deleted": p.delete_invoice(str(payload.get("id") or ""))}
                    else:
                        out = p.issue_invoice(str(payload.get("id") or ""))
                    return self._json(200, {"invoice": out, "state": p.invoice_state()})
                except (KeyError, ValueError) as exc:
                    # a refusal the person can act on: what is wrong, in words
                    return self._json(400, {"error": "refused", "detail": str(exc)[:300]})
                except Exception as exc:
                    return self._json(500, {"error": type(exc).__name__,
                                            "detail": str(exc)[:200]})

            if route in ("/api/stripe-connect", "/api/stripe-refresh"):
                # SETTINGS > PAYMENTS. Stripe does onboarding, KYC and the bank account;
                # Pepper only creates the account and hands over Stripe's own link.
                from backend.pepper.integrations.stripe import payments as sp
                try:
                    p = engine.get()
                    writer = sp.platform_writer(p.root)
                    if route == "/api/stripe-refresh":
                        return self._json(200, {"stripe": p.refresh_stripe_status(writer)})
                    base = (p.cfg.base_url or "").rstrip("/")
                    out = p.connect_stripe(
                        writer,
                        return_url=base + "/integrations/stripe/onboard/return",
                        refresh_url=base + "/integrations/stripe/onboard/refresh",
                        email=str(payload.get("email") or ""),
                        country=str(payload.get("country") or "gb"))
                    return self._json(200, {"url": out["url"], "stripe": p.stripe_status()})
                except (KeyError, ValueError) as exc:
                    return self._json(400, {"error": "refused", "detail": str(exc)[:300]})
                except Exception as exc:
                    return self._json(502, {"error": type(exc).__name__,
                                            "detail": str(exc)[:200]})

            if route in ("/api/attachment", "/api/attachment-delete"):
                # THE PAPERCLIP. Keyed on the engine's own ref (the bank id), or on
                # "rel:<key>" for a relationship - never on the entry hash, which changes
                # the moment an entry is reposted and would orphan the invoice.
                from backend.pepper.web import register as reg
                key = str(payload.get("id") or bank_id or "").strip()
                active = engine.root_now()
                if route == "/api/attachment-delete":
                    gone = reg.detach(active, key, str(payload.get("file") or ""))
                    if not gone:
                        return self._json(404, {"error": "no such attachment"})
                    return self._json(200, {"deleted": True, "id": key,
                                            "attachments": reg.attachments_for(active, key)})
                try:
                    rec = reg.attach(active, key,
                                     payload.get("filename"),
                                     payload.get("content_type"),
                                     payload.get("data"))
                except ValueError as exc:
                    # The reason is the point. "Upload failed" sends somebody to a log;
                    # "18.4 MB is over the 20 MB limit" sends them to a smaller scan.
                    return self._json(400, {"error": "rejected", "detail": str(exc)[:300]})
                except Exception as exc:
                    return self._json(500, {"error": type(exc).__name__,
                                            "detail": str(exc)[:300]})
                return self._json(200, {"attached": rec, "id": key,
                                        "attachments": reg.attachments_for(active, key)})

            if route == "/api/cost-review":
                # One confirmed business function, applied to every open item in the
                # group. `resolve_cost_review` refuses an unrecognised function, refuses
                # a group whose recognition treatment is still unresolved, and refuses to
                # reclassify a sealed period — all three are its own checks, reported here
                # rather than pre-empted, so this endpoint cannot disagree with the engine.
                key = str(payload.get("key") or "").strip()
                function = str(payload.get("function") or "").strip()
                if not key or not function:
                    return self._json(400, {"error": "key and function are required"})
                with _LOCK:
                    p = engine.get()
                    if key not in (getattr(p, "cost_reviews", None) or {}):
                        return self._json(404, {"error": "no cost review %s" % key})
                    try:
                        n = p.resolve_cost_review(key, function)
                    except (ValueError, KeyError) as exc:
                        return self._json(400, {"error": type(exc).__name__,
                                                "detail": str(exc)[:300]})
                    except Exception as exc:
                        engine.reload()
                        return self._json(500, {"error": type(exc).__name__,
                                                "detail": str(exc)[:300]})
                return self._json(200, {"resolved": True, "key": key,
                                        "function": function, "items_settled": n})

            if route == "/api/lease":
                # THE FACTS A BANK ROW CANNOT CARRY. `recognise_lease` needs the term to
                # apply IFRS 16.5 at all, and the rate to measure the liability; the
                # payment and the lessor are read off the parked row, because those the
                # row DOES carry and asking twice for what is already known is how a
                # question queue stops being answered.
                #
                # The engine still decides the treatment. A short or low-value lease comes
                # back `recognised: False` with the election recorded — that is 16.6 doing
                # its job, not a refusal — and anything else raises the right-of-use asset
                # and the liability that every later direct debit then settles.
                with _LOCK:
                    p = engine.get()
                    parked = (p.suspense or {}).get(bank_id) or {}
                    if not parked or parked.get("state") != "open":
                        return self._json(404, {"error": "no open suspense item %s"
                                                         % bank_id})
                    try:
                        months = int(payload.get("months") or 0)
                    except (TypeError, ValueError):
                        months = 0
                    if months <= 0:
                        return self._json(400, {
                            "error": "months_required",
                            "detail": "IFRS 16.5 turns on the lease TERM; without it the "
                                      "engine cannot tell an exemption from a liability"})
                    payment = str(parked.get("amount", "0")).lstrip("-")
                    from backend.pepper import serial
                    try:
                        out = p.recognise_lease(
                            lease_id="lease:%s" % bank_id,
                            payment=payment, months=months,
                            annual_rate=payload.get("annual_rate"),
                            lessor=str(payload.get("lessor")
                                       or parked.get("desc") or "")[:60],
                            asset=str(payload.get("asset")
                                      or parked.get("desc") or "")[:60],
                            low_value=bool(payload.get("low_value")),
                            commencement=str(parked.get("date") or "")[:10])
                    except Exception as exc:
                        engine.reload()
                        return self._json(400, {"error": type(exc).__name__,
                                                "detail": str(exc)[:300]})
                    # "NOT RECOGNISED" IS TWO DIFFERENT ANSWERS AND THEY ARE NOT ALIKE.
                    #
                    # 16.5 EXEMPT means the engine applied the standard and concluded the
                    # lease stays off the balance sheet — a decision, with the election
                    # recorded. UNMEASURABLE means it could not conclude anything: no rate
                    # was given and none could be derived, so it returned a QUESTION.
                    #
                    # Reading both as "exempt" booked a 36-month GPU rack lease at
                    # 16,237.95 a month straight to the P&L and marked the item resolved,
                    # captioned "LEASE EXEMPT (IFRS 16.5)" — an election nobody made, on a
                    # lease that plainly fails 16.5. The books balanced the whole time.
                    # An unanswerable question must stay a question.
                    if not out.get("recognised") and out.get("ask"):
                        return self._json(200, serial.jsonable({
                            "resolved": False, "reason": "needs_lease_rate",
                            "bank_id": bank_id, "why": out.get("why"),
                            "ask": out.get("ask"),
                            "answer_with": "POST /api/lease again with annual_rate"}))

                    # THE PARKED CASH HAS TO LEAVE SUSPENSE, and this is where the first
                    # version was wrong.
                    #
                    # Parking posted Dr Suspense / Cr Bank — the money had already gone.
                    # `recognise_lease` then credits Bank AGAIN for a lease paid in
                    # advance (16.24(b)). Marking the item resolved without a posting left
                    # Bank credited twice and 10,325.01 stranded in Suspense, which
                    # `Suspense register == GL Suspense` caught immediately: 498,348.93 vs
                    # 508,673.94. Exactly the "settled without being recognised" shape
                    # this endpoint exists to stop, produced by the endpoint itself.
                    #
                    # So the parked debit is cleared explicitly. Where the lease was
                    # recognised the counter-leg is Bank, undoing the duplicate credit and
                    # leaving the cash out exactly once. Where 16.5 exempted it no bank
                    # leg was posted at all, so the cash becomes the straight-line expense.
                    import uuid as _uuid
                    from backend.pepper.orchestrator.money import money
                    amt = money(Decimal(payment))
                    did2 = _uuid.uuid4().hex[:12]
                    p.ledger.begin(did2)
                    counter = ("Bank" if out.get("recognised")
                               else "Short-term lease expense")
                    p.ledger.post(str(parked.get("date") or "")[:10],
                                  "LEASE CLEARS SUSPENSE " + str(parked.get("desc"))[:30],
                                  (counter, amt, "dr"), ("Suspense", amt, "cr"))
                    p._log(decision_id=did2, ref=bank_id, route="lease_settlement",
                           standard="IFRS 16",
                           paragraph=("16.24(b) commencement payment already credited to "
                                      "bank at recognition"
                                      if out.get("recognised")
                                      else "16.6 exempt lease expensed straight-line"),
                           detail=str(parked.get("desc") or "")[:80])
                    parked["state"] = "resolved"
                    parked["resolved_as"] = ("LEASE RECOGNISED" if out.get("recognised")
                                             else "LEASE EXEMPT (IFRS 16.5)")
                    p.halts.pop(bank_id, None)
                    p._save("suspense", p.suspense)
                    p._save("halts", p.halts)
                from backend.pepper import serial
                # `recognise_lease` answers in Decimals, as money should be everywhere in
                # this engine. `jsonable` is how every other route ships them.
                return self._json(200, serial.jsonable({
                    "bank_id": bank_id, "lease": out,
                    "recognised": bool(out.get("recognised")),
                    "right_of_use_assets": p.ledger.balance("Right-of-use assets"),
                    "lease_liabilities":
                        p.ledger.balance("Lease liabilities (non-current)"),
                    "note": "every later payment matching this lessor and amount now "
                            "settles the liability — see _settle_lease_payments"}))
            if target == "NOT_SURE":
                # The whitelist offers it, and it means: stay parked. Nothing posts.
                return self._json(200, {"resolved": False, "reason": "kept_parked",
                                        "bank_id": bank_id})

            # WHAT THEY TYPED, READ BEFORE IT IS JUDGED.
            #
            # This endpoint used to hand the raw string straight to `resolve_suspense`,
            # which matches accounts EXACTLY. So "lease" came back as `unknown event or
            # account: lease` — a clear answer from a person who knows their own business,
            # refused on spelling. Meanwhile the interpreter that exists for precisely this
            # was wired only to the WhatsApp transport: same engine, same question, and a
            # brain attached to one door and not the other.
            #
            # `resolve_answer` reads the reply against the engine's OWN vocabulary and
            # returns a target it already accepts, or nothing. The whitelist is untouched —
            # it is simply now reachable by a person typing English at it.
            from backend.pepper.messaging import evidence as pmsg
            with _LOCK:
                try:
                    p = engine.get()
                    parked = (p.suspense or {}).get(bank_id) or {}
                    read = pmsg.resolve_answer(p, parked, target)
                except ConnectionError as exc:
                    # SENSITIVE LANE, FAILS CLOSED. The local model is down; nothing is
                    # guessed and nothing posts. Saying so is the whole point — a silent
                    # fallback to "not understood" would blame the owner for an outage.
                    return self._json(503, {
                        "error": "interpreter_unavailable", "bank_id": bank_id,
                        "detail": str(exc)[:200],
                        "hint": "the local model is not answering; the item stays parked"})
                except Exception as exc:
                    engine.reload()
                    return self._json(400, {"error": type(exc).__name__,
                                            "detail": str(exc)[:300]})
                if read.get("how") == "needs_lease_terms":
                    # NOT A REFUSAL — a follow-up. The reply was understood; what is
                    # missing is the term and the rate, which no bank row carries and
                    # this corpus has no agreement for. POST /api/lease answers it.
                    return self._json(200, {
                        "resolved": False, "reason": "needs_lease_terms",
                        "bank_id": bank_id, "you_said": target,
                        "why": read.get("why"), "ask": read.get("ask"),
                        "answer_with": "POST /api/lease {entity, bank_id, months, "
                                       "annual_rate?, lessor?, low_value?}"})
                if not read.get("target"):
                    events, accounts = pmsg.answer_space(p)
                    return self._json(200, {
                        "resolved": False, "reason": "not_understood",
                        "bank_id": bank_id, "you_said": target,
                        "why": read.get("why"),
                        # WHAT WOULD HAVE WORKED, because a refusal that does not say what
                        # it accepts is how somebody ends up typing "lease" four times.
                        "accepts": {"events": events, "accounts": accounts}})
                if read["target"] == "NOT_SURE":
                    return self._json(200, {"resolved": False, "reason": "kept_parked",
                                            "bank_id": bank_id})
                target = read["target"]
                try:
                    item = p.resolve_suspense(bank_id, target)
                    if not isinstance(item, dict):
                        # NOT_SURE and its kin return a marker, not an item: the engine
                        # declined on purpose and nothing posted. Say so, don't crash.
                        return self._json(200, {"resolved": False, "bank_id": bank_id,
                                                "reason": str(item)})
                except KeyError:
                    engine.reload()
                    return self._json(404, {"error": "no open suspense item %s" % bank_id})
                except Exception as exc:
                    engine.reload()
                    return self._json(400, {"error": type(exc).__name__, "detail": str(exc)})

            return self._json(200, {
                "resolved": True,
                "bank_id": bank_id,
                "desc": item.get("desc"),
                "amount": item.get("amount"),
                "resolved_as": item.get("resolved_as"),
                # HOW THE WORDS WERE READ, always — not only when it is interesting.
                # An interpreted answer that reports itself as a typed one is a posting
                # nobody can audit later, and `how` distinguishes the three readings:
                # literal (they named it), facts (the licensed clerk), account (the
                # local lane). Shown back so a misread is caught by the person who is
                # still sitting there, not at the year end.
                "you_said": target if read.get("how") == "literal" else payload.get("target"),
                "interpreted": {"how": read.get("how"), "why": read.get("why")},
            })

    return Handler


def serve(root, port=8790, allow_writes=False, ui_path=None, follow=False):
    # The app lives in frontend-display/ — one source of truth, edited there and
    # served from there, so what you open is the file you changed.
    if not ui_path:
        here = os.path.dirname(os.path.abspath(__file__))
        repo = os.path.dirname(os.path.dirname(os.path.dirname(here)))
        ui_path = os.path.join(repo, "frontend-display", "index.html")
    repo = os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__)))))
    if follow:
        found = latest_run_root(repo)
        print("  follow: ON — showing %s" % (found or "no run yet; the live root until one starts"),
              flush=True)
        root = found or root
    engine = _Engine(root, base=repo if follow else None, follow=follow)
    try:
        httpd = _ExclusiveServer(("127.0.0.1", port),
                                 make_handler(root, engine, allow_writes, ui_path))
    except OSError:
        raise SystemExit("port %d is already taken - another Pepper app is still running "
                         "there; stop it first (a second copy would sit unused while the old "
                         "code keeps answering)" % port)
    print("Pepper read API on http://127.0.0.1:%d" % port, flush=True)
    print("  books:  %s" % _books(root), flush=True)
    print("  writes: %s" % ("ENABLED (answers post to the ledger)" if allow_writes
                            else "disabled (read-only; pass --writes to enable)"), flush=True)
    s = summary(root)
    print("  now:    %d open question(s), %d halt(s)" % (s["questions"], s["halts"]),
          flush=True)
    httpd.serve_forever()
