"""Offline agents — Pepper's principle-applying "bots" (skeleton).

Batch workers that run off the accumulated ledger, separate from the real-time
transaction pipeline. Two kinds (founder's framing):
  - principle-applying agents that learn/derive policy from history, and
  - QC agents that independently verify a principle was applied correctly
    (audit Engagement Quality Review / maker-checker).

Pattern: learn offline (expensive, rare) -> write a per-entity profile -> the
online pipeline reads it as a fast lookup. Same shape as the Memory Bus: do the
costly analysis once, cache the result, apply it cheaply per transaction.

First member: materiality_learner (deferred with materiality; warms up on data).
The QC agent (generalising ledger/balance_check.py) will live here too.
"""
