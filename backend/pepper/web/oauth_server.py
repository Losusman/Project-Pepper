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
                from ..processors import stripe_sync
                p = pepper_factory()
                stripe_sync.sync(p, client)
                connector.mark_synced(tenant)
            except Exception:
                pass                                    # surfaced via status/last_synced_at
    threading.Thread(target=work, daemon=True).start()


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

        def do_GET(self):
            url = urllib.parse.urlparse(self.path)
            q = dict(urllib.parse.parse_qsl(url.query))
            if url.path == "/integrations/stripe/connect":
                tenant = q.get("tenant", "default")
                self.send_response(302)
                self.send_header("Location", connector.authorize_url(tenant))
                self.end_headers()
            elif url.path == "/integrations/stripe/callback":
                r = connector.handle_callback(q)
                if r.get("ok"):
                    _run_sync(pepper_factory, connector, r["tenant"])
                    self._send(200, "<h2>Stripe connected.</h2><p>Pepper is importing "
                                    "your data — you can close this window.</p>")
                else:
                    self._send(400, "<h2>Connection failed.</h2><p>%s</p>"
                               % r.get("error", "unknown"))
            elif url.path == "/webhooks/whatsapp":
                from ..messaging import whatsapp as wa
                p = pepper_factory()
                echo = wa.challenge(q, p.cfg.whatsapp_verify_token or "unset")
                if echo is None:
                    self._send(403, "verification failed")
                else:
                    self._send(200, echo, "text/plain")
            elif url.path == "/integrations/stripe/status":
                rec = connector.connections.get(q.get("tenant", "default"))
                safe = {k: v for k, v in (rec or {}).items() if "sealed" not in k}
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
            elif self.path == "/webhooks/whatsapp":
                from ..messaging import whatsapp as wa
                from ..governance import crypto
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
                from ..ingestion import email_in
                from ..governance import crypto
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
