"""
API contract tests with a stub vision pipeline (rebuild Phase 5). No model weights or network needed.
Replaces the pre-rebuild tests/test_crop_doctor_rag.py (deleted with the old code on 2026-12-06).
"""
import io
import json

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from ai_api.main import create_app
from ai_api.schemas import CaseRecord, CaseResponse, Decision, FollowUpResponse, SupportedResponse
from ai_api.settings import Settings

PIPELINE_DECISIONS = ["POOR_QUALITY", "NOT_PLANT", "OUT_OF_SCOPE", "UNCERTAIN", "HEALTHY", "DISEASE_DETECTED"]
EXPLAINED = {"UNCERTAIN", "HEALTHY", "DISEASE_DETECTED"}


class StubPipeline:
    classes = ["potato__late_blight", "tomato__early_blight", "tomato__healthy"]
    healthy = {"potato__late_blight": False, "tomato__early_blight": False, "tomato__healthy": True}
    supported_crops = ["potato", "tomato"]
    versions = {"model": "stub-run", "policy": "stub-policy", "gate": "stub-gate", "preprocessing": "kv-eval-v1"}
    min_side = 150.0

    def __init__(self):
        self.next = "DISEASE_DETECTED"
        self.stated = []

    def analyze_image(self, im, stated_crop=None, explain=False):
        d = self.next
        self.stated.append(stated_crop)
        top = {"HEALTHY": [("tomato__healthy", 0.93), ("tomato__early_blight", 0.04)],
               "UNCERTAIN": [("tomato__early_blight", 0.55), ("potato__late_blight", 0.30)],
               "OUT_OF_SCOPE": [("potato__late_blight", 0.40)]}.get(d, [("tomato__early_blight", 0.95)])
        top = [] if d in ("POOR_QUALITY", "NOT_PLANT") else top
        reasons = {"POOR_QUALITY": ["blurry"], "NOT_PLANT": ["plant_gate_below_threshold"],
                   "OUT_OF_SCOPE": ["ood_energy_below_threshold"], "UNCERTAIN": ["below_selective_threshold"]}
        return {"decision": d, "reasons": reasons.get(d, []), "image": im,
                "quality": {"passed": d != "POOR_QUALITY", "reasons": ["blurry"] if d == "POOR_QUALITY" else [],
                            "metrics": {"min_side": float(min(im.size)), "sharpness": 50.0, "brightness": 120.0,
                                        "frac_dark": 0.0, "frac_bright": 0.0}},
                "gate_score": None if d == "POOR_QUALITY" else (0.2 if d == "NOT_PLANT" else 0.99),
                "in_dist_score": None if d in ("POOR_QUALITY", "NOT_PLANT") else 7.5,
                "top_k": [{"label": c, "probability": p} for c, p in top], "crop_restricted": False,
                "gradcam": {"label": top[0][0], "map": np.full((7, 7), 0.5)} if explain and d in EXPLAINED else None,
                "versions": self.versions, "latency_ms": 1.0}


class FakeResult:
    def __init__(self, status, chunks=(), reason=None):
        self.status, self.chunks, self.reason = status, list(chunks), reason


class StubRetriever:
    """Has one passage for tomato__early_blight and tomato__healthy; nothing else."""
    version = "kb-stub"

    def __init__(self):
        self.calls = []

    def search(self, query, crop=None, labels=None, k=3, **kw):
        self.calls.append({"query": query, "crop": crop, "labels": labels})
        have = {"tomato__early_blight", "tomato__healthy"} & set(labels or [])
        if crop not in (None, "tomato") or not have:
            return FakeResult("INSUFFICIENT_EVIDENCE", reason="no_documents_for_this_crop_and_condition")
        lab = sorted(have)[0]
        return FakeResult("ok", [{"chunk_id": f"niphm-ipm-tomato-{lab}", "title": "AESA based IPM Package: Tomato",
                                  "publisher": "NIPHM", "url": "https://niphm.gov.in/IPMPackages/Tomato.pdf",
                                  "page": 29, "section": "IV. Crop stage-wise IPM > Early blight",
                                  "text": "Cultural control: remove infected leaves."}])


def jpeg(w=400, h=300, color=(40, 140, 50)):
    b = io.BytesIO()
    Image.new("RGB", (w, h), color).save(b, format="JPEG")
    return b.getvalue()


@pytest.fixture
def samples_dir(tmp_path):
    (tmp_path / "leaf.jpg").write_bytes(jpeg())
    (tmp_path / "samples.json").write_text(json.dumps([{"id": "leaf", "title": "Leaf", "filename": "leaf.jpg",
                                                         "url": "/samples/leaf.jpg"}]))
    return tmp_path


def make_client(samples_dir, pipeline=None, fail=False, retriever=None, kb_fail=False, genai=None, **kw):
    s = Settings(kv_case_db=":memory:", kv_samples_dir=samples_dir, gemini_api_key=None, **kw)

    def factory(_):
        if fail:
            raise FileNotFoundError("model_card.json not found (test)")
        return pipeline

    def rfactory(_):
        if kb_fail:
            raise FileNotFoundError("manifest.json not found (test)")
        return retriever if retriever is not None else StubRetriever()

    return TestClient(create_app(s, pipeline_factory=factory, retriever_factory=rfactory,
                                 genai_factory=lambda _: genai))


@pytest.fixture
def stub():
    return StubPipeline()


@pytest.fixture
def retr():
    return StubRetriever()


@pytest.fixture
def client(samples_dir, stub, retr):
    with make_client(samples_dir, stub, retriever=retr) as c:
        yield c


def post_image(c, data=None, **form):
    return c.post("/api/v1/crop-doctor/cases", files={"file": ("leaf.jpg", data or jpeg(), "image/jpeg")}, data=form)


def test_health_ok_and_versions(client):
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    j = r.json()
    assert j["status"] == "ok" and j["model_versions"]["classifier"] == "stub-run" and j["genai_key_present"] is False


def test_missing_artifacts_give_503_everywhere(samples_dir):
    with make_client(samples_dir, fail=True) as c:
        h = c.get("/api/v1/health")
        assert h.status_code == 503 and h.json()["status"] == "unavailable"
        assert "model_card.json not found" in h.json()["errors"][0]
        assert post_image(c).status_code == 503
        assert c.get("/api/v1/crop-doctor/supported").status_code == 503


def test_non_image_is_400_invalid_file(client):
    r = post_image(client, b"%PDF-1.4 this is not an image")
    assert r.status_code == 400
    assert r.json()["decision"] == "INVALID_FILE" and r.json()["model_versions"]["policy"] == "stub-policy"


def test_file_over_10_mb_is_413(client):
    r = post_image(client, b"\xff\xd8" + b"0" * (10 * 1024 * 1024 + 10))
    assert r.status_code == 413 and r.json()["error"] == "file_too_large"


def test_413_from_streamed_read_below_the_header_check(samples_dir, stub):
    with make_client(samples_dir, stub, max_upload_mb=0.01) as c:       # 10 KB limit; header check allows +1 MB
        noisy = io.BytesIO()
        Image.fromarray(np.random.default_rng(0).integers(0, 255, (300, 300, 3), dtype=np.uint8)).save(noisy, "PNG")
        assert len(noisy.getvalue()) > 0.01 * 1024 * 1024
        assert post_image(c, noisy.getvalue()).status_code == 413


def test_tiny_image_is_400(client):
    r = post_image(client, jpeg(100, 120))
    assert r.status_code == 400
    assert r.json()["error"] == "image_too_small" and r.json()["decision"] == "POOR_QUALITY"


def test_no_image_is_400(client):
    assert client.post("/api/v1/crop-doctor/cases", data={"crop": "tomato"}).status_code == 400


@pytest.mark.parametrize("decision", PIPELINE_DECISIONS)
def test_each_decision_renders_a_valid_case(client, stub, decision):
    stub.next = decision
    r = post_image(client)
    assert r.status_code == 200, r.text
    case = CaseResponse.model_validate(r.json())
    assert case.decision == Decision(decision)
    assert case.genai.status == "skipped" and case.assessment is None
    if decision in ("POOR_QUALITY", "NOT_PLANT", "OUT_OF_SCOPE"):
        assert case.retrieval.status == "not_run" and case.evidence == []
    else:
        assert case.retrieval.status in ("ok", "INSUFFICIENT_EVIDENCE")
        assert (case.retrieval.status == "ok") == bool(case.evidence)
    assert case.model_versions.index == "kb-stub"
    assert case.model_versions.classifier == "stub-run" and case.model_versions.gate == "stub-gate"
    assert case.messages, "every decision carries a plain-language explanation"
    assert (case.gradcam is not None) == (decision in EXPLAINED)
    assert "Research prototype" in case.notice
    if decision in ("POOR_QUALITY", "NOT_PLANT"):
        assert case.top_k == []


def test_follow_up_uses_stored_facts_not_client_ones(client, stub):
    stub.next = "DISEASE_DETECTED"
    cid = post_image(client).json()["case_id"]
    forged = {"question": "Is it safe to spray?", "decision": "HEALTHY",
              "top_k": [{"label": "tomato__healthy", "probability": 1.0}], "assessment": {"summary": "all fine"}}
    r = client.post(f"/api/v1/crop-doctor/cases/{cid}/messages", json=forged)
    assert r.status_code == 200
    fu = FollowUpResponse.model_validate(r.json())
    assert fu.decision == Decision.DISEASE_DETECTED and fu.genai.status == "skipped" and fu.answer is None
    assert fu.evidence and fu.evidence[0].chunk_id == "niphm-ipm-tomato-tomato__early_blight"
    rec = CaseRecord.model_validate(client.get(f"/api/v1/crop-doctor/cases/{cid}").json())
    assert rec.decision == Decision.DISEASE_DETECTED and rec.top_k[0].label == "tomato__early_blight"
    assert rec.assessment is None and [m.content for m in rec.conversation] == ["Is it safe to spray?"]
    assert rec.gradcam is None, "images and overlays are not stored"


def test_unknown_or_malformed_case_id_is_404(client):
    assert client.get("/api/v1/crop-doctor/cases/" + "a" * 32).status_code == 404
    assert client.get("/api/v1/crop-doctor/cases/../../etc").status_code == 404
    assert client.post("/api/v1/crop-doctor/cases/" + "b" * 32 + "/messages", json={"question": "x"}).status_code == 404


def test_empty_question_is_422(client):
    cid = post_image(client).json()["case_id"]
    assert client.post(f"/api/v1/crop-doctor/cases/{cid}/messages", json={"question": ""}).status_code == 422


def test_stated_crop_is_normalised(client, stub):
    post_image(client, crop="Bell Pepper")
    post_image(client, crop="  Corn ")
    post_image(client, crop="")
    assert stub.stated == ["pepper_bell", "maize", None]


def test_supported_lists_classes(client):
    s = SupportedResponse.model_validate(client.get("/api/v1/crop-doctor/supported").json())
    assert s.crops == ["potato", "tomato"] and [c.healthy for c in s.classes] == [False, False, True]


def test_samples_and_sample_analysis(client):
    j = client.get("/api/v1/crop-doctor/samples").json()
    assert [s["id"] for s in j["samples"]] == ["leaf"]
    r = client.post("/api/v1/crop-doctor/cases", data={"sample_id": "leaf"})
    assert r.status_code == 200 and r.json()["context"]["sample_id"] == "leaf"
    assert client.post("/api/v1/crop-doctor/cases", data={"sample_id": "../secrets"}).status_code == 400
    assert client.post("/api/v1/crop-doctor/cases", data={"sample_id": "missing"}).status_code == 404


def test_cors_allows_only_configured_origins(client):
    ok = client.options("/api/v1/health", headers={"Origin": "http://localhost:3000",
                                                    "Access-Control-Request-Method": "GET"})
    bad = client.options("/api/v1/health", headers={"Origin": "http://evil.example",
                                                     "Access-Control-Request-Method": "GET"})
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:3000"
    assert "access-control-allow-origin" not in bad.headers


def test_old_routes_are_gone(client):
    for path in ("/api/crop-doctor/analyze", "/predict-disease", "/plant-doctor", "/predict-crop", "/smart-report"):
        assert client.post(path).status_code in (404, 405)


def test_missing_knowledge_base_gives_503(samples_dir, stub):
    with make_client(samples_dir, stub, kb_fail=True) as c:
        h = c.get("/api/v1/health")
        assert h.status_code == 503 and "knowledge_base" in h.json()["errors"][0]
        assert post_image(c).status_code == 503


def test_optional_knowledge_base_still_diagnoses(samples_dir, stub):
    # KV_REQUIRE_KB=false (Render): a missing KB is a warning; the diagnosis is given without evidence
    stub.next = "DISEASE_DETECTED"
    with make_client(samples_dir, stub, kb_fail=True, kv_require_kb=False) as c:
        h = c.get("/api/v1/health").json()
        assert h["status"] == "ok" and h["errors"] == [] and h["knowledge_base"] is False
        assert "knowledge_base" in h["warnings"][0]
        r = post_image(c)
        assert r.status_code == 200
        case = CaseResponse.model_validate(r.json())
        assert case.decision == "DISEASE_DETECTED" and case.evidence == []
        assert case.retrieval.status == "not_run" and case.retrieval.reason == "Knowledge base not loaded."


def test_evidence_comes_from_server_labels_with_citation(client, stub, retr):
    stub.next = "DISEASE_DETECTED"
    case = CaseResponse.model_validate(post_image(client, symptoms="rings on old leaves").json())
    assert case.retrieval.status == "ok" and case.evidence[0].url.startswith("https://niphm.gov.in/")
    assert case.evidence[0].page == 29
    assert retr.calls[-1]["labels"] == ["tomato__early_blight"] and retr.calls[-1]["crop"] == "tomato"
    assert "rings on old leaves" in retr.calls[-1]["query"]


def test_unsupported_condition_is_insufficient_evidence(client, stub, retr):
    stub.next = "OUT_OF_SCOPE"
    assert post_image(client).json()["retrieval"]["status"] == "not_run"
    stub.next = "UNCERTAIN"                     # candidates span two crops: filter by their labels, not one crop
    case = CaseResponse.model_validate(post_image(client).json())
    assert retr.calls[-1]["labels"] == ["tomato__early_blight", "potato__late_blight"]
    assert retr.calls[-1]["crop"] is None
    assert case.retrieval.status == "ok"


def test_healthy_retrieves_monitoring_evidence(client, stub, retr):
    stub.next = "HEALTHY"
    case = CaseResponse.model_validate(post_image(client).json())
    assert retr.calls[-1]["labels"] == ["tomato__healthy"] and case.retrieval.status == "ok"


def test_case_store_keeps_evidence_ids(client, stub):
    stub.next = "DISEASE_DETECTED"
    cid = post_image(client).json()["case_id"]
    st = client.app.state.kv
    assert st.case_store.get(cid)["evidence_ids"] == ["niphm-ipm-tomato-tomato__early_blight"]


# ---------------------------------------------------------------- GenAI (rebuild Phase 7), fake Gemini
class FakeGemini:
    model = "fake-gemini"

    def __init__(self, error=None):
        self.error, self.calls = error, []

    def generate(self, system, prompt, schema, image=None, image_mime=None):
        self.calls.append(schema.__name__)
        if self.error:
            raise self.error
        if schema.__name__ == "SecondOpinionLLM":
            assert image and image_mime == "image/jpeg"
            return schema.model_validate(
                {"is_plant_leaf": True, "crop": "tomato", "condition": "leaf miner damage", "confidence": "medium",
                 "visible_signs": ["Winding pale tunnels inside the leaf."],
                 "other_possibilities": ["early blight"],
                 "next_steps": ["Remove and destroy mined leaves.", "Spray imidacloprid 17.8% SL @ 0.3 ml/l."]}),                 {"model": self.model, "latency_ms": 3.0, "attempts": 1}
        cid = "niphm-ipm-tomato-tomato__early_blight"
        out = ({"summary": "Top class is early blight.",
                "claims": [{"text": "Remove infected leaves to slow it.", "chunk_ids": [cid]},
                           {"text": "Invented claim.", "chunk_ids": ["made-up-id"]}],
                "immediate_actions": [{"type": "cultural", "text": "Remove infected leaves.", "chunk_ids": [cid]},
                                      {"type": "chemical", "text": "Spray carbendazim 50% WP @ 1 g/l.",
                                       "chunk_ids": [cid]}],
                "monitoring": [], "prevention": [], "uncertainty_and_limits": "Model result only.",
                "questions_for_farmer": [], "when_to_contact_expert": "Contact your KVK if it spreads."}
               if schema.__name__ == "AssessmentLLM" else
               {"answer": [{"text": "Remove infected leaves.", "chunk_ids": [cid]}], "uncertainty_and_limits": "",
                "questions_for_farmer": []})
        return schema.model_validate(out), {"model": self.model, "latency_ms": 3.0, "attempts": 1}


def test_genai_assessment_is_validated_and_cited(samples_dir, stub):
    fake = FakeGemini()
    client = make_client(samples_dir, pipeline=stub, genai=fake)
    with client:
        stub.next = "DISEASE_DETECTED"
        case = CaseResponse.model_validate(post_image(client).json())
        assert case.genai.status == "ok" and case.genai.model == "fake-gemini"
        a = case.assessment
        assert [c.text for c in a.claims] == ["Remove infected leaves to slow it."]
        assert [x.text for x in a.immediate_actions] == ["Remove infected leaves."]   # uncited chemical dropped
        assert a.validation.items_returned == 4 and a.validation.items_kept == 2
        assert a.validation.citation_validity == 0.75 and a.validation.blocked_chemicals == ["carbendazim"]
        assert a.citations[0].chunk_id == case.evidence[0].chunk_id and a.citations[0].page == 29
        assert a.facts["top_k"][0]["label"] == "tomato__early_blight" and "safety_note" in a.model_dump()
        rec = CaseRecord.model_validate(client.get(f"/api/v1/crop-doctor/cases/{case.case_id}").json())
        assert rec.assessment == a and rec.genai.status == "ok"
        h = client.get("/api/v1/health").json()
        assert h["genai_model"] == "fake-gemini"


def test_genai_timeout_is_degraded_and_keeps_evidence(samples_dir, stub):
    from smart_system.rag.gemini_client import GenAIError
    with make_client(samples_dir, pipeline=stub, genai=FakeGemini(error=GenAIError("timeout"))) as client:
        stub.next = "DISEASE_DETECTED"
        case = CaseResponse.model_validate(post_image(client).json())
        assert case.genai.status == "degraded" and "timeout" in case.genai.reason
        assert case.assessment is None and case.evidence and case.retrieval.status == "ok"
        assert case.decision == Decision.DISEASE_DETECTED


def test_no_evidence_means_no_genai_call(samples_dir, stub):
    fake = FakeGemini()
    with make_client(samples_dir, pipeline=stub, genai=fake) as client:
        for d in ("OUT_OF_SCOPE", "NOT_PLANT"):
            stub.next = d
            case = CaseResponse.model_validate(post_image(client).json())
            assert case.genai.status == "skipped" and case.assessment is None
        assert fake.calls == ["SecondOpinionLLM", "SecondOpinionLLM"]   # the photo look, not an assessment
        fake.calls.clear()
        stub.next = "DISEASE_DETECTED"
        retr = client.app.state.kv.retriever
        retr.search = lambda *a, **k: FakeResult("INSUFFICIENT_EVIDENCE", reason="no_passage_above_min_score")
        case = CaseResponse.model_validate(post_image(client).json())
        assert case.retrieval.status == "INSUFFICIENT_EVIDENCE" and case.genai.status == "skipped"
        assert fake.calls == []


def test_follow_up_answer_with_genai_is_stored(samples_dir, stub):
    fake = FakeGemini()
    with make_client(samples_dir, pipeline=stub, genai=fake) as client:
        stub.next = "DISEASE_DETECTED"
        cid = post_image(client).json()["case_id"]
        r = client.post(f"/api/v1/crop-doctor/cases/{cid}/messages",
                        json={"question": "What should I do?", "decision": "HEALTHY"})
        fu = FollowUpResponse.model_validate(r.json())
        assert fu.genai.status == "ok" and fu.answer == "Remove infected leaves. [1]"
        assert fu.decision == Decision.DISEASE_DETECTED and fu.answer_detail.validation.items_kept == 1
        assert [m.role for m in fu.conversation] == ["user", "assistant"]
        assert fake.calls == ["AssessmentLLM", "FollowUpLLM"]


def test_follow_up_query_names_the_stored_diagnosis(client, stub, retr):
    # Phase 10: a question that names no disease still searches about the case's (stored) diagnosis
    stub.next = "DISEASE_DETECTED"
    cid = post_image(client).json()["case_id"]
    r = client.post(f"/api/v1/crop-doctor/cases/{cid}/messages",
                    json={"question": "How do I manage this in my field?", "top_k": [{"label": "tomato__healthy"}]})
    assert r.status_code == 200
    q = retr.calls[-1]["query"]
    assert q.endswith(": How do I manage this in my field?") and "early blight" in q.lower()
    assert "healthy" not in q.lower() and retr.calls[-1]["labels"] == ["tomato__early_blight"]


def test_not_plant_messages_do_not_repeat_quality_advice():
    # Phase 10 exposure rule: a dark non-plant photo is NOT_PLANT; "take the photo in daylight" is not the advice
    # (the quality problem is listed once, in quality.messages)
    from ai_api.routes.crop_doctor import messages_for
    msgs = messages_for(Decision.NOT_PLANT, ["plant_gate_below_threshold", "too_dark"], 150)
    assert msgs and not any("dark" in m.lower() for m in msgs)
    assert any("dark" in m.lower() for m in messages_for(Decision.POOR_QUALITY, ["too_dark"], 150))


# ---------------------------------------------------------------- AI second opinion (2026-12-06), fake Gemini
@pytest.mark.parametrize("decision", ["UNCERTAIN", "OUT_OF_SCOPE", "NOT_PLANT"])
def test_second_opinion_when_the_model_gives_no_answer(samples_dir, stub, decision):
    fake = FakeGemini()
    with make_client(samples_dir, pipeline=stub, genai=fake) as client:
        stub.next = decision
        case = CaseResponse.model_validate(post_image(client).json())
        assert case.decision == Decision(decision)                     # the trained model's decision is unchanged
        so = case.second_opinion
        assert case.second_opinion_status.status == "ok" and so.condition == "leaf miner damage"
        assert so.next_steps == ["Remove and destroy mined leaves."]   # chemical + dose sentence removed
        assert so.removed_sentences == 1 and "not the trained model" in so.note
        rec = CaseRecord.model_validate(client.get(f"/api/v1/crop-doctor/cases/{case.case_id}").json())
        assert rec.second_opinion == so


@pytest.mark.parametrize("decision", ["HEALTHY", "DISEASE_DETECTED"])
def test_no_second_opinion_when_the_model_answers(samples_dir, stub, decision):
    fake = FakeGemini()
    with make_client(samples_dir, pipeline=stub, genai=fake) as client:
        stub.next = decision
        case = CaseResponse.model_validate(post_image(client).json())
        assert case.second_opinion is None and case.second_opinion_status is None
        assert "SecondOpinionLLM" not in fake.calls


def test_second_opinion_switched_off_or_failing(samples_dir, stub):
    from smart_system.rag.gemini_client import GenAIError
    fake = FakeGemini()
    with make_client(samples_dir, pipeline=stub, genai=fake, kv_second_opinion=False) as client:
        stub.next = "OUT_OF_SCOPE"
        case = CaseResponse.model_validate(post_image(client).json())
        assert case.second_opinion is None and case.second_opinion_status.status == "skipped"
        assert fake.calls == []
    with make_client(samples_dir, pipeline=stub, genai=FakeGemini(error=GenAIError("timeout"))) as client:
        stub.next = "OUT_OF_SCOPE"
        case = CaseResponse.model_validate(post_image(client).json())
        assert case.second_opinion is None and case.second_opinion_status.status == "degraded"
        assert case.decision == Decision.OUT_OF_SCOPE
