"""Outside systems Pepper connects to.

    connections.py      the two-mode register: a pasted key or a Connect grant,
                        per tenant, sealed, with the resolution order declared once
    stripe/             one provider's connection surface

WHAT IS DELIBERATELY NOT IN HERE

    revenue recognition   processors/base.py  — deferred-vs-immediate is IFRS 15.35(a)
                          against 15.38, not a Stripe decision. `derive_contract` reads
                          the period off a normalized sale and serves every processor.
                          A revenue engine per integration would be two engines that
                          agree today and drift tomorrow, which is the bug the audit
                          already made us fix once for amortisation schedules.

    the question inbox    orchestrator/closing.py `inbox()` — one queue, read by the
                          terminal gateway, WhatsApp and the app. A Stripe-shaped inbox
                          would be a fourth parallel path, and a Stripe question could
                          then be answered with an option WhatsApp would have refused.
                          The whitelist IS the safety model; it only works if there is
                          one of it.

An integration's job ends when it has produced a normalized sale. What that sale MEANS
is accounting, and accounting is shared.
"""
