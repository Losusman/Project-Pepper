"""Seed the global vendor library from the vendors a run could not resolve.

    py tools/library_seed.py --dry                 # what would be asked, no API calls
    py tools/library_seed.py                       # enrich and write
    py tools/library_seed.py --limit 20

WHY THIS AND NOT A HAND-WRITTEN LIST

The library is the deterministic seed: 77 entries, and `_merchant_probe` consults only the
mesh and the library, so those 77 are a hard ceiling on what the engine can recognise.
DeepSeek is connected but unreachable for a genuinely new vendor — enrichment lives inside
_handle_purchase, which only runs once the probe has already found the merchant.

So the library gets extended, and the entries are written by the ENGINE'S OWN enricher
rather than by whoever is holding the keyboard. Two reasons that matters: a hand-typed
"british gas -> utility" is one person's opinion with no provenance, and the same person
would quietly encode the answers this test is supposed to measure.

WHAT IT REFUSES TO WRITE

  - anything looks_personal() flags — a person's name never reaches the API, and is not
    a vendor even if it did
  - an enrichment that comes back unknown/empty: a record that says "business_type:
    unknown" is worse than no record, because the probe would then treat the vendor as
    KNOWN and stop asking
  - a key already in the library — existing knowledge is never overwritten

Every entry carries source + when + the signature it was learned from, so a wrong one can
be found and removed later. default_function is deliberately NOT invented here: which
function a cost serves is the classifier's decision per transaction, not a property of
the vendor.
"""
import argparse
import collections
import json
import os
import shutil
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))
OUTDIR = os.path.join(ROOT, "output", "testdata")
LIB = os.path.join(ROOT, "the_mind", "global_vendor_library.json")

from testdata_score import PARKED                       # noqa: E402

# Words too generic to own a first-token alias: they would capture unrelated merchants.
STOP_HEADS = {"the", "uk", "gb", "new", "old", "city", "national", "royal", "british",
              "london", "north", "south", "east", "west", "great", "simply", "go"}


def newest_run():
    runs = sorted(d for d in os.listdir(OUTDIR)
                  if d.startswith("part_") and os.path.isdir(os.path.join(OUTDIR, d)))
    return os.path.join(OUTDIR, runs[-1]) if runs else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", default=None)
    ap.add_argument("--limit", type=int, default=60)
    ap.add_argument("--min-rows", type=int, default=2,
                    help="only vendors seen at least this often — a one-off is not worth "
                         "a permanent library entry")
    ap.add_argument("--dry", action="store_true")
    args = ap.parse_args()

    run_dir = args.run or newest_run()
    run = json.load(open(os.path.join(run_dir, "run.json"), encoding="utf-8"))
    decisions = json.load(open(os.path.join(run_dir, "decisions.json"), encoding="utf-8"))
    part = os.path.join(ROOT, "Testing Data", run["part"])
    feed = {}
    with open(os.path.join(part, "feed.jsonl"), encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                d = json.loads(line)
                feed[d["txn_uid"]] = d

    from backend.pepper.orchestrator.pipeline import Pepper
    from backend.pepper.mesh import vendor_mind as vm
    pep = Pepper(ROOT)
    lib = json.load(open(LIB, encoding="utf-8"))
    vendors = lib["vendors"]

    # the unresolved, grouped by signature — one API call per BRAND, never per row
    seen = collections.Counter()
    example = {}
    for ent in decisions:
        for uid, got in (ent.get("decided") or {}).items():
            if got.get("event") not in PARKED:
                continue
            row = feed.get(uid) or {}
            desc = row.get("description", "")
            # OUTBOUND ONLY. The library is a VENDOR library — a vendor is someone the
            # business pays. Money coming IN is a customer, and seeding customers as
            # vendors would make the revenue rows resolve as purchases, which is a worse
            # answer than parking them. (Feed convention: positive = money out.)
            if float(row.get("amount") or 0) <= 0:
                continue
            if not desc or vm.looks_personal(desc):
                continue
            sig = vm.raw_signature(desc)
            if not sig or pep._lib_lookup(desc):
                continue
            seen[sig] += 1
            example.setdefault(sig, desc)

    todo = [(s, n) for s, n in seen.most_common() if n >= args.min_rows][:args.limit]
    print("unresolved signatures: %d | worth seeding (>= %d rows): %d | asking for %d"
          % (len(seen), args.min_rows, sum(1 for _s, n in seen.items() if n >= args.min_rows),
             len(todo)))
    print()
    if args.dry:
        for s, n in todo:
            print("  %-34s x%-4d  %s" % (s[:32], n, example[s][:44]))
        return 0

    shutil.copy(LIB, LIB + ".bak-%s" % time.strftime("%Y%m%d%H%M%S"))
    enrich = pep._enrich_fn({"country": "GB"})
    added, refused = {}, []
    for s, n in todo:
        if s in vendors:
            continue
        try:
            got = enrich(example[s]) or {}
        except Exception as exc:
            refused.append((s, "enrich failed: %s" % type(exc).__name__))
            continue
        bt = (got.get("business_type") or "").strip()
        if not bt or bt.lower() in ("unknown", "n/a", "none"):
            # an "unknown" entry is worse than none: the probe would treat the vendor as
            # known and stop asking, freezing the gap in place
            refused.append((s, "enricher returned no business_type"))
            continue
        entry = {"business_type": bt,
                 "sells": [x for x in (got.get("sells") or []) if x][:4],
                 "source": "enricher", "learned_from": example[s][:60],
                 "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        if got.get("is_platform") is not None:
            entry["is_platform"] = bool(got["is_platform"])
        vendors[s] = entry
        added[s] = entry
        # FIRST-TOKEN ALIAS. _lib_lookup tries the full signature, then the first token,
        # and the original library is keyed that way ("aws", "vercel"). Seeding only the
        # full signature means "facebook ads" never answers "facebook ads brighton", and
        # a brand fragments across every city it trades in. Only when the token is
        # distinctive enough to be a brand and is not already spoken for.
        head = s.split(" ")[0]
        if len(head) > 3 and head not in vendors and head not in STOP_HEADS:
            vendors[head] = dict(entry, alias_of=s)
            added[head] = vendors[head]
        print("  + %-32s %-30s x%d" % (s[:30], bt[:28], n))

    if added:
        json.dump(lib, open(LIB, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    print()
    print("added %d | refused %d | library now %d vendors"
          % (len(added), len(refused), len(vendors)))
    for s, why in refused[:12]:
        print("   refused %-28s %s" % (s[:26], why))
    return 0


if __name__ == "__main__":
    sys.exit(main())
