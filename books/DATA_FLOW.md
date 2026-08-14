# Pepper — data flow, bank line to journal entry

**Open the interactive diagram:** [pepper-data-flow.canvas.tsx](file:///C:/Users/losus/.cursor/projects/c-Users-losus-OneDrive-Documents-Project-Pepper/canvases/pepper-data-flow.canvas.tsx) — click to open beside the chat. Use the phase tabs (Overview, Intake, Identity, …) to zoom each stage.

Every edge is labelled with **what data moves**, not what the step *does*. Colour marks **where that data is allowed to go**:

| colour | meaning |
|--------|---------|
| **Green** | Deterministic engine — stays in the building |
| **Blue** | Local LLM on our own metal |
| **Orange** | Paid API — data leaves to DeepSeek or OpenAI |
| **Gold** | Persistent store — SQLite registers |
| **Grey dashed** | Not built yet |

---

## At a glance

```mermaid
flowchart LR
    classDef det fill:#D4EDE4,stroke:#0E6F5C,stroke-width:2px,color:#0B3D33
    classDef local fill:#D6E0F5,stroke:#33518F,stroke-width:2px,color:#1B2B4D
    classDef store fill:#FFF3C4,stroke:#9A7B0A,stroke-width:2px,color:#4A3A0D

    A["1 Sources"]:::det
    B["2 Intake"]:::det
    C["3 Identity"]:::det
    D["4 Classify"]:::det
    E["5 Human loop"]:::local
    F["6 Books"]:::store

    A --> B --> C --> D
    D -->|verdict ready| F
    D -->|needs owner| E --> F
    B -->|invoice reply| E
```

---

## Full pipeline

Nodes shared across stages (`WA`, `PROFILE`, `OWNER`, etc.) are declared once **outside** subgraphs so cross-stage edges render correctly.

```mermaid
flowchart TB
    classDef det fill:#D4EDE4,stroke:#0E6F5C,stroke-width:2px,color:#0B3D33
    classDef local fill:#D6E0F5,stroke:#33518F,stroke-width:2px,color:#1B2B4D
    classDef api fill:#F9E4D0,stroke:#C45A1A,stroke-width:2px,color:#5C2A0D
    classDef gap fill:#ECEFF3,stroke:#8892A0,stroke-width:2px,stroke-dasharray:6 4,color:#3E464F
    classDef store fill:#FFF3C4,stroke:#9A7B0A,stroke-width:2px,color:#4A3A0D

    BANK(["BANK LINE"]):::det
    MAIL(["EMAIL"]):::det
    WA(["WHATSAPP REPLY"]):::det

    PDF["pdftotext"]:::det
    SCAN{"has text?"}:::det
    HALTSCAN["HALT scan"]:::det
    OCR["OCR - not built"]:::gap
    INJ["injection screen"]:::det
    MIN["minimise"]:::det
    RED["redact PII"]:::det
    MASK["mask blanks"]:::det
    G3{"GATE 3"}:::det

    FER["FER engine"]:::det
    PERSON{"personal?"}:::det
    HALTP["HALT name"]:::det
    MESH[("vendor mesh")]:::store
    VE["vendor_enrich"]:::api
    PROFILE["vendor profile"]:::det

    ROUTER{"claims router"}:::det
    I16["IAS 16"]:::det
    I38["IAS 38"]:::det
    RESOLVE{"who owns?"}:::det
    REFINE["ias refine"]:::api
    SEM["semantic rung"]:::api
    OWNER["owner + effect"]:::det
    CC{"cost classifier"}:::det
    FN["function_classify"]:::api
    FUNC["IAS 1 function"]:::det

    SUSP[("SUSPENSE")]:::store
    QW["question_word"]:::local
    WAOUT(["WHATSAPP OUT"]):::det
    RI["reply_interpret"]:::api
    CONF["confirm YES"]:::det
    TAP["deterministic tap"]:::det

    POST["double-entry post"]:::det
    CHAIN[("hash chain")]:::store
    SUB[("subledger")]:::store
    TR[("temporal register")]:::store
    CLOSE{"CLOSE 14x"}:::det
    BLOCKED["CLOSE REFUSED"]:::det
    SEAL["seal RFC3161"]:::det
    OUT(["trial balance / pack"]):::det

    MAIL -->|PDF bytes| PDF --> SCAN
    SCAN -->|no text| HALTSCAN
    SCAN -.->|OCR removes guard| OCR
    SCAN -->|text| INJ
    WA -->|reply| INJ --> MIN --> RED --> MASK --> G3

    BANK -->|desc + amount| FER --> PERSON
    PERSON -->|yes| HALTP
    PERSON -->|merchant| MESH
    MESH -->|known| PROFILE
    MESH -->|unknown| VE --> PROFILE
    VE -.->|writeback| MESH

    PROFILE --> ROUTER --> I16 & I38 --> RESOLVE
    RESOLVE -->|both claim| OWNER
    RESOLVE -->|no claim| REFINE & SEM --> OWNER
    PROFILE --> CC
    CC -->|97/100| FN --> FUNC
    CC -->|3/100| FUNC

    OWNER -->|no verdict| SUSP
    FUNC -->|no function| SUSP
    SUSP --> QW --> WAOUT
    WAOUT -.->|tap| TAP
    WAOUT -.->|type| WA
    G3 --> RI --> CONF --> TAP

    OWNER & FUNC & TAP --> POST
    POST --> CHAIN & SUB & TR
    TR -.->|monthly legs| POST
    CHAIN & SUB --> CLOSE
    SUSP -->|blocks| CLOSE
    CLOSE -->|pass| SEAL --> OUT
    CLOSE -->|fail| BLOCKED
```

---

## What crosses the wire today

| Data that leaves | Destination | Why |
|------------------|-------------|-----|
| Unknown merchant string | DeepSeek | `vendor_enrich` — no mesh hit |
| Purchase description | DeepSeek | `ias16_refine` / `ias38_refine` — no rule matched |
| Transaction description | **OpenAI** | Semantic rung embeddings — every semantic match |
| Description + vendor + entity | DeepSeek | `function_classify` — 97 of 100 real rows |
| Owner's typed sentence | DeepSeek | `reply_interpret` — no deterministic match |
| Invoice text (minimised, redacted, masked) | DeepSeek | `invoice_extract` after Gate 3 |

**Stays on our metal:** `question_word` (qwen2.5:3b) and everything after the post.

---

## Not built yet

| Gap | Impact on the chart |
|-----|---------------------|
| **OCR** | Adding it *replaces* the scan guard — it does not sit beside it |
| **CWIP feed** | Register exists; nothing routes into it yet |
| **IFRS 15 rules** | 12 principle files, 0 executable rules |
