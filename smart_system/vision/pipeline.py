"""
Vision pipeline used by serving (rebuild Phase 4/5).

decode + validate -> quality -> plant gate -> classifier (one forward pass) -> energy -> crop check -> selective
threshold -> Decision. Later stages are skipped once an earlier one rejects. Every result carries the model,
policy and gate versions. All thresholds come from registry/<run>/policy.json.
"""
from __future__ import annotations

import io
import json
import time
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

from smart_system.vision.classifier import load_classifier
from smart_system.vision.decision import Decision, Outcome, Policy, decide, exposure_only
from smart_system.vision.preprocessing import eval_transform
from smart_system.vision.quality import assess, quality_metrics

Image.MAX_IMAGE_PIXELS = 40_000_000      # refuse decompression bombs (about 6300 x 6300)


class PipelineLoadError(RuntimeError):
    pass


def decode_image(data: bytes) -> Image.Image:
    """Decode bytes into an RGB image with EXIF orientation applied. Raises ValueError if not an image."""
    try:
        with Image.open(io.BytesIO(data)) as probe:
            probe.verify()
        im = Image.open(io.BytesIO(data))
        im = ImageOps.exif_transpose(im)
        return im.convert("RGB")
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError) as e:
        raise ValueError(f"not a decodable image: {type(e).__name__}") from e


class VisionPipeline:
    def __init__(self, run_dir: str | Path, registry: str | Path | None = None, device: str | None = None,
                 gate=None):
        run_dir = Path(run_dir)
        registry = Path(registry) if registry else run_dir.parent
        pol_path = run_dir / "policy.json"
        if not pol_path.exists():
            raise PipelineLoadError(f"policy.json not found in {run_dir}")
        pol = json.loads(pol_path.read_text(encoding="utf-8"))
        self.policy = Policy.from_json(pol)
        self.clf = load_classifier(run_dir / "model_card.json", device=device)
        self.classes = self.clf.card["canonical_classes"]
        if any(c is None for c in self.classes):
            raise PipelineLoadError("serving model must map every head to a canonical class")
        self.healthy = {c: c.endswith("__healthy") for c in self.classes}
        if gate is None:
            from smart_system.vision.plant_gate import PlantGate
            gate = PlantGate(registry / pol["gate_id"] / "gate_card.json", device=device)
        self.gate = gate
        self.tf = eval_transform()
        self.versions = {"model": self.clf.card["run_id"], "policy": self.policy.version, "gate": gate.version,
                         "preprocessing": self.clf.card["preprocessing"]["name"]}

    @property
    def supported_crops(self) -> list[str]:
        return sorted({c.split("__", 1)[0] for c in self.classes})

    @property
    def min_side(self) -> float:
        """Smallest accepted image side, from policy.json (quality.min_side)."""
        return float(self.policy.quality["min_side"])

    def analyze(self, data: bytes, stated_crop: str | None = None, explain: bool = False) -> dict:
        t0 = time.perf_counter()
        try:
            im = decode_image(data)
        except ValueError as e:
            out = self._empty()
            out.update(decision=Decision.INVALID_FILE.value, reasons=[str(e)])
            return self._done(out, t0)
        return self.analyze_image(im, stated_crop, explain, t0=t0)

    def _empty(self) -> dict:
        return {"versions": self.versions, "quality": None, "gate_score": None, "in_dist_score": None,
                "top_k": [], "reasons": [], "image": None, "crop_restricted": False, "gradcam": None}

    def analyze_image(self, im, stated_crop: str | None = None, explain: bool = False, t0: float | None = None) -> dict:
        """Run quality -> gate -> classifier -> decision on a decoded RGB image. With explain=True, a Grad-CAM map
        (numpy, model-view coordinates) for the reported top-1 class is added for HEALTHY / DISEASE_DETECTED /
        UNCERTAIN, computed from the same forward pass."""
        t0 = t0 if t0 is not None else time.perf_counter()
        out = self._empty()
        out["image"] = im
        qm = quality_metrics(im)
        q_ok, q_reasons = assess(qm, self.policy.quality)
        out["quality"] = {"passed": q_ok, "reasons": q_reasons, "metrics": qm}
        gate_score, logits, cam_fn = None, None, None
        if not q_ok and self.policy.tau_gate_exposure is not None and exposure_only(q_reasons):
            gate_score = float(self.gate.score([im])[0])     # decides NOT_PLANT vs POOR_QUALITY only
        if q_ok:
            gate_score = float(self.gate.score([im])[0])
            if gate_score >= self.policy.tau_gate:
                x = self.tf(im).unsqueeze(0)
                if explain:
                    from smart_system.vision.gradcam import forward_with_cam
                    z, _, cam_fn = forward_with_cam(self.clf, x)
                else:
                    z, _ = self.clf.forward(x)
                logits = z[0].float().cpu().numpy()
        o: Outcome = decide(quality_passed=q_ok, quality_reasons=q_reasons, gate_score=gate_score,
                            logits=logits if logits is not None else [0.0] * len(self.classes),
                            classes=self.classes, healthy=self.healthy, policy=self.policy, stated_crop=stated_crop)
        out.update(decision=o.decision.value, reasons=o.reasons, gate_score=gate_score, in_dist_score=o.in_dist_score,
                   top_k=[{"label": c, "probability": p} for c, p in o.top_k], crop_restricted=o.crop_restricted)
        if cam_fn is not None and o.top_k and o.decision in (Decision.HEALTHY, Decision.DISEASE_DETECTED,
                                                              Decision.UNCERTAIN):
            label = o.top_k[0][0]
            out["gradcam"] = {"label": label, "map": cam_fn(self.classes.index(label))}
        return self._done(out, t0)

    @staticmethod
    def _done(out, t0):
        out["latency_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        return out
