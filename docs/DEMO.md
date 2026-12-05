# Demo script

For a 5–7 minute live demonstration of the Crop Doctor to examiners or reviewers. The point of the demo is that
the system **decides when not to answer**, and that Gemini only explains a decision it did not make. Show the
refusals as well as the diagnoses.

The pre-rebuild script is kept in `docs/legacy/DEMO_v3.md`; its claims were not re-measured.

## Before the demo

1. `start_servers.bat` (or the two commands in the README). Wait for the backend's `Application startup complete`.
2. `python execution/health_check.py --api-url http://127.0.0.1:8000` must report the backend `ok`. The model,
   policy and knowledge-base versions it prints are the ones every response will show.
3. **Gemini quota.** The free tier allows only a small number of requests per model per day. Check that it is not
   used up (the reply's `genai.status` / the banner in the UI says so). To spend no quota during the demo itself,
   run the samples once beforehand while quota is available:

   ```bat
   python execution/probe_api_cases.py --out .tmp/demo_warmup.json --samples
   ```

   Replies are cached by exact prompt for `KV_GENAI_CACHE_DAYS` (30) days. Clicking the same sample in the UI with
   only the pre-filled crop sends the same fields as the probe, so it should be answered from the cache; the
   banner then says the reply is cached. This was verified for repeated probe runs (Phase 7b: second run fully
   cached), **not** by clicking in a browser. Adding growth stage, symptoms or location changes the prompt and
   makes a new call.
4. If the quota is used up anyway, run the demo without explanations: the decision, model probabilities, Grad-CAM
   and retrieved passages still appear, and the banner says why there is no explanation. That is a fair thing to show.

## Click path

All rows below were recorded against the live backend on 2026-12-06 (Phase 10) with
`execution/probe_api_cases.py --samples --case ... --question "How do I manage this in my field?"`
(`reports/demo_2026-12-06_effb0-v3.json`; versions `effb0-v3`, `plant_gate-v1`, `effb0-v3-policy-2026-12-06`,
`kv-eval-v1`, `kb-20261206-69f95316`). Gemini was switched off for this recording (`KV_GENAI=false`, to spend no
quota), so every case shows GenAI "skipped" with the reason. The Phase 9 recording with effb0-v2 is kept in
`reports/demo_2026-12-06.json`. The samples were rebuilt for effb0-v3 with the same selection rule, so five of the
eight images differ from Phase 9 (`samples/field/SOURCES.md`). Latency is the server's own measurement, on CPU, with
Grad-CAM.

| # | in the UI | recorded decision | top-1 (model probability) | evidence passages | server ms |
|---|---|---|---|---|---|
| 1 | sample "Field photo: disease (potato)" | DISEASE_DETECTED | potato__early_blight (0.978) | 3 | 124.1 |
| 2 | sample "Field photo: healthy leaf (apple)" | HEALTHY | apple__healthy (0.886) | 3 | 119.5 |
| 3 | sample "Field photo: uncertain (potato)" | UNCERTAIN, below_selective_threshold | potato__late_blight (0.738) | 3 | 117.9 |
| 4 | sample "Field photo: uncertain (pepper bell)" (PlantDoc label: a pepper disease) | UNCERTAIN, crop_conflict | pepper_bell__healthy (0.731, restricted to pepper) | 3 | 97.3 |
| 5 | sample "Field photo: out of scope (apple)" | OUT_OF_SCOPE, ood_energy_below_threshold | – | 0 | 104.2 |
| 6 | sample "Blurred photo (potato)" | POOR_QUALITY, blurry | – | 0 | 7.8 |
| 7 | sample "Not a plant" (person, COCO) | NOT_PLANT, plant_gate_below_threshold | – | 0 | 72.6 |
| 8 | upload `tests/fixtures/images/healthy_leaf_lab.jpg`, crop **rice** | OUT_OF_SCOPE, stated_crop_not_supported:rice | – | 0 | 112.5 |

Not in the table: sample "Field photo: disease (apple)" (DISEASE_DETECTED, apple__apple_scab 0.923) and a lab photo of
tomato early blight with symptoms typed in. That one is now UNCERTAIN (tomato__early_blight 0.769, below the 0.845
threshold), where effb0-v2 answered DISEASE_DETECTED (0.970). Its passages are about Septoria leaf spot and target
spot, the look-alikes to tell apart. Both are in the report file.

**The samples were picked to show each decision** (`execution/build_field_samples.py` records the decision for
each), so they are illustrations. They say nothing about how often the model is right; that is in EVALUATION.md.

What to point at, case by case:

1. **Disease (1).** Decision panel; "model probability" with the measured answer rate and accuracy for field photos
   (from `/supported`); Grad-CAM; the three passages with document, page and link. With Gemini: every statement has
   a citation marker; chemicals appear only if they are in the cited passage, with the CIB&RC note.
2. **Healthy (2).** Same layout; no treatment, no chemicals.
3. **Uncertain (3, 4).** The model's top guesses are shown as guesses, with passages that help tell the candidates
   apart (and, with Gemini, questions for the farmer and no chemicals). In (4) the farmer said "pepper"; the model is restricted to pepper classes and
   its best pepper class is "healthy" at 0.731, but the system still refuses to diagnose because the full model
   preferred another crop. Point out that a high probability alone does not produce an answer.
4. **Refusals (5–8).** No diagnosis, no evidence lookup, no Gemini call: the page says what to do instead (retake the
   photo, photograph one leaf, the crop is not covered). For (8) the leaf is a real tomato leaf; the farmer's stated
   crop decides, and rice is not covered.
5. **Follow-up.** On case 1 ask "How do I manage this in my field?". The answer uses the case's stored decision,
   never what the browser sends; a new retrieval is run within the case's crop and disease. Without quota the answer
   is empty and the banner says so (recorded with Gemini off: GenAI skipped, 3 passages retrieved). Since Phase 10 the
   server puts the stored diagnosis in front of the question when it searches, so a question that names no disease,
   or one asked in Hindi, still finds the disease's passages (KNOWLEDGE_BASE.md, Retrieval).
6. **Versions.** The health badge at the top shows classifier and knowledge-base version; open "How this result was
   produced" → "3. Validation and versions" for all of them, the GenAI status and the validation report.

## Questions examiners are likely to ask

| question | answer, with where it is measured |
|---|---|
| How accurate is it? | Lab and field are very different; give both from the README table. Field photos are answered 0.414 of the time by the served model (0.313 by effb0-v2). |
| Why not just ask Gemini to look at the photo? | Gemini never sees a decision field it can change; the image model decides and Gemini explains from cited passages. Validation report: EVALUATION.md §8 (citation validity, dropped items, blocked chemicals). |
| What if the disease is not in the training set? | Energy-score OOD check; open-set experiment in EVALUATION.md §5: some unseen diseases are flagged, one look-alike (maize gray leaf spot) is not. On real photos of unseen diseases and pests (EVALUATION.md §6b) the served model wrongly answers 0.200 of them, mostly whitefly and leaf-miner tomato leaves called healthy. |
| Why does a photo of a person not get a disease? | Plant gate (CLIP embedding + logistic regression), rejection rates in EVALUATION.md. |
| Why did the dog or the document come back as "poor quality"? | With effb0-v2 they did: the quality check runs first. Since Phase 10, a photo that fails only for darkness or brightness is also checked by the plant gate, and is NOT_PLANT if the gate scores it very low (EVALUATION.md §6). Other quality failures still stop at the quality check. |
| Where do doses come from? | Only from the cited passage, verbatim, and only up to 50 g or ml per litre; otherwise "follow the product label and your local KVK / agriculture officer". |
| Is it production-ready? | No. Research prototype: 14 crops, field accuracy as measured, Hindi text not reviewed by a native speaker. |

## If something goes wrong live

- `/health` 503: a model or the knowledge base did not load; the error is in the body. Restart after fixing.
- Every case "degraded" with "daily quota": expected on the free tier; continue without explanations.
- The frontend says it "Could not reach the Crop Doctor server": check `REACT_APP_API_BASE` and that port 8000 is up.
