"""External anchoring — the witness a local tamperer cannot rewrite.

A hash chain is tamper-EVIDENT; anchoring makes it tamper-PROOF in practice by placing
the chain head where the bookholder can't rewrite it:

  git_anchor()         commits the sealed books to git (and pushes if a remote exists) —
                       git's commit DAG is itself a hash chain on separate infrastructure.
  rfc3161_timestamp()  requests a signed RFC 3161 token from a public Time-Stamping
                       Authority for the seal digest: legally recognised (eIDAS) proof
                       that this chain head existed at time T. Only a 32-byte HASH leaves
                       the machine — never data (GDPR-clean). Verify externally with:
                       openssl ts -reply -in <token>.tsr -text
"""
import os
import subprocess
import urllib.request

TSA_URL = "https://freetsa.org/tsr"
_SHA256_ALG = bytes.fromhex("300d06096086480165030402010500")   # AlgorithmIdentifier: sha256


def _tsq(digest32):
    """DER-encode a minimal RFC 3161 TimeStampReq {v1, sha256 imprint, certReq TRUE}."""
    imprint = b"\x30" + bytes([len(_SHA256_ALG) + 2 + 32]) + _SHA256_ALG + b"\x04\x20" + digest32
    body = b"\x02\x01\x01" + imprint + b"\x01\x01\xff"
    return b"\x30" + bytes([len(body)]) + body


def rfc3161_timestamp(digest32, url=TSA_URL, timeout=20):
    """Return (token_bytes, granted). Raises nothing fatal — callers treat failure as
    'anchor unavailable', never as a blocked close."""
    req = urllib.request.Request(url, data=_tsq(digest32), method="POST",
                                 headers={"Content-Type": "application/timestamp-query"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        token = resp.read()
    granted = len(token) > 100 and token[:1] == b"\x30" and b"\x02\x01\x00" in token[:16]
    return token, granted


def git_anchor(root, message):
    """Commit books/ + seals/ as an anchor point; push if a remote is configured.
    Returns {sha, pushed} or None when not a git repo / git unavailable."""
    if not os.path.isdir(os.path.join(root, ".git")):
        return None
    try:
        subprocess.run(["git", "add", "books", "seals"], cwd=root, capture_output=True, timeout=30)
        c = subprocess.run(["git", "commit", "-m", message], cwd=root,
                           capture_output=True, timeout=30)
        if c.returncode != 0:                        # nothing to commit is fine
            return {"sha": None, "pushed": False}
        sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=root,
                             capture_output=True, timeout=15, text=True).stdout.strip()
        pushed = subprocess.run(["git", "push"], cwd=root,
                                capture_output=True, timeout=30).returncode == 0
        return {"sha": sha, "pushed": pushed}
    except Exception:
        return None
