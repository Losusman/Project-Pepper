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


def _skeleton(tok):
    """Consonant skeleton: 'amzn' and 'amazon' both -> 'mzn', so a brand's own
    abbreviation is recognised as the brand, not as a facet."""
    return re.sub(r"[aeiou]", "", tok) or tok


_FACET_DROP = LEGAL | {"uk", "gb", "com", "eu", "us", "www", "co"}


def facet_of(raw_desc, ckey):
    """The FACET of a grouped vendor: one brand, many product lines. 'AMZN Mktp UK'
    and 'Amazon Prime' both group under ckey 'amazon', but their facets differ —
    'mktp' vs 'prime' — and each may carry a DIFFERENT cost function. Deliberately
    keeps filler words the signature would drop (mktp, prime, marketplace): they ARE
    the facet. Brand tokens are removed by consonant skeleton so abbreviations
    ('AMZN') don't leak into the facet. No distinguishing tokens -> 'core'."""
    s = (raw_desc or "").split("*")[0].lower()
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    brand = {_skeleton(t) for t in (ckey or "").split()}
    toks = []
    for t in s.split():
        if t in _FACET_DROP or re.fullmatch(r"\d+|[a-z]{1,3}\d{2,}[a-z0-9]*", t):
            continue
        if _skeleton(t) in brand:
            continue
        toks.append(t)
    return " ".join(toks[:3]) or "core"


# Words that mark a string as a BUSINESS even when it is short and shouty.
_BIZ = {"media", "payments", "pymts", "bank", "travel", "events", "railway", "rail",
        "store", "stores", "cafe", "hotel", "energy", "water", "council", "insurance",
        "kitchen", "trading", "gov", "hmrc", "school", "university", "club", "taxi",
        "market", "mkts", "supermarket", "pharmacy", "clinic", "garage", "motors"} | STOP
_TITLE = re.compile(r"^(mr|mrs|miss|ms|dr|prof|master)\b[\s.]", re.I)


def looks_personal(desc):
    """Conservative person detector for P2P payments ('MISS D WU', 'MR J DOME').
    A person is NOT a vendor: no LLM enrichment (their name never leaves the machine),
    no business profile, no library lookup. Conservative on purpose — a false negative
    just means normal enrichment; a false positive would wrongly skip it. Rule: a title
    prefix, OR 2-3 all-alpha words in caps with EXACTLY ONE single-letter initial that
    is NOT the last token (a trailing letter is bank truncation: 'STARBUCKS COFFEE C';
    two initials are brand-shaped: 'T K MAXX'), and no business vocabulary."""
    d = (desc or "").strip()
    if _TITLE.match(d):
        return True
    w = d.split()
    if not (2 <= len(w) <= 3) or d != d.upper():
        return False
    if any(not t.isalpha() for t in w):
        return False
    initials = [i for i, t in enumerate(w) if len(t) == 1]
    if len(initials) != 1 or initials[0] == len(w) - 1:
        return False
    # a middle connector letter is BRAND grammar, not an initial: PRET A MANGER,
    # DOSA N CHUTNEY, FISH N CHIPS — but MISS D WU keeps its true initial
    if len(w) == 3 and initials[0] == 1 and w[1].lower() in ("a", "n", "o"):
        return False
    return not any(t.lower() in _BIZ for t in w)


class VendorMind:
    def __init__(self, path):
        self.path = path
        self.by_ckey = {}
        self.alias = {}
        self.quarantined = {}       # ckey -> reason (tombstoned: history kept, never served)
        self.corrupt = 0            # torn lines (interrupted append / cloud-sync collision):
        if os.path.exists(path):    # learned knowledge tolerates them — the BOOKS never do
            with open(path, encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                    except Exception:
                        self.corrupt += 1
                        continue
                    if rec.get("type") == "alias":
                        self.alias[rec["raw_sig"]] = rec["ckey"]
                    elif rec.get("type") == "tombstone":
                        self.quarantined[rec["ckey"]] = rec.get("reason", "")
                        self.by_ckey.pop(rec["ckey"], None)
                    elif rec.get("ckey"):
                        if rec["ckey"] in self.quarantined:
                            continue                     # stays dead until explicitly revived
                        self.by_ckey[rec["ckey"]] = rec

    def resolve(self, raw_desc):
        """Deterministic, offline. Return the relationship for a known brand/variant
        with NO LLM, or None if the brand is genuinely new. Prefix matching is
        LONGEST-FIRST and the single-token fallback is ambiguity-guarded: once both
        'uber' and 'uber eats' exist, 'UBER EATS OSLO' merges into Uber Eats and a
        bare ambiguous 'uber …' string escalates instead of silently guessing."""
        sig = raw_signature(raw_desc)
        if not sig:
            return None
        if sig in self.alias:
            return self.by_ckey.get(self.alias[sig])
        if sig in self.by_ckey:
            return self.by_ckey[sig]
        toks = sig.split(" ")
        for n in (3, 2):                          # longest brand prefix first
            if len(toks) > n and " ".join(toks[:n]) in self.by_ckey:
                return self.by_ckey[" ".join(toks[:n])]
        first = toks[0]
        if first in self.by_ckey:                 # "ikea croydon" -> ckey "ikea", but only
            others = any(k.startswith(first + " ") for k in self.by_ckey)
            if not others:                        # if no longer brand shares the token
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

    def update_profile(self, ckey, profile, source):
        """The mesh HEALS: replace a vendor's profile with richer evidence (e.g. a
        record stuck at business_type=unknown finally enriched). Append-only — the new
        record supersedes on load (last wins), the old one stays as history."""
        rec = self.by_ckey.get(ckey)
        if rec is None:
            return None
        new = dict(rec)
        new["profile"] = dict(profile)
        new["canonical_name"] = profile.get("canonical_name") or rec.get("canonical_name")
        new["source"] = source
        new["ts"] = datetime.now(timezone.utc).isoformat()
        self.by_ckey[ckey] = new
        self._append(new)
        return new

    def quarantine(self, ckey, reason):
        """Tombstone a non-merchant record (a person, a bank fee, a transfer note that
        should never have become a vendor). Append-only — history is kept, the record
        just stops being served. FER prevents new pollution; this cleans the past."""
        if ckey not in self.by_ckey and ckey not in self.quarantined:
            return False
        self.by_ckey.pop(ckey, None)
        self.quarantined[ckey] = reason
        self._append({"type": "tombstone", "ckey": ckey, "reason": reason,
                      "ts": datetime.now(timezone.utc).isoformat()})
        return True

    def lint(self):
        """Mesh integrity report — the counterparty engine auditing itself.
        Returns findings only; never mutates."""
        orphan_aliases = [s for s, ck in self.alias.items() if ck not in self.by_ckey]
        person_vendors = [ck for ck, r in self.by_ckey.items()
                          if looks_personal(r.get("canonical_name", ""))]
        unenriched = [ck for ck, r in self.by_ckey.items()
                      if (r.get("profile") or {}).get("business_type") in (None, "", "unknown")]
        tokens = {}
        for ck in self.by_ckey:
            tokens.setdefault(ck.split(" ")[0], []).append(ck)
        collisions = {t: ks for t, ks in tokens.items() if len(ks) > 1}
        fan = sorted(((self.alias_count(ck), ck) for ck in self.by_ckey), reverse=True)
        return {"vendors": len(self.by_ckey), "aliases": len(self.alias),
                "corrupt_lines": self.corrupt,
                "orphan_aliases": orphan_aliases, "person_vendors": person_vendors,
                "unenriched": unenriched, "token_collisions": collisions,
                "top_alias_fanout": [(ck, n) for n, ck in fan[:10] if n]}
