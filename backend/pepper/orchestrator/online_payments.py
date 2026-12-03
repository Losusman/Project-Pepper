"""COLLECTING AN INVOICE ONLINE - Stripe Connect, the first build.

    Connect -> Invoice -> Pay Now -> Webhook -> Paid

THE ACCOUNTING VALUE IS THE POINT. Pepper creates the Checkout Session itself and puts
its OWN invoice id on it, so when Stripe says "paid" there is no question of whose money
it was:

    invoice issued      Dr Trade receivables / Cr Revenue      (IFRS for SMEs 23, accrual)
    customer pays       Dr Processor clearing / Cr Trade receivables   - THIS invoice
    Stripe's fee        Dr Payment processing fees / Cr Processor clearing
    Stripe pays out     Dr Bank / Cr Processor clearing        (the existing payout path)

THE FOUR FUNCTIONS
    connect_stripe          a connected account + Stripe-hosted onboarding link
    create_invoice_checkout a Checkout Session for one issued invoice (or the live one)
    handle_stripe_event     verified upstream; deduplicated, account-checked here
    mark_invoice_paid       clears the receivable, books the fee - once

THE PAY NOW LINK IS PEPPER'S, NOT STRIPE'S. A Checkout Session expires within 24 hours and
an invoice email can sit unread for weeks, so the email carries a SIGNED Pepper link
(/pay/<invoice>/<token>). Clicking it makes a fresh session - or reuses the live one - at
that moment; a paid invoice shows "paid" instead, so nobody can pay twice from an old email.

The company record holds: stripe_account_id, stripe_connected, stripe_payments_enabled.
The invoice holds: stripe_checkout_session_id, stripe_payment_url, payment_status.

Out of the first build, deliberately: refunds, disputes, partial payments, payment plans,
multi-currency collection, application fees, custom KYC or bank set-up."""
import hashlib
import hmac
import json
import os
import time
import uuid
from decimal import Decimal

from .accountability import governed
from .money import money

CLEARING = "Processor clearing"
FEES = "Payment processing fees"
#: a live session is reused only while it has this much life left (seconds)
SESSION_MARGIN = 600


class OnlinePaymentsMixin:

    # ---------- the company's Stripe state --------------------------------------------
    def _op_path(self):
        return os.path.join(self._paths["books"], "stripe_payments.json")

    def stripe_state(self):
        if getattr(self, "_op_state", None) is None:
            p = self._op_path()
            self._op_state = (json.load(open(p, encoding="utf-8")) if os.path.exists(p)
                              else {"stripe_account_id": "", "stripe_connected": False,
                                    "stripe_payments_enabled": False, "mode": "",
                                    "collected": {}, "events": []})
        return self._op_state

    def _op_save(self):
        from ..serial import write_json
        write_json(self._op_path(), self.stripe_state(), indent=1, default=str)

    def stripe_status(self):
        """What the Settings screen shows - never a secret."""
        s = self.stripe_state()
        return {k: s.get(k) for k in ("stripe_account_id", "stripe_connected",
                                      "stripe_payments_enabled", "mode",
                                      "requirements_due")}

    # ---------- 1. connectStripe --------------------------------------------------------
    @governed("set_policy")
    def connect_stripe(self, writer, *, return_url, refresh_url, email, country="gb"):
        """A client new to Stripe: create their connected account once, then hand back a
        fresh single-use Stripe-hosted onboarding link (Stripe handles KYC and the bank
        account). Calling it again resumes onboarding on the same account."""
        s = self.stripe_state()
        if s.get("mode") == "oauth":
            raise ValueError("this company is linked to its existing Stripe account")
        if not s.get("stripe_account_id"):
            acct = writer.create_account_v2(
                email=email, display_name=(getattr(self.cfg, "legal_name", "") or
                                           "Pepper client"),
                country=country, currency=self._functional())
            s.update({"stripe_account_id": acct["id"], "mode": "v2",
                      "stripe_connected": True})
            self._op_save()
        link = writer.account_link_v2(s["stripe_account_id"], refresh_url=refresh_url,
                                      return_url=return_url)
        return {"url": link["url"], "stripe_account_id": s["stripe_account_id"]}

    def link_existing_stripe(self, account_id):
        """A client who already has Stripe, linked through OAuth (read_write)."""
        s = self.stripe_state()
        s.update({"stripe_account_id": account_id, "mode": "oauth",
                  "stripe_connected": True})
        self._op_save()
        return self.stripe_status()

    def refresh_stripe_status(self, writer):
        """Ask Stripe whether the account can take card payments now."""
        s = self.stripe_state()
        if not s.get("stripe_account_id"):
            return self.stripe_status()
        from ..integrations.stripe import payments as sp
        v2 = s.get("mode") != "oauth"
        acct = writer.retrieve_account(s["stripe_account_id"], v2=v2)
        s["stripe_payments_enabled"] = sp.payments_enabled(acct, v2=v2)
        req = (acct.get("requirements") or {})
        s["requirements_due"] = len(req.get("entries") or req.get("currently_due") or [])
        self._op_save()
        return self.stripe_status()

    # ---------- the PAY NOW link -------------------------------------------------------
    def _pay_token(self, inv_id):
        key = self.secret if isinstance(self.secret, bytes) else str(self.secret).encode()
        return hmac.new(key, ("pay|" + inv_id).encode(), hashlib.sha256).hexdigest()[:32]

    def pay_link(self, inv_id):
        base = (getattr(self.cfg, "base_url", "") or "").rstrip("/")
        return "%s/pay/%s/%s" % (base, inv_id, self._pay_token(inv_id))

    def pay_from_link(self, writer, inv_id, token):
        """The customer clicked PAY NOW. -> {"redirect": url} | {"paid": True} | error."""
        if not hmac.compare_digest(self._pay_token(inv_id), str(token or "")):
            return {"error": "this payment link is not valid"}
        rec = self._invoice_book()["invoices"].get(inv_id)
        if rec is None:
            return {"error": "this payment link is not valid"}
        if rec.get("payment_status") == "paid" or rec.get("status") == "paid":
            return {"paid": True, "number": rec.get("number")}
        return {"redirect": self.create_invoice_checkout(inv_id, writer)["url"]}

    # ---------- 2. createInvoiceCheckout ----------------------------------------------
    def create_invoice_checkout(self, inv_id, writer):
        """A Checkout Session for one ISSUED invoice that accepts online payment, as a
        direct charge on the client's own Stripe account. A live session is reused."""
        rec = self._invoice_book()["invoices"].get(inv_id)
        if rec is None:
            raise KeyError("no invoice %s" % inv_id)
        if rec.get("status") not in ("issued", "part-paid"):
            raise ValueError("only an issued, unpaid invoice can be paid online")
        if not rec.get("accept_online_payment"):
            raise ValueError("online payment is not switched on for this invoice")
        s = self.stripe_state()
        if not (s.get("stripe_account_id") and s.get("stripe_payments_enabled")):
            raise ValueError("Stripe is not connected and ready to take payments")
        fc = self._functional()
        if str(rec.get("currency") or fc).upper() != fc:
            raise ValueError("online payment is in %s only for now" % fc)
        now = int(time.time())
        if rec.get("stripe_checkout_session_id") and rec.get("stripe_payment_url") and \
                int(rec.get("stripe_session_expires_at") or 0) - SESSION_MARGIN > now:
            return {"url": rec["stripe_payment_url"], "reused": True}
        base = (getattr(self.cfg, "base_url", "") or "").rstrip("/")
        back = self.pay_link(inv_id)
        sess = writer.create_checkout(
            s["stripe_account_id"], invoice_id=inv_id,
            company_id=getattr(self, "entity_id", "") or "default",
            number=rec.get("number") or inv_id, amount=rec.get("balance") or
            (rec.get("totals") or {}).get("total"), currency=fc,
            customer_email=(rec.get("bill_to") or {}).get("email"),
            success_url=back + "?done=1", cancel_url=back or base)
        rec.update({"stripe_checkout_session_id": sess["id"],
                    "stripe_payment_url": sess["url"],
                    "stripe_session_expires_at": sess.get("expires_at") or 0,
                    "payment_status": rec.get("payment_status") or "pending"})
        self._save_invoice_book()
        return {"url": sess["url"], "reused": False}

    # ---------- 3. handleStripeWebhook ------------------------------------------------
    def handle_stripe_event(self, event, writer):
        """A signature-verified Stripe event (verified BEFORE this is called). Idempotent
        by event id; an event from any account but this company's is refused."""
        s = self.stripe_state()
        eid, etype = event.get("id"), str(event.get("type") or "")
        if eid and eid in s.get("events", []):
            return {"ok": True, "duplicate": True}
        account = event.get("account") or ((event.get("related_object") or {}).get("id")
                                           if etype.startswith("v2.core.account") else "")
        if s.get("stripe_account_id") and account and account != s["stripe_account_id"]:
            return {"ok": False, "error": "event for another account"}
        out = {"ok": True, "type": etype}
        if etype in ("account.updated",) or etype.startswith("v2.core.account"):
            out["status"] = self.refresh_stripe_status(writer)
        elif etype in ("checkout.session.completed",
                       "checkout.session.async_payment_succeeded"):
            sess = (event.get("data") or {}).get("object") or {}
            if sess.get("payment_status") == "paid":
                out["paid"] = self._paid_from_session(sess, writer)
        elif etype == "checkout.session.async_payment_failed":
            sess = (event.get("data") or {}).get("object") or {}
            rec = self._invoice_book()["invoices"].get(sess.get("client_reference_id") or "")
            if rec is not None:
                rec["payment_status"] = "failed"
                self._save_invoice_book()
        if eid:
            s.setdefault("events", []).append(eid)
            s["events"] = s["events"][-500:]
            self._op_save()
        return out

    def _paid_from_session(self, sess, writer):
        inv_id = sess.get("client_reference_id") or \
            ((sess.get("metadata") or {}).get("pepper_invoice_id") or "")
        full = writer.retrieve_checkout(self.stripe_state()["stripe_account_id"], sess["id"])
        pi = full.get("payment_intent") or {}
        bt = ((pi.get("latest_charge") or {}).get("balance_transaction") or {}) \
            if isinstance(pi, dict) else {}
        cents = Decimal(int(full.get("amount_total") or sess.get("amount_total") or 0))
        fee = Decimal(int(bt.get("fee") or 0))
        paid_on = time.strftime("%Y-%m-%d", time.gmtime(int(bt.get("created") or
                                                           full.get("created") or
                                                           time.time())))
        ref = pi.get("id") if isinstance(pi, dict) else str(pi or sess["id"])
        return self.mark_invoice_paid(inv_id, cents / 100, fee / 100, paid_on, ref,
                                      session_id=sess["id"])

    # ---------- 4. markInvoicePaid ----------------------------------------------------
    def mark_invoice_paid(self, inv_id, amount, fee, paid_on, ref, session_id=""):
        """The customer paid THIS invoice through Stripe. Once per payment."""
        s = self.stripe_state()
        if ref in s.get("collected", {}):
            return {"ok": True, "duplicate": True}
        book = self._invoice_book()
        rec = book["invoices"].get(inv_id)
        if rec is None:
            raise KeyError("no invoice %s" % inv_id)
        amount, fee = money(Decimal(str(amount))), money(Decimal(str(fee or 0)))
        number = rec.get("number") or inv_id
        did = uuid.uuid4().hex[:12]
        self.ledger.begin(did, {"kind": "declaration",
                                "legs": [{"account_id": "", "ref": "stripe:" + ref}]})
        if rec.get("basis") == "on_settlement":
            # the payment IS the settlement under that policy: revenue now
            self.ledger.post(paid_on, "Invoice %s paid online" % number,
                             (CLEARING, amount, "dr"), ("Revenue", amount, "cr"))
            route, para = "revenue", ("entity policy: invoice revenue on settlement - "
                                      "recognised as the customer pays")
        else:
            item = next((i for i in self.sub.items
                         if str(getattr(i, "entry_type", "")).upper() == "RECEIVABLE"
                         and (i.invoice_no or "").upper() == number.upper()
                         and i.out() > 0), None)
            if item is None:
                raise ValueError("no open receivable for %s" % number)
            self.sub.settle_receivable(self.ledger, item, amount, paid_on, "stripe:" + ref,
                                       bank=CLEARING)
            route, para = "customer_receipt", ("IFRS 15.108 / IFRS for SMEs 11 - the "
                                               "receivable for this invoice is settled; the "
                                               "cash is in Stripe until it pays out")
        if fee:
            self.ledger.post(paid_on, "Stripe fee %s" % number,
                             (FEES, fee, "dr"), (CLEARING, fee, "cr"))
        self._log(decision_id=did, ref="stripe:" + ref, route=route, standard="IFRS 15",
                  paragraph=para,
                  detail="invoice %s paid online %s (Stripe fee %s) - checkout %s"
                         % (number, amount, fee, session_id))
        self._record_payment(rec, "stripe:" + ref, paid_on, amount)
        rec["payment_status"] = "paid" if rec.get("status") == "paid" else "part-paid"
        self._save_invoice_book()
        s.setdefault("collected", {})[ref] = inv_id
        self._op_save()
        return {"ok": True, "invoice": number, "amount": str(amount), "fee": str(fee)}

    def collected_payment_intents(self):
        """PaymentIntents Pepper itself collected - the Stripe sync must not import them
        a second time as new sales."""
        return set(self.stripe_state().get("collected", {}))
