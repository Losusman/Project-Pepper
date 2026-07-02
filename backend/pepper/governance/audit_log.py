"""The Decision Record — a hash-chained, append-only log of every accounting decision.

Each record captures WHAT was decided and WHY: the facts (with evidence), the route,
the IFRS paragraph, the standards that declined (negative reasoning), the knowledge-pack
version that was in force, and the journal lines. Each record includes the hash of the
previous record, so the whole history is TAMPER-EVIDENT: change one byte of one past
decision and `verify()` pinpoints the break. This is the audit-proof trail — and the
replay key: facts + rule version -> the same decision, years later.
"""
import hashlib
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


class DecisionLog:
    def __init__(self, path):
        self.path = path
        self._last = GENESIS
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if line:
                        self._last = json.loads(line).get("hash", self._last)

    @staticmethod
    def _hash(record, prev):
        body = json.dumps({k: v for k, v in record.items() if k not in ("hash", "prev")},
                          sort_keys=True, default=str)
        return hashlib.sha256((prev + body).encode()).hexdigest()[:16]

    def append(self, record):
        """record: {ts, ref, route, standard, paragraph, facts?, rejections?, journal?, pack}."""
        rec = dict(record)
        rec["prev"] = self._last
        rec["hash"] = self._hash(rec, self._last)
        self._last = rec["hash"]
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, default=str) + "\n")
        return rec

    def verify(self):
        """Walk the chain. Returns (ok, count, first_bad_index_or_None)."""
        prev, n = GENESIS, 0
        if not os.path.exists(self.path):
            return True, 0, None
        with open(self.path, encoding="utf-8") as fh:
            for i, line in enumerate(fh):
                line = line.strip()
                if not line:
                    continue
                rec = json.loads(line)
                if rec.get("prev") != prev or self._hash(rec, prev) != rec.get("hash"):
                    return False, n, i
                prev = rec["hash"]
                n += 1
        return True, n, None
