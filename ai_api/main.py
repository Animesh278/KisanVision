"""
KisanVision Crop Doctor API (research prototype), rebuild Phases 5-7.

  uvicorn ai_api.main:app --host 127.0.0.1 --port 8000      (ai_api.api:app is a shim to this)

The lifespan loads the vision pipeline (classifier + model card, policy.json, plant gate) for KV_RUN_ID, the case
store, the knowledge-base retriever (smart_system/rag/kb) and, if a key is set, the Gemini client. A missing or inconsistent artifact is recorded, not hidden: /api/v1/health answers 503 with the
error and the Crop Doctor routes answer 503. There is no fallback model.
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Callable

from fastapi import FastAPI, Request
from fastapi.exceptions import HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from ai_api.deps import AppState, log_event
from ai_api.routes import crop_doctor, health
from ai_api.settings import Settings, get_settings

API_VERSION = "1.0.0-rebuild"


def default_pipeline_factory(settings: Settings):
    from smart_system.vision.pipeline import VisionPipeline
    return VisionPipeline(settings.run_dir, registry=settings.kv_model_dir, device=settings.kv_device)


def default_retriever_factory(settings: Settings):
    from smart_system.rag.retriever import Retriever
    return Retriever.load(settings.kv_kb_dir)


def default_genai_factory(settings: Settings):
    """GeminiClient when a key is set and KV_GENAI is on, else None. GenAI is optional: the app is ready without it."""
    if not (settings.kv_genai and settings.genai_key_present):
        return None
    from smart_system.rag.gemini_client import GeminiClient
    from smart_system.rag.genai_cache import GenAICache
    return GeminiClient(settings.gemini_api_key.get_secret_value(), model=settings.gemini_model,
                        fallback_models=settings.fallback_models, timeout_s=settings.gemini_timeout_s,
                        cache=GenAICache(settings.kv_genai_cache, settings.kv_genai_cache_days))


def _setup_logging():
    log = logging.getLogger("kisanvision")
    if not log.handlers:
        h = logging.StreamHandler()
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
        log.addHandler(h)
        log.setLevel(logging.INFO)
        log.propagate = False


def create_app(settings: Settings | None = None, pipeline_factory: Callable | None = None,
               case_store_factory: Callable | None = None, retriever_factory: Callable | None = None,
               genai_factory: Callable | None = None) -> FastAPI:
    settings = settings or get_settings()
    _setup_logging()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        st = AppState(settings=settings)
        try:
            st.pipeline = (pipeline_factory or default_pipeline_factory)(settings)
        except Exception as e:                      # recorded and surfaced by /health; never swallowed silently
            st.errors.append(f"pipeline: {type(e).__name__}: {e}")
        try:
            if case_store_factory:
                st.case_store = case_store_factory(settings)
            else:
                from smart_system.rag.case_store import CaseStore
                st.case_store = CaseStore(settings.kv_case_db)
        except Exception as e:
            st.errors.append(f"case_store: {type(e).__name__}: {e}")
        try:
            st.retriever = (retriever_factory or default_retriever_factory)(settings)
        except Exception as e:                      # optional KB (KV_REQUIRE_KB=false): reported, not fatal
            (st.errors if settings.kv_require_kb else st.warnings).append(
                f"knowledge_base: {type(e).__name__}: {e}")
        try:
            st.genai = (genai_factory or default_genai_factory)(settings)
        except Exception as e:                      # GenAI is optional: log it, answer with genai.status "skipped"
            st.genai = None
            log_event("genai_unavailable", error=type(e).__name__)
        app.state.kv = st
        log_event("startup", ready=st.ready, errors=st.errors, warnings=st.warnings, run_id=settings.kv_run_id,
                  index=getattr(st.retriever, "version", None),
                  versions=getattr(st.pipeline, "versions", None), genai_key_present=settings.genai_key_present,
                  genai_model=getattr(st.genai, "model", None),
                  genai_fallback_models=getattr(st.genai, "models", [None])[1:])
        yield
        if st.case_store is not None:
            st.case_store.close()

    app = FastAPI(title="KisanVision Crop Doctor API (research prototype)", version=API_VERSION, lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=settings.origins, allow_credentials=False,
                       allow_methods=["GET", "POST"], allow_headers=["Content-Type"])

    @app.middleware("http")
    async def limit_body(request: Request, call_next):
        # reject oversized uploads before the multipart body is parsed (1 MB slack for form fields)
        cl = request.headers.get("content-length")
        if cl and cl.isdigit() and int(cl) > settings.max_upload_bytes + (1 << 20):
            return JSONResponse({"error": "file_too_large",
                                 "message": f"The file is larger than {settings.max_upload_mb:g} MB."}, status_code=413)
        return await call_next(request)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        # our errors carry an ErrorResponse dict; return it as the body (not wrapped in {"detail": ...})
        body = exc.detail if isinstance(exc.detail, dict) else {"error": "http_error", "message": str(exc.detail)}
        return JSONResponse(body, status_code=exc.status_code, headers=getattr(exc, "headers", None))

    app.include_router(health.router)
    app.include_router(crop_doctor.router)
    if settings.kv_samples_dir.is_dir():
        app.mount("/samples", StaticFiles(directory=settings.kv_samples_dir), name="samples")

    frontend_build = Path(__file__).resolve().parents[1] / "frontend" / "build"
    if (frontend_build / "index.html").is_file():
        static_dir = frontend_build / "static"
        if static_dir.is_dir():
            app.mount("/static", StaticFiles(directory=static_dir), name="frontend-static")

        @app.get("/{full_path:path}", include_in_schema=False)
        async def serve_spa(full_path: str):
            if full_path.startswith("api/"):
                raise HTTPException(status_code=404, detail={"error": "not_found", "message": "API route not found."})
            candidate = (frontend_build / full_path).resolve()
            if full_path and candidate.is_file() and frontend_build.resolve() in candidate.parents:
                return FileResponse(candidate)
            return FileResponse(frontend_build / "index.html")

    return app


app = create_app()
