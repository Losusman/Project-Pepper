"""VAT computation (skeleton).

Splits a gross amount into net + VAT according to the rule's `vat.treatment` and
`rate_profile` (rates are country/date-keyed; see the_mind/vat/). Crucially, the
posting SHAPE differs by treatment (see docs/07-eu-compliance.md):

  - standard      -> net to expense, vat to vat_input, gross to bank
  - reverse_charge-> notional vat_input AND vat_output, NO cash VAT; bank = net
  - exempt / zero_rated / out_of_scope -> no (or zero) VAT lines

Returns the figures the posting engine needs for each `basis` (gross/net/vat).
"""


def split(amount_gross_minor, treatment, rate_profile, country, on_date):
    """Return {'gross': ..., 'net': ..., 'vat': ...} in minor units for the treatment."""
    raise NotImplementedError("skeleton: VAT split not implemented yet")
