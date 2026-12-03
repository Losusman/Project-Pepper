"""Semantic rule matching (Level 2) — fuzzy retrieval, deterministic execution.

Keyword triggers are exact: "desk" -> PPE, but "ergonomic sitting solution" misses.
This adds a SECOND retrieval layer: embed every IFRS principle once, embed the incoming
transaction, and find the mathematically NEAREST principle by cosine similarity. The
match is fuzzy (ML), but the RESULT is a specific, hard-coded rule whose function the
deterministic Mind executes — and the audit trail records the rule id, the IFRS
paragraph, AND the similarity score. Fuzzy search, deterministic finish: the gold
standard for AI-accounting. The matcher never *decides* the treatment; it only
*retrieves which rule applies*.

Embedders are pluggable:
  HashingEmbedder  zero-dependency, offline, deterministic (feature hashing). Handles
                   lexical/morphological variants. The default — runs with no setup.
  OpenAIEmbedder   text-embedding-3-small (or any OpenAI-compatible endpoint). True
                   synonym-level semantics ("ergonomic sitting" ~ "office furniture").
                   Plug in an embeddings key to switch the whole Mind to full semantics.

No vector database. At rule scale (tens-hundreds of principles) an in-memory cosine scan
is faster and simpler than ChromaDB/Pinecone/pgvector — those earn their keep at millions
of vectors (the transaction corpus), not the rule set.
"""
import hashlib
import json
import math
import os
import re


def _feats(text):
    words = re.findall(r"[a-z0-9]+", (text or "").lower())
    feats = list(words)
    for i in range(len(words) - 1):
        feats.append(words[i] + "_" + words[i + 1])          # word bigrams
    for w in words:
        w2 = "#" + w + "#"
        for i in range(len(w2) - 2):
            feats.append(w2[i:i + 3])                         # char trigrams
    return feats


class EmbedderUnavailable(RuntimeError):
    """The embedding service could not be reached after retrying.

    Deliberately its own type. "I could not ask" and "I asked and there is no match" are
    different facts, and the IAS 16 semantic rung turns the second into "not a capital
    asset". If the first were allowed to look like the second, an outage would quietly
    expense every asset bought while it lasted."""


# 429 codes that mean the ACCOUNT cannot be served - waiting does not change them.
ACCOUNT_REFUSALS = frozenset({"billing_not_active", "insufficient_quota",
                              "billing_hard_limit_reached", "account_deactivated"})
DOWN_COOLDOWN_SECONDS = 120


def _refusal_code(http_error):
    """The provider's own error code from a 429 body, or "" when it does not say."""
    try:
        body = json.loads(http_error.read() or b"{}").get("error") or {}
        return str(body.get("code") or body.get("type") or "")
    except Exception:
        return ""


def _norm(v):
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def _cos(a, b):
    return sum(x * y for x, y in zip(a, b))                  # inputs are L2-normalised


class HashingEmbedder:
    """Zero-dependency feature-hashing embedder (the 'hashing trick'). Deterministic and
    offline; captures lexical/morphological similarity. No synonyms — for those, plug in
    OpenAIEmbedder."""
    name = "hashing-512"

    def __init__(self, dim=512):
        self.dim = dim

    def embed(self, text):
        v = [0.0] * self.dim
        for f in _feats(text):
            h = int(hashlib.md5(f.encode()).hexdigest(), 16)
            v[h % self.dim] += 1.0 if (h >> 9) & 1 else -1.0  # signed hashing
        return _norm(v)


class OpenAIEmbedder:
    """text-embedding-3-small (or any OpenAI-compatible /embeddings endpoint), via stdlib
    urllib. Needs an embeddings-capable key (a DeepSeek chat key will NOT do embeddings).
    Embeddings are cached in-process; rule vectors are also cached to disk by the matcher."""
    def __init__(self, api_key, model="text-embedding-3-small", base_url="https://api.openai.com/v1"):
        self.key, self.model, self.base = api_key, model, base_url.rstrip("/")
        self.name = "openai-" + model
        self.calls = 0
        self._down_until = 0.0          # monotonic time; while in the future, do not call
        self._down_why = ""
        self._mem = {}

    def embed(self, text, retries=10, wait=10):
        """Embed, retrying a TRANSPORT failure before giving up.

        A single `getaddrinfo failed` here used to abort the whole statement ingest: the
        exception rose through _semantic_rung and _handle_purchase and out of
        ingest_statement, and two entities of 863 and 795 rows were lost to one DNS blip
        each. A momentary network fault is not an accounting event and must not cost a
        run.

        Retries only what is worth retrying. A DNS/connection/timeout fault is transient
        and gets 10 attempts 10 seconds apart; a 401 or a 400 is a configuration error
        that will fail identically for a hundred more minutes, so it raises at once.

        When the retries are exhausted it raises EmbedderUnavailable — a DISTINCT type,
        so the caller can tell "the embedder is down" from "this text has no match". They
        are not the same answer: the second is evidence, the first is the absence of it,
        and treating one as the other is how a network fault silently becomes an
        accounting decision.

        A REFUSAL THAT WAITING CANNOT CHANGE IS NOT A BLIP. A 429 also means "your account
        cannot pay" (billing_not_active, insufficient_quota). On 3 Dec 2026 that answer was
        retried as if the service were busy - ten tries, ten seconds apart, on EVERY row -
        and a 183-row company took 23 minutes instead of under two, while preflight said
        READY. Such a refusal now stops at once, and the embedder stays down for the rest of
        this run: every later row parks for retry without calling. A transient fault that
        outlasts its retries stays down for a cooldown, so one outage costs one wait, not
        one wait per row."""
        if text in self._mem:
            return self._mem[text]
        import time
        import urllib.error
        import urllib.request
        if time.monotonic() < self._down_until:
            raise EmbedderUnavailable("embedder down: " + self._down_why)
        last = None
        for attempt in range(1, max(1, retries) + 1):
            self.calls += 1
            req = urllib.request.Request(
                self.base + "/embeddings",
                data=json.dumps({"input": text, "model": self.model}).encode(),
                headers={"Authorization": "Bearer " + self.key,
                         "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    v = json.loads(r.read().decode())["data"][0]["embedding"]
                v = _norm(v)
                self._mem[text] = v
                return v
            except urllib.error.HTTPError as e:
                # 429/5xx are worth waiting out; 4xx auth/shape errors never resolve
                if e.code not in (429, 500, 502, 503, 504):
                    raise
                code = _refusal_code(e) if e.code == 429 else ""
                if code in ACCOUNT_REFUSALS:
                    self._down_until = float("inf")
                    self._down_why = "the provider refused the account (%s)" % code
                    raise EmbedderUnavailable(self._down_why)
                last = e
            except Exception as e:                     # URLError, socket timeout, DNS
                last = e
            if attempt < retries:
                time.sleep(wait)
        self._down_until = time.monotonic() + DOWN_COOLDOWN_SECONDS
        self._down_why = "unreachable after %d attempts %ds apart: %s: %s" % (
            retries, wait, type(last).__name__, str(last)[:120])
        raise EmbedderUnavailable("embedder " + self._down_why)


# Plain-language description of WHAT each function covers, in transaction terms — this is
# what gets embedded (alongside the caption + trigger words) so real-world wording sits close.
_CONCEPT = {
    "cost_of_sales": "the direct cost of delivering the product or service to paying customers; "
                     "running production; hosting and compute that keep the service online; "
                     "serving and supporting customers; cost of sales",
    "selling": "winning, acquiring, retaining and growing customers; sales and marketing; "
               "advertising and promotion; commissions; go-to-market spend",
    "distribution": "getting goods to the customer after the sale; delivery, shipping, postage, "
                    "courier, freight, warehousing and logistics",
    "r_and_d": "building and developing the product; engineering, software development, research "
               "and experimentation",
    "administrative": "running the company as a whole; finance, accounting, legal, HR, executive, "
                      "insurance, office and general overhead; back office; bad debts and credit losses",
}


class SemanticMatcher:
    """Embed the principles once; find the nearest one to a transaction by cosine.
    Returns the principle (with a score) so the deterministic core executes its rule."""

    def __init__(self, principles, embedder=None, threshold=0.18, margin=0.05, vector_cache=None):
        self.embedder = embedder or HashingEmbedder()
        self.threshold = threshold
        self.margin = margin
        self.cache_path = vector_cache
        self._cache = {}
        if vector_cache and os.path.exists(vector_cache):
            with open(vector_cache, encoding="utf-8") as fh:
                self._cache = json.load(fh)
        self.rules = [(p, self._embed_rule(p.get("id", ""), self._doc(p))) for p in principles]
        if vector_cache:
            with open(vector_cache, "w", encoding="utf-8") as fh:
                json.dump(self._cache, fh)

    def _doc(self, p):
        # Embed what the rule COVERS in plain language (caption + concept + trigger terms),
        # NOT its legal rationale — concise concept text sits far closer to real transactions.
        return " ".join([p.get("caption", ""), _CONCEPT.get(p.get("function", ""), ""),
                         ", ".join(p.get("triggers", ()))])

    def _embed_rule(self, rid, doc):
        h = hashlib.md5((self.embedder.name + "|" + doc).encode()).hexdigest()
        c = self._cache.get(rid)
        if c and c.get("h") == h:
            return c["v"]
        v = self.embedder.embed(doc)
        self._cache[rid] = {"h": h, "v": v}
        return v

    def search(self, text, k=3):
        """Top-k nearest principles -> [(score, principle), ...]."""
        q = self.embedder.embed(text)
        scored = sorted(((round(_cos(q, v), 3), p) for p, v in self.rules), key=lambda x: -x[0])
        return scored[:k]

    def match(self, text):
        """Return the nearest principle if it clears the threshold AND beats the nearest rule of
        a DIFFERENT function by >= margin. A same-function near-tie never blocks a confident
        answer (the outcome is unambiguous even if which exact rule wins is a toss-up); genuine
        cross-function ambiguity abstains (None) and lets the LLM decide."""
        ranked = self.search(text, len(self.rules))
        if not ranked:
            return None
        s1, p1 = ranked[0]
        if s1 < self.threshold:
            return None
        other = next((s for s, p in ranked if p.get("function") != p1.get("function")), 0.0)
        if (s1 - other) >= self.margin:
            return dict(p1, score=s1)
        return None


def _read_key(path, attempts=4):
    """Read an API key file, nudging OneDrive to rehydrate a dehydrated placeholder.
    The key is returned to the caller and never logged."""
    import time
    for _ in range(attempts):
        try:
            with open(path, encoding="utf-8-sig") as fh:
                k = fh.read().strip()
            if k:
                return k
        except OSError:
            pass
        try:
            os.listdir(os.path.dirname(path) or ".")
        except OSError:
            pass
        time.sleep(1.5)
    raise RuntimeError("could not read key file (OneDrive may not have rehydrated): %s" % path)


def from_openai(principles, key_path=None, *, model="text-embedding-3-small",
                base_url="https://api.openai.com/v1", threshold=0.30, margin=0.03,
                vector_cache=None, api_key=None):
    """Build a SemanticMatcher backed by OpenAI embeddings. The key comes from `api_key`
    (e.g. the DPAPI-encrypted store) or is read from a file at call time (never logged)."""
    emb = OpenAIEmbedder(api_key or _read_key(key_path), model=model, base_url=base_url)
    return SemanticMatcher(principles, embedder=emb, threshold=threshold, margin=margin, vector_cache=vector_cache)

