"""The transaction register, the relationship list, and the evidence store behind them.

WHY THIS IS A MODULE AND NOT THREE MORE BRANCHES IN api.py

`/api/journal` already serves every entry joined to its decision — but a journal is not
a transaction register. A journal line answers "which accounts moved"; a person opening
a register asks "what was this, what did we call it, and can I see the invoice". Those
are three different questions, and only the first has an answer in books/journal.jsonl.

So this builds the other two out of what the engine already wrote:

  * WHAT IT WAS CALLED — the category is the account the entry actually landed in, read
    off the entry rather than re-derived. A row whose only non-cash leg is Suspense has
    NO category, and says so: "Awaiting your review" is a real state, not a blank cell.

  * WHAT IS STILL OPEN — three states, because the engine has three queues and they take
    different answers. `needs_review` (parked in suspense: what WAS this?), `needs_mapping`
    (posted, caption open: which function reports it?), `recorded` (settled). Collapsing
    them would put a 15,489 GPU rack lease and a 54 Apple charger in the same list with
    the same button, which is how a lease got expensed for eleven months.

  * THE EVIDENCE — attachments live beside the books in books/attachments/, indexed, never
    inside the ledger. An invoice is support for an entry, not part of it: the hash chain
    covers what was posted, and a PDF arriving three weeks later must not be able to
    change a sealed hash.

Nothing here posts. Every write goes through the engine's own resolvers in api.py.
"""
import base64
import dataclasses as _dc
import json
import os
import re
import time
from decimal import Decimal

ZERO = Decimal("0.00")

#: Evidence the store will hold. A register that accepts anything becomes a file share,
#: and a file share attached to a ledger is an audit problem, not a feature.
ALLOWED = {
    "application/pdf": ".pdf",
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "text/csv": ".csv",
    "text/plain": ".txt",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
}
MAX_BYTES = 20 * 1024 * 1024


def _dec(v):
    try:
        return Decimal(str(v or 0))
    except Exception:
        return ZERO


# -- which accounts are cash -------------------------------------------------

def cash_accounts(pipeline, root):
    """The GL names that ARE the bank, read from the account register the run built.

    Guessing by name ("anything containing 'bank'") put `Bank fees` in the cash set on the
    first draft, which made every fee row a transfer with no category. The account
    register is the only thing that actually knows, so it is the only thing asked."""
    names = set()
    path = os.path.join(root, "books", "accounts.json")
    try:
        with open(path, encoding="utf-8") as fh:
            for row in json.load(fh) or []:
                if isinstance(row, dict) and row.get("name"):
                    names.add(str(row["name"]))
    except Exception:
        pass
    # The engine's own generic cash legs, which no account register carries.
    names.update(["Bank", "Cash", "Cash on hand", "Petty cash"])
    # PER-CURRENCY SUB-GLs. `Wise Business Close Router USD (USD)` is the same bank
    # account under IAS 21, and the register does not list it because it is not a
    # separate account - it is a currency leg of one. Left out, the opening-balance
    # entry reported its category as a BANK, which is the register saying "this payment
    # was a bank account".
    coa = getattr(getattr(pipeline, "ledger", None), "coa", {}) or {}
    base = sorted(names, key=len, reverse=True)
    for acct in coa:
        if acct in names:
            continue
        for b in base:
            if len(b) > 4 and acct.startswith(b + " "):
                names.add(acct)
                break
    return names


# -- one journal entry, read as a transaction --------------------------------

def _category(lines, cash, coa):
    """What this transaction WAS, in the books' own words.

    Preference order is deliberate: an income or expense account answers "what was this"
    directly; an asset or liability answers it only by implication; Suspense answers it
    not at all and must never be shown as a category, because "Suspense" reads to a
    non-accountant as a decision that has been made."""
    best, best_rank = None, 99
    for acct, _amt, _side in lines:
        if acct in cash or acct == "Suspense":
            continue
        fam = coa.get(acct, "")
        rank = {"expense": 0, "income": 1}.get(fam, 2 if fam else 3)
        if rank < best_rank:
            best, best_rank = acct, rank
    return best


def _cash_effect(lines, cash):
    """Signed money in or out. A debit on a cash account is money arriving."""
    net, touched = ZERO, False
    for acct, amt, side in lines:
        if acct not in cash:
            continue
        touched = True
        net += _dec(amt) if side == "dr" else -_dec(amt)
    return net if touched else None


def _value(lines):
    return sum((_dec(a) for _n, a, s in lines if s == "dr"), ZERO)


def decisions_by_id(pipeline):
    out = {}
    for d in pipeline._decisions():
        did = d.get("decision_id")
        if did:
            out.setdefault(did, d)
    return out


def build(pipeline, root, decisions=None):
    """Every journal entry as a register row, in the order the chain wrote them.

    Reads the SAME journal_records() the close controls read, so the register cannot
    disagree with the close about what is in the books."""
    coa = getattr(pipeline.ledger, "coa", {}) or {}
    cash = cash_accounts(pipeline, root)
    if decisions is None:
        decisions = decisions_by_id(pipeline)

    suspense = getattr(pipeline, "suspense", None) or {}
    # ref -> the open cost-review group holding it, so a posted row can name the queue
    # it is sitting in rather than reporting itself finished.
    by_bank = {}
    for key, g in (getattr(pipeline, "cost_reviews", None) or {}).items():
        for bank_id, row in (g.get("items") or {}).items():
            if row.get("state") == "open":
                by_bank[bank_id] = (key, g)

    rows = []
    for e in pipeline.journal_records():
        lines = [(str(a), _dec(x), sd) for a, x, sd in (e.get("lines") or [])]
        d = decisions.get(e.get("did")) or {}
        ref = str(d.get("ref") or "")
        parked = suspense.get(ref) if ref else None
        open_parked = bool(parked and parked.get("state") == "open")
        cr_key, cr_group = by_bank.get(ref, (None, None))

        cat = _category(lines, cash, coa)
        if open_parked:
            status, cat = "needs_review", None
        elif cr_key:
            status = "needs_mapping"
        else:
            status = "recorded"
        # THE PARKING ENTRY OF A ROW SINCE SETTLED. Its only non-cash leg is Suspense, so
        # it has no category of its own and read as "not yet allocated" long after it had
        # been allocated - a settled item reporting itself unsettled, on a screen whose
        # entire job is to say which is which. The answer is on the suspense record.
        if cat is None and status == "recorded" and parked:
            resolved = parked.get("resolved_as")
            if resolved:
                cat = "Settled as %s" % resolved

        rows.append({
            "id": e.get("hash") or "",
            "ref": ref,
            "date": str(e.get("date") or "")[:10],
            "description": e.get("narrative", ""),
            "category": cat,
            "status": status,
            "amount": _cash_effect(lines, cash),
            "value": _value(lines),
            "accounts": sorted({a for a, _x, _s in lines}),
            "decision_id": e.get("did"),
            "standard": d.get("standard") or "",
            "paragraph": d.get("paragraph") or "",
            "route": d.get("route") or "",
            "cost_review_key": cr_key,
            "counterparty": ((cr_group or {}).get("counterparty")
                             or (parked or {}).get("desc") or ""),
            # kept for the detail panel so it need not re-read a 26,000-line journal
            # to show four legs; `listing()` strips them before the list is served.
            "lines": [{"account": a, "amount": x, "side": s} for a, x, s in lines],
        })
    return rows


#: (root, journal fingerprint) -> rows. ONE ENTRY, deliberately: the cost being avoided
#: is re-reading a 26,000-entry journal three times for one screen, not serving several
#: companies from memory at once — that is `_Engine`'s job and it already bounds itself.
_CACHE = {}


def rows_for(pipeline, root):
    """`build`, memoised on what the books actually are.

    The register is read three times to paint one screen (the list, the row that was
    clicked, and the relationship behind it) and each read walked the whole journal. On a
    run this size that is four seconds of the same work. The key is the journal file's
    size and mtime plus the two queue files, so a run in progress invalidates it the
    moment it writes — the reason `_Engine` fingerprints rather than caches outright."""
    stamp = [root]
    for name in ("journal.jsonl", "suspense.json", "cost_reviews.json"):
        f = os.path.join(root, "books", name)
        try:
            st = os.stat(f)
            stamp.append((name, st.st_size, int(st.st_mtime_ns)))
        except OSError:
            stamp.append((name, -1, 0))
    key = tuple(stamp)
    hit = _CACHE.get("k")
    if hit == key:
        return _CACHE["rows"], _CACHE["decisions"]
    decs = decisions_by_id(pipeline)
    rows = build(pipeline, root, decisions=decs)
    _CACHE.clear()
    _CACHE.update({"k": key, "rows": rows, "decisions": decs})
    return rows, decs


def listing(rows):
    """The same rows without their legs — a list of 26,000 entries with four legs each
    is 12MB of JSON nobody reads."""
    return [{k: v for k, v in r.items() if k != "lines"} for r in rows]


STATUS_LABEL = {"needs_review": "Needs review", "needs_mapping": "Needs a caption",
                "recorded": "Recorded"}


def filtered(rows, status="", q="", start="", end="", account=""):
    out = rows
    if status and status != "all":
        out = [r for r in out if r["status"] == status]
    if start:
        out = [r for r in out if r["date"] >= start]
    if end:
        out = [r for r in out if r["date"] <= end]
    if account:
        out = [r for r in out if account in r["accounts"]]
    if q:
        needle = q.lower()
        out = [r for r in out
               if needle in str(r["description"]).lower()
               or needle in str(r["category"] or "").lower()
               or needle in str(r["counterparty"] or "").lower()
               or needle in str(r["ref"]).lower()]
    return out


def one(rows, ident):
    """A row by entry hash OR by the engine's ref. Both are legitimate handles: the hash
    names one posting, the ref names the thing that caused it, and the browser holds
    whichever the list gave it."""
    ident = str(ident or "")
    for r in rows:
        if r["id"] == ident:
            return r
    for r in rows:
        if r["ref"] and r["ref"] == ident:
            return r
    return None


# -- the evidence store ------------------------------------------------------

_SAFE = re.compile(r"[^A-Za-z0-9._-]+")


def _store(root):
    return os.path.join(root, "books", "attachments")


def _index_path(root):
    return os.path.join(_store(root), "index.json")


def index(root):
    try:
        with open(_index_path(root), encoding="utf-8") as fh:
            return json.load(fh) or {}
    except Exception:
        return {}


def _write_index(root, data):
    os.makedirs(_store(root), exist_ok=True)
    tmp = _index_path(root) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1)
    os.replace(tmp, _index_path(root))


def attachments_for(root, key):
    return list(index(root).get(str(key)) or [])


def attach(root, key, filename, content_type, data_b64):
    """Store one piece of support against a transaction, a relationship or a contract.

    KEYED BY THE THING, NOT BY THE ENTRY HASH. An invoice supports a purchase; that same
    purchase can be re-posted (a reversal, a reclassification) and take a new hash, and
    the invoice would then hang off a version of the entry that no longer exists. The
    stable key is the engine's own ref — the bank id — which survives every reposting.

    Raises ValueError with a reason a person can act on; the caller turns it into a 400."""
    key = str(key or "").strip()
    if not key:
        raise ValueError("no transaction named")
    ctype = str(content_type or "").split(";")[0].strip().lower()
    ext = ALLOWED.get(ctype)
    if not ext:
        raise ValueError("%s is not an accepted evidence type - PDF, image, CSV, "
                         "xlsx or docx" % (ctype or "an unnamed type"))
    try:
        raw = base64.b64decode(data_b64 or "", validate=True)
    except Exception:
        raise ValueError("the file did not arrive as valid base64")
    if not raw:
        raise ValueError("the file was empty")
    if len(raw) > MAX_BYTES:
        raise ValueError("%.1f MB is over the %d MB limit"
                         % (len(raw) / 1048576.0, MAX_BYTES // 1048576))

    safe_key = _SAFE.sub("_", key)[:80]
    folder = os.path.join(_store(root), safe_key)
    os.makedirs(folder, exist_ok=True)
    stem = _SAFE.sub("_", os.path.splitext(str(filename or "evidence"))[0])[:60] or "evidence"
    disk = "%d__%s%s" % (int(time.time() * 1000), stem, ext)
    with open(os.path.join(folder, disk), "wb") as fh:
        fh.write(raw)

    rec = {"file": disk, "name": str(filename or "")[:120] or (stem + ext),
           "type": ctype, "size": len(raw),
           "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    data = index(root)
    data.setdefault(key, []).append(rec)
    _write_index(root, data)
    return rec


def read_attachment(root, key, disk):
    """Bytes, content type and display name — or None. Path-safe: the disk name is
    re-sanitised here rather than trusted, because it arrives from a query string."""
    safe_key = _SAFE.sub("_", str(key or ""))[:80]
    name = os.path.basename(str(disk or ""))
    if not safe_key or not name or name.startswith("."):
        return None
    path = os.path.join(_store(root), safe_key, name)
    if not os.path.isfile(path):
        return None
    hit = [a for a in attachments_for(root, key) if a.get("file") == name]
    ctype = (hit[0].get("type") if hit else "") or "application/octet-stream"
    with open(path, "rb") as fh:
        return fh.read(), ctype, (hit[0].get("name") if hit else name)


def detach(root, key, disk):
    name = os.path.basename(str(disk or ""))
    safe_key = _SAFE.sub("_", str(key or ""))[:80]
    data = index(root)
    rows = data.get(str(key)) or []
    keep = [a for a in rows if a.get("file") != name]
    if len(keep) == len(rows):
        return False
    data[str(key)] = keep
    if not keep:
        data.pop(str(key), None)
    _write_index(root, data)
    try:
        os.remove(os.path.join(_store(root), safe_key, name))
    except OSError:
        pass                     # the index is the record; a missing file is already gone
    return True


# -- relationships -----------------------------------------------------------

def relationships(pipeline, root):
    """Who this company deals with, built from ITS OWN BOOKS.

    NOT from the vendor mesh. The mesh is shared learning across every tenant, so reading
    the relationship list off it would show one client the names of another client's
    suppliers — the single worst thing this screen could do. The list comes from this
    entity's cost reviews, its parked rows, its subledger and its leases; the mesh is
    asked only to DESCRIBE a counterparty already found here."""
    people = {}

    def slot(name, key=None):
        name = str(name or "").strip() or "(unnamed)"
        k = str(key or name).strip().lower()
        return people.setdefault(k, {
            "key": k, "name": name, "relationship_id": "", "kinds": set(),
            "total": ZERO, "count": 0, "first": "", "last": "",
            "open_reviews": 0, "open_items": 0, "parked": 0, "leases": 0,
            "review_keys": [], "refs": []})

    def saw(s, when, amount, ref=""):
        s["count"] += 1
        s["total"] += abs(_dec(amount))
        day = str(when or "")[:10]
        if day:
            if not s["first"] or day < s["first"]:
                s["first"] = day
            if day > s["last"]:
                s["last"] = day
        if ref and len(s["refs"]) < 400:
            s["refs"].append(ref)

    for key, g in (getattr(pipeline, "cost_reviews", None) or {}).items():
        s = slot(g.get("counterparty") or key)
        s["kinds"].add("supplier")
        if g.get("relationship") and not s["relationship_id"]:
            s["relationship_id"] = g["relationship"]
        if g.get("state") == "open":
            s["open_reviews"] += 1
            s["review_keys"].append(key)
        for bank_id, row in (g.get("items") or {}).items():
            saw(s, row.get("date"), row.get("amount"), bank_id)

    for bank_id, it in (getattr(pipeline, "suspense", None) or {}).items():
        if it.get("state") != "open":
            continue
        s = slot(narrative_name(it.get("desc")))
        s["kinds"].add("unidentified")
        s["parked"] += 1
        saw(s, it.get("date"), it.get("amount"), bank_id)

    for item in list(getattr(getattr(pipeline, "sub", None), "items", []) or []):
        row = (item if isinstance(item, dict)
               else _dc.asdict(item) if _dc.is_dataclass(item)
               else dict(getattr(item, "__dict__", {}) or {}))
        cp = row.get("counterparty_id") or row.get("counterparty")
        if not cp:
            continue
        s = slot(cp)
        if _dec(row.get("outstanding_amount")):
            s["kinds"].add("open account")
            s["open_items"] += 1
        else:
            s["kinds"].add("settled account")

    for lid, lease in (getattr(pipeline, "leases", None) or {}).items():
        if not isinstance(lease, dict):
            continue
        s = slot(lease.get("lessor") or lid)
        s["kinds"].add("lessor")
        s["leases"] += 1

    out = []
    mind = getattr(pipeline, "mind", None)
    for s in people.values():
        mesh = {}
        try:
            rec = mind.resolve(s["name"]) if mind else None
            if rec:
                prof = rec.get("profile") or {}
                mesh = {"canonical_name": (rec.get("canonical_name")
                                           or prof.get("canonical_name")),
                        "business_type": prof.get("business_type"),
                        "sells": prof.get("sells") or [],
                        "is_platform": prof.get("is_platform"),
                        "evidence": rec.get("evidence")}
        except Exception:
            mesh = {}
        row = dict(s)
        row["kinds"] = sorted(s["kinds"])
        row["mesh"] = mesh
        row["display"] = mesh.get("canonical_name") or s["name"]
        row["attachments"] = len(attachments_for(root, "rel:" + s["key"]))
        out.append(row)
    out.sort(key=lambda r: (-r["total"], r["display"]))
    return out


# -- the master: every counterparty, and which side of the books it sits on ----

def settlement_accounts(pipeline, root):
    """Cash, plus the clearing accounts that settle a counterparty just as cash does.

    A processor payout lands `Dr Processor clearing / Cr Contract liability`. From the
    CUSTOMER's side that money has left them — the obligation is discharged — and a
    ledger that only counted bank legs would show 11,494 contracts raised and nothing
    ever settled. Clearing is not cash on the balance sheet and this does not pretend it
    is; it is a settlement for the purposes of ONE counterparty's running account."""
    acc = set(cash_accounts(pipeline, root))
    coa = getattr(getattr(pipeline, "ledger", None), "coa", {}) or {}
    for a in coa:
        if "clearing" in a.lower():
            acc.add(a)
    return acc


def _slot_master(people, name, key=None):
    name = str(name or "").strip() or "(unnamed)"
    k = str(key or name).strip().lower()
    return people.setdefault(k, {
        "key": k, "name": name, "roles": set(),
        "contracts": 0, "contract_value": ZERO, "first_sale": "", "last_sale": "",
        "purchases": 0, "purchase_value": ZERO, "first_buy": "", "last_buy": "",
        "receivable_open": ZERO, "payable_open": ZERO,
        "open_items": 0, "parked": 0, "refs": [], "contract_refs": [],
    })


def master(pipeline, root):
    """THE VENDOR MASTER — everyone this company transacts with, and which side they are.

    Supplier and customer are not two words for the same thing and the engine does not
    hold them in one place: customers live in the IFRS 15 contract registry and the
    RECEIVABLE side of the subledger, suppliers in the cost reviews, the PAYABLE side and
    the parked purchase rows. A master list assembled from only one of those would have
    reported 600 customers as "not yet identified suppliers".

    ROLE IS EVIDENCE, NOT A GUESS. A counterparty is a customer because a contract names
    it, a supplier because a purchase or a payable names it, `both` when both are true,
    and `unknown` when all that exists is a parked row nobody has answered — which is a
    real state and must not be dressed up as either."""
    people = {}

    # --- customers: the IFRS 15 registry -------------------------------------
    for cid, c in (getattr(getattr(pipeline, "contracts", None), "by_id", None) or {}).items():
        if not isinstance(c, dict):
            continue
        cust = c.get("customer_id")
        if not cust:
            continue
        s = _slot_master(people, cust)
        s["roles"].add("customer")
        s["contracts"] += 1
        s["contract_value"] += _dec(c.get("contract_value"))
        day = str(c.get("contract_date") or "")[:10]
        if day:
            if not s["first_sale"] or day < s["first_sale"]:
                s["first_sale"] = day
            if day > s["last_sale"]:
                s["last_sale"] = day
        if len(s["contract_refs"]) < 20000:
            s["contract_refs"].append(cid)

    # --- suppliers: cost reviews and the parked purchase rows ----------------
    for key, g in (getattr(pipeline, "cost_reviews", None) or {}).items():
        s = _slot_master(people, g.get("counterparty") or key)
        s["roles"].add("supplier")
        for bank_id, row in (g.get("items") or {}).items():
            s["purchases"] += 1
            s["purchase_value"] += abs(_dec(row.get("amount")))
            day = str(row.get("date") or "")[:10]
            if day:
                if not s["first_buy"] or day < s["first_buy"]:
                    s["first_buy"] = day
                if day > s["last_buy"]:
                    s["last_buy"] = day
            s["refs"].append(bank_id)

    for bank_id, it in (getattr(pipeline, "suspense", None) or {}).items():
        if it.get("state") != "open":
            continue
        s = _slot_master(people, narrative_name(it.get("desc")))
        # DIRECTION IS THE ONLY EVIDENCE A PARKED ROW CARRIES. Money out looks like a
        # supplier and money in looks like a customer, but nobody has confirmed either,
        # so the role stays `unknown` and only the direction is recorded.
        s["roles"].add("unidentified")
        s["parked"] += 1
        amt = _dec(it.get("amount"))
        day = str(it.get("date") or "")[:10]
        if amt < 0:
            s["purchases"] += 1
            s["purchase_value"] += abs(amt)
            if day and (not s["first_buy"] or day < s["first_buy"]):
                s["first_buy"] = day
            if day and day > s["last_buy"]:
                s["last_buy"] = day
        s["refs"].append(bank_id)

    # --- both sides of the counterparty subledger ----------------------------
    for item in list(getattr(getattr(pipeline, "sub", None), "items", []) or []):
        row = (item if isinstance(item, dict)
               else _dc.asdict(item) if _dc.is_dataclass(item)
               else dict(getattr(item, "__dict__", {}) or {}))
        cp = row.get("counterparty_id")
        if not cp:
            continue
        s = _slot_master(people, cp)
        out = _dec(row.get("outstanding_amount"))
        if str(row.get("entry_type")) == "RECEIVABLE":
            s["roles"].add("customer")
            s["receivable_open"] += out
        else:
            s["roles"].add("supplier")
            s["payable_open"] += out
        if out:
            s["open_items"] += 1

    out = []
    mind = getattr(pipeline, "mind", None)
    for s in people.values():
        roles = s["roles"]
        if "customer" in roles and "supplier" in roles:
            role = "both"
        elif "customer" in roles:
            role = "customer"
        elif "supplier" in roles:
            role = "supplier"
        else:
            role = "unknown"
        mesh = {}
        try:
            rec = mind.resolve(s["name"]) if mind else None
            if rec:
                prof = rec.get("profile") or {}
                mesh = {"canonical_name": (rec.get("canonical_name")
                                           or prof.get("canonical_name")),
                        "business_type": prof.get("business_type"),
                        "sells": prof.get("sells") or []}
        except Exception:
            mesh = {}
        row = dict(s)
        row["roles"] = sorted(roles)
        row["role"] = role
        row["mesh"] = mesh
        row["display"] = mesh.get("canonical_name") or s["name"]
        row["total"] = s["contract_value"] + s["purchase_value"]
        row["open"] = s["receivable_open"] + s["payable_open"]
        # WHICH WAY THE MONEY RUNS, kept apart from the role. `unknown` is the honest
        # role for a name that only appears on parked rows — but it is unhelpful on its
        # own, because "we have paid this name 24 times and nobody has said what for" is
        # a different situation from "we know nothing at all". Direction is observable
        # without confirming anything, so it is reported beside the role rather than
        # allowed to become one.
        row["direction"] = ("both" if s["contract_value"] and s["purchase_value"]
                            else "in" if s["contract_value"]
                            else "out" if s["purchase_value"] else "")
        row["first"] = min([d for d in (s["first_sale"], s["first_buy"]) if d] or [""])
        row["last"] = max([s["last_sale"], s["last_buy"]])
        out.append(row)
    out.sort(key=lambda r: (-r["total"], r["display"]))
    return out


_MCACHE = {}


def master_for(pipeline, root):
    """`master`, memoised on the files it reads — the same discipline as `rows_for`.
    600 customers assembled from an 11,494-entry contract registry is not work to repeat
    for a keystroke in a search box."""
    stamp = [root]
    for name in ("revenue_contracts.json", "cost_reviews.json", "suspense.json",
                 "subledger.json"):
        f = os.path.join(root, "books", name)
        try:
            st = os.stat(f)
            stamp.append((name, st.st_size, int(st.st_mtime_ns)))
        except OSError:
            stamp.append((name, -1, 0))
    key = tuple(stamp)
    if _MCACHE.get("k") == key:
        return _MCACHE["rows"]
    rows = master(pipeline, root)
    _MCACHE.clear()
    _MCACHE.update({"k": key, "rows": rows})
    return rows


def master_filtered(rows, role="", q=""):
    out = rows
    if role and role != "all":
        out = [r for r in out if r["role"] == role]
    if q:
        needle = q.lower()
        out = [r for r in out
               if needle in r["display"].lower() or needle in r["name"].lower()]
    return out


# -- one counterparty's running account ---------------------------------------

def ledger(pipeline, root, key, start="", end=""):
    """A supplier or customer LEDGER: opening balance, movements, closing balance.

    THE SIDES ARE DERIVED FROM THE POSTING, not from a label. For each entry attributed
    to this counterparty the legs are read:

      supplier    money leaving a settlement account   -> DEBIT  (we paid them)
                  the value posted anywhere else       -> CREDIT (they supplied us)
      customer    money arriving in a settlement account -> CREDIT (they paid us)
                  the value posted anywhere else       -> DEBIT  (we billed them)

    So a cash purchase shows both legs and nets to nil — which is what a supplier account
    for a cash purchase SHOULD show — while an unpaid invoice leaves the balance standing.
    Nothing is re-derived from a rule; every figure on the line comes off the entry.

    `start` clips the movements and rolls everything before it into the opening balance,
    which is the only honest way to date-filter a running account: a ledger that simply
    hid the earlier rows would show a closing balance that does not follow from the
    lines above it."""
    rows, _decs = rows_for(pipeline, root)
    coa = getattr(getattr(pipeline, "ledger", None), "coa", {}) or {}
    hit = [r for r in master_for(pipeline, root) if r["key"] == str(key or "").lower()]
    if not hit:
        return None
    who = hit[0]
    side = "customer" if who["role"] == "customer" else (
        "supplier" if who["role"] in ("supplier", "unknown") else "both")

    refs = set(who.get("refs") or []) | set(who.get("contract_refs") or [])
    settle = settlement_accounts(pipeline, root)

    lines = []
    for r in rows:
        if r["ref"] not in refs:
            continue
        paid, value = ZERO, ZERO
        for l in r.get("lines") or []:
            amt, acct, sd = _dec(l["amount"]), l["account"], l["side"]
            if acct in settle:
                # cr on a settlement account is money out; dr is money in
                paid += -amt if sd == "cr" else amt
                continue
            # NOT EVERY LEG UNDER A REFERENCE FACES THE COUNTERPARTY.
            #
            # The processor fee posts `Dr Payment processing fees / Cr Processor
            # clearing` under the SAME contract id as the sale. Counted as value it
            # debited the customer for our own cost of collecting from them, and
            # Granton Publishing closed at 1,511.08 receivable that was nothing but
            # accumulated Stripe fees — a wrong number, on a ledger, with a running
            # balance under it to make it look derived.
            #
            # A customer's account moves on revenue and on what they owe; an expense
            # of ours is not a thing they owe us. Filtered by the account's own family
            # rather than by name, so a new revenue account joins without a list to
            # maintain.
            if side == "customer" and coa.get(acct) == "expense":
                continue
            value += amt if sd == "dr" else -amt
        if side == "customer":
            # what we billed them, and what arrived from them
            debit = abs(value) if value else ZERO
            credit = paid if paid > 0 else ZERO
        else:
            # what we paid them, and what they supplied
            debit = -paid if paid < 0 else ZERO
            credit = abs(value) if value else ZERO
        if not debit and not credit:
            continue
        lines.append({"date": r["date"], "ref": r["ref"], "id": r["id"],
                      "description": r["description"], "status": r["status"],
                      "category": r["category"], "debit": debit, "credit": credit})

    lines.sort(key=lambda l: (l["date"], l["ref"]))

    opening, movements = ZERO, []
    for l in lines:
        delta = l["debit"] - l["credit"]
        if start and l["date"] < start:
            opening += delta
            continue
        if end and l["date"] > end:
            continue
        movements.append(l)
    balance = opening
    for l in movements:
        balance += l["debit"] - l["credit"]
        l["balance"] = balance

    # the open items behind the control, when this counterparty has any
    items = []
    for item in list(getattr(getattr(pipeline, "sub", None), "items", []) or []):
        row = (item if isinstance(item, dict)
               else _dc.asdict(item) if _dc.is_dataclass(item)
               else dict(getattr(item, "__dict__", {}) or {}))
        if str(row.get("counterparty_id") or "").lower() != who["key"]:
            continue
        items.append(row)

    contracts = []
    for cid in (who.get("contract_refs") or [])[:400]:
        c = (getattr(getattr(pipeline, "contracts", None), "by_id", None) or {}).get(cid)
        if not isinstance(c, dict):
            continue
        day = str(c.get("contract_date") or "")[:10]
        if start and day < start:
            continue
        if end and day > end:
            continue
        contracts.append({"contract_id": cid, "date": day,
                          "value": _dec(c.get("contract_value")),
                          "currency": c.get("currency"),
                          "settlement": c.get("settlement")})
    contracts.sort(key=lambda c: c["date"], reverse=True)

    return {
        "key": who["key"], "display": who["display"], "name": who["name"],
        "role": who["role"], "side": side, "mesh": who.get("mesh") or {},
        "period": {"start": start, "end": end},
        "opening": opening, "closing": balance,
        "lines": movements,
        "totals": {"debit": sum((l["debit"] for l in movements), ZERO),
                   "credit": sum((l["credit"] for l in movements), ZERO)},
        "line_count": len(movements), "all_time_lines": len(lines),
        "open_items": items,
        "contracts": contracts,
        "contract_count": who.get("contracts", 0),
        "receivable_open": who.get("receivable_open", ZERO),
        "payable_open": who.get("payable_open", ZERO),
        "attach_key": "rel:" + who["key"],
        "attachments": attachments_for(root, "rel:" + who["key"]),
        "note": ("Debit is what we paid them; credit is what they supplied."
                 if side != "customer"
                 else "Debit is what we billed them; credit is what they paid."),
    }


_RAIL = re.compile(r"^(SO|DD|FPO|FPI|BP|BGC|CHQ|TFR|POS|ATM|CRD|DEB|CR|DR|BACS)\b[ ]*", re.I)
_NOISE = re.compile(r"\b(REF|INV|INVOICE|PAYMENT|PMT|LTD|LIMITED|PLC|LLP|\d{2,})\b", re.I)


def narrative_name(desc):
    """The same grouping the inbox uses, so one counterparty does not appear under two
    slightly different spellings on two screens."""
    s = _NOISE.sub(" ", _RAIL.sub("", str(desc or "").strip().upper()))
    s = re.sub(r"[^A-Z& ]+", " ", s)
    words = [w for w in s.split() if w][:3]
    return " ".join(words) or "(no narrative)"
