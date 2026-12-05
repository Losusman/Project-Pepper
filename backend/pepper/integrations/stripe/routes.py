"""The Connect surface — stdlib HTTP server for the OAuth + webhook endpoints.

    py backend/pepper/main.py serve [port]        (default 8788)

Binds 127.0.0.1 ONLY: TLS terminates at the founder's reverse proxy (Caddy/nginx/
Cloudflare), which forwards to this. Routes:

    GET  /integrations/stripe/connect?tenant=t   302 -> Stripe approval screen
    GET  /integrations/stripe/callback           state-checked, token exchanged,
                                                 connection sealed, sync kicked off
    GET  /integrations/stripe/status?tenant=t    connection state (no secrets)
    POST /webhooks/stripe                        signature-verified; deauth revokes,
                                                 money events trigger a sync

Sync runs on the LIVE engine (founder's testing rule) in a background thread,
serialized by a lock — webhook retries and double-clicks cannot double-post
(the sync itself is idempotent by Stripe object id anyway)."""
import html
import json
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_LOCK = threading.Lock()


def _run_sync(pepper_factory, connector, tenant):
    def work():
        with _LOCK:
            try:
                client = connector.client_for(tenant)
                if client is None:
                    return
                from . import sync as stripe_sync
                p = pepper_factory()
                stripe_sync.sync(p, client)
                connector.mark_synced(tenant)
            except Exception:
                pass                                    # surfaced via status/last_synced_at
    threading.Thread(target=work, daemon=True).start()


def _page(title, body):
    """A plain, self-contained page for the customer or the client - no app chrome."""
    return ("<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' "
            "content='width=device-width,initial-scale=1'><title>%s</title><style>"
            "body{font-family:system-ui,sans-serif;max-width:520px;margin:12vh auto;"
            "padding:0 16px;color:#1B1F1D;background:#fff}h2{color:#1F3A2E}</style></head>"
            "<body><h2>%s</h2><p>%s</p></body></html>" % (title, title, body))


def make_handler(connector, pepper_factory):
    class Handler(BaseHTTPRequestHandler):
        server_version = "Pepper"

        def _send(self, code, body, ctype="text/html; charset=utf-8"):
            data = body.encode("utf-8") if isinstance(body, str) else body
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, fmt, *args):              # no query strings in logs
            pass                                        # (codes/state must never be logged)

        def _redirect(self, location):
            self.send_response(302)
            self.send_header("Location", location)
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()

        def _payments_get(self, url, q):
            """Invoice collection (online_payments.py). -> True when handled."""
            from . import payments as sp
            parts = [x for x in url.path.split("/") if x]
            if url.path == "/integrations/stripe/link-existing":
                # a client who ALREADY has Stripe: OAuth with read_write, which is what
                # lets Pepper create a Checkout Session on that account
                self._redirect(connector.authorize_url(q.get("tenant", "default"),
                                                       scope="read_write"))
                return True
            if url.path in ("/integrations/stripe/onboard/return",
                            "/integrations/stripe/onboard/refresh"):
                p = pepper_factory()
                try:
                    writer = sp.platform_writer(p.root)
                    if url.path.endswith("/refresh"):
                        # the single-use link expired or was previewed: a fresh one
                        base = (p.cfg.base_url or "").rstrip("/")
                        link = writer.account_link_v2(
                            p.stripe_state()["stripe_account_id"],
                            refresh_url=base + "/integrations/stripe/onboard/refresh",
                            return_url=base + "/integrations/stripe/onboard/return")
                        self._redirect(link["url"])
                        return True
                    st = p.refresh_stripe_status(writer)
                except Exception as exc:
                    self._send(400, _page("Stripe", "Could not check your Stripe account: "
                                                    "%s" % type(exc).__name__))
                    return True
                self._send(200, _page(
                    "Stripe connected" if st.get("stripe_payments_enabled") else
                    "Almost there",
                    "Payments will be deposited into your Stripe account." if
                    st.get("stripe_payments_enabled") else
                    "Stripe still needs a few details before you can take payments. You "
                    "can finish from Settings &rsaquo; Payments at any time."))
                return True
            if len(parts) == 3 and parts[0] == "pay":
                p = pepper_factory()
                try:
                    with _LOCK:
                        out = p.pay_from_link(sp.platform_writer(p.root), parts[1], parts[2])
                except (KeyError, ValueError) as exc:
                    out = {"error": str(exc)[:200]}
                except Exception as exc:
                    out = {"error": "payment is unavailable right now (%s)"
                                    % type(exc).__name__}
                if q.get("done"):
                    self._send(200, _page("Thank you", "Your payment is being confirmed. "
                                          "You can close this page."))
                elif out.get("redirect"):
                    self._redirect(out["redirect"])
                elif out.get("paid"):
                    self._send(200, _page("Already paid", "Invoice %s has been paid. "
                                          "Thank you." % (out.get("number") or "")))
                else:
                    self._send(400, _page("Payment link", out.get("error") or
                                          "This payment link is not valid."))
                return True
            return False

        def do_GET(self):
            url = urllib.parse.urlparse(self.path)
            q = dict(urllib.parse.parse_qsl(url.query))
            if self._payments_get(url, q):
                return
            if url.path == "/integrations/stripe/connect":
                tenant = q.get("tenant", "default")
                self.send_response(302)
                self.send_header("Location", connector.authorize_url(tenant))
                self.end_headers()
            elif url.path == "/integrations/stripe/callback":
                r = connector.handle_callback(q)
                if r.get("ok") and r.get("scope") == "read_write":
                    # linked for COLLECTING: the company's payments account is this one
                    try:
                        from . import payments as sp
                        p = pepper_factory()
                        p.link_existing_stripe(r["stripe_account_id"])
                        p.refresh_stripe_status(sp.platform_writer(p.root))
                    except Exception:
                        pass                            # status page shows the state
                if r.get("ok"):
                    _run_sync(pepper_factory, connector, r["tenant"])
                    self._send(200, "<h2>Stripe connected.</h2><p>Pepper is importing "
                                    "your data — you can close this window.</p>")
                else:
                    self._send(400, "<h2>Connection failed.</h2><p>%s</p>"
                               % html.escape(str(r.get("error", "unknown"))))
            elif url.path == "/webhooks/whatsapp":
                from ...messaging import whatsapp as wa
                p = pepper_factory()
                echo = wa.challenge(q, p.cfg.whatsapp_verify_token or "unset")
                if echo is None:
                    self._send(403, "verification failed")
                else:
                    self._send(200, echo, "text/plain")
            elif url.path == "/integrations/stripe/status":
                rec = connector.connections.get(q.get("tenant", "default"))
                safe = {k: rec[k] for k in
                        ("status", "scope", "connected_at", "updated_at") if rec and k in rec}
                self._send(200, json.dumps(safe or {"status": "not_connected"}),
                           "application/json")
            else:
                self._send(404, "not found")

        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0) or 0)
            payload = self.rfile.read(min(length, 1_000_000))
            if self.path == "/webhooks/stripe":
                r = connector.handle_webhook(payload, self.headers.get("Stripe-Signature", ""))
                if not r.get("ok"):
                    self._send(400, json.dumps(r), "application/json")
                    return
                if r.get("action") == "sync":
                    for tenant, rec in connector.connections.items():
                        if rec.get("status") == "connected":
                            _run_sync(pepper_factory, connector, tenant)
                self._send(200, json.dumps({"received": True}), "application/json")
            elif self.path == "/webhooks/stripe/payments":
                # EVENTS ON CONNECTED ACCOUNTS (invoice collection): their own signing
                # secret; fail CLOSED on a bad signature; the engine deduplicates by event
                # id and refuses an event for any account but the company's own
                from ...governance import crypto
                from ...ingestion.webhooks import verify_stripe_signature
                from . import payments as sp
                p = pepper_factory()
                whsec = crypto.get_api_key(p.root, "stripe_payments_webhook")
                if not whsec or not verify_stripe_signature(
                        payload, self.headers.get("Stripe-Signature", ""), whsec):
                    self._send(400, json.dumps({"error": "bad_signature"}),
                               "application/json")
                    return
                try:
                    event = json.loads(payload.decode("utf-8"))
                    with _LOCK:
                        r = p.handle_stripe_event(event, sp.platform_writer(p.root))
                except Exception as exc:
                    # 500 -> Stripe retries; nothing was half-posted (mark_invoice_paid is
                    # idempotent by PaymentIntent)
                    self._send(500, json.dumps({"error": type(exc).__name__}),
                               "application/json")
                    return
                self._send(200, json.dumps({"received": True, "ok": r.get("ok")}),
                           "application/json")
            elif self.path == "/webhooks/whatsapp":
                from ...messaging import whatsapp as wa
                from ...governance import crypto
                p = pepper_factory()
                app_secret = crypto.get_api_key(p.root, "whatsapp_app_secret")
                if not wa.verify_signature(payload,
                                           self.headers.get("X-Hub-Signature-256", ""),
                                           app_secret or ""):
                    self._send(403, json.dumps({"error": "bad_signature"}),
                               "application/json")     # fail CLOSED
                    return
                conn = wa.WhatsAppConnector(p.root,
                                            phone_number_id=p.cfg.whatsapp_phone_number_id)
                with _LOCK:
                    r = conn.handle_webhook(p, payload)
                self._send(200, json.dumps(r, default=str), "application/json")
            elif self.path == "/webhooks/email":
                from ...ingestion import email_in
                from ...governance import crypto
                p = pepper_factory()
                whsec = crypto.get_api_key(p.root, "email_webhook")
                if not email_in.verify_svix(payload, dict(self.headers), whsec or ""):
                    self._send(400, json.dumps({"error": "bad_signature"}),
                               "application/json")     # fail CLOSED, always
                    return
                try:
                    ev = json.loads(payload.decode("utf-8"))
                    d = ev.get("data", ev)
                    to = d.get("to")
                    msg = {"message_id": d.get("message_id") or d.get("email_id")
                           or ev.get("id"),
                           "to": (to[0] if isinstance(to, list) else to) or "",
                           "sender": d.get("from") or "",
                           "subject": d.get("subject") or "",
                           "text": d.get("text") or d.get("plain") or ""}
                    with _LOCK:
                        r = email_in.handle_email(p, msg)
                except Exception as e:
                    r = {"ok": False, "error": type(e).__name__}
                self._send(200 if r.get("ok") else 400, json.dumps(r), "application/json")
            else:
                self._send(404, "not found")
    return Handler


def serve(connector, pepper_factory, port=8788):
    httpd = ThreadingHTTPServer(("127.0.0.1", port),
                                make_handler(connector, pepper_factory))
    print("Pepper Connect surface on http://127.0.0.1:%d (put TLS in front)" % port,
          flush=True)
    httpd.serve_forever()
