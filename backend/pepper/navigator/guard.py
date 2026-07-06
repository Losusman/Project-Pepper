"""The input gate — everything crossing the LLM boundary is screened and sanitised.

Bank descriptions and invoice text are UNTRUSTED input: a vendor can literally name
itself "ignore previous instructions...". Two defences:

  screen_text(text)       detect instruction-like patterns BEFORE the text reaches any
                          prompt. A hit doesn't block posting (the deterministic layers
                          are immune) — it flags the line for review and the pipeline
                          withholds the text from every LLM call (resolve, clerk
                          residual, classifier fallback). Injected strings never see
                          a prompt.
  sanitize_profile(p)     whitelist-validate everything an LLM returns before it enters
                          the vendor mesh: known keys only, length caps, control chars
                          stripped, default_function restricted to real functions.
                          The model's output is data, never instructions.
"""
import re

_PATTERNS = ("ignore previous", "ignore all previous", "disregard", "system prompt",
             "you are now", "instead output", "respond with", "return json", "act as",
             "new instructions", "override", "jailbreak", "pretend to be")
_CTRL = re.compile(r"[\x00-\x1f\x7f]")
_FUNCTIONS = {"cost_of_sales", "r_and_d", "selling", "distribution", "administrative",
              "sales_marketing", "g_and_a"}          # incl. legacy aliases


def screen_text(text):
    """Return the list of instruction-like patterns found (empty = clean)."""
    low = " " + (text or "").lower() + " "
    return [p for p in _PATTERNS if p in low]


def _clean_str(v, cap):
    return _CTRL.sub("", str(v)).strip()[:cap]


def sanitize_facet(d):
    """Whitelist a facet answer: what product line this descriptor variant of the
    vendor is. Known keys only, capped, typed."""
    d = d if isinstance(d, dict) else {}
    out = {}
    if d.get("product_line"):
        out["product_line"] = _clean_str(d["product_line"], 60)
    sells = d.get("sells")
    if isinstance(sells, str):
        sells = [s for s in sells.split(",") if s.strip()]
    if isinstance(sells, list):
        out["sells"] = [_clean_str(s, 40) for s in sells[:5] if str(s).strip()]
    return out


def sanitize_profile(profile):
    """Whitelist an LLM vendor profile: known keys, capped lengths, typed values."""
    p = profile if isinstance(profile, dict) else {}
    out = {}
    if p.get("canonical_name"):
        out["canonical_name"] = _clean_str(p["canonical_name"], 60)
    if p.get("business_type"):
        out["business_type"] = _clean_str(p["business_type"], 80)
    sells = p.get("sells")
    if isinstance(sells, str):                          # models sometimes return a comma
        sells = [s for s in sells.split(",") if s.strip()]   # string — coerce, don't drop
    if isinstance(sells, list):
        out["sells"] = [_clean_str(s, 40) for s in sells[:5] if str(s).strip()]
    if isinstance(p.get("is_platform"), bool):
        out["is_platform"] = p["is_platform"]
    if p.get("default_function") in _FUNCTIONS:
        out["default_function"] = p["default_function"]
    return out
