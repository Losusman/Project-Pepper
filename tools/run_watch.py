# -*- coding: utf-8 -*-
"""One status line for the corpus run. Exit 0 = still going, 1 = over.

    py tools/run_watch.py

SILENCE IS NOT SUCCESS, which is the whole reason this exists. A reporter that only prints
progress looks identical whether the run is working or the process died twenty minutes ago,
and the second is the one you need to hear about. Every call decides between four states —
running, finished, crashed, died — and says which. A probe that FAILS reports ALIVE: never
announce a death that was not observed.

PER COMPANY, because the harness builds one root per entity. Reading a single shared
`_root/books` was right when four companies shared a journal and returns zero now, and a
line of zeros during a healthy run is exactly the kind of quiet wrong this project keeps
finding.
"""
import io
import json
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG = os.path.join(os.environ.get("PEPPER_RESULTS") or os.path.join(ROOT, "Demo", "Testing Result"), "full_run.log")
OUT = (os.environ.get("PEPPER_RESULTS") or os.path.join(ROOT, "Demo", "Testing Result"))  # backend/pepper/results.py


def newest_run():
    best, best_m = None, -1
    try:
        for name in os.listdir(OUT):
            d = os.path.join(OUT, name)
            if os.path.isdir(d) and os.stat(d).st_mtime > best_m:
                best, best_m = d, os.stat(d).st_mtime
    except OSError:
        pass
    return best


def alive():
    """A FAILED PROBE REPORTS ALIVE. Reporting a death we did not observe would stop the
    watch on a healthy run, which is worse than one late notification."""
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "@(Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" |"
             " Where-Object { $_.CommandLine -like '*testdata_run*' }).Count"],
            capture_output=True, text=True, timeout=25)
        return int((r.stdout or "0").strip() or 0) > 0
    except Exception:
        return True


def counts(books):
    q = h = j = 0
    try:
        s = json.load(io.open(os.path.join(books, "suspense.json"), encoding="utf-8"))
        q = sum(1 for v in s.values() if isinstance(v, dict) and v.get("state") == "open")
    except Exception:
        pass
    try:
        h = len(json.load(io.open(os.path.join(books, "halts.json"), encoding="utf-8")))
    except Exception:
        pass
    try:
        with io.open(os.path.join(books, "journal.jsonl"), encoding="utf-8") as fh:
            j = sum(1 for line in fh if line.strip())
    except Exception:
        pass
    return q, h, j


def main():
    run_dir = newest_run()
    stamp = time.strftime("%H:%M")
    if not run_dir:
        print("%s  no run directory yet" % stamp)
        return 0

    # A LOG OLDER THAN THE RUN IT CLAIMS TO DESCRIBE IS FICTION.
    #
    # This reads output/full_run.log. When a run was started with its output redirected
    # somewhere else, that file stayed on disk from a PREVIOUS run — and the watcher
    # printed "[2/5] Parabola Limited" for two hours while the live run was still a
    # quarter of the way through entity 1. The per-entity counts beside it were read from
    # the run directory and were correct, which is worse: a stale header next to live
    # numbers reads as coherent. So the file is trusted only if it is at least as new as
    # the run directory itself.
    lines = []
    try:
        if os.path.getmtime(LOG) >= os.path.getmtime(run_dir):
            with io.open(LOG, encoding="utf-8", errors="replace") as fh:
                lines = [l.rstrip() for l in fh if l.strip()]
        else:
            lines = ["[log is stale - run started with its output elsewhere]"]
    except Exception:
        pass
    tail = next((l.strip()[:46] for l in reversed(lines) if l.lstrip().startswith("[")),
                "starting")
    crashed = any("Traceback" in l for l in lines[-40:])

    per, tq, th, tj = [], 0, 0, 0
    base = os.path.join(run_dir, "_root")
    try:
        for eid in sorted(os.listdir(base)):
            b = os.path.join(base, eid, "books")
            if not os.path.isdir(b):
                continue
            q, h, j = counts(b)
            tq, th, tj = tq + q, th + h, tj + j
            per.append("%s %dj/%dq/%dh" % (eid[:10], j, q, h))
    except OSError:
        pass

    done, finished = 0, False
    try:
        rj = json.load(io.open(os.path.join(run_dir, "run.json"), encoding="utf-8"))
        done = len(rj.get("per_entity") or [])
        finished = not rj.get("in_progress", True)
    except Exception:
        pass

    errsize = 0
    try:
        errsize = os.path.getsize(os.path.join(run_dir, "errors.log"))
    except OSError:
        pass

    body = "%s  %s | %d/5 done | %d journal %d open %d halts | err %dB%s" % (
        stamp, tail, done, tj, tq, th, errsize,
        ("\n    " + "   ".join(per)) if per else "")

    living = alive()
    if crashed:
        print("RUN CRASHED  " + body)
        return 1
    if finished and not living:
        print("RUN FINISHED  " + body)
        return 1
    if not living:
        print("RUN DIED (process gone, run.json still in progress)  " + body)
        return 1
    print(body)
    return 0


sys.exit(main())
