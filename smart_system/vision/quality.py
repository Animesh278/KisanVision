"""
Image quality gate (rebuild Phase 4).

Metrics are measured on a copy resized so the LONGER side is QUALITY_SIZE px, so a threshold does not depend
on the upload's resolution (the old plant_doctor/image_quality.py used native-resolution Laplacian variance).
Thresholds are NOT hard-coded here: disease_model/scripts/select_thresholds.py derives them from train-split
percentiles, checks them on splits/quality_val.csv, and writes them to registry/<run>/policy.json.
"""
from __future__ import annotations

import numpy as np
from PIL import Image

QUALITY_SIZE = 512   # longer side, per master prompt 4.4 ("Laplacian variance on a 512-px grayscale")
METRICS = ("min_side", "sharpness", "brightness", "frac_dark", "frac_bright")

REASON_TEXT = {
    "too_small": "The image is too small. Please upload a photo at least {min_side} px on its shorter side.",
    "blurry": "The image looks blurry. Hold the phone steady and tap the leaf to focus, then retake.",
    "too_dark": "The image is too dark. Take the photo in daylight or better light.",
    "overexposed": "The image is overexposed. Avoid direct sun or flash on the leaf.",
}


def quality_metrics(img: Image.Image) -> dict:
    """Return the raw metrics for one RGB image."""
    import cv2
    w, h = img.size
    s = QUALITY_SIZE / max(w, h)
    small = img.convert("RGB").resize((max(1, round(w * s)), max(1, round(h * s))), Image.BILINEAR)
    gray = cv2.cvtColor(np.asarray(small), cv2.COLOR_RGB2GRAY)
    return {
        "min_side": int(min(w, h)),
        "sharpness": float(cv2.Laplacian(gray, cv2.CV_64F).var()),
        "brightness": float(gray.mean()),
        "frac_dark": float((gray < 20).mean()),
        "frac_bright": float((gray > 245).mean()),
    }


def assess(metrics: dict, thr: dict) -> tuple[bool, list[str]]:
    """Apply thresholds from policy.json. Returns (passed, reason codes)."""
    reasons = []
    if metrics["min_side"] < thr["min_side"]:
        reasons.append("too_small")
    if metrics["sharpness"] < thr["sharpness_min"]:
        reasons.append("blurry")
    if metrics["brightness"] < thr["brightness_min"] or metrics["frac_dark"] > thr["frac_dark_max"]:
        reasons.append("too_dark")
    if metrics["brightness"] > thr["brightness_max"] or metrics["frac_bright"] > thr["frac_bright_max"]:
        reasons.append("overexposed")
    return not reasons, reasons
