# Working of the project: KisanVision Crop Doctor

KisanVision Crop Doctor is a **research prototype**. A farmer uploads a photo of one leaf. The system tells them one of three things:

- whether it can say anything about the leaf;
- if it can, which disease (or "healthy") an image model sees;
- what Indian extension documents say about that disease.

Google Gemini may explain the result in plain language, but only from those documents, and the server checks the explanation before showing it. When the image model gives no answer, Gemini may also look at the photo itself and give a clearly labelled **AI second opinion** (section 6).

This document explains how a request is handled, step by step. Diagrams are in `docs/ARCHITECTURE.md`. Every measured figure quoted here comes from the generated `docs/EVALUATION.md` (2026-12-06 generation), which also says which report file each figure was read from. The pre-rebuild version of this document, which described crop recommendation and yield prediction, was deleted on 2026-12-06 (in git history, commit f26a073).

## 1. What the user gives and gets

**Input.** One image, either uploaded or chosen from the demo samples. Four optional fields:

- crop;
- growth stage;
- symptoms in the farmer's words;
- location.

The interface is available in English and Hindi.

**Output.** Every response contains:

- **one of seven decisions** (section 4), with the reasons;
- **the model's top three classes and their probabilities**, shown as "model probability" and not as certainty;
- **a Grad-CAM heat map** showing where the model looked;
- **the extension passages found**, with document, page and link;
- **an explanation from Gemini, if there is one**, plus a status saying whether one was produced: ok, cached, skipped or degraded, with the reason;
- **an AI second opinion**, only for `UNCERTAIN`, `OUT_OF_SCOPE` and `NOT_PLANT`, with its own status;
- **the version of every component used.**

The farmer can then ask follow-up questions about the same case.

**What the Crop Doctor page shows, in order:**

1. the decision. For `UNCERTAIN` the model's top class is shown as a **best guess** with a low-confidence note; when the photo is unlike the training photos, the note says it may well be wrong; for `OUT_OF_SCOPE` it is shown as the closest known disease with the same note. A button switches the photo to the Grad-CAM heat map;
2. the AI second opinion, when there is one;
3. the advice from the extension guides, with numbered sources and a safety note. For an `UNCERTAIN` photo that has a second opinion, this advice starts collapsed, because it is about the model's candidates, which the photo may not show;
4. **Technical details** (collapsed): the probabilities, plant-check and similarity scores, the measured answer rate and accuracy, how many Gemini statements were kept after checking, what the tool cannot do, and the versions and statuses as JSON;
5. follow-up questions, for the decisions that search the knowledge base.

## 2. Checking the upload

The backend (FastAPI, `ai_api/`) handles the upload first:

1. It reads the file with Pillow, whatever the file extension says.
2. It applies the camera's EXIF rotation.
3. It refuses:
   - anything that is not an image (`INVALID_FILE`);
   - files over 10 MB (HTTP 413);
   - images with more than 40 megapixels;
   - images whose shorter side is below 150 px (`POOR_QUALITY`).

The 150 px limit comes from the decision policy file, not from the code. It was chosen because about 4 % of real field training photos are smaller than 224 px, and the model resizes every image anyway.

## 3. The image pipeline

The steps run in a fixed order (`smart_system/vision/`). Each step can stop the request.

1. **Quality** (`quality.py`). The photo is shrunk to a copy whose longer side is 512 px. On that copy the system measures:
   - sharpness, as the variance of the Laplacian;
   - mean brightness;
   - the fraction of very dark and very bright pixels.

   The limits were set from the spread of these values on real lab and field training photos. A blurred, dark or washed-out photo stops here as `POOR_QUALITY`, with a hint on how to retake it. One exception was added in Phase 10. If a photo fails only for darkness or over-exposure, the plant gate (step 2) is asked as well. If the gate gives it a very low plant probability, the result is `NOT_PLANT`, because a dark photo of a dog should not be told to retake the photo in daylight.
2. **Plant gate** (`plant_gate.py`). A frozen CLIP ViT-B/32 model turns the photo into an embedding. A logistic regression trained on that embedding gives the probability that the photo is a leaf close-up. Its positives are leaf photos from the training splits plus COCO photos of potted plants and broccoli. Its negatives are other COCO photos and synthetic green images. Below the threshold the result is `NOT_PLANT`.
3. **Classifier** (`classifier.py`). An EfficientNet-B0 trained in this project (run `effb0-v3`, served since Phase 10; the earlier `effb0-v2` is kept for comparison) gives probabilities over 38 classes covering 14 crops. Before use, the loader checks:
   - the model card;
   - the list of classes;
   - the preprocessing settings;
   - the weights' sha256.

   If any check fails, the backend will not serve. There is no fallback model.
4. **Out-of-distribution check** (`ood.py`). The energy score of the classifier's raw outputs measures how much the photo looks like the training data. Below the threshold the photo is a leaf that looks unlike the training photos (another background, light, distance, or a problem the model has not learned). Since policy `effb0-v3-policy-2026-12-06b` the result is then `UNCERTAIN` with the best guess and the note that it may well be wrong, never a diagnosis; before, it was `OUT_OF_SCOPE`, which told about 1 in 20 field photos of supported crops that their crop was not covered.
5. **Crop consistency.**
   - If the farmer names a crop the model does not cover (for example rice), the result is `OUT_OF_SCOPE`.
   - If the farmer names a covered crop but the model sees another one, the probabilities are restricted to the stated crop's classes and the result is `UNCERTAIN`.
6. **Selective answer** (`decision.py`). If the top probability is below the threshold, the result is `UNCERTAIN`. Otherwise it is `HEALTHY` or `DISEASE_DETECTED`.

All thresholds are stored in `policy.json` (version `effb0-v3-policy-2026-12-06`). They were chosen by `disease_model/scripts/select_thresholds.py` on validation and calibration data. Each one had to meet its target on lab photos and on field photos separately. The first attempt pooled lab and field photos to choose the thresholds, and those thresholds failed on field photos.

## 4. The seven decisions

| decision | what the farmer is told |
|---|---|
| `INVALID_FILE` | the file is not a readable image |
| `POOR_QUALITY` | retake the photo: closer, in focus, in daylight |
| `NOT_PLANT` | photograph a single leaf |
| `OUT_OF_SCOPE` | the crop named is not covered; consult the local KVK or agriculture officer |
| `UNCERTAIN` | the model's best guesses, shown as guesses, and passages that help tell them apart; no treatment |
| `HEALTHY` | no disease seen; monitoring advice from the documents |
| `DISEASE_DETECTED` | the disease, its description and management from the documents |

Only `HEALTHY`, `DISEASE_DETECTED` and `UNCERTAIN` look up evidence and may call Gemini.

## 5. Finding evidence

The knowledge base (`smart_system/rag/`, version `kb-20261206-69f95316`) holds 1,694 passages from 22 documents: 13 AESA-based IPM packages published by NIPHM, and 9 US university and CABI fact sheets added in Phase 10 for diseases NIPHM does not describe (apple cedar rust, grape esca, maize gray leaf spot, peach bacterial spot, strawberry leaf scorch, tomato leaf mold, tomato target spot) and for blueberry. Product names and doses in the non-Indian sheets are not Indian recommendations; every chemical in an answer is labelled with its CIB&RC registration status. Grape (Isariopsis) leaf blight still has no document.

- `fetch_sources.py` downloads the documents and records each file's sha256.
- `ingest.py` splits them into passages, keeping section titles and page numbers.
- Each disease class is mapped to the sections that discuss it.

For a request, the retriever:

1. builds a query from the decision, the class names and the farmer's symptoms;
2. searches only within the stated crop and the predicted class or classes;
3. combines a keyword search (BM25) with a multilingual sentence-embedding search (multilingual-e5-small, in FAISS) by reciprocal rank fusion;
4. keeps up to three passages.

If no passage scores above the threshold, the response says `INSUFFICIENT_EVIDENCE` and nothing is invented. Eight disease classes and blueberry have no source document yet (`docs/KNOWLEDGE_BASE.md`).

## 6. Gemini's part, and the checks on it

Gemini is optional. Without a key, or with `KV_GENAI=false`, every response says `genai.status = "skipped"` and shows only the decision and the passages.

When Gemini is used (`advisor.py`, `gemini_client.py`):

- **Prompt.** The prompt contains fixed rules, the decision facts as read-only data, the farmer's own text fenced off as data, and the retrieved passages.
- **Output.** The output must match a JSON schema that has no field for a decision, label or probability. The server attaches the real facts itself.
- **Citations** (`citations.py`). Each statement must cite passages retrieved for this request. Uncited statements are dropped, and so are statements citing passages that were not retrieved.
- **Safety** (`safety.py`).
  - A chemical name must appear in a passage the statement cites, or the statement is dropped.
  - A dose must appear there word for word, or it is replaced with "follow the product label and your local KVK / agriculture officer".
  - Doses above 50 g or ml per litre are withheld even when quoted.
  - Chemicals are annotated with their CIB&RC registration status.
  - No chemicals are given for `UNCERTAIN` or `HEALTHY`.
- **Quota.** The free tier allows few requests per day.
  - Replies are cached by exact prompt (`genai_cache.py`), so a repeated request uses no quota.
  - A daily-quota error blocks that model until the quota resets, and the next model in `GEMINI_FALLBACK_MODELS` is tried.
  - When every model is blocked, no call is made and the response says why.

**Follow-up questions** (`POST /cases/{id}/messages`):

- use the decision stored with the case, never one sent by the browser;
- run a new retrieval within the case's crop and classes;
- pass through the same checks.

Cases and messages are stored in SQLite (`case_store.py`). Images are not stored.

**AI second opinion** (`second_opinion.py`, added after Phase 10):

- **When.** Only when the image model gives no answer: `UNCERTAIN`, `OUT_OF_SCOPE` or `NOT_PLANT`. Never for a diagnosis, a healthy leaf or a photo that failed the file or quality checks.
- **What Gemini gets.** The photo, shrunk to 1024 px on its longer side and sent as JPEG, plus the farmer's crop and symptoms as data. It does not get the passages, because the photo may show a disease outside the knowledge base.
- **What it returns.** A fixed JSON schema: whether it sees a plant leaf, crop, condition, confidence (low / medium / high), visible signs, other possibilities and next steps.
- **Checks.** Every sentence that names a CIB&RC chemical, a formulation or a dose is removed (`check_free_text`), so the next steps are cultural only. Empty items such as "none" are dropped.
- **What it cannot do.** It is shown beside the decision and labelled as Gemini's. It never changes the decision, and the follow-up questions still use the stored decision.
- **Cost.** One extra Gemini call per unanswered photo, cached by the image's sha256. `KV_SECOND_OPINION=false` switches it off; without Gemini the status is `skipped` and nothing is shown.

## 7. How the model was built

1. **Data.**
   - PlantVillage: lab photos, 38 classes.
   - PlantDoc: field photos; its official test split is kept as the locked field test.
   - COCO val2017: non-plant photos for the gate and the out-of-distribution tests.

   Files were inventoried, mapped to one taxonomy and de-duplicated with perceptual hashes. They were then split by group so that near-copies never cross splits (`docs/DATASET_CARD.md`).
2. **Training.**
   - EfficientNet-B0 from ImageNet weights, on a laptop RTX 3050.
   - Mixed precision; each image is sampled with weight 1/sqrt(size of its class).
   - Early stopping on validation macro F1, patience 5 (`disease_model/scripts/train.py`, `configs/train_effb0.yaml`). That was effb0-v2.
   - effb0-v3 (Phase 10, `configs/train_effb0_v3.yaml`) changes three things to help with field photos. Field photos are only 1,811 of the 39,824 training rows, so they are drawn as 30 % of every batch. The crops and random erasing are stronger. The checkpoint is chosen by the mean of the lab and field validation macro F1, so the field photos count as much as the lab photos.
3. **Calibration.** Temperature scaling was tried for both models. A single temperature could not fix both lab and field calibration, so none was applied (T = 1). The comparison is in `EVALUATION.md` §2.
4. **Gate and thresholds.** `fit_plant_gate.py`, then `select_thresholds.py` (section 3).

## 8. What was measured

From `docs/EVALUATION.md` (the README has the summary table):

- **Classifier, no rejection** (accuracy):

  | test set | effb0-v3 (served) | effb0-v2 | pre-rebuild model |
  |---|---|---|---|
  | lab test | 0.994 | 0.997 | 0.993 |
  | field test | 0.705 | 0.617 | 0.154 |

  The pre-rebuild model's lab figure is optimistic, because its training data included PlantVillage.
- **With the decision policy** (effb0-v3; effb0-v2 in brackets).
  - Lab test: 0.884 (0.950) of photos answered, with accuracy 0.999 (0.999) on the answered ones.
  - Field test: 0.414 (0.313) answered, with accuracy 0.894 (0.845).
  - 0.963 (0.936) of non-plant photos are stopped as `NOT_PLANT`.
  - Photos of diseases and pests the model was not trained on, on crops it covers: 0.200 (0.069) wrongly get an answer. Most are greenhouse tomato leaves with whitefly or leaf miner damage called healthy. This is the price of the field-photo gain, and it is why effb0-v2 is kept.
- **Retrieval** (test queries, served method, knowledge base `kb-20261206-69f95316`). Recall@3 0.641, Hit@3 0.931.
- **Gemini, live runs.** Citation validity 0.980 over 98 statements. One statement was dropped for naming a chemical that is not in its cited passage. One implausible dose was withheld.
- **End-to-end** (real models and API, Gemini off). 8 of the 12 blueprint cases gave the expected decision with effb0-v3 (6 with effb0-v2). The failures are listed in `EVALUATION.md` §9 and were not adjusted away.

## 9. Limits

- 14 crops and 38 classes only. No rice, wheat, cotton or sugarcane.
- Most field photos are still answered `UNCERTAIN` (0.458 of the field test with effb0-v3), and the accuracy figures above are the measured ones.
- Pest damage that is not one of the 38 classes (whitefly, leaf miner) is often called healthy (`EVALUATION.md` §6b).
- The plant gate learned "leaf close-up". Other plant photos are usually `NOT_PLANT`.
- A disease the model has not seen can look like one it knows and get a confident wrong label (maize gray leaf spot in the open-set experiment, `EVALUATION.md` §5).
- Free-tier Gemini quota is small. Explanations and second opinions can be unavailable for a day.
- The AI second opinion is not checked against documents. On 50 photos of problems the model does not know, it named the crop for 43 and the condition for 20; whitefly damage was mostly called healthy, often with "high" confidence. With the app's 30 s timeout only 25 of 50 got an answer on the first try (README, Limitations; `reports/second_opinion_eval_2026-12-06.json`).
- The Hindi interface text was machine-written and has not been reviewed by a native speaker.
- This is not a substitute for a field visit by an agronomist. Product labels and local agriculture officers take precedence.
