# What must run on our own metal before production

Every row is a place text leaves the machine today. "Self-hosted" means an endpoint
`Switchboard.on_our_infrastructure()` accepts — it reads the URL, not the config's
adjective, so open weights on OpenRouter do **not** count.

Status as of 31 July 2026.

---

## 1. Blocking — private text is leaving today

| lane | carries | today | needed |
|---|---|---|---|
| **`reply_interpret`** | the sentence the owner typed on their phone | **DeepSeek** | a local model that earns the lane |
| **`invoice_extract`** | invoice body (minimised + redacted + masked) | **DeepSeek** | same |
| **embeddings** (semantic rung) | transaction descriptions | **OpenAI** | local embedder |

`reply_interpret` is the sharpest: declared SENSITIVE, and routing to the primary
*because* it has no licence. Gate 3 does not catch it — free-text names read as DERIVED:

```
"that one is Sarah for childcare"    DERIVED   leaves=True
```

**No model tested can earn it.** Two-part floor is 85% accuracy AND 80% abstention:

| model | accuracy | abstention | verdict |
|---|---|---|---|
| null (always-NOT_SURE) | 33.3% | 100% | — |
| `qwen2.5:3b` (local) | 62.5% | — | FAIL |
| `gemma3:4b` (local) | 77.8% | — | FAIL |
| `gemma-4-26b` (OpenRouter) | 84.3% | 58.3% | **FAIL both** |

All three share one failure: **they answer everything.** gemma-4 never declined once, and
forced "vat rebate from hmrc" onto REFUND and "corporation tax" onto SUPPLIER_PAYMENT —
concepts the whitelist does not contain. The hard part of this lane is not classification,
it is knowing when the reply does not determine an answer.

Candidates not yet tried: `qwen2.5:7b`/`14b`, `mistral-small-3.2-24b`, a fine-tune on the
option vocabulary. Worth trying prompt work first — the current prompt asks for a choice
and mentions UNSURE once; it does not make declining the default.

## 2. Already self-hosted

| lane | model | evidence |
|---|---|---|
| `question_word` | `qwen2.5:3b` at 127.0.0.1 | cleared, n=266 |

The only lane that is where it should be.

## 3. Stays remote by design — the class gate, not an oversight

`vendor_enrich` · `facet` · `function_classify` · `ias16_refine` · `ias38_refine`

OPEN_WORLD: they need world knowledge or IFRS judgement, so they stay on DeepSeek
whatever a local model scores. **But they still carry descriptions**, so Gate 3 governs
the payload even though the class gate governs the lane. Two separate questions with two
separate answers, and both must be right.

## 4. Not built yet — decide before building

| | |
|---|---|
| **OCR** | Nothing exists. `pdftotext` → `pypdf` → raise. A scan halts today *because* there is no OCR, and adding it removes that guard. Build the evidence tier first (`extractor='ocr'`, `degraded=True`, halt keyed on "was this OCR"), then **PaddleOCR** or **Surya** self-hosted. Not Baidu's API — an image is the one payload that cannot be minimised before sending, because you do not know what is in it until after. |
| **VLM second reader** | Optional. DeepSeek-OCR self-hosted as a *second opinion* that must agree on the total, never as the sole source. VLMs hallucinate plausible numbers, which is the worst failure shape here. |

---

## Order of work

1. **Close the fail-closed hole.** A SENSITIVE lane with no licence currently falls
   through to the primary in silence. `Switchboard.call` only fails closed when the route
   is *already* local. That should be a refusal regardless of which models we pick, and it
   is a small change.
2. **Local embedder.** The semantic rung sends descriptions to OpenAI on every match. It
   was deferred to V2 on a cost argument that no longer applies now residency exists.
3. **Earn `reply_interpret`.** Prompt work, then bigger local candidates. Until then the
   honest options are DeepSeek (current exposure) or taps-only (safe, less convenient).
4. **`invoice_extract`.** Lower urgency: the payload is already minimised, redacted and
   masked to DERIVED before it is sent. Real, but the smallest of the three.
5. **OCR**, when scanned invoices become a real volume.

## Hardware, roughly

The binding constraint is `reply_interpret` and `invoice_extract` needing a model in the
7B–27B range rather than 3B. A single 24GB GPU covers a 7B–14B comfortably and a quantised
27B at reduced throughput. Both lanes are interactive-latency, not batch, so throughput
matters less than a warm model.

`qwen2.5:3b` already runs on CPU at ~2s/row, which is adequate for `question_word` and
would not be for anything larger.
