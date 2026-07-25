"""Human Evidence Capture — the channel-agnostic core (founder's framing).

WhatsApp is merely the FIRST channel; email, Slack, the web app and the accountant
portal plug into this same core later. The core owns everything that must not vary
by channel:

    WHO may answer      role registry (config `evidence_users`): phone -> role,
                        can_resolve whitelist, materiality_limit; above the limit
                        or outside the whitelist -> ESCALATED, never posted
    WHAT they may say   options whitelisted from the event registry per direction
                        (+ PERSONAL -> the policy drawings account, SUPPLIER ->
                        follow-up, NOT SURE -> stays parked)
    WHAT an answer IS   evidence, never accounting logic: the answer maps to an
                        approved resolver action and the EXISTING deterministic
                        engine posts; free text is commentary evidence only
    THE RECORD          every question, answer, rejection and note lands on the
                        event chain (HUMAN_* records, actor masked)

If `evidence_users` is empty, the capture falls back to recipient-match-only (the
single-founder mode); configuring even one user switches to strict role authority.
"""
import json

RESERVED = ("PERSONAL", "SUPPLIER_PAYMENT", "NOT_SURE", "OTHER")
MAX_OPTIONS = 8                                        # + reserved rows <= 10 (list cap)


def mask(phone):
    p = str(phone or "")
    return p[:4] + "***" + p[-3:] if len(p) > 7 else "***"


def build_options(pepper, item):
    """Resolution targets for a suspense item — the whitelist IS the safety model."""
    outflow = str(item.get("amount", "")).startswith("-")
    want = "outflow" if outflow else "inflow"
    opts, seen = [], set()

    def add(name):
        if name and name not in seen and name not in RESERVED:
            seen.add(name)
            opts.append(name)

    add(item.get("event") if item.get("event") != "UNKNOWN" else None)
    preferred = ("INTERNAL_TRANSFER", "SAVINGS_ROUNDUP", "SALARY_PAYMENT",
                 "LOAN_REPAYMENT", "CREDIT_CARD_PAYMENT") if outflow else \
                ("INTERNAL_TRANSFER", "OWNER_CONTRIBUTION", "REVENUE_PAYOUT",
                 "FEE_REVERSAL", "CASH_DEPOSIT")
    by_name = {e.name: e for e in pepper.registry if e.enabled}
    for name in preferred:
        e = by_name.get(name)
        if e and (e.handler != "simple" or e.posting.get(want)):
            add(name)
    opts = opts[:MAX_OPTIONS]
    if outflow:
        opts.append("PERSONAL")                        # -> drawings per entity policy
        opts.append("SUPPLIER_PAYMENT")                # -> follow-up: which supplier?
    opts.append("NOT_SURE")                            # stays parked, honestly
    return opts


def label(name):
    return {"PERSONAL": "Personal / drawings", "SUPPLIER_PAYMENT": "Supplier payment",
            "NOT_SURE": "Not sure — keep parked", "OTHER": "Something else (explain)"
            }.get(name, name.replace("_", " ").title())


def user_for(pepper, phone):
    """The role record for a sender, or None. Empty registry = founder mode (the
    question's recipient is implicitly the owner with no channel-side limit)."""
    users = pepper.cfg.evidence_users or []
    tail = str(phone or "")[-9:]
    for u in users:
        if str(u.get("phone", ""))[-9:] == tail:
            return u
    return None if users else {"role": "owner", "can_resolve": ["*"],
                               "materiality_limit": None, "phone": phone}


def authorize(pepper, phone, choice, amount):
    """(ok, reason). Strict when a role registry exists: unknown senders, choices
    outside the user's whitelist, and amounts above their limit are all refused —
    refused means ESCALATED, never silently posted."""
    u = user_for(pepper, phone)
    if u is None:
        return False, "sender_not_registered"
    allowed = u.get("can_resolve") or ["*"]
    if "*" not in allowed and choice not in allowed:
        return False, "outside_role_authority"
    limit = u.get("materiality_limit")
    if limit is not None and abs(float(amount)) > float(limit):
        return False, "above_materiality_limit"
    return True, u.get("role", "owner")


def resolver_action(pepper, choice):
    """Map an approved answer to the ONE deterministic action it is allowed to take.
    The channel can never reach the ledger any other way."""
    if choice == "PERSONAL":
        return ("resolve", pepper.cfg.personal_spend_account)
    if choice == "SUPPLIER_PAYMENT":
        return ("followup", "Which supplier? Reply with the name — it will be "
                            "recorded for the accountant to match the payable.")
    if choice in ("NOT_SURE", "OTHER"):
        return ("park", None)
    return ("resolve", choice)


def chain(pepper, event, **fields):
    rec = {"event": event}
    rec.update(fields)
    pepper.events_log.append(rec)
    return rec


# ---- the LLM at the conversation boundary (DeepSeek) ----------------------------
# Doctrine: the model may WORD the question and READ the answer; it may never
# CHOOSE the action. Facts are engine-written, options are engine-whitelisted, an
# interpreted answer always comes back as a YES-confirmation — the deterministic
# tap posts, the model never does.

# The prompts live HERE, in one place, and the shadow harness replays these exact
# builders — a candidate model must be judged on the question production asks, not on
# a paraphrase of it (the same lesson the IAS refiner's vendor context taught).
def question_prompt(item, known):
    """The amount and the date are deliberately NOT in this prompt. The engine already
    prints them above the sentence, and a model cannot leak back what it was never
    given — phi3:mini ignored "never state amounts or dates" and repeated both, which
    is what small models do with negative instructions. Withholding beats forbidding."""
    return ("You help a bookkeeper ask a business owner ONE short friendly question "
            "on WhatsApp. STRICT JSON only, key \"sentence\". No numbers, no emojis, "
            "no greetings, max 140 characters, and it must end with a question mark.",
            'A bank item we cannot classify: description "%s", our best guess: %s, '
            'counterparty known as: %s.\nReturn JSON: {"sentence": one helpful '
            'sentence asking what this was}' % (str(item.get("desc", ""))[:32],
                                                item.get("event", "unknown"), known))


# The promise the callsite made to the owner, enforced as CODE rather than trusted to
# a prompt — and shared with the shadow harness so a model is scored on exactly the
# rule production applies.
_EMOJI = __import__("re").compile("[\U0001F300-\U0001FAFF☀-➿]")


def compliant_sentence(text):
    """The added sentence must be a short, number-free question. Anything else is
    dropped and the owner gets the plain engine template."""
    import re as _re
    s = _re.sub(r"[\x00-\x1f\x7f]", "", str(text or "")).strip()
    if not s or len(s) > 140 or "?" not in s:
        return None
    if _re.search(r"\d", s) or _EMOJI.search(s):
        return None
    return s


def reply_prompt(question, text):
    return ("You map a business owner's reply to EXACTLY one allowed answer. STRICT "
            "JSON only. If the reply does not clearly match one allowed answer, use "
            "UNSURE. Never invent an answer outside the list.",
            'The owner was asked what a bank item was ("%s", %s).\nAllowed answers: '
            '%s\nOwner replied: "%s"\nReturn JSON: {"choice": one allowed answer or '
            '"UNSURE", "why": max 10 words}'
            % (str(question.get("bank_id", ""))[:10], question.get("amount", "?"),
               json.dumps(list(question.get("options", []))), str(text)[:300]))


def draft_question(pepper, item, fact_body):
    """One warm contextual sentence UNDER the engine's fact line. The facts are
    deterministic and cannot be hallucinated; the model only adds humanity. Any
    failure -> the plain template."""
    if pepper.client is None:
        return fact_body
    try:
        k = pepper.mind.resolve(item.get("desc", ""))
        known = (k["profile"].get("business_type", "") if k else "") or "unknown"
        lane = pepper.llm("question_word") if hasattr(pepper, "llm") else pepper.client
        system, user = question_prompt(item, known)
        out = lane.chat_json(system, user, 90)
        # key drift is normal for small models (phi3 answers "question"): read the
        # sentence wherever it landed, then hold it to the promise
        raw = out.get("sentence") or out.get("question") or out.get("text") or ""
        extra = compliant_sentence(raw)
        if extra:
            return fact_body + "\n" + extra
    except Exception:
        pass
    return fact_body


def interpret_reply(pepper, question, text):
    """Map free text INTO the question's whitelist — or UNSURE. The returned choice
    is only ever a CANDIDATE: the caller must route it through the confirmation
    flow; it can never post by itself. Returns (choice, why)."""
    if pepper.client is None:
        return "UNSURE", "no interpreter available"
    opts = list(question.get("options", []))
    try:
        lane = pepper.llm("reply_interpret") if hasattr(pepper, "llm") else pepper.client
        system, user = reply_prompt(question, text)
        out = lane.chat_json(system, user, 80)
        choice = str(out.get("choice", "UNSURE")).upper().replace(" ", "_")
        if choice not in opts:
            choice = "UNSURE"
        return choice, str(out.get("why", ""))[:120]
    except Exception:
        return "UNSURE", "interpreter unavailable"


