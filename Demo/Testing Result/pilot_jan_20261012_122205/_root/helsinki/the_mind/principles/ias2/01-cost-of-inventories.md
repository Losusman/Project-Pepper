# IAS 2 — Inventories

## The principle

Buying stock is **not a cost**. It is an exchange of one asset for another.

```
Dr  Inventory              (asset)
    Cr  Cash / Payables    (asset / liability)
```

Nothing reaches profit or loss on the day the stock is bought.

## When the cost arises

IAS 2.34 — the carrying amount of inventories is recognised as an expense **in the period
in which the related revenue is recognised**. Not when the stock was paid for.

The amount is **derived**, never observed:

```
    Opening inventory
+   Purchases
−   Closing inventory
=   Cost of materials sold
```

```
Dr  Cost of sales
    Cr  Inventory
```

## The fact the engine cannot produce

**Closing inventory is a count.** No bank feed, no invoice, no model can produce it. A
person walks the stockroom and asserts what was there on a date. IAS 2.36(b) requires it
disclosed.

The engine therefore:

- **asks** for it at each period end where stock moved
- **refuses to close** that period until it has it
- **never** estimates it, infers it, or carries the prior figure forward

A cost of sales derived from a guessed closing figure is wrong in the P&L, wrong in the
balance sheet, and wrong invisibly — the accounts balance to the penny either way. That is
the one class of error this system exists to refuse.

## What is inventory here

Only a purchase from a vendor that sells **goods**.

A **service consumed on receipt is never inventory** — cloud compute, an audit fee, a
flight, a subscription. The engine settles goods-versus-services from the enriched vendor
profile and does not form a second opinion about the same vendor.

Prepaid **service capacity** — a GPU reservation bought in advance — is a **prepayment**,
not inventory. It has its own standard and its own module. Putting a service into a stock
count would be a category error that no stocktake could ever reconcile.

## Measurement

IAS 2.9 — inventories are measured at the **lower of cost and net realisable value**.

The engine currently carries inventory at **cost only** (IAS 2.10 — purchase price plus
costs of bringing the stock to its present location and condition). A write-down to net
realisable value is a judgement about the specific stock and its market, which is a
founder decision, not a derivation. It is **not yet implemented**, and until it is, an
entity holding impaired stock will overstate the asset.

Cost formula: the policy election is `policy.inventory` in `pepper.config.json`
(FIFO | weighted_average). **It is currently declared and not consumed** — the engine
holds a single pooled cost, so the election has no effect. This matters only once stock is
tracked by line rather than in total.

## What was wrong before this pack existed

Every purchase the cost classifier called `cost_of_sales` posted straight to the P&L on
payment. Close Router showed **£658,477 of revenue against £5,575,281 of "cost of
sales"**, and carried **no inventory on the balance sheet at all**. That figure was never
cost of sales — it was purchases, which is a different number in any period where the
stock level moves. Gross profit was unanswerable.
