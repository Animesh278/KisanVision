"""
AI second opinion (added 2026-12-06 at the user's request): when the trained model gives no answer for a photo
(UNCERTAIN, OUT_OF_SCOPE, or NOT_PLANT from the plant check), Gemini looks at the photo itself and names the crop
and the most likely problem, which may be outside the model's 38 classes.

What it is and is not:
- It does NOT replace or change the trained model's decision; it is returned beside it, labelled as Gemini's opinion.
- It cites no document and is often wrong (execution/eval_second_opinion.py: condition right for 20 of 50 unseen
  photos), so it carries no chemical names and no doses: every sentence
  that names a pesticide from the CIB&RC list or a formulation, or gives a dose, is removed by the server
  (`safety.check_free_text` with chemicals disallowed), and the count of removed sentences is returned.
- One Gemini call per photo; the reply is cached by image hash (gemini_client.py), so the same photo costs nothing
  the second time.
"""
from __future__ import annotations

import io
from typing import Literal

from pydantic import BaseModel, Field

from smart_system.rag.safety import check_free_text

PROMPT_VERSION = "second-opinion-v1"
TRIGGER_DECISIONS = {"UNCERTAIN", "OUT_OF_SCOPE", "NOT_PLANT"}
EMPTY = {"none", "n/a", "na", "nothing", "unknown", ""}   # list items that say nothing (seen live: "none")
MAX_SIDE = 1024         # the photo is downscaled to this before sending (fewer tokens, one JPEG format)

NOTE = ("AI second opinion from Gemini, which looked at the photo. It is not the trained model and is often wrong: "
        "in a test on 50 photos of problems the model does not know, it named the right condition for 20. It is not "
        "checked against extension documents. Confirm with your local KVK or agriculture officer before acting; ask "
        "them which product, if any, to use.")

SYSTEM = (
    "You are a plant pathologist looking at one photo sent by a farmer in India. Say what crop it is and the most "
    "likely disease, pest or disorder you can SEE, or 'healthy', or 'unknown' if the photo does not show enough. "
    "Be honest about confidence: 'high' only for clear, typical symptoms. Describe the visible signs that support "
    "your answer. Give at most 3 other possibilities. Next steps must be non-chemical (for example: remove and "
    "destroy affected leaves, improve air flow, avoid overhead watering, check nearby plants, show a sample to the "
    "local KVK). Never name a pesticide, fungicide, insecticide, product or dose. If the photo is not a plant, set "
    "is_plant_leaf to false and crop and condition to 'unknown'. Use plain English, short sentences.")


class SecondOpinionLLM(BaseModel):
    is_plant_leaf: bool
    crop: str = Field(description="common crop name, or 'unknown'")
    condition: str = Field(description="most likely disease / pest / disorder, 'healthy', or 'unknown'")
    confidence: Literal["low", "medium", "high"]
    visible_signs: list[str] = Field(default_factory=list, max_length=5)
    other_possibilities: list[str] = Field(default_factory=list, max_length=3)
    next_steps: list[str] = Field(default_factory=list, max_length=4)


def _jpeg(im) -> bytes:
    im = im.convert("RGB")
    im.thumbnail((MAX_SIDE, MAX_SIDE))
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=90)
    return buf.getvalue()


def _prompt(context: dict) -> str:
    lines = ["Look at the attached photo."]
    if context.get("stated_crop"):
        lines.append(f"The farmer says the crop is: {context['stated_crop']}.")
    if context.get("symptoms"):
        lines.append(f"The farmer describes: {context['symptoms'][:500]}")
    return "\n".join(lines)


def _status(status, model=None, latency_ms=None, reason=None, cached=False) -> dict:
    return {"status": status, "model": model, "latency_ms": latency_ms, "reason": reason, "cached": cached}


def clean(out: dict) -> tuple[dict, int]:
    """Remove every sentence naming a chemical or a dose. Returns (cleaned dict, number of fields / list items that
    lost a sentence)."""
    removed = 0

    def keep(text: str) -> str:
        nonlocal removed
        kept, chems, doses = check_free_text(text or "", "", allow_chemicals=False)
        if chems or doses:
            removed += 1
        return kept

    res = dict(out)
    for f in ("crop", "condition"):
        res[f] = keep(res[f]) or "unknown"
    for f in ("visible_signs", "other_possibilities", "next_steps"):
        res[f] = [k for k in (keep(x) for x in res.get(f, [])) if k and k.strip(" .").lower() not in EMPTY]
    return res, removed


def second_opinion(client, decision: str, image, context: dict) -> tuple[dict | None, dict]:
    """(opinion dict or None, status dict). Called only for TRIGGER_DECISIONS."""
    if decision not in TRIGGER_DECISIONS:
        return None, _status("skipped", reason="The trained model gave an answer, so no second opinion was asked.")
    if image is None:
        return None, _status("skipped", reason="No decoded image.")
    if client is None:
        return None, _status("skipped", reason="GenAI is not enabled on this server, so no AI second opinion.")
    try:
        out, meta = client.generate(SYSTEM, _prompt(context), SecondOpinionLLM, image=_jpeg(image),
                                    image_mime="image/jpeg")
    except Exception as e:
        kind = getattr(e, "kind", type(e).__name__)
        return None, _status("degraded", getattr(e, "model", None) or getattr(client, "model", None),
                             reason=f"The AI second opinion failed ({kind}).")
    res, removed = clean(out.model_dump())
    res.update(removed_sentences=removed, note=NOTE, prompt_version=PROMPT_VERSION)
    return res, _status("ok", meta["model"], meta["latency_ms"], cached=meta.get("cached", False))
