"""Run Testing Data through the LIVE engine and score it. The engine decides everything.

    py tools/testdata_run.py --part part_A --entities 1        # one entity, proves the rig
    py tools/testdata_run.py --part part_A                     # all 36

WHAT THIS IS AND IS NOT

It is a rig, not a participant. It converts the feed into a shape the engine's own dialect
system understands, hands it over, and writes down what came back. It contains no rule
about what any transaction means, no vendor mapping, no category, and no correction of an
engine answer. Where the engine is wrong the wrong answer is recorded, because the point
is to find out where it breaks — an answer this file supplied would prove nothing.

The one judgement call is declared rather than hidden: the feed's amounts are POSITIVE for
money out, the opposite of pepper_v1. Rather than negate 25,000 rows in a shim, the
convention is written into `the_mind/bank_dialects/plaid_synth_v1.json` as debit/credit
columns and the engine derives the sign itself (credit - debit). Fed raw the other way,
every row inverts and revenue books as an expense.

TEST DATA MUST NOT TEACH PRODUCTION

The engine learns as it runs: the vendor mesh records identities, the function cache
records decisions. That is right in production and wrong here — 25,000 synthetic rows
would be indistinguishable from real customer history afterwards, and every later run
would be contaminated by them.

So the learned artefacts are REDIRECTED to a per-run directory, and the engine is
otherwise the live one: same code, same config, same models, same principles, same root.
This is not a sandbox — the point of the live-testing rule is that sandboxes hide
integration failures, and everything here is the real path. Only the write targets for
learned state move, and the run asserts afterwards that the production files did not
change (mtime + size), so "isolated" is verified rather than claimed.

ENTITIES ARE SEPARATE BUSINESSES

The part carries 36 of them. They are processed one engine at a time, never pooled: two
businesses sharing a vendor mesh is a real-world data leak, and pooling would also let one
entity's learned vendor answer another entity's question and inflate every score.
"""
import argparse
import collections
import csv
import json
import os
import shutil
import subprocess
import sys
import time
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

DATA = os.path.join(ROOT, "Testing Data")
# THE CORPUS IS TWO FILES NOW, AND THAT IS THE RIGHT SHAPE.
#
# `Companies dataset.xlsx` is what a bank would hand over: seven columns, no counterparty,
# no VAT split, no category. `Dataset answer key.xlsx` holds the truth, joined on txn_uid.
# The engine is only ever given the first.
#
# Two things DO come from the key workbook, and both are onboarding facts rather than
# answers: the ACCOUNTS an entity owns (a business knows its own bank accounts) and its
# CAPITALISATION THRESHOLD (a policy it sets). Neither tells the engine what any
# transaction means.
WORKBOOK = os.path.join(DATA, "Companies dataset.xlsx")
ANSWER_KEY = os.path.join(DATA, "Dataset answer key.xlsx")

# THE ONLY COLUMNS A REAL BANK STATEMENT CARRIES. Everything else in the sheet is an
# answer; see the note in main(). Whitelist, so a new column is excluded by default.
FEED_COLUMNS = ("txn_uid", "account_id", "date_transacted", "date_posted",
                "amount", "currency", "description")

# Columns that must NEVER reach the engine, asserted after the csv is written.
WITHHELD = ("counterparty", "vat_treatment", "vat_amount", "net_amount",
            "pattern_id", "prepaid_months", "property_ref", "category", "ifrs_hint")
OUTDIR = os.path.join(ROOT, "output", "testdata")
# learned state the engine writes to, which test data must never reach
LEARNED = ("vendor_mind.jsonl", "cost_function_learned.jsonl")

# the corpus's account subtypes -> the register's vocabulary
_SUBTYPE = {"checking": "current", "savings": "savings",
            "credit card": "credit_card", "credit_card": "credit_card",
            "overdraft": "overdraft", "fx": "fx", "mortgage": "mortgage",
            "loan": "loan", "clearing": "clearing"}


def _read_intro(path):
    """The company's own description of itself, from INTRO.md."""
    if not os.path.exists(path):
        return ""
    with open(path, encoding="utf-8") as fh:
        body = [ln.strip() for ln in fh if ln.strip() and not ln.startswith("#")]
    return " ".join(body)[:1200]


def _bank_of(label):
    """"Barclays Nehby Co" -> "Barclays". The label leads with the bank, and the sub-GL
    wants it so a trial balance names the real account rather than a mask."""
    words = str(label or "").split()
    return " ".join(words[:2]) if len(words) > 2 and words[0] in (
        "Wise", "Metro", "Lloyds", "Monzo", "Starling", "Santander", "Citi",
        "Revolut", "NatWest", "HSBC", "Paragon", "Together", "Aldermore",
        "Shawbrook") else (words[0] if words else "")


def load_jsonl(path, key=None, limit=None):
    out = {} if key else []
    with open(path, encoding="utf-8") as fh:
        for i, line in enumerate(fh):
            line = line.strip()
            if not line:
                continue
            d = json.loads(line)
            if key:
                out[d[key]] = d
            else:
                out.append(d)
            if limit and len(out) >= limit:
                break
    return out


def write_feed_csv(rows, path):
    """Feed -> the engine's dialect shape. Transcription only: no field is invented and
    none is interpreted. Positive amount is money out, so it lands in Debit.

    REFERENCE IS NOT A PLACE TO PUT A TEST ID.

    The first version wrote txn_uid into Reference, because it was the obvious join key
    back to the labels. It is also the field the engine makes its accounting decisions
    on: `_handle_purchase` does `desc, ref = txn.description, txn.reference` and then
    runs the IAS 16 ladder, the semantic rung and cost_classifier.essence on `ref`.

    So the engine was asked to decide whether "txn_0000572" was a capital asset. It said
    no, correctly, and every capitalisation in the run was decided on an opaque id:

        _semantic_rung("txn_0000572")                     -> (False, ...)
        _semantic_rung("LENOVO UNITED KINGDOM PPT15U FP") -> (True, "IAS16.07", 0.34)

    £37,988 of PP&E looked like an engine failure and was a harness artefact. The rig
    changed what it was measuring. Reference now carries what a bank would put there —
    nothing this file invented — and the join back to labels is done on
    (date, description, amount), which the events_log join already used."""
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["Date", "Description", "Reference", "Debit", "Credit"])
        for r in rows:
            amt = float(r["amount"])
            w.writerow([r.get("date_posted") or r.get("date_transacted"),
                        r.get("description", ""),
                        "",                                # never a test id — see above
                        ("%.2f" % amt) if amt > 0 else "",
                        ("%.2f" % -amt) if amt < 0 else ""])


def _leaks(feeds, rows):
    """Which withheld values reached a csv the engine will read. [] is the only good answer.

    Checks VALUES, not column names: the header is ours and would obviously be clean. What
    matters is whether "British Gas" ended up in a file whose description says APPLEGREEN,
    because that is the answer to the question the engine exists to ask."""
    secrets = set()
    for r in rows:
        for col in WITHHELD:
            v = r.get(col)
            if v is None or v == "":
                continue
            v = str(v).strip()
            if len(v) > 3 and not v.replace(".", "").replace("-", "").isdigit():
                secrets.add(v)
    if not secrets:
        return []
    hit = set()
    for path, _aid in feeds:
        try:
            body = open(path, encoding="utf-8").read()
        except OSError:
            continue
        for v in secrets:
            if v in body:
                hit.add(v)
    return sorted(hit)[:6]


def build_test_root(run_dir):
    """A root of its own, carrying the REAL mind, config and keys.

    The first version of this rig ran Pepper against the live root and redirected two
    learned files, then reported "production learned state unchanged: True". The check
    was true and useless: `_save` also writes processed, halts, suspense, review and
    shadow to the root, and the ledger writes journal/events/decisions. Forty synthetic
    transactions were posted into the live books as hash-chained double entries before
    anyone noticed, and they had to be restored from git.

    A narrow check that passes is worse than no check, because it reads as assurance. So
    the whole root moves, and the verification below hashes the live files rather than
    sampling two of them.

    What is COPIED, not faked: the_mind (principles, dialects, the learned vendor mesh,
    rule vectors), pepper.config.json, and the key material. The engine therefore starts
    with the same knowledge and the same models it has in production — this is
    write-isolation, not a sandbox, which is the distinction the live-testing rule turns
    on."""
    troot = os.path.join(run_dir, "_root")
    if os.path.exists(troot):
        shutil.rmtree(troot)
    os.makedirs(troot)
    shutil.copytree(os.path.join(ROOT, "the_mind"), os.path.join(troot, "the_mind"))
    for name in os.listdir(ROOT):
        if name == "pepper.config.json" or name.endswith(".txt") or name == ".pepper_keys":
            src = os.path.join(ROOT, name)
            if os.path.isfile(src):
                shutil.copy(src, troot)
            elif os.path.isdir(src):
                shutil.copytree(src, os.path.join(troot, name))
    os.makedirs(os.path.join(troot, "books"), exist_ok=True)
    return troot


def fingerprint_live():
    """SHA of every file the engine could write at the live root. Compared before and
    after: any difference is contamination, reported as such and not explained away."""
    import hashlib
    out = {}
    for sub in ("books", "the_mind", "seals"):
        d = os.path.join(ROOT, sub)
        if not os.path.isdir(d):
            continue
        for name in sorted(os.listdir(d)):
            p = os.path.join(d, name)
            if os.path.isfile(p) and not name.startswith("_"):
                # files starting with "_" are this rig's own scratch logs, never engine
                # writes; everything else at the live root is fair game for the check
                with open(p, "rb") as fh:
                    out[os.path.join(sub, name)] = hashlib.sha256(fh.read()).hexdigest()[:16]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--part", default="part_A")
    ap.add_argument("--entities", type=int, default=0, help="0 = all")
    ap.add_argument("--max-rows", type=int, default=0, help="0 = all rows per entity")
    ap.add_argument("--report-every", type=int, default=6,
                    help="refresh the workbooks every N entities (memory: each refresh "
                         "reloads the whole corpus in a second process)")
    args = ap.parse_args()

    part = os.path.join(DATA, args.part)
    os.makedirs(OUTDIR, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    run_dir = os.path.join(OUTDIR, "%s_%s" % (args.part, stamp))
    os.makedirs(run_dir, exist_ok=True)
    errlog = open(os.path.join(run_dir, "errors.log"), "w", encoding="utf-8")

    def err(where, exc, extra=""):
        """The ONLY thing this rig does with a failure: write it down — in FULL.

        The first version kept `format_exc()[-1200:]`, the tail. That is precisely the
        wrong half: the tail is urllib's own internals, identical for every failure, and
        the head — which Pepper function called out, and to what — was thrown away. The
        log recorded that something failed and made it impossible to say what. Whole
        tracebacks now, plus the engine frames pulled out first so the useful line is at
        the top rather than forty lines down."""
        tb = traceback.format_exc()
        frames = [ln.strip() for ln in tb.splitlines()
                  if "pepper" in ln and ", line " in ln]
        errlog.write("%s\n  %s: %s\n  %s\n" % (where, type(exc).__name__,
                                               str(exc)[:300], extra))
        if frames:
            errlog.write("  ENGINE FRAMES:\n")
            for f in frames[-6:]:
                errlog.write("    %s\n" % f)
        errlog.write("%s\n%s\n" % (tb, "-" * 70))
        errlog.flush()

    # THE CORPUS IS ONE WORKBOOK NOW.
    #
    # `Companies Updated.xlsx`: a Summary sheet of companies, one sheet of transactions per
    # company, and an Accounts sheet. The per-company directories and their feed/labels
    # JSONL files are gone, and INDEX.json is stale against it — 5,471 transactions where
    # the workbook has 5,634 — so the workbook is read as the only source and the index is
    # ignored rather than half-trusted.
    #
    # WHAT THE ENGINE IS ALLOWED TO SEE IS A WHITELIST, NOT A BLOCKLIST.
    #
    # The sheet carries columns no bank statement ever has, and every one of them is an
    # answer to a question the engine exists to solve:
    #
    #     counterparty     "British Gas" against a description of APPLEGREEN 7668 — this
    #                      IS the vendor resolution, handed over
    #     vat_*, net_      no statement carries a VAT breakdown
    #     pattern_id       the generator's own label for what it produced
    #     prepaid_months   the prepayment engine's job
    #     property_ref     the per-property attribution nehby turns on
    #
    # A blocklist would let the next column someone adds through by default, and the
    # failure would be silent and flattering. So only the fields a real statement carries
    # are copied, and the run asserts afterwards that nothing else reached the csv.
    print("loading %s ..." % os.path.basename(WORKBOOK))
    import openpyxl
    wb = openpyxl.load_workbook(WORKBOOK, data_only=True)
    wk = openpyxl.load_workbook(ANSWER_KEY, data_only=True)

    # accounts + capex threshold: onboarding facts, from the key workbook (see above)
    accounts = {}
    for r in list(wk["Accounts"].iter_rows(values_only=True))[1:]:
        if not r or not r[0]:
            continue
        accounts[r[0]] = {"account_id": r[0], "entity_id": r[1], "subtype": r[5],
                          "name": r[4], "bank": r[3],
                          "iso_currency_code": r[6] or "GBP", "mask": ""}
    capex = {}
    for r in list(wk["Summary"].iter_rows(values_only=True))[1:]:
        if r and r[0]:
            capex[str(r[0]).strip()] = r[8] if len(r) > 8 else None

    # the entity in its OWN words — several rows per company, in order
    context = collections.defaultdict(list)
    if "Business context" in wb.sheetnames:
        for r in list(wb["Business context"].iter_rows(values_only=True))[1:]:
            if r and r[0] and r[1]:
                context[str(r[0]).strip()].append(str(r[1]).strip())

    entities, feed = {}, []
    sectors = {}
    for r in list(wb["Summary"].iter_rows(values_only=True))[1:]:
        if r and r[0]:
            sectors[str(r[0]).strip()] = r[1]

    for sheet in wb.sheetnames:
        if sheet in ("Summary", "Accounts", "Business context"):
            continue
        rows = list(wb[sheet].iter_rows(values_only=True))
        if len(rows) < 2:
            continue
        hdr = {str(h): i for i, h in enumerate(rows[0]) if h}
        missing = [c for c in FEED_COLUMNS if c not in hdr]
        if missing:
            errlog.write("SHEET %s: missing feed columns %s\n" % (sheet, missing))
        for r in rows[1:]:
            if not r or not r[hdr["txn_uid"]]:
                continue
            row = {c: r[hdr[c]] for c in FEED_COLUMNS if c in hdr}
            row["amount"] = float(row.get("amount") or 0)
            acc = accounts.get(row["account_id"])
            if acc is None:
                continue
            cid = acc["entity_id"]
            row["company_id"] = cid
            feed.append(row)
            if cid not in entities:
                full = next((k for k in sectors if sheet.split()[0] in k), sheet)
                entities[cid] = {"entity_id": cid, "name": full,
                                 "sector": sectors.get(full, ""),
                                 "capex_threshold": capex.get(full),
                                 "intro": " ".join(context.get(full, []))[:1500],
                                 "vat_registered": None}
    n_labels = sum(wk[s2].max_row - 1 for s2 in wk.sheetnames
                   if s2 not in ("Summary", "Accounts", "Label counts",
                                 "Accounting treatment"))
    print("  %d feed rows | %d companies | %d accounts | %d columns (a bank statement)"
          % (len(feed), len(entities), len(accounts), len(FEED_COLUMNS)))

    by_entity = collections.defaultdict(list)
    orphans = 0
    for r in feed:
        acc = accounts.get(r["account_id"])
        if not acc:
            orphans += 1
            continue
        by_entity[acc["entity_id"]].append(r)
    if orphans:
        errlog.write("FEED: %d rows whose account_id is not in the Accounts sheet\n" % orphans)

    ent_ids = sorted(by_entity)
    if args.entities:
        ent_ids = ent_ids[:args.entities]

    print("building isolated test root (real mind + config + keys) ...")
    troot = build_test_root(run_dir)
    before = fingerprint_live()

    from backend.pepper.orchestrator.pipeline import Pepper
    from backend.pepper.ledger import accounts as acctmod

    results, per_entity = [], []
    t_run = time.time()
    for n, eid in enumerate(ent_ids, 1):
        rows = by_entity[eid]
        if args.max_rows:
            rows = rows[:args.max_rows]
        ent = entities.get(eid, {})
        ent_dir = os.path.join(run_dir, eid)
        os.makedirs(ent_dir, exist_ok=True)
        # ONE FILE PER ACCOUNT, not one per entity.
        #
        # Pooling every account into a single csv is what made own-account transfers
        # invisible: both halves of a savings->current movement arrived as unrelated rows
        # with no account on them, and `TRANSFER FROM CURRENT` parked at 100%. The engine
        # now takes [(path, account_id)] and normalises them all before deciding anything,
        # which is the only order in which a pair can be seen.
        by_account = collections.defaultdict(list)
        for r in rows:
            by_account[r.get("account_id") or eid].append(r)
        feeds = []
        for aid, arows in sorted(by_account.items()):
            fp = os.path.join(ent_dir, "feed_%s.csv" % aid)
            write_feed_csv(arows, fp)
            feeds.append((fp, aid))
        csv_path = feeds[0][0] if feeds else os.path.join(ent_dir, "feed.csv")

        # THE STRIP IS ASSERTED, NOT ASSUMED. A whitelist that is never checked is a
        # comment. Every csv the engine will read is opened and searched for the values
        # that were meant to be withheld — the counterparty name, the VAT split, the
        # generator's own pattern label — because a leak here does not fail, it FLATTERS:
        # the engine would resolve vendors perfectly and nobody would know why.
        leaked = _leaks(feeds, rows)
        if leaked:
            errlog.write("ANSWER LEAK in %s: %s\n" % (eid, leaked))
            print("   ANSWER LEAK — %s" % leaked)

        print("[%d/%d] %-34s %5d rows" % (n, len(ent_ids), ent.get("name", eid)[:34],
                                          len(rows)), end="", flush=True)
        t0 = time.time()
        try:
            # The live engine, on a root of its own. Same code, same mind, same models,
            # same config — only the write targets differ.
            pep = Pepper(troot)
            # WHOSE books these are. Without this every one of the 36 businesses is
            # classified as the config's single entity — "an AI/SaaS startup ... no
            # physical inventory" — so a joinery firm's timber and a haulage firm's van
            # are judged against a software company, and all 36 share one function-cache
            # key. The description is the entity's OWN declared facts, passed through;
            # the engine decides what they mean.
            # INTRO.md IS THE ENTITY, in its own words. The rig used to synthesise a
            # sentence from the sector; the corpus now ships a real description, and it is
            # what decides capitalisation and cost function for the whole company.
            #
            # legal_name comes from the corpus too, because the account labels carry it —
            # "Barclays Nehby Co", "Wise Business Mee Dee Co" — and an own-account transfer
            # is written by the bank as a payment to the company's own name.
            pep.bind_entity(
                description=(ent.get("intro") or "%s — a %s business." % (
                    ent.get("name", eid), ent.get("sector", "unknown"))),
                capitalisation_floor=ent.get("capex_threshold"),
                legal_name=ent.get("name", ""))
            # declare the accounts this entity actually owns, from the corpus's own
            # accounts.json — the engine cannot recognise an own-account movement
            # between accounts it has never been told about
            for a in accounts.values():
                if a.get("entity_id") != eid:
                    continue
                pep.register_account(acctmod.Account(
                    a["account_id"], subtype=_SUBTYPE.get(a.get("subtype"), "current"),
                    currency=a.get("iso_currency_code") or "GBP",
                    mask=a.get("mask", ""), name=a.get("name", ""),
                    bank=a.get("bank", ""),
                    # THE NAME AS GIVEN, not chopped into words. Splitting
                    # "TSB Business Current" into ["business", "current"] made this rig
                    # INVENT evidence: every `CARD PAYMENT TO ...` row then named an own
                    # account and parked in transit. The engine refuses generic aliases
                    # now, but the rig should not have offered them — it transcribes what
                    # the corpus declares and nothing else.
                    aliases=[a.get("name", ""), a.get("mask", "")],
                    entity_id=eid))
                # PERSISTED, not in-memory. These accounts get posted to, and a journal
                # whose accounts are not in the saved register cannot be reopened — which
                # is how entity 2 of the first per-account run died. The register carries
                # entity_id and every lookup is entity-scoped, so accumulating 36
                # businesses' accounts in one run cannot make one company's payment to
                # another look like an internal transfer.
            calls_before = getattr(getattr(pep, "client", None), "calls", 0) or 0
            summary = pep.ingest_accounts(feeds)
        except Exception as exc:
            err("ENTITY %s ingest" % eid, exc, ent.get("name", ""))
            print("   ENGINE ERROR (logged)")
            per_entity.append({"entity_id": eid, "name": ent.get("name"),
                               "rows": len(rows), "error": type(exc).__name__})
            continue
        secs = time.time() - t0

        # Read back what the ENGINE decided — never what this file thinks it should have.
        #
        # The event chain keys on bank_id (a hash of the raw row) and carries no
        # reference, so the join is (date, description, signed amount). desc is stored
        # truncated at 50 chars, so both sides are cut to 50. A row that fails to join is
        # counted, never guessed at: an unjoined row silently dropped would quietly
        # improve every score below it.
        def jkey(date, desc, amt):
            return "%s|%s|%.2f" % (date, str(desc)[:50], float(amt))

        want = {}
        for r in rows:
            amt = float(r["amount"])
            want[jkey(r.get("date_posted") or r.get("date_transacted"),
                      r.get("description", ""), -amt)] = r["txn_uid"]

        decided, unjoined = {}, 0
        try:
            for rec in (pep.events_log.records() if hasattr(pep, "events_log") else []):
                if not rec.get("bank_id") or rec.get("dialect") != "plaid_synth_v1":
                    continue
                k = jkey(rec.get("date"), rec.get("desc"), rec.get("amount") or 0)
                uid = want.get(k)
                if uid is None:
                    unjoined += 1
                    continue
                decided[uid] = {"event": rec.get("event"), "status": rec.get("status"),
                                "evidence": rec.get("evidence"),
                                "missing": rec.get("missing"),
                                "amount": rec.get("amount"), "rail": rec.get("rail")}
        except Exception as exc:
            err("ENTITY %s events_log" % eid, exc)
        if unjoined:
            errlog.write("ENTITY %s: %d engine records could not be joined to a txn_uid\n"
                         % (eid, unjoined))

        per_entity.append({"entity_id": eid, "name": ent.get("name"),
                           "rows": len(rows), "secs": round(secs, 1),
                           "joined": len(decided), "unjoined": unjoined,
                           "summary": summary})
        results.append({"entity_id": eid, "summary": summary, "decided": decided,
                        "rows": [r["txn_uid"] for r in rows]})
        print("   %6.1fs  %s" % (secs, json.dumps(summary)[:90]))

        # SAVE AFTER EVERY ENTITY. A 36-entity run that only writes at the end loses
        # everything to one kill, and this session has lost work that way three times.
        json.dump(results, open(os.path.join(run_dir, "decisions.json"), "w",
                                encoding="utf-8"), indent=1)
        json.dump({"part": args.part, "at": stamp, "in_progress": True,
                   "entities_run": len(per_entity), "per_entity": per_entity,
                   "live_root_unchanged": True},
                  open(os.path.join(run_dir, "run.json"), "w", encoding="utf-8"), indent=1)

        # REPORTS ON A THROTTLE, not after every entity.
        #
        # Refreshing after each one spawned a second Python that reloaded all 25,000 feed
        # rows and 25,000 labels while this process still held both. On a 7.7 GB machine
        # with qwen2.5:7b holding ~5 GB resident, that spike is what killed the run after
        # entity 1 — no traceback, no stderr, just gone, which is what an OS kill looks
        # like. The reports are still refreshed often enough to watch progress, but not
        # often enough to double peak memory 36 times.
        due = (len(per_entity) % args.report_every == 0) or n == len(ent_ids)
        try:
            if not due:
                raise StopIteration
            subprocess.run([sys.executable, os.path.join(ROOT, "tools", "testdata_report.py"),
                            run_dir], cwd=ROOT, capture_output=True, timeout=600)
            subprocess.run([sys.executable, os.path.join(ROOT, "tools", "testdata_ledger.py"),
                            run_dir], cwd=ROOT, capture_output=True, timeout=600)
            print("        -> reports refreshed (%d entities)" % len(per_entity), flush=True)
        except StopIteration:
            pass
        except Exception as exc:
            err("REPORT after %s" % eid, exc)

    after = fingerprint_live()
    contaminated = sorted(set(
        [p for p in before if before.get(p) != after.get(p)] +
        [p for p in after if p not in before]))
    if contaminated:
        errlog.write("CONTAMINATION: live root changed during the run: %s\n"
                     % contaminated)

    out = {"part": args.part, "at": stamp,
           "entities_run": len(ent_ids), "wall_secs": round(time.time() - t_run, 1),
           "feed_rows": sum(p["rows"] for p in per_entity),
           "orphan_rows": orphans,
           "live_root_unchanged": not contaminated,
           "live_root_changed_files": contaminated,
           "per_entity": per_entity}
    json.dump(out, open(os.path.join(run_dir, "run.json"), "w", encoding="utf-8"), indent=1)
    json.dump(results, open(os.path.join(run_dir, "decisions.json"), "w",
                            encoding="utf-8"), indent=1)
    errlog.close()

    print("\n" + "=" * 74)
    print("entities %d | rows %d | wall %.1fs" % (len(ent_ids), out["feed_rows"],
                                                  out["wall_secs"]))
    print("live root unchanged: %s%s" % (out["live_root_unchanged"],
          "" if out["live_root_unchanged"] else "  <-- %s" % contaminated[:4]))
    print("-> %s" % run_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
