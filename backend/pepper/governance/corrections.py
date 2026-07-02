"""Corrections (skeleton) — human-in-the-loop, history-preserving.

Pepper never edits posted entries. A correction (e.g. a human remaps a vendor)
is a three-part atomic action:

  1. Mesh: supersede the old binding, activate the new one.
  2. Memory Bus: invalidate the cached vendor -> rule.
  3. Ledger: REVERSE the affected entry (mirror debits/credits) and RE-POST under
     the new rule. Both the reversal and replacement are new, linked entries.

`retroactive` decides whether past transactions are re-booked or only future ones
(beta default: prospective, with an explicit opt-in to re-book history).
"""


def remap_vendor(tenant_id, vendor_id, new_rule_id, actor, retroactive=False):
    """Apply a vendor remap end-to-end (mesh + bus + ledger reversal/repost)."""
    raise NotImplementedError("skeleton: correction flow not implemented yet")
