# Pepper — open work

Generated 31 July 2026. Every item states what is *measured*, not what is felt.

State tonight: **67/67 tests · 26/26 sabotages caught · engine 100% effect, 100% routing,
80% held-out · bench 20 models on $0.0924 of $1.70**

---

## P0 — privacy gate is real but not airtight

### P0.1 · Nine callsites hold a raw client and bypass Gate 3

The residency gate lives in `Switchboard.call`. Anything holding a client directly never
reaches it, and **this is the item that would pass every test while leaking**:

```
cognitive/kernel.py:441          mind/cost_classifier.py:222
ingestion/email_in.py:335        mind/prepayment.py:108
mind/principle_memory.py:259     navigator/model_shadow.py:153,220,225,231
```

`model_shadow` is the sharpest: shadow evaluation deliberately sends the *same* payload
to a second model, so any bypass there doubles the exposure it was measuring.

**Do:** route every one through `pepper.llm(task)`. Then a sabotage that patches
`Switchboard.call` to a no-op must break the suite — if any callsite survives it, the
bypass is still there.

### P0.2 · Retention, not just transfer

Self-hosting answers *where inference happens*. It does not answer what the inference
server writes to disk: request logs, prompt caches, crash dumps, support bundles. A
local gemma-4 that logs prompts is a local copy of everything the gate refused to send
away.

**Do:** decide and document what the inference server retains before it sees real mail.

### P0.3 · The tagger's blind spots are known and unmeasured

`data_class` catches patterned identifiers. It cannot see a bare name (`Daniel Okafor`),
a codename, a health or legal detail in free text — minimisation removes those only
because their lines answer no question. That is real defence, but it is *incidental*.

**Do:** a held-out privacy corpus, same discipline as the Mind's — payloads the
detectors were not written against, asserting class and leakage. Without it we know the
tagger works on the examples I wrote it for and nothing else.

---

## P1 — CWIP: the register exists, nothing feeds it

Built (`ledger/cwip.py`, 3 tests): projects, attach/detach, close on the
available-for-use date, component split, ageing on silence, abandon, control roll-up,
`is_candidate()` gating behind an IAS 16 capital decision.

**Not built — the whole detection half:**

| | |
|---|---|
| **P1.1 Suspense parking for candidates** | `is_candidate()` says yes and then nothing happens. Park in the existing suspense (material suspense already blocks the seal, so resolution posts on the item's own date). |
| **P1.2 Cluster detector** | ≥2 construction signals in a window. Needs the project-only trade list (architect, structural engineer, QS, scaffolding, skip hire, plant hire, groundworks) as a **static shipped list** — vendor *instances* learned across tenants is a data-sharing decision, not an implementation detail. |
| **P1.3 Job-reference matcher** | `WAREHOUSE EXT`, `PHASE 2`, `INTERIM CERT 3`, `APPLICATION FOR PAYMENT 2`, retention. The strongest signal and the cheapest: two invoices sharing a job ref is a project *declared by the vendor*. |
| **P1.4 Magnitude with a cold-start guard** | `amount > average × 10` is undefined for a new tenant — everything is a spike, the founder is flooded in week one, learns to say no, and the signal dies from being wrong early. Require N observations, return UNKNOWN below that. |
| **P1.5 The third question** | All four signals detect *construction*. CWIP additionally needs *not usable yet*. A £12k boiler replacement trips every signal and is IAS 16.13, depreciated from day one. Ask **"is it finished and in use?"** on the top tier or we open projects for finished assets. |
| **P1.6 WhatsApp conversation** | qwen asks and parses the reply (`question_word` + `reply_interpret`, both its earned closed-world lanes); the human judges; the deterministic core posts. |
| **P1.7 Month-end nudge** | Not "6 items in WIP" — the IAS 16.55 question: *"£84,200, 23 invoices, nothing added in 6 weeks. Available for use? Depreciation should have started."* |
| **P1.8 Close → depreciation schedule** | `close_project()` returns per-component cost and lives. Nothing consumes it yet, so **closing a project does not currently start depreciating anything.** |
| **P1.9 Capitalisation ceiling** | IAS 16.20 stops capitalisation at available-for-use. `detach()` exists; nothing *detects* that a cost arrived after the ceiling. |
| **P1.10 CWIP invariant in `verify()`** | `assert_ties` and `assert_not_depreciated` exist and are called by tests only. Until `close()` runs them, a control break cannot block a seal. |

Also unbuilt and named for honesty: IAS 23 borrowing costs on a qualifying asset.

---

## P2 — the Mind is thin

| | measured |
|---|---|
| IAS 16 coverage | 46% of decision paragraphs (floor 30%) |
| IAS 38 coverage | 34% (floor 30%) |
| **IFRS 15** | **12 files, 0 live rules** — 13 corpus cases unscorable |
| Held-out generalisation | 80%, gap +20 pts against the probe set |

**P2.1 · The lathe, and what it stands for.** `Purchase of a CNC lathe` — no mind claims
it. IAS16.07 knows `machine`, `machinery`, `equipment`, `tool`, not `lathe`. Also missing:
`Repainting the warehouse exterior`, `Replacement compressor unit`, `registered design
right`. **Deliberately not fixed** — adding a held-out probe's exact words is how a
held-out set stops being one. Needs an authoring tranche from the standards, or the
semantic rung, not a reflex.

**P2.2 · Construction materials vocabulary.** `Sand, cement and blocks from the builders
merchant` → nobody claims → the most obvious CWIP input never reaches the detector. Same
discipline as P2.1: author it from IAS 16.16-17, not from my failing probe.

**P2.3 · Decide what IFRS 15's files are for.** Either they carry trigger rules, or the
Revenue Contract Engine gets its own harness shape — it eats contracts, not descriptions.
Right now they are documents the gate reports and does not fail on.

**P2.4 · `NEEDS_FACT` is built and unset.** `Claim` carries the status. CT-001 routes
correctly today by *nobody* claiming — safe but thin. The better answer is IAS 38 claiming
the domain and naming what it cannot see: *"mine, but the hosting arrangement is not
stated."* This is also the deterministic answer to DeepSeek's 73.6% control score.

---

## P3 — the router is proven and not deployed

**P3.1 · `live_pipeline` still uses the disown check.** The claims router is verified in
the harness (54.5% → 100%), the gates and 3 sabotages. Swapping it into the path that
posts real entries needs its own increment with Decision Record wiring —
`router.explain()` is written for it, so a sealed book will show *why* a standard owned a
posting, not only what it decided.

---

## P4 — bench and evidence

| | |
|---|---|
| **P4.1** | Two bad slugs SKIPPED, never measured: `qwen/qwen3-235b-a22b-instruct-2507`, `nvidia/nemotron-nano-9b-v2`. The guard was right to refuse; the slugs are wrong. |
| **P4.2** | Seven models have spoiled screens (1–4 missing calls). `llama-3.1-8b` at 7.7% with 4/12 missing is probably transport, and it should not sit at the bottom of a table on a number it may not deserve. |
| **P4.3** | `reply_interpret` and `invoice_extract` still have **0 rows** of shadow corpus — two of the three sensitive lanes have no evidence at all. |
| **P4.4** | Re-run `model_shadow` against the ratified IFRS corpus; the old smoke's ranking correlates **+0.118** with IFRS ability and should not be used to pick a lane. |

---

## P5 — older, still open

| | |
|---|---|
| **P5.1** | **OCR / scanned invoices.** Never finished. Unresolved finding: a `pdf_text.py`-only change would auto-post any OCR'd invoice under £500. |
| **P5.2** | `MAX_TEXT_CHARS = 400000` truncated IFRS 15 mid-sentence. Sized for invoices, used for standards. |
| **P5.3** | **`ifrs_cases.jsonl` — the 42 base cases — is missing.** Not in repo, git history, or Downloads. Recorded as copied; never landed. |
| **P5.4** | Persistent embedding cache (privacy + offline resilience). |
| **P5.5** | Confirm the model-removal commands ran: `ollama rm bge-large mxbai-embed-large`, `rmdir /s /q C:\pepper-models`. **Keep `qwen2.5:3b`.** |
| **P5.6** | OpenAI embeddings still live for the semantic rung — a remote call outside Gate 3, deferred to V2 by decision. Worth re-examining now residency exists. |

---

## Not on this list

Things decided, not deferred:

- **DeepSeek stays primary for IFRS.** Measured top of 20 (83.5% full corpus), and IFRS is
  OPEN_WORLD so the class gate holds regardless.
- **gemma-4 is the shadow candidate** — 78.9%, 94.3% on controls, half qwen3-next's
  contradictions. Slow (1,131s vs 513s), which does not matter for a lane that observes.
- **Components carried in CWIP from the start** — cannot be retrofitted.
