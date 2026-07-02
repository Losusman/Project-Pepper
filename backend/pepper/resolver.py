"""The Resolver — Pepper's deterministic decision-maker (skeleton).

The Resolver owns the DECISION. It contains no AI and authors no accounting; it
walks a fixed precedence chain over every available signal and emits an outcome:
AUTO (post) or ASK (hold in Suspense + review). The orchestrator
(orchestrator/pipeline.py) calls it; it calls the Navigator only when the
deterministic sources miss.

Separation of powers: the Resolver never guesses, the Navigator never decides.

Precedence chain (first match wins) — see docs/01-architecture.md:
  1. tenant override   memory_bus -> mesh         (this tenant already taught us)
  2. vendor library    global seed (IFRS treatment, not a category label)
  3. principle engine  the Mind, over library/Navigator facts
  4. cross-tenant      mesh.collaborative -> narrows only, routes to ASK
  5. navigator         AI attribute extraction -> routes to ASK
  6. none              -> ASK

v1 scope: EVERYTHING IS MATERIAL. There is no materiality gate and no
capitalise/expense de-minimis — every transaction gets its full principled
treatment (an annual SaaS always prepays + schedules; a durable asset always
capitalises + depreciates). AUTO vs ASK turns only on whether the treatment was
determined confidently; ambiguity -> ASK. Materiality (benchmark x %, floor/
ceiling, the 'materiality bot') is a DEFERRED later phase that will sit on top
as a practicality layer.
"""

# What the Resolver arbitrates (wired once concrete types land):
# from . import navigator
# from .memory_bus import bus
# from .mesh import graph, collaborative
# from .mind import loader, models


def resolve(tenant_id, vendor, amount):
    """Return a Decision for one normalized transaction.

    Walks the precedence chain and returns a Decision describing: outcome
    (AUTO | ASK), the treatment to post (or None when ASK), the winning source,
    and the facts used. Pure and side-effect free — posting and queueing review
    are the caller's job.

    `amount` is carried for posting and measurement (e.g. the depreciation base);
    in v1 it does NOT gate the decision — see the materiality note above.
    """
    raise NotImplementedError("skeleton: resolver decision not implemented yet")
