# IAS 16 — Property, Plant & Equipment (Mind module)

> First Mind area-module. Plain-text principle layer; the engine that executes it
> is `backend/pepper/mind/areas/ias16_ppe.py`. Restated in our own words — IFRS
> paragraph numbers are cross-references, not quotations.
>
> Sibling modules: IAS 38 (intangibles), IAS 40 (investment property).

## 1. What this module owns

Tangible items the entity (a) has a **legal right** over and (b) that have **physical form**, held for **use** in operations (not for sale, not for investment), expected to be used for **more than one period**.

**Out of scope** (handed to other modules): held-for-sale assets (IFRS 5), investment property (IAS 40), intangibles (IAS 38), biological assets/produce (IAS 41), exploration assets (IFRS 6), mineral rights.

## 2. Recognition (para 7)

Capitalise **iff** (a) future economic benefits are probable, and (b) cost is reliably measurable. Judgement sets the *unit of measure* — insignificant items (tools, dies) may be aggregated; significant **components** are recognised and depreciated separately (para 43).

**Subsequent costs:** day-to-day servicing/repairs → **expense**. Replacing a part or a major inspection → **capitalise** and **derecognise** the replaced part/previous inspection.

## 3. Measurement at recognition — cost (para 16–22)

Cost = purchase price (net of trade discounts/rebates, incl. import duties & non-refundable taxes)
\+ **directly attributable** costs (site prep, delivery & handling, installation/assembly, testing, professional fees, directly-attributable employee benefits)
\+ initial estimate of **dismantling/restoration** provision (IAS 37)
\+ capitalised **borrowing cost** on a qualifying asset (IAS 23).

**Not** capitalised (→ expense): admin/general overhead, opening a new facility, staff training, advertising a new product, initial operating losses, relocation/reorganisation. Cost = **cash price equivalent** (deferred payment beyond normal credit → interest over the period). Asset **exchanges** measured at fair value unless the exchange lacks commercial substance or fair value isn't reliable.

## 4. Measurement after recognition — policy per CLASS (para 29)

Choose, **per class** (land; land & buildings; machinery; vehicles; furniture; office equipment; …):
- **Cost model** — cost − accumulated depreciation − accumulated impairment.
- **Revaluation model** — fair value at revaluation date (IFRS 13) − subsequent depreciation − subsequent impairment; revalue the **whole class**, with enough regularity that carrying amount ≈ fair value.

> For land & buildings, fair value is typically an **IFRS 13 Level 2** input — no active market, but recent transactions for similar property nearby, adjusted by a specialist.

## 5. Revaluation mechanics — the conditional split (para 39–41)

This is the part that is *not* a simple Dr/Cr:
- **Increase** → OCI, accumulated in **revaluation surplus** (equity) — **except** to the extent it reverses a prior decrease that hit P&L, which goes to **P&L**.
- **Decrease** → **P&L** — **except** to the extent of an existing surplus for that asset, which goes to **OCI** (reducing the surplus).
- On **disposal**, the remaining surplus for that asset is transferred to **retained earnings** (directly, **not** through P&L). It may also be released to retained earnings as the asset is used.

## 6. Depreciation (para 43–62)

- **Depreciable amount** = cost − residual value, allocated **systematically** over **useful life**.
- **Begins** when the asset is **available for use**; **ceases** at the earlier of held-for-sale (IFRS 5) and derecognition — **not** when idle.
- **Method** reflects the consumption pattern (straight-line / diminishing balance / units of production). A **revenue-based** method is prohibited (para 62A).
- Review useful life, residual and method **at least annually**; changes are a **change in estimate** (IAS 8), applied prospectively.
- **Land is not depreciated** (unlimited life) — always separated from buildings.
- Depreciation normally → P&L, but is **capitalised into another asset** when it is consumed producing it (e.g. manufacturing plant depreciation → inventory cost, IAS 2; dev-phase depreciation → intangible, IAS 38).

Useful lives follow **industry practice** — see the (planned) useful-life sub-codex.

## 7. Impairment (IAS 36 — summarised; detail in its own sub-module)

Carrying amount must not exceed **recoverable amount = higher of** (a) fair value less costs of disposal and (b) **value in use** (PV of future cash flows from continued use). Tested when there's an indicator (e.g. fire, damage, obsolescence). Where an asset doesn't generate independent cash flows, test the **CGU** — the smallest group of assets generating largely independent cash inflows. Loss → P&L (or **OCI first** to the extent of a revaluation surplus for that asset). Reversible (not goodwill) up to the depreciated-cost-without-impairment ceiling.

## 8. Borrowing cost (IAS 23 — summarised; detail in its own sub-module)

Borrowing costs **directly attributable** to acquiring/constructing a **qualifying asset** (one that takes a substantial period to get ready) are **capitalised** into its cost; general borrowings use a **capitalisation rate** (weighted average), capped at actual cost incurred. All other borrowing costs are **expensed**.

## 9. Derecognition (para 67–72)

On disposal, or when no future benefit is expected. **Gain/loss = net disposal proceeds − carrying amount**, recognised in **P&L** (gains are **not** revenue). Disposal date = when control transfers (IFRS 15). Replaced parts are derecognised.

## 10. Lifecycle events (closed vocabulary) → journal templates

Logical account roles: `ppe_cost`, `accumulated_depreciation` (contra), `accumulated_impairment` (contra), `depreciation_expense`, `impairment_loss`, `revaluation_surplus` (OCI/equity), `cwip`, `gain_loss_on_disposal`, plus `bank` / `accounts_payable` / `vat_input`.

| Event | Debit | Credit |
|---|---|---|
| **ACQUIRE** | ppe_cost (net + directly attributable), vat_input | bank / accounts_payable |
| **CWIP_ADD** (construction) | cwip (incl. capitalised borrowing cost) | bank / accounts_payable |
| **TRANSFER** (CWIP→PPE when ready; starts depreciation) | ppe_cost | cwip |
| **DEPRECIATE** (periodic, system-generated) | depreciation_expense | accumulated_depreciation |
| **REVALUE_UP** | ppe_cost | revaluation_surplus (OCI) *[P&L to extent it reverses a prior decrease]* |
| **REVALUE_DOWN** | P&L revaluation loss *[OCI to extent of existing surplus]* | ppe_cost |
| **IMPAIR** | impairment_loss (P&L) *[OCI first to extent of surplus]* | accumulated_impairment |
| **IMPAIR_REVERSE** | accumulated_impairment | impairment reversal (P&L), capped |
| **DISPOSE / SELL** | accumulated_depreciation, accumulated_impairment, bank (proceeds) | ppe_cost; **balancing** gain_loss_on_disposal (either side); + surplus→retained earnings |
| **DERECOGNISE** (scrap) | accumulated_depreciation, accumulated_impairment, loss | ppe_cost |

## 11. Per-asset state (the asset register)

`asset_id, class, cost_or_revalued, accumulated_depreciation, accumulated_impairment, revaluation_surplus_balance, useful_life_months, residual, method, depreciation_start, status (cwip | in_use | held_for_sale | disposed)`.

**NBV = cost/revalued − accumulated depreciation − accumulated impairment.**

## 12. The standing — NBV roll-forward (the "T-account")

Per asset and per class, as at any date:

```
Opening NBV
  + Additions
  ± Revaluation
  − Depreciation
  − Impairment
  ± Transfers
  − Disposal NBV
  = Closing NBV
```

This is the PPE movement note, computed to-date from the posted events.

## 13. Judgement inputs / policies (per entity & class)

Measurement model (cost vs revaluation) per class · useful life (→ sub-codex) · residual value · depreciation method (default straight-line) · componentisation · depreciation-start convention · revaluation frequency. *(v1: everything is material — no de-minimis; capitalise-vs-expense turns on the item's nature, not its size.)*

## 14. Sub-module boundaries — consume, never re-implement

`IAS 36` recoverable amount / CGU · `IFRS 13` fair value (land/buildings → Level 2) · `IAS 23` borrowing cost · `IAS 37` dismantling provision · `IFRS 5` held-for-sale (stops depreciation) · `IAS 40` investment-property transfers · `IAS 38` intangibles (sibling). This module calls them through clean interfaces and posts their results.

## 15. Acceptance — what the module must do

Record an asset · build its depreciation schedule · post ACQUIRE + periodic DEPRECIATE + REVALUE + IMPAIR + TRANSFER + DISPOSE · show carrying amount and the movement roll-forward as-at/to-date · always balance (debits = credits).

## 16. v1 policy & defaults (founder, 2026-06-24)

- **Measurement model:** **cost model is the default for every class.** The revaluation model stays in the engine but is **opt-in per class** and flagged *"requires specialist valuation (IFRS 13)"* — startups stay on cost.
- **Depreciation convention:** **straight-line**, **residual value = 0** (depreciate full cost), **full month in the month of acquisition, none in the month of disposal**. Monthly charge = cost ÷ useful-life-months. (Practical proxy for "available for use"; the timing difference is immaterial for a startup.)
- **Useful life:** per category, from the founder's depreciation table (industry practice).
- **Auto asset-register tag:** every capitalised acquisition arriving via the bank **auto-opens an asset-register row** — generated asset number, acquisition date, class, cost, useful life, method, source transaction id. No manual entry. The register is pullable any time, as at any date.
- **Cost accumulation (directly attributable costs):** an asset's cost may be built from **multiple bank lines** — the item + delivery + necessary installation/fitting (+ integral operating software, which is PPE not IAS 38 when needed to run the hardware). Subsequent capitalisable lines attach to an open asset; *which* asset a delivery belongs to is an ambiguity → defaults to **ASK**, unless a confident heuristic matches.

## 17. Cash vs accrual basis

The module reads the entity's accounting basis (entity policy profile):
- **Accrual:** capitalise → depreciate monthly → accumulated depreciation → on disposal, gain/loss to **P&L**.
- **Cash:** depreciation is a **non-cash** expense → **suppressed** (no depreciation postings); the asset is still capitalised on the balance sheet. **Disposal:** Dr Cash (received) · Cr PPE Cost (original cost) · balancing Dr/Cr **Owner's Equity / Capital** (no P&L gain/loss).
- Because the register stores cost + acquisition date + useful life **regardless of basis**, the accrual depreciation schedule is always *derivable* even when cash-basis books don't post it (dual-basis from one register).

## 18. Disclosure — the reconciliation note

The module's primary disclosure output, by class, in two parts:
- **Cost** roll-forward: Opening + Additions (+ Acquisitions via business combination) ± Reclassifications (to investment property / held-for-sale) − Disposals (± FX) = Closing.
- **Accumulated depreciation & impairment** roll-forward: Opening + Depreciation + Impairment − Reversal ± Reclassifications − Disposals (± FX) = Closing.
- **Carrying amounts** = Cost − Accumulated depreciation & impairment, at each date.

**Classes (v1, configurable):** Land & buildings · **Equipment** (renamed from "Plant & equipment" — laptops, servers, data storage, etc.) · Fixtures & fittings (office furniture, fit-out e.g. false ceiling) · **Under construction** (= CWIP). v1 implements the core lines (Opening/Additions/Disposals/Depreciation/Impairment/Closing); business combinations, reclassifications and FX are supported-but-rare and deferred for the startup demo.

## 19. Scope gate — what the module records vs ignores

The module owns its IAS 16 recognition predicate and acts **only** on transactions in its scope; everything else it leaves alone. The Resolver asks every area-module `claims(txn, facts)` and dispatches accordingly.
- **Claims (records):** a capitalisable acquisition of a tangible item held for use for >1 period (durable hardware/furniture/property — by nature, from the Navigator's facts); a directly-attributable cost (delivery/installation/integral software) that attaches to an open asset; a disposal matching a registered asset.
- **Ignores (passes through):** consumables, services/SaaS, day-to-day repairs, payroll, intangibles (→ IAS 38), investment property (→ IAS 40), held-for-sale (→ IFRS 5), inventory.

## 20. Final v1 inputs (locked 2026-06-24)

- **VAT:** entity status comes from onboarding; demo entity is **registered/recoverable** → capitalise **net**. VAT is extracted from the gross bank line at **20/120** and posted to `vat_input` (e.g. £500 gross → £83.33 VAT input, £416.67 to PPE — 20/120 of gross, *not* 20% of gross).
- **Cost-grouping:** **auto-attach** delivery/installation/integral-software lines to the related open asset by heuristic (temporal proximity + relatedness); the grouping is recorded in the audit trail and is reversible; only genuinely ambiguous lines fall back to review.
- **Base currency:** **GBP (£)**, single-currency v1 — the FX line in the reconciliation note is deferred.
- **Asset number:** **random class-prefixed tag** (e.g. `EQUIP-7F3A21`).
- **Useful life:** founder's per-category table pending; the demo runs on clearly-marked **placeholders** (Equipment 36m, etc.) until it arrives.
