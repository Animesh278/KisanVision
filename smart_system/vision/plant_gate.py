"""
Plant gate (rebuild Phase 4): is this a photo of a plant at all?

Frozen OpenAI CLIP ViT-B/32 image embedding (L2-normalised) -> either
  * "logreg": a logistic regression stored as plain numpy arrays (mean, scale, coef, intercept), or
  * "zeroshot": softmax over CLIP text prompts, P(plant) = sum over the plant prompts.
fit_plant_gate.py fits both, keeps the better one on gate-validation data, and writes gate.joblib + gate_card.json.
The threshold tau_gate is NOT stored here: it lives in the classifier run's policy.json (select_thresholds.py).
gate.joblib holds only numpy arrays and strings, so it does not depend on the scikit-learn version.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

CLIP_ARCH = "ViT-B/32"
PLANT_PROMPTS = ["a photo of a plant leaf", "a close-up photo of a diseased leaf", "a photo of a crop plant in a field",
                 "a photo of a green leafy plant", "a photo of a fruit tree leaf", "a photo of a potted plant"]
OTHER_PROMPTS = ["a photo of a person", "a photo of an animal", "a photo of a vehicle", "a photo of furniture",
                 "a photo of food on a plate", "a photo of a room", "a photo of a document", "a photo of a street",
                 "a photo of an electronic device", "a green abstract texture", "a photo of a building"]


class GateLoadError(RuntimeError):
    pass


class ClipEmbedder:
    def __init__(self, device: str | None = None):
        import clip
        import torch
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.model, self.preprocess = clip.load(CLIP_ARCH, device=self.device)
        self.model.eval()

    def embed_images(self, images) -> np.ndarray:
        import torch
        x = torch.stack([self.preprocess(im.convert("RGB")) for im in images]).to(self.device)
        with torch.no_grad():
            e = self.model.encode_image(x).float()
        return (e / e.norm(dim=-1, keepdim=True)).cpu().numpy()

    def embed_texts(self, texts) -> np.ndarray:
        import clip
        import torch
        with torch.no_grad():
            e = self.model.encode_text(clip.tokenize(texts).to(self.device)).float()
        return (e / e.norm(dim=-1, keepdim=True)).cpu().numpy()


def zeroshot_scores(emb: np.ndarray, text_emb: np.ndarray, n_plant: int, logit_scale: float = 100.0) -> np.ndarray:
    z = logit_scale * emb @ text_emb.T
    z = z - z.max(1, keepdims=True)
    p = np.exp(z) / np.exp(z).sum(1, keepdims=True)
    return p[:, :n_plant].sum(1)


def logreg_scores(emb: np.ndarray, params: dict) -> np.ndarray:
    x = (emb - params["mean"]) / params["scale"]
    return 1.0 / (1.0 + np.exp(-(x @ params["coef"] + params["intercept"])))


class PlantGate:
    """Load with PlantGate(card_path); call .score([PIL images]) -> P(plant) per image."""

    def __init__(self, card_path: str | Path, device: str | None = None, embedder: ClipEmbedder | None = None):
        import joblib
        card_path = Path(card_path)
        if not card_path.exists():
            raise GateLoadError(f"gate card not found: {card_path}")
        self.card = json.loads(card_path.read_text(encoding="utf-8"))
        jp = card_path.parent / self.card["file"]
        if not jp.exists():
            raise GateLoadError(f"gate file not found: {jp}")
        self.params = joblib.load(jp)
        if self.params.get("kind") not in ("logreg", "zeroshot") or self.params.get("clip_arch") != CLIP_ARCH:
            raise GateLoadError(f"unexpected gate payload in {jp}")
        self.kind = self.params["kind"]
        self.embedder = embedder or ClipEmbedder(device)
        self.version = self.card["gate_id"]

    def score_embeddings(self, emb: np.ndarray) -> np.ndarray:
        if self.kind == "logreg":
            return logreg_scores(emb, self.params)
        return zeroshot_scores(emb, self.params["text_emb"], self.params["n_plant"])

    def score(self, images) -> np.ndarray:
        return self.score_embeddings(self.embedder.embed_images(images))
