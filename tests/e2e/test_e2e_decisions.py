"""
End-to-end decisions with the real models, the real knowledge base and the real API (rebuild Phase 9).

  pytest -m slow tests/e2e -q          (needs the served model's weights, the KB and tests/fixtures/images;
                                       KV_RUN_ID=<run> selects another registry run, as for the server)

The fixture images are built by `execution/build_field_samples.py --profile fixtures` (sources and licences in
tests/fixtures/images/SOURCES.md). Leaves are chosen by their dataset label, without looking at the model's output,
so these assertions are not circular. The expected decisions are the blueprint's test plan; they are NOT adjusted to
what the model does. Every actual output is written to reports/e2e_<date>_<run>.json whether the assertion passes or not.
GenAI is switched off (KV_GENAI=false): these tests check the image decision, retrieval and the API, and use no
Gemini quota.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
FIXTURES = REPO / "tests" / "fixtures" / "images"
RUN = __import__("ai_api.settings", fromlist=["Settings"]).Settings().kv_run_id   # the classifier under test
REPORT = REPO / "reports" / f"e2e_{date.today().isoformat()}_{RUN}.json"

pytestmark = pytest.mark.slow

# fixture id -> (expected decision, expected top-1 label or None, stated crop override or None)
EXPECTED = {
    "known_disease_lab": ("DISEASE_DETECTED", "tomato__early_blight", None),
    "healthy_leaf_lab": ("HEALTHY", "tomato__healthy", None),
    "known_disease_field": ("DISEASE_DETECTED", "tomato__early_blight", None),
    "known_disease_field_2": ("DISEASE_DETECTED", "potato__late_blight", None),
    "healthy_leaf_field": ("HEALTHY", "tomato__healthy", None),
    "unseen_disease": ("OUT_OF_SCOPE", None, None),
    "blurred_leaf": ("POOR_QUALITY", None, None),
    "person": ("NOT_PLANT", None, None),
    "animal": ("NOT_PLANT", None, None),
    "object": ("NOT_PLANT", None, None),
    "document": ("NOT_PLANT", None, None),
}
# a supported leaf with a crop the model does not cover
EXTRA = {"unsupported_crop": ("healthy_leaf_lab", "rice", "OUT_OF_SCOPE")}
RESULTS: dict = {}


def _manifest() -> dict:
    f = FIXTURES / "manifest.json"
    if not f.is_file():
        pytest.skip("tests/fixtures/images not built: run execution/build_field_samples.py --profile fixtures")
    return {i["id"]: i for i in json.loads(f.read_text(encoding="utf-8"))["images"]}


@pytest.fixture(scope="module")
def api():
    from fastapi.testclient import TestClient
    from ai_api.main import create_app
    from ai_api.settings import Settings
    s = Settings(kv_genai=False, kv_case_db=REPO / ".tmp" / "e2e_cases.sqlite3")
    if not (s.run_dir / "model.pth").is_file():
        pytest.skip(f"model weights not found in {s.run_dir}")
    with TestClient(create_app(s)) as c:
        h = c.get("/api/v1/health")
        assert h.status_code == 200, h.json()
        RESULTS["_health"] = h.json()
        yield c
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps({"created": date.today().isoformat(), "expected": EXPECTED, "extra": EXTRA,
                                  "results": RESULTS}, indent=1, ensure_ascii=False), encoding="utf-8")


def _post(api, image: Path, crop: str | None):
    data = {"crop": crop} if crop else {}
    with open(image, "rb") as f:
        r = api.post("/api/v1/crop-doctor/cases", data=data, files={"file": (image.name, f, "image/jpeg")})
    body = r.json()
    top = (body.get("top_k") or [{}])[0]
    return r.status_code, {"http": r.status_code, "decision": body.get("decision"), "reasons": body.get("reasons"),
                           "top1": top.get("label"), "top1_probability": top.get("probability"),
                           "retrieval": (body.get("retrieval") or {}).get("status"),
                           "evidence": [e["chunk_id"] for e in body.get("evidence", [])],
                           "genai": (body.get("genai") or {}).get("status"),
                           "model_versions": body.get("model_versions"), "error": body.get("error")}


@pytest.mark.parametrize("fid", sorted(EXPECTED))
def test_fixture_decision(api, fid):
    item = _manifest().get(fid)
    if item is None:
        pytest.skip(f"fixture {fid} not built")
    want, want_label, crop = EXPECTED[fid]
    crop = crop or item.get("stated_crop")
    status, got = _post(api, FIXTURES / item["filename"], crop)
    RESULTS[fid] = {"stated_crop": crop, "expected_decision": want, "expected_label": want_label, **got,
                    "source": item["source"].get("file") or item["source"].get("flickr_url")}
    assert got["model_versions"] and got["model_versions"]["classifier"] == RUN
    assert got["decision"] == want, f"{fid}: expected {want}, got {got['decision']} {got['reasons']} {got['top1']}"
    if want_label:
        assert got["top1"] == want_label, f"{fid}: expected {want_label}, got {got['top1']}"
    if want in ("DISEASE_DETECTED", "HEALTHY", "UNCERTAIN"):
        assert got["genai"] == "skipped"            # GenAI off: never presented as generated text
    else:
        assert got["evidence"] == []                # no evidence lookup without a diagnosis


@pytest.mark.parametrize("name", sorted(EXTRA))
def test_unsupported_crop_is_out_of_scope(api, name):
    fid, crop, want = EXTRA[name]
    item = _manifest().get(fid)
    if item is None:
        pytest.skip(f"fixture {fid} not built")
    _, got = _post(api, FIXTURES / item["filename"], crop)
    RESULTS[name] = {"stated_crop": crop, "expected_decision": want, **got}
    assert got["decision"] == want
    assert any(r.startswith("stated_crop_not_supported") for r in got["reasons"])


def test_follow_up_uses_stored_facts_and_real_retrieval(api):
    item = _manifest().get("known_disease_lab")
    if item is None:
        pytest.skip("fixture not built")
    with open(FIXTURES / item["filename"], "rb") as f:
        case = api.post("/api/v1/crop-doctor/cases", files={"file": ("x.jpg", f, "image/jpeg")}).json()
    r = api.post(f"/api/v1/crop-doctor/cases/{case['case_id']}/messages",
                 json={"question": "How do I manage this disease?", "decision": "HEALTHY"}).json()
    RESULTS["follow_up"] = {"decision": r["decision"], "retrieval": r["retrieval"]["status"],
                            "evidence": [e["chunk_id"] for e in r["evidence"]], "genai": r["genai"]["status"]}
    assert r["decision"] == case["decision"]           # the client's "decision" field is ignored
    assert r["genai"]["status"] == "skipped" and r["answer"] is None
