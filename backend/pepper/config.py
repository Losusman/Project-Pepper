"""Configuration — IMPLEMENTED (was skeleton). Per-tenant settings, zero dependencies.

Everything that was hardcoded in the pipeline (entity profile, asset lives, the review
threshold, policy elections, functional currency) now loads from `pepper.config.json`
at the project root, falling back to sensible defaults. Policy elections feed the
cognitive kernel's `Policy` (same facts + same standard can measure differently by
election — IAS 40 fair-value vs cost, IAS 16 cost vs revaluation).
"""
import json
import os
from dataclasses import dataclass, field
from decimal import Decimal

CONFIG_FILE = "pepper.config.json"

_DEFAULTS = {
    "entity": ("ABC Company, an AI/SaaS startup delivering software online as "
               "subscriptions; no physical inventory."),
    "functional_currency": "GBP",
    "ppe_life_months": 36,
    "intangible_life_months": 36,         # default finite life for amortisation (38.97)
    # THE FRAMEWORK THE BOOKS FOLLOW (founder, 2026-09-29: SMEs only). "ifrs_for_smes" or
    # "full_ifrs". It decides, among other things, whether an intangible may have an
    # indefinite life: under IFRS for SMEs every intangible is amortised (18.19), and when
    # its useful life cannot be established reliably the life is management's best
    # estimate, NOT EXCEEDING TEN YEARS (18.20). Full IFRS keeps IAS 38.107.
    "framework": "ifrs_for_smes",
    # THE REPORTING PERIOD (founder, 2026-10-01). IAS 21.23 / SMEs 30.9 measure foreign
    # monetary items "at the end of each REPORTING period" - the financial year end, plus
    # any interim period the company actually reports (IAS 34). A monthly close is
    # internal: foreign balances stay at their transaction rates until a reporting date.
    "financial_year_end": "12-31",          # MM-DD
    "interim_reporting": "none",            # none | half_yearly | quarterly
    "unreliable_life_months": 120,        # best estimate when a life is not reliable
    # declared here so a company's settings file can actually set them - the loader
    # only reads keys that appear in this table
    "agency_products": [],
    "significant_part_pct": 0.10,
    "review_threshold": 500,
    "capitalisation_floor": 250,
    # HOW LEASES ARE ACCOUNTED FOR (founder, 2026-09-29). "sme_expense": IFRS for SMEs
    # Section 20 - operating lease payments are an expense as they fall due (20.15).
    # "ifrs16": full IFRS 16 - right-of-use asset and lease liability (the engine for it
    # is built and kept; it is switched off for the entry product, not deleted).
    "lease_model": "sme_expense",
    # WHEN AN ISSUED INVOICE BECOMES REVENUE (founder, 2026-09-29). "on_settlement": when
    # the customer pays - the invoice is a register entry until then. "on_issue": the
    # accrual treatment IFRS for SMEs requires (2.36, 23) - Dr receivables on issue.
    # founder, 2026-10-01: invoices are ACCRUAL - issued -> receivable -> payment clears
    # it (IFRS for SMEs 23). Supersedes the 29 Sep "on_settlement" choice.
    "invoice_revenue": "on_issue",
    "base_url": "",                       # deployed origin, e.g. https://app.pepper.uk
    "stripe_client_id": "",               # Connect platform id (ca_...) — public, not a secret
    "paypal_env": "live",                 # or "sandbox" for PayPal developer testing
    "inbound_email_domain": "",           # e.g. in.pepper.app (MX -> inbound provider)
    "own_domains": [],                    # sender domains that mean OUR outbound invoices
    "whatsapp_phone_number_id": "",       # Meta Cloud API sender id
    "whatsapp_recipient": "",             # the owner's phone (suspense questions go here)
    "whatsapp_verify_token": "",          # webhook GET-verification token (you invent it)
    "whatsapp_escalation_recipient": "",  # accountant/admin phone for refused answers
    "personal_spend_account": "Owner's drawings",   # PERSONAL answers post here (policy)
    "evidence_users": [],                 # [{phone, role, can_resolve[], materiality_limit}]
                                          # empty = founder mode (recipient-match only)
    "llm": {"provider": "deepseek"},      # or openai-compatible {base_url, model, ...}
    "llm_shadow": {},
    # Models available for OFFLINE shadow scoring ONLY. The Switchboard cannot
    # reach these: a candidate earns a lane by being SCORED, never by being
    # reachable. Promotion is a separate, deliberate config change.
    "llm_candidates": {},
    # {task: candidate-name} — route ONE task to a better REMOTE model. Changes WHICH
    # third party sees the payload, never WHETHER one does. Sits under Gate 3.
    "llm_task_models": {},                 # {name: block} — offline scoring only
    # THE REPORTING ASSISTANT'S MODEL (assistant/planner.py). It plans read-only queries
    # and explains their results; it is sent totals and business names, never person
    # names and never record ids. {} = the defaults in planner.DEFAULT_MODELS.
    "assistant": {},
    # A candidate EMBEDDER that runs alongside the active one and is only LOGGED.
    # {"model": "mxbai-embed-large", "base_url": "http://127.0.0.1:11434/v1"}
    "semantic_shadow": {},
    "llm_tasks": {},                      # {task: "local"} — honored ONLY with shadow evidence
    "llm_force_primary": False,           # kill switch: everything to the primary brain
    "payout_to_clearing": False,          # batch payouts PARK in Processor clearing even
                                          # before itemization (Stripe-connected tenants)
    "revenue_guarantee_days": 0,          # money-back window: >0 defers revenue until
    "own_accounts": ["savings pot", "vault", "reserve"],   # the obligation is finished
    "payout_providers": ["stripe"],                        # declared once, proven forever
    "legal_name": "",
    "trading_names": [],
    "policy": {"ias16_model": "cost", "ias40_model": "fair_value", "inventory": "FIFO"},
    # DOES THIS BUSINESS CARRY STOCK AT ALL? Declared, and declared FALSE by default,
    # because IAS 2 turns on what goods are FOR and nothing in a bank feed says. Left to
    # infer it from the vendor, the engine read "Dell sells hardware" as "we hold stock"
    # and put servers a SaaS company installs and runs into Inventory. A business that
    # trades goods sets this true; every other one can never acquire a stock balance it
    # has no way to count. `policy.inventory` above is the COST FORMULA and only matters
    # once this is true.
    "holds_inventory": False,
}


@dataclass
class Settings:
    entity: str = _DEFAULTS["entity"]
    # THE NAME ON THE BANK STATEMENT, from onboarding — not the description above.
    #
    # `entity` is prose for the cost classifier ("an AI/SaaS startup delivering..."). It
    # is not what a bank writes. A real feed renders an own-account movement as
    # "TRANSFER TO ACCOUNT 12345678 CAPSTON CONSULTING COMPANY" — the counterparty on the
    # transfer is the CLIENT'S OWN LEGAL NAME. That is the strongest own-account evidence
    # there is, and nothing in the system knew the name to match it against.
    legal_name: str = ""
    trading_names: tuple = ()
    functional_currency: str = "GBP"
    ppe_life_months: int = 36
    intangible_life_months: int = 36
    review_threshold: Decimal = Decimal("500")
    lease_model: str = "sme_expense"                 # see DEFAULTS["lease_model"]
    invoice_revenue: str = "on_settlement"           # see DEFAULTS["invoice_revenue"]
    # DOES THIS BUSINESS CARRY STOCK? It was in the defaults and read by the engine as
    # getattr(cfg, "holds_inventory", False) - and never loaded into Settings, so the
    # getattr ALWAYS answered False and the IAS 2 purchase path could not be reached by
    # any company, whatever its settings file said.
    holds_inventory: bool = False
    # IFRS 15.B34-B38: product lines sold as AGENT, when the owner declares them. Empty
    # means "not declared" - orchestrator/agency.py then learns them from the principals'
    # statements, or asks.
    agency_products: tuple = ()
    # IAS 16.12 / 16.43: a part fitted to an existing asset is a SMALL part - day-to-day
    # servicing, expensed - unless its cost is significant in relation to the cost of the
    # asset it is fitted to. The share that counts as significant is a policy, declared.
    significant_part_pct: float = 0.10
    framework: str = "ifrs_for_smes"                 # see DEFAULTS["framework"]
    financial_year_end: str = "12-31"                # see DEFAULTS["financial_year_end"]
    interim_reporting: str = "none"
    unreliable_life_months: int = 120
    capitalisation_floor: Decimal = Decimal("250")   # below this: expense (IAS 8.8 —
    revenue_guarantee_days: int = 0
    payout_to_clearing: bool = False
    base_url: str = ""
    stripe_client_id: str = ""
    paypal_env: str = "live"
    inbound_email_domain: str = ""
    own_domains: list = field(default_factory=list)
    whatsapp_phone_number_id: str = ""
    whatsapp_recipient: str = ""
    whatsapp_verify_token: str = ""
    whatsapp_escalation_recipient: str = ""
    personal_spend_account: str = "Owner's drawings"
    evidence_users: list = field(default_factory=list)
    llm: dict = field(default_factory=lambda: {"provider": "deepseek"})
    llm_shadow: dict = field(default_factory=dict)
    llm_candidates: dict = field(default_factory=dict)
    llm_task_models: dict = field(default_factory=dict)
    assistant: dict = field(default_factory=dict)
    semantic_shadow: dict = field(default_factory=dict)
    llm_tasks: dict = field(default_factory=dict)
    llm_force_primary: bool = False
    own_accounts: list = field(default_factory=lambda: list(_DEFAULTS["own_accounts"]))
    payout_providers: list = field(default_factory=lambda: list(_DEFAULTS["payout_providers"]))
    policy: dict = field(default_factory=lambda: dict(_DEFAULTS["policy"]))  # immaterial)


def load(root):
    cfg = dict(_DEFAULTS)
    path = os.path.join(root, CONFIG_FILE)
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            user = json.load(fh)
        policy = {**cfg["policy"], **user.get("policy", {})}
        cfg.update({k: v for k, v in user.items() if k in cfg})
        cfg["policy"] = policy
    return Settings(entity=str(cfg["entity"]),
                    legal_name=str(cfg.get("legal_name", "") or ""),
                    trading_names=tuple(cfg.get("trading_names", ()) or ()),
                    functional_currency=str(cfg["functional_currency"]),
                    ppe_life_months=int(cfg["ppe_life_months"]),
                    intangible_life_months=int(cfg["intangible_life_months"]),
                    review_threshold=Decimal(str(cfg["review_threshold"])),
                    capitalisation_floor=Decimal(str(cfg["capitalisation_floor"])),
                    holds_inventory=bool(cfg.get("holds_inventory", False)),
                    agency_products=tuple(cfg.get("agency_products") or ()),
                    significant_part_pct=float(cfg.get("significant_part_pct", 0.10)),
                    framework=str(cfg.get("framework") or "ifrs_for_smes"),
                    financial_year_end=str(cfg.get("financial_year_end") or "12-31"),
                    interim_reporting=str(cfg.get("interim_reporting") or "none"),
                    unreliable_life_months=int(cfg.get("unreliable_life_months") or 120),
                    lease_model=str(cfg.get("lease_model") or "sme_expense"),
                    invoice_revenue=str(cfg.get("invoice_revenue") or "on_settlement"),
                    revenue_guarantee_days=int(cfg["revenue_guarantee_days"]),
                    payout_to_clearing=bool(cfg["payout_to_clearing"]),
                    base_url=str(cfg["base_url"]),
                    stripe_client_id=str(cfg["stripe_client_id"]),
                    paypal_env=str(cfg["paypal_env"]),
                    inbound_email_domain=str(cfg["inbound_email_domain"]),
                    own_domains=[str(d) for d in cfg["own_domains"]],
                    whatsapp_phone_number_id=str(cfg["whatsapp_phone_number_id"]),
                    whatsapp_recipient=str(cfg["whatsapp_recipient"]),
                    whatsapp_verify_token=str(cfg["whatsapp_verify_token"]),
                    whatsapp_escalation_recipient=str(cfg["whatsapp_escalation_recipient"]),
                    personal_spend_account=str(cfg["personal_spend_account"]),
                    evidence_users=[dict(u) for u in cfg["evidence_users"]],
                    llm=dict(cfg["llm"]), llm_shadow=dict(cfg["llm_shadow"]),
                    llm_candidates=dict(cfg["llm_candidates"]),
                    llm_task_models=dict(cfg["llm_task_models"]),
                    assistant=dict(cfg.get("assistant") or {}),
                    semantic_shadow=dict(cfg["semantic_shadow"]),
                    llm_tasks=dict(cfg["llm_tasks"]),
                    llm_force_primary=bool(cfg["llm_force_primary"]),
                    own_accounts=[str(a) for a in cfg["own_accounts"]],
                    payout_providers=[str(p) for p in cfg["payout_providers"]],
                    policy=cfg["policy"])


# ---------------------------------------------------------------- consistency
import re as _re

# "no physical inventory", "carries no housing stock", "does not hold stock",
# "never holds inventory" - a sentence that DENIES stock
_STOCK_DENIED = _re.compile(
    r"\bno\b[^.;]{0,40}\b(stock|inventory)\b"
    r"|\b(not|never|n't)\b[^.;]{0,30}\b(hold|holds|held|carr\w*|keep\w*)\b[^.;]{0,25}"
    r"\b(stock|inventory)\b", _re.I)
# a sentence that ASSERTS goods are held: stock levels, ships from stock, held at a
# warehouse, inventory held or written off
_STOCK_HELD = _re.compile(
    r"\b(stock levels?|from stock|in stock|holds? (its |our |the )?(own )?(stock|inventory)|"
    r"inventory (is |are )?(held|counted|written)|held (at|in) (a |an |the )?"
    r"[\w\- ]{0,30}warehouse|writes? off [\w ]{0,30}units|finished goods)\b", _re.I)


# "The functional currency is the US dollar" - the company NAMING its own currency.
_CCY_WORDS = {"USD": r"us dollars?|u\.s\. dollars?|dollars?|usd",
              "GBP": r"sterling|pounds? sterling|pounds?|gbp",
              "EUR": r"euros?|eur"}
_FUNCTIONAL_SAID = _re.compile(
    r"functional currency\s*(?:is\b|=|:)\s*(?:the\s+)?(" + "|".join(_CCY_WORDS.values()) + r")\b",
    _re.I)


def _said_currency(text):
    m = _FUNCTIONAL_SAID.search(text or "")
    if not m:
        return ""
    said = m.group(1).lower()
    for code, words in _CCY_WORDS.items():
        if _re.fullmatch(words, said, _re.I):
            return code
    return ""


def is_reporting_date(settings, day):
    """Is `day` the end of a REPORTING period - the financial year end, or an interim
    period end the company declares? A month-end that is neither is an internal close."""
    import calendar
    d = str(day or "")[:10]
    if len(d) < 10:
        return False
    y, m, dd = int(d[:4]), int(d[5:7]), int(d[8:10])
    if dd != calendar.monthrange(y, m)[1]:
        return False                                  # not a month-end at all
    fye = str(getattr(settings, "financial_year_end", "12-31") or "12-31")
    fm = int(fye[:2])
    step = {"quarterly": 3, "half_yearly": 6}.get(
        str(getattr(settings, "interim_reporting", "none") or "none").lower(), 12)
    return (m - fm) % step == 0


#: IFRS for SMEs 18.20 - the ceiling on a life that cannot be established reliably
SME_MAX_UNRELIABLE_LIFE_MONTHS = 120


def intangible_life(settings, months=None, indefinite=False):
    """(months to amortise over - 0 means NOT amortised, basis) for an intangible.

    ONE RULE FOR EVERY INTANGIBLE, whichever path recognised it.

      a life established reliably (a register, a contract term, a project schedule)
          -> that life, as stated (IAS 38.97 / SMEs 18.21)
      indefinite, or no reliable life:
          IFRS for SMEs  -> every intangible has a finite life (18.19); management's best
                            estimate, never more than ten years (18.20)
          full IFRS      -> indefinite: NOT amortised, impairment-tested (IAS 38.107-108);
                            unknown: the entity's default finite life (38.97)

    The exchange memberships at International Brokers were left unamortised under 38.107
    while the books are kept under IFRS for SMEs, which does not allow it."""
    sme = str(getattr(settings, "framework", "ifrs_for_smes") or "").lower() != "full_ifrs"
    if months and not indefinite:
        return int(months), "useful life stated (IAS 38.97 / IFRS for SMEs 18.21)"
    if indefinite and not sme:
        return 0, "IAS 38.107 - indefinite useful life: not amortised, tested for impairment"
    # no reliable life of its own: the entity's best estimate - its declared estimate for
    # an indefinite-type right, its default finite life otherwise - capped under SMEs
    est = int((getattr(settings, "unreliable_life_months", 0) if indefinite
               else getattr(settings, "intangible_life_months", 0)) or 36)
    if not sme:
        return est, "IAS 38.97 - the entity's default finite life"
    life = min(est, SME_MAX_UNRELIABLE_LIFE_MONTHS)
    return life, ("IFRS for SMEs 18.19-18.20 - %s; amortised over management's best "
                  "estimate of %d months, not exceeding ten years"
                  % ("an indefinite life is not permitted" if indefinite
                     else "useful life not reliably established", life))


def stock_sentences(text):
    """(denials, assertions) of held stock in a company's own words, sentence by sentence,
    negation first."""
    denies, asserts = [], []
    for s in _re.split(r"(?<=[.;])\s+", str(text or "")):
        if _STOCK_DENIED.search(s):
            denies.append(s.strip())
        elif _STOCK_HELD.search(s):
            asserts.append(s.strip())
    return denies, asserts


def consistency(settings):
    """Contradictions between what a company SAYS about itself and what it DECLARES.

    `holds_inventory` is a declaration; the entity description is the company's own
    words. When they disagree the engine cannot know which is right, and running anyway
    is how a hardware company that holds stock was booked as a SaaS company with none.
    -> [problem]; empty when consistent. Sentence by sentence, negation first, so
    "carries no housing stock" is a denial, not a claim."""
    text = str(getattr(settings, "entity", "") or "")
    held = bool(getattr(settings, "holds_inventory", False))
    denies, asserts = stock_sentences(text)
    out = []
    if held and denies:
        out.append("declared to hold stock, but the description says: %r" % denies[0][:160])
    if not held and asserts:
        out.append("declared to hold NO stock, but the description says: %r"
                   % asserts[0][:160])
    # IAS 21.9 / s30.3: the functional currency is a FACT about the company, and it
    # decides every number in the books. A company that says "our functional currency is
    # the US dollar" running with sterling books is the Pocket Pro mistake in another
    # form - so it stops the run instead of translating every row the wrong way round.
    said = _said_currency(text)
    fc = str(getattr(settings, "functional_currency", "") or "GBP").upper()
    if said and said != fc:
        out.append("functional currency set to %s, but the description says it is %s"
                   % (fc, said))
    return out
