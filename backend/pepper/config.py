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
    "review_threshold": 500,
    "capitalisation_floor": 250,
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
                    semantic_shadow=dict(cfg["semantic_shadow"]),
                    llm_tasks=dict(cfg["llm_tasks"]),
                    llm_force_primary=bool(cfg["llm_force_primary"]),
                    own_accounts=[str(a) for a in cfg["own_accounts"]],
                    payout_providers=[str(p) for p in cfg["payout_providers"]],
                    policy=cfg["policy"])
