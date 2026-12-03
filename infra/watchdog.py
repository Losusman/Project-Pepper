"""Agent 2. Watches Agent 1 and shouts if it dies.

    py agents/watchdog.py

WHY IT IS A PROCESS AND NOT A SUBAGENT

The first pair died together. The watchdog was a sibling of the thing it watched, so
whatever killed Agent 1 — the parent exiting — killed the watcher in the same instant,
and nobody was left to report it. A watchdog that shares a fate with its subject is not
a watchdog.

So this is a detached process. It outlives the conversation, and it reports by EXITING:
a background process that exits wakes Claude up with its output. Silence means healthy,
which is the right way round — an alarm that has to fire to mean "fine" fails silent.

WHAT COUNTS AS ALIVE

Agent 1 writes a file into results/ after every variant it measures. So liveness is the
newest mtime under results/, not "is a PID up" — a wedged process holding an ollama
socket open is dead for our purposes while still being a running process. Stall, not
absence, is the signal.

Absence is representable as success here too, so the checks are written to fail loud:
a missing results/ directory is a STALL, never "nothing to report yet".
"""
import json
import os
import time
import urllib.request

WORK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompt_eng")
RESULTS = os.path.join(WORK, "results")
# Completion marker, and it has to be a file that does NOT exist yet or the watchdog
# stands down the moment it starts. best_prompt.py and iterations.md were the markers for
# run 1 and both survive on disk, so they are useless now. failures.md is the honest one:
# the agent cannot write it until a variant has a FULL score, which is exactly the thing
# run 2 exists to produce.
DONE = ("failures.md",)
STALL_MIN = 25          # a variant is ~50 rows on a local 7B; 25 min is generous
POLL_SEC = 120
OLLAMA = "http://127.0.0.1:11434/api/tags"
ALERT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "WATCHDOG_ALERT.txt")
HEARTBEAT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "watchdog_beat.json")


def newest(path):
    """mtime of the most recently written file under path, or None if there are none."""
    best = None
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                m = os.path.getmtime(os.path.join(root, f))
            except OSError:
                continue
            if best is None or m > best:
                best = m
    return best


def ollama_up():
    try:
        with urllib.request.urlopen(OLLAMA, timeout=10) as r:
            return "qwen2.5:7b" in json.loads(r.read().decode("utf-8", "replace")).get(
                "models", []).__str__()
    except Exception:
        return False


def say(line):
    """stdout AND disk. Whoever is alive to read it, reads it."""
    print(line, flush=True)
    try:
        with open(ALERT, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


def beat(state):
    """Heartbeat, so a dead WATCHDOG is distinguishable from a quiet one.

    Without this the watchdog has the same failure it exists to catch: no alert reads as
    "all well" whether it is watching or is itself a corpse. A stale heartbeat file says
    which."""
    try:
        with open(HEARTBEAT, "w", encoding="utf-8") as fh:
            json.dump({"at": time.strftime("%Y-%m-%d %H:%M:%S"), "pid": os.getpid(),
                       "state": state, "watching": RESULTS}, fh, indent=1)
    except OSError:
        pass


def alert(reason, detail):
    try:
        if os.path.exists(ALERT):
            os.remove(ALERT)
    except OSError:
        pass
    say("=" * 70)
    say("WATCHDOG ALERT — Agent 1 needs attention   (%s)"
        % time.strftime("%Y-%m-%d %H:%M:%S"))
    say("=" * 70)
    say("reason : %s" % reason)
    say("detail : %s" % detail)
    say("work   : %s" % WORK)
    if os.path.isdir(RESULTS):
        got = sorted(os.listdir(RESULTS))
        say("results: %d file(s) — %s" % (len(got), ", ".join(got[:8]) or "none"))
    else:
        say("results: DIRECTORY MISSING")
    say("")
    say("Agent 1 saves after every variant, so its finished variants survive.")
    say("Relaunch it pointed at %s and it continues from there." % WORK)
    beat("ALERTED: %s" % reason)


def main():
    print("watchdog up — watching %s (stall=%dmin, poll=%ds)"
          % (RESULTS, STALL_MIN, POLL_SEC), flush=True)
    beat("starting")
    last, last_change = newest(RESULTS), time.time()
    while True:
        time.sleep(POLL_SEC)
        beat("watching (quiet %.0fmin)" % ((time.time() - last_change) / 60.0))

        if all(os.path.exists(os.path.join(WORK, d)) for d in DONE):
            print("Agent 1 delivered %s — watchdog standing down."
                  % ", ".join(DONE), flush=True)
            beat("Agent 1 finished")
            return 0

        if not ollama_up():
            # confirm before crying wolf; a single dropped request is not a death
            time.sleep(30)
            if not ollama_up():
                alert("ollama unreachable or qwen2.5:7b gone",
                      "Agent 1 cannot score anything without it. `ollama serve`.")
                return 1

        now = newest(RESULTS)
        if now != last:
            last, last_change = now, time.time()
            continue

        stalled = (time.time() - last_change) / 60.0
        if stalled >= STALL_MIN:
            alert("no new result for %.0f minutes" % stalled,
                  "Agent 1 is dead, wedged, or looping without saving.")
            return 1


if __name__ == "__main__":
    raise SystemExit(main())
