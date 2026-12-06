"""Unit tests: one shared preprocessing + strict model-card classifier loading (rebuild Phase 2)."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

torch = pytest.importorskip("torch")
from smart_system.vision.classifier import ClassifierLoadError, load_classifier  # noqa: E402
from smart_system.vision.preprocessing import EVAL_SPEC, eval_transform, load_rgb  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
CARD = REPO / "disease_model" / "models" / "registry" / "baseline-v1" / "model_card.json"
LAB_FIXTURE = REPO / "tests" / "fixtures" / "images" / "known_disease_lab.jpg"


def _card():
    if not CARD.exists():
        pytest.skip("baseline-v1 card missing; run disease_model/scripts/register_baseline.py")
    return json.loads(CARD.read_text(encoding="utf-8"))


def _write(tmp_path, card):
    p = tmp_path / "model_card.json"
    p.write_text(json.dumps(card), encoding="utf-8")
    return p


def test_eval_transform_matches_spec():
    ops = [type(t).__name__ for t in eval_transform().transforms]
    assert ops == [s["op"] for s in EVAL_SPEC["steps"]]
    t = eval_transform().transforms
    assert t[0].size == EVAL_SPEC["steps"][0]["size"]
    assert list(t[1].size) == [EVAL_SPEC["steps"][1]["size"]] * 2
    assert list(t[3].mean) == EVAL_SPEC["steps"][3]["mean"] and list(t[3].std) == EVAL_SPEC["steps"][3]["std"]


def test_card_records_shared_spec():
    assert _card()["preprocessing"] == EVAL_SPEC


def test_strict_load_and_single_forward(tmp_path):
    card = _card()
    clf = load_classifier(CARD, device="cpu")
    # the PlantVillage tomato early-blight fixture when it is present (built locally from the datasets, not in git);
    # otherwise a generated image, which checks the shapes and the single forward pass but not the prediction
    img = LAB_FIXTURE
    if not img.is_file():
        from PIL import Image
        img = tmp_path / "leaf.png"
        Image.new("RGB", (300, 260), (40, 140, 50)).save(img)
    x = eval_transform()(load_rgb(img)).unsqueeze(0)
    logits, feats = clf.forward(x)
    assert logits.shape == (1, len(card["classes"])) and feats.shape == (1, 1280)
    with torch.no_grad():
        assert torch.allclose(logits, clf.model(x), atol=1e-5)
    if img == LAB_FIXTURE:
        assert clf.classes[int(logits.argmax())] == "Tomato___Early_blight"


def test_rejects_different_preprocessing(tmp_path):
    card = copy.deepcopy(_card())
    card["preprocessing"]["steps"][0]["size"] = 224
    with pytest.raises(ClassifierLoadError, match="preprocessing"):
        load_classifier(_write(tmp_path, card), device="cpu")


def test_rejects_wrong_class_count(tmp_path):
    card = copy.deepcopy(_card())
    card["classes"] = card["classes"][:-1]
    card["weights"]["path"] = str(REPO / card["weights"]["path"])
    with pytest.raises(ClassifierLoadError, match="state_dict"):
        load_classifier(_write(tmp_path, card), device="cpu")


def test_rejects_sha_mismatch(tmp_path):
    card = copy.deepcopy(_card())
    card["weights"]["sha256"] = "0" * 64
    card["weights"]["path"] = str(REPO / card["weights"]["path"])
    with pytest.raises(ClassifierLoadError, match="sha256"):
        load_classifier(_write(tmp_path, card), device="cpu")


def test_rejects_missing_card(tmp_path):
    with pytest.raises(ClassifierLoadError, match="not found"):
        load_classifier(tmp_path / "nope.json", device="cpu")
