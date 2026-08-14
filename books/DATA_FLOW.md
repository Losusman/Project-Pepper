# Pepper — data flow, bank line to journal entry

Every edge is labelled with **what data moves**, not what the step *does*. Colour tells you
**where that data is allowed to go**:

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
%%{init: {'theme':'base', 'themeVariables': {'fontSize':'15px', 'fontFamily':'Segoe UI, system-ui, sans-serif'}, 'flowchart': {'curve':'basis', 'padding':24, 'nodeSpacing':50, 'rankSpacing':60}}}%%
flowchart LR
    classDef det fill:#D4EDE4,stroke:#0E6F5C,stroke-width:3px,color:#0B3D33
    classDef local fill:#D6E0F5,stroke:#33518F,stroke-width:3px,color:#1B2B4D
    classDef api fill:#F9E4D0,stroke:#C45A1A,stroke-width:3px,color:#5C2A0D
    classDef gap fill:#ECEFF3,stroke:#8892A0,stroke-width:2px,stroke-dasharray:6 4,color:#3E464F
    classDef store fill:#FFF3C4,stroke:#9A7B0A,stroke-width:3px,color:#4A3A0D

    A["① Sources<br/>bank · email · WhatsApp"]:::det
    B["② Intake & guard<br/>PDF · injection · Gate 3"]:::det
    C["③ Identity<br/>FER · vendor mesh"]:::det
    D["④ Classify<br/>claims router · cost classifier"]:::det
    E["⑤ Human loop<br/>suspense · question · reply"]:::local
    F["⑥ Books<br/>post · chain · close · seal"]:::store

    A --> B --> C --> D
    D -->|"verdict ready"| F
    D -->|"needs owner"| E --> F
    B -->|"invoice reply"| E

    linkStyle default stroke-width:2px
```

---

## Full pipeline

```mermaid
%%{init: {'theme':'base', 'themeVariables': {'fontSize':'14px', 'fontFamily':'Segoe UI, system-ui, sans-serif', 'lineColor':'#5A6578'}, 'flowchart': {'curve':'basis', 'padding':20, 'nodeSpacing':45, 'rankSpacing':55, 'htmlLabels':true}}}%%
flowchart TB
    classDef det fill:#D4EDE4,stroke:#0E6F5C,stroke-width:2px,color:#0B3D33
    classDef local fill:#D6E0F5,stroke:#33518F,stroke-width:2px,color:#1B2B4D
    classDef api fill:#F9E4D0,stroke:#C45A1A,stroke-width:2px,color:#5C2A0D
    classDef gap fill:#ECEFF3,stroke:#8892A0,stroke-width:2px,stroke-dasharray:6 4,color:#3E464F
    classDef store fill:#FFF3C4,stroke:#9A7B0A,stroke-width:2px,color:#4A3A0D

    subgraph LEGEND["Legend"]
        direction LR
        LG1["Deterministic"]:::det
        LG2["Local LLM"]:::local
        LG3["Paid API"]:::api
        LG4["Not built"]:::gap
        LG5["Store"]:::store
    end

    subgraph S1["① SOURCES — raw facts enter Pepper"]
        direction TB
        BANK["BANK LINE<br/><i>date · description · amount</i>"]:::det
        MAIL["EMAIL ATTACHMENT<br/><i>subject · body · PDF bytes</i>"]:::det
        WA["WHATSAPP REPLY<br/><i>owner free text</i>"]:::det
    end

    subgraph S2["② INTAKE — turn documents into safe, minimal payloads"]
        direction TB
        PDF["pdftotext -layout<br/>fallback: pypdf DEGRADED"]:::det
        SCAN{"Has text layer?<br/><i>0 chars = scanned PDF</i>"}:::det
        HALTSCAN["HALT for manual review<br/><b>never auto-posts scans</b>"]:::det
        OCR["OCR<br/><i>not built</i>"]:::gap
        INJ["Injection screen<br/><i>blocks prompt injection</i>"]:::det
        MIN["Minimise<br/><i>keep only lines that could<br/>answer an OPEN field</i>"]:::det
        RED["Redact PII<br/><i>sort code · account · email<br/>phone · postcode · name</i>"]:::det
        MASK["Mask known blanks<br/><i>facts the scrape already holds</i>"]:::det
        G3{"GATE 3<br/><i>may this payload leave?</i>"}:::det

        MAIL -->|"raw PDF bytes"| PDF
        PDF -->|"extracted text<br/>(or empty)"| SCAN
        SCAN -->|"no chars"| HALTSCAN
        SCAN -.->|"OCR would produce text<br/>and <b>remove</b> this guard"| OCR
        SCAN -->|"invoice text"| INJ
        WA -->|"reply text"| INJ
        INJ -->|"clean text"| MIN
        MIN -->|"~5 lines"| RED
        RED -->|"redacted placeholders"| MASK
        MASK -->|"DERIVED payload"| G3
    end

    subgraph S3["③ IDENTITY — who is the counterparty?"]
        direction TB
        FER["FER engine<br/><i>proven financial event<br/>from bank description + amount</i>"]:::det
        PERSON{"looks_personal?<br/><i>person vs merchant</i>"}:::det
        HALTP["HALT<br/><i>personal name never leaves</i>"]:::det
        MESH[("Vendor mesh<br/><i>per-root canonical vendors</i>")]:::store
        PROFILE["Vendor profile<br/><i>canonical_name · business_type · sells</i>"]:::det
        VE["vendor_enrich<br/><i>DeepSeek</i>"]:::api

        BANK -->|"description + amount"| FER
        FER -->|"description string"| PERSON
        PERSON -->|"yes — a person"| HALTP
        PERSON -->|"no — merchant"| MESH
        MESH -->|"known vendor hit"| PROFILE
        MESH -->|"UNKNOWN merchant string"| VE
        VE -->|"new profile"| PROFILE
        VE -.->|"writes back"| MESH
    end

    subgraph S4["④ CLASSIFICATION — IAS effect + IAS 1 function"]
        direction TB
        ROUTER{"CLAIMS ROUTER<br/><i>IAS 16 + IAS 38 minds<br/>both run in parallel</i>"}:::det
        I16["IAS 16 mind<br/><i>15 executable rules</i>"]:::det
        I38["IAS 38 mind<br/><i>17 executable rules</i>"]:::det
        RESOLVE{"Who owns it?<br/><i>CLAIM · SILENT · VETO</i>"}:::det
        REFINE["ias16_refine · ias38_refine<br/><i>DeepSeek</i>"]:::api
        SEM["Semantic rung<br/><i>OpenAI embeddings</i>"]:::api
        OWNER["Owner + effect<br/><i>standard + cited paragraph</i>"]:::det
        CC{"COST CLASSIFIER<br/><i>principle → semantic<br/>→ essence → library</i>"}:::det
        FN["function_classify<br/><i>DeepSeek — 97/100 rows</i>"]:::api
        FUNC["IAS 1 function<br/><i>opex · capex · etc.</i>"]:::det

        PROFILE -->|"description + profile"| ROUTER
        ROUTER -->|"description"| I16
        ROUTER -->|"description"| I38
        I16 -->|"CLAIM / SILENT / VETO"| RESOLVE
        I38 -->|"CLAIM / SILENT / VETO"| RESOLVE
        RESOLVE -->|"both claim → scope paragraph"| OWNER
        RESOLVE -->|"nobody claims"| REFINE
        RESOLVE -->|"nobody claims"| SEM
        REFINE -->|"effect + citation"| OWNER
        SEM -->|"nearest principle"| OWNER

        PROFILE -->|"description + profile + entity"| CC
        CC -->|"97/100 — description leaves"| FN
        CC -->|"3/100 — resolved locally"| FUNC
        FN -->|"function label"| FUNC
    end

    subgraph S5["⑤ HUMAN LOOP — when the machine cannot decide alone"]
        direction TB
        SUSP[("SUSPENSE<br/><i>blocks period close</i>")]:::store
        QW["question_word<br/><i>local qwen2.5:3b</i>"]:::local
        WAOUT["WHATSAPP OUT<br/><i>question + option whitelist</i>"]:::det
        TAP["Deterministic tap<br/><i>owner picks an option</i>"]:::det
        RI["reply_interpret<br/><i>DeepSeek — free text → one option</i>"]:::api
        CONF["Confirmation ping<br/><i>'sounds like X — reply YES'</i>"]:::det

        OWNER -->|"no IAS verdict"| SUSP
        FUNC -->|"no function label"| SUSP
        SUSP -->|"open item + options"| QW
        QW -->|"question text"| WAOUT
        WAOUT -.->|"owner taps option"| TAP
        WAOUT -.->|"owner types sentence"| WA
        G3 -->|"masked reply text"| RI
        RI -->|"single candidate"| CONF
        CONF -->|"owner sends YES"| TAP
    end

    subgraph S6["⑥ BOOKS — post, chain, close, seal"]
        direction TB
        POST["Double-entry post<br/><i>Dr = Cr enforced</i>"]:::det
        CHAIN[("HMAC hash chain<br/><i>journal + decisions</i>")]:::store
        SUB[("Subledger<br/><i>control = live roll-up</i>")]:::store
        TR[("Temporal register<br/><i>depreciation · amortisation · prepayment</i>")]:::store
        CLOSE{"CLOSE<br/><i>14 invariants must pass</i>"}:::det
        BLOCKED["CLOSE REFUSED"]:::det
        SEAL["Seal → git → RFC 3161"]:::det
        OUT["Outputs<br/><i>trial balance · statements<br/>Frontview · audit pack</i>"]:::det

        OWNER -->|"effect + citation"| POST
        FUNC -->|"function caption"| POST
        TAP -->|"resolved target account"| POST
        POST -->|"entry + decision id"| CHAIN
        POST -->|"open balance item"| SUB
        POST -->|"schedule rows"| TR
        TR -->|"monthly legs due"| POST
        CHAIN --> CLOSE
        SUB --> CLOSE
        SUSP -->|"material suspense<br/><b>BLOCKS close</b>"| CLOSE
        CLOSE -->|"all 14 pass"| SEAL
        CLOSE -->|"any fail"| BLOCKED
        SEAL --> OUT
    end

    style LEGEND fill:#FAFBFC,stroke:#CBD2DC,stroke-width:1px
    style S1 fill:#F7FCFA,stroke:#0E6F5C,stroke-width:2px
    style S2 fill:#F7FCFA,stroke:#0E6F5C,stroke-width:2px
    style S3 fill:#F8FAFE,stroke:#33518F,stroke-width:2px
    style S4 fill:#F7FCFA,stroke:#0E6F5C,stroke-width:2px
    style S5 fill:#F5F7FD,stroke:#33518F,stroke-width:2px
    style S6 fill:#FFFCF0,stroke:#9A7B0A,stroke-width:2px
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
