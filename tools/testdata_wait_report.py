"""Wait for the running part_A ingest, then build every report. Detached-safe.

    py tools/testdata_wait_report.py

Polls the run directory rather than a PID, because the thing that matters is whether the
entities finished, not whether a process is alive — a wedged process is not progress.
When all 36 are in (or the run has been quiet for STALL_MIN with no python running), it
generates the score, the Excel report, the two discovery workbooks and the full ledger,
so the deliverables exist even if the session that started them is gone.
"""
import json
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTDIR = (os.environ.get("PEPPER_RESULTS") or os.path.join(ROOT, "Demo", "Testing Result"))  # backend/pepper/results.py
TARGET = 36
STALL_MIN = 20
POLL = 60


def newest():
    runs = sorted(d for d in os.listdir(OUTDIR)
                  if d.startswith("part_") and os.path.isdir(os.path.join(OUTDIR, d)))
    return os.path.join(OUTDIR, runs[-1]) if runs else None


def done_count(run_dir):
    p = os.path.join(run_dir, "run.json")
    if not os.path.exists(p):
        return 0
    try:
        d = json.load(open(p, encoding="utf-8"))
        return len([x for x in d.get("per_entity", []) if x.get("secs") or x.get("error")])
    except Exception:
        return 0


def python_running():
    try:
        out = subprocess.run(["tasklist"], capture_output=True, text=True).stdout.lower()
        return "python.exe" in out or "py.exe" in out
    except Exception:
        return True


def main():
    run_dir = newest()
    print("watching %s" % run_dir, flush=True)
    last, last_change = done_count(run_dir), time.time()
    while True:
        time.sleep(POLL)
        run_dir = newest()
        n = done_count(run_dir)
        if n != last:
            last, last_change = n, time.time()
            print("  %d/%d entities" % (n, TARGET), flush=True)
        if n >= TARGET:
            print("all %d entities complete" % TARGET, flush=True)
            break
        quiet = (time.time() - last_change) / 60.0
        if quiet >= STALL_MIN and not python_running():
            print("run stopped at %d/%d after %.0f min quiet — reporting on what exists"
                  % (n, TARGET, quiet), flush=True)
            break

    for tool in ("testdata_score.py", "testdata_report.py",
                 "testdata_discovery.py", "testdata_ledger.py"):
        print("\n=== %s ===" % tool, flush=True)
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", tool), run_dir],
                           capture_output=True, text=True, cwd=ROOT)
        print((r.stdout or "")[-2500:], flush=True)
        if r.returncode:
            print("STDERR: %s" % (r.stderr or "")[-800:], flush=True)
    print("\nreports in %s" % run_dir, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
