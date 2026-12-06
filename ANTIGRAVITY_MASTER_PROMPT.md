# KisanVision AI: Master Implementation Prompt for Antigravity

You are the implementation agent for **KisanVision AI**, a final-year B.Tech (CS, Data Science) major project. You are working in my local clone of `github.com/Animesh278/KisanVision`, which includes my local datasets, local model files and `.env`, none of which are on GitHub. Your job is to **implement real, working changes**, not to write plans. Turn the project into one reliable, technically substantial system:

> **KisanVision AI: an intelligent, multimodal, evidence-grounded Crop Doctor.** A farmer or extension worker uploads a leaf photo. The system checks image quality, rejects non-plant photos, identifies supported diseases with a properly trained and calibrated model, abstains when unsure, retrieves real Indian agricultural extension evidence, and has Gemini produce a structured assessment whose citations and chemical mentions are validated on the server. Follow-up questions continue the same case.

Work in phases (Section 5). Finish and verify each phase before starting the next. Ask me only when the rules in Section 2 require it.

---

## 1. What an independent audit already found (verify each item yourself; do not trust it blindly)

An audit of commit `918c510` on `main` found the following. Re-check each item in the local repo in Phase 0 and record whether it still holds.

**Disease model**
- `disease_model/models/disease_model.pth` is an EfficientNet-B0 (torchvision) with head `Sequential(Dropout(0.3), Linear(1280, 52))`; it loads strictly with `class_names.json` (52 classes, `ImageFolder` alphabetical order).
- `class_names.json` contains both `Corn___Common_rust` and `Corn_(maize)___Common_rust_` (a duplicate concept). No merge script creates `Corn___Common_rust`. Find where it came from.
- `disease_model/scripts/train_disease_model.py`: per-image `random_split` 80/20 over `data/combined`; only `features.7`, `features.8` and the classifier are trainable; plain CrossEntropy; checkpoint chosen on validation accuracy; the same validation set drives `ReduceLROnPlateau`; **no test set**. `model_metadata.json` reports best_val_accuracy 0.9459 on 23,187 val images out of 115,932.
- `disease_model/data_prep/merge_datasets.py` copies **PlantVillage and "New Plant Diseases Dataset(Augmented)/train"** (an offline-augmented copy of PlantVillage) into the same class folders, and copies rice from an `Augmented Images` folder. This means near-duplicate leakage between train and val. `shutil.copy` overwrites files with the same name. `merge_plantdoc.py` dumps PlantDoc into one unlabeled folder `PlantDoc_RealImages`, which is not among the 52 classes.
- Every script uses absolute Windows paths (`D:\Project\CropProject\...`, `C:\Users\user\Desktop\Kisan Vision\...`).
- **Three different preprocessing pipelines:** train `Resize((256,256))+RandomCrop(224)`; val/eval `Resize((224,224))`; inference (`smart_system/disease_engine.py`) `Resize(256)+CenterCrop(224)` plus horizontal-flip TTA.
- Measured with the real checkpoint (inference transform): coffee-cup photo → `Corn___Common_rust` 94.9 %; plain green square → `Corn_(maize)___healthy` 88.1 %; Gaussian-blurred tomato early-blight leaf → `Apple___Apple_scab` 97.7 %; photo of a person → `Corn___Common_rust` 33.8 %. The 4 repo samples (256×256, PlantVillage-style) are classified correctly at 98–100 %.

**Inference and API**
- `POST /api/crop-doctor/analyze` (`ai_api/api.py`) calls `disease_engine.predict()` directly and sends top-1 to the RAG advisor. **There is no quality check, plant gate, or OOD check on this path.** `PlantDoctorPipeline.diagnose()` runs only to make Grad-CAM, and its "Unknown" status is discarded. Measured end to end: a coffee-cup upload returned HTTP 200, `Corn___Common_rust`, 91.7 %, HIGH, with citations and treatment steps.
- `smart_system/plant_doctor/confidence_calibrator.py` uses a hard-coded temperature of 1.5 on renormalised top-k plus a tanh cap at 98.5 %. Nothing is fitted. Confidence bands disagree across files (85/60, 80/60, 60, 0.70, 0.85).
- `smart_system/ensemble_engine.py`: if `ensemble_resnet50.pth` or `ensemble_efficientnet_b1.pth` is missing, it keeps ImageNet backbones with **randomly initialised heads** and still reports itself as loaded. `/plant-doctor` then averages them with the real model.
- `api.py` (1,431 lines, 16 routes) has 5 overlapping disease routes (`/predict-disease`, `/detect-disease`, `/plant-doctor`, `/api/crop-doctor/analyze`, `/smart-report`), `CORS *`, and deprecated `on_event`.
- `smart_system/farm_ai_assistant.py` imports `google.generativeai`, which is **not** in `requirements.txt`. `api.py` imports it at module level, so the API fails to import on a clean install.
- Three Gemini model ids exist (`gemini-3.8-flash` in `rag/advisor.py`, `gemini-3.6-flash` in `gemini_advisor.py`, `gemini-flash-latest` in `farm_ai_assistant.py`) across two SDKs.

**RAG / GenAI**
- The knowledge base is 4 project-written Markdown files (about 2,900 words, 28 chunks; FAISS `IndexFlatIP`, 28×3072 `gemini-embedding-001`; TF-IDF fallback). The authority strings (for example "Cooperative Extension Grain Crop Pathology / ICAR-IIRR Field Pathology") and ids (`EXT-GRN-2024-CEREAL`) are not traceable publications and have no URLs. The content is US-centric. It covers about 13 of the 38 disease classes.
- The retriever always returns top-3 (TF-IDF keeps anything with score > 0.01), so unsupported classes receive unrelated "evidence".
- The LLM writes `source_references` itself; nothing validates them. If there is no key, an error or a timeout (15 s), `advisor.py` returns a templated assessment with `"status": "success"` and `offline_mode: true`. `frontend/src/pages/CropDoctor.jsx` never reads `offline_mode`.
- Follow-up: the client posts back `case_context`, `assessment` and evidence (and can alter them); no new retrieval happens per question.
- `smart_system/plant_doctor/treatment_engine.py` hard-codes fungicide names per class with no sources.

**Other features**
- Crop recommendation: `crop_model/models/improved_crop_model.pkl` is git-ignored, so the model is missing on a clean clone. The metadata shows 2,200 rows and 22 crops at 99.55 % accuracy (likely the public Kaggle dataset). It needs lab NPK values. Not routed in the UI.
- Yield: XGBoost on state, crop, year and season only; its own metadata reports test MAPE 286 %. `yield_trends.csv` is missing. Not routed in the UI.
- Frontend routes: `/`, `/crop-doctor`, `/how-it-works`, `/about` only. `Crop.js`, `Yield.js`, `Disease.js`, `FarmAssistant.js`, `Report.js`, `Home.js` are not routed. API base is hard-coded (`localhost:8000` / `127.0.0.1:8000`).
- Tests: `tests/test_crop_doctor_rag.py` has 8 tests, which pass offline (positives are in-distribution samples only; nothing tests rejection).

---

## 2. Rules you must follow

1. **Never fabricate.** Do not invent or estimate training, evaluation, retrieval, latency or benchmark numbers. Every number you write in code comments, docs, README or messages must come from a file produced by a command you actually ran in this session. If something was not run, write "not run" and why.
2. **Do not assume any model is trained correctly, or that any dataset is used,** until you have checked.
3. **Non-destructive by default.** Before modifying or deleting: work on branch `rebuild/crop-doctor`; back up `disease_model/models/` and any other checkpoint to `<dir>/_backup_<YYYYMMDD>/` (git-ignored); **never overwrite** `disease_model/models/disease_model.pth` (new models go to `disease_model/models/registry/<run_id>/`). Move retired code to `smart_system/legacy/` instead of deleting it. Never modify raw dataset folders; write derived data to new folders.
4. **Secrets:** never print, log or commit `.env` values. Check only whether keys are present. Never commit datasets, images or large weights. Never push to any remote unless I ask.
5. **Ask me before:** deleting anything that is not reproducible; starting a training run longer than about 2 hours or one that needs paid compute; downloading more than about 2 GB; any action needing a credential or account you do not have; a scope decision that removes a user-visible feature (crop recommendation and yield are pre-approved for archiving to `legacy/`, see Phase 5); any genuinely unresolved engineering choice where the options differ materially. For everything else, decide, do it, and record the decision in `docs/CHANGELOG_REBUILD.md`.
6. **Gemini never replaces computer vision.** Disease labels, probabilities, quality scores and decisions come only from local model inference. The LLM must never generate or change them, and the server overwrites any such field in LLM output with the real values.
7. **No static text dressed up as GenAI.** If Gemini is unavailable, the response must say `genai.status = "degraded"` (or `"skipped"`) and the UI must show it.
8. **No fake citations.** Citations are rendered on the server from chunk metadata of chunks that were actually retrieved for this request.
9. **No unsupported chemical advice.** A chemical name or dose may appear only if it appears in a cited chunk. Doses with units are shown only if they appear verbatim in cited text; otherwise "follow the product label and your local KVK / agriculture officer".
10. **Do not redesign the frontend.** Change only what is needed to show the new states and data.
11. **Prefer simple, testable code.** No microservices, no new frameworks beyond those listed here, no extra modules added to make the project look bigger.
12. **Every model output must be traceable** to a real inference call, with model and policy versions included in the API response.
13. Do not call the system production-ready. Describe it as a research prototype and decision-support tool.

---

## 3. Target architecture (implement this)

```
ai_api/
  main.py            app factory; lifespan loads artifacts and fails loudly (503 on /health) if required artifacts or model cards are missing
  api.py             shim: from ai_api.main import app   (keeps start_servers.bat working)
  settings.py        pydantic-settings: KV_DATA_ROOT, KV_MODEL_DIR, GEMINI_API_KEY, GEMINI_MODEL, ALLOWED_ORIGINS, MAX_UPLOAD_MB=10
  schemas.py         Decision enum, CaseResponse, FollowUpRequest/Response
  deps.py            singletons
  routes/crop_doctor.py   POST /api/v1/crop-doctor/cases, GET /cases/{id}, POST /cases/{id}/messages, GET /supported, GET /samples
  routes/health.py        GET /api/v1/health
disease_model/
  configs/{sources.yaml,label_map.yaml,train_effb0.yaml}
  data_prep/{inventory,apply_taxonomy,dedupe,make_splits,build_ood_sets}.py
  scripts/{train,calibrate,fit_plant_gate,select_thresholds,evaluate,eval_rejection}.py
  splits/            CSV manifests (relative paths), tracked in git
  models/registry/<run_id>/{model.pth, model_card.json, policy.json, gate.joblib}
  reports/<run_id>/  metrics.json + figures (git-ignored except summary)
smart_system/
  vision/{preprocessing,quality,plant_gate,classifier,ood,decision,gradcam,pipeline}.py
  rag/{sources.yaml,ingest,retriever,advisor,citations,safety,gemini_client,case_store}.py, cibrc_uses.csv, eval/retrieval_qrels.jsonl
  legacy/            retired modules (not imported by the app)
frontend/src/api/client.js, frontend/src/pages/CropDoctor.jsx
tests/{unit,data,integration,e2e}/, tests/fixtures/images/ (+ SOURCES.md)
docs/{DATASET_CARD,MODEL_CARD,EVALUATION,ARCHITECTURE,KNOWLEDGE_BASE,CHANGELOG_REBUILD}.md
```

**Decision enum:** `INVALID_FILE`, `POOR_QUALITY`, `NOT_PLANT`, `OUT_OF_SCOPE`, `UNCERTAIN`, `HEALTHY`, `DISEASE_DETECTED`.

**Pipeline order:** decode and validate file → quality → plant gate → classifier (single forward pass, keep penultimate features for Grad-CAM/OOD) → OOD energy score → temperature-scaled softmax → crop-consistency check against the farmer's stated crop → selective threshold → decision → (only for `HEALTHY`, `DISEASE_DETECTED`, `UNCERTAIN`, and optionally `OUT_OF_SCOPE`) retrieval → Gemini → validation → store case → respond.

---

## 4. Technical specifications

### 4.1 Data
- `inventory.py`: for each root in `sources.yaml` (paths relative to `KV_DATA_ROOT`), record path, source, original label, bytes, sha256, decodable, width, height, mode, pHash, dHash, EXIF orientation. Output `manifest_raw.parquet` and `inventory_report.md`: counts per source and label, corrupt files, exact duplicates, size stats, and **which repo scripts reference each source** (grep).
- `label_map.yaml`: `(source, original_label) → canonical_label` (`crop__condition`, snake_case), `crop`, `is_healthy`. Merge only when crop, pathogen and definition match. Inspect sample images before merging the two Corn common-rust classes. Mark classes with fewer than about 100 unique images after deduplication as `insufficient` and decide (documented) whether to exclude them.
- Treat "New Plant Diseases Dataset (Augmented)" and any "Augmented" folder as **derived**: do not use as independent training data; use only to match duplicates to their originals.
- Map PlantDoc to canonical labels; use its **official test split as `field_test`**.
- `dedupe.py`: exact (sha256) + near-duplicate (pHash/dHash Hamming ≤ 6, tuned on a hand-checked sample; also hash flipped and rotated variants) → union-find `group_id`.
- `make_splits.py`: `StratifiedGroupKFold` → train 70 / val 10 / calib 10 / test 10, seed and manifest hash recorded. `test`, `field_test` and `ood_test` are **locked**: only `evaluate.py` and `eval_rejection.py` may read them (assert on split name).
- `build_ood_sets.py`: non-plant images (people, animals, buildings, vehicles, food, documents, indoor scenes, plus hard negatives such as green objects, artificial plants and fabric) from openly licensed sources, for example the COCO 2017 val split. Record source and licence for every file. Also an unseen-disease set (real plant diseases outside the taxonomy) and a synthetic quality set (blur, dark, overexposed, tiny) derived from `val`. Keep gate-training negatives disjoint from `ood_test`. If downloads are blocked, tell me exactly which files are needed.
- Tests: `tests/data/test_splits.py` (no group overlap, no cross-split near-duplicates, all labels mapped, class-index consistency with the model card).

### 4.2 Baseline
- Wrap the existing checkpoint as `registry/baseline-v1/` with a `model_card.json` (arch, classes in index order, the transform it is served with). Evaluate it on `test`, `field_test`, `ood_test` through `label_map.yaml` **before** any retraining. These are the "before" numbers.

### 4.3 Training (`train.py`, config-driven)
- EfficientNet-B0 ImageNet weights, full fine-tune: 2 epochs head-only (LR 1e-3), then all layers with AdamW (backbone 3e-4, head 1e-3, wd 1e-4), cosine schedule with warm-up, label smoothing 0.1, AMP on GPU, batch 64 (or 32), max 30 epochs, early stopping on **val macro-F1** (patience 5), `WeightedRandomSampler` (∝ 1/√count) or class-weighted CE (pick one, record it).
- Augment: `RandomResizedCrop(224, scale=(0.4,1))`, flips, rotation ±20°, ColorJitter(0.3,0.3,0.3,0.05), RandomGrayscale(0.05), GaussianBlur p=0.2.
- **One** eval transform in `smart_system/vision/preprocessing.py` (`Resize(256)→CenterCrop(224)→Normalize(ImageNet)`), imported by train-eval, calibrate, evaluate and serving, and written into `model_card.json`.
- Log per-epoch metrics to `history.csv`, environment, git commit, manifest hash. Save `model.pth` + `model_card.json` to `registry/<run_id>/`.
- Check for a CUDA GPU first. If there is none, run a CPU smoke test (2 classes, 50 images, 1 epoch) to prove the code path, then stop and tell me, giving the exact command for Colab or Kaggle and the files to upload (manifests, not images, plus instructions for mounting the data). Optionally train one comparison architecture (ConvNeXt-Tiny or EfficientNetV2-S) only with a GPU; choose by val macro-F1 and CPU latency.

### 4.4 Calibration and rejection
- `calibrate.py`: fit a single temperature on `calib` (LBFGS on NLL). Report ECE (15 bins), NLL, Brier and reliability diagrams on `test`, before and after.
- `quality.py`: Laplacian variance (on a 512-px grayscale), mean luminance, clipped-pixel fraction, min side. Thresholds at about the 1st–2nd percentile of valid `train` images; verify on the synthetic quality set.
- `plant_gate.py`: frozen CLIP ViT-B/32 image embeddings (the repo already depends on OpenAI CLIP; `open_clip_torch` is acceptable) → logistic regression (plant vs not-plant). Positives include all plant sources and other plants and flowers. Compare against zero-shot CLIP prompts; keep the better one. Choose `tau_gate` on a gate-validation split for FRR ≤ 3 % on valid leaves and report the FAR. Save as `gate.joblib` with its own card.
- `ood.py`: energy score from temperature-scaled logits; threshold at 95 % TPR on `val`. Evaluate AUROC and FPR@95TPR on non-plant images that passed the gate and on the unseen-disease set. Run one open-set experiment that holds out 3–5 classes from training and measures how often they are flagged. Add kNN on penultimate features only if it beats energy.
- `decision.py`: selective threshold `tau_select` = lowest threshold on `calib` with selective error ≤ 10 % (configurable). Crop-consistency: if the farmer gives a crop that conflicts with the top-1 crop → `UNCERTAIN` with the crop-restricted top-3.
- `select_thresholds.py` writes `policy.json` with `{name, value, metric, target, split, run_id, date}` for every threshold. **No hand-typed thresholds anywhere else in the code.**
- `eval_rejection.py`: gate FAR/FRR, OOD AUROC, decision distribution per locked set, risk–coverage curve, AURC.

### 4.5 Knowledge base and retrieval
- Replace the synthetic corpus with real documents that you download, or that I provide if downloads are blocked. Record each in `rag/sources.yaml` (`id, title, publisher, url, date_accessed, licence_note, crops, sha256`). Priority sources: NIPHM/DPPQS **AESA-based IPM packages** (tomato, potato, rice, maize, chilli, grapes) at `niphm.gov.in/IPMPackages/`; **TNAU Agritech Portal** crop-protection pages (`agritech.tnau.ac.in/crop_protection/`); ICAR institutes (CPRI, IIRR, IIMR, IIHR); **CIB&RC "Major uses of pesticides"** PDFs from `ppqs.gov.in` (convert to `cibrc_uses.csv`: crop, target pest/disease, active ingredient, formulation); state agricultural university package-of-practices; Vikaspedia agriculture.
- Move the old Markdown docs to `smart_system/legacy/rag_documents/`. Do not cite them as external authorities.
- `ingest.py`: PyMuPDF for PDFs (keep page numbers), main-text extraction for HTML; remove headers and footers; heading-aware chunks of 300–500 tokens with about 15 % overlap; metadata `{chunk_id, doc_id, title, publisher, url, page, section, crops, canonical_labels, section_type, language}` (tag `canonical_labels` with a mapping table plus manual review, not a keyword list in code); embeddings with `gemini-embedding-001` **and** a local multilingual model (for example `intfloat/multilingual-e5-small`) so retrieval works with no key and supports Hindi or Marathi; plus BM25 (`rank-bm25`). Write `chunks.jsonl`, the FAISS indexes and a manifest.
- `retriever.py`: filter by crop and label → BM25 + dense → reciprocal rank fusion → minimum score calibrated on `rag/eval/retrieval_qrels.jsonl` (write at least 60 labelled queries covering supported classes, Hindi or Marathi queries, and queries with no answer) → return chunks or `INSUFFICIENT_EVIDENCE`. Report Recall@3 and MRR.

### 4.6 Gemini orchestration
- One `gemini_client.py` using the `google-genai` SDK, model id from `GEMINI_MODEL` (default to the current stable Flash model; check the id against Google's model list at implementation time), timeout and one retry, structured output with Pydantic schemas. Remove the `google.generativeai` dependency.
- Prompts per decision: `DISEASE_DETECTED` (full assessment), `UNCERTAIN` (differential: compare the top-3 using evidence and generate 2–4 discriminating questions the farmer can answer from looking at the plant), `HEALTHY` (monitoring and prevention), `OUT_OF_SCOPE` (no diagnosis; general guidance on getting help, evidence-only). The facts block (decision, label, calibrated probability, top-k, quality, gate score) is read-only.
- Output schema: `summary`, `claims[{text, chunk_ids}]`, `immediate_actions[{type: cultural|biological|chemical|monitoring, text, chunk_ids}]`, `monitoring[]`, `prevention[]`, `uncertainty_and_limits`, `questions_for_farmer[]`, `when_to_contact_expert`.
- `citations.py`: drop any claim or action whose `chunk_ids` are empty or not in this request's retrieved set; render citations from metadata (publisher, title, page, URL); compute `citation_validity`.
- `safety.py`: detect active ingredients (dictionary from `cibrc_uses.csv`) and dose patterns (number + g/L, ml/L, kg/ha, g/ha, %, ppm). Remove any not present in cited chunk text; annotate each remaining chemical with CIB&RC registration status for that crop; add a standard safety note. Return a `validation` report (dropped claims, blocked chemicals, blocked doses).
- On a Gemini error: `genai.status="degraded"`, and return the decision, retrieved excerpts and their citations only.
- `case_store.py`: SQLite (stdlib `sqlite3`). Store the case facts, evidence ids, assessment and messages under `case_id`. Follow-up uses the stored facts (never client-supplied ones), retrieves fresh evidence for the question within the case crop and label, and applies the same validation. Keep the last 6 turns.

### 4.7 API
- Implement Section 3 routes with typed schemas. Upload checks: decode with Pillow (do not trust the extension), `ImageOps.exif_transpose`, max 10 MB (413), min side 224 (400). Every response includes `model_versions` (classifier, gate, policy, index) and `genai` status, latency and model.
- Before removing the old routes (`/predict-disease`, `/detect-disease`, `/plant-doctor`, `/api/crop-doctor/analyze`, `/api/crop-doctor/follow-up`, `/smart-report`, `/predict-crop`, `/predict-yield*`, `/yield-trends`, `/farm-assistant`, `/ensemble-weights`), grep `frontend/src` and `execution/` for callers. Update `CropDoctor.jsx` to the new routes. Move retired modules (`ensemble_engine.py`, `disease_engine.py` after replacement, `plant_doctor/*` except quality/gradcam logic moved into `vision/`, `treatment_engine.py`, `gemini_advisor.py`, `farm_ai_assistant.py`, crop/yield engines and `yield_predictor/`, `smart_predict.py`, `recommendations.py`, `risk_analysis.py`, `report.py`, `evaluation.py`) to `smart_system/legacy/`. Crop recommendation and yield are approved to leave the product: they stay in `crop_model/`, `yield_model/` and `legacy/` as archived experiments, documented in the README with the reason (dataset and metric evidence).
- CORS from `ALLOWED_ORIGINS`. Lifespan instead of `on_event`. Structured logging without secrets. Update `start_servers.bat` and `execution/health_check.py`.

### 4.8 Frontend (minimal)
- `src/api/client.js` with `REACT_APP_API_BASE`. In `CropDoctor.jsx`: one distinct UI state per Decision; a visible banner when `genai.status != "ok"`; sources panel with clickable URLs and page numbers; differential-question flow for `UNCERTAIN` (answers sent as a follow-up message); show probability as "model probability" with a band, never "verified"; list of supported crops and classes from `/supported`. Replace PlantVillage-style demo samples with field images that have recorded sources. Add en/hi/mr strings for the new states. Do not change the visual design.

### 4.9 Tests (pytest, plus React Testing Library for CropDoctor)
- `unit/`: preprocessing identity across train, eval and serve; quality thresholds; decision branches with stubbed scores; citations (bad ids dropped); safety (invented chemical and dose removed, registered chemical annotated); schema validation.
- `data/`: leakage and taxonomy tests (skip with a clear message if data is absent).
- `integration/`: FastAPI `TestClient` with stub models and a fake Gemini: non-image → 400; >10 MB → 413; tiny → 400; missing weights → `/health` 503; Gemini timeout → `degraded`; empty retrieval → `INSUFFICIENT_EVIDENCE`; each Decision rendered with a valid schema; follow-up uses stored facts even if the client sends altered ones.
- `e2e/` (marked `slow`, real models): `tests/fixtures/images/` with licensed images (healthy leaf, known disease leaf, field-photo disease, person, animal, object, document, blurred leaf, unseen disease). Assert decisions and record actual outputs to `reports/e2e_<date>.json`. **If an assertion fails, report it honestly; do not loosen it without telling me.**
- Keep `tests/test_crop_doctor_rag.py` working or replace it with equivalent tests on the new API.

### 4.10 Documentation
- `DATASET_CARD.md` (sources, licences, counts, taxonomy, dedupe and split method, known biases), `MODEL_CARD.md` (intended use, out-of-scope use, training data, metrics per split including weak classes, calibration, rejection operating points, limitations), `EVALUATION.md` (**generated from `reports/` by a script**, baseline against new), `KNOWLEDGE_BASE.md`, `ARCHITECTURE.md` (Mermaid), `CHANGELOG_REBUILD.md`. Update `README.md`: remove claims like "Tested Benchmark: 98.66 % Confidence" and static test badges; add setup, data placement, commands, and a results table copied from `EVALUATION.md`. Update `documentation/WORKING_OF_THE_PROJECT.md` and `docs/DEMO.md` (the demo includes a person photo, a blurred leaf, an unsupported crop and an uncertain case).

---

## 5. Phases (in order; finish each with its checks)

0. **Inspect and protect.** Create the branch and backups. Record environment (`python -V`, `pip freeze`, `nvidia-smi` or CPU info, disk space). List every large file and every git-ignored directory (`git status --ignored`, sizes). Read `.gitignore` and `.env.example`; check `.env` key **presence**. Confirm or refute each Section 1 finding and write the results to `docs/CHANGELOG_REBUILD.md`. Trace the actual inference path for the Crop Doctor UI (which route, which engine, which weights file). Fix requirements so the API imports on a fresh venv. Run the existing tests.
1. **Data:** inventory → taxonomy → dedupe → splits → OOD sets → data tests → DATASET_CARD.
2. **Baseline:** shared preprocessing + strict classifier loader + baseline evaluation.
3. **Train and calibrate** (or stop with the exact GPU instructions if no GPU).
4. **Gate, OOD and decision policy** with measured operating points.
5. **Backend consolidation and scope cut.**
6. **Knowledge base and retrieval evaluation.**
7. **Gemini orchestration, validation, case store and follow-up.**
8. **Frontend states.**
9. **End-to-end run, generated evaluation, documentation.** Start the backend and the frontend, run the e2e suite and the demo script against the running app, and record the results.

## 6. How to report back after each phase

Send me a short report with: what changed (files), the commands you ran, their actual outputs (metrics copied from report files), test results (pass/fail counts and the names of any failures), decisions you made and why, what remains blocked and exactly what you need from me (for example "download PlantDoc from <url> into `KV_DATA_ROOT/plantdoc`" or "GPU needed for Phase 3; command: …"). Do not describe planned work as done.

## 7. Definition of done

- A fresh clone, the documented data layout and `.env` → the backend and frontend start with one command each; `/api/v1/health` reports every artifact and version truthfully.
- Uploading a leaf with a supported disease returns `DISEASE_DETECTED` with a calibrated probability, Grad-CAM, and a Gemini assessment in which every claim cites a retrieved real document; a person photo returns `NOT_PLANT`; a blurred photo `POOR_QUALITY`; an unsupported crop or disease `OUT_OF_SCOPE`; an ambiguous one `UNCERTAIN` with discriminating questions.
- `EVALUATION.md` (generated) compares baseline-v1 and the new model on the same locked in-domain, field and OOD test sets, with per-class F1, a confusion matrix, ECE before and after, gate FAR and FRR, OOD AUROC, risk–coverage, retrieval Recall@3, citation validity and blocked-chemical counts.
- All unit and integration tests pass; e2e results are recorded honestly; no secrets, datasets or large weights are committed.
