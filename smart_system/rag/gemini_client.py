"""
The one Gemini client of the app (rebuild Phase 7), on the `google-genai` SDK.

  client = GeminiClient(api_key, model="gemini-3.6-flash", fallback_models=["gemini-3.7-flash"], cache=GenAICache(p))
  out, meta = client.generate(system, prompt, schema=Assessment)     # schema-validated Pydantic object

- Model id from settings (`GEMINI_MODEL`). Checked against Google's model list and docs on 2026-12-05: gemini-3.6-flash
  and gemini-3.8-flash are both marked "Stable" with no shutdown date announced (gemini-2.5-flash was shut down on
  2026-12-01). Default gemini-3.6-flash: on this project's key the same assessment prompt took 5.2 / 6.4 s on 3.6
  against 27.7 / 40.4 / 45.1 s on 3.8 (thinking level LOW; MINIMAL is rejected with HTTP 400), see
  docs/CHANGELOG_REBUILD.md Phase 7.
- Timeout per call (the SDK sends it to the server as the deadline) and one retry for other errors. A timeout or
  HTTP 504 is not retried: the request has already used its whole time budget. A daily quota error is not retried.
  The SDK's own retries are switched off so the bound is ours.
- Structured output: the Pydantic schema is passed as the response schema and the reply is validated against it;
  anything that does not validate is an error, never shown as text.
- Quota saving (free tier: 20 generate requests per day per model): replies are cached by exact prompt
  (`genai_cache.py`), a daily-quota error blocks that model until Google's stated reset time (persisted in the cache
  file), and the next model of `fallback_models` (GEMINI_FALLBACK_MODELS; each model has its own free quota) is used.
- Errors are raised as GenAIError with the exception type and HTTP code only; the key never appears in messages.
"""
from __future__ import annotations

import hashlib
import re
import time

from pydantic import BaseModel, ValidationError

from smart_system.rag.genai_cache import prompt_key

DEFAULT_MODEL = "gemini-3.6-flash"


class GenAIError(RuntimeError):
    """A failed Gemini call. `kind` is a short, key-free description such as 'ClientError 429' or 'timeout'."""

    def __init__(self, kind: str, model: str | None = None):
        super().__init__(kind)
        self.kind = kind
        self.model = model                               # the last model tried, if any


def _kind(e: Exception) -> str:
    name = type(e).__name__
    code = getattr(e, "code", None)
    if "Timeout" in name or "timed out" in str(e).lower() or code == 504:
        return "timeout"
    kind = f"{name} {code}" if code else name
    if code == 429:                                       # say which quota, from Google's quota id (no secrets in it)
        msg = str(e)
        kind += (" daily quota" if "PerDay" in msg else " per-minute rate limit" if "PerMinute" in msg else "")
    return kind


class GeminiClient:
    def __init__(self, api_key: str, model: str | None = None, fallback_models=(), timeout_s: float = 30.0,
                 retries: int = 1, temperature: float = 0.2, cache=None, sdk=None):
        """model: primary model id; fallback_models: tried in order only when a model's daily quota is used up;
        cache: a GenAICache (replies + quota cooldowns) or None; sdk: a genai.Client stand-in for tests."""
        from google.genai import types
        self.models = list(dict.fromkeys([model or DEFAULT_MODEL, *[m.strip() for m in fallback_models if m.strip()]]))
        self.model = self.models[0]
        self.timeout_s, self.retries, self.temperature = timeout_s, retries, temperature
        self.cache = cache
        self._types = types
        self._blocked: dict[str, float] = {}             # model -> epoch seconds until its daily quota resets
        if sdk is None:
            from google import genai
            sdk = genai.Client(api_key=api_key, http_options=types.HttpOptions(
                timeout=int(timeout_s * 1000), retry_options=types.HttpRetryOptions(attempts=1)))
        self._client = sdk

    def blocked_until(self, model: str) -> float:
        t = self._blocked.get(model, 0.0)
        return max(t, self.cache.blocked_until(model)) if self.cache else t

    def _block(self, model: str, until: float) -> None:
        self._blocked[model] = until
        if self.cache:
            self.cache.block(model, until)

    def generate(self, system: str, prompt: str, schema: type[BaseModel], image: bytes | None = None,
                 image_mime: str = "image/jpeg") -> tuple[BaseModel, dict]:
        """Return (validated schema object, {"model", "latency_ms", "attempts", "cached"}). Raises GenAIError.
        image: optional photo bytes sent with the prompt (the second opinion); its sha256 is part of the cache key.
        1. A cached reply to the same prompt from any configured model is returned without a call.
        2. Models whose daily quota is used up are skipped until Google's stated reset time.
        3. A daily-quota error moves on to the next model at once; any other error is retried `retries` times on the
           same model and then raised (no fall-over, so one request never takes more than (1+retries) timeouts)."""
        key_prompt = prompt if image is None else f"{prompt} [image sha256 {hashlib.sha256(image).hexdigest()}]"
        key = prompt_key(system, key_prompt, schema.__name__, self.temperature)
        if self.cache:
            for m in self.models:
                hit = self.cache.get(key, m)
                if hit is not None:
                    try:
                        return schema.model_validate_json(hit), {"model": m, "latency_ms": 0.0, "attempts": 0,
                                                                 "cached": True}
                    except ValidationError:                # schema changed since it was stored: ask again
                        pass
        now = time.time()
        live = [m for m in self.models if now >= self.blocked_until(m)]
        if not live:
            raise GenAIError("ClientError 429 daily quota on every configured model (no call made until a quota "
                             "resets)")
        t = self._types
        config = t.GenerateContentConfig(system_instruction=system, temperature=self.temperature,
                                         response_mime_type="application/json", response_schema=schema,
                                         thinking_config=t.ThinkingConfig(thinking_level=t.ThinkingLevel.LOW))
        contents = prompt if image is None else [t.Part.from_bytes(data=image, mime_type=image_mime), prompt]
        t0 = time.perf_counter()
        last, attempts = GenAIError("no_attempt"), 0
        for m in live:
            for _ in range(1 + self.retries):
                attempts += 1
                try:
                    r = self._client.models.generate_content(model=m, contents=contents, config=config)
                    text = r.text or ""
                    out = schema.model_validate_json(text)
                    if self.cache:
                        self.cache.put(key, m, schema.__name__, text)
                    return out, {"model": m, "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
                                 "attempts": attempts, "cached": False}
                except ValidationError as e:
                    last = GenAIError(f"invalid_output ({e.error_count()} schema errors)", m)
                except Exception as e:                   # network, 4xx/5xx, timeout
                    last = GenAIError(_kind(e), m)
                    if "PerDay" in str(e):               # daily quota: block this model, try the next one now
                        self._block(m, time.time() + _retry_after_s(str(e)))
                        break
                    if last.kind == "timeout":           # no time budget left: a retry cannot help
                        raise last
            else:
                raise last                               # retries used up on a non-quota error
        raise last                                       # every live model hit its daily quota


def _retry_after_s(msg: str) -> float:
    """Seconds from Google's 'Please retry in 18h1m48.6s.' text; 1 h if absent; at most 24 h."""
    m = re.search(r"retry in (?:(\d+)h)?(?:(\d+)m)?(?:([\d.]+)s)?", msg)
    if not m or not any(m.groups()):
        return 3600.0
    h, mi, s = (float(x) if x else 0.0 for x in m.groups())
    return min(h * 3600 + mi * 60 + s, 86400.0)
