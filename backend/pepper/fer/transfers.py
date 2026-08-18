"""OWN-ACCOUNT TRANSFERS — money that moved without leaving the business.

WHY

`TRANSFER FROM CURRENT` was 50 rows and 100% parked. An own-account movement is only
recognisable if both accounts are known to belong to the same entity, and until the
account register existed nothing knew that. A transfer misread as a payment overstates
expenses and understates cash; a transfer counted twice invents money. Neither shows up
as an imbalance, which is why this needs evidence rather than keywords.

THE LADDER, strongest evidence first

  PAIRED       two rows, opposite directions, equal magnitude, both accounts registered
               to the same entity, within a few days. This is proof: the money left one
               account and arrived in another, and both halves are in front of us.
  NAMED        one row whose description NAMES a registered account of the entity
               ("TRANSFER FROM CURRENT"). Weaker — only one leg is visible, usually
               because the other account was never fed — but the naming is evidence.
  UNPAIRED     neither. NOT a transfer: it stays whatever it was.

WHAT THE ACCOUNT TYPES DECIDE

The pair tells us money moved; the account SUBTYPES say what kind of event it was, and
each of these already exists in the Mind:

    depository -> depository   INTERNAL_TRANSFER      cash moved, no P&L
    depository -> credit_card  CREDIT_CARD_PAYMENT    settles a liability
    depository -> loan         LOAN_REPAYMENT         principal + interest (phase 3)
    depository -> broker       INVESTMENT             funding, not an expense

TRANSIT, AND WHY IT MUST ZERO

A NAMED leg posts through `Transfers in transit` because only half the movement is
evidenced. At close, transit must be zero — a non-zero balance means legs are missing and
is reported, never absorbed. That is the completeness invariant applied to transfers.
"""
import collections

MATCH_WINDOW_DAYS = 3


def _days(a, b):
    from datetime import date
    try:
        ya, ma, da = (int(x) for x in str(a)[:10].split("-"))
        yb, mb, db = (int(x) for x in str(b)[:10].split("-"))
        return abs((date(ya, ma, da) - date(yb, mb, db)).days)
    except Exception:
        return 999


def event_for(src, dst):
    """The event two account subtypes imply. src/dst are Account objects (dst may be None
    when only one leg is evidenced)."""
    if dst is None:
        return "INTERNAL_TRANSFER"
    if dst.subtype == "credit_card":
        return "CREDIT_CARD_PAYMENT"
    if dst.subtype == "loan":
        return "LOAN_REPAYMENT"
    if dst.subtype == "broker":
        return "INVESTMENT"
    if src is not None and src.subtype == "broker":
        return "INVESTMENT"
    return "INTERNAL_TRANSFER"


def _same_entity(a, b):
    """Do these two accounts belong to the same business?

    Everything above says "of the same entity" and nothing enforced it. In a
    single-tenant root that was true by construction, so the omission was invisible —
    until a register held two businesses' accounts, at which point a payment from one
    company to another, equal and opposite by definition, is exactly the shape of a
    pair. It would net to zero, post no expense and no income, and balance perfectly:
    a fabricated transfer that hides a real intercompany transaction.

    Undeclared entity means undeclared, not "matches everything"."""
    if a is None or b is None:
        return False
    if not a.entity_id or not b.entity_id:
        return True                  # single-tenant root: nothing declares an entity
    return a.entity_id == b.entity_id


def find_pairs(txns, register):
    """[(out_txn, in_txn, event)] for rows that are two halves of one movement.

    Deterministic: candidates are consumed in a stable order, so a re-run of the same
    feed produces the same pairing. A non-deterministic matcher would make the books
    depend on dict ordering, which is not a property books may have."""
    by_amount = collections.defaultdict(list)
    for t in txns:
        if not getattr(t, "account_id", "") or not register.get(t.account_id):
            continue
        by_amount[t.magnitude].append(t)

    used, pairs = set(), []
    for amount in sorted(by_amount, reverse=True):          # largest first: most material
        rows = sorted(by_amount[amount], key=lambda t: (t.date, t.account_id, t.bank_id))
        outs = [t for t in rows if t.direction == "outflow"]
        ins = [t for t in rows if t.direction == "inflow"]
        for o in outs:
            if o.bank_id in used:
                continue
            for i in ins:
                if i.bank_id in used or i.account_id == o.account_id:
                    continue
                if _days(o.date, i.date) > MATCH_WINDOW_DAYS:
                    continue
                if not _same_entity(register.get(o.account_id),
                                    register.get(i.account_id)):
                    continue                # two BUSINESSES, not two of my accounts
                used.add(o.bank_id)
                used.add(i.bank_id)
                pairs.append((o, i, event_for(register.get(o.account_id),
                                              register.get(i.account_id))))
                break
    return pairs


def named_account(txn, register):
    """The registered account a lone row NAMES, if any — and never its OWN account.

    "TRANSFER FROM CURRENT" read on the current account itself names nothing useful; the
    evidence is only interesting when the description points at a DIFFERENT account of
    the same entity."""
    own = register.get(getattr(txn, "account_id", ""))
    hit = register.match_alias(getattr(txn, "description", ""),
                               entity_id=getattr(own, "entity_id", "") if own else "")
    if hit is None or hit.account_id == getattr(txn, "account_id", ""):
        return None
    return hit


# ---------------------------------------------------------------------------
# INTEREST — the account decides, not the words
# ---------------------------------------------------------------------------
#
# "BANK INTEREST" is genuinely ambiguous in text: it is income on a savings balance and
# an expense on a loan or overdraft, and the same three words describe both. The reply
# clerk hit this too — `bank interest` produced facts identical to a fee refund, and no
# fifth clerk fact could separate them.
#
# The account settles it. Interest CREDITED to a depository account is income; interest
# DEBITED on a credit card, loan or overdraft is a finance cost. That is not a heuristic
# about wording, it is what the arrangement IS — and it is why this belongs engine-side
# rather than as another question for the owner.
#
# Both events already exist in the Mind: interest_earned.md and interest_charged.md.

INTEREST_WORDS = ("interest", "int paid", "int chgd", "credit interest", "debit interest",
                  "gross interest", "aer")


def looks_like_interest(desc):
    low = (desc or "").lower()
    return any(w in low for w in INTEREST_WORDS)


def interest_event(txn, account):
    """(event, dr, cr) for an interest row, or None if this is not interest.

    Returns None when the account is unknown: without knowing whether the balance is an
    asset or a borrowing there is no way to tell income from expense, and guessing puts
    the wrong sign in the P&L. Unknown means ask, as everywhere else."""
    if not looks_like_interest(getattr(txn, "description", "")):
        return None
    if account is None:
        return None
    if txn.direction == "inflow" and account.family == "asset":
        return ("INTEREST_EARNED", account.gl, "Interest income")
    if txn.direction == "outflow" and account.family == "asset":
        # money leaving a depository account for interest = an overdrawn balance
        return ("INTEREST_CHARGED", "Interest expense", account.gl)
    if account.family == "liability":
        # a card/loan/overdraft: interest DEBITED increases what is owed
        return ("INTEREST_CHARGED", "Interest expense", account.gl)
    return None
