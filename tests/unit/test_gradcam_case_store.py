"""Grad-CAM shares the pipeline's single forward pass; case store round-trips (rebuild Phase 5)."""
import numpy as np
import pytest
from PIL import Image

torch = pytest.importorskip("torch")

from smart_system.rag.case_store import CaseStore  # noqa: E402
from smart_system.vision.classifier import Classifier, build_model  # noqa: E402
from smart_system.vision.gradcam import forward_with_cam, model_view, overlay_png_base64  # noqa: E402


@pytest.fixture(scope="module")
def clf():
    torch.manual_seed(0)
    m = build_model("efficientnet_b0", 5, 0.3).eval()
    return Classifier(model=m, card={"run_id": "t", "classes": list("abcde")}, device=torch.device("cpu"))


def test_cam_forward_gives_the_same_logits_as_the_plain_forward(clf):
    x = torch.randn(1, 3, 224, 224)
    z_plain, f_plain = clf.forward(x)
    z_cam, f_cam, cam = forward_with_cam(clf, x)
    assert torch.allclose(z_plain, z_cam, atol=1e-5) and torch.allclose(f_plain, f_cam, atol=1e-5)
    c = cam(int(z_cam.argmax()))
    assert c.shape == (7, 7) and c.min() >= 0 and c.max() <= 1 + 1e-6


def test_overlay_is_drawn_on_the_model_view():
    im = Image.new("RGB", (640, 480), (30, 120, 40))
    assert model_view(im).size == (224, 224)
    import base64, io
    png = Image.open(io.BytesIO(base64.b64decode(overlay_png_base64(im, np.random.rand(7, 7)))))
    assert png.size == (224, 224)


def test_case_store_round_trip_and_messages():
    cs = CaseStore(":memory:")
    cid, created = cs.create({"decision": "UNCERTAIN", "top_k": []}, {"stated_crop": "tomato"})
    got = cs.get(cid)
    assert got["facts"]["decision"] == "UNCERTAIN" and got["context"]["stated_crop"] == "tomato"
    for i in range(8):
        cs.add_message(cid, "user", f"q{i}")
    assert [m["content"] for m in cs.messages(cid, last=3)] == ["q5", "q6", "q7"]
    assert cs.get("0" * 32) is None
    with pytest.raises(Exception):
        cs.add_message(cid, "system", "not a valid role")
