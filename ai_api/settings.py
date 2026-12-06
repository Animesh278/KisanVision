"""
Runtime settings (rebuild Phase 5). Read from the environment, then `.env` and `ai_api/.env` (later file wins).
Secrets are SecretStr: they never appear in repr(), logs or responses; only their presence is reported.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(REPO_ROOT / ".env", REPO_ROOT / "ai_api" / ".env"),
                                      env_file_encoding="utf-8", extra="ignore")

    kv_data_root: Path | None = None                                   # raw datasets (training only)
    kv_model_dir: Path = REPO_ROOT / "disease_model" / "models" / "registry"
    kv_run_id: str = "effb0-v3"                                        # registry/<run_id>/{model_card,policy}.json
    kv_device: str | None = None                                       # None = cuda if available, else cpu
    kv_case_db: Path = REPO_ROOT / ".tmp" / "cases.sqlite3"
    kv_gradcam: bool = True
    kv_samples_dir: Path = REPO_ROOT / "samples"
    kv_reports_dir: Path = REPO_ROOT / "disease_model" / "reports"      # reports/<run_id>/rejection.json
    kv_kb_dir: Path = REPO_ROOT / "smart_system" / "rag" / "kb"            # built by smart_system.rag.ingest

    gemini_api_key: SecretStr | None = None
    gemini_model: str = "gemini-3.6-flash"     # Stable; chosen over 3.8 on measured latency (gemini_client.py)
    gemini_timeout_s: float = 30.0             # per call; see gemini_client.py for the retry rule
    kv_genai: bool = True                      # False: never call Gemini even with a key (genai.status "skipped")
    # AI second opinion: Gemini looks at the photo when the trained model gives no answer (UNCERTAIN, OUT_OF_SCOPE,
    # NOT_PLANT). One extra Gemini call per such photo, cached by image hash. Needs kv_genai and a key.
    kv_second_opinion: bool = True
    # Quota saving (free tier: 20 generate requests per day per model). Comma-separated model ids tried in order when
    # the previous model's daily quota is used up; each model has its own free quota. "" = no fall-over.
    # 3.7-flash verified live 2026-12-05 (CHANGELOG Phase 7); 3.5-flash and 3.5-flash-lite added 2026-12-06 after
    # both 3.6 and 3.7 hit their daily quota (3.5-flash-lite answered 4 second-opinion calls live, 1.3-2.5 s each)
    gemini_fallback_models: str = "gemini-3.7-flash,gemini-3.5-flash,gemini-3.5-flash-lite"
    kv_genai_cache: Path = REPO_ROOT / ".tmp" / "genai_cache.sqlite3"   # reply cache + quota cooldowns
    kv_genai_cache_days: float = 30.0          # reuse a stored reply to the same prompt for this long; <= 0: no cache

    # False: the API is ready without the knowledge base (diagnosis works; evidence lookup reports "not_run"). For
    # hosts that cannot get the KB (Render: sources unreachable, passages not redistributable). Default: required.
    kv_require_kb: bool = True

    allowed_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    max_upload_mb: float = 10.0

    @property
    def origins(self) -> list[str]:
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()]

    @property
    def max_upload_bytes(self) -> int:
        return int(self.max_upload_mb * 1024 * 1024)

    @property
    def run_dir(self) -> Path:
        return self.kv_model_dir / self.kv_run_id

    @property
    def fallback_models(self) -> list[str]:
        return [m.strip() for m in self.gemini_fallback_models.split(",") if m.strip()]

    @property
    def genai_key_present(self) -> bool:
        return bool(self.gemini_api_key and self.gemini_api_key.get_secret_value().strip())


@lru_cache
def get_settings() -> Settings:
    return Settings()
