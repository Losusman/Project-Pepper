"""Remove the outage from the mesh: a failure is not a fact.

    py tools/mesh_scrub.py                 report only, changes nothing
    py tools/mesh_scrub.py --apply         write the tombstones

WHAT WENT WRONG

`_enrich` built a default profile of `business_type: "unknown"`, tried the model, and on
any exception fell through to `register()` with that default still in hand — tagged
`src="deepseek"` as though a model had answered. One network outage
(`getaddrinfo failed`) wrote 423 of 614 records that way.

The resolver treats a stored profile as knowledge, so those vendors are never
re-enriched. The engine learned its own outage and now serves it back as vendor data.
That is the house failure in its purest form: an absence, stored, indistinguishable
from a fact.

The write path is fixed — a failed enrichment no longer registers at all. This tool
deals with the records already written.

WHY THIS MARKS RATHER THAN DELETES

Deleting looks tidier and loses evidence. The mesh is append-only and its records carry
the relationship id that transactions were posted against; removing a line would orphan
those references and destroy the record that we ever met the vendor. A tombstone keeps
the history and clears the KNOWLEDGE:

    business_type -> null       so `enriched` reads False and the resolver retries
    _scrubbed     -> why, when  so the next reader knows this was an outage, not a vendor

TWO UNKNOWNS, AND ONLY ONE IS SCRUBBED

  "we asked, and the string is genuinely not a merchant"   a FACT. A bank fee or an
      internal transfer really has no vendor behind it, the model said so, and that
      answer is worth keeping. Left alone.

  "we could not ask"                                        a FAILURE. Carries an
      `_error`, or is unknown with no evidence of ever having been answered. Scrubbed.

Telling them apart is the whole job. A scrub that cannot tell them apart would throw
away real knowledge to clean up an outage.
"""
import argparse
import json
import os
import shutil
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MESH = os.path.join(ROOT, "the_mind", "vendor_mind.jsonl")

# Substrings that mark a record as written by a FAILURE rather than an answer.
FAILURE_MARKS = ("getaddrinfo", "urlopen error", "timed out", "timeout",
                 "connection", "ssl", "temporarily unavailable", "502", "503", "504")


def load(path):
    rows, latest = [], {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            rows.append(r)
            if "relationship_id" in r:
                latest[r["relationship_id"]] = r
    return rows, latest


def verdict(rec):
    """(scrub?, why). Conservative: only a record with POSITIVE evidence of failure."""
    prof = rec.get("profile") or {}
    err = str(prof.get("_error") or rec.get("_error") or "")
    bt = prof.get("business_type")
    unknown = bt in (None, "", "unknown")

    if err and any(m in err.lower() for m in FAILURE_MARKS):
        return True, "network failure stored as a profile"
    if err:
        return True, "error stored as a profile: " + err[:40]
    if unknown and rec.get("source") in ("deepseek", "learner"):
        # attributed to a model that, on this evidence, never actually answered —
        # a real "not a merchant" verdict comes back with a canonical_name and no error
        return True, "unknown attributed to a model with no answer recorded"
    if unknown:
        return False, "unknown, but no evidence it came from a failure — left alone"
    return False, "enriched"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    if not os.path.exists(MESH):
        print("no mesh at %s" % MESH)
        return 2
    rows, latest = load(MESH)

    scrub, keep_unknown, enriched = [], [], []
    for rid, rec in latest.items():
        do, why = verdict(rec)
        (scrub if do else (keep_unknown if "unknown" in why else enriched)).append((rid, rec, why))

    print("=" * 74)
    print("MESH SCRUB — a failure is not a fact")
    print("=" * 74)
    print("  records            %d (%d lines, append-only)" % (len(latest), len(rows)))
    print("  enriched, kept     %d" % len(enriched))
    print("  unknown, KEPT      %d   (no evidence of failure — may be genuine)"
          % len(keep_unknown))
    print("  TO SCRUB           %d   (%.1f%% of the mesh)"
          % (len(scrub), 100.0 * len(scrub) / len(latest) if latest else 0))

    import collections
    why_counts = collections.Counter(w for _, _, w in scrub)
    print()
    for w, n in why_counts.most_common():
        print("    %-52s %d" % (w[:52], n))

    if scrub:
        print("\n  examples:")
        for rid, rec, _w in scrub[:6]:
            prof = rec.get("profile") or {}
            print("    %-34s %s" % (str(prof.get("canonical_name"))[:34],
                                    str(prof.get("_error") or "")[:34]))

    if not args.apply:
        print("\n  report only — nothing written. Re-run with --apply to tombstone them.")
        return 0
    if not scrub:
        print("\n  nothing to scrub.")
        return 0

    backup = MESH + ".bak-" + time.strftime("%Y%m%d%H%M%S")
    shutil.copy2(MESH, backup)
    with open(MESH, "a", encoding="utf-8") as fh:
        for rid, rec, why in scrub:
            prof = dict(rec.get("profile") or {})
            prof["business_type"] = None          # `enriched` reads False -> will retry
            prof.pop("_error", None)
            tomb = dict(rec)
            tomb["profile"] = prof
            tomb["source"] = "scrubbed"
            tomb["_scrubbed"] = {"why": why, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                                                time.gmtime())}
            fh.write(json.dumps(tomb) + "\n")
    print("\n  tombstoned %d records (append-only — history intact)" % len(scrub))
    print("  backup: %s" % os.path.basename(backup))
    print("  those vendors will be re-enriched on next encounter.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
