# 05 — The Mesh: the vendor-wise graph

The Mesh is what makes Pepper **vendor-wise instead of transaction-wise**. It is
the per-tenant graph that remembers, for each vendor, which Mind rule to apply —
so the work of categorising is done **once per relationship**, not once per row.

## Nodes and edges

```
 Tenant
   │ owns
   ▼
 Vendor ──── bound_to ───►  Rule (in the Mind, by rule_id + version)
   │                              │
   │ resolves roles via          │ defines account_roles
   ▼                              ▼
 Account-role map  ─────────►  Chart of Accounts (this tenant)
```

- **Vendor** — a normalised counterparty for one tenant (e.g. "Adobe"). Created
  by normalization; may also carry aliases (the messy strings seen in feeds).
- **Binding** — the edge `Vendor → rule_id@version`. This *is* "the relationship".
  Carries: who created it (Navigator vX / Human), confidence, status
  (`active` | `proposed` | `superseded`), timestamps.
- **Account-role map** — per tenant, maps a rule's logical roles
  (`prepaid_expense`, `bank`, …) to that tenant's concrete CoA accounts.

## How a binding is created

1. A transaction for an **unknown** vendor arrives.
2. Navigator proposes `rule_id` + confidence.
3. If confidence ≥ threshold → create an **active** binding automatically.
   If below → create a **proposed** binding and queue for human confirmation.
4. A human can confirm, change, or reject — see corrections below.

Once a binding is `active`, the Memory Bus caches `vendor_id → rule_id` and the
Navigator is never called for that vendor again (until a human changes it).

## Mesh vs Memory Bus

- **Mesh** = durable source of truth (Postgres, table `mesh_bindings`).
- **Memory Bus** = hot cache (Redis) derived from the Mesh.

Read order is always Bus → Mesh → Navigator. Writes go to Mesh first, then the
Bus is updated/invalidated. The Bus can be rebuilt from the Mesh at any time.

## Overrides & corrections (human-in-the-loop)

When a human changes a vendor's mapping, three things must happen atomically:

1. **Mesh:** mark the old binding `superseded`, create the new `active` binding.
2. **Memory Bus:** invalidate/update the cached `vendor_id → rule_id`.
3. **Ledger:** reverse affected journal entries and re-post under the new rule
   (handled by `pepper/governance/corrections.py`). History is never edited.

Whether a re-mapping is retroactive (re-books past transactions) or
prospective-only is a **policy** decision — flag per correction. (Beta default:
prospective, with an explicit "re-book history" action.)

## Why vendor-wise pays off

- **Effort → 0:** the Nth transaction from a known vendor costs no AI call and no
  human attention.
- **Consistency:** the same vendor is always booked the same way; no drift.
- **Auditability:** "why was this booked thus?" → "because of binding B, created
  by X on date D, pointing at rule R@v." Clean story.

## Open questions

- Vendor identity across tenants: is "Adobe" a global vendor with per-tenant
  bindings, or a per-tenant vendor? (Leaning: global vendor registry + per-tenant
  bindings, so Navigator learnings can — carefully — generalise.)
- Sub-vendor granularity: does "Amazon" need splitting into AWS vs Marketplace vs
  retail? (Yes — different rules. Normalization must distinguish them.)
