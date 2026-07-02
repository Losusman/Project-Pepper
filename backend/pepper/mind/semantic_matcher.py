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
        self._mem = {}

    def embed(self, text):
        if text in self._mem:
            return self._mem[text]
        import urllib.request
        self.calls += 1
        req = urllib.request.Request(
            self.base + "/embeddings",
            data=json.dumps({"input": text, "model": self.model}).encode(),
            headers={"Authorization": "Bearer " + self.key, "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            v = json.loads(r.read().decode())["data"][0]["embedding"]
        v = _norm(v)
        self._mem[text] = v
        return v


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

