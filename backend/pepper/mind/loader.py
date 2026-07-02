"""Mind loader & validator (skeleton).

Loads the_mind/ at startup, validates every rule against
the_mind/rules/_schema.json, and performs semantic checks the JSON Schema can't:

  - each rule's `primary` lines can BALANCE for any amount (debit basis set vs
    credit basis set are reconcilable),
  - each schedule `emit` balances per period,
  - referenced account_roles are known,
  - rule_ids are unique; versions are monotonic.

If anything fails, Pepper refuses to start (fail fast — a broken Mind must never
post). Provides lookups: get_rule(rule_id), list_candidate_rules().
"""


def load_mind(path):
    """Parse + validate the Mind into typed models. Raise on any invalid rule."""
    raise NotImplementedError("skeleton: mind loader not implemented yet")


def list_candidate_rules():
    """Return the closed set of rules offered to the Navigator."""
    raise NotImplementedError("skeleton: candidate listing not implemented yet")
