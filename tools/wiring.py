"""Does every wire have BOTH ends?

    py tools/wiring.py              the report
    py tools/wiring.py --strict     exit 1 if anything is broken or orphaned

WHY THIS EXISTS

`reachability.py` asks whether the ENGINE reaches its own components. This asks the same
question one layer out, about the seam between the browser and the API — and that seam has
produced the same failure three separate times:

  * `cost_reviews` was written by the engine and read by NOTHING. No endpoint, no screen.
    Meanwhile `_cost_review_checks` blocked the close until the queue was empty, so the
    books were gated on a list nobody could see, let alone answer.

  * The Connections and Cost-review panels fetched `'/api/connections' + ent()`, where
    `ent()` returns `&entity=…`. No `?`. Every request 400'd, every call was wrapped in
    `.catch(() => null)`, and the panel rendered a confident `0`.

  * A panel posted to an endpoint whose route list had never been widened to accept it,
    and the refusal came back as a generic toast.

All three are the same shape: one end of a wire exists and the other does not, and
NOTHING SAYS SO — the page renders, the tile shows a number, and the number is zero.

So this reads both ends and compares them.

  BROKEN     the page calls a route the API does not serve       -> a dead control
  ORPHAN     the API serves a route no page ever calls           -> a queue with no door
  UNPARAMED  a call concatenates ent() with no '?' before it     -> the 400-as-zero bug
  BARE       a fetch result is swallowed by .catch with no report -> failure shown as data

None of these is read from a list somebody maintains. The routes are parsed out of
api.py's own dispatch and the calls out of the page's own source, so a route added
without a caller, or a caller typed against a route that was renamed, shows up here
without either file being told about this tool.
"""
import argparse
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
API = os.path.join(ROOT, "backend", "pepper", "web", "api.py")
# EVERY file the browser runs: each page, and the shell's scripts in ui/. This listed
# index.html and statement-setup.html only, so the framed pages' calls (Ask Pepper,
# Invoices, People & roles, payments) were never seen, and once the shell's script was
# split into ui/*.js (2026-10-09) nearly every route read as an orphan.
_APP = os.path.join(ROOT, "frontend-display")
PAGES = sorted(
    [os.path.join(_APP, n) for n in os.listdir(_APP) if n.endswith(".html")] +
    [os.path.join(_APP, "ui", n) for n in os.listdir(os.path.join(_APP, "ui"))
     if n.endswith(".js")])

#: Routes that legitimately have no caller in the app. Each needs a REASON, because
#: "nothing calls it" is the finding this tool exists to report and an exemption with no
#: reason is how the finding gets silenced instead of answered.
EXPECTED_ORPHANS = {
    "/": "the app itself",
    "/statement-setup": "framed by the setup screen, not fetched",
    "/api/cashflow": "served for the CLI and for external callers; the app reads snapshot",
    "/api/review": "flagged-for-review feed; surfaced through /api/summary counts",
    "/api/todos": "the owner's document queue — screen not built yet",
}


def _read(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return ""


def api_routes():
    """Every path api.py dispatches on, GET and POST, read from the dispatch itself.

    THREE DISPATCH SHAPES, and reading only one of them made this tool lie on its first
    run: it reported `/api/inbox` BROKEN because that route is served by
    `if path in (...)` rather than `if path == "..."`. A false BROKEN is as damaging as a
    missed one — it is precisely how a report stops being read — so every shape the file
    actually uses is parsed."""
    src = _read(API)
    got = set(re.findall(r'path == "([^"]+)"', src))
    got |= set(re.findall(r'route == "([^"]+)"', src))
    # tuple membership: `if path in ("/api/snapshot", "/api/series", …)` and the POST
    # whitelist `if route not in (…)`
    for block in re.findall(r'(?:path|route) (?:not )?in \(([^)]*)\)', src, re.S):
        got |= set(re.findall(r'"(/[^"]+)"', block))
    # the POST routes are declared as tables: ROUTE_ACTION = {"/api/x": "action", ...} and
    # PEOPLE_ROUTES = ("/api/people-user", ...), then tested with `route not in self.X`.
    # Not reading them reported /api/assistant-retry and /api/people-role-delete BROKEN.
    for table in re.findall(r'(?:ROUTE_ACTION|PEOPLE_ROUTES) = [\{\(](.*?)[\}\)]', src, re.S):
        got |= set(re.findall(r'"(/api/[^"]+)"\s*[:,)]?', table))
    return got


#: WHERE THE PAGE IS TOLD WHICH ROUTE TO POST TO, rather than typing one.
#:
#: `/api/lease` is never written in the page. The Connections row carries `post_to` from
#: the engine's own TERM_NEEDS, and the drawer posts where it is told — which is the
#: design working: a new contract type wires itself without either file being edited.
#: Read as an ORPHAN on the first run, so the declarations are read as callers too.
DECLARED = os.path.join(ROOT, "backend", "pepper", "orchestrator", "pipeline.py")


def declared_routes():
    return set(re.findall(r'"post_to":\s*"(/[^"]+)"', _read(DECLARED)))


CALL = re.compile(r"""API\.(get|post)\(\s*['"](/[^'"]+)""")
FETCH = re.compile(r"""fetch\(\s*['"](/[^'"]+)""")
HREF = re.compile(r"""['"](/api/[a-z0-9\-/]+)\?""")
# the framed pages call through their own helper, api("/api/x", body)
HELPER = re.compile(r"""\bapi\(\s*['"](/api/[^'"]+)""")
# the shell opens a framed page by route: {id:'ask', ..., frame:'/assistant'}
FRAME = re.compile(r"""frame\s*:\s*['"](/[a-z0-9\-]+)['"]""")


def page_calls():
    """(route, how, line) for every call the app makes. Template-built URLs are read up
    to their first concatenation — the route is the literal prefix, which is the part
    that has to exist."""
    out = []
    for path in PAGES:
        src = _read(path)
        if not src:
            continue
        name = os.path.basename(path)
        for i, line in enumerate(src.splitlines(), 1):
            for m in CALL.finditer(line):
                out.append((m.group(2).split("?")[0].split("'")[0], m.group(1), name, i, line))
            for m in FETCH.finditer(line):
                out.append((m.group(1).split("?")[0], "fetch", name, i, line))
            for m in HREF.finditer(line):
                out.append((m.group(1), "href", name, i, line))
            for m in HELPER.finditer(line):
                out.append((m.group(1).split("?")[0], "api", name, i, line))
            for m in FRAME.finditer(line):
                out.append((m.group(1), "frame", name, i, line))
    return out


def unparamed(calls):
    """`'/api/x' + ent()` with no query string started. `ent()` returns `&entity=…`, so
    without a `?` first the URL is malformed and the endpoint 400s — which is exactly how
    two panels rendered a confident zero for a week."""
    bad = []
    for route, how, name, i, line in calls:
        if "ent()" not in line:
            continue
        # the fragment from the route literal to the ent() call
        cut = line.find(route)
        seg = line[cut:line.find("ent()", cut)] if cut >= 0 else ""
        if seg and "?" not in seg:
            bad.append((route, name, i))
    return bad


BARE_CATCH = re.compile(r"\.catch\(\s*function\s*\(\s*\)\s*\{\s*return (null|\{\});\s*\}\s*\)")


def bare_catches():
    out = []
    for path in PAGES:
        src = _read(path)
        for i, line in enumerate(src.splitlines(), 1):
            if BARE_CATCH.search(line):
                out.append((os.path.basename(path), i, line.strip()[:90]))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--strict", action="store_true",
                    help="exit 1 when a wire is broken or orphaned")
    args = ap.parse_args()

    routes = api_routes()
    calls = page_calls()
    declared = declared_routes()
    called = {c[0] for c in calls} | declared

    broken = sorted({(r, n, i) for r, _h, n, i, _l in calls if r not in routes})
    orphans = sorted(r for r in routes if r not in called and r not in EXPECTED_ORPHANS)
    noparam = unparamed(calls)
    bare = bare_catches()

    print("WIRING")
    print("  %d route(s) served, %d call site(s), %d distinct route(s) reached"
          % (len(routes), len(calls), len(called)))
    if declared:
        print("  %d reached through an engine-declared post_to: %s"
              % (len(declared), ", ".join(sorted(declared))))
    print()

    if broken:
        print("BROKEN — the page calls a route the API does not serve")
        for r, n, i in broken:
            print("  %-34s %s:%d" % (r, n, i))
    else:
        print("BROKEN     none — every call reaches a served route")

    if noparam:
        print()
        print("UNPARAMED — ent() concatenated with no '?' first; these 400")
        for r, n, i in noparam:
            print("  %-34s %s:%d" % (r, n, i))
    else:
        print("UNPARAMED  none — every entity-scoped call opens its query string")

    if orphans:
        print()
        print("ORPHAN — served, and no screen ever asks for it")
        for r in orphans:
            print("  %s" % r)
    else:
        print("ORPHAN     none — every route has a caller")

    print()
    print("SWALLOWED  %d fetch(es) whose failure renders as data, not as an error"
          % len(bare))
    for n, i, line in bare:
        print("  %s:%d  %s" % (n, i, line))
    if bare:
        print("  (each of these shows a failed request as 0 or blank. Tolerated where an"
              " older engine may genuinely lack the route; a lie everywhere else.)")

    print()
    for r in sorted(routes):
        if r in EXPECTED_ORPHANS:
            print("  note  %-28s %s" % (r, EXPECTED_ORPHANS[r]))

    bad = bool(broken or orphans or noparam)
    if args.strict and bad:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
