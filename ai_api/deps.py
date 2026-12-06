"""
Application singletons (rebuild Phase 5). Created once in the lifespan (ai_api.main) and stored on app.state.kv.
If an artifact fails to load the app still starts, records the error, answers /api/v1/health with 503 and
every Crop Doctor route with 503: it never falls back to another model.
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field

from fastapi import HTTPException, Request

from ai_api.settings import Settings

log = logging.getLogger("kisanvision.api")


def log_event(event: str, **fields):
    """One JSON line per event. Callers pass ids, decisions and timings only: never secrets, never image bytes."""
    log.info(json.dumps({"event": event, **fields}, default=str))


@dataclass
class AppState:
    settings: Settings
    pipeline: object | None = None          # smart_system.vision.pipeline.VisionPipeline (or a test stub)
    case_store: object | None = None        # smart_system.rag.case_store.CaseStore
    retriever: object | None = None         # smart_system.rag.retriever.Retriever (or a test stub)
    genai: object | None = None             # smart_system.rag.gemini_client.GeminiClient; None = no GenAI (optional)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)   # problems that do not stop the service (optional KB)
    started: float = field(default_factory=time.time)

    @property
    def ready(self) -> bool:
        kb_ok = self.retriever is not None or not self.settings.kv_require_kb
        return self.pipeline is not None and self.case_store is not None and kb_ok and not self.errors


def get_state(request: Request) -> AppState:
    return request.app.state.kv


def require_ready(request: Request) -> AppState:
    st = get_state(request)
    if not st.ready:
        raise HTTPException(503, detail={"error": "service_unavailable",
                                         "message": "Model artifacts are not loaded; see /api/v1/health."})
    return st


# ---------------------------------------------------------------- labels
def split_label(label: str) -> tuple[str, str]:
    crop, _, cond = label.partition("__")
    return crop, cond


def display_name(label: str) -> str:
    crop, cond = split_label(label)
    pretty = lambda s: s.replace("_", " ").strip().capitalize()   # noqa: E731
    return f"{pretty(crop)}: {pretty(cond)}"


CROP_ALIASES = {"corn": "maize", "bell_pepper": "pepper_bell", "pepper": "pepper_bell", "capsicum": "pepper_bell",
                "shimla_mirch": "pepper_bell", "makka": "maize", "tamatar": "tomato", "aloo": "potato"}


def normalise_crop(crop: str | None) -> str | None:
    """Farmer-stated crop -> canonical crop id ('Bell pepper' -> 'pepper_bell'). Unknown crops pass through, so
    the decision policy can answer OUT_OF_SCOPE for them."""
    if crop is None or not crop.strip():
        return None
    c = "_".join(crop.strip().lower().replace("-", " ").split())
    return CROP_ALIASES.get(c, c)
