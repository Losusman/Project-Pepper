"""Pepper CLI — run the bookkeeper as a system.

    py backend/pepper/main.py invoices samples/invoices.json    Path 1: open payables
    py backend/pepper/main.py contracts <contracts.json>        Path 3: IFRS 15 five-step engine
    py backend/pepper/main.py ingest samples/statement_2026Q1.csv
    py backend/pepper/main.py close [YYYY-MM-DD]                temporal tick + invariants
    py backend/pepper/main.py statements [YYYY-MM-DD]
    py backend/pepper/main.py verify | status
    py backend/pepper/main.py audit [outdir]                    hash-chained evidence pack
    py backend/pepper/main.py frontview                         writes frontview.html
    py backend/pepper/main.py answer <counterparty> k=v ...     answer a halt (user evidence)
    py backend/pepper/main.py suspense                          open (unproven) bank lines
    py backend/pepper/main.py resolve <bank_id> <EVENT|Acct>    reclassify a suspense item
    py backend/pepper/main.py register [out.csv]                per-transaction register (chains)
    py backend/pepper/main.py reconcile <statement>             balance PROOF + gap explanation
    py backend/pepper/main.py reverse <ref> [reason]            mirror-entry correction (no deletes)
    py backend/pepper/main.py stripe-sync [tenant]              itemize processor batches (IFRS 15)
    py backend/pepper/main.py paypal-sync [start] [end]         itemize PayPal (own clearing)
    py backend/pepper/main.py email-mint [tenant]               unique invoice-in address
    py backend/pepper/main.py email-in <msg.json>               feed one email (test/manual)
    py backend/pepper/main.py email-confirm <draft> [k=v...]    confirm a parked email invoice
    py backend/pepper/main.py corroborate                       run the evidence triangle
    py backend/pepper/main.py model-eval [out.jsonl]            freeze the per-task eval corpus
    py backend/pepper/main.py liveness                          has each component EVER fired?
    py backend/pepper/main.py llm-status                        switchboard routing + evidence state
    py backend/pepper/main.py whatsapp-test [phone]             preflight + first live message
    py backend/pepper/main.py ask-suspense <bank_id|--all-material> [phone]   WhatsApp ask
    py backend/pepper/main.py messaging-status                  question states
    py backend/pepper/main.py serve [port]                      OAuth + webhook surface (behind TLS)
    py backend/pepper/main.py api [port] [--root DIR] [--writes]   read API + web app
    py backend/pepper/main.py stripe-disconnect [tenant]        deauthorize a connection
    py backend/pepper/main.py mesh                              vendor-mesh + learner report
    py backend/pepper/main.py mesh-heal [n]                     re-enrich stuck vendor profiles
    py backend/pepper/main.py mesh-confirm <ckey>               human-confirm -> PROVEN + locked
    py backend/pepper/main.py secure-keys                       encrypt API keys (DPAPI store)
    py backend/pepper/main.py key-export [file]                 root key -> hex file (move runtimes)
    py backend/pepper/main.py key-import <hexfile>              re-protect key on this machine

State persists under the_mind/ and books/ — every run continues the same books.
The journal + decision log are HMAC hash chains; close SEALS the books and anchors the
seal externally (git + RFC 3161 timestamp token in seals/).
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass        # console encoding is cosmetic; the books do not depend on it

from backend.pepper.orchestrator.pipeline import Pepper  # noqa: E402
from backend.pepper.mesh import vendor_mind as vm        # noqa: E402


def _coerce(v):
    low = str(v).lower()
    if low in ("true", "false"):
        return low == "true"
    try:
        return int(v)
    except ValueError:
        try:
            return float(v)
        except ValueError:
            return v


_CSS = ("body{font-family:Segoe UI,Arial,sans-serif;background:#111418;color:#dde3ea;margin:0;padding:24px}"
        "h1{font-size:20px}h2{font-size:15px;color:#9ecbff;margin-top:28px}"
        ".ok{color:#7ee787}.bad{color:#ff7b72}.muted{color:#8b949e}"
        "table{border-collapse:collapse;margin-top:6px}td,th{padding:3px 12px;border-bottom:1px solid #2a2f36;"
        "font-size:13px;text-align:left}pre{background:#161b22;padding:14px;border-radius:8px;font-size:12px;"
        "overflow-x:auto}.chip{display:inline-block;background:#1f2630;border-radius:10px;padding:2px 10px;"
        "margin:2px;font-size:12px}")


def frontview(p):
    s = p.snapshot()
    rows = []
    rows.append("<h1>Pepper — Frontview</h1>")
    rows.append("<div>" + "".join(
        "<span class='chip'>%s: <b>%s</b></span>" % kv for kv in [
            ("journal entries", s["journal_entries"]), ("bank lines", s["processed_bank_lines"]),
            ("learner events", s["learner_events"]), ("learner vendors", s["learner_vendors"]),
            ("decision records", s["decision_records"]),
            ("chain", "intact" if s["chain_intact"] else "BROKEN"),
            ("knowledge pack", s["knowledge_pack"]), ("semantic", s["semantic"]),
            ("deferred (IAS 21)", s["deferred"])]) + "</div>")
    rows.append("<h2>Invariants (the books that refuse to lie)</h2><table>")
    for name, ok, detail in s["checks"]:
        rows.append("<tr><td>%s</td><td class='%s'>%s</td><td class='muted'>%s</td></tr>"
                    % (name, "ok" if ok else "bad", "OK" if ok else "FAIL", detail))
    rows.append("</table>")
    rows.append("<h2>Immune system — flags for review (never blocks a posting)</h2>")
    if s["review_tail"]:
        rows.append("<table><tr><th>counterparty</th><th>kind</th><th>detail</th><th>amount</th></tr>")
        for f in s["review_tail"]:
            rows.append("<tr><td>%s</td><td class='bad'>%s</td><td class='muted'>%s</td><td>%s</td></tr>"
                        % (f["counterparty"], f["kind"], f["detail"], f.get("amount") or ""))
        rows.append("</table>")
    else:
        rows.append("<p class='ok'>no anomalies flagged</p>")
    rows.append("<h2>Review queue — the kernel wants a fact (shadow)</h2>")
    if s["halts"]:
        rows.append("<table><tr><th>transaction</th><th>counterparty</th><th>missing</th><th>answer via CLI</th></tr>")
        for bid, h in s["halts"].items():
            rows.append("<tr><td>%s</td><td>%s</td><td>%s</td>"
                        "<td class='muted'>py backend/pepper/main.py answer %s %s=...</td></tr>"
                        % (h["desc"], h["counterparty"], ", ".join(h["missing"]),
                           h["counterparty"], (h["missing"] or ["fact"])[0]))
        rows.append("</table>")
    else:
        rows.append("<p class='ok'>empty — no unanswered questions</p>")
    rows.append("<h2>Payables</h2><p>roll-forward: raised %(invoices_raised)s − paid %(payments)s "
                "= closing %(closing)s <span class='muted'>(direct purchases %(direct_purchases_memo)s)</span></p>"
                % s["rollforward"])
    rows.append("<p>aging: " + " | ".join("%s <b>%s</b>" % kv for kv in s["aging"].items()) + "</p>")
    rows.append("<h2>Kernel shadow (last %d)</h2><table>" % len(s["shadow_tail"]))
    for sh in s["shadow_tail"]:
        rows.append("<tr><td>%s</td><td>%s</td><td class='muted'>%s</td></tr>"
                    % (sh["desc"], sh["kernel"], ", ".join(sh.get("missing", []))))
    rows.append("</table>")
    rows.append("<h2>Financial statements</h2><pre>%s</pre>" % p.statements())
    html = "<!doctype html><meta charset='utf-8'><title>Pepper</title><style>%s</style>%s" % (_CSS, "".join(rows))
    out = os.path.join(ROOT, "frontview.html")
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(html)
    return out


def main(argv):
    if not argv:
        print(__doc__)
        return 0
    cmd, args = argv[0], argv[1:]
    from backend.pepper.governance import crypto as _crypto
    if cmd == "key-export":
        out = _crypto.export_secret(ROOT, args[0] if args else None)
        print("root key written to %s (hex, gitignored)." % out)
        print("Store it in your password manager, set PEPPER_HMAC_KEY on other "
              "runtimes,\nthen DELETE the file. It was not printed and will not be.")
        return 0
    if cmd == "key-import":
        n = _crypto.import_secret(ROOT, args[0])
        print("root key (%d bytes) re-protected for THIS machine -> .pepper.secret" % n)
        return 0
    try:
        p = Pepper(ROOT)
    except _crypto.KeyUnavailableError as e:
        print("BLOCKED: %s" % e)
        return 2
    if cmd == "invoices":
        print(json.dumps(p.capture_invoices(args[0]), indent=1))
    elif cmd == "ingest":
        print(json.dumps(p.ingest_statement(args[0]), indent=1))
    elif cmd == "close":
        r = p.close(args[0] if args else None)
        print("closed as of %s — %d schedule legs posted" % (r["as_of"], r["legs_posted"]))
        for name, ok, detail in r["checks"]:
            print("  %-46s %s  (%s)" % (name, "OK" if ok else "FAIL", detail))
        print("  SEAL %s | RFC3161: %s | git: %s" % (r["seal"], r["tsa"],
              (r["git"] or {}).get("sha") if r["git"] else "n/a"))
    elif cmd == "statements":
        print(p.statements(args[0] if args else None))
    elif cmd == "verify":
        for name, ok, detail in p.verify():
            print("  %-46s %s  (%s)" % (name, "OK" if ok else "FAIL", detail))
    elif cmd == "status":
        s = p.snapshot()
        for k in ("journal_entries", "processed_bank_lines", "learner_events", "learner_vendors",
                  "decision_records", "event_records", "suspense_open", "chain_intact",
                  "unenriched_vendors", "enrich_failures",
                  "knowledge_pack", "semantic", "secret_storage", "seals", "last_seal_token",
                  "deferred", "review_flags"):
            print("  %-22s %s" % (k, s[k]))
        print("  %-22s %d open question(s)" % ("halts", len(s["halts"])))
        for w in s.get("event_lint", []):
            print("  event-registry lint:  %s" % w)
    elif cmd == "contracts":
        print(json.dumps(p.capture_contracts(args[0]), indent=1))
    elif cmd == "api":
        from backend.pepper.web import api as web_api
        flags = [a for a in args if a.startswith("--")]
        rest = [a for a in args if not a.startswith("--")]
        root = ROOT
        for f in flags:
            if f.startswith("--root="):
                root = os.path.abspath(f.split("=", 1)[1])
        if "--root" in args:                       # also accept "--root DIR"
            i = args.index("--root")
            if i + 1 < len(args):
                root = os.path.abspath(args[i + 1])
                rest = [a for a in rest if a != args[i + 1]]
        # --root latest  ->  follow the newest test-run root, re-resolved per request,
        # so "start the dashboard, then run the corpus" works without a restart.
        follow = "--follow" in flags or root == os.path.abspath("latest")
        if follow:
            root = ROOT
        web_api.serve(root, int(rest[0]) if rest else 8790,
                      allow_writes="--writes" in flags, follow=follow)
    elif cmd == "serve":
        from backend.pepper.integrations.stripe.oauth import OAuthConnector
        from backend.pepper.integrations.stripe import routes as oauth_server
        if not (p.cfg.stripe_client_id and p.cfg.base_url):
            print("set base_url and stripe_client_id in pepper.config.json first")
            return 1
        conn = OAuthConnector(ROOT, client_id=p.cfg.stripe_client_id,
                              base_url=p.cfg.base_url, secret=p.secret)
        oauth_server.serve(conn, lambda: Pepper(ROOT),
                           int(args[0]) if args else 8788)
    elif cmd == "stripe-disconnect":
        from backend.pepper.integrations.stripe.oauth import OAuthConnector
        conn = OAuthConnector(ROOT, client_id=p.cfg.stripe_client_id,
                              base_url=p.cfg.base_url or "https://localhost",
                              secret=p.secret)
        print(json.dumps(conn.disconnect(args[0] if args else "default")))
    elif cmd == "model-eval":
        from backend.pepper.navigator import model_eval
        extras = [a for a in args if os.path.isdir(a)]
        default_sandbox = os.path.join(ROOT, "output", "live_test3_root")
        if not extras and os.path.isdir(default_sandbox):
            extras = [default_sandbox]                 # the richest corpus lives there
        r = model_eval.build(ROOT, None, extra_roots=extras)
        print("eval set frozen -> %s (%d items, %d roots)" % (r["path"], r["total"],
                                                              1 + len(extras)))
        for task, n in sorted(r["by_task"].items(), key=lambda kv: -kv[1]):
            print("  %-20s %d" % (task, n))
    elif cmd == "model-shadow":
        print("model-shadow was REMOVED.\n"
              "\n"
              "It evaluated a candidate by sending the SAME payload to a second model —\n"
              "including reply_interpret and question_word, the two lanes production\n"
              "deliberately refuses to send to the cloud. The harness that measured a\n"
              "model's fitness for private work was breaking that privacy to do it.\n"
              "\n"
              "Evidence still gates routing. books/model_shadow_report.json is read by\n"
              "the Switchboard exactly as before, and a license is still bound to the\n"
              "MODEL that earned it. Produce that report from a testing run on data you\n"
              "control — not from a live shadow over customer traffic.")
        return 1
    elif cmd == "liveness":
        from backend.pepper.governance import liveness as lv
        r = lv.report(ROOT)
        print("%-30s %-11s %8s  %s" % ("COMPONENT", "EXPECT", "FIRED", "WHAT IT DOES"))
        print("-" * 104)
        for name, expect, n, why in r["rows"]:
            flag = ""
            if n == 0 and expect in (lv.ALWAYS, lv.EXPECTED):
                flag = "  <-- DEAD?"
            elif n == 0 and expect == lv.OCCASIONAL:
                flag = "  <-- silent"
            print("%-30s %-11s %8d  %s%s" % (name, expect, n, why[:46], flag))
        print()
        if r["dead"]:
            print("DEAD — expected to fire and never has:")
            for name, _e, _n, why in r["dead"]:
                print("  %-28s %s" % (name, why))
        print("%d components | %d dead | %d silent (occasional, plausible)"
              % (len(r["rows"]), len(r["dead"]), len(r["quiet"])))
        return 1 if r["dead"] else 0
    elif cmd == "llm-status":
        c = p.client
        if c is None:
            print("no LLM configured (offline mode)")
        elif hasattr(c, "status"):
            print(json.dumps(c.status(), indent=1))
        else:
            print("plain client: %s" % getattr(c, "model", type(c).__name__))
    elif cmd == "whatsapp-test":
        from backend.pepper.messaging import whatsapp as wa
        phone = args[0] if args else p.cfg.whatsapp_recipient
        missing = [k for k, v in
                   (("whatsapp_phone_number_id", p.cfg.whatsapp_phone_number_id),
                    ("recipient (arg or config)", phone),
                    ("whatsapp_verify_token", p.cfg.whatsapp_verify_token)) if not v]
        from backend.pepper.governance import crypto as _c
        if not _c.get_api_key(ROOT, "whatsapp_token"):
            missing.append("WhatsApp Token.txt")
        if not _c.get_api_key(ROOT, "whatsapp_app_secret"):
            missing.append("WhatsApp App Secret.txt (webhook signatures)")
        if missing:
            print("preflight incomplete — missing: " + ", ".join(missing))
            if "whatsapp_verify_token" in " ".join(missing) or "App Secret" in " ".join(missing):
                print("(send can still work; webhook verification needs them)")
        if p.cfg.whatsapp_phone_number_id and phone:
            r = wa.send_test(ROOT, p.cfg.whatsapp_phone_number_id, phone)
            print(json.dumps(r, indent=1))
            if r.get("ok"):
                print("check your phone. Reply anything to open the 24h session, "
                      "then: py backend/pepper/main.py ask-suspense --all-material")
    elif cmd == "ask-suspense":
        from backend.pepper.messaging.whatsapp import WhatsAppConnector
        conn = WhatsAppConnector(ROOT, phone_number_id=p.cfg.whatsapp_phone_number_id)
        phone = (args[1] if len(args) > 1 else p.cfg.whatsapp_recipient)
        if not (p.cfg.whatsapp_phone_number_id and phone):
            print("set whatsapp_phone_number_id + whatsapp_recipient in config first")
            return 1
        targets = [args[0]] if args and args[0] != "--all-material" else \
            [b for b, i in p.suspense.items() if i.get("state") == "open"
             and abs(float(i["amount"])) >= float(p.cfg.review_threshold)]
        for bid in targets:
            print(bid, json.dumps(conn.ask(p, bid, phone), default=str))
    elif cmd == "messaging-status":
        from backend.pepper.messaging.whatsapp import WhatsAppConnector
        conn = WhatsAppConnector(ROOT, phone_number_id=p.cfg.whatsapp_phone_number_id)
        for qid, q in sorted(conn.questions.items(), key=lambda kv: kv[1]["created"]):
            print("  %s %s %-16s %s -> %s" % (qid, q["created"][:16], q["status"],
                                              q["bank_id"][:10], q.get("answer", "")))
    elif cmd == "corroborate":
        from backend.pepper.revenue import corroborate
        print(json.dumps(corroborate.match(p), indent=1, default=str))
    elif cmd == "email-mint":
        from backend.pepper.ingestion.email_in import AddressRegistry
        reg = AddressRegistry(os.path.join(ROOT, "books", "email_addresses.json"),
                              p.cfg.inbound_email_domain or "in.invalid")
        addr = reg.mint(args[0] if args else "default")
        print("unique invoice address minted: %s" % addr)
        print("BCC it on outbound invoices; forward supplier invoices to it")
    elif cmd == "email-in":
        from backend.pepper.ingestion import email_in
        with open(args[0], encoding="utf-8") as fh:
            msg = json.load(fh)
        print(json.dumps(email_in.handle_email(p, msg), indent=1, default=str))
    elif cmd == "email-confirm":
        from backend.pepper.ingestion import email_in
        overrides = dict(kv.split("=", 1) for kv in args[1:])
        print(json.dumps(email_in.confirm_draft(p, args[0], overrides),
                         indent=1, default=str))
    elif cmd == "paypal-sync":
        from backend.pepper.governance import crypto
        from backend.pepper.processors import base as pbase
        from backend.pepper.processors.paypal import PayPalClient, PayPalDriver
        cid_, sec_ = crypto.get_api_key(ROOT, "paypal_id"), crypto.get_api_key(ROOT, "paypal_secret")
        if not (cid_ and sec_):
            print("no PayPal credentials — save your REST app id/secret as\n"
                  "'PayPal Client ID.txt' + 'PayPal Secret.txt', then run secure-keys")
            return 1
        from datetime import date as _d, timedelta as _td
        start = args[0] if args else (_d.today() - _td(days=31)).isoformat()
        end = args[1] if len(args) > 1 else _d.today().isoformat()
        env = getattr(p.cfg, "paypal_env", "live")
        r = pbase.sync(p, PayPalDriver(PayPalClient(cid_, sec_, env=env), start, end))
        for k, v in r.items():
            print("  %-28s %s" % (k, v))
    elif cmd == "stripe-sync":
        from backend.pepper.governance import crypto
        from backend.pepper.integrations.stripe import client as sc, sync as ss
        from backend.pepper.integrations.stripe.oauth import OAuthConnector
        conn = OAuthConnector(ROOT, client_id=p.cfg.stripe_client_id or "ca_none",
                              base_url=p.cfg.base_url or "https://localhost",
                              secret=p.secret)
        oauth_client = conn.client_for(args[0] if args else "default")
        if oauth_client is not None:                    # OAuth connection wins
            r = ss.sync(p, oauth_client)
            conn.mark_synced(args[0] if args else "default")
            for k, v in r.items():
                print("  %-22s %s" % (k, v))
            return 0
        key = crypto.get_api_key(ROOT, "stripe")
        if not key:
            print("no Stripe key — create a RESTRICTED READ-ONLY key (rk_...) in the "
                  "Stripe dashboard,\nsave it as 'Stripe Key.txt' at the project root, "
                  "then run: py backend/pepper/main.py secure-keys")
            return 1
        r = ss.sync(p, sc.StripeClient(key))
        for k, v in r.items():
            print("  %-22s %s" % (k, v))
        print("itemized truth captured — batch payouts now explain themselves")
    elif cmd == "reverse":
        did = p.reverse_entry(args[0], " ".join(args[1:]) or "founder correction")
        print("reversed under decision %s — original entry untouched, both chained" % did)
    elif cmd == "reconcile":
        r = p.reconcile(args[0])
        print("RECONCILIATION %s — %s" % ("PROVED" if r["proved"] else "GAP FOUND",
                                          r["equation"]))
        print("  statement: %d rows, open %s -> close %s (movement %s)"
              % (r["rows"], r["statement_open"], r["statement_close"],
                 r["statement_movement"]))
        g = r["gap"]
        print("  bank-side not in books: %d rows, %s" % (g["bank_side_not_in_books"]["count"],
                                                         g["bank_side_not_in_books"]["amount"]))
        for d, desc, amt in g["bank_side_not_in_books"]["examples"]:
            print("      %s  %-30s %s" % (d, desc, amt))
        print("  book-side not in bank: %s | duplicates in file: %d | balance breaks: %d"
              % (g["book_side_not_in_bank"], g["duplicate_source_rows"],
                 g["source_balance_breaks"]))
    elif cmd == "register":
        out = args[0] if args else os.path.join(ROOT, "books", "transaction_register.csv")
        n = p.transaction_register(out)
        print("full per-transaction register -> %s (%d transactions)" % (out, n))
    elif cmd == "mesh-confirm":
        t = p.mind.confirm(args[0])
        print("%s -> %s (locked)" % (args[0], t) if t else "unknown vendor: %s" % args[0])
    elif cmd == "mesh-heal":
        limit = int(args[0]) if args else 25
        if p.client is None:
            print("no LLM client available — cannot heal")
            return 1
        healed = failed = 0
        for ckey, rec in sorted(p.mind.by_ckey.items()):
            if healed + failed >= limit:
                break
            prof = rec.get("profile") or {}
            name = rec.get("canonical_name") or ckey
            if not p._unenriched(prof) or vm.looks_personal(name) or vm.looks_personal(name.upper()):
                continue
            try:
                better = p._enrich_fn({"country": "UK"})(name)
                if not p._unenriched(better):
                    p.mind.update_profile(ckey, {**prof, **better}, "deepseek-heal")
                    healed += 1
                    print("  healed %-30s -> %s" % (ckey[:30], better["business_type"]))
                else:
                    failed += 1
                    print("  not a merchant / no answer: %s" % ckey[:40])
            except Exception as e:
                failed += 1
                print("  FAILED %s (%s)" % (ckey[:40], type(e).__name__))
        left = sum(1 for r in p.mind.by_ckey.values()
                   if p._unenriched(r.get("profile")))
        print("healed %d | no-answer/failed %d | still unenriched %d | cost $%.4f"
              % (healed, failed, left, p.client.cost_estimate_usd()))
    elif cmd == "resolve":
        item = p.resolve_suspense(args[0], args[1])
        print("resolved: %s (%s) -> %s" % (item["desc"], item["amount"], item["resolved_as"]))
    elif cmd == "suspense":
        open_items = {k: v for k, v in p.suspense.items() if v.get("state") == "open"}
        if not open_items:
            print("suspense is empty — every bank line is a proven event")
        for bid, i in sorted(open_items.items(), key=lambda kv: kv[1]["date"]):
            print("  %s  %-11s %10s  %-34s %s" % (bid, i["date"], i["amount"], i["desc"][:34],
                                                  i["ask"]))
            print("      resolve with: py backend/pepper/main.py resolve %s <EVENT|Account>" % bid)
    elif cmd == "mesh":
        lint = p.mind.lint()
        rep = p.learner.report()
        print("VENDOR MESH — %d vendors, %d aliases | learner: %d observations, %d trusted"
              % (lint["vendors"], lint["aliases"], rep["observations"], len(rep["trusted"])))
        print("  identity evidence: %s | locked (immutable): %d"
              % (" | ".join("%s %d" % kv for kv in sorted(lint["tiers"].items())),
                 lint["locked"]))
        print("  learned IAS 16 cache: %d verdicts (%d corrupt line(s) skipped, %d poison refused)"
              % (len(p.ias16_cache.by_sig), p.ias16_cache.corrupt, p.ias16_cache.refused))
        if lint["top_alias_fanout"]:
            print("  canonicalisation wins (variants -> one vendor):")
            for ckey, n in lint["top_alias_fanout"]:
                print("    %-28s %d alias(es)" % (ckey, n))
        for key, label in (("token_collisions", "token collisions (prefix guard active)"),
                           ("person_vendors", "PEOPLE in the mesh (never LLM-enriched)"),
                           ("orphan_aliases", "orphan aliases")):
            v = lint[key]
            if v:
                items = list(v)[:8]
                print("  %s: %d  e.g. %s" % (label, len(v), ", ".join(map(str, items))))
        print("  unenriched vendors (no business_type yet): %d" % len(lint["unenriched"]))
        for vk in rep["rows"][:10]:
            print("    %-28s samples %-4d shadow %-4d hit %.0f%% %s"
                  % (vk["vendor"], vk["samples"], vk["shadow"], vk["hit_rate"] * 100,
                     "TRUSTED (no API)" if vk["trusted"] else ""))
    elif cmd == "secure-keys":
        from backend.pepper.governance import crypto
        names = crypto.secure_keys(ROOT)
        print("encrypted into .pepper.keys (DPAPI): %s" % ", ".join(names))
        print("the plaintext .txt files were left untouched — delete them yourself once happy")
    elif cmd == "audit":
        print("evidence pack -> %s" % p.audit_pack(args[0] if args else None))
    elif cmd == "frontview":
        print("frontview -> %s" % frontview(p))
    elif cmd == "answer":
        cp = args[0]
        facts = dict(kv.split("=", 1) for kv in args[1:])
        facts = {k: _coerce(v) for k, v in facts.items()}
        print(json.dumps(p.answer(cp, **facts), indent=1))
        print("stored — the kernel will use these as user-evidence facts on the next run")
    else:
        print(__doc__)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
