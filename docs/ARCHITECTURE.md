# Architecture

KisanVision Crop Doctor is a research prototype. The image models make the decision; retrieval finds extension
passages for it; Gemini only explains, and the server checks what Gemini wrote before anything is shown. Numbers
about how well each part works are in [EVALUATION.md](EVALUATION.md) (generated), not here.

## Components

```mermaid
flowchart LR
  subgraph FE[React frontend, frontend/]
    CD[CropDoctor.jsx] --> CL[api/client.js<br/>REACT_APP_API_BASE]
  end
  subgraph API[FastAPI, ai_api/]
    M[main.py<br/>app factory + lifespan] --> R[routes/crop_doctor.py]
    M --> H[routes/health.py]
    S[settings.py<br/>env + .env] --> M
  end
  subgraph V[Vision, smart_system/vision/]
    Q[quality.py] --> G[plant_gate.py] --> C[classifier.py<br/>EfficientNet-B0] --> O[ood.py<br/>energy score] --> D[decision.py<br/>policy.json]
    C --> GC[gradcam.py]
  end
  subgraph K[Knowledge, smart_system/rag/]
    RT[retriever.py<br/>BM25 + e5 FAISS, RRF] --> KB[(kb/<br/>chunks.jsonl, e5.faiss,<br/>manifest.json)]
    AD[advisor.py<br/>prompts + validate] --> GM[gemini_client.py] --> GCC[(genai_cache.py<br/>.tmp/genai_cache.sqlite3)]
    AD --> CI[citations.py]
    AD --> SF[safety.py<br/>cibrc_uses.csv]
    CS[case_store.py] --> DB[(.tmp/cases.sqlite3)]
  end
  CL -- HTTP JSON / multipart --> R
  R --> V
  R --> RT
  R --> AD
  R --> CS
  GM -- HTTPS --> GEM[Gemini API]
```

| Part | Files | Loads at start-up | Fails how |
|---|---|---|---|
| Vision pipeline | `smart_system/vision/*.py` | `disease_model/models/registry/<KV_RUN_ID>/{model.pth, model_card.json, policy.json}`, plant gate from the registry | missing or inconsistent artifact → `/health` 503 and Crop Doctor routes 503; no fallback model |
| Knowledge base | `smart_system/rag/retriever.py` | `smart_system/rag/kb/` (built by `fetch_sources.py` + `ingest.py`) | missing → `/health` 503 |
| Case store | `smart_system/rag/case_store.py` | SQLite at `KV_CASE_DB` | error → `/health` 503 |
| Gemini | `smart_system/rag/gemini_client.py` | only if `GEMINI_API_KEY` is set and `KV_GENAI` is true | optional: without it `genai.status = "skipped"`; on error `"degraded"` |

## Request flow: `POST /api/v1/crop-doctor/cases`

```mermaid
sequenceDiagram
  participant U as Browser
  participant A as API
  participant P as Vision pipeline
  participant R as Retriever
  participant G as Gemini (optional)
  U->>A: image (or sample_id) + crop, stage, symptoms, location
  A->>A: decode with Pillow + EXIF transpose, size checks (400 / 413)
  A->>P: analyze_image(image, stated crop)
  P->>P: quality → plant gate → classifier → energy OOD → crop consistency → selective threshold
  P-->>A: decision, reasons, top-3 model probabilities, Grad-CAM
  alt HEALTHY / DISEASE_DETECTED / UNCERTAIN
    A->>R: query from decision + labels (+ symptoms), filtered by crop and label
    R-->>A: up to 3 passages, or INSUFFICIENT_EVIDENCE
  end
  alt evidence found and decision explained
    A->>G: system rules + read-only FACTS + fenced farmer text + EVIDENCE
    G-->>A: JSON matching the schema (or error / timeout)
    A->>A: validate: drop uncited items and items citing unretrieved passages;<br/>chemicals and doses must be in the cited text; CIB&RC annotation
  end
  A->>A: store case (facts, context, evidence ids, assessment)
  A-->>U: CaseResponse: decision, messages, top_k, evidence, assessment, genai, model_versions, notice
```

Follow-up (`POST /cases/{id}/messages`): the facts come from the case store, never from the client. A new
retrieval is run within the case's crop and label(s). Since Phase 10 its query is the stored diagnosis followed by
the question ("Potato early blight: How do I manage this in my field?"), so a question that names no disease still
passes the evidence threshold. The answer goes through the same validation; the last 6 turns are given to Gemini as
data.

## Decisions

The order is fixed in `smart_system/vision/decision.py`; every threshold comes from `policy.json`, chosen on
validation or calibration data by `disease_model/scripts/select_thresholds.py`.

```mermaid
flowchart TD
  A[upload] -->|cannot decode| INVALID_FILE
  A -->|too small, blurry| POOR_QUALITY
  A -->|too dark / bright only| X{plant gate < tau_gate_exposure?}
  X -- yes --> NOT_PLANT
  X -- no --> POOR_QUALITY
  A --> B{plant gate ≥ tau_gate?}
  B -- no --> NOT_PLANT
  B -- yes --> C{energy score ≥ tau_energy?}
  C -- "no (policy ood_energy_action)" --> C2{stated crop supported?}
  C2 -- no --> OUT_OF_SCOPE
  C2 -- "yes / not stated" --> UNCERTAIN
  C -- yes --> D{stated crop supported?}
  D -- no --> OUT_OF_SCOPE
  D -- "yes, model saw another crop" --> UNCERTAIN
  D -- "yes / not stated" --> E{top probability ≥ tau_select?}
  E -- no --> UNCERTAIN
  E -- yes --> F{healthy class?}
  F -- yes --> HEALTHY
  F -- no --> DISEASE_DETECTED
```

(Crop conflict: the classes are restricted to the stated crop, and the result is UNCERTAIN.)

Exposure rule (Phase 10, policy key `tau_gate_exposure`; absent in the effb0-v2 policy, which keeps the old order): a
photo whose only quality problems are darkness or over-exposure is also scored by the plant gate. Below
`tau_gate_exposure` (0.0630 for effb0-v3, chosen on synthetic dark and over-exposed validation leaves) the result is
NOT_PLANT, so a dark photo of a dog is not told to retake the picture in daylight. Above it, the result stays
POOR_QUALITY. The threshold is far below `tau_gate`, because a dark leaf scores low on the gate too.

## What Gemini can and cannot change

- It receives the facts as read-only data; its output schema has no field for a decision, label or probability,
  and the server attaches the real facts to what it returns.
- Every statement must cite passages retrieved for this request; others are dropped (`citations.py`).
- A chemical name or dose must appear in the cited passage; otherwise the statement is dropped (chemical) or the
  dose is replaced with "follow the product label and your local KVK / agriculture officer" (`safety.py`). Doses
  above 50 g or ml per litre are withheld even when quoted. No chemicals at all for UNCERTAIN or HEALTHY.
- Quota: replies are cached by exact prompt, a daily-quota error blocks that model until Google's reset time, and
  `GEMINI_FALLBACK_MODELS` are tried next (`genai_cache.py`, `gemini_client.py`).
- AI second opinion (2026-12-06, `smart_system/rag/second_opinion.py`): only for UNCERTAIN, OUT_OF_SCOPE and
  NOT_PLANT. Gemini receives the photo (downscaled to 1024 px JPEG) and returns crop, condition, confidence, visible
  signs, other possibilities and non-chemical next steps. It is returned as `second_opinion` beside the decision,
  which it never changes; every sentence naming a CIB&RC chemical, a formulation or a dose is removed. Cached by
  image hash. `KV_SECOND_OPINION=false` switches it off.

## Versions in every response

`model_versions` = classifier run id, plant gate id, policy version, preprocessing id, knowledge-base version;
`genai` = status, model, latency, reason, cached; the assessment carries `prompt_version`.

## Layout

| Folder | Role |
|---|---|
| `ai_api/` | FastAPI app (`main.py`), settings, schemas, routes. `api.py` is a shim for old commands. |
| `smart_system/vision/` | preprocessing, quality, plant gate, classifier, OOD score, decision, Grad-CAM, pipeline |
| `smart_system/rag/` | knowledge-base build (`fetch_sources.py`, `ingest.py`), retriever, advisor, Gemini client, safety, case store |
| `disease_model/` | data preparation, training, calibration, evaluation scripts; `splits/`; `models/registry/`; `reports/` |
| `execution/` | deterministic helper scripts (probes, sample building, report generation, health check) |
| `frontend/` | React app: Home and Crop Doctor pages, API client |
| `tests/` | unit, integration (stub models, fake Gemini), data, e2e (`-m slow`, real models) |
