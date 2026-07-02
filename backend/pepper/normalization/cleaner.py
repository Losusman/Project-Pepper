"""String cleaner (skeleton) — Layer 2, the Cleaner.

Strips noise from messy bank descriptors so the Navigator/Mesh see a stable
signal. e.g. "TFR-12345-Amazon-EU-Lux 04/12" -> "Amazon EU".

Deterministic, rule-based text cleanup ONLY (regex/lookup) — no AI here. The AI
sees the *output* of this stage, not the raw noise.
"""


def clean_descriptor(raw_description: str) -> str:
    """Return a cleaned, stable descriptor from a raw bank string."""
    raise NotImplementedError("skeleton: cleaner not implemented yet")
