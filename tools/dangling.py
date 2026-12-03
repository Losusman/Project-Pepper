"""What does this engine WRITE that nothing ever READS, and DECLARE that nothing uses?

    py tools/dangling.py

WHY THIS EXISTS

Three defects in one day, all the same shape, each found by accident and each costing a
run:

    the vendor library    155 keys, and the lookup could reach 111 of them
    the payroll register  parsed from a PDF, written to books/, read by NOTHING —
                          61 payroll rows parked while the answer sat on disk
    the inventory policy   "inventory": "FIFO" declared in config, read by nothing

A component that is written and never read is invisible to every test in the suite: the
writer works, the file appears, the data is correct. Nothing fails. It is only visible if
you ask the question this file asks, and nobody was asking it.

    UNREAD     something writes it; nothing reads it
    UNUSED     something declares it; nothing consumes it
    ORPHAN     a module nothing imports

This is a STATIC sweep and it is deliberately noisy in one direction: it would rather name
something that turns out to be fine than miss the next payroll register. Every hit is a
question, not a verdict. `reachability.py` answers the runtime version of the same
question — whether a path that exists can actually be walked.
"""
import ast
import io
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CODE_DIRS = ("backend", "tools")
SKIP_DIRS = {"__pycache__", ".git", "output", "Demo", "output_examples", "Testing Data",
             ".venv", "venv", "node_modules"}


def py_files():
    for base in CODE_DIRS:
        for dirpath, dirnames, filenames in os.walk(os.path.join(ROOT, base)):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            for name in filenames:
                if name.endswith(".py"):
                    yield os.path.join(dirpath, name)


def read(path):
    try:
        return io.open(path, encoding="utf-8", errors="replace").read()
    except OSError:
        return ""


def main():
    sources = {p: read(p) for p in py_files()}
    engine = {p: s for p, s in sources.items()
              if os.path.sep + "backend" + os.path.sep in p}
    all_text = "\n".join(sources.values())
    engine_text = "\n".join(engine.values())

    findings = []

    # ---- 1. STATE FILES: written by the engine, read by whom? -----------------
    # Every "xxx.json" / "xxx.jsonl" literal the engine mentions. A name that appears
    # once in the whole tree is written and never read back, or read and never written.
    names = set()
    for s in engine.values():
        names.update(re.findall(r'"([a-z0-9_]+\.(?:json|jsonl))"', s))
    print("STATE FILES the engine names: %d\n" % len(names))
    print("%-34s %6s %6s  %s" % ("FILE", "ENGINE", "TOOLS", "VERDICT"))
    print("-" * 76)
    for name in sorted(names):
        in_engine = sum(s.count('"%s"' % name) for s in engine.values())
        in_tools = sum(s.count('"%s"' % name) for p, s in sources.items()
                       if p not in engine)
        # One mention inside the engine means one site touches it — a write with no
        # read, or a read with no write. Either way nothing else in the engine agrees
        # it exists.
        verdict = "UNREAD — one engine site only" if in_engine <= 1 else "ok"
        if verdict != "ok":
            findings.append(("UNREAD", name))
        print("%-34s %6d %6d  %s" % (name, in_engine, in_tools, verdict))

    # ---- 2. CONFIG KEYS: declared in the default config, consumed by whom? ----
    cfg_path = os.path.join(ROOT, "pepper.config.json")
    declared = {}
    if os.path.exists(cfg_path):
        try:
            declared = json.load(io.open(cfg_path, encoding="utf-8"))
        except ValueError:
            declared = {}

    def walk(obj, prefix=""):
        for k, v in (obj or {}).items():
            yield k
            if isinstance(v, dict):
                for kk in walk(v, prefix + k + "."):
                    yield kk

    keys = sorted(set(walk(declared)))
    print("\n\nCONFIG KEYS declared: %d\n" % len(keys))
    print("%-30s %6s  %s" % ("KEY", "USES", "VERDICT"))
    print("-" * 76)
    for k in keys:
        # count mentions OUTSIDE the config loader's own default block
        uses = len(re.findall(r'\b%s\b' % re.escape(k), engine_text))
        verdict = "ok"
        if uses <= 1:
            verdict = "UNUSED — declared, never consumed"
            findings.append(("UNUSED", k))
        print("%-30s %6d  %s" % (k, uses, verdict))

    # ---- 3. ORPHAN MODULES: nothing imports them -----------------------------
    print("\n\nMODULES nothing imports\n")
    print("-" * 76)
    orphans = 0
    for path in sorted(engine):
        mod = os.path.splitext(os.path.basename(path))[0]
        if mod in ("__init__", "main"):
            continue
        # `import x`, `from . import x`, `from .pkg import x`, `x.something`
        pattern = r"(?:import\s+%s\b|from\s+[.\w]*\s+import\s+[^\n]*\b%s\b|\b%s\.)" % (
            re.escape(mod), re.escape(mod), re.escape(mod))
        hits = len(re.findall(pattern, all_text))
        own = len(re.findall(pattern, read(path)))
        if hits - own <= 0:
            print("  ORPHAN  %s" % os.path.relpath(path, ROOT))
            findings.append(("ORPHAN", os.path.relpath(path, ROOT)))
            orphans += 1
    if not orphans:
        print("  (none)")

    # ---- summary -------------------------------------------------------------
    print("\n\n" + "=" * 76)
    by_kind = {}
    for kind, what in findings:
        by_kind.setdefault(kind, []).append(what)
    if not findings:
        print("Nothing dangling.")
        return 0
    for kind in ("UNREAD", "UNUSED", "ORPHAN"):
        rows = by_kind.get(kind) or []
        if rows:
            print("%s (%d): %s" % (kind, len(rows), ", ".join(sorted(rows))))
    print()
    print("Each is a QUESTION, not a verdict. The payroll register looked exactly like")
    print("this the day before it cost 61 parked rows and five hours.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
