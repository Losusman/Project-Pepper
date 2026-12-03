"""Serve the dashboard against a corpus run — the newest one, unless told otherwise.

    py tools/dashboard.py                    the newest run, read-only
    py tools/dashboard.py --writes           answers post to the ledger
    py tools/dashboard.py --run <dir>        a specific run
    py tools/dashboard.py --live             the production books, not a test run

WHY THIS EXISTS

`run.cmd` served whatever `--root` it was given, which in practice meant somebody had to
know that a run lives at `Demo/Testing Result/part_A_<timestamp>` and that the entity roots are
one level further down under `_root/`. Get it wrong and the dashboard comes up perfectly,
serving a directory with no books in it, and reports zeros — a working page showing a
company that has never traded. Every number on it is a real number and all of them are
wrong, which is the shape of failure this project keeps finding.

So the path is computed, the choice is printed, and a run with no entities is refused rather
than served empty.
"""
import argparse
import json
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNS = (os.environ.get("PEPPER_RESULTS") or os.path.join(ROOT, "Demo", "Testing Result"))  # backend/pepper/results.py
#: How long to wait for a run that is starting up beside us: the workbook
#: load is the slow part and it is bounded, so this is generous but finite.
WAIT_TRIES, WAIT_SECONDS = 30, 5


def newest_run():
    if not os.path.isdir(RUNS):
        return ""
    dirs = [os.path.join(RUNS, d) for d in os.listdir(RUNS)
            if os.path.isdir(os.path.join(RUNS, d))]
    dirs = [d for d in dirs if os.path.exists(os.path.join(d, "entities.json"))]
    return max(dirs, key=os.path.getmtime) if dirs else ""


def describe(run_dir):
    """Who is in this run, and does any of it have books? Printed before the browser opens,
    because a dashboard that comes up empty looks identical to a business with no trade."""
    path = os.path.join(run_dir, "entities.json")
    with open(path, encoding="utf-8") as fh:
        reg = json.load(fh)
    out = []
    for eid, row in sorted((reg.get("entities") or {}).items()):
        books = os.path.join(run_dir, row.get("root", eid), "books", "journal.jsonl")
        n = 0
        if os.path.exists(books):
            with open(books, encoding="utf-8") as fh:
                n = sum(1 for line in fh if line.strip())
        out.append((eid, row.get("name", eid), n))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", default="", help="a specific run directory")
    ap.add_argument("--live", action="store_true", help="serve the production books")
    ap.add_argument("--port", default="8790")
    ap.add_argument("--writes", action="store_true", help="let answers post to the ledger")
    args = ap.parse_args()

    if args.live:
        root = ROOT
    else:
        root = args.run or newest_run()
        if not root and not args.run:
            # WAIT A LITTLE, BECAUSE STARTING ALONGSIDE A RUN IS THE NORMAL CASE.
            #
            # `newest_run` needs a directory containing entities.json, and the runner
            # spends its first minute-plus loading a 15,000-row workbook before it writes
            # one. Started in the same breath as the engine — which is how anybody
            # actually starts it — this exited instantly with "no corpus run found", and
            # the operator got "unable to connect" in a browser while a perfectly healthy
            # run was in progress behind it. Exiting on a race is not a refusal, it is a
            # startup ordering bug wearing a refusal's message.
            # BOTH RACES, not just the first one. The initial fix waited for the run
            # directory and then fell straight into the next refusal — "none of these
            # entities has any books yet" — because roots are built a good while before
            # the first journal line is written. Waiting for a directory that exists but
            # is empty is the same bug one step later, so the wait is for BOOKS.
            for _ in range(WAIT_TRIES):
                time.sleep(WAIT_SECONDS)
                root = newest_run()
                if root and any(n for _, _, n in describe(root)):
                    print("  (waited for the run to write its first books)")
                    break
        if not root:
            raise SystemExit(
                "no corpus run found under Demo/Testing Result.\n"
                "Run one first:  py tools/testdata_run.py\n"
                "...or serve the production books:  py tools/dashboard.py --live")
        rows = describe(root)
        if not rows:
            raise SystemExit("%s has an entities.json with no entities in it" % root)
        print("run: %s" % os.path.basename(root))
        for eid, name, n in rows:
            print("   %-12s %-30s %6d journal entries%s"
                  % (eid, name[:30], n, "   <- NO BOOKS YET" if not n else ""))
        if not any(n for _, _, n in rows):
            # REFUSED, not served. Every tile would render, every figure would be zero, and
            # nothing on the page would say the run had not started.
            raise SystemExit("none of these entities has any books yet — nothing to show")

    print("\nhttp://127.0.0.1:%s  (%s)"
          % (args.port, "writes enabled" if args.writes else "read-only"))
    cmd = [sys.executable, os.path.join(ROOT, "backend", "pepper", "main.py"), "api",
           args.port, "--root", root]
    if args.writes:
        cmd.append("--writes")
    return subprocess.call(cmd, cwd=ROOT)


if __name__ == "__main__":
    sys.exit(main())
