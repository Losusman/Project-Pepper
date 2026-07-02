"""The Navigator — the only AI in Pepper (skeleton).

Sole job: ENRICH. Given a cleaned vendor (and optional context), return
*attributes* describing what the counterparty is — never a journal entry and
never a final accounting decision. It is one input to the Resolver, which owns
the decision. Its output always routes to human review (ASK); it cannot post.

This module is a thin, provider-agnostic adapter over an LLM. The provider sits
behind a client interface and is configurable (Anthropic / DeepSeek / a
self-hosted open-weight model) — nothing in the contract depends on who answers.
The prompt lives in prompts/extract_attributes.md.

Guardrails (to be enforced in implementation):
  - Output is strict JSON, schema-validated; anything malformed or below
    NAVIGATOR_CONFIDENCE_THRESHOLD is treated as "unsure" -> the Resolver routes
    it to review.
  - The model is asked "what is this vendor", never "what is the entry". It
    cannot return accounts, amounts, or postings — the contract has no field for
    them.
  - Data minimization: the adapter sees the vendor string (+ optional amount
    band) only — never account numbers, names, or full transaction detail.
"""


def extract_attributes(vendor, *, client=None):
    """Return validated vendor *attributes*, or None when unsure.

    `client` is the LLM provider adapter (defaults to the one configured in
    settings — Anthropic, DeepSeek, self-hosted, ...). The return is a small set
    of facts, e.g. {"nature": "computer hardware vendor", "confidence": 0.9}; it
    is never accounting. None signals "unsure", so the Resolver sends the
    transaction to human review.
    """
    raise NotImplementedError("skeleton: navigator enrichment not implemented yet")
