# smart_system/legacy (archived, not used by the app)

Moved here in rebuild Phase 5 (see `docs/CHANGELOG_REBUILD.md`). The serving app (`ai_api/main.py`) imports
nothing from this folder; `tests/unit/test_no_legacy_imports.py` checks that.

| module | what it was | why retired |
|---|---|---|
| `ai_api_v3.py` | the previous 1,431-line API (16 routes, `CORS *`, `on_event`) | replaced by `ai_api/main.py` + `ai_api/routes/` |
| `disease_engine.py` | 52-class EfficientNet-B0 wrapper, flip TTA, own preprocessing | replaced by `smart_system/vision/{classifier,pipeline}.py` (one preprocessing, model card, policy) |
| `ensemble_engine.py` | ResNet-50 / EfficientNet-B1 ensemble | kept random heads when weights were missing and still reported "loaded" |
| `plant_doctor/` | quality, CLIP, Grad-CAM, hard-coded calibration (T = 1.5), treatment text | quality and Grad-CAM logic re-implemented in `smart_system/vision/`; treatment text had no sources |
| `gemini_advisor.py`, `farm_ai_assistant.py` | two other Gemini clients (`google.generativeai`) | one client is planned in `smart_system/rag/gemini_client.py` (Phase 7) |
| `crop_engine.py`, `yield_engine.py`, `yield_predictor/`, `recommendations.py`, `risk_analysis.py`, `report.py`, `smart_predict.py`, `evaluation.py`, `config.py`, `logger.py`, `__main__.py` | crop recommendation, yield prediction and the CLI that combined them | scope cut (pre-approved): crop model trained on 2,200 rows of a public dataset needing lab NPK; yield model's own metadata reports test MAPE 286 %; neither was routed in the UI |
| `tests/test_crop_doctor_rag_v3.py` | 8 tests of the old route and the project-written knowledge base | outside `testpaths`; replaced by `tests/integration/test_api_crop_doctor.py` |
| `rag_v1/` (Phase 6) | old `ingest.py`, `retriever.py`, `advisor.py`, the 4 project-written Markdown files (`documents/`) and their index (`index/`) | the documents were written for the project, cite authorities that are not traceable publications and have no URLs; the retriever always returned top-3; the advisor returned templated text as `"success"` when Gemini failed. Replaced by the NIPHM / CIB&RC corpus in `smart_system/rag/` |
