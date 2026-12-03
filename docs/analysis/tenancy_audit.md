# Project Pepper — multi-tenant isolation audit

Scope: readiness to serve ~10 separate customers. Read-only pass over
`C:\Users\losus\OneDrive\Documents\Project Pepper`. Nothing in the project was modified.

**Verdict: safe as one root + one process + one OS user per tenant, and only that.**
Two of the three process models are unsafe today. The `serve` command is a live
cross-tenant mixing path and should not be pointed at more than one customer.
The single most serious finding is that **nothing in a sealed book identifies which
tenant it belongs to** — isolation of the books rests entirely on key separation, and
the documented production posture (`PEPPER_HMAC_KEY`) destroys that separation.

Legend: **[V]** = verified by reading the code path end to end (several also executed).
**[T]** = theoretical — correct reading of the code, but the path is dormant or unreached.

---

## 1. Findings by severity

### S1 — Sealed books carry no tenant identity; a shared key makes them interchangeable **[V, executed]**

`audit_log.chain_hash()` computes `HMAC(secret, prev + body)`. The body is the record's
own fields. A journal record, read from the live books, is exactly:

```json
{"date": "2026-01-03", "narrative": "Invoice RENT-Q1 landlord",
 "lines": [["Administration","1200.00","dr"],["Trade payables","1200.00","cr"]],
 "did": "66098a985123", "alg": "hmac-sha256",
 "prev": "0000000000000000", "hash": "656bd099f9235fc1"}
```

No entity, no root, no book id, no tenant. Every chain begins at the same
`GENESIS = "0"*16`. The seal record written by `close()`
(`pipeline.py:1098`) is the same shape — `route`, `as_of`, `journal_head`, `tb_total`,
`payables`, `prepayments`. Nothing binds it to a customer.

Consequence: **the answer to "could tenant A's seal validate tenant B's books" is yes,
whenever they share a key.** I proved this by importing the real
`posting.py` / `audit_log.py` and running two books under one secret:

```
A verifies as A : (True, '2 entries / 1 decisions, chains intact, 1:1 complete')
B verifies as B : (True, '2 entries / 1 decisions, chains intact, 1:1 complete')

[1] whole-file swap — A's books handed over as B's:
    A's books verified by B's runtime : (True, '2 entries / 1 decisions, chains intact, 1:1 complete')

[2] A's entries spliced into B's books:
    verify_books -> True | 4 entries / 2 decisions, chains intact, 1:1 complete
    B's expenses now include A's: 3000.0  (B alone was 2000.00)

[3] CONTROL — same splice, per-tenant keys:
    A's books verified with B's key   : (False, 'journal chain broken at entry 0')
```

`verify_books` reported **"chains intact, 1:1 complete"** on a journal containing another
tenant's money. The completeness invariant, the 1:1 cross-tie and the HMAC all passed,
because each is a statement about internal consistency and none is a statement about
*whose* books these are.

Does this happen by accident? `crypto.load_secret_strict()` (`crypto.py:188`) resolves in
this order: **`PEPPER_HMAC_KEY` env → `root/.pepper.secret` → create new**. The env var
wins over the per-root file, unconditionally, for every root in the process. And
`crypto.py:145` documents that env var as the intended production posture: *"Key = the
Pepper root secret (env PEPPER_HMAC_KEY in production)"*. So the deployment shape the
code recommends is precisely the one that gives ten customers one key.

Today, on the founder's machine with no env var set, each root gets its own DPAPI-sealed
`.pepper.secret` and the separation holds. It holds by *default*, not by *design* — the
mechanism to collapse it is one environment variable, and the docs point at it.

Two independent fixes, both small:
1. Never set `PEPPER_HMAC_KEY` process-wide with more than one root in play. If the key
   must come from the environment, make it per-tenant (`PEPPER_HMAC_KEY_<tenant>`) or
   read it from the root.
2. **Bind the chain to the tenant.** Put a stable `tenant_id` (or a hash of it) into the
   genesis record and into `_body()`, so `chain_hash` covers it. That makes A's records
   fail verification inside B's chain even under a shared key — defence in depth rather
   than relying on key hygiene alone. This is the change I would make regardless of
   process model, because it converts a convention into a mechanism.

---

### S2 — `serve` mixes every connected Stripe customer into one ledger **[V]**

This is not latent. It is the shipped behaviour of `main.py serve`.

`main.py:191` starts the HTTP surface with a factory bound to a single root:

```python
oauth_server.serve(conn, lambda: Pepper(ROOT), int(args[0]) if args else 8788)
```

`OAuthConnector` genuinely is multi-tenant — it keys connections by `tenant_id`, mints
per-tenant OAuth state, seals per-tenant tokens (`stripe_oauth.py`). But the Pepper
factory ignores the tenant entirely. On any money webhook (`oauth_server.py:100-103`):

```python
if r.get("action") == "sync":
    for tenant, rec in connector.connections.items():
        if rec.get("status") == "connected":
            _run_sync(pepper_factory, connector, tenant)
```

`_run_sync` → `pepper_factory()` → `Pepper(ROOT)` → `stripe_sync.sync(p, client)` →
`base.sync` → `pepper.capture_contracts(...)` → `_post_contract` → `self.ledger.post(...)`.

**Every connected customer's revenue posts into the same journal, under the same seal.**
Ten Stripe connections produce one set of books. The tenant id is carried the whole way
down and then discarded at the last step.

The email path has the identical shape. `email_in.handle_email` (`email_in.py:410-433`)
looks up the tenant from the address registry, writes `tenant=entry["tenant"]` onto the
raw record and the draft — and then calls `capture_draft(pepper, draft)`, posting into
the one `Pepper` it was handed. The tenant field is decorative for the books.

Also: `base.sync` writes derived contracts to `books/stripe_contracts_derived.json` —
keyed by *driver name*, not tenant. Two tenants syncing through one process overwrite the
same scratch file.

Do not expose `serve` to more than one customer until the factory takes a tenant and
returns that tenant's root.

---

### S3 — The IAS 1 knowledge pack is read from the source tree, not the tenant root **[V, executed]**

Two module-level path constants resolve relative to `__file__`, i.e. to the installed
code, not to `root`:

```
cc._PRINCIPLE_DIR = ...\Project Pepper\the_mind\principles\ias1_function
ias1._DIR         = ...\Project Pepper\the_mind\principles\ias1
```

(`cost_classifier.py:66-68`, `ias1.py:21-22` — printed from a live import.)

Every caller in the shipping path uses the default:

- `pipeline.py:161, 166, 180` — `cc.load_principles()` with no argument. The semantic
  matcher for *every tenant* is built from the source tree's 24 IAS 1 function rules.
- `ias1.py:136` — `load_ias1()` with no argument, inside `render()`. Every tenant's
  statement presentation uses the source tree's 23 IAS 1 principles.
- `cost_classifier._principle_match()` → `principles()` → same directory.

Contrast this with IAS 16 / IAS 38 / IFRS 15, which *are* loaded per root
(`pipeline.py:145-148`, `pm.load_principles(os.path.join(tm, "principles", "ias16"))`).
**The knowledge pack is half per-root and half shared, and nothing says which.**

`output/live_test3_root/the_mind/principles/ias1_function/` contains a byte-identical
copy of all 24 rules (`diff -rq` returns nothing). That copy is never read. The per-root
directory exists and is inert — exactly the kind of thing that reads as isolation and
isn't.

Two consequences worth separating:

- **Isolation:** a tenant cannot have its own IAS 1 function rules. Editing one tenant's
  `ias1_function/` changes nothing; editing the source tree changes all ten at once.
  For a classifier the code itself describes as *entity-relative* ("groceries are admin
  for a SaaS but cost-of-sales for a caterer"), that is a real limitation.
- **Audit integrity:** `pipeline.py:150` stamps every Decision Record with
  `self.pack = knowledge_pack_version(os.path.join(tm, "principles"))` — a hash of the
  **tenant's** principles directory, including the `ias1_function` and `ias1` files that
  were *not* the ones in force. The recorded pack version attests to rules that were not
  used. If a tenant's copy ever drifts from the source tree, the audit trail is quietly
  wrong, and it will not be wrong in a way anyone notices.

Fix: pass the root. `cc.load_principles(os.path.join(tm, "principles", "ias1_function"))`
and thread a directory into `ias1.render()`/`load_ias1()`. Both functions already accept
a `directory` argument — the callers just don't use it.

---

### S4 — The CLI has no notion of which tenant it is operating on **[V]**

`main.py:46`:

```python
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
```

`ROOT` is the source tree. Every command constructs `Pepper(ROOT)`; there is no `--root`
flag anywhere in the 40-command CLI. Serving ten customers from this CLI means ten
copies of the code, or editing the constant, or driving `Pepper(root)` from your own
script. Only `run_live_test3.py` passes a different root (`Pepper(SANDBOX)`).

That the tenancy model is "one root per tenant" is true of the *library*
(`Pepper.__init__` is scrupulous about deriving everything from `root`) and false of the
*entry point*. This is the single cheapest thing to fix and it gates everything else.

Related, same cause: `main.py frontview()` writes to `os.path.join(ROOT, "frontview.html")`
— the source tree — not `p.root`. Run it for tenant B and it overwrites tenant A's
Frontview, complete with A's counterparties, halts and statements. Verified at
`main.py:127`. This is a write outside the tenant root, and it carries tenant data.

---

### S5 — Concurrent webhooks fork the hash chain **[V]**

`oauth_server.serve` uses `ThreadingHTTPServer`. `_LOCK` serializes the *bodies* of the
handlers, but two handlers construct `Pepper` **outside** the lock:

- `oauth_server.py:108` (`p = pepper_factory()`) then `:118` (`with _LOCK:`) — WhatsApp
- `oauth_server.py:124` (`p = pepper_factory()`) then `:140` (`with _LOCK:`) — email

`Pepper.__init__` builds `ChainedLedger`, which replays `journal.jsonl` to recover
`self.head` (`posting.py:34-43`). If a second request constructs its Pepper while the
first still holds the lock, the second reads a head that is about to become stale, then
posts `prev=<stale head>`. The chain forks.

This fails loudly — `verify_books` returns `"journal chain broken at entry N"` and
`close()` raises `AssertionError: CLOSE BLOCKED`. So it will not silently corrupt the
accounts. But it *does* leave the books unverifiable and unclosable until someone repairs
the file by hand, and it is a same-tenant bug that shows up under exactly the load a
multi-customer deployment creates.

The Stripe path happens to be safe: `_run_sync`'s `work()` calls `pepper_factory()`
*inside* `with _LOCK:`. The fix is to do the same in the other two handlers.

---

### S6 — The learned-function cache is scoped by a free-text string, not a tenant id **[V]**

`cost_classifier.etag(entity)` is `sha256(entity_string)[:8]`, and `cache_key` is
`etag|rel_id|essence`. The comment correctly records why this exists (live test #2's
household-into-business leak). But the scope key is the `entity` field of
`pepper.config.json` — prose a human types.

- The default is a shared constant: `"ABC Company, an AI/SaaS startup delivering software
  online as subscriptions; no physical inventory."` Two tenants who never set `entity`
  get **identical etags**. The project's own `pepper.config.json` still carries this
  default verbatim.
- Two genuinely different customers with similar descriptions collide.
- Scoping is per *entity description*, not per *tenant*. Nothing enforces uniqueness.

This does not leak today, because the cache is a per-root file, so the etag never has to
do any work. It becomes load-bearing the moment anything is shared or copied — and the
grandfathering path is exactly that hazard:

```python
cached = cache.get(key, legacy="%s|%s" % (rel_id, ess))   # cost_classifier.py:252
```

The legacy key has **no entity component at all**. Seed a new tenant by copying a
template `cost_function_learned.jsonl` (a natural onboarding shortcut) and every legacy
record silently migrates into the new tenant's scope on first hit. Isolation here is a
convention held up by the fact that nobody has copied a file yet.

Fix: derive the etag from a tenant id, and refuse to start if two roots share one.

---

### S7 — `model-eval` mixes roots by default **[V]**

`main.py:200-205`:

```python
default_sandbox = os.path.join(ROOT, "output", "live_test3_root")
if not extras and os.path.isdir(default_sandbox):
    extras = [default_sandbox]                 # the richest corpus lives there
r = model_eval.build(ROOT, None, extra_roots=extras)
```

`model_eval.build`'s own docstring invites this: *"Harvest the main root plus any extra
**tenant**/sandbox roots"*. It concatenates harvested rows across roots into one
`books/model_eval_set.jsonl`. That corpus is what produces `model_shadow_report.json`,
which the Switchboard reads to grant a model a routing licence.

Today it only mixes the founder's own sandbox, which is harmless. But the feature is
built to take tenant roots, and the corpus contains bank descriptor strings and vendor
context — customer data. A licensing decision derived from a pooled corpus is also a
decision one tenant's data influenced for all tenants.

---

### S8 — Module-level mutable principle state **[T — dormant]**

Your finding, confirmed and bounded. `_PRINCIPLES` / `_PRINCIPLE_DIR` are module globals
mutated by `reload_principles()` (`cost_classifier.py:115-121`).

The bound matters: **`reload_principles` is called nowhere in the shipping code.** I
grepped every `.py` in the repo — the only references are its own definition. So in a
multi-tenant process the globals would be populated once and never repointed, and every
tenant would get the source tree's rules. Which is S3, not a new leak.

It is a real hazard for tests and tools (which is what the function exists for), and it
becomes an S1-class problem the instant anyone wires per-tenant principle directories
through `reload_principles()` rather than through the `directory` argument. The right fix
is to delete the global caching and let `Pepper` hold the loaded principles as instance
state — which is what every other Mind in the system already does.

---

### S9 — Credentials are per-root by mechanism, source-tree by practice **[V]**

The mechanism is clean. `crypto.get_api_key(root, name)` reads `root/.pepper.keys`
(DPAPI-sealed) then falls back to `root/<Name>.txt`. `llm_client.make_client(root, cfg)`
and `Switchboard(root, cfg)` both thread the root through correctly.

The practice is not. Every CLI callsite passes the source-tree `ROOT`:
`main.py:259, 262, 315, 341, 444` and `secure_keys(ROOT)`. The actual keys
(`API Key.txt`, `Open AI Key.txt`, `Open Router API.txt`, `.pepper.keys`) sit at the
source tree today.

So: **DPAPI binds keys to the Windows account, not to the root.** All ten tenants running
as one OS user share one DPAPI protection scope — any of them can decrypt any other's
`.pepper.keys`. That is fine if the ten roots are ten customers of *one* operator (the
founder), which is the actual business. It is not fine if it is ever presented as
customer-held key custody.

Practical consequence for 10 tenants: either give each root its own key files (10 copies
of the DeepSeek key, and 10x the blast radius on rotation), or accept one shared operator
key and drop any claim of per-tenant key custody. The second is honest and simpler; just
say so.

Note also `crypto.py:80-85`: off Windows, `encrypt`/`decrypt` are **identity functions**.
`.pepper.keys` and `.pepper.secret` are plaintext on a Linux deployment. `secret_mode()`
reports `"plain-file"` so it is visible, but nothing refuses to run.

---

## 2. Process model

**(a) One process per tenant, one root per tenant — SAFE TODAY.** This is the only
configuration the code supports. Everything in `Pepper.__init__` derives from `root`;
the two exceptions are S3 (IAS 1 principles, shared read-only — a correctness/audit
issue, not a data leak) and, if you use the CLI, S4/`frontview`. Requires: distinct
`.pepper.secret` per root (do **not** set `PEPPER_HMAC_KEY` globally), and distinct
`entity` strings.

**(b) One process, many tenants, sequentially — UNSAFE TODAY, fixable in an afternoon.**
What breaks, in order:

1. `cost_classifier._PRINCIPLES` caches on first load and never repoints (S8/S3).
   Tenant 1's principles serve tenants 2-10. Because the default dir is the source tree
   this is currently *uniform* rather than *first-wins*, but the moment per-root
   principles are wired up it becomes first-tenant-wins.
2. `frontview.html` at the source tree is overwritten per tenant, leaking the previous
   tenant's counterparties and halts to whoever opens it (S4).
3. `model_eval` pools roots (S7).
4. Anything that reads `crypto.get_api_key(ROOT, ...)` gets the source tree's keys, not
   the tenant's (S9).

Nothing here mixes *ledgers* — each `Pepper(root)` still writes only under its own root.
Sequential is a "state bleeds between runs" problem, not a "money lands in the wrong
book" problem. Fix S8 (drop the global), S3 (pass the dir), S4 (`p.root` for frontview),
and sequential becomes safe.

**(c) One process, many tenants, concurrently — UNSAFE, and not a small fix.** Everything
in (b), plus:

- `_LOCK` in `oauth_server` is a single global lock. It serializes but does not isolate,
  and two of the three handlers construct `Pepper` outside it (S5) — concurrent requests
  fork the hash chain.
- The `serve` webhook loop actively fans one Stripe event out across all connected
  tenants into one ledger (S2).
- `ChainedLedger.head` and `DecisionLog._last` are in-memory chain heads. Two live
  `Pepper` objects on one root are two writers to one append-only file with no file
  locking anywhere in the codebase. There is no `fcntl`/`msvcrt`/lockfile in the tree.
- Shared scratch paths keyed by driver name, not tenant (`base.sync`).

Concurrency would need a per-root writer lock (or a single-writer process per root) plus
the S2 factory change. That is real work, and the good news is that ten accounting
customers do not need it.

---

## 3. The collaborative mesh at 10 tenants

`mesh/collaborative.py` is a skeleton — all three functions raise `NotImplementedError`.
Assessing the design against its own stated boundaries:

**The k-anonymity claim does not survive contact with N=10, at any value of MIN_SUPPORT.**

The disclosure measure that matters is the posterior: given that a suggestion was emitted,
what is the probability that a *particular* tenant contributed it? Under exchangeability
that is exactly **k/N**.

| N (tenants) | MIN_SUPPORT | posterior a given tenant uses the vendor |
|---|---|---|
| 10 | 5 (as written) | **50%** |
| 10 | 3 | 30% |
| 10 | 2 | 20% |
| 10 | 10 | 100% (unanimity = total disclosure) |
| 100 | 5 | 5% |
| 1000 | 5 | 0.5% |

If the prior that a random customer uses some niche vendor is ~10%, a suggestion at
MIN_SUPPORT=5 of 10 moves the belief to 50% — a **5x** update about a *named, identifiable*
customer. And note the direction of the trap: **raising MIN_SUPPORT makes it worse, not
better**, because k/N rises. There is no setting that rescues it. The floor is k≥2 to be
an aggregate at all, which still gives 20%.

The usable rule: **N ≥ 20 × MIN_SUPPORT** for a ≤5% posterior. At MIN_SUPPORT=5 that means
**≥100 tenants**. The mesh is a 100-customer feature wearing a 10-customer constant.

Three further failures of the stated boundaries, independent of the count:

1. **Monotone support is a differencing oracle.** `support_count` only ever increases.
   Onboard customer 11; watch which vendors cross from 4 to 5 and start emitting
   suggestions. Every one of those is a vendor the new customer uses. With one join at a
   time, k-anonymity provides *zero* protection — the delta is a single tenant. This is
   the standard reason k-anonymity is not composable across updates, and at 10 tenants
   joins are frequent and individually visible.

2. **`support_count()` is an unguarded escape hatch.** `suggest_profile` enforces the
   floor; `support_count(vendor_key, profile)` returns the exact integer with no floor at
   all. Any caller reads counts of 1. The privacy property lives in one function and the
   module exports another that bypasses it.

3. **`contribute()` has no personal-data filter.** The pipeline is careful here —
   `vm.looks_personal()` keeps a person's name away from the enricher, the FER detectors,
   the embedder and the refiner, and `_resolve` tags them `is_individual: True` and never
   sends them anywhere (`pipeline.py:407-412`). `contribute(vendor_key, profile, tenant_id)`
   inherits none of that. Sole traders whose vendor name *is* a natural person
   ("J SMITH PLUMBING") would cross the tenant boundary, which breaks the module's own
   framing that the shared signal is "an aggregate fact about a third party (the vendor),
   not data about a tenant." Under GDPR a sole trader's trading name is personal data.

The advisory→ASK boundary is the one part that would hold: it is a routing decision in
the resolver, easy to enforce and easy to test. But "advisory only" limits the *accounting*
damage, not the *disclosure*. The disclosure happens when the suggestion is emitted.

**Recommendation: leave it a skeleton.** It buys a cold-start hint for unfamiliar vendors,
which the global vendor library plus per-tenant enrichment plus heal-on-encounter already
cover. It costs a GDPR argument you would have to win with a regulator using a k/N of 0.5.
Revisit above ~200 tenants, with `support_count` made private, a `looks_personal` gate on
`contribute`, and something that defends against the join-differencing attack (per-tenant
noise, or delayed/batched publication).

---

## 4. Recommendation for 10 customers

**One root per customer, one process per customer, one OS user for the operator. Do not
build a platform.** The directory-per-customer model is genuinely sufficient at this size,
and `Pepper.__init__` already implements it properly. What is missing is small and
specific.

**Must fix before customer 2 (roughly a day):**

1. **Bind the chain to the tenant.** Add a `tenant_id` to the genesis/seal record and
   include it in `audit_log._body()`. This is the only change that turns S1 from a
   convention into a mechanism, and it is cheap. Without it, key hygiene is the sole thing
   standing between ten customers and interchangeable books — and the docs currently
   recommend the posture that breaks it.
2. **Never set `PEPPER_HMAC_KEY` globally.** Let each root keep its own `.pepper.secret`.
   Amend the `crypto.py:145` comment, which currently points the other way.
3. **`main.py`: take a root.** `PEPPER_ROOT` env var or `--root`, defaulting to the
   current behaviour. Then fix `frontview()` to write to `p.root`.
4. **Do not run `serve` for more than one customer** until `pepper_factory` takes a
   tenant and maps it to a root. Until then, run one `serve` per customer on its own port,
   each with its own root — which the existing code supports unchanged.

**Should fix soon (half a day):**

5. Pass the principles directory: `cc.load_principles(tm/principles/ias1_function)` and a
   directory into `ias1.render()`. Fixes S3's isolation *and* the wrong `pack` stamp in
   the audit trail. Delete `_PRINCIPLES`/`_PRINCIPLE_DIR` and hold them on the `Pepper`
   instance while you are in there — that closes S8 permanently.
6. Move `p = pepper_factory()` inside `with _LOCK:` in the WhatsApp and email handlers
   (`oauth_server.py:108, 124`). Two-line fix for S5.
7. Make each customer's `entity` string unique and non-default, and add a startup check
   that refuses to run if two known roots produce the same `etag`. Consider dropping the
   `legacy=` grandfathering path now that it has served its purpose — it is an
   entity-less key that will outlive the migration it was written for.

**Explicitly do not build:** a tenant router, a shared database, the memory bus
(`memory_bus/bus.py`, also a skeleton, and its `get_rule_id(tenant_id, vendor_id)`
signature would reintroduce a shared cache you would then have to prove safe), or the
collaborative mesh. Ten directories and ten processes, each with its own key, is a
stronger isolation story than any of them — the boundary is the OS, not application logic.

**Where isolation currently depends on convention rather than mechanism** (the list worth
keeping):

| Boundary | Held by | Would be a mechanism if |
|---|---|---|
| Books belong to a tenant | Per-root key files, and nobody setting `PEPPER_HMAC_KEY` | `tenant_id` inside the hashed body |
| Learned functions don't cross | A prose `entity` string being unique | etag derived from a checked tenant id |
| One CLI run = one tenant | A hardcoded `ROOT` constant | An explicit root argument |
| Keys don't cross | Roots being separate directories | Per-tenant DPAPI scope (not available under one OS user) |
| IAS 1 rules are per-tenant | Nothing — they are shared and the per-root copy is inert | Callers passing the directory |
