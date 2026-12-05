"""The Decision Record — a hash-chained, append-only log of every accounting decision.

Each record captures WHAT was decided and WHY: the facts (with evidence), the route,
the IFRS paragraph, the standards that declined (negative reasoning), the knowledge-pack
version in force, and the journal lines. Each record includes the hash of the previous
record, so the history is TAMPER-EVIDENT: change one byte and `verify()` pinpoints the
exact break.

KEYED CHAINS: when a secret is supplied, record hashes are HMAC-SHA256 under the Pepper
root key (governance.crypto). A plain hash chain can be silently REWRITTEN from the edit
point forward by anyone holding the file; an HMAC chain cannot be recomputed without the
key. Records are tagged with their algorithm, so legacy sha256 records still verify and
a log can upgrade mid-stream.

`full_digest(record)` returns the full 32-byte SHA-256 of a record's chained body —
secret-INDEPENDENT, so an RFC 3161 timestamp token on it is publicly verifiable.
"""
import hashlib
import hmac as hmac_mod
import json
import os

GENESIS = "0" * 16


def knowledge_pack_version(principles_root):
    """A single version stamp over every principle file in force (content-addressed)."""
    h = hashlib.sha256()
    if os.path.isdir(principles_root):
        for dirpath, dirnames, filenames in sorted(os.walk(principles_root)):
            dirnames.sort()
            for name in sorted(filenames):
                if name.endswith(".md"):
                    h.update(name.encode())
                    with open(os.path.join(dirpath, name), "rb") as fh:
                        h.update(fh.read())
    return h.hexdigest()[:12]


def _body(record):
    return json.dumps({k: v for k, v in record.items() if k not in ("hash", "prev")},
                      sort_keys=True, default=str)


def chain_hash(record, prev, secret=None):
    """The chained hash of a record: HMAC-SHA256 under the root key when the record is
    keyed, plain SHA-256 for legacy records."""
    msg = (prev + _body(record)).encode()
    alg = record.get("alg")
    if alg in ("hmac-sha256", "hmac-sha256-full"):
        if not secret:
            return None                                   # unverifiable without the key
        digest = hmac_mod.new(secret, msg, hashlib.sha256).hexdigest()
        return digest if alg == "hmac-sha256-full" else digest[:16]
    digest = hashlib.sha256(msg).hexdigest()
    return digest if alg == "sha256-full" else digest[:16]


def full_digest(record):
    """Full 32-byte SHA-256 over (prev + body) — secret-independent, for external
    anchoring (RFC 3161 / OpenTimestamps): anyone with the file can re-derive it."""
    return hashlib.sha256((record.get("prev", GENESIS) + _body(record)).encode()).digest()


class DecisionLog:
    def __init__(self, path, secret=None):
        self.path = path
        self.secret = secret
        self._last = GENESIS
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if line:
                        self._last = json.loads(line).get("hash", self._last)

    def append(self, record):
        rec = dict(record)
        rec["alg"] = "hmac-sha256-full" if self.secret else "sha256-full"
        rec["prev"] = self._last
        rec["hash"] = chain_hash(rec, self._last, self.secret)
        self._last = rec["hash"]
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, default=str) + "\n")
        return rec

    def records(self):
        if not os.path.exists(self.path):
            return
        with open(self.path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    yield json.loads(line)

    def verify(self):
        """Walk the chain. Returns (ok, count, first_bad_index_or_None). A torn/corrupt
        line is a FAILED verification (reported, not raised) — the books never shrug."""
        prev, n = GENESIS, 0
        try:
            for i, rec in enumerate(self.records() or []):
                want = chain_hash(rec, prev, self.secret)
                if rec.get("prev") != prev or want is None or want != rec.get("hash"):
                    return False, n, i
                prev = rec["hash"]
                n += 1
        except Exception:
            return False, n, "unparseable record after %d" % n
        return True, n, None
