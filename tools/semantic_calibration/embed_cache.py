"""Embed the 916 baseline inputs + both rule sets ONCE with mxbai-embed-large.

Cached to ./cache/*.json so every parameter sweep afterwards is pure arithmetic.
Two query encodings are cached: plain, and with mxbai's retrieval prefix.
"""
import json
import os
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C

URL = "http://127.0.0.1:11434/v1/embeddings"
MODEL = "mxbai-embed-large"
WORKERS = 8


def embed(text):
    req = urllib.request.Request(
        URL, data=json.dumps({"input": text, "model": MODEL}).encode(),
        headers={"Authorization": "Bearer local", "Content-Type": "application/json"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                v = json.loads(r.read().decode())["data"][0]["embedding"]
            return C.norm(v)
        except Exception:
            if attempt == 2:
                raise
            time.sleep(1.0)


def embed_all(texts, label):
    t0 = time.time()
    out = {}
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for i, (t, v) in enumerate(zip(texts, pool.map(embed, texts)), 1):
            out[t] = v
            if i % 200 == 0:
                print("   %s %d/%d (%.0fs)" % (label, i, len(texts), time.time() - t0))
                sys.stdout.flush()
    print("  %s: %d vectors in %.0fs" % (label, len(out), time.time() - t0))
    return out


def main():
    os.makedirs(C.CACHE, exist_ok=True)
    base = C.load_baseline()
    texts = list(base["rows"].keys())
    rungs = C.load_rules()
    print("inputs: %d   fn rules: %d   ias16 rules: %d"
          % (len(texts), len(rungs["fn"]), len(rungs["ias16"])))
    with open(os.path.join(C.CACHE, "rules.json"), "w", encoding="utf-8") as fh:
        json.dump(rungs, fh, indent=1)

    jobs = [
        ("q_plain.json",       texts),
        ("q_prefixed.json",    [C.MXBAI_PREFIX + t for t in texts]),
        ("r_fn_plain.json",    [r["doc"] for r in rungs["fn"]]),
        ("r_ias16_plain.json", [r["doc"] for r in rungs["ias16"]]),
        ("r_fn_prefixed.json",    [C.MXBAI_PREFIX + r["doc"] for r in rungs["fn"]]),
        ("r_ias16_prefixed.json", [C.MXBAI_PREFIX + r["doc"] for r in rungs["ias16"]]),
    ]
    for name, items in jobs:
        path = os.path.join(C.CACHE, name)
        if os.path.exists(path):
            print("  %s: cached, skipping" % name)
            continue
        vecs = embed_all(items, name)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(vecs, fh)
    print("done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
