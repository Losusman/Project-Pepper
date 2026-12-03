"""CLIENT MONEY — held FOR clients, never the firm's income, cost or free cash.

A broker's clients fund an account and withdraw from it. The money sits in segregated
client bank accounts the firm cannot use as working capital. Each deposit creates a
liability to that client and each withdrawal settles it - a financial liability (IAS
32.11, IFRS 9.3.1.1). None of it is revenue and none of it is a cost.

Registered as an ordinary current account, International Brokers' €26m client balance
opened as the firm's own cash against equity, its deposits and withdrawals ($23.8m in one
quarter) sat in suspense as unidentified receipts and payments, and the close retranslated
the client balance into the FIRM's profit and loss.

So a `client_money` account moves ONE liability, "Client money payable", by every row the
bank prints on it - opening balance included - and a retranslation of it moves that
liability too, never the P&L. Interest the bank pays INTO the segregated account is held
for the clients like any other credit to it; interest paid to the firm's own account on
client balances is the firm's income and never reaches this path."""
import uuid

from ..fer import transfers as tfr
from ..ledger.posting import source_of

CLIENT_LIABILITY = "Client money payable"


_INTEREST = ("INTEREST",)


class ClientMoneyMixin:

    def _post_client_crossing(self, out, inn, src, dst, summary):
        """Both legs of the firm's OWN money moving into (or out of) client money.

        Paid IN, the clients are owed more, so the firm has given them something: when the
        narrative says interest, it is interest the firm passes through to them (a finance
        cost); otherwise the reason is a question. International Brokers' "CLIENT INTEREST
        ALLOCATION" paired as an internal transfer, which left $595,198.96 of client money
        with no liability behind it and no cost in the firm's P&L.

        Taken OUT, the clients are owed less: the firm has taken something from them (a
        fee, or an error) - always asked, never assumed to be income."""
        amt = out.magnitude
        words = (out.description + " " + inn.description).upper()
        into_clients = dst.subtype == "client_money"
        did = uuid.uuid4().hex[:12]
        self.ledger.begin(did, source_of(out, inn, kind="pair"))
        if into_clients:
            own_side = "Interest expense" if any(w in words for w in _INTEREST) else "Suspense"
            self.ledger.post(out.date, "Paid to clients " + out.description[:40],
                             (dst.gl, amt, "dr"), (CLIENT_LIABILITY, amt, "cr"),
                             (own_side, amt, "dr"), (src.gl, amt, "cr"))
            why = ("interest the firm passes to its clients - a finance cost"
                   if own_side == "Interest expense" else
                   "the firm paid its own money into client money - why?")
        else:
            own_side = "Suspense"
            self.ledger.post(out.date, "Taken from clients " + out.description[:40],
                             (CLIENT_LIABILITY, amt, "dr"), (src.gl, amt, "cr"),
                             (dst.gl, amt, "dr"), (own_side, amt, "cr"))
            why = "the firm took money out of client money - a fee, or an error?"
        if own_side == "Suspense":
            self.suspense[out.bank_id] = {
                "date": out.date, "desc": out.description[:60], "amount": str(out.amount),
                "event": "CLIENT_MONEY_CROSSING", "status": "PROVEN",
                "missing": ["why the firm's money crossed the client-money boundary"],
                "ask": why, "state": "open", "reason": "named_fact_required"}
            self._save("suspense", self.suspense)
        self._log(decision_id=did, ref=out.bank_id, route="client_money", standard="IAS 32",
                  paragraph="IAS 32.11 - the liability to clients moves; the firm's side is "
                            "its own cost or income, never a transfer",
                  detail="%s -> %s %s: %s [pair %s/%s]" % (src.account_id, dst.account_id,
                                                          amt, why, out.bank_id, inn.bank_id))
        summary["CLIENT_MONEY_CROSSING"] = summary.get("CLIENT_MONEY_CROSSING", 0) + 1

    def _is_client_money(self, account_id):
        a = self.accounts.get(account_id) if account_id else None
        return a is not None and a.subtype == "client_money"

    def _settle_client_money(self, allrows, summary, already):
        """Every row on a client-money account -> the liability to clients. Runs AFTER the
        transfer ladder, so the firm's own money proven to move in or out (both legs, or a
        row naming the firm) stays a transfer. -> the bank_ids consumed."""
        used = set()
        for t in sorted(allrows, key=lambda x: (x.date, x.bank_id)):
            if t.bank_id in already or t.bank_id in self.processed \
                    or not self._is_client_money(t.account_id):
                continue
            acct = self.accounts.get(t.account_id)
            did = uuid.uuid4().hex[:12]
            self.ledger.begin(did, source_of(t))
            if t.direction == "inflow":
                self.ledger.post(t.date, "Client money received " + t.description[:40],
                                 (acct.gl, t.magnitude, "dr"),
                                 (CLIENT_LIABILITY, t.magnitude, "cr"))
            else:
                self.ledger.post(t.date, "Client money returned " + t.description[:40],
                                 (CLIENT_LIABILITY, t.magnitude, "dr"),
                                 (acct.gl, t.magnitude, "cr"))
            self._log(decision_id=did, ref=t.bank_id, route="client_money", standard="IAS 32",
                      paragraph="IAS 32.11 / IFRS 9.3.1.1 - money held for clients is a "
                                "liability to them, never revenue or cost",
                      detail="%s %s %s" % (t.description[:50], t.direction, t.magnitude))
            self.processed.add(t.bank_id)
            self.suspense.pop(t.bank_id, None)
            used.add(t.bank_id)
        if used:
            summary["CLIENT_MONEY"] = summary.get("CLIENT_MONEY", 0) + len(used)
        return used
