"""Vendor mind — the counterparty mesh with canonicalisation (live).

A vendor is learned ONCE regardless of the string variant on the statement
("IKEA LTD WEMBLEY", "IKEA.COM", "IKEA LTD CROYDON" -> one relationship). How:

  - raw_signature(): deterministic light normalisation of the raw merchant string
    (drop "*REF" tails, domains, legal suffixes, filler, codes).
  - the LLM's canonical_name is the authoritative key (canonical_key()).
  - resolve(): raw_signature -> alias map -> exact canonical -> first-token
    canonical, all deterministic and offline (NO LLM for a known brand/variant).
  - register(): if the canonical already exists, MERGE into it (reuse the
    relationship id) and just record the new raw_signature as an alias.

So cost still scales with distinct BRANDS, not string variants or transactions.
Persisted as JSONL (vendor + alias records); rebuildable and auditable.
"""
import json
import os
import re
from datetime import datetime, timezone

LEGAL = {"ltd", "limited", "inc", "llp", "plc", "llc", "gmbh", "sro", "sl", "pte",
         "bv", "ab", "co", "corp", "sa", "nv", "group", "holdings", "international", "intl"}
FILLER = {"the", "store", "online", "direct", "business", "payments", "technology",
          "tech", "europe", "emea", "uk", "usa", "us", "mktp", "marketplace"}
STOP = LEGAL | FILLER


def _strip(s):
    s = s.split("*")[0].lower()                                   # drop "*REF" tail
    s = re.sub(r"\b([a-z0-9-]+)\.(com|co\.uk|co|io|net|org|us)\b.*", r"\1", s)  # domain -> base
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    toks = []
    for t in s.split():
        if t in STOP:
            continue
        if re.fullmatch(r"\d+", t) or re.fullmatch(r"[a-z]{1,3}\d{2,}[a-z0-9]*", t):
            continue                                              # ref codes: 4471, r042, t01ab
        # (note: a digit-LED brand like '1password' is kept — not a code)
        toks.append(t)
    return toks


def raw_signature(desc):
    return " ".join(_strip(desc)).strip()


def canonical_key(name):
    return " ".join(t for t in _strip(name or "")).strip()


class VendorMind:
    def __init__(self, path):
        self.path = path
        self.by_ckey = {}
        self.alias = {}
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    rec = json.loads(line)
                    if rec.get("type") == "alias":
                        self.alias[rec["raw_sig"]] = rec["ckey"]
                    elif rec.get("ckey"):
                        self.by_ckey[rec["ckey"]] = rec

    def resolve(self, raw_desc):
        """Deterministic, offline. Return the relationship for a known brand/variant
        with NO LLM, or None if the brand is genuinely new."""
        sig = raw_signature(raw_desc)
        if not sig:
            return None
        if sig in self.alias:
            return self.by_ckey.get(self.alias[sig])
        if sig in self.by_ckey:
            return self.by_ckey[sig]
        first = sig.split(" ")[0]
        if first in self.by_ckey:                 # "ikea croydon" -> ckey "ikea"
            return self.by_ckey[first]
        return None

    def _append(self, rec):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec) + "\n")

    def register(self, raw_desc, canonical_name, profile, source):
        sig = raw_signature(raw_desc)
        ckey = canonical_key(canonical_name) or sig
        existing = self.by_ckey.get(ckey)
        if existing:
            rec, merged = existing, True
        else:
            rid = "REL-%06X" % (int.from_bytes(ckey.encode(), "big") % 0xFFFFFF)
            rec = {"type": "vendor", "ckey": ckey, "relationship_id": rid,
                   "canonical_name": canonical_name, "profile": profile,
                   "source": source, "ts": datetime.now(timezone.utc).isoformat()}
            self.by_ckey[ckey] = rec
            self._append(rec)
            merged = False
        if sig and sig != ckey and sig not in self.alias:
            self.alias[sig] = ckey
            self._append({"type": "alias", "raw_sig": sig, "ckey": ckey,
                          "ts": datetime.now(timezone.utc).isoformat()})
        out = dict(rec)
        out["merged"] = merged
        return out

    def alias_count(self, ckey):
        return sum(1 for v in self.alias.values() if v == ckey)
