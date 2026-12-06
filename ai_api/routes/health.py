"""GET /api/v1/health: 200 when every required artifact is loaded, otherwise 503 with the load errors."""
from __future__ import annotations

import time

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ai_api.schemas import HealthResponse, ModelVersions

router = APIRouter(prefix="/api/v1", tags=["health"])


@router.get("/health", response_model=HealthResponse, responses={503: {"model": HealthResponse}})
async def health(request: Request):
    st = request.app.state.kv
    versions, device = None, None
    if st.pipeline is not None:
        v = st.pipeline.versions
        versions = ModelVersions(classifier=v["model"], gate=v["gate"], policy=v["policy"],
                                 preprocessing=v["preprocessing"], index=getattr(st.retriever, "version", None))
        device = str(getattr(getattr(st.pipeline, "clf", None), "device", None) or "") or None
    body = HealthResponse(status="ok" if st.ready else "unavailable", errors=list(st.errors), warnings=list(st.warnings), model_versions=versions,
                          device=device, genai_key_present=st.settings.genai_key_present,
                          genai_model=getattr(st.genai, "model", None),
                          genai_fallback_models=list(getattr(st.genai, "models", [None])[1:]),
                          case_store=st.case_store is not None, knowledge_base=st.retriever is not None, uptime_s=round(time.time() - st.started, 1))
    return JSONResponse(body.model_dump(mode="json"), status_code=200 if st.ready else 503)
