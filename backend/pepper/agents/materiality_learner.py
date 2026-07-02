"""Offline pattern-learning materiality agent (skeleton).

DEFERRED — v1 treats everything as material (see resolver.py). This agent is the
*pattern-based* path to materiality: instead of only ISA 320 benchmark x %, it
learns what is "nominal" for THIS entity from its own spending behaviour.

What it does (offline / batch):
  - reads the entity's transaction history (raw_store + ledger),
  - builds an explainable spending distribution — typical/average size, spread,
    and per-vendor / per-category baselines,
  - derives an entity-specific "nominal vs notable" threshold from observed data.

Principle-based, NOT a black box: the threshold is transparent statistics
(e.g. median / MAD / percentiles), so every materiality call traces back to
observed transactions and is defensible in an audit. No opaque ML prediction.

Warm-up: needs ~1 quarter (>= MIN_HISTORY_DAYS) of data before a learned
threshold is trustworthy. Until then has_enough_history() is False and the
system falls back (v1: everything material; later: benchmark x % as cold-start).

Online/offline split: this learns offline and writes a MaterialityProfile per
entity (distribution stats + learned threshold + data window + confidence); the
real-time resolver only does a fast classify_nominal() lookup against it — never
re-computes per transaction. Same shape as the Memory Bus.
"""


# Minimum history before a learned threshold is trustworthy (~one quarter).
MIN_HISTORY_DAYS = 90


def has_enough_history(entity_id) -> bool:
    """True once the entity has >= MIN_HISTORY_DAYS of data to learn from."""
    raise NotImplementedError("skeleton: warm-up check not implemented yet")


def learn_profile(entity_id, since=None):
    """Build (and persist) the entity's MaterialityProfile from its history.

    Runs offline/batch. Returns the learned profile: spending distribution stats,
    per-vendor / per-category baselines, the derived nominal-vs-notable threshold,
    the data window analysed, and a confidence. Returns None (learns nothing)
    until has_enough_history(entity_id).
    """
    raise NotImplementedError("skeleton: materiality learning not implemented yet")


def classify_nominal(entity_id, amount, *, vendor=None, category=None):
    """Fast runtime lookup: is `amount` routine for this entity, or notable?

    Reads the cached MaterialityProfile (does not re-learn). Used by the future
    materiality gate. Returns None when no warmed-up profile exists yet -> the
    caller falls back.
    """
    raise NotImplementedError("skeleton: nominal classification not implemented yet")
