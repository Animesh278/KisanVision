"""
Phase 0 probe of the EXISTING disease model and the live Crop Doctor endpoint.

Purpose: re-measure (not copy) the audit claims about the baseline checkpoint:
  * closed-set behaviour on non-plant / degenerate / blurred inputs
  * disagreement between the serving transform and the training-script val transform
  * what POST /api/crop-doctor/analyze returns for non-plant uploads

Inputs
  - samples/*.jpg                      (4 repo samples, PlantVillage-style)
  - skimage.data test images           (only if scikit-image is importable; licences:
                                        https://scikit-image.org/docs/stable/api/skimage.data.html)
  - synthetic images generated here    (solid green, uniform noise, Gaussian-blurred sample)
Output
  - JSON written to --out (default .tmp/phase0/probe_existing_model.json)

Gemini is deliberately disabled (GEMINI_API_KEY set to "") so no paid calls are made;
this also exercises the offline fallback path of the advisor.

Usage:
  venv/Scripts/python.exe execution/probe_existing_model.py [--out PATH] [--skip-api]
"""
from __future__ import annotations

import argparse
import io
import json
import os
import sys
from datetime import datetime

# Disable Gemini BEFORE any project import calls load_dotenv() (it never overrides
# an existing variable, and an empty key makes advisor/retriever take the offline path).
os.environ["GEMINI_API_KEY"] = ""

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

import numpy as np  # noqa: E402
import torch  # noqa: E402
from PIL import Image, ImageFilter  # noqa: E402
from torchvision import transforms  # noqa: E402

GREEN_RGB = (60, 140, 60)   # synthetic "plain green square" colour (recorded in output)
BLUR_RADIUS = 6             # PIL GaussianBlur radius for the blurred-leaf probe
NOISE_SEED = 0


def build_inputs() -> dict[str, Image.Image]:
    imgs: dict[str, Image.Image] = {}
    for f in sorted(os.listdir(os.path.join(ROOT, "samples"))):
        if f.lower().endswith(".jpg"):
            imgs[f"sample:{f}"] = Image.open(os.path.join(ROOT, "samples", f)).convert("RGB")
    try:
        from skimage import data as skd
        for name in ("astronaut", "chelsea", "coffee", "rocket", "camera"):
            arr = getattr(skd, name)()
            im = Image.fromarray(arr)
            imgs[f"skimage:{name}"] = im.convert("RGB")
    except Exception as e:  # scikit-image absent -> recorded, not fatal
        imgs["_skimage_unavailable"] = None
        print(f"[probe] scikit-image unavailable: {e}")
    imgs["synthetic:solid_green"] = Image.new("RGB", (256, 256), GREEN_RGB)
    rng = np.random.default_rng(NOISE_SEED)
    imgs["synthetic:uniform_noise"] = Image.fromarray(rng.integers(0, 256, (256, 256, 3), dtype=np.uint8))
    eb = Image.open(os.path.join(ROOT, "samples", "tomato_early_blight.jpg")).convert("RGB")
    imgs["synthetic:blurred_tomato_early_blight"] = eb.filter(ImageFilter.GaussianBlur(BLUR_RADIUS))
    return {k: v for k, v in imgs.items() if v is not None}


def stats(model, x, class_names):
    with torch.no_grad():
        logits = model(x)[0]
    p = torch.softmax(logits, 0)
    top = torch.topk(p, 3)
    return {
        "top3": [[class_names[i], round(float(v) * 100, 1)] for v, i in zip(top.values, top.indices)],
        "max_logit": round(float(logits.max()), 2),
        "energy": round(float(-torch.logsumexp(logits, 0)), 2),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, ".tmp", "phase0", "probe_existing_model.json"))
    ap.add_argument("--skip-api", action="store_true")
    args = ap.parse_args()

    from smart_system.legacy.disease_engine import DiseaseEngine  # Phase 0 probe of the OLD system
    from smart_system.legacy import config

    eng = DiseaseEngine()
    assert eng.load(), "DiseaseEngine failed to load"
    model, names = eng.model, eng.class_names
    norm = transforms.Normalize(config.IMAGENET_MEAN, config.IMAGENET_STD)
    # Transform used by train_disease_model.py / evaluate_disease_model.py for validation:
    val_tf = transforms.Compose([transforms.Resize((224, 224)), transforms.ToTensor(), norm])

    out = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "checkpoint": os.path.relpath(config.DISEASE_MODEL_PATH, ROOT),
        "architecture_loaded": eng._architecture,
        "num_classes": len(names),
        "params": {"green_rgb": GREEN_RGB, "blur_radius": BLUR_RADIUS, "noise_seed": NOISE_SEED},
        "images": {},
        "api": {},
    }
    inputs = build_inputs()
    out["skimage_available"] = any(k.startswith("skimage:") for k in inputs)

    for key, im in inputs.items():
        x_inf = eng.transform(im).unsqueeze(0).to(eng.device)
        x_val = val_tf(im).unsqueeze(0).to(eng.device)
        tmp = os.path.join(ROOT, ".tmp", "phase0", "_probe_img.png")
        im.save(tmp)
        served = eng.predict(tmp, top_k=3)  # exact serving path (incl. flip TTA)
        out["images"][key] = {
            "size": list(im.size),
            "served_predict": {
                "label": served["disease_name"],
                "confidence_pct": round(served["confidence"], 1),
                "confidence_level": served["confidence_level"],
            },
            "inference_transform_no_tta": stats(model, x_inf, names),
            "training_val_transform": stats(model, x_val, names),
        }
        print(f"[probe] {key:45s} -> {served['disease_name']} {served['confidence']:.1f}%")

    if not args.skip_api:
        from fastapi.testclient import TestClient
        import smart_system.legacy.ai_api_v3 as api  # the old API, archived in Phase 5

        api_keys = [k for k in inputs if k.startswith("skimage:")] + ["synthetic:solid_green"]
        with TestClient(api.app) as client:
            for key in api_keys:
                buf = io.BytesIO()
                inputs[key].save(buf, format="JPEG")
                r = client.post("/api/crop-doctor/analyze",
                                files={"file": ("upload.jpg", buf.getvalue(), "image/jpeg")})
                body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
                a = body.get("assessment", {}) or {}
                out["api"][key] = {
                    "http_status": r.status_code,
                    "status": body.get("status"),
                    "prediction": body.get("prediction"),
                    "confidence": body.get("confidence"),
                    "confidence_level": body.get("confidence_level"),
                    "offline_mode": body.get("offline_mode"),
                    "n_source_references": len(a.get("source_references", []) or []),
                    "n_action_steps": len(a.get("immediate_action_steps", []) or []),
                    "n_retrieved_evidence": len(body.get("retrieved_evidence", []) or []),
                }
                print(f"[probe] API {key:30s} -> {r.status_code} {body.get('prediction')} "
                      f"{body.get('confidence')} {body.get('confidence_level')}")

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)
    print(f"[probe] wrote {args.out}")


if __name__ == "__main__":
    main()
