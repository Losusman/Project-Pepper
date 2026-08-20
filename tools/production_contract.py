"""Does the benchmark measure PRODUCTION? Fails loudly when they drift apart.

    py tools/production_contract.py

WHY THIS EXISTS

On 2026-08-15 the reply_interpret benchmark was measuring an architecture production did
not run. The bench scored `reply_facts` — four facts through a deterministic table — and
its own help text said "production interpret_reply uses 80", so everyone reading it
believed the live path was being measured. It was not. `evidence.interpret_reply` was
still calling `reply_prompt()` and taking `{"choice": <EVENT>}` straight from the model.
A whole day of tuning improved a module nothing imported.

That failure is worse than a red test, because every signal was green. A benchmark that
has quietly stopped describing production keeps producing numbers, and the numbers keep
being believed. Nothing in the suite could notice, because nothing in the suite compared
the two.

So this asserts the five things that must not drift, and it is wired into the suite so it
runs whenever anything else does:

    callsite   the production entry point exists and is what the bench claims to measure
    prompt     production builds its prompt with reply_facts.prompt, not a second prompt
    schema     production whitelists through reply_facts.clean
    resolver   production maps facts with reply_facts.to_event — the model never names
               the event
    model      the model that earned the local licence is the model configured to run

The prompt/schema/resolver checks read the SOURCE of the production function rather than
trusting a docstring, because a docstring is exactly what lied last time.
"""
import ast
import inspect
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

# EVERY contract is (module, function, must-call, must-NOT-call).
#
# Two of these now, because the same failure happened twice in two lanes: a component
# built, measured, believed in — and not actually consulted by the live path. The reply
# clerk was measured for a day while production called a different prompt. The cognitive
# kernel derived correct IAS 16 facts while a cosine score decided the posting. Both were
# "in" without being IN.
CONTRACTS = (
    {"name": "reply_interpret",
     "module": "backend.pepper.messaging.evidence", "fn": "interpret_reply",
     "required": ("reply_facts.prompt", "reply_facts.clean", "reply_facts.to_event"),
     # the 2026-08-15 symptom: the model being asked for the answer itself
     "forbidden": ("reply_prompt(", '"choice"', "'choice'"),
     "why": "the model hands over FACTS; to_event() renders the treatment"},
    {"name": "ias16_capitalisation",
     "module": "backend.pepper.orchestrator.pipeline", "cls": "Pepper",
     "fn": "_handle_purchase",
     # the kernel must be ADJUDICATED and the answer read three-state
     "required": ("adjudicate(", "ck.OWNS", "ck.NOT_OWNS", "capitalisation_floor"),
     # a bare owns() collapses INSUFFICIENT into "not PPE" — the GBP156k bug
     "forbidden": ("IAS16().owns(",),
     "why": "kernel decides on complete facts; the fallback only fills gaps"},
)

# kept for older single-contract callers
CALLSITE = (CONTRACTS[0]["module"], CONTRACTS[0]["fn"])
REQUIRED = CONTRACTS[0]["required"]
FORBIDDEN = CONTRACTS[0]["forbidden"]


def code_only(src):
    """The function's CODE, with its docstring and comments removed.

    The first version of this check scanned raw source and failed on the phrase
    `{"choice": ...}` sitting inside the docstring that EXPLAINS why production stopped
    doing that. A guard that cannot tell code from prose punishes documenting the very
    bug it exists to catch, so the description of a defect must never register as the
    defect."""
    src = inspect.cleandoc(src) if src.startswith(" ") else src
    try:
        tree = ast.parse(src)
        fn = tree.body[0]
        doc = ast.get_docstring(fn)
        body = fn.body[1:] if doc is not None else fn.body
        lines = src.splitlines()
        kept = []
        for node in body:
            end = getattr(node, "end_lineno", node.lineno)
            kept.extend(lines[node.lineno - 1:end])
        src = "\n".join(kept)
    except Exception:
        pass                                    # fall back to raw source, never silently pass
    return "\n".join(ln for ln in src.splitlines()
                     if not ln.strip().startswith("#"))


def check():
    """[(ok, label, detail)] — every term of every contract, pass or fail."""
    out = []
    for c in CONTRACTS:
        tag = c["name"]
        try:
            mod = __import__(c["module"], fromlist=[c.get("cls") or c["fn"]])
            # a contract may name a METHOD (Pepper._handle_purchase) or a module function
            owner = getattr(mod, c["cls"]) if c.get("cls") else mod
            src = code_only(inspect.getsource(getattr(owner, c["fn"])))
            out.append((True, tag + "/callsite", "%s.%s%s found"
                        % (c["module"], (c["cls"] + ".") if c.get("cls") else "", c["fn"])))
        except Exception as e:
            out.append((False, tag + "/callsite",
                        "%s.%s NOT IMPORTABLE (%s)" % (c["module"], c["fn"], e)))
            continue
        for sym in c["required"]:
            ok = sym in src
            out.append((ok, "%s/%s" % (tag, sym.split(".")[-1].strip("(")),
                        "calls %s" % sym if ok
                        else "PRODUCTION DOES NOT CALL %s — %s" % (sym, c["why"])))
        for bad in c["forbidden"]:
            ok = bad not in src
            out.append((ok, "%s/no-%s" % (tag, bad.strip("(\"'")),
                        "absent" if ok
                        else "PRODUCTION STILL USES %s — %s" % (bad, c["why"])))

    # EVERY MODEL CALL GOES THROUGH THE SWITCHBOARD (audit M3).
    #
    # Screening, redaction and the residency gate live in the switchboard and the guard.
    # Nine modules can reach `chat_json`, and nothing asserted that they all arrive
    # holding a lane the switchboard issued — a module that built its own client would
    # bypass every screen while every test stayed green, because the calls still work.
    # They just would not be screened.
    import re as _re
    ALLOWED = ("navigator/switchboard.py", "navigator/llm_client.py",
               "navigator/model_eval.py")
    rogue = []
    for dirpath, dirnames, filenames in os.walk(os.path.join(ROOT, "backend", "pepper")):
        dirnames[:] = [d for d in dirnames if d != "__pycache__"]
        for fn in filenames:
            if not fn.endswith(".py"):
                continue
            full = os.path.join(dirpath, fn)
            rel = full.replace(ROOT, "").replace("\\", "/").lstrip("/")
            if any(rel.endswith(a) for a in ALLOWED):
                continue
            body = open(full, encoding="utf-8").read()
            for m in _re.finditer(r"(\w[\w\.]*)\.chat_json\(", body):
                recv = m.group(1)
                # a lane the switchboard issued, or the engine's own gated accessor
                if recv.split(".")[-1] in ("lane", "client", "shadow", "primary"):
                    continue
                rogue.append("%s: %s.chat_json(" % (rel, recv))
    out.append((not rogue, "llm/switchboard",
                "every chat_json goes through a switchboard lane" if not rogue
                else "UNGATED MODEL CALLS: " + "; ".join(rogue[:3])))

    # the licence must have been earned by the model that is actually configured
    try:
        from backend.pepper import config
        cfg = config.load(ROOT)
        running = (getattr(cfg, "llm_shadow", None) or {}).get("model")
        rep_path = os.path.join(ROOT, "books", "model_shadow_report.json")
        rep = json.load(open(rep_path, encoding="utf-8")) if os.path.exists(rep_path) else {}
        entry = (rep.get("tasks") or {}).get("reply_interpret") or {}
        earned = entry.get("scored_model") or rep.get("shadow_model")
        if not entry.get("cleared"):
            out.append((True, "licence", "not granted (%s) — production stays on primary"
                        % (earned or "no entry")))
        else:
            out.append((earned == running, "licence",
                        "earned by %s, running %s" % (earned, running)))
    except Exception as e:
        out.append((False, "licence", "could not verify (%s)" % e))
    return out


def main():
    rows = check()
    print("=" * 74)
    print("PRODUCTION CONTRACT — does the benchmark measure what runs?")
    print("=" * 74)
    bad = 0
    for ok, label, detail in rows:
        print("  %-4s %-12s %s" % ("ok" if ok else "FAIL", label, detail))
        bad += 0 if ok else 1
    print()
    if bad:
        print("%d TERM(S) DRIFTED. A benchmark that does not exercise these is not "
              "measuring production, whatever number it prints." % bad)
        return 1
    print("Contract intact — the bench and the live path agree.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
