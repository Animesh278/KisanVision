"""
Strict, model-card-driven disease classifier loader (rebuild Phase 2).

A model card (disease_model/models/registry/<run_id>/model_card.json) states the architecture,
head, classes in index order, weights file + sha256 and the preprocessing spec. Loading fails
loudly (ClassifierLoadError) when anything disagrees: no silent fallbacks to other architectures.

The forward pass returns logits AND the penultimate (pooled) features, so OOD scoring and Grad-CAM
can reuse a single pass.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from smart_system.vision.preprocessing import EVAL_SPEC

REPO_ROOT = Path(__file__).resolve().parents[2]


class ClassifierLoadError(RuntimeError):
    pass


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def build_model(arch: str, num_classes: int, head_dropout: float):
    import torch.nn as nn
    from torchvision import models
    if arch == "efficientnet_b0":
        m = models.efficientnet_b0(weights=None)
        m.classifier = nn.Sequential(nn.Dropout(head_dropout), nn.Linear(m.classifier[1].in_features, num_classes))
        return m
    raise ClassifierLoadError(f"unsupported architecture {arch!r}")


@dataclass
class Classifier:
    model: object
    card: dict
    device: object

    @property
    def classes(self) -> list[str]:
        return self.card["classes"]

    @property
    def version(self) -> str:
        return self.card["run_id"]

    def forward(self, x):
        """x: (N,3,224,224) normalised tensor -> (logits (N,C), features (N,F)). No softmax, no TTA."""
        import torch
        m = self.model
        with torch.no_grad():
            f = m.avgpool(m.features(x.to(self.device)))
            f = torch.flatten(f, 1)
            logits = m.classifier(f)
        return logits, f


def load_classifier(card_path: str | Path, device: str | None = None, verify_sha: bool = True) -> Classifier:
    import torch
    card_path = Path(card_path)
    if not card_path.is_file():
        raise ClassifierLoadError(f"model card not found: {card_path}")
    card = json.loads(card_path.read_text(encoding="utf-8"))
    for k in ("run_id", "arch", "classes", "weights", "preprocessing", "head"):
        if k not in card:
            raise ClassifierLoadError(f"{card_path}: missing key {k!r}")
    if card["preprocessing"] != EVAL_SPEC:
        raise ClassifierLoadError(f"{card_path}: preprocessing spec differs from smart_system.vision.preprocessing.EVAL_SPEC")
    classes = card["classes"]
    if len(classes) != len(set(classes)):
        raise ClassifierLoadError(f"{card_path}: duplicate class names")
    w = card["weights"]
    wpath = (REPO_ROOT / w["path"]) if not Path(w["path"]).is_absolute() else Path(w["path"])
    if not wpath.is_file():
        raise ClassifierLoadError(f"weights not found: {wpath}")
    if verify_sha and w.get("sha256") and _sha256(wpath) != w["sha256"]:
        raise ClassifierLoadError(f"weights sha256 mismatch for {wpath}")
    dev = torch.device(device or ("cuda" if torch.cuda.is_available() else "cpu"))
    model = build_model(card["arch"], len(classes), float(card["head"].get("dropout", 0.0)))
    state = torch.load(wpath, map_location="cpu", weights_only=True)
    try:
        model.load_state_dict(state, strict=True)
    except RuntimeError as e:
        raise ClassifierLoadError(f"state_dict does not match card ({card['arch']}, {len(classes)} classes): {e}") from e
    model.to(dev).eval()
    return Classifier(model=model, card=card, device=dev)
