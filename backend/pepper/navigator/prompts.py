"""Shared production prompts used by both live calls and the shadow harness."""


def vendor_enrich(raw, hints=""):
    return (
        "You identify the MERCHANT behind a bank-statement string. STRICT JSON "
        "only. Use the context given; never invent one. If the string is NOT a "
        "real merchant (a bank fee, an internal transfer or savings sweep, a "
        'reference code), return {"canonical_name": null}.',
        'Bank string: "%s"%s\nReturn JSON exactly like: '
        '{"canonical_name": "Starbucks", "business_type": "coffee shop chain", '
        '"sells": ["coffee", "food"], "is_platform": false} - the BRAND, without '
        "store numbers or city suffixes."
        % (str(raw or "")[:180], (" (" + hints + ")") if hints else ""),
    )


def facet(profile, desc, country=None):
    context = (" (country: %s)" % country) if country else ""
    return (
        "You identify which PRODUCT LINE of a known vendor a bank descriptor "
        "refers to. STRICT JSON only. Do not invent.",
        'Vendor: "%s" (%s). Descriptor: "%s"%s.\nWhich product line is this? '
        'Return JSON like: {"product_line": "third-party marketplace goods", '
        '"sells": ["household goods"]}'
        % (profile.get("canonical_name", ""), profile.get("business_type", ""),
           str(desc or "")[:180], context),
    )
