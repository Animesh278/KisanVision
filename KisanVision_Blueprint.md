# KisanVision AI: Audit and Rebuild Blueprint

**Repository audited:** `github.com/Animesh278/KisanVision`, branch `main`, commit `918c510` (8 commits in total), cloned on 3 December 2026. Read-only audit. Nothing was pushed or changed in the repository.

## How to read this document

Every finding carries one of three tags.

- **[VERIFIED]** I read the code, or I ran it. Where I ran it, the command and the output are described.
- **[HYPOTHESIS]** The code or data strongly suggests it, but I could not confirm it without your local files.
- **[LOCAL]** This needs your machine: datasets, ignored model files, training logs, `.env`, GPU.

**What I could and could not inspect.** The repository holds the disease checkpoint (`disease_model.pth`, 16.6 MB), the yield model, the label encoders, the RAG index and four sample images. It does **not** hold any training dataset (`disease_model/data/`, `crop_model/data/`, `yield_model/data/` and `*.csv` are all in `.gitignore`), the crop recommendation model (`improved_crop_model.pkl` is explicitly ignored), the ensemble checkpoints, training logs or reports. I have not seen a single training image. Every dataset statement below is about how the code treats the datasets, not about their contents.

**What I ran.** In a clean Python environment I installed the dependencies, loaded the real `disease_model.pth`, and passed 12 images through it: the 4 repository samples, 6 non-plant images (a person, a cat, a coffee cup, a rocket, a grayscale street photo, random noise), a plain green square and a blurred copy of the early-blight sample. I then started the real FastAPI app with `TestClient` and called `POST /api/crop-doctor/analyze` with the coffee-cup and person photos. I also ran the repository's test suite. The script and raw output are attached (`probe_existing_model.py`, `probe_results_existing_model.json`).

## The five things that matter most

1. **The live Crop Doctor endpoint has no rejection step at all. [VERIFIED]** `POST /api/crop-doctor/analyze` calls `disease_engine.predict()` and passes its top-1 label straight to the RAG advisor. A photo of a coffee cup came back as **HTTP 200, "Corn Common rust", 91.7 %, confidence level HIGH**, with three extension citations and treatment steps. A photo of a person came back as **"Corn Common rust", 29.9 %, LOW**, still with a full assessment and treatment advice. The open-world and image-quality code exists in `smart_system/plant_doctor/`, but that pipeline is only used to draw the Grad-CAM image. Its "Unknown" verdict is thrown away.
2. **The 94.6 % validation accuracy is almost certainly inflated by leakage, and there is no test set. [VERIFIED code, HYPOTHESIS effect]** `merge_datasets.py` copies PlantVillage *and* the "New Plant Diseases Dataset (Augmented)" into the same class folders. That second dataset is an offline-augmented copy of PlantVillage, so flipped and rotated copies of one leaf end up in both train and validation after a per-image `random_split`. The rice data is also taken from an "Augmented Images" folder. The same 20 % split chooses the checkpoint, drives the learning-rate scheduler, and is what `evaluate_disease_model.py` reports. There is no held-out test set.
3. **Three different preprocessing pipelines. [VERIFIED]** Training uses `Resize((256,256))` and `RandomCrop(224)`. Validation uses `Resize((224,224))`. Inference uses `Resize(256)`, `CenterCrop(224)` and flip averaging. On the repo's own bacterial-spot sample, the inference path gives 100.0 % and the validation path gives 88.2 %. On a blurred early-blight leaf, the two paths disagree on the class entirely (Apple scab 97.7 % against Corn healthy 86.5 %).
4. **The "confidence" shown to users is not calibrated. [VERIFIED]** `confidence_calibrator.py` applies a hard-coded temperature of 1.5 to the renormalised top-k list and then a tanh "soft cap" at 98.5 %. Nothing is fitted to data. The thresholds that turn confidence into HIGH, MODERATE or LOW disagree across files: 85/60 in `config.py`, 80/60 in `api.py` and the advisor schema, 60 in `open_world.py`, and 0.70 and 0.85 in the ensemble.
5. **The GenAI layer quietly turns into a template. [VERIFIED]** If there is no key, the Gemini call fails, or it takes more than 15 seconds, `advisor.py` returns a hard-coded assessment with `"status": "success"`. The response carries `offline_mode: true`, but `CropDoctor.jsx` never reads that field, so the farmer cannot tell generated advice from boilerplate. The knowledge base is 4 Markdown files, about 2,900 words and 28 chunks, written for this project. The authority strings, such as "Cooperative Extension Grain Crop Pathology / ICAR-IIRR Field Pathology", cannot be traced to any publication, and there are no URLs. The corpus covers about 13 of the 38 disease classes.

There are also two practical blockers. **The API does not start from `requirements.txt` alone. [VERIFIED]** `farm_ai_assistant.py` imports `google.generativeai`, which is not listed there, and `api.py` imports that module at the top, so you get `ModuleNotFoundError` before any route loads. **The crop recommendation model is missing from GitHub. [VERIFIED]** `/health` reports `crop_model: false` on a clean clone.

---

# Deliverable 1: Existing project audit

## 1.1 What exists

| Area | Files | Size |
|---|---|---|
| FastAPI backend | `ai_api/api.py` | 1,431 lines, 16 routes |
| Disease model | `disease_model/scripts/*` (train, ensemble train, evaluate, predict), `data_prep/merge_*.py`, `models/disease_model.pth` + `class_names.json` + `model_metadata.json` | 52 classes |
| Inference and "plant doctor" | `smart_system/disease_engine.py`, `ensemble_engine.py`, `smart_system/plant_doctor/` (19 modules: quality, calibrator, open_world, gradcam, CLIP, SAM, PlantNet, treatment, severity, risk, formatters) | about 4,500 lines |
| RAG | `smart_system/rag/ingest.py`, `retriever.py`, `advisor.py`, 4 docs, `index/` (FAISS 28×3072, TF-IDF) | |
| Other GenAI | `smart_system/gemini_advisor.py` (`gemini-3.6-flash`), `farm_ai_assistant.py` (`gemini-flash-latest`, deprecated SDK) | |
| Crop recommendation | `crop_model/*`, `smart_system/crop_engine.py` | model file not in repo |
| Yield | `yield_model/*`, `smart_system/yield_engine.py`, `smart_system/yield_predictor/` (7 modules, Open-Meteo weather) | |
| "Smart" layer | `smart_predict.py`, `recommendations.py`, `risk_analysis.py`, `report.py`, `evaluation.py` | about 2,900 lines |
| Frontend | React with Tailwind and i18n (en, hi, mr); pages `CropDoctor.jsx`, `Home.jsx`, `HowItWorks.jsx`, `About.jsx` plus `Crop.js`, `Yield.js`, `Disease.js`, `FarmAssistant.js`, `Report.js`, `Home.js` | |
| Tests | `tests/test_crop_doctor_rag.py` | 8 tests |
| Ops / agent docs | `execution/`, `directives/`, `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `frontend-design/SKILL.md`, `start_servers.bat` | |

## 1.2 Component audit

| Component | Existing implementation | Actual working status | Problem | Recommended action |
|---|---|---|---|---|
| Disease checkpoint | EfficientNet-B0, ImageNet init, 52-class `Dropout(0.3)+Linear` head | **Loads cleanly [VERIFIED]** (all 360 keys match). Classifies the 4 repo samples correctly with 98–100 % confidence [VERIFIED] | Samples are 256×256, PlantVillage-style, so they are in-distribution and prove little. Non-plant images get disease labels at up to 94.9 % [VERIFIED] | Keep as the **baseline**. Re-evaluate it on a clean test set before deciding to retrain |
| Class map | `class_names.json` written by `ImageFolder` (alphabetical folder order) | Matches the 52-unit head [VERIFIED] | Duplicate concept: `Corn___Common_rust` **and** `Corn_(maize)___Common_rust_` [VERIFIED]. In my probe, `Corn___Common_rust` attracts out-of-distribution images (person, coffee cup) [VERIFIED on 6 images] | Build a canonical taxonomy and merge or relabel after looking at the source [LOCAL] |
| Training script | Per-image `random_split` 80/20; only `features.7`, `features.8` and the head trainable; plain CE; select on val accuracy | Ran once on your machine, according to the metadata (15 epochs, 115,932 images) | Leakage, no test set, no class weighting, train/val/inference transform mismatch, Windows-only absolute paths (`D:\Project\CropProject\...`) | Replace with a manifest-driven, group-split, reproducible trainer |
| Dataset merge | `merge_datasets.py`, `merge_cassava.py`, `merge_plantdoc.py` | Copy files into `data/combined` [VERIFIED code] | PlantVillage plus its own augmented copy; rice taken from the "Augmented" folder; PlantDoc dumped into **one** folder `PlantDoc_RealImages` with no disease labels; `shutil.copy` silently overwrites files with the same name; cassava merged twice by two scripts | Replace with inventory → taxonomy → dedupe → split |
| Evaluation script | `evaluate_disease_model.py` re-creates the same 80/20 split with seed 42 | Evaluates on the validation set used for model selection | Not an independent test. Uses a third transform | Rewrite with locked test, external test, calibration and OOD evaluation |
| Inference engine | `DiseaseEngine.predict()`: TTA flip, softmax, top-k | Works [VERIFIED] | Preprocessing differs from training. Never abstains. Tries EfficientNet, then two ResNet heads, inside bare `except`, so a wrong checkpoint can load into the wrong architecture without anyone noticing | One preprocessing module shared by training and inference. Strict load against a saved model card |
| Ensemble | `ensemble_engine.py` (B0 + ResNet-50 + B1, weights 0.4/0.3/0.3) | Checkpoints `ensemble_*.pth` are not in the repo [VERIFIED] | When a checkpoint is missing, `_load_checkpoint` keeps ImageNet backbones with a **randomly initialised 52-class head** and still returns `True` [VERIFIED code]. On a machine with internet access, `/plant-doctor` would average the trained model with two untrained heads [HYPOTHESIS, LOCAL: check whether the files exist] | Remove until trained models with measured gains exist |
| Calibration | `confidence_calibrator.py`: fixed T=1.5 + tanh cap | Runs | Not fitted, so not calibration | Replace with temperature scaling fitted on a calibration split and report ECE |
| Open-world / unknown | `open_world.py`: top-1 < 60 % → Unknown | Only on `/plant-doctor`, and ignored by `/api/crop-doctor/analyze` [VERIFIED] | Softmax threshold alone fails: coffee cup 94.9 %, green square 88.1 %, blurred leaf 97.7 % [VERIFIED] | Multi-stage gate (Deliverable 6) |
| Image quality | `image_quality.py`: Laplacian variance < 100 → warning | Adds warnings only and never blocks; not called by the Crop Doctor endpoint | Threshold not derived from data; resolution-dependent | Keep the idea. Calibrate thresholds and make it a blocking stage |
| CLIP / SAM / PlantNet | `clip_model.py` (zero-shot fallback labels), `sam_model.py`, `plantnet_api.py` | CLIP is used only after "Unknown". `segment_anything` is not in requirements. PlantNet needs an external key | CLIP is used to *produce* a disease guess when the CNN is unsure, which defeats abstention | Reuse CLIP as the **plant/non-plant gate** encoder. Remove SAM. Defer PlantNet |
| Grad-CAM | `gradcam.py` | Produces heatmaps [VERIFIED: `tmp/` holds 8 committed outputs] | Fine as explanation, but runs a second full pipeline per request | Keep, and run it on the already-computed forward pass |
| Treatment engine | `treatment_engine.py` (700 lines, hard-coded fungicide names per class) | Static | Chemical advice with no source and no Indian registration check | Remove. Guidance must come from cited documents |
| RAG ingest | Markdown split by `##` and `###`, keyword crop/disease tags, Gemini `gemini-embedding-001` → FAISS `IndexFlatIP`, TF-IDF fallback | Index matches the chunks (28 vectors, dim 3072) [VERIFIED] | Synthetic corpus; tags come from a hard-coded keyword list; dense search needs an API call for every query | Rebuild on real Indian sources with provenance metadata |
| RAG retrieval | Dense then TF-IDF, rerank boost for crop/disease, top-3 | Returns 3 chunks for any query | No relevance threshold (TF-IDF keeps anything above 0.01), so a class with no document (for example Cassava Mosaic) still gets three unrelated "evidence" chunks | Metadata filter + hybrid search + calibrated minimum score + an explicit "insufficient evidence" state |
| Gemini advisor | `advisor.py`, `gemini-3.8-flash`, Pydantic schema, temperature 0.2 | Model id is valid according to Google's model list [VERIFIED on ai.google.dev, 3 Dec 2026]. Live call not tested (no key) | The LLM writes `source_references` itself and nothing checks them. Status is "success" on fallback. The prompt allows "general verified agronomic principles" when evidence is empty | Server-side citation validation, chemical/dosage guard, explicit degraded states |
| Other Gemini code | `gemini_advisor.py` (`gemini-3.6-flash`), `farm_ai_assistant.py` (`google.generativeai`, `gemini-flash-latest`) | `farm_ai_assistant` breaks API start-up on a clean install [VERIFIED] | Three model ids, two SDKs, one of them deprecated | One Gemini client module and one configured model id |
| Follow-up chat | `/api/crop-doctor/follow-up`; the client sends back case context, evidence and assessment | Works offline with canned text [VERIFIED by test] | The client can edit `confidence` or `prediction` before follow-up. No fresh retrieval for new questions. Fallback answers are static | Server-side case store keyed by `case_id`, with retrieval per question |
| API surface | 16 routes; disease logic is duplicated across `/predict-disease`, `/detect-disease`, `/plant-doctor`, `/api/crop-doctor/analyze`, `/smart-report` | Mixed | 5 entry points with different behaviour; `CORS *`; deprecated `on_event`; errors raised from helper functions | One versioned Crop Doctor router plus health |
| Crop recommendation | Soft-voting RF+XGB+LGBM on 22 crops, 2,200 rows (1,760/440), test accuracy 99.55 % | Model missing from repo, so `/health` shows `crop_model: false` [VERIFIED] | 2,200 rows and 22 crops matches the public Kaggle "Crop Recommendation" dataset [HYPOTHESIS], which is known to be nearly separable. `config.py` claims about 6,600 samples, which contradicts the metadata. Needs lab NPK values farmers rarely have. Not routed in the UI | **Remove from product** (keep in a `legacy` folder) |
| Yield prediction | XGBoost on `state, crop, year, decade, season` | Model loads [VERIFIED] | Test MAPE **286 %** (from its own metadata). No farm inputs, so it is a historical-average lookup. Units unclear. `config.py` still says "RandomForest, 8.7 M records". `yield_trends.csv` missing. Not routed in the UI | **Remove from product** (Defer) |
| Frontend | Routes: `/`, `/crop-doctor`, `/how-it-works`, `/about` [VERIFIED `App.js`] | Crop Doctor calls the right endpoints | 6 page files are never routed (`Crop.js`, `Yield.js`, `Disease.js`, `FarmAssistant.js`, `Report.js`, `Home.js`). API base hard-coded to `localhost:8000` / `127.0.0.1:8000`. No UI states for rejection or degraded mode | Keep the design. Change only the result states and the API client |
| Tests | 8 tests | **8/8 pass** without a Gemini key once `google-generativeai` is installed [VERIFIED] | All positives are in-distribution samples. No negative images, no leakage tests. A passing run never exercises Gemini | Real test pyramid (Deliverable 7, Phase 9) |
| Docs and README | README, `documentation/`, `docs/` | | "Tested Benchmark: 98.66 % Confidence on Tomato EB" presents a confidence value as if it were a benchmark. The "Tests 8/8 Passed" badge is static | Replace with a model card, a dataset card and measured evaluation |
| Repo hygiene | `uvicorn` (0-byte file at the root), `tmp/` outputs committed although ignored, `frontend-design/SKILL.md` | | Noise | Clean up in Phase 0 |

## 1.3 Duplication map

- **Disease inference:** 5 HTTP routes, 3 engines (`DiseaseEngine`, `EnsembleEngine`, `PlantDoctorPipeline`), and 2 open-set mechanisms (`open_world.py`, `ENSEMBLE_UNKNOWN_THRESHOLD`).
- **Treatment advice:** `treatment_engine.py`, `recommendations.py`, the RAG advisor and its offline fallback all produce advice independently.
- **Gemini:** 3 modules, 3 model ids, 2 SDKs.
- **Confidence banding:** 5 sets of thresholds.

## 1.4 What needs your machine [LOCAL]

1. Contents and counts of `disease_model/data/*` (PlantVillage, New Plant Diseases (Augmented), the rice dataset, Cassava, PlantDoc `archive/images`, `combined/`).
2. Where `Corn___Common_rust` came from (no merge script creates it).
3. Whether `ensemble_resnet50.pth` and `ensemble_efficientnet_b1.pth` exist, and with what training.
4. `improved_crop_model.pkl` and the crop and yield CSVs.
5. Training logs, `disease_model/reports/` (ignored), and which machine or GPU did the training.
6. Whether `.env` has a working `GEMINI_API_KEY` and `PLANTNET_API_KEY` (check presence only, never print them).
7. Which Python, torch and CUDA versions are installed locally.

---

# Deliverable 2: Root cause analysis

Each problem lists the evidence, the probable causes in order of likelihood, how to verify, and the fix.

## 2.1 Datasets present but not properly used

- **Evidence [VERIFIED]:** Merging copies whole folders into one `combined/` directory. Training reads `combined/` through `ImageFolder`. PlantDoc is copied into a single unlabeled folder (`PlantDoc_RealImages`) that is not among the 52 trained classes. So the only real-field disease dataset you have was either never in training or was removed. The rice set used is the augmented derivative. All paths are absolute Windows paths, so nobody can reproduce the run.
- **Probable causes:** (1) PlantDoc was never mapped to labels. PlantDoc's official release has labelled class folders with train and test splits, so this is fixable. (2) Augmented derivatives were treated as independent data. (3) Same-name collisions in `shutil.copy` silently drop files. `metadata.total_images = 115,932` looks low for PlantVillage (about 54k) plus New Plant Diseases train (about 70k) plus Cassava (about 21k) plus rice [HYPOTHESIS].
- **Verify [LOCAL]:** Run the inventory script (Phase 1). It records counts per source and folder, SHA-256 and perceptual-hash clusters, collisions, and "used by which script".
- **Fix:** A manifest-driven pipeline. Drop the augmented PlantVillage copy as a training *source* (keep it only to detect duplicates). Use original rice images. Map PlantDoc labels into the canonical taxonomy and use PlantDoc's own test split as the **field-domain test set**.

## 2.2 Unreliable predictions on internet images

- **Evidence:** Lab-style PlantVillage images dominate the data (uniform background, one centred leaf). Inference preprocessing differs from training [VERIFIED]. Validation is leaky [VERIFIED code]. There is no field-domain test [VERIFIED].
- **Probable causes, ranked:** (1) **Domain shift**: internet photos show whole plants, cluttered backgrounds and several leaves. Published results show models trained on PlantVillage lose a large share of accuracy on field images; the PlantDoc paper (Singh et al., 2020) was written to measure exactly that. (2) **Optimistic model selection** from leaky validation, so the real accuracy is unknown. (3) Transform mismatch. (4) A partly frozen backbone (only the last 2 blocks train) limits adaptation. (5) Class imbalance (Cassava Mosaic dominates Cassava; rice classes are augmented copies). (6) The duplicate Corn rust class splits probability mass.
- **Ruled out [VERIFIED]:** A wrong class-index mapping. The head size matches, the 4 samples map to the right names, and the names are in `ImageFolder` order.
- **Verify:** Evaluate the **existing** checkpoint on (a) a group-split in-domain test, (b) PlantDoc test, (c) a "wild" set of about 20 verified internet images per supported class. Report per-class F1 and the gap between them.
- **Fix:** Field data in training, full fine-tuning, one shared preprocessing, stronger augmentation (RandomResizedCrop, blur, colour), class-balanced loss, selection on macro-F1 from a clean validation split.

## 2.3 Human photographs receive disease labels

- **Evidence [VERIFIED]:** A closed-set softmax over 52 classes. No gate in the Crop Doctor path. Measured:

| Input | Top-1 (inference transform) | Prob. | Max logit | Energy |
|---|---|---|---|---|
| Tomato healthy (sample) | Tomato healthy | 100.0 % | 12.86 | −12.86 |
| Tomato early blight (sample) | Tomato early blight | 99.1 % | 9.40 | −9.41 |
| Person (astronaut) | Corn___Common_rust | 33.8 % | −1.06 | −0.02 |
| Cat | Tomato early blight | 26.7 % | −0.66 | −0.66 |
| **Coffee cup** | **Corn___Common_rust** | **94.9 %** | 5.00 | −5.05 |
| Rocket | Rice healthy | 73.3 % | 2.62 | −2.93 |
| **Plain green square** | **Corn healthy** | **88.1 %** | 8.01 | −8.14 |
| **Blurred early-blight leaf** | **Apple scab** | **97.7 %** | 4.53 | −4.55 |

- **Cause:** Softmax only says which class is *relatively* most likely. A threshold on it passes the coffee cup, the green square and the blurred leaf. The energy score separates these 12 images better (in-distribution −9.4 to −12.9, out-of-distribution −0.02 to −8.1), but the green square at −8.1 is close to the real leaves. That is why a single score is not enough. This is 12 images, not an evaluation.
- **Fix:** A gate *before* the classifier that answers "is this a plant photo?" with its own model, then quality checks, then calibrated OOD and abstention *after* the classifier. Thresholds are set on validation data at fixed target rates (Deliverable 6).

## 2.4 Confidence values

- **Evidence [VERIFIED]:** No temperature fitted; a cosmetic tanh cap; 5 inconsistent threshold sets; the top-k list is renormalised before "calibration", so its probabilities no longer sum with the rest of the classes. The LLM is told the confidence is "Verified".
- **Fix:** Fit temperature scaling (one scalar, minimising NLL on the calibration split), report ECE and reliability diagrams before and after, keep **one** decision policy file holding the thresholds and the split they came from. The UI shows "model probability" with a band, never "verified".

## 2.5 Weak backend integration

- **Evidence [VERIFIED]:** Start-up fails on a clean install (missing `google-generativeai`). 5 disease routes. Silent fallbacks everywhere (`except Exception` → defaults). The ensemble loads random heads. The crop model is missing. Template output is reported as `status: success`.
- **Fix:** One app factory with a lifespan loader that **fails loudly** if a required artifact or its model card is missing. One Crop Doctor router. Typed Pydantic response with an explicit `decision` enum. A `degraded` flag that the UI must show. Pinned requirements.

## 2.6 GenAI is a small part

- **Evidence [VERIFIED]:** Gemini only rewrites a prediction into a schema. Evidence is synthetic. Citations are not validated. No retrieval on follow-up. Fallback is canned text. A separate generic chatbot exists (`/farm-assistant`).
- **Fix:** Make the GenAI layer do work that can be checked: retrieve from a real corpus with provenance, synthesise with claim-level citations, validate those citations on the server, block unsupported chemicals and dosages, use the model's top-k as a *differential diagnosis* to ask the farmer discriminating questions ("Are the spots ringed like a target?"), and update the assessment from the answers. That uses an LLM for what an LLM is good at, while all numbers still come from the vision model.

## 2.7 Real-world usefulness

- **Evidence:** Three loosely related predictors (disease, crop, yield). The demo uses lab-style images. The advice is US-centric (°F, USDA, UC IPM, Cornell) and names fungicides without Indian registration context.
- **Fix:** One workflow: **early screening + evidence-grounded next steps + honest abstention**, for India's major crops, with sources from NIPHM AESA-based IPM packages, TNAU Agritech, ICAR institutes and the CIB&RC registered-use list. The project's evaluation measures what a farmer actually needs: correct rejections, correct abstentions, correct diagnoses on field photos, and advice that traces to sources.

---

# Deliverable 3: Final project vision

## 3.1 Problem statement

> Smallholder farmers in India often notice leaf symptoms late and cannot tell one disease from another, or from nutrient or water stress. General-purpose chatbots answer confidently without seeing the crop and without sources, and existing image classifiers label any photo, even a person, as a disease. **KisanVision AI is an early crop-health screening and decision-support system.** It checks that a photo is a usable plant image, identifies supported diseases with calibrated probabilities, says plainly when it does not know, and explains the result and safe next steps using retrieved Indian extension literature with traceable citations. It supports agricultural officers and KVK advice. It does not replace them.

## 3.2 Target users

1. **Primary: front-line extension intermediaries** such as KVK field staff, Krishi Sakhis, FPO field assistants and agri-input advisors. They have smartphones, meet many farmers, and need a quick first screen and something to cite.
2. **Secondary: progressive farmers** growing tomato, potato, maize or rice who can photograph a leaf and read Hindi, Marathi or English (the UI already has these three locales).
3. **Evaluators:** professors and examiners, who need to see measured, honest results.

## 3.3 Limitations of existing approaches

- Plant-disease apps trained on lab datasets often fail on field photos and rarely abstain.
- Generic LLM chat gives unsourced chemical advice and can invent dosages.
- Extension documents are reliable but long, scattered and hard to search during a field visit.

## 3.4 How KisanVision addresses it

| Need | Mechanism | Measured by |
|---|---|---|
| Don't diagnose garbage | Quality check + plant gate + OOD | False acceptance on non-plant set; false rejection on valid leaves |
| Diagnose supported diseases | EfficientNet-B0 trained on de-duplicated lab and field data | Per-class F1 on in-domain test **and** on PlantDoc/wild test |
| Honest uncertainty | Temperature scaling + selective prediction + crop-consistency check | ECE, risk–coverage curve, abstention rate |
| Trustworthy next steps | Hybrid RAG on Indian extension sources + Gemini with validated citations | Retrieval Recall@k; citation validity rate; unsupported-chemical rate |
| Continuity | Case-scoped follow-up with fresh retrieval | Rubric-scored answers on a fixed question set |

## 3.5 Objectives

1. A reproducible dataset pipeline with an inventory, a canonical taxonomy, de-duplication and leak-free splits.
2. A retrained and calibrated disease classifier, compared against the existing checkpoint on the same locked test sets.
3. A validated rejection system with stated operating points.
4. An evidence-grounded GenAI assessment in which every citation and every chemical name can be checked.
5. One reliable API and one Crop Doctor UI flow, covered by automated tests.

## 3.6 Core workflow

Upload → file checks → quality check → plant gate → disease classifier → calibration + OOD + abstention → **decision** → (only if the decision allows) retrieval → Gemini assessment → citation and safety validation → report → follow-up questions on the same case.

The system can return seven decisions, each with its own UI state:

| Decision | Meaning | GenAI used? |
|---|---|---|
| `INVALID_FILE` | Not a decodable image, too small, or too large | No |
| `POOR_QUALITY` | Blurred, too dark, overexposed, or leaf too small | No (deterministic retake tips) |
| `NOT_PLANT` | Plant gate rejects the photo | No |
| `OUT_OF_SCOPE` | Plant, but OOD for the classifier (unsupported crop or disease) | Optional: general, clearly labelled, evidence-only guidance |
| `UNCERTAIN` | Supported crop, but calibrated probability below the abstention threshold, or a crop conflict with farmer input | Yes, as a **differential**: the top-3 candidates and questions that tell them apart |
| `HEALTHY` | Confident healthy class | Yes (monitoring guidance) |
| `DISEASE_DETECTED` | Confident supported disease | Yes (full assessment) |

## 3.7 Expected outcomes

A system that (a) rejects people, animals, objects and unusable photos instead of diagnosing them; (b) reports *measured* per-class performance on lab and field images, including where it is weak; (c) produces advice where each recommendation cites a real document; (d) is reproducible from a clean clone plus documented local data.

## 3.8 Why this is a substantial major project

It combines dataset engineering (taxonomy, deduplication, group splits), transfer learning, calibration, OOD detection and selective classification, retrieval engineering with evaluation, and LLM orchestration with verification. Each part has a defined metric, which is what makes it defensible in a viva. The scope stays small: one workflow.

## 3.9 Realistic demonstration scenario

1. Upload a tomato leaf **field** photo with early blight (from the wild test set, not the training data). The system returns `DISEASE_DETECTED`, a probability band, a Grad-CAM heatmap, and an assessment that cites the NIPHM Tomato AESA-IPM package and the TNAU early-blight page.
2. Ask a follow-up: "Can I use mancozeb, and how much?" The answer comes only from cited text, refers to the label and the KVK for dose, and notes registration status.
3. Upload a selfie. The system returns `NOT_PLANT` with "Please photograph a single affected leaf."
4. Upload a blurred leaf. The system returns `POOR_QUALITY` with retake guidance.
5. Upload a **wheat rust** leaf (unsupported crop). The system returns `OUT_OF_SCOPE`, not "Corn common rust".
6. Upload an ambiguous tomato leaf. The system returns `UNCERTAIN`, shows the 3 candidates and asks 2 questions that tell them apart.
7. Show the evaluation dashboard: confusion matrix, lab-to-field gap, risk–coverage curve, rejection rates.

## 3.10 Measurable evaluation criteria

These are **targets to measure against, not claimed results.**

| Metric | Data | Target |
|---|---|---|
| Macro-F1, per-class F1 | In-domain locked test | Report all classes. Flag classes with F1 < 0.80 |
| Macro-F1 | Field test (PlantDoc test + wild set) | Report, and show the improvement over the baseline checkpoint |
| ECE (15 bins) | Calibration and test | Lower after temperature scaling than before |
| Non-plant false-acceptance rate | OOD test set | ≤ 2 % |
| Valid-leaf false-rejection rate | In-domain and field test | ≤ 5 % in-domain, report for field |
| Unknown-disease detection AUROC | Held-out classes | Report; aim for ≥ 0.85 |
| Selective risk at chosen coverage | Test | Error ≤ 10 % on accepted predictions, coverage reported |
| Retrieval Recall@3 | 60+ labelled queries | ≥ 0.80 |
| Citation validity | All generated reports in the eval set | 100 % (enforced on the server) |
| Unsupported chemical or dose mentions | Same | 0 after the guard |
| p95 latency, CPU, excluding Gemini | 100 requests | Report (aim < 1.5 s) |

---

# Deliverable 4: Proposed architecture

## 4.1 System architecture

```mermaid
flowchart LR
  subgraph FE[React frontend]
    UI[CropDoctor page] --> APIc[api client]
  end
  APIc -- multipart image and context --> R1
  subgraph API[FastAPI ai_api]
    R1[POST /api/v1/crop-doctor/cases] --> ORCH[Case orchestrator]
    R2[POST /api/v1/crop-doctor/cases/id/messages] --> FU[Follow-up handler]
    H[GET /api/v1/health]
  end
  subgraph VIS[smart_system.vision]
    Q[quality.py] --> G[plant_gate.py: CLIP and logistic probe]
    G --> C[classifier.py EfficientNet-B0]
    C --> CAL[calibration and ood.py]
    CAL --> D[decision.py policy]
    C -.features.-> CAM[gradcam.py]
  end
  subgraph RAG[smart_system.rag]
    RET[retriever.py: hybrid BM25, dense, filters] --> IDX[(FAISS, BM25, chunks.jsonl)]
    ADV[advisor.py Gemini structured output] --> VAL[citations.py + safety.py]
    CS[(case_store SQLite)]
  end
  ORCH --> Q
  D -- decision allows GenAI --> RET
  RET --> ADV
  VAL --> ORCH
  ORCH --> CS
  FU --> CS
  FU --> RET
  ART[(registry: weights, model card, policy)] --> C
  ART --> G
  ART --> D
```

## 4.2 Data and ML training flow

```mermaid
flowchart TB
  RAW[(Raw datasets on local disk)] --> INV[inventory.py: walk, decode, sha256, pHash, size]
  INV --> MAN[manifest_raw.parquet]
  TAX[label_map.yaml canonical taxonomy] --> CANON[apply_taxonomy.py]
  MAN --> CANON --> DED[dedupe.py exact + near-duplicate clusters]
  DED --> SPL[make_splits.py StratifiedGroupKFold by cluster]
  SPL --> S1[train 70%] & S2[val 10%] & S3[calib 10%] & S4[test 10% LOCKED]
  EXT[(PlantDoc test + wild set)] --> S5[field test LOCKED]
  OODS[(Non-plant + unseen-disease sets)] --> S6[ood test LOCKED]
  S1 --> TR[train.py EfficientNet-B0 full fine-tune]
  S2 --> TR
  TR --> CK[checkpoint + model_card.json]
  CK --> CALF[calibrate.py temperature on calib]
  S3 --> CALF
  CALF --> THR[select_thresholds.py on calib + ood-val]
  THR --> POL[policy.json]
  CK & POL --> EV[evaluate.py on test, field test, ood test]
  S4 & S5 & S6 --> EV
  EV --> REP[reports/run_id: metrics.json, confusion.png, reliability.png, risk_coverage.png]
```

## 4.3 Image validation and disease inference flow

```mermaid
flowchart TB
  A[Upload] --> B{Decodes? type, size under 10 MB, min side 224 px}
  B -- no --> X1[INVALID_FILE]
  B -- yes --> Q{Quality: blur, exposure, resolution}
  Q -- fail --> X2[POOR_QUALITY + retake tips]
  Q -- pass --> P{Plant gate p_plant ≥ tau_gate}
  P -- no --> X3[NOT_PLANT]
  P -- yes --> M[Classifier logits, single forward pass]
  M --> O{OOD energy score within in-distribution range}
  O -- no --> X4[OUT_OF_SCOPE]
  O -- yes --> T[Temperature-scaled softmax]
  T --> K{Farmer crop given and conflicts with top crop?}
  K -- conflict --> X5[UNCERTAIN: crop conflict, show crop-restricted top-3]
  K -- ok --> S{max p ≥ tau_select}
  S -- no --> X6[UNCERTAIN: differential top-3]
  S -- yes --> H{Healthy class?}
  H -- yes --> Y1[HEALTHY]
  H -- no --> Y2[DISEASE_DETECTED]
```

## 4.4 RAG and Gemini orchestration flow

```mermaid
sequenceDiagram
  participant O as Orchestrator
  participant R as Retriever
  participant G as Gemini
  participant V as Validator
  O->>R: query(crop, canonical_disease, symptoms, language)
  R->>R: metadata filter by crop and disease, BM25 + dense, fuse, min-score
  R-->>O: chunks with ids, or INSUFFICIENT_EVIDENCE
  O->>G: facts (decision, label, calibrated p, top-3, quality), farmer context, chunks with ids, schema
  G-->>O: JSON: claims each with chunk_ids, actions, questions
  O->>V: validate
  V->>V: drop claims citing unknown ids, check chemicals and doses appear in cited text, attach CIB and RC status
  V-->>O: validated assessment + validation_report
  O-->>O: build citations from chunk metadata, never from LLM text
```

## 4.5 API responsibilities

| Route | Responsibility |
|---|---|
| `GET /api/v1/health` | Artifact status, model card versions, Gemini configured (yes/no), index size. Returns 503 if a required artifact is missing |
| `POST /api/v1/crop-doctor/cases` | Multipart image + optional `crop`, `growth_stage`, `symptoms`, `location`, `language`. Runs the full pipeline and returns `CaseResponse` with a `case_id` |
| `GET /api/v1/crop-doctor/cases/{case_id}` | Re-fetch a stored case |
| `POST /api/v1/crop-doctor/cases/{case_id}/messages` | Follow-up question. Server loads the case facts, retrieves fresh evidence, calls Gemini, validates |
| `GET /api/v1/crop-doctor/supported` | Supported crops and classes with their per-class test F1 (from the model card), so the UI can show coverage honestly |
| `GET /api/v1/crop-doctor/samples` | Demo samples (field images, labelled as samples) |

`CaseResponse` (abridged):

```json
{
  "case_id": "c_7f3a...",
  "decision": "DISEASE_DETECTED",
  "reasons": ["plant_gate_pass", "ood_in_range", "p≥tau_select"],
  "quality": {"blur_score": 312.4, "brightness": 0.52, "passed": true},
  "plant_gate": {"p_plant": 0.97, "threshold": 0.62},
  "prediction": {"label": "tomato__early_blight", "display": "Tomato: Early blight", "probability": 0.91, "band": "high", "top_k": [...], "ood_energy": -9.8},
  "explanation": {"gradcam_png_b64": "..."},
  "assessment": {"summary": "...", "claims": [{"text": "...", "citations": ["c_102"]}], "actions": [...], "questions": [...]},
  "evidence": [{"chunk_id": "c_102", "title": "...", "publisher": "NIPHM", "url": "...", "page": 14, "excerpt": "..."}],
  "validation": {"dropped_claims": 0, "blocked_chemicals": [], "citation_validity": 1.0},
  "genai": {"status": "ok | degraded | skipped", "model": "gemini-...", "latency_ms": 2140},
  "model_versions": {"classifier": "effb0-v2-2026-12-xx", "gate": "clip-probe-v1", "policy": "policy-v1", "index": "kb-v1"}
}
```

## 4.6 Frontend interaction flow

```mermaid
stateDiagram-v2
  [*] --> Upload
  Upload --> Analysing: submit image + optional context
  Analysing --> Rejected: INVALID_FILE / POOR_QUALITY / NOT_PLANT
  Analysing --> OutOfScope: OUT_OF_SCOPE
  Analysing --> Uncertain: UNCERTAIN
  Analysing --> Result: HEALTHY / DISEASE_DETECTED
  Rejected --> Upload: retake guidance
  Uncertain --> Result: farmer answers differential questions
  Result --> FollowUp: ask question
  FollowUp --> FollowUp
  Result --> [*]
```

The UI shows a **banner whenever `genai.status` is `degraded` or `skipped`**, a "Sources" panel with links, and a "What this tool can't do" note.

---

# Deliverable 5: Final folder structure

Legend: **[KEEP]** preserve as is · **[MODIFY]** · **[NEW]** · **[REMOVE?]** remove only after a dependency check (grep for imports and routes), moving the file to `legacy/` first.

```
KisanVision/
├── README.md                         [MODIFY] honest claims, setup, measured results table generated from reports
├── requirements.txt                  [MODIFY] pinned; add imagehash, rank-bm25, pypdf/pymupdf, open_clip_torch or clip; drop google-generativeai
├── requirements-dev.txt              [NEW] pytest, httpx, ruff
├── .env.example                      [MODIFY] GEMINI_API_KEY, GEMINI_MODEL, KV_DATA_ROOT, KV_MODEL_DIR, ALLOWED_ORIGINS
├── .gitignore                        [MODIFY] keep data ignored; allow models/registry/*/model_card.json and policy.json
├── start_servers.bat                 [MODIFY] call ai_api.main:app
├── uvicorn                           [REMOVE?] empty file
├── ai_api/
│   ├── api.py                        [MODIFY] thin shim: `from ai_api.main import app` (keeps old commands working)
│   ├── main.py                       [NEW] app factory, lifespan loading, CORS from env, exception handlers
│   ├── settings.py                   [NEW] pydantic-settings: paths, model id, limits
│   ├── schemas.py                    [NEW] CaseResponse, Decision enum, FollowUpRequest/Response
│   ├── deps.py                       [NEW] singletons: pipeline, retriever, advisor, case store
│   └── routes/
│       ├── crop_doctor.py            [NEW] cases, messages, supported, samples
│       └── health.py                 [NEW]
├── disease_model/
│   ├── configs/
│   │   ├── label_map.yaml            [NEW] (source, original_label) → canonical label, crop, is_healthy, notes
│   │   ├── sources.yaml              [NEW] dataset roots relative to KV_DATA_ROOT, licence, citation
│   │   └── train_effb0.yaml          [NEW] hyper-parameters, seed, transforms
│   ├── data_prep/
│   │   ├── inventory.py              [NEW] walk, decode, hash, size; manifest_raw.parquet + inventory report
│   │   ├── apply_taxonomy.py         [NEW]
│   │   ├── dedupe.py                 [NEW] sha256 + pHash/dHash (+ flip/rot variants) + optional CLIP cosine clusters
│   │   ├── make_splits.py            [NEW] StratifiedGroupKFold; writes splits/*.csv + split_report.md
│   │   ├── build_ood_sets.py         [NEW] non-plant, blur and held-out-disease sets with provenance
│   │   └── merge_*.py                [REMOVE?] → legacy/ (keep for the record of what was done)
│   ├── scripts/
│   │   ├── train.py                  [NEW] replaces train_disease_model.py
│   │   ├── calibrate.py              [NEW] temperature scaling, ECE
│   │   ├── fit_plant_gate.py         [NEW] CLIP embeddings → logistic probe
│   │   ├── select_thresholds.py      [NEW] writes policy.json with provenance
│   │   ├── evaluate.py               [NEW] all metrics on locked sets
│   │   ├── eval_rejection.py         [NEW] FAR/FRR, AUROC, risk–coverage
│   │   ├── train_disease_model.py    [REMOVE?] → legacy/
│   │   ├── train_ensemble_models.py  [REMOVE?] → legacy/
│   │   ├── evaluate_disease_model.py [REMOVE?] → legacy/
│   │   └── predict_disease.py        [MODIFY] CLI wrapper over smart_system.vision
│   ├── models/
│   │   ├── disease_model.pth         [KEEP] baseline; never overwritten
│   │   ├── class_names.json          [KEEP]
│   │   ├── model_metadata.json       [KEEP]
│   │   └── registry/
│   │       ├── baseline-v1/model_card.json   [NEW] describes the existing checkpoint + its new measured results
│   │       └── effb0-v2/{model.pth, model_card.json, policy.json, gate.joblib}  [NEW]
│   ├── splits/                       [NEW, git-tracked CSVs: path relative to data root, label, group, split]
│   └── reports/                      [NEW, gitignored except summary.md]
├── smart_system/
│   ├── config.py                     [MODIFY] drop stale MODEL_INFO; read settings
│   ├── vision/                       [NEW package]
│   │   ├── preprocessing.py          single source of truth for eval transform (used by train, eval, serve)
│   │   ├── quality.py                from plant_doctor/image_quality.py, thresholds from policy.json
│   │   ├── plant_gate.py
│   │   ├── classifier.py             strict load from model_card (arch, classes, transform)
│   │   ├── ood.py                    energy score (+ optional kNN on features)
│   │   ├── decision.py               policy → Decision
│   │   ├── gradcam.py                from plant_doctor/gradcam.py
│   │   └── pipeline.py               runs stages, returns typed result
│   ├── rag/
│   │   ├── sources.yaml              [NEW] every document: id, title, publisher, url, date, licence, crops, sha256
│   │   ├── documents/raw/            [NEW] downloaded PDFs/HTML (gitignore if licence unclear; keep URL list)
│   │   ├── documents/*.md            [REMOVE?] current synthetic docs → legacy/ (or label clearly as "project notes")
│   │   ├── ingest.py                 [MODIFY] extraction, cleaning, chunking, metadata, dual embeddings
│   │   ├── retriever.py              [MODIFY] hybrid + filters + min score
│   │   ├── advisor.py                [MODIFY] claim-level citations, decision-aware prompts
│   │   ├── citations.py              [NEW] validation + citation rendering from metadata
│   │   ├── safety.py                 [NEW] chemical and dose guard, CIB&RC lookup
│   │   ├── cibrc_uses.csv            [NEW] crop × active ingredient × target, from the CIB&RC "major uses" PDFs
│   │   ├── gemini_client.py          [NEW] one client, one model id, timeout, retries
│   │   ├── case_store.py             [NEW] SQLite (stdlib)
│   │   └── eval/retrieval_qrels.jsonl [NEW] labelled queries
│   ├── disease_engine.py             [REMOVE?] superseded by vision/classifier.py
│   ├── ensemble_engine.py            [REMOVE?]
│   ├── gemini_advisor.py             [REMOVE?] merged into rag/
│   ├── farm_ai_assistant.py          [REMOVE?] replaced by case follow-up
│   ├── plant_doctor/                 [REMOVE?] after moving quality and gradcam; calibrator, open_world, clip fallback, sam, plantnet, treatment_engine, severity, risk_assessor, formatters go to legacy/
│   ├── crop_engine.py, yield_engine.py, yield_predictor/, smart_predict.py, recommendations.py,
│   │   risk_analysis.py, report.py, evaluation.py   [REMOVE?] → legacy/ (product scope decision, Deliverable 7 Phase 5)
│   └── legacy/                       [NEW] parked code, not imported by the app
├── crop_model/, yield_model/         [KEEP on disk, out of product] documented as archived experiments
├── frontend/
│   ├── src/api/client.js             [NEW] base URL from REACT_APP_API_BASE
│   ├── src/pages/CropDoctor.jsx      [MODIFY] decision states, degraded banner, sources, differential questions
│   ├── src/pages/EvaluationReport.jsx [NEW, optional] renders reports/summary.json
│   └── src/pages/{Crop,Yield,Disease,FarmAssistant,Report,Home}.js [REMOVE?] not routed today
├── tests/
│   ├── conftest.py                   [NEW] fixtures, fake Gemini, tiny model
│   ├── fixtures/images/              [NEW] licensed test images + SOURCES.md
│   ├── unit/                         [NEW] preprocessing, quality, decision, citations, safety
│   ├── data/                         [NEW] leakage and taxonomy checks (run when data is present)
│   ├── integration/                  [NEW] API with stub models
│   ├── e2e/                          [NEW] real models, marked slow
│   └── test_crop_doctor_rag.py       [MODIFY] update to the new API
├── docs/
│   ├── DATASET_CARD.md               [NEW]
│   ├── MODEL_CARD.md                 [NEW]
│   ├── EVALUATION.md                 [NEW] generated tables + figures
│   ├── ARCHITECTURE.md               [NEW]
│   ├── KNOWLEDGE_BASE.md             [NEW] corpus list with provenance
│   └── DEMO.md, PRESENTATION_OUTLINE.md [MODIFY]
├── documentation/                    [KEEP] update WORKING_OF_THE_PROJECT.md at the end
├── execution/, directives/           [KEEP] update health_check.py to the new /api/v1/health
├── tmp/                              [REMOVE?] committed outputs; keep directory ignored
└── frontend-design/                  [REMOVE?] agent skill file, unrelated to the product
```

---

# Deliverable 6: Dataset and model strategy

## 6.1 Inventory every dataset

`inventory.py` walks each root in `sources.yaml` and writes one row per file:

`path_rel, source, original_label, bytes, sha256, decodable, width, height, mode, phash, dhash, exif_orientation, mtime`

Then it writes `inventory_report.md` with, per source and per label: count, % undecodable, size distribution, exact-duplicate count, and **"referenced by"** (a grep of every script in the repo for that path or folder name, which answers "is this dataset used by any training script?"). Expected sources, to be confirmed locally:

| Source | Expected nature | Planned use |
|---|---|---|
| PlantVillage (original) | Lab, one leaf, plain background, 38 classes | Train/val/calib/test, grouped by near-duplicate clusters |
| New Plant Diseases Dataset (Augmented) | Offline-augmented PlantVillage | **Not a training source.** Used only to detect and remove derived duplicates |
| Rice Leaf Bacterial and Fungal Disease Dataset | Has "Original" and "Augmented" folders [HYPOTHESIS from the folder path] | Use **original** images only. If none exist, group each augmented image with its source |
| Cassava Leaf Disease (Kaggle 2020) | Field, heavy imbalance, known label noise | Keep only if cassava is in scope (Kerala and Tamil Nadu grow tapioca). Otherwise park |
| PlantDoc | Internet/field images, 27–28 classes, official train/test | Map labels → train on its train split, **evaluate on its test split** |
| Wild set (new, small) | 15–30 verified internet or own-phone photos per supported class, URLs logged | Locked field test only |
| Non-plant set (new) | People, animals, buildings, vehicles, food, documents, indoor scenes, plus hard negatives: green objects, plastic plants, fabric, painted leaves | Gate training (one part) and locked OOD test (another part, disjoint) |
| Unseen-disease set | Real plant diseases not in the taxonomy (for example wheat rust, banana sigatoka, chilli leaf curl) | OOD validation and test only, never trained on |

## 6.2 Canonical taxonomy and consolidation

`label_map.yaml` maps each `(source, original_label)` to one `canonical_label` (snake_case `crop__condition`), plus `crop`, `is_healthy`, `notes`. Rules:

1. **Merge only when crop *and* pathogen *and* definition match.** `Corn_(maize)___Common_rust_` and `Corn___Common_rust` are both *Puccinia sorghi* if the second source is really maize common rust. Merge them only after looking at 50 images from each [LOCAL]. If the second folder came from a field dataset, merge the label but keep `source` so the evaluation can be sliced by domain.
2. **Never merge across crops** (tomato and potato late blight stay separate classes even though the pathogen is the same).
3. Keep look-alikes separate when the source defines them separately (rice leaf blast and brown spot).
4. Classes with fewer than about 100 unique images after deduplication are marked `insufficient`. Either drop them from the classifier (they then fall to `OUT_OF_SCOPE`) or train them but exclude them from claims. Document which.
5. **Scope decision (recommended):** make tomato, potato, maize, rice, chilli/pepper and grape the *supported* crops for the demo and the knowledge base, because they matter in India and have data. Other PlantVillage crops can stay in the classifier as known classes, but the UI should say "classifier only, limited guidance" unless the knowledge base covers them.

## 6.3 Duplicate and leakage control

- **Exact duplicates:** identical SHA-256 → keep one row.
- **Near duplicates:** pHash and dHash Hamming distance ≤ 6 (tune on a hand-checked sample). Also hash horizontally flipped and 90°-rotated versions so augmented copies match their source. Optionally CLIP cosine ≥ 0.95 for crops and resizes.
- **Groups:** union-find over duplicate edges gives `group_id`. Where filenames encode a leaf or plant id, union those too.
- **Split:** `StratifiedGroupKFold` (scikit-learn) by `canonical_label` with `group_id` → 70 / 10 / 10 / 10 (train / val / calib / test). The seed and the manifest hash are written to `splits/README.md`.
- **Locked sets:** `test`, `field_test` (PlantDoc test + wild) and `ood_test` are written once. Training and threshold scripts refuse to read them (assertion on the split name), and `evaluate.py` is the only reader.
- **Leakage tests:** no `group_id` in two splits; no pHash match within distance ≤ 6 between train and any test; the PlantDoc test is not in train.

## 6.4 Architecture choice

**EfficientNet-B0, kept and fully fine-tuned.** Reasons: 5.3 M parameters, fast CPU inference, ImageNet-pretrained weights in torchvision, the existing checkpoint gives a direct baseline, and Grad-CAM already targets it. Only if a GPU is available, train **one** comparison model (ConvNeXt-Tiny or EfficientNetV2-S) and choose by validation macro-F1 **and** CPU latency. Do not ensemble unless the measured gain on the field test justifies doubling the latency.

## 6.5 Training recipe (`train.py`)

- Preprocessing (`vision/preprocessing.py`): eval = `Resize(256)` → `CenterCrop(224)` → normalise (ImageNet). The same object is imported by training-eval, calibration, evaluation and serving, and its parameters are written into `model_card.json`.
- Train augmentation: `RandomResizedCrop(224, scale=(0.4,1.0))`, horizontal and vertical flip, rotation ±20°, `ColorJitter(0.3,0.3,0.3,0.05)`, `RandomGrayscale(0.05)`, `GaussianBlur` with p=0.2, `RandAugment` or `TrivialAugmentWide` optional. Stronger crops simulate field framing.
- Optimisation: phase 1, head only, 2 epochs, LR 1e-3. Phase 2, unfreeze all, AdamW LR 3e-4 (backbone) / 1e-3 (head), weight decay 1e-4 (0.05 if AdamW with ConvNeXt), cosine schedule with 1-epoch warm-up, label smoothing 0.1, AMP on GPU, batch 64 (32 if memory is short), up to 30 epochs, **early stopping on val macro-F1**, patience 5.
- Imbalance: `WeightedRandomSampler` with weights ∝ 1/√count, **or** class-weighted CE. Pick one and record it.
- Reproducibility: seed everything, `torch.backends.cudnn.deterministic` optional, log environment (torch and CUDA versions, GPU), git commit, manifest hash.
- Output: `registry/<run_id>/model.pth`, `model_card.json` (arch, classes in index order, canonical label map, preprocessing, training data hash, epochs, best epoch, val metrics), `history.csv`.
- Compute: if there is no local GPU, run `train.py` in Colab or Kaggle with the same code and manifests. **Never report numbers from a run that did not happen.**

## 6.6 Calibration

Temperature scaling: one scalar `T` that minimises NLL on `calib` logits (LBFGS). Report ECE (15 bins), NLL, Brier score and reliability diagrams on `test`, before and after. Store `T` in `policy.json`.

## 6.7 Unknown-input handling

1. **Quality** (`quality.py`): on a 512-px resized grayscale image compute Laplacian variance (blur), mean luminance and the fraction of clipped pixels (exposure), and minimum side. Set thresholds at the 1st–2nd percentile of *accepted valid training images* (so at most about 2 % false rejections from quality) and check them on a synthetic blur/dark set built from `val`.
2. **Plant gate** (`plant_gate.py`): frozen CLIP ViT-B/32 image embedding (the project already depends on CLIP) → L2-normalise → logistic regression `plant vs not-plant`. Positives: all plant datasets (lab and field) plus *other* plants and flowers (a plant gate should pass any plant; disease scope is handled later). Negatives: the non-plant set with hard negatives. Compare against zero-shot CLIP prompts as a baseline and keep the better one. Set `tau_gate` on a gate-validation split for **FRR ≤ 3 % on valid leaves** and report the resulting FAR. If CLIP is too slow on CPU, use the EfficientNet-B0 **ImageNet** backbone (not the fine-tuned one) as the encoder and compare.
3. **OOD after the classifier** (`ood.py`): energy score `E(x) = −T·logsumexp(logits/T)`, threshold at 95 % TPR on `val` in-distribution. Evaluate on (a) non-plant images that got past the gate and (b) **unseen-disease** images. For an open-set protocol, also train one variant with 3–5 classes *held out* and measure how often they are flagged (AUROC, FPR@95TPR). Option: kNN distance on penultimate features (Sun et al., 2022), adopted only if it measurably beats energy.
4. **Selective prediction** (`decision.py`): accept if calibrated `max p ≥ tau_select`. Choose `tau_select` on `calib` as the lowest threshold whose selective error ≤ 10 % (or your chosen risk) and report the coverage. Plot risk–coverage and report AURC.
5. **Crop consistency:** if the farmer states a crop and the top prediction is a different crop, return `UNCERTAIN (crop_conflict)` and show the top predictions **restricted to that crop** (softmax over that crop's classes), clearly labelled.

All thresholds live in `policy.json` with `{value, metric, target, split, run_id, date}`, so you can show in the viva where every number came from.

## 6.8 Measuring performance (`evaluate.py`, `eval_rejection.py`)

- Per split (`test`, `field_test`): accuracy, balanced accuracy, macro and weighted precision, recall and F1, **per-class table**, confusion matrix (normalised), one-vs-rest ROC-AUC macro, ECE, top-3 accuracy, CPU latency p50/p95 (batch size 1).
- Rejection: gate FAR and FRR; OOD AUROC and FPR@95TPR; the final decision distribution on `ood_test`, `test` and `field_test`; selective risk and coverage.
- Compare **baseline-v1 (existing `disease_model.pth`) against effb0-v2 on identical sets.** The baseline's classes differ slightly (the duplicate Corn rust), so evaluate it through the same `label_map.yaml`.
- Write `reports/<run_id>/metrics.json` and figures. `docs/EVALUATION.md` is generated from these files, never written by hand.

---

# Deliverable 7: Prioritized implementation roadmap

Do the phases in order. Each phase ends with its tests passing and a short entry in `docs/CHANGELOG_REBUILD.md` describing what was run and what was measured.

### Phase 0: Safety net and environment (half a day)
- **Objective:** Make it safe and reproducible to change things.
- **Files:** `.gitignore`, `requirements*.txt`, `.env.example`, new branch `rebuild/crop-doctor`.
- **Changes:** Create the branch. Copy `disease_model/models/` to `disease_model/models/_backup_<date>/` (ignored by git). Record `python -V`, `pip freeze`, `nvidia-smi`. Fix requirements (remove the `google.generativeai` import path, pin versions). Check `.env` **for key presence only**.
- **Dependencies:** none.
- **Testing:** `python -c "import ai_api.api"` succeeds on a fresh venv; current 8 tests still pass.
- **Done when:** the API starts from a clean install, and the backups exist.

### Phase 1: Dataset inventory, taxonomy, deduplication, splits
- **Objective:** Know exactly what data exists, and split it without leaks.
- **Files:** `disease_model/data_prep/{inventory,apply_taxonomy,dedupe,make_splits,build_ood_sets}.py`, `configs/{sources,label_map}.yaml`, `splits/`, `docs/DATASET_CARD.md`.
- **Dependencies:** Phase 0; local datasets present.
- **Testing:** `tests/data/test_splits.py` (no group overlap, no near-duplicates across splits, every manifest label in `label_map`, class map consistency).
- **Done when:** the inventory report, taxonomy and split report exist and are committed (CSV manifests use relative paths, no images).

### Phase 2: Baseline evaluation of the existing model
- **Objective:** "Before" numbers that nobody can dispute.
- **Files:** `vision/preprocessing.py`, `vision/classifier.py`, `scripts/evaluate.py`, `registry/baseline-v1/model_card.json`.
- **Testing:** unit test that the classifier loads strictly and that train/eval/serve preprocessing are the same object.
- **Done when:** baseline metrics on `test`, `field_test`, `ood_test` (closed-set behaviour) are in `reports/baseline-v1/`.

### Phase 3: Retrain and calibrate the classifier
- **Objective:** A better model, shown by measurement.
- **Files:** `scripts/train.py`, `configs/train_effb0.yaml`, `scripts/calibrate.py`.
- **Dependencies:** Phases 1–2; GPU or Colab/Kaggle.
- **Testing:** a smoke run on a 2-class, 50-image subset in CI (CPU, 1 epoch) checks the code path; real run logged.
- **Done when:** effb0-v2 has a model card, and the side-by-side comparison against baseline-v1 is in `EVALUATION.md`. If v2 is **not** better on `field_test`, say so and investigate before moving on.

### Phase 4: Image validation and decision policy
- **Objective:** Reject invalid inputs and abstain when unsure.
- **Files:** `vision/{quality,plant_gate,ood,decision,pipeline}.py`, `scripts/{fit_plant_gate,select_thresholds,eval_rejection}.py`, `policy.json`.
- **Dependencies:** Phase 3 (or the baseline, if retraining is blocked).
- **Testing:** unit tests for each decision branch with stubbed scores; `eval_rejection.py` on the locked OOD test.
- **Done when:** FAR, FRR, AUROC, risk–coverage and the decision distribution are reported and thresholds are traceable.

### Phase 5: Backend consolidation and scope cut
- **Objective:** One reliable API.
- **Files:** `ai_api/{main,settings,schemas,deps}.py`, `routes/*`, `ai_api/api.py` (shim), `start_servers.bat`, `execution/health_check.py`.
- **Changes:** Lifespan loading that fails loudly. Remove the old disease routes **after** confirming that no frontend page calls them (grep `frontend/src`). Move crop, yield, smart-report, farm-assistant, ensemble and plant_doctor leftovers to `smart_system/legacy/`. Limit upload size, check MIME by decoding, set CORS from env.
- **Testing:** `tests/integration/test_api.py` with stub models: invalid file, oversized file, missing weights → 503, schema validation, each decision state.
- **Done when:** `/api/v1/health` is truthful and every integration test passes.

### Phase 6: Knowledge base rebuild
- **Objective:** Real, traceable evidence.
- **Files:** `rag/sources.yaml`, `rag/documents/raw/`, `rag/ingest.py`, `rag/retriever.py`, `rag/cibrc_uses.csv`, `rag/eval/retrieval_qrels.jsonl`, `docs/KNOWLEDGE_BASE.md`.
- **Sources (check licence and download yourself):** NIPHM / DPPQS **AESA-based IPM packages** (Tomato, Potato, Rice, Maize, Chilli, Grapes, and others); **TNAU Agritech Portal** crop-protection pages; ICAR institute publications (ICAR-CPRI potato, ICAR-IIRR rice, ICAR-IIMR maize, ICAR-IIHR vegetables); **CIB&RC "Major uses of pesticides"** (fungicides, bactericides) for registered crop–pest–chemical combinations; Vikaspedia agriculture pages; state agricultural university package-of-practices documents.
- **Ingestion:** PDF text with page numbers (PyMuPDF), HTML main text; clean headers and footers; heading-aware chunks of 300–500 tokens with 15 % overlap; metadata `{chunk_id, doc_id, title, publisher, url, page, section, crops[], canonical_labels[], section_type: symptoms|management|chemical|cultural|general, language}`; embeddings: `gemini-embedding-001` (current) **and** a local multilingual model (for example `intfloat/multilingual-e5-small`) so retrieval works with no key and for Hindi or Marathi questions. Plus a BM25 index.
- **Retrieval:** metadata filter by crop and label first; BM25 + dense fused with reciprocal rank fusion; minimum fused score calibrated on the qrels → otherwise `INSUFFICIENT_EVIDENCE`.
- **Testing:** Recall@3 and MRR on 60+ labelled queries; every chunk has a URL and page; no synthetic document is labelled as an external authority.
- **Done when:** the retrieval metrics are reported and the corpus is documented.

### Phase 7: GenAI orchestration with verification
- **Objective:** Useful, grounded and checkable generation.
- **Files:** `rag/{advisor,citations,safety,gemini_client,case_store}.py`.
- **Changes:** Decision-specific prompts (full assessment / differential / healthy monitoring / out-of-scope). The LLM receives model facts as read-only values and returns `claims[{text, chunk_ids}]`, `actions[{type, text, chunk_ids}]`, `questions[]`. The server drops claims with no valid ids, renders citations from metadata, and runs the chemical guard: each active ingredient named must appear in the cited chunk text; any number with a unit (g/L, ml/L, kg/ha, %) must appear verbatim in cited text, otherwise it is replaced by "follow the product label and your KVK's advice"; attach the CIB&RC registration status for crop × chemical. On Gemini failure: `genai.status = degraded` and the response contains retrieved excerpts only, with no invented synthesis. Follow-up loads the case from SQLite, retrieves for the new question within the case's crop and label, and uses the same validation.
- **Testing:** unit tests with a fake Gemini that returns bad ids, invented chemicals and invented doses, and check that all are removed; groundedness spot-check on 20 cases recorded in `EVALUATION.md`.
- **Done when:** citation validity is 100 % and unsupported chemical/dose mentions are 0 in the evaluation run.

### Phase 8: Frontend integration (CropDoctor only)
- **Objective:** Show the new states honestly, without a redesign.
- **Files:** `frontend/src/api/client.js`, `CropDoctor.jsx`, locale JSONs.
- **Changes:** Render the 7 decisions, the degraded banner, the sources panel with links, the differential-question flow, the coverage list from `/supported`. Replace PlantVillage-style demo samples with field samples and label them as samples.
- **Testing:** React Testing Library tests per decision state with mocked responses; manual run-through.
- **Done when:** each state renders correctly against the real backend.

### Phase 9: End-to-end verification and documentation
- **Objective:** Prove that it works.
- **Changes:** `tests/e2e/` runs the real models on the fixture images (leaf, healthy, person, animal, object, blur, unseen disease) and checks decisions; generate `EVALUATION.md`; update README (remove "98.66 % benchmark" style claims), MODEL_CARD, DATASET_CARD, DEMO script, `documentation/WORKING_OF_THE_PROJECT.md`.
- **Done when:** a fresh clone + documented data + `.env` → one command starts everything; the demo script runs; every number in the docs traces to a report file.

## Test plan summary

| Layer | Cases | Expected behaviour |
|---|---|---|
| Dataset | Missing files, corrupt images, unknown labels, duplicates, cross-split leakage, class map consistency | Inventory flags them; `tests/data` fails on any leakage or an unmapped label |
| Model | Healthy leaf, known disease, unseen disease, person, animal, object, blur, low confidence | `HEALTHY`, `DISEASE_DETECTED`, `OUT_OF_SCOPE`, `NOT_PLANT` ×3, `POOR_QUALITY`, `UNCERTAIN` respectively; measured rates on locked sets |
| Backend | Non-image upload, >10 MB, tiny image, missing weights, model-load error, Gemini timeout or 500, empty retrieval, invalid JSON | 400 / 413 / 400 / 503 at start-up / 503 / `genai.degraded` / `INSUFFICIENT_EVIDENCE` / 422 |
| RAG | Relevance, metadata, citation correctness, missing evidence, conflicting evidence, unsupported recommendation | Recall@3 ≥ target; every citation resolves; "insufficient evidence" stated; conflicts surfaced as conflicts; guard strips unsupported chemical or dose |
| Integration | Upload → gate → model → RAG → Gemini → report → follow-up | Full flow with a stubbed and with a real Gemini (the latter optional, key-gated, never in CI) |

---

# Deliverable 8: Antigravity master implementation prompt

The full prompt is below and also saved as `ANTIGRAVITY_MASTER_PROMPT.md`. Paste it into Antigravity as one message, from the opening heading to the end.

<div id="prompt-slot"></div>

---

## Sources consulted

- Gemini API model list (checked that model ids exist): https://ai.google.dev/gemini-api/docs/models
- NIPHM AESA-based IPM packages, for example Tomato: https://www.niphm.gov.in/IPMPackages/Tomato.pdf and Potato: https://niphm.gov.in/IPMPackages/Potato.pdf
- TNAU Agritech Portal, tomato diseases: https://agritech.tnau.ac.in/crop_protection/tomato_diseases_8.html
- CIB&RC registered fungicide uses (PPQS): https://ppqs.gov.in/sites/default/files/fungicides_31.03.2024.pdf
- PlantDoc dataset: https://github.com/pratikkayal/PlantDoc-Dataset and paper https://arxiv.org/pdf/1911.10317v1.pdf
