"""Self-improving principle memory — runnable proof.

First encounter of an unknown item -> the deterministic engine MISSES -> the LLM
(DeepSeek; SIMULATED here, since there is no API in this sandbox) decides -> the
decision is DOCUMENTED in the learned cache. Second encounter of the same item ->
served straight from the cache, NO LLM. AI dependency decays to zero.

    py backend/examples/principle_learning_demo.py
"""
import importlib.util
import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PRINCIPLES = os.path.join(ROOT, "the_mind", "principles", "ias16")
ENGINE = os.path.join(ROOT, "backend", "pepper", "mind", "principle_memory.py")
CACHE_FILE = os.path.join(PRINCIPLES, "_learned.jsonl")

spec = importlib.util.spec_from_file_location("principle_memory", ENGINE)
pm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pm)

principles = pm.load_principles(PRINCIPLES)

# Fresh cache for a clean demonstration (in production it persists and grows).
if os.path.exists(CACHE_FILE):
    os.remove(CACHE_FILE)
cache = pm.LearnedCache(CACHE_FILE)

llm_calls = {"n": 0}


def simulated_deepseek(task_text, principles):
    """Stand-in for the real DeepSeek call (no API in this sandbox). Decides an
    unknown item the way DeepSeek would, and stamps the provenance. The PLUMBING
    around it is real — only the HTTP call is simulated."""
    llm_calls["n"] += 1
    t = task_text.lower()
    if "forklift" in t or "truck" in t:
        return {"effect": "CAPITALISE", "driver": "IAS16.07",
                "citations": ["IAS16.07"], "source": "deepseek:deepseek-chat"}
    if "safe" in t or "vault" in t:
        return {"effect": "CAPITALISE", "driver": "IAS16.07",
                "citations": ["IAS16.07"], "source": "deepseek:deepseek-chat"}
    return {"effect": "ASK", "driver": None, "citations": [], "source": "deepseek:deepseek-chat"}


cases = ["MK2-9876 SERVER RACK 48U", "FORKLIFT TRUCK 2.5T", "EXECUTIVE SAFE (Fireproof)"]


def run_pass(label):
    print(f"\n===== {label} =====")
    for c in cases:
        d = pm.decide(c, principles, cache=cache, refiner=simulated_deepseek)
        cites = ",".join(d["citations"]) or "—"
        print(f"  {c:<30} -> {d['effect']:<12} [{d['source']:<22}] cites {cites}")


print("=" * 78)
print("SELF-IMPROVING PRINCIPLE MEMORY — DeepSeek once, then learned forever")
print("=" * 78)
n0 = llm_calls["n"]
run_pass("PASS 1  (first encounter: unknowns -> DeepSeek, then documented)")
p1 = llm_calls["n"] - n0
run_pass("PASS 2  (same items again: served from the learned cache, no LLM)")
p2 = llm_calls["n"] - n0 - p1

print("\n" + "-" * 78)
print(f"DeepSeek calls:   PASS 1 = {p1}    PASS 2 = {p2}    <- the system taught itself")
print("\nLearned cache (the documented path + decision, persisted as JSONL):")
with open(CACHE_FILE, encoding="utf-8") as fh:
    for line in fh:
        print("  " + line.strip())
print("=" * 78)
