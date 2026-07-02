# 02 — Glossary (the load-bearing words)

These four terms are used precisely throughout the codebase. Getting them
straight prevents most confusion.

## The Mind  — *deterministic, global, human-authored*

The knowledge base of **what is correct**. It contains:

- the **Chart of Accounts** (IFRS-tagged accounts), and
- the **Rule library** — posting templates that say, for a given vendor type,
  exactly which accounts to debit/credit, how VAT is treated, and (optionally) a
  **schedule** for deferrals/accruals.

The Mind is *data*, not code. It does not change per transaction. It is authored
and versioned by the accounting owner. "It doesn't think; it is."

Lives in: [`the_mind/`](../the_mind/). Loaded/validated by `backend/pepper/mind/`.

## The Mesh  — *dynamic, per-tenant, the automation graph*

The living graph of **Vendor → Relationship → Rule** bindings *for a specific
customer*. When a vendor is bound to a Mind rule, that binding is the
"relationship". Once bound, every future transaction from that vendor is posted
automatically using the bound rule.

The Mesh is the source of truth for *which rule a given customer uses for a given
vendor*. It is built up by the Navigator (proposing) + humans (confirming/
overriding).

Lives in: `backend/pepper/mesh/` + the `mesh_bindings` DB table.

> Mind vs Mesh in one line: the **Mind** is the global rulebook; the **Mesh** is
> this customer's filled-in answer key of which rule each vendor uses.

## The Navigator  — *the only AI*

An LLM (Claude) whose **sole** job is classification: given a cleaned vendor name
and the list of available Mind rules, return the best-matching `rule_id` **and a
confidence**. If nothing matches confidently, it returns `null` → human review.

It is structurally forbidden from authoring journal entries. Its output is a
*pointer into the Mind*, never accounting itself.

Lives in: `backend/pepper/navigator/`.

## The Memory Bus  — *the hot cache*

A fast key-value layer (Redis) holding `vendor_id → rule_id` so that known
vendors skip the Navigator entirely. The Mesh (Postgres) is the durable source of
truth; the Memory Bus is the speed layer in front of it.

**Bus-first flow:** check Bus → if hit, use rule → if miss, consult Mesh →
if still unknown, call Navigator → write the answer back to Mesh + Bus.

Lives in: `backend/pepper/memory_bus/`.

---

## Supporting terms

- **Posting template** — the part of a rule describing the debit/credit lines
  (and VAT handling) to emit. May include a **schedule**.
- **Schedule / deferral** — future-dated postings generated from one rule (e.g.
  monthly amortisation of a prepayment).
- **account_role** — a logical slot in a rule (e.g. `prepaid_expense`) mapped to a
  concrete CoA account per tenant, so one rule works across different charts.
- **Tenant** — one customer business (Pepper is multi-tenant).
- **Human review queue** — where unmatched/low-confidence transactions wait.
