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

from . import reply_facts

RESERVED = ("PERSONAL", "SUPPLIER_PAYMENT", "NOT_SURE", "OTHER", "DIRECTOR_LOAN")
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
    else:
        # money in from the owner is lent OR invested - the two are a liability and
        # equity, and only the owner knows which (answer_loan registers the loan)
        opts.append("DIRECTOR_LOAN")
    opts.append("NOT_SURE")                            # stays parked, honestly
    return opts


def label(name):
    return {"PERSONAL": "Personal / drawings", "SUPPLIER_PAYMENT": "Supplier payment",
            "DIRECTOR_LOAN": "Director's loan (to be repaid)",
            "NOT_SURE": "Not sure — keep parked", "OTHER": "Something else (explain)"
            }.get(name, name.replace("_", " ").title())


def user_for(pepper, phone):
    """The role record for a sender, or None. Empty registry = founder mode (the
    question's recipient is implicitly the owner with no channel-side limit)."""
    # THE PEOPLE REGISTER FIRST (governance.access). Once a company has people set up, a
    # phone that belongs to nobody on it is nobody - the config list below is the older,
    # channel-only registry and answers only for books that have no people yet.
    access = getattr(pepper, "access", None)
    if access is not None and access.configured():
        u = access.user_by_phone(phone)
        if u is None:
            return None
        return {"id": u["id"], "name": u["name"], "phone": u.get("phone"),
                "role": u.get("role"), "materiality_limit": None,
                "can_resolve": ["*"] if access.can(u["id"], "answer") else ["-"]}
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
def askable(item):
    """(ok, reason). A question is only worth a human's attention if the item carries
    something they can RECOGNISE. Torn statement rows land a number in the description
    column, and "Pepper found -375.00 on 2015-03-09 / \"41\" / What was this?" is a
    question nobody can answer — it burns the owner's goodwill and teaches them to
    ignore Pepper. Those items need repair or enrichment, not a WhatsApp."""
    desc = str((item or {}).get("desc") or "").strip()
    if not desc:
        return False, "no_description"
    if sum(c.isalpha() for c in desc) < 2:             # "BP" is a merchant; "41" is not
        return False, "description_not_identifying"
    return True, "ok"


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


def compliant_sentence(text, desc=None):
    """The added sentence must be a short question that invents nothing.

    On numbers: a blanket no-digits rule was too blunt. The prompt does not contain
    the amount or the date, so the model CANNOT leak them — the only numbers it can
    produce are ones it read in the description ("LOYD 802 OXFORD ST", "PAYPAL CODE
    3241") or ones it made up. Naming the merchant is exactly what makes the question
    useful to a human, so the rule is now: every digit-run must appear in the
    description. Invention is still refused; faithful quoting is not."""
    import re as _re
    s = _re.sub(r"[\x00-\x1f\x7f]", "", str(text or "")).strip()
    if not s or len(s) > 140 or "?" not in s:
        return None
    if _EMOJI.search(s):
        return None
    runs = _re.findall(r"\d+", s)
    if runs:
        d = str(desc or "")
        if not all(r in d for r in runs):
            return None                                # a number it was never given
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
        # key drift is normal for small models — phi3 answers "question", qwen returns
        # the bare sentence with no envelope at all. Take the payload wherever it
        # landed: compliant_sentence() is the guarantee, not the JSON wrapper.
        raw = (out.get("sentence") or out.get("question") or out.get("text")
               or out.get("_raw") or "")
        extra = compliant_sentence(raw, item.get("desc"))
        if extra:
            return fact_body + "\n" + extra
    except Exception:
        pass
    return fact_body


def interpret_reply(pepper, question, text):
    """Map free text INTO the question's whitelist — or UNSURE. The returned choice
    is only ever a CANDIDATE: the caller must route it through the confirmation
    flow; it can never post by itself. Returns (choice, why).

    THE MODEL NO LONGER NAMES THE EVENT. It used to: the old prompt asked for
    {"choice": one allowed answer}, so a language model picked the accounting answer
    straight off the whitelist and the deterministic table was not consulted at all.
    reply_facts exists precisely to end that — the clerk writes four FACTS and
    to_event() maps them. Same signature, same candidate-only contract, but the
    decision now belongs to a table that cannot hallucinate.

    A TRANSPORT FAILURE IS NOT A DECLINE. The old body returned a bare "UNSURE" from
    its except clause, which is indistinguishable from the clerk honestly not knowing —
    so a dead endpoint read as a careful reader, and every reply silently became UNSURE
    with nobody the wiser. The harness had the identical bug and it manufactured a
    44-point regression out of a stopped service. The `why` now says which happened.
    """
    if pepper.client is None:
        return "UNSURE", "no interpreter available"
    opts = list(question.get("options", []))
    direction = question.get("direction") or (
        "inflow" if any(o in opts for o in ("OWNER_CONTRIBUTION", "REVENUE_PAYOUT",
                                            "CASH_DEPOSIT", "FEE_REVERSAL"))
        else "outflow")
    item = {"amount": question.get("amount", "?"),
            "desc": question.get("desc") or question.get("bank_id", "")}
    try:
        lane = pepper.llm("reply_interpret") if hasattr(pepper, "llm") else pepper.client
        system, user = reply_facts.prompt(item, text, direction)
        out = lane.chat_json(system, user, 80)
    except Exception as exc:
        return "UNSURE", "INTERPRETER UNAVAILABLE (%s) — not the owner's answer" % (
            type(exc).__name__,)
    facts = reply_facts.clean(out if isinstance(out, dict) else {})
    choice, why = reply_facts.to_event(facts, direction, options=opts)
    return (choice or "UNSURE"), str(why or "")[:120]




# ---------------------------------------------------------------------------
# FREE TEXT -> A TARGET THE ENGINE ALREADY DECLARES
# ---------------------------------------------------------------------------
#
# `build_options` offers eight events and `resolve_suspense` accepts fifty-three accounts
# and twenty-eight events. The two halves were built to different specs, so a founder who
# typed "lease" — a perfectly clear answer — got `unknown event or account: lease` and the
# item stayed parked. The whitelist was not too small in the engine; it was too small in
# the one place a person could see it.
#
# WHAT THIS DOES NOT DO. It does not let a model invent an account. The answer space is
# the engine's OWN vocabulary, read from the live registry and chart at call time, and
# anything outside it is refused exactly as before. That is the difference between
# flexibility and a 7B model minting captions nobody chose: the person may type anything,
# the ENGINE still only accepts what it declares.
#
# WHY THE FACTS CLERK STILL GOES FIRST. It is licensed, measured at 88.9%, and it answers
# a different question — who was on the other side. "Moved it to my savings" is an
# INTERNAL_TRANSFER by a deterministic table, and no account-picker should be allowed to
# have an opinion about that. Only replies the facts clerk cannot settle reach the lane
# below.
#
# RESIDENCY. reply_interpret is a SENSITIVE lane: it stays on the local model, because a
# suspense narrative and an owner's reply both routinely carry a person's name. If the
# local model is down this raises rather than falling back to the primary, and the caller
# leaves the item parked — see switchboard.SENSITIVE.

ACCOUNT_SYSTEM = (
    "You are a bookkeeper's assistant. A business owner was asked what one line on their\n"
    "bank statement was, and replied in their own words. Your ONLY job is to say which\n"
    "account from the list below they meant.\n"
    "\n"
    "RULES\n"
    "1. You may ONLY answer with an account copied EXACTLY from the list. Never invent a\n"
    "   name, never adjust the wording, never abbreviate.\n"
    "2. If the reply does not clearly point at one account on the list, answer null. A\n"
    "   wrong account is far worse than no answer: the item stays parked and a person is\n"
    "   asked again, which costs a minute. A wrong caption goes into the books.\n"
    "3. Judge only what the reply SAYS. Do not infer from the amount or the date.\n"
    "4. Where the reply names a kind of cost the list covers under a broader caption,\n"
    "   that caption is the answer.\n"
    "\n"
    "Reply with JSON only: {\"account\": \"<exact name from the list>\" or null,\n"
    "\"why\": \"<up to 12 words quoting what in the reply decided it>\"}"
)


def answer_space(pepper):
    """-> (event names, account names) the engine will actually accept RIGHT NOW.

    Read from the live registry and chart rather than listed here, so a new account or a
    disabled event changes what is offered without anybody remembering to edit this
    file. That drift is what produced the bug this function exists to fix."""
    from ..orchestrator.pipeline import COA
    events = sorted(e.name for e in getattr(pepper, "registry", []) if e.enabled)
    return events, sorted(COA)


def interpretable_accounts(pepper):
    """The accounts a REPLY may reach: income and expense only.

    THE FIRST VERSION OFFERED ALL FIFTY-THREE AND IT WAS WRONG WITHIN ONE ANSWER.

    Asked about `DD MANCHESTER NQ OFFICE LEASE`, the owner said "lease" — a true and
    useful thing to say — and the model answered `Lease liabilities (non-current)`. The
    posting balanced, and it put a LIABILITY 8,633.89 INTO DEBIT and broke
    `leases: Lease liabilities == subledger`, because it paid down a lease liability that
    had never been recognised. Precisely the Tax payable defect, manufactured live.

    The word "lease" cannot settle what it was asked to settle. Under IFRS 16 that direct
    debit is either a capitalised lease (Dr liability + Dr finance cost, and only if a
    right-of-use asset exists) or the 16.5 short-term exemption (Dr Short-term lease
    expense). Nothing in the reply decides between them — it is the engine's question,
    exactly as `reply_facts` puts it: could a careful person who knows NO accounting
    answer this from the words alone? For a caption, yes. For a balance-sheet position,
    no.

    So a reply may choose a CAPTION and may never assert a POSITION. Assets, liabilities
    and equity all say something already exists — a lease recognised, a payable opened, an
    asset capitalised — and each has its own recognition path that a one-word answer must
    not go round. Derived from COA, which already maps every account to its kind, so a new
    account is restricted or offered by what it IS and nobody maintains a second list —
    two lists that must agree being the failure this codebase keeps producing."""
    from ..orchestrator.pipeline import COA
    return sorted(a for a, kind in COA.items() if kind in ("income", "expense"))


def _literal(text, events, accounts):
    """What they typed, if it is already a target. Case- and space-insensitive, because
    `resolve_suspense` matches accounts EXACTLY and no person types
    'Short-term lease expense' with the hyphen in the right place."""
    want = " ".join(str(text or "").split()).lower()
    if not want:
        return None
    for name in events:
        if want == name.lower() or want == name.replace("_", " ").lower():
            return name
    for name in accounts:
        if want == name.lower():
            return name
    return None


def interpret_account(pepper, item, text, accounts):
    """The owner's words -> one account from `accounts`, or (None, why).

    Raises on transport failure. A dead interpreter must not read as 'no match': that is
    the absence-looks-like-success bug this project keeps finding, and here it would park
    an item the owner had actually answered."""
    lane = pepper.llm("reply_interpret") if hasattr(pepper, "llm") else pepper.client
    if lane is None:
        return None, "no interpreter available"
    listing = "\n".join("  " + a for a in accounts)
    user = ("THE LINE: %s, amount %s\nTHE OWNER'S REPLY: %s\n\nTHE LIST:\n%s"
            % (str(item.get("desc") or "")[:120], item.get("amount", "?"),
               str(text or "")[:300], listing))
    out = lane.chat_json(ACCOUNT_SYSTEM, user, 120)
    if not isinstance(out, dict):
        return None, "interpreter returned no object"
    name = out.get("account")
    why = str(out.get("why") or "")[:120]
    if not name:
        return None, why or "the reply did not name an account"
    # THE MODEL DOES NOT GET THE LAST WORD. It was asked to copy a name from a list; if
    # what came back is not on that list it is an invention, and an invented caption is
    # exactly what the closed vocabulary exists to stop.
    exact = next((a for a in accounts if a.lower() == str(name).strip().lower()), None)
    if exact is None:
        return None, "interpreter answered %r, which is not an account" % str(name)[:40]
    return exact, why


def resolve_answer(pepper, item, text):
    """Free text -> {target, why, how} the engine will accept, or target None.

    THREE READINGS, cheapest and most certain first:

        literal   what they typed IS a target already
        facts     the licensed clerk: who was on the other side -> an event
        account   the local lane above: which caption did they name

    Nothing confident means target None and the item stays parked, which is the honest
    outcome and the one this system is built to prefer over a guess."""
    events, accounts = answer_space(pepper)
    typed = str(text or "").strip()
    if not typed:
        return {"target": None, "why": "no answer given", "how": "empty"}

    hit = _literal(typed, events, accounts)
    if hit:
        return {"target": hit, "why": "named directly", "how": "literal"}

    if typed.upper() in RESERVED:
        return {"target": typed.upper(), "why": "a reserved answer", "how": "literal"}

    direction = "outflow" if str(item.get("amount", "")).startswith("-") else "inflow"
    question = {"desc": item.get("desc"), "amount": item.get("amount"),
                "direction": direction, "options": events}
    choice, why = interpret_reply(pepper, question, typed)
    if choice and choice != "UNSURE":
        return {"target": choice, "why": why, "how": "facts"}
    # A TRANSPORT FAILURE IS NOT A DECLINE, and interpret_reply says which it was.
    if "INTERPRETER UNAVAILABLE" in str(why):
        raise ConnectionError(why)

    # CAPTIONS ONLY — see interpretable_accounts. A reply may say what KIND of cost this
    # was; it may not assert that a lease, a payable or an asset already exists.
    acct, why2 = interpret_account(pepper, item, typed, interpretable_accounts(pepper))
    if acct == "Short-term lease expense":
        # A LEASE IS THE ONE CAPTION THAT IS NOT A CAPTION DECISION.
        #
        # Everything else in the interpretable set is settled by what kind of cost it is.
        # A lease is settled by IFRS 16.5 — its TERM and whether it is low value — and
        # expensing it straight to the P&L is a conclusion, not a default. An office lease
        # at 8,633.89 a month is plainly not a short-term exemption, and booking it as one
        # keeps a right-of-use asset and a lease liability off the balance sheet entirely.
        #
        # So the reply is believed about WHAT it is and asked about the two facts that
        # decide the treatment. `recognise_lease` then applies 16.5 itself: exempt leases
        # expense straight-line WITH the election recorded, and everything else raises the
        # asset and the liability. The person supplies facts; the engine does the standard.
        return {"target": None, "how": "needs_lease_terms", "why": why2,
                "ask": {"question": "How long is the lease, and what rate does the "
                                    "agreement state? (leave the rate blank and the "
                                    "incremental borrowing rate is used, and said so)",
                        "payment": str(item.get("amount", "")).lstrip("-"),
                        "lessor": str(item.get("desc") or "")[:60],
                        "needs": ["months", "annual_rate (optional)"]}}
    if acct:
        return {"target": acct, "why": why2, "how": "account"}
    return {"target": None, "how": "unresolved",
            "why": why2 or why or "nothing in the reply named an event or an account"}
