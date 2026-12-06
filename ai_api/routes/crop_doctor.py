"""
Crop Doctor routes (rebuild Phase 5), prefix /api/v1/crop-doctor.

  POST /cases                 analyse one image -> CaseResponse (stored under case_id)
  GET  /cases/{case_id}       the stored case and its conversation
  POST /cases/{case_id}/messages   follow-up question (facts always come from the store)
  GET  /supported             crops and classes the model covers
  GET  /samples               demo samples

Evidence (rebuild Phase 6): for HEALTHY, DISEASE_DETECTED and UNCERTAIN the knowledge base is searched within
the case's crop and canonical labels; the passages are returned with their citations, or
retrieval.status = "INSUFFICIENT_EVIDENCE".

GenAI (rebuild Phase 7, smart_system/rag/advisor.py): with evidence and a Gemini key, an assessment (or a follow-up
answer) is generated from the retrieved passages only, then validated: uncited items, items citing passages that
were not retrieved, and chemicals or doses absent from the cited text are removed and listed in `validation`.
genai.status says what happened: ok / degraded (Gemini failed; decision + passages only) / skipped (with reason).

AI second opinion (2026-12-06, smart_system/rag/second_opinion.py): for UNCERTAIN, OUT_OF_SCOPE and NOT_PLANT,
Gemini looks at the photo and names the crop and the likely problem, returned as `second_opinion` beside the trained
model's decision (which it never changes), without chemicals or doses.
"""
from __future__ import annotations

import json
import re

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool

from ai_api.deps import AppState, display_name, log_event, normalise_crop, require_ready, split_label
from ai_api.schemas import (CaseContext, CaseRecord, CaseResponse, Decision, ErrorResponse, Evidence, FollowUpRequest,
                            FollowUpResponse, GenAIStatus, GradCam, Measured, MeasuredSet, Message, ModelVersions,
                            QualityReport,
                            RetrievalStatus, SecondOpinion, SamplesResponse, SupportedClass, SupportedResponse, TopK)
from smart_system.rag import advisor, second_opinion
from smart_system.vision.pipeline import decode_image
from smart_system.vision.quality import REASON_TEXT

router = APIRouter(prefix="/api/v1/crop-doctor", tags=["crop-doctor"])

CASE_ID = re.compile(r"^[0-9a-f]{32}$")
SAMPLE_ID = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")
EXPLAINED = {Decision.HEALTHY, Decision.DISEASE_DETECTED, Decision.UNCERTAIN}
ERRORS = {400: {"model": ErrorResponse}, 404: {"model": ErrorResponse}, 413: {"model": ErrorResponse},
          503: {"model": ErrorResponse}}

RETRIEVED = {Decision.HEALTHY, Decision.DISEASE_DETECTED, Decision.UNCERTAIN}
NO_RETRIEVAL_REASON = {
    Decision.POOR_QUALITY: "No evidence is looked up until a usable photo is provided.",
    Decision.NOT_PLANT: "No evidence is looked up for images that are not plant leaves.",
    Decision.OUT_OF_SCOPE: "No evidence is looked up because no diagnosis was made.",
}
INSUFFICIENT_TEXT = {
    "no_documents_for_this_crop_and_condition": "The knowledge base has no extension document on this crop and "
                                                "condition, so no passage is cited.",
    "no_passage_above_min_score": "No passage in the knowledge base matched closely enough, so none is cited.",
}

DECISION_TEXT = {
    Decision.POOR_QUALITY: "The photo could not be assessed reliably.",
    Decision.NOT_PLANT: "This does not look like a photo of a plant leaf, so no diagnosis was made.",
    Decision.OUT_OF_SCOPE: "This is outside the crops and diseases the model was trained on, so no diagnosis was "
                           "made.",
    Decision.UNCERTAIN: "The model is not confident enough to name one condition. The most likely candidates are "
                        "listed; compare them with what you see on the plant.",
    Decision.HEALTHY: "The model's most likely class is a healthy leaf.",
    Decision.DISEASE_DETECTED: "The model's most likely class is a disease.",
}
REASON_EXTRA = {
    "crop_conflict": "The crop you entered differs from the crop the model saw, so only classes of your crop are "
                     "listed.",
    "below_selective_threshold": "The top probability is below the level at which the model's answers met the "
                                 "error target on held-out data.",
    "ood_energy_below_threshold": "The photo looks different from the photos the model learned from (background, "
                                  "lighting, distance, or a problem it has not learned). A close, sharp photo of one "
                                  "leaf in daylight usually gives a clearer result.",
    "plant_gate_below_threshold": "The plant check scored this image below its threshold.",
}


def _error(status: int, error: str, message: str, decision: Decision | None = None, versions=None):
    body = ErrorResponse(error=error, message=message, decision=decision, model_versions=versions)
    raise HTTPException(status, detail=body.model_dump(mode="json"))


def versions_of(st: AppState) -> ModelVersions:
    v = st.pipeline.versions
    return ModelVersions(classifier=v["model"], gate=v["gate"], policy=v["policy"], preprocessing=v["preprocessing"],
                         index=getattr(st.retriever, "version", None))


def to_evidence(chunks: list[dict]) -> list[Evidence]:
    return [Evidence(chunk_id=c["chunk_id"], title=c["title"], publisher=c["publisher"], url=c.get("url"),
                     page=c.get("page"), section=c.get("section"), text=c["text"]) for c in chunks]


def retrieval_status(res) -> RetrievalStatus:
    if res.status == "ok":
        return RetrievalStatus(status="ok")
    return RetrievalStatus(status="INSUFFICIENT_EVIDENCE", reason=INSUFFICIENT_TEXT.get(res.reason, res.reason))


def query_for(decision: Decision, top: list, context: CaseContext) -> tuple[str, str | None, list[str] | None]:
    """(query text, crop filter, label filter) for the case. Labels come from the server-side decision only."""
    crop = top[0].crop if top else context.stated_crop
    extra = f" {context.symptoms}" if context.symptoms else ""
    if decision == Decision.HEALTHY:
        return (f"monitoring and prevention practices for a healthy {crop.replace('_', ' ')} crop{extra}", crop,
                [f"{crop}__healthy"])
    if decision == Decision.UNCERTAIN:
        names = ", ".join(t.display_name for t in top)
        labels = [t.label for t in top if not t.label.endswith("__healthy")] or [f"{crop}__healthy"]
        return f"symptoms to tell apart: {names}{extra}", None, labels     # labels fix the crop(s)
    t = top[0]
    return f"{t.display_name} symptoms and management{extra}", crop, [t.label]


def follow_up_query(decision: Decision, top: list[dict], question: str) -> str:
    """Retrieval query for a follow-up question: the STORED diagnosis, then the farmer's words (Phase 10).
    The label filter already limits the search to the case's disease, but the evidence threshold compares the query
    with each passage; a question that names no disease ("How do I manage this in my field?", or one in Hindi) scored
    below it and got no evidence, although it is about the diagnosed disease. Only stored facts are used."""
    if decision == Decision.HEALTHY:
        topic = f"healthy {top[0]['crop'].replace('_', ' ')} crop"
    elif decision == Decision.UNCERTAIN:
        topic = ", ".join(t["display_name"] for t in top)
    else:
        topic = top[0]["display_name"]
    return f"{topic}: {question}"


def retrieve_for_case(st: AppState, decision: Decision, top: list, context: CaseContext):
    if decision not in RETRIEVED or not top:
        return RetrievalStatus(status="not_run", reason=NO_RETRIEVAL_REASON.get(decision)), []
    if st.retriever is None:
        return RetrievalStatus(status="not_run", reason="Knowledge base not loaded."), []
    q, crop, labels = query_for(decision, top, context)
    res = st.retriever.search(q, crop=crop, labels=labels, k=3)
    return retrieval_status(res), to_evidence(res.chunks)


def messages_for(decision: Decision, reasons: list[str], min_side: float) -> list[str]:
    msgs = [DECISION_TEXT[decision]] if decision in DECISION_TEXT else []
    for r in reasons:
        if r in REASON_TEXT:
            if decision == Decision.NOT_PLANT:
                # exposure rule (Phase 10): the photo is not a plant, so "retake in daylight" is not the advice; the
                # quality problem is still listed once in `quality.messages` (seen twice in the browser check)
                continue
            msgs.append(REASON_TEXT[r].format(min_side=int(min_side)))
        elif r in REASON_EXTRA:
            msgs.append(REASON_EXTRA[r])
        elif r.startswith("stated_crop_not_supported:"):
            msgs.append(f"The crop you entered ({r.split(':', 1)[1]}) is not covered by this model. See the list of "
                        f"supported crops.")
    return msgs


async def _read_upload(file: UploadFile, limit: int, st: AppState) -> bytes:
    buf = bytearray()
    while chunk := await file.read(1 << 20):
        buf += chunk
        if len(buf) > limit:
            _error(413, "file_too_large", f"The file is larger than {limit // (1024 * 1024)} MB.",
                   versions=versions_of(st))
    return bytes(buf)


def _sample_bytes(st: AppState, sample_id: str) -> bytes:
    if not SAMPLE_ID.match(sample_id):
        _error(400, "bad_sample_id", "Invalid sample id.")
    entry = next((s for s in _load_samples(st) if s.get("id") == sample_id), None)
    if entry is None:
        _error(404, "sample_not_found", f"Sample {sample_id!r} not found.")
    path = (st.settings.kv_samples_dir / entry["filename"]).resolve()
    if st.settings.kv_samples_dir.resolve() not in path.parents or not path.is_file():
        _error(404, "sample_not_found", f"Sample {sample_id!r} not found.")
    return path.read_bytes()


def _load_samples(st: AppState) -> list[dict]:
    f = st.settings.kv_samples_dir / "samples.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.is_file() else []


def build_case(st: AppState, r: dict, context: CaseContext) -> dict:
    """Pipeline result -> CaseResponse fields (without case_id / created_at)."""
    decision = Decision(r["decision"])
    q = r.get("quality")
    quality = None
    if q is not None:
        quality = QualityReport(passed=q["passed"], reasons=q["reasons"],
                                messages=[REASON_TEXT[x].format(min_side=int(st.pipeline.min_side))
                                          for x in q["reasons"] if x in REASON_TEXT],
                                metrics={k: float(v) for k, v in q["metrics"].items()})
    top = [TopK(label=t["label"], crop=split_label(t["label"])[0], condition=split_label(t["label"])[1],
                display_name=display_name(t["label"]), probability=round(float(t["probability"]), 6))
           for t in r.get("top_k", [])]
    gradcam = None
    if r.get("gradcam") is not None and decision in EXPLAINED:
        from smart_system.vision.gradcam import overlay_png_base64
        gradcam = GradCam(label=r["gradcam"]["label"],
                          image_png_base64=overlay_png_base64(r["image"], r["gradcam"]["map"]),
                          note="Grad-CAM for the top class, drawn on the 224 x 224 centre crop the model saw. It "
                               "shows where the model looked, not where the disease is confirmed.")
    retrieval, evidence = retrieve_for_case(st, decision, top, context)
    facts = {"decision": decision.value, "reasons": r["reasons"], "top_k": [t.model_dump() for t in top],
             "crop_restricted": bool(r.get("crop_restricted")), "gate_score": r.get("gate_score"),
             "quality": quality.model_dump() if quality else None}
    assessment, genai = advisor.assess(st.genai, facts, context.model_dump(), [e.model_dump() for e in evidence])
    opinion, opinion_status = None, None
    if decision.value in second_opinion.TRIGGER_DECISIONS:
        client = st.genai if st.settings.kv_second_opinion else None
        opinion, opinion_status = second_opinion.second_opinion(client, decision.value, r.get("image"),
                                                                context.model_dump())
    return dict(decision=decision, reasons=r["reasons"],
                messages=messages_for(decision, r["reasons"], st.pipeline.min_side), top_k=top,
                crop_restricted=bool(r.get("crop_restricted")), gate_score=r.get("gate_score"),
                in_dist_score=r.get("in_dist_score"), quality=quality, context=context, gradcam=gradcam,
                evidence=evidence, retrieval=retrieval, assessment=assessment, genai=GenAIStatus(**genai),
                second_opinion=SecondOpinion(**opinion) if opinion else None,
                second_opinion_status=GenAIStatus(**opinion_status) if opinion_status else None,
                model_versions=versions_of(st), latency_ms=float(r["latency_ms"]))


@router.post("/cases", response_model=CaseResponse, responses=ERRORS)
async def create_case(request: Request, st: AppState = Depends(require_ready),
                      file: UploadFile | None = File(None), sample_id: str | None = Form(None),
                      crop: str | None = Form(None, max_length=60),
                      growth_stage: str | None = Form(None, max_length=60),
                      symptoms: str | None = Form(None, max_length=1000),
                      location: str | None = Form(None, max_length=120)):
    if file is not None and file.filename:
        data = await _read_upload(file, st.settings.max_upload_bytes, st)
    elif sample_id:
        data = _sample_bytes(st, sample_id)
    else:
        _error(400, "no_image", "Upload an image file or choose a sample.")
    try:
        im = decode_image(data)
    except ValueError as e:
        _error(400, "invalid_file", f"The file is not an image this service can read ({e}).", Decision.INVALID_FILE,
               versions_of(st))
    min_side = st.pipeline.min_side
    if min(im.size) < min_side:
        _error(400, "image_too_small", REASON_TEXT["too_small"].format(min_side=int(min_side)),
               Decision.POOR_QUALITY, versions_of(st))

    stated = normalise_crop(crop)
    context = CaseContext(stated_crop=stated, growth_stage=growth_stage, symptoms=symptoms, location=location,
                          sample_id=sample_id if not (file and file.filename) else None)
    r = await run_in_threadpool(st.pipeline.analyze_image, im, stated, st.settings.kv_gradcam)
    fields = await run_in_threadpool(build_case, st, r, context)
    stored = CaseResponse(case_id="0" * 32, created_at="", **fields).model_dump(mode="json",
                                                                                exclude={"case_id", "created_at",
                                                                                         "gradcam", "context"})
    case_id, created = st.case_store.create(stored, context.model_dump(mode="json"),
                                            evidence_ids=[e.chunk_id for e in fields["evidence"]],
                                            assessment=stored.get("assessment"))
    resp = CaseResponse(case_id=case_id, created_at=created, **fields)
    log_event("case_created", case_id=case_id, decision=resp.decision.value, reasons=resp.reasons,
              retrieval=resp.retrieval.status, evidence=[e.chunk_id for e in resp.evidence],
              genai=resp.genai.status, genai_reason=resp.genai.reason, genai_latency_ms=resp.genai.latency_ms,
              second_opinion=(resp.second_opinion_status.status if resp.second_opinion_status else None),
              validation=(resp.assessment.validation.model_dump(include={"items_returned", "items_kept",
                                                                          "citation_validity", "blocked_chemicals",
                                                                          "blocked_doses"})
                          if resp.assessment else None),
              top1=resp.top_k[0].label if resp.top_k else None, latency_ms=resp.latency_ms,
              versions=resp.model_versions.model_dump())
    return resp


def _stored_case(st: AppState, case_id: str) -> dict:
    if not CASE_ID.match(case_id):
        _error(404, "case_not_found", "Unknown case id.")
    c = st.case_store.get(case_id)
    if c is None:
        _error(404, "case_not_found", "Unknown case id.")
    return c


def _conversation(st: AppState, case_id: str) -> list[Message]:
    return [Message(role=m["role"], content=m["content"], created_at=m["created_at"])
            for m in st.case_store.messages(case_id)]


@router.get("/cases/{case_id}", response_model=CaseRecord, responses=ERRORS)
async def get_case(case_id: str, st: AppState = Depends(require_ready)):
    c = _stored_case(st, case_id)
    return CaseRecord(case_id=c["case_id"], created_at=c["created_at"], context=CaseContext(**c["context"]),
                      conversation=_conversation(st, case_id), **c["facts"])


@router.post("/cases/{case_id}/messages", response_model=FollowUpResponse, responses=ERRORS)
async def post_message(case_id: str, body: FollowUpRequest, st: AppState = Depends(require_ready)):
    c = _stored_case(st, case_id)                      # the facts used are the stored ones, never the client's
    question = body.question.strip()
    history = st.case_store.messages(case_id, last=advisor.HISTORY_TURNS)
    st.case_store.add_message(case_id, "user", question)
    facts = c["facts"]
    decision = Decision(facts["decision"])
    top = facts.get("top_k") or []
    if decision in RETRIEVED and top and st.retriever is not None:
        crop = top[0]["crop"]
        labels = [t["label"] for t in top] if decision == Decision.UNCERTAIN else [top[0]["label"]]
        labels = [l for l in labels if not l.endswith("__healthy")] or [f"{crop}__healthy"]
        res = await run_in_threadpool(st.retriever.search, follow_up_query(decision, top, question),
                                      crop=None if decision == Decision.UNCERTAIN else crop, labels=labels, k=3)
        retrieval, evidence = retrieval_status(res), to_evidence(res.chunks)
    else:
        retrieval = RetrievalStatus(status="not_run", reason=NO_RETRIEVAL_REASON.get(decision, "No evidence lookup "
                                                                                     "for this case."))
        evidence = []
    detail, genai = await run_in_threadpool(advisor.answer_follow_up, st.genai, facts,
                                            [e.model_dump() for e in evidence], history, question)
    answer = advisor.render_answer(detail)
    if answer:
        st.case_store.add_message(case_id, "assistant", answer, payload=detail)
    log_event("follow_up", case_id=case_id, decision=decision.value, retrieval=retrieval.status,
              evidence=[e.chunk_id for e in evidence], genai=genai["status"], genai_reason=genai["reason"],
              items_kept=(detail or {}).get("validation", {}).get("items_kept"))
    return FollowUpResponse(case_id=case_id, decision=decision, answer=answer, answer_detail=detail,
                            evidence=evidence, retrieval=retrieval, genai=GenAIStatus(**genai),
                            conversation=_conversation(st, case_id),
                            model_versions=ModelVersions(**facts["model_versions"]))


@router.get("/supported", response_model=SupportedResponse, responses=ERRORS)
async def supported(st: AppState = Depends(require_ready)):
    p = st.pipeline
    classes = [SupportedClass(label=c, crop=split_label(c)[0], condition=split_label(c)[1],
                              display_name=display_name(c), healthy=bool(p.healthy[c])) for c in p.classes]
    return SupportedResponse(crops=p.supported_crops, classes=classes, model_versions=versions_of(st),
                             measured=measured_performance(st))


def measured_performance(st: AppState) -> Measured | None:
    """Answered coverage and accuracy on the held-out sets, from the rejection report of the served run and policy.
    None if the report is missing or was made with another policy (numbers must describe the served thresholds)."""
    f = st.settings.kv_reports_dir / st.settings.kv_run_id / "rejection.json"
    if not f.is_file():
        return None
    r = json.loads(f.read_text(encoding="utf-8"))
    policy = st.pipeline.versions["policy"]
    if r.get("policy_version") != policy:
        return None
    sets = {k: MeasuredSet(n=v["n"], answered_coverage=round(v["answered_coverage"], 4),
                           answered_accuracy=round(v["answered_accuracy"], 4))
            for k, v in r.get("sets", {}).items() if k in ("test", "field_test") and "answered_accuracy" in v}
    return Measured(source=f"disease_model/reports/{st.settings.kv_run_id}/rejection.json", policy=policy,
                    tau_select=round(float(st.pipeline.policy.tau_select), 4), sets=sets)


@router.get("/samples", response_model=SamplesResponse)
async def samples(request: Request):
    st: AppState = request.app.state.kv
    return SamplesResponse(samples=_load_samples(st),
                           note="Sample images, not farmer uploads: field photos from the PlantDoc test split "
                                "(CC-BY-4.0) and one COCO photo, each with its source and licence "
                                "(samples/field/SOURCES.md). decision_at_build is what the model returned when the "
                                "sample was built.")
