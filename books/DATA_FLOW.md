# Pepper — data flow, bank line to journal entry

Edges are labelled with **what data moves**, not what happens. Colour marks where that
data goes: green stays in the building, blue is our own metal, orange leaves to a paid
API, grey is not built.

```mermaid
flowchart TD
    classDef det fill:#E2F0EC,stroke:#0E6F5C,stroke-width:2px,color:#0B3D33
    classDef local fill:#E4EAF6,stroke:#33518F,stroke-width:2px,color:#1B2B4D
    classDef api fill:#F6E9DF,stroke:#A8501C,stroke-width:2px,color:#5C2A0D
    classDef gap fill:#E8EBEE,stroke:#8892A0,stroke-width:2px,stroke-dasharray:5 4,color:#3E464F
    classDef store fill:#FFF8E1,stroke:#8A6D1F,stroke-width:2px,color:#4A3A0D

    BANK[/"BANK LINE<br/>date · description · amount"/]:::det
    MAIL[/"EMAIL<br/>subject · body · PDF"/]:::det
    WA[/"WHATSAPP REPLY<br/>free text from the owner"/]:::det

    %% ---------- intake ----------
    MAIL -->|"raw bytes"| PDF["pdftotext -layout<br/>→ pypdf DEGRADED"]:::det
    PDF -->|"text, or 0 chars"| SCAN{"has text layer?"}:::det
    SCAN -->|"no chars<br/>= a scan"| HALTSCAN["HALT for review<br/>(never auto-posts)"]:::det
    SCAN -.->|"OCR would produce text here<br/>and DELETE this guard"| OCR["OCR"]:::gap

    SCAN -->|"invoice text"| INJ["injection screen"]:::det
    WA -->|"reply text"| INJ
    INJ -->|"clean text"| MIN["minimise<br/>keep only lines that could<br/>answer an OPEN field"]:::det
    MIN -->|"~5 lines"| RED["redact<br/>sort code · account · email<br/>phone · postcode · name"]:::det
    RED -->|"placeholders"| MASK["mask known<br/>blank facts the scrape holds"]:::det
    MASK -->|"DERIVED payload"| G3{"GATE 3<br/>may this leave?"}:::det

    %% ---------- identity ----------
    BANK -->|"description + amount"| FER["FER engine<br/>proven financial event"]:::det
    FER -->|"description"| PERSON{"looks_personal?"}:::det
    PERSON -->|"yes — a person"| HALTP["HALT<br/>name never leaves"]:::det
    PERSON -->|"no — a merchant"| MESH[("vendor mesh<br/>per-root")]:::store
    MESH -->|"known vendor"| PROFILE["profile<br/>canonical_name · business_type · sells"]:::det
    MESH -->|"UNKNOWN vendor<br/>merchant string leaves"| VE["vendor_enrich"]:::api
    VE -->|"profile"| PROFILE
    VE -.->|"writes back"| MESH

    %% ---------- decision ----------
    PROFILE -->|"description + profile"| ROUTER{"CLAIMS ROUTER<br/>both minds run"}:::det
    ROUTER -->|"description"| I16["IAS 16 mind<br/>15 rules"]:::det
    ROUTER -->|"description"| I38["IAS 38 mind<br/>17 rules"]:::det
    I16 -->|"CLAIM / SILENT / VETO"| RESOLVE{"who owns it?"}:::det
    I38 -->|"CLAIM / SILENT / VETO"| RESOLVE
    RESOLVE -->|"both claim<br/>→ cited scope paragraph"| OWNER["owner + effect"]:::det
    RESOLVE -->|"nobody claims<br/>description leaves"| REFINE["ias16_refine<br/>ias38_refine"]:::api
    RESOLVE -->|"nobody claims<br/>description leaves"| SEM["semantic rung<br/>embeddings"]:::api
    REFINE -->|"effect + citation"| OWNER
    SEM -->|"nearest principle"| OWNER

    PROFILE -->|"description + profile + entity"| CC{"COST CLASSIFIER<br/>principle → semantic<br/>→ essence → library"}:::det
    CC -->|"97 of 100 real rows<br/>description leaves"| FN["function_classify"]:::api
    CC -->|"3 of 100<br/>resolved here"| FUNC["IAS 1 function"]:::det
    FN -->|"function"| FUNC

    %% ---------- the ask ----------
    OWNER -->|"no verdict"| SUSP[("SUSPENSE<br/>blocks the close")]:::store
    FUNC -->|"no function"| SUSP
    SUSP -->|"item + options"| QW["question_word<br/>writes the question"]:::local
    QW -->|"question + whitelist"| WAOUT[/"WHATSAPP OUT"/]:::det
    WAOUT -.->|"owner taps an option"| TAP["deterministic choice"]:::det
    WAOUT -.->|"owner types a sentence"| WA
    G3 -->|"reply text"| RI["reply_interpret<br/>narrows to ONE option"]:::api
    RI -->|"candidate"| CONF["'sounds like X — reply YES'"]:::det
    CONF -->|"owner sends YES"| TAP

    %% ---------- books ----------
    OWNER -->|"effect + cited paragraph"| POST["double-entry post<br/>Dr = Cr enforced"]:::det
    FUNC -->|"caption"| POST
    TAP -->|"resolved target"| POST
    POST -->|"entry + decision id"| CHAIN[("HMAC hash chain<br/>journal + decisions")]:::store
    POST -->|"open item"| SUB[("subledger<br/>control = live roll-up")]:::store
    POST -->|"depreciation / amortisation<br/>/ prepayment schedule"| TR[("temporal register")]:::store
    TR -->|"monthly legs"| POST

    CHAIN --> CLOSE{"CLOSE<br/>14 invariants"}:::det
    SUB --> CLOSE
    SUSP -->|"material suspense<br/>BLOCKS"| CLOSE
    CLOSE -->|"all pass"| SEAL["seal → git → RFC 3161"]:::det
    CLOSE -->|"any fail"| BLOCKED["CLOSE REFUSED"]:::det
    SEAL --> OUT[/"trial balance · statements<br/>Frontview · audit pack"/]:::det
```

---

## Where data leaves the building today

| what leaves | to | why |
|---|---|---|
| merchant string | DeepSeek | `vendor_enrich` — unknown vendor |
| purchase description | DeepSeek | `ias16_refine` / `ias38_refine` — no rule matched |
| transaction description | **OpenAI** | semantic rung embeddings, every match |
| description + vendor + entity | DeepSeek | `function_classify` — 97 of 100 rows |
| **the owner's typed sentence** | DeepSeek | `reply_interpret` — no model earned it |
| invoice text (minimised, redacted, masked) | DeepSeek | `invoice_extract` |

Stays in: `question_word` on qwen2.5:3b, and everything after the post.

## Not built

- **OCR** — and note on the chart that adding it *deletes* the scan guard rather than adding to it
- **CWIP feed** — the register exists, nothing routes into it
- **IFRS 15 rules** — 12 principle files, 0 executable rules
