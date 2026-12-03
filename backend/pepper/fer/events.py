"""FER stage 2 — the event registry. Financial events as founder-editable files.

Each event the engine may reconstruct lives in `the_mind/events/<name>.md`, exactly like
IFRS principles: frontmatter carries the machine rule, the body carries the human why.
The founder CHOOSES the taxonomy by editing files (enable/disable, reorder priority,
change the posting accounts); the ENGINE validates them on load (`lint`) and refuses to
guess around a broken file — it disables it and reports.

    ---
    id: EV-TRANSFER
    name: INTERNAL_TRANSFER
    description: Money moved between two accounts owned by the same entity.
    rule: {"priority": 90, "enabled": true, "handler": "simple", "min_status": "CORROBORATED",
           "posting": {"outflow": ["Other own accounts", "Bank"],
                       "inflow":  ["Bank", "Other own accounts"]}}
    ---
    <why this event exists, what evidence proves it>

Handlers: simple (post the pair from the file) | purchase (the merchant ladder) |
settle (extinguish an open payable) | refund (credit the original function) |
suspense (park + ask). `min_status`: the evidence tier below which the event may NOT
post its own accounts and parks in Suspense instead.

Evidence tiers (audit-honest, no fake percentages):
    PROVEN        every required evidence atom present
    CORROBORATED  pattern + independent support (registry, history, rail)
    INFERRED      pattern only
    UNKNOWN       nothing earned — Suspense, and the engine asks
"""
import json
import os
import re
from dataclasses import dataclass, field

from .roles import ARCHETYPES

TIERS = ("UNKNOWN", "INFERRED", "CORROBORATED", "PROVEN")


def tier_rank(t):
    return TIERS.index(t) if t in TIERS else 0


@dataclass
class Event:
    id: str
    name: str
    description: str
    priority: int
    enabled: bool
    handler: str
    min_status: str
    posting: dict
    ask: str
    text: str
    path: str
    via: str = ""                  # "receivables": route the receipt THROUGH the control
    #: WHAT EVIDENCE THIS EVENT NEEDS, declared by the event rather than assumed by the
    #: identifier. `min_status` asks one question of every event — how many independent
    #: families? — and a bank charging its own customer can never answer it, because it
    #: has no counterparty and no payment rail to produce a second family with.
    #:
    #:   not_applicable   atom heads whose ABSENCE is meaningless here. A bank fee has no
    #:                    merchant; reporting that none was found capped the whole class
    #:                    at INFERRED for something that could never have existed.
    #:   excluded_rails   rails whose PRESENCE argues against the event. A bank does not
    #:                    charge you by Faster Payment — it debits the account — so
    #:                    `FPS DELOITTE LLP ADVISORY FEE` is not a bank charge however
    #:                    many times it says fee.
    #:   account_subtypes declared subtypes that CORROBORATE this event. Deliberately
    #:                    narrow: `current` is where all the money lives and
    #:                    corroborates nothing.
    #:   conflict_subtypes declared subtypes that CONTRADICT it (overdraft interest on a
    #:                    savings account). A subtype on neither list is NEUTRAL - "not
    #:                    typical" is not "impossible", and reading it so parked every
    #:                    credit-interest row on a current account.
    #:
    #: Absent, an event behaves exactly as it did before — no flag day, and a file that
    #: says nothing keeps the old contract.
    evidence: dict = field(default_factory=dict)
    # THE SCOPE VETO. Whether the cost classifier may run at all once this event is
    # established. Declared per event in the Mind rather than as a list in code, so the
    # reason travels with the rule that carries it.
    #
    #   NOT_COST    a balance-sheet move or income. The classifier must NEVER see it —
    #               a round-up sweep captioned "administrative" is a misstatement, and
    #               asking a model to pick a caption for it can only produce one.
    #   KNOWN_COST  a real cost whose caption the EVENT already determines (bank fees
    #               are finance costs; salary is IAS 19). Asking adds a chance of being
    #               wrong and no chance of being more right.
    #   COST        a genuine purchase. This is the classifier's actual job.
    #   ASK         the event cannot tell them apart (a payment to a person may be
    #               salary, a contractor or drawings). A human decides.
    # THE ARCHETYPE — the closed vocabulary this event belongs to (fer/roles.py
    # ARCHETYPES). It changes no behaviour: it is the label that makes twenty-seven
    # events legible as ten ideas on the setup screen, and the grouping the entity
    # chart binds under. An entity may rename the ACCOUNTS an event posts to; it may
    # never move an event to a different archetype, because that is accounting.
    archetype: str = ""
    cost_scope: str = "ASK"
    cost_scope_why: str = ""
    problems: list = field(default_factory=list)


_FM = re.compile(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", re.S)
_HANDLERS = ("simple", "purchase", "settle", "settle_receivable", "refund",
             "unapplied_receipt", "lease_expense", "suspense")


def _parse(content):
    m = _FM.match(content)
    if not m:
        return {}, content.strip()
    fields, body = {}, m.group(2).strip()
    for line in m.group(1).splitlines():
        if ":" in line:
            k, _, v = line.partition(":")
            fields[k.strip()] = v.strip()
    return fields, body


def load_events(directory):
    """Load every enabled event file, priority-ordered. Never raises on a bad file —
    the event is loaded disabled with its problems listed (lint shows them)."""
    out = []
    if not os.path.isdir(directory):
        return out
    for fn in sorted(os.listdir(directory)):
        if not fn.endswith(".md") or fn.upper() == "INDEX.MD":
            continue
        with open(os.path.join(directory, fn), encoding="utf-8") as fh:
            fields, body = _parse(fh.read())
        problems = []
        try:
            rule = json.loads(fields.get("rule", "{}"))
        except Exception as e:
            rule, problems = {}, ["unparseable rule JSON (%s)" % type(e).__name__]
        handler = rule.get("handler", "simple")
        if handler not in _HANDLERS:
            problems.append("unknown handler '%s'" % handler)
        min_status = rule.get("min_status", "CORROBORATED")
        if min_status not in TIERS:
            problems.append("unknown min_status '%s'" % min_status)
        via = rule.get("via", "")
        if via not in ("", "receivables"):
            problems.append("unknown via '%s'" % via)
        posting = rule.get("posting", {})
        if handler == "simple" and not (posting.get("outflow") or posting.get("inflow")):
            problems.append("simple handler without a posting pair")
        out.append(Event(
            id=fields.get("id", fn), name=fields.get("name", fn[:-3]).upper(),
            description=fields.get("description", ""),
            priority=int(rule.get("priority", 0)),
            enabled=bool(rule.get("enabled", True)) and not problems,
            handler=handler, min_status=min_status, posting=posting,
            ask=rule.get("ask", ""), text=body, via=via,
            evidence=(rule.get("evidence") or {}),
            archetype=str(rule.get("archetype", "")).upper(),
            cost_scope=str(rule.get("cost_scope", "ASK")).upper(),
            cost_scope_why=rule.get("cost_scope_why", ""),
            path=os.path.join(directory, fn), problems=problems))
    return sorted(out, key=lambda e: -e.priority)


def lint(events, coa):
    """Validate the founder's taxonomy against the books. Findings, never mutation."""
    findings = []
    seen = {}
    for e in events:
        for p in e.problems:
            findings.append("%s: %s" % (e.name, p))
        if e.priority in seen:
            findings.append("%s and %s share priority %d" % (e.name, seen[e.priority], e.priority))
        seen[e.priority] = e.name
        for pair in (e.posting or {}).values():
            for acct in (pair if isinstance(pair, list) else []):
                if acct not in coa and acct != "Suspense":
                    findings.append("%s posts to unknown account '%s'" % (e.name, acct))
    if not any(e.name == "UNKNOWN" and e.enabled for e in events):
        findings.append("no enabled UNKNOWN fallback event — reconstruction cannot abstain")

    # ---- THE SCOPE VETO, checked rather than assumed ----
    #
    # Today the veto is enforced STRUCTURALLY: only the `purchase` handler reaches
    # _handle_purchase, which is the only place cost_classifier runs, and
    # MERCHANT_PURCHASE is the only event carrying it. Nothing else can reach the
    # classifier even if it wanted to.
    #
    # That is a good property and an invisible one. It holds because of how the
    # dispatch happens to be written, so a future event given the purchase handler —
    # a plausible thing to do for a new kind of spend — would silently put a
    # balance-sheet move in front of a model that classifies P&L captions. The engine
    # would then caption a savings sweep "administrative" and nothing would object.
    #
    # So the structural fact is asserted here as an explicit rule. An event that the
    # Mind declares NOT_COST must never be routed to the classifier, and an event
    # whose caption the event itself determines has nothing to ask about either.
    for e in events:
        if e.handler == "purchase" and e.cost_scope in ("NOT_COST", "KNOWN_COST"):
            findings.append(
                "%s is declared %s but uses the `purchase` handler, which reaches the "
                "cost classifier — a %s must never be given an IAS 1 function (%s)"
                % (e.name, e.cost_scope, e.cost_scope.lower().replace("_", " "),
                   e.cost_scope_why or "no reason recorded"))
        # An archetype outside the closed vocabulary is a typo that would silently drop
        # the event out of its group on the setup screen — visible here instead.
        if e.archetype and e.archetype not in ARCHETYPES:
            findings.append("%s declares archetype %r, which is not in the closed "
                            "vocabulary" % (e.name, e.archetype))
        if e.enabled and e.name != "UNKNOWN" and not e.archetype:
            findings.append("%s declares no archetype — it cannot be grouped on the "
                            "setup screen, so nobody can bind its accounts" % e.name)
        if e.cost_scope not in ("COST", "KNOWN_COST", "NOT_COST", "ASK"):
            findings.append("%s declares an unknown cost_scope %r — it must be one of "
                            "COST / KNOWN_COST / NOT_COST / ASK" % (e.name, e.cost_scope))
        if e.cost_scope in ("NOT_COST", "KNOWN_COST") and not e.cost_scope_why:
            findings.append("%s vetoes the classifier without recording WHY — the reason "
                            "must travel with the rule" % e.name)
    return findings
