"""Everything that must be true BEFORE a test-data run - one command, one verdict.

    py tools/preflight.py                      code, models, machine, data
    py tools/preflight.py --corpus test5       check one named corpus
    py tools/preflight.py --deep               also run the saboteur (adds ~10-20 min)

Prints PASS / WARN / FAIL per check and ends READY or NOT READY with the reasons, and
writes the same report to Demo/Testing Result/preflight_<time>.txt so it sits beside the
run it cleared. It changes nothing in the engine, the books or the data. Two things it
DOES do, because a run needs them: start the local model server if it is down, and
warm the local model so the first private call of a run does not time out loading it.

WHY ONE COMMAND

Every scar on this project came from a check that existed and was not run, or was run
and not read: a run fed the live company's settings (£2.62m of stock to Distribution),
a run capped to its first 500 rows, a local model down so private work quietly fell back
to rules, a tool blind to half the app. Each check below exists because of one of
those. Running them by hand is how one gets skipped.

WHAT IT DOES NOT DO

It does not launch the run. The founder starts runs; this says whether to.
"""
import argparse
import datetime
import glob
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
PY = sys.executable
DATA = os.path.join(ROOT, "Testing Data")
GENERATOR_OUT = os.path.join(os.path.dirname(ROOT), "plaid-synth", "excel")
OLLAMA = "http://127.0.0.1:11434"
LOCAL_MODEL_IDLE = "30m"            # unloads after this long unused; warmed below
LOW_BALANCE_USD = 1.0           # founder, 2026-10-09: 3.50 is enough for a run

results = []                         # (status, area, check, detail)
lines = []


def say(text=""):
    print(text)
    lines.append(text)


def record(status, area, check, detail=""):
    results.append((status, area, check, detail))
    say("  %-4s  %-34s %s" % (status, check, detail))


def run(cmd, timeout=900):
    t = time.time()
    try:
        p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=timeout,
                           encoding="utf-8", errors="replace")
        return p.returncode, (p.stdout or "") + (p.stderr or ""), time.time() - t
    except subprocess.TimeoutExpired:
        return -1, "timed out after %ss" % timeout, time.time() - t


# ── 1. CODE ──────────────────────────────────────────────────────────────────
def check_code(deep):
    say("\n1. CODE")
    for path in sorted(glob.glob(os.path.join(ROOT, "tests", "test_*.py"))):
        name = os.path.basename(path)
        rc, out, secs = run([PY, path])
        tail = [l for l in out.strip().splitlines() if l.strip()][-1:] or [""]
        summary = tail[0].strip()
        if "Ran " in out and summary == "OK":                     # unittest-style file
            summary = [l for l in out.splitlines() if l.startswith("Ran ")][0] + ", OK"
        record("PASS" if rc == 0 else "FAIL", "code", name, "%s (%.0fs)" % (summary, secs))
    rc, out, _ = run([PY, "-m", "compileall", "-q", "backend", "tools"])
    record("PASS" if rc == 0 else "FAIL", "code", "every Python file compiles",
           "" if rc == 0 else out.strip()[:200])
    node = shutil.which("node")
    if node:
        bad = [os.path.basename(f) for f in glob.glob(os.path.join(ROOT, "frontend-display", "ui", "*.js"))
               if subprocess.run([node, "--check", f], capture_output=True).returncode]
        record("FAIL" if bad else "PASS", "code", "every app script parses", ", ".join(bad))
    else:
        record("WARN", "code", "every app script parses", "node not installed - not checked")
    rc, out, _ = run([PY, "tools/wiring.py", "--strict"])
    broken = []
    if "BROKEN " in out and "BROKEN  none" not in out:
        seg = out.split("BROKEN", 1)[1].split("UNPARAMED", 1)[0]
        broken = [l.split()[0] for l in seg.splitlines()[1:] if l.strip().startswith("/")]
    # a WARNING, not a stop: a missing route breaks a screen you read the results on,
    # not the run itself
    record("WARN" if broken else "PASS", "code", "app calls only routes the API serves",
           ("calls missing routes: " + ", ".join(broken)) if broken else "")
    for tool, label in (("mind_gate.py", "the Mind passes its gates"),
                        ("production_contract.py", "benchmarks measure production")):
        rc, out, _ = run([PY, "tools/" + tool])
        record("PASS" if rc == 0 else "FAIL", "code", label,
               "" if rc == 0 else out.strip().splitlines()[-1][:160])
    if deep:
        rc, out, secs = run([PY, "tools/saboteur.py"], timeout=3600)
        last = [l for l in out.strip().splitlines() if l.strip()][-1:] or [""]
        record("PASS" if rc == 0 else "FAIL", "code", "saboteur: every sabotage caught",
               "%s (%.0f min)" % (last[0].strip()[:120], secs / 60))
    else:
        record("SKIP", "code", "saboteur", "run with --deep (10-20 min)")


# ── 2. MODELS ────────────────────────────────────────────────────────────────
def _get(url, timeout=3, headers=None):
    req = urllib.request.Request(url, headers=headers or {})
    return json.load(urllib.request.urlopen(req, timeout=timeout))


def _post(url, body, timeout):
    req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=timeout))


def check_models():
    say("\n2. MODELS")
    from backend.pepper.orchestrator.pipeline import Pepper
    from backend.pepper.governance import crypto
    p = Pepper(ROOT, use_llm=True)
    sb = p.client
    local_name = getattr(sb.local, "model", None) if getattr(sb, "local", None) else None

    # the local server: private work (invoices, replies, question wording) never falls
    # back to the cloud, so with it down a run quietly does less
    up = True
    try:
        _get(OLLAMA + "/api/tags")
    except Exception:
        up = False
        exe = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Ollama", "ollama.exe")
        if os.path.exists(exe):
            subprocess.Popen([exe, "serve"], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            for _ in range(30):
                time.sleep(1)
                try:
                    _get(OLLAMA + "/api/tags"); up = True; break
                except Exception:
                    pass
    if not local_name:
        record("WARN", "models", "local model", "none configured - private work uses rules only")
    elif not up:
        record("FAIL", "models", "local model server (Ollama)", "not running and could not be started")
    else:
        names = [m["name"] for m in _get(OLLAMA + "/api/tags").get("models", [])]
        if local_name not in names:
            record("FAIL", "models", "local model " + local_name, "not installed in Ollama")
        else:
            t = time.time()
            try:
                _post(OLLAMA + "/api/generate",
                      {"model": local_name, "prompt": "", "keep_alive": LOCAL_MODEL_IDLE}, 300)
                record("PASS", "models", "local model " + local_name,
                       "loaded and warm (%.0fs); unloads after %s idle"
                       % (time.time() - t, LOCAL_MODEL_IDLE))
            except Exception as e:
                record("FAIL", "models", "local model " + local_name, "would not load: %s" % str(e)[:100])

    # the primary model: one tiny real call, and the account balance. The key is read
    # from the encrypted store and never printed.
    pname = getattr(sb.primary, "model", "?")
    t = time.time()
    try:
        out = sb.primary.chat_json('Reply with JSON {"ok": true}.', "ping", 20)
        record("PASS" if out else "FAIL", "models", "primary model " + pname,
               "answered in %.1fs" % (time.time() - t))
    except Exception as e:
        record("FAIL", "models", "primary model " + pname, "no answer: %s" % str(e)[:100])
    key = crypto.get_api_key(ROOT, "deepseek")
    if not key:
        record("FAIL", "models", "DeepSeek key", "not in the encrypted key store")
    else:
        try:
            b = _get("https://api.deepseek.com/user/balance", 15,
                     {"Authorization": "Bearer " + key, "Accept": "application/json"})
            infos = b.get("balance_infos") or [{}]
            bal, cur = float(infos[0].get("total_balance") or 0), infos[0].get("currency", "")
            record("WARN" if bal < LOW_BALANCE_USD or not b.get("is_available") else "PASS",
                   "models", "DeepSeek balance",
                   "%.2f %s%s" % (bal, cur, " - nearly out; top up before a run" if bal < LOW_BALANCE_USD else ""))
        except Exception as e:
            record("WARN", "models", "DeepSeek balance", "could not read: %s" % str(e)[:100])
    # the embeddings service: the rung that picks the IFRS rule for a purchase. It was not
    # checked here, so on 3 Dec 2026 an inactive OpenAI account passed as READY and the run
    # crawled. One real call; the key never leaves the embedder.
    if getattr(p, "semantic", "") != "openai":
        record("WARN", "models", "embeddings",
               "no OpenAI key - rule matching runs on the offline fallback")
    else:
        from backend.pepper.mind import semantic_matcher as smx
        t = time.time()
        try:
            p.matcher.embedder.embed("preflight %f" % t, retries=1)
            record("PASS", "models", "embeddings " + p.matcher.embedder.name,
                   "answered in %.1fs" % (time.time() - t))
        except smx.EmbedderUnavailable as e:
            record("FAIL", "models", "embeddings", str(e)[:120])
        except Exception as e:
            record("FAIL", "models", "embeddings", "%s: %s" % (type(e).__name__, str(e)[:100]))
    if getattr(p.cfg, "llm_force_primary", False):
        record("WARN", "models", "kill switch", "llm_force_primary is ON - everything goes to the cloud")


# ── 3. MACHINE ───────────────────────────────────────────────────────────────
def _ram_free_gb():
    try:
        import ctypes

        class MS(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        m = MS(); m.dwLength = ctypes.sizeof(MS)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        return m.ullAvailPhys / 2**30, m.ullTotalPhys / 2**30
    except Exception:
        return None, None


def check_machine():
    say("\n3. MACHINE")
    from backend.pepper.results import results_dir
    out = results_dir()
    try:
        probe = os.path.join(out, ".preflight_write_test")
        with open(probe, "w") as fh:
            fh.write("ok")
        os.remove(probe)
        runs = [d for d in os.listdir(out) if os.path.exists(os.path.join(out, d, "entities.json"))]
        record("PASS", "machine", "results folder writable",
               "%s (%d earlier run%s there)" % (out, len(runs), "" if len(runs) == 1 else "s"))
    except Exception as e:
        record("FAIL", "machine", "results folder writable", "%s: %s" % (out, e))
    if os.environ.get("PEPPER_RESULTS"):
        record("WARN", "machine", "results location overridden", "PEPPER_RESULTS=" + os.environ["PEPPER_RESULTS"])
    free = shutil.disk_usage(out).free / 2**30
    record("PASS" if free >= 5 else "WARN", "machine", "disk space", "%.1f GB free" % free)
    avail, total = _ram_free_gb()
    if avail is not None:
        record("PASS" if avail >= 1.5 else "WARN", "machine", "memory",
               "%.1f GB free of %.1f GB%s" % (avail, total,
               "" if avail >= 1.5 else " - close other apps; a run will spill to disk and slow down"))
    # another run already going: two runs fight over the models and the machine
    try:
        ps = subprocess.run(["powershell", "-NoProfile", "-Command",
                             "Get-CimInstance Win32_Process -Filter \"Name like 'python%'\" | "
                             "Select-Object -ExpandProperty CommandLine"],
                            capture_output=True, text=True, timeout=30).stdout
        busy = [l.strip() for l in ps.splitlines() if "testdata_run.py" in l and "--preflight-only" not in l]
        record("WARN" if busy else "PASS", "machine", "no other run in progress",
               "a run is already going" if busy else "")
    except Exception:
        record("WARN", "machine", "no other run in progress", "could not check")
    check_plaintext_keys()
    rc, out_, _ = run(["git", "status", "--porcelain"])
    n = len([l for l in out_.splitlines() if l.strip()])
    rc2, last, _ = run(["git", "log", "-1", "--format=%cd", "--date=short"])
    record("WARN" if n > 20 else "PASS", "machine", "work is committed",
           "%d uncommitted file(s); last commit %s" % (n, last.strip()))


PLAINTEXT_KEY_PATTERNS = ("*key*.txt", "*api*.txt", "*token*.txt", "*secret*.txt")


def find_plaintext_keys(top=None):
    """{folder relative to top: count} of files named like plaintext credentials
    (the .gitignore patterns, matched case-insensitively). Names only: no file is
    opened, so nothing secret can reach the report."""
    import fnmatch
    top = top or ROOT
    found = {}
    for d, dirs, files in os.walk(top):
        dirs[:] = [x for x in dirs if x != ".git"]
        n = sum(1 for f in files
                if any(fnmatch.fnmatchcase(f.lower(), p) for p in PLAINTEXT_KEY_PATTERNS))
        if n:
            found[os.path.relpath(d, top)] = n
    return found


def check_plaintext_keys():
    """API keys live in the encrypted store (.pepper.keys) and nowhere else. A key in a
    .txt is readable by anything that can read the folder - OneDrive sync, a backup, a
    zip sent for support - so while one exists the machine is NOT READY. The fix is
    `py backend/pepper/main.py secure-keys`, check, then delete the .txt files."""
    found = find_plaintext_keys()
    if not found:
        record("PASS", "machine", "no plaintext key files", "")
        return
    record("FAIL", "machine", "no plaintext key files",
           "%d file(s) in %d folder(s) - run secure-keys, then delete them"
           % (sum(found.values()), len(found)))
    for folder in sorted(found):
        say("        %s (%d)" % (folder, found[folder]))


# ── 4. DATA ──────────────────────────────────────────────────────────────────
def check_data(corpus):
    say("\n4. DATA")
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    import testdata_run as T
    order = [corpus] if corpus else list(T.CORPORA)
    found = None
    for name in order:
        feed, labels, _d = T.CORPORA[name]
        if os.path.exists(os.path.join(DATA, feed)):
            found = (name, feed, labels, _d)
            break
    if not found:
        newest = sorted(glob.glob(os.path.join(GENERATOR_OUT, "*FEED*.xlsx")), key=os.path.getmtime)
        hint = (" - newest generator output is %s (%s), not yet copied in"
                % (os.path.basename(newest[-1]),
                   datetime.datetime.fromtimestamp(os.path.getmtime(newest[-1])).strftime("%d %b %H:%M"))
                if newest else "")
        record("FAIL", "data", "test data in Testing Data", "nothing there" + hint)
        return
    name, feed, labels, _docs = found
    fp, lp = os.path.join(DATA, feed), os.path.join(DATA, labels)
    stamp = lambda p: datetime.datetime.fromtimestamp(os.path.getmtime(p)).strftime("%d %b %H:%M")
    record("PASS", "data", "test data in Testing Data", "%s: %s (%s)" % (name, feed, stamp(fp)))
    record("PASS" if os.path.exists(lp) else "FAIL", "data", "answer key is a separate file",
           ("%s (%s)" % (labels, stamp(lp))) if os.path.exists(lp) else labels + " missing")
    # A FILE IN THE DATA FOLDER THAT THE RUNNER NEVER OPENS is evidence the engine will not
    # see. Pro Test 5's processor statements sat there while the run would have booked
    # revenue from net bank payouts alone - nothing errors, the run just knows less.
    used = {feed, labels}
    sw = T.statements_workbook(os.path.join(DATA, feed))
    if sw:
        used.add(os.path.basename(sw))                # read by the runner beside the FEED
    unread = [n for n in os.listdir(DATA) if n.lower().endswith((".xlsx", ".pdf", ".csv"))
              and n not in used and not (_docs and n.startswith(_docs))]
    record("FAIL" if unread else "PASS", "data", "every data file is read by the runner",
           ("never read: " + ", ".join(unread)) if unread else "")
    gen = os.path.join(GENERATOR_OUT, feed)
    if os.path.exists(gen) and os.path.getmtime(gen) > os.path.getmtime(fp) + 60:
        record("WARN", "data", "Testing Data is the latest version",
               "the generator has a newer %s (%s)" % (feed, stamp(gen)))
    rc, out, secs = run([PY, "tools/testdata_run.py", "--corpus", name, "--preflight-only"])
    for l in out.splitlines():
        if l.startswith("  ") and "|" in l and "holds stock" in l:
            say("        " + l.strip())
    ok = rc == 0 and "PREFLIGHT ONLY:" in out
    detail = [l for l in out.splitlines() if "PREFLIGHT ONLY:" in l or "REFUSED" in l or "Error" in l]
    record("PASS" if ok else "FAIL", "data", "every company loads with its own settings",
           (detail[-1].strip() if detail else out.strip().splitlines()[-1] if out.strip() else "")[:170])
    say("        read the lines above: currency and 'holds stock' must match each description")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", default="")
    ap.add_argument("--deep", action="store_true", help="also run the saboteur")
    args = ap.parse_args()
    started = datetime.datetime.now()
    say("PEPPER PREFLIGHT  %s" % started.strftime("%Y-%m-%d %H:%M"))
    for step in (lambda: check_code(args.deep), check_models, check_machine,
                 lambda: check_data(args.corpus)):
        try:
            step()
        except Exception as e:
            record("FAIL", "preflight", "a check crashed", "%s: %s" % (type(e).__name__, str(e)[:150]))
    fails = [r for r in results if r[0] == "FAIL"]
    warns = [r for r in results if r[0] == "WARN"]
    say("\n" + "=" * 78)
    if fails:
        say("NOT READY - %d to fix before the run:" % len(fails))
        for r in fails:
            say("  - %s: %s" % (r[2], r[3]))
    else:
        say("READY TO RUN")
    if warns:
        say("Worth a look (%d):" % len(warns))
        for r in warns:
            say("  - %s: %s" % (r[2], r[3]))
    say("(%d checks, %.0f s)" % (len(results), (datetime.datetime.now() - started).total_seconds()))
    try:
        from backend.pepper.results import results_dir
        path = os.path.join(results_dir(), "preflight_%s.txt" % started.strftime("%Y%m%d_%H%M%S"))
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
        print("report: " + path)
    except Exception:
        pass
    raise SystemExit(1 if fails else 0)


if __name__ == "__main__":
    main()
