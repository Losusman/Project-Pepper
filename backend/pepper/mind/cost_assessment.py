"""Expense function assessment, retaining evidence and actionable uncertainty."""
import hashlib
import json
import re
from datetime import date

from . import cost_classifier as cc
from ..unknown import is_unknown
from ..mesh import vendor_mind as vm


ACCOUNT = "Expenses awaiting allocation"
FIELDS = ("product", "department", "business_purpose", "agreement_id", "function",
          "treatment", "period_start", "period_end", "evidence_id", "_source", "facet")


def clean(evidence):
    return {k: str(v)[:500] for k, v in (evidence or {}).items()
            if k in FIELDS and v is not None}


def current_expense(evidence, when, recognition=None):
    """Accept documentary timing or the purchase pipeline's completed expense decision.

    `recognition` is engine-owned, never taken from imported/user fields. A missing
    expense function must not undo an already established recognition decision.
    """
    e = clean(evidence)
    if e.get("treatment") and e["treatment"] != "current_expense":
        return False
    if recognition and recognition.get("current_expense") is True:
        return True
    try:
        for value in (when, e.get("period_start", ""), e.get("period_end", "")):
            if date.fromisoformat(value).isoformat() != value:
                return False
    except (TypeError, ValueError):
        return False
    return (e.get("treatment") == "current_expense"
            and bool(e.get("evidence_id"))
            and e.get("_source") in ("user", "document")
            and bool(e.get("period_start")) and bool(e.get("period_end"))
            and e["period_start"] <= when <= e["period_end"]
            and e["period_start"][:7] == e["period_end"][:7])


def stable_product(headline):
    """Remove bank reference churn, preserving products, models and agreement numbers."""
    text = str(headline or "").lower().strip()
    previous = None
    while previous != text:
        previous = text
        text = vm._RAIL_PREFIX.sub("", text, count=1).strip()
    text = re.sub(r"^(?:dd|ddr|dds)\s+", "", text)
    text = re.sub(r"\b(?:\d{4}[-/]\d{2}[-/]\d{2}|\d{2}[-/]\d{2}[-/]\d{2,4})\b", " ", text)
    text = re.sub(r"\b(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)[ -]+\d{2,4}\b", " ", text)
    text = re.sub(r"\bref(?:erence)?\s*[:#-]?\s*[a-z0-9]{4,}\s*$", "", text)
    tokens = re.findall(r"[a-z0-9]+(?:[-.][a-z0-9]+)*", text)
    while len(tokens) > 1:
        tail = tokens[-1]
        # Product/model tokens and numbered schedules are substantive, not bank noise.
        if (tokens[-2] in ("schedule", "agreement", "contract", "model", "rack")
                or re.match(r"^(?:gpt|rtx|gtx|gpu|h|a|mi|b|v)\d", tail)):
            break
        random_ref = (len(tail) >= 6 and tail.isalnum()
                      and any(c.isdigit() for c in tail) and any(c.isalpha() for c in tail))
        # Some banks' six-character references contain no digits at all. Require an
        # implausible word shape; retain ordinary product/plan words with that shape.
        meaningful = {"growth", "launch", "stream", "prompt", "search", "switch",
                      "sprint", "branch", "script", "health", "flight", "lights", "months"}
        random_ref = random_ref or (len(tail) == 6 and tail.isalpha()
            and tail not in meaningful and sum(c in "aeiou" for c in tail) <= 1
            and re.search(r"[bcdfghjklmnpqrstvwxyz]{3}", tail) is not None)
        if random_ref or (tail.isdigit() and len(tail) >= 6):
            tokens.pop()
        else:
            break
    return " ".join(tokens)


def expense_recognition(headline, evidence, *, service=False, policy_expense=False,
                        inventory_possible=False, lease=False, capital_unresolved=False,
                        identified_small=False):
    """Called only AFTER the capital and prepayment branches have completed.

    Positive service/policy recognition can proceed to allocation. Explicit signals
    of a deposit, reservation, asset or lease still need their separate assessment.

    WHY `identified_small` EXISTS, AND WHY IT IS NOT A LOWERED THRESHOLD

    `service` is `_is_service(profile)`, a substring test over two hand-kept word lists.
    The mesh had already done its job perfectly and described these vendors as "gas
    station", "builders merchant", "stationery retailer", "auto repair chain" — and none
    of those words is in either list, so `service` came back False, nothing else was
    positively established, and 68 rows from vendors the engine had correctly identified
    went to SUSPENSE as unresolved mysteries. A 437.65 tyre change at Kwik Fit parked
    because 437.65 is above a 250 materiality floor and "auto repair chain" is not a word
    somebody thought to type.

    IAS 16.7 IS AN ASSERTION, NOT A DEFAULT. An item is capitalised when the criteria are
    MET. Treating "nothing established it either way" as a reason to park inverts the
    standard: it makes capitalisation the resting state and demands evidence to escape it.
    For a purchase from an IDENTIFIED vendor, below the level at which this engine has
    already declared it will work things out rather than ask a person (moduler's own cap),
    with no lease, no inventory signal, no capital trigger and no deposit/advance wording —
    expense is the residual, and it is the answer the standard gives.

    The guards all stay: `special` still catches lease/deposit/advance/annual wording,
    `capital_unresolved` still catches a live IAS 16 question, `inventory_possible` still
    catches stock, and anything at or above the cap still goes to a person."""
    treatment = clean(evidence).get("treatment")
    special = re.search(r"\b(?:lease\w*|rental|deposit|advance|prepay\w*|prepaid|"
                        r"reserv\w*|annual|yearly|upgrade|equipment|rack|stock|inventory)\b",
                        headline, re.I)
    known = (not special and not inventory_possible and not lease
             and not capital_unresolved
             and (service or policy_expense or identified_small)
             and treatment in (None, "current_expense"))
    return {"current_expense": bool(known), "source": "purchase_pipeline",
            "basis": ("service expense" if service
                      else "expense recognition policy" if policy_expense
                      else "IAS 16.7 not met; identified vendor below the checking level"
                      if identified_small else "expense recognition policy")}


def scope(entity, relationship, headline, evidence):
    e = clean(evidence)
    product = e.get("product") or stable_product(headline)
    payload = [entity, relationship, product, e.get("agreement_id", ""),
               e.get("department", ""), e.get("business_purpose", ""), e.get("facet", "core")]
    payload = [" ".join(str(v).lower().split()) for v in payload]
    return "cost-v3:" + hashlib.sha256(json.dumps(payload).encode()).hexdigest()


class _RetryClient:
    def __init__(self, client):
        self.client = client

    def chat_json(self, *args, **kwargs):
        if self.client is None:
            return {"function": "unsure", "reason": "classifier not configured"}
        try:
            return self.client.chat_json(*args, **kwargs)
        except (TimeoutError, ConnectionError, OSError):
            # One bounded retry; persistent failure becomes an operational work item.
            return self.client.chat_json(*args, **kwargs)

    def provenance(self):
        return self.client.provenance() if hasattr(self.client, "provenance") else {}


def assess(relationship, headline, profile, entity, cache, client, evidence=None,
           semantic=None):
    e = clean(evidence)
    profile = dict(profile or {})
    if cc.looks_personal(profile.get("canonical_name") or ""):
        profile["canonical_name"] = ""
    key = scope(entity, relationship, headline, e)
    confirmed = cc.canonical_function(e.get("function"), "cost-evidence")
    if confirmed and e.get("_source") in ("user", "document") and e.get("evidence_id"):
        cache.put(key, relationship, e.get("product", headline),
                  profile.get("canonical_name", ""), confirmed, "confirmed",
                  "function supported by " + e["evidence_id"])
        return dict(function=confirmed, source="confirmed", key=key, evidence=e)
    learned = cache.get(key)
    if learned and cc.canonical_function(learned.get("function")):
        return dict(function=cc.canonical_function(learned["function"]),
                    source=learned["source"], key=key, evidence=e)

    # Purpose belongs to the purchase. A supplier's entire catalogue is not evidence
    # that this transaction purchased any particular item in it.
    purpose = " ".join(e.get(k, "") for k in ("department", "business_purpose")).strip()
    text = e.get("product") or stable_product(headline) or headline
    prompt_text = text + ("; used for: " + purpose if purpose else "")
    # Explicit purpose outranks product keywords (e.g. research compute vs production).
    principle = cc._principle_match(purpose) if purpose else None
    if principle:
        fn, source = principle["function"], "purpose-principle"
    else:
        try:
            # THE PROFILE GOES THROUGH WHOLE.
            #
            # It was stripped to `canonical_name` here, on the sound principle above that a
            # supplier's catalogue is not evidence about what THIS row bought. But taken
            # absolutely that blinds every rung inside `classify` at once — the principle
            # match, the semantic rung and the cached rule all read `business_type` and
            # `sells` — so nothing could classify at all and every purchase fell through to
            # the review queue. In the test suite, with no model configured, an ordinary
            # £830 AWS row ended up parked in Suspense as money nobody could explain.
            #
            # `classify` has its own discipline about what it will conclude from a profile
            # and answers UNKNOWN when it cannot: it is a closed vocabulary with a single
            # exit that rejects anything it did not declare. Blinding it beforehand does
            # not add safety, it only removes the rungs' evidence and converts a caption
            # question into an unexplained payment — which is the larger error of the two.
            #
            # The principle is kept where it belongs: an explicit `purpose` still outranks
            # product keywords above, and the scoped key, review grouping and evidence
            # requirements are all unchanged.
            fn, source = cc.classify(
                key, prompt_text, profile, entity, cache, _RetryClient(client),
                semantic=semantic)
        except Exception as exc:
            return dict(function=None, source="system_retry", key=key, evidence=e,
                        reason="classification unavailable: " + type(exc).__name__,
                        missing=[], ask="Retry cost classification when the service is available.")
    if not is_unknown(fn):
        cache.put(key, relationship, text, profile.get("canonical_name", ""), fn,
                  source, "purchase purpose: " + purpose)
        return dict(function=fn, source=source, key=key, evidence=e)
    reason = fn.reason
    operational = ("unavailable" in reason or "model returned" in reason
                   or (client is None and source != "person-halt"))
    missing = [] if operational else ["business_purpose"]
    return dict(function=None, source="system_retry" if operational else "needs_purpose",
                key=key, evidence=e, reason=reason, missing=missing,
                ask=("Retry cost classification; no owner answer is required."
                     if operational else "Which team or business activity uses %s?" % text[:100]))
