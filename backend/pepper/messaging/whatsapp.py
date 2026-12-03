"""WhatsApp suspense loop — the accountant in your pocket (founder's design).

    suspense item -> Pepper asks on WhatsApp (interactive list) -> owner taps an
    option -> [material: confirm step] -> resolve_suspense() -> chains record the
    human answer -> books clear

SAFETY RULES (non-negotiable, enforced structurally):
    - a reply can ONLY select from options PRE-REGISTERED on the question record;
      free text is recorded as evidence and never posts anything
    - the reply must come from the phone the question was sent to
    - questions are single-use and expire (default 48h)
    - material amounts require a second YES confirmation
    - inbound webhooks are signature-verified (X-Hub-Signature-256, app secret),
      constant-time, idempotent by message id
    - messages carry minimal data: amount, date, a short description — nothing else

Meta Cloud API: outbound POST graph.facebook.com/v20.0/<phone_number_id>/messages
(Bearer token from the key store); inbound webhook GET hub.challenge verification
+ POST message events. The founder's dashboard half: Meta app + WABA, phone number
id, access token ("WhatsApp Token.txt"), app secret ("WhatsApp App Secret.txt"),
webhook URL = https://<base_url>/webhooks/whatsapp with the configured verify token.
"""
import hashlib
import hmac
import json
import os
import secrets
import time
import urllib.request

from ..governance import crypto
from . import evidence

GRAPH = "https://graph.facebook.com/v20.0"
EXPIRY_HOURS = 48
MAX_OPTIONS = 9                                        # + OTHER = 10 list rows (Meta max)


def _http_json(url, payload, bearer):
    """POST JSON; on an API error return Meta's error body instead of raising —
    'recipient not in allowed list' and 'token expired' must reach the founder's
    terminal readable, not as a bare HTTPError (live-test lesson, pre-empted)."""
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(),
        headers={"Authorization": "Bearer " + bearer,
                 "Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read().decode())
        except Exception:
            return {"error": {"message": "HTTP %d" % e.code, "code": e.code}}


def api_error(resp):
    """Meta's error message from a response dict, or None if the send succeeded."""
    if isinstance(resp, dict) and resp.get("error"):
        err = resp["error"]
        return "%s (code %s%s)" % (err.get("message", "unknown"), err.get("code", "?"),
                                   ", " + err["error_data"]["details"]
                                   if isinstance(err.get("error_data"), dict)
                                   and err["error_data"].get("details") else "")
    return None


def verify_signature(payload, sig_header, app_secret):
    """X-Hub-Signature-256: sha256=<hmac over raw body with the app secret>."""
    if not (sig_header or "").startswith("sha256=") or not app_secret:
        return False
    body = payload if isinstance(payload, bytes) else payload.encode("utf-8")
    want = hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(want, sig_header[7:])


def challenge(params, verify_token):
    """Meta's GET verification handshake: echo hub.challenge iff the token matches."""
    if params.get("hub.mode") == "subscribe" \
            and params.get("hub.verify_token") == verify_token:
        return params.get("hub.challenge", "")
    return None


def _mask(phone):
    p = str(phone or "")
    return p[:4] + "***" + p[-3:] if len(p) > 7 else "***"


def send_test(root, phone_number_id, to_phone, transport=None):
    """Preflight: one plain text message, full API response surfaced. The FIRST live
    probe — before any suspense question — so setup errors are readable."""
    token = crypto.get_api_key(root, "whatsapp_token")
    if not token:
        return {"ok": False, "error": "no WhatsApp Token.txt / key-store entry"}
    t = transport or _http_json
    resp = t("%s/%s/messages" % (GRAPH, phone_number_id),
             {"messaging_product": "whatsapp", "to": to_phone, "type": "text",
              "text": {"body": "Pepper live test — reply anything to open the "
                               "session, then run ask-suspense."}}, token)
    err = api_error(resp)
    if err:
        return {"ok": False, "error": err}
    msgs = resp.get("messages") or [{}]
    return {"ok": True, "message_id": msgs[0].get("id", "?"), "to": _mask(to_phone)}


class WhatsAppConnector:
    def __init__(self, root, *, phone_number_id, transport=None):
        self.root = root
        self.phone_number_id = phone_number_id
        self.transport = transport or _http_json
        bk = os.path.join(root, "books")
        os.makedirs(bk, exist_ok=True)
        self._qpath = os.path.join(bk, "messaging_questions.jsonl")
        self.questions = {}
        self._seen_msgs = set()
        if os.path.exists(self._qpath):
            with open(self._qpath, encoding="utf-8") as fh:
                for line in fh:
                    try:
                        q = json.loads(line)
                        self.questions[q["question_id"]] = q     # last state wins
                    except Exception:
                        continue

    def _save_q(self, q):
        self.questions[q["question_id"]] = q
        with open(self._qpath, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(q, default=str) + "\n")

    # ---- the question (options come from the CHANNEL-AGNOSTIC evidence core) ----
    def ask(self, pepper, bank_id, to_phone):
        item = pepper.suspense.get(bank_id)
        if not item or item.get("state") != "open":
            return {"ok": False, "error": "no_open_suspense_item"}
        ok, why = evidence.askable(item)
        if not ok:                                     # torn rows carry no question a
            return {"ok": False, "error": why}         # human could possibly answer
        qid = "q" + secrets.token_hex(5)
        options = evidence.build_options(pepper, item)
        rows = [{"id": "%s|%s" % (qid, name),
                 "title": evidence.label(name)[:24]} for name in options]
        rows.append({"id": "%s|OTHER" % qid, "title": evidence.label("OTHER")[:24]})
        body = ("Pepper found %s on %s\n\"%s\"\nWhat was this?"
                % (item["amount"], item["date"], item["desc"][:32]))
        body = evidence.draft_question(pepper, item, body)   # DeepSeek WORDS, never decides
        payload = {"messaging_product": "whatsapp", "to": to_phone,
                   "type": "interactive",
                   "interactive": {"type": "list", "body": {"text": body},
                                   "action": {"button": "Choose",
                                              "sections": [{"title": "It was...",
                                                            "rows": rows}]}}}
        token = crypto.get_api_key(self.root, "whatsapp_token")
        if not token:
            return {"ok": False, "error": "whatsapp_token_not_configured"}
        try:
            resp = self.transport("%s/%s/messages" % (GRAPH, self.phone_number_id),
                                  payload, token)
        except Exception as e:
            return {"ok": False, "error": "send_failed:" + type(e).__name__}
        err = api_error(resp)
        if err:
            return {"ok": False, "error": "api: " + err}
        material = abs(float(item["amount"])) >= float(pepper.cfg.review_threshold)
        q = {"question_id": qid, "bank_id": bank_id, "recipient": str(to_phone),
             "status": "sent", "options": options, "material": material,
             "amount": item["amount"],
             "created": time.strftime("%Y-%m-%dT%H:%M:%SZ"),
             "expires_at": time.time() + EXPIRY_HOURS * 3600, "notes": []}
        self._save_q(q)
        pepper.events_log.append({"event": "SUSPENSE_QUESTION_SENT", "bank_id": bank_id,
                                  "channel": "whatsapp", "question": qid,
                                  "to": _mask(to_phone)})
        return {"ok": True, "question_id": qid, "options": options + ["OTHER"]}

    # ---- the reply ----
    def _confirm_msg(self, to_phone, q, choice):
        token = crypto.get_api_key(self.root, "whatsapp_token")
        body = ("Confirm: post %s (%s) as %s? Reply YES to confirm."
                % (q["bank_id"][:8], q.get("amount_hint", "material amount"),
                   choice.replace("_", " ").title()))
        self.transport("%s/%s/messages" % (GRAPH, self.phone_number_id),
                       {"messaging_product": "whatsapp", "to": to_phone,
                        "type": "text", "text": {"body": body}}, token)

    def _resolve(self, pepper, q, choice, actor, target=None):
        evidence.chain(pepper, "HUMAN_SUSPENSE_ANSWER", bank_id=q["bank_id"],
                       channel="whatsapp", answer=choice,
                       actor="user:" + _mask(actor), question=q["question_id"],
                       evidence_tier="HUMAN_CONFIRMED")
        # THE PERSON WHO REPLIED is who answered - checked and logged by the engine the
        # same way as a click in the web app. A phone that belongs to nobody on a set-up
        # company never reaches here (`evidence.authorize` escalates it).
        u = evidence.user_for(pepper, actor) or {}
        who = u.get("id") or ("system" if not getattr(pepper, "access", None) or
                              not pepper.access.configured() else "unknown:" + _mask(actor))
        if who == "system":
            who = "founder"
        try:
            with pepper.as_actor(who, "whatsapp"):
                pepper.resolve_suspense(q["bank_id"], target or choice)
        except PermissionError as e:
            q["status"] = "refused"
            self._save_q(q)
            return {"ok": False, "error": str(e)[:80]}
        except (KeyError, ValueError) as e:
            q["status"] = "failed:" + type(e).__name__
            self._save_q(q)
            return {"ok": False, "error": str(e)[:80]}
        q["status"] = "resolved"
        q["answer"] = choice
        self._save_q(q)
        return {"ok": True, "action": "resolved", "bank_id": q["bank_id"],
                "as": target or choice}

    def _escalate(self, pepper, q, choice, actor, reason):
        """A refused answer never posts and never disappears: chained, marked, and
        pushed to the escalation contact if one is configured."""
        evidence.chain(pepper, "HUMAN_ANSWER_REJECTED", bank_id=q["bank_id"],
                       channel="whatsapp", answer=choice, reason=reason,
                       actor="user:" + _mask(actor), question=q["question_id"])
        q["status"] = "escalated:" + reason
        self._save_q(q)
        esc = pepper.cfg.whatsapp_escalation_recipient
        token = crypto.get_api_key(self.root, "whatsapp_token")
        if esc and token:
            try:
                self.transport("%s/%s/messages" % (GRAPH, self.phone_number_id),
                               {"messaging_product": "whatsapp", "to": esc,
                                "type": "text",
                                "text": {"body": "Escalation: %s on %s answered '%s' "
                                                 "(%s). Review in Pepper."
                                                 % (_mask(actor), q["bank_id"][:10],
                                                    evidence.label(choice), reason)}},
                               token)
            except Exception as exc:
                # The escalation itself IS recorded below; only the notification failed.
                # Still worth saying so — an escalation nobody was told about is an
                # escalation that waits.
                self._delivery_failed(q, "escalation", exc)
        return {"ok": False, "action": "escalated", "error": reason}

    def _delivery_failed(self, question, kind, exc):
        """Record a message that did not reach the owner.

        Silence here is the worst kind: the queue shows a question asked, the owner never
        saw it, and the item waits on a person who does not know they were asked."""
        try:
            self.events_log.append({"event": "MESSAGE_UNDELIVERED", "kind": kind,
                                    "question_id": (question or {}).get("question_id"),
                                    "bank_id": (question or {}).get("bank_id"),
                                    "error": "%s: %s" % (type(exc).__name__, str(exc)[:120])})
        except Exception:
            pass          # the audit log itself is best-effort; the return value is not

    def handle_reply(self, pepper, msg):
        """One inbound message (already signature-verified): {id, from, list_reply_id
        | text}. Every rule from the safety list is enforced HERE."""
        mid = msg.get("id")
        if mid in self._seen_msgs:
            return {"ok": True, "action": "duplicate_ignored"}
        self._seen_msgs.add(mid)
        sender = str(msg.get("from", ""))
        reply_id, text = msg.get("list_reply_id"), (msg.get("text") or "").strip()

        if reply_id and "|" in reply_id:
            qid, choice = reply_id.split("|", 1)
            q = self.questions.get(qid)
            if not q:
                return {"ok": False, "error": "unknown_question"}
            if sender[-9:] != q["recipient"][-9:]:
                return {"ok": False, "error": "wrong_sender"}
            if q["status"] not in ("sent",):
                return {"ok": False, "error": "question_" + q["status"]}
            if time.time() > q["expires_at"]:
                q["status"] = "expired"
                self._save_q(q)
                return {"ok": False, "error": "expired"}
            if choice == "OTHER":
                q["status"] = "needs_detail"
                self._save_q(q)
                return {"ok": True, "action": "awaiting_free_text",
                        "note": "free text will be RECORDED, never posted"}
            if choice not in q["options"]:
                return {"ok": False, "error": "choice_not_offered"}   # whitelist only
            ok, why = evidence.authorize(pepper, sender, choice, q.get("amount", "0"))
            if not ok:                                  # role authority (advisor rule 3)
                return self._escalate(pepper, q, choice, sender, why)
            kind, target = evidence.resolver_action(pepper, choice)
            if kind == "park":                          # NOT SURE: honesty preserved
                q["status"] = "answered_parked"
                self._save_q(q)
                evidence.chain(pepper, "HUMAN_SUSPENSE_NOTE", bank_id=q["bank_id"],
                               channel="whatsapp", note="owner not sure — stays parked",
                               actor="user:" + _mask(sender))
                return {"ok": True, "action": "kept_parked"}
            if kind == "followup":                      # SUPPLIER: which supplier?
                q["status"] = "needs_detail"
                q["followup"] = choice
                self._save_q(q)
                token = crypto.get_api_key(self.root, "whatsapp_token")
                if token:
                    try:
                        self.transport("%s/%s/messages" % (GRAPH, self.phone_number_id),
                                       {"messaging_product": "whatsapp", "to": sender,
                                        "type": "text", "text": {"body": target}}, token)
                        sent = True
                    except Exception as exc:
                        # A SEND THAT FAILED IS NOT A QUESTION ASKED.
                        #
                        # This returned ok:True regardless, so a dead WhatsApp endpoint
                        # produced an item that Pepper believed it had asked about and the
                        # owner had never seen — parked forever, with the queue insisting
                        # the ball was in their court. The same shape as the interpreter
                        # bug already found here: transport failure reading as a decision.
                        sent = False
                        self._delivery_failed(q, "followup", exc)
                return {"ok": bool(sent), "action": "followup_requested",
                        "delivered": bool(sent)}
            if q["material"]:
                q["status"] = "pending_confirm"
                q["pending_choice"] = choice
                q["pending_target"] = target
                self._save_q(q)
                self._confirm_msg(sender, q, choice)
                return {"ok": True, "action": "confirmation_requested"}
            return self._resolve(pepper, q, choice, sender, target=target)

        if text:                                       # free text: evidence, never action
            open_qs = [q for q in self.questions.values()
                       if q["recipient"][-9:] == sender[-9:]
                       and q["status"] in ("sent", "needs_detail", "pending_confirm")]
            if not open_qs:
                return {"ok": True, "action": "no_open_question"}
            q = sorted(open_qs, key=lambda x: x["created"])[-1]
            if q["status"] == "pending_confirm":
                if text.upper() == "YES":
                    return self._resolve(pepper, q, q["pending_choice"], sender,
                                         target=q.get("pending_target"))
                q["status"] = "sent"                   # anything else cancels the confirm
                q.pop("pending_choice", None)
                self._save_q(q)
                return {"ok": True, "action": "confirmation_cancelled"}
            # free text on an OPEN question: DeepSeek may READ it into the whitelist,
            # but the interpreted candidate ALWAYS comes back as a YES-confirmation —
            # the model narrows, only the deterministic tap/YES ever posts
            from ..navigator import guard as _guard
            if q["status"] == "sent" and not _guard.screen_text(text):
                choice, why = evidence.interpret_reply(pepper, q, text)
                if choice not in ("UNSURE",):
                    evidence.chain(pepper, "HUMAN_ANSWER_INTERPRETED",
                                   bank_id=q["bank_id"], channel="whatsapp",
                                   text=text[:120], interpreted_as=choice, why=why,
                                   actor="user:" + _mask(sender),
                                   evidence_tier="INFERRED")
                    ok, reason = evidence.authorize(pepper, sender, choice,
                                                    q.get("amount", "0"))
                    if not ok:
                        return self._escalate(pepper, q, choice, sender, reason)
                    kind, target = evidence.resolver_action(pepper, choice)
                    if kind == "resolve":
                        q["status"] = "pending_confirm"
                        q["pending_choice"] = choice
                        q["pending_target"] = target
                        q["notes"].append(text[:200])
                        self._save_q(q)
                        token = crypto.get_api_key(self.root, "whatsapp_token")
                        if token:
                            try:
                                self.transport(
                                    "%s/%s/messages" % (GRAPH, self.phone_number_id),
                                    {"messaging_product": "whatsapp", "to": sender,
                                     "type": "text",
                                     "text": {"body": "Sounds like %s (%s). Reply YES "
                                                      "to confirm."
                                                      % (evidence.label(choice), why)}},
                                    token)
                                offered = True
                            except Exception as exc:
                                offered = False
                                self._delivery_failed(q, "interpretation", exc)
                        return {"ok": bool(offered),
                                "action": "interpretation_offered",
                                "delivered": bool(offered),
                                "interpreted_as": choice}
            q["notes"].append(text[:200])
            self._save_q(q)
            pepper.events_log.append({"event": "HUMAN_SUSPENSE_NOTE",
                                      "bank_id": q["bank_id"], "channel": "whatsapp",
                                      "note": text[:200], "actor": "user:" + _mask(sender)})
            return {"ok": True, "action": "note_recorded",
                    "note": "recorded as evidence; nothing posted"}
        return {"ok": True, "action": "ignored"}

    def handle_webhook(self, pepper, payload):
        """Meta webhook body -> route every message through handle_reply."""
        try:
            ev = json.loads(payload if isinstance(payload, str)
                            else payload.decode("utf-8"))
        except Exception:
            return {"ok": False, "error": "bad_payload"}
        results = []
        for entry in ev.get("entry", []):
            for ch in entry.get("changes", []):
                for m in (ch.get("value", {}).get("messages") or []):
                    msg = {"id": m.get("id"), "from": m.get("from")}
                    inter = m.get("interactive") or {}
                    if inter.get("type") == "list_reply":
                        msg["list_reply_id"] = inter["list_reply"].get("id")
                    elif inter.get("type") == "button_reply":
                        msg["list_reply_id"] = inter["button_reply"].get("id")
                    elif m.get("type") == "text":
                        msg["text"] = (m.get("text") or {}).get("body", "")
                    results.append(self.handle_reply(pepper, msg))
        return {"ok": True, "handled": len(results), "results": results}
