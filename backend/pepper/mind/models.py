"""Typed representations of the Mind (skeleton).

In-memory objects that mirror the_mind/ JSON (validated against
the_mind/rules/_schema.json). Intended as pydantic models / dataclasses:

    Rule
      rule_id, version, vendor_type, direction, vat, posting_template, notes
    PostingTemplate
      primary: list[Line], schedule: Schedule | None
    Schedule
      trigger, method, periods, unit, emit: list[Line]
    Line
      account_role, side ("debit"|"credit"), basis ("gross"|"net"|"vat"|"net_per_period")

These types are what the ledger consumes; the ledger never reads raw JSON.
"""

# Concrete model classes are defined once we pick pydantic vs dataclasses.
