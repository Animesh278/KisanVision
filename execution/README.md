# Execution Scripts (Layer 3: Doing the work)

This directory contains deterministic Python scripts that perform concrete operations for Kisan Vision.

## Principles of Layer 3 Scripts

1. **Deterministic & Reliable**: No guesswork or probabilistic behavior. Given the same inputs, the script should produce predictable outputs or fail with informative error messages.
2. **Environment & Secrets**: Load credentials and settings from `.env` using `python-dotenv`.
3. **Transient Data**: Intermediate outputs, logs, and artifacts are saved to `.tmp/`.
4. **Standalone & Executable**: Each script should be runnable from the CLI with clean `--help` documentation and standard exit codes (0 for success, non-zero for failure).
5. **No Manual Work**: Complex logic is encapsulated here so the AI agent (Layer 2) only orchestrates calls.

## Available Scripts

- [`health_check.py`](file:///c:/Users/user/Desktop/Kisan%20Vision/execution/health_check.py): Verifies dependencies, ML model weights, environment variables, and port availability.
- [`manage_services.py`](file:///c:/Users/user/Desktop/Kisan%20Vision/execution/manage_services.py): Helper script to check or run backend API and frontend services.
- [`test_inference.py`](file:///c:/Users/user/Desktop/Kisan%20Vision/execution/test_inference.py): Validates predictions across disease, crop, and yield models with sample inputs.
- [`probe_api_cases.py`](file:///c:/Users/user/Desktop/Kisan%20Vision/execution/probe_api_cases.py): Posts real images (plus optional context and one follow-up question) to a running Crop Doctor backend and records decision, retrieval status and cited chunk ids as JSON, all taken from the HTTP responses. `--samples` probes every API sample; `--save-raw DIR` stores the full response bodies (used for the frontend's recorded-response tests in `frontend/src/__fixtures__/api`).
- [`build_field_samples.py`](file:///c:/Users/user/Desktop/Kisan%20Vision/execution/build_field_samples.py): Builds the Crop Doctor demo samples (`--profile samples --out samples/field --url-prefix /samples/field`) and the e2e fixtures (`--profile fixtures --out tests/fixtures/images`) from PlantDoc and COCO images with recorded sources and licences, and records the pipeline's decision for each saved file. Needs `KV_DATA_ROOT`. In Git Bash set `MSYS_NO_PATHCONV=1`, or `/samples/field` is rewritten into a Windows path (the script refuses such a prefix).
- [`aggregate_genai_validation.py`](aggregate_genai_validation.py): Sums the server's GenAI validation reports (items returned / with valid citations / kept, dropped by reason, blocked chemicals and doses) over live `probe_api_cases.py` outputs into `disease_model/reports/genai-validation/genai_validation.{json,md}`. Cached replies are skipped so a repeated run is not counted twice. Uses no Gemini quota.
- [`generate_evaluation.py`](generate_evaluation.py): Writes `docs/EVALUATION.md`, `docs/MODEL_CARD.md` and the README results block from the report files only (no number is typed by hand). `--check` exits non-zero if any of them is out of date.
- [`serve_frontend_build.py`](serve_frontend_build.py): Serves the production build (`frontend/build`) on `127.0.0.1:<port>` with single-page-app fallback, for local browser checks only (`python execution/serve_frontend_build.py --port 3000`). Run `npm run build` in `frontend/` first.
- [`browser_check.py`](browser_check.py): Drives the built frontend in headless Microsoft Edge through Playwright against a running backend. It screenshots every page at 1366 px and 390 px, runs every Crop Doctor sample plus `--upload "<image>|<crop>|<name>"` cases, and records the decision shown, the GenAI banner, the number of sources, console errors and horizontal overflow into `<out>/browser_check.json`. Playwright is not a project dependency: install it in a separate venv (`pip install playwright`). It uses the installed Edge, so no browser download is needed.
